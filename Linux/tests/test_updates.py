import updates_overview as uo
from linux_session import UpdateItem
from core import Machine, MachineKind


def U(name, ver="1", src="", sec=False):
    return UpdateItem(id=name, name=name, newVersion=ver, isSecurity=sec, source=src)


def test_categorize_across_kinds():
    assert uo.categorize(U("Bazzite OS image", src="rpm-ostree")) == uo.OS
    assert uo.categorize(U("macOS Sequoia 15.1", src="macOS")) == uo.OS
    assert uo.categorize(U("TrueNAS 25.10.2", src="TrueNAS")) == uo.OS
    assert uo.categorize(U("2024-11 Cumulative Update for Windows 11", src="Windows Update")) == uo.OS
    assert uo.categorize(U("org.mozilla.firefox", src="flatpak")) == uo.SOFTWARE
    assert uo.categorize(U("Mozilla Firefox", src="winget")) == uo.SOFTWARE
    assert uo.categorize(U("iterm2", src="Homebrew Cask")) == uo.SOFTWARE
    assert uo.categorize(U("openssl")) == uo.PACKAGES
    assert uo.categorize(U("wget", src="Homebrew")) == uo.PACKAGES


def test_rows_grouped_and_security_first():
    class S: updates = [U("zlib"), U("openssl", sec=True), U("app", src="flatpak"), U("os", src="rpm-ostree")]
    rows = uo.rows_for(S)
    assert [r.category for r in rows] == [uo.OS, uo.PACKAGES, uo.PACKAGES, uo.SOFTWARE]
    assert rows[1].name == "openssl" and rows[1].security
    assert uo.count_for(S) == 4 and uo.total_count([S, S]) == 8 and not uo.can_install(S)


def test_truenas_update_status_to_list():
    from machine_session import make_session
    s = make_session(Machine(kind=MachineKind.truenas, host="h"))
    s.update_status, s.update_version = "Update available", "25.10.3"
    s._sync_updates_list()
    assert [(u.name, u.source) for u in s.updates] == [("TrueNAS 25.10.3", "TrueNAS")] and s.updates_checked
    s.update_status = "Up to date"
    s._sync_updates_list()
    assert s.updates == []


def test_kind_install_flags():
    from machine_session import make_session
    assert make_session(Machine(kind=MachineKind.debian, host="h", user="u")).can_install_updates
    assert make_session(Machine(kind=MachineKind.bazzite, host="h", user="u")).can_install_updates
    assert make_session(Machine(kind=MachineKind.windows, host="h", user="u")).can_install_updates
    assert make_session(Machine(kind=MachineKind.opnsense, host="h", user="u")).can_install_updates
    p = make_session(Machine(kind=MachineKind.proxmox, host="h", user="u"))
    assert not p.can_install_updates
    p.machine.sshEnabled = True
    assert p.can_install_updates


def test_overview_page_and_sidebar_badges():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app_model import AppModel
    from main_window import MainWindow
    from pages_updates import AvailableUpdatesPage
    m = AppModel()
    a, b = Machine(kind=MachineKind.debian, name="Deb", host="h1", user="u"), Machine(kind=MachineKind.windows, name="Win", host="h2", user="u")
    m.upsert(a, secret="x")
    m.upsert(b, secret="x")
    for s in m.sessions.values():
        s.stop()
    sa, sb = m.sessions[a.id], m.sessions[b.id]
    sa.updates, sa.updates_checked = [U("openssl", sec=True), U("curl")], True
    sb.updates, sb.updates_checked = [U("KB5000", src="Windows Update")], True
    w = MainWindow(m)
    w.rebuild_sidebar()
    assert w._updates_item.text(0) == "Available Updates  (3)"
    assert w._updates_children[a.id].text(0) == "Deb  (2)" and w._updates_children[b.id].text(0) == "Win  (1)"
    w._show_updates(None)
    assert isinstance(w._updates_page, AvailableUpdatesPage) and m.selected_id is None
    w._show_updates(a.id)
    assert w._updates_page.machine_id == a.id
    sa.updates = []
    m.updates_changed.emit()
    assert w._updates_children[a.id].text(0) == "Deb" and w._updates_item.text(0) == "Available Updates  (1)"
    # picking a machine leaves the updates view
    m.select(b.id)
    assert w._updates_mode is None


def test_update_tick_checks_unchecked_online_machines(monkeypatch):
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app_model import AppModel
    from core import ConnectionState
    m = AppModel()
    a = Machine(kind=MachineKind.debian, name="Deb", host="h1", user="u")
    m.upsert(a, secret="x")
    s = m.sessions[a.id]
    s.stop()
    calls = []
    monkeypatch.setattr(s, "refresh_updates", lambda: calls.append(1))
    s.state = ConnectionState(ConnectionState.CONNECTED)
    m._update_tick()
    m._update_tick()          # already checking: not queued twice
    assert calls == [1] and a.id in m.checking_updates
    s.updated.emit("updates")
    assert a.id not in m.checking_updates


def test_mac_runner_adds_brew_path_and_everything_installs():
    from machine_session import make_session
    import macos_session as ms
    s = make_session(Machine(kind=MachineKind.macos, host="h", user="u"))
    s.updates = [U("macOS 27.3 Beta", src="macOS"), U("wget", src="Homebrew"), U("iterm2", src="Homebrew Cask")]
    assert uo.installable_count(s) == 3 and "restart" in s.update_warning()
    seen = []
    from ssh_runner import SSHRunner
    orig = SSHRunner.sh
    SSHRunner.sh = lambda self, script, st, *a, **k: seen.append(script) or ""
    try:
        ms._MacRunner().sh("brew outdated", None)
    finally:
        SSHRunner.sh = orig
    assert seen[0].startswith('export PATH="/opt/homebrew/bin') and seen[0].endswith("brew outdated")


def test_os_install_capability_flags_and_scripts_fit():
    from machine_session import make_session
    from ssh_runner import ps_command
    import windows_session as w
    for kind in (MachineKind.windows, MachineKind.truenas, MachineKind.opnsense, MachineKind.macos, MachineKind.debian):
        s = make_session(Machine(kind=kind, host="h", user="u"))
        assert s.can_install_updates and s.update_warning() != "" or kind == MachineKind.windows and s.update_warning()
    assert len(ps_command(w.WU_INSTALL_SCRIPT)) < 8000 and "schtasks /Create" in w.WU_INSTALL_SCRIPT
    d = make_session(Machine(kind=MachineKind.debian, host="h", user="u"))
    d.updates = [U("curl")]
    assert uo.installable_count(d) == 1


def test_brew_upgrade_gets_sudo_askpass_helper():
    import subprocess, os, tempfile
    import macos_session as ms
    script = ms.brew_upgrade_script("p'a ss$1")
    assert "SUDO_ASKPASS" in script and "trap" in script
    d = tempfile.mkdtemp()
    with open(d + "/brew", "w") as f:
        f.write('#!/bin/sh\necho "[$($SUDO_ASKPASS)]"\n')
    os.chmod(d + "/brew", 0o755)
    r = subprocess.run(["sh", "-c", script.replace("base64 -D", "base64 -d")], capture_output=True, text=True,
                       env={**os.environ, "PATH": d + ":" + os.environ["PATH"]})
    assert r.stdout.strip() == "[p'a ss$1]"


def test_sidebar_groups_machines_under_all_machines_and_keeps_collapse_state():
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from app_model import AppModel
    from main_window import MainWindow
    m = AppModel()
    a, b = Machine(kind=MachineKind.debian, name="Deb", host="h1", user="u"), Machine(kind=MachineKind.windows, name="Win", host="h2", user="u")
    m.upsert(a, secret="x")
    m.upsert(b, secret="x")
    for s in m.sessions.values():
        s.stop()
    w = MainWindow(m)
    w.rebuild_sidebar()
    tops = [w.tree.topLevelItem(i).text(0).split("  (")[0] for i in range(w.tree.topLevelItemCount())]
    assert tops == ["All Machines", "Available Updates"]
    allm = w.tree.topLevelItem(0)
    assert [allm.child(i).text(0).split(" ", 1)[-1] for i in range(allm.childCount())] == ["Deb", "Win"] or allm.childCount() == 2
    assert allm.isExpanded() and not w._updates_item.isExpanded()
    allm.setExpanded(False)          # user collapses the group; a rebuild must not reopen it
    m.select(None)
    w.rebuild_sidebar()
    assert not w.tree.topLevelItem(0).isExpanded()
    w._show_updates(None)
    assert w._updates_item.isExpanded()


def test_debian_check_refreshes_apt_lists_first_and_reports_failures():
    from machine_session import make_session
    s = make_session(Machine(kind=MachineKind.debian, host="h", user="u"))
    calls = []
    apt_list = ("vim-common/stable-security 2:9.1.1230-2+deb13u1 amd64 [upgradable from: 2:9.1]\n"
                "zlib1g/stable 1:1.3.dfsg+real-1 amd64 [upgradable from: 1:1.2]\n---RB---\nyes\n")

    def fake(script, st, sudo=False, merge=False, **k):
        calls.append((script, sudo))
        return "" if "apt-get update" in script else apt_list
    s._runner.sh = fake
    s.refresh_updates()
    s._queue.get_nowait()[0]()          # run the queued job on this thread
    assert "apt-get update" in calls[0][0] and calls[0][1] is True
    assert [u.name for u in s.updates] == ["vim-common", "zlib1g"] and s.reboot_required and s.updates_error is None
    # a failing refresh (no sudo / broken repo) is surfaced, but the cached list is still read
    s._runner.sh = lambda script, st, sudo=False, **k: ("E: The repository is not signed" if "apt-get update" in script else apt_list)
    s.refresh_updates()
    s._queue.get_nowait()[0]()
    assert s.updates_error and "not signed" in s.updates_error and len(s.updates) == 2


def test_arch_check_uses_throwaway_db_and_sudo():
    from machine_session import make_session
    from linux_session import ARCH_CHECK_SCRIPT
    assert "--dbpath" in ARCH_CHECK_SCRIPT and "-Sy" in ARCH_CHECK_SCRIPT and "trap" in ARCH_CHECK_SCRIPT
    s = make_session(Machine(kind=MachineKind.arch, host="h", user="u"))
    seen = []
    s._runner.sh = lambda script, st, sudo=False, **k: seen.append((script, sudo)) or "linux 6.1-1 -> 6.2-1\nopenssl 3.0-1 -> 3.1-1\n"
    s.refresh_updates()
    s._queue.get_nowait()[0]()
    assert seen[0][0] == ARCH_CHECK_SCRIPT and seen[0][1] is True and [u.name for u in s.updates] == ["linux", "openssl"]


def test_proxmox_check_runs_apt_update_before_reading(monkeypatch):
    from machine_session import make_session
    s = make_session(Machine(kind=MachineKind.proxmox, host="h", user="root@pam!t"))
    s.node = "pve1"
    order = []

    class C:
        def post(self, path, **k):
            order.append(("post", path)); return "UPID:pve1:x"
        def wait_task(self, node, upid, timeout=60, interval=1.5):
            order.append(("wait", upid)); return True, "OK"
        def get(self, path, **k):
            order.append(("get", path)); return [{"Package": "pve-manager", "Version": "9.1", "Origin": "Proxmox"}]
    s._c = C()
    s.refresh_updates()
    s._queue.get_nowait()[0]()
    assert [o[0] for o in order] == ["post", "wait", "get"] and [u.name for u in s.updates] == ["pve-manager"]
    assert s.updates_error is None
