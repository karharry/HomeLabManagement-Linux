import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest


@pytest.fixture(autouse=True)
def _isolated_settings(tmp_path, monkeypatch):
    monkeypatch.setenv("HOMELAB_DATA_DIR", str(tmp_path))
    import core
    monkeypatch.setattr(core, "SETTINGS_PATH", str(tmp_path / "settings.json"))
    # Never touch the developer's real machine list or keyring from tests.
    monkeypatch.setattr(core.store, "_data", {"machines": [], "secrets": {}, "selected": None, "hostKeys": {}, "prefs": {}})
    monkeypatch.setattr(core.store, "_secret_cache", {})
    vault: dict = {}
    monkeypatch.setattr(core.keyring, "set_password", lambda svc, k, v: vault.__setitem__((svc, k), v))
    monkeypatch.setattr(core.keyring, "get_password", lambda svc, k: vault.get((svc, k)))

    def _delete(svc, k):
        if (svc, k) not in vault:
            raise core.keyring.errors.PasswordDeleteError("missing")
        del vault[(svc, k)]
    monkeypatch.setattr(core.keyring, "delete_password", _delete)
