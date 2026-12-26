"""Everything that touches Windows itself: install, startup, shortcuts,
the browser's native messaging host, and uninstall.

All of it is per user. Nothing here needs administrator rights.
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import shutil
import struct
import subprocess
import sys
import time
from http.client import HTTPConnection, HTTPException
from pathlib import Path

from tracker_server import CONTROL_HEADER, PORT

log = logging.getLogger("tracker")

# Some antivirus and debugging tools set this for every program. OpenSSL then
# aborts the whole process ("no OPENSSL_Applink") in the exe and some Pythons.
os.environ.pop("SSLKEYLOGFILE", None)

APP_NAME    = "Claude Usage Tracker"
EXE_NAME    = "ClaudeTracker.exe"
HOST_NAME   = "com.claude.tracker"
STORE_ID    = "afmgmecdicfghaeoadoklpddoocpeenj"      # Chrome Web Store
RUN_KEY     = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE   = "ClaudeTracker"
HOST_KEYS   = [rf"Software\{b}\NativeMessagingHosts\{HOST_NAME}" for b in (
    r"Google\Chrome", r"Microsoft\Edge", r"BraveSoftware\Brave-Browser", r"Chromium")]

LOCALAPPDATA = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
INSTALL_DIR  = LOCALAPPDATA / "Programs" / "ClaudeTracker"
OLD_INSTALL  = Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "ClaudeTracker"   # v1
UNPACK_DIR   = INSTALL_DIR / "run"            # same as runtime_tmpdir in ClaudeTracker.spec
DATA_DIR     = Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming") / "ClaudeTracker"

FROZEN    = bool(getattr(sys, "frozen", False))
if FROZEN:      # stays open while this copy runs, see remove_dead_unpacked
    _in_use = open(Path(sys._MEIPASS) / "in-use", "w")
NO_WINDOW = 0x08000000
BREAKAWAY = 0x01000000      # outlive the browser's process group


def spawn(cmd: list):
    """Start a process that does not depend on this one."""
    env = dict(os.environ)
    # Without this, an exe that starts itself shares the parent's temporary
    # _MEI folder, which disappears when the parent exits ("No module named
    # '_tkinter'", "base_library.zip not found").
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    kw = dict(env=env, close_fds=True, stdin=subprocess.DEVNULL,
              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        return subprocess.Popen(cmd, creationflags=NO_WINDOW | BREAKAWAY, **kw)
    except OSError:
        return subprocess.Popen(cmd, creationflags=NO_WINDOW, **kw)


def _python(windowed: bool) -> str:
    exe = Path(sys.executable)
    other = exe.with_name("pythonw.exe" if windowed else "python.exe")
    return str(other if other.exists() else exe)


def app_command() -> list:
    if FROZEN:
        return [sys.executable]
    return [_python(True), str(Path(__file__).resolve().with_name("claude_tracker.py"))]


# ── Talking to a running copy ────────────────────────────────────────────────

def call_widget(path: str, data: dict | None = None, timeout: float = 1.5) -> bool:
    conn = HTTPConnection("127.0.0.1", PORT, timeout=timeout)     # ignores system proxies
    try:
        body = None if data is None else json.dumps(data)
        conn.request("GET" if data is None else "POST", path, body,
                     {"Content-Type": "application/json", CONTROL_HEADER: "1"})
        return conn.getresponse().status == 200
    except (OSError, HTTPException):
        return False
    finally:
        conn.close()


def _stop_running_copy():
    """Close other copies so the exe can be replaced. v1 has no /quit, hence taskkill."""
    if call_widget("/quit", {}):
        time.sleep(1.0)
    cmd = ["taskkill", "/F", "/IM", EXE_NAME]
    for pid in (os.getpid(), os.getppid()):       # a one-file exe is two processes
        cmd += ["/FI", f"PID ne {pid}"]
    try:
        # Usually instant, but took over 20 seconds on a busy PC.
        subprocess.run(cmd, creationflags=NO_WINDOW, timeout=60,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        pass


# ── Install ──────────────────────────────────────────────────────────────────

def self_install() -> bool:
    """Copy the exe to the user's Programs folder and start it from there.
    Returns True when the installed copy took over and this one should exit."""
    if not FROZEN:
        return False
    src, dst = Path(sys.executable), INSTALL_DIR / EXE_NAME
    if os.path.normcase(src.resolve()) == os.path.normcase(dst.resolve()):
        return False
    _stop_running_copy()
    try:
        INSTALL_DIR.mkdir(parents=True, exist_ok=True)
        tmp = dst.with_suffix(".new")
        shutil.copyfile(src, tmp)                 # contents only: drops the "downloaded" mark
        for attempt in range(20):
            try:
                os.replace(tmp, dst)
                break
            except PermissionError:               # old copy or antivirus still holds it
                if attempt == 19:
                    raise
                time.sleep(0.5)
        create_shortcuts(dst)
        spawn([str(dst)])
        return True
    except OSError as exc:
        log.error("Install failed, running from the current folder: %s", exc)
        return False


def remove_dead_unpacked():
    """Remove files unpacked by copies that were killed, for example when Windows shut down.
    Windows refuses to rename a folder with an open file in it, and every running copy
    keeps "in-use" open. Loaded DLLs alone do not prevent it."""
    own = Path(getattr(sys, "_MEIPASS", ""))
    for folder in UNPACK_DIR.glob("*_MEI*"):
        try:
            if folder == own or time.time() - folder.stat().st_mtime < 3600:    # may be starting
                continue
            if not folder.name.startswith("dead"):
                folder = folder.rename(folder.with_name("dead" + folder.name))
            shutil.rmtree(folder, ignore_errors=True)
        except OSError:
            pass


def create_shortcuts(target: Path):
    """Desktop and Start menu. Windows resolves the folders (OneDrive moves Desktop)."""
    script = (
        "$w=New-Object -ComObject WScript.Shell;"
        "foreach($f in 'Desktop','Programs'){"
        "$s=$w.CreateShortcut((Join-Path ([Environment]::GetFolderPath($f)) ($env:CT_NAME+'.lnk')));"
        "$s.TargetPath=$env:CT_EXE;$s.WorkingDirectory=(Split-Path $env:CT_EXE);$s.Save()}")
    _powershell(script, CT_NAME=APP_NAME, CT_EXE=str(target))


def _powershell(script: str, **env):
    try:
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                       env={**os.environ, **env}, creationflags=NO_WINDOW, timeout=20,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        log.warning("Shortcut step failed: %s", exc)


# ── Registry ─────────────────────────────────────────────────────────────────

def set_startup(enabled: bool):
    import winreg
    try:
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if enabled:
                winreg.SetValueEx(key, RUN_VALUE, 0, winreg.REG_SZ, subprocess.list2cmdline(
                    app_command()) if not FROZEN else f'"{sys.executable}"')
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE)
                except FileNotFoundError:
                    pass
    except OSError as exc:
        log.warning("Startup setting failed: %s", exc)


def register_native_host(ext_id: str = ""):
    """Let the browser extension start the widget."""
    import winreg
    try:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        if FROZEN:
            path = sys.executable                 # the browser runs the exe directly
        else:
            bat = DATA_DIR / "native_host.bat"
            script = Path(__file__).resolve().with_name("claude_tracker.py")
            bat.write_text(f'@echo off\nchcp 65001 >nul\n"{_python(False)}" "{script}" --native-host\n',
                           encoding="utf-8")
            path = str(bat)
        ids = [STORE_ID] + ([ext_id] if ext_id and ext_id != STORE_ID else [])
        manifest = DATA_DIR / f"{HOST_NAME}.json"
        manifest.write_text(json.dumps({
            "name": HOST_NAME, "description": f"{APP_NAME} native host",
            "path": path, "type": "stdio",
            "allowed_origins": [f"chrome-extension://{i}/" for i in ids]}, indent=2), encoding="utf-8")
        for name in HOST_KEYS:
            with winreg.CreateKey(winreg.HKEY_CURRENT_USER, name) as key:
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, str(manifest))
    except OSError as exc:
        log.warning("Native host registration failed: %s", exc)


# ── Native messaging host (started by the browser) ───────────────────────────

def is_native_host(argv: list) -> bool:
    return any(a == "--native-host" or a.startswith("chrome-extension://") for a in argv[1:])


def native_host_main():
    import msvcrt
    for fd in (0, 1):
        msvcrt.setmode(fd, os.O_BINARY)
    inp, out = os.fdopen(0, "rb", closefd=False), os.fdopen(1, "wb", closefd=False)

    def send(data):
        body = json.dumps(data).encode()
        out.write(struct.pack("=I", len(body)) + body)
        out.flush()

    if not call_widget("/status"):
        spawn(app_command())
        for _ in range(30):
            time.sleep(0.5)
            if call_widget("/status"):
                break
    send({"status": "ok"})
    while True:
        head = inp.read(4)
        if len(head) < 4:
            return
        body = inp.read(struct.unpack("=I", head)[0])
        try:
            msg = json.loads(body)
        except ValueError:
            return
        ok = True
        if isinstance(msg, dict) and msg.get("type") == "cookies":
            ok = call_widget("/cookies", msg.get("data") or {}, timeout=3)
        send({"status": "ok" if ok else "error"})


# ── Uninstall ────────────────────────────────────────────────────────────────

def uninstall(config_dir: Path):
    """Remove registry entries, shortcuts, saved login, and the installed exe.
    The caller must exit right after: the exe is deleted two seconds later."""
    import winreg
    set_startup(False)
    for name in HOST_KEYS:
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, name)
        except OSError:
            pass
    _powershell("foreach($f in 'Desktop','Programs'){Remove-Item -LiteralPath (Join-Path "
                "([Environment]::GetFolderPath($f)) ($env:CT_NAME+'.lnk')) -ErrorAction SilentlyContinue}",
                CT_NAME=APP_NAME)
    for path in (config_dir / "config.json", config_dir / "tracker.log", config_dir / "usage.db"):
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass
    folders = " & ".join(f'rmdir /s /q "{d}"' for d in (INSTALL_DIR, DATA_DIR))
    subprocess.Popen(f'cmd /d /c "ping -n 4 127.0.0.1 >nul & {folders}"', creationflags=NO_WINDOW,
                     cwd=os.environ.get("SystemRoot", "C:\\"))
    if (OLD_INSTALL / EXE_NAME).exists():         # v1 lived in Program Files and needs admin
        ctypes.windll.shell32.ShellExecuteW(
            None, "runas", "cmd", f'/d /c ping -n 4 127.0.0.1 >nul & rmdir /s /q "{OLD_INSTALL}"', None, 0)
