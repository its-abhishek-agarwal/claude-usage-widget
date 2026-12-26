"""Install, start and remove the real exe. For a throwaway machine: it uninstalls at the end.

  python tests/smoke_exe.py dist/ClaudeTracker.exe
"""
import json, os, subprocess, sys, time, urllib.error, urllib.request, winreg
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker_install as install

if not os.environ.get("CI"):
    sys.exit("This removes the installed widget and its login. It only runs when CI is set.")

URL = f"http://127.0.0.1:{install.PORT}/status"

def status(origin=None):
    try:
        with urllib.request.urlopen(urllib.request.Request(URL, headers={"Origin": origin} if origin else {}), timeout=2) as r:
            return json.load(r)
    except urllib.error.HTTPError as exc:
        return exc.code
    except OSError:
        return None

def wait(what, check, seconds=60):
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return print("ok  ", what, flush=True)
        time.sleep(0.5)
    log = Path.home() / ".claude_tracker" / "tracker.log"
    print(log.read_text("utf-8") if log.exists() else "no log")
    sys.exit(f"FAILED: {what}")

def run_value():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, install.RUN_KEY) as key:
            return winreg.QueryValueEx(key, install.RUN_VALUE)[0]
    except OSError:
        return ""

exe, installed = Path(sys.argv[1]).resolve(), install.INSTALL_DIR / install.EXE_NAME
subprocess.Popen([str(exe)])
wait("widget answers", lambda: isinstance(status(), dict))
wait("runs from the user's Programs folder", installed.exists)
wait("unpacks outside Temp", lambda: any(install.UNPACK_DIR.glob("_MEI*/certifi/cacert.pem")))
wait("starts with Windows", lambda: str(installed) in run_value())
wait("asks for an account", lambda: status()["auth"] is False)
wait("refuses web pages", lambda: status("https://example.com") == 403)
wait("accepts the store extension", lambda: isinstance(status(f"chrome-extension://{install.STORE_ID}"), dict))
subprocess.Popen([str(installed)]).wait(30)
wait("a second start leaves one copy running", lambda: isinstance(status(), dict))
assert install.call_widget("/quit", {})
wait("quits when asked", lambda: status() is None)
time.sleep(2)
install.uninstall(Path.home() / ".claude_tracker")
wait("uninstall removes the program", lambda: not install.INSTALL_DIR.exists())
wait("uninstall removes the startup entry", lambda: not run_value())
