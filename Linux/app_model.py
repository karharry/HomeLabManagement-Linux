"""Owns the machine list, one MachineSession per machine, and the current selection.

Mirrors App/AppModel.swift. There's no WidgetKit on Linux, so `publish()` here just refreshes the
system tray icon (see tray.py) instead of writing an App Group snapshot file.
"""
from __future__ import annotations

from typing import Optional

import time

from PySide6.QtCore import QObject, QTimer, Signal

from core import Machine, MachineStore
from machine_session import MachineSession, make_session


class AppModel(QObject):
    machines_changed = Signal()
    selection_changed = Signal()
    updates_changed = Signal()   # any machine's pending-update list (or checking state) changed

    def __init__(self):
        super().__init__()
        self.machines: list[Machine] = MachineStore.load()
        self.sessions: dict[str, MachineSession] = {}
        for m in self.machines:
            self.sessions[m.id] = make_session(m)
        self.selected_id: Optional[str] = MachineStore.get_selected_id()
        if self.selected_id is None or self.selected_id not in self.sessions:
            self.selected_id = self.machines[0].id if self.machines else None
        self._mark_foreground()
        self.checking_updates: set[str] = set()
        self._last_update_check: dict[str, float] = {}
        self._update_started: dict[str, float] = {}
        for s in self.sessions.values():
            self._wire_updates(s)
        # Re-check every machine hourly (and any that haven't been checked yet, soon after they come online).
        self._update_timer = QTimer(self)
        self._update_timer.timeout.connect(self._update_tick)
        self._update_timer.start(5 * 60 * 1000)
        QTimer.singleShot(30_000, self._update_tick)   # first pass shortly after start, once machines are online

    # -- pending-update checks (feeds the Available Updates page and the sidebar counts) --
    def _wire_updates(self, s: MachineSession):
        s.updated.connect(lambda topic, sid=s.id: self._on_session_topic(sid, topic))

    def _on_session_topic(self, sid: str, topic: str):
        if topic == "updates":
            self.checking_updates.discard(sid)
            self.updates_changed.emit()

    def check_updates(self, s: MachineSession):
        if s.id in self.checking_updates:
            return
        self.checking_updates.add(s.id)
        self._update_started[s.id] = self._last_update_check[s.id] = time.time()
        s.refresh_updates()
        self.updates_changed.emit()

    def _update_tick(self):
        now = time.time()
        stuck = [sid for sid in self.checking_updates if now - self._update_started.get(sid, now) > 15 * 60]
        for sid in stuck:               # a job that never reported back must not pin the UI on "Checking…"
            self.checking_updates.discard(sid)
        if stuck:
            self.updates_changed.emit()
        for s in self.ordered_sessions:
            if not (s.is_configured and s.is_online) or s.id in self.checking_updates:
                continue
            since = now - self._last_update_check.get(s.id, 0)
            # hourly refresh; a machine that has never produced a result is retried every 15 min, not every tick
            if since > 3600 or (not s.updates_checked and since > 900):
                self.check_updates(s)

    @property
    def selected(self) -> Optional[MachineSession]:
        return self.sessions.get(self.selected_id) if self.selected_id else None

    @property
    def ordered_sessions(self) -> list[MachineSession]:
        return [self.sessions[m.id] for m in self.machines if m.id in self.sessions]

    def start_all(self):
        for s in self.sessions.values():
            s.start()

    def select(self, machine_id: Optional[str]):
        if machine_id == self.selected_id:
            return
        self.selected_id = machine_id
        MachineStore.set_selected_id(machine_id)
        self._mark_foreground()
        if machine_id and machine_id in self.sessions:
            self.sessions[machine_id].start()
        self.selection_changed.emit()

    def set_window_hidden(self, hidden: bool):
        for s in self.sessions.values():
            s.window_hidden = hidden
            if not hidden:
                s.poll_now()  # catch up immediately instead of waiting out the slow hidden interval

    def _mark_foreground(self):
        for s in self.sessions.values():
            s.is_foreground = (s.id == self.selected_id)

    def upsert(self, machine: Machine, secret: str = "", ssh_password: str = "", fan_password: str = ""):
        MachineStore.set_secret(secret, machine.id)
        if ssh_password or machine.sshEnabled:
            MachineStore.set_ssh_password(ssh_password, machine.id)
        if fan_password:
            MachineStore.set_fan_password(fan_password, machine.id)

        existing_idx = next((i for i, m in enumerate(self.machines) if m.id == machine.id), None)
        if existing_idx is not None:
            old_kind = self.machines[existing_idx].kind
            self.machines[existing_idx] = machine
            if old_kind == machine.kind:
                s = self.sessions[machine.id]
                s.stop()
                s.machine = machine
                s.start()
            else:
                old = self.sessions.get(machine.id)
                if old:
                    old.stop()
                s = make_session(machine)
                self.sessions[machine.id] = s
                self._wire_updates(s)
                s.start()
        else:
            self.machines.append(machine)
            s = make_session(machine)
            self.sessions[machine.id] = s
            self._wire_updates(s)
            s.start()
            self.selected_id = machine.id
            MachineStore.set_selected_id(machine.id)
            self._mark_foreground()

        MachineStore.save(self.machines)
        self.machines_changed.emit()

    def remove(self, machine_id: str):
        s = self.sessions.pop(machine_id, None)
        if s:
            s.stop()
        self.checking_updates.discard(machine_id)
        self._last_update_check.pop(machine_id, None)
        self._update_started.pop(machine_id, None)
        self.machines = [m for m in self.machines if m.id != machine_id]
        MachineStore.forget_secrets(machine_id)
        MachineStore.save(self.machines)
        if self.selected_id == machine_id:
            self.selected_id = self.machines[0].id if self.machines else None
            MachineStore.set_selected_id(self.selected_id)
            self._mark_foreground()
        self.machines_changed.emit()

    def can_move_up(self, machine_id: str) -> bool:
        idx = next((i for i, m in enumerate(self.machines) if m.id == machine_id), 0)
        return idx > 0

    def can_move_down(self, machine_id: str) -> bool:
        idx = next((i for i, m in enumerate(self.machines) if m.id == machine_id), len(self.machines) - 1)
        return idx < len(self.machines) - 1

    def move_up(self, machine_id: str):
        idx = next((i for i, m in enumerate(self.machines) if m.id == machine_id), None)
        if idx is None or idx == 0:
            return
        self.machines[idx - 1], self.machines[idx] = self.machines[idx], self.machines[idx - 1]
        MachineStore.save(self.machines)
        self.machines_changed.emit()

    def move_down(self, machine_id: str):
        idx = next((i for i, m in enumerate(self.machines) if m.id == machine_id), None)
        if idx is None or idx >= len(self.machines) - 1:
            return
        self.machines[idx + 1], self.machines[idx] = self.machines[idx], self.machines[idx + 1]
        MachineStore.save(self.machines)
        self.machines_changed.emit()
