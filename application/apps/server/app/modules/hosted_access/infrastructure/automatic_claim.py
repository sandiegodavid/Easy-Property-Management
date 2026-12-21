"""Durable first sign-in. No source calls while holding a registry writer."""

from dataclasses import dataclass
from hmac import compare_digest
from uuid import uuid4
import json

from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.modules.hosted_access.application.managed_provider import (
    ProviderDenied,
    ProviderUnavailable,
)
from app.modules.hosted_access.infrastructure.central_attempts import digest
from app.modules.hosted_admin.infrastructure.automation import PROFILE_DOMAINS, Profile
from app.modules.hosted_admin.infrastructure.invitation_delivery import audit, mail_query
from app.platform.hosted_contracts.operations import SemanticConflict
from app.platform.sqlite_engine import immediate_transaction

WAIT = {"state": "claim_needs_checking"}
CLOSED = {"state": "claim_unavailable"}


@dataclass(frozen=True)
class VerifiedClaim:
    invitation: str
    token_hash: str
    operator: str
    issuer: str
    subject: str
    email_key: str
    profile: str


def read(db, invitation, *, hosted_domain: str = PROFILE_DOMAINS[Profile.HOSTED]):
    row = (
        db.execute(
            text(mail_query(hosted_domain) + " WHERE i.invitation_id=:id"), dict(id=invitation)
        )
        .mappings()
        .one_or_none()
    )
    if not row:
        raise ProviderDenied()
    return row


def fingerprint(row, subject):
    return digest(
        json.dumps(
            [
                row.deployment,
                row.operator,
                row.workspace_id,
                row.invitation,
                row.rev,
                row.epoch,
                row.issuer,
                subject,
                row.email,
                row.release_id,
                row.desired_policy_id,
                row.origin,
            ]
        )
    )


def reserve(db, proof, now, *, hosted_domain: str = PROFILE_DOMAINS[Profile.HOSTED]):
    row = read(db, proof.invitation, hosted_domain=hosted_domain)
    if (
        not proof.subject
        or not compare_digest(row.token_hash, proof.token_hash)
        or (row.operator, row.issuer, row.email, row.profile)
        != (proof.operator, proof.issuer, proof.email_key, proof.profile)
    ):
        raise ProviderDenied()
    signature = fingerprint(row, proof.subject)
    if row.claim_id:
        if row.claim_hash != signature:
            raise ProviderDenied()
        return row
    if (
        not row.eligible
        or row.expires <= now
        or row.lifecycle not in ("pending_delivery", "sent")
        or row.state not in ("sending", "uncertain", "accepted", "delivered")
        or not row.checkpoint_ref
        or db.scalar(
            text("SELECT 1 FROM operators WHERE issuer=:issuer AND subject=:subject"),
            dict(issuer=row.issuer, subject=proof.subject),
        )
    ):
        raise ProviderDenied()
    db.execute(
        text("""UPDATE invitation_outbox SET claim_id=:command,claim_hash=:hash,
    claim_phase='reserved',claim_subject=:subject,revision=revision+1 WHERE invitation_id=:id"""),
        dict(command=str(uuid4()), hash=signature, subject=proof.subject, id=row.invitation),
    )
    audit(db, row, "claim_reserved", now, "central-identity")
    return read(db, row.invitation, hosted_domain=hosted_domain)


def authorized(db, row, now):
    committed = row.claim_phase in ("committed", "active")
    valid = (
        (row.subject == row.claim_subject and row.lifecycle == "claimed")
        if committed
        else (
            row.subject is None
            and row.lifecycle in ("pending_delivery", "sent")
            and row.expires > now
        )
    )
    return (
        valid
        and row.claim_hash == fingerprint(row, row.claim_subject)
        and bool(
            db.scalar(
                text("""
    SELECT 1 FROM operators p JOIN provisioning_jobs j ON j.operator_id=p.operator_id
    JOIN capacity_commitments c ON c.operator_id=p.operator_id AND c.workspace_id=p.workspace_id
    JOIN workspace_recovery_status r ON r.operator_id=p.operator_id AND r.workspace_id=p.workspace_id
    JOIN operations o ON o.operation_id=j.operation_id
    JOIN component_deployments d ON d.component_deployment_id=o.component_deployment_id
    WHERE j.operation_id=:op AND j.state='succeeded' AND j.access_epoch=p.access_epoch
    AND p.access_epoch=:epoch AND p.revision=:rev AND p.desired_access='enabled'
    AND p.email_key=:email AND p.setup_state=:setup AND c.state='active'
    AND r.protection_state IN ('healthy','unchanged') AND r.source_epoch=p.access_epoch
    AND r.verified_at IS NOT NULL AND r.dirty_since IS NULL AND d.state='applied'
    AND d.desired_release_id=j.release_id AND d.observed_release_id=j.release_id
    AND NOT EXISTS(SELECT 1 FROM operations x WHERE x.operator_id=p.operator_id
    AND x.kind IN ('disable','retire') AND x.state!='failed')"""),
                dict(
                    op=row.operation_id,
                    epoch=row.epoch,
                    rev=row.rev + int(committed) + int(row.claim_phase == "active"),
                    setup="active" if row.claim_phase == "active" else "ready_for_claim",
                    email=row.email,
                ),
            )
        )
    )


def transition(db, row, phase, now, receipt=None):
    db.execute(
        text("""UPDATE invitation_outbox SET claim_phase=:phase,revision=revision+1,
    binding_receipt=CASE WHEN :phase='bound' THEN :ref ELSE binding_receipt END,
    activation_receipt=CASE WHEN :phase='active' THEN :ref ELSE activation_receipt END
    WHERE claim_id=:id"""),
        dict(id=row.claim_id, phase=phase, ref=receipt),
    )
    audit(db, row, "claim_" + phase, now, "central-identity")


def commit(db, row, now):
    p = dict(
        id=row.invitation,
        operator=row.operator,
        now=now,
        issuer=row.issuer,
        subject=row.claim_subject,
    )
    db.execute(
        text("""UPDATE invitations SET state='claimed',claimed_at=:now,claimed_issuer=:issuer,
    claimed_subject=:subject,revision=revision+1 WHERE invitation_id=:id"""),
        p,
    )
    db.execute(
        text("""UPDATE operators SET subject=:subject,updated_at=:now,revision=revision+1
    WHERE operator_id=:operator"""),
        p,
    )
    transition(db, row, "committed", now)


def activate(db, row, now, receipt):
    p = dict(op=row.operator, now=now, revision=receipt.revision, epoch=row.epoch)
    if (
        db.execute(
            text("""UPDATE operator_source_observations SET effective_enabled=1,
    source_revision=:revision,checked_at=:now,observed_at=:now,revision=revision+1
    WHERE operator_id=:op AND access_epoch=:epoch"""),
            p,
        ).rowcount
        != 1
    ):
        raise ProviderDenied()
    db.execute(
        text("""UPDATE operators SET setup_state='active',updated_at=:now,revision=revision+1
    WHERE operator_id=:op"""),
        p,
    )
    transition(db, row, "active", now, receipt.ref)


@dataclass(frozen=True)
class Receipt:
    command: str
    fingerprint: str
    enabled: bool
    revision: int
    ref: str


class Claims:
    def __init__(
        self, engine, clock, source, *, hosted_domain: str = PROFILE_DOMAINS[Profile.HOSTED]
    ):
        self.engine, self.clock, self.source = engine, clock, source
        self.hosted_domain = hosted_domain

    def reconcile(self, profile, *, after="", limit=-1):
        with self.engine.connect() as db:
            pending = db.scalars(
                text("""SELECT b.invitation_id FROM invitation_outbox b
            JOIN provisioning_jobs j USING(operation_id) WHERE j.profile=:profile
            AND b.claim_phase IN ('reserved','dispatching','unknown','bound','committed')
            AND b.invitation_id > :after ORDER BY b.invitation_id LIMIT :limit"""),
                dict(profile=profile, after=after, limit=limit),
            ).all()
        for identifier in pending:
            try:
                self.resume(identifier)
            except ProviderDenied, ProviderUnavailable, IntegrityError:
                continue
        return pending[-1] if pending and len(pending) == limit else ""

    def start(self, proof):
        try:
            with immediate_transaction(self.engine) as db:
                row = reserve(db, proof, self.clock(), hosted_domain=self.hosted_domain)
        except IntegrityError:
            raise ProviderDenied() from None
        return self.resume(row.invitation)

    def resume(self, identifier):
        for _ in range(6):
            with immediate_transaction(self.engine) as db:
                row = read(db, identifier, hosted_domain=self.hosted_domain)
                now = self.clock()
                phase = row.claim_phase
                if phase not in (
                    "reserved",
                    "dispatching",
                    "unknown",
                    "bound",
                    "committed",
                    "active",
                ):
                    return CLOSED
                if phase in ("dispatching", "unknown") and now >= row.expires:
                    break
                if not authorized(db, row, now):
                    return self._hold(db, row, now)
                if phase == "active":
                    return {"result_id": identifier, "source_receipt_ref": row.activation_receipt}
                if phase == "bound":
                    commit(db, row, now)
                    continue
                if phase == "reserved":
                    transition(db, row, "dispatching", now)
            if not self._effect(row):
                return WAIT
        else:
            return WAIT
        return self._resolve_expiry(row)

    def _resolve_expiry(self, row):
        try:
            receipt = self.source.lookup(row)
        except ProviderUnavailable, TimeoutError, OSError:
            return WAIT
        except ProviderDenied, SemanticConflict:
            receipt = False
        with immediate_transaction(self.engine) as db:
            live = read(db, row.invitation, hosted_domain=self.hosted_domain)
            now = self.clock()
            if live.revision != row.revision or live.claim_id != row.claim_id or now < live.expires:
                return WAIT
            return self._hold(db, live, now, absent=receipt is None)

    def _hold(self, db, row, now, *, absent=False):
        if row.claim_phase == "reserved" or absent:
            terminal = "revoked"
            if now >= row.expires:
                terminal = "expired"
            elif row.desired_access == "enabled" and row.epoch == row.live_epoch:
                terminal = "refused"
            transition(db, row, terminal, now)
            db.execute(
                text("""UPDATE invitations SET state=:state,revision=revision+1
                WHERE invitation_id=:id AND state IN ('sent','pending_delivery')"""),
                dict(state="revoked" if terminal == "refused" else terminal, id=row.invitation),
            )
        elif row.claim_phase != "active":
            transition(db, row, "attention", now)
        return CLOSED

    def _effect(self, row):
        enabling = row.claim_phase == "committed"
        receipt = self._request(row, enabling)
        with immediate_transaction(self.engine) as db:
            live = read(db, row.invitation, hosted_domain=self.hosted_domain)
            now = self.clock()
            expected = ("committed",) if enabling else ("dispatching", "unknown")
            if live.claim_phase not in expected:
                return True
            if not authorized(db, live, now):
                if not enabling and now >= live.expires:
                    return True
                self._hold(db, live, now)
                return True
            if receipt is None:
                if live.claim_phase == "dispatching":
                    transition(db, live, "unknown", now)
                return False
            if (
                not isinstance(receipt, Receipt)
                or receipt.command != live.claim_id
                or receipt.fingerprint != live.claim_hash
                or receipt.enabled is not enabling
                or not receipt.ref
                or receipt.revision != (3 if enabling else 2)
            ):
                transition(db, live, "attention", now)
                return True
            if enabling:
                activate(db, live, now, receipt)
            else:
                transition(db, live, "bound", now, receipt.ref)
            return True

    def _request(self, row, enabling):
        try:
            if enabling:
                return self.source.activate(row)
            if row.claim_phase == "reserved":
                return self.source.bind(row)
            return self.source.original(row)
        except ProviderDenied, SemanticConflict:
            return False
        except ProviderUnavailable, TimeoutError, OSError:
            return None
