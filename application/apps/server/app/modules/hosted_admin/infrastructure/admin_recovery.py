"""Admin control-plane backup, independent recovery mode & host-loss recovery (H05.6 / D5)."""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import stat
import threading
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Literal, TypedDict, Unpack
from uuid import UUID, uuid4, uuid5

from pydantic import Field
from sqlalchemy import Engine, text

from app.modules.hosted_admin.application.recovery_contracts import (
    AdminRecoveryCommand,
    AdminRecoveryObservation,
    AdminRecoveryResult,
    CaptureControl,
    ConfirmControlRestore,
    PreviewControlRestore,
    ReconcileCheckpoint,
    require_invocation,
)
from app.modules.hosted_recovery.domain.models import (
    EnvelopeContext,
    HostedRecoveryError,
    RecoveryIntegrityError,
    canonical_json_bytes,
    validate_kms_key_ref,
)
from app.modules.hosted_recovery.infrastructure.engine import (
    ChunkedAeadBackupEngine,
    DatabaseInput,
)
from app.modules.workspace.infrastructure.hosted_recovery import (
    DEFAULT_RETENTION_POINTS,
    DEFAULT_RETENTION_WINDOW_MS,
    EXECUTION_AUTH_TTL_MS,
    PREVIEW_TTL_MS,
    STEP_UP_TTL_MS,
    WorkspaceStateUnreadable,
    _fingerprint_database,
    _open_readonly_sqlite,
    db_ref_to_kms_ref,
    kms_ref_to_db_ref,
    manifest_ref_for_point,
    object_key_for_manifest_ref,
)
from app.platform.hosted_contracts.authority import (
    AdminRecoveryAuthority,
    ObservationPage,
    ObservationQuery,
    ServiceAuthority,
)
from app.platform.hosted_contracts.operations import (
    CommandIntent,
    OperationOutcome,
    OperationReference,
    OperationState,
    SemanticConflict,
)
from app.platform.hosted_contracts.reads import Freshness, FreshnessState
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import CanonicalId, Contract, DeploymentScope, Reference
from app.platform.hosted_schema import HostedSchemaError, initialize_store, validate_schema
from app.platform.keyword_inputs import validate_keywords
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction


class ReconstructionInputs(TypedDict):
    admin_recovery_db_path: Path
    bootstrap_authority_path: Path
    control_root: Path
    scratch_root: Path
    backup_engine: ChunkedAeadBackupEngine
    kms_key_ref: str
    release_ref: str
    admin_schema_revision: str
    inventory_schema_revision: str
    application_directory: Path


class ControlConfirmation(TypedDict, total=False):
    operation_id: str | None
    command: AdminRecoveryCommand | None


class RecoveryAudit(TypedDict):
    operation_id: str | None
    actor_ref: str
    facts: dict[str, object]


class _RequiredControlRecoveryConfiguration(TypedDict):
    admin_recovery_engine: Engine
    backup_engine: ChunkedAeadBackupEngine
    bootstrap_authority_path: Path
    control_root: Path
    scratch_root: Path
    release_ref: str
    admin_schema_revision: str
    inventory_schema_revision: str
    application_directory: Path


class ControlRecoveryConfiguration(_RequiredControlRecoveryConfiguration, total=False):
    retention_points: int
    retention_window_ms: int


@dataclass(frozen=True, slots=True, kw_only=True, repr=False)
class _ControlSwitch:
    actor: AdminRecoveryAuthority
    command: AdminRecoveryCommand
    new_gen: int
    new_reg_gen: int
    op_id: str
    point_id: str
    prior_ref: str
    result: AdminRecoveryResult
    switched_at: int
    target_ref: str


class AdminRecoveryDenied(HostedRecoveryError):
    code = "admin_recovery_denied"


class AdminRecoveryNotFound(HostedRecoveryError):
    code = "admin_recovery_not_found"


class BootstrapRecoveryPrincipal(Contract):
    """Approved Admin recovery principal pinned outside admin.sqlite (D5)."""

    issuer: Reference
    subject: str = Field(min_length=1, max_length=256)
    principal_ref: Reference
    mfa_required: Literal[True] = True


class BootstrapRecoveryAuthority(Contract):
    """Protected root-owned /run/epm/admin-recovery-authority.json policy (D5)."""

    version: Literal[1] = 1
    deployment_id: CanonicalId
    principals: tuple[BootstrapRecoveryPrincipal, ...] = Field(min_length=1)

    def require_principal(self, principal_ref: str) -> BootstrapRecoveryPrincipal:
        for item in self.principals:
            if item.principal_ref == principal_ref:
                return item
        raise AdminRecoveryDenied("Caller is not an approved bootstrap Admin recovery principal.")

    def verify_identity(
        self, *, issuer: str, subject: str, mfa_verified_at: int | None
    ) -> BootstrapRecoveryPrincipal:
        if mfa_verified_at is None:
            raise AdminRecoveryDenied("Admin recovery requires verified TOTP/MFA.")
        for item in self.principals:
            if item.issuer == issuer and item.subject == subject:
                return item
        raise AdminRecoveryDenied("Identity does not match protected bootstrap recovery authority.")


def load_bootstrap_authority(
    path: Path,
    *,
    expected_authority_ref: str | None = None,
) -> tuple[BootstrapRecoveryAuthority, str]:
    """Load and pin-verify the protected bootstrap recovery authority file (D5)."""
    if not path.is_absolute() or path.resolve() != path or path.is_symlink():
        raise AdminRecoveryDenied(
            "Bootstrap recovery authority path must be canonical and non-symlink."
        )
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or stat.S_IMODE(info.st_mode) & 0o077:
        raise AdminRecoveryDenied(
            "Bootstrap recovery authority file must be private (no group/world access)."
        )
    raw = path.read_bytes()
    authority_ref = "sha256:" + hashlib.sha256(raw).hexdigest()
    if expected_authority_ref is not None and authority_ref != expected_authority_ref:
        raise AdminRecoveryDenied("Bootstrap recovery authority digest does not match pinned ref.")
    try:
        authority = BootstrapRecoveryAuthority.model_validate_json(raw)
    except Exception as error:
        raise AdminRecoveryDenied("Bootstrap recovery authority file is malformed.") from error
    return authority, authority_ref


@dataclass(frozen=True)
class AdminStartupMode:
    mode: Literal["normal", "recovery"]
    reason: str | None
    active_admin_resource_ref: str


@dataclass(frozen=True)
class ControlRestorePreview:
    preview_id: str
    point_id: str
    deployment_id: str
    source_generation: int
    selected_captured_at: int
    selected_verified_at: int
    exact_request_hash: str
    created_at: int
    expires_at: int


@dataclass(frozen=True)
class ControlReconstructResult:
    scanned_manifests: int
    imported_points: list[str]
    skipped_points: list[str]


def compute_control_restore_hash(
    *,
    deployment_id: str,
    point_id: str,
    source_generation: int,
    preview_id: str,
) -> str:
    raw = canonical_json_bytes(
        {
            "action": "confirm_control_restore",
            "deployment_id": deployment_id,
            "point_id": point_id,
            "source_generation": source_generation,
            "preview_id": preview_id,
        }
    )
    return hashlib.sha256(raw).hexdigest()


def _backup_sqlite(src_path: Path, dst_path: Path) -> str:
    src = _open_readonly_sqlite(src_path)
    try:
        dst = sqlite3.connect(dst_path)
        try:
            src.backup(dst)
            dst.commit()
        finally:
            dst.close()
    finally:
        src.close()
    snap = _open_readonly_sqlite(dst_path)
    try:
        return _fingerprint_database(snap)
    finally:
        snap.close()


class AdminControlRecoveryService:
    """Separate Admin control-plane backup and independent recovery mode service (H05.6)."""

    def __init__(
        self,
        *,
        deployment_id: str,
        clock: Callable[[], int],
        **options: Unpack[ControlRecoveryConfiguration],
    ):
        validate_keywords(ControlRecoveryConfiguration, options)
        self.admin_recovery_engine = options["admin_recovery_engine"]
        self.backup_engine = options["backup_engine"]
        self.bootstrap_authority_path = options["bootstrap_authority_path"]
        self.control_root = options["control_root"]
        self.scratch_root = options["scratch_root"]
        self.deployment_id = deployment_id
        self.release_ref = options["release_ref"]
        self.admin_schema_revision = options["admin_schema_revision"]
        self.inventory_schema_revision = options["inventory_schema_revision"]
        self.application_directory = options["application_directory"]
        self.clock = clock
        self.retention_points = max(1, options.get("retention_points", DEFAULT_RETENTION_POINTS))
        self.retention_window_ms = options.get("retention_window_ms", DEFAULT_RETENTION_WINDOW_MS)
        self._op_lock = threading.Lock()
        self._last_wrapped_dek_b64: str | None = None
        self._last_wrapped_key_ref: str | None = None
        self._previews: dict[str, ControlRestorePreview] = {}
        self._consumed_previews: set[str] = set()

    def _load_pinned_authority(self, conn) -> BootstrapRecoveryAuthority:
        meta = (
            conn.execute(
                text(
                    "SELECT deployment_id, recovery_authority_ref FROM admin_recovery_meta WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        if meta["deployment_id"] != self.deployment_id:
            raise AdminRecoveryDenied("admin_recovery_meta deployment_id mismatch.")
        authority, _ = load_bootstrap_authority(
            self.bootstrap_authority_path,
            expected_authority_ref=str(meta["recovery_authority_ref"]),
        )
        if authority.deployment_id != self.deployment_id:
            raise AdminRecoveryDenied("Bootstrap recovery authority deployment_id mismatch.")
        return authority

    def _verify_recovery_actor(self, conn, actor: AdminRecoveryAuthority) -> None:
        if actor.deployment_id != self.deployment_id:
            raise AdminRecoveryDenied("AdminRecoveryAuthority deployment_id mismatch.")
        now = self.clock()
        if now - actor.step_up_at > STEP_UP_TTL_MS or actor.step_up_at > now:
            raise AdminRecoveryDenied("Admin recovery MFA step-up has expired.")
        authority = self._load_pinned_authority(conn)
        authority.require_principal(actor.bootstrap_principal_ref)

    def _record_audit(
        self, conn, *, action: str, now: int, **options: Unpack[RecoveryAudit]
    ) -> None:
        validate_keywords(RecoveryAudit, options)
        conn.execute(
            text(
                "INSERT INTO control_recovery_audit "
                "(audit_id, operation_id, actor_ref, action, recorded_at, safe_facts_json) "
                "VALUES (:aid, :op_id, :actor, :action, :now, :facts)"
            ),
            {
                "aid": str(uuid4()),
                "op_id": options["operation_id"],
                "actor": options["actor_ref"],
                "action": action,
                "now": now,
                "facts": json.dumps(options["facts"], sort_keys=True, separators=(",", ":")),
            },
        )

    def _active_control_paths(self, conn) -> tuple[Path, Path, Path, int, str]:
        meta = (
            conn.execute(
                text(
                    "SELECT active_admin_resource_ref, source_generation, encryption_key_ref "
                    "FROM admin_recovery_meta WHERE id = 1"
                )
            )
            .mappings()
            .one()
        )
        active_ref = str(meta["active_admin_resource_ref"])
        incarnation_dir = (self.control_root / active_ref).resolve()
        try:
            incarnation_dir.relative_to(self.control_root.resolve())
        except ValueError as error:
            raise AdminRecoveryDenied("active_admin_resource_ref escapes control_root.") from error
        admin_db = incarnation_dir / "admin.sqlite"
        inv_db = incarnation_dir / "host_inventory.sqlite"
        kms_key = db_ref_to_kms_ref(str(meta["encryption_key_ref"]))
        return incarnation_dir, admin_db, inv_db, int(meta["source_generation"]), kms_key

    def detect_admin_mode(self) -> AdminStartupMode:
        """Detect whether main admin.sqlite is healthy without requiring it to start recovery."""
        with self.admin_recovery_engine.connect() as conn:
            meta = (
                conn.execute(
                    text("SELECT active_admin_resource_ref FROM admin_recovery_meta WHERE id = 1")
                )
                .mappings()
                .one()
            )
            active_ref = str(meta["active_admin_resource_ref"])
        incarnation_dir = (self.control_root / active_ref).resolve()
        admin_db = incarnation_dir / "admin.sqlite"
        try:
            incarnation_dir.relative_to(self.control_root.resolve())
            raw_conn = _open_readonly_sqlite(admin_db)
            raw_conn.close()
            eng = create_sqlite_engine(admin_db)
            try:
                with eng.connect() as c:
                    validate_schema(
                        c, HostedStore.ADMIN, application_directory=self.application_directory
                    )
            finally:
                eng.dispose()
        except ValueError, WorkspaceStateUnreadable, HostedSchemaError, Exception:
            return AdminStartupMode(
                mode="recovery",
                reason="admin_database_unreadable",
                active_admin_resource_ref=active_ref,
            )
        return AdminStartupMode(
            mode="normal",
            reason=None,
            active_admin_resource_ref=active_ref,
        )

    def _outcome_from_row(self, row) -> OperationOutcome[AdminRecoveryResult]:
        stored_cmd = AdminRecoveryCommand.model_validate_json(row["request_json"])
        op_ref = OperationReference(
            deployment_id=stored_cmd.intent.deployment_id,
            scope=stored_cmd.intent.scope,
            kind=stored_cmd.intent.kind,
            operation_id=row["operation_id"],
            idempotency_key=stored_cmd.idempotency_key,
            request_hash=row["request_hash"],
        )
        state = OperationState(row["state"])
        result = (
            AdminRecoveryResult.model_validate_json(row["result_json"])
            if row["result_json"] is not None
            else None
        )
        action_required = (
            "check_original_result"
            if state in {OperationState.UNKNOWN, OperationState.NEEDS_ATTENTION}
            else None
        )
        return OperationOutcome[AdminRecoveryResult](
            operation=op_ref,
            state=state,
            revision=int(row["revision"]),
            observed_at=int(row["updated_at"]),
            result=result,
            error_code=row["error_code"],
            action_required=action_required,
        )

    def _lookup_idempotent(
        self, conn, *, kind: str, idempotency_key: str, request_hash: str
    ) -> OperationOutcome[AdminRecoveryResult] | None:
        row = (
            conn.execute(
                text(
                    "SELECT operation_id, request_hash, request_json, state, result_json, "
                    "error_code, updated_at, revision "
                    "FROM control_recovery_operations "
                    "WHERE kind = :kind AND idempotency_key = :key"
                ),
                {"kind": kind, "key": idempotency_key},
            )
            .mappings()
            .first()
        )
        if row is None:
            return None
        if row["request_hash"] != request_hash:
            raise SemanticConflict()
        return self._outcome_from_row(row)

    def execute(
        self,
        actor: AdminRecoveryAuthority | ServiceAuthority,
        command: AdminRecoveryCommand,
    ) -> OperationOutcome[AdminRecoveryResult]:
        require_invocation(actor, command)
        payload = command.intent.payload
        if isinstance(payload, CaptureControl):
            return self._execute_capture_control(actor, command)
        if isinstance(payload, PreviewControlRestore):
            assert isinstance(actor, AdminRecoveryAuthority)
            preview = self.preview_control_restore(actor, point_id=payload.point_id)
            return OperationOutcome[AdminRecoveryResult](
                operation=command.reference(),
                state=OperationState.SUCCEEDED,
                revision=1,
                observed_at=preview.created_at,
                result=AdminRecoveryResult(
                    point_id=preview.point_id,
                    phase="preview",
                    receipt_ref=f"preview:{preview.preview_id}",
                ),
            )
        if isinstance(payload, ConfirmControlRestore):
            assert isinstance(actor, AdminRecoveryAuthority)
            return self.confirm_control_restore(
                actor,
                point_id=payload.point_id,
                preview_id=payload.preview_id,
                idempotency_key=command.idempotency_key,
                operation_id=command.operation_id,
                command=command,
            )
        if isinstance(payload, ReconcileCheckpoint):
            if actor.deployment_id != self.deployment_id:
                raise AdminRecoveryDenied("Service actor deployment_id mismatch.")
            now = self.clock()
            with immediate_transaction(self.admin_recovery_engine) as conn:
                orphaned = (
                    conn.execute(
                        text(
                            "SELECT operation_id FROM control_recovery_operations "
                            "WHERE kind = 'backup' AND state IN ('pending', 'running')"
                        )
                    )
                    .scalars()
                    .all()
                )
                for orphan_id in orphaned:
                    point_row = (
                        conn.execute(
                            text(
                                "SELECT point_id FROM control_recovery_points "
                                "WHERE operation_id = :op_id"
                            ),
                            {"op_id": orphan_id},
                        )
                        .mappings()
                        .first()
                    )
                    if point_row is not None:
                        res = AdminRecoveryResult(
                            point_id=point_row["point_id"],
                            phase="captured",
                            receipt_ref=f"op:{orphan_id}",
                        )
                        conn.execute(
                            text(
                                "UPDATE control_recovery_operations SET state = 'succeeded', "
                                "result_json = :res, error_code = NULL, updated_at = :now, "
                                "revision = revision + 1 WHERE operation_id = :op_id"
                            ),
                            {"res": res.model_dump_json(), "now": now, "op_id": orphan_id},
                        )
                    else:
                        conn.execute(
                            text(
                                "UPDATE control_recovery_operations SET state = 'unknown', "
                                "error_code = 'interrupted_on_crash', updated_at = :now, "
                                "revision = revision + 1 WHERE operation_id = :op_id"
                            ),
                            {"now": now, "op_id": orphan_id},
                        )
            return OperationOutcome[AdminRecoveryResult](
                operation=command.reference(),
                state=OperationState.SUCCEEDED,
                revision=1,
                observed_at=now,
                result=AdminRecoveryResult(
                    point_id=payload.capture_operation_id,
                    phase="reconciled",
                    receipt_ref=f"op:{command.operation_id}",
                ),
            )
        raise AdminRecoveryDenied("Unsupported control recovery action.")

    def _execute_capture_control(
        self,
        actor: ServiceAuthority,
        command: AdminRecoveryCommand,
    ) -> OperationOutcome[AdminRecoveryResult]:
        if actor.deployment_id != self.deployment_id:
            raise AdminRecoveryDenied("Service actor deployment_id mismatch.")
        if not self._op_lock.acquire(blocking=False):
            raise SemanticConflict()
        try:
            now = self.clock()
            with immediate_transaction(self.admin_recovery_engine) as conn:
                existing = self._lookup_idempotent(
                    conn,
                    kind="backup",
                    idempotency_key=command.idempotency_key,
                    request_hash=command.request_hash,
                )
                if existing is not None:
                    return existing
                _, admin_db, inv_db, source_gen, kms_key = self._active_control_paths(conn)
                op_id = command.operation_id
                conn.execute(
                    text(
                        "INSERT INTO control_recovery_operations ("
                        "operation_id, kind, idempotency_key, request_hash, request_json, "
                        "actor_kind, actor_ref, authorization_ref, authorized_at, "
                        "authorization_expires_at, source_generation, state, result_json, "
                        "error_code, created_at, updated_at, revision"
                        ") VALUES ("
                        ":op_id, 'backup', :key, :hash, :req_json, 'system', :actor, "
                        "NULL, NULL, NULL, :src_gen, 'running', NULL, NULL, :now, :now, 1)"
                    ),
                    {
                        "op_id": op_id,
                        "key": command.idempotency_key,
                        "hash": command.request_hash,
                        "req_json": command.model_dump_json(),
                        "actor": f"service:{actor.service}",
                        "src_gen": source_gen,
                        "now": now,
                    },
                )

            point_id = str(uuid4())
            stage_dir = self.scratch_root / f"control-capture-{op_id}"
            stage_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
            try:
                staged_admin = stage_dir / "admin.sqlite"
                staged_inv = stage_dir / "host_inventory.sqlite"
                admin_fp = _backup_sqlite(admin_db, staged_admin)
                inv_fp = _backup_sqlite(inv_db, staged_inv)
                captured_at = self.clock()
                context = EnvelopeContext(
                    deployment_id=self.deployment_id,
                    scope_kind="control",
                    operator_id=None,
                    workspace_id=None,
                    point_id=point_id,
                    schema_revisions={
                        "admin": self.admin_schema_revision,
                        "host_inventory": self.inventory_schema_revision,
                    },
                    key_ref=kms_key,
                )
                self._previous_envelope(kms_key)
                backup_result = self.backup_engine.create_point(
                    context=context,
                    captured_at=captured_at,
                    business_revision=admin_fp,
                    files_generation=inv_fp,
                    source_generation=source_gen,
                    release_ref=self.release_ref,
                    databases=[
                        DatabaseInput("admin.sqlite", staged_admin),
                        DatabaseInput("host_inventory.sqlite", staged_inv),
                    ],
                    existing_wrapped_dek_b64=self._last_wrapped_dek_b64,
                    existing_key_ref=self._last_wrapped_key_ref,
                    full_readback=True,
                )
                self._last_wrapped_dek_b64 = backup_result.wrapped_dek_b64
                self._last_wrapped_key_ref = backup_result.key_ref
            except AdminRecoveryDenied:
                raise
            except Exception as error:
                err_code = (
                    error.code
                    if isinstance(error, HostedRecoveryError)
                    else "control_backup_failed"
                )
                failed_at = self.clock()
                with immediate_transaction(self.admin_recovery_engine) as conn:
                    conn.execute(
                        text(
                            "UPDATE control_backup_state SET protection_state = 'unavailable', "
                            "dirty_since = COALESCE(dirty_since, :now), last_checked_at = :now, "
                            "last_attempt_at = :now, consecutive_failures = consecutive_failures + 1, "
                            "last_error_code = :err, revision = revision + 1 WHERE id = 1"
                        ),
                        {"now": failed_at, "err": err_code},
                    )
                    conn.execute(
                        text(
                            "UPDATE control_recovery_operations SET state = 'failed', "
                            "error_code = :err, updated_at = :now, revision = revision + 1 "
                            "WHERE operation_id = :op_id"
                        ),
                        {"err": err_code, "now": failed_at, "op_id": op_id},
                    )
                return OperationOutcome[AdminRecoveryResult](
                    operation=command.reference(),
                    state=OperationState.FAILED,
                    revision=2,
                    observed_at=failed_at,
                    result=None,
                    error_code=err_code,
                )
            finally:
                shutil.rmtree(stage_dir, ignore_errors=True)

            verified_at = max(captured_at, self.clock())
            result = AdminRecoveryResult(
                point_id=point_id, phase="captured", receipt_ref=f"op:{op_id}"
            )
            with immediate_transaction(self.admin_recovery_engine) as conn:
                conn.execute(
                    text(
                        "INSERT INTO control_recovery_points ("
                        "point_id, operation_id, manifest_ref, manifest_sha256, manifest_format, "
                        "captured_at, verified_at, retain_until, key_ref, stored_bytes, state, "
                        "last_checked_at, revision"
                        ") VALUES ("
                        ":pid, :op_id, :mref, :msha, :mfmt, :cap, :ver, :ret, :kref, :sbytes, "
                        "'verified', :ver, 1)"
                    ),
                    {
                        "pid": point_id,
                        "op_id": op_id,
                        "mref": manifest_ref_for_point(point_id),
                        "msha": backup_result.manifest_sha256,
                        "mfmt": backup_result.manifest_format,
                        "cap": captured_at,
                        "ver": verified_at,
                        "ret": captured_at + self.retention_window_ms,
                        "kref": kms_ref_to_db_ref(kms_key),
                        "sbytes": backup_result.stored_bytes,
                    },
                )
                conn.execute(
                    text(
                        "UPDATE control_backup_state SET "
                        "last_point_id = :pid, "
                        "protected_admin_snapshot_ref = :afp, "
                        "protected_inventory_manifest_ref = :ifp, "
                        "protected_config_revision = :crev, "
                        "protected_source_generation = :sgen, "
                        "protection_state = 'healthy', "
                        "last_checked_at = :ver, "
                        "last_attempt_at = :ver, "
                        "dirty_since = NULL, "
                        "consecutive_failures = 0, "
                        "last_error_code = NULL, "
                        "revision = revision + 1 WHERE id = 1"
                    ),
                    {
                        "pid": point_id,
                        "afp": admin_fp,
                        "ifp": inv_fp,
                        "crev": f"rel:{self.release_ref}",
                        "sgen": source_gen,
                        "ver": verified_at,
                    },
                )
                conn.execute(
                    text(
                        "UPDATE control_recovery_operations SET state = 'succeeded', "
                        "result_json = :res, error_code = NULL, updated_at = :now, "
                        "revision = revision + 1 WHERE operation_id = :op_id"
                    ),
                    {"res": result.model_dump_json(), "now": verified_at, "op_id": op_id},
                )
                self._record_audit(
                    conn,
                    operation_id=op_id,
                    actor_ref=f"service:{actor.service}",
                    action="control_backup_verified",
                    now=verified_at,
                    facts={"point_id": point_id, "stored_bytes": backup_result.stored_bytes},
                )
            return OperationOutcome[AdminRecoveryResult](
                operation=command.reference(),
                state=OperationState.SUCCEEDED,
                revision=2,
                observed_at=verified_at,
                result=result,
            )
        finally:
            self._op_lock.release()

    def preview_control_restore(
        self,
        actor: AdminRecoveryAuthority,
        *,
        point_id: str,
    ) -> ControlRestorePreview:
        now = self.clock()
        with self.admin_recovery_engine.connect() as conn:
            self._verify_recovery_actor(conn, actor)
            point = (
                conn.execute(
                    text(
                        "SELECT point_id, state, captured_at, verified_at "
                        "FROM control_recovery_points WHERE point_id = :pid"
                    ),
                    {"pid": point_id},
                )
                .mappings()
                .first()
            )
            if point is None:
                raise AdminRecoveryNotFound("Control recovery point not found.")
            if point["state"] != "verified":
                raise AdminRecoveryDenied("Only verified control recovery points can be restored.")
            source_gen = int(
                conn.execute(
                    text("SELECT source_generation FROM admin_recovery_meta WHERE id = 1")
                ).scalar_one()
            )
        preview_id = str(uuid4())
        exact_hash = compute_control_restore_hash(
            deployment_id=self.deployment_id,
            point_id=point_id,
            source_generation=source_gen,
            preview_id=preview_id,
        )
        preview = ControlRestorePreview(
            preview_id=preview_id,
            point_id=point_id,
            deployment_id=self.deployment_id,
            source_generation=source_gen,
            selected_captured_at=int(point["captured_at"]),
            selected_verified_at=int(point["verified_at"]),
            exact_request_hash=exact_hash,
            created_at=now,
            expires_at=now + PREVIEW_TTL_MS,
        )
        self._previews[preview_id] = preview
        return preview

    def get_preview(self, preview_id: str) -> ControlRestorePreview | None:
        now = self.clock()
        preview = self._previews.get(preview_id)
        if preview is not None and preview.expires_at <= now:
            self._previews.pop(preview_id, None)
            return None
        return preview

    def confirm_control_restore(
        self,
        actor: AdminRecoveryAuthority,
        *,
        point_id: str,
        preview_id: str,
        idempotency_key: str,
        **options: Unpack[ControlConfirmation],
    ) -> OperationOutcome[AdminRecoveryResult]:
        """Restore main admin.sqlite + host_inventory.sqlite into a separate incarnation."""
        validate_keywords(ControlConfirmation, options)
        command = options.get("command", None)
        now = self.clock()
        op_id = options.get("operation_id") or str(uuid4())
        if command is None:
            command = self._control_restore_command(idempotency_key, op_id, point_id, preview_id)

        with self.admin_recovery_engine.connect() as conn:
            self._verify_recovery_actor(conn, actor)
            existing = self._lookup_idempotent(
                conn,
                kind="restore",
                idempotency_key=idempotency_key,
                request_hash=command.request_hash,
            )
            if existing is not None:
                return existing

        preview = self._check_restore_preview(actor, command, point_id, preview_id)

        if not self._op_lock.acquire(blocking=False):
            raise SemanticConflict()
        target_dir: Path | None = None
        try:
            self._consumed_previews.add(preview_id)
            self._previews.pop(preview_id, None)
            with immediate_transaction(self.admin_recovery_engine) as conn:
                self._verify_recovery_actor(conn, actor)
                point = _verified_control_point(conn, point_id)
                meta = (
                    conn.execute(
                        text(
                            "SELECT active_admin_resource_ref, source_generation "
                            "FROM admin_recovery_meta WHERE id = 1"
                        )
                    )
                    .mappings()
                    .one()
                )
                prior_ref = str(meta["active_admin_resource_ref"])
                source_gen = int(meta["source_generation"])
                if source_gen != preview.source_generation:
                    raise AdminRecoveryDenied(
                        "Control source_generation changed since preview; preview again."
                    )
                new_gen = source_gen + 1
                target_ref = f"admin-incarnation-{new_gen}"
                manifest_ref = str(point["manifest_ref"])
                manifest_sha = str(point["manifest_sha256"])

                conn.execute(
                    text(
                        "INSERT INTO control_recovery_operations ("
                        "operation_id, kind, idempotency_key, request_hash, request_json, "
                        "actor_kind, actor_ref, authorization_ref, authorized_at, "
                        "authorization_expires_at, source_generation, state, result_json, "
                        "error_code, created_at, updated_at, revision"
                        ") VALUES ("
                        ":op_id, 'restore', :key, :hash, :req_json, 'admin', :actor, "
                        ":auth_ref, :now, :auth_exp, :src_gen, 'running', NULL, NULL, :now, :now, 1)"
                    ),
                    {
                        "op_id": op_id,
                        "key": idempotency_key,
                        "hash": command.request_hash,
                        "req_json": command.model_dump_json(),
                        "actor": actor.bootstrap_principal_ref,
                        "auth_ref": actor.current_mfa_proof_ref,
                        "now": now,
                        "auth_exp": now + EXECUTION_AUTH_TTL_MS,
                        "src_gen": source_gen,
                    },
                )
                conn.execute(
                    text(
                        "INSERT INTO control_restore_operations ("
                        "operation_id, point_id, target_resource_ref, prior_resource_ref, "
                        "new_registry_generation, phase, validation_ref, started_at, updated_at"
                        ") VALUES ("
                        ":op_id, :pid, :target, :prior, NULL, 'prepared', NULL, :now, :now)"
                    ),
                    {
                        "op_id": op_id,
                        "pid": point_id,
                        "target": target_ref,
                        "prior": prior_ref,
                        "now": now,
                    },
                )

            target_dir = self._create_control_target(target_ref)

            restored_admin_db, restored_inv_db = self.restore_control_files(
                manifest_ref, manifest_sha, point_id, target_dir
            )
            # Validate schemas + integrity, advance control fences, revoke historical sessions,
            # and render historical pending/running operations inert (never replay old jobs!).
            self.verify_staged_databases(restored_admin_db, restored_inv_db)

            reconcile_now = self.clock()
            restored_admin_engine = create_sqlite_engine(restored_admin_db)
            new_reg_gen = _invalidate_restored_sessions(reconcile_now, restored_admin_engine)

            switched_at = self.clock()
            result = AdminRecoveryResult(
                point_id=point_id, phase="restored", receipt_ref=f"op:{op_id}"
            )
            return self._switch_control_store(
                _ControlSwitch(
                    actor=actor,
                    command=command,
                    new_gen=new_gen,
                    new_reg_gen=new_reg_gen,
                    op_id=op_id,
                    point_id=point_id,
                    prior_ref=prior_ref,
                    result=result,
                    switched_at=switched_at,
                    target_ref=target_ref,
                ),
            )
        except AdminRecoveryDenied:
            raise
        except Exception as error:
            if target_dir is not None and target_dir.exists():
                shutil.rmtree(target_dir, ignore_errors=True)
            return self._fail_control_restore(command, error, op_id)
        finally:
            self._op_lock.release()

    def pending_acceptance(self, actor: AdminRecoveryAuthority) -> dict[str, str] | None:
        with self.admin_recovery_engine.connect() as conn:
            self._verify_recovery_actor(conn, actor)
            row = conn.execute(
                text(
                    "SELECT operation_id, phase FROM control_restore_operations WHERE phase IN ('switched','accepted') ORDER BY started_at DESC, rowid DESC LIMIT 1"
                )
            ).first()
            if row and row.phase == "switched":
                return {"operationId": row.operation_id, "phase": row.phase}
            return None

    def accept_control_restore(
        self, actor: AdminRecoveryAuthority, *, operation_id: str
    ) -> dict[str, object]:
        now = self.clock()
        with immediate_transaction(self.admin_recovery_engine) as conn:
            self._verify_recovery_actor(conn, actor)
            row = (
                conn.execute(
                    text("SELECT * FROM control_restore_operations WHERE operation_id = :op_id"),
                    {"op_id": operation_id},
                )
                .mappings()
                .first()
            )
            if row is None:
                raise AdminRecoveryNotFound("Control restore operation not found.")
            if row["phase"] not in {"switched", "accepted"}:
                raise AdminRecoveryDenied("Only a switched control restore can be accepted.")
            if row["phase"] != "accepted":
                conn.execute(
                    text(
                        "UPDATE control_restore_operations SET phase = 'accepted', "
                        "updated_at = :now WHERE operation_id = :op_id"
                    ),
                    {"now": now, "op_id": operation_id},
                )
                self._record_audit(
                    conn,
                    operation_id=operation_id,
                    actor_ref=actor.bootstrap_principal_ref,
                    action="control_restore_accepted",
                    now=now,
                    facts={"point_id": row["point_id"]},
                )
            return {"operationId": operation_id, "phase": "accepted", "updatedAt": now}

    def reconstruct_catalog(
        self, *, actor: AdminRecoveryAuthority | None = None
    ) -> ControlReconstructResult:
        """Reconstruct verified control_recovery_points from off-host manifests (no runnable ops)."""
        if actor is not None:
            with self.admin_recovery_engine.connect() as conn:
                self._verify_recovery_actor(conn, actor)
        actor_ref = actor.bootstrap_principal_ref if actor is not None else "service:admin_recovery"
        manifest_keys = self.backup_engine.transport.list_objects("manifests/")
        imported: list[str] = []
        skipped: list[str] = []
        max_source_gen = 1
        now = self.clock()
        for key in manifest_keys:
            try:
                manifest, _, _, manifest_sha = self.backup_engine.load_manifest(
                    manifest_ref=key,
                    expected_deployment_id=self.deployment_id,
                    expected_scope_kind="control",
                )
            except HostedRecoveryError:
                skipped.append(key)
                continue
            max_source_gen = max(max_source_gen, int(manifest.source_generation))

            with immediate_transaction(self.admin_recovery_engine) as conn:
                exists = conn.execute(
                    text("SELECT 1 FROM control_recovery_points WHERE point_id = :pid"),
                    {"pid": manifest.point_id},
                ).scalar_one_or_none()
                if exists is not None:
                    skipped.append(manifest.point_id)
                    continue
                op_id = str(uuid4())
                result = AdminRecoveryResult(
                    point_id=manifest.point_id,
                    phase="reconciled",
                    receipt_ref=f"reconstruct:{op_id}",
                )
                synth_intent = CommandIntent(
                    deployment_id=self.deployment_id,
                    scope=DeploymentScope(),
                    kind="capture_control",
                    expected_revision=1,
                    access_epoch=1,
                    payload=CaptureControl(
                        capture_policy_ref="policy:reconstructed",
                        expected_checkpoint_revision=1,
                    ),
                )
                synth_cmd = AdminRecoveryCommand(
                    operation_id=op_id,
                    idempotency_key=f"reconstruct-{manifest.point_id}",
                    intent=synth_intent,
                    request_hash=semantic_hash(synth_intent),
                )
                conn.execute(
                    text(
                        "INSERT INTO control_recovery_operations ("
                        "operation_id, kind, idempotency_key, request_hash, request_json, "
                        "actor_kind, actor_ref, authorization_ref, authorized_at, "
                        "authorization_expires_at, source_generation, state, result_json, "
                        "error_code, created_at, updated_at, revision"
                        ") VALUES ("
                        ":op_id, 'backup', :key, :hash, :req_json, 'system', :actor_ref, "
                        "NULL, NULL, NULL, :sgen, 'succeeded', :res, NULL, :now, :now, 1)"
                    ),
                    {
                        "op_id": op_id,
                        "key": synth_cmd.idempotency_key,
                        "hash": synth_cmd.request_hash,
                        "req_json": synth_cmd.model_dump_json(),
                        "actor_ref": actor_ref,
                        "sgen": manifest.source_generation,
                        "res": result.model_dump_json(),
                        "now": now,
                    },
                )
                stored_bytes = sum(
                    c.ciphertext_size
                    for g in (*manifest.databases, *manifest.files)
                    for c in g.chunks
                )
                verified_at = max(now, manifest.captured_at)
                conn.execute(
                    text(
                        "INSERT INTO control_recovery_points ("
                        "point_id, operation_id, manifest_ref, manifest_sha256, manifest_format, "
                        "captured_at, verified_at, retain_until, key_ref, stored_bytes, state, "
                        "last_checked_at, revision"
                        ") VALUES ("
                        ":pid, :op_id, :mref, :msha, :mfmt, :cap, :ver, :ret, :kref, :sbytes, "
                        "'verified', :ver, 1)"
                    ),
                    {
                        "pid": manifest.point_id,
                        "op_id": op_id,
                        "mref": manifest_ref_for_point(manifest.point_id),
                        "msha": manifest_sha,
                        "mfmt": manifest.format_version,
                        "cap": manifest.captured_at,
                        "ver": verified_at,
                        "ret": manifest.captured_at + self.retention_window_ms,
                        "kref": kms_ref_to_db_ref(manifest.key_ref),
                        "sbytes": stored_bytes,
                    },
                )
                self._record_audit(
                    conn,
                    operation_id=op_id,
                    actor_ref=actor_ref,
                    action="control_catalog_reconstructed",
                    now=now,
                    facts={"point_id": manifest.point_id, "manifest_sha256": manifest_sha},
                )
                imported.append(manifest.point_id)
        if max_source_gen > 1:
            with immediate_transaction(self.admin_recovery_engine) as conn:
                conn.execute(
                    text(
                        "UPDATE admin_recovery_meta "
                        "SET source_generation = MAX(source_generation, :sgen), "
                        "revision = revision + 1 WHERE id = 1 AND source_generation < :sgen"
                    ),
                    {"sgen": max_source_gen},
                )
        return ControlReconstructResult(
            scanned_manifests=len(manifest_keys),
            imported_points=imported,
            skipped_points=skipped,
        )

    def observe(
        self, actor: AdminRecoveryAuthority, query: ObservationQuery
    ) -> ObservationPage[AdminRecoveryObservation]:
        if query.scope.kind != "deployment" or query.deployment_id != self.deployment_id:
            raise AdminRecoveryDenied("Admin recovery observation requires deployment scope.")
        limit = min(query.limit, 50)
        with self.admin_recovery_engine.connect() as conn:
            self._verify_recovery_actor(conn, actor)
            total = int(
                conn.execute(
                    text("SELECT COUNT(*) FROM control_recovery_points WHERE state = 'verified'")
                ).scalar_one()
            )
            bs_rev = int(
                conn.execute(
                    text("SELECT revision FROM control_backup_state WHERE id = 1")
                ).scalar_one()
            )
            rows = (
                conn.execute(
                    text(
                        "SELECT point_id, revision, captured_at, verified_at, manifest_sha256 "
                        "FROM control_recovery_points WHERE state = 'verified' "
                        "ORDER BY captured_at DESC, point_id DESC LIMIT :limit"
                    ),
                    {"limit": limit},
                )
                .mappings()
                .all()
            )
        items = tuple(
            AdminRecoveryObservation(
                resource_id=row["point_id"],
                revision=int(row["revision"]),
                freshness=Freshness(
                    state=FreshnessState.KNOWN,
                    as_of=int(row["verified_at"]),
                    source_revision=f"control_recovery:{row['revision']}",
                ),
                captured_at=int(row["captured_at"]),
                verified_at=int(row["verified_at"]),
                manifest_sha256=row["manifest_sha256"],
                eligible=True,
            )
            for row in rows
        )
        return ObservationPage[AdminRecoveryObservation](
            items=items,
            matching_total=total,
            freshness=Freshness(
                state=FreshnessState.KNOWN,
                as_of=self.clock(),
                source_revision=f"control_backup_state:{bs_rev}",
            ),
            continuation=None,
        )

    def original(
        self,
        actor: AdminRecoveryAuthority | ServiceAuthority,
        reference: OperationReference,
    ) -> OperationOutcome[AdminRecoveryResult] | None:
        with self.admin_recovery_engine.connect() as conn:
            if isinstance(actor, AdminRecoveryAuthority):
                self._verify_recovery_actor(conn, actor)
            elif isinstance(actor, ServiceAuthority):
                if actor.deployment_id != self.deployment_id:
                    raise AdminRecoveryDenied("Service actor deployment_id mismatch.")
            else:
                raise AdminRecoveryDenied("Unsupported actor for control recovery lookup.")
            row = (
                conn.execute(
                    text(
                        "SELECT operation_id, kind, idempotency_key, request_hash, request_json, "
                        "state, result_json, error_code, updated_at, revision "
                        "FROM control_recovery_operations WHERE operation_id = :op_id"
                    ),
                    {"op_id": reference.operation_id},
                )
                .mappings()
                .first()
            )
        if row is None:
            return None
        if (
            row["idempotency_key"] != reference.idempotency_key
            or row["request_hash"] != reference.request_hash
        ):
            raise SemanticConflict()
        return self._outcome_from_row(row)

    def _previous_envelope(self, kms_key):
        if self._last_wrapped_dek_b64 is None:
            with self.admin_recovery_engine.connect() as conn:
                prev_mref = conn.execute(
                    text(
                        "SELECT manifest_ref FROM control_recovery_points "
                        "WHERE state = 'verified' ORDER BY captured_at DESC LIMIT 1"
                    )
                ).scalar_one_or_none()
            if prev_mref is not None:
                loaded_dek = self.backup_engine.read_wrapped_dek(
                    manifest_ref=object_key_for_manifest_ref(str(prev_mref)),
                    expected_key_ref=kms_key,
                )
                if loaded_dek is not None:
                    self._last_wrapped_dek_b64 = loaded_dek
                    self._last_wrapped_key_ref = kms_key

    def _control_restore_command(self, idempotency_key, op_id, point_id, preview_id):
        intent = CommandIntent(
            deployment_id=self.deployment_id,
            scope=DeploymentScope(),
            kind="confirm_control_restore",
            expected_revision=1,
            access_epoch=1,
            payload=ConfirmControlRestore(
                point_id=point_id,
                preview_id=preview_id,
                confirmation_id=preview_id,
            ),
        )
        command = AdminRecoveryCommand(
            operation_id=op_id,
            idempotency_key=idempotency_key,
            intent=intent,
            request_hash=semantic_hash(intent),
        )
        return command

    def _check_restore_preview(self, actor, command, point_id, preview_id):
        preview = self.get_preview(preview_id)
        if preview is None or preview_id in self._consumed_previews:
            raise AdminRecoveryDenied(
                "Control restore preview is missing, expired, or already used."
            )
        if preview.point_id != point_id:
            raise AdminRecoveryDenied("Control restore point_id does not match preview.")
        if actor.confirmed_request_hash not in {preview.exact_request_hash, command.request_hash}:
            raise AdminRecoveryDenied("Admin recovery confirmation hash mismatch.")
        return preview

    def _create_control_target(self, target_ref):
        target_dir = (self.control_root / target_ref).resolve()
        target_dir.relative_to(self.control_root.resolve())
        if target_dir.exists():
            raise RecoveryIntegrityError("Control restore target directory already exists.")
        target_dir.mkdir(mode=0o700, parents=False)
        return target_dir

    def latest_verified_control_point(self):
        with self.admin_recovery_engine.connect() as db:
            return (
                db.execute(
                    text(
                        "SELECT p.* FROM control_backup_state b "
                        "JOIN control_recovery_points p ON p.point_id = b.last_point_id "
                        "WHERE b.id = 1 AND b.protection_state = 'healthy' "
                        "AND p.state = 'verified' AND p.verified_at >= p.captured_at"
                    )
                )
                .mappings()
                .one_or_none()
            )

    def _control_point_covers(self, point, predicate) -> bool:
        if point["retain_until"] <= self.clock():
            return False
        with TemporaryDirectory(dir=self.scratch_root) as path:
            files = self.restore_control_files(
                point["manifest_ref"],
                point["manifest_sha256"],
                point["point_id"],
                Path(path),
            )
            self.verify_staged_databases(*files)
            return bool(predicate(*files))

    def _capture_control_for_operation(self, operation_id: str) -> None:
        with self.admin_recovery_engine.connect() as db:
            revision = db.scalar(text("SELECT revision FROM control_backup_state WHERE id = 1"))
            if db.scalar(
                text(
                    "SELECT 1 FROM control_recovery_operations "
                    "WHERE state IN ('running', 'unknown')"
                )
            ):
                raise RuntimeError("Control recovery operation already in flight.")
            count = db.scalar(
                text(
                    "SELECT count(*) FROM control_recovery_operations "
                    "WHERE kind = 'backup' AND state = 'failed'"
                )
            )
        scope = DeploymentScope()
        actor = ServiceAuthority(
            deployment_id=self.deployment_id,
            scope=scope,
            service="admin_backup",
            authenticated_channel_ref="internal:provision",
        )
        intent = CommandIntent(
            deployment_id=self.deployment_id,
            scope=scope,
            kind="capture_control",
            expected_revision=revision,
            access_epoch=1,
            payload=CaptureControl(
                capture_policy_ref="provision-v1",
                expected_checkpoint_revision=revision,
            ),
        )
        identifier = str(uuid5(UUID(operation_id), f"capture_control:{revision}:{count}"))
        self.execute(
            actor,
            AdminRecoveryCommand(
                operation_id=identifier,
                idempotency_key="provision:" + identifier,
                intent=intent,
                request_hash=semantic_hash(intent),
            ),
        )

    def ensure_verified_control_point(
        self,
        operation_id: str,
        predicate: Callable[[Path, Path], bool],
        *,
        create: bool = True,
        before_capture: Callable[[], None] | None = None,
    ):
        """Return a fresh, verified control recovery point satisfying predicate, capturing if needed."""
        point = self.latest_verified_control_point()
        if point and self._control_point_covers(point, predicate):
            return point
        if not create:
            return None
        if before_capture is not None:
            before_capture()
        self._capture_control_for_operation(operation_id)
        point = self.latest_verified_control_point()
        if not point or not self._control_point_covers(point, predicate):
            return None
        return point

    def restore_control_files(self, manifest_ref, manifest_sha, point_id, target_dir):
        self.backup_engine.restore_point(
            manifest_ref=object_key_for_manifest_ref(manifest_ref),
            expected_deployment_id=self.deployment_id,
            expected_scope_kind="control",
            expected_point_id=point_id,
            expected_manifest_sha256=manifest_sha,
            destination_dir=target_dir,
        )

        restored_admin_db = target_dir / "admin.sqlite"
        restored_inv_db = target_dir / "host_inventory.sqlite"
        return restored_admin_db, restored_inv_db

    def verify_staged_databases(self, restored_admin_db, restored_inv_db):
        for db_file, store in (
            (restored_admin_db, HostedStore.ADMIN),
            (restored_inv_db, HostedStore.HOST_INVENTORY),
        ):
            chk = sqlite3.connect(db_file.as_uri() + "?mode=ro", uri=True)
            try:
                if chk.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                    raise RecoveryIntegrityError(f"Restored {db_file.name} failed integrity_check.")
            finally:
                chk.close()
            eng = create_sqlite_engine(db_file)
            try:
                with eng.connect() as c:
                    validate_schema(c, store, application_directory=self.application_directory)
            finally:
                eng.dispose()

    def _switch_control_store(self, context: _ControlSwitch):
        # Build the response before committing so validation cannot trigger staging cleanup after the switch.
        outcome = OperationOutcome[AdminRecoveryResult](
            operation=context.command.reference(),
            state=OperationState.SUCCEEDED,
            revision=2,
            observed_at=context.switched_at,
            result=context.result,
        )
        with immediate_transaction(self.admin_recovery_engine) as conn:
            conn.execute(
                text(
                    "UPDATE admin_recovery_meta SET "
                    "active_admin_resource_ref = :target, "
                    "source_generation = :new_gen, revision = revision + 1 WHERE id = 1"
                ),
                {"target": context.target_ref, "new_gen": context.new_gen},
            )
            conn.execute(
                text(
                    "UPDATE control_restore_operations SET phase = 'switched', "
                    "new_registry_generation = :rgen, validation_ref = :vref, "
                    "updated_at = :now WHERE operation_id = :op_id"
                ),
                {
                    "rgen": context.new_reg_gen,
                    "vref": f"integrity:{context.op_id}",
                    "now": context.switched_at,
                    "op_id": context.op_id,
                },
            )
            conn.execute(
                text(
                    "UPDATE control_recovery_operations SET state = 'succeeded', "
                    "result_json = :res, error_code = NULL, updated_at = :now, "
                    "revision = revision + 1 WHERE operation_id = :op_id"
                ),
                {
                    "res": context.result.model_dump_json(),
                    "now": context.switched_at,
                    "op_id": context.op_id,
                },
            )
            self._record_audit(
                conn,
                operation_id=context.op_id,
                actor_ref=context.actor.bootstrap_principal_ref,
                action="control_restore_switched",
                now=context.switched_at,
                facts={
                    "point_id": context.point_id,
                    "target_ref": context.target_ref,
                    "prior_ref": context.prior_ref,
                    "new_registry_generation": context.new_reg_gen,
                },
            )
        return outcome

    def _fail_control_restore(self, command, error, op_id):
        err_code = (
            error.code if isinstance(error, HostedRecoveryError) else "control_restore_failed"
        )
        failed_at = self.clock()
        with immediate_transaction(self.admin_recovery_engine) as conn:
            conn.execute(
                text(
                    "UPDATE control_restore_operations SET phase = 'needs_attention', "
                    "updated_at = :now WHERE operation_id = :op_id AND phase != 'switched'"
                ),
                {"now": failed_at, "op_id": op_id},
            )
            conn.execute(
                text(
                    "UPDATE control_recovery_operations SET state = 'failed', "
                    "error_code = :err, updated_at = :now, revision = revision + 1 "
                    "WHERE operation_id = :op_id AND state NOT IN ('succeeded', 'failed')"
                ),
                {"err": err_code, "now": failed_at, "op_id": op_id},
            )
        return OperationOutcome[AdminRecoveryResult](
            operation=command.reference(),
            state=OperationState.FAILED,
            revision=2,
            observed_at=failed_at,
            result=None,
            error_code=err_code,
        )


def reconstruct_on_clean_host(
    *, clock: Callable[[], int], **options: Unpack[ReconstructionInputs]
) -> tuple[AdminControlRecoveryService, ControlReconstructResult, str]:
    """Initialize a fresh admin-recovery.sqlite incarnation and reconstruct verified points (whole-host loss)."""
    validate_keywords(ReconstructionInputs, options)
    admin_recovery_db_path = options["admin_recovery_db_path"]
    bootstrap_authority_path = options["bootstrap_authority_path"]
    kms_key_ref = options["kms_key_ref"]
    application_directory = options["application_directory"]
    authority, authority_ref = load_bootstrap_authority(bootstrap_authority_path)
    validate_kms_key_ref(kms_key_ref)
    admin_recovery_db_path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    initialize_store(
        HostedStore.ADMIN_RECOVERY,
        admin_recovery_db_path,
        application_directory=application_directory,
    )
    engine = create_sqlite_engine(admin_recovery_db_path)
    incarnation_id = str(uuid4())
    now = clock()
    with immediate_transaction(engine) as conn:
        conn.execute(
            text(
                "INSERT INTO admin_recovery_meta ("
                "id, deployment_id, incarnation_id, recovery_authority_ref, source_generation, "
                "active_admin_resource_ref, encryption_key_ref, namespace_prefix, created_at, revision"
                ") VALUES ("
                "1, :dep, :inc, :aref, 1, 'admin-incarnation-1', :kref, :prefix, :now, 1)"
            ),
            {
                "dep": authority.deployment_id,
                "inc": incarnation_id,
                "aref": authority_ref,
                "kref": kms_ref_to_db_ref(kms_key_ref),
                "prefix": f"deployments/{authority.deployment_id}/control/",
                "now": now,
            },
        )
        conn.execute(
            text(
                "INSERT INTO control_backup_state ("
                "id, last_point_id, protected_admin_snapshot_ref, "
                "protected_inventory_manifest_ref, protected_config_revision, "
                "protected_source_generation, protection_state, last_checked_at, "
                "last_attempt_at, dirty_since, consecutive_failures, last_error_code, revision"
                ") VALUES (1, NULL, NULL, NULL, NULL, NULL, 'unknown', :now, NULL, NULL, 0, NULL, 1)"
            ),
            {"now": now},
        )

    service = AdminControlRecoveryService(
        admin_recovery_engine=engine,
        backup_engine=options["backup_engine"],
        bootstrap_authority_path=bootstrap_authority_path,
        control_root=options["control_root"],
        scratch_root=options["scratch_root"],
        deployment_id=authority.deployment_id,
        release_ref=options["release_ref"],
        admin_schema_revision=options["admin_schema_revision"],
        inventory_schema_revision=options["inventory_schema_revision"],
        application_directory=application_directory,
        clock=clock,
    )
    reconstructed = service.reconstruct_catalog()
    return service, reconstructed, incarnation_id


def build_bootstrap_recovery_authenticator(
    *,
    bootstrap_authority_path: Path,
    verify_firebase_token: Callable[[str], dict[str, object]],
    expected_origin: str,
    clock: Callable[[], int],
):
    """Production D5 authenticate_recovery adapter independent of main admin.sqlite (#22)."""
    from app.modules.hosted_access.application.managed_provider import ProviderDenied

    def authenticate_recovery(
        request, write: bool, confirmed_request_hash: str | None
    ) -> AdminRecoveryAuthority:
        if write and request.headers.get("origin") != expected_origin:
            raise ProviderDenied()
        if write and not request.headers.get("x-csrf-token"):
            raise ProviderDenied()
        auth_header = request.headers.get("authorization", "")
        if not auth_header.startswith("Bearer "):
            raise ProviderDenied()
        token = auth_header.removeprefix("Bearer ").strip()
        if not token:
            raise ProviderDenied()
        claims = verify_firebase_token(token)
        issuer = str(claims.get("iss") or "")
        subject = str(claims.get("sub") or "")
        raw_mfa = claims.get("mfa_verified_at")
        mfa_verified_at = (
            raw_mfa if isinstance(raw_mfa, int) and not isinstance(raw_mfa, bool) else None
        )
        revoked = bool(claims.get("revoked"))
        if revoked or mfa_verified_at is None:
            raise ProviderDenied()
        authority, _authority_ref = load_bootstrap_authority(bootstrap_authority_path)
        principal = authority.verify_identity(
            issuer=issuer, subject=subject, mfa_verified_at=mfa_verified_at
        )
        return AdminRecoveryAuthority(
            deployment_id=authority.deployment_id,
            bootstrap_principal_ref=principal.principal_ref,
            current_mfa_proof_ref=f"mfa:{principal.subject}",
            step_up_at=mfa_verified_at,
            confirmed_request_hash=confirmed_request_hash or ("0" * 64),
        )

    return authenticate_recovery


def create_admin_recovery_app(
    recovery: AdminControlRecoveryService,
    *,
    authenticate_recovery,
):
    """Standalone Admin recovery-mode ASGI app that boots without opening admin.sqlite (#22)."""
    from fastapi import FastAPI, HTTPException
    from fastapi import Request as FastAPIRequest

    from app.modules.hosted_admin.api.recovery_router import build_admin_recovery_router
    from app.platform.hosted_security_headers import API_SECURITY_HEADERS

    max_recovery_body_bytes = 64 * 1024

    async def _read_body(request: FastAPIRequest) -> dict[str, object]:
        chunks: list[bytes] = []
        total = 0
        async for chunk in request.stream():
            total += len(chunk)
            if total > max_recovery_body_bytes:
                raise HTTPException(status_code=413, detail="Request body too large.")
            chunks.append(chunk)
        if not chunks:
            return {}
        try:
            raw = json.loads(b"".join(chunks).decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise HTTPException(status_code=400, detail="Malformed JSON body.") from error
        return raw if isinstance(raw, dict) else {}

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def _security_headers_middleware(request: FastAPIRequest, call_next):
        response = await call_next(request)
        for header_name, header_val in API_SECURITY_HEADERS.items():
            response.headers.setdefault(header_name, header_val)
        return response

    app.include_router(
        build_admin_recovery_router(
            recovery,
            authenticate_recovery=authenticate_recovery,
            read_body=_read_body,
        )
    )
    return app


def build_host_loss_cli_parser() -> argparse.ArgumentParser:
    """Restricted platform control-plane host-loss recovery CLI (never customer workspace restore)."""
    parser = argparse.ArgumentParser(
        description="Restricted Admin control-plane host-loss reconstruction CLI (H05.6)."
    )
    parser.add_argument("--admin-recovery-db", type=Path, required=True)
    parser.add_argument("--bootstrap-authority", type=Path, required=True)
    parser.add_argument("--control-root", type=Path, required=True)
    parser.add_argument("--scratch-root", type=Path, required=True)
    parser.add_argument("--backup-proxy-socket", type=Path, required=True)
    parser.add_argument("--backup-proxy-uid", type=int, required=True)
    parser.add_argument("--kms-key-ref", required=True)
    parser.add_argument("--release-ref", default="rel-hosted-mvp")
    parser.add_argument("--admin-schema-revision", default="admin_0001_initial")
    parser.add_argument("--inventory-schema-revision", default="host_inventory_0001_initial")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Execute restricted whole-host Admin control-plane reconstruction CLI (#37a)."""
    from time import time_ns

    from app.modules.host_agent.infrastructure.backup_proxy import UnixBackupProxyClient
    from app.platform.config import application_root

    args = build_host_loss_cli_parser().parse_args(argv)
    transport = UnixBackupProxyClient(
        args.backup_proxy_socket,
        expected_proxy_uid=args.backup_proxy_uid,
    )
    engine = ChunkedAeadBackupEngine(transport)
    _, result, incarnation_id = reconstruct_on_clean_host(
        admin_recovery_db_path=args.admin_recovery_db,
        bootstrap_authority_path=args.bootstrap_authority,
        control_root=args.control_root,
        scratch_root=args.scratch_root,
        backup_engine=engine,
        kms_key_ref=args.kms_key_ref,
        release_ref=args.release_ref,
        admin_schema_revision=args.admin_schema_revision,
        inventory_schema_revision=args.inventory_schema_revision,
        application_directory=application_root(),
        clock=lambda: time_ns() // 1_000_000,
    )
    print(
        json.dumps(
            {
                "incarnationId": incarnation_id,
                "scannedManifests": result.scanned_manifests,
                "importedPoints": len(result.imported_points),
                "skippedPoints": len(result.skipped_points),
            },
            sort_keys=True,
        )
    )
    return 0


def _fence_restored_provisioning(db, now):
    """An old registry cannot authorize new effects in the restored incarnation."""
    db.execute(
        text("""INSERT INTO admin_audit
        (audit_id,actor_ref,action,recorded_at,safe_facts_json)
        VALUES (:id,'system:recovery','provisioning_restore_hold',:now,'{}')"""),
        dict(id=str(uuid4()), now=now),
    )
    db.execute(text("UPDATE admission_attempts SET state='closed' WHERE state='open'"))
    db.execute(
        text("""UPDATE provisioning_jobs SET state='needs_attention',
        last_reason='control_restore_hold',lease_owner=NULL,lease_until=NULL,
        next_due_at=NULL,fence=fence+1,revision=revision+1
        WHERE state NOT IN ('failed','succeeded') OR (state='succeeded' AND EXISTS (
        SELECT 1 FROM operators p WHERE p.operator_id=provisioning_jobs.operator_id
        AND p.setup_state='ready_for_claim'))""")
    )
    db.execute(
        text("""UPDATE invitation_outbox SET claim_phase='attention',revision=revision+1
        WHERE claim_phase IN ('reserved','dispatching','unknown','bound','committed')""")
    )
    db.execute(
        text("""UPDATE invitations SET state='revoked',revision=revision+1
        WHERE state IN ('pending_delivery','sent') AND invitation_id IN
        (SELECT invitation_id FROM invitation_outbox)""")
    )


def _invalidate_restored_sessions(reconcile_now, restored_admin_engine):
    try:
        with immediate_transaction(restored_admin_engine) as aconn:
            aconn.execute(
                text(
                    "UPDATE main.control_meta SET "
                    "registry_generation = registry_generation + 1 WHERE id = 1"
                )
            )
            aconn.execute(
                text("UPDATE main.admin_sessions SET revoked_at = :now WHERE revoked_at IS NULL"),
                {"now": reconcile_now},
            )
            aconn.execute(
                text(
                    "UPDATE main.managed_identity_sessions SET revoked_at = :now, "
                    "revision = revision + 1 WHERE revoked_at IS NULL"
                ),
                {"now": reconcile_now},
            )
            aconn.execute(
                text(
                    "UPDATE main.operations SET state = 'unknown', "
                    "error_code = 'historical_after_control_restore', "
                    "updated_at = :now, revision = revision + 1 "
                    "WHERE state IN ('pending', 'running')"
                ),
                {"now": reconcile_now},
            )
            # Also invalidate in-flight handoffs, login attempts, continuations,
            # and pending identity commands captured in the backup (#25).
            existing_tables = {
                row[0]
                for row in aconn.execute(
                    text("SELECT name FROM main.sqlite_master WHERE type = 'table'")
                ).fetchall()
            }
            if "provisioning_jobs" in existing_tables:
                _fence_restored_provisioning(aconn, reconcile_now)
            if "login_handoffs" in existing_tables:
                aconn.execute(
                    text(
                        "UPDATE main.login_handoffs SET state = 'expired' "
                        "WHERE state NOT IN ('redeemed', 'expired')"
                    )
                )
            if "login_attempts" in existing_tables:
                aconn.execute(
                    text(
                        "UPDATE main.login_attempts SET state = 'expired' "
                        "WHERE state NOT IN ('completed', 'failed', 'superseded', 'expired')"
                    )
                )
            if "email_continuations" in existing_tables:
                aconn.execute(
                    text(
                        "UPDATE main.email_continuations SET state = 'expired' "
                        "WHERE state NOT IN ('completed', 'rejected', 'expired')"
                    )
                )
            if "identity_commands" in existing_tables:
                aconn.execute(
                    text(
                        "UPDATE main.identity_commands SET state = 'unknown' "
                        "WHERE state IN ('pending', 'running')"
                    )
                )
            new_reg_gen = int(
                aconn.execute(
                    text("SELECT registry_generation FROM main.control_meta WHERE id = 1")
                ).scalar_one()
            )
    finally:
        restored_admin_engine.dispose()
    return new_reg_gen


if __name__ == "__main__":
    raise SystemExit(main())


def _verified_control_point(conn, point_id):
    point = (
        conn.execute(
            text(
                "SELECT point_id, manifest_ref, manifest_sha256, state "
                "FROM control_recovery_points WHERE point_id = :pid"
            ),
            {"pid": point_id},
        )
        .mappings()
        .first()
    )
    if point is None or point["state"] != "verified":
        raise AdminRecoveryDenied("Selected control recovery point is unavailable.")
    return point
