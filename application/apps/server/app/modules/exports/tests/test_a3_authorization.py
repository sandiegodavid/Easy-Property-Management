"""Slice A3 tests: role capability, hosted step-up receipts, cross-store retries & standalone isolation."""

from __future__ import annotations

from contextlib import contextmanager
from hashlib import sha256
import os
from pathlib import Path
import secrets
from uuid import uuid4

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from pydantic import SecretStr
import pytest
from sqlalchemy import text

from app.modules.exports.application.authorization import (
    MAX_STEP_UP_VALIDITY_MS,
    ExportAuthError,
    ExportAuthorizationService,
    ExportRequestCredentials,
    VerifyAndAdmitRequest,
    map_store_error_status,
)
from app.modules.exports.application.registry import ExportRegistry
from app.modules.exports.domain.lifecycle import (
    DatasetExecutionStatus,
    ExportEventType,
    ExportJobState,
    ExportStoreError,
)
from app.modules.exports.domain.models import DisclosureOptions
from app.modules.exports.infrastructure.hosted_auth import (
    HostedExportAuthAdapter,
    HostedExportAuthPolicy,
)
from app.modules.exports.infrastructure.standalone_auth import StandaloneExportAuthAdapter
from app.modules.exports.infrastructure.store import ExportsStore
from app.modules.exports.infrastructure.store_models import (
    DatasetOutcomeUpdate,
    PublishOperationRequest,
)
from app.modules.hosted_access.application.identity_evidence import (
    IdentityBinding,
    ManagedObservation,
    RecentAuthGrant,
)
from app.modules.hosted_access.application.identity_setup import DAY, MINUTE
from app.modules.hosted_access.application.source_contracts import (
    AdmittedWorkspacePolicy,
    Claim,
    Enable,
    InitializeDisabled,
    SourceCommand,
)
from app.modules.hosted_access.domain.capabilities import (
    Capability,
    StandaloneFullCapabilityActor,
    has_capability,
)
from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.handoff_signing import IdentitySigner
from app.modules.hosted_access.infrastructure.identity_cleanup import cleanup_identity
from app.modules.hosted_access.infrastructure.source_lifecycle import (
    LifecycleProof,
    SourceLifecycle,
)
from app.modules.hosted_access.infrastructure.source_sessions import SourceSessions
from app.platform.hosted_contracts.authority import ServiceAuthority
from app.platform.hosted_contracts.operations import CommandIntent
from app.platform.hosted_contracts.semantic import semantic_hash
from app.platform.hosted_contracts.values import WorkspaceScope
from app.platform.hosted_schema import initialize_store, validate_schema
from app.platform.schema_resources import HostedStore
from app.platform.sqlite_engine import create_sqlite_engine, immediate_transaction
from app.platform.workspace_guard import FileWorkspaceGuard

APPLICATION = Path(__file__).resolve().parents[6]
ISSUER = "identity-epmdemo-v1"
ORIGIN = "https://alpha.epmdemo.xyz"
BASE_MS = 1_767_000_000_000


def _h(value: str) -> str:
    return sha256(value.encode("utf-8")).hexdigest()


class _HostedFixture:
    """Real access.sqlite + exports.sqlite + SourceSessions fixture (zero mocked stores)."""

    def __init__(
        self,
        tmp_path: Path,
        *,
        policy: HostedExportAuthPolicy | None = None,
    ) -> None:
        self.now = [BASE_MS]
        self.dep_id = str(uuid4())
        self.op_id = str(uuid4())
        self.ws_id = str(uuid4())
        self.binding_id = str(uuid4())
        self.scope = WorkspaceScope(
            operator_id=self.op_id,
            workspace_id=self.ws_id,
        )
        self.binding = IdentityBinding(
            deployment_id=self.dep_id,
            scope=self.scope,
            binding_id=self.binding_id,
            registered_origin_id=str(uuid4()),
            resource_generation=1,
            issuer=ISSUER,
            subject="sub-primary",
            target_origin=ORIGIN,
            assignment_revision=1,
            access_epoch=1,
        )
        self.signer = IdentitySigner("central-k1", Ed25519PrivateKey.generate())

        private_dir = tmp_path / "priv"
        private_dir.mkdir(mode=0o700)
        os.chmod(private_dir, 0o700)
        self.access_db = private_dir / "access.sqlite"
        self.exports_db = private_dir / "exports.sqlite"
        initialize_store(
            HostedStore.HOSTED_ACCESS, self.access_db, application_directory=APPLICATION
        )
        self.access_engine = create_sqlite_engine(self.access_db)
        self.store = ExportsStore(self.exports_db, application_directory=APPLICATION)
        self.store.ensure_binding(self.ws_id, now_ms=self.now[0])

        @contextmanager
        def mutation():
            with immediate_transaction(self.access_engine) as conn:
                yield conn

        class _ProofOwner:
            def verify(_self, command, b):
                return LifecycleProof(
                    binding=b,
                    request_hash=command.reference().request_hash,
                    expires_at=self.now[0] + 60_000,
                    email_key=f"{ISSUER}:primary@example.invalid",
                    assignment_revision=1,
                )

        lifecycle = SourceLifecycle(
            self.access_engine,
            mutation=mutation,
            binding=lambda: self.binding,
            clock=lambda: self.now[0],
            proof_owner=_ProofOwner(),
            workspace_guard=FileWorkspaceGuard(tmp_path / "guard.lock"),
            active_unit_count=lambda: 0,
        )
        admin_actor = ServiceAuthority(
            deployment_id=self.dep_id,
            scope=self.scope,
            service="admin",
            authenticated_channel_ref="host-agent-identity",
        )
        admitted_policy = AdmittedWorkspacePolicy(
            policy_id=str(uuid4()),
            plan_code="starter",
            policy_version=1,
            max_units=25,
            max_members=5,
            storage_mode="unmetered_fair_use",
            usable_bytes=None,
            subscription_lifecycle="active",
            subscription_effective_at=self.now[0] - 10_000,
            subscription_expires_at=None,
            policy_revision=1,
            admission_hash="a" * 64,
        )

        def _exec(kind: str, payload, rev: int) -> None:
            intent = CommandIntent(
                deployment_id=self.dep_id,
                scope=self.scope,
                kind=kind,
                expected_revision=rev,
                access_epoch=1,
                payload=payload,
            )
            lifecycle.execute(
                admin_actor,
                SourceCommand(
                    operation_id=str(uuid4()),
                    idempotency_key=str(uuid4()),
                    intent=intent,
                    request_hash=semantic_hash(intent),
                ),
            )

        _exec(
            "initialize_disabled",
            InitializeDisabled(
                binding_id=self.binding_id, policy=admitted_policy, assignment_id=str(uuid4())
            ),
            1,
        )
        _exec(
            "claim",
            Claim(
                invitation_id=str(uuid4()),
                verified_identity_ref="claim-1",
                readiness_proof_ref="ready-1",
            ),
            1,
        )
        _exec("enable", Enable(readiness_proof_ref="ready-1"), 2)

        with self.access_engine.connect() as conn:
            self.primary_member_id = str(
                conn.execute(
                    text("SELECT member_id FROM main.workspace_members WHERE role='primary'")
                ).scalar_one()
            )

        self.destination = DestinationIdentity(
            self.access_engine,
            mutation=mutation,
            binding=lambda: self.binding,
            signer=IdentitySigner("dest-k1", Ed25519PrivateKey.generate()),
            central_key=lambda _binding, _svc, kid: (
                self.signer.key.public_key() if kid == self.signer.key_id else None
            ),
            clock=lambda: self.now[0],
        )
        self.sessions = SourceSessions(self.destination)
        self.auth_adapter = HostedExportAuthAdapter(self.sessions, policy=policy)
        self.service = ExportAuthorizationService(self.auth_adapter, self.store)

    def close(self) -> None:
        self.store.close()
        self.access_engine.dispose()

    def seed_member(self, role: str, subject: str, email: str, name: str) -> str:
        mid = str(uuid4())
        with immediate_transaction(self.access_engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.workspace_members ("
                    "member_id, operator_id, issuer, subject, email_key, display_name, "
                    "role, status, session_generation, invited_by_member_id, joined_at, "
                    "removed_at, removed_by_member_id, revision"
                    ") VALUES ("
                    ":mid, :op, :issuer, :sub, :ek, :name, :role, 'active', 1, NULL, :now, "
                    "NULL, NULL, 1)"
                ),
                {
                    "mid": mid,
                    "op": self.op_id,
                    "issuer": ISSUER,
                    "sub": subject,
                    "ek": f"{ISSUER}:{email}",
                    "name": name,
                    "role": role,
                    "now": self.now[0],
                },
            )
        return mid

    def seed_session(
        self, member_id: str, subject: str, cookie: str | None = None
    ) -> tuple[str, str, str]:
        token = cookie or secrets.token_urlsafe(32)
        session_id = str(uuid4())
        csrf = DestinationIdentity.csrf_token(token)
        with immediate_transaction(self.access_engine) as conn:
            conn.execute(
                text(
                    "INSERT INTO main.access_sessions ("
                    "session_hash, csrf_hash, member_id, member_session_generation, "
                    "actor_subject, handoff_id, generation, access_epoch, issued_at, "
                    "expires_at, managed_valid_until, last_seen_at, revoked_at, "
                    "session_id, managed_session_id, managed_observation_revision, "
                    "revocation_valid_until, remembered_until, remembered, display_label, "
                    "renewed_from_session_id"
                    ") VALUES ("
                    ":sh, :ch, :mid, 1, :sub, :hid, 1, 1, :now, "
                    ":exp, :exp, :now, NULL, :sid, :msid, 1, :rev_until, :rem, 0, 'Browser', NULL)"
                ),
                {
                    "sh": _h(token),
                    "ch": _h(csrf),
                    "mid": member_id,
                    "sub": subject,
                    "hid": str(uuid4()),
                    "now": self.now[0],
                    "exp": self.now[0] + DAY,
                    "sid": session_id,
                    "msid": str(uuid4()),
                    "rev_until": self.now[0] + DAY,
                    "rem": self.now[0] + 7 * DAY,
                },
            )
        return session_id, token, csrf

    def sign_recent_grant(
        self,
        *,
        challenge_id: str,
        session_id: str,
        request_hash: str,
        subject: str = "sub-primary",
        method: str = "google",
        mfa_verified_at: int | None = None,
    ) -> SecretStr:
        grant = RecentAuthGrant(
            key_id=self.signer.key_id,
            binding=self.binding,
            operation_id=challenge_id,
            request_hash=request_hash,
            nonce_hash=_h(challenge_id),
            issued_at=self.now[0],
            expires_at=self.now[0] + 4 * MINUTE,
            session_id=session_id,
            managed=ManagedObservation(
                managed_session_id=str(uuid4()),
                revision=1,
                issuer=ISSUER,
                subject=subject,
                method=method,
                purpose="operator",
                operator_id=self.op_id,
                email_verified=True,
                authenticated_at=self.now[0],
                mfa_verified_at=mfa_verified_at,
                issued_at=self.now[0],
                provider_valid_until=self.now[0] + 7 * DAY,
                remembered_until=self.now[0] + 7 * DAY,
                checked_at=self.now[0],
                valid_until=self.now[0] + 5 * MINUTE,
                revoked=False,
            ),
            actor_issuer=ISSUER,
            actor_subject=subject,
        )
        return self.signer.sign(grant)

    def publish_operation(self, op_id: str, *, handle: str = "h-a3") -> None:
        self.store.mark_started(
            self.ws_id,
            op_id,
            snapshot_at_utc="2026-12-29T21:00:00Z",
            now_ms=self.now[0] + 100,
        )
        self.store.mark_validating(self.ws_id, op_id, now_ms=self.now[0] + 200)
        self.store.publish_result(
            self.ws_id,
            PublishOperationRequest(
                operation_id=op_id,
                expected_workspace_generation=1,
                expected_authority_revision=1,
                is_partial=False,
                artifact_handle=handle,
                artifact_sha256="a" * 64,
                package_bytes=512,
                total_rows=4,
                dataset_updates=(
                    DatasetOutcomeUpdate(
                        dataset_key="portfolio/properties",
                        outcome_status=DatasetExecutionStatus.INCLUDED,
                        row_count=4,
                    ),
                ),
            ),
            now_ms=self.now[0] + 300,
        )


def test_workspace_export_csv_capability_is_primary_only_and_distinct() -> None:
    assert Capability.WORKSPACE_EXPORT_CSV.value == "workspace.export.csv"
    assert Capability.WORKSPACE_EXPORT_CSV != Capability.WORKSPACE_EXPORT_FULL
    assert has_capability("primary", Capability.WORKSPACE_EXPORT_CSV) is True
    assert has_capability("administrator", Capability.WORKSPACE_EXPORT_CSV) is False
    assert has_capability("editor", Capability.WORKSPACE_EXPORT_CSV) is False
    assert has_capability("reader", Capability.WORKSPACE_EXPORT_CSV) is False
    assert StandaloneFullCapabilityActor().has(Capability.WORKSPACE_EXPORT_CSV) is True
    assert map_store_error_status(ExportStoreError("quota_exceeded", "limit")) == 429
    assert map_store_error_status(ExportStoreError("request_key_conflict", "conflict")) == 409


def test_hosted_role_enforcement_google_step_up_mfa_and_sensitive_ack(tmp_path: Path) -> None:
    fix = _HostedFixture(tmp_path, policy=HostedExportAuthPolicy(require_mfa=True))
    reg = ExportRegistry()
    plan_plain = reg.plan_selection(["portfolio/properties"])
    plan_priv = reg.plan_selection(
        ["portfolio/properties"],
        disclosures=DisclosureOptions(include_private_notes=True),
    )
    try:
        prim_sid, prim_cookie, prim_csrf = fix.seed_session(fix.primary_member_id, "sub-primary")
        admin_mid = fix.seed_member("administrator", "sub-admin", "admin@example.invalid", "Admin")
        _, admin_cookie, admin_csrf = fix.seed_session(admin_mid, "sub-admin")
        editor_mid = fix.seed_member("editor", "sub-ed", "ed@example.invalid", "Editor")
        _, ed_cookie, ed_csrf = fix.seed_session(editor_mid, "sub-ed")
        reader_mid = fix.seed_member("reader", "sub-rd", "rd@example.invalid", "Reader")
        _, rd_cookie, rd_csrf = fix.seed_session(reader_mid, "sub-rd")

        # Non-Primary roles (Administrator, Editor, Reader) are denied 403 insufficient_role.
        for cookie, csrf in (
            (admin_cookie, admin_csrf),
            (ed_cookie, ed_csrf),
            (rd_cookie, rd_csrf),
        ):
            with pytest.raises(ExportAuthError) as exc_role:
                fix.service.list_recent(
                    ExportRequestCredentials(cookie=cookie, csrf=csrf), now_ms=fix.now[0]
                )
            assert exc_role.value.status_code == 403
            assert exc_role.value.code == "insufficient_role"

        # Sensitive disclosures enabled without acknowledgement -> 422.
        with pytest.raises(ExportAuthError) as exc_ack:
            fix.service.begin_generation_challenge(
                VerifyAndAdmitRequest(
                    raw_request_key="key-ack",
                    plan=plan_priv,
                    sensitive_acknowledged=False,
                    reserved_bytes=2048,
                    credentials=ExportRequestCredentials(cookie=prim_cookie, csrf=prim_csrf),
                ),
                now_ms=fix.now[0],
            )
        assert exc_ack.value.status_code == 422
        assert exc_ack.value.code == "sensitive_acknowledgement_required"

        # Missing signed_grant -> 403 verification_required + VERIFICATION_FAILED audit event.
        req_base = VerifyAndAdmitRequest(
            raw_request_key="key-1",
            plan=plan_plain,
            sensitive_acknowledged=False,
            reserved_bytes=2048,
            credentials=ExportRequestCredentials(cookie=prim_cookie, csrf=prim_csrf),
        )
        challenge = fix.service.begin_generation_challenge(req_base, now_ms=fix.now[0])
        with pytest.raises(ExportAuthError) as exc_missing:
            fix.service.admit_verified_export(req_base, now_ms=fix.now[0])
        assert exc_missing.value.status_code == 403
        assert exc_missing.value.code == "verification_required"

        # Email-only step-up rejected (google_step_up_required — no fallback to weaker factor).
        email_grant = fix.sign_recent_grant(
            challenge_id=challenge.challenge_id,
            session_id=prim_sid,
            request_hash=challenge.request_hash,
            method="email_link",
            mfa_verified_at=fix.now[0],
        )
        with pytest.raises(ExportAuthError) as exc_email:
            fix.service.admit_verified_export(
                VerifyAndAdmitRequest(
                    raw_request_key="key-1",
                    plan=plan_plain,
                    sensitive_acknowledged=False,
                    reserved_bytes=2048,
                    credentials=ExportRequestCredentials(
                        cookie=prim_cookie,
                        csrf=prim_csrf,
                        signed_grant=email_grant.get_secret_value(),
                    ),
                ),
                now_ms=fix.now[0],
            )
        assert exc_email.value.status_code == 403
        assert exc_email.value.code == "google_step_up_required"

        # Google without MFA rejected when require_mfa=True.
        no_mfa_grant = fix.sign_recent_grant(
            challenge_id=challenge.challenge_id,
            session_id=prim_sid,
            request_hash=challenge.request_hash,
            method="google",
            mfa_verified_at=None,
        )
        with pytest.raises(ExportAuthError) as exc_mfa:
            fix.service.admit_verified_export(
                VerifyAndAdmitRequest(
                    raw_request_key="key-1",
                    plan=plan_plain,
                    sensitive_acknowledged=False,
                    reserved_bytes=2048,
                    credentials=ExportRequestCredentials(
                        cookie=prim_cookie,
                        csrf=prim_csrf,
                        signed_grant=no_mfa_grant.get_secret_value(),
                    ),
                ),
                now_ms=fix.now[0],
            )
        assert exc_mfa.value.status_code == 403

        # Valid Google + MFA grant succeeds and consumes the one-use challenge.
        ok_grant = fix.sign_recent_grant(
            challenge_id=challenge.challenge_id,
            session_id=prim_sid,
            request_hash=challenge.request_hash,
            method="google",
            mfa_verified_at=fix.now[0],
        )
        admitted = fix.service.admit_verified_export(
            VerifyAndAdmitRequest(
                raw_request_key="key-1",
                plan=plan_plain,
                sensitive_acknowledged=False,
                reserved_bytes=2048,
                credentials=ExportRequestCredentials(
                    cookie=prim_cookie,
                    csrf=prim_csrf,
                    signed_grant=ok_grant.get_secret_value(),
                ),
            ),
            now_ms=fix.now[0],
        )
        assert admitted.replayed is False
        assert admitted.operation.lifecycle_state == ExportJobState.QUEUED

        # Verify access.sqlite passes strict resource-derived schema validation.
        with fix.access_engine.begin() as conn:
            fp = validate_schema(conn, HostedStore.HOSTED_ACCESS, application_directory=APPLICATION)
            assert len(fp) == 64
    finally:
        fix.close()


def test_cross_store_lost_response_receipt_recovery_conflict_and_expiry(tmp_path: Path) -> None:
    """Prove cross-store retry semantics without a cross-DB transaction."""
    fix = _HostedFixture(tmp_path)
    reg = ExportRegistry()
    plan_a = reg.plan_selection(["portfolio/properties"])
    plan_b = reg.plan_selection(["people/parties"])
    try:
        prim_sid, prim_cookie, prim_csrf = fix.seed_session(fix.primary_member_id, "sub-primary")
        creds_no_grant = ExportRequestCredentials(cookie=prim_cookie, csrf=prim_csrf)

        # Simulate crash between access.sqlite receipt commit and exports.sqlite admission:
        # 1. Run begin_challenge + verify_and_record_admission directly on access.sqlite.
        req_crash = VerifyAndAdmitRequest(
            raw_request_key="lost-resp-key",
            plan=plan_a,
            sensitive_acknowledged=False,
            reserved_bytes=2048,
            credentials=creds_no_grant,
        )
        ch = fix.service.begin_generation_challenge(req_crash, now_ms=fix.now[0])
        signed = fix.sign_recent_grant(
            challenge_id=ch.challenge_id,
            session_id=prim_sid,
            request_hash=ch.request_hash,
        )
        principal = fix.auth_adapter.authenticate_primary(
            creds_no_grant, require_csrf=True, now_ms=fix.now[0]
        )
        from app.modules.exports.domain.lifecycle import fingerprint_request_key

        fp = fingerprint_request_key(
            workspace_id=fix.ws_id,
            workspace_generation=1,
            initiating_member_id=fix.primary_member_id,
            raw_request_key="lost-resp-key",
        )
        fix.auth_adapter.verify_and_record_admission(
            principal,
            VerifyAndAdmitRequest(
                raw_request_key="lost-resp-key",
                plan=plan_a,
                sensitive_acknowledged=False,
                reserved_bytes=2048,
                credentials=ExportRequestCredentials(
                    cookie=prim_cookie,
                    csrf=prim_csrf,
                    signed_grant=signed.get_secret_value(),
                ),
            ),
            fp,
            now_ms=fix.now[0],
        )

        # 2. Reused key with changed selection against unadmitted receipt -> 409 conflict.
        with pytest.raises(ExportAuthError) as exc_conflict:
            fix.service.admit_verified_export(
                VerifyAndAdmitRequest(
                    raw_request_key="lost-resp-key",
                    plan=plan_b,
                    sensitive_acknowledged=False,
                    reserved_bytes=2048,
                    credentials=creds_no_grant,
                ),
                now_ms=fix.now[0] + 1_000,
            )
        assert exc_conflict.value.status_code == 409
        assert exc_conflict.value.code == "request_key_conflict"

        # 3. Retrying with identical inputs resumes from the valid receipt without a new proof!
        resumed = fix.service.admit_verified_export(req_crash, now_ms=fix.now[0] + 2_000)
        assert resumed.replayed is False
        assert resumed.operation.lifecycle_state == ExportJobState.QUEUED

        # 4. A subsequent retry after admission hits exports.sqlite replay (replayed=True).
        replayed = fix.service.admit_verified_export(req_crash, now_ms=fix.now[0] + 3_000)
        assert replayed.replayed is True
        assert replayed.operation.operation_id == resumed.operation.operation_id

        # 5. Expired unadmitted receipt (> 5 min) rejects resume and demands fresh verification.
        req_exp = VerifyAndAdmitRequest(
            raw_request_key="expired-receipt-key",
            plan=plan_a,
            sensitive_acknowledged=False,
            reserved_bytes=2048,
            credentials=creds_no_grant,
        )
        ch2 = fix.service.begin_generation_challenge(req_exp, now_ms=fix.now[0])
        signed2 = fix.sign_recent_grant(
            challenge_id=ch2.challenge_id,
            session_id=prim_sid,
            request_hash=ch2.request_hash,
        )
        fp2 = fingerprint_request_key(
            workspace_id=fix.ws_id,
            workspace_generation=1,
            initiating_member_id=fix.primary_member_id,
            raw_request_key="expired-receipt-key",
        )
        fix.auth_adapter.verify_and_record_admission(
            principal,
            VerifyAndAdmitRequest(
                raw_request_key="expired-receipt-key",
                plan=plan_a,
                sensitive_acknowledged=False,
                reserved_bytes=2048,
                credentials=ExportRequestCredentials(
                    cookie=prim_cookie,
                    csrf=prim_csrf,
                    signed_grant=signed2.get_secret_value(),
                ),
            ),
            fp2,
            now_ms=fix.now[0],
        )
        fix.now[0] += MAX_STEP_UP_VALIDITY_MS + 1
        with pytest.raises(ExportAuthError) as exc_exp:
            fix.service.admit_verified_export(req_exp, now_ms=fix.now[0])
        assert exc_exp.value.status_code == 403
        assert exc_exp.value.code == "verification_required"
    finally:
        fix.close()


def test_download_grant_5min_window_second_device_revocation_and_subscription_cap(
    tmp_path: Path,
) -> None:
    reactivation_cap: list[int | None] = [None]
    tier1_ok = [True]
    fix = _HostedFixture(
        tmp_path,
        policy=HostedExportAuthPolicy(
            reactivation_deadline_reader=lambda: reactivation_cap[0],
            tier1_healthy_reader=lambda: tier1_ok[0],
        ),
    )
    reg = ExportRegistry()
    plan = reg.plan_selection(["portfolio/properties"])
    try:
        sid1, c1, csrf1 = fix.seed_session(fix.primary_member_id, "sub-primary")
        sid2, c2, csrf2 = fix.seed_session(fix.primary_member_id, "sub-primary")
        creds1 = ExportRequestCredentials(cookie=c1, csrf=csrf1)
        creds2 = ExportRequestCredentials(cookie=c2, csrf=csrf2)

        ch = fix.service.begin_generation_challenge(
            VerifyAndAdmitRequest("dl-key", plan, False, 2048, creds1),
            now_ms=fix.now[0],
        )
        gen_grant = fix.sign_recent_grant(
            challenge_id=ch.challenge_id,
            session_id=sid1,
            request_hash=ch.request_hash,
        )
        op_id = fix.service.admit_verified_export(
            VerifyAndAdmitRequest(
                "dl-key",
                plan,
                False,
                2048,
                ExportRequestCredentials(
                    cookie=c1, csrf=csrf1, signed_grant=gen_grant.get_secret_value()
                ),
            ),
            now_ms=fix.now[0],
        ).operation.operation_id
        fix.publish_operation(op_id)

        # 1. Same session within 5 minutes succeeds using narrow grant minted at generation.
        dl1 = fix.service.authorize_download(op_id, creds1, now_ms=fix.now[0] + 60_000)
        assert dl1.operation.operation_id == op_id
        assert dl1.grant_id is not None

        # 2. Different session/device (sid2) cannot use sid1's narrow grant; must step up fresh.
        with pytest.raises(ExportAuthError) as exc_dev2:
            fix.service.authorize_download(op_id, creds2, now_ms=fix.now[0] + 61_000)
        assert exc_dev2.value.status_code == 403
        assert exc_dev2.value.code == "download_verification_required"

        # Cannot reuse generation challenge grant on download.
        with pytest.raises(ExportAuthError) as exc_reuse:
            fix.service.authorize_download(
                op_id,
                ExportRequestCredentials(
                    cookie=c1, csrf=csrf1, signed_grant=gen_grant.get_secret_value()
                ),
                now_ms=fix.now[0] + 62_000,
            )
        assert exc_reuse.value.status_code == 403

        # Fresh download step-up on device 2 authorizes download!
        dl_ch = fix.service.begin_download_challenge(op_id, creds2, now_ms=fix.now[0] + 65_000)
        dl_grant = fix.sign_recent_grant(
            challenge_id=dl_ch.challenge_id,
            session_id=sid2,
            request_hash=dl_ch.request_hash,
        )
        dl2 = fix.service.authorize_download(
            op_id,
            ExportRequestCredentials(
                cookie=c2, csrf=csrf2, signed_grant=dl_grant.get_secret_value()
            ),
            now_ms=fix.now[0] + 66_000,
        )
        assert dl2.grant_id is not None

        # 3. Commercial expiry: expired without reactivation denied; with SUB-006 reactivation capped.
        with immediate_transaction(fix.access_engine) as conn:
            conn.execute(
                text("UPDATE main.access_meta SET subscription_lifecycle='expired' WHERE id=1")
            )
        with pytest.raises(ExportAuthError) as exc_sub:
            fix.service.authorize_download(op_id, creds1, now_ms=fix.now[0] + 70_000)
        assert exc_sub.value.status_code == 403
        assert exc_sub.value.code == "subscription_export_denied"

        reactivation_cap[0] = fix.now[0] + 120_000
        dl_capped = fix.service.authorize_download(op_id, creds1, now_ms=fix.now[0] + 75_000)
        assert dl_capped.authorized_until == reactivation_cap[0]

        # 4. Tier 1 unhealthy runtime denies with 503.
        tier1_ok[0] = False
        with pytest.raises(ExportAuthError) as exc_t1:
            fix.service.authorize_download(op_id, creds1, now_ms=fix.now[0] + 80_000)
        assert exc_t1.value.status_code == 503
        tier1_ok[0] = True

        # 5. Revoking sid1 grants denies sid1 immediately while sid2 remains intact until revoked.
        fix.auth_adapter.revoke_session_grants(sid1, now_ms=fix.now[0] + 85_000)
        with pytest.raises(ExportAuthError) as exc_rev:
            fix.service.authorize_download(op_id, creds1, now_ms=fix.now[0] + 86_000)
        assert exc_rev.value.code == "download_verification_required"
        assert (
            fix.service.authorize_download(op_id, creds2, now_ms=fix.now[0] + 86_000).grant_id
            is not None
        )

        # 6. Cleanup removes expired export_download_grants and export_admission_receipts cleanly.
        with immediate_transaction(fix.access_engine) as conn:
            res = cleanup_identity(
                conn,
                HostedStore.HOSTED_ACCESS,
                now=fix.now[0] + 2 * DAY,
            )
            assert res.deleted >= 2

        events = fix.store.list_events(fix.ws_id, operation_id=op_id)
        event_types = [e.event_type for e in events]
        assert ExportEventType.DOWNLOAD_AUTHORIZED in event_types
        assert ExportEventType.DOWNLOAD_DENIED in event_types
    finally:
        fix.close()


def test_standalone_adapter_isolation_and_local_confirmation(tmp_path: Path) -> None:
    ws_id = str(uuid4())
    # Standalone adapter refuses to mount on a hosted destination.
    with pytest.raises(RuntimeError, match="hosted destination"):
        StandaloneExportAuthAdapter(workspace_id=ws_id, hosted_destination_active=True)

    priv = tmp_path / "standalone_exports"
    priv.mkdir(mode=0o700)
    os.chmod(priv, 0o700)
    store = ExportsStore(priv / "exports.sqlite", application_directory=APPLICATION)
    store.ensure_binding(ws_id, now_ms=BASE_MS)
    try:
        adapter = StandaloneExportAuthAdapter(workspace_id=ws_id, hosted_destination_active=False)
        service = ExportAuthorizationService(adapter, store)
        plan = ExportRegistry().plan_selection(["portfolio/properties"])

        # Missing local confirmation -> 403.
        with pytest.raises(ExportAuthError) as exc_conf:
            service.admit_verified_export(
                VerifyAndAdmitRequest(
                    raw_request_key="local-k1",
                    plan=plan,
                    sensitive_acknowledged=False,
                    reserved_bytes=1024,
                    credentials=ExportRequestCredentials(local_confirmed=False),
                ),
                now_ms=BASE_MS,
            )
        assert exc_conf.value.status_code == 403
        assert exc_conf.value.code == "local_confirmation_required"

        # Confirmed local request admits, publishes, and authorizes download through the same service.
        admitted = service.admit_verified_export(
            VerifyAndAdmitRequest(
                raw_request_key="local-k1",
                plan=plan,
                sensitive_acknowledged=False,
                reserved_bytes=1024,
                credentials=ExportRequestCredentials(local_confirmed=True),
            ),
            now_ms=BASE_MS,
        )
        assert admitted.replayed is False
        op_id = admitted.operation.operation_id
        store.mark_started(
            ws_id, op_id, snapshot_at_utc="2026-12-29T21:00:00Z", now_ms=BASE_MS + 10
        )
        store.mark_validating(ws_id, op_id, now_ms=BASE_MS + 20)
        store.publish_result(
            ws_id,
            PublishOperationRequest(
                operation_id=op_id,
                expected_workspace_generation=1,
                expected_authority_revision=1,
                is_partial=False,
                artifact_handle="h-local",
                artifact_sha256="d" * 64,
                package_bytes=256,
                total_rows=1,
                dataset_updates=(
                    DatasetOutcomeUpdate(
                        dataset_key="portfolio/properties",
                        outcome_status=DatasetExecutionStatus.INCLUDED,
                        row_count=1,
                    ),
                ),
            ),
            now_ms=BASE_MS + 30,
        )
        dl = service.authorize_download(
            op_id, ExportRequestCredentials(local_confirmed=True), now_ms=BASE_MS + 40
        )
        assert dl.operation.operation_id == op_id
    finally:
        store.close()
