"""REST client for the Proxmox VE API (https://<host>:8006/api2/json).

Two auth modes, picked from the "user" field:
  * API token  — user looks like ``root@pam!mytoken``; the secret is the token's UUID. Sent as an
    ``Authorization: PVEAPIToken=…`` header; no CSRF handling needed, tokens don't expire.
  * Password   — user looks like ``root@pam``; a ticket is fetched from /access/ticket, sent as the
    PVEAuthCookie, and (for POST/PUT/DELETE) the CSRFPreventionToken header. Tickets last 2 hours, so
    a 401 triggers one transparent re-login.

Self-signed certificates (the default on a fresh install) are pinned on first connect via tls_pin.
"""
from __future__ import annotations

import time
from typing import Any, Optional
from urllib.parse import quote

import requests

import tls_pin


class ProxmoxError(Exception):
    pass


class ProxmoxClient:
    def __init__(self, host: str, port: int, user: str, secret: str, use_tls: bool = True,
                 allow_self_signed: bool = True, timeout: float = 20):
        scheme = "https" if use_tls else "http"
        self.base = f"{scheme}://{host}:{port}/api2/json"
        self.host, self.port = host, port
        self.user, self.secret = user.strip(), secret
        self.verify = not allow_self_signed
        self.pin = use_tls and allow_self_signed
        self.timeout = timeout
        self.is_token = "!" in self.user
        self._ticket: Optional[str] = None
        self._csrf: Optional[str] = None
        self._ticket_time = 0.0
        self._http = None

    # -- plumbing --
    def _session(self):
        if self._http is None:
            self._http = tls_pin.session(self.host, self.port) if self.pin else requests.Session()
        return self._http

    def _login(self):
        try:
            r = self._session().post(f"{self.base}/access/ticket", timeout=self.timeout,
                                     data={"username": self.user, "password": self.secret},
                                     **({} if self.pin else {"verify": self.verify}))
        except Exception as e:
            raise ProxmoxError(f"Couldn't reach {self.host}:{self.port}: {e}")
        if r.status_code in (401, 403):
            raise ProxmoxError("Authentication failed: check the user, realm (e.g. root@pam) and password.")
        if r.status_code >= 400:
            raise ProxmoxError(f"Login returned HTTP {r.status_code}.")
        data = (r.json() or {}).get("data") or {}
        if not data.get("ticket"):
            raise ProxmoxError("Login succeeded but Proxmox returned no ticket (two-factor auth isn't supported "
                               "here — use an API token instead).")
        self._ticket, self._csrf, self._ticket_time = data["ticket"], data.get("CSRFPreventionToken"), time.time()

    def _headers(self, write: bool) -> dict:
        if self.is_token:
            return {"Authorization": f"PVEAPIToken={self.user}={self.secret}"}
        if not self._ticket or time.time() - self._ticket_time > 100 * 60:
            self._login()
        h = {"Cookie": f"PVEAuthCookie={quote(self._ticket, safe='')}"}
        if write and self._csrf:
            h["CSRFPreventionToken"] = self._csrf
        return h

    def request(self, method: str, path: str, params: Optional[dict] = None) -> Any:
        url = f"{self.base}/{path.lstrip('/')}"
        write = method != "GET"
        for attempt in (0, 1):
            try:
                kw = {} if self.pin else {"verify": self.verify}
                if write:
                    kw["data"] = {k: v for k, v in (params or {}).items() if v is not None}
                else:
                    kw["params"] = params
                resp = self._session().request(method, url, headers=self._headers(write),
                                               timeout=self.timeout, **kw)
            except ProxmoxError:
                raise
            except Exception as e:
                raise ProxmoxError(f"Couldn't reach {self.host}:{self.port}: {e}")
            if resp.status_code == 401 and not self.is_token and attempt == 0:
                self._ticket = None  # expired ticket: log in again once
                continue
            break
        if resp.status_code == 401:
            raise ProxmoxError("Authentication failed: check the API token or password.")
        if resp.status_code == 403:
            raise ProxmoxError(f"Permission denied for {method} {path} — give the user/token a role with the "
                               "needed privileges (e.g. PVEAdmin) on / and uncheck “Privilege Separation” on the token.")
        if resp.status_code >= 400:
            detail = ""
            try:
                j = resp.json()
                errs = j.get("errors")
                detail = (f" — {errs}" if errs else "") or (f" — {j.get('message')}" if j.get("message") else "")
            except Exception:
                detail = f" — {resp.reason}" if resp.reason else ""
            raise ProxmoxError(f"Proxmox returned HTTP {resp.status_code} for {path}{detail}")
        try:
            return resp.json().get("data")
        except Exception:
            return None

    def get(self, path: str, **params) -> Any:
        return self.request("GET", path, params or None)

    def post(self, path: str, **params) -> Any:
        return self.request("POST", path, params)

    def put(self, path: str, **params) -> Any:
        return self.request("PUT", path, params)

    def delete(self, path: str, **params) -> Any:
        return self.request("DELETE", path, params)

    # -- tasks --
    def wait_task(self, node: str, upid: str, timeout: float = 60, interval: float = 1.5) -> tuple[bool, str]:
        """Polls a UPID until it stops. Returns (ok, exitstatus)."""
        end = time.time() + timeout
        while time.time() < end:
            st = self.get(f"nodes/{node}/tasks/{quote(upid, safe='')}/status") or {}
            if st.get("status") == "stopped":
                ex = str(st.get("exitstatus", ""))
                return ex.upper().startswith("OK"), ex
            time.sleep(interval)
        return True, "still running"
