#!/usr/bin/env python3
"""
Claude Usage Tracker
Floating Windows widget that shows your Claude.ai usage limits.

  claude_tracker.py            run the widget
  claude_tracker.py --demo     show it with made-up numbers (no account, no changes to Windows)
"""
from __future__ import annotations

import sys

import tracker_install as install

if install.is_native_host(sys.argv):        # started by the browser extension
    install.native_host_main()
    sys.exit(0)

import ctypes
import logging
import queue
import re
import ssl
import threading
import time
import tkinter as tk
import webbrowser
from collections import deque
from datetime import datetime, timedelta, timezone
from logging.handlers import RotatingFileHandler
from tkinter import messagebox

import pystray
import requests
from requests.adapters import HTTPAdapter

import tracker_core as core
import tracker_insights as insights
import tracker_server as server
import tracker_store as store
import tracker_ui as ui

VERSION   = "2.1.0"
API       = "https://claude.ai/api/organizations"
USAGE_URL = "https://claude.ai/settings/usage"
STORE_URL = "https://chromewebstore.google.com/detail/claude-usage-tracker/" + install.STORE_ID
KOFI_URL     = "https://ko-fi.com/hiabhishek"
RAZORPAY_URL = "https://claude-usage-limit-tracker.vercel.app/checkout.html"

POLL_SECONDS  = 120
RETRY_SECONDS = 30          # after a network error
MIN_GAP       = 5           # never call the API more often than this
ORG_REFRESH   = 3600
BROWSER_ASKS  = 90          # the extension asks every 30 s; after this long the browser is closed
SCAN_SECONDS  = 60          # Claude Code logs, only while the drawer is open

log = logging.getLogger("tracker")


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class LoginExpired(Exception):
    pass


class _SystemCerts(HTTPAdapter):
    """Also trust certificates installed in Windows (company proxies, antivirus HTTPS scanning)."""
    def init_poolmanager(self, *a, **kw):
        kw["ssl_context"] = ssl.create_default_context()
        return super().init_poolmanager(*a, **kw)


class Api:
    def __init__(self):
        self._connect()

    def _connect(self):
        self.http = requests.Session()
        self.http.mount("https://", _SystemCerts())
        self.http.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                          "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
            "Referer": USAGE_URL, "Accept": "application/json, text/plain, */*"})
        self._key = None

    def get(self, key: str, path: str = ""):
        try:
            return self._get(key, path)
        except LoginExpired:
            raise
        except Exception:
            # Cloudflare can keep refusing a session it once distrusted (VPN, network change), so start a new one.
            self._connect()
            raise

    def _get(self, key: str, path: str):
        if key != self._key:
            self.http.cookies.clear()
            self.http.cookies.set("sessionKey", key, domain=".claude.ai")
            self._key = key
        r = self.http.get(API + path, timeout=15)
        is_json = "json" in r.headers.get("Content-Type", "")
        if r.status_code in (401, 403) and is_json:
            raise LoginExpired(r.status_code)
        r.raise_for_status()
        return r.json()


class App:
    def __init__(self, demo: bool = False):
        self.demo = demo
        self.cfg  = store.Config(None if demo else store.CONFIG_PATH)
        self.api  = Api()
        self.lock = threading.RLock()
        self.wake = threading.Event()
        self.calls: queue.Queue = queue.Queue()     # work for the UI thread
        self.key     = self.cfg.session_key
        self.org     = self.cfg.get("org_id", "")
        self.orgs: list = []
        self.orgs_at = float("-inf")
        self.browser_until = 0.0                    # until then the extension brings the numbers
        self.browser_pause = 0.0                    # until then it is not asked, because it failed
        self.snap: core.Snapshot | None = None
        self.samples: deque = deque(maxlen=720)     # (time, session percent)
        self.updated: datetime | None = None
        self.error   = ""
        self.checking = False                       # the user asked for a refresh
        self.login_bad = not (self.key and self.org)
        self.tray = None
        self._setup_win = None
        self.usage = insights.UsageLog(None if demo else store.CONFIG_PATH.with_name("usage.db"))
        self.scan = threading.Event()
        self.scanning = False

        ui.enable_dpi_awareness()
        self.root = tk.Tk()
        self.root.withdraw()
        self.root.report_callback_exception = lambda *e: log.error("UI error", exc_info=e)
        self.S = max(1.0, self.root.winfo_fpixels("1i") / 96)
        self.pill = ui.Pill(self.root, self.S, self.open_panel, self.hide, self.menu, self._moved)
        self.panel = ui.Panel(self.root, self.S, {
            "refresh": self.refresh, "minimize": self.show_pill, "hide": self.hide,
            "connect": self.setup, "open_usage": lambda: webbrowser.open(USAGE_URL),
            "kofi": lambda: webbrowser.open(KOFI_URL), "razorpay": lambda: webbrowser.open(RAZORPAY_URL),
            "insights": self.toggle_insights, "select": self.select_org})
        self.panel.drawer.opened = bool(self.cfg.get("insights", False))
        self.render()
        self._place_pill()
        self.pill.show()

    def run(self):
        self.root.after(50, self._drain)
        self.root.after(100, self._on_top)
        self.root.after(15000, self._tick)
        threading.Thread(target=self._serve, daemon=True).start()
        threading.Thread(target=self._poll, daemon=True).start()
        threading.Thread(target=self._run_tray, daemon=True).start()
        threading.Thread(target=self._register, daemon=True).start()
        if not self.demo:
            threading.Thread(target=self._scan_logs, daemon=True).start()
        self.root.mainloop()

    def _register(self):
        install.set_startup(self.cfg.get("autostart", True))
        install.register_native_host(self.cfg.get("extension_id", ""))
        install.remove_dead_unpacked()

    # ── UI thread plumbing ───────────────────────────────────────────────────

    def ui(self, fn, *args):
        """Run fn on the UI thread. Safe from any thread, even before mainloop starts."""
        self.calls.put((fn, args))

    def _drain(self):
        while True:
            try:
                fn, args = self.calls.get_nowait()
            except queue.Empty:
                break
            try:
                fn(*args)
            except Exception:
                log.exception("UI call failed")
        self.root.after(50, self._drain)

    def _on_top(self):
        if self.pill.visible:
            ui.keep_on_top(self.pill.win)
        if self.panel.visible:
            self.panel.on_top()
        self.root.after(100, self._on_top)

    def _tick(self):
        """Keep countdowns moving between API calls."""
        self.render()
        s = self.snap.session if self.snap else None
        if s and s.resets_at and self.updated and self.updated < s.resets_at <= utcnow():
            self.wake.set()                         # window just rolled over
        self.root.after(15000, self._tick)

    # ── Drawing ──────────────────────────────────────────────────────────────

    def view(self) -> ui.View:
        now = utcnow()
        with self.lock:
            snap, orgs = self.snap, self.orgs
            v = ui.View(now, "login" if self.login_bad else "ok" if snap else "loading",
                        snap or core.Snapshot(), [core.plan_label(o) for o in orgs],
                        next((i for i, o in enumerate(orgs) if o["uuid"] == self.org), 0),
                        pill=self.cfg.get("pill_limit", "auto"))
            for lim in (snap.session, snap.week) if snap else ():
                eta = core.projected_limit(lim, list(self.samples), now) if lim else None
                if eta:
                    v.etas[lim.key] = eta
            if self.checking:
                v.status = "Checking\u2026"
            elif self.login_bad:
                v.status = "Not connected"
            elif self.error:
                v.stale = True
                v.status = self.error + (f" \u00b7 data from {core.clock(self.updated, now)}" if self.updated else "")
            elif self.updated:
                mins = int((now - self.updated).total_seconds() // 60)
                v.status = "Updated just now" if mins < 1 else f"Updated {mins} min ago"
            if self.panel.drawer.opened:
                v.insights = self._insights(v.snap, now)
        return v

    def _insights(self, snap: core.Snapshot, now) -> insights.Insights:
        rate = core.usage_rate(snap.session, list(self.samples), now) if snap.session else None
        code_days, code_models = self.usage.claude_code(now)
        return insights.Insights(
            week_pct=snap.week.pct if snap.week else None,
            week_gone=core.window_gone(snap.week, now) if snap.week else None,
            session_rate=None if rate is None else rate * 3600, code_detail=self.usage.code_detail(now),
            days=self.usage.week_by_day(self.org or "demo", now),
            code_days=code_days, code_models=code_models, scanning=self.scanning)

    def _scan_logs(self):
        while True:
            self.scan.wait()
            self.scanning = True
            self.ui(self.render)                    # the first scan can take a while
            try:
                self.usage.scan_claude_code(insights.claude_code_logs(), utcnow())
            except Exception:
                log.exception("Claude Code scan failed")
            self.scanning = False
            self.ui(self.render)
            time.sleep(SCAN_SECONDS)

    def render(self):
        v = self.view()
        self.pill.render(v)
        self.panel.render(v)
        if self.tray:
            text, pct = core.pill_view(v.snap, v.now, v.pill)
            ok = v.state == "ok"
            self.tray.icon = ui.tray_image(pct if ok else None, ui.level_color(pct, v.snap))
            self.tray.title = "Claude: " + (text if ok else "not connected" if self.login_bad else v.status or "loading")

    def _place_pill(self):
        pos = self.cfg.get("pill")
        if isinstance(pos, list) and len(pos) == 2 and all(isinstance(n, int) for n in pos):
            right, top = pos
            if ui.work_area(right - self.pill.w // 2, top + self.pill.h // 2, nearest=False):
                return self.pill.place(right, top)
        _, _, right, bottom = ui.work_area(0, 0)
        self.pill.place(right - self.pill.px(20), bottom - self.pill.h - self.pill.px(8))

    def _moved(self, right, top):
        self.cfg.set(pill=[right, top])

    def open_panel(self):
        self.render()
        rect = self.pill.rect()
        area = ui.work_area(rect[0] + rect[2] // 2, rect[1] + rect[3] // 2)
        self.panel.move(*ui.panel_position(rect, (self.panel.w, self.panel.h), area))
        self.panel.show()
        self.pill.hide()
        self._watch_logs()

    def toggle_insights(self):
        drawer = self.panel.drawer
        if drawer.moving:
            return
        drawer.opened = not drawer.opened
        self.render()
        drawer.slide(self.panel)
        self.cfg.set(insights=drawer.opened)
        self._watch_logs()

    def _watch_logs(self):
        self.scan.set() if self.panel.visible and self.panel.drawer.opened else self.scan.clear()

    def show_pill(self):
        self.panel.hide()
        self._watch_logs()
        self.pill.show()

    def hide(self):
        self.panel.hide()
        self.pill.hide()
        self._watch_logs()

    def toggle(self):
        self.hide() if self.pill.visible or self.panel.visible else self.show_pill()

    # ── Polling ──────────────────────────────────────────────────────────────

    def refresh(self):
        self.checking = True
        self.render()
        self.wake.set()

    def _poll(self):
        while True:
            self.wake.clear()
            delay = POLL_SECONDS
            if self.demo:
                self._accept(demo_usage())
            else:
                with self.lock:
                    key, org = self.key, self.org
                if self._browser_active() and not self.checking:
                    delay = RETRY_SECONDS
                elif key and org:
                    delay = self._fetch(key, org)
                    if not self.login_bad and time.monotonic() - self.orgs_at > ORG_REFRESH:
                        self._fetch_orgs(key)
                else:
                    self._expired(None)
            if self.checking and not self._browser_active():
                self.checking = False
                self.ui(self.render)
            time.sleep(MIN_GAP)
            self.wake.wait(max(0, delay - MIN_GAP))

    def _fetch(self, key, org) -> float:
        try:
            raw = self.api.get(key, f"/{org}/usage")
        except LoginExpired:
            self._expired(key)
            return POLL_SECONDS
        except requests.HTTPError as exc:
            code = exc.response.status_code
            log.warning("Usage request failed: HTTP %s", code)
            # Only a real browser reliably passes Cloudflare's check (see on_usage).
            blocked = "Open claude.ai to update" if self.cfg.get("browser_updates") else "Blocked by claude.ai"
            first = self.error != blocked
            self._fail("Claude is limiting requests" if code == 429 else
                       blocked if code == 403 else f"claude.ai error {code}")
            if code == 403 and first:
                return RETRY_SECONDS            # the new session usually gets through
            wait = exc.response.headers.get("Retry-After", "")
            return min(1800, max(POLL_SECONDS, int(wait))) if wait.isdigit() else POLL_SECONDS * (3 if code == 429 else 1)
        except (requests.RequestException, ValueError) as exc:
            log.warning("Usage request failed: %s", type(exc).__name__)
            self._fail("Offline")
            return RETRY_SECONDS
        except OSError as exc:                  # the widget's own files, not the network
            log.error("Usage request failed: %s", exc)
            self._fail("Restart the widget")
            return RETRY_SECONDS
        with self.lock:
            if (key, org) != (self.key, self.org):      # account changed while waiting
                self.wake.set()
                return POLL_SECONDS
        self._accept(raw)
        return POLL_SECONDS

    def _accept(self, raw):
        snap, now = core.parse_usage(raw), utcnow()
        with self.lock:
            pct = snap.session.pct if snap.session else 0.0
            if self.samples and pct < self.samples[-1][1]:
                self.samples.clear()                    # new window
            self.samples.append((now, pct))
            self.snap, self.updated, self.error, self.login_bad = snap, now, "", False
            self.checking = False
            if not self.demo:
                self.usage.record(self.org, snap.week, now)
            state = dict(self.cfg.get("alert_state") or {})
            mine = state.setdefault(self.org or "demo", {})
            before = repr(mine)
            alerts = core.check_alerts(snap, mine, now)
            if repr(mine) != before:
                self.cfg.set(alert_state=state)
        self.ui(self.render)
        if self.cfg.get("alerts", True):
            for title, body in alerts:
                self.ui(self._notify, title, body)

    def _fail(self, message: str):
        with self.lock:
            if self._browser_active():
                return                              # its numbers are on the way
            self.error = message
        self.ui(self.render)

    def _expired(self, bad_key):
        """Look for a newer login in Firefox, else ask the user to connect."""
        if self._browser_active():
            return
        key, org = store.firefox_login()
        if key and key != bad_key:
            return self.on_login(key, org)
        with self.lock:
            if bad_key and bad_key != self.key:
                return
            self.login_bad = True
        self.ui(self.render)

    def _fetch_orgs(self, key):
        try:
            orgs = core.chat_orgs(self.api.get(key))
        except (LoginExpired, requests.RequestException, ValueError, OSError) as exc:
            log.warning("Account list failed: %s", type(exc).__name__)
            return
        with self.lock:
            if key == self.key:
                self.orgs, self.orgs_at = orgs, time.monotonic()
        self.ui(self.render)

    # ── Usage from the browser extension ─────────────────────────────────────
    # Cloudflare often refuses requests from a program like this one. The extension runs in
    # the user's own browser, so it does the asking whenever a browser is open.

    def _browser_active(self) -> bool:
        return time.monotonic() < self.browser_until

    def wanted(self) -> dict:
        """The extension asks this every 30 seconds."""
        now = time.monotonic()
        with self.lock:
            if self.demo or now < self.browser_pause:
                return {"due": False}
            self.browser_until = now + BROWSER_ASKS
            session = self.snap.session if self.snap else None
            due = (self.checking or not self.updated
                   or utcnow() - self.updated >= timedelta(seconds=POLL_SECONDS - 10)
                   or bool(session and session.resets_at and self.updated < session.resets_at <= utcnow()))
            return {"due": due, "org": self.org, "accounts": now - self.orgs_at > ORG_REFRESH}

    def on_usage(self, org: str, usage: dict | None, accounts: list | None, error: int = 0):
        """The extension's answer. Without usage it failed, so the widget asks claude.ai itself."""
        with self.lock:
            if usage is None:
                log.warning("The browser could not read the usage: HTTP %s", error)
                self.browser_until, self.browser_pause = 0.0, time.monotonic() + POLL_SECONDS
                return self.wake.set()
            if not self.org:
                self.cfg.set(browser_org=org)
                self._use_org(org)
            if org != self.org:
                return                              # account changed while waiting
            if accounts is not None:
                self.orgs, self.orgs_at = core.chat_orgs(accounts), time.monotonic()
            if not self.cfg.get("browser_updates"):
                self.cfg.set(browser_updates=True)
            self._accept(usage)

    # ── Accounts ─────────────────────────────────────────────────────────────

    def on_login(self, key: str, org: str):
        """A browser sent its login. Follow the browser's account only when it changes
        there, so a choice made in the widget is kept."""
        with self.lock:
            if key != self.key:
                self.key = self.cfg.session_key = key
                self.login_bad = False
                self.orgs_at = float("-inf")
            if org != self.cfg.get("browser_org") or not self.org:
                self.cfg.set(browser_org=org)
                self._use_org(org)
        self.wake.set()

    def _use_org(self, org: str):
        if org != self.org:
            self.org, self.snap, self.updated, self.error = org, None, None, ""
            self.samples.clear()
            self.cfg.set(org_id=org)
            self.ui(self.render)

    def select_org(self, index: int):
        with self.lock:
            self._use_org(self.orgs[index]["uuid"])
        self.refresh()

    def setup(self):
        if self._setup_win and self._setup_win.winfo_exists():
            return self._setup_win.lift()

        def firefox():
            key, org = store.firefox_login()
            if not key:
                return "No Claude login found in Firefox. Sign in to claude.ai there and try again."
            self.on_login(key, org)
            return ""

        def save(key, org):
            if not re.fullmatch(r"[0-9a-fA-F\-]{36}", org):
                return "lastActiveOrg should look like 1a2b3c4d-1a2b-..."
            if not re.fullmatch(r"[\w.\-%~+/=]{8,4096}", key):
                return "That sessionKey does not look right. It normally starts with sk-ant-."
            self.on_login(key, org)
            return ""

        self._setup_win = ui.setup_dialog(
            self.root, self.S, self.org, lambda: webbrowser.open(STORE_URL),
            lambda: webbrowser.open("https://claude.ai"), firefox, save)

    # ── Local server (see tracker_server) ────────────────────────────────────

    def _serve(self):
        for _ in range(10):
            try:
                return server.make_server(self).serve_forever()
            except OSError:
                time.sleep(2)               # previous copy may still be closing
        log.error("Port %s is in use. The browser extension cannot connect.", server.PORT)

    def status(self) -> dict:
        with self.lock:
            s = self.snap or core.Snapshot()
            return {"pct": s.session.pct if s.session else 0.0, "auth": not self.login_bad,
                    "week": s.week.pct if s.week else None, "version": VERSION,
                    "credits": s.credits.used if s.credits.enabled else None}

    def on_register(self, ext_id: str):
        if ext_id != self.cfg.get("extension_id"):
            self.cfg.set(extension_id=ext_id)
            install.register_native_host(ext_id)

    def show(self):
        self.ui(self.show_pill)

    def quit(self):
        self.ui(self._quit)

    # ── Tray and menus ───────────────────────────────────────────────────────

    def _set_option(self, name: str):
        value = not self.cfg.get(name, True)
        self.cfg.set(**{name: value})
        if name == "autostart" and not self.demo:
            install.set_startup(value)
        if self.tray:
            self.tray.update_menu()

    def _set_pill_limit(self, value: str):
        self.cfg.set(pill_limit=value)
        self.render()
        self.tray.update_menu()

    def _run_tray(self):
        on_ui = lambda fn: (lambda icon, item: self.ui(fn))
        option = lambda text, name: pystray.MenuItem(
            text, lambda icon, item: self._set_option(name), checked=lambda item: self.cfg.get(name, True))
        limit = lambda text, value: pystray.MenuItem(
            text, lambda icon, item: self.ui(self._set_pill_limit, value),
            checked=lambda item: self.cfg.get("pill_limit", "auto") == value, radio=True)
        self.tray = pystray.Icon("claude_tracker", ui.tray_image(None, ui.GREEN), install.APP_NAME, pystray.Menu(
            pystray.MenuItem("Show / hide widget", on_ui(self.toggle), default=True),
            pystray.MenuItem("Open details", on_ui(self.open_panel)),
            pystray.MenuItem("Refresh now", on_ui(self.refresh)),
            pystray.MenuItem("Connect account\u2026", on_ui(self.setup)),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Show on the pill", pystray.Menu(
                limit("Automatic (weekly when nearly full)", "auto"),
                limit("Session limit", "session"),
                limit("Weekly limit", "week"))),
            option("Limit alerts", "alerts"),
            option("Start with Windows", "autostart"),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("Uninstall\u2026", on_ui(self._uninstall)),
            pystray.MenuItem("Exit", on_ui(self._quit))))
        self.ui(self.render)
        self.tray.run()

    def _notify(self, title, body):
        if not (self.tray and self.tray.visible):       # still starting: Windows needs the icon first
            self.root.after(1000, self._notify, title, body)
            return
        try:
            self.tray.notify(body, title)
        except Exception:
            log.exception("Notification failed")

    def menu(self, e):
        m = tk.Menu(self.root, tearoff=0, bg=ui.CARD, fg=ui.FG, activebackground=ui.TRACK, activeforeground=ui.FG,
                    relief="flat", bd=0, font=(ui.FONT, -round(12 * self.S)))
        m.add_command(label="Open details", command=self.open_panel)
        m.add_command(label="Refresh now", command=self.refresh)
        m.add_separator()
        m.add_command(label="Hide to tray", command=self.hide)
        m.add_command(label="Exit", command=self._quit)
        m.tk_popup(e.x_root, e.y_root)

    def _uninstall(self):
        if not messagebox.askyesno("Uninstall", "Remove Claude Usage Tracker and its saved login from this PC?",
                                   icon="warning", default="no", parent=self.root):
            return
        if not self.demo:
            logging.shutdown()
            install.uninstall(store.CONFIG_PATH.parent)
        self._quit()

    def _quit(self):
        if self.tray:
            self.tray.stop()
        self.root.quit()


# ── Demo data ────────────────────────────────────────────────────────────────

def demo_usage() -> dict:
    now = utcnow()
    at = lambda **k: (now + timedelta(**k)).isoformat()
    usd = lambda cents: {"amount_minor": cents, "currency": "USD", "exponent": 2}
    return {
        "five_hour": {"utilization": 62, "resets_at": at(hours=2, minutes=14)},
        "seven_day": {"utilization": 78, "resets_at": at(days=3, hours=4)},
        "meter": {"warning": 75, "critical": 90},
        "spend": {"enabled": True, "used": usd(2000), "limit": usd(5000), "balance": usd(1240)},
        "seven_day_breakdown": {"rows": [
            {"key": "claude_code", "display_name": "Claude Code", "percent_of_limit": 51},
            {"key": "chat", "display_name": "Chats", "percent_of_limit": 18},
            {"key": "cowork", "display_name": "Cowork", "percent_of_limit": 9}]}}


def demo_insights(usage: insights.UsageLog):
    days = insights.last_days(utcnow())
    with usage.db:
        usage.db.executemany("INSERT INTO daily VALUES('demo', ?, ?)", [
            (d.isoformat(), pct) for d, pct in zip(days, (9, 14, 6, 21, 17, 4, 7))])
        usage.db.executemany("INSERT INTO messages VALUES(?, ?, ?, ?)", [
            (f"{d}{m}", d.isoformat(), m, int(total * share))
            for d, total in zip(days, (1.4e6, 2.6e6, 0.9e6, 3.8e6, 3.1e6, 0.5e6, 1.7e6))
            for m, share in (("claude-opus-5-6", .68), ("claude-sonnet-5-6", .25), ("claude-haiku-5-5", .07))])


# ── Entry point ──────────────────────────────────────────────────────────────

def single_instance():
    """Hold a named mutex for the life of the process. A second start shows the first copy."""
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateMutexW.restype = ctypes.c_void_p
    k32.CloseHandle.argtypes = [ctypes.c_void_p]
    for _ in range(10):
        handle = k32.CreateMutexW(None, True, "ClaudeTrackerWidget_SingleInstance")
        if ctypes.get_last_error() != 183:      # ERROR_ALREADY_EXISTS
            return handle
        k32.CloseHandle(handle)
        if install.call_widget("/show", {}):
            break
        time.sleep(0.5)                         # the other copy may be closing
    sys.exit(0)


def setup_logging():
    store.CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
    handler = RotatingFileHandler(store.CONFIG_PATH.with_name("tracker.log"), maxBytes=256_000,
                                  backupCount=1, encoding="utf-8", delay=True)
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    log.addHandler(handler)
    log.setLevel(logging.INFO)
    threading.excepthook = lambda a: log.error("Thread crashed", exc_info=(a.exc_type, a.exc_value, a.exc_traceback))


def main():
    if "--demo" in sys.argv:
        app = App(demo=True)
        app._register = app._serve = lambda: None
        demo_insights(app.usage)
        return app.run()
    setup_logging()
    if install.self_install():
        return
    mutex = single_instance()
    log.info("Started %s, Python %s", VERSION, sys.version.split()[0])
    try:
        App().run()
    except Exception:
        log.exception("Fatal")
        raise
    del mutex


if __name__ == "__main__":
    main()
