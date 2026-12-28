import sys, unittest
from pathlib import Path
from unittest import mock
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import requests
import claude_tracker as t

def answer(code, body=b"{}", kind="application/json"):
    r = requests.Response()
    r.status_code, r._content, r.headers["Content-Type"] = code, body, kind
    return r

class Session(unittest.TestCase):
    def call(self, result):
        """The session used before and after one request."""
        api = t.Api()
        before = api.http
        with mock.patch.object(before, "get", side_effect=[result]):
            try:
                api.get("key", "/usage")
            except Exception as exc:
                return before is api.http, type(exc)
        return before is api.http, None

    def test_new_session_after_a_failure(self):
        # A session refused by Cloudflare stayed refused until the widget was restarted.
        self.assertEqual(self.call(answer(403, b"<html>", "text/html")), (False, requests.HTTPError))
        self.assertEqual(self.call(requests.ConnectionError()), (False, requests.ConnectionError))
        self.assertEqual(self.call(answer(200, b"<html>", "text/html"))[0], False)

    def test_same_session_otherwise(self):
        self.assertEqual(self.call(answer(200)), (True, None))
        self.assertEqual(self.call(answer(403)), (True, t.LoginExpired))

    def test_login_is_sent_with_the_new_session(self):
        api = t.Api()
        with mock.patch.object(requests.Session, "get", side_effect=[answer(403, b"", "text/html"), answer(200)]):
            self.assertRaises(requests.HTTPError, api.get, "key")
            self.assertEqual(api.get("key"), {})
        self.assertEqual(api.http.cookies.get("sessionKey"), "key")

if __name__ == "__main__":
    unittest.main()
