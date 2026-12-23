"""Shared constants and local-only ASGI browser bridge for containerized hosting tests.

This module is strictly for local development and testing without Caddy, Cloudflare Tunnel,
Firebase, backup-proxy, egress-proxy, or host-guardian. Production entrypoints remain untouched.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import json
import os
import re
from time import time_ns
from urllib.parse import parse_qs, urlsplit

from starlette.responses import HTMLResponse, JSONResponse, RedirectResponse

DEPLOYMENT_ID = "00000000-0000-4000-8000-000000009001"
OPERATOR_ID = "00000000-0000-4000-8000-000000009002"
WORKSPACE_ID = "00000000-0000-4000-8000-000000009003"
BINDING_ID = "00000000-0000-4000-8000-000000009004"
RELEASE_ID = "00000000-0000-4000-8000-000000009005"
LOCAL_PILOT_EFFECTIVE_AT = 1_760_000_000_000

REALM_ALIAS = "identity-local-v1"
PROJECT_ID = "epm-local-test"
ADMIN_SUBJECT = "local-admin-subject"
ADMIN_EMAIL = "local-admin@epmdemo.xyz"
OPERATOR_SUBJECT = "local-operator-subject"
OPERATOR_EMAIL = "demo-operator@epmdemo.xyz"
OPERATOR_SLUG = "demo"
SUPPORT_CONTACT = "dctech92130@gmail.com"

BASE_DOMAIN = "epm.local"
ADMIN_ORIGIN = f"https://admin.{BASE_DOMAIN}"
CENTRAL_ORIGIN = f"https://login.{BASE_DOMAIN}"
OPERATOR_ORIGIN = f"https://{OPERATOR_SLUG}.{BASE_DOMAIN}"

MIB = 1024 * 1024
SESSION_COOKIE_LENGTH = 43
HTTP_OK = 200
LOCAL_ADMIN_HOST = "localhost:18801"
LOCAL_OPERATOR_HOST = "localhost:18802"
LOCAL_BROWSER_HOST_PATTERN = re.compile(r"localhost:[1-9][0-9]{0,4}")
LOCAL_HOST_SUFFIX = "localhost:18803"
LOCAL_LOGIN_HOST = f"login.{LOCAL_HOST_SUFFIX}"
LOCAL_HOST_PATTERN = re.compile(rf"[a-z0-9-]{{1,63}}\.{re.escape(LOCAL_HOST_SUFFIX)}")
CONTAINER_NAME_PATTERN = re.compile(r"epm-[0-9a-f-]{36}")


def is_valid_local_host(host: str) -> bool:
    return bool(LOCAL_HOST_PATTERN.fullmatch(host))


def is_valid_container_name(name: str) -> bool:
    return bool(CONTAINER_NAME_PATTERN.fullmatch(name))


def now_ms() -> int:
    return time_ns() // 1_000_000


def _strip_secure_attribute(raw_cookie: bytes) -> bytes:
    decoded = raw_cookie.decode("latin1")
    # Modern browsers require Secure on __Host- cookies and accept Secure on http://localhost.
    if decoded.lstrip().startswith("__Host-"):
        return raw_cookie
    parts = [part.strip() for part in decoded.split(";")]
    filtered = [part for part in parts if part.lower() != "secure"]
    return "; ".join(filtered).encode("latin1")


def _extract_cookie(headers: list[tuple[bytes, bytes]], cookie_name: str) -> str | None:
    for key, value in headers:
        if key.lower() != b"cookie":
            continue
        for item in value.decode("latin1").split(";"):
            name, sep, cookie_val = item.strip().partition("=")
            if sep and name == cookie_name and cookie_val:
                return cookie_val
    return None


@dataclass(frozen=True)
class LocalSessionHooks:
    component: str
    canonical_origin: str
    cookie_name: str
    mint_session: Callable[[], tuple[str, int]]
    revoke_current: Callable[[str], None] | None = None
    extra_status: Callable[[], dict[str, object]] | None = None


def _accepts_json_only(headers: list[tuple[bytes, bytes]]) -> bool:
    for key, value in headers:
        if key.lower() == b"accept":
            decoded = value.decode("latin1").lower()
            return "application/json" in decoded and "text/html" not in decoded
    return False


async def _read_json_body(receive) -> object:
    chunks: list[bytes] = []
    while True:
        message = await receive()
        body = message.get("body", b"")
        if body:
            chunks.append(body)
        if not message.get("more_body", False):
            break
    raw = b"".join(chunks).strip()
    if not raw:
        return {}
    return json.loads(raw.decode("utf-8"))


class LocalBrowserBridge:
    """Translate local HTTP localhost traffic into canonical HTTPS origin requests."""

    def __init__(
        self,
        inner_app,
        hooks: LocalSessionHooks,
        *,
        test_controls=None,
        expected_browser_host: str | None = None,
    ) -> None:
        self.inner_app = inner_app
        self.hooks = hooks
        self.test_controls = test_controls
        parsed = urlsplit(hooks.canonical_origin)
        self.canonical_host = (parsed.hostname or "").encode("ascii")
        self.canonical_origin = hooks.canonical_origin.encode("ascii")
        env_host = os.environ.get("EPM_LOCAL_BROWSER_HOST", "").strip()
        if env_host:
            if not LOCAL_BROWSER_HOST_PATTERN.fullmatch(env_host):
                raise ValueError(f"Invalid EPM_LOCAL_BROWSER_HOST: {env_host!r}")
            browser_host = env_host
        else:
            browser_host = expected_browser_host or (
                LOCAL_ADMIN_HOST if hooks.component == "admin" else LOCAL_OPERATOR_HOST
            )
        self.expected_browser_host = browser_host.encode("ascii")
        self.expected_browser_origin = f"http://{browser_host}".encode("ascii")
        self.auto_login = os.environ.get("EPM_LOCAL_AUTO_LOGIN", "1") == "1"
        self.test_controls_enabled = (
            os.environ.get("EPM_LOCAL_TEST_CONTROLS", "0") == "1" and test_controls is not None
        )

    def _mint_redirect(self, query_string: bytes = b"") -> RedirectResponse:
        token, max_age = self.hooks.mint_session()
        is_host_cookie = self.hooks.cookie_name.startswith("__Host-")
        target = "/"
        if query_string:
            query = parse_qs(query_string.decode("utf-8", errors="ignore"))
            requested = query.get("returnTo", [""])[0]
            if requested.startswith("/") and not requested.startswith("//"):
                target = requested
        response = RedirectResponse(url=target, status_code=302)
        response.set_cookie(
            self.hooks.cookie_name,
            token,
            max_age=max_age,
            secure=is_host_cookie,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return response

    def _status_response(self, headers: list[tuple[bytes, bytes]]) -> JSONResponse:
        payload: dict[str, object] = {
            "mode": "local_container_test",
            "component": self.hooks.component,
            "canonicalOrigin": self.hooks.canonical_origin,
            "signedIn": _extract_cookie(headers, self.hooks.cookie_name) is not None,
            "autoLogin": self.auto_login,
            "endpoints": {
                "signIn": "/__local__/sign-in",
                "signOut": "/__local__/sign-out",
                "healthLive": "/health/live",
                "healthReady": "/health/ready",
                **(
                    {
                        "testState": "/__local__/test/state",
                        "testMaintenance": "/__local__/test/maintenance",
                        "testFaults": "/__local__/test/faults",
                        "testBackupCapture": "/__local__/test/backups/capture",
                        "testReset": "/__local__/test/reset",
                        "stepUp": "/__local__/step-up",
                    }
                    if self.test_controls_enabled
                    else {}
                ),
            },
        }
        if self.hooks.extra_status is not None:
            payload.update(self.hooks.extra_status())
        return JSONResponse(payload)

    def _sign_out_response(self, headers: list[tuple[bytes, bytes]]) -> RedirectResponse:
        cookie_val = _extract_cookie(headers, self.hooks.cookie_name)
        if cookie_val is not None and self.hooks.revoke_current is not None:
            self.hooks.revoke_current(cookie_val)
        is_host_cookie = self.hooks.cookie_name.startswith("__Host-")
        response = RedirectResponse(url="/?signed_out=1", status_code=302)
        response.delete_cookie(
            self.hooks.cookie_name,
            secure=is_host_cookie,
            httponly=True,
            samesite="lax",
            path="/",
        )
        return response

    def _auth_start_response(self, scope, headers: list[tuple[bytes, bytes]]):
        query_string = scope.get("query_string", b"")
        query = parse_qs(query_string.decode("utf-8", errors="ignore"))
        if (
            self.test_controls_enabled
            and self.test_controls is not None
            and (query.get("recent_challenge") or query.get("challenge_id"))
        ):
            try:
                return self._step_up_response(scope, headers)
            except PermissionError as exc:
                return JSONResponse({"code": "unauthorized", "message": str(exc)}, status_code=401)
            except ValueError as exc:
                return JSONResponse(
                    {"code": "invalid_request", "message": str(exc)}, status_code=400
                )
            except RuntimeError as exc:
                return JSONResponse({"code": "unavailable", "message": str(exc)}, status_code=503)
        return self._mint_redirect(query_string)

    def _local_response(self, scope, headers: list[tuple[bytes, bytes]]):
        path = scope.get("path", "")
        routes = {
            "/health/live": lambda: JSONResponse(
                {"status": "live", "component": self.hooks.component}
            ),
            "/health/ready": lambda: JSONResponse(
                {"status": "ready", "component": self.hooks.component}
            ),
            "/auth/start": lambda: self._auth_start_response(scope, headers),
            "/__local__/status": lambda: self._status_response(headers),
            "/__local__/sign-in": self._mint_redirect,
            "/__local__/sign-out": lambda: self._sign_out_response(headers),
        }
        handler = routes.get(path)
        if handler is not None:
            return handler()
        if self._should_auto_login(scope, headers):
            return self._mint_redirect()
        return None

    def _should_auto_login(self, scope, headers: list[tuple[bytes, bytes]]) -> bool:
        return (
            self.auto_login
            and scope.get("method", "GET").upper() == "GET"
            and scope.get("path", "") == "/"
            and b"signed_out=1" not in scope.get("query_string", b"")
            and _extract_cookie(headers, self.hooks.cookie_name) is None
        )

    def _validate_browser_request(
        self, scope, headers: list[tuple[bytes, bytes]]
    ) -> JSONResponse | None:
        hosts = [v for k, v in headers if k.lower() == b"host"]
        if len(hosts) != 1 or hosts[0] != self.expected_browser_host:
            return JSONResponse(
                {"code": "invalid_host", "message": "Invalid Host header."}, status_code=403
            )
        origins = [v for k, v in headers if k.lower() == b"origin"]
        if len(origins) > 1 or (origins and origins[0] != self.expected_browser_origin):
            return JSONResponse(
                {"code": "invalid_origin", "message": "Invalid Origin header."}, status_code=403
            )
        method = scope.get("method", "GET").upper()
        if method not in {"GET", "HEAD", "OPTIONS"} and not origins:
            return JSONResponse(
                {"code": "origin_required", "message": "Origin header is required."},
                status_code=403,
            )
        return None

    def _rewrite_request_headers(
        self, headers: list[tuple[bytes, bytes]]
    ) -> list[tuple[bytes, bytes]]:
        rewritten: list[tuple[bytes, bytes]] = []
        has_host = False
        for key, value in headers:
            lower = key.lower()
            if lower == b"host":
                rewritten.append((b"host", self.canonical_host))
                has_host = True
            elif lower == b"origin":
                rewritten.append((b"origin", self.canonical_origin))
            elif lower == b"forwarded" or lower.startswith(b"x-forwarded-"):
                continue
            else:
                rewritten.append((key, value))
        if not has_host:
            rewritten.append((b"host", self.canonical_host))
        rewritten.append((b"x-forwarded-proto", b"https"))
        return rewritten

    @staticmethod
    def _rewrite_response_headers(
        headers: list[tuple[bytes, bytes]],
    ) -> list[tuple[bytes, bytes]]:
        out: list[tuple[bytes, bytes]] = []
        for key, value in headers:
            lower = key.lower()
            if lower == b"strict-transport-security":
                continue
            if lower == b"set-cookie":
                out.append((key, _strip_secure_attribute(value)))
            else:
                out.append((key, value))
        return out

    async def _dispatch_test_control(self, scope, receive, headers: list[tuple[bytes, bytes]]):
        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        controls = self.test_controls
        if path in {"/__local__/step-up", "/auth/step-up"} and method == "GET":
            return self._step_up_response(scope, headers)
        if path == "/__local__/test/state" and method == "GET":
            return JSONResponse(controls.snapshot())
        post_handlers = {
            "/__local__/test/state": controls.update_state,
            "/__local__/test/maintenance": controls.set_maintenance,
            "/__local__/test/faults": controls.arm_faults,
            "/__local__/test/backups/capture": controls.capture_backup,
        }
        if method == "POST" and path == "/__local__/test/reset":
            return JSONResponse(controls.reset())
        handler = post_handlers.get(path) if method == "POST" else None
        if handler is not None:
            return JSONResponse(handler(await _read_json_body(receive)))
        return JSONResponse(
            {"code": "method_not_allowed", "message": "Unsupported test control route."},
            status_code=405,
        )

    async def _handle_test_control(self, scope, receive, headers: list[tuple[bytes, bytes]]):
        if not self.test_controls_enabled or self.test_controls is None:
            return JSONResponse({"code": "not_found", "message": "Not found."}, status_code=404)
        try:
            return await self._dispatch_test_control(scope, receive, headers)
        except PermissionError as exc:
            return JSONResponse({"code": "unauthorized", "message": str(exc)}, status_code=401)
        except (ValueError, json.JSONDecodeError) as exc:
            return JSONResponse({"code": "invalid_request", "message": str(exc)}, status_code=400)
        except RuntimeError as exc:
            return JSONResponse({"code": "unavailable", "message": str(exc)}, status_code=503)

    def _step_up_response(self, scope, headers: list[tuple[bytes, bytes]]):
        cookie_val = _extract_cookie(headers, self.hooks.cookie_name)
        query = parse_qs(scope.get("query_string", b"").decode("utf-8", errors="ignore"))
        challenge_id = (
            query.get("recent_challenge", [None])[0]
            or query.get("challenge_id", [None])[0]
            or query.get("operation_id", [None])[0]
        )
        request_hash = query.get("request_hash", [None])[0]
        grant, resolved_challenge = self.test_controls.mint_step_up_grant(
            cookie_val, challenge_id, request_hash
        )
        if _accepts_json_only(headers):
            return JSONResponse({"grant": grant, "challengeId": resolved_challenge})
        target_path = query.get("return_to", ["/settings"])[0]
        if not target_path.startswith("/") or target_path.startswith("//"):
            target_path = "/settings"
        fragment = f"recent_auth_grant={grant}&challenge_id={resolved_challenge}"
        return HTMLResponse(
            "<!doctype html><html><body><script>"
            f"window.location.replace({json.dumps(f'{target_path}#{fragment}')});"
            "</script></body></html>"
        )

    async def _forward_with_json_transform(self, proxied_scope, receive, send, path: str) -> None:
        status_code = 200
        response_headers: list[tuple[bytes, bytes]] = []
        body_chunks: list[bytes] = []

        async def capture_send(message):
            nonlocal status_code, response_headers
            if message["type"] == "http.response.start":
                status_code = int(message["status"])
                response_headers = self._rewrite_response_headers(list(message.get("headers", ())))
            elif message["type"] == "http.response.body":
                chunk = message.get("body", b"")
                if chunk:
                    body_chunks.append(chunk)

        await self.inner_app(proxied_scope, receive, capture_send)
        raw_body = b"".join(body_chunks)
        if status_code == HTTP_OK and raw_body:
            try:
                parsed = json.loads(raw_body.decode("utf-8"))
                if isinstance(parsed, dict):
                    transformed = self.test_controls.transform_json_response(path, parsed)
                    raw_body = json.dumps(transformed).encode("utf-8")
                    response_headers = [
                        (k, v) for k, v in response_headers if k.lower() != b"content-length"
                    ] + [(b"content-length", str(len(raw_body)).encode("ascii"))]
            except Exception:
                pass
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": response_headers,
            }
        )
        await send({"type": "http.response.body", "body": raw_body, "more_body": False})

    async def _proxy_with_controls(
        self, scope, receive, send, headers: list[tuple[bytes, bytes]]
    ) -> None:
        path = scope.get("path", "")
        method = scope.get("method", "GET").upper()
        controls = self.test_controls
        if controls.is_recovery_mode_blocked(path):
            await JSONResponse(
                {"code": "recovery_mode_active", "message": "Workspace is in recovery mode."},
                status_code=503,
            )(scope, receive, send)
            return

        fault = controls.claim_fault(method, path)
        if fault is not None and fault.mode == "status":
            await JSONResponse(
                fault.body or {"code": "local_test_fault", "message": "Injected local test fault."},
                status_code=fault.status,
            )(scope, receive, send)
            return

        proxied_scope = {
            **scope,
            "scheme": "https",
            "query_string": controls.rewrite_query_for_page_size(
                method, path, scope.get("query_string", b"")
            ),
            "headers": self._rewrite_request_headers(headers),
            "raw_path": path.encode("ascii"),
        }
        if fault is not None and fault.mode == "drop_after_commit":

            async def discard_send(_message):
                return None

            await self.inner_app(proxied_scope, receive, discard_send)
            await JSONResponse(
                fault.body
                or {
                    "code": "local_test_dropped_after_commit",
                    "message": "Simulated post-commit transport failure.",
                },
                status_code=fault.status,
            )(scope, receive, send)
            return

        if controls.needs_json_transform(method, path):
            await self._forward_with_json_transform(proxied_scope, receive, send, path)
            return
        await self._forward_proxied(proxied_scope, receive, send)

    async def _forward_proxied(self, proxied_scope, receive, send) -> None:
        async def rewritten_send(message):
            if message["type"] == "http.response.start":
                message = {
                    **message,
                    "headers": self._rewrite_response_headers(list(message.get("headers", ()))),
                }
            await send(message)

        await self.inner_app(proxied_scope, receive, rewritten_send)

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.inner_app(scope, receive, send)
            return

        headers = list(scope.get("headers", ()))
        path = scope.get("path", "")
        if path.startswith("/__local__/test/") or path in {"/__local__/step-up", "/auth/step-up"}:
            resp = await self._handle_test_control(scope, receive, headers)
            await resp(scope, receive, send)
            return

        direct = self._local_response(scope, headers)
        if direct is not None:
            await direct(scope, receive, send)
            return

        rejected = self._validate_browser_request(scope, headers)
        if rejected is not None:
            await rejected(scope, receive, send)
            return

        if self.test_controls_enabled and self.test_controls is not None:
            await self._proxy_with_controls(scope, receive, send, headers)
            return

        proxied_scope = {
            **scope,
            "scheme": "https",
            "headers": self._rewrite_request_headers(headers),
            "raw_path": path.encode("ascii"),
        }
        await self._forward_proxied(proxied_scope, receive, send)
