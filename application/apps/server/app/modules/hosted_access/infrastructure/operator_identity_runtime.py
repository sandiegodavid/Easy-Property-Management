"""Protected composition of destination HTTP and private dispatch in the Operator process."""

import asyncio
import logging
import random
import shutil
import socket
import sqlite3
from collections.abc import Callable
from contextlib import asynccontextmanager, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import partial
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import RLock
from time import monotonic
from typing import TypedDict, Unpack

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from fastapi import FastAPI
from pydantic import TypeAdapter
from sqlalchemy import Engine, text
from starlette.responses import JSONResponse

from app.modules.exports.api.router import EXPORTS_ROUTE_PREFIX, build_exports_router
from app.modules.exports.infrastructure.runtime_factory import (
    ExportsRuntimeConfig,
    LazyWorkspaceExportsRuntime,
)
from app.modules.finance.application.late_fee_ports import NightlyAssessmentAttempt
from app.modules.host_agent.infrastructure.identity_relay import SourceIdentityDispatch
from app.modules.hosted_access.api.destination_identity import destination_router
from app.modules.hosted_access.api.draft_leases import build_draft_lease_router
from app.modules.hosted_access.api.managed_business import (
    BusinessAccess,
    ManagedBusiness,
    ManagedBusinessInputs,
    ManagedSessionLost,
    business_error,
)
from app.modules.hosted_access.api.operator_recovery import (
    RECOVERY_ROUTE_PREFIX,
    OperatorRecoveryInputs,
    operator_recovery_router,
)
from app.modules.hosted_access.api.operator_security import (
    SECURITY_ROUTES,
    operator_security_router,
)
from app.modules.hosted_access.api.operator_settings import (
    EXPORT_ROUTE,
    SETTINGS_ROUTE,
    VERIFY_EVIDENCE_ROUTE,
    OperatorSettingsInputs,
    operator_settings_router,
)
from app.modules.hosted_access.api.operator_team import (
    TEAM_ROUTE_PREFIX,
    operator_team_router,
)
from app.modules.hosted_access.application.handoff_channel import (
    ExportsIncidentActionReply,
    ExportsIncidentStatus,
    IntegrityInspection,
    IntegrityRemediationReply,
    SourceInspection,
)
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.application.identity_setup import HttpsOrigin
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.domain.capabilities import capability_names_for_role
from app.modules.hosted_access.domain.models import HostedAccessError
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.handoff_channel import (
    CentralHandoffClient,
    DestinationDispatch,
    own_identity_listener,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.managed_draft_leases import ManagedDraftLeases
from app.modules.hosted_access.infrastructure.operator_security import OperatorSecurity
from app.modules.hosted_access.infrastructure.source_lifecycle import SourceLifecycle
from app.modules.hosted_access.infrastructure.source_sessions import (
    InsufficientRoleError,
    SourceSessions,
)
from app.modules.hosted_access.infrastructure.team_service import (
    BusinessBridgeInputs,
    BusinessTeamBridge,
    TeamService,
    TeamServiceInputs,
)
from app.modules.hosted_recovery.infrastructure.scheduler import (
    NightlyAssessmentUnavailable,
    WorkspaceBackupScheduler,
)
from app.platform.actor_context import (
    InsufficientCapabilityError,
    SupportActor,
    current_operator_actor,
)
from app.platform.attempt_fences import PreparedEditRequired
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_security_headers import API_SECURITY_HEADERS
from app.platform.hosted_writer_lock import HostedWriterLock
from app.platform.keyword_inputs import validate_keywords
from app.platform.product_migrations import validate_tiered_schema
from app.platform.remediation_registry import (
    RemediationCommand,
    RemediationError,
    execute_remediation,
    verify_hosted_backup_ready,
)
from app.platform.sqlite_engine import immediate_transaction, workspace_mutation_scope
from app.modules.hosted_access.infrastructure.entitlement_policy import (
    LiveHostedPolicy,
    workspace_policy_guard,
)
from app.modules.hosted_access.infrastructure.schema_validation import read_policy_snapshot
from app.platform.web_delivery import PackagedWebMiddleware, accepts_html, browser_route

AUTH_PATHS = frozenset({"/auth/start", "/auth/complete", "/auth/status", "/auth/invite"})


class AssessmentRuntime(TypedDict):
    database: object
    access_engine: object
    maintenance_active: Callable
    namespaces: object


@dataclass(frozen=True)
class OperatorIdentityInputs:
    engine: Engine
    binding: Callable[[], IdentityBinding]
    signer: IdentitySigner
    central_key: Callable[[IdentityBinding, str, str], Ed25519PublicKey | None]
    central: CentralHandoffClient
    clock: Callable[[], int]
    listener: socket.socket
    relay_uid: int
    source_origin: str
    central_origin: str
    lifecycle_proof_owner: object | None = None
    support_contact: str | None = None
    business: ManagedBusinessInputs | None = None
    writer_lock: HostedWriterLock | None = None
    usage_reader: Callable | None = None
    subscription_reader: Callable | None = None
    r2_evidence_config: object | None = None
    upload_scratch_pool: object | None = None
    protection_reader: Callable | None = None
    maintenance_reader: Callable | None = None
    recovery_service: object | None = None
    recovery_mode: bool = False
    background_scheduler: WorkspaceBackupScheduler | None = None
    nightly_assessment_reader: Callable[[], NightlyAssessmentAttempt | None] | None = None
    evidence_integrity_reader: Callable[[], dict[str, int] | None] | None = None
    evidence_verifier: Callable[[], dict[str, object]] | None = None
    export_runner: Callable[[str, Path], object] | None = None


def build_nightly_late_fee_callback(
    late_fees, runtime, recovery, **options: Unpack[AssessmentRuntime]
):
    """Bind internal Finance work to an owned, fenced workspace runtime."""
    validate_keywords(AssessmentRuntime, options)
    database = options["database"]
    access_engine = options["access_engine"]
    maintenance_active = options["maintenance_active"]
    namespaces = options["namespaces"]
    scope_params = {
        "deployment_id": recovery.deployment_id,
        "operator_id": recovery.operator_id,
        "workspace_id": recovery.workspace_id,
    }

    def assess(cutoff: datetime, deadline: float) -> None:
        check_deadline = _deadline_guard(deadline)

        def validate_runtime():
            check_deadline()
            if (
                not runtime.ready
                or not runtime.can_write
                or runtime.workspace_id != recovery.workspace_id
                or runtime.is_module_blocked("finance", write=True)
            ):
                raise NightlyAssessmentUnavailable()

        def validate_write():
            validate_runtime()
            if maintenance_active is not None and maintenance_active():
                raise NightlyAssessmentUnavailable()
            check_deadline()

        @contextmanager
        def admit_write():
            # Lifecycle mutations, including restore drain, share this source writer fence.
            with immediate_transaction(access_engine, check_deadline=check_deadline) as access:
                enabled = access.execute(
                    text(
                        "SELECT 1 FROM main.access_meta WHERE id = 1 "
                        "AND deployment_id = :deployment_id AND operator_id = :operator_id "
                        "AND workspace_id = :workspace_id AND effective_access = 'enabled' "
                        "AND maintenance_operation_id IS NULL"
                    ),
                    scope_params,
                ).scalar_one_or_none()
                if enabled is None:
                    raise NightlyAssessmentUnavailable()
                validate_write()
                yield validate_write

        validate_runtime()
        with recovery.nightly_assessment_source(database, check_deadline=check_deadline) as active:
            if not active:
                raise NightlyAssessmentUnavailable()
            # Admit even a no-op pass before Finance reads from the workspace.
            with admit_write():
                pass
            with workspace_mutation_scope(
                database, admit_write, namespaces=namespaces, prepared_form=None
            ):
                late_fees.sync_workspace_auto_assessments(cutoff=cutoff, deadline=deadline)

    return assess


def managed_entry_metadata(inputs):
    if inputs is None:
        return None
    metadata = {"epm-deployment": "hosted_managed"}
    if inputs.support_contact is not None:
        metadata["epm-administrator-contact"] = inputs.support_contact
    return metadata


class DestinationHTTP:
    def __init__(self, app, *, destination, source_origin, business, recovery_mode: bool = False):
        self.app, self.destination = app, destination
        self.business, self.origin = business, source_origin
        self.recovery_mode = recovery_mode
        self.scheme, self.host = source_origin.split("://", 1)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and (
            scope["scheme"] != self.scheme
            or [value for name, value in scope["headers"] if name == b"host"]
            != [self.host.encode("ascii")]
        ):
            await JSONResponse(
                {"state": "rejected"}, status_code=403, headers=API_SECURITY_HEADERS
            )(scope, receive, send)
        elif scope["type"] == "http" and (
            scope["path"]
            in AUTH_PATHS | SECURITY_ROUTES | {SETTINGS_ROUTE, VERIFY_EVIDENCE_ROUTE, EXPORT_ROUTE}
            or scope["path"].startswith(RECOVERY_ROUTE_PREFIX)
            or scope["path"].startswith(TEAM_ROUTE_PREFIX)
            or (
                not self.recovery_mode
                and (
                    scope["path"] == EXPORTS_ROUTE_PREFIX
                    or scope["path"].startswith(f"{EXPORTS_ROUTE_PREFIX}/")
                )
            )
        ):
            await self.destination(scope, receive, send)
        elif self.recovery_mode and scope["type"] == "http" and scope["path"].startswith("/api/"):
            await JSONResponse(
                {"code": "recovery_mode_active", "message": "Workspace is in recovery mode."},
                status_code=503,
                headers=API_SECURITY_HEADERS,
            )(scope, receive, send)
        elif self.business and scope["type"] == "http" and scope["path"].startswith("/api/"):
            await self.business.dispatch(self.app, scope, receive, send, self.origin)
        elif scope["type"] == "http" and not (
            scope["method"] in {"GET", "HEAD"}
            and (
                scope["path"] == "/sign-in"
                or scope["path"].startswith("/assets/")
                or (
                    (self.business or self.recovery_mode)
                    and (
                        browser_route(scope["path"])
                        or (
                            accepts_html(scope["headers"])
                            and not scope["path"].startswith(("/api/", "/auth/", "/__/"))
                            and scope["path"]
                            not in {"/api", "/health", "/openapi.json", "/docs", "/redoc"}
                            and not scope["path"].startswith("/openapi.json/")
                        )
                    )
                )
            )
        ):
            response = JSONResponse(
                {"message": "Workspace access is unavailable."},
                status_code=503,
                headers=API_SECURITY_HEADERS,
            )
            await response(scope, receive, send)
        elif scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
        else:
            await self.app(scope, receive, send)


def _policy_counter(app, runtime):
    def policy_unit_count():
        counter = getattr(app.state, "active_unit_count", None)
        if counter is None or runtime.is_module_degraded("portfolio"):
            raise ProviderUnavailable()
        return counter()

    return policy_unit_count


def _build_member_context_provider(engine: Engine, clock: Callable[[], int]):
    """Read currentMember summary + pending custody notices in bounded indexed queries."""

    def provide() -> dict[str, object] | None:
        actor = current_operator_actor()
        if actor is None or actor.member_id is None or actor.role is None:
            return None
        now = clock()
        pending_transfer = None
        pending_break_glass = None
        with engine.connect() as conn:
            transfer = (
                conn.execute(
                    text(
                        "SELECT t.transfer_id, t.from_member_id, t.to_member_id, t.expires_at, "
                        "f.display_name AS from_name, r.display_name AS to_name "
                        "FROM main.primary_transfer_requests t "
                        "JOIN main.workspace_members f ON f.member_id=t.from_member_id "
                        "JOIN main.workspace_members r ON r.member_id=t.to_member_id "
                        "WHERE t.state='pending' AND t.expires_at>:now "
                        "AND (t.from_member_id=:mid OR t.to_member_id=:mid) LIMIT 1"
                    ),
                    {"now": now, "mid": actor.member_id},
                )
                .mappings()
                .one_or_none()
            )
            if transfer is not None:
                incoming = transfer["to_member_id"] == actor.member_id
                pending_transfer = {
                    "transferId": transfer["transfer_id"],
                    "direction": "incoming" if incoming else "outgoing",
                    "counterpartyName": (
                        transfer["from_name"] if incoming else transfer["to_name"]
                    ),
                    "expiresAt": datetime.fromtimestamp(
                        transfer["expires_at"] / 1000, UTC
                    ).isoformat(),
                }
            if actor.role == "primary":
                bg = (
                    conn.execute(
                        text(
                            "SELECT break_glass_id, target_kind, cooldown_ends_at "
                            "FROM main.access_break_glass_notices "
                            "WHERE state='cooldown_pending' LIMIT 1"
                        )
                    )
                    .mappings()
                    .one_or_none()
                )
                if bg is not None:
                    pending_break_glass = {
                        "breakGlassId": bg["break_glass_id"],
                        "targetKind": bg["target_kind"],
                        "cooldownEndsAt": datetime.fromtimestamp(
                            bg["cooldown_ends_at"] / 1000, UTC
                        ).isoformat(),
                    }
        return {
            "memberId": actor.member_id,
            "displayName": actor.display_name or "Workspace Member",
            "role": actor.role,
            "capabilities": list(capability_names_for_role(actor.role)),
            "pendingPrimaryTransfer": pending_transfer,
            "pendingBreakGlass": pending_break_glass,
        }

    return provide


def _build_removed_member_ids_provider(engine: Engine):
    def provide() -> frozenset[str]:
        with engine.connect() as conn:
            rows = conn.execute(
                text("SELECT member_id FROM main.workspace_members WHERE status='removed'")
            ).scalars()
            return frozenset(rows)

    return provide


def compose_operator_identity(
    app, runtime, inputs: OperatorIdentityInputs, *, database=None, namespaces=None
):
    """Add the auth-only paths and share the already owned runtime for both listeners."""

    origin = TypeAdapter(HttpsOrigin)
    source_origin = origin.validate_python(inputs.source_origin)
    central_origin = origin.validate_python(inputs.central_origin)
    if (
        source_origin == central_origin
        or inputs.listener.family != socket.AF_UNIX
        or not inputs.listener.getsockname()
    ):
        raise ValueError(
            "Managed identity requires distinct origins and a private listening socket."
        )

    inputs.listener.listen(8)

    current_binding, lock, mutation = _source_guards(runtime, inputs, source_origin)

    owner = DestinationIdentity(
        inputs.engine,
        mutation=mutation,
        binding=current_binding,
        signer=inputs.signer,
        central_key=inputs.central_key,
        clock=inputs.clock,
    )
    sessions = SourceSessions(owner)
    app.state.hosted_source_sessions = sessions
    business = None
    if inputs.business is not None:
        if (
            not namespaces
            or database is None
            or inputs.engine.url.database == str(database.resolve())
        ):
            raise ValueError("Managed access requires separate source and workspace stores.")
        operator = app.state.operator_service
        leases = ManagedDraftLeases(
            owner,
            lock,
            operator.recovery_edit_revision,
            record_info=operator.recovery_edit_info,
        )
        operator.recovery_authority = leases
        operator.member_context_provider = _build_member_context_provider(
            inputs.engine, inputs.clock
        )
        operator.removed_member_ids_provider = _build_removed_member_ids_provider(inputs.engine)
        app.include_router(build_draft_lease_router(leases))
        business = ManagedBusiness(
            app,
            BusinessAccess(sessions, inputs.central, lock, leases),
            inputs.business,
            database,
            namespaces,
        )

        async def handle_error(_request, error):
            return business_error(error)

        for error_type in (
            InsufficientCapabilityError,
            InsufficientRoleError,
            ProviderDenied,
            ProviderUnavailable,
            HostedAccessError,
            PreparedEditRequired,
            ManagedSessionLost,
        ):
            app.add_exception_handler(error_type, handle_error)

    def authenticate(call, *, deadline):
        # serve_identity authenticates the single configured Host Agent peer
        # before parsing. The scope comes from local protected registration.
        binding = current_binding()
        return ServiceAuthority(
            deployment_id=binding.deployment_id,
            scope=binding.scope,
            service="admin",
            authenticated_channel_ref="host-agent-identity",
        )

    app.state.entitlement_policy = LiveHostedPolicy(inputs.engine)
    app.state.workspace_guard = workspace_policy_guard(Path(inputs.engine.url.database))
    lifecycle = SourceLifecycle(
        inputs.engine,
        mutation=mutation,
        binding=current_binding,
        clock=inputs.clock,
        proof_owner=inputs.lifecycle_proof_owner,
        workspace_guard=app.state.workspace_guard,
        active_unit_count=_policy_counter(app, runtime),
    )
    app.state.hosted_source_lifecycle = lifecycle
    standard_dispatch = SourceIdentityDispatch(lifecycle, authenticate)

    def dispatch_lifecycle(call, *, deadline):
        if call.claim_proof is None:
            return standard_dispatch(call, deadline=deadline)
        from app.modules.hosted_access.infrastructure.claim_grant import execute_grant

        if call.method != "execute":
            raise ProviderDenied()
        return execute_grant(lifecycle, inputs, authenticate(call, deadline=deadline), call)

    inspect_source = _source_inspector(inputs, current_binding)

    inspect_integrity, recheck_integrity, remediate_integrity = _integrity_handlers(
        _IntegrityHandlerContext(
            app=app,
            runtime=runtime,
            inputs=inputs,
            current_binding=current_binding,
            lock=lock,
            database=database,
            namespaces=namespaces,
        )
    )

    inspect_exports, execute_exports_incident = _exports_incident_handlers(
        app, inputs, current_binding
    )

    dispatch = DestinationDispatch(
        owner,
        runtime=runtime,
        lifecycle=dispatch_lifecycle,
        sessions=sessions,
        inspector=inspect_source,
        integrity_inspector=inspect_integrity,
        integrity_rechecker=recheck_integrity,
        integrity_remediator=remediate_integrity,
        exports_inspector=inspect_exports,
        exports_incident_executor=execute_exports_incident,
    )
    team_service = _build_team_service(
        _TeamComposition(
            app=app,
            inputs=inputs,
            sessions=sessions,
            lifecycle=lifecycle,
            current_binding=current_binding,
            mutation=mutation,
            lock=lock,
            database=database,
            namespaces=business.namespaces if business is not None else None,
            source_origin=source_origin,
            central_origin=central_origin,
            owner=owner,
        )
    )
    auth = _build_destination_app(
        _DestinationAppInputs(
            owner=owner,
            inputs=inputs,
            sessions=sessions,
            lifecycle=lifecycle,
            business=business,
            team_service=team_service,
            app=app,
            database=database,
            lock=lock,
            source_origin=source_origin,
            central_origin=central_origin,
        )
    )
    _wire_exports_revocation(app, lifecycle, team_service)
    app.add_middleware(
        DestinationHTTP,
        destination=auth,
        source_origin=source_origin,
        business=business,
        recovery_mode=inputs.recovery_mode,
    )
    identity_cm = partial(
        own_identity_listener,
        inputs.listener,
        dispatch,
        peer_uid=inputs.relay_uid,
    )
    scheduled = _with_scheduler(app, inputs, runtime, business, identity_cm)
    scheduled = _with_unit_notifications(inputs, business, scheduled)
    scheduled = _with_team_reconciliation(team_service, inputs.recovery_mode, scheduled)
    scheduled = _with_exports_shutdown(app, scheduled)
    return _with_restore_retries(inputs.recovery_service, scheduled)


@dataclass(frozen=True, slots=True, kw_only=True)
class _DestinationAppInputs:
    owner: DestinationIdentity
    inputs: OperatorIdentityInputs
    sessions: SourceSessions
    lifecycle: SourceLifecycle
    business: object
    team_service: TeamService
    app: object
    database: Path | None
    lock: RLock
    source_origin: str
    central_origin: str


def _build_destination_app(ctx: _DestinationAppInputs) -> FastAPI:
    auth = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)
    auth.router.redirect_slashes = False
    auth.include_router(
        destination_router(
            ctx.owner,
            ctx.inputs.central,
            source_origin=ctx.source_origin,
            central_origin=ctx.central_origin,
        )
    )
    auth.include_router(
        operator_security_router(
            OperatorSecurity(
                ctx.owner,
                ctx.sessions,
                ctx.lifecycle,
                ctx.inputs.central,
                support_contact=ctx.inputs.support_contact,
                business_capabilities=ctx.business.capabilities if ctx.business else None,
            ),
            origin=ctx.source_origin,
        )
    )
    auth.include_router(
        operator_team_router(ctx.sessions, ctx.team_service, origin=ctx.source_origin)
    )
    _register_operator_tools(
        auth,
        ctx,
        evidence_hooks=_evidence_hooks(ctx.inputs, ctx.app, ctx.database, ctx.lock),
        export_runner=_build_export_runner(ctx.inputs, ctx.app),
    )
    return auth


@dataclass(frozen=True, slots=True, kw_only=True)
class _TeamComposition:
    app: object
    inputs: OperatorIdentityInputs
    sessions: SourceSessions
    lifecycle: SourceLifecycle
    current_binding: Callable
    mutation: Callable
    lock: RLock
    database: Path | None
    namespaces: object | None
    source_origin: str
    central_origin: str
    owner: DestinationIdentity


def _build_team_service(ctx: _TeamComposition) -> TeamService:
    operator = getattr(ctx.app.state, "operator_service", None)
    bridge = (
        BusinessTeamBridge(
            BusinessBridgeInputs(
                access_engine=ctx.inputs.engine,
                binding=ctx.current_binding,
                operator_service=operator,
                database=Path(ctx.database),
                namespaces=ctx.namespaces,
                lock=ctx.lock,
            )
        )
        if (
            not ctx.inputs.recovery_mode
            and ctx.inputs.business is not None
            and operator is not None
            and ctx.database is not None
            and ctx.namespaces
        )
        else None
    )
    team_service = TeamService(
        TeamServiceInputs(
            engine=ctx.inputs.engine,
            mutation=ctx.mutation,
            binding=ctx.current_binding,
            clock=ctx.inputs.clock,
            sessions=ctx.sessions,
            lifecycle=ctx.lifecycle,
            central=ctx.inputs.central,
            source_origin=ctx.source_origin,
            central_origin=ctx.central_origin,
            business_bridge=bridge,
        )
    )
    ctx.app.state.hosted_team_service = team_service
    if bridge is not None:
        ctx.owner.on_member_claimed = lambda member_id, display_name: bridge.sync_profile(
            member_id, member_id, display_name, "active"
        )
    ctx.lifecycle.on_break_glass_committed = lambda _kind: team_service.reconcile_workspace_team()
    if operator is not None and not ctx.inputs.recovery_mode:
        operator.removed_draft_sweeper = team_service.sweep_removed_member_drafts
    return team_service


_TEAM_SYNC_RETRY_DELAYS = (1, 2, 4, 8, 16, 32, 60)
_TEAM_WATCHDOG_POLL_SECONDS = 1
_TEAM_WATCHDOG_PERIODIC_SECONDS = 3600


async def _team_sync_watchdog(team_service: TeamService, stop: asyncio.Event) -> None:
    elapsed_clean = 0
    retry_index = 0
    while not stop.is_set():
        if team_service.sync_needed.is_set() or elapsed_clean >= _TEAM_WATCHDOG_PERIODIC_SECONDS:
            delay = (
                _TEAM_SYNC_RETRY_DELAYS[min(retry_index, len(_TEAM_SYNC_RETRY_DELAYS) - 1)]
                if team_service.sync_needed.is_set()
                else 0
            )
            if delay > 0:
                await _wait_for_stop(stop, delay)
                if stop.is_set():
                    return
            try:
                outcome = await asyncio.to_thread(team_service.reconcile_workspace_team)
                if outcome.get("routingSynced"):
                    retry_index = 0
                    elapsed_clean = 0
                else:
                    retry_index += 1
            except Exception:
                retry_index += 1
                logging.getLogger(__name__).warning(
                    "Background workspace team reconciliation attempt deferred."
                )
        else:
            await _wait_for_stop(stop, _TEAM_WATCHDOG_POLL_SECONDS)
            elapsed_clean += _TEAM_WATCHDOG_POLL_SECONDS


def _with_team_reconciliation(team_service: TeamService, recovery_mode: bool, scheduled):
    if recovery_mode:
        return scheduled

    @asynccontextmanager
    async def lifespan():
        async with scheduled():
            try:
                await asyncio.to_thread(team_service.reconcile_workspace_team)
            except Exception:
                team_service.sync_needed.set()
                logging.getLogger(__name__).warning(
                    "Startup workspace team reconciliation deferred."
                )
            stop = asyncio.Event()
            worker = asyncio.create_task(_team_sync_watchdog(team_service, stop))
            try:
                yield
            finally:
                stop.set()
                await worker

    return lifespan


_RESTORE_RETRY_DELAYS = (1, 2, 4, 8, 16, 32, 60)


async def _retry_discovery(recovery, stop):
    for delay in _RESTORE_RETRY_DELAYS:
        await _wait_for_stop(stop, delay)
        if stop.is_set() or not recovery.pending_switch_discovery:
            return
        try:
            await asyncio.to_thread(recovery.resume_switched_restore)
            return  # An empty lookup is also definitive.
        except Exception:
            if not recovery.pending_switch_discovery:
                return  # The operation is known now. Use its own retry budget.
            logging.getLogger(__name__).warning("Restore discovery unavailable.")
    logging.getLogger(__name__).error("Restore discovery retries exhausted.")


async def _retry_switches(recovery, stop):
    if recovery.pending_switch_discovery:
        await _retry_discovery(recovery, stop)
    attempted = None
    while not stop.is_set():
        operation = recovery.pending_switch_retry
        if not operation or operation == attempted:
            await _wait_for_stop(stop, 1)
            continue
        attempted = operation
        for delay in _RESTORE_RETRY_DELAYS:
            await _wait_for_stop(stop, delay)
            if stop.is_set() or recovery.pending_switch_retry != operation:
                break
            try:
                await asyncio.to_thread(recovery.resume_switched_restore, operation)
            except Exception:
                logging.getLogger(__name__).warning("Restore reconciliation attempt unavailable.")
        else:
            if recovery.pending_switch_retry == operation:
                logging.getLogger(__name__).error("Restore reconciliation retries exhausted.")


async def _wait_for_stop(stop, seconds):
    try:
        await asyncio.wait_for(stop.wait(), timeout=seconds)
    except TimeoutError:
        pass


_EXPORTS_SWEEP_BASE_SECONDS = 60.0
_EXPORTS_SWEEP_JITTER_SECONDS = 10.0


async def _exports_sweep_loop(exports_rt, stop: asyncio.Event) -> None:
    while not stop.is_set():
        delay = _EXPORTS_SWEEP_BASE_SECONDS + random.uniform(
            -_EXPORTS_SWEEP_JITTER_SECONDS, _EXPORTS_SWEEP_JITTER_SECONDS
        )
        await _wait_for_stop(stop, max(1.0, delay))
        if stop.is_set():
            return
        try:
            await asyncio.to_thread(exports_rt.run_periodic_sweep_if_existing)
        except Exception:
            logging.getLogger(__name__).warning("Periodic CSV exports sweep deferred.")


def _with_exports_shutdown(app, scheduled):
    @asynccontextmanager
    async def lifespan():
        async with scheduled():
            exports_rt = getattr(app.state, "hosted_exports_runtime", None)
            stop = asyncio.Event()
            sweep_task = None
            if exports_rt is not None:
                try:
                    await asyncio.to_thread(exports_rt.reconcile_if_existing)
                except Exception:
                    logging.getLogger(__name__).warning(
                        "Startup CSV exports reconciliation deferred."
                    )
                sweep_task = asyncio.create_task(_exports_sweep_loop(exports_rt, stop))
            try:
                yield
            finally:
                stop.set()
                if sweep_task is not None:
                    await sweep_task
                if exports_rt is not None:
                    exports_rt.shutdown()

    return lifespan


def _wire_exports_revocation(app, lifecycle: SourceLifecycle, team_service: TeamService) -> None:
    exports_rt = getattr(app.state, "hosted_exports_runtime", None)
    if exports_rt is None:
        return
    log = logging.getLogger(__name__)

    def _on_lifecycle_revocation(kind: str, revocation: object) -> None:
        try:
            if kind == "revoke":
                session_id = getattr(revocation, "session_id", None)
                if session_id is not None:
                    exports_rt.revoke_session(session_id, revoke_access_tokens=False)
                    return
                member_id = getattr(revocation, "member_id", None)
                if member_id is not None:
                    exports_rt.fence_member(
                        member_id,
                        reason_code="sign_out_everywhere",
                        revoke_access_tokens=False,
                    )
                    return
            if kind == "verify_restore_binding":
                exports_rt.sync_workspace_generation(
                    reason_code="lifecycle_verify_restore_binding",
                    revoke_access_tokens=False,
                )
                return
            exports_rt.fence_workspace_operations(
                reason_code=f"lifecycle_{kind}",
                revoke_access_tokens=False,
            )
        except Exception:
            log.warning("Deferred post-commit CSV export fence for lifecycle kind=%s", kind)

    def _on_member_authority_changed(member_id: str, reason_code: str) -> None:
        try:
            exports_rt.fence_member(member_id, reason_code=reason_code, revoke_access_tokens=False)
        except Exception:
            log.warning("Deferred post-commit CSV export member fence for reason=%s", reason_code)

    lifecycle.on_lifecycle_revocation = _on_lifecycle_revocation
    team_service.on_member_authority_changed = _on_member_authority_changed


def _read_restore_generation(engine: Engine) -> int:
    with engine.connect() as conn:
        val = conn.execute(
            text("SELECT restore_generation FROM main.access_meta WHERE id=1")
        ).scalar_one_or_none()
    return int(val) if val is not None else 1


def _empty_exports_status(workspace_id: str, generation: int) -> dict[str, object]:
    return {
        "workspaceId": workspace_id,
        "workspaceGeneration": generation,
        "admissionsSuspended": False,
        "suspensionReasonCode": None,
        "activeOperationCount": 0,
        "availableArtifactCount": 0,
        "reservedBytes": 0,
        "spoolBudgetBytes": 2 * 1024 * 1024 * 1024,
        "cleanupBacklogCount": 0,
        "cleanupAlertActive": False,
        "denialCount15m": 0,
        "failureCount15m": 0,
        "denialSpikeAlert": False,
        "failureSpikeAlert": False,
        "capacityAlertActive": False,
        "operations": [],
    }


def _exports_incident_handlers(app, inputs, current_binding):
    from app.modules.exports.application.incident_controls import AdminIncidentActionRequest
    from app.modules.exports.domain.lifecycle import ExportStoreError

    def inspect_exports(request):
        binding = current_binding()
        if request.binding != binding:
            raise ProviderDenied()
        exports_rt = getattr(app.state, "hosted_exports_runtime", None)
        if exports_rt is None:
            raise ProviderUnavailable()
        if not exports_rt.has_existing_store():
            status = _empty_exports_status(
                binding.scope.workspace_id, _read_restore_generation(inputs.engine)
            )
        else:
            status = (
                exports_rt.get_service()
                .incidents.inspect_status(support_reference=request.support_reference)
                .to_dict()
            )
        return ExportsIncidentStatus(binding=binding, status=status, observed_at=inputs.clock())

    def execute_exports_incident(request):
        binding = current_binding()
        if request.binding != binding:
            raise ProviderDenied()
        exports_rt = getattr(app.state, "hosted_exports_runtime", None)
        if exports_rt is None:
            raise ProviderUnavailable()
        try:
            outcome = (
                exports_rt.get_service()
                .incidents.execute_action(
                    AdminIncidentActionRequest(
                        action=request.action,
                        actor_id=request.actor_id,
                        reason_code=request.reason_code,
                        operation_id=request.operation_id,
                    )
                )
                .to_dict()
            )
        except ExportStoreError as error:
            outcome = {
                "action": request.action,
                "applied": False,
                "reasonCode": request.reason_code,
                "operationId": request.operation_id,
                "errorCode": error.code,
                "message": str(error),
            }
        return ExportsIncidentActionReply(
            binding=binding, result=outcome, observed_at=inputs.clock()
        )

    return inspect_exports, execute_exports_incident


def _with_restore_retries(recovery, scheduled):
    if recovery is None or not hasattr(recovery, "pending_switch_retry"):
        return scheduled

    @asynccontextmanager
    async def lifespan():
        async with scheduled():
            stop = asyncio.Event()
            worker = asyncio.create_task(_retry_switches(recovery, stop))
            try:
                yield
            finally:
                # Join an in-flight writer before the identity and database owners exit.
                stop.set()
                await worker

    return lifespan


def _with_unit_notifications(inputs, business, scheduled):
    changed = getattr(business.inputs.storage, "usage_changed", None) if business else None
    notify = getattr(inputs.central, "request_unit_refresh", None)
    if changed is None or notify is None:
        return scheduled

    async def send():
        changed.set()
        while True:
            if changed.is_set():
                changed.clear()
                try:
                    await asyncio.to_thread(notify)
                except Exception:
                    # Missed hints are repaired by Admin's periodic scan.
                    pass
            await asyncio.sleep(1)

    @asynccontextmanager
    async def lifespan():
        async with scheduled():
            task = asyncio.create_task(send())
            try:
                yield
            finally:
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)

    return lifespan


def _remediation_admit_write(inputs, binding, runtime):
    maintenance_active = inputs.business.maintenance_active if inputs.business is not None else None

    @contextmanager
    def admit_write():
        with immediate_transaction(inputs.engine) as access:
            row = access.execute(
                text(
                    "SELECT 1 FROM main.access_meta WHERE id = 1 "
                    "AND deployment_id = :deployment_id AND operator_id = :operator_id "
                    "AND workspace_id = :workspace_id AND access_epoch = :access_epoch "
                    "AND maintenance_operation_id IS NULL"
                ),
                {
                    "deployment_id": binding.deployment_id,
                    "operator_id": binding.scope.operator_id,
                    "workspace_id": binding.scope.workspace_id,
                    "access_epoch": binding.access_epoch,
                },
            ).scalar_one_or_none()
            if row is None or (maintenance_active is not None and maintenance_active()):
                raise RemediationError(
                    "maintenance_in_progress",
                    "Workspace maintenance or access epoch change is in progress.",
                    status_code=409,
                )
            if not runtime.ready or not runtime.can_write:
                raise RemediationError(
                    "workspace_unavailable",
                    "Workspace writes are unavailable.",
                    status_code=503,
                )
            yield lambda: None

    return admit_write


@dataclass(frozen=True)
class _IntegrityHandlerContext:
    app: object
    runtime: object
    inputs: OperatorIdentityInputs
    current_binding: Callable
    lock: RLock
    database: Path | None = None
    namespaces: object | None = None


def _remediation_rejection(request, inputs, code: str, message: str) -> IntegrityRemediationReply:
    return IntegrityRemediationReply(
        binding=request.binding,
        applied=False,
        code=code,
        message=message,
        action_id=request.action_id,
        target_id=request.target_id,
        observed_at=inputs.clock(),
    )


def _run_remediation_under_fence(
    ctx: _IntegrityHandlerContext, request, binding, last_point_id: str
) -> IntegrityRemediationReply:
    scope_cm = (
        workspace_mutation_scope(
            ctx.database,
            _remediation_admit_write(ctx.inputs, binding, ctx.runtime),
            namespaces=ctx.namespaces,
            prepared_form=None,
        )
        if ctx.database is not None and ctx.namespaces
        else nullcontext()
    )
    try:
        with scope_cm:
            outcome = execute_remediation(
                RemediationCommand(
                    action_id=request.action_id,
                    target_id=request.target_id,
                    expected_target_revision=request.expected_target_revision,
                    expected_finding_digest=request.expected_finding_digest,
                    approval_reason=request.approval_reason,
                    idempotency_key=request.idempotency_key,
                    pre_remediation_backup_ref=last_point_id,
                    consent_reference=request.consent_reference,
                    support_actor=SupportActor(
                        principal_id=request.principal_id,
                        admin_operation_id=request.admin_operation_id,
                    ),
                ),
                runtime=ctx.runtime,
                prepaid_checks=ctx.app.state.prepaid_check_service,
                operator_service=getattr(ctx.app.state, "operator_service", None),
            )
    except RemediationError as error:
        return _remediation_rejection(request, ctx.inputs, error.code, str(error))
    return IntegrityRemediationReply(
        binding=request.binding,
        applied=True,
        action_id=request.action_id,
        target_id=request.target_id,
        replayed=bool(outcome.get("replayed", False)),
        recheck_cleared=bool(outcome.get("recheckCleared", False)),
        pre_remediation_backup_ref=str(outcome["preRemediationBackupRef"]),
        remaining_degraded_modules=tuple(outcome.get("remainingDegradedModules", ())),
        observed_at=ctx.inputs.clock(),
    )


def _integrity_handlers(ctx: _IntegrityHandlerContext):
    inspect_integrity, recheck_integrity = _inspection_handlers(
        ctx.current_binding, ctx.inputs, ctx.runtime
    )

    def remediate_integrity(request):
        with ctx.lock:
            binding = ctx.current_binding()
            if request.binding != binding:
                raise ProviderDenied()
            business = ctx.inputs.business
            if (
                business is not None
                and business.maintenance_active is not None
                and business.maintenance_active()
            ):
                return _remediation_rejection(
                    request,
                    ctx.inputs,
                    "maintenance_in_progress",
                    "Workspace maintenance is currently in progress.",
                )
            backup_ready, last_point_id, _verified_at, _dirty = verify_hosted_backup_ready(
                ctx.inputs.recovery_service
            )
            if not backup_ready or last_point_id is None:
                return _remediation_rejection(
                    request,
                    ctx.inputs,
                    "pre_remediation_backup_required",
                    "Capture and verify a fresh off-host backup before applying remediation.",
                )
            return _run_remediation_under_fence(ctx, request, binding, last_point_id)

    return inspect_integrity, recheck_integrity, remediate_integrity


def _copy_database_snapshot(database: Path, scratch_root: Path):
    with TemporaryDirectory(prefix="epm-drift-", dir=scratch_root) as tmpdir:
        copy_path = Path(tmpdir) / "workspace.sqlite"
        src = sqlite3.connect(f"file:{database.resolve()}?mode=ro", uri=True)
        try:
            dst = sqlite3.connect(copy_path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return validate_tiered_schema(copy_path)


def _notify_drift_change(inputs, updated, last_signature: list[frozenset[tuple[str, str]]]) -> None:
    signature = frozenset((key, report.finding_digest) for key, report in updated.items())
    if signature and signature != last_signature[0]:
        logging.getLogger(__name__).error(
            "module_integrity_drift_detected modules=%s",
            ",".join(sorted(updated)),
        )
        publisher = getattr(inputs.recovery_service, "publish_protection_summary", None)
        if callable(publisher):
            try:
                publisher()
            except Exception:
                logging.getLogger(__name__).warning(
                    "Failed to publish updated summary after drift detection."
                )
    last_signature[0] = signature


def _build_daily_drift_check(inputs, runtime, business, database: Path):
    last_drift_day: list[int | None] = [None]
    last_alert_signature: list[frozenset[tuple[str, str]]] = [frozenset()]

    def run_daily_drift_check() -> None:
        if not runtime.ready or database is None:
            return
        if business.inputs.maintenance_active is not None and business.inputs.maintenance_active():
            return
        day_bucket = inputs.clock() // 86_400_000
        if last_drift_day[0] == day_bucket:
            return
        configured = getattr(inputs.recovery_service, "scratch_root", None)
        scratch_root = Path(configured) if configured is not None else Path(database).parent
        scratch_root.mkdir(parents=True, exist_ok=True)
        db_size = Path(database).stat().st_size if Path(database).is_file() else 0
        if shutil.disk_usage(scratch_root).free < max(db_size * 2, 16 * 1024 * 1024):
            logging.getLogger(__name__).warning(
                "module_integrity_drift_skipped reason=insufficient_scratch_headroom"
            )
            return
        updated = _copy_database_snapshot(Path(database), scratch_root)
        runtime.replace_degraded_modules(updated)
        _notify_drift_change(inputs, updated, last_alert_signature)
        last_drift_day[0] = day_bucket

    return run_daily_drift_check


def _with_scheduler(app, inputs, runtime, business, identity_cm):
    if inputs.background_scheduler is None:
        return identity_cm
    if business is None or inputs.recovery_service is None:
        raise ValueError("The Operator nightly scheduler requires managed business and recovery.")
    assess_late_fees = build_nightly_late_fee_callback(
        app.state.late_fee_service,
        runtime,
        inputs.recovery_service,
        database=business.database,
        access_engine=inputs.engine,
        maintenance_active=business.inputs.maintenance_active,
        namespaces=business.namespaces,
    )
    run_daily_drift_check = _build_daily_drift_check(inputs, runtime, business, business.database)

    @asynccontextmanager
    async def _identity_and_scheduler():
        stop_event = asyncio.Event()
        async with identity_cm():
            task = asyncio.create_task(
                inputs.background_scheduler.run_forever(
                    stop_event,
                    assess_late_fees=assess_late_fees,
                    drift_check=run_daily_drift_check,
                )
            )
            try:
                yield
            finally:
                stop_event.set()
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

    return _identity_and_scheduler


@dataclass
class _RecoveryModeRuntime:
    """Minimal runtime stub for recovery mode; never opens or initializes a business DB."""

    workspace_id: str
    ready: bool = True
    can_write: bool = True


def create_minimal_recovery_app(
    inputs: OperatorIdentityInputs,
    *,
    web_build_path: Path | None = None,
) -> FastAPI:
    """Boot authentication + recovery API + Recovery UI without composing business services."""
    binding = inputs.binding()
    runtime = _RecoveryModeRuntime(workspace_id=binding.scope.workspace_id)
    serve_identity = None

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        lock_ctx = inputs.writer_lock if inputs.writer_lock is not None else nullcontext()
        with lock_ctx:
            if serve_identity is not None:
                async with serve_identity():
                    yield
            else:
                yield

    app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None, lifespan=lifespan)
    default_web_root = Path(__file__).resolve().parents[3] / "web_build"
    web_root = web_build_path or (default_web_root if default_web_root.is_dir() else None)
    if web_root is not None and web_root.is_dir():
        app.add_middleware(
            PackagedWebMiddleware,
            root=web_root,
            entry_metadata=managed_entry_metadata(inputs),
        )
    recovery_inputs = OperatorIdentityInputs(
        engine=inputs.engine,
        binding=inputs.binding,
        signer=inputs.signer,
        central_key=inputs.central_key,
        central=inputs.central,
        clock=inputs.clock,
        listener=inputs.listener,
        relay_uid=inputs.relay_uid,
        source_origin=inputs.source_origin,
        central_origin=inputs.central_origin,
        lifecycle_proof_owner=inputs.lifecycle_proof_owner,
        support_contact=inputs.support_contact,
        business=None,
        writer_lock=inputs.writer_lock,
        usage_reader=inputs.usage_reader,
        subscription_reader=inputs.subscription_reader,
        protection_reader=inputs.protection_reader,
        maintenance_reader=inputs.maintenance_reader,
        recovery_service=inputs.recovery_service,
        recovery_mode=True,
    )
    serve_identity = compose_operator_identity(app, runtime, recovery_inputs)
    return app


def _source_guards(runtime, inputs, source_origin):
    def current_binding():
        if not runtime.ready or not runtime.can_write:
            raise ProviderUnavailable()
        binding = inputs.binding()
        if (
            binding.scope.workspace_id != runtime.workspace_id
            or binding.target_origin != source_origin
        ):
            raise ProviderDenied()
        return binding

    lock = RLock()

    @contextmanager
    def mutation():
        if not runtime.ready or not runtime.can_write:
            raise ProviderUnavailable()
        with lock, immediate_transaction(inputs.engine) as connection:
            yield connection

    return current_binding, lock, mutation


def _unit_report(inputs, binding, policy, receipt):
    from app.modules.hosted_access.application.handoff_channel import UnitReport

    if not inputs.subscription_reader or receipt is None:
        return None
    terms = inputs.subscription_reader()
    if terms is None or terms.policy_revision != policy.policy_revision:
        raise ProviderUnavailable()
    return UnitReport(
        binding_id=binding.binding_id,
        resource_generation=binding.resource_generation,
        policy_revision=terms.policy_revision,
        policy_receipt=receipt,
        active_units=terms.active_units,
        measured_at=terms.measured_at,
        overage_since=terms.overage_since,
    )


def _source_inspector(inputs, current_binding):
    def inspect_source(request):
        binding = current_binding()
        if not request.matches(binding):
            raise ProviderDenied()
        usage = inputs.usage_reader() if inputs.usage_reader is not None else None
        if usage is None:
            raise ProviderUnavailable()
        with inputs.engine.connect() as connection:
            meta = (
                connection.execute(
                    text(
                        "SELECT effective_access, access_epoch, revision, binding_id, resource_generation, deployment_id, operator_id, workspace_id FROM main.access_meta WHERE id = 1"
                    )
                )
                .mappings()
                .one()
            )
            policy = read_policy_snapshot(connection)
            receipt = connection.scalar(
                text("""SELECT operation_id FROM access_receipts
                WHERE kind IN ('initialize_binding','apply_policy') ORDER BY source_revision DESC LIMIT 1""")
            )
        if (
            meta["access_epoch"],
            meta["binding_id"],
            meta["resource_generation"],
            meta["deployment_id"],
            meta["operator_id"],
            meta["workspace_id"],
        ) != (
            binding.access_epoch,
            binding.binding_id,
            binding.resource_generation,
            binding.deployment_id,
            binding.scope.operator_id,
            binding.scope.workspace_id,
        ):
            raise ProviderDenied()
        if policy is None:
            raise ProviderUnavailable()
        return SourceInspection(
            units=None
            if request.policy_control
            else _unit_report(inputs, binding, policy, receipt),
            applied_policy=policy,
            policy_receipt=receipt,
            binding=binding,
            effective_enabled=meta["effective_access"] == "enabled",
            usage_bytes=usage.used_bytes,
            sqlite_bytes=getattr(usage, "committed_db_bytes", None),
            r2_dedup_bytes=getattr(usage, "r2_dedup_bytes", None),
            r2_object_count=getattr(usage, "r2_object_count", None),
            usable_bytes=usage.usable_bytes,
            source_revision=max(meta["revision"], usage.revision),
            observed_at=inputs.clock(),
        )

    return inspect_source


def _read_evidence_integrity(database: Path) -> dict[str, int] | None:
    if not database.is_file():
        return None
    try:
        conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    except sqlite3.Error:
        return None
    try:
        has_table = conn.execute(
            "SELECT 1 FROM main.sqlite_master WHERE type = 'table' "
            "AND name = 'file_content_locations'"
        ).fetchone()
        if not has_table:
            return None
        row = conn.execute(
            "SELECT "
            "  COUNT(*) AS total_count, "
            "  COALESCE(SUM(CASE WHEN storage_state = 'available' "
            "    AND integrity_check_state = 'verified' THEN 1 ELSE 0 END), 0), "
            "  COALESCE(SUM(CASE WHEN storage_state = 'available' "
            "    AND integrity_check_state = 'verification_pending' THEN 1 ELSE 0 END), 0), "
            "  COALESCE(SUM(CASE WHEN storage_state = 'missing' THEN 1 ELSE 0 END), 0), "
            "  COALESCE(SUM(CASE WHEN storage_state = 'quarantined' THEN 1 ELSE 0 END), 0) "
            "FROM main.file_content_locations"
        ).fetchone()
        if row is None:
            return None
        return {
            "totalCount": int(row[0]),
            "verifiedCount": int(row[1]),
            "verificationPendingCount": int(row[2]),
            "missingCount": int(row[3]),
            "quarantinedCount": int(row[4]),
        }
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def _pending_file_ids(database: Path, *, limit: int = 25) -> list[str]:
    conn = sqlite3.connect(f"file:{database}?mode=ro", uri=True)
    try:
        rows = conn.execute(
            "SELECT file_id FROM main.file_content_locations "
            "WHERE storage_state = 'available' "
            "AND integrity_check_state = 'verification_pending' "
            "ORDER BY file_id LIMIT ?",
            (limit,),
        ).fetchall()
        return [str(r[0]) for r in rows]
    finally:
        conn.close()


def _build_evidence_verifier(app, database: Path, lock) -> Callable[[], dict[str, object]] | None:
    verifier = getattr(app.state, "file_verification_service", None)
    if verifier is None:
        return None

    def _run() -> dict[str, object]:
        from app.modules.files.application.errors import FileError

        pending_ids = _pending_file_ids(database)
        processed = 0
        verified = 0
        deferred = 0
        retry_after: int | None = None
        for file_id in pending_ids:
            try:
                with lock:
                    outcome = verifier.verify(file_id)
                processed += 1
                states = outcome.get("states", {}) if isinstance(outcome, dict) else {}
                verified += int(states.get("available", 0))
            except FileError as error:
                if error.code in {"file_provider_unavailable", "file_rate_limited"}:
                    deferred = len(pending_ids) - processed
                    retry_after = getattr(error, "retry_after_seconds", None)
                    break
                raise
        remaining = _pending_file_ids(database, limit=1)
        return {
            "processedCount": processed,
            "verifiedInRunCount": verified,
            "deferredCount": deferred,
            "retryAfterSeconds": retry_after,
            "complete": len(remaining) == 0,
        }

    return _run


def _evidence_hooks(inputs, app, database, lock):
    integrity_reader = inputs.evidence_integrity_reader
    if integrity_reader is None and database is not None:
        db_path = Path(database)
        integrity_reader = lambda: _read_evidence_integrity(db_path)  # noqa: E731
    evidence_verifier = inputs.evidence_verifier
    if evidence_verifier is None and app is not None and database is not None and lock is not None:
        evidence_verifier = _build_evidence_verifier(app, Path(database), lock)
    return integrity_reader, evidence_verifier


def _build_export_runner(inputs: OperatorIdentityInputs, app):
    if inputs.export_runner is not None:
        return inputs.export_runner
    if inputs.recovery_mode or app is None:
        return None
    backups = getattr(getattr(app, "state", None), "backup_service", None)
    if backups is None:
        return None

    def _run_export(passphrase: str, output_path: Path):
        return backups.create_backup(
            passphrase, package_type="export", output_path=output_path
        ).archive_path

    return _run_export


def _register_operator_tools(
    auth, ctx: _DestinationAppInputs, *, evidence_hooks=(None, None), export_runner=None
):
    inputs, sessions, lifecycle = ctx.inputs, ctx.sessions, ctx.lifecycle
    source_origin = TypeAdapter(HttpsOrigin).validate_python(inputs.source_origin)
    if inputs.usage_reader is not None and inputs.support_contact is not None:
        integrity_reader, evidence_verifier = evidence_hooks
        staging_dir = (
            getattr(inputs.r2_evidence_config, "scratch_dir", None)
            if inputs.r2_evidence_config is not None
            else None
        )
        maintenance_active = (
            inputs.business.maintenance_active if inputs.business is not None else None
        )
        auth.include_router(
            operator_settings_router(
                sessions,
                OperatorSettingsInputs(
                    origin=source_origin,
                    subscription_reader=inputs.subscription_reader,
                    usage_reader=inputs.usage_reader,
                    support_contact=inputs.support_contact,
                    protection_reader=inputs.protection_reader,
                    maintenance_reader=inputs.maintenance_reader,
                    evidence_integrity_reader=integrity_reader,
                    evidence_verifier=evidence_verifier,
                    export_runner=export_runner,
                    export_staging_dir=staging_dir,
                    maintenance_active=maintenance_active,
                ),
                central=inputs.central,
            )
        )
    if inputs.recovery_service is not None:
        if getattr(inputs.recovery_service, "source_lifecycle", None) is None:
            inputs.recovery_service.source_lifecycle = lifecycle
        auth.include_router(
            operator_recovery_router(
                sessions,
                OperatorRecoveryInputs(
                    origin=source_origin,
                    recovery=inputs.recovery_service,
                    recovery_mode=inputs.recovery_mode,
                ),
            )
        )
    if ctx.database is not None and not inputs.recovery_mode:
        access_db_raw = str(inputs.engine.url.database or "")
        exports_root = (
            Path(access_db_raw).parent / "exports"
            if access_db_raw and access_db_raw != ":memory:"
            else Path(ctx.database).parent / ".epm-exports"
        )
        runtime_obj = getattr(getattr(ctx.app, "state", None), "workspace_runtime", None)
        exports_runtime = LazyWorkspaceExportsRuntime(
            ExportsRuntimeConfig(
                mode="hosted",
                business_database_path=Path(ctx.database),
                exports_root=exports_root,
                runtime=runtime_obj,
                workspace_display_name_reader=lambda: (
                    Path(ctx.database).parent.parent.name or "Workspace"
                ),
                hosted_sessions=sessions,
                now_ms=inputs.clock,
            )
        )
        if getattr(ctx.app, "state", None) is not None:
            ctx.app.state.hosted_exports_runtime = exports_runtime
        auth.include_router(
            build_exports_router(
                exports_runtime.get_service,
                mode="hosted",
                origin=source_origin,
            )
        )


def _deadline_guard(deadline):
    def check_deadline():
        if monotonic() >= deadline:
            raise TimeoutError("Nightly late-fee admission exceeded its deadline.")

    return check_deadline


def _inspection_handlers(current_binding, inputs, runtime):
    def _build_integrity_inspection(binding):
        backup_ready, last_point_id, last_verified_at, dirty_since = verify_hosted_backup_ready(
            inputs.recovery_service
        )
        degraded = tuple(
            runtime.degraded_modules[key].to_admin_dict()
            for key in sorted(getattr(runtime, "degraded_modules", ()))
        )
        return IntegrityInspection(
            binding=binding,
            status="degraded" if degraded else "ok",
            degraded_modules=degraded,
            backup_ready=backup_ready,
            last_point_id=last_point_id,
            last_verified_at=last_verified_at,
            dirty_since=dirty_since,
            observed_at=inputs.clock(),
        )

    def inspect_integrity(binding):
        if binding != current_binding():
            raise ProviderDenied()
        return _build_integrity_inspection(binding)

    def recheck_integrity(binding, modules):
        if binding != current_binding():
            raise ProviderDenied()
        if hasattr(runtime, "recheck_degraded_modules"):
            runtime.recheck_degraded_modules(modules=set(modules) if modules is not None else None)
        return _build_integrity_inspection(binding)

    return inspect_integrity, recheck_integrity
