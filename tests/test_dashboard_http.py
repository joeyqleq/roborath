"""Offline tests for the private dashboard HTTP transport."""
import base64
from contextlib import contextmanager
from http.client import HTTPConnection
from urllib.parse import parse_qs, urlencode, urlsplit
import re
import threading

import pytest

from dashboard_http import make_server

TOKEN = "test-only-token-" + "x" * 32
AUTH = "Basic " + base64.b64encode(("owner:" + TOKEN).encode()).decode()


@contextmanager
def running(tmp_path):
    calls = []

    def render(db, csrf, query):
        calls.append(("render", query))
        return '<html><input name="csrf" value="' + csrf + '"></html>'

    def update(db, data):
        calls.append(("update", data))
        if data.get("action") == ["bad"]:
            raise ValueError("Invalid <value>")
        return {"notice": "Saved"}

    server = make_server(str(tmp_path / "test.db"), TOKEN, render, update, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server.server_address[1], calls
    finally:
        server.shutdown()
        server.server_close()
        thread.join()


def request(port, method, path, body=None, headers=None):
    conn = HTTPConnection("127.0.0.1", port, timeout=5)
    try:
        conn.request(method, path, body=body, headers=headers or {})
        response = conn.getresponse()
        return response.status, dict(response.getheaders()), response.read().decode()
    finally:
        conn.close()


def login(port):
    status, headers, ticket = request(port, "POST", "/desktop", b"", {
        "Authorization": AUTH, "X-RoboRath-Desktop": "1"})
    assert status == 200 and re.fullmatch(r"[A-Za-z0-9_-]{40,64}", ticket)
    assert TOKEN not in ticket
    status, headers, _ = request(port, "GET", "/open?ticket=" + ticket)
    assert status == 303 and headers["Location"] == "/"
    cookie = headers["Set-Cookie"]
    assert "HttpOnly" in cookie and "SameSite=Strict" in cookie and "Max-Age=43200" in cookie
    return cookie.split(";")[0], ticket


def test_login_replay_and_headers(tmp_path):
    with running(tmp_path) as (port, calls):
        status, headers, body = request(port, "GET", "/")
        assert status == 401 and "desktop launcher" in body
        assert "WWW-Authenticate" not in headers
        assert headers["Cache-Control"] == "no-store"
        assert headers["Referrer-Policy"] == "no-referrer"
        assert "default-src 'none'" in headers["Content-Security-Policy"]
        assert request(port, "POST", "/desktop", b"", {"Authorization": AUTH})[0] == 403
        cookie, ticket = login(port)
        assert request(port, "GET", "/open?ticket=" + ticket)[0] == 401
        status, _, body = request(port, "GET", "/", headers={"Cookie": cookie})
        assert status == 200 and TOKEN not in body
        assert request(port, "GET", "/?token=" + TOKEN)[0] == 401
        assert request(port, "GET", "/", headers={"Host": "evil.example", "Cookie": cookie})[0] == 403
        assert request(port, "GET", "/", headers={"Authorization": AUTH})[0] == 200


def test_forms_csrf_logout_and_errors(tmp_path):
    with running(tmp_path) as (port, calls):
        cookie, _ = login(port)
        headers = {"Cookie": cookie}
        _, _, page = request(port, "GET", "/", headers=headers)
        csrf = re.search(r'value="([^"]+)"', page).group(1)
        headers["Content-Type"] = "application/x-www-form-urlencoded"
        def post(data, extra=None):
            return request(port, "POST", "/", urlencode(data), {**headers, **(extra or {})})
        assert post({"action": "test"})[0] == 403
        assert post({"action": "test", "csrf": "wrong"})[0] == 403
        assert post({"action": "test", "csrf": csrf}, {"Origin": "http://evil.example"})[0] == 403
        status, h, _ = post({"action": "bad", "csrf": csrf, "tab": "profiles", "scope": "123", "profile": "safe"})
        assert status == 303
        query = parse_qs(urlsplit(h["Location"]).query)
        assert query == {"tab": ["profiles"], "scope": ["123"], "profile": ["safe"], "error": ["Invalid <value>"]}
        assert post({"action": "test", "csrf": csrf})[0] == 303
        assert post({"action": "logout", "csrf": csrf})[0] == 303
        assert request(port, "GET", "/", headers={"Cookie": cookie})[0] == 401
        assert sum(kind == "update" for kind, _ in calls) == 2


def test_limits_and_separate_sessions(tmp_path):
    with running(tmp_path) as (port, _):
        cookie, _ = login(port)
        other, _ = login(port)
        def csrf(c):
            return re.search(r'value="([^"]+)"', request(port, "GET", "/", headers={"Cookie": c})[2]).group(1)
        first, second = csrf(cookie), csrf(other)
        assert first != second
        headers = {"Cookie": cookie, "Content-Type": "application/x-www-form-urlencoded"}
        assert request(port, "POST", "/", urlencode({"csrf": second}), headers)[0] == 403
        assert request(port, "POST", "/", "a" * 65537, headers)[0] == 413
        data = urlencode({"csrf": first, **{"field" + str(i): "v" for i in range(100)}})
        assert request(port, "POST", "/", data, headers)[0] == 303
        assert request(port, "GET", "/style.css")[0] == 401
