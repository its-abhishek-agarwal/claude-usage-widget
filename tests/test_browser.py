"""Usage that comes from the browser extension instead of the widget's own request."""
import gc, sys, threading, time, unittest
from datetime import timedelta
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import requests
import claude_tracker as t

ORG, OTHER = "12345678-1234-1234-1234-123456789abc", "99999999-1234-1234-1234-123456789abc"
ACCOUNTS = [{"uuid": ORG, "capabilities": ["chat", "claude_max"], "rate_limit_tier": "default_claude_max_5x"},
            {"uuid": OTHER, "capabilities": ["chat"]}]

def usage(pct):
    return {"five_hour": {"utilization": pct, "resets_at": (t.utcnow() + timedelta(hours=2)).isoformat()}}

def blocked(*_):
    r = requests.Response()
    r.status_code = 403
    raise requests.HTTPError(response=r)

class Browser(unittest.TestCase):
    def setUp(self):
        self.app = t.App(demo=True)         # settings and history stay in memory
        self.addCleanup(self.close)
        self.app.demo = False
        self.app.key, self.app.org, self.app.login_bad = "key", ORG, False
        patch = mock.patch.object(t.store, "firefox_login", return_value=("", ""))
        patch.start(); self.addCleanup(patch.stop)

    def close(self):
        self.app.root.destroy()
        self.app = None
        gc.collect()                        # Tk crashes when another thread frees it later

    def pct(self):
        return self.app.snap and self.app.snap.session.pct

    def test_browser_is_asked_only_when_needed(self):
        a = self.app
        self.assertEqual(a.wanted(), {"due": True, "org": ORG, "accounts": True})
        a.on_usage(ORG, usage(30), ACCOUNTS)
        self.assertEqual((self.pct(), len(a.orgs), a.view().state), (30, 2, "ok"))
        self.assertEqual(a.wanted(), {"due": False, "org": ORG, "accounts": False})
        a.refresh()
        self.assertTrue(a.wanted()["due"])
        self.assertEqual(a.view().status, "Checking\u2026")
        a.on_usage(ORG, usage(31), None)
        self.assertEqual((self.pct(), a.view().status), (31, "Updated just now"))
        a.updated -= timedelta(seconds=t.POLL_SECONDS)
        self.assertTrue(a.wanted()["due"])

    def test_window_that_rolled_over_is_due(self):
        a = self.app
        a.on_usage(ORG, usage(90), None)
        a.snap.session.resets_at = t.utcnow() - timedelta(seconds=1)
        a.updated -= timedelta(seconds=30)
        self.assertTrue(a.wanted()["due"])

    def test_blocked_widget_recovers_through_the_browser(self):
        a = self.app
        with mock.patch.object(a.api, "get", side_effect=blocked):
            a._fetch("key", ORG)
            self.assertEqual(a.view().status, "Blocked by claude.ai")       # no extension 1.5 seen yet
            a.wanted(); a.on_usage(ORG, usage(40), ACCOUNTS)
            self.assertEqual((self.pct(), a.error), (40, ""))
            a._fetch("key", ORG)
            self.assertEqual(a.error, "")                                   # the browser is still there
            a.browser_until = 0
            a._fetch("key", ORG)
            self.assertIn("Open claude.ai to update \u00b7 data from", a.view().status)

    def test_failing_browser_hands_back_to_the_widget(self):
        a = self.app
        a.wanted(); a.wake.clear()
        a.on_usage(ORG, None, None, 403)
        self.assertTrue(a.wake.is_set())
        self.assertFalse(a._browser_active())
        self.assertEqual(a.wanted(), {"due": False})                        # not asked again at once
        a.browser_pause = 0
        self.assertTrue(a.wanted()["due"])

    def test_answer_for_another_account_is_dropped(self):
        self.app.on_usage(OTHER, usage(80), None)
        self.assertIsNone(self.app.snap)

    def test_new_install_takes_the_browsers_account(self):
        a = self.app
        a.key, a.org, a.login_bad = "", "", True
        self.assertEqual(a.wanted()["org"], "")
        a.on_usage(ORG, usage(12), ACCOUNTS)
        self.assertEqual((a.org, self.pct(), a.view().state), (ORG, 12, "ok"))

    def test_expired_login_does_not_matter_while_the_browser_works(self):
        a = self.app
        a.wanted(); a._expired("key")
        self.assertFalse(a.login_bad)
        a.browser_until = 0; a._expired("key")
        self.assertTrue(a.login_bad)

    def test_widget_asks_claude_only_without_a_browser(self):
        a, calls = self.app, []
        def get(key, path=""):
            calls.append(path)
            return usage(5) if path else ACCOUNTS
        with mock.patch.object(a.api, "get", side_effect=get), mock.patch.object(t, "MIN_GAP", 0.01), \
                mock.patch.object(t, "RETRY_SECONDS", 0.03), mock.patch.object(t, "POLL_SECONDS", 0.03):
            a.browser_until = time.monotonic() + 0.5
            poll = threading.Thread(target=a._poll, daemon=True)
            poll.start()
            time.sleep(0.25)
            self.assertEqual(calls, [])
            time.sleep(0.6)
            self.assertIn(f"/{ORG}/usage", calls)
            self.assertEqual(calls.count(""), 1)                            # the account list only once an hour
            a.browser_until = float("inf"); time.sleep(0.1); calls.clear()
            a.refresh(); time.sleep(0.15)                                   # a refresh tries both ways
            self.assertEqual((calls, a.checking), ([f"/{ORG}/usage"], False))
            a._browser_active = mock.Mock(side_effect=SystemExit)           # ends the thread
            a.wake.set(); poll.join(5)
            self.assertFalse(poll.is_alive())

if __name__ == "__main__":
    unittest.main()
