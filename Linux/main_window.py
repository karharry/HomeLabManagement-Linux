"""Main window: sidebar (All Machines + per-machine nav) and detail pane. Mirrors App/ContentView.swift."""
from __future__ import annotations

import json
import uuid
from typing import Optional

from PySide6.QtCore import Qt, QUrl
from PySide6.QtWidgets import (QMainWindow, QWidget, QVBoxLayout, QHBoxLayout, QSplitter, QTreeWidget,
                                 QTreeWidgetItem, QStackedWidget, QToolBar, QPushButton, QLabel,
                                 QMessageBox, QMenu, QApplication, QFileDialog)
from PySide6.QtGui import QAction, QActionGroup, QColor, QDesktopServices

from core import Machine, NavItem, MachineKind, NAV_GROUP_OF
from app_model import AppModel
from overview_page import OverviewPage
from pages_updates import AvailableUpdatesPage
import updates_overview
from machine_editor import MachineEditor
import remote_desktop
import wol
from update_check import UpdateCheck
import theme

from pages_core import HistoryPage, DashboardPage, StoragePage, ProcessesPage, ServicesPage, AlertsPage
from pages_shared_extra import ConsolePage, UsersPage, LogsPage, UpdatesPage
from pages_truenas import TrueNASAppsPage, TrueNASVMsPage, ContainersPage, TrueNASContainersPage
from pages_truenas_extra import (TrueNASDatasetsPage, TrueNASSharesPage, TrueNASNetworkPage,
                                   TrueNASDataProtectionPage, TrueNASUpdatesPage, TrueNASUsersPage)
from pages_truenas_vpn import TrueNASVPNPage
from pages_truenas_fan import TrueNASFanPage
from pages_linux_extra import PiholePage, PiKVMPage, TailscalePage, LinuxVMsPage
from pages_linux_tasks import RaspberryPiPage, LinuxScheduledTasksPage
from pages_windows import WindowsCPUPage, WindowsGPUPage, WindowsSensorsPage
from pages_gaming import GamingCPUPage, GamingGPUPage
from pages_windows_extra import (WindowsStartupPage, WindowsScheduledTasksPage, WindowsSoftwarePage,
                                   WindowsUpdatesPage, WindowsEventLogPage)
from pages_mac import MacPowerPage
from pages_mac_extra import MacStartupPage, MacSoftwarePage
from pages_vpn import VPNPage
from pages_opnsense import OPNsenseNetworkPage, OPNsenseDHCPPage, OPNsenseStaticHostsPage
from pages_linux_extra import LocalDNSPage
from pages_proxmox import (ProxmoxVMsPage, ProxmoxContainersPage, ProxmoxHardwarePage, ProxmoxTasksPage,
                            ProxmoxBackupsPage, ProxmoxClusterPage, ProxmoxNetworkPage, ProxmoxFirewallPage,
                            ProxmoxUsersPage, ProxmoxUpdatesPage)

ROLE_KIND = Qt.UserRole
ROLE_MACHINE_ID = Qt.UserRole + 1
ROLE_NAV = Qt.UserRole + 2


def build_page(nav: NavItem, session) -> QWidget:
    kind = session.kind
    if nav == NavItem.dashboard:
        return DashboardPage(session)
    if nav == NavItem.history:
        return HistoryPage(session)
    if nav == NavItem.storage:
        return StoragePage(session)
    if nav == NavItem.processes:
        return ProcessesPage(session)
    if nav == NavItem.services:
        return ServicesPage(session)
    if nav == NavItem.alerts:
        return AlertsPage(session)
    if nav == NavItem.apps:
        return TrueNASAppsPage(session)
    if nav == NavItem.vms:
        if kind == MachineKind.proxmox:
            return ProxmoxVMsPage(session)
        return TrueNASVMsPage(session) if kind == MachineKind.truenas else LinuxVMsPage(session)
    if nav == NavItem.containers:
        if kind == MachineKind.proxmox:
            return ProxmoxContainersPage(session)
        return TrueNASContainersPage(session) if kind == MachineKind.truenas else ContainersPage(session)
    if nav == NavItem.fan:
        return TrueNASFanPage(session)
    if nav == NavItem.pihole:
        return PiholePage(session)
    if nav == NavItem.pikvm:
        return PiKVMPage(session)
    if nav == NavItem.tailscale:
        return TailscalePage(session)
    if nav == NavItem.cpu:
        return GamingCPUPage(session) if kind == MachineKind.bazzite else WindowsCPUPage(session)
    if nav == NavItem.gpu:
        return GamingGPUPage(session) if kind == MachineKind.bazzite else WindowsGPUPage(session)
    if nav == NavItem.sensors:
        return WindowsSensorsPage(session)
    if nav == NavItem.power:
        return MacPowerPage(session)
    if nav == NavItem.console:
        return ConsolePage(session)
    if nav == NavItem.users:
        if kind == MachineKind.proxmox:
            return ProxmoxUsersPage(session)
        return TrueNASUsersPage(session) if kind == MachineKind.truenas else UsersPage(session)
    if nav == NavItem.logs:
        return WindowsEventLogPage(session) if kind == MachineKind.windows else LogsPage(session)
    if nav == NavItem.updates:
        if kind == MachineKind.windows:
            return WindowsUpdatesPage(session)
        if kind == MachineKind.proxmox:
            return ProxmoxUpdatesPage(session)
        if kind == MachineKind.truenas:
            return TrueNASUpdatesPage(session)
        return UpdatesPage(session)
    if nav == NavItem.raspberry_pi:
        return RaspberryPiPage(session)
    if nav == NavItem.scheduled_tasks:
        return WindowsScheduledTasksPage(session) if kind == MachineKind.windows else LinuxScheduledTasksPage(session)
    if nav == NavItem.startup:
        return WindowsStartupPage(session) if kind == MachineKind.windows else MacStartupPage(session)
    if nav == NavItem.software:
        return WindowsSoftwarePage(session) if kind == MachineKind.windows else MacSoftwarePage(session)
    if nav == NavItem.datasets:
        return TrueNASDatasetsPage(session)
    if nav == NavItem.shares:
        return TrueNASSharesPage(session)
    if nav == NavItem.network:
        if kind == MachineKind.proxmox:
            return ProxmoxNetworkPage(session)
        return OPNsenseNetworkPage(session) if kind == MachineKind.opnsense else TrueNASNetworkPage(session)
    if nav == NavItem.data_protection:
        return TrueNASDataProtectionPage(session)
    if nav == NavItem.vpn:
        return TrueNASVPNPage(session) if kind == MachineKind.truenas else VPNPage(session)
    if nav == NavItem.dhcp_leases:
        return OPNsenseDHCPPage(session)
    if nav == NavItem.local_dns:
        return LocalDNSPage(session)
    if nav == NavItem.dnsmasq_hosts:
        return OPNsenseStaticHostsPage(session)
    if nav == NavItem.hardware_info:
        return ProxmoxHardwarePage(session)
    if nav == NavItem.tasks:
        return ProxmoxTasksPage(session)
    if nav == NavItem.backups:
        return ProxmoxBackupsPage(session)
    if nav == NavItem.cluster:
        return ProxmoxClusterPage(session)
    if nav == NavItem.firewall:
        return ProxmoxFirewallPage(session)
    return QLabel(f"Unimplemented page: {nav.value}")


class MainWindow(QMainWindow):
    def __init__(self, model: AppModel):
        super().__init__()
        self.model = model
        self.setWindowTitle("HomeLab Management")
        self.resize(1180, 760)
        self.tray = None
        self._tray_message_shown = False

        splitter = QSplitter(Qt.Horizontal)
        self.setCentralWidget(splitter)

        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.tree.setMinimumWidth(220)
        self.tree.setMaximumWidth(340)
        self.tree.itemClicked.connect(self._item_clicked)
        self.tree.itemExpanded.connect(lambda it: self._on_expanded_changed(it, True))
        self.tree.itemCollapsed.connect(lambda it: self._on_expanded_changed(it, False))
        self.tree.setContextMenuPolicy(Qt.CustomContextMenu)
        self.tree.customContextMenuRequested.connect(self._context_menu)
        splitter.addWidget(self.tree)

        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(0, 0, 0, 0)
        self.toolbar = QToolBar()
        right_lay.addWidget(self.toolbar)
        self.refresh_action = QAction("Refresh", self)
        self.refresh_action.triggered.connect(self._refresh_selected)
        self.toolbar.addAction(self.refresh_action)
        self.connect_action = QAction("Connect", self)
        self.connect_action.triggered.connect(self._connect_remote)
        self.toolbar.addAction(self.connect_action)
        self.connect_action.setVisible(False)

        self.stack = QStackedWidget()
        right_lay.addWidget(self.stack, 1)
        splitter.addWidget(right)
        splitter.setSizes([260, 920])

        self.overview = OverviewPage(model, self._open_machine, self._add_machine, self._edit_machine,
                                      self._remove_machine)
        self.stack.addWidget(self.overview)

        menu_bar = self.menuBar()
        file_menu = menu_bar.addMenu("File")
        file_menu.addAction("Add Machine…", self._add_machine)
        file_menu.addSeparator()
        file_menu.addAction("Export Machines…", self._export_machines)
        file_menu.addAction("Import Machines…", self._import_machines)
        file_menu.addSeparator()
        file_menu.addAction("Preferences…", self._show_preferences)
        appearance = menu_bar.addMenu("View")
        self._mode_actions = {}
        mode_group = QActionGroup(self)
        for mode, label in (("system", "System Mode"), ("light", "Light Mode"), ("dark", "Dark Mode")):
            act = appearance.addAction(label)
            act.setCheckable(True)
            mode_group.addAction(act)
            act.triggered.connect(lambda _=False, m=mode: theme.ThemeManager.instance().set_mode(m))
            self._mode_actions[mode] = act
        tm = theme.ThemeManager.instance()
        self._mode_actions[tm.mode].setChecked(True)
        tm.mode_changed.connect(lambda m: self._mode_actions[m].setChecked(True))
        file_menu.addAction("Check for Updates…", lambda: self.check_updates(True))
        file_menu.addSeparator()
        quit_action = file_menu.addAction("Quit", QApplication.quit)
        quit_action.setShortcut("Ctrl+Q")
        quit_action.setMenuRole(QAction.QuitRole)

        self._rebuilding = False
        self._all_expanded = True
        self._updates_expanded = False
        self._updates_mode: Optional[str] = None   # None, "all", or a machine id (Available Updates view)
        self._updates_page: Optional[QWidget] = None
        self._updates_item = None
        self._updates_children: dict = {}
        self._current_page: Optional[QWidget] = None
        self._current_machine_id: Optional[str] = None
        self._current_nav: Optional[NavItem] = None

        model.machines_changed.connect(self.rebuild_sidebar)
        model.selection_changed.connect(self._on_selection_changed)
        model.updates_changed.connect(self._refresh_update_badges)
        # Group headers in the sidebar bake in a theme color (setForeground isn't palette-driven
        # like the rest of the tree, which just inherits QApplication's palette automatically) —
        # rebuild on a theme change so they don't go stale when the OS light/dark setting flips.
        theme.ThemeManager.instance().changed.connect(self.rebuild_sidebar)
        self._connected_sessions: set[str] = set()

        self.rebuild_sidebar()
        if model.selected_id:
            self._show_machine(model.selected_id, NavItem.dashboard)
        else:
            self.stack.setCurrentWidget(self.overview)
            self.toolbar.setVisible(False)

    # -- sidebar --
    def rebuild_sidebar(self):
        self.tree.clear()
        all_item = QTreeWidgetItem(["All Machines"])
        all_item.setData(0, ROLE_KIND, "overview")
        sch = theme.current()
        all_item.setForeground(0, QColor(sch.machine))
        all_font = all_item.font(0)
        all_font.setBold(True)
        all_item.setFont(0, all_font)
        self.tree.addTopLevelItem(all_item)
        self._rebuilding = True
        for s in self.model.ordered_sessions:
            m_item = QTreeWidgetItem([self._machine_label(s)])
            m_item.setData(0, ROLE_KIND, "machine")
            m_item.setForeground(0, QColor(sch.machine))
            mf = m_item.font(0)
            mf.setBold(True)
            m_item.setFont(0, mf)
            m_item.setData(0, ROLE_MACHINE_ID, s.id)
            all_item.addChild(m_item)
            if s.id == self.model.selected_id:
                last_group = None
                for nav in s.nav_items:
                    group = NAV_GROUP_OF.get(nav)
                    if group is not None and group != last_group:
                        m_item.addChild(self._group_header(group))
                    last_group = group
                    nav_item = QTreeWidgetItem([self._nav_label(s, nav)])
                    nav_item.setData(0, ROLE_KIND, "nav")
                    nav_item.setForeground(0, QColor(sch.nav))
                    nav_item.setData(0, ROLE_MACHINE_ID, s.id)
                    nav_item.setData(0, ROLE_NAV, nav)
                    m_item.addChild(nav_item)
                m_item.setExpanded(True)
            # Connect once per session (new machines get sessions created after __init__); never
            # disconnect here, since open pages also subscribe to these same signals.
            if s.id not in self._connected_sessions:
                self._connected_sessions.add(s.id)
                s.updated.connect(lambda topic, sid=s.id: self._on_session_updated(sid, topic))
                s.action_error.connect(lambda msg, sid=s.id: self._on_action_error(sid, msg))
        # "All Machines" is a collapsible group holding every machine; Available Updates follows as its own group.
        all_item.setExpanded(self._all_expanded or self.model.selected_id is not None)
        self._build_updates_items(sch)
        if self.model.selected_id is None and self._updates_mode is None:
            self.tree.setCurrentItem(all_item)
        self._rebuilding = False

    def _on_expanded_changed(self, item, expanded: bool):
        if self._rebuilding:
            return
        kind = item.data(0, ROLE_KIND)
        if kind == "overview":
            self._all_expanded = expanded
        elif kind == "updates":
            self._updates_expanded = expanded

    # -- Available Updates (sidebar entry + one child per machine with its pending count) --
    def _updates_label(self) -> str:
        total = updates_overview.total_count(self.model.ordered_sessions)
        return "Available Updates" + (f"  ({total})" if total else "")

    def _updates_child_label(self, s) -> str:
        n = updates_overview.count_for(s)
        return f"{s.display_name}  ({n})" if n else s.display_name

    def _build_updates_items(self, sch):
        item = QTreeWidgetItem([self._updates_label()])
        item.setData(0, ROLE_KIND, "updates")
        item.setForeground(0, QColor(sch.machine))
        f = item.font(0)
        f.setBold(True)
        item.setFont(0, f)
        self.tree.addTopLevelItem(item)
        self._updates_item = item
        self._updates_children = {}
        for s in self.model.ordered_sessions:
            child = QTreeWidgetItem([self._updates_child_label(s)])
            child.setData(0, ROLE_KIND, "updatesmachine")
            child.setData(0, ROLE_MACHINE_ID, s.id)
            child.setForeground(0, QColor(sch.warning if updates_overview.count_for(s) else sch.nav))
            item.addChild(child)
            self._updates_children[s.id] = child
        item.setExpanded(self._updates_mode is not None or self._updates_expanded)
        if self._updates_mode is not None:
            self.tree.setCurrentItem(item if self._updates_mode == "all" else
                                     self._updates_children.get(self._updates_mode, item))

    def _refresh_update_badges(self):
        if self._updates_item is None:
            return
        sch = theme.current()
        self._updates_item.setText(0, self._updates_label())
        for s in self.model.ordered_sessions:
            child = self._updates_children.get(s.id)
            if child is not None:
                child.setText(0, self._updates_child_label(s))
                child.setForeground(0, QColor(sch.warning if updates_overview.count_for(s) else sch.nav))

    def _show_updates(self, machine_id: Optional[str] = None):
        self._updates_mode = machine_id or "all"
        if self.model.selected_id is not None:
            self.model.select(None)       # -> selection_changed -> _on_selection_changed renders the page
        else:
            self._on_selection_changed()

    def _render_updates(self):
        if self._updates_page is not None:
            self.stack.removeWidget(self._updates_page)
            self._updates_page.deleteLater()
        mode = self._updates_mode
        self._updates_page = AvailableUpdatesPage(self.model, None if mode == "all" else mode)
        self.stack.addWidget(self._updates_page)
        self.stack.setCurrentWidget(self._updates_page)
        self.setWindowTitle("HomeLab Management — Available Updates")
        self.toolbar.setVisible(False)

    def _machine_label(self, s) -> str:
        dot = {"connected": "\U0001f7e2", "connecting": "\U0001f7e1", "failed": "\U0001f534"}.get(s.state.kind, "⚪")
        return f"{dot} {s.display_name}"

    def _nav_label(self, s, nav: NavItem) -> str:
        nav = NavItem(nav)  # Qt item data hands back a plain str, not the enum
        if nav == NavItem.alerts and s.alerts:
            return f"{nav.value} ({len(s.alerts)})"
        return nav.value

    def _group_header(self, group: str) -> QTreeWidgetItem:
        """A non-interactive sidebar row labeling the group of nav items that follows it
        (Hardware/Software/Network/Data/System) — Dashboard and Alerts stay ungrouped."""
        item = QTreeWidgetItem([group.upper()])
        item.setData(0, ROLE_KIND, "navgroup")
        item.setFlags(Qt.ItemIsEnabled)  # not selectable, not clickable
        f = item.font(0)
        f.setBold(True)
        f.setPointSize(max(9, f.pointSize() - 1))
        item.setFont(0, f)
        item.setForeground(0, QColor(theme.current().group))
        return item

    def _item_clicked(self, item: QTreeWidgetItem, column: int):
        kind = item.data(0, ROLE_KIND)
        if kind == "overview":
            was = self._updates_mode
            self._updates_mode = None
            if self.model.selected_id is None and was is not None:
                self._on_selection_changed()   # selection didn't change, so re-render the overview ourselves
            else:
                self.model.select(None)
        elif kind == "updates":
            self._show_updates(None)
            item.setExpanded(True)
        elif kind == "updatesmachine":
            self._show_updates(item.data(0, ROLE_MACHINE_ID))
        elif kind == "machine":
            machine_id = item.data(0, ROLE_MACHINE_ID)
            self._updates_mode = None
            self.model.select(machine_id)
            item.setExpanded(True)
        elif kind == "nav":
            machine_id = item.data(0, ROLE_MACHINE_ID)
            nav = NavItem(item.data(0, ROLE_NAV))
            self._show_machine(machine_id, nav)

    def _context_menu(self, pos):
        item = self.tree.itemAt(pos)
        if item is None or item.data(0, ROLE_KIND) != "machine":
            return
        machine_id = item.data(0, ROLE_MACHINE_ID)
        session = self.model.sessions.get(machine_id)
        if not session:
            return
        menu = QMenu(self)
        menu.addAction("Edit…", lambda: self._edit_machine(session))
        proto = session.kind.remote_desktop_protocol
        if proto:
            label = "Connect via RDP" if proto == "rdp" else "Connect via Screen Sharing"
            menu.addAction(label, lambda: remote_desktop.connect(session.machine))
        if session.machine.web_url:
            menu.addAction("Open Web UI", lambda: QDesktopServices.openUrl(QUrl(session.machine.web_url)))
        if session.machine.mac:
            menu.addAction("Wake (Wake-on-LAN)", lambda: self._wake(session))
        menu.addSeparator()
        up_action = menu.addAction("Move Up", lambda: self._move(machine_id, True))
        up_action.setEnabled(self.model.can_move_up(machine_id))
        down_action = menu.addAction("Move Down", lambda: self._move(machine_id, False))
        down_action.setEnabled(self.model.can_move_down(machine_id))
        menu.addSeparator()
        menu.addAction("Remove", lambda: self._remove_machine(session))
        menu.exec(self.tree.viewport().mapToGlobal(pos))

    def _wake(self, session):
        try:
            wol.wake(session.machine.mac)
        except (ValueError, OSError) as e:
            QMessageBox.warning(self, "Wake-on-LAN failed", str(e))
            return
        self.statusBar().showMessage(f"Wake packet sent to {session.display_name}", 5000)

    def _move(self, machine_id, up: bool):
        if up:
            self.model.move_up(machine_id)
        else:
            self.model.move_down(machine_id)
        self.rebuild_sidebar()

    # -- selection / detail --
    def _on_selection_changed(self):
        if self.model.selected_id is not None:
            self._updates_mode = None      # picking a machine leaves the Available Updates view
        self.rebuild_sidebar()
        if self._updates_mode is not None:
            self._render_updates()
            return
        if self.model.selected_id:
            self._show_machine(self.model.selected_id, NavItem.dashboard)
        else:
            self.stack.setCurrentWidget(self.overview)
            self.toolbar.setVisible(False)

    def _show_machine(self, machine_id: str, nav: NavItem):
        session = self.model.sessions.get(machine_id)
        if session is None:
            return
        if self.model.selected_id != machine_id:
            self.model.select(machine_id)
            return  # selection_changed will re-enter with the right default nav

        if self._current_page is not None:
            self.stack.removeWidget(self._current_page)
            self._current_page.deleteLater()
            self._current_page = None

        page = build_page(nav, session)
        self._current_page = page
        self._current_machine_id = machine_id
        self._current_nav = nav
        self.stack.addWidget(page)
        self.stack.setCurrentWidget(page)
        self.setWindowTitle(f"HomeLab Management — {session.display_name}")
        self.toolbar.setVisible(True)

        proto = session.kind.remote_desktop_protocol
        self.connect_action.setVisible(proto is not None)
        self.connect_action.setText("Connect (RDP)" if proto == "rdp" else "Connect (Screen Sharing)")

    def _refresh_selected(self):
        if self._current_machine_id:
            session = self.model.sessions.get(self._current_machine_id)
            if session:
                session.start()

    def _connect_remote(self):
        if self._current_machine_id:
            session = self.model.sessions.get(self._current_machine_id)
            if session:
                remote_desktop.connect(session.machine)

    def _on_session_updated(self, machine_id: str, topic: str):
        if topic == "poll":
            holder = self.tree.topLevelItem(0)   # "All Machines"
            for i in range(holder.childCount() if holder is not None else 0):
                item = holder.child(i)
                if item.data(0, ROLE_MACHINE_ID) == machine_id:
                    session = self.model.sessions.get(machine_id)
                    if session:
                        item.setText(0, self._machine_label(session))
                        for ci in range(item.childCount()):
                            child = item.child(ci)
                            nav = child.data(0, ROLE_NAV)
                            if nav:
                                child.setText(0, self._nav_label(session, nav))
                    break

    def _on_action_error(self, machine_id: str, message: str):
        if machine_id == self._current_machine_id:
            QMessageBox.warning(self, "Action failed", message)

    # -- machine CRUD --
    def _open_machine(self, session):
        self.model.select(session.id)

    def check_updates(self, verbose: bool):
        """verbose: report "up to date"/errors too (menu click); otherwise only a found update shows (startup)."""
        self._update_check = UpdateCheck()
        def done(latest, url):
            if latest.startswith("!"):
                if verbose:
                    QMessageBox.warning(self, "Update check failed", latest[1:])
            elif latest:
                if QMessageBox.question(self, "Update available",
                                        f"Version {latest} is available. Open the download page?") == QMessageBox.Yes:
                    QDesktopServices.openUrl(QUrl(url))
            elif verbose:
                QMessageBox.information(self, "Up to date", "You're running the latest version.")
        self._update_check.result.connect(done)
        self._update_check.start()

    def _export_machines(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export machines", "homelab-machines.json", "JSON (*.json)")
        if path:
            with open(path, "w", encoding="utf-8") as f:
                json.dump({"machines": [m.to_dict() for m in self.model.machines]}, f, indent=2)
            QMessageBox.information(self, "Exported", "Saved without passwords or API secrets — "
                                    "re-enter those after importing on another computer.")

    def _import_machines(self):
        path, _ = QFileDialog.getOpenFileName(self, "Import machines", "", "JSON (*.json)")
        if not path:
            return
        try:
            with open(path, encoding="utf-8") as f:
                items = json.load(f)["machines"]
            machines = [Machine.from_dict(d) for d in items]
        except Exception as e:
            QMessageBox.warning(self, "Import failed", f"That doesn't look like an exported machine list: {e}")
            return
        existing = {m.id for m in self.model.machines}
        for m in machines:
            if m.id in existing:
                m.id = str(uuid.uuid4())  # never overwrite a machine (and its stored passwords) on import
            self.model.upsert(m)
        QMessageBox.information(self, "Imported", f"Added {len(machines)} machine(s). Edit each one to enter its password.")

    def _show_preferences(self):
        from settings_dialog import SettingsDialog
        SettingsDialog(self).exec()

    def _add_machine(self):
        dlg = MachineEditor(self.model, None, self)
        dlg.exec()
        self.overview.rebuild()
        self.rebuild_sidebar()

    def _edit_machine(self, session):
        dlg = MachineEditor(self.model, session.machine, self)
        dlg.exec()
        self.overview.rebuild()
        self.rebuild_sidebar()

    def hideEvent(self, event):
        self.model.set_window_hidden(True)
        super().hideEvent(event)

    def showEvent(self, event):
        self.model.set_window_hidden(False)
        super().showEvent(event)

    def closeEvent(self, event):
        if self.tray is not None:
            event.ignore()
            self.hide()
            if not self._tray_message_shown:
                self._tray_message_shown = True
                self.tray.showMessage("HomeLab Management", "Still running in the background — "
                                      "click the tray icon to reopen.", msecs=4000)
        else:
            event.accept()

    def _remove_machine(self, session):
        r = QMessageBox.warning(self, f"Remove {session.display_name}?",
                                 "This removes the machine and forgets its stored credentials.",
                                 QMessageBox.Ok | QMessageBox.Cancel)
        if r == QMessageBox.Ok:
            self.model.remove(session.id)
            self.overview.rebuild()
            self.rebuild_sidebar()
