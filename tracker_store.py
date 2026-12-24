"""Settings file, encrypted session key, and Firefox cookie lookup."""
from __future__ import annotations

import base64
import ctypes
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import threading
from ctypes import wintypes
from pathlib import Path

log = logging.getLogger("tracker")

CONFIG_PATH = Path.home() / ".claude_tracker" / "config.json"


# ── Windows DPAPI: only this Windows user can decrypt the result ─────────────

class _Blob(ctypes.Structure):
    _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]


def _dpapi(func_name: str, data: bytes) -> bytes:
    buf  = ctypes.create_string_buffer(data, len(data))
    src  = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char)))
    out  = _Blob()
    func = getattr(ctypes.WinDLL("crypt32", use_last_error=True), func_name)
    if not func(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):  # UI_FORBIDDEN
        raise OSError(ctypes.get_last_error(), func_name)
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        free = ctypes.WinDLL("kernel32").LocalFree
        free.argtypes = [ctypes.c_void_p]
        free(ctypes.cast(out.pbData, ctypes.c_void_p))


def encrypt(text: str) -> str:
    return base64.b64encode(_dpapi("CryptProtectData", text.encode())).decode()


def decrypt(text: str) -> str:
    try:
        return _dpapi("CryptUnprotectData", base64.b64decode(text)).decode()
    except Exception:
        return ""


# ── Config ───────────────────────────────────────────────────────────────────

class Config:
    """Small JSON settings store. Safe to use from several threads.
    With path=None nothing is read or written (demo mode)."""

    def __init__(self, path: Path | None = CONFIG_PATH):
        self.path  = Path(path) if path else None
        self._lock = threading.RLock()
        self.data: dict = {}
        if not self.path:
            return
        try:
            loaded = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                self.data = loaded
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as exc:
            log.warning("Config unreadable, starting fresh: %s", exc)
        if self.data.get("session_key"):          # plain text from v1
            self.session_key = self.data["session_key"]

    def get(self, key, default=None):
        with self._lock:
            return self.data.get(key, default)

    def set(self, **values):
        with self._lock:
            for k, v in values.items():
                if v is None:
                    self.data.pop(k, None)
                else:
                    self.data[k] = v
            self._save()

    def _save(self):
        if not self.path:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)            # never leaves a half-written file
        except OSError as exc:
            log.warning("Could not save config: %s", exc)

    @property
    def session_key(self) -> str:
        return decrypt(self.get("session_key_enc", "")) if self.get("session_key_enc") else ""

    @session_key.setter
    def session_key(self, value: str):
        self.set(session_key_enc=encrypt(value) if value else None, session_key=None)


# ── Firefox ──────────────────────────────────────────────────────────────────
# Chrome and Edge lock their cookies to the browser, so those use the extension.
# Firefox keeps a plain SQLite file, readable with the standard library.

def firefox_login(root: Path | None = None) -> tuple:
    """(session key, organization id) from the newest Firefox profile, or ("", "")."""
    root = root or Path(os.environ.get("APPDATA", "")) / "Mozilla" / "Firefox" / "Profiles"
    try:
        files = sorted(root.glob("*/cookies.sqlite"), key=lambda p: p.stat().st_mtime, reverse=True)
    except OSError:
        return "", ""
    for src in files:
        with tempfile.TemporaryDirectory() as tmp:
            try:
                for suffix in ("", "-wal"):       # Firefox may hold recent rows in the -wal file
                    part = src.with_name(src.name + suffix)
                    if part.exists():
                        shutil.copyfile(part, Path(tmp) / part.name)
                db = sqlite3.connect(str(Path(tmp) / src.name))
                try:
                    found = dict(db.execute(
                        "SELECT name, value FROM moz_cookies WHERE (host = 'claude.ai' OR host = '.claude.ai')"
                        " AND name IN ('sessionKey', 'lastActiveOrg')"))
                finally:
                    db.close()
            except (OSError, sqlite3.Error) as exc:
                log.info("Firefox profile skipped: %s", exc)
                continue
        if found.get("sessionKey") and found.get("lastActiveOrg"):
            return found["sessionKey"], found["lastActiveOrg"]
    return "", ""
