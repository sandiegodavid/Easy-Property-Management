"""Registry-side invitation decisions. No provider or backup I/O under a writer."""

from hashlib import sha256
from types import SimpleNamespace
from uuid import uuid4
import json
import re

from sqlalchemy import text

from app.modules.hosted_admin.application.errors import AdminConflictError, AdminControlError
from app.modules.hosted_admin.infrastructure.automation import PROFILE_DOMAINS, Profile
from app.modules.hosted_admin.infrastructure.provision_ready import queue_invitation
from app.platform.sqlite_engine import immediate_transaction

_DOMAIN_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]*[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]*[a-z0-9])?)+$")


def mail_query(hosted_domain: str = PROFILE_DOMAINS[Profile.HOSTED]) -> str:
    if not _DOMAIN_RE.fullmatch(hosted_domain):
        raise ValueError("Invalid hosted domain")
    return (
        """SELECT b.*,j.authorization_ref,j.release_id,p.desired_policy_id,p.issuer,p.subject,p.setup_state,p.desired_access,p.revision AS assignment_rev,p.access_epoch AS live_epoch,j.deployment_id AS deployment,j.profile,j.workspace_id,
 i.invitation_id AS invitation,i.assignment_revision AS rev,i.access_epoch AS epoch,
 i.expires_at AS expires,i.state AS lifecycle,i.token_hash,i.operator_id AS operator,
 p.support_contact,p.email_key AS email,p.invited_email AS recipient,p.workspace_slug AS slug,
 'https://' || p.workspace_slug || '.' || m.public_base_domain AS origin,
 (coalesce(b.claim_phase,'') IN ('','expired','revoked','refused') AND j.state='succeeded' AND j.stage='ready' AND p.subject IS NULL AND p.desired_access='enabled'
 AND p.setup_state='ready_for_claim' AND p.access_epoch=i.access_epoch AND j.access_epoch=i.access_epoch
 AND p.revision=i.assignment_revision AND p.email_key=i.email_key AND c.state='active'
 AND d.state='applied' AND d.observed_release_id=j.release_id
 AND r.protection_state IN ('healthy','unchanged') AND r.source_epoch=i.access_epoch
 AND r.dirty_since IS NULL AND r.verified_at IS NOT NULL
 AND m.public_base_domain = CASE j.profile WHEN 'local_docker' THEN '"""
        + PROFILE_DOMAINS[Profile.LOCAL]
        + """' ELSE '"""
        + hosted_domain
        + """' END
 AND m.login_origin = 'https://login.' || m.public_base_domain
 AND NOT EXISTS(SELECT 1 FROM identity_commands x WHERE x.operator_id=p.operator_id
 AND x.kind='claim' AND x.state IN ('pending','unknown','succeeded'))
 AND NOT EXISTS(SELECT 1 FROM operations x WHERE x.operator_id=p.operator_id
 AND x.kind IN ('disable','retire') AND x.state!='failed')) AS eligible
 FROM invitation_outbox b JOIN invitations i USING(invitation_id)
 JOIN provisioning_jobs j ON j.operation_id=b.operation_id AND j.operator_id=i.operator_id
 JOIN control_meta m ON m.deployment_id=j.deployment_id
 JOIN operators p ON p.operator_id=i.operator_id AND j.workspace_id=p.workspace_id
 JOIN capacity_commitments c ON c.operator_id=p.operator_id AND c.workspace_id=p.workspace_id
 JOIN operations o ON o.operation_id=j.operation_id
 JOIN component_deployments d ON d.component_deployment_id=o.component_deployment_id
 JOIN workspace_recovery_status r ON r.operator_id=p.operator_id AND r.workspace_id=p.workspace_id
 JOIN admission_attempts a ON a.operation_id=j.operation_id AND a.review_ref=j.authorization_ref
 AND a.state='committed' """
    )


MAIL = mail_query()
LABELS = dict(
    pending="Queued",
    sending="Sending",
    accepted="Provider accepted",
    delivered="Delivery confirmed",
    bounced="Bounced",
    uncertain="Delivery uncertain",
    suppressed="Suppressed",
    failed="Delivery failed",
    expired="Expired",
    claimed="Claimed",
    revoked="Revoked",
)


def latest(db, op, deployment=None):
    query = (
        mail_query(deployment.domain)
        if deployment and deployment.profile == Profile.HOSTED
        else MAIL
    )
    return (
        db.execute(
            text(
                query
                + " WHERE b.operation_id=:op"
                + (" AND j.deployment_id=:dep AND j.profile=:profile" if deployment else "")
                + " ORDER BY b.generation DESC LIMIT 1"
            ),
            {
                "op": op,
                "dep": deployment.deployment_id if deployment else None,
                "profile": deployment.profile if deployment else None,
            },
        )
        .mappings()
        .first()
    )


def state(row, now):
    if row.lifecycle in ("revoked", "claimed"):
        return row.lifecycle
    if row.expires <= now or row.lifecycle == "expired":
        return "expired"
    return row.state


def summary(row, now):
    status = state(row, now)
    return dict(
        claim=row.claim_phase,
        status="Queued · Waiting to retry"
        if status == "pending" and row.retry_at and row.retry_at > now
        else LABELS[status],
        generation=row.generation,
        expires=row.expires,
        recipient=row.recipient,
        revision=row.rev,
        operator=row.operator,
        inbox=bool(row.profile == "local_docker" and row.eligible and status == "delivered"),
        reissue=bool(
            row.eligible
            and (
                status in ("expired", "delivered", "accepted", "failed")
                or (status == "revoked" and row.claim_phase in ("refused", "revoked"))
            )
            and (status == "expired" or row.state not in ("sending", "uncertain"))
        ),
    )


def audit(db, row, code, now, who="system:mail"):
    db.execute(
        text("""INSERT INTO admin_audit(audit_id,actor_ref,action,operator_id,operation_id,recorded_at,safe_facts_json)
    VALUES(:id,:actor,:code,:operator,:op,:now,:facts)"""),
        dict(
            id=str(uuid4()),
            actor=who,
            code=code,
            operator=row.operator,
            op=row.operation_id,
            now=now,
            facts=json.dumps(dict(generation=row.generation)),
        ),
    )


def reissue(control, actor, operator, data):
    with immediate_transaction(control.engine) as db:
        now = control.clock()
        control.verify_actor(db, actor, now=now, sensitive=True)
        op = db.scalar(
            text("""SELECT j.operation_id FROM provisioning_jobs j JOIN admission_attempts a USING(operation_id)
        WHERE j.operator_id=:id AND j.deployment_id=:deployment AND a.state='committed' AND j.state='succeeded'"""),
            dict(id=operator, deployment=actor.deployment_id),
        )
        row = latest(db, op, control.provisioning)
        revision = data.get("expectedRevision")
        key = data.get("idempotencyKey")
        if (
            not row
            or not isinstance(key, str)
            or not 1 <= len(key) <= 120
            or type(revision) is not int
            or not control.sender_key
        ):
            raise AdminConflictError("delivery_unavailable", "Refresh invitation status.")
        digest = sha256(json.dumps([op, key]).encode()).hexdigest()
        existing = db.execute(
            text("""SELECT i.assignment_revision FROM invitation_outbox b
            JOIN invitations i USING(invitation_id)
            WHERE b.operation_id=:op AND b.reissue_key=:key LIMIT 1"""),
            dict(op=op, key=digest),
        ).first()
        if existing is not None:
            if existing.assignment_revision - 1 == revision:
                return
            raise AdminConflictError(
                "idempotency_conflict",
                "Idempotency key was already used for a different revision.",
            )
        if revision != row.rev or not summary(row, now)["reissue"]:
            raise AdminConflictError(
                "delivery_changed", "Refresh invitation status before reissuing."
            )
        if db.scalar(
            text("""SELECT 1 FROM admin_audit WHERE operator_id=:id
            AND action='invitation_reissued' AND recorded_at>:start"""),
            dict(id=operator, start=now - 60000),
        ):
            raise AdminControlError(
                "reissue_limit", "Wait one minute before reissuing.", status=429
            )
        db.execute(
            text(
                """UPDATE invitations SET state='revoked',revision=revision+1 WHERE invitation_id=:id"""
            ),
            dict(id=row.invitation),
        )
        db.execute(
            text(
                "UPDATE operators SET revision=revision+1,updated_at=:now WHERE operator_id=:operator"
            ),
            dict(now=now, operator=operator),
        )
        next_generation = row.generation + 1
        queue_invitation(
            db,
            dict(row) | dict(op=op, now=now, rev=row.rev + 1),
            control.sender_key,
            next_generation,
            digest,
        )
        audit(
            db,
            SimpleNamespace(
                operator=row.operator, operation_id=row.operation_id, generation=next_generation
            ),
            "invitation_reissued",
            now,
            f"admin:{actor.principal_id}",
        )
