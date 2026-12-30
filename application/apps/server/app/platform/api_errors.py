"""Shared HTTP problem contract for the local API.

Routers retain ownership of their domain-specific error codes.  This module
keeps the response envelope and HTTP meaning of those codes consistent.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, HTTPException, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from app.platform.actor_context import InsufficientCapabilityError
from app.platform.attempt_fences import ClosedCommandError
from app.platform.conflict_attribution import resolve_conflict_attribution

from app.platform.module_integrity import ModuleIntegrityReport, label_for_module
from app.platform.validation_errors import is_size_limit_violation


def api_problem(status_code: int, code: str, message: str, **details: Any) -> HTTPException:
    """Create the one API error envelope consumed by UI-001."""
    return HTTPException(status_code, {"code": code, "message": message, **details})


def domain_problem(
    error: Exception,
    *,
    status_code: int,
    code: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    **details: Any,
) -> HTTPException:
    """Adapt a domain exception without making the API parse its prose."""
    enriched = dict(details)
    if status_code == status.HTTP_409_CONFLICT and "lastUpdatedByDisplayName" not in enriched:
        resolved_type = entity_type or getattr(error, "entity_type", None)
        resolved_id = entity_id or getattr(error, "entity_id", None)
        enriched.update(
            resolve_conflict_attribution(
                str(resolved_type) if resolved_type else None,
                str(resolved_id) if resolved_id else None,
            )
        )
    return api_problem(
        status_code, code or getattr(error, "code", "domain_error"), str(error), **enriched
    )


def workspace_unavailable(message: str) -> HTTPException:
    return api_problem(status.HTTP_503_SERVICE_UNAVAILABLE, "workspace_unavailable", message)


def module_degraded_problem(report: ModuleIntegrityReport) -> HTTPException:
    label = label_for_module(report.module)
    return api_problem(
        status.HTTP_503_SERVICE_UNAVAILABLE,
        "module_degraded",
        f"{label} is temporarily unavailable pending review.",
        module=report.module,
        accessMode=report.access_mode,
        diagnosticCode=report.diagnostic_code,
        supportReference=report.support_reference,
    )


def require_module_ready(
    runtime,
    module_key: str,
    *,
    write: bool = False,
    extra_modules: tuple[str, ...] = (),
) -> None:
    """Enforce workspace readiness and per-module Tier 2 isolation."""
    if not runtime.ready or runtime.error:
        raise workspace_unavailable(str(runtime.error or "Workspace is not ready."))
    if write and not runtime.can_write:
        raise workspace_unavailable("Workspace writer lock is unavailable.")
    for key in (module_key, *extra_modules):
        if runtime.is_module_blocked(key, write=write):
            report = runtime.degraded_modules.get(key)
            if report is not None:
                raise module_degraded_problem(report)
            raise api_problem(
                status.HTTP_503_SERVICE_UNAVAILABLE,
                "module_degraded",
                f"{label_for_module(key)} is temporarily unavailable pending review.",
                module=key,
            )


def module_integrity_dependency(runtime, module_key: str):
    """FastAPI router dependency enforcing Tier 2 blocked/read-only isolation."""

    def _guard(request: Request, response: Response) -> None:
        if not runtime.ready or runtime.error:
            return
        write = request.method.upper() not in {"GET", "HEAD", "OPTIONS"}
        report = runtime.degraded_modules.get(module_key)
        if report is None:
            return
        if runtime.is_module_blocked(module_key, write=write):
            raise module_degraded_problem(report)
        response.headers["X-EPM-Module-Degraded"] = module_key

    return _guard


def register_api_error_handlers(app: FastAPI) -> None:
    """Map schema bounds to 413 and all other request schema failures to 422."""

    @app.exception_handler(InsufficientCapabilityError)
    async def insufficient_capability(
        _: Request, error: InsufficientCapabilityError
    ) -> JSONResponse:
        return JSONResponse(
            status_code=403,
            content={
                "detail": {
                    "code": error.code,
                    "message": str(error),
                }
            },
        )

    @app.exception_handler(ClosedCommandError)
    async def closed_command(_: Request, error: ClosedCommandError) -> JSONResponse:
        return JSONResponse(
            status_code=409,
            content={
                "detail": {
                    "code": "submission_closed",
                    "message": str(error),
                }
            },
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
        problem = validation_problem(error)
        return JSONResponse(status_code=problem.status_code, content={"detail": problem.detail})


def validation_problem(error: RequestValidationError | ValidationError) -> HTTPException:
    """Return 413 for bounded content and 422 for malformed typed input."""
    if any(is_size_limit_violation(item) for item in error.errors()):
        return api_problem(
            413, "request_payload_too_large", "Request content exceeds an allowed limit."
        )
    return api_problem(422, "request_validation", "Request validation failed.")
