"""Explicit Admin invitation issuance and central claim receipts."""

import json
from hmac import compare_digest
from secrets import token_urlsafe
from uuid import uuid4

from pydantic import SecretStr
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.hosted_access.application.central_login import (
    ClaimSourceReceipt,
    UnavailableClaimReadiness,
    UnavailableSourceClaim,
)
from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.infrastructure.central_attempts import digest
from app.platform.sqlite_engine import immediate_transaction


class CentralInvitations:
    def __init__(self, engine, admin_sessions, *, clock, readiness=None, source_claim=None):
        self.engine, self.admin_sessions, self.clock = engine, admin_sessions, clock
        self.automatic = None
        self.readiness = readiness or UnavailableClaimReadiness()
        self.source_claim = source_claim or UnavailableSourceClaim()

    def issue(self, admin_cookie, operator_id, *, expected_revision, access_epoch, expires_at):
        admin = self.admin_sessions.authenticate(admin_cookie, sensitive=True)
        token, identifier = token_urlsafe(32), str(uuid4())
        with immediate_transaction(self.engine) as connection:
            admin = self.admin_sessions._load(connection, admin_cookie)
            principal = self.admin_sessions._principal(connection, admin.principal_id)
            from app.modules.hosted_access.application.admin_admission import require_admin_session

            require_admin_session(admin, principal, now=self.clock(), sensitive=True)
            row = (
                connection.execute(
                    text("SELECT * FROM main.operators WHERE operator_id=:id"), {"id": operator_id}
                )
                .mappings()
                .one_or_none()
            )
            now = self.clock()
            if (
                row is None
                or connection.scalar(
                    text("SELECT 1 FROM provisioning_jobs WHERE operator_id=:id"),
                    {"id": operator_id},
                )
                or row["revision"] != expected_revision
                or row["access_epoch"] != access_epoch
                or row["subject"] is not None
                or row["desired_access"] == "retired"
                or not now < expires_at
            ):
                raise ProviderDenied()
            connection.execute(
                text(
                    "UPDATE main.operators SET revision=revision+1, updated_at=:now WHERE operator_id=:id"
                ),
                {"now": now, "id": operator_id},
            )
            connection.execute(
                text(
                    "UPDATE main.invitations SET state='revoked', revision=revision+1 "
                    "WHERE operator_id=:id AND state IN ('pending_delivery','sent')"
                ),
                {"id": operator_id},
            )
            connection.execute(
                text("""
                INSERT INTO main.invitations (
                    invitation_id, operator_id, token_hash, email_key, assignment_revision,
                    access_epoch, state, expires_at, created_at, revision
                ) VALUES (:id,:operator,:token,:email,:revision,:epoch,'pending_delivery',:expires,:now,1)
            """),
                {
                    "id": identifier,
                    "operator": operator_id,
                    "token": digest(token),
                    "email": row["email_key"],
                    "revision": expected_revision + 1,
                    "epoch": access_epoch,
                    "expires": expires_at,
                    "now": now,
                },
            )
            self.audit(
                connection,
                "invitation_issue",
                admin.principal_id,
                {"invitation_id": identifier},
                operator_id,
            )
        return identifier, SecretStr(token)

    def claim_from_source(self, attempts, context, attempt_id, managed_id, *, central_cookie):
        # The injected source owner authenticates its retained invitation capability
        # and browser binding. Browser JSON cannot supply this context.
        verified = attempts.source.inspect_start(context.operator_id, context.source_attempt_id)
        if verified != context or context.invitation_id is None:
            raise ProviderDenied()
        attempts.source.current(context)
        return self._claim(
            attempt_id,
            managed_id,
            context.invitation_id,
            context.invitation_hash,
            central_cookie=central_cookie,
        )

    def claim(self, attempt_id, managed_id, invitation_id, token, *, central_cookie):
        return self._claim(
            attempt_id,
            managed_id,
            invitation_id,
            digest(token.get_secret_value()),
            central_cookie=central_cookie,
        )

    def _claim(self, attempt_id, managed_id, invitation_id, token_hash, *, central_cookie):
        if self.automatic and not self._has_pending_break_glass_claim(invitation_id):
            proof = self.managed_proof(attempt_id, central_cookie, invitation_id, token_hash)
            if proof:
                return self.automatic.start(proof)
        return self._legacy_claim(
            attempt_id, managed_id, invitation_id, token_hash, central_cookie=central_cookie
        )

    def _has_pending_break_glass_claim(self, invitation_id: str) -> bool:
        with self.engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT 1 FROM main.invitations i "
                    "JOIN main.break_glass_primary_transfers bg "
                    "  ON bg.operator_id = i.operator_id "
                    "WHERE i.invitation_id = :iid "
                    "  AND bg.target_kind = 'rebind_email' "
                    "  AND bg.state = 'pending_claim' LIMIT 1"
                ),
                {"iid": invitation_id},
            ).first()
            return row is not None

    def managed_proof(
        self, attempt_id, cookie, invitation=None, token_hash=None, *, pending_only=False
    ):
        from app.modules.hosted_access.infrastructure.automatic_claim import VerifiedClaim

        with self.engine.connect() as db:
            row = (
                db.execute(
                    text("""SELECT m.*,i.invitation_id,i.token_hash,b.claim_subject,b.claim_phase,
            l.expires_at AS attempt_expiry,l.target_origin,
            'https://'||p.workspace_slug||'.'||c.public_base_domain AS origin
            FROM login_attempts l JOIN managed_identity_sessions m
            ON l.completed_managed_session_id=m.managed_session_id AND l.operator_id=m.operator_id
            JOIN operators p ON p.operator_id=l.operator_id JOIN provisioning_jobs j ON j.operator_id=p.operator_id
            JOIN control_meta c ON j.deployment_id=c.deployment_id
            JOIN invitation_outbox b ON b.operation_id=j.operation_id JOIN invitations i USING(invitation_id)
            WHERE l.attempt_id=:attempt AND l.state='completed' AND l.method='google'
            AND l.purpose='operator_login' AND m.purpose='operator' AND m.method='google'
            AND j.profile='hosted' ORDER BY b.generation DESC LIMIT 1"""),
                    dict(attempt=attempt_id),
                )
                .mappings()
                .first()
            )
            if not row:
                return None
            self._require_invitation_owner(cookie, db, row.managed_session_id)
            if row.attempt_expiry <= self.clock() or row.target_origin != row.origin:
                raise ProviderDenied()
            if invitation is None:
                if pending_only and row.claim_phase == "active":
                    return None
                if row.claim_subject != row.subject:
                    raise ProviderDenied()
                invitation, token_hash = row.invitation_id, row.token_hash
            if row.invitation_id != invitation:
                raise ProviderDenied()
            return VerifiedClaim(
                invitation,
                token_hash,
                row.operator_id,
                row.issuer,
                row.subject,
                row.email_key,
                "hosted",
            )

    def _legacy_claim(self, attempt_id, managed_id, invitation_id, token_hash, *, central_cookie):
        with self.engine.connect() as connection:
            attempt = (
                connection.execute(
                    text("SELECT * FROM main.login_attempts WHERE attempt_id=:id"),
                    {"id": attempt_id},
                )
                .mappings()
                .one_or_none()
            )
            if attempt is None:
                raise ProviderDenied()
            operator = connection.execute(
                text("SELECT access_epoch FROM main.operators WHERE operator_id=:id"),
                {"id": attempt["operator_id"]},
            ).one()
            prior_key = attempt_id + ":" + managed_id + ":" + invitation_id
            prior_hash = digest(prior_key + ":" + token_hash)
            self._require_invitation_owner(central_cookie, connection, managed_id)
            original = (
                connection.execute(
                    text(
                        "SELECT * FROM main.identity_commands "
                        "WHERE kind='claim' AND idempotency_key=:key"
                    ),
                    {"key": prior_key},
                )
                .mappings()
                .one_or_none()
            )
            if original:
                return self._replay_claim(connection, original, prior_hash)
        ready = self.readiness.ready(attempt["operator_id"], operator.access_epoch)
        try:
            with immediate_transaction(self.engine) as connection:
                owned = connection.execute(
                    text(
                        "SELECT cookie_hash FROM main.managed_identity_sessions WHERE managed_session_id=:id"
                    ),
                    {"id": managed_id},
                ).scalar_one_or_none()
                if owned is None or not compare_digest(
                    owned, digest(central_cookie.get_secret_value())
                ):
                    raise ProviderDenied()
                # A matching original receipt is inspected before current readiness or invite state.
                key = attempt_id + ":" + managed_id + ":" + invitation_id
                request_hash = digest(key + ":" + token_hash)
                prior_result = _prior_claim(connection, key, request_hash)
                if prior_result is not None:
                    return prior_result
                managed = (
                    connection.execute(
                        text(
                            "SELECT * FROM main.managed_identity_sessions WHERE managed_session_id=:id"
                        ),
                        {"id": managed_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                invite = (
                    connection.execute(
                        text("SELECT * FROM main.invitations WHERE invitation_id=:id"),
                        {"id": invitation_id},
                    )
                    .mappings()
                    .one_or_none()
                )
                current = (
                    connection.execute(
                        text("SELECT * FROM main.operators WHERE operator_id=:id"),
                        {"id": attempt["operator_id"]},
                    )
                    .mappings()
                    .one()
                )
                now = self.clock()
                pending_bg = (
                    connection.execute(
                        text(
                            "SELECT break_glass_id, target_email_key "
                            "FROM main.break_glass_primary_transfers "
                            "WHERE operator_id=:id AND target_kind='rebind_email' "
                            "AND state='pending_claim' LIMIT 1"
                        ),
                        {"id": current["operator_id"]},
                    )
                    .mappings()
                    .one_or_none()
                )
                has_provision_job = (
                    connection.scalar(
                        text("SELECT 1 FROM provisioning_jobs WHERE operator_id=:id"),
                        {"id": current["operator_id"]},
                    )
                    is not None
                )
                if (
                    managed is None
                    or invite is None
                    or (has_provision_job and pending_bg is None)
                    or (
                        pending_bg is not None
                        and invite["email_key"] != pending_bg["target_email_key"]
                    )
                    or managed["operator_id"] != current["operator_id"]
                    or managed["purpose"] != "operator"
                    or managed["revoked_at"] is not None
                    or not managed["issued_at"]
                    <= now
                    < min(managed["provider_valid_until"], managed["revocation_valid_until"])
                    or attempt["state"] not in {"completed", "superseded"}
                    or now >= attempt["expires_at"]
                    or current["desired_access"] != "enabled"
                    or invite["operator_id"] != current["operator_id"]
                    or invite["state"] not in {"pending_delivery", "sent"}
                    or now >= invite["expires_at"]
                    or invite["access_epoch"] != current["access_epoch"]
                    or current["access_epoch"] != operator.access_epoch
                    or invite["assignment_revision"] != current["revision"]
                    or invite["email_key"] != managed["email_key"]
                    or current["issuer"] != managed["issuer"]
                    or current["subject"] not in {None, managed["subject"]}
                    or not compare_digest(invite["token_hash"], token_hash)
                ):
                    raise ProviderDenied()
                if not ready or current["setup_state"] != "ready_for_claim":
                    return {"state": "workspace_not_ready"}
                connection.execute(
                    text(
                        "UPDATE main.invitations SET state='claimed', claimed_at=:now, claimed_issuer=:issuer, "
                        "claimed_subject=:subject, revision=revision+1 WHERE invitation_id=:id"
                    ),
                    {
                        "now": now,
                        "issuer": managed["issuer"],
                        "subject": managed["subject"],
                        "id": invitation_id,
                    },
                )
                connection.execute(
                    text(
                        "UPDATE main.operators SET subject=:subject, revision=revision+1, updated_at=:now "
                        "WHERE operator_id=:id"
                    ),
                    {"subject": managed["subject"], "now": now, "id": current["operator_id"]},
                )
                operation_id = str(uuid4())
                connection.execute(
                    text("""
                    INSERT INTO main.identity_commands (
                        operation_id, kind, idempotency_key, request_hash, operator_id,
                        managed_session_id, attempt_id, access_epoch, state, result_json,
                        created_at, updated_at, revision
                    ) VALUES (:id,'claim',:key,:hash,:operator,:managed,:attempt,:epoch,
                              'pending',NULL,:now,:now,1)
                """),
                    {
                        "id": operation_id,
                        "key": key,
                        "hash": request_hash,
                        "operator": current["operator_id"],
                        "managed": managed_id,
                        "attempt": attempt_id,
                        "epoch": current["access_epoch"],
                        "now": now,
                    },
                )
                self.audit(
                    connection,
                    "invitation_claim",
                    "central-identity",
                    {"identity_operation_id": operation_id},
                    current["operator_id"],
                )
        except IntegrityError:
            raise ProviderDenied() from None
        command = {
            "operation_id": operation_id,
            "operator_id": current["operator_id"],
            "access_epoch": current["access_epoch"],
            "result_id": invitation_id,
        }
        try:
            receipt = self.source_claim.claim(
                operation_id=operation_id,
                operator_id=current["operator_id"],
                issuer=managed["issuer"],
                subject=managed["subject"],
                access_epoch=current["access_epoch"],
            )
        except ProviderUnavailable:
            self._unknown(operation_id)
            return {"state": "claim_needs_checking"}
        except ProviderDenied:
            self._unknown(operation_id)
            raise
        return self._acknowledge(command, receipt)

    def _unknown(self, operation_id):
        with immediate_transaction(self.engine) as connection:
            connection.execute(
                text(
                    "UPDATE main.identity_commands SET state='unknown', updated_at=:now, revision=revision+1 "
                    "WHERE operation_id=:id AND state='pending'"
                ),
                {"now": self.clock(), "id": operation_id},
            )

    def _reconcile(self, command):
        try:
            receipt = self.source_claim.original(command["operation_id"])
        except ProviderUnavailable:
            return {"state": "claim_needs_checking"}
        if receipt is None:
            return {"state": "claim_needs_checking"}
        invitation = command["idempotency_key"].rsplit(":", 1)[1]
        return self._acknowledge(command | {"result_id": invitation}, receipt)

    def _acknowledge(self, command, receipt):
        if (
            not isinstance(receipt, ClaimSourceReceipt)
            or receipt.operation_id != command["operation_id"]
            or receipt.operator_id != command["operator_id"]
            or receipt.access_epoch != command["access_epoch"]
        ):
            raise ProviderDenied()
        result = {
            "version": 1,
            "kind": "claim",
            "result_id": command["result_id"],
            "source_receipt_ref": receipt.receipt_ref,
        }
        with immediate_transaction(self.engine) as connection:
            original = (
                connection.execute(
                    text(
                        "SELECT state, result_json FROM main.identity_commands WHERE operation_id=:id"
                    ),
                    {"id": command["operation_id"]},
                )
                .mappings()
                .one()
            )
            if original["state"] == "succeeded":
                return json.loads(original["result_json"])
            now = self.clock()
            connection.execute(
                text(
                    "UPDATE main.identity_commands SET state='succeeded', result_json=:result, "
                    "source_receipt_ref=:receipt, updated_at=:now, revision=revision+1 "
                    "WHERE operation_id=:id AND state IN ('pending','unknown')"
                ),
                {
                    "result": json.dumps(result),
                    "receipt": receipt.receipt_ref,
                    "now": now,
                    "id": command["operation_id"],
                },
            )
            self._complete_pending_break_glass_claim(connection, command, receipt, now)
        return result

    def _complete_pending_break_glass_claim(self, connection, command, receipt, now: int) -> None:
        bg = (
            connection.execute(
                text(
                    "SELECT break_glass_id FROM main.break_glass_primary_transfers "
                    "WHERE operator_id=:op AND target_kind='rebind_email' "
                    "AND state='pending_claim' LIMIT 1"
                ),
                {"op": command["operator_id"]},
            )
            .mappings()
            .one_or_none()
        )
        if bg is None:
            return
        op_id = command["operator_id"]
        connection.execute(
            text(
                "UPDATE main.operators SET setup_state='active', updated_at=:now "
                "WHERE operator_id=:op"
            ),
            {"now": now, "op": op_id},
        )
        connection.execute(
            text(
                "UPDATE main.workspace_member_routing "
                "SET status='removed', updated_at=:now, source_revision=source_revision+1 "
                "WHERE operator_id=:op AND role='primary' AND status='active'"
            ),
            {"now": now, "op": op_id},
        )
        invite = (
            connection.execute(
                text(
                    "SELECT email_key, claimed_issuer, claimed_subject, claimed_at "
                    "FROM main.invitations WHERE invitation_id=:iid"
                ),
                {"iid": command["result_id"]},
            )
            .mappings()
            .one_or_none()
        )
        if (
            invite is not None
            and invite["claimed_issuer"]
            and invite["claimed_subject"]
            and receipt.member_id is not None
        ):
            max_rev = connection.scalar(
                text(
                    "SELECT COALESCE(max(source_revision), 0) "
                    "FROM main.workspace_member_routing WHERE operator_id=:op"
                ),
                {"op": op_id},
            )
            connection.execute(
                text(
                    "INSERT INTO main.workspace_member_routing ("
                    "routing_id, operator_id, invite_id, member_id, issuer, subject, "
                    "email_key, role, status, expires_at, reservation_expires_at, "
                    "claimed_at, updated_at, source_revision"
                    ") VALUES ("
                    ":rid, :op, NULL, :mid, :issuer, :sub, :ek, 'primary', 'active', "
                    "NULL, NULL, :claimed, :now, :rev)"
                ),
                {
                    "rid": str(uuid4()),
                    "op": op_id,
                    "mid": receipt.member_id,
                    "issuer": invite["claimed_issuer"],
                    "sub": invite["claimed_subject"],
                    "ek": invite["email_key"],
                    "claimed": invite["claimed_at"] or now,
                    "now": now,
                    "rev": int(max_rev) + 1,
                },
            )
        connection.execute(
            text(
                "UPDATE main.break_glass_primary_transfers "
                "SET state='completed', resolved_at=:now, revision=revision+1 "
                "WHERE break_glass_id=:bg AND state='pending_claim'"
            ),
            {"now": now, "bg": bg["break_glass_id"]},
        )
        self.audit(
            connection,
            "complete_break_glass_primary_transfer",
            "central-identity",
            {"break_glass_id": bg["break_glass_id"], "invitation_id": command["result_id"]},
            op_id,
        )

    def audit(self, connection, action, actor, facts, operator_id):
        connection.execute(
            text("""
            INSERT INTO main.admin_audit
                (audit_id, actor_ref, action, operator_id, recorded_at, safe_facts_json)
            VALUES (:id,:actor,:action,:operator,:now,:facts)
        """),
            {
                "id": str(uuid4()),
                "actor": actor,
                "action": action,
                "operator": operator_id,
                "now": self.clock(),
                "facts": json.dumps(facts),
            },
        )

    def _require_invitation_owner(self, central_cookie, connection, managed_id):
        owned = (
            connection.execute(
                text(
                    "SELECT cookie_hash, revoked_at, provider_valid_until, revocation_valid_until "
                    "FROM main.managed_identity_sessions WHERE managed_session_id=:id"
                ),
                {"id": managed_id},
            )
            .mappings()
            .one_or_none()
        )
        if (
            owned is None
            or owned["revoked_at"] is not None
            or self.clock() >= min(owned["provider_valid_until"], owned["revocation_valid_until"])
            or not compare_digest(owned["cookie_hash"], digest(central_cookie.get_secret_value()))
        ):
            raise ProviderDenied()

    def _replay_claim(self, connection, original, prior_hash):
        if original["request_hash"] != prior_hash:
            raise ProviderDenied()
        if original["state"] == "succeeded":
            return json.loads(original["result_json"])
        retained = dict(original)
        connection.rollback()
        return self._reconcile(retained)


def _prior_claim(connection, key, request_hash):
    prior = (
        connection.execute(
            text(
                "SELECT * FROM main.identity_commands WHERE kind='claim' AND idempotency_key=:key"
            ),
            {"key": key},
        )
        .mappings()
        .one_or_none()
    )
    if prior:
        if prior["request_hash"] != request_hash:
            raise ProviderDenied()
        return (
            json.loads(prior["result_json"])
            if prior["state"] == "succeeded"
            else {"state": "claim_needs_checking"}
        )
    return None
