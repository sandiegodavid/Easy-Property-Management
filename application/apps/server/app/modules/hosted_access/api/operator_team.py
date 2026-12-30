"""Protected, source-owned /api/hosted/team/* routes mounted under DestinationHTTP."""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field, SecretStr, ValidationError
from starlette.concurrency import run_in_threadpool

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.domain.capabilities import Capability
from app.modules.hosted_access.domain.team import GoogleStepUpRequired, TeamError
from app.modules.hosted_access.infrastructure.source_sessions import (
    InsufficientRoleError,
    SessionExpired,
    SourceSessions,
)
from app.modules.hosted_access.infrastructure.team_service import (
    AcceptTransferInput,
    InitiateTransferInput,
    TeamService,
    VetoBreakGlassInput,
)
from app.platform.hosted_contracts.values import CanonicalId, Contract
from app.platform.hosted_security_headers import API_SECURITY_HEADERS

TEAM_ROUTE_PREFIX = "/api/hosted/team"
MAX_TEAM_BODY = 16 * 1024
HEADERS = API_SECURITY_HEADERS


class CreateInviteBody(Contract):
    email: Annotated[str, Field(strict=True, min_length=3, max_length=254)]
    role: Literal["administrator", "editor", "reader"]
    displayName: Annotated[str, Field(strict=True, max_length=120)] | None = None
    idempotencyKey: CanonicalId


class IdempotencyBody(Contract):
    idempotencyKey: CanonicalId


class ChangeRoleBody(Contract):
    role: Literal["administrator", "editor", "reader"]
    idempotencyKey: CanonicalId


class UpdateDisplayNameBody(Contract):
    displayName: Annotated[str, Field(strict=True, min_length=1, max_length=120)]


class BeginTransferBody(Contract):
    toMemberId: CanonicalId


class InitiateTransferBody(Contract):
    toMemberId: CanonicalId
    challengeId: CanonicalId
    recentAuthGrant: Annotated[SecretStr, Field(min_length=1, max_length=12000)]
    idempotencyKey: CanonicalId


class AcceptTransferBody(Contract):
    challengeId: CanonicalId
    recentAuthGrant: Annotated[SecretStr, Field(min_length=1, max_length=12000)]
    revokeOutgoingOtherSessions: bool = False
    idempotencyKey: CanonicalId


class VetoBreakGlassBody(Contract):
    challengeId: CanonicalId
    recentAuthGrant: Annotated[SecretStr, Field(min_length=1, max_length=12000)]
    idempotencyKey: CanonicalId


@dataclass(frozen=True)
class _TeamContext:
    origin: str
    cookie_name: str
    sessions: SourceSessions
    team: TeamService


def _read_cookie_and_origin(request: Request, ctx: _TeamContext, *, write: bool):
    if (
        str(request.base_url).rstrip("/") != ctx.origin
        or request.scope.get("raw_path") != request.url.path.encode("ascii")
        or request.url.query
        or any(
            len(request.headers.getlist(name)) > 1
            for name in (
                "host",
                "origin",
                "cookie",
                "content-type",
                "content-length",
                "x-epm-csrf",
            )
        )
    ):
        raise TeamError("hosted_origin_rejected", "Origin rejected.", 403)
    if write and request.headers.get("origin") != ctx.origin:
        raise TeamError("hosted_origin_rejected", "Origin rejected.", 403)
    pairs = [
        entry.strip().split("=", 1)
        for entry in request.headers.get("cookie", "").split(";")
        if "=" in entry
    ]
    matches = [val for key, val in pairs if key == ctx.cookie_name]
    if len(matches) != 1:
        raise ProviderDenied()
    csrf = request.headers.get("x-epm-csrf") if write else None
    return matches[0], csrf


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise TeamError("invalid_request", "Duplicate JSON keys are not permitted.", 400)
        result[key] = value
    return result


async def _read_json(request: Request, model):
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise TeamError("invalid_content_type", "Content-Type must be application/json.", 400)
    raw = bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_TEAM_BODY:
                raise TeamError("request_payload_too_large", "Request exceeds its limit.", 413)
    try:
        parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_pairs)
    except (UnicodeDecodeError, ValueError) as error:
        raise TeamError("invalid_request", "Invalid team JSON payload.", 400) from error
    if not isinstance(parsed, dict):
        raise TeamError("invalid_request", "Team request payload must be a JSON object.", 400)
    try:
        return model.model_validate(parsed)
    except ValidationError as error:
        raise TeamError("invalid_request", "Invalid team request payload.", 400) from error


def _error_response(error: Exception) -> JSONResponse:
    if isinstance(error, TeamError):
        return JSONResponse(
            {"detail": {"code": error.code, "message": str(error)}},
            status_code=error.status,
            headers=HEADERS,
        )
    if isinstance(error, GoogleStepUpRequired):
        return JSONResponse(
            {
                "detail": {
                    "code": error.code,
                    "message": "Google re-authentication is required for Primary transfer.",
                }
            },
            status_code=error.status,
            headers=HEADERS,
        )
    if isinstance(error, InsufficientRoleError):
        return JSONResponse(
            {
                "detail": {
                    "code": "insufficient_role",
                    "message": "Your workspace role does not permit this action.",
                }
            },
            status_code=403,
            headers=HEADERS,
        )
    if isinstance(error, (ProviderUnavailable, TimeoutError)):
        return JSONResponse(
            {
                "detail": {
                    "code": "hosted_session_unavailable",
                    "message": "Workspace access is unavailable.",
                }
            },
            status_code=503,
            headers=HEADERS,
        )
    if isinstance(error, SessionExpired):
        return JSONResponse(
            {"detail": {"code": "renewal_required", "message": "Renew your workspace session."}},
            status_code=401,
            headers=HEADERS,
        )
    if isinstance(error, ProviderDenied):
        return JSONResponse(
            {
                "detail": {
                    "code": "hosted_session_expired",
                    "message": "Sign in again to this workspace.",
                }
            },
            status_code=401,
            headers=HEADERS,
        )
    raise error


async def _authorize(
    request: Request,
    ctx: _TeamContext,
    *,
    write: bool = False,
    required_capability: Capability | None = None,
):
    cookie, csrf = _read_cookie_and_origin(request, ctx, write=write)
    if write:
        _, _, member = await run_in_threadpool(
            ctx.sessions.authorize_member_with_restore,
            cookie,
            csrf=csrf,
            write=True,
            required_capability=required_capability,
        )
    else:
        _, _, member = await run_in_threadpool(
            ctx.sessions.authorize_member_read_with_restore_and_refresh,
            cookie,
            ctx.team.central,
            required_capability=required_capability,
        )
    return cookie, csrf, member


def operator_team_router(sessions: SourceSessions, team: TeamService, *, origin: str) -> APIRouter:
    router = APIRouter(include_in_schema=False)
    ctx = _TeamContext(
        origin=origin,
        cookie_name=IdentityCookiePolicy().operator,
        sessions=sessions,
        team=team,
    )
    _register_team_overview_and_invites(router, ctx)
    _register_team_member_updates(router, ctx)
    _register_team_member_removal(router, ctx)
    _register_transfer_initiate(router, ctx)
    _register_transfer_response(router, ctx)
    _register_break_glass_veto(router, ctx)
    return router


def _register_team_overview_and_invites(router: APIRouter, ctx: _TeamContext) -> None:
    @router.get("/api/hosted/team")
    async def get_team(request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=False, required_capability=Capability.TEAM_READ_SUMMARY
            )
            payload = await run_in_threadpool(ctx.team.overview, member)
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/invites")
    async def create_invite(request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, CreateInviteBody)
            payload = await run_in_threadpool(
                ctx.team.create_invite,
                member,
                email=body.email,
                role=body.role,
                display_name=body.displayName,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(
                payload,
                status_code=200 if payload.get("replayed") else 201,
                headers={**HEADERS, "Referrer-Policy": "no-referrer"},
            )
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/invites/{invite_id}/reissue")
    async def reissue_invite(invite_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.reissue_invite,
                member,
                invite_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(
                payload,
                status_code=200 if payload.get("replayed") else 201,
                headers={**HEADERS, "Referrer-Policy": "no-referrer"},
            )
        except Exception as error:
            return _error_response(error)

    @router.delete("/api/hosted/team/invites/{invite_id}")
    async def revoke_invite(invite_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.revoke_invite,
                member,
                invite_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)


def _register_team_member_updates(router: APIRouter, ctx: _TeamContext) -> None:
    @router.patch("/api/hosted/team/members/{member_id}/role")
    async def change_role(member_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, ChangeRoleBody)
            payload = await run_in_threadpool(
                ctx.team.change_member_role,
                member,
                member_id,
                role=body.role,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.patch("/api/hosted/team/members/{member_id}/display-name")
    async def update_display_name(member_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.PROFILE_SELF_WRITE
            )
            body = await _read_json(request, UpdateDisplayNameBody)
            payload = await run_in_threadpool(
                ctx.team.update_member_display_name,
                member,
                member_id,
                display_name=body.displayName,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/members/{member_id}/revoke-sessions")
    async def revoke_member_sessions(member_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.revoke_member_sessions,
                member,
                member_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)


def _register_team_member_removal(router: APIRouter, ctx: _TeamContext) -> None:
    @router.delete("/api/hosted/team/members/{member_id}")
    async def remove_member(member_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_MANAGE_STANDARD
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.remove_member,
                member,
                member_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/leave")
    async def leave_workspace(request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.TEAM_READ_SUMMARY
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.leave_workspace,
                member,
                idempotency_key=body.idempotencyKey,
            )
            response = JSONResponse(payload, headers=HEADERS)
            response.delete_cookie(
                ctx.cookie_name, secure=True, httponly=True, path="/", samesite="lax"
            )
            return response
        except Exception as error:
            return _error_response(error)


def _register_transfer_initiate(router: APIRouter, ctx: _TeamContext) -> None:
    @router.post("/api/hosted/team/primary-transfer/begin-initiate")
    async def begin_initiate(request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request,
                ctx,
                write=True,
                required_capability=Capability.WORKSPACE_PRIMARY_TRANSFER,
            )
            body = await _read_json(request, BeginTransferBody)
            payload = await run_in_threadpool(
                ctx.team.begin_initiate_primary_transfer,
                member,
                cookie,
                csrf,
                to_member_id=body.toMemberId,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/primary-transfer")
    async def initiate_transfer(request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request,
                ctx,
                write=True,
                required_capability=Capability.WORKSPACE_PRIMARY_TRANSFER,
            )
            body = await _read_json(request, InitiateTransferBody)
            payload = await run_in_threadpool(
                ctx.team.initiate_primary_transfer,
                member,
                cookie,
                csrf,
                InitiateTransferInput(
                    to_member_id=body.toMemberId,
                    challenge_id=body.challengeId,
                    recent_auth_grant=body.recentAuthGrant,
                    idempotency_key=body.idempotencyKey,
                ),
            )
            return JSONResponse(
                payload,
                status_code=200 if payload.get("replayed") else 201,
                headers=HEADERS,
            )
        except Exception as error:
            return _error_response(error)

    @router.delete("/api/hosted/team/primary-transfer/{transfer_id}")
    async def cancel_transfer(transfer_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request,
                ctx,
                write=True,
                required_capability=Capability.WORKSPACE_PRIMARY_TRANSFER,
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.cancel_primary_transfer,
                member,
                transfer_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)


def _register_transfer_response(router: APIRouter, ctx: _TeamContext) -> None:
    @router.post("/api/hosted/team/primary-transfer/{transfer_id}/begin-accept")
    async def begin_accept(transfer_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.WORKSPACE_PRIMARY_ACCEPT
            )
            payload = await run_in_threadpool(
                ctx.team.begin_accept_primary_transfer,
                member,
                cookie,
                csrf,
                transfer_id,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/primary-transfer/{transfer_id}/accept")
    async def accept_transfer(transfer_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.WORKSPACE_PRIMARY_ACCEPT
            )
            body = await _read_json(request, AcceptTransferBody)
            payload = await run_in_threadpool(
                ctx.team.accept_primary_transfer,
                member,
                cookie,
                csrf,
                AcceptTransferInput(
                    transfer_id=transfer_id,
                    challenge_id=body.challengeId,
                    recent_auth_grant=body.recentAuthGrant,
                    revoke_outgoing_other_sessions=body.revokeOutgoingOtherSessions,
                    idempotency_key=body.idempotencyKey,
                ),
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/primary-transfer/{transfer_id}/decline")
    async def decline_transfer(transfer_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            _, _, member = await _authorize(
                request, ctx, write=True, required_capability=Capability.WORKSPACE_PRIMARY_ACCEPT
            )
            body = await _read_json(request, IdempotencyBody)
            payload = await run_in_threadpool(
                ctx.team.decline_primary_transfer,
                member,
                transfer_id,
                idempotency_key=body.idempotencyKey,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)


def _register_break_glass_veto(router: APIRouter, ctx: _TeamContext) -> None:
    @router.post("/api/hosted/team/break-glass/{break_glass_id}/begin-veto")
    async def begin_veto(break_glass_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request,
                ctx,
                write=True,
                required_capability=Capability.WORKSPACE_PRIMARY_TRANSFER,
            )
            payload = await run_in_threadpool(
                ctx.team.begin_veto_break_glass,
                member,
                cookie,
                csrf,
                break_glass_id,
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)

    @router.post("/api/hosted/team/break-glass/{break_glass_id}/veto")
    async def veto_transfer(break_glass_id: CanonicalId, request: Request) -> JSONResponse:
        try:
            cookie, csrf, member = await _authorize(
                request,
                ctx,
                write=True,
                required_capability=Capability.WORKSPACE_PRIMARY_TRANSFER,
            )
            body = await _read_json(request, VetoBreakGlassBody)
            payload = await run_in_threadpool(
                ctx.team.veto_break_glass,
                member,
                cookie,
                csrf,
                VetoBreakGlassInput(
                    break_glass_id=break_glass_id,
                    challenge_id=body.challengeId,
                    recent_auth_grant=body.recentAuthGrant,
                    idempotency_key=body.idempotencyKey,
                ),
            )
            return JSONResponse(payload, headers=HEADERS)
        except Exception as error:
            return _error_response(error)
