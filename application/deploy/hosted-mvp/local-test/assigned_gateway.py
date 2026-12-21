"""Exact-host browser boundary for the isolated Docker profile."""

from contextlib import closing
from http import HTTPStatus
from http.client import HTTPConnection
from http.cookies import CookieError, SimpleCookie
from pathlib import Path
from common import LOCAL_LOGIN_HOST, is_valid_container_name, is_valid_local_host
import json

from app.modules.host_agent.infrastructure.docker_engine import UnixConnection

LOGIN = LOCAL_LOGIN_HOST
CHALLENGE = "__Host-epm-source-challenge"
SESSION = "__Host-epm-session"
MAX_FORM = 4096
MAX_BODY = 16 * 1024 * 1024
ACTIONS = {"/auth/start": "begin", "/callback": "callback", "/auth/complete": "complete"}
DENIED = {"forwarded", "transfer-encoding"}


def exchange(host, data):
    if not Path("/mail-channel/open.sock").is_socket():
        raise ValueError
    with closing(UnixConnection("/mail-channel/open.sock")) as conn:
        conn.request("POST", "/flow", headers={"Host": host}, body=json.dumps(data))
        result = conn.getresponse()
        if result.status != HTTPStatus.OK:
            raise ValueError
        return json.loads(result.read(MAX_FORM))


def request_body(handler, limit):
    sizes = handler.headers.get_all("Content-Length", [])
    if len(sizes) > 1:
        raise ValueError
    size = int(sizes[0]) if sizes else 0
    if not 0 <= size <= limit:
        raise ValueError
    return handler.rfile.read(size)


def auth(handler, host):
    if (host == LOGIN) != (handler.path == "/callback"):
        raise ValueError
    if handler.command == "GET":
        handler.send_response(200)
        handler.send_header("Content-Type", "text/html; charset=utf-8")
        handler.send_header("Cache-Control", "no-store")
        handler.send_header("Referrer-Policy", "no-referrer")
        handler.end_headers()
        handler.wfile.write(Path(__file__).with_name("assigned_login.html").read_bytes())
        return
    if handler.command != "POST":
        raise ValueError
    data = json.loads(request_body(handler, MAX_FORM))
    try:
        cookies = SimpleCookie("; ".join(handler.headers.get_all("Cookie", [])))
    except CookieError as exc:
        raise ValueError("Invalid cookie header") from exc
    data["action"] = ACTIONS[handler.path]
    if data["action"] == "complete":
        data["nonce"] = cookies[CHALLENGE].value
    result = exchange(host, data)
    handler.send_response(200)
    for field, name, ttl in (("nonce", CHALLENGE, 60), ("session", SESSION, 28800)):
        if field in result:
            value = result.pop(field)
            handler.send_header(
                "Set-Cookie",
                f"{name}={value}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age={ttl}",
            )
    handler.send_header("Cache-Control", "no-store")
    handler.send_header("Content-Type", "application/json")
    handler.end_headers()
    handler.wfile.write(json.dumps(result).encode())


_HOP_HEADERS = {
    "connection",
    "host",
    "origin",
    "content-length",
    "proxy-authorization",
    "upgrade",
}


def _forward_headers(conn, handler, origin, body):
    cookies = []
    for k, v in handler.headers.items():
        low = k.lower()
        if low in _HOP_HEADERS:
            continue
        if low == "cookie":
            cookies.append(v)
        else:
            conn.putheader(k, v)
    if cookies:
        conn.putheader("Cookie", "; ".join(cookies))
    conn.putheader("Host", origin[8:])
    conn.putheader("X-Forwarded-Proto", "https")
    if handler.headers.get("Origin"):
        conn.putheader("Origin", origin)
    if body or handler.command in {"POST", "PUT", "PATCH"}:
        conn.putheader("Content-Length", str(len(body)))


def business(handler, name, host):
    if not exchange(host, {"action": "active"}).get("active"):
        raise ValueError
    origin = "https://" + host.split(".")[0] + ".epm.local"
    body = request_body(handler, MAX_BODY)
    with closing(HTTPConnection(name, 8001, timeout=30)) as conn:
        conn.putrequest(handler.command, handler.path, skip_host=True)
        _forward_headers(conn, handler, origin, body)
        conn.endheaders(body if body else None)
        reply = conn.getresponse()
        handler.send_response(reply.status)
        for key, value in reply.getheaders():
            if key.lower() not in {"transfer-encoding", "connection", "strict-transport-security"}:
                handler.send_header(key, value)
        handler.end_headers()
        while chunk := reply.read(65536):
            handler.wfile.write(chunk)


def route(handler, root, generation):
    host = handler.headers.get("Host", "")
    origin = handler.headers.get_all("Origin", [])
    if (
        handler.headers.get_all("Host") != [host]
        or not is_valid_local_host(host)
        or any(k.lower() in DENIED or k.lower().startswith("x-forwarded-") for k in handler.headers)
        or (origin or handler.command != "GET")
        and origin != ["http://" + host]
        or not handler.path.startswith("/")
        or handler.path.startswith("//")
    ):
        raise ValueError
    if host == LOGIN:
        return auth(handler, host)
    path = root / host.split(".")[0]
    if not path.is_file():
        return handler.send_error(404)
    name = path.read_text()
    if not is_valid_container_name(name):
        raise ValueError
    marker = root / (".verified-" + path.name)
    if not marker.is_file() or marker.read_text() != generation + ":" + name:
        return handler.send_error(403)
    if handler.path in ACTIONS:
        return auth(handler, host)
    return business(handler, name, host)
