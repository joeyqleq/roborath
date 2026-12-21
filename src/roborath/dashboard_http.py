"""Private loopback HTTP transport for the RoboRath control room."""
import base64
from contextlib import closing
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import re
import secrets
import sqlite3
import threading
import time
from urllib.parse import parse_qs, urlencode, urlsplit

ASSETS = {"/style.css": ("dashboard.css", "text/css; charset=utf-8"),
          "/app.js": ("dashboard.js", "text/javascript; charset=utf-8")}
COOKIE = "roborath_session"
MAX_BODY = 65536
SESSION_TTL = 12 * 60 * 60
TICKET_TTL = 45
CSP = ("default-src 'none'; style-src 'self'; script-src 'self'; "
       "img-src 'self'; connect-src 'self'; form-action 'self'; "
       "frame-ancestors 'none'; base-uri 'none'")
LOGIN = """<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>RoboRath control room</title>
</head><body><main><h1>RoboRath control room</h1>
<p>To sign in, double-click the RoboRath desktop launcher.</p>
<p>Then return to the browser window it opens.</p></main></body></html>"""


def make_server(path, token, render, update, port=8730):
    """Create a loopback server. The caller owns its lifetime."""
    if len(token) < 24:
        raise ValueError("Dashboard token must contain at least 24 characters")
    expected = ("Basic " + base64.b64encode(("owner:" + token).encode()).decode()).encode()
    basic_csrf = secrets.token_urlsafe(32)
    tickets, sessions = {}, {}
    lock = threading.Lock()

    def prune(now):
        for store in (tickets, sessions):
            for key, entry in list(store.items()):
                if entry[0] <= now:
                    del store[key]

    def bounded_insert(store, key, entry, limit):
        while len(store) >= limit:
            del store[next(iter(store))]
        store[key] = entry

    class Handler(BaseHTTPRequestHandler):
        server_version = "RoboRath"
        sys_version = ""

        def log_message(self, format, *args):
            # Request targets can contain one-use tickets.
            pass

        def reply(self, status, body=b"", content_type="text/plain; charset=utf-8", headers=()):
            if isinstance(body, str):
                body = body.encode()
            self.send_response(status)
            for name, value in (("Content-Type", content_type), ("Content-Length", str(len(body))),
                                ("Cache-Control", "no-store"), ("Referrer-Policy", "same-origin" if status == 200 else "no-referrer"),
                                ("Content-Security-Policy", CSP), ("X-Content-Type-Options", "nosniff"),
                                ("X-Frame-Options", "DENY"), *headers):
                self.send_header(name, value)
            self.end_headers()
            if body:
                self.wfile.write(body)

        def target(self):
            hosts = self.headers.get_all("Host", [])
            port_number = self.server.server_address[1]
            allowed = {f"localhost:{port_number}", f"127.0.0.1:{port_number}"}
            if port_number == 80:
                allowed.update(("localhost", "127.0.0.1"))
            if len(hosts) != 1 or hosts[0].lower() not in allowed:
                self.reply(403, "Invalid host")
                return None
            if not self.path.startswith("/") or self.path.startswith("//"):
                self.reply(400, "Invalid request")
                return None
            parsed = urlsplit(self.path)
            if parsed.fragment or parsed.scheme or parsed.netloc:
                self.reply(400, "Invalid request")
                return None
            return parsed

        def basic(self):
            values = self.headers.get_all("Authorization", [])
            return len(values) == 1 and secrets.compare_digest(values[0].encode(), expected)

        def session_key(self):
            try:
                cookie = SimpleCookie()
                cookie.load(self.headers.get("Cookie", ""))
                return cookie[COOKIE].value if COOKIE in cookie else ""
            except CookieError:
                return ""

        def auth(self):
            if self.basic():
                return basic_csrf
            key = self.session_key()
            with lock:
                prune(time.monotonic())
                entry = sessions.get(key)
                return entry[1] if entry else None

        def redirect(self, location, headers=()):
            self.reply(303, headers=(("Location", location), *headers))

        def do_GET(self):
            target = self.target()
            if target is None:
                return
            if target.path == "/open":
                try:
                    query = parse_qs(target.query, max_num_fields=2, strict_parsing=True)
                except ValueError:
                    return self.reply(400, "Invalid ticket")
                ticket = query.get("ticket", [""])[0]
                if set(query) != {"ticket"} or len(query["ticket"]) != 1:
                    return self.reply(400, "Invalid ticket")
                with lock:
                    now = time.monotonic()
                    prune(now)
                    entry = tickets.pop(ticket, None)
                    if entry:
                        key, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
                        bounded_insert(sessions, key, (now + SESSION_TTL, csrf), 256)
                if not entry:
                    return self.reply(401, LOGIN, "text/html; charset=utf-8")
                return self.redirect("/", (("Set-Cookie", f"{COOKIE}={key}; Path=/; HttpOnly; SameSite=Strict; Max-Age={SESSION_TTL}"),))
            csrf = self.auth()
            if csrf is None:
                return self.reply(401, LOGIN, "text/html; charset=utf-8")
            if target.path in ASSETS and not target.query:
                filename, mime = ASSETS[target.path]
                try:
                    body = Path(__file__).with_name(filename).read_bytes()
                except OSError:
                    return self.reply(404, "Asset unavailable")
                return self.reply(200, body, mime)
            if target.path != "/":
                return self.reply(404, "Not found")
            try:
                query = parse_qs(target.query, max_num_fields=32)
            except ValueError:
                return self.reply(400, "Invalid query")
            # Only application navigation parameters reach the renderer.
            query = {k: v for k, v in query.items() if k in {"tab", "scope", "profile", "notice", "error"}}
            try:
                with closing(sqlite3.connect(path, timeout=4)) as db:
                    page = render(db, csrf, query)
            except sqlite3.Error:
                return self.reply(503, "Bot database unavailable")
            return self.reply(200, page, "text/html; charset=utf-8")

        def do_POST(self):
            target = self.target()
            if target is None:
                return
            if target.query:
                return self.reply(400, "Invalid request")
            origin = self.headers.get("Origin")
            if origin and origin.lower() != "http://" + self.headers["Host"].lower():
                return self.reply(403, "Invalid origin")
            lengths = self.headers.get_all("Content-Length", [])
            if self.headers.get("Transfer-Encoding") or len(lengths) != 1 or not lengths[0].isdigit():
                return self.reply(400, "Invalid length")
            if len(lengths[0])>10:
                return self.reply(413, "Request too large")
            size = int(lengths[0])
            if size > MAX_BODY:
                return self.reply(413, "Request too large")
            if target.path == "/desktop":
                if not self.basic() or self.headers.get("X-RoboRath-Desktop") != "1" or size != 0:
                    return self.reply(403, "Forbidden")
                with lock:
                    now = time.monotonic()
                    prune(now)
                    ticket = secrets.token_urlsafe(32)
                    bounded_insert(tickets, ticket, (now + TICKET_TTL,), 256)
                return self.reply(200, ticket)
            if target.path != "/":
                return self.reply(404, "Not found")
            csrf = self.auth()
            if csrf is None:
                return self.reply(401, "Sign in using the desktop launcher")
            if not 0 < size <= MAX_BODY:
                return self.reply(400, "Invalid length")
            if self.headers.get_content_type() != "application/x-www-form-urlencoded":
                return self.reply(415, "Invalid content type")
            try:
                self.connection.settimeout(5)
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("Incomplete request")
                data = parse_qs(raw.decode("utf-8"), keep_blank_values=True, max_num_fields=2048)
            except (ValueError, OSError):
                return self.reply(400, "Invalid form")
            supplied = data.get("csrf", [])
            if len(supplied) != 1 or not secrets.compare_digest(supplied[0].encode(), csrf.encode()):
                return self.reply(403, "Invalid CSRF token")
            if data.get("action") == ["logout"]:
                with lock:
                    sessions.pop(self.session_key(), None)
                return self.redirect("/", (("Set-Cookie", f"{COOKIE}=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"),))
            nav = {}
            for key in ("tab", "scope", "profile"):
                value = data.get(key, [""])[0]
                if re.fullmatch(r"[A-Za-z0-9_:-]{1,100}" if key=="scope" else r"[A-Za-z0-9_-]{1,100}", value):
                    nav[key] = value
            try:
                with closing(sqlite3.connect(path, timeout=4)) as db:
                    if data.get("action")==["archive"]:
                        data["tab"] = ["archive"]
                        return self.reply(200, render(db,csrf,data),"text/html; charset=utf-8")
                    result = update(db, data)
                if isinstance(result, dict):
                    for key, value in result.items():
                        if key in {"tab", "scope", "profile", "notice"} and isinstance(value, str):
                            nav[key] = value
            except ValueError as exc:
                nav["error"] = str(exc)[:300] or "Invalid control"
            except sqlite3.Error:
                return self.reply(503, "Bot database unavailable")
            return self.redirect("/" + ("?" + urlencode(nav) if nav else ""))

    return ThreadingHTTPServer(("127.0.0.1", port), Handler)


def serve(path, token, render, update, port=8730):
    with make_server(path, token, render, update, port) as server:
        server.serve_forever()
