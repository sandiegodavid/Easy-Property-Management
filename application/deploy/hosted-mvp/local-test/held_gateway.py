"""Loopback denial gateway. Private Unix probes never forward arbitrary paths."""

from assigned_gateway import route
from common import is_valid_container_name, is_valid_local_host
from http import HTTPStatus
from http.client import HTTPConnection
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from secrets import token_hex
from time import sleep


import local_observation
import re
from socketserver import ThreadingUnixStreamServer, UnixStreamServer
from threading import Thread

MAX_COMMAND = 4096
ROOT = Path("/routes")
SOCKET = Path("/probe/gateway.sock")


def check(name, host, path):
    conn = HTTPConnection(name, 8000, timeout=10)
    try:
        if path == "/identity":
            conn.request("GET", "/internal/identity", headers={"Host": host})
            result = conn.getresponse()
            if result.status != HTTPStatus.OK:
                raise ValueError
            return result.read(65)
        conn.request("GET", "/api/operator/bootstrap", headers={"Host": host})
        response = conn.getresponse()
        response.read()
        if response.status != HTTPStatus.FORBIDDEN:
            raise ValueError
        conn.request("GET", "/internal/verify", headers={"Host": host})
        result = conn.getresponse()
        if result.status != HTTPStatus.OK:
            raise ValueError
        digest = result.read(65)
        if path == "/":
            return digest
        if path not in ("/inspect", "/capture") and not re.fullmatch(
            r"/revision/[1-9][0-9]{0,15}", path
        ):
            raise ValueError
        conn.request(
            "POST" if path == "/capture" else "GET", "/internal" + path, headers={"Host": host}
        )
        response = conn.getresponse()
        if response.status == HTTPStatus.NO_CONTENT:
            return None
        if response.status != HTTPStatus.OK:
            raise ValueError
        return response.read(1024)
    finally:
        conn.close()


class Gateway(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def forward_claim(self, host):
        try:
            if not is_valid_local_host(host):
                raise ValueError
            name = (ROOT / host.split(".")[0]).read_text()
            size = int(self.headers["Content-Length"])
            if not is_valid_container_name(name) or not 0 < size <= MAX_COMMAND:
                raise ValueError
            conn = HTTPConnection(name, 8000, timeout=16)
            try:
                conn.request(
                    "POST", "/internal/claim", body=self.rfile.read(size), headers={"Host": host}
                )
                response = conn.getresponse()
                self.send_response(response.status)
                self.end_headers()
                self.wfile.write(response.read(4096))
            finally:
                conn.close()
        except ValueError, KeyError, TypeError, FileNotFoundError:
            self.send_error(403)
        except OSError:
            self.send_error(503)

    def do_POST(self):
        if isinstance(self.server, UnixStreamServer):
            if self.path == "/claim":
                return self.forward_claim(self.headers.get("Host", ""))
            self.send_error(403)
            return
        return self.browser()

    def browser(self):
        if isinstance(self.server, UnixStreamServer):
            self.send_error(403)
            return
        try:
            return route(self, ROOT, generation)
        except ValueError, TypeError, KeyError:
            self.send_error(403)
        except OSError:
            self.send_error(503)

    do_PATCH = browser
    do_PUT = browser
    do_DELETE = browser

    def do_GET(self):
        if not isinstance(self.server, UnixStreamServer):
            return self.browser()
        host = self.headers.get("Host", "")
        origin = self.headers.get_all("Origin")
        if (
            self.headers.get_all("Host") != [host]
            or origin
            and origin != ["http://" + host]
            or not is_valid_local_host(host)
        ):
            self.send_error(403)
            return
        route_file = ROOT / host.split(".")[0]
        if not route_file.is_file():
            self.send_error(404)
            return
        name = route_file.read_text()
        try:
            if not is_valid_container_name(name):
                raise ValueError
            digest = check(name, host, self.path)
        except OSError, ValueError:
            self.send_error(503)
            return
        if digest is None:
            self.send_response(204)
            self.end_headers()
            return
        self.send_response(200)
        self.end_headers()
        self.wfile.write(digest)


GENERATION = SOCKET.with_name("generation")
READY = ROOT / ".gateway-ready"


if __name__ == "__main__":
    generation = token_hex(32)
    GENERATION.write_text(generation)
    local_observation.listen(
        local_observation.ASSIGNED, lambda host: local_observation.gateway_read(ROOT, host)
    )
    SOCKET.unlink(missing_ok=True)
    with ThreadingUnixStreamServer(str(SOCKET), Gateway) as probe:
        Thread(target=probe.serve_forever, daemon=True).start()
        while not READY.is_file() or READY.read_text() != generation:
            sleep(0.2)
        ThreadingHTTPServer(("0.0.0.0", 8080), Gateway).serve_forever()
