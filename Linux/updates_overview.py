"""Cross-machine view of pending updates: normalizes every session kind's update data into
(category, name, version) rows so the "Available Updates" page can group OS / package / software
updates uniformly, and reports which machines can install them from here."""
from __future__ import annotations

from dataclasses import dataclass

OS, PACKAGES, SOFTWARE = "OS updates", "Package updates", "Software updates"
CATEGORIES = (OS, PACKAGES, SOFTWARE)

_OS_SOURCES = {"os", "macos", "rpm-ostree", "windows update", "firmware", "truenas"}
_SOFTWARE_SOURCES = {"flatpak", "winget", "homebrew cask", "app store", "snap", "software"}
_OS_NAME_HINTS = ("os image", "macos ", "truenas ", "opnsense firmware", "windows ", "cumulative update",
                  "proxmox ve ")


@dataclass
class UpdateRow:
    category: str
    name: str
    version: str
    security: bool = False
    source: str = ""


def categorize(item) -> str:
    src = (getattr(item, "source", "") or "").strip().lower()
    name = (getattr(item, "name", "") or "").strip().lower()
    if src in _OS_SOURCES or name.startswith(_OS_NAME_HINTS) or "os image" in name:
        return OS
    if src in _SOFTWARE_SOURCES:
        return SOFTWARE
    return PACKAGES


def rows_for(session) -> list[UpdateRow]:
    out = []
    for u in getattr(session, "updates", []) or []:
        out.append(UpdateRow(category=categorize(u), name=u.name, version=getattr(u, "newVersion", "") or "",
                             security=bool(getattr(u, "isSecurity", False)), source=getattr(u, "source", "") or ""))
    order = {c: i for i, c in enumerate(CATEGORIES)}
    out.sort(key=lambda r: (order[r.category], not r.security, r.name.lower()))
    return out


def count_for(session) -> int:
    return len(getattr(session, "updates", []) or [])


def total_count(sessions) -> int:
    return sum(count_for(s) for s in sessions)


def can_install(session) -> bool:
    return bool(getattr(session, "can_install_updates", False))


def installable_count(session) -> int:
    fn = getattr(session, "installable_updates", None)
    return len(fn()) if fn else 0
