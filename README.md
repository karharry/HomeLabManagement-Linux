# HomeLab Management — Linux

> Looking for macOS or Windows? See **[HomeLabManagement-Mac](https://github.com/karharry/HomeLabManagement-Mac)** and **[HomeLabManagement-Windows](https://github.com/karharry/HomeLabManagement-Windows)**.

A Linux desktop app (PySide6/Qt) for monitoring and managing a home
lab: TrueNAS SCALE, Linux (Debian/Ubuntu, Raspberry Pi OS, Arch, **Bazzite / CachyOS**), **Proxmox VE**, Windows, Mac,
and OPNsense machines, all from one sidebar.

> **Project status:** This is a personal tool I built for my own home lab and
> am sharing as-is, in case it's useful to someone else. I have a full-time
> job with long hours and frequent travel, so please don't expect support,
> frequent updates, or timely responses to issues or pull requests. It works
> for my own setup; your mileage may vary. Forks and PRs are welcome if you
> want to extend it yourself, but I can't commit to maintaining it actively.

## Features

- **Unified dashboard** across every machine kind, with a sidebar switcher and an
  "All Machines" overview grid
- **TrueNAS**: pools, datasets & snapshots, shares, network, apps, VMs (with live
  per-VM stats), containers, services, fan control (custom curve editor), data
  protection (snapshot tasks/replication/rsync/cloud sync/cron), users, console
- **Linux**: CPU/memory/storage, processes, services, scheduled tasks, logs,
  updates (apt/pacman), users, console — plus auto-detected extras: Pi-hole,
  PiKVM, Tailscale, Raspberry Pi telemetry, Docker containers
- **Bazzite / CachyOS** (gaming Linux): everything in Linux plus full CPU (model, cores/threads, caches,
  per-core load and frequency, governor/EPP/boost, package temperature), GPU for NVIDIA (`nvidia-smi`), AMD
  (amdgpu sysfs) and Intel (i915/xe) incl. hybrid iGPU+dGPU — utilisation, VRAM/GTT, clocks, temps, power, fan,
  PCIe link, top GPU processes — hardware sensors (hwmon), and updates via rpm-ostree/pacman + Flatpak
- **Proxmox VE** (single node or cluster, over the REST API): VMs and LXC containers with power actions
  (start/shutdown/reboot/reset/suspend/stop), snapshots, clone, migrate, back up, destroy, config view and
  browser console; hardware info (CPU, memory, kernel, boot mode, disks with SMART/wear, PCI and USB
  devices); storage pools and content (ISOs, templates, backups with restore/delete); tasks with logs;
  cluster/HA/Ceph/pools; network; firewall rules; services; syslog; apt updates; users/groups/roles; alerts
  for offline nodes, lost quorum, failing disks and failed tasks. Optional SSH adds the console, `apt
  dist-upgrade`, and hwmon temperatures/fans/CPU frequency
- **Windows**: CPU (per-core), GPU (multi-adapter, NVIDIA-aware), hardware
  sensors (via LibreHardwareMonitor), startup items, scheduled tasks, installed
  software, updates, event log, users, console
- **macOS** (as a managed target): power & thermal, startup items, installed
  software, updates (softwareupdate + Homebrew), logs, users, console
- **OPNsense**: CPU/memory/storage, network
  interfaces, services, DHCP leases, static DHCP/DNS host management
  (Dnsmasq), firmware update status — managed over OPNsense's native REST API
  rather than SSH
- **VPN**: WireGuard tunnel management (add/connect/disconnect) on Linux,
  Windows, and macOS targets, plus a containerized option for TrueNAS and
  ProtonVPN CLI assist on Linux — works with any provider that exports a
  standard WireGuard config (ProtonVPN, Mullvad, etc.)
- **RDP / Screen Sharing** quick-connect for Windows and Mac targets
- **Desktop widgets** on macOS (WidgetKit: a selected-machine status widget and
  an all-machines overview widget); the Linux build shows the same
  at-a-glance status from a **system tray icon** instead, since Windows has no
  WidgetKit equivalent
- **Open at Login**, **Start in tray** and **Start minimized** (mutually exclusive) options

## Checking for and installing updates

Update management is a core part of the app. **Available Updates** in the sidebar
(with a count of everything pending) lists, across all your machines, the OS,
package and software updates waiting to be installed, grouped per machine into OS,
package and software updates. Under it every machine is listed with its own
pending count; most machine types also have their own Updates page.

The app checks each machine about 30 seconds after it starts, then again every
hour (a machine that has never been checked is retried every 15 minutes), and
whenever you press **Check for updates**. A check never installs anything.

From the page you can update one machine or choose **Update all machines…**.
Updates are installed over SSH, or through the machine's own API for TrueNAS and
OPNsense, and the output is shown per machine:

- **Debian, Ubuntu, Raspberry Pi OS, PiKVM**: `apt-get update`, then `dist-upgrade`
  (existing config files are kept), plus Flatpak if installed; PiKVM's root
  filesystem is switched to read-write for the upgrade and back afterwards
- **Arch and CachyOS**: `pacman -Syu` plus Flatpak (checks use a throwaway package
  database, so a check never touches the real one)
- **Bazzite**: `rpm-ostree upgrade` plus Flatpak; the new image is staged and
  needs a reboot to take effect
- **macOS targets**: `softwareupdate` for OS updates and Homebrew (`brew upgrade`,
  casks included)
- **Windows targets**: Windows Update (run through a one-shot scheduled task, since
  Windows refuses to install from an SSH session) and `winget upgrade --all`
- **TrueNAS SCALE**: the built-in update job (the NAS is not rebooted automatically)
- **OPNsense**: the firmware update, which can reboot the firewall
- **Proxmox VE**: `apt dist-upgrade`, which needs SSH enabled on the machine because
  the Proxmox API cannot upgrade packages; without SSH the page lists the pending
  updates and points you to the Proxmox web UI

Before anything runs, a confirmation names the machines and warns about the ones
that can restart or take services down. A machine that needs a reboot afterwards
shows **A restart is needed** with a **Restart…** button, which asks again before
rebooting. The only exception is a macOS target, where an OS update can restart the Mac
as part of installing (the confirmation says so). Upgrades can run for a long
time (the SSH timeout is one hour), and `sudo` uses the machine's SSH password.
Updates change real systems: read the confirmation and keep backups.

## Installation

From source (any distro with Python 3.10+, including Bazzite via a venv / Distrobox):

```bash
cd Linux && ./install.sh      # creates .venv, a ~/.local/bin launcher, an icon and a desktop entry
```

Or build a self-contained folder with `./build.sh` (`Linux/dist/HomeLabManagement-<version>-linux-x86_64.tar.gz`).
Settings, `history.db` and `homelab.log` live in `~/.config/HomeLabManagement` (override with `HOMELAB_DATA_DIR`);
passwords go to the desktop Secret Service (GNOME Keyring / KWallet), falling back to a 0600 `settings.json`.
The tray icon needs a tray host (KDE has one; GNOME needs the AppIndicator extension).

## Requirements and per-machine setup

The app itself needs nothing beyond Python/Qt (or the built folder). Each machine you add needs a little
setup on **that machine**; everything below is optional unless marked required.

### All SSH-managed machines (Linux, Windows, macOS)

- **An SSH server reachable from the machine running the app (required)**, with password
  authentication enabled (`PasswordAuthentication yes` in `sshd_config`). Host keys are
  pinned on first connect.
- **sudo**: Linux/macOS actions that need root (services, updates, Docker, VMs, WireGuard,
  etc.) use `sudo` with the SSH password. The user must be allowed to sudo; untick
  "Use sudo" in the machine editor if you log in as root.

### Windows machines

- **OpenSSH Server** installed and running: *Settings → Apps → Optional features → OpenSSH
  Server*, then start the `sshd` service and set it to Automatic.
- **[LibreHardwareMonitor](https://github.com/LibreHardwareMonitor/LibreHardwareMonitor)**
  for temperatures, fan speeds, clocks and power (Sensors/CPU/GPU/Power pages). Run it on the
  target PC, then either:
  - turn on *Options → Remote Web Server* (default port 8085) and enter that port in the
    machine editor (recommended), or
  - leave the port at 0 and let the app read its WMI sensors (LibreHardwareMonitor must be running).
- **NVIDIA GPUs**: extra detail (utilisation, temperature, power) comes from `nvidia-smi.exe`,
  which ships with the NVIDIA driver.
- **[WireGuard for Windows](https://www.wireguard.com/install/)** (installed in
  `C:\Program Files\WireGuard`) if you want to manage tunnels on that PC.
- **Remote Desktop** enabled on the target for the RDP quick-connect button (the app launches
  the built-in `mstsc.exe`).

### Proxmox VE machines

- Port **8006** (HTTPS, self-signed certificates are pinned on first connect). No SSH needed.
- Create an **API token** (Datacenter → Permissions → API Tokens) and enter it as `user@realm!tokenname` with the
  secret; untick *Privilege Separation* and give the user a role such as `PVEAdmin` on `/` for full control (or
  `PVEAuditor` for read-only). A plain `user@realm` + password also works, but not with two-factor auth.
- Optional **SSH** (same fields as TrueNAS): console, `apt dist-upgrade`, temperatures/fans/CPU clocks.
- Leave *Node* blank to manage the node you connected to; a cluster is visible through any one node.

### Bazzite / CachyOS machines

SSH + sudo as for other Linux machines (Bazzite: `sudo systemctl enable --now sshd`). For complete data install
`pciutils` (GPU names) and `lm_sensors`; NVIDIA needs the proprietary driver's `nvidia-smi`. The CPU, GPU and Sensors
pages are always shown for this kind. Per-process GPU use for AMD/Intel is read from DRM fdinfo (own processes unless
sudo is available to the SSH user).

### Linux machines (Debian/Ubuntu, Raspberry Pi OS, Arch)

Extra pages appear automatically when the matching tool is found on the host:

| Page | Needs on the host |
|---|---|
| Containers | `docker` |
| GPU | `nvidia-smi` (NVIDIA driver) |
| VMs | `virsh` (libvirt/KVM) |
| Pi-hole | `pihole`; for Pi-hole v6 also enter the web password in the machine editor |
| PiKVM | the `kvmd` service |
| Tailscale | `tailscale` |
| Raspberry Pi telemetry | `vcgencmd` |
| VPN | `wg-quick` (WireGuard tools); optionally `protonvpn-cli` |
| Updates | `apt` or `pacman` |

### TrueNAS SCALE

- **API access (required)**: the app connects to the middleware over WebSocket. Use a TrueNAS
  user/password, or better an **API key** (*Credentials → Local Users → API Keys*). Self-signed
  certificates are pinned on first connect.
- **SSH (optional)**: needed for VM stats, Containers (Docker) and the Console. Enable the SSH
  service in TrueNAS with password login for the chosen user, who also needs sudo.
- **Fan control (optional)**: the Fan page talks to a separate, self-hosted **`fanctl`**
  container on the NAS, which is not part of this repo or of TrueNAS. It is a small Python
  controller with a web UI that reads drive, NVMe and CPU temperatures and sets the fan PWM
  from a custom curve. It serves `/api/status` and `/api/config` on port **9595** (the app's
  default; change it in the machine editor if you map a different port). The stock container
  has no authentication, so leave the password blank and keep the port LAN-only; the app
  sends HTTP Basic auth (user `admin`) only if you enter a password.

  The original setup targets an **ASUSTOR AS5404T**, whose ITE IT8625E fan chip isn't
  supported by TrueNAS's built-in `it87` driver. That needs:
  - the out-of-tree [`asustor-platform-driver`](https://github.com/mafredri/asustor-platform-driver)
    kernel module (`asustor_it87`), built against your TrueNAS kernel headers and reloaded
    after TrueNAS kernel updates;
  - the `fanctl` image, run `--privileged` (it writes `/sys/class/hwmon/.../pwm1`) with a
    data volume for `config.json`;
  - a post-init script that reloads the driver and starts the container at boot.

  Other hardware needs its own driver and a controller exposing the same API, otherwise the
  Fan page shows an error.
- **VPN**: the containerised WireGuard option needs SSH plus Docker on the NAS.

### OPNsense

- Create an **API key and secret** under *System → Access → Users → (your user)*. No SSH
  needed; the app uses OPNsense's REST API over HTTP(S). Tick "Allow self-signed certificate"
  if you use OPNsense's default certificate.

### macOS machines (as a managed target)

- Enable **Remote Login** in *System Settings → General → Sharing*.
- Optional: `docker`, `tailscale`, and Homebrew `wireguard-tools` for the matching pages and
  update checks.

### Wake-on-LAN

Enter the target's MAC address in the machine editor. Wake-on-LAN must be enabled in the
target's BIOS/OS, and the app's PC must be on the same LAN.

## Building from source

Requires Python 3.11+. From the [`Windows/`](Windows) directory:

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\.venv\Scripts\python app.py        # run from source
.\build.ps1                          # or build dist\HomeLabManagement.exe
```

See [`Windows/README.md`](Windows/README.md) for more on the Windows build's
architecture.

## How it works

Most machine kinds are managed over SSH (POSIX shell for Linux/macOS,
PowerShell for Windows), with small scripts collecting system state in a
single round trip. TrueNAS is managed natively over its JSON-RPC-over-WebSocket
API, with SSH as an optional add-on for VM stats, containers, and the console.
Machine configuration (host, port, kind) and credentials are stored locally —
in the macOS Keychain + standard app preferences on the Mac build, in a
`settings.json` file beside the exe on the Windows build (there's no Windows
equivalent of the Keychain, so this is a deliberate, simpler trade-off for a
portable single-file app) — nothing is sent anywhere except directly to the
machines you add.

## License

MIT — see [LICENSE](LICENSE).
