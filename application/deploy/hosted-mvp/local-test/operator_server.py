"""Local containerized Operator server with synthetic auth and seeded demo workspace.

Runs the real Operator FastAPI app + compiled Operator React UI backed by real
schema-validated `property-management.sqlite` and `hosted-access.sqlite` stores,
skipping Caddy, Cloudflare Tunnel, Firebase, backup-proxy, egress-proxy, and host-guardian.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from contextlib import AsyncExitStack
from hashlib import sha256
import json
import logging
import local_observation
import os
from pathlib import Path
from secrets import token_urlsafe
import socket
from typing import Any
from uuid import UUID, uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text
import uvicorn

from app.modules.hosted_access.infrastructure.schema_store import record_initial_binding
from app.bootstrap.api import create_app
from app.modules.host_agent.application.auth_routes import IdentityCookiePolicy
from app.modules.hosted_access.api.managed_business import ManagedBusinessInputs
from app.modules.hosted_access.application.identity_evidence import IdentityBinding
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.free_storage_admission import (
    FreeStorageAdmission,
    PhysicalQuotaHeadroom,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.health_probes import internal_health_server
from app.modules.hosted_access.infrastructure.maintenance_notice import (
    is_maintenance_in_progress,
    read_maintenance_notice,
)
from app.modules.hosted_access.infrastructure.operator_identity_runtime import (
    OperatorIdentityInputs,
)
from app.bootstrap.subscription import subscription_reader
from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    PILOT_V1_USABLE_BYTES,
    pilot_v1_policy_id,
)
from app.modules.hosted_admin.infrastructure.synthetic_seed import (
    canonical_seed_bundle_ref,
    seed_local_fixture,
)
from app.modules.workspace.application.service import WorkspacePaths, WorkspaceService
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.hosted_writer_lock import HostedWriterLock
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

from common import (
    BINDING_ID,
    CENTRAL_ORIGIN,
    DEPLOYMENT_ID,
    OPERATOR_EMAIL,
    OPERATOR_ID,
    OPERATOR_ORIGIN,
    OPERATOR_SLUG,
    OPERATOR_SUBJECT,
    REALM_ALIAS,
    SESSION_COOKIE_LENGTH,
    SUPPORT_CONTACT,
    WORKSPACE_ID,
    LOCAL_OPERATOR_HOST,
    LOCAL_PILOT_EFFECTIVE_AT,
    LocalBrowserBridge,
    LocalSessionHooks,
    now_ms,
)
from local_recovery import (
    LOCAL_CENTRAL_KEY_ID,
    StepUpContext,
    apply_protection_override,
    apply_storage_override,
    build_local_recovery_service,
    capture_local_backup,
    mint_local_step_up_grant,
    read_active_business_ref,
    read_catalog_summary,
    resolve_local_binding,
)
from test_controls import LocalTestController

logger = logging.getLogger(__name__)

APPLICATION_DIR = Path(os.environ.get("EPM_APPLICATION_DIR", "/opt/epm/app"))
DATA_DIR = Path(os.environ.get("EPM_DATA_DIR", "/data"))
WEB_BUILD_DIR = APPLICATION_DIR / "apps/web/dist"
POLICY_ID = pilot_v1_policy_id(DEPLOYMENT_ID)
DEFAULT_FEEDBACK_FORM_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSdlq9mc222fOjGTm5RLrBF_r_hUsWCzli0nSghlpJpSXVos7g/viewform"
)
DEFAULT_INVITE_REQUEST_URL = (
    "https://docs.google.com/forms/d/e/"
    "1FAIpQLSdKg9XECNhhZuizlHPJbwTA2b0KET_vvnYjLecSX4pYDCQKvg/viewform"
)


def _digest(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


def _ensure_seeded_workspace(workspace_root: Path, config_path: Path) -> None:
    workspace_root.mkdir(parents=True, exist_ok=True)
    if config_path.exists():
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    else:
        cfg = {"localWorkspacePath": str(workspace_root)}
    updated = not config_path.exists()
    for key, default_val in (
        ("feedbackFormUrl", DEFAULT_FEEDBACK_FORM_URL),
        ("inviteRequestUrl", DEFAULT_INVITE_REQUEST_URL),
    ):
        if key not in cfg:
            cfg[key] = default_val
            updated = True
    if updated:
        config_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
        os.chmod(config_path, 0o600)

    service = WorkspaceService.from_local_config(config_path)
    service.initialize(assigned_id=UUID(WORKSPACE_ID))
    business_engine = create_sqlite_engine(service.paths.database)
    try:
        with immediate_transaction(business_engine) as conn:
            existing = conn.execute(
                text("SELECT 1 FROM workspace_member_profiles WHERE member_id = :mid"),
                {"mid": OPERATOR_ID},
            ).scalar_one_or_none()
            if existing is None:
                conn.execute(
                    text(
                        "INSERT INTO workspace_member_profiles ("
                        "member_id, display_name, status_label, created_at, updated_at, archived_at"
                        ") VALUES ("
                        ":mid, 'Workspace Primary', 'active', '2026-01-01T00:00:00+00:00', "
                        "'2026-01-01T00:00:00+00:00', NULL)"
                    ),
                    {"mid": OPERATOR_ID},
                )
    finally:
        business_engine.dispose()
    marker = workspace_root / ".local-seeded"
    if marker.exists():
        return

    if os.environ.get("EPM_LOCAL_SEED_DEMO", "1") == "1":
        dataset = APPLICATION_DIR / "demo" / "dataset.json"
        seed_local_fixture(
            workspace_root,
            scratch_dir=DATA_DIR / "control/demo-seed",
            seed_bundle=canonical_seed_bundle_ref(dataset),
            dataset_path=dataset,
        )
    marker.write_text("seeded\n", encoding="utf-8")


def _verify_local_assignment(path: Path):
    engine = create_sqlite_engine(path)
    try:
        with engine.connect() as db:
            if not db.scalar(
                text("""SELECT 1 FROM access_meta WHERE id=1 AND deployment_id=:deployment
                AND operator_id=:operator AND workspace_id=:workspace AND binding_id=:binding
                AND resource_generation=1 AND effective_policy_id=:policy AND plan_code='pilot'
                AND policy_version=1 AND policy_revision=1 AND max_units IS NULL
                AND subscription_effective_at=:starts AND subscription_lifecycle='active'
                AND subscription_expires_at IS NULL"""),
                dict(
                    deployment=DEPLOYMENT_ID,
                    operator=OPERATOR_ID,
                    workspace=WORKSPACE_ID,
                    binding=BINDING_ID,
                    policy=POLICY_ID,
                    starts=LOCAL_PILOT_EFFECTIVE_AT,
                ),
            ):
                raise ValueError("Local Pilot assignment does not match the retained access store.")
    finally:
        engine.dispose()


def _ensure_access_database(access_db_path: Path) -> None:
    if access_db_path.exists():
        initialize_store(
            HostedStore.HOSTED_ACCESS, access_db_path, application_directory=APPLICATION_DIR
        )
        _verify_local_assignment(access_db_path)
        return
    access_db_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(access_db_path.parent, 0o700)
    initialize_store(
        HostedStore.HOSTED_ACCESS,
        access_db_path,
        application_directory=APPLICATION_DIR,
    )
    engine = create_sqlite_engine(access_db_path)
    now = now_ms()
    try:
        with immediate_transaction(engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_meta ("
                    "id, deployment_id, operator_id, workspace_id, binding_id, "
                    "resource_generation, issuer, subject, email_key, effective_access, "
                    "access_epoch, session_generation, not_before, effective_policy_id, "
                    "plan_code, policy_version, max_units, max_members, storage_mode, "
                    "usable_bytes, subscription_lifecycle, subscription_effective_at, "
                    "subscription_expires_at, "
                    "policy_revision, maintenance_operation_id, restore_generation, revision"
                    ") VALUES ("
                    "1, :dep_id, :op_id, :ws_id, :bind_id, "
                    "1, :issuer, NULL, :email, 'disabled', "
                    "1, 1, :not_before, :policy_id, "
                    "'pilot', 1, NULL, 1, 'unmetered_fair_use', :usable_bytes, "
                    "'active', :effective_at, NULL, 1, NULL, 1, 1"
                    ")"
                ),
                {
                    "dep_id": DEPLOYMENT_ID,
                    "op_id": OPERATOR_ID,
                    "ws_id": WORKSPACE_ID,
                    "bind_id": BINDING_ID,
                    "issuer": REALM_ALIAS,
                    "email": f"{REALM_ALIAS}:{OPERATOR_EMAIL}",
                    "not_before": now - 60_000,
                    "policy_id": POLICY_ID,
                    "usable_bytes": PILOT_V1_USABLE_BYTES,
                    "effective_at": LOCAL_PILOT_EFFECTIVE_AT,
                },
            )
            record_initial_binding(conn)
            conn.execute(
                text(
                    "UPDATE main.access_meta "
                    "SET subject = :subject, effective_access = 'enabled', revision = 2 "
                    "WHERE id = 1"
                ),
                {"subject": OPERATOR_SUBJECT},
            )
            conn.execute(
                text(
                    "INSERT INTO main.workspace_members ("
                    "member_id, operator_id, issuer, subject, email_key, display_name, "
                    "role, status, session_generation, invited_by_member_id, joined_at, "
                    "removed_at, removed_by_member_id, revision"
                    ") VALUES ("
                    ":op_id, :op_id, :issuer, :subject, :email, 'Workspace Primary', "
                    "'primary', 'active', 1, NULL, :now, NULL, NULL, 1"
                    ")"
                ),
                {
                    "op_id": OPERATOR_ID,
                    "issuer": REALM_ALIAS,
                    "subject": OPERATOR_SUBJECT,
                    "email": f"{REALM_ALIAS}:{OPERATOR_EMAIL}",
                    "now": now,
                },
            )
    finally:
        engine.dispose()


def _mint_operator_session(access_engine) -> tuple[str, int]:
    now = now_ms()
    session_secret = token_urlsafe(32)
    csrf_secret = DestinationIdentity.csrf_token(session_secret)
    ttl_ms = 8 * 60 * 60 * 1000
    expires_at = now + ttl_ms
    with immediate_transaction(access_engine) as conn:
        meta = conn.execute(text("SELECT * FROM main.access_meta WHERE id = 1")).mappings().one()
        member = (
            conn.execute(
                text(
                    "SELECT member_id, session_generation FROM main.workspace_members "
                    "WHERE operator_id = :op_id AND status = 'active' AND role = 'primary'"
                ),
                {"op_id": meta["operator_id"]},
            )
            .mappings()
            .one()
        )
        conn.execute(
            text(
                "INSERT INTO main.access_sessions ("
                "session_hash, csrf_hash, member_id, member_session_generation, "
                "actor_subject, handoff_id, generation, access_epoch, "
                "issued_at, expires_at, managed_valid_until, last_seen_at, revoked_at, "
                "session_id, managed_session_id, managed_observation_revision, "
                "revocation_valid_until, remembered_until, remembered, display_label, "
                "renewed_from_session_id"
                ") VALUES ("
                ":session_hash, :csrf_hash, :member_id, :member_gen, "
                ":subject, :handoff_id, :gen, :epoch, "
                ":issued_at, :expires_at, :managed_valid_until, :last_seen_at, NULL, "
                ":session_id, :managed_session_id, 1, "
                ":revocation_valid_until, :remembered_until, 1, 'Local Test Browser', NULL"
                ")"
            ),
            {
                "session_hash": _digest(session_secret),
                "csrf_hash": _digest(csrf_secret),
                "member_id": member["member_id"],
                "member_gen": member["session_generation"],
                "subject": meta["subject"],
                "handoff_id": str(uuid4()),
                "gen": meta["session_generation"],
                "epoch": meta["access_epoch"],
                "issued_at": now,
                "expires_at": expires_at,
                "managed_valid_until": expires_at,
                "last_seen_at": now,
                "session_id": str(uuid4()),
                "managed_session_id": str(uuid4()),
                "revocation_valid_until": expires_at,
                "remembered_until": expires_at,
            },
        )
    return session_secret, ttl_ms // 1000


def _revoke_operator_session(access_engine, cookie_value: str) -> None:
    if len(cookie_value) != SESSION_COOKIE_LENGTH:
        return
    with immediate_transaction(access_engine) as conn:
        conn.execute(
            text(
                "UPDATE main.access_sessions SET revoked_at = :now "
                "WHERE session_hash = :hash AND revoked_at IS NULL"
            ),
            {"now": now_ms(), "hash": _digest(cookie_value)},
        )


def _read_physical_headroom(workspace: Path, control: Path, scratch: Path) -> PhysicalQuotaHeadroom:
    ws_stat = os.statvfs(workspace)
    ctrl_stat = os.statvfs(control)
    scratch_stat = os.statvfs(scratch)
    return PhysicalQuotaHeadroom(
        workspace_available_bytes=ws_stat.f_bavail * ws_stat.f_frsize,
        workspace_available_inodes=ws_stat.f_favail,
        control_available_bytes=ctrl_stat.f_bavail * ctrl_stat.f_frsize,
        control_available_inodes=ctrl_stat.f_favail,
        scratch_available_bytes=scratch_stat.f_bavail * scratch_stat.f_frsize,
        scratch_available_inodes=scratch_stat.f_favail,
    )


def _write_workspace_config(config_path: Path, workspace_dir: Path) -> None:
    if config_path.exists():
        cfg = json.loads(config_path.read_text(encoding="utf-8"))
    else:
        cfg = {}
    cfg["localWorkspacePath"] = str(workspace_dir)
    for key, default_val in (
        ("feedbackFormUrl", DEFAULT_FEEDBACK_FORM_URL),
        ("inviteRequestUrl", DEFAULT_INVITE_REQUEST_URL),
    ):
        cfg.setdefault(key, default_val)
    config_path.write_text(json.dumps(cfg, indent=2) + "\n", encoding="utf-8")
    os.chmod(config_path, 0o600)


class _ReloadableOperatorApp:
    """ASGI wrapper that swaps the Operator FastAPI app when a restore switches incarnations."""

    def __init__(
        self,
        *,
        rec_engine,
        data_dir: Path,
        ws_config: Path,
        initial_ref: str,
        build_app: Callable[[Path], tuple[Any, Any, socket.socket]],
    ) -> None:
        self._rec_engine = rec_engine
        self._data_dir = data_dir.resolve()
        self._ws_config = ws_config
        self._build_app = build_app
        self._reload_lock = asyncio.Lock()
        self._loop = None
        self._lifespan_stack: AsyncExitStack | None = None
        self._lifespan_active = False
        self.current_ref = initial_ref
        initial_dir = self._resolve_incarnation_dir(initial_ref)
        _write_workspace_config(ws_config, initial_dir)
        self.current_app, self._business_engine, self._listener = build_app(initial_dir)

    @property
    def state(self):
        return self.current_app.state

    def observation(self, access):
        # The private status server runs in a separate thread.
        loop = self._loop
        if loop is None:
            raise ValueError("Operator not running")
        future = asyncio.run_coroutine_threadsafe(self._observe(access), loop)
        return future.result(timeout=3)

    async def _observe(self, access):
        async with self._reload_lock:
            if not self._lifespan_active:
                raise ValueError("Operator not running")
            await self._reload_current()
            ref = self.current_ref
            data = await asyncio.to_thread(
                local_observation.snapshot, access, self._business_engine
            )
            if ref != read_active_business_ref(self._rec_engine):
                raise ValueError("Workspace changed")
            return data

    def _resolve_incarnation_dir(self, ref: str) -> Path:
        candidate = (self._data_dir / ref).resolve()
        candidate.relative_to(self._data_dir)
        return candidate

    async def _close_current(self) -> None:
        if self._lifespan_stack is not None:
            stack = self._lifespan_stack
            self._lifespan_stack = None
            await stack.aclose()
        if self._business_engine is not None:
            self._business_engine.dispose()
        if self._listener is not None:
            self._listener.close()

    async def _start_current_lifespan(self) -> None:
        stack = AsyncExitStack()
        await stack.enter_async_context(self.current_app.router.lifespan_context(self.current_app))
        self._lifespan_stack = stack

    async def _reload_if_switched(self) -> None:
        active_ref = read_active_business_ref(self._rec_engine, default=self.current_ref)
        if active_ref == self.current_ref:
            return
        async with self._reload_lock:
            await self._reload_current()

    async def _reload_current(self):
        active_ref = read_active_business_ref(self._rec_engine, default=self.current_ref)
        if active_ref == self.current_ref:
            return
        target_dir = self._resolve_incarnation_dir(active_ref)
        await self._close_current()
        _write_workspace_config(self._ws_config, target_dir)
        self.current_app, self._business_engine, self._listener = self._build_app(target_dir)
        self.current_ref = active_ref
        if self._lifespan_active:
            await self._start_current_lifespan()
        logger.info("Reloaded local operator app for incarnation %s (%s)", active_ref, target_dir)

    async def _handle_lifespan(self, receive, send) -> None:
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                try:
                    await self._start_current_lifespan()
                    self._lifespan_active = True
                    self._loop = asyncio.get_running_loop()
                except Exception as exc:
                    await send({"type": "lifespan.startup.failed", "message": str(exc)})
                    raise
                await send({"type": "lifespan.startup.complete"})
            elif message["type"] == "lifespan.shutdown":
                self._loop = None
                async with self._reload_lock:
                    self._lifespan_active = False
                    await self._close_current()
                await send({"type": "lifespan.shutdown.complete"})
                return

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] == "lifespan":
            await self._handle_lifespan(receive, send)
            return
        await self._reload_if_switched()
        await self.current_app(scope, receive, send)


class _NoopCentralClient:
    """Stub central relay client when central-login container/Unix relay is skipped."""

    def request_unit_refresh(self):
        """The local fixture has no central identity relay to refresh."""
        return None

    def __getattr__(self, _name: str):
        raise RuntimeError("Central identity relay is skipped in local container test mode.")


def build_local_operator_app():
    workspace_root = DATA_DIR / "workspace"
    control_root = DATA_DIR / "control"
    scratch_root = DATA_DIR / "scratch"
    socket_dir = DATA_DIR / "sockets"
    for directory in (workspace_root, control_root, scratch_root, socket_dir):
        directory.mkdir(parents=True, exist_ok=True)
    os.chmod(socket_dir, 0o700)

    ws_config = control_root / "workspace-config.json"
    _ensure_seeded_workspace(workspace_root, ws_config)

    access_db_path = control_root / "hosted-access.sqlite"
    _ensure_access_database(access_db_path)

    access_engine = create_sqlite_engine(access_db_path)

    binding = IdentityBinding(
        deployment_id=DEPLOYMENT_ID,
        scope=WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=WORKSPACE_ID),
        binding_id=BINDING_ID,
        access_epoch=1,
        resource_generation=1,
        assignment_revision=1,
        registered_origin_id="00000000-0000-4000-8000-000000009007",
        target_origin=OPERATOR_ORIGIN,
        issuer=REALM_ALIAS,
        subject=OPERATOR_SUBJECT,
    )
    signer = IdentitySigner("local-op-key-1", Ed25519PrivateKey.generate())
    central_private = Ed25519PrivateKey.generate()
    central_public = central_private.public_key()
    central_signer = IdentitySigner(LOCAL_CENTRAL_KEY_ID, central_private)

    recovery_service, rec_engine = build_local_recovery_service(
        control_root=control_root,
        workspace_root=workspace_root,
        scratch_root=scratch_root,
        access_engine=access_engine,
        application_dir=APPLICATION_DIR,
    )

    writer_lock_path = control_root / "writer.lock"
    if not writer_lock_path.exists():
        writer_lock_path.write_bytes(b"")
    os.chmod(writer_lock_path, 0o600)

    maintenance_path = control_root / "maintenance-notice.json"
    step_up_ctx = StepUpContext(
        access_engine=access_engine,
        rec_engine=rec_engine,
        binding=binding,
        central_signer=central_signer,
    )
    test_controls = LocalTestController(
        maintenance_path=maintenance_path,
        clock=now_ms,
        capture_backup=lambda payload: capture_local_backup(
            recovery_service,
            rec_engine,
            payload,
            application_dir=APPLICATION_DIR,
            active_ref=read_active_business_ref(rec_engine, default=workspace_root.name),
        ),
        catalog_summary=lambda: read_catalog_summary(rec_engine),
        mint_step_up=lambda cookie_val, challenge_id, request_hash: mint_local_step_up_grant(
            step_up_ctx,
            cookie_val=cookie_val,
            challenge_id=challenge_id,
            request_hash=request_hash,
        ),
    )

    if (
        os.environ.get("EPM_LOCAL_TEST_CONTROLS", "0") == "1"
        and read_catalog_summary(rec_engine)["count"] == 0
    ):
        try:
            capture_local_backup(recovery_service, rec_engine, {})
        except Exception:
            logger.exception("Initial local test backup capture failed; continuing startup.")

    def _build_incarnation_app(active_workspace_dir: Path):
        business_engine = create_sqlite_engine(WorkspacePaths(root=active_workspace_dir).database)
        usage_store = UsageAccountingStore(access_engine, business_engine, clock=now_ms)
        try:
            usage_store.refresh_usage_state()
        except Exception:
            logger.exception("Initial usage accounting refresh failed; continuing startup.")
        storage_admission = FreeStorageAdmission(
            usage_store,
            physical_headroom=lambda: _read_physical_headroom(
                active_workspace_dir, control_root, scratch_root
            ),
        )
        sock_path = socket_dir / f"{OPERATOR_ID}.sock"
        if sock_path.exists():
            sock_path.unlink()
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(str(sock_path))
        os.chmod(sock_path, 0o600)
        app = create_app(
            ws_config,
            web_build_path=WEB_BUILD_DIR,
            operator_identity_inputs=OperatorIdentityInputs(
                engine=access_engine,
                binding=lambda: resolve_local_binding(access_engine, binding),
                signer=signer,
                central_key=lambda _binding, issuer, kid: (
                    central_public
                    if issuer == "central_identity" and kid == LOCAL_CENTRAL_KEY_ID
                    else None
                ),
                central=_NoopCentralClient(),  # type: ignore[arg-type]
                clock=now_ms,
                listener=listener,
                relay_uid=os.geteuid(),
                source_origin=OPERATOR_ORIGIN,
                central_origin=CENTRAL_ORIGIN,
                support_contact=SUPPORT_CONTACT,
                business=ManagedBusinessInputs(
                    readiness=lambda: True,
                    storage=storage_admission,
                    files=True,
                    maintenance_active=lambda: is_maintenance_in_progress(
                        maintenance_path, clock=now_ms
                    ),
                ),
                writer_lock=HostedWriterLock(writer_lock_path),
                subscription_reader=subscription_reader(usage_store),
                usage_reader=lambda: apply_storage_override(
                    usage_store.read_usage(), test_controls.storage_usage_override
                ),
                protection_reader=lambda: apply_protection_override(
                    recovery_service.protection_section, test_controls.protection_override
                ),
                maintenance_reader=lambda: read_maintenance_notice(maintenance_path, clock=now_ms),
                recovery_service=recovery_service,
                recovery_mode=False,
            ),
        )
        return app, business_engine, listener

    initial_ref = read_active_business_ref(rec_engine, default=workspace_root.name)
    inner_app = _ReloadableOperatorApp(
        rec_engine=rec_engine,
        data_dir=DATA_DIR,
        ws_config=ws_config,
        initial_ref=initial_ref,
        build_app=_build_incarnation_app,
    )

    local_observation.listen(
        local_observation.FIXTURE, lambda host: inner_app.observation(access_engine)
    )
    hooks = LocalSessionHooks(
        component="operator",
        canonical_origin=OPERATOR_ORIGIN,
        cookie_name=IdentityCookiePolicy().operator,
        mint_session=lambda: _mint_operator_session(access_engine),
        revoke_current=lambda cookie_val: _revoke_operator_session(access_engine, cookie_val),
        extra_status=lambda: {
            "deploymentId": DEPLOYMENT_ID,
            "operatorId": OPERATOR_ID,
            "workspaceId": WORKSPACE_ID,
            "slug": OPERATOR_SLUG,
            "operatorEmail": OPERATOR_EMAIL,
        },
    )
    return LocalBrowserBridge(
        inner_app, hooks, test_controls=test_controls, expected_browser_host=LOCAL_OPERATOR_HOST
    )


def main() -> None:
    app = build_local_operator_app()
    port = int(os.environ.get("PORT", "8000"))
    health_port = int(os.environ.get("HEALTH_PORT", "8081"))
    with internal_health_server(
        lambda: bool(getattr(getattr(app.inner_app, "state", None), "epm_ready", True)),
        port=health_port,
    ):
        uvicorn.run(app, host="0.0.0.0", port=port, proxy_headers=False)


if __name__ == "__main__":
    main()
