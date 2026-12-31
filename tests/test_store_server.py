import json, os, sqlite3, sys, tempfile, threading, time, unittest, urllib.error, urllib.request
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import tracker_install as install, tracker_server as server, tracker_store as store

EXT = "chrome-extension://" + "a" * 32
ORG = "12345678-1234-1234-1234-123456789abc"

class Store(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory(); self.addCleanup(self.dir.cleanup)
        self.path = Path(self.dir.name) / "sub" / "config.json"

    def test_key_is_encrypted_and_survives_reload(self):
        store.Config(self.path).session_key = "sk-ant-dummy"
        self.assertNotIn("sk-ant-dummy", self.path.read_text())
        self.assertEqual(store.Config(self.path).session_key, "sk-ant-dummy")

    def test_v1_plain_key_is_migrated(self):
        self.path.parent.mkdir(); self.path.write_text(json.dumps({"org_id": ORG, "session_key": "sk-old"}))
        c = store.Config(self.path)
        self.assertEqual((c.session_key, c.get("org_id")), ("sk-old", ORG))
        self.assertNotIn("sk-old", self.path.read_text())

    def test_corrupt_files(self):
        self.path.parent.mkdir()
        for text in ("{oops", "[]", '{"session_key_enc": "zzz"}'):
            self.path.write_text(text)
            self.assertEqual(store.Config(self.path).session_key, "")

    def test_firefox(self):
        prof = Path(self.dir.name) / "Profiles" / "x.default"; prof.mkdir(parents=True)
        db = sqlite3.connect(prof / "cookies.sqlite")
        db.execute("CREATE TABLE moz_cookies (name, value, host)")
        db.executemany("INSERT INTO moz_cookies VALUES (?,?,?)", [
            ("sessionKey", "real", ".claude.ai"), ("lastActiveOrg", ORG, ".claude.ai"),
            ("sessionKey", "evil", "notclaude.ai")])
        db.commit(); db.close()
        self.assertEqual(store.firefox_login(prof.parent), ("real", ORG))
        self.assertEqual(store.firefox_login(Path(self.dir.name) / "none"), ("", ""))

class Unpacked(unittest.TestCase):
    def test_only_dead_folders_are_removed(self):
        from unittest import mock
        with tempfile.TemporaryDirectory() as tmp:
            names = ("_MEI1", "_MEI2", "_MEI3", "_MEI4", "dead_MEI5", "other")
            dead, running, starting, own, half_removed, other = [Path(tmp) / n for n in names]
            for d in (dead, running, starting, own, half_removed, other):
                d.mkdir(); (d / "a.dll").write_text("x")
                if d != starting:
                    os.utime(d, (time.time() - 9999,) * 2)
            with open(running / "a.dll"), mock.patch.object(install, "UNPACK_DIR", Path(tmp)), \
                    mock.patch.object(sys, "_MEIPASS", str(own), create=True):
                install.remove_dead_unpacked()
            self.assertEqual({d.name for d in Path(tmp).iterdir()}, {"_MEI2", "_MEI3", "_MEI4", "other"})
            self.assertTrue((running / "a.dll").exists())

    def test_exe_unpacks_where_the_cleanup_looks(self):
        spec = Path(install.__file__).with_name("ClaudeTracker.spec").read_text("utf-8")
        inside = install.UNPACK_DIR.relative_to(install.LOCALAPPDATA)
        self.assertIn(rf"runtime_tmpdir=r'%LOCALAPPDATA%\{inside}'", spec)

class App:
    def __init__(self): self.calls = []
    def status(self): return {"pct": 27.0, "auth": True}
    def wanted(self): return {"due": False}
    def on_login(self, k, o): self.calls.append(("login", k, o))
    def on_usage(self, *a): self.calls.append(("usage", *a))
    def on_register(self, i): self.calls.append(("register", i))
    def show(self): self.calls.append(("show",))
    def quit(self): self.calls.append(("quit",))

class Server(unittest.TestCase):
    def setUp(self):
        self.app = App(); self.srv = server.make_server(self.app, 0)
        self.port = self.srv.server_address[1]
        threading.Thread(target=self.srv.serve_forever, kwargs={"poll_interval": .02}, daemon=True).start()
        self.addCleanup(self.srv.server_close); self.addCleanup(self.srv.shutdown)

    def call(self, path, body=None, **headers):
        headers = {k.replace("_", "-"): v for k, v in headers.items()}
        data = body if isinstance(body, bytes) else None if body is None else json.dumps(body).encode()
        req = urllib.request.Request(f"http://127.0.0.1:{self.port}{path}", data=data, headers=headers)
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5) as r:
                return r.status, r.headers.get("Access-Control-Allow-Origin")
        except urllib.error.HTTPError as e:
            e.close(); return e.code, e.headers.get("Access-Control-Allow-Origin")

    LOGIN = {"sessionKey": "sk-ant-dummy", "lastActiveOrg": ORG}

    def test_extension_accepted(self):
        self.assertEqual(self.call("/status", Origin=EXT), (200, EXT))
        self.assertEqual(self.call("/cookies", self.LOGIN, Origin=EXT)[0], 200)
        self.assertEqual(self.call("/register?id=" + "b" * 32)[0], 200)
        self.assertEqual(self.app.calls, [("login", "sk-ant-dummy", ORG), ("register", "b" * 32)])

    def test_websites_refused(self):
        for h in ({"Origin": "https://evil.example"}, {"Origin": "null"}, {"Sec_Fetch_Site": "cross-site"},
                  {"Host": "evil.example:9871"}, {"Origin": EXT + ".evil.example"}):
            for path, body in (("/status", None), ("/register?id=" + "b" * 32, None), ("/cookies", self.LOGIN),
                               ("/quit", {}), ("/wanted", None), ("/usage", {"org": ORG, "usage": {}})):
                self.assertEqual(self.call(path, body, **h), (403, None), (h, path))
        self.assertEqual(self.app.calls, [])

    def test_usage_from_the_extension(self):
        self.assertEqual(self.call("/wanted", Origin=EXT), (200, EXT))
        self.assertEqual(self.call("/usage", {"org": ORG, "usage": {"a": 1}, "accounts": []}, Origin=EXT)[0], 200)
        self.assertEqual(self.call("/usage", {"org": ORG, "error": 403}, Origin=EXT)[0], 200)
        self.assertEqual(self.app.calls, [("usage", ORG, {"a": 1}, [], 0), ("usage", ORG, None, None, 403)])
        self.app.calls.clear()
        for body in (b"", b"{", [], {}, {"org": "../x", "usage": {}}, {"org": 5, "usage": {}}, {"org": ORG, "usage": []},
                     {"org": ORG, "usage": {}, "accounts": {}}, {"org": ORG, "error": "x"}):
            self.assertEqual(self.call("/usage", body)[0], 400, body)
        self.assertEqual(self.app.calls, [])

    def test_bad_login_payloads(self):
        for body in (b"", b"{", [], {}, {"sessionKey": "sk-ant-dummy", "lastActiveOrg": "../../x"},
                     {"sessionKey": "a\r\nX: y-long", "lastActiveOrg": ORG}):
            self.assertEqual(self.call("/cookies", body)[0], 400)
        try:
            self.assertEqual(self.call("/cookies", b"x" * 70000)[0], 400)
        except OSError:
            pass                        # refused without reading it all
        self.assertEqual(self.app.calls, [])

    def test_control_needs_header(self):
        self.assertEqual(self.call("/quit", {})[0], 403)
        self.assertEqual(self.call("/show", {}, X_Claude_Tracker="1")[0], 200)
        end = time.time() + 5                       # the server answers first, then acts
        while not self.app.calls and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(self.app.calls, [("show",)])

    def test_install_client_talks_to_server(self):
        old, install.PORT = install.PORT, self.port
        try:
            self.assertTrue(install.call_widget("/status"))
            self.assertTrue(install.call_widget("/show", {}))
            self.assertFalse(install.call_widget("/nope"))
        finally:
            install.PORT = old

    def test_port_is_exclusive(self):
        with self.assertRaises(OSError):
            server.make_server(self.app, self.port)

if __name__ == "__main__":
    unittest.main()
