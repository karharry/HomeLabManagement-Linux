"""Available Updates: one page for every machine's pending OS, package and software updates, with
per-machine Check / Update buttons (or all machines at once)."""
from __future__ import annotations

from typing import Optional

from PySide6.QtCore import Qt
from PySide6.QtGui import QFontDatabase
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QMessageBox, QPlainTextEdit, QPushButton,
                                 QScrollArea, QToolButton, QVBoxLayout, QWidget)

import theme
import updates_overview as uo
from core import ConnectionState, MachineKind
from widgets_common import Card

AUTO_EXPAND_LIMIT = 8


def install_hint(session) -> str:
    if session.kind == MachineKind.proxmox:
        return "Enable SSH for this machine (Edit) to install updates from here, or use the Proxmox web UI."
    return "Installing updates from here isn't available for this machine."


def _show_output(parent, title: str, text: str):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.resize(760, 520)
    lay = QVBoxLayout(d)
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setFont(QFontDatabase.systemFont(QFontDatabase.FixedFont))
    box.setPlainText(text)
    lay.addWidget(box)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(d.reject)
    lay.addWidget(bb)
    d.exec()


class AvailableUpdatesPage(QWidget):
    """`machine_id` None = every machine; otherwise just that one."""

    def __init__(self, model, machine_id: Optional[str] = None, parent=None):
        super().__init__(parent)
        self.model = model
        self.machine_id = machine_id
        self._busy: set[str] = set()
        self._expanded: set[tuple[str, str]] = set()
        self._collapsed: set[tuple[str, str]] = set()
        root = QVBoxLayout(self)

        top = QHBoxLayout()
        self.title = QLabel()
        self.title.setStyleSheet("font-size: 18px; font-weight: 600;")
        self.summary = QLabel()
        self.summary.setStyleSheet("color: palette(mid);")
        head = QVBoxLayout()
        head.addWidget(self.title)
        head.addWidget(self.summary)
        top.addLayout(head, 1)
        self.check_btn = QPushButton("Check for updates")
        self.check_btn.clicked.connect(self._check)
        self.update_all_btn = QPushButton("Update all machines…")
        self.update_all_btn.clicked.connect(self._update_all)
        top.addWidget(self.check_btn)
        top.addWidget(self.update_all_btn)
        root.addLayout(top)

        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        root.addWidget(self.scroll, 1)
        model.updates_changed.connect(self.rebuild)
        model.machines_changed.connect(self.rebuild)
        self.rebuild()
        # First visit: make sure every shown machine has been checked at least once.
        for s in self._sessions():
            if not s.updates_checked and s.is_online and s.id not in model.checking_updates:
                model.check_updates(s)

    # -- data --
    def _sessions(self):
        ss = self.model.ordered_sessions
        return [s for s in ss if s.id == self.machine_id] if self.machine_id else ss

    # -- UI --
    def _signature(self, sessions):
        return tuple((s.id, s.display_name, s.state.kind, s.state.message, s.updates_checked, s.reboot_required,
                      s.updates_error, s.id in self.model.checking_updates, s.id in self._busy,
                      tuple((u.name, getattr(u, "newVersion", "")) for u in s.updates)) for s in sessions) \
            + (frozenset(self._expanded), frozenset(self._collapsed), theme.current().text)

    def rebuild(self):
        sessions = self._sessions()
        sig = self._signature(sessions)
        if sig == getattr(self, "_last_sig", None):
            return                       # nothing visible changed (e.g. another machine's poll)
        self._last_sig = sig
        bar = self.scroll.verticalScrollBar()
        pos = bar.value()
        total = uo.total_count(sessions)
        pending = sum(1 for s in sessions if uo.count_for(s))
        if self.machine_id and sessions:
            self.title.setText(f"Available Updates — {sessions[0].display_name}")
            self.summary.setText(f"{total} pending update(s)" if total else "Nothing pending")
        else:
            self.title.setText("Available Updates")
            self.summary.setText(f"{total} pending update(s) on {pending} of {len(sessions)} machine(s)" if total
                                 else f"Everything is up to date across {len(sessions)} machine(s)")
        self.update_all_btn.setVisible(self.machine_id is None)
        self.update_all_btn.setEnabled(any(uo.installable_count(s) and s.id not in self._busy for s in sessions))
        self.check_btn.setEnabled(not any(s.id in self.model.checking_updates for s in sessions))

        inner = QWidget()
        lay = QVBoxLayout(inner)
        if not sessions:
            lay.addWidget(QLabel("No machines yet."))
        for s in sessions:
            lay.addWidget(self._machine_card(s))
        lay.addStretch(1)
        old = self.scroll.takeWidget()  # (not setWidget directly: a button inside `old` may be mid-click)
        if old is not None:
            old.deleteLater()
        self.scroll.setWidget(inner)
        bar.setValue(min(pos, bar.maximum()))

    def _machine_card(self, s) -> QWidget:
        n = uo.count_for(s)
        sch = theme.current()
        card = Card()
        head = QHBoxLayout()
        name = QLabel(f"<b>{s.display_name}</b>  <span style='color:gray'>{s.kind.label}</span>")
        name.setTextFormat(Qt.RichText)
        head.addWidget(name)
        if n:
            badge = QLabel(f" {n} ")
            badge.setStyleSheet(f"background: {sch.warning}; color: #000; border-radius: 9px; font-weight: 600;")
            head.addWidget(badge)
        head.addStretch(1)
        checking = s.id in self.model.checking_updates
        chk = QPushButton("Checking…" if checking else "Check")
        chk.setEnabled(not checking and s.is_configured and s.is_online)
        chk.clicked.connect(lambda _, ss=s: self.model.check_updates(ss))
        head.addWidget(chk)
        ic = uo.installable_count(s)
        if ic:
            busy = s.id in self._busy
            up = QPushButton("Updating…" if busy else "Update")
            up.setEnabled(not busy)
            up.clicked.connect(lambda _, ss=s: self._update_one(ss))
            head.addWidget(up)
        hw = QWidget()
        hw.setLayout(head)
        card.add(hw)

        if s.state.kind == ConnectionState.FAILED:
            msg = QLabel(f"Offline — {s.state.message}" + ("  (showing the last known list)" if s.updates_checked else ""))
            msg.setStyleSheet(f"color: {sch.danger};")
            msg.setWordWrap(True)
            card.add(msg)
        elif not s.updates_checked:
            card.add(QLabel("Checking…" if checking else "Not checked yet."))
        elif not n:
            ok = QLabel("✓ Up to date")
            ok.setStyleSheet(f"color: {sch.success};")
            card.add(ok)
        if s.reboot_required:
            row = QHBoxLayout()
            rb = QLabel("⚠ A restart is needed to finish the updates.")
            rb.setStyleSheet(f"color: {sch.warning};")
            rbtn = QPushButton("Restart…")
            rbtn.clicked.connect(lambda _, ss=s: self._reboot(ss))
            row.addWidget(rb, 1)
            row.addWidget(rbtn)
            rw = QWidget()
            rw.setLayout(row)
            card.add(rw)
        if getattr(s, "updates_error", None):
            err = QLabel(s.updates_error)
            err.setStyleSheet(f"color: {sch.warning};")
            err.setWordWrap(True)
            card.add(err)

        rows = uo.rows_for(s)
        for cat in uo.CATEGORIES:
            items = [r for r in rows if r.category == cat]
            if items:
                card.add(self._category(s, cat, items))
        if n and uo.installable_count(s) < n:
            hint = QLabel(install_hint(s))
            hint.setWordWrap(True)
            hint.setStyleSheet("color: palette(mid); font-size: 12px;")
            card.add(hint)
        return card

    def _category(self, s, cat: str, items) -> QWidget:
        key = (s.id, cat)
        expanded = key in self._expanded or (len(items) <= AUTO_EXPAND_LIMIT and key not in self._collapsed)
        sec = sum(1 for r in items if r.security)
        w = QWidget()
        lay = QVBoxLayout(w)
        lay.setContentsMargins(0, 2, 0, 2)
        btn = QToolButton()
        btn.setText(f"{cat} ({len(items)})" + (f" — {sec} security" if sec else ""))
        btn.setArrowType(Qt.DownArrow if expanded else Qt.RightArrow)
        btn.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        btn.setStyleSheet(f"QToolButton {{ border: none; color: {theme.current().group}; font-weight: 600; }}")
        btn.clicked.connect(lambda _, k=key, e=expanded: self._toggle(k, e))
        lay.addWidget(btn)
        if expanded:
            body = QLabel("\n".join(f"•  {r.name}" + (f"   {r.version}" if r.version else "")
                                    + ("   [security]" if r.security else "") for r in items))
            body.setTextInteractionFlags(Qt.TextSelectableByMouse)
            body.setStyleSheet("padding-left: 22px;")
            lay.addWidget(body)
        return w

    def _toggle(self, key, was_expanded: bool):
        if was_expanded:
            self._expanded.discard(key)
            self._collapsed.add(key)
        else:
            self._collapsed.discard(key)
            self._expanded.add(key)
        self.rebuild()

    # -- actions --
    def _check(self):
        for s in self._sessions():
            if s.is_configured and s.is_online:
                self.model.check_updates(s)

    def _run_update(self, s, on_finished):
        self._busy.add(s.id)
        self.rebuild()

        def done(out):
            self._busy.discard(s.id)
            on_finished(out)
            self.model.updates_changed.emit()
        s.upgrade_all(done)

    def _reboot(self, s):
        if QMessageBox.warning(self, f"Restart {s.display_name}?",
                               f"{s.display_name} will restart now. Anything running on it will be interrupted.",
                               QMessageBox.Ok | QMessageBox.Cancel) == QMessageBox.Ok:
            s.reboot()

    def _update_one(self, s):
        if QMessageBox.question(self, f"Update {s.display_name}?",
                                f"Install {uo.installable_count(s)} pending update(s) on {s.display_name} now?\n\n"
                                + (s.update_warning() or "Some updates may need a reboot afterwards."),
                                QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self._run_update(s, lambda out, ss=s: _show_output(self, f"Update — {ss.display_name}", out or "Done."))

    def _update_all(self):
        targets = [s for s in self._sessions() if uo.installable_count(s) and s.id not in self._busy]
        if not targets:
            return
        names = "\n".join(f"  • {s.display_name} ({uo.installable_count(s)})" for s in targets)
        skipped = [s.display_name for s in self._sessions() if uo.count_for(s) > uo.installable_count(s)]
        warns = "".join(f"\n  {s.display_name}: {s.update_warning()}" for s in targets if s.update_warning())
        extra = (f"\n\nHeads-up:{warns}" if warns else "")
        if skipped:
            extra += f"\n\nNot included (nothing installable from here): {', '.join(skipped)}."
        if QMessageBox.question(self, "Update all machines?", f"Install pending updates on:\n{names}{extra}",
                                QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        results: dict[str, str] = {}

        def finished(s, out):
            results[s.display_name] = out or "Done."
            if len(results) == len(targets):
                _show_output(self, "Update results", "\n\n".join(f"===== {k} =====\n{v}" for k, v in results.items()))
        for s in targets:
            self._run_update(s, lambda out, ss=s: finished(ss, out))
