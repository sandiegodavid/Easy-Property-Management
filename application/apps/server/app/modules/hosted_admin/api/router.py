"""Admin-lite HTTP API routes mounted on the protected Admin origin."""

from __future__ import annotations

from base64 import urlsafe_b64decode, urlsafe_b64encode
from collections.abc import Awaitable, Callable
from hmac import compare_digest
from pathlib import Path
import re
from typing import Any
from uuid import UUID, uuid4, uuid5

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.infrastructure.admin_sessions import AdminSessions
from app.modules.hosted_admin.application.errors import AdminControlError
from app.modules.hosted_admin.application.pilot_contracts import (
    AdminCommand,
    AdmissionCommitment,
    CreateAssignment,
    RefreshSource,
    ReissueInvitation,
    RepairRuntime,
)
from app.modules.hosted_admin.application.ui_contracts import AdminFilters
from app.modules.hosted_admin.infrastructure.reviewed_admission import (
    Admission,
    qualification_summary,
    free_commitment,
    reviewed_result,
)
from app.modules.hosted_admin.infrastructure.admin_control import (
    AdminControlService,
    IntegrityRemediationCompletion,
    IntegrityRemediationIntent,
)
from app.modules.hosted_admin.infrastructure.break_glass import (
    AdminBreakGlassService,
    CancelBreakGlassInput,
    ExecuteBreakGlassInput,
    StageBreakGlassInput,
)
from app.modules.hosted_admin.infrastructure.capacity_store import load_capacity_state
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment,
    Profile,
    capacity_status,
    SetupChecks,
    prerequisites,
)
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    PILOT_V1_PLAN_CODE,
    PILOT_V1_POLICY_VERSION,
    PILOT_V1_USABLE_BYTES,
)
from app.modules.hosted_admin.infrastructure.storage_alerts import load_storage_budget_badge
from app.platform.hosted_contracts.authority import AdminAuthority, ObservationQuery
from app.modules.hosted_admin.infrastructure.provision_progress import enqueue
from app.platform.hosted_contracts.operations import CommandIntent, SemanticConflict
from app.platform.hosted_contracts.reads import ContinuationCursor
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import DeploymentScope, WorkspaceScope

DEFAULT_PAGE_LIMIT = 20
MAX_PAGE_LIMIT = 50
MAX_CURSOR_BYTES = 4096
ADMIN_HTTP_NAMESPACE = UUID("6b92b5c4-0b8d-5f11-94c8-2a7e4a712301")
DEFAULT_STORAGE_BUDGET_BADGE_PATH = Path("/run/epm-storage-alerts/storage-budget-alerts.json")

CookieReader = Callable[[Request, str], str]
BodyReader = Callable[[Request], Awaitable[dict[str, Any]]]


def _canonical_uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except ValueError as error:
        raise AdminControlError(
            "invalid_identifier", "Invalid canonical ID.", status=400
        ) from error
    if str(parsed) != value:
        raise AdminControlError("invalid_identifier", "Invalid canonical ID.", status=400)
    return value


def _encode_cursor(cursor: ContinuationCursor) -> str:
    raw = cursor.model_dump_json().encode("utf-8")
    return urlsafe_b64encode(raw).decode("ascii").rstrip("=")


def _decode_cursor(token: str) -> ContinuationCursor:
    if not token or len(token) > MAX_CURSOR_BYTES:
        raise AdminControlError("invalid_cursor", "Invalid pagination cursor.", status=400)
    padding = "=" * (-len(token) % 4)
    try:
        raw = urlsafe_b64decode(token + padding)
        return ContinuationCursor.model_validate_json(raw)
    except (ValueError, ValidationError) as error:
        raise AdminControlError(
            "invalid_cursor", "Invalid pagination cursor.", status=400
        ) from error


def _error_response(error: Exception) -> JSONResponse:
    if isinstance(error, AdminControlError):
        body: dict[str, Any] = {"code": error.code, "message": str(error)}
        limiting = getattr(error, "limiting_resources", ())
        if limiting:
            body["limitingResources"] = list(limiting)
        return JSONResponse(body, status_code=error.status)
    if isinstance(error, SemanticConflict):
        return JSONResponse({"code": error.code, "message": str(error)}, status_code=409)
    if isinstance(error, ValidationError):
        return JSONResponse(
            {"code": "invalid_request", "message": "Request validation failed."},
            status_code=400,
        )
    raise error


def _bootstrap_payload(control: AdminControlService) -> dict[str, Any]:
    with control.engine.connect() as connection:
        meta = (
            connection.execute(
                text(
                    "SELECT deployment_id, public_base_domain, login_origin, registry_generation "
                    "FROM main.control_meta WHERE id = 1"
                )
            )
            .mappings()
            .one_or_none()
        )
        if meta is None:
            raise AdminControlError(
                "deployment_unbound", "Deployment metadata is unavailable.", status=503
            )
        policy = (
            connection.execute(
                text(
                    "SELECT policy_id, plan_code, policy_version, max_units, storage_mode, "
                    "usable_bytes, backup_interval_seconds, retained_nightly_points, "
                    "keep_warm, is_test_only "
                    "FROM main.workspace_policies "
                    "WHERE plan_code = :plan AND policy_version = :ver AND is_test_only = 0"
                ),
                {"plan": PILOT_V1_PLAN_CODE, "ver": PILOT_V1_POLICY_VERSION},
            )
            .mappings()
            .one_or_none()
        )
        releases = (
            connection.execute(
                text(
                    "SELECT release_id, artifact_ref, artifact_digest, qualified_at "
                    "FROM main.qualified_releases "
                    "WHERE component = 'operator' AND state = 'qualified' "
                    "ORDER BY qualified_at DESC, release_id ASC"
                )
            )
            .mappings()
            .all()
        )
        capacity_state = load_capacity_state(connection)
        qualified = bool(
            control.qualification
            and control.qualification.available(control.provisioning, control.clock(), connection)
        )
        provisioning = prerequisites(
            connection,
            control.provisioning
            or Deployment(profile=Profile.HOSTED, deployment_id=meta["deployment_id"]),
            meta=meta,
            defaults=SetupChecks(
                installed=policy is not None
                and policy["usable_bytes"] == PILOT_V1_USABLE_BYTES
                and bool(releases),
                qualified=qualified,
                qualification=control.qualification,
            ),
            capacity=capacity_status(capacity_state, control.clock()),
        )

    if qualified:
        qualification_summary(control, provisioning, releases, capacity_state)
    commitment_payload = None
    capacity_summary: dict[str, Any] = {"available": False}
    if capacity_state is not None:
        commitment_payload = free_commitment(capacity_state.free_budget).model_dump(mode="json")
        capacity_summary = {
            "available": capacity_state.snapshot.complete,
            "profileRef": capacity_state.profile.reference,
            "profileRevision": capacity_state.profile.revision,
            "snapshotRevision": capacity_state.snapshot.revision,
            "observedAt": capacity_state.snapshot.observed_at,
            "ageSeconds": max(0, control.clock() - capacity_state.snapshot.observed_at) // 1000,
            "commitmentCount": len(capacity_state.snapshot.commitments),
        }

    return {
        "deploymentId": meta["deployment_id"],
        "publicBaseDomain": meta["public_base_domain"],
        "loginOrigin": meta["login_origin"],
        "registryGeneration": meta["registry_generation"],
        "freePolicy": dict(policy) if policy is not None else None,
        "qualifiedOperatorReleases": [dict(row) for row in releases],
        "admissionCommitment": commitment_payload,
        "capacity": capacity_summary,
        "provisioning": provisioning,
    }


def _workspace_context(control: AdminControlService, operator_id: str) -> tuple[str, str, int, int]:
    with control.engine.connect() as connection:
        row = (
            connection.execute(
                text(
                    "SELECT o.workspace_id, o.revision, o.access_epoch, "
                    "cd.component_deployment_id "
                    "FROM main.operators o "
                    "JOIN main.component_deployments cd "
                    "  ON cd.operator_id = o.operator_id AND cd.component = 'operator' "
                    "WHERE o.operator_id = :id"
                ),
                {"id": operator_id},
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise AdminControlError("operator_not_found", "Operator was not found.", status=404)
    return (
        row["workspace_id"],
        row["component_deployment_id"],
        row["revision"],
        row["access_epoch"],
    )


class _AdminLiteHandlers:
    def __init__(
        self,
        control: AdminControlService,
        sessions: AdminSessions,
        *,
        read_cookie: CookieReader,
        read_body: BodyReader,
        storage_budget_badge_path: Path = DEFAULT_STORAGE_BUDGET_BADGE_PATH,
    ) -> None:
        self.control = control
        self.break_glass = AdminBreakGlassService(control)
        self.sessions = sessions
        self.read_cookie = read_cookie
        self.read_body = read_body
        self.storage_budget_badge_path = storage_budget_badge_path
        self.cookies = IdentityCookiePolicy()

    def _authenticate(self, request: Request, *, write: bool, sensitive: bool) -> AdminAuthority:
        admin_cookie = self.read_cookie(request, self.cookies.admin)
        session = self.sessions.authenticate(admin_cookie, sensitive=sensitive)
        if write:
            csrf_header = request.headers.get("x-csrf-token")
            if not csrf_header or not compare_digest(
                csrf_header, self.sessions.csrf_token(admin_cookie)
            ):
                raise ProviderDenied()
        with self.control.engine.connect() as connection:
            deployment_id = connection.execute(
                text("SELECT deployment_id FROM main.control_meta WHERE id = 1")
            ).scalar_one_or_none()
        if deployment_id is None:
            raise AdminControlError(
                "deployment_unbound", "Deployment metadata is unavailable.", status=503
            )
        return AdminAuthority(
            deployment_id=deployment_id,
            principal_id=session.principal_id,
            identity_proof_ref=f"admin-session:{session.managed_session_id}",
            mfa_verified_at=session.mfa_verified_at,
        )

    def bootstrap(self, request: Request) -> JSONResponse:
        try:
            actor = self._authenticate(request, write=False, sensitive=False)
            return JSONResponse(
                _bootstrap_payload(self.control) | {"principalId": actor.principal_id}
            )
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    def list_operators(self, request: Request) -> JSONResponse:
        try:
            actor = self._authenticate(request, write=False, sensitive=False)
            raw_limit = request.query_params.get("limit")
            if raw_limit is None:
                limit = DEFAULT_PAGE_LIMIT
            elif (
                raw_limit.isascii()
                and raw_limit.isdigit()
                and 1 <= int(raw_limit) <= MAX_PAGE_LIMIT
            ):
                limit = int(raw_limit)
            else:
                raise AdminControlError("invalid_limit", "Limit must be 1..50.", status=400)
            raw_cursor = request.query_params.get("cursor")
            cursor = _decode_cursor(raw_cursor) if raw_cursor else None
            filters = AdminFilters(
                search=request.query_params.get("search", ""),
                setup_state=request.query_params.get("setup_state", "all"),
                access_state=request.query_params.get("access_state", "all"),
            )
            query = ObservationQuery(
                deployment_id=actor.deployment_id,
                scope=DeploymentScope(),
                limit=limit,
                cursor=cursor,
            )
            result = self.control.list_operators(actor, query, filters)
            payload = result.model_dump(mode="json")
            page = result.directory.data
            payload["nextCursor"] = (
                _encode_cursor(page.continuation)
                if page is not None and page.continuation is not None
                else None
            )
            return JSONResponse(payload)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def _review(self, request, action, operation_id=None):
        try:
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            if operation_id is not None and data.get("operationId") != operation_id:
                raise AdminControlError(
                    "invalid_attempt", "Check the original submission.", status=422
                )
            admission = Admission(self.control, actor)
            method = {
                "preview": admission.preview,
                "resolve": admission.resolve,
                "refresh": admission.refresh,
            }[action]
            result = await run_in_threadpool(method, data)
            return JSONResponse(result, status_code=202 if action == "refresh" else 200)
        except ValidationError:
            return JSONResponse(
                {"code": "invalid_draft", "message": "Check the required fields."}, status_code=422
            )
        except AdminControlError as error:
            return _error_response(error)

    async def preview(self, request: Request):
        return await self._review(request, "preview")

    async def resolve(self, operation_id: str, request: Request):
        return await self._review(request, "resolve", operation_id)

    async def refresh_capacity(self, request: Request):
        return await self._review(request, "refresh")

    async def create_operator(self, request: Request) -> JSONResponse:
        try:
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            if "reviewRef" in data or "automaticInvite" in data:
                try:
                    result = await run_in_threadpool(Admission(self.control, actor).create, data)
                except ValidationError:
                    return JSONResponse(
                        {
                            "code": "invalid_request",
                            "message": "Review and authorize the invitation.",
                        },
                        status_code=422,
                    )
                return JSONResponse(
                    result, status_code=201, headers={"Location": result["statusLocation"]}
                )
            if set(data).intersection({"environment", "profile", "automationMode", "deploymentId"}):
                raise AdminControlError(
                    "invalid_request", "Provisioning settings are server-managed.", status=422
                )
            idempotency_key = data.get("idempotencyKey")
            expected_revision = data.get("expectedRevision")
            if not isinstance(idempotency_key, str) or type(expected_revision) is not int:
                raise AdminControlError(
                    "invalid_request",
                    "idempotencyKey and expectedRevision are required.",
                    status=400,
                )
            operator_id = data.get("operatorId") or str(
                uuid5(ADMIN_HTTP_NAMESPACE, f"{actor.deployment_id}:{idempotency_key}:operator")
            )
            workspace_id = data.get("workspaceId") or str(
                uuid5(ADMIN_HTTP_NAMESPACE, f"{actor.deployment_id}:{idempotency_key}:workspace")
            )
            payload = CreateAssignment(
                operator_id=operator_id,
                workspace_id=workspace_id,
                display_name=data.get("displayName", ""),
                email=data.get("email", ""),
                slug=data.get("slug", ""),
                support_contact=data.get("supportContact", ""),
                release_id=data.get("releaseId", ""),
                policy_id=data.get("policyId", ""),
                admission_commitment=AdmissionCommitment.model_validate(
                    data.get("admissionCommitment")
                ),
                initial_data=data.get("initialData", "empty"),
                seed_bundle=data.get("seedBundle"),
            )
            intent = CommandIntent[CreateAssignment](
                deployment_id=actor.deployment_id,
                scope=DeploymentScope(),
                kind="create_assignment",
                expected_revision=expected_revision,
                access_epoch=1,
                payload=payload,
            )
            command = AdminCommand(
                operation_id=data.get("operationId") or str(uuid4()),
                idempotency_key=idempotency_key,
                intent=intent,
                request_hash=semantic_hash(intent),
            )
            outcome = await run_in_threadpool(self.control.execute, actor, command)
            return JSONResponse(outcome.model_dump(mode="json"), status_code=201)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    def detail_operator(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = self._authenticate(request, write=False, sensitive=False)
            detail, operator_revision = self.control.detail_operator_with_revision(
                actor, canonical_id
            )
            payload = detail.model_dump(mode="json")
            payload["operatorRevision"] = operator_revision
            return JSONResponse(payload)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def issue_invitation(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            if "action" in data:
                _check_delivery_action(data, self.control)
            if data.get("action") == "reissue":
                from app.modules.hosted_admin.infrastructure.invitation_delivery import reissue

                await run_in_threadpool(reissue, self.control, actor, canonical_id, data)
                return JSONResponse({"queued": True}, status_code=202)
            if data.get("action") == "open" and self.control.inbox:
                result = await run_in_threadpool(
                    self.control.inbox, self.control, actor, canonical_id, data
                )
                return JSONResponse(result, headers={"Cache-Control": "no-store"})
            idempotency_key = data.get("idempotencyKey")
            expected_revision = data.get("expectedRevision")
            if not isinstance(idempotency_key, str) or type(expected_revision) is not int:
                raise AdminControlError(
                    "invalid_request",
                    "idempotencyKey and expectedRevision are required.",
                    status=400,
                )
            workspace_id, assignment_id, _, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            intent = CommandIntent[ReissueInvitation](
                deployment_id=actor.deployment_id,
                scope=WorkspaceScope(operator_id=canonical_id, workspace_id=workspace_id),
                kind="reissue_invitation",
                expected_revision=expected_revision,
                access_epoch=data.get("accessEpoch", access_epoch),
                payload=ReissueInvitation(
                    assignment_id=data.get("assignmentId", assignment_id),
                    verified_identity_ref=actor.identity_proof_ref,
                ),
            )
            command = AdminCommand(
                operation_id=data.get("operationId") or str(uuid4()),
                idempotency_key=idempotency_key,
                intent=intent,
                request_hash=semantic_hash(intent),
            )
            issued = await run_in_threadpool(
                self.control.issue_invitation_with_token, actor, command
            )
            response_body: dict[str, Any] = {
                "outcome": issued.outcome.model_dump(mode="json"),
                "invitationId": issued.invitation_id,
                "token": issued.token.get_secret_value() if issued.token is not None else None,
                "expiresAt": issued.expires_at,
            }
            return JSONResponse(response_body, status_code=201 if issued.token is not None else 200)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def mark_invitation_delivered(
        self, operator_id: str, invitation_id: str, request: Request
    ) -> JSONResponse:
        try:
            canonical_op = _canonical_uuid(operator_id)
            canonical_inv = _canonical_uuid(invitation_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            expected_revision = data.get("expectedRevision")
            if type(expected_revision) is not int:
                raise AdminControlError(
                    "invalid_request", "expectedRevision is required.", status=400
                )
            next_revision = await run_in_threadpool(
                self.control.mark_invitation_sent,
                actor,
                operator_id=canonical_op,
                invitation_id=canonical_inv,
                expected_revision=expected_revision,
            )
            return JSONResponse(
                {"invitationId": canonical_inv, "revision": next_revision, "state": "sent"}
            )
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def refresh_operator_source(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(
                self._authenticate, request, write=True, sensitive=False
            )
            data = await self.read_body(request)
            idempotency_key = data.get("idempotencyKey")
            expected_revision = data.get("expectedRevision")
            if not isinstance(idempotency_key, str) or type(expected_revision) is not int:
                raise AdminControlError(
                    "invalid_request",
                    "idempotencyKey and expectedRevision are required.",
                    status=400,
                )
            workspace_id, assignment_id, _, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            intent = CommandIntent[RefreshSource](
                deployment_id=actor.deployment_id,
                scope=WorkspaceScope(operator_id=canonical_id, workspace_id=workspace_id),
                kind="refresh_source",
                expected_revision=expected_revision,
                access_epoch=data.get("accessEpoch", access_epoch),
                payload=RefreshSource(assignment_id=data.get("assignmentId", assignment_id)),
            )
            command = AdminCommand(
                operation_id=data.get("operationId") or str(uuid4()),
                idempotency_key=idempotency_key,
                intent=intent,
                request_hash=semantic_hash(intent),
            )
            outcome = await run_in_threadpool(self.control.execute, actor, command)
            return JSONResponse(outcome.model_dump(mode="json"))
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def repair_operator_runtime(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            idempotency_key = data.get("idempotencyKey")
            expected_revision = data.get("expectedRevision")
            binding_id = data.get("bindingId")
            release_id = data.get("releaseId")
            expected_gen = data.get("expectedResourceGeneration")
            if (
                not isinstance(idempotency_key, str)
                or type(expected_revision) is not int
                or not isinstance(binding_id, str)
                or not isinstance(release_id, str)
                or type(expected_gen) is not int
            ):
                raise AdminControlError(
                    "invalid_request",
                    "idempotencyKey, expectedRevision, bindingId, releaseId, and "
                    "expectedResourceGeneration are required.",
                    status=400,
                )
            with self.control.engine.connect() as conn:
                op_row = (
                    conn.execute(
                        text(
                            "SELECT workspace_id, access_epoch FROM main.operators "
                            "WHERE operator_id = :op_id"
                        ),
                        {"op_id": canonical_id},
                    )
                    .mappings()
                    .one_or_none()
                )
            if op_row is None:
                raise AdminControlError(
                    "operator_not_found", "Operator assignment not found.", status=404
                )
            workspace_id = op_row["workspace_id"]
            access_epoch = int(op_row["access_epoch"])
            intent = CommandIntent[RepairRuntime](
                deployment_id=actor.deployment_id,
                scope=WorkspaceScope(operator_id=canonical_id, workspace_id=workspace_id),
                kind="repair_runtime",
                expected_revision=expected_revision,
                access_epoch=data.get("accessEpoch", access_epoch),
                payload=RepairRuntime(
                    binding_id=_canonical_uuid(binding_id),
                    release_id=_canonical_uuid(release_id),
                    expected_resource_generation=expected_gen,
                ),
            )
            command = AdminCommand(
                operation_id=data.get("operationId") or str(uuid4()),
                idempotency_key=idempotency_key,
                intent=intent,
                request_hash=semantic_hash(intent),
            )
            outcome = await run_in_threadpool(self.control.execute, actor, command)
            return JSONResponse(outcome.model_dump(mode="json"), status_code=202)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def request_step(self, operation_id: str, request: Request):
        try:
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            await run_in_threadpool(
                enqueue,
                self.control,
                actor,
                _canonical_uuid(operation_id),
                request.url.path.rsplit("/", 1)[-1],
                await self.read_body(request),
            )
            return JSONResponse({"queued": True}, status_code=202)
        except ValidationError:
            return JSONResponse(
                {"code": "invalid_action", "message": "Check the reason and refresh progress."},
                status_code=422,
            )
        except AdminControlError as error:
            return _error_response(error)

    async def get_operation(self, operation_id: str, request: Request) -> JSONResponse:
        try:
            canonical_op = _canonical_uuid(operation_id)
            actor = await run_in_threadpool(
                self._authenticate, request, write=False, sensitive=False
            )
            reviewed = await run_in_threadpool(reviewed_result, self.control, actor, canonical_op)
            if reviewed is not None:
                return JSONResponse(reviewed)
            outcome = await run_in_threadpool(
                self.control.get_operation_outcome, actor, canonical_op
            )
            if outcome is None:
                return JSONResponse(
                    {"code": "operation_not_found", "message": "Operation not found."},
                    status_code=404,
                )
            return JSONResponse(outcome.model_dump(mode="json"))
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def _call_integrity_read(
        self,
        relay_fn,
        canonical_id: str,
        workspace_id: str,
        access_epoch: int,
        *,
        action_label: str,
    ):
        try:
            reading = await run_in_threadpool(relay_fn, canonical_id, workspace_id, access_epoch)
        except ProviderUnavailable:
            return None, JSONResponse(
                {
                    "code": "integrity_relay_unavailable",
                    "message": "Operator integrity inspection relay is temporarily unavailable.",
                },
                status_code=503,
            )
        except ProviderDenied:
            return None, JSONResponse(
                {
                    "code": "integrity_relay_denied",
                    "message": f"Operator access binding rejected the {action_label}.",
                },
                status_code=409,
            )
        return reading, None

    async def inspect_operator_integrity(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            await run_in_threadpool(self._authenticate, request, write=False, sensitive=False)
            relay = getattr(self.control, "integrity_relay", None)
            if relay is None:
                return JSONResponse(
                    {
                        "code": "integrity_relay_unavailable",
                        "message": "Operator integrity inspection relay is not configured.",
                    },
                    status_code=503,
                )
            workspace_id, _comp_id, _rev, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            reading, error_resp = await self._call_integrity_read(
                relay.inspect_integrity,
                canonical_id,
                workspace_id,
                access_epoch,
                action_label="integrity inspection",
            )
            if error_resp is not None:
                return error_resp
            await run_in_threadpool(
                self.control.record_integrity_observation,
                operator_id=canonical_id,
                workspace_id=workspace_id,
                access_epoch=access_epoch,
                degraded_modules=[
                    str(m.get("module"))
                    for m in reading.degraded_modules
                    if isinstance(m, dict) and m.get("module")
                ],
            )
            return JSONResponse(reading.model_dump(mode="json"))
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def recheck_operator_integrity(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(
                self._authenticate, request, write=True, sensitive=False
            )
            relay = getattr(self.control, "integrity_relay", None)
            if relay is None:
                return JSONResponse(
                    {
                        "code": "integrity_relay_unavailable",
                        "message": "Operator integrity inspection relay is not configured.",
                    },
                    status_code=503,
                )
            workspace_id, _comp_id, _rev, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            reading, error_resp = await self._call_integrity_read(
                relay.recheck_integrity,
                canonical_id,
                workspace_id,
                access_epoch,
                action_label="integrity re-check",
            )
            if error_resp is not None:
                return error_resp
            degraded_names = [
                str(m.get("module"))
                for m in reading.degraded_modules
                if isinstance(m, dict) and m.get("module")
            ]
            await run_in_threadpool(
                self.control.record_integrity_observation,
                operator_id=canonical_id,
                workspace_id=workspace_id,
                access_epoch=access_epoch,
                degraded_modules=degraded_names,
            )
            await run_in_threadpool(
                self.control.record_integrity_audit,
                actor,
                action="integrity_recheck",
                operator_id=canonical_id,
                safe_facts={
                    "status": reading.status,
                    "degradedModules": degraded_names,
                    "backupReady": reading.backup_ready,
                },
            )
            return JSONResponse(reading.model_dump(mode="json"))
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def _finish_remediation_relay_error(
        self,
        actor: AdminAuthority,
        completion: IntegrityRemediationCompletion,
        *,
        body: dict[str, object],
        status_code: int,
    ) -> JSONResponse:
        await run_in_threadpool(self.control.complete_integrity_remediation, actor, completion)
        return JSONResponse(body, status_code=status_code)

    async def remediate_operator_integrity(
        self, operator_id: str, request: Request
    ) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            relay = getattr(self.control, "integrity_relay", None)
            if relay is None:
                return JSONResponse(
                    {
                        "code": "integrity_relay_unavailable",
                        "message": "Operator integrity remediation relay is not configured.",
                    },
                    status_code=503,
                )
            action_id = data.get("actionId")
            target_id = data.get("targetId")
            expected_rev = data.get("expectedTargetRevision")
            finding_digest = data.get("expectedFindingDigest")
            approval_reason = data.get("approvalReason")
            consent_ref = data.get("consentReference")
            idempotency_key = data.get("idempotencyKey")
            if (
                not isinstance(action_id, str)
                or not action_id.strip()
                or not isinstance(target_id, str)
                or type(expected_rev) is not int
                or expected_rev < 0
                or not isinstance(finding_digest, str)
                or len(finding_digest) != 64
                or not isinstance(approval_reason, str)
                or not approval_reason.strip()
                or not isinstance(consent_ref, str)
                or not consent_ref.strip()
                or not isinstance(idempotency_key, str)
            ):
                raise AdminControlError(
                    "invalid_request",
                    "actionId, targetId, expectedTargetRevision, expectedFindingDigest, "
                    "approvalReason, consentReference, and idempotencyKey are required.",
                    status=400,
                )
            canonical_target = _canonical_uuid(target_id)
            canonical_idem = _canonical_uuid(idempotency_key)
            workspace_id, _comp_id, _rev, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            request_payload: dict[str, object] = {
                "actionId": action_id.strip(),
                "targetId": canonical_target,
                "expectedTargetRevision": expected_rev,
                "expectedFindingDigest": finding_digest,
                "approvalReason": approval_reason.strip(),
                "consentReference": consent_ref.strip(),
            }
            admin_op_id, op_rev, op_state, cached_reply = await run_in_threadpool(
                self.control.begin_integrity_remediation,
                actor,
                IntegrityRemediationIntent(
                    operator_id=canonical_id,
                    workspace_id=workspace_id,
                    access_epoch=access_epoch,
                    idempotency_key=canonical_idem,
                    request_payload=request_payload,
                ),
            )
            if op_state in {"succeeded", "failed"}:
                status_code = 200 if op_state == "succeeded" else 409
                base = (
                    cached_reply
                    if isinstance(cached_reply, dict)
                    else {"state": op_state, "code": "remediation_replayed"}
                )
                return JSONResponse(
                    {**base, "replayed": True, "adminOperationId": admin_op_id},
                    status_code=status_code,
                )
            try:
                reply = await run_in_threadpool(
                    relay.execute_integrity_remediation,
                    canonical_id,
                    workspace_id,
                    access_epoch,
                    action_id=action_id.strip(),
                    target_id=canonical_target,
                    expected_target_revision=expected_rev,
                    expected_finding_digest=finding_digest,
                    approval_reason=approval_reason.strip(),
                    consent_reference=consent_ref.strip(),
                    principal_id=actor.principal_id,
                    admin_operation_id=admin_op_id,
                    idempotency_key=canonical_idem,
                )
            except ProviderDenied:
                denied_reply: dict[str, object] = {
                    "code": "integrity_relay_denied",
                    "message": "Operator access binding or epoch rejected the remediation request.",
                    "state": "failed",
                }
                return await self._finish_remediation_relay_error(
                    actor,
                    IntegrityRemediationCompletion(
                        operation_id=admin_op_id,
                        expected_revision=op_rev,
                        operator_id=canonical_id,
                        workspace_id=workspace_id,
                        access_epoch=access_epoch,
                        outcome_state="failed",
                        reply_dict=denied_reply,
                        error_code="integrity_relay_denied",
                        consent_reference=consent_ref.strip(),
                    ),
                    body={**denied_reply, "adminOperationId": admin_op_id},
                    status_code=409,
                )
            except AdminControlError, ProviderUnavailable, TimeoutError, OSError:
                return await self._finish_remediation_relay_error(
                    actor,
                    IntegrityRemediationCompletion(
                        operation_id=admin_op_id,
                        expected_revision=op_rev,
                        operator_id=canonical_id,
                        workspace_id=workspace_id,
                        access_epoch=access_epoch,
                        outcome_state="unknown",
                        error_code="integrity_relay_unknown",
                        consent_reference=consent_ref.strip(),
                    ),
                    body={
                        "code": "integrity_remediation_outcome_unknown",
                        "message": (
                            "Remediation dispatch did not return a definitive reply. "
                            "Retry with the same idempotencyKey to reconcile."
                        ),
                        "adminOperationId": admin_op_id,
                        "state": "unknown",
                    },
                    status_code=503,
                )
            reply_dict = reply.model_dump(mode="json")
            await run_in_threadpool(
                self.control.complete_integrity_remediation,
                actor,
                IntegrityRemediationCompletion(
                    operation_id=admin_op_id,
                    expected_revision=op_rev,
                    operator_id=canonical_id,
                    workspace_id=workspace_id,
                    access_epoch=access_epoch,
                    outcome_state="succeeded" if reply.applied else "failed",
                    reply_dict=reply_dict,
                    error_code=None if reply.applied else (reply.code or "remediation_rejected"),
                    consent_reference=consent_ref.strip(),
                ),
            )
            status_code = 200 if reply.applied else 409
            return JSONResponse(
                {**reply_dict, "adminOperationId": admin_op_id}, status_code=status_code
            )
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def storage_budget(self, request: Request) -> JSONResponse:
        try:
            self._authenticate(request, write=False, sensitive=False)
            badge = await run_in_threadpool(
                load_storage_budget_badge, self.storage_budget_badge_path
            )
            if badge is None:
                return JSONResponse({"available": False, "badge": None, "activeAlerts": []})
            return JSONResponse({"available": True, **badge})
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def inspect_operator_exports(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            await run_in_threadpool(self._authenticate, request, write=False, sensitive=False)
            relay = getattr(self.control, "integrity_relay", None)
            if relay is None:
                return JSONResponse(
                    {
                        "code": "exports_relay_unavailable",
                        "message": "Operator CSV export incident relay is not configured.",
                    },
                    status_code=503,
                )
            support_ref = request.query_params.get("support_reference")
            if support_ref is not None:
                support_ref = support_ref.strip() or None
                if support_ref is not None and not _EXPORT_SUPPORT_REF_RE.match(support_ref):
                    raise AdminControlError(
                        "invalid_support_reference",
                        "support_reference must contain only hexadecimal characters and hyphens (1-36 chars).",
                        status=400,
                    )
            workspace_id, _comp_id, _rev, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            reading, error_resp = await self._call_exports_relay(
                relay.inspect_exports,
                canonical_id,
                workspace_id,
                access_epoch,
                support_reference=support_ref,
            )
            if error_resp is not None:
                return error_resp
            return JSONResponse(reading.status | {"observedAt": reading.observed_at})
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def execute_operator_export_action(
        self, operator_id: str, request: Request
    ) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            action, reason_code, operation_id = _parse_export_incident_action(data)
            relay = getattr(self.control, "integrity_relay", None)
            if relay is None:
                return JSONResponse(
                    {
                        "code": "exports_relay_unavailable",
                        "message": "Operator CSV export incident relay is not configured.",
                    },
                    status_code=503,
                )
            workspace_id, _comp_id, _rev, access_epoch = await run_in_threadpool(
                _workspace_context, self.control, canonical_id
            )
            reply, error_resp = await self._call_exports_relay(
                relay.execute_exports_incident_action,
                canonical_id,
                workspace_id,
                access_epoch,
                action=action,
                actor_id=f"admin:{actor.principal_id}",
                reason_code=reason_code,
                operation_id=operation_id,
            )
            if error_resp is not None:
                return error_resp
            result = dict(reply.result)
            applied = bool(result.get("applied", False))
            await run_in_threadpool(
                self.control.record_integrity_audit,
                actor,
                action=f"csv_export_{action}",
                operator_id=canonical_id,
                safe_facts={
                    "action": action,
                    "reasonCode": reason_code,
                    "applied": applied,
                    "exportOperationId": operation_id,
                    "errorCode": result.get("errorCode"),
                },
            )
            return JSONResponse(
                result | {"observedAt": reply.observed_at},
                status_code=200
                if applied
                else _export_action_error_status(result.get("errorCode")),
            )
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def _call_exports_relay(self, fn, operator_id, workspace_id, access_epoch, **kwargs):
        try:
            reply = await run_in_threadpool(fn, operator_id, workspace_id, access_epoch, **kwargs)
            return reply, None
        except ProviderDenied:
            return None, JSONResponse(
                {
                    "code": "exports_relay_denied",
                    "message": "Operator access binding rejected the export incident request.",
                },
                status_code=409,
            )
        except ProviderUnavailable, TimeoutError, OSError:
            return None, JSONResponse(
                {
                    "code": "exports_relay_unavailable",
                    "message": "Operator CSV export incident relay is unavailable.",
                },
                status_code=503,
            )

    async def read_operator_team(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(
                self._authenticate, request, write=False, sensitive=False
            )
            payload = await run_in_threadpool(
                self.break_glass.read_operator_team, actor, canonical_id
            )
            return JSONResponse(payload)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def stage_break_glass(self, operator_id: str, request: Request) -> JSONResponse:
        try:
            canonical_id = _canonical_uuid(operator_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            req = _parse_stage_break_glass_body(data)
            payload = await run_in_threadpool(
                self.break_glass.stage_break_glass, actor, canonical_id, req
            )
            return JSONResponse(payload, status_code=200 if payload.get("replayed") else 201)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def execute_break_glass(
        self, operator_id: str, break_glass_id: str, request: Request
    ) -> JSONResponse:
        try:
            canonical_op = _canonical_uuid(operator_id)
            canonical_bg = _canonical_uuid(break_glass_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            idem = data.get("idempotencyKey")
            if not isinstance(idem, str):
                raise AdminControlError(
                    "invalid_request", "idempotencyKey is required.", status=400
                )
            payload = await run_in_threadpool(
                self.break_glass.execute_break_glass,
                actor,
                canonical_op,
                canonical_bg,
                ExecuteBreakGlassInput(idempotency_key=idem),
            )
            return JSONResponse(payload)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)

    async def cancel_break_glass(
        self, operator_id: str, break_glass_id: str, request: Request
    ) -> JSONResponse:
        try:
            canonical_op = _canonical_uuid(operator_id)
            canonical_bg = _canonical_uuid(break_glass_id)
            actor = await run_in_threadpool(self._authenticate, request, write=True, sensitive=True)
            data = await self.read_body(request)
            idem = data.get("idempotencyKey")
            reason_ref = data.get("reasonRef")
            if not isinstance(idem, str) or (
                reason_ref is not None and not isinstance(reason_ref, str)
            ):
                raise AdminControlError(
                    "invalid_request", "idempotencyKey is required.", status=400
                )
            payload = await run_in_threadpool(
                self.break_glass.cancel_break_glass,
                actor,
                canonical_op,
                canonical_bg,
                CancelBreakGlassInput(idempotency_key=idem, reason_ref=reason_ref),
            )
            return JSONResponse(payload)
        except (AdminControlError, SemanticConflict, ValidationError) as error:
            return _error_response(error)


def build_admin_lite_router(
    control: AdminControlService,
    sessions: AdminSessions,
    *,
    read_cookie: CookieReader,
    read_body: BodyReader,
    storage_budget_badge_path: Path = DEFAULT_STORAGE_BUDGET_BADGE_PATH,
) -> APIRouter:
    """Create the authenticated Admin-lite API router."""
    handlers = _AdminLiteHandlers(
        control,
        sessions,
        read_cookie=read_cookie,
        read_body=read_body,
        storage_budget_badge_path=storage_budget_badge_path,
    )
    router = APIRouter()
    router.add_api_route("/api/admin/bootstrap", handlers.bootstrap, methods=["GET"])
    router.add_api_route("/api/admin/storage-budget", handlers.storage_budget, methods=["GET"])
    router.add_api_route("/api/admin/operators", handlers.list_operators, methods=["GET"])
    router.add_api_route("/api/admin/operators/preview", handlers.preview, methods=["POST"])
    router.add_api_route(
        "/api/admin/operators/attempts/{operation_id}/resolve-or-close",
        handlers.resolve,
        methods=["POST"],
    )
    router.add_api_route("/api/admin/capacity/refresh", handlers.refresh_capacity, methods=["POST"])
    router.add_api_route("/api/admin/operators", handlers.create_operator, methods=["POST"])
    router.add_api_route(
        "/api/admin/operators/{operator_id}", handlers.detail_operator, methods=["GET"]
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/invitations",
        handlers.issue_invitation,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/invitations/{invitation_id}/delivered",
        handlers.mark_invitation_delivered,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/refresh",
        handlers.refresh_operator_source,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/repair-runtime",
        handlers.repair_operator_runtime,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/integrity",
        handlers.inspect_operator_integrity,
        methods=["GET"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/integrity/check",
        handlers.recheck_operator_integrity,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/integrity/remediate",
        handlers.remediate_operator_integrity,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/exports",
        handlers.inspect_operator_exports,
        methods=["GET"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/exports/actions",
        handlers.execute_operator_export_action,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/team",
        handlers.read_operator_team,
        methods=["GET"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/break-glass/stage",
        handlers.stage_break_glass,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/break-glass/{break_glass_id}/execute",
        handlers.execute_break_glass,
        methods=["POST"],
    )
    router.add_api_route(
        "/api/admin/operators/{operator_id}/break-glass/{break_glass_id}/cancel",
        handlers.cancel_break_glass,
        methods=["POST"],
    )
    for action in ("retry", "reconcile"):
        router.add_api_route(
            "/api/admin/operations/{operation_id}/" + action,
            handlers.request_step,
            methods=["POST"],
        )
    router.add_api_route(
        "/api/admin/operations/{operation_id}",
        handlers.get_operation,
        methods=["GET"],
    )
    return router


_EXPORT_INCIDENT_ACTIONS = frozenset({"cancel", "invalidate", "retry_cleanup", "suspend", "resume"})
_EXPORT_REASON_CODE_RE = re.compile(r"^[a-z][a-z0-9_]{2,63}$")
_EXPORT_SUPPORT_REF_RE = re.compile(r"^[0-9a-fA-F-]{1,36}$")


def _parse_export_incident_action(data: dict[str, Any]) -> tuple[str, str, str | None]:
    action = data.get("action")
    reason_code = data.get("reasonCode")
    operation_id = data.get("operationId")
    if action not in _EXPORT_INCIDENT_ACTIONS or not isinstance(reason_code, str):
        raise AdminControlError(
            "invalid_request",
            "action and reasonCode are required for export incident controls.",
            status=400,
        )
    reason = reason_code.strip()
    if not _EXPORT_REASON_CODE_RE.match(reason):
        raise AdminControlError(
            "reason_required",
            "reasonCode must match ^[a-z][a-z0-9_]{2,63}$.",
            status=400,
        )
    canonical_op = _canonical_uuid(operation_id) if operation_id is not None else None
    if action in {"cancel", "invalidate"} and canonical_op is None:
        raise AdminControlError(
            "operation_id_required",
            "operationId is required for cancel and invalidate actions.",
            status=400,
        )
    return action, reason, canonical_op


def _export_action_error_status(error_code: object) -> int:
    if error_code == "operation_not_found":
        return 404
    if error_code in {"reason_required", "operation_id_required"}:
        return 400
    return 409


def _parse_stage_break_glass_body(data: dict[str, Any]) -> StageBreakGlassInput:
    target_kind = data.get("targetKind")
    reason_ref = data.get("reasonRef")
    idem = data.get("idempotencyKey")
    target_member_id = data.get("targetMemberId")
    target_email = data.get("targetEmail")
    emergency_override = data.get("emergencyOverride", False)
    if (
        target_kind not in {"promote_admin", "rebind_email"}
        or not isinstance(reason_ref, str)
        or not isinstance(idem, str)
        or not isinstance(emergency_override, bool)
        or (target_member_id is not None and not isinstance(target_member_id, str))
        or (target_email is not None and not isinstance(target_email, str))
    ):
        raise AdminControlError(
            "invalid_request",
            "targetKind, reasonRef, and idempotencyKey are required.",
            status=400,
        )
    return StageBreakGlassInput(
        target_kind=target_kind,
        target_member_id=target_member_id,
        target_email=target_email,
        reason_ref=reason_ref,
        emergency_override=emergency_override,
        idempotency_key=idem,
    )


def _check_delivery_action(data, control):
    if data.get("action") == "reissue":
        if (
            set(data) == {"action", "expectedRevision", "idempotencyKey"}
            and type(data["expectedRevision"]) is int
            and isinstance(data["idempotencyKey"], str)
            and data["idempotencyKey"].strip()
            and len(data["idempotencyKey"]) <= 120
        ):
            return
    elif data.get("action") == "open" and control.inbox:
        if set(data) == {"action", "generation"} and type(data["generation"]) is int:
            return
    raise AdminControlError(
        "invalid_request", "Check the invitation action and refresh.", status=422
    )
