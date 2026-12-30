"""FastAPI router for DATA-004 Workspace CSV Export (hosted & standalone)."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Literal

from fastapi import APIRouter, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.routing import APIRoute

from app.modules.exports.api.schemas import (
    ExportBlockedItem,
    ExportCatalogResponse,
    ExportCategoryContract,
    ExportChallengeResponse,
    ExportCreateRequest,
    ExportDatasetContract,
    ExportDatasetOutcomeContract,
    ExportDisclosureOptionsBody,
    ExportDownloadRequest,
    ExportFinancialSummaryContract,
    ExportGenerateChallengeRequest,
    ExportLimitsContract,
    ExportOperationListResponse,
    ExportOperationResponse,
    ExportPreviewItem,
    ExportPreviewRequest,
    ExportPreviewResponse,
    ExportProtectedSummaryContract,
    ExportVerificationBinding,
)
from app.modules.exports.application.authorization import (
    ExportAuthError,
    ExportRequestCredentials,
    map_store_error_status,
)
from app.modules.exports.application.delivery import ExportDeliveryError
from app.modules.exports.application.service import (
    AdmitExportInput,
    GenerateChallengeInput,
    PreviewExportInput,
    PreviewPayload,
    WorkspaceExportsService,
)
from app.modules.exports.domain.lifecycle import ExportOperationRecord, ExportStoreError
from app.modules.exports.domain.models import DisclosureOptions, ExportPlanError
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.platform.hosted_security_headers import API_SECURITY_HEADERS

EXPORTS_ROUTE_PREFIX = "/api/hosted/exports"
MAX_EXPORT_JSON_BODY = 64 * 1024
HEADERS = dict(API_SECURITY_HEADERS)
_MUTATING_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_OPERATOR_COOKIE = IdentityCookiePolicy().operator


@dataclass(frozen=True)
class _RouterContext:
    service_provider: Callable[[], WorkspaceExportsService]
    mode: Literal["hosted", "standalone"]
    origin: str | None


def _error_response(
    code: str,
    status_code: int,
    message: str,
    *,
    retry_after_s: int | None = None,
) -> JSONResponse:
    headers = dict(HEADERS)
    body: dict[str, object] = {"code": code, "message": message}
    if retry_after_s is not None:
        headers["Retry-After"] = str(retry_after_s)
        body["retryAfterSeconds"] = retry_after_s
    return JSONResponse(body, status_code=status_code, headers=headers)


def _read_hosted_cookie_and_csrf(
    request: Request,
    *,
    origin: str,
    require_csrf: bool,
) -> tuple[str | None, str | None]:
    if (
        str(request.base_url).rstrip("/") != origin
        or request.scope.get("raw_path") != request.url.path.encode("ascii")
        or request.url.query
        or any(
            len(request.headers.getlist(key)) > 1
            for key in ("host", "origin", "cookie", "x-epm-csrf")
        )
    ):
        raise ExportAuthError("origin_denied", 403, "Request origin or headers are not permitted.")
    if require_csrf and request.headers.get("origin") != origin:
        raise ExportAuthError("origin_denied", 403, "Cross-origin mutation rejected.")
    cookies = [
        entry.strip().split("=", 1)
        for entry in request.headers.get("cookie", "").split(";")
        if "=" in entry
    ]
    values = [value for key, value in cookies if key == _OPERATOR_COOKIE]
    cookie = values[0] if len(values) == 1 else None
    csrf = request.headers.get("x-epm-csrf") if require_csrf else None
    return cookie, csrf


def _to_disclosures(body: ExportDisclosureOptionsBody) -> DisclosureOptions:
    return DisclosureOptions(
        include_private_notes=body.includePrivateNotes,
        include_communication_content=body.includeCommunicationContent,
        include_unsent_communication_drafts=body.includeUnsentDrafts,
        include_provider_references=body.includeProviderReferences,
    )


def _map_disclosures_body(raw: Mapping[str, bool] | None) -> ExportDisclosureOptionsBody:
    data = raw or {}
    return ExportDisclosureOptionsBody(
        includePrivateNotes=bool(data.get("include_private_notes", False)),
        includeCommunicationContent=bool(data.get("include_communication_content", False)),
        includeUnsentDrafts=bool(data.get("include_unsent_communication_drafts", False)),
        includeProviderReferences=bool(data.get("include_provider_references", False)),
    )


def _map_protected_summary(
    summary: dict[str, object] | None,
) -> ExportProtectedSummaryContract | None:
    if summary is None:
        return None
    fin_raw = summary.get("financial_summary")
    fin_model = None
    if isinstance(fin_raw, dict):
        fin_model = ExportFinancialSummaryContract(
            dateCoverageStart=fin_raw.get("date_coverage_start"),
            dateCoverageEnd=fin_raw.get("date_coverage_end"),
            asOfUtc=str(fin_raw.get("as_of_utc", "")),
            metrics={str(k): str(v) for k, v in dict(fin_raw.get("metrics") or {}).items()},
            caveats=[str(c) for c in (fin_raw.get("caveats") or ())],
        )
    return ExportProtectedSummaryContract(
        isPartial=bool(summary.get("is_partial", False)),
        snapshotAtUtc=str(summary.get("snapshot_at_utc", "")),
        completedAtUtc=str(summary.get("completed_at_utc", "")),
        coverageScope=str(summary.get("coverage_scope", "core_records")),
        formatVersion=str(summary.get("format_version", "1.0")),
        warnings=[str(w) for w in (summary.get("warnings") or ())],
        financialSummary=fin_model,
        extraNotes=[str(n) for n in (summary.get("extra_notes") or ())],
    )


def _map_operation(
    op: ExportOperationRecord,
    *,
    summary: dict[str, object] | None = None,
) -> ExportOperationResponse:
    selected_count = sum(1 for d in op.datasets if d.selection_origin == "selected")
    return ExportOperationResponse(
        operationId=op.operation_id,
        supportReference=op.operation_id[:12].upper(),
        acceptedVersion=op.accepted_version,
        coverageScope=op.coverage_scope,  # type: ignore[arg-type]
        selectionDigest=op.selection_digest,
        lifecycleState=op.lifecycle_state.value,
        stage=op.stage.value,
        artifactState=op.artifact_state.value,
        reasonCode=op.reason_code,
        disclosures=_map_disclosures_body(op.disclosures),
        selectedDatasetCount=selected_count,
        includedDatasetCount=op.included_dataset_count,
        failedDatasetCount=op.failed_dataset_count,
        totalRowCount=op.total_rows,
        packageBytes=op.package_bytes,
        snapshotAtUtc=op.snapshot_at_utc,
        createdAt=op.created_at,
        startedAt=op.started_at,
        completedAt=op.completed_at,
        expiresAt=op.expires_at,
        statusUrl=f"{EXPORTS_ROUTE_PREFIX}/{op.operation_id}",
        datasets=[
            ExportDatasetOutcomeContract(
                datasetKey=d.dataset_key,
                selectionOrigin=d.selection_origin,  # type: ignore[arg-type]
                outcomeStatus=d.outcome_status.value,
                rowCount=d.row_count,
                reasonCode=d.reason_code,
                dependencyReasonCode=d.dependency_reason_code,
                warningCount=d.warning_count,
            )
            for d in op.datasets
        ],
        protectedSummary=_map_protected_summary(summary),
    )


def _map_preview_response(
    svc: WorkspaceExportsService,
    res: PreviewPayload,
) -> ExportPreviewResponse:
    reg = svc.registry
    counts = res.estimates.counts_by_dataset
    selected_items = [
        ExportPreviewItem(
            datasetKey=key,
            category=reg.get(key).descriptor.category,
            label=reg.get(key).descriptor.label,
            selectionOrigin="selected",
            estimatedRows=counts.get(key),
            dependencies=list(reg.get(key).descriptor.dependencies),
        )
        for key in res.plan.selected_datasets
    ]
    req_items = [
        ExportPreviewItem(
            datasetKey=key,
            category=reg.get(key).descriptor.category,
            label=reg.get(key).descriptor.label,
            selectionOrigin="required",
            estimatedRows=counts.get(key),
            dependencies=list(reg.get(key).descriptor.dependencies),
        )
        for key in res.plan.required_datasets
    ]
    blocked_items = [
        ExportBlockedItem(
            datasetKey=b.dataset_key,
            category=reg.get(b.dataset_key).descriptor.category,
            label=reg.get(b.dataset_key).descriptor.label,
            reasonCode=b.reason_code,
        )
        for b in res.plan.blocked_datasets
    ]
    return ExportPreviewResponse(
        formatVersion=res.plan.format_version,
        coverageScope=res.plan.coverage_scope.value,  # type: ignore[arg-type]
        selectionDigest=res.plan.selection_digest,
        selectedDatasets=selected_items,
        requiredDependencies=req_items,
        blockedDatasets=blocked_items,
        estimatesAvailable=res.estimates.estimates_available,
        estimatedAtUtc=res.estimates.estimated_at_utc,
        showPrivateNotes=res.show_private_notes,
        showProviderReferences=res.show_provider_references,
        showCommunicationContent=res.show_communication_content,
        showUnsentDrafts=res.show_unsent_drafts,
        requiresSensitiveAcknowledgement=res.requires_sensitive_acknowledgement,
        disclaimers=list(res.disclaimers),
        warnings=list(res.warnings),
        sourceReadOnlyWarning=res.source_read_only_warning,
        verificationBinding=ExportVerificationBinding(
            formatVersion=res.plan.format_version,
            selectionDigest=res.plan.selection_digest,
            requiresSensitiveAcknowledgement=res.requires_sensitive_acknowledgement,
        ),
    )


def _handle_exception(exc: Exception) -> JSONResponse:
    if isinstance(exc, ExportAuthError):
        return _error_response(exc.code, exc.status_code, exc.message)
    if isinstance(exc, ExportPlanError):
        return _error_response(exc.code, 422, exc.message)
    if isinstance(exc, ExportStoreError):
        status = map_store_error_status(exc)
        retry_after = 60 if status == 429 else None
        return _error_response(exc.code, status, exc.message, retry_after_s=retry_after)
    if isinstance(exc, ExportDeliveryError):
        return _error_response(exc.code, exc.status_code, exc.message)
    if isinstance(exc, RequestValidationError):
        return _error_response("invalid_request", 422, "Export request payload is invalid.")
    return _error_response(
        "export_unavailable", 503, "CSV export service is temporarily unavailable."
    )


def _make_export_route_class(
    mode: Literal["hosted", "standalone"],
    origin: str | None,
) -> type[APIRoute]:
    class _BoundedExportRoute(APIRoute):
        def get_route_handler(self):
            original = super().get_route_handler()

            async def wrapped(request: Request):
                try:
                    require_csrf = request.method.upper() in _MUTATING_METHODS
                    if mode == "hosted":
                        cookie, csrf = _read_hosted_cookie_and_csrf(
                            request, origin=str(origin), require_csrf=require_csrf
                        )
                        request.state.export_cookie = cookie
                        request.state.export_csrf = csrf
                    if require_csrf:
                        raw = await request.body()
                        if len(raw) > MAX_EXPORT_JSON_BODY:
                            raise ExportAuthError(
                                "request_body_too_large",
                                413,
                                "Export request body exceeds the maximum allowed size.",
                            )
                    return await original(request)
                except Exception as exc:
                    return _handle_exception(exc)

            return wrapped

    return _BoundedExportRoute


def _creds_from_request(
    ctx: _RouterContext,
    request: Request,
    *,
    signed_grant: str | None = None,
    local_confirmed: bool = False,
) -> ExportRequestCredentials:
    if ctx.mode == "hosted":
        return ExportRequestCredentials(
            cookie=getattr(request.state, "export_cookie", None),
            csrf=getattr(request.state, "export_csrf", None),
            signed_grant=signed_grant,
            local_confirmed=False,
        )
    return ExportRequestCredentials(local_confirmed=local_confirmed)


def _register_catalog_and_plan_routes(router: APIRouter, ctx: _RouterContext) -> None:
    @router.get("/catalog", response_model=ExportCatalogResponse, operation_id="exports_catalog")
    def get_catalog(request: Request):
        payload = ctx.service_provider().get_catalog(_creds_from_request(ctx, request))
        resp = ExportCatalogResponse(
            formatVersion=payload.format_version,
            coverageScope=payload.coverage_scope.value,  # type: ignore[arg-type]
            accessMode=payload.access_mode,
            outstandingMilestoneBCategories=list(payload.outstanding_milestone_b_categories),
            readBlockedModules=list(payload.read_blocked_modules),
            sourceReadOnlyWarning=payload.source_read_only_warning,
            reusableSelection=(
                list(payload.reusable_selection) if payload.reusable_selection is not None else None
            ),
            categories=[ExportCategoryContract(**c) for c in payload.categories],
            datasets=[ExportDatasetContract(**d) for d in payload.datasets],
            limits=ExportLimitsContract(**payload.limits),
        )
        return JSONResponse(resp.model_dump(mode="json"), headers=HEADERS)

    @router.post("/preview", response_model=ExportPreviewResponse, operation_id="exports_preview")
    def preview_export(request: Request, body: ExportPreviewRequest):
        svc = ctx.service_provider()
        res = svc.preview(
            PreviewExportInput(
                selected_datasets=body.datasets,
                disclosures=_to_disclosures(body.disclosures),
                format_version=body.formatVersion,
            ),
            _creds_from_request(ctx, request),
        )
        return JSONResponse(
            _map_preview_response(svc, res).model_dump(mode="json"), headers=HEADERS
        )

    @router.post(
        "/challenges/generate",
        response_model=ExportChallengeResponse,
        operation_id="exports_begin_generate_challenge",
    )
    def begin_generate_challenge(request: Request, body: ExportGenerateChallengeRequest):
        challenge, reauth_url, digest = ctx.service_provider().begin_generate_challenge(
            GenerateChallengeInput(
                raw_request_key=body.requestKey,
                selected_datasets=body.datasets,
                disclosures=_to_disclosures(body.disclosures),
                sensitive_acknowledged=body.sensitiveAcknowledged,
                format_version=body.formatVersion,
            ),
            _creds_from_request(ctx, request),
        )
        resp = ExportChallengeResponse(
            challengeId=challenge.challenge_id,
            requestHash=challenge.request_hash,
            expiresAt=challenge.expires_at,
            selectionDigest=digest,
            reauthUrl=reauth_url,
        )
        return JSONResponse(resp.model_dump(mode="json"), headers=HEADERS)


def _register_operation_routes(router: APIRouter, ctx: _RouterContext) -> None:
    @router.post(
        "", response_model=ExportOperationResponse, status_code=202, operation_id="exports_admit"
    )
    def admit_export(request: Request, body: ExportCreateRequest):
        op = ctx.service_provider().admit_export(
            AdmitExportInput(
                raw_request_key=body.requestKey,
                selected_datasets=body.datasets,
                disclosures=_to_disclosures(body.disclosures),
                sensitive_acknowledged=body.sensitiveAcknowledged,
                expected_selection_digest=body.expectedSelectionDigest,
                format_version=body.formatVersion,
            ),
            _creds_from_request(
                ctx,
                request,
                signed_grant=body.recentAuthGrant,
                local_confirmed=body.localConfirmed,
            ),
        )
        return JSONResponse(
            _map_operation(op).model_dump(mode="json"), status_code=202, headers=HEADERS
        )

    @router.get(
        "/by-key/{request_key}",
        response_model=ExportOperationResponse,
        operation_id="exports_get_by_key",
    )
    def get_by_request_key(request_key: str, request: Request):
        detail = ctx.service_provider().get_by_request_key(
            request_key, _creds_from_request(ctx, request)
        )
        return JSONResponse(
            _map_operation(detail.operation, summary=detail.summary).model_dump(mode="json"),
            headers=HEADERS,
        )

    @router.get("", response_model=ExportOperationListResponse, operation_id="exports_list_recent")
    def list_recent(request: Request):
        ops = ctx.service_provider().list_recent(_creds_from_request(ctx, request))
        resp = ExportOperationListResponse(items=[_map_operation(op) for op in ops])
        return JSONResponse(resp.model_dump(mode="json"), headers=HEADERS)

    @router.get(
        "/{operation_id}",
        response_model=ExportOperationResponse,
        operation_id="exports_get_operation",
    )
    def get_operation(operation_id: str, request: Request):
        detail = ctx.service_provider().get_operation(
            operation_id, _creds_from_request(ctx, request)
        )
        return JSONResponse(
            _map_operation(detail.operation, summary=detail.summary).model_dump(mode="json"),
            headers=HEADERS,
        )


def _register_delivery_routes(router: APIRouter, ctx: _RouterContext) -> None:
    @router.post(
        "/{operation_id}/cancel",
        response_model=ExportOperationResponse,
        operation_id="exports_cancel_operation",
    )
    def cancel_operation(operation_id: str, request: Request):
        op = ctx.service_provider().cancel_operation(
            operation_id, _creds_from_request(ctx, request)
        )
        return JSONResponse(_map_operation(op).model_dump(mode="json"), headers=HEADERS)

    @router.post(
        "/{operation_id}/challenges/download",
        response_model=ExportChallengeResponse,
        operation_id="exports_begin_download_challenge",
    )
    def begin_download_challenge(operation_id: str, request: Request):
        challenge, reauth_url = ctx.service_provider().begin_download_challenge(
            operation_id, _creds_from_request(ctx, request)
        )
        resp = ExportChallengeResponse(
            challengeId=challenge.challenge_id,
            requestHash=challenge.request_hash,
            expiresAt=challenge.expires_at,
            reauthUrl=reauth_url,
        )
        return JSONResponse(resp.model_dump(mode="json"), headers=HEADERS)

    @router.post("/{operation_id}/download", operation_id="exports_download_artifact")
    def download_artifact(
        operation_id: str,
        request: Request,
        body: ExportDownloadRequest | None = None,
    ):
        parsed = body or ExportDownloadRequest()
        prepared = ctx.service_provider().prepare_download(
            operation_id,
            _creds_from_request(
                ctx,
                request,
                signed_grant=parsed.recentAuthGrant,
                local_confirmed=parsed.localConfirmed,
            ),
        )
        return StreamingResponse(
            prepared.chunks,
            media_type="application/zip",
            headers={**HEADERS, **prepared.headers},
        )

    @router.delete(
        "/{operation_id}/artifact",
        response_model=ExportOperationResponse,
        operation_id="exports_delete_artifact",
    )
    def delete_artifact(operation_id: str, request: Request):
        op = ctx.service_provider().delete_artifact(operation_id, _creds_from_request(ctx, request))
        return JSONResponse(_map_operation(op).model_dump(mode="json"), headers=HEADERS)


def build_exports_router(
    service_provider: Callable[[], WorkspaceExportsService],
    *,
    mode: Literal["hosted", "standalone"],
    origin: str | None = None,
) -> APIRouter:
    """Mount DATA-004 Workspace CSV Export endpoints on hosted destination or standalone app."""
    if mode == "hosted" and not origin:
        raise ValueError("Hosted exports router requires an explicit source origin.")
    ctx = _RouterContext(service_provider=service_provider, mode=mode, origin=origin)
    router = APIRouter(
        prefix=EXPORTS_ROUTE_PREFIX,
        tags=["exports"],
        route_class=_make_export_route_class(mode, origin),
    )
    _register_catalog_and_plan_routes(router, ctx)
    _register_operation_routes(router, ctx)
    _register_delivery_routes(router, ctx)
    return router
