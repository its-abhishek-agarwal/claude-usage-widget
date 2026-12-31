"""Local HTTP server on 127.0.0.1. The browser extension talks to the widget here."""
from __future__ import annotations

import json
import logging
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

log = logging.getLogger("tracker")

PORT     = 9871
MAX_BODY = 64 * 1024
ORG_ID   = r"[0-9a-fA-F\-]{36}"
CONTROL_HEADER = "X-Claude-Tracker"     # web pages cannot send this without our permission


def is_extension(origin) -> bool:
    return bool(re.fullmatch(r"chrome-extension://[a-p]{32}", origin or ""))


def request_allowed(headers, port: int = PORT) -> bool:
    """Accept the extension and local programs. Refuse web pages."""
    if headers.get("Host") not in (f"127.0.0.1:{port}", f"localhost:{port}"):
        return False                    # DNS rebinding
    origin = headers.get("Origin")
    if origin:
        return is_extension(origin)
    return headers.get("Sec-Fetch-Site") in (None, "none", "same-origin")


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    # On Windows, address reuse lets two programs share a port and split requests.
    allow_reuse_address = False


def make_server(app, port: int = PORT) -> ThreadingHTTPServer:
    """`app` provides status(), wanted(), on_login(key, org), on_register(id), show(), quit(),
    on_usage(org, usage, accounts, error)."""

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def _reply(self, code: int, data: dict):
            body = json.dumps(data).encode()
            self.send_response(code)
            origin = self.headers.get("Origin")
            if is_extension(origin):
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Vary", "Origin")
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _allowed(self) -> bool:
            if request_allowed(self.headers, self.server.server_address[1]):
                return True
            log.warning("Refused %s from %s", urlparse(self.path).path, self.headers.get("Origin") or "a web page")
            self._reply(403, {"error": "forbidden"})
            return False

        def do_OPTIONS(self):
            if self._allowed():
                self._reply(200, {"ok": True})

        def do_GET(self):
            url = urlparse(self.path)
            if not self._allowed():
                return
            if url.path == "/status":
                self._reply(200, app.status())
            elif url.path == "/wanted":
                self._reply(200, app.wanted())
            elif url.path == "/register":
                ext_id = (parse_qs(url.query).get("id") or [""])[0].strip()
                if not re.fullmatch(r"[a-p]{32}", ext_id):
                    return self._reply(400, {"error": "bad id"})
                app.on_register(ext_id)
                self._reply(200, {"ok": True})
            else:
                self._reply(404, {"error": "not found"})

        def _body(self) -> bytes:
            """Read the body first, so a refusal is not lost to a connection reset."""
            try:
                length = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return b""
            return self.rfile.read(length) if 0 < length <= MAX_BODY else b""

        def do_POST(self):
            body = self._body()
            if not self._allowed():
                return
            if self.path in ("/show", "/quit"):
                if self.headers.get(CONTROL_HEADER) != "1":
                    return self._reply(403, {"error": "forbidden"})
                self._reply(200, {"ok": True})
                return app.show() if self.path == "/show" else app.quit()
            if self.path == "/usage":
                return self._usage(body)
            if self.path != "/cookies":
                return self._reply(404, {"error": "not found"})
            try:
                data = json.loads(body)
                key, org = str(data["sessionKey"]).strip(), str(data["lastActiveOrg"]).strip()
                # Both end up in a request to claude.ai, so allow only safe characters.
                if not re.fullmatch(r"[\w.\-%~+/=]{8,4096}", key) or not re.fullmatch(ORG_ID, org):
                    raise ValueError("format")
            except (ValueError, KeyError, TypeError) as exc:
                log.warning("Login from the browser refused: %s", type(exc).__name__)   # never log the content
                return self._reply(400, {"error": "bad request"})
            app.on_login(key, org)
            self._reply(200, {"ok": True})

        def _usage(self, body: bytes):
            try:
                data = json.loads(body)
                org, usage, accounts, error = data["org"], data.get("usage"), data.get("accounts"), data.get("error", 0)
                if not (re.fullmatch(ORG_ID, org) and isinstance(usage, (dict, type(None)))
                        and isinstance(accounts, (list, type(None))) and isinstance(error, int)):
                    raise ValueError("format")
            except (ValueError, KeyError, TypeError, AttributeError) as exc:
                log.warning("Usage from the browser refused: %s", type(exc).__name__)
                return self._reply(400, {"error": "bad request"})
            app.on_usage(org, usage, accounts, error)
            self._reply(200, {"ok": True})

        def log_message(self, *a):
            pass

    return _Server(("127.0.0.1", port), Handler)
