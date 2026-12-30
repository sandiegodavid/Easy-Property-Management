"""Authenticated Operator hosted Settings endpoint (subscription, storage and protection)."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Request
from fastapi.responses import FileResponse, JSONResponse
from pydantic import Field, SecretStr, TypeAdapter, ValidationError
from sqlalchemy.exc import SQLAlchemyError
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.application.ui_contracts import Settings, SubscriptionUsage
from app.modules.hosted_access.domain.capabilities import Capability, has_capability
from app.modules.hosted_access.infrastructure.source_sessions import (
    InsufficientRoleError,
    SessionExpired,
)
from app.modules.hosted_access.infrastructure.usage_accounting import UsageSnapshot
from app.modules.workspace.application.backup_models import BackupError
from app.platform.hosted_contracts.reads import Freshness, FreshnessState
from app.platform.hosted_contracts.ui_states import (
    ActionState,
    StorageUsage,
    MaintenanceNotice,
    Protection,
    Section,
    UIAction,
)
from app.platform.hosted_contracts.values import Contract, EmailAddress
from app.platform.hosted_security_headers import API_SECURITY_HEADERS

_EMAIL_ADAPTER = TypeAdapter(EmailAddress)

SETTINGS_ROUTE = "/api/hosted/settings"
VERIFY_EVIDENCE_ROUTE = "/api/hosted/settings/verify-evidence"
EXPORT_ROUTE = "/api/hosted/settings/export"
MAX_EXPORT_BODY = 4096
HEADERS = API_SECURITY_HEADERS


class _ExportRequestBody(Contract):
    passphrase: Annotated[SecretStr, Field(min_length=1, max_length=512)]


def _read_session_cookie(
    request: Request, *, origin: str, cookie_name: str, require_csrf: bool = False
) -> tuple[str, str | None]:
    if (
        str(request.base_url).rstrip("/") != origin
        or request.scope.get("raw_path") != request.url.path.encode("ascii")
        or request.url.query
        or any(
            len(request.headers.getlist(key)) > 1
            for key in ("host", "origin", "cookie", "x-epm-csrf")
        )
    ):
        raise PermissionError("origin_denied")
    if require_csrf and request.headers.get("origin") != origin:
        raise PermissionError("origin_denied")
    cookies = [
        entry.strip().split("=", 1)
        for entry in request.headers.get("cookie", "").split(";")
        if "=" in entry
    ]
    values = [value for key, value in cookies if key == cookie_name]
    if len(values) != 1:
        raise ProviderDenied()
    csrf = request.headers.get("x-epm-csrf") if require_csrf else None
    if require_csrf and not csrf:
        raise ProviderDenied()
    return values[0], csrf


def _auth_error_response(error: Exception) -> JSONResponse:
    if isinstance(error, InsufficientRoleError):
        return JSONResponse(
            {
                "detail": {
                    "code": "insufficient_role",
                    "message": "Your workspace role does not permit this action.",
                },
                "error": {"code": "insufficient_role"},
            },
            status_code=403,
            headers=HEADERS,
        )
    if isinstance(error, PermissionError):
        return JSONResponse({"state": "rejected"}, status_code=403, headers=HEADERS)
    if isinstance(error, ProviderUnavailable):
        return JSONResponse({"state": "unavailable"}, status_code=503, headers=HEADERS)
    if isinstance(error, SessionExpired):
        return JSONResponse({"state": "renewal_required"}, status_code=401, headers=HEADERS)
    return JSONResponse({"state": "signed_out"}, status_code=401, headers=HEADERS)


@dataclass(frozen=True)
class OperatorSettingsInputs:
    origin: str
    usage_reader: Callable[[], UsageSnapshot | None]
    support_contact: str
    subscription_reader: Callable[[], SubscriptionUsage | None] | None = None
    protection_reader: Callable[[], Section[Protection]] | None = None
    maintenance_reader: Callable[[], Section[MaintenanceNotice]] | None = None
    evidence_integrity_reader: Callable[[], dict[str, int] | None] | None = None
    evidence_verifier: Callable[[], dict[str, object]] | None = None
    export_runner: Callable[[str, Path], object] | None = None
    export_staging_dir: Path | None = None
    maintenance_active: Callable[[], bool] | None = None

    def __post_init__(self) -> None:
        _EMAIL_ADAPTER.validate_python(self.support_contact)


def _unique_json_pairs(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result: dict[str, object] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


async def _read_export_body(request: Request) -> _ExportRequestBody:
    content_type = request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
    if content_type != "application/json":
        raise ValueError("Content-Type must be application/json.")
    raw = bytearray()
    async with asyncio.timeout(10):
        async for chunk in request.stream():
            raw.extend(chunk)
            if len(raw) > MAX_EXPORT_BODY:
                raise OverflowError("Request payload exceeds limit.")
    parsed = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique_json_pairs)
    if not isinstance(parsed, dict):
        raise ValueError("Export request payload must be a JSON object.")
    return _ExportRequestBody.model_validate(parsed)


def _read_section(reader):
    try:
        return reader() if reader is not None else None
    except SQLAlchemyError, ProviderUnavailable, OSError:
        return None


def operator_settings_router(sessions, inputs: OperatorSettingsInputs, *, central) -> APIRouter:
    """Expose GET /api/hosted/settings returning the validated H04 Settings contract."""
    router = APIRouter(include_in_schema=False)
    cookie_name = IdentityCookiePolicy().operator

    @router.get(SETTINGS_ROUTE)
    def read_settings(request: Request) -> JSONResponse:
        try:
            cookie, _ = _read_session_cookie(request, origin=inputs.origin, cookie_name=cookie_name)
            _, _, member = sessions.authorize_member_read_with_restore_and_refresh(cookie, central)
            scope = sessions.destination.binding().scope
        except (PermissionError, ProviderUnavailable, SessionExpired, ProviderDenied) as error:
            return _auth_error_response(error)

        snapshot = _read_section(inputs.usage_reader)
        usage_section, breakdown = _usage_section(snapshot)
        protection_section = _read_section(inputs.protection_reader) or Section[Protection](
            state="unavailable",
            freshness=Freshness(
                state=FreshnessState.UNAVAILABLE,
                error_code="backup_protection_unavailable",
            ),
        )
        maintenance_section = (
            inputs.maintenance_reader()
            if inputs.maintenance_reader is not None
            else Section[MaintenanceNotice](
                state="unavailable",
                freshness=Freshness(
                    state=FreshnessState.UNAVAILABLE,
                    error_code="no_announced_maintenance",
                ),
            )
        )
        settings = Settings(
            scope=scope,
            subscription=_read_section(inputs.subscription_reader),
            usage=usage_section,
            protection=protection_section,
            support_contact=inputs.support_contact,
            maintenance=maintenance_section,
            actions=(ActionState(action=UIAction.READ_SETTINGS, enabled=True),),
        )
        payload = settings.model_dump(mode="json")
        payload["usageBreakdown"] = breakdown
        payload["canExportWorkspace"] = inputs.export_runner is not None and has_capability(
            member.role, Capability.WORKSPACE_EXPORT_FULL
        )
        integrity = (
            inputs.evidence_integrity_reader()
            if inputs.evidence_integrity_reader is not None
            else None
        )
        if integrity is not None:
            payload["evidenceIntegrity"] = {
                **integrity,
                "canRetryVerification": inputs.evidence_verifier is not None
                and has_capability(member.role, Capability.FILES_WRITE),
            }
        else:
            payload["evidenceIntegrity"] = None
        return JSONResponse(payload, headers=HEADERS)

    @router.post(VERIFY_EVIDENCE_ROUTE)
    def verify_pending_evidence(request: Request) -> JSONResponse:
        try:
            cookie, csrf = _read_session_cookie(
                request, origin=inputs.origin, cookie_name=cookie_name, require_csrf=True
            )
            sessions.authorize_with_restore(
                cookie,
                csrf=csrf,
                write=True,
                required_capability=Capability.FILES_WRITE,
            )
        except (PermissionError, ProviderUnavailable, SessionExpired, ProviderDenied) as error:
            return _auth_error_response(error)
        if inputs.evidence_verifier is None:
            return JSONResponse(
                {"error": {"code": "evidence_verification_unavailable"}},
                status_code=503,
                headers=HEADERS,
            )
        result = inputs.evidence_verifier()
        integrity = (
            inputs.evidence_integrity_reader()
            if inputs.evidence_integrity_reader is not None
            else None
        )
        return JSONResponse(
            {
                **result,
                "evidenceIntegrity": (
                    {**integrity, "canRetryVerification": True} if integrity is not None else None
                ),
            },
            headers=HEADERS,
        )

    _register_export_route(router, sessions, inputs, cookie_name)
    return router


def _register_export_route(
    router: APIRouter, sessions, inputs: OperatorSettingsInputs, cookie_name: str
) -> None:
    @router.post(EXPORT_ROUTE)
    async def export_workspace(request: Request):
        try:
            cookie, csrf = _read_session_cookie(
                request, origin=inputs.origin, cookie_name=cookie_name, require_csrf=True
            )
            await run_in_threadpool(
                sessions.authorize_with_restore,
                cookie,
                csrf=csrf,
                write=True,
                required_capability=Capability.WORKSPACE_EXPORT_FULL,
            )
        except (PermissionError, ProviderUnavailable, SessionExpired, ProviderDenied) as error:
            return _auth_error_response(error)
        try:
            body = await _read_export_body(request)
        except OverflowError:
            return JSONResponse(
                {"error": {"code": "request_payload_too_large"}},
                status_code=413,
                headers=HEADERS,
            )
        except UnicodeDecodeError, ValueError, ValidationError:
            return JSONResponse(
                {"error": {"code": "invalid_request", "message": "Provide an export passphrase."}},
                status_code=400,
                headers=HEADERS,
            )
        if inputs.export_runner is None:
            return JSONResponse(
                {"error": {"code": "portable_export_unavailable"}},
                status_code=503,
                headers=HEADERS,
            )
        if inputs.maintenance_active is not None and inputs.maintenance_active():
            return JSONResponse(
                {
                    "error": {
                        "code": "maintenance_in_progress",
                        "message": "Workspace maintenance is currently in progress.",
                    }
                },
                status_code=503,
                headers=HEADERS,
            )
        return await _stream_portable_export(inputs, body.passphrase.get_secret_value())


def _resolve_exported_path(result: object, default_path: Path, staging_dir: Path) -> Path | None:
    candidate = default_path
    if isinstance(result, Path):
        candidate = result
    elif hasattr(result, "archive_path") and isinstance(result.archive_path, Path):
        candidate = result.archive_path
    try:
        resolved = candidate.resolve(strict=True)
        resolved.relative_to(staging_dir.resolve())
    except OSError, ValueError:
        return None
    return resolved if resolved.is_file() else None


async def _stream_portable_export(inputs: OperatorSettingsInputs, passphrase: str):
    staging_parent = inputs.export_staging_dir
    if staging_parent is not None:
        staging_parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp_dir = Path(
        tempfile.mkdtemp(
            prefix="epm-hosted-export-",
            dir=str(staging_parent) if staging_parent is not None else None,
        )
    )
    output_path = tmp_dir / "epm-workspace-export.epm-backup"
    try:
        assert inputs.export_runner is not None
        result = await run_in_threadpool(inputs.export_runner, passphrase, output_path)
    except BackupError as error:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        message = str(error)
        status_code = 400 if "passphrase" in message.lower() else 409
        return JSONResponse(
            {"error": {"code": "portable_export_failed", "message": message}},
            status_code=status_code,
            headers=HEADERS,
        )
    except Exception:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return JSONResponse(
            {"error": {"code": "portable_export_unavailable"}},
            status_code=503,
            headers=HEADERS,
        )
    resolved_path = _resolve_exported_path(result, output_path, tmp_dir)
    if resolved_path is None:
        shutil.rmtree(tmp_dir, ignore_errors=True)
        return JSONResponse(
            {"error": {"code": "portable_export_unavailable"}},
            status_code=503,
            headers=HEADERS,
        )
    return FileResponse(
        path=resolved_path,
        media_type="application/octet-stream",
        filename="epm-workspace-export.epmb",
        headers={**HEADERS, "Cache-Control": "no-store", "Referrer-Policy": "no-referrer"},
        background=BackgroundTask(shutil.rmtree, tmp_dir, True),
    )


def _usage_section(
    snapshot: UsageSnapshot | None,
) -> tuple[Section[StorageUsage], dict[str, object] | None]:
    if snapshot is None:
        return (
            Section[StorageUsage](
                state="unavailable",
                freshness=Freshness(
                    state=FreshnessState.UNAVAILABLE,
                    error_code="usage_accounting_unavailable",
                ),
            ),
            None,
        )
    return (
        Section[StorageUsage](
            state="ready",
            data=StorageUsage(
                quota_mode=snapshot.storage_mode,
                used_bytes=snapshot.used_bytes,
            ),
            freshness=Freshness(
                state=FreshnessState.KNOWN,
                as_of=snapshot.observed_at,
                source_revision=f"usage:{snapshot.revision}",
            ),
        ),
        {
            "committedDbBytes": snapshot.committed_db_bytes,
            "retainedFileBytes": snapshot.retained_file_bytes,
            "reservedBytes": snapshot.reserved_bytes,
            "remainingBytes": snapshot.remaining_bytes,
            "measurementVersion": snapshot.measurement_version,
        },
    )
