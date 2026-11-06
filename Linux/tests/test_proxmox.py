import proxmox_session as ps
from core import Machine, MachineKind, NavItem, store

RESOURCES = [
    {"type": "qemu", "vmid": 100, "name": "haos", "node": "pve1", "status": "running", "cpu": 0.05, "maxcpu": 2,
     "mem": 2147483648, "maxmem": 4294967296, "maxdisk": 34359738368, "uptime": 90000, "tags": "ha;prod"},
    {"type": "lxc", "vmid": 200, "name": "pihole", "node": "pve1", "status": "stopped", "maxcpu": 1, "maxmem": 536870912},
    {"type": "storage", "storage": "local", "node": "pve1", "id": "storage/pve1/local"},
    {"type": "node", "node": "pve1", "status": "online"}, {"type": "pool", "poolid": "p"}]


def test_parse_resources_and_description():
    r = ps.parse_resources(RESOURCES)
    assert [g.vmid for g in r["guests"]] == [100, 200] and r["guests"][0].is_running
    assert r["guests"][1].type == "lxc" and not r["guests"][1].is_running
    assert len(r["storages"]) == 1 and len(r["nodes"]) == 1
    d = ps.vm_description(r["guests"][0])
    assert "running" in d and "2 vCPU" in d and "tags: ha;prod" in d


def test_storage_items_flag_inactive():
    items = ps.storage_items([{"storage": "local", "type": "dir", "total": 100, "used": 40, "active": 1, "content": "iso,backup"},
                              {"storage": "nfs", "type": "nfs", "total": 0, "used": 0, "active": 0, "shared": 1}])
    assert items[0].used_fraction == 0.4 and items[0].healthy
    assert not items[1].healthy and items[1].statusText == "inactive"


def test_tasks_disks_smart_apt_rrd():
    t = ps.parse_tasks([{"upid": "UPID:a", "type": "qmstart", "id": "100", "user": "root@pam", "starttime": 10, "endtime": 12, "status": "OK"},
                        {"upid": "UPID:b", "type": "vzdump", "starttime": 20, "status": "ERROR: boom", "endtime": 25},
                        {"upid": "UPID:c", "type": "qmigrate", "starttime": 30}])
    assert [x["upid"] for x in t] == ["UPID:c", "UPID:b", "UPID:a"]
    assert t[0]["running"] and not t[1]["ok"] and t[2]["ok"]
    d = ps.parse_disks([{"devpath": "/dev/sda", "model": "WD", "size": 1000, "type": "hdd", "health": "PASSED", "wearout": "N/A"}])
    assert d[0]["dev"] == "/dev/sda"
    assert "Health: PASSED" in ps.parse_smart({"health": "PASSED", "attributes": [{"id": 5, "name": "Reallocated", "raw": "0"}]})
    u = ps.parse_apt([{"Package": "pve-manager", "Version": "9.0.1", "Origin": "Proxmox"}, {"Package": "openssl", "Version": "3", "Origin": "Debian-Security"}])
    assert not u[0].isSecurity and u[1].isSecurity
    assert ps.last_rrd([{"netin": 1, "netout": 2}, {"netin": None}, {}], "netin", "netout") == {"netin": 1, "netout": 2}


def test_client_auth_headers():
    from proxmox_client import ProxmoxClient
    c = ProxmoxClient("h", 8006, "root@pam!tok", "uuid")
    assert c._headers(False) == {"Authorization": "PVEAPIToken=root@pam!tok=uuid"}


def test_kind_nav_and_session():
    k = MachineKind.proxmox
    assert k.default_port == 8006 and not k.is_posix_shell and k.label == "Proxmox VE"
    assert {NavItem.vms, NavItem.containers, NavItem.hardware_info, NavItem.tasks, NavItem.backups, NavItem.cluster,
            NavItem.firewall} <= set(k.nav_items)
    from machine_session import make_session
    s = make_session(Machine(kind=k, host="h", user="root@pam!t"))
    assert isinstance(s, ps.ProxmoxSession)
    assert NavItem.console not in s.nav_items and NavItem.sensors not in s.nav_items
    s.machine.sshEnabled = True
    assert NavItem.console in s.nav_items and NavItem.sensors in s.nav_items
    assert s.console_url(ps.parse_resources(RESOURCES)["guests"][0]).endswith("console=kvm&novnc=1&vmid=100&node=pve1")


def test_pages_offscreen():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from machine_session import make_session
    import pages_proxmox as pp
    s = make_session(Machine(kind=MachineKind.proxmox, host="h", user="root@pam!t"))
    s.node = "pve1"
    s.nodes = [{"node": "pve1", "status": "online", "cpu": 0.1, "mem": 1, "maxmem": 2, "uptime": 5},
               {"node": "pve2", "status": "online"}]
    s.guests = ps.parse_resources(RESOURCES)["guests"]
    s.node_status = {"cpuinfo": {"model": "EPYC", "cpus": 16, "cores": 8, "sockets": 1, "mhz": "3000"}, "loadavg": ["0.1", "0.2", "0.3"],
                     "memory": {"used": 1, "total": 2}, "uptime": 100}
    s.disks = ps.parse_disks([{"devpath": "/dev/sda", "model": "WD", "size": 1000, "type": "hdd", "health": "PASSED"}])
    s.tasks = ps.parse_tasks([{"upid": "UPID:a", "type": "qmstart", "starttime": 10, "endtime": 12, "status": "OK"}])
    s.content = [{"volid": "local:backup/vzdump-qemu-100.vma.zst", "content": "backup", "size": 5, "ctime": 10, "vmid": 100, "storage": "local"}]
    s.networks = [{"iface": "vmbr0", "type": "bridge", "active": 1, "cidr": "10.0.0.2/24", "bridge_ports": "eno1"}]
    for cls in (pp.ProxmoxVMsPage, pp.ProxmoxContainersPage, pp.ProxmoxHardwarePage, pp.ProxmoxTasksPage,
                pp.ProxmoxBackupsPage, pp.ProxmoxClusterPage, pp.ProxmoxNetworkPage, pp.ProxmoxFirewallPage,
                pp.ProxmoxUsersPage, pp.ProxmoxUpdatesPage):
        p = cls(s)
        p._refresh()
        p.deleteLater()


def test_alerts():
    from machine_session import make_session
    s = make_session(Machine(kind=MachineKind.proxmox, host="h", user="u"))
    s.nodes = [{"node": "pve2", "status": "offline"}]
    s.quorate = False
    s.disks = ps.parse_disks([{"devpath": "/dev/sdb", "health": "FAILED", "model": "x"}])
    s._build_alerts()
    ids = {a.id for a in s.extra_alerts}
    assert {"node-pve2", "quorum", "disk-/dev/sdb"} <= ids


def test_session_thread_runs_and_polls_fake_failure():
    """Regression: a helper named _run once shadowed MachineSession._run (the worker loop)."""
    from machine_session import MachineSession
    assert ps.ProxmoxSession._run is MachineSession._run


def test_failed_task_alert_clears_after_later_success_and_ignores_console():
    mk = lambda typ, start, status, vid="": dict(type=typ, id=vid, start=start, end=start + 1, ok=status == "OK", running=False)
    tasks = [mk("aptupdate", 100, "ERROR"), mk("aptupdate", 200, "OK"), mk("vncproxy", 150, "ERROR", "100"),
             mk("vzdump", 120, "ERROR", "101"), mk("vzdump", 130, "ERROR", "102"), mk("vzdump", 140, "OK", "102")]
    got = ps.failing_tasks(tasks, 0)
    assert [(t["type"], t["id"]) for t in got] == [("vzdump", "101")]


def test_refresh_is_deferred_while_a_popup_is_open(monkeypatch):
    from PySide6.QtWidgets import QApplication, QWidget
    QApplication.instance() or QApplication([])
    from machine_session import make_session
    from page_base import SessionPage
    s = make_session(Machine(kind=MachineKind.proxmox, host="h", user="u"))
    seen = []

    class P(SessionPage):
        def _on_updated(self, topic):
            seen.append(topic)

    p = P(s)
    popup = QWidget()
    monkeypatch.setattr(QApplication, "activePopupWidget", staticmethod(lambda: popup))
    s.updated.emit("guests")
    assert seen == [] and p._deferred == ["guests"]
    monkeypatch.setattr(QApplication, "activePopupWidget", staticmethod(lambda: None))
    p._flush_deferred()
    assert seen == ["guests"]


def test_preserve_scroll_keeps_selected_row():
    from PySide6.QtWidgets import QApplication, QListWidget
    QApplication.instance() or QApplication([])
    from widgets_common import preserve_scroll
    lw = QListWidget()
    lw.addItems(["a", "b", "c"])
    lw.setCurrentRow(2)
    with preserve_scroll(lw):
        lw.clear()
        lw.addItems(["a", "b", "c"])
    assert lw.currentRow() == 2
