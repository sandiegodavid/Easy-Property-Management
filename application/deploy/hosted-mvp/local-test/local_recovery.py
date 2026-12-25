"""Local filesystem-backed HostedWorkspaceRecoveryService and step-up helper.

Runs the real production `HostedWorkspaceRecoveryService` against a local directory
object store (`LocalDirectoryObjectStore`) and local AES KMS provider (`LocalAesKmsProvider`)
so local Docker tests can exercise backup capture, catalog reconstruction, restore preview,
step-up verification, restore execution, and workspace acceptance without Cloudflare R2 or KMS.
"""

from __future__ import annotations

import base64
from dataclasses import dataclass, replace
from hashlib import sha256
import json
import logging
import os
from pathlib import Path
from typing import Any, TypedDict, Unpack
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from sqlalchemy import text

from app.modules.portfolio.infrastructure.directory_reader import active_unit_count
from app.modules.host_agent.infrastructure.backup_proxy import (
    BackupProxyHandler,
    CallerPrincipal,
)
from app.modules.hosted_access.application.identity_evidence import (
    IdentityBinding,
    ManagedObservation,
    RecentAuthGrant,
)
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.source_sessions import digest
from app.modules.hosted_access.infrastructure.usage_accounting import UsageSnapshot
from app.modules.hosted_recovery.domain.models import ObjectMetadata
from app.modules.hosted_recovery.infrastructure.alerting import DeduplicatingAlertEmitter
from app.modules.hosted_recovery.infrastructure.engine import ChunkedAeadBackupEngine
from app.modules.hosted_recovery.infrastructure.kms_provider import LocalAesKmsProvider
from app.modules.hosted_recovery.infrastructure.r2_store import LocalDirectoryObjectStore
from app.modules.workspace.application.recovery_contracts import (
    Capture,
    WorkspaceRecoveryCommand,
)
from app.modules.workspace.infrastructure.hosted_recovery import (
    HostedWorkspaceRecoveryService,
    kms_ref_to_db_ref,
)
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.reads import Freshness, FreshnessState
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.ui_states import Protection, Section
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction

from common import DEPLOYMENT_ID, OPERATOR_ID, WORKSPACE_ID, now_ms

logger = logging.getLogger(__name__)

LOCAL_KMS_KEY = (
    "projects/epm-local/locations/us-west1/keyRings/epm-local/"
    "cryptoKeys/operator-backup/cryptoKeyVersions/1"
)
LOCAL_BUSINESS_SCHEMA = "20260401_0001"
LOCAL_ACCESS_SCHEMA = "access_0001_initial"
LOCAL_CENTRAL_KEY_ID = "local-central-key-1"
KEK_BYTES = 32


@dataclass(frozen=True)
class StepUpContext:
    access_engine: object
    rec_engine: object
    binding: IdentityBinding
    central_signer: IdentitySigner


class _LocalDirectTransport:
    """In-process backup transport delegating to `BackupProxyHandler` over local disk."""

    def __init__(self, handler: BackupProxyHandler, uid: int) -> None:
        self._handler = handler
        self._uid = uid

    def _call(self, header: dict[str, object], body: bytes = b""):
        return self._handler.dispatch(self._uid, {"version": 1, **header}, body)

    def put_object(self, relative_key: str, data: bytes) -> ObjectMetadata:
        resp, _ = self._call({"op": "put_object", "key": relative_key}, data)
        return ObjectMetadata.model_validate(resp["meta"])

    def head_object(self, relative_key: str) -> ObjectMetadata:
        resp, _ = self._call({"op": "head_object", "key": relative_key})
        return ObjectMetadata.model_validate(resp["meta"])

    def get_object(self, relative_key: str) -> tuple[bytes, ObjectMetadata]:
        resp, body = self._call({"op": "get_object", "key": relative_key})
        return body, ObjectMetadata.model_validate(resp["meta"])

    def delete_object(self, relative_key: str) -> None:
        self._call({"op": "delete_object", "key": relative_key})

    def list_objects_page(
        self, subprefix: str = "", *, max_keys: int = 1000, continuation_token: str | None = None
    ) -> tuple[list[str], str | None]:
        req: dict[str, object] = {
            "op": "list_objects",
            "subprefix": subprefix,
            "max_keys": max_keys,
        }
        if continuation_token is not None:
            req["continuation_token"] = continuation_token
        resp, body = self._call(req)
        keys = json.loads(body.decode("utf-8"))["keys"] if body else resp["keys"]
        return list(keys), resp.get("next_token")

    def list_objects(self, subprefix: str = "", *, max_keys: int = 1000) -> list[str]:
        keys, _ = self.list_objects_page(subprefix, max_keys=max_keys)
        return keys

    def kms_wrap(self, key_ref: str, plaintext_dek: bytes, *, aad: bytes) -> bytes:
        _, body = self._call(
            {
                "op": "kms_wrap",
                "key_ref": key_ref,
                "aad_b64": base64.b64encode(aad).decode("ascii"),
            },
            plaintext_dek,
        )
        return body

    def kms_unwrap(self, key_ref: str, wrapped_dek: bytes, *, aad: bytes) -> bytes:
        _, body = self._call(
            {
                "op": "kms_unwrap",
                "key_ref": key_ref,
                "aad_b64": base64.b64encode(aad).decode("ascii"),
            },
            wrapped_dek,
        )
        return body


def _load_or_create_kek(kek_path: Path) -> bytes:
    if kek_path.is_file():
        raw = kek_path.read_bytes()
        if len(raw) == KEK_BYTES:
            return raw
    kek = sha256(f"epm-local-test-kek:{DEPLOYMENT_ID}:{OPERATOR_ID}".encode()).digest()
    kek_path.parent.mkdir(parents=True, exist_ok=True)
    kek_path.write_bytes(kek)
    os.chmod(kek_path, 0o600)
    return kek


def _ensure_recovery_database(
    recovery_db_path: Path, application_dir: Path, active_business_ref: str
) -> None:
    recovery_db_path.parent.mkdir(parents=True, exist_ok=True)
    os.chmod(recovery_db_path.parent, 0o700)
    if not recovery_db_path.exists():
        initialize_store(
            HostedStore.RECOVERY,
            recovery_db_path,
            application_directory=application_dir,
        )
    engine = create_sqlite_engine(recovery_db_path)
    try:
        with immediate_transaction(engine) as conn:
            meta = conn.execute(text("SELECT id FROM recovery_meta WHERE id = 1")).first()
            if meta is None:
                conn.execute(
                    text(
                        "INSERT INTO recovery_meta ("
                        "id, workspace_id, deployment_ref, source_generation, restore_generation, "
                        "active_business_ref, encryption_key_ref, namespace_prefix, revision"
                        ") VALUES ("
                        "1, :ws, :dep, 1, 1, :active_ref, :key_ref, :prefix, 1)"
                    ),
                    {
                        "ws": WORKSPACE_ID,
                        "dep": f"dep:{DEPLOYMENT_ID}",
                        "active_ref": active_business_ref,
                        "key_ref": kms_ref_to_db_ref(LOCAL_KMS_KEY),
                        "prefix": f"deployments/{DEPLOYMENT_ID}/operators/{OPERATOR_ID}/",
                    },
                )
            state = conn.execute(text("SELECT id FROM backup_state WHERE id = 1")).first()
            if state is None:
                conn.execute(
                    text(
                        "INSERT INTO backup_state ("
                        "id, last_point_id, protected_business_revision, "
                        "protected_files_generation, protected_source_generation, "
                        "protection_state, dirty_since, last_checked_at, "
                        "last_backup_attempt_at, consecutive_failures, last_error_code, revision"
                        ") VALUES ("
                        "1, NULL, NULL, NULL, NULL, 'unknown', NULL, NULL, NULL, 0, NULL, 1)"
                    )
                )
    finally:
        engine.dispose()


class RecoveryInputs(TypedDict, total=False):
    assignment: Any
    backup_root: Path


def build_local_recovery_service(
    *,
    control_root: Path,
    workspace_root: Path,
    scratch_root: Path,
    access_engine,
    application_dir: Path,
    **options: Unpack[RecoveryInputs],
) -> tuple[HostedWorkspaceRecoveryService, object]:
    """Initialize local `recovery.sqlite` and build a real `HostedWorkspaceRecoveryService`."""
    assignment = options.get("assignment")
    backup_root = options.get("backup_root")
    recovery_db_path = control_root / "recovery.sqlite"
    active_ref = workspace_root.name
    if assignment is None:
        _ensure_recovery_database(recovery_db_path, application_dir, active_ref)
    elif not recovery_db_path.is_file() or not backup_root or backup_root == control_root:
        raise ValueError("Separate recovery volume required")
    deployment = assignment.deployment_id if assignment else DEPLOYMENT_ID
    operator = assignment.operator_id if assignment else OPERATOR_ID
    workspace = assignment.workspace_id if assignment else WORKSPACE_ID
    rec_engine = create_sqlite_engine(recovery_db_path)

    r2_root = (backup_root or control_root) / "local-r2"
    r2_root.mkdir(parents=True, exist_ok=True)
    if assignment:
        key_path = control_root / "protection.key"
        if not key_path.exists() and not any(r2_root.iterdir()):
            tmp_path = key_path.with_name(f".{key_path.name}.{os.getpid()}.tmp")
            fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            try:
                with os.fdopen(fd, "wb") as f:
                    f.write(os.urandom(KEK_BYTES))
                    f.flush()
                    os.fsync(f.fileno())
                os.replace(tmp_path, key_path)
            except BaseException:
                tmp_path.unlink(missing_ok=True)
                raise
        kek = key_path.read_bytes()
        if len(kek) != KEK_BYTES:
            raise ValueError("Invalid local protection key length")
    else:
        kek = _load_or_create_kek(control_root / "local-test-kek.bin")
    store = LocalDirectoryObjectStore(r2_root)
    kms = LocalAesKmsProvider({LOCAL_KMS_KEY: kek})
    uid = os.geteuid()
    principal = CallerPrincipal(
        uid=uid,
        scope_kind="operator",
        deployment_id=deployment,
        operator_id=operator,
        workspace_id=workspace,
        namespace_prefix=f"deployments/{deployment}/operators/{operator}/",
        allowed_key_refs=frozenset({LOCAL_KMS_KEY}),
    )
    handler = BackupProxyHandler(object_store=store, kms=kms, peer_resolver=lambda _: principal)
    transport = _LocalDirectTransport(handler, uid)
    backup_engine = ChunkedAeadBackupEngine(transport, chunk_size=65536)

    service = HostedWorkspaceRecoveryService(
        unit_counter=active_unit_count,
        recovery_engine=rec_engine,
        access_engine=access_engine,
        backup_engine=backup_engine,
        operator_id=operator,
        workspace_id=workspace,
        deployment_id=deployment,
        workspace_root=workspace_root.parent,
        scratch_root=scratch_root,
        release_ref=assignment.release_id if assignment else "local-test",
        business_schema_revision=LOCAL_BUSINESS_SCHEMA,
        access_schema_revision=LOCAL_ACCESS_SCHEMA,
        clock=now_ms,
        alert_emitter=DeduplicatingAlertEmitter([]),
        summary_signer_key=Ed25519PrivateKey.generate(),
        summary_key_id="local-summary-key-1",
        summary_publisher=None,
    )
    return service, rec_engine


def _recreate_empty_recovery_db(rec_engine, application_dir: Path, active_ref: str) -> int:
    with rec_engine.connect() as conn:
        prior_count = int(conn.execute(text("SELECT COUNT(*) FROM recovery_points")).scalar_one())
    db_path = Path(str(rec_engine.url.database))
    rec_engine.dispose()
    for suffix in ("", "-wal", "-shm"):
        candidate = Path(f"{db_path}{suffix}")
        if candidate.exists():
            candidate.unlink()
    _ensure_recovery_database(db_path, application_dir, active_ref)
    return prior_count


def capture_local_backup(
    service: HostedWorkspaceRecoveryService,
    rec_engine,
    payload: dict[str, Any],
    *,
    application_dir: Path | None = None,
    active_ref: str = "workspace",
) -> dict[str, Any]:
    """Capture a real backup point, insert an incompatible-schema point, or clear local catalog."""
    if payload.get("clearCatalog") is True:
        app_dir = application_dir or Path(os.environ.get("EPM_APPLICATION_DIR", "/opt/epm/app"))
        deleted = _recreate_empty_recovery_db(rec_engine, app_dir, active_ref)
        return {"action": "clear_catalog", "deletedPoints": deleted}

    scope = WorkspaceScope(operator_id=OPERATOR_ID, workspace_id=WORKSPACE_ID)
    actor = ServiceAuthority(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        service="operator_backup",
        authenticated_channel_ref="local:test-harness",
    )
    if payload.get("incompatibleSchema") is True or payload.get("force") is True:
        with immediate_transaction(rec_engine) as conn:
            conn.execute(
                text(
                    "UPDATE backup_state SET protected_business_revision = 'dirty:' || revision "
                    "WHERE id = 1 AND last_point_id IS NOT NULL"
                )
            )
    with rec_engine.connect() as conn:
        rev = int(
            conn.execute(text("SELECT revision FROM recovery_meta WHERE id = 1")).scalar_one()
        )
    key = f"local-capture-{uuid4()}"
    intent = CommandIntent(
        deployment_id=DEPLOYMENT_ID,
        scope=scope,
        kind="capture",
        expected_revision=rev,
        access_epoch=1,
        payload=Capture(capture_policy_ref="policy:local-test", expected_checkpoint_revision=rev),
    )
    command = WorkspaceRecoveryCommand(
        operation_id=str(uuid4()),
        idempotency_key=key,
        intent=intent,
        request_hash=semantic_hash(intent),
    )
    original_schema = service.business_schema_revision
    incompat = payload.get("incompatibleSchema") is True
    if incompat:
        service.business_schema_revision = "99999999_9999"
    try:
        outcome = service.execute(actor, command)
    finally:
        service.business_schema_revision = original_schema
    point_id = getattr(outcome, "point_id", None)
    if point_id is None:
        with rec_engine.connect() as conn:
            point_id = conn.execute(
                text("SELECT point_id FROM recovery_points WHERE operation_id = :op_id LIMIT 1"),
                {"op_id": command.operation_id},
            ).scalar_one_or_none()
    if incompat and point_id is not None:
        return {
            "action": "insert_incompatible_point",
            "pointId": str(point_id),
            "schemaRevision": "99999999_9999",
        }
    return {
        "action": "capture",
        "state": str(outcome.state),
        "pointId": str(point_id) if point_id is not None else None,
    }


def read_active_business_ref(rec_engine, default: str = "workspace") -> str:
    """Return `recovery_meta.active_business_ref` or `default` if unavailable."""
    with rec_engine.connect() as conn:
        value = conn.execute(
            text("SELECT active_business_ref FROM recovery_meta WHERE id = 1")
        ).scalar_one_or_none()
    return str(value) if value else default


def read_catalog_summary(rec_engine) -> dict[str, Any]:
    with rec_engine.connect() as conn:
        rows = (
            conn.execute(
                text(
                    "SELECT point_id, state, schema_revision, captured_at "
                    "FROM recovery_points ORDER BY captured_at DESC LIMIT 20"
                )
            )
            .mappings()
            .all()
        )
    return {
        "count": len(rows),
        "points": [
            {
                "pointId": str(r["point_id"]),
                "state": str(r["state"]),
                "schemaRevision": str(r["schema_revision"]),
                "capturedAt": int(r["captured_at"]),
            }
            for r in rows
        ],
    }


def apply_storage_override(
    base: UsageSnapshot | None, override: dict[str, Any] | None
) -> UsageSnapshot | None:
    if base is None or override is None:
        return base
    usable = int(override.get("usableBytes", base.usable_bytes))
    if "usedPercent" in override:
        target_used = int(usable * float(override["usedPercent"]) / 100.0)
        committed_db = max(0, target_used - base.retained_file_bytes)
        retained = base.retained_file_bytes
    elif "logicalBytes" in override:
        target_used = int(override["logicalBytes"])
        committed_db = max(0, target_used - base.retained_file_bytes)
        retained = base.retained_file_bytes
    else:
        committed_db = base.committed_db_bytes
        retained = base.retained_file_bytes
    return replace(
        base,
        usable_bytes=usable,
        committed_db_bytes=committed_db,
        retained_file_bytes=retained,
        observed_at=now_ms(),
    )


def apply_protection_override(reader, override: dict[str, Any] | None) -> Section[Protection]:
    if override is None:
        return reader()
    now = now_ms()
    status = str(override["status"])
    if status == "unavailable":
        return Section[Protection](
            state="unavailable",
            data=None,
            freshness=Freshness(
                state=FreshnessState.UNAVAILABLE,
                error_code=str(override.get("reason", "local_test_protection_unavailable")),
            ),
        )
    state = str(
        override.get(
            "state",
            "healthy" if status == "protected" else "overdue",
        )
    )
    point_age_ms = int(override.get("pointAgeMs", 0 if status == "protected" else 86_400_000))
    return Section[Protection](
        state="ready",
        data=Protection(
            status=status,
            state=state,
            last_verified_at=now - point_age_ms,
            point_age_ms=point_age_ms,
            proof_ref=str(override.get("reason", "local-override")),
        ),
        freshness=Freshness(
            state=FreshnessState.KNOWN,
            as_of=now,
            source_revision="local-override:1",
        ),
    )


def resolve_local_binding(access_engine, base: IdentityBinding) -> IdentityBinding:
    """Return `base` synced with the current `access_meta` epoch and resource generation."""
    with access_engine.connect() as conn:
        row = (
            conn.execute(
                text("SELECT access_epoch, resource_generation FROM main.access_meta WHERE id = 1")
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        return base
    epoch = int(row["access_epoch"])
    generation = int(row["resource_generation"])
    if epoch == base.access_epoch and generation == base.resource_generation:
        return base
    return base.model_copy(update={"access_epoch": epoch, "resource_generation": generation})


def mint_local_step_up_grant(
    ctx: StepUpContext,
    *,
    cookie_val: str | None,
    challenge_id: str | None,
    request_hash: str | None,
) -> tuple[str, str]:
    """Mint a real Ed25519-signed `RecentAuthGrant` for the active local operator session."""
    if not cookie_val:
        raise PermissionError("Active operator session cookie is required for step-up.")
    with ctx.access_engine.connect() as conn:
        row = (
            conn.execute(
                text(
                    "SELECT session_id, managed_session_id FROM access_sessions "
                    "WHERE session_hash = :shash AND revoked_at IS NULL"
                ),
                {"shash": digest(cookie_val)},
            )
            .mappings()
            .one_or_none()
        )
    if row is None:
        raise PermissionError("Operator session is invalid or revoked.")

    resolved_challenge = challenge_id
    resolved_hash = request_hash
    if not resolved_challenge or not resolved_hash:
        with ctx.access_engine.connect() as conn:
            if resolved_challenge:
                ch = (
                    conn.execute(
                        text(
                            "SELECT challenge_id, request_hash FROM main.source_recent_challenges "
                            "WHERE challenge_id = :cid AND session_id = :sid "
                            "AND consumed_at IS NULL LIMIT 1"
                        ),
                        {"cid": resolved_challenge, "sid": str(row["session_id"])},
                    )
                    .mappings()
                    .one_or_none()
                )
            else:
                ch = (
                    conn.execute(
                        text(
                            "SELECT challenge_id, request_hash FROM main.source_recent_challenges "
                            "WHERE session_id = :sid AND consumed_at IS NULL "
                            "ORDER BY created_at DESC LIMIT 1"
                        ),
                        {"sid": str(row["session_id"])},
                    )
                    .mappings()
                    .one_or_none()
                )
        if ch is None:
            raise ValueError(
                "No active restore challenge found; preview a restore point first or pass "
                "challenge_id and request_hash."
            )
        resolved_challenge = resolved_challenge or str(ch["challenge_id"])
        resolved_hash = resolved_hash or str(ch["request_hash"])

    now = now_ms()
    current_binding = resolve_local_binding(ctx.access_engine, ctx.binding)
    grant = RecentAuthGrant(
        binding=current_binding,
        issuer_service="central_identity",
        key_id=LOCAL_CENTRAL_KEY_ID,
        issued_at=now,
        expires_at=now + 240_000,
        operation_id=resolved_challenge,
        session_id=str(row["session_id"]),
        request_hash=resolved_hash,
        nonce_hash=digest(resolved_challenge),
        managed=ManagedObservation(
            managed_session_id=str(uuid4()),
            revision=1,
            issuer=current_binding.issuer,
            subject=current_binding.subject,
            method="google",
            purpose="operator",
            operator_id=OPERATOR_ID,
            email_verified=True,
            authenticated_at=now,
            mfa_verified_at=None,
            issued_at=now,
            provider_valid_until=now + 300_000,
            remembered_until=now + 3_600_000,
            checked_at=now,
            valid_until=now + 240_000,
            revoked=False,
        ),
    )
    return ctx.central_signer.sign(grant).get_secret_value(), resolved_challenge
