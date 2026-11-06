"""Proxmox VE pages: VMs / containers, hardware, tasks, backups & storage content, cluster, network,
firewall, users, updates. Everything reads the lists the ProxmoxSession keeps and calls its action
methods (which run on the session's worker thread)."""
from __future__ import annotations

import time

from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QDesktopServices, QFontDatabase
from PySide6.QtWidgets import (QVBoxLayout, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QWidget, QPushButton,
                                 QMenu, QMessageBox, QLineEdit, QDialog, QPlainTextEdit, QInputDialog, QComboBox,
                                 QCheckBox, QScrollArea, QFormLayout, QDialogButtonBox, QTableWidget,
                                 QTableWidgetItem, QHeaderView, QAbstractItemView)

from core import Fmt, AlertItem
from page_base import SessionPage
from pages_shared_extra import UpdatesPage
from proxmox_session import vm_description
from widgets_common import Card, preserve_scroll


def _mono():
    return QFontDatabase.systemFont(QFontDatabase.FixedFont)


def _stamp(ts) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(ts)) if ts else "–"


def show_text(parent, title: str, text: str, w: int = 760, h: int = 520):
    d = QDialog(parent)
    d.setWindowTitle(title)
    d.resize(w, h)
    lay = QVBoxLayout(d)
    box = QPlainTextEdit()
    box.setReadOnly(True)
    box.setFont(_mono())
    box.setPlainText(text)
    lay.addWidget(box)
    bb = QDialogButtonBox(QDialogButtonBox.Close)
    bb.rejected.connect(d.reject)
    bb.accepted.connect(d.accept)
    bb.button(QDialogButtonBox.Close).clicked.connect(d.accept)
    lay.addWidget(bb)
    d.exec()


def _row_item(lst: QListWidget, w: QWidget):
    item = QListWidgetItem()
    lst.addItem(item)
    lst.setItemWidget(item, w)
    hint = w.sizeHint()
    hint.setHeight(hint.height() + 10)
    item.setSizeHint(hint)
    return item


def _err(parent, title: str, err):
    if err:
        QMessageBox.warning(parent, title, str(err))


# ---------------------------------------------------------------------------
# VMs and containers
# ---------------------------------------------------------------------------

class SnapshotsDialog(QDialog):
    def __init__(self, session, guest, parent=None):
        super().__init__(parent)
        self.session, self.guest = session, guest
        self.setWindowTitle(f"Snapshots — {guest.name} ({guest.vmid})")
        self.resize(560, 420)
        lay = QVBoxLayout(self)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        row = QHBoxLayout()
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("New snapshot name (letters, digits, - _)")
        self.vmstate = QCheckBox("Include RAM")
        self.vmstate.setVisible(guest.type == "qemu" and guest.is_running)
        create = QPushButton("Take snapshot")
        create.clicked.connect(self._create)
        row.addWidget(self.name_edit, 1)
        row.addWidget(self.vmstate)
        row.addWidget(create)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        self.status = QLabel("")
        rb = QPushButton("Roll back")
        rb.clicked.connect(lambda: self._act("rollback"))
        rm = QPushButton("Delete")
        rm.clicked.connect(lambda: self._act("delete"))
        row2.addWidget(self.status, 1)
        row2.addWidget(rb)
        row2.addWidget(rm)
        lay.addLayout(row2)
        self._load()

    def _load(self):
        self.session.snapshots(self.guest, self._loaded)

    def _loaded(self, rows, err):
        self.list.clear()
        if err:
            self.status.setText(err)
            return
        for s in rows:
            name = s.get("name", "")
            text = "current (now)" if name == "current" else f"{name} — {_stamp(s.get('snaptime'))} — {s.get('description', '')}"
            it = QListWidgetItem(text)
            it.setData(Qt.UserRole, name)
            if name == "current":
                it.setFlags(Qt.NoItemFlags)
            self.list.addItem(it)

    def _done(self, err):
        self.status.setText(str(err) if err else "Done.")
        self._load()

    def _create(self):
        n = self.name_edit.text().strip()
        if not n:
            return
        self.status.setText("Working…")
        self.session.snapshot_action(self.guest, "create", n, self._done, vmstate=self.vmstate.isChecked())
        self.name_edit.clear()

    def _act(self, action):
        it = self.list.currentItem()
        if not it or not it.data(Qt.UserRole):
            return
        name = it.data(Qt.UserRole)
        verb = "Roll back to" if action == "rollback" else "Delete snapshot"
        if QMessageBox.warning(self, f"{verb} “{name}”?",
                               "Rolling back discards everything changed since this snapshot." if action == "rollback"
                               else "The snapshot can't be recovered.", QMessageBox.Ok | QMessageBox.Cancel) != QMessageBox.Ok:
            return
        self.status.setText("Working…")
        self.session.snapshot_action(self.guest, action, name, self._done)


class _GuestsPage(SessionPage):
    GUEST_TYPE = "qemu"
    EMPTY = "No virtual machines."

    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.filter_edit = QLineEdit()
        self.filter_edit.setPlaceholderText("Filter by name, id or tag…")
        self.filter_edit.textChanged.connect(self._refresh)
        self.summary = QLabel()
        self.summary.setStyleSheet("color: palette(mid);")
        top.addWidget(self.filter_edit, 1)
        top.addWidget(self.summary)
        lay.addLayout(top)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self.start_polling(6000)
        self._refresh()

    def _tick(self):
        self.session.refresh_guests()

    def _on_updated(self, topic):
        if topic in ("guests", "poll"):
            self._refresh()

    def _guests(self):
        f = self.filter_edit.text().lower()
        return [g for g in self.session.guests if g.type == self.GUEST_TYPE
                and (not f or f in g.name.lower() or f in str(g.vmid) or f in g.tags.lower())]

    def _refresh(self):
        gs = self._guests()
        running = sum(1 for g in gs if g.is_running)
        self.summary.setText(f"{running} running / {len(gs)} total")
        with preserve_scroll(self.list):
            self.list.clear()
            if not gs:
                self.list.addItem(self.EMPTY)
                return
            for g in gs:
                _row_item(self.list, self._row(g))

    def _row(self, g) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 2, 4, 2)
        color = {"running": "green", "paused": "orange", "stopped": "gray"}.get(g.status, "red")
        dot = QLabel("●")
        dot.setStyleSheet(f"color: {color};")
        h.addWidget(dot)
        title = f"{g.vmid}  {g.name}" + ("   [template]" if g.template else "") + (f"   🔒 {g.lock}" if g.lock else "")
        if len(self.session.nodes) > 1:
            title += f"   @{g.node}"
        lbl = QLabel(f"{title}\n{vm_description(g)}")
        h.addWidget(lbl, 1)
        s = self.session
        if g.template:
            pass
        elif g.is_running:
            for text, act in (("Shutdown", "shutdown"), ("Reboot", "reboot")):
                b = QPushButton(text)
                b.clicked.connect(lambda _, gg=g, a=act: s.guest_action(gg, a))
                h.addWidget(b)
        else:
            b = QPushButton("Start")
            b.clicked.connect(lambda _, gg=g: s.guest_action(gg, "start"))
            h.addWidget(b)
        more = QPushButton("⋯")
        more.setFixedWidth(30)
        m = QMenu(more)
        if g.is_running and not g.template:
            if g.type == "qemu":
                m.addAction("Suspend", lambda gg=g: s.guest_action(gg, "suspend"))
                m.addAction("Reset (hard)", lambda gg=g: self._confirm(gg, "reset", "Reset", "Like pressing the reset button."))
            m.addAction("Stop (force off)", lambda gg=g: self._confirm(gg, "stop", "Force stop", "Like pulling the plug — unsaved state is lost."))
        if g.status == "paused":
            m.addAction("Resume", lambda gg=g: s.guest_action(gg, "resume"))
        m.addSeparator()
        m.addAction("Open console in browser", lambda gg=g: QDesktopServices.openUrl(QUrl(s.console_url(gg))))
        m.addAction("Configuration…", lambda gg=g: s.guest_config(gg, lambda t, gg=gg: show_text(self, f"{gg.name} config", t)))
        m.addAction("Snapshots…", lambda gg=g: SnapshotsDialog(s, gg, self).exec())
        m.addAction("Back up now…", lambda gg=g: self._backup(gg))
        m.addAction("Clone…", lambda gg=g: self._clone(gg))
        if len(s.nodes) > 1:
            m.addAction("Migrate…", lambda gg=g: self._migrate(gg))
        m.addSeparator()
        m.addAction("Destroy…", lambda gg=g: self._destroy(gg))
        more.setMenu(m)
        h.addWidget(more)
        return w

    def _confirm(self, g, action, title, text):
        if QMessageBox.warning(self, f"{title} “{g.name}”?", text, QMessageBox.Ok | QMessageBox.Cancel) == QMessageBox.Ok:
            self.session.guest_action(g, action)

    def _backup(self, g):
        stos = [r.get("storage") for r in getattr(self.session, "storage_rows", []) if "backup" in (r.get("content") or "")]
        if not stos:
            QMessageBox.information(self, "No backup storage", "No storage on this node has the “backup” content type enabled.")
            return
        d = QDialog(self)
        d.setWindowTitle(f"Back up {g.name}")
        form = QFormLayout(d)
        sto, mode, comp = QComboBox(), QComboBox(), QComboBox()
        sto.addItems(stos)
        mode.addItems(["snapshot", "suspend", "stop"])
        comp.addItems(["zstd", "lzo", "gzip", "0"])
        form.addRow("Storage", sto)
        form.addRow("Mode", mode)
        form.addRow("Compression", comp)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        bb.accepted.connect(d.accept)
        bb.rejected.connect(d.reject)
        form.addRow(bb)
        if d.exec():
            self.session.backup_guest(g, sto.currentText(), mode.currentText(), comp.currentText(),
                                      lambda err: _err(self, "Backup failed", err))

    def _clone(self, g):
        name, ok = QInputDialog.getText(self, f"Clone {g.name}", "Name of the new guest:", text=f"{g.name}-clone")
        if ok and name.strip():
            full = QMessageBox.question(self, "Full clone?", "Make a full (independent) clone? “No” makes a linked clone "
                                        "(only possible from a template).", QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
            self.session.clone_guest(g, name.strip(), full, lambda err: _err(self, "Clone failed", err))

    def _migrate(self, g):
        targets = [n["node"] for n in self.session.nodes if n.get("node") != g.node and n.get("status") != "offline"]
        if not targets:
            QMessageBox.information(self, "No target", "There's no other online node to migrate to.")
            return
        t, ok = QInputDialog.getItem(self, f"Migrate {g.name}", "Target node:", targets, 0, False)
        if ok:
            online = g.is_running and QMessageBox.question(
                self, "Live migration?", "Migrate while running (live for VMs, restart-migrate for containers)?",
                QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes
            self.session.migrate_guest(g, t, online, lambda err: _err(self, "Migration failed", err))

    def _destroy(self, g):
        typed, ok = QInputDialog.getText(
            self, f"Destroy {g.name}?",
            f"This permanently deletes {g.kind_label} {g.vmid} and its disks (and removes it from backup jobs).\n"
            f"Type its ID ({g.vmid}) to confirm:")
        if ok and typed.strip() == str(g.vmid):
            self.session.destroy_guest(g, lambda err: _err(self, "Destroy failed", err))


class ProxmoxVMsPage(_GuestsPage):
    GUEST_TYPE = "qemu"
    EMPTY = "No virtual machines on this cluster."


class ProxmoxContainersPage(_GuestsPage):
    GUEST_TYPE = "lxc"
    EMPTY = "No LXC containers on this cluster."


# ---------------------------------------------------------------------------
# Hardware
# ---------------------------------------------------------------------------

class ProxmoxHardwarePage(SessionPage):
    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        root = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        root.addWidget(scroll)
        inner = QWidget()
        scroll.setWidget(inner)
        self.lay = QVBoxLayout(inner)
        self.start_polling(30000)
        self._refresh()

    def _tick(self):
        self.session.refresh_hardware()

    def _on_updated(self, topic):
        if topic in ("hardware", "poll"):
            self._refresh()

    def _card(self, title, rows) -> Card:
        c = Card(title)
        for k, v in rows:
            lbl = QLabel(f"<span style='color:gray'>{k}</span>&nbsp;&nbsp;{v}")
            lbl.setTextFormat(Qt.RichText)
            lbl.setWordWrap(True)
            c.add(lbl)
        return c

    def _refresh(self):
        while self.lay.count():
            it = self.lay.takeAt(0)
            if it.widget():
                it.widget().setParent(None)
        s = self.session
        st = s.node_status or {}
        ci = st.get("cpuinfo") or {}
        la = st.get("loadavg") or []
        mem, swap, root = st.get("memory") or {}, st.get("swap") or {}, st.get("rootfs") or {}
        boot = st.get("boot-info") or {}
        row1 = QHBoxLayout()
        row1.addWidget(self._card("Processor", [
            ("Model", ci.get("model", "–")), ("Sockets", ci.get("sockets", "–")),
            ("Cores / threads", f"{ci.get('cores', '–')} cores · {ci.get('cpus', '–')} threads"),
            ("Clock", f"{float(ci.get('mhz', 0)):.0f} MHz" if ci.get("mhz") else "–"),
            ("Load average", " / ".join(str(x) for x in la) if la else "–"),
            ("I/O wait", f"{st.get('wait', 0) * 100:.1f}%" if st.get("wait") is not None else "–"),
            ("Flags", ci.get("flags", "")[:140] + ("…" if len(ci.get("flags", "")) > 140 else ""))]))
        row1.addWidget(self._card("System", [
            ("Proxmox VE", st.get("pveversion", s.pve_version or "–")), ("Kernel", st.get("current-kernel", {}).get("release", st.get("kversion", "–"))
                                                                        if isinstance(st.get("current-kernel"), dict) else st.get("kversion", "–")),
            ("Boot mode", f"{boot.get('mode', '–')}" + (" · Secure Boot" if boot.get("secureboot") else "")),
            ("Uptime", Fmt.uptime(st.get("uptime"))), ("Node", s.node),
            ("Memory", f"{Fmt.bytes(mem.get('used'))} of {Fmt.bytes(mem.get('total'))}" if mem else "–"),
            ("Swap", f"{Fmt.bytes(swap.get('used'))} of {Fmt.bytes(swap.get('total'))}" if swap.get("total") else "none"),
            ("Root FS", f"{Fmt.bytes(root.get('used'))} of {Fmt.bytes(root.get('total'))}" if root else "–"),
            ("KSM sharing", Fmt.bytes((st.get("ksm") or {}).get("shared")) if st.get("ksm") else "–")]))
        w1 = QWidget()
        w1.setLayout(row1)
        self.lay.addWidget(w1)

        if s.sensors:
            temps = [x for x in s.sensors if x.type == "Temperature"]
            fans = [x for x in s.sensors if x.type == "Fan"]
            rows = [(x.name, x.formatted) for x in (temps + fans)[:40]]
            self.lay.addWidget(self._card("Temperatures & fans (via SSH)", rows or [("", "No sensors reported")]))
        elif not s.machine.sshEnabled:
            self.lay.addWidget(self._card("Temperatures & fans", [("", "Enable SSH in this machine's Edit sheet to read "
                                                                   "hwmon temperatures, fans and per-core clocks "
                                                                   "(the Proxmox API doesn't expose them).")]))
        if s.cpu_info is not None and getattr(s.cpu_info, "governor", ""):
            i = s.cpu_info
            self.lay.addWidget(self._card("CPU frequency scaling (via SSH)", [
                ("Governor", i.governor), ("Driver", i.scaling_driver), ("Energy preference", i.epp or "–"),
                ("Average clock", Fmt.mhz(i.curMHz)), ("Boost", "on" if i.boost else ("off" if i.boost is False else "–")),
                ("Package temperature", Fmt.temp(i.temp))]))

        dc = Card("Disks")
        if not s.disks:
            dc.add(QLabel("No disk information (needs Sys.Audit on /nodes)."))
        for d in s.disks:
            row = QWidget()
            h = QHBoxLayout(row)
            h.setContentsMargins(0, 0, 0, 0)
            ok = str(d["health"]).upper() in ("PASSED", "OK")
            wear = f" · {d['wearout']:.0f}% life left" if isinstance(d.get("wearout"), (int, float)) else ""
            lbl = QLabel(f"<b>{d['dev']}</b> {d['vendor']} {d['model']} · {Fmt.bytes(d['size'])} · {str(d['type']).upper()}"
                         f"{wear}<br><span style='color:gray'>SN {d['serial'] or '–'} · used by: {d['used'] or 'unused'}</span>")
            lbl.setTextFormat(Qt.RichText)
            health = QLabel(str(d["health"]))
            health.setStyleSheet(f"color: {'green' if ok else ('gray' if d['health'] == 'UNKNOWN' else 'red')};")
            smart = QPushButton("SMART…")
            smart.clicked.connect(lambda _, dev=d["dev"]: s.disk_smart(dev, lambda t, dev=dev: show_text(self, f"SMART — {dev}", t)))
            h.addWidget(lbl, 1)
            h.addWidget(health)
            h.addWidget(smart)
            dc.add(row)
        self.lay.addWidget(dc)

        pc = Card("PCI devices")
        for p in s.pci:
            grp = p.get("iommugroup", -1)
            pc.add(QLabel(f"{p.get('id', '')}  {p.get('vendor_name', '')} — {p.get('device_name', '')}"
                          + (f"  · IOMMU group {grp}" if grp not in (-1, None) else "")))
        if not s.pci:
            pc.add(QLabel("None reported."))
        self.lay.addWidget(pc)
        uc = Card("USB devices")
        for u in s.usb:
            uc.add(QLabel(f"{u.get('busnum', '')}-{u.get('devnum', '')}  {u.get('manufacturer', '')} {u.get('product', '')}  "
                          f"({u.get('vendid', '')}:{u.get('prodid', '')})"))
        if not s.usb:
            uc.add(QLabel("None reported."))
        self.lay.addWidget(uc)
        self.lay.addStretch(1)


# ---------------------------------------------------------------------------
# Tasks
# ---------------------------------------------------------------------------

class ProxmoxTasksPage(SessionPage):
    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.only_failed = QCheckBox("Only failed / running")
        self.only_failed.toggled.connect(self._refresh)
        self.stop_btn = QPushButton("Stop selected task")
        self.stop_btn.clicked.connect(self._stop)
        top.addWidget(self.only_failed)
        top.addStretch(1)
        top.addWidget(self.stop_btn)
        lay.addLayout(top)
        self.table = QTableWidget(0, 5)
        self.table.setHorizontalHeaderLabels(["Started", "Type", "ID", "User", "Status"])
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.cellDoubleClicked.connect(self._open)
        lay.addWidget(self.table, 1)
        hint = QLabel("Double-click a task to read its log.")
        hint.setStyleSheet("color: palette(mid);")
        lay.addWidget(hint)
        self._rows = []
        self.start_polling(5000)
        self._refresh()

    def _tick(self):
        self.session.refresh_tasks()

    def _on_updated(self, topic):
        if topic == "tasks":
            self._refresh()

    def _refresh(self):
        rows = [t for t in self.session.tasks if not self.only_failed.isChecked() or t["running"] or not t["ok"]]
        self._rows = rows
        self.table.setRowCount(len(rows))
        for i, t in enumerate(rows):
            vals = [_stamp(t["start"]), t["type"], t["id"], t["user"], "running…" if t["running"] else t["status"]]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c == 4 and not t["running"] and not t["ok"]:
                    it.setForeground(Qt.red)
                self.table.setItem(i, c, it)

    def _open(self, row, _col):
        if row < len(self._rows):
            t = self._rows[row]
            self.session.task_log(t["upid"], lambda text, t=t: show_text(self, f"{t['type']} {t['id']}", text))

    def _stop(self):
        r = self.table.currentRow()
        if 0 <= r < len(self._rows) and self._rows[r]["running"]:
            self.session.stop_task(self._rows[r]["upid"])


# ---------------------------------------------------------------------------
# Backups & storage content
# ---------------------------------------------------------------------------

CONTENT_FILTERS = [("Everything", ""), ("Backups", "backup"), ("ISO images", "iso"), ("Container templates", "vztmpl"),
                   ("Disk images", "images"), ("Container volumes", "rootdir"), ("Snippets", "snippets")]


class ProxmoxBackupsPage(SessionPage):
    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        lay = QVBoxLayout(self)
        top = QHBoxLayout()
        self.combo = QComboBox()
        for label, key in CONTENT_FILTERS:
            self.combo.addItem(label, key)
        self.combo.setCurrentIndex(1)
        self.combo.currentIndexChanged.connect(self._load)
        self.error = QLabel()
        self.error.setStyleSheet("color: orange;")
        top.addWidget(self.combo)
        top.addWidget(self.error, 1)
        lay.addLayout(top)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self.jobs = QLabel()
        self.jobs.setWordWrap(True)
        self.jobs.setStyleSheet("color: palette(mid);")
        lay.addWidget(self.jobs)
        self._load()

    def _load(self):
        self.session.refresh_content(self.combo.currentData())

    def _on_updated(self, topic):
        if topic == "content":
            self._refresh()

    def _refresh(self):
        s = self.session
        self.error.setText(s.content_error or "")
        with preserve_scroll(self.list):
            self.list.clear()
            if not s.content:
                self.list.addItem("Nothing here.")
            for v in s.content:
                w = QWidget()
                h = QHBoxLayout(w)
                h.setContentsMargins(4, 2, 4, 2)
                content = v.get("content", "")
                extra = f" · VM/CT {v['vmid']}" if v.get("vmid") else ""
                h.addWidget(QLabel(f"{v.get('volid', '')}\n{content} · {Fmt.bytes(v.get('size'))} · {_stamp(v.get('ctime'))}{extra}"), 1)
                if content == "backup":
                    rb = QPushButton("Restore…")
                    rb.clicked.connect(lambda _, vv=v: self._restore(vv))
                    h.addWidget(rb)
                db = QPushButton("Delete")
                db.clicked.connect(lambda _, vv=v: self._delete(vv))
                h.addWidget(db)
                _row_item(self.list, w)
        jobs = s.backup_jobs
        if jobs:
            self.jobs.setText("Scheduled backup jobs:  " + "   ·   ".join(
                f"{j.get('id', '')}: {j.get('schedule', '')} → {j.get('storage', '')} "
                f"({'all' if j.get('all') else j.get('vmid', '')}{'' if j.get('enabled', 1) else ', disabled'})" for j in jobs))
        else:
            self.jobs.setText("No scheduled backup jobs.")

    def _delete(self, v):
        if QMessageBox.warning(self, "Delete this volume?", f"{v.get('volid')}\n\nThis can't be undone.",
                               QMessageBox.Ok | QMessageBox.Cancel) == QMessageBox.Ok:
            self.session.delete_volume(v["volid"], v["storage"], lambda err: (_err(self, "Delete failed", err), self._load()))

    def _restore(self, v):
        vmid, ok = QInputDialog.getInt(self, "Restore backup", "Restore to VM/CT ID (an existing ID is overwritten):",
                                       int(v.get("vmid") or 100), 100, 999999999)
        if not ok:
            return
        is_ct = "lxc" in v.get("volid", "")
        if QMessageBox.warning(self, f"Restore to {vmid}?",
                               f"Restoring {v['volid']} into ID {vmid} replaces that guest if it already exists.",
                               QMessageBox.Ok | QMessageBox.Cancel) == QMessageBox.Ok:
            self.session.restore_backup(v["volid"], vmid, "lxc" if is_ct else "qemu", "",
                                        lambda err: _err(self, "Restore failed", err))


# ---------------------------------------------------------------------------
# Cluster / network / firewall / users / updates
# ---------------------------------------------------------------------------

class _ListPage(SessionPage):
    TOPIC = ""

    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        lay = QVBoxLayout(self)
        self.header = QLabel()
        self.header.setWordWrap(True)
        lay.addWidget(self.header)
        self.list = QListWidget()
        lay.addWidget(self.list, 1)
        self.start_polling(15000)

    def _on_updated(self, topic):
        if topic == self.TOPIC:
            self._refresh()

    def _fill(self, lines: list[str], empty: str):
        with preserve_scroll(self.list):
            self.list.clear()
            if not lines:
                self.list.addItem(empty)
            for l in lines:
                self.list.addItem(l)


class ProxmoxClusterPage(_ListPage):
    TOPIC = "cluster"

    def _tick(self):
        self.session.refresh_cluster()

    def _refresh(self):
        s = self.session
        cl = next((x for x in s.cluster_status if x.get("type") == "cluster"), None)
        self.header.setText((f"Cluster “{cl.get('name')}” · {cl.get('nodes')} node(s) · "
                             + ("quorate" if cl.get("quorate") else "NO QUORUM")) if cl else "Standalone node (no cluster configured).")
        lines = ["— Nodes —"]
        for n in sorted(s.nodes, key=lambda n: n.get("node", "")):
            on = n.get("status") == "online"
            cpu = f"CPU {n.get('cpu', 0) * 100:.0f}%" if on else ""
            mem = f"RAM {Fmt.bytes(n.get('mem'))}/{Fmt.bytes(n.get('maxmem'))}" if on else ""
            lines.append(f"{'●' if on else '○'} {n.get('node')}  {n.get('status')}  {cpu}  {mem}  "
                         f"{'up ' + Fmt.uptime(n.get('uptime')) if on else ''}".rstrip())
        if s.ha_resources:
            lines.append("— High availability —")
            lines += [f"{r.get('sid')}  state={r.get('state', '')}  group={r.get('group', '–')}  max_restart={r.get('max_restart', '–')}"
                      for r in s.ha_resources]
        if s.pools:
            lines.append("— Resource pools —")
            lines += [f"{p.get('pool')}" for p in s.pools]
        if s.ceph_status:
            c = s.ceph_status
            lines.append("— Ceph —")
            lines.append(f"health: {(c.get('health') or {}).get('status', '?')}")
            pg = c.get("pgmap") or {}
            if pg:
                lines.append(f"data {Fmt.bytes(pg.get('bytes_used'))} used of {Fmt.bytes(pg.get('bytes_total'))} · "
                             f"{pg.get('num_pgs', '?')} PGs")
        self._fill(lines, "No data.")


class ProxmoxNetworkPage(_ListPage):
    TOPIC = "network"

    def _tick(self):
        self.session.refresh_network()

    def _refresh(self):
        lines = []
        for n in sorted(self.session.networks, key=lambda n: n.get("iface", "")):
            addr = n.get("cidr") or n.get("address") or ""
            bits = [n.get("type", ""), addr, f"gw {n['gateway']}" if n.get("gateway") else "",
                    f"ports {n['bridge_ports']}" if n.get("bridge_ports") else "",
                    f"slaves {n['slaves']}" if n.get("slaves") else "", f"VLAN-aware" if n.get("bridge_vlan_aware") else "",
                    n.get("comments", "").strip()]
            lines.append(("● " if n.get("active") else "○ ") + f"{n.get('iface')}  —  " + " · ".join(b for b in bits if b))
        self.header.setText(f"Network interfaces of node {self.session.node} (read-only).")
        self._fill(lines, "No interfaces reported.")


class ProxmoxFirewallPage(_ListPage):
    TOPIC = "firewall"

    def _tick(self):
        self.session.refresh_firewall()

    def _refresh(self):
        o = self.session.fw_options
        self.header.setText("Datacenter firewall: " + ("ENABLED" if o.get("enable") else "disabled")
                            + f" · input policy {o.get('policy_in', 'DROP')} · output policy {o.get('policy_out', 'ACCEPT')}")
        lines = []
        for r in self.session.fw_rules:
            lines.append(f"[{r.get('scope')}] {'✓' if r.get('enable') else '✗'} {r.get('type', '')} {r.get('action', '')}  "
                         f"{r.get('proto', '')} {r.get('source', '')} → {r.get('dest', '')} {r.get('dport', '')}  {r.get('comment', '')}")
        self._fill(lines, "No firewall rules.")


class ProxmoxUsersPage(_ListPage):
    TOPIC = "access"

    def _tick(self):
        self.session.refresh_access()

    def _refresh(self):
        s = self.session
        self.header.setText(f"{len(s.pve_users)} user(s) · {len(s.pve_groups)} group(s) · {len(s.pve_roles)} role(s)")
        lines = ["— Users —"]
        for u in s.pve_users:
            exp = u.get("expire") or 0
            lines.append(f"{'●' if u.get('enable', 1) else '○'} {u.get('userid')}  {u.get('email', '')}  "
                         f"groups: {u.get('groups', '–') or '–'}" + (f"  expires {_stamp(exp)}" if exp else "")
                         + ("  [2FA]" if u.get("keys") else ""))
        lines.append("— Groups —")
        lines += [f"{g.get('groupid')}  {g.get('comment', '')}" for g in s.pve_groups]
        lines.append("— Roles —")
        lines += [f"{r.get('roleid')}  {r.get('privs', '')}"[:160] for r in s.pve_roles]
        self._fill(lines, "No data (needs User.Modify/Sys.Audit).")


class ProxmoxUpdatesPage(UpdatesPage):
    def __init__(self, session, parent=None):
        super().__init__(session, parent)
        row = self.layout().itemAt(0).layout()
        chk = QPushButton("Check for updates")
        chk.setToolTip("Runs apt update on the node (the Refresh button in the web UI).")
        chk.clicked.connect(session.check_for_updates)
        row.insertWidget(0, chk)
