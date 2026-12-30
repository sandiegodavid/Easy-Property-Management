"""Destination auth routes for the owning Operator process."""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from html import escape
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import SecretStr
from starlette.concurrency import run_in_threadpool

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.handoff_forms import read_form, transfer_form
from app.modules.hosted_access.api.start_rate import StartRateLimiter
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.domain.team import InviteDenied
from app.modules.hosted_access.infrastructure.source_sessions import SessionLimitReached
from app.platform.hosted_security_headers import API_SECURITY_HEADERS


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _DestinationRoutes:
    boundary: Callable
    central: object
    central_origin: str
    cookie: Callable
    cookies: IdentityCookiePolicy
    denied: Callable
    owner: object
    source_origin: str


def _identifier(raw):
    try:
        if str(UUID(raw)) == raw:
            return raw
    except ValueError, TypeError, AttributeError:
        pass
    raise ProviderDenied()


def _safe_return_to(raw: str) -> str:
    if (
        not raw
        or len(raw) > 1024
        or not raw.startswith("/")
        or raw.startswith("//")
        or any(ord(ch) < 32 or ord(ch) == 127 for ch in raw)
    ):
        raise ProviderDenied()
    return raw


def _device_label(agent):
    for marker, label in (
        ("Edg/", "Microsoft Edge"),
        ("Firefox/", "Firefox"),
        ("Chrome/", "Chrome"),
        ("Safari/", "Safari"),
    ):
        if marker in agent:
            return label
    return "Browser"


def destination_router(
    owner, central, *, source_origin, central_origin, start_limiter: StartRateLimiter | None = None
):
    router = APIRouter(include_in_schema=False)
    cookies = IdentityCookiePolicy()
    limiter = start_limiter or StartRateLimiter()

    boundary, cookie, challenge = _request_guards(cookies, source_origin)

    def denied(error):
        if isinstance(error, InviteDenied):
            return JSONResponse(
                {"code": error.code, "message": error.message},
                status_code=error.status,
                headers={**API_SECURITY_HEADERS, "Referrer-Policy": "no-referrer"},
            )
        capped = isinstance(error, SessionLimitReached)
        unavailable = isinstance(error, (ProviderUnavailable, TimeoutError))
        return JSONResponse(
            {
                **({"code": error.code} if capped else {}),
                "message": "Sign-in is temporarily unavailable."
                if unavailable
                else "Sign out another device before continuing."
                if capped
                else "Start a new sign-in from your workspace.",
            },
            status_code=503 if unavailable else 409 if capped else 401,
            headers=API_SECURITY_HEADERS,
        )

    routes = _DestinationRoutes(
        boundary=boundary,
        central=central,
        central_origin=central_origin,
        cookie=cookie,
        cookies=cookies,
        denied=denied,
        owner=owner,
        source_origin=source_origin,
    )
    _register_start(limiter, router, routes)
    _register_invite(limiter, router, routes)

    def cap_form(token, devices):
        options = "".join(
            f'<option value="{escape(row["session_id"], quote=True)}">'
            f"{escape(row['display_label'])} · Last seen "
            f"{datetime.fromtimestamp(row['last_seen_at'] / 1000, UTC):%b %d, %Y at %H:%M UTC}</option>"
            for row in devices
        )
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            '<meta name="color-scheme" content="light dark">'
            "<title>Choose a device to sign out</title><main><h1>Choose a device to sign out</h1>"
            "<p>Your workspace has reached its signed-in device limit.</p>"
            '<form method="post" action="/auth/complete">'
            f'<input type="hidden" name="handoff" value="{escape(token.get_secret_value(), quote=True)}">'
            '<label for="device">Device to sign out</label> '
            f'<select id="device" name="device" required><option value="">Choose a device</option>{options}</select> '
            '<button type="submit">Sign out selected device and continue</button></form>'
            '<p><a href="/sign-in">Cancel</a></p></main></html>',
            status_code=409,
            headers={
                **API_SECURITY_HEADERS,
                "Referrer-Policy": "same-origin",
                "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'",
                "X-Content-Type-Options": "nosniff",
            },
        )

    _register_completion(cap_form, challenge, router, routes)

    @router.get("/auth/status")
    def status(request: Request):
        try:
            boundary(request)
            if (
                set(request.query_params) != {"attempt"}
                or len(request.query_params.multi_items()) != 1
            ):
                raise ProviderDenied()
            state = owner.status(_identifier(request.query_params["attempt"]), challenge(request))
            return JSONResponse({"state": state}, headers=API_SECURITY_HEADERS)
        except (ProviderDenied, ProviderUnavailable, TimeoutError, ValueError) as error:
            return denied(error)

    return router


def _request_guards(cookies, source_origin):
    def boundary(request):
        if (
            str(request.base_url).rstrip("/") != source_origin
            or request.scope.get("raw_path") != request.url.path.encode("ascii")
            or any(
                len(request.headers.getlist(name)) > 1
                for name in ("host", "origin", "cookie", "content-type", "content-length")
            )
        ):
            raise ProviderDenied()

    def cookie(request, name, *, optional=False):
        pairs = (
            value.strip().split("=", 1)
            for value in request.headers.get("cookie", "").split(";")
            if "=" in value
        )
        matches = [value for key, value in pairs if key == name]
        if not matches and optional:
            return None
        if len(matches) != 1 or len(matches[0]) != 43:
            raise ProviderDenied()
        return matches[0]

    def challenge(request):
        return cookie(request, cookies.source_challenge)

    return boundary, cookie, challenge


def _register_start(limiter, router, context: _DestinationRoutes):

    @router.get("/auth/start")
    async def start(request: Request):
        try:
            context.boundary(request)
            limiter.check(request)
            query = dict(request.query_params)
            if len(query) != len(request.query_params.multi_items()):
                raise ProviderDenied()
            if set(query) == {"continuation"}:
                continuation = _identifier(query["continuation"])
                target = await run_in_threadpool(context.central.continuation_target, continuation)
                if target.binding.target_origin != context.source_origin:
                    raise ProviderDenied()
                result = await run_in_threadpool(
                    context.owner.begin,
                    target.return_path,
                    remembered=target.remembered,
                    continuation_id=continuation,
                    continuation_expires=target.expires_at,
                    expected_binding=target.binding,
                    renewal_cookie=context.cookie(request, context.cookies.operator)
                    if target.renewal is not None
                    else None,
                    expected_renewal=target.renewal,
                    invite_id=target.invite_id,
                )
                response = transfer_form(
                    context.central_origin,
                    "/auth/email/continue",
                    {
                        "continuationId": continuation,
                        "assertion": result.assertion.get_secret_value(),
                    },
                    heading="Continue signing in",
                    button="Continue to secure sign-in",
                )
            elif query.keys() <= {"returnTo", "renew"} and query.get("renew") in {None, "1"}:
                result = await run_in_threadpool(
                    context.owner.begin,
                    query.get("returnTo", "/home"),
                    renewal_cookie=context.cookie(request, context.cookies.operator)
                    if query.get("renew")
                    else None,
                )
                response = RedirectResponse(
                    context.central_origin
                    + "/auth/start?flow="
                    + result.attempt.attempt_id
                    + "&source="
                    + result.origin_id,
                    status_code=303,
                )
            elif "recent_challenge" in query and query.keys() <= {"recent_challenge", "return_to"}:
                challenge_id = _identifier(query["recent_challenge"])
                return_to = _safe_return_to(query.get("return_to", "/settings"))
                binding = context.owner.binding()
                params = urlencode(
                    {
                        "recent_challenge": challenge_id,
                        "source": binding.registered_origin_id,
                        "return_to": return_to,
                    }
                )
                response = RedirectResponse(
                    f"{context.central_origin}/auth/start?{params}",
                    status_code=303,
                )
                response.headers.update(API_SECURITY_HEADERS)
                return response
            else:
                raise ProviderDenied()
            response.set_cookie(
                context.cookies.source_challenge,
                result.challenge.get_secret_value(),
                secure=True,
                httponly=True,
                path="/",
                samesite="lax",
                max_age=max(0, (result.attempt.expires_at - context.owner.clock()) // 1000),
            )
            for name, value in API_SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
            return response
        except (ProviderDenied, ProviderUnavailable, TimeoutError, ValueError) as error:
            return context.denied(error)


def _register_invite(limiter, router, context: _DestinationRoutes):

    @router.get("/auth/invite")
    async def accept_invite(request: Request):
        try:
            context.boundary(request)
            limiter.check(request)
            query = dict(request.query_params)
            if set(query) != {"token"} or len(request.query_params.multi_items()) != 1:
                raise InviteDenied("invite_not_found", "This invitation link is invalid.", 404)
            result = await run_in_threadpool(context.owner.begin_invite, query["token"])
            response = RedirectResponse(
                context.central_origin
                + "/auth/start?flow="
                + result.attempt.attempt_id
                + "&source="
                + result.origin_id,
                status_code=303,
            )
            response.set_cookie(
                context.cookies.source_challenge,
                result.challenge.get_secret_value(),
                secure=True,
                httponly=True,
                path="/",
                samesite="lax",
                max_age=max(0, (result.attempt.expires_at - context.owner.clock()) // 1000),
            )
            for name, value in API_SECURITY_HEADERS.items():
                response.headers.setdefault(name, value)
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Cache-Control"] = "no-store"
            return response
        except (ProviderDenied, ProviderUnavailable, TimeoutError, ValueError) as error:
            return context.denied(error)


def _register_completion(cap_form, challenge, router, context: _DestinationRoutes):

    @router.post("/auth/complete")
    async def complete(request: Request):
        try:
            context.boundary(request)
            if request.url.query:
                raise ProviderDenied()
            origin = request.headers.get("origin")
            if origin not in {context.source_origin, context.central_origin}:
                raise ProviderDenied()
            replacing = origin == context.source_origin
            browser = challenge(request)
            form = await read_form(request, {"handoff", "device"} if replacing else {"handoff"})
            token = SecretStr(form["handoff"])
            prior = context.cookie(request, context.cookies.operator, optional=True)
            device = _identifier(form["device"]) if replacing else None
            try:
                result = await run_in_threadpool(
                    context.owner.redeem,
                    token,
                    browser,
                    context.central,
                    renewal_cookie=prior,
                    replace_device=device,
                    device_label=_device_label(request.headers.get("user-agent", "")),
                )
            except SessionLimitReached:
                if "text/html" not in request.headers.get("accept", ""):
                    raise
                devices = await run_in_threadpool(
                    context.owner.cap_devices, token, browser, renewal_cookie=prior
                )
                return cap_form(token, devices)
            response = RedirectResponse(result.return_path, status_code=303)
            response.set_cookie(
                context.cookies.operator,
                result.session.get_secret_value(),
                secure=True,
                httponly=True,
                path="/",
                samesite="lax",
                max_age=max(0, (result.remembered_until - context.owner.clock()) // 1000)
                if result.remembered
                else None,
            )
            response.delete_cookie(
                context.cookies.source_challenge,
                secure=True,
                httponly=True,
                path="/",
                samesite="lax",
            )
            response.headers.update(API_SECURITY_HEADERS)
            return response
        except (ProviderDenied, ProviderUnavailable, TimeoutError, ValueError) as error:
            return context.denied(error)
