"""Central-only identity routes composed with authenticated source and readiness owners."""

import asyncio
import json
from collections.abc import Callable
from dataclasses import dataclass
from html import escape
from pathlib import Path
from secrets import token_urlsafe
from typing import TypedDict, Unpack
from urllib.parse import parse_qsl
from uuid import UUID

from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, SecretStr, ValidationError
from starlette.concurrency import run_in_threadpool

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.handoff_forms import read_form, transfer_form
from app.modules.hosted_access.api.start_rate import StartRateLimiter
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.infrastructure.central_login import CentralCompletion
from app.platform.hosted_security_headers import HSTS_HEADER_VALUE, PERMISSIONS_POLICY_VALUE
from app.platform.keyword_inputs import validate_keywords


class _RequiredCentralPortal(TypedDict):
    web_config: dict
    network_source: Callable


class CentralPortal(_RequiredCentralPortal, total=False):
    pairing: object
    handoffs: object
    session_authority: object
    resolve_origin: Callable | None
    email_link_enabled: bool
    start_limiter: StartRateLimiter | None


class Completion(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attemptId: str
    token: SecretStr | None = None
    email: str | None = None
    code: SecretStr | None = None
    remembered: bool = False
    recentChallenge: str | None = None
    source: str | None = None
    invitationId: str | None = None
    invitationToken: SecretStr | None = None


_COOKIES = IdentityCookiePolicy()


def build_central_identity_app(service, *, ui_directory: Path, **options: Unpack[CentralPortal]):
    validate_keywords(CentralPortal, options)
    pairing = options.get("pairing", None)
    handoffs = options.get("handoffs", None)
    session_authority = options.get("session_authority", None)
    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    app.router.redirect_slashes = False
    origin = service.attempts.setup.origins.central
    limiter = options.get("start_limiter") or StartRateLimiter()
    origin_resolver = options.get("resolve_origin") or getattr(
        getattr(service.attempts.source, "registry", None), "by_origin", None
    )

    page = _LoginPage(
        ui_directory,
        options["web_config"],
        options.get("email_link_enabled", True),
        options["network_source"],
        limiter,
    )
    _install_boundary(app, origin, pairing)
    _register_start(app, service, page, session_authority, origin_resolver)
    _register_completion(app, service, handoffs, session_authority, origin_resolver)
    _register_email(app, service, page, pairing, handoffs)
    _register_assets(app, ui_directory)
    return app


@dataclass(frozen=True)
class _LoginPage:
    ui_directory: Path
    web_config: dict
    email_link_enabled: bool
    network_source: object
    limiter: StartRateLimiter

    def html(self, request, *, email=False):
        content = (self.ui_directory / "index.html").read_text()
        # This script executes before any application or third-party resources load.
        scrub = (
            "const p=new URLSearchParams(location.search);"
            "let a=p.get('attempt');"
            "try{const u=new URL(p.get('continueUrl'));"
            "if(u.origin===location.origin&&u.pathname==='/auth/email/continue')"
            "a=u.searchParams.get('attempt');}catch{}"
            "window.epmEmailCompletion={code:p.get('oobCode'),attempt:a};"
            "history.replaceState(null,'',location.pathname);"
        )
        script = f'<script nonce="{request.state.nonce}">{scrub}</script>' if email else ""
        support_val = str(self.web_config.get("supportContact") or "")
        support_meta = (
            f'<meta name="epm-support-contact" content="{escape(support_val, quote=True)}">'
            if support_val
            else ""
        )
        email_meta = (
            '<meta name="epm-operator-email-link" content="enabled">'
            if self.email_link_enabled
            else ""
        )
        content = content.replace("<head>", "<head>" + support_meta + email_meta + script, 1)
        request.state.form_referrer_policy = "same-origin"
        response = HTMLResponse(content)
        if email:
            _set_cookie(response, _COOKIES.central_challenge, token_urlsafe(32), 900)
        return response


def _install_boundary(app, origin, pairing):
    @app.middleware("http")
    async def boundary(request, call_next):
        nonce = token_urlsafe(24)
        request.state.nonce = nonce
        try:
            for header in ("host", "origin", "cookie", "content-type", "content-length"):
                if len(request.headers.getlist(header)) > 1:
                    raise ProviderDenied()
            if str(request.base_url).rstrip("/") != origin:
                raise ProviderDenied()
            form_return = (
                pairing is not None
                and request.url.path == "/auth/email/continue"
                and request.headers.get("content-type", "").split(";", 1)[0]
                == "application/x-www-form-urlencoded"
            )
            if (
                request.method == "POST"
                and request.headers.get("origin") != origin
                and not form_return
            ):
                raise ProviderDenied()
            response = await call_next(request)
        except ProviderDenied, ValidationError:
            response = JSONResponse(
                {"message": "Start a new sign-in from your workspace."}, status_code=401
            )
        except ProviderUnavailable, TimeoutError:
            response = JSONResponse(
                {"message": "Sign-in is temporarily unavailable."}, status_code=503
            )
        transfer = getattr(request.state, "handoff_transfer", False)
        response.headers.update(
            {
                "Cache-Control": "no-store",
                "X-Content-Type-Options": "nosniff",
                "Strict-Transport-Security": HSTS_HEADER_VALUE,
                "Permissions-Policy": PERMISSIONS_POLICY_VALUE,
                "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
            }
        )
        if not transfer:
            response.headers["Referrer-Policy"] = getattr(
                request.state, "form_referrer_policy", "no-referrer"
            )
            response.headers["Content-Security-Policy"] = (
                f"default-src 'none'; script-src 'self' 'nonce-{nonce}' https://apis.google.com; "
                "style-src 'self'; connect-src 'self' https://identitytoolkit.googleapis.com "
                "https://securetoken.googleapis.com; frame-src 'self'; frame-ancestors 'none'; "
                "base-uri 'none'; form-action 'self'"
            )
        return response


def _register_start(app, service, page, session_authority, origin_resolver):
    @app.get("/auth/start")
    async def start(request: Request):
        if "application/json" not in request.headers.get("accept", ""):
            return page.html(request)
        if "attempt" in request.query_params:
            attempt_id = _identifier(request.query_params["attempt"])

            def inspect():
                with service.engine.connect() as connection:
                    row = service.attempts.attempt(
                        connection, attempt_id, _observed_cookie(request)
                    )
                    return {"state": row["state"]}

            return await run_in_threadpool(inspect)
        page.limiter.check_network(page.network_source(request) or "unknown")
        if "recent_challenge" in request.query_params:
            if session_authority is None or origin_resolver is None:
                raise ProviderUnavailable()
            challenge_id = _identifier(request.query_params.get("recent_challenge"))
            source = _identifier(request.query_params.get("source"))
            binding = origin_resolver(source)
            attempt, challenge = await run_in_threadpool(
                session_authority.start_recent, binding, challenge_id
            )
            response = JSONResponse(
                {
                    "attemptId": attempt,
                    "mode": "recent_auth",
                    "targetOrigin": binding.target_origin,
                    **page.web_config,
                }
            )
            _set_cookie(response, _COOKIES.central_challenge, challenge, 900)
            return response
        flow = _identifier(request.query_params.get("flow"))
        method = request.query_params.get("method", "google")
        if method != "google":
            raise ProviderDenied()
        source = request.query_params.get("source")
        attempt, challenge = await run_in_threadpool(
            service.attempts.start,
            flow,
            method=method,
            origin_id=_identifier(source) if source is not None else None,
        )
        config = {"attemptId": attempt, **page.web_config}
        if source and origin_resolver:
            config["targetOrigin"] = origin_resolver(_identifier(source)).target_origin
        response = JSONResponse(config)
        _set_cookie(response, _COOKIES.central_challenge, challenge, 900)
        return response


def _check_claim(service, request, attempt):
    invitations = service.invitations
    if not invitations or not invitations.automatic:
        raise ProviderDenied()
    with service.engine.connect() as db:
        service.attempts.attempt(db, attempt, _observed_cookie(request))
    proof = invitations.managed_proof(
        attempt, SecretStr(_observed_cookie(request, _COOKIES.central))
    )
    if proof is None:
        raise ProviderDenied()
    result = invitations.automatic.start(proof)
    if "state" in result:
        return {"claim": result}
    return {"state": "verified", "handoffAttempt": attempt}


def _register_completion(app, service, handoffs, session_authority, origin_resolver):
    @app.post("/auth/complete")
    async def complete(request: Request):
        if (
            request.headers.get("content-type", "").split(";", 1)[0]
            == "application/x-www-form-urlencoded"
        ):
            if handoffs is None:
                raise ProviderDenied()
            form = await read_form(request, {"attemptId"})
            handoff = await run_in_threadpool(
                handoffs.issue_google,
                _identifier(form["attemptId"]),
                _observed_cookie(request),
                SecretStr(_observed_cookie(request, _COOKIES.central)),
            )
            return _destination_form(request, handoff)
        body = await _body(request)
        if _claim_check(body):
            return await run_in_threadpool(
                _check_claim, service, request, _identifier(body["checkClaim"])
            )
        value = Completion.model_validate(body)
        if value.recentChallenge is not None:
            return await _complete_recent(request, value, session_authority, origin_resolver)
        if (
            value.token is None
            or value.code is not None
            or value.email is not None
            or value.source is not None
            or (value.invitationId is None) != (value.invitationToken is None)
        ):
            raise ProviderDenied()
        browser = _observed_cookie(request)
        result = await run_in_threadpool(
            service.complete_google,
            _identifier(value.attemptId),
            browser,
            value.token,
            remembered=value.remembered,
        )
        result = await _claim_invitation(service, value, result)
        if handoffs is not None and isinstance(result, CentralCompletion):
            claim = result.result.get("claim")
            claim_ready = claim is None or "state" not in claim
            if (
                claim_ready
                and result.operator_id is not None
                and await run_in_threadpool(handoffs.google_ready, result.operator_id)
            ):
                result = CentralCompletion(
                    {"state": "verified", "handoffAttempt": value.attemptId},
                    result.cookie,
                    operator_id=result.operator_id,
                )
        return _completion_response(result, value.remembered)


def _register_email(app, service, page, pairing, handoffs):
    origin = service.attempts.setup.origins.central

    _register_email_request(app, page, service)

    @app.get("/auth/email/continue")
    def continue_email(request: Request):
        if not page.email_link_enabled:
            raise ProviderDenied()
        return page.html(request, email=True)

    @app.post("/auth/email/continue")
    async def finish_email(request: Request):
        if not page.email_link_enabled:
            raise ProviderDenied()
        if (
            request.headers.get("content-type", "").split(";", 1)[0]
            == "application/x-www-form-urlencoded"
        ):
            return await _pair_email(request, pairing, handoffs, origin)
        value = Completion.model_validate(await _body(request))
        if (
            value.token is not None
            or value.email is None
            or value.code is None
            or value.recentChallenge is not None
            or value.source is not None
            or (value.invitationId is None) != (value.invitationToken is None)
        ):
            raise ProviderDenied()
        result = await run_in_threadpool(
            service.complete_email,
            _identifier(value.attemptId),
            _observed_cookie(request),
            value.email,
            value.code,
            remembered=value.remembered,
        )
        result = await _claim_invitation(service, value, result)
        return _completion_response(result, value.remembered)


def _register_assets(app, ui_directory):
    @app.get("/assets/{name}")
    def asset(name: str):
        path = ui_directory / "assets" / name
        if path.name != name or path.suffix not in {".js", ".css"} or not path.is_file():
            raise ProviderDenied()
        return FileResponse(path)


def _identifier(value):
    try:
        if str(UUID(value)) != value:
            raise ValueError()
    except ValueError, TypeError, AttributeError:
        raise ProviderDenied() from None
    return value


def _observed_cookie(request, name=_COOKIES.central_challenge):
    values = [
        entry.strip().split("=", 1)
        for entry in request.headers.get("cookie", "").split(";")
        if "=" in entry
    ]
    matching = [value for cookie_name, value in values if cookie_name == name]
    if len(matching) != 1 or len(matching[0]) != 43:
        raise ProviderDenied()
    return matching[0]


def _set_cookie(response, name, value, seconds):
    response.set_cookie(
        name, value, secure=True, httponly=True, samesite="lax", path="/", max_age=seconds
    )


async def _bounded_bytes(request):
    raw = bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > 20000:
                raise ProviderDenied()

    return raw


async def _body(request):
    if request.headers.get("content-type", "").split(";", 1)[0] != "application/json":
        raise ProviderDenied()
    raw = await _bounded_bytes(request)

    def unique(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ProviderDenied()
            value[key] = item
        return value

    try:
        value = json.loads(raw, object_pairs_hook=unique)
    except ValueError, RecursionError:
        raise ProviderDenied() from None
    if not isinstance(value, dict):
        raise ProviderDenied()
    return value


def _completion_response(result, remembered):
    if isinstance(result, CentralCompletion):
        response = JSONResponse(result.result)
        _set_cookie(
            response,
            _COOKIES.central,
            result.cookie.get_secret_value(),
            30 * 86400 if remembered else 8 * 3600,
        )
        return response
    return JSONResponse(result)


def _destination_form(request, handoff):
    if handoff is None:
        return HTMLResponse(
            '<!doctype html><html lang="en"><meta charset="utf-8">'
            "<title>Workspace sign-in</title><main><h1>Identity verified</h1>"
            "<p>Your workspace is not ready for access yet.</p></main></html>"
        )
    request.state.handoff_transfer = True
    return transfer_form(
        handoff.target_origin,
        "/auth/complete",
        {"handoff": handoff.token.get_secret_value()},
        heading="Identity verified",
        button="Continue to your workspace",
    )


async def _claim_invitation(service, value, result):
    if (
        isinstance(result, CentralCompletion)
        and result.operator_id
        and value.invitationId is None
        and service.invitations
        and service.invitations.automatic
        and "claim" not in result.result
    ):
        proof = await run_in_threadpool(
            service.invitations.managed_proof,
            _identifier(value.attemptId),
            result.cookie,
            pending_only=True,
        )
        if proof:
            resumed = await run_in_threadpool(service.invitations.automatic.start, proof)
            return CentralCompletion(
                {**result.result, "claim": resumed}, result.cookie, operator_id=result.operator_id
            )
    if value.invitationId is not None and isinstance(result, CentralCompletion):
        if service.invitations is None:
            raise ProviderUnavailable()
        if "claim" not in result.result:
            claim_result = await run_in_threadpool(
                service.invitations.claim,
                _identifier(value.attemptId),
                result.result["managedSessionId"],
                _identifier(value.invitationId),
                value.invitationToken,
                central_cookie=result.cookie,
            )
            result = CentralCompletion(
                {**result.result, "claim": claim_result},
                result.cookie,
                operator_id=result.operator_id,
            )
    return result


async def _pair_email(request, pairing, handoffs, origin):
    if pairing is None or request.headers.get("origin") in {None, origin}:
        raise ProviderDenied()
    try:
        fields = parse_qsl(
            (await _bounded_bytes(request)).decode("ascii"),
            strict_parsing=True,
            max_num_fields=2,
            errors="strict",
        )
    except UnicodeError, ValueError:
        raise ProviderDenied() from None
    if len(fields) != 2 or set(dict(fields)) != {"continuationId", "assertion"}:
        raise ProviderDenied()
    form = dict(fields)
    if not 1 <= len(form["assertion"]) <= 16384:
        raise ProviderDenied()
    browser = _observed_cookie(request)
    cookie = _observed_cookie(request, _COOKIES.central)
    continuation = _identifier(form["continuationId"])
    await run_in_threadpool(
        pairing.pair,
        continuation,
        SecretStr(form["assertion"]),
        origin=request.headers["origin"],
        browser=browser,
        cookie=cookie,
    )
    handoff = (
        await run_in_threadpool(handoffs.issue_paired, continuation, browser, SecretStr(cookie))
        if handoffs is not None
        else None
    )
    return _destination_form(request, handoff)


def _register_email_request(app, page, service):
    @app.post("/auth/email-link")
    async def email_link(request: Request):
        if not page.email_link_enabled:
            raise ProviderDenied()
        value = await _body(request)
        if set(value) - {"flowId", "email", "source"} or not isinstance(value.get("email"), str):
            raise ProviderDenied()
        network = page.network_source(request)
        if not network:
            raise ProviderUnavailable()
        attempt, challenge = await run_in_threadpool(
            service.attempts.start,
            _identifier(value.get("flowId")),
            method="email_link",
            email=value["email"],
            origin_id=_identifier(value["source"]) if "source" in value else None,
        )
        await run_in_threadpool(service.send_email, attempt, challenge, network=network)
        response = JSONResponse({"state": "sent", "attemptId": attempt})
        _set_cookie(response, _COOKIES.central_challenge, challenge, 900)
        return response


def _claim_check(body):
    return isinstance(body, dict) and set(body) == {"checkClaim"}


async def _complete_recent(request, value, session_authority, origin_resolver):
    if (
        value.token is None
        or value.code is not None
        or value.email is not None
        or value.source is None
        or value.invitationId is not None
        or value.invitationToken is not None
    ):
        raise ProviderDenied()
    if session_authority is None or origin_resolver is None:
        raise ProviderUnavailable()
    browser = _observed_cookie(request)
    challenge_id = _identifier(value.recentChallenge)
    binding = origin_resolver(_identifier(value.source))
    grant = await run_in_threadpool(
        session_authority.complete_recent,
        binding,
        _identifier(value.attemptId),
        browser,
        value.token,
    )
    return JSONResponse(
        {
            "state": "recent_verified",
            "grant": grant.get_secret_value(),
            "challengeId": challenge_id,
            "targetOrigin": binding.target_origin,
        }
    )
