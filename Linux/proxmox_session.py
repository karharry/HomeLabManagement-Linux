"""Manages a Proxmox VE node (or a whole cluster through any one node) over its REST API.

Everything comes from /api2/json: node status and hardware, VMs and containers (power actions,
snapshots, clone, migrate, backup, config), storage and its content, backups, tasks and their logs,
network, services, syslog, apt updates, cluster/HA/Ceph, firewall and users. Optional SSH (the same
Machine SSH fields TrueNAS uses) adds what the API can't: the console, `apt dist-upgrade`, and
hwmon temperatures/fans/CPU frequencies, reusing the Bazzite sensor collector.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Optional
from urllib.parse import quote

from core import Machine, MachineStore, ConnectionState, StorageItem, ServiceRow, AlertItem, Fmt, NavItem, sort_nav_items
from machine_session import MachineSession
from proxmox_client import ProxmoxClient, ProxmoxError
from ssh_runner import SSHRunner, SSHSettings


# ---------------------------------------------------------------------------
# Models + parsers (pure functions, unit-tested with sample API payloads)
# ---------------------------------------------------------------------------

def _f(v, default=None) -> Optional[float]:
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


@dataclass
class PVEGuest:
    vmid: int
    name: str
    type: str            # "qemu" | "lxc"
    node: str
    status: str          # running | stopped | paused | ...
    cpu: float = 0.0     # fraction of maxcpu, 0..1
    maxcpu: int = 0
    mem: float = 0.0
    maxmem: float = 0.0
    disk: float = 0.0
    maxdisk: float = 0.0
    netin: float = 0.0
    netout: float = 0.0
    uptime: int = 0
    template: bool = False
    tags: str = ""
    pool: str = ""
    lock: str = ""
    hastate: str = ""

    @property
    def is_running(self) -> bool:
        return self.status == "running"

    @property
    def kind_label(self) -> str:
        return "VM" if self.type == "qemu" else "CT"

    @property
    def id(self) -> str:
        return f"{self.type}/{self.vmid}"


def parse_resources(rows: list[dict]) -> dict:
    out = {"guests": [], "storages": [], "nodes": [], "pools": []}
    for r in rows or []:
        t = r.get("type")
        if t in ("qemu", "lxc"):
            out["guests"].append(PVEGuest(
                vmid=int(r.get("vmid", 0)), name=r.get("name") or f"{t}-{r.get('vmid')}", type=t,
                node=r.get("node", ""), status=r.get("status", "unknown"), cpu=_f(r.get("cpu"), 0.0),
                maxcpu=int(_f(r.get("maxcpu"), 0) or 0), mem=_f(r.get("mem"), 0.0), maxmem=_f(r.get("maxmem"), 0.0),
                disk=_f(r.get("disk"), 0.0), maxdisk=_f(r.get("maxdisk"), 0.0), netin=_f(r.get("netin"), 0.0),
                netout=_f(r.get("netout"), 0.0), uptime=int(_f(r.get("uptime"), 0) or 0),
                template=bool(r.get("template")), tags=r.get("tags", "") or "", pool=r.get("pool", "") or "",
                lock=r.get("lock", "") or "", hastate=r.get("hastate", "") or ""))
        elif t == "storage":
            out["storages"].append(r)
        elif t == "node":
            out["nodes"].append(r)
        elif t == "pool":
            out["pools"].append(r)
    out["guests"].sort(key=lambda g: g.vmid)
    return out


def storage_items(rows: list[dict]) -> list[StorageItem]:
    """/nodes/{n}/storage rows (or cluster storage resources) -> StorageItems; inactive pools are unhealthy."""
    items = []
    for r in rows or []:
        name = r.get("storage") or r.get("id", "").split("/")[-1]
        total = int(_f(r.get("total", r.get("maxdisk")), 0) or 0)
        used = int(_f(r.get("used", r.get("disk")), 0) or 0)
        active = r.get("active", 1 if r.get("status", "available") == "available" else 0)
        content = r.get("content", "")
        sub = " · ".join(x for x in [r.get("type", "") or r.get("plugintype", ""), content,
                                      "shared" if r.get("shared") else ""] if x)
        items.append(StorageItem(id=f"pve-{name}", title=name, size=total, used=used, subtitle=sub,
                                 healthy=bool(active) and bool(r.get("enabled", 1)),
                                 statusText="inactive" if not active else "ok"))
    return items


def parse_tasks(rows: list[dict]) -> list[dict]:
    out = []
    for r in rows or []:
        status = r.get("status", "")
        out.append(dict(upid=r.get("upid", ""), type=r.get("type", ""), id=str(r.get("id", "") or ""),
                        user=r.get("user", ""), node=r.get("node", ""), start=int(_f(r.get("starttime"), 0) or 0),
                        end=int(_f(r.get("endtime"), 0) or 0), status=status or ("running" if not r.get("endtime") else ""),
                        ok=status.upper().startswith("OK") or status == "",
                        running=not r.get("endtime")))
    out.sort(key=lambda t: -t["start"])
    return out


# Interactive console sessions: Proxmox logs a "failed" task whenever a console tab is closed or opened
# on a stopped guest, which says nothing about the node's health.
CONSOLE_TASKS = {"vncproxy", "vncshell", "termproxy", "spiceproxy", "spiceshell"}


def failing_tasks(tasks: list[dict], cutoff: float) -> list[dict]:
    """Failed tasks since `cutoff` whose type (per guest id) hasn't succeeded since — a later successful
    run (e.g. apt update after fixing the repositories) clears it. Console sessions are ignored."""
    latest: dict[tuple, dict] = {}
    for t in sorted(tasks, key=lambda t: t["start"]):  # oldest first, so the newest run wins
        if t["running"] or t["type"] in CONSOLE_TASKS:
            continue
        latest[(t["type"], t["id"])] = t
    return [t for t in latest.values() if not t["ok"] and t["end"] > cutoff]


def last_rrd(points: list[dict], *keys) -> dict:
    """Latest data point that has a value for each of keys (rrddata ends with empty future slots)."""
    out = {}
    for p in reversed(points or []):
        for k in keys:
            if k not in out and p.get(k) is not None:
                out[k] = p[k]
        if len(out) == len(keys):
            break
    return out


def parse_disks(rows: list[dict]) -> list[dict]:
    out = []
    for d in rows or []:
        out.append(dict(dev=d.get("devpath", ""), model=d.get("model", "") or "", serial=d.get("serial", "") or "",
                        size=_f(d.get("size"), 0.0), type=d.get("type", ""), health=d.get("health", "UNKNOWN"),
                        wearout=d.get("wearout"), vendor=(d.get("vendor") or "").strip(), rpm=d.get("rpm"),
                        used=d.get("used", ""), gpt=bool(d.get("gpt"))))
    out.sort(key=lambda d: d["dev"])
    return out


def parse_smart(data: dict) -> str:
    if not data:
        return "No SMART data returned."
    lines = [f"Health: {data.get('health', 'UNKNOWN')}"]
    if data.get("type") == "text":
        lines.append(data.get("text", ""))
    for a in data.get("attributes") or []:
        lines.append(f"{str(a.get('id', '')):>4}  {a.get('name', ''):<32} value={a.get('value', '')} "
                     f"worst={a.get('worst', '')} thresh={a.get('threshold', '')} raw={a.get('raw', '')}")
    return "\n".join(lines)


def parse_apt(rows: list[dict]):
    from linux_session import UpdateItem
    out = []
    for r in rows or []:
        origin = r.get("Origin", "")
        out.append(UpdateItem(id=r.get("Package", ""), name=r.get("Package", ""), newVersion=r.get("Version", ""),
                              isSecurity="security" in origin.lower() or "security" in (r.get("Section", "") or "").lower(),
                              source=origin or "Proxmox/Debian"))
    return out


def vm_description(g: PVEGuest) -> str:
    cpu = f"{g.cpu * 100:.0f}%" if g.is_running else "–"
    mem = f"{Fmt.bytes(g.mem)} / {Fmt.bytes(g.maxmem)}" if g.is_running else Fmt.bytes(g.maxmem)
    bits = [g.status, f"{g.maxcpu} vCPU", f"CPU {cpu}", f"RAM {mem}"]
    if g.maxdisk:
        bits.append(f"disk {Fmt.bytes(g.maxdisk)}")
    if g.is_running and g.uptime:
        bits.append("up " + Fmt.uptime(g.uptime))
    if g.tags:
        bits.append(f"tags: {g.tags}")
    return " · ".join(bits)


# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------

GUEST_ACTIONS = {"start", "shutdown", "stop", "reboot", "reset", "suspend", "resume"}


class ProxmoxSession(MachineSession):
    def __init__(self, machine: Machine):
        super().__init__(machine)
        self._c: Optional[ProxmoxClient] = None
        self._runner = SSHRunner()
        self.node = ""
        self.pve_version = ""
        self.nodes: list[dict] = []
        self.guests: list[PVEGuest] = []
        self.pools: list[dict] = []
        self.storage_rows: list[dict] = []
        self.node_status: dict = {}
        self.cluster_status: list[dict] = []
        self.quorate: Optional[bool] = None
        self.tasks: list[dict] = []
        self.disks: list[dict] = []
        self.pci: list[dict] = []
        self.usb: list[dict] = []
        self.networks: list[dict] = []
        self.content: list[dict] = []
        self.content_error: Optional[str] = None
        self.backup_jobs: list[dict] = []
        self.ha_resources: list[dict] = []
        self.ceph_status: Optional[dict] = None
        self.fw_options: dict = {}
        self.fw_rules: list[dict] = []
        self.pve_users: list[dict] = []
        self.pve_groups: list[dict] = []
        self.pve_roles: list[dict] = []
        self.updates: list = []
        self.updates_checked = False
        self.log_lines: list[str] = []
        self.sensors: list = []
        self.cpu_info = None
        self.lhm_http_working = None
        self.hw_error: Optional[str] = None
        self._poll_count = 0
        self._last_slow = 0.0
        self._prev_net: Optional[tuple] = None

    # -- plumbing --
    def update_warning(self) -> str:
        return ("Running guests keep running, but a new kernel/QEMU needs the node rebooted to take effect "
                "(plan around your VMs).")

    @property
    def can_install_updates(self) -> bool:
        return self.machine.sshEnabled

    @property
    def consoleIsAvailable(self) -> bool:
        return self.machine.sshEnabled

    @property
    def consoleUnavailableReason(self) -> str:
        return ("The console runs commands over SSH. Enable “SSH” for this machine in its Edit sheet "
                "(or use the Proxmox web console via Open Web UI).")

    @property
    def nav_items(self):
        items = set(self.machine.kind.nav_items)
        if self.machine.sshEnabled:
            items.add(NavItem.sensors)
            items.add(NavItem.console)
        else:
            items.discard(NavItem.sensors)
            items.discard(NavItem.console)
        return sort_nav_items(items)

    def _client(self) -> ProxmoxClient:
        if self._c is None:
            self._c = ProxmoxClient(self.machine.host, self.machine.port, self.machine.user,
                                    MachineStore.secret(self.machine.id), use_tls=self.machine.useTLS,
                                    allow_self_signed=self.machine.allowSelfSigned)
        return self._c

    def _ssh(self) -> SSHSettings:
        return SSHSettings(host=self.machine.host, port=self.machine.sshPort, user=self.machine.sshUser or "root",
                           password=MachineStore.ssh_password(self.machine.id), use_sudo=self.machine.sshSudo)

    def _close_backend(self):
        self._c = None
        self._runner.close()

    def _safe(self, fn, default=None):
        try:
            return fn()
        except ProxmoxError:
            raise
        except Exception:
            return default

    def _optional(self, path: str, default=None, **params):
        """GET that may legitimately fail (feature not installed / no privilege): returns default."""
        try:
            r = self._client().get(path, **params)
            return default if r is None else r
        except Exception:
            return default

    def _n(self, suffix: str) -> str:
        return f"nodes/{self.node}/{suffix}"

    # -- polling --
    def _poll(self) -> bool:
        if self.state.kind != ConnectionState.CONNECTED:
            self.state = ConnectionState(ConnectionState.CONNECTING)
        c = self._client()
        try:
            ver = c.get("version") or {}
            nodes = c.get("nodes") or []
        except ProxmoxError as e:
            self._c = None
            self.state = ConnectionState(ConnectionState.FAILED, str(e))
            return False
        self.pve_version = ver.get("version", "")
        self.nodes = nodes
        cs = self._optional("cluster/status", [])
        self.cluster_status = cs
        q = next((x for x in cs if x.get("type") == "cluster"), None)
        self.quorate = bool(q.get("quorate")) if q else None
        if not self.node or self.node not in [n.get("node") for n in nodes]:
            wanted = (self.machine.pveNode or "").strip()
            local = next((x.get("name") for x in cs if x.get("type") == "node" and x.get("local")), None)
            names = [n.get("node") for n in nodes]
            self.node = wanted if wanted in names else (local if local in names else (names[0] if names else ""))
        if not self.node:
            self.state = ConnectionState(ConnectionState.FAILED, "Proxmox reported no nodes.")
            return False
        try:
            st = c.get(self._n("status")) or {}
        except ProxmoxError as e:
            self.state = ConnectionState(ConnectionState.FAILED, str(e))
            return False
        self.node_status = st
        self.host_name = self.node
        kernel = (st.get("current-kernel") or {}).get("release") or (st.get("kversion", "").split(" ") + ["", ""])[1]
        self.host_os = f"Proxmox VE {self.pve_version}" + (f" · kernel {kernel}" if kernel else "")
        self.host_uptime = float(st.get("uptime") or 0)
        self.cpu_percent = min(100.0, max(0.0, (_f(st.get("cpu"), 0.0) or 0) * 100))
        self.push(self.cpu_history, self.cpu_percent)
        mem = st.get("memory") or {}
        self.mem_total, self.mem_used = _f(mem.get("total"), 0.0), _f(mem.get("used"), 0.0)
        self.push(self.mem_history, self.mem_used / self.mem_total * 100 if self.mem_total else None)

        res = parse_resources(self._optional("cluster/resources", []))
        self.guests = res["guests"]
        self.pools = res["pools"]
        sto_rows = self._optional(self._n("storage"), [])
        self.storage_rows = sto_rows
        items = storage_items(sto_rows)
        rootfs = st.get("rootfs") or {}
        if rootfs.get("total"):
            items.insert(0, StorageItem(id="pve-rootfs", title="Root filesystem", size=int(rootfs["total"]),
                                        used=int(rootfs.get("used", 0)), subtitle="/ (node system disk)"))
        self.storage = items

        pts = self._optional(self._n("rrddata"), [], timeframe="hour")
        rr = last_rrd(pts, "netin", "netout")
        self.net_rx_rate, self.net_tx_rate = _f(rr.get("netin")), _f(rr.get("netout"))

        svcs = self._optional(self._n("services"), [])
        self.services = sorted([ServiceRow(id=s.get("service", ""), name=s.get("service", ""),
                                           displayName=f"{s.get('name', s.get('service', ''))} — {s.get('desc', '')}".strip(" —"),
                                           state=s.get("state", ""), isRunning=s.get("state") == "running",
                                           startMode=s.get("active-state", ""))
                                for s in svcs], key=lambda r: r.name)
        self.services_loaded = True

        now = time.time()
        if now - self._last_slow > 60:
            self._last_slow = now
            self._slow_refresh()
        if self.machine.sshEnabled and self._poll_count % 3 == 0:
            self._collect_hw()
        self._poll_count += 1
        self._build_alerts()
        self.state = ConnectionState(ConnectionState.CONNECTED)
        self.last_refresh = time.time()
        return True

    def _slow_refresh(self):
        self.disks = parse_disks(self._optional(self._n("disks/list"), []))
        self.tasks = parse_tasks(self._optional(self._n("tasks"), [], limit=60))

    def _build_alerts(self):
        a: list[AlertItem] = []
        for n in self.nodes:
            if n.get("status") == "offline":
                a.append(AlertItem(f"node-{n.get('node')}", AlertItem.CRITICAL, f"Node offline: {n.get('node')}", ""))
        if self.quorate is False:
            a.append(AlertItem("quorum", AlertItem.CRITICAL, "Cluster has lost quorum", "VM management is blocked until quorum returns."))
        for s in self.services:
            if s.name in ("pveproxy", "pvedaemon", "pve-cluster", "pvestatd") and not s.isRunning:
                a.append(AlertItem(f"svc-{s.name}", AlertItem.CRITICAL, f"Service not running: {s.name}", ""))
        for d in self.disks:
            if str(d["health"]).upper() not in ("PASSED", "OK", "UNKNOWN"):
                a.append(AlertItem(f"disk-{d['dev']}", AlertItem.CRITICAL, f"Disk {d['dev']} health: {d['health']}",
                                   d["model"]))
            w = d.get("wearout")
            if isinstance(w, (int, float)) and w <= 10:
                a.append(AlertItem(f"wear-{d['dev']}", AlertItem.WARNING, f"Disk {d['dev']} has {w:.0f}% life left", d["model"]))
        cutoff = time.time() - 24 * 3600
        failed = failing_tasks(self.tasks, cutoff)
        if failed:
            a.append(AlertItem("tasks-failed", AlertItem.WARNING, f"{len(failed)} failed task(s) in the last 24 h",
                               ", ".join(sorted({t['type'] for t in failed}))))
        sec = [u for u in self.updates if u.isSecurity]
        if sec:
            a.append(AlertItem("updates-sec", AlertItem.INFO, f"{len(sec)} security update(s) available", ""))
        self.extra_alerts = a

    def _collect_hw(self):
        """hwmon temps/fans/CPU frequencies over SSH, reusing the Bazzite collector and parsers."""
        try:
            import gaming_session as gs
            text = self._runner.sh(gs.HW_SCRIPT, self._ssh())
            sec = gs._split_sections(text)
            if "CPUCAP" not in sec:
                self.hw_error = "Unexpected reply to the sensor script over SSH."
                return
            info, _ = gs.parse_cpu(sec)
            readings = gs.parse_hwmon(sec.get("HWMON", []))
            info.temp = gs.cpu_temperature(readings)
            self.cpu_info = info
            sensors = [s for s in (gs._sensor_from_hwmon(r) for r in readings) if s is not None]
            if info.temp is not None:
                from windows_session import HWSensor
                sensors.insert(0, HWSensor("CPU package", "Temperature", info.temp, "/cpu/package"))
            self.sensors = sensors
            self.hw_error = None
        except Exception as e:
            self.hw_error = f"SSH sensor read failed: {e}"

    # -- generic helpers for pages --
    def _guarded(self, fn, topic: str = "", after=None):
        def do():
            try:
                fn()
            except Exception as e:
                self.action_error_text = str(e)
                self.action_error.emit(str(e))
            if after:
                after()
        self.submit(do, topic)

    def _task_then_refresh(self, upid, wait: float = 45):
        if isinstance(upid, str) and upid.startswith("UPID:"):
            ok, ex = self._client().wait_task(self.node, upid, timeout=wait)
            if not ok:
                raise ProxmoxError(f"Task failed: {ex}")

    # -- guests --
    def guest_action(self, g: PVEGuest, action: str):
        if action not in GUEST_ACTIONS:
            return

        def do():
            u = self._client().post(f"nodes/{g.node}/{g.type}/{g.vmid}/status/{action}")
            if isinstance(u, str):
                ok, ex = self._client().wait_task(g.node, u, timeout=40)
                if not ok:
                    raise ProxmoxError(f"{action} failed for {g.name}: {ex}")
            self._refresh_guests()
        self.submit(do, "guests")

    def _refresh_guests(self):
        self.guests = parse_resources(self._optional("cluster/resources", []))["guests"]

    def refresh_guests(self):
        self.submit(self._refresh_guests, "guests")

    def guest_config(self, g: PVEGuest, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                cfg = self._client().get(f"nodes/{g.node}/{g.type}/{g.vmid}/config") or {}
                on_done("\n".join(f"{k}: {v}" for k, v in sorted(cfg.items())))
            except Exception as e:
                on_done(f"Couldn't read config: {e}")
        self.submit(do)

    def snapshots(self, g: PVEGuest, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                on_done(self._client().get(f"nodes/{g.node}/{g.type}/{g.vmid}/snapshot") or [], None)
            except Exception as e:
                on_done([], str(e))
        self.submit(do)

    def snapshot_action(self, g: PVEGuest, action: str, name: str, on_done, description: str = "", vmstate: bool = False):
        on_done = self._main_thread(on_done)

        def do():
            c, base = self._client(), f"nodes/{g.node}/{g.type}/{g.vmid}/snapshot"
            try:
                if action == "create":
                    p = dict(snapname=name, description=description)
                    if g.type == "qemu" and vmstate:
                        p["vmstate"] = 1
                    u = c.post(base, **p)
                elif action == "rollback":
                    u = c.post(f"{base}/{quote(name)}/rollback")
                else:
                    u = c.delete(f"{base}/{quote(name)}")
                if isinstance(u, str):
                    ok, ex = c.wait_task(g.node, u, timeout=120)
                    if not ok:
                        raise ProxmoxError(ex)
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "guests")

    def clone_guest(self, g: PVEGuest, name: str, full: bool, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                c = self._client()
                newid = c.get("cluster/nextid")
                p = dict(newid=newid, full=1 if full else 0)
                p["name" if g.type == "qemu" else "hostname"] = name
                c.post(f"nodes/{g.node}/{g.type}/{g.vmid}/clone", **p)
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "guests")

    def migrate_guest(self, g: PVEGuest, target: str, online: bool, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                p = dict(target=target)
                if g.type == "qemu":
                    p["online"] = 1 if online else 0
                else:
                    p["restart"] = 1 if online else 0
                self._client().post(f"nodes/{g.node}/{g.type}/{g.vmid}/migrate", **p)
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "guests")

    def destroy_guest(self, g: PVEGuest, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                c = self._client()
                u = c.delete(f"nodes/{g.node}/{g.type}/{g.vmid}", purge=1, **{"destroy-unreferenced-disks": 1})
                if isinstance(u, str):
                    ok, ex = c.wait_task(g.node, u, timeout=120)
                    if not ok:
                        raise ProxmoxError(ex)
                self._refresh_guests()
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "guests")

    def backup_guest(self, g: PVEGuest, storage: str, mode: str, compress: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                self._client().post(f"nodes/{g.node}/vzdump", vmid=g.vmid, storage=storage, mode=mode,
                                    compress=compress)
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "tasks")

    def console_url(self, g: Optional[PVEGuest] = None) -> str:
        base = f"{'https' if self.machine.useTLS else 'http'}://{self.machine.host}:{self.machine.port}/"
        if g is None:
            return base + f"?console=shell&xtermjs=1&node={self.node}"
        kind = "kvm" if g.type == "qemu" else "lxc"
        return base + f"?console={kind}&novnc=1&vmid={g.vmid}&node={g.node}"

    # -- node power --
    def reboot(self):
        self._guarded(lambda: self._client().post(self._n("status"), command="reboot"))

    def shutdown(self):
        self._guarded(lambda: self._client().post(self._n("status"), command="shutdown"))

    # -- services --
    def refresh_services(self):
        self.submit(lambda: self._poll(), "services")

    def service_action(self, s: ServiceRow, verb: str):
        def do():
            self._client().post(self._n(f"services/{s.name}/{verb}"))
            time.sleep(1)
            self._poll()
        self.submit(do, "services")

    # -- storage content / backups --
    def refresh_content(self, content: str = ""):
        def do():
            rows = []
            self.content_error = None
            try:
                stos = self._client().get(self._n("storage"), **({"content": content} if content else {})) or []
            except Exception as e:
                self.content_error = str(e)
                self.content = []
                return
            for s in stos:
                if not s.get("active", 1):
                    continue
                try:
                    vols = self._client().get(self._n(f"storage/{s['storage']}/content"),
                                              **({"content": content} if content else {})) or []
                except Exception:
                    continue
                for v in vols:
                    v["storage"] = s["storage"]
                    rows.append(v)
            rows.sort(key=lambda v: (-(v.get("ctime") or 0), v.get("volid", "")))
            self.content = rows
            self.backup_jobs = self._optional("cluster/backup", [])
        self.submit(do, "content")

    def delete_volume(self, volid: str, storage: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                self._client().delete(self._n(f"storage/{storage}/content/{quote(volid, safe='')}"))
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "content")

    def restore_backup(self, volid: str, vmid: int, vm_type: str, storage: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                p = dict(vmid=vmid, archive=volid)
                if storage:
                    p["storage"] = storage
                if vm_type == "lxc":
                    p["restore"] = 1
                self._client().post(self._n("lxc" if vm_type == "lxc" else "qemu"), **p)
                on_done(None)
            except Exception as e:
                on_done(str(e))
        self.submit(do, "tasks")

    # -- tasks --
    def refresh_tasks(self):
        def do():
            self.tasks = parse_tasks(self._optional(self._n("tasks"), [], limit=100))
        self.submit(do, "tasks")

    def task_log(self, upid: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                rows = self._client().get(self._n(f"tasks/{quote(upid, safe='')}/log"), limit=1000) or []
                on_done("\n".join(r.get("t", "") for r in rows))
            except Exception as e:
                on_done(f"Couldn't read the task log: {e}")
        self.submit(do)

    def stop_task(self, upid: str):
        self._guarded(lambda: self._client().delete(self._n(f"tasks/{quote(upid, safe='')}")), "tasks",
                  after=self.refresh_tasks)

    # -- hardware / network --
    def refresh_hardware(self):
        def do():
            self.disks = parse_disks(self._optional(self._n("disks/list"), []))
            self.pci = self._optional(self._n("hardware/pci"), [], **{"pci-class-blacklist": ""})
            self.usb = self._optional(self._n("hardware/usb"), [])
            if self.machine.sshEnabled:
                self._collect_hw()
        self.submit(do, "hardware")

    def disk_smart(self, dev: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                on_done(parse_smart(self._client().get(self._n("disks/smart"), disk=dev) or {}))
            except Exception as e:
                on_done(f"Couldn't read SMART data: {e}")
        self.submit(do)

    def refresh_network(self):
        def do():
            self.networks = self._optional(self._n("network"), [])
        self.submit(do, "network")

    # -- cluster / firewall / access --
    def refresh_cluster(self):
        def do():
            self.cluster_status = self._optional("cluster/status", [])
            self.nodes = self._optional("nodes", self.nodes)
            self.ha_resources = self._optional("cluster/ha/resources", [])
            self.ceph_status = self._optional("cluster/ceph/status", None)
            self.backup_jobs = self._optional("cluster/backup", [])
            self.pools = parse_resources(self._optional("cluster/resources", []))["pools"]
        self.submit(do, "cluster")

    def refresh_firewall(self):
        def do():
            self.fw_options = self._optional("cluster/firewall/options", {})
            self.fw_rules = ([dict(r, scope="datacenter") for r in self._optional("cluster/firewall/rules", [])]
                             + [dict(r, scope=f"node {self.node}") for r in self._optional(self._n("firewall/rules"), [])])
        self.submit(do, "firewall")

    def refresh_access(self):
        def do():
            self.pve_users = self._optional("access/users", [], full=1)
            self.pve_groups = self._optional("access/groups", [])
            self.pve_roles = self._optional("access/roles", [])
        self.submit(do, "access")

    # -- logs / updates --
    def refresh_logs(self, filter: str = ""):
        def do():
            try:
                rows = self._client().get(self._n("syslog"), limit=800) or []
                lines = [r.get("t", "") for r in rows]
            except Exception as e:
                lines = [f"Couldn't load syslog: {e}"]
            if filter.strip():
                lines = [l for l in lines if filter.lower() in l.lower()]
            self.log_lines = lines
        self.submit(do, "logs")

    def refresh_updates(self):
        """Runs `apt update` on the node first (the API's list is only as fresh as the last index refresh,
        which Proxmox does just once a day), then reads the upgradable packages."""
        def do():
            c = self._client()
            self.updates_error = None
            try:
                u = c.post(self._n("apt/update"))
                if isinstance(u, str):
                    ok, ex = c.wait_task(self.node, u, timeout=180)
                    if not ok:
                        self.updates_error = f"apt update on the node failed: {ex} (check the repositories, e.g. the enterprise repo without a subscription)"
            except ProxmoxError as e:
                self.updates_error = f"Couldn't refresh the package lists: {e}"
            try:
                self.updates = parse_apt(c.get(self._n("apt/update")) or [])
                self.updates_checked = True
            except Exception as e:
                self.updates_error = f"Couldn't read the update list: {e}"
        self.submit(do, "updates")

    def check_for_updates(self):
        """apt update on the node (refreshes the package index; same as the web UI's Refresh button)."""
        def do():
            c = self._client()
            u = c.post(self._n("apt/update"))
            if isinstance(u, str):
                c.wait_task(self.node, u, timeout=120)
            self.updates = parse_apt(c.get(self._n("apt/update")) or [])
            self.updates_checked = True
        self.submit(do, "updates")

    def upgrade_all(self, on_done):
        on_done = self._main_thread(on_done)

        def do():
            if not self.machine.sshEnabled:
                on_done("Upgrading isn't exposed by the Proxmox API. Enable SSH for this machine (Edit) to run "
                        "`apt dist-upgrade` from here, or use Node → Updates → Upgrade in the web UI.")
                return
            try:
                out = self._runner.sh("export DEBIAN_FRONTEND=noninteractive; apt-get update && "
                                      "apt-get -y -o Dpkg::Options::=--force-confold dist-upgrade; "
                                      "[ -e /var/run/reboot-required ] && echo '*** A reboot is required to finish this update.'",
                                      self._ssh(), sudo=True, merge=True, timeout=3600)
                self.reboot_required = "reboot is required" in out
            except Exception as e:
                out = str(e)
            self.refresh_updates()
            on_done(out)
        self.submit(do)

    def run_console(self, command: str, on_done):
        on_done = self._main_thread(on_done)

        def do():
            try:
                out = self._runner.sh(command, self._ssh(), sudo=True, merge=True)
            except Exception as e:
                out = str(e)
            on_done(out)
        self.submit(do)
