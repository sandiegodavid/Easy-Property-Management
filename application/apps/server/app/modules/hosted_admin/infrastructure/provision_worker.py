"""One serialized provisioning effect per host. No external calls under a writer."""

from dataclasses import dataclass
from hashlib import sha256
import json
import logging
from random import SystemRandom
from threading import Event, Lock, Thread
from uuid import UUID, uuid4, uuid5

from sqlalchemy import text

from app.modules.hosted_admin.infrastructure.automation import Deployment, Effect, Receipt
from app.platform.sqlite_engine import immediate_transaction

LEASE_MS = 90_000
RENEW_SECONDS = 30
RETRIES = (30_000, 120_000, 600_000)
NEXT = {"reserve": "prepare", "prepare": "initialize", "initialize": "verify", "verify": "protect"}
LABELS = {
    "reserve": "Verify reservation",
    "prepare": "Prepare storage",
    "initialize": "Initialize workspace",
    "verify": "Verify service",
    "protect": "Verify recovery",
    "ready": "Ready for claim",
}
LOG = logging.getLogger(__name__)

# Require the reviewed, committed authorization. Legacy operation state is never authority.
ASSIGNMENTS = """
SELECT j.*,c.reserved_json,p.desired_access,p.access_epoch AS current_epoch,o.request_hash,o.effect_reference,
 r.artifact_digest,p.support_contact,p.workspace_slug,p.email_key,p.issuer,p.desired_policy_id AS policy_id,
 wp.plan_code,wp.policy_version,wp.max_units,wp.max_members,wp.storage_mode,
 ws.desired_lifecycle AS subscription_lifecycle,
 ws.desired_effective_at AS subscription_effective_at,
 ws.desired_expires_at AS subscription_expires_at,
 d.component_deployment_id
FROM provisioning_jobs j JOIN operations o USING(operation_id)
JOIN admission_attempts a ON a.operation_id=j.operation_id AND a.review_ref=j.authorization_ref
 AND a.principal_id=o.actor_principal_id AND a.idempotency_key=o.idempotency_key
 AND a.profile=j.profile AND a.deployment_id=j.deployment_id AND a.state='committed'
JOIN operators p ON p.operator_id=j.operator_id AND p.workspace_id=j.workspace_id
JOIN workspace_policies wp ON wp.policy_id=p.desired_policy_id
JOIN workspace_subscriptions ws ON ws.operator_id=p.operator_id AND ws.workspace_id=p.workspace_id
JOIN capacity_commitments c ON c.operator_id=p.operator_id AND c.workspace_id=p.workspace_id
JOIN component_deployments d ON d.component_deployment_id=o.component_deployment_id
 AND d.operator_id=p.operator_id AND d.workspace_id=p.workspace_id
 AND d.desired_release_id=j.release_id AND d.deployment_id=j.deployment_id
JOIN qualified_releases r ON r.release_id=j.release_id AND r.state='qualified'
WHERE j.mode='automatic' AND j.deployment_id=:deployment AND j.profile=:profile
"""
OWNED = (
    ASSIGNMENTS
    + """
 AND p.subject IS NULL AND p.desired_access='enabled' AND p.access_epoch=j.access_epoch
 AND p.revision=j.assignment_revision AND p.setup_state IN ('pending','preparing','needs_attention')
 AND o.kind='provision' AND o.operator_id=p.operator_id AND o.access_epoch=j.access_epoch
 AND o.state NOT IN ('succeeded','failed') AND c.state='pending'
 AND NOT EXISTS(SELECT 1 FROM operations m WHERE m.kind='maintenance_release'
 AND m.state NOT IN ('succeeded','failed'))
 AND NOT EXISTS(SELECT 1 FROM operations x WHERE x.operator_id=j.operator_id
 AND x.kind IN ('disable','retire') AND x.state!='failed')
"""
)


class Uncertain(Exception):
    """No authoritative result. Never dispatch based on this outcome."""


class Retryable(Exception):
    """The authority proved no effect occurred."""


class Disagreement(Exception):
    """Resource ownership or receipt mismatch."""


@dataclass(frozen=True)
class Host:
    deployment: Deployment
    host_id: str

    def params(self):
        return dict(
            deployment=self.deployment.deployment_id,
            profile=self.deployment.profile.value,
            host=self.host_id,
        )


def intent(row, scope, *, fence):
    effect_id = str(uuid5(UUID(row.operation_id), f"{row.stage}:{row.assignment_revision}"))
    digest = sha256(
        json.dumps(
            [
                effect_id,
                scope.profile.value,
                scope.deployment_id,
                row.operator_id,
                row.release_id,
                row.request_hash,
                row.artifact_digest,
                row.host_id,
                row.workspace_id,
                row.access_epoch,
                row.seed_digest,
            ]
        ).encode()
    ).hexdigest()
    return Effect(
        deployment=scope,
        host_id=row.host_id,
        operator_id=row.operator_id,
        workspace_id=row.workspace_id,
        operation_id=row.operation_id,
        stage=row.stage,
        target_revision=row.assignment_revision,
        access_epoch=row.access_epoch,
        fence=fence,
        effect_id=effect_id,
        fingerprint=digest,
    )


def record(db, params):
    db.execute(
        text("""INSERT INTO operation_events
        (operation_id,sequence,event_code,safe_summary,recorded_at)
        SELECT :op,COALESCE(MAX(sequence),0)+1,:code,:summary,:now
        FROM operation_events WHERE operation_id=:op"""),
        params,
    )
    db.execute(
        text("""UPDATE operations SET updated_at=:now, revision=revision+1,
        state=:status,error_code=:reason,effect_reference=:ref,result_json=coalesce(:result,result_json) WHERE operation_id=:op"""),
        {"result": None} | params,
    )
    db.execute(
        text("""INSERT INTO admin_audit
        (audit_id,actor_ref,action,operator_id,operation_id,recorded_at,safe_facts_json)
        VALUES (:audit,:actor,:code,:operator,:op,:now,:facts)"""),
        params,
    )


def transition(row, now, code, summary, **changes):
    values = dict(
        op=row.operation_id,
        operator=row.operator_id,
        now=now,
        code=code,
        summary=summary,
        actor="system:provision",
        audit=str(uuid4()),
        status="running",
        reason=None,
        ref=row.effect_reference,
    )
    values.update(changes)
    values["facts"] = json.dumps(
        dict(
            stage=row.stage,
            before=row.state,
            after=values["status"],
            reason=values["reason"],
            reference=values["ref"],
        )
    )
    return values


@dataclass
class Job:
    row: object
    effect: Effect
    owner: str
    revision: int

    def params(self, now):
        return dict(
            op=self.effect.operation_id,
            owner=self.owner,
            fence=self.effect.fence,
            revision=self.revision,
            now=now,
            until=now + LEASE_MS,
        )


def _candidate(db, params):
    return (
        db.execute(
            text(
                OWNED
                + """
        AND j.host_id=:host AND (j.stage IN ('reserve','prepare','initialize','verify') OR (j.stage='protect' AND :can_protect=1))
        AND ((j.state='pending' AND j.next_due_at<=:now)
          OR (j.state='running' AND j.lease_until<=:now))
        AND NOT EXISTS(SELECT 1 FROM provisioning_jobs b WHERE b.host_id=:host
            AND b.state='running' AND b.lease_until>:now)
        ORDER BY j.state DESC,coalesce(j.lease_until,j.next_due_at),j.operation_id LIMIT 1
        """
            ),
            params,
        )
        .mappings()
        .first()
    )


def _schedule(job, now, result):
    row = job.row
    params = job.params(now) | dict(
        stage=row.stage, state="needs_attention", due=None, attempt=row.attempt
    )
    if isinstance(result, Receipt):
        if row.stage == "protect":
            params.update(stage="ready", state="succeeded", attempt=0)
            label = "Local only" if row.profile == "local_docker" else "Off-host"
            return params | transition(
                row,
                now,
                "step_verified",
                f"{label} recovery verified. Ready for claim. Invitation queued.",
                status="succeeded",
                ref=result.evidence_ref,
            )
        params.update(stage=NEXT[row.stage], state="pending", due=now, attempt=0)
        return params | transition(
            row, now, "step_verified", LABELS[row.stage] + " verified", ref=result.evidence_ref
        )
    reason = "ownership_mismatch"
    if isinstance(result, Retryable) and row.last_reason == "reconcile":
        return params | transition(
            row,
            now,
            "absence_verified",
            "No effect found. Retry is safe.",
            status="needs_attention",
            reason="absence_verified",
        )
    if isinstance(result, Retryable):
        reason = "retry_exhausted"
        if row.attempt < len(RETRIES):
            delay = RETRIES[row.attempt]
            params.update(
                state="pending",
                attempt=row.attempt + 1,
                due=now + delay + SystemRandom().randrange(delay // 10),
            )
            return params | transition(
                row, now, "retry_scheduled", "Temporary failure. Retry scheduled."
            )
    if isinstance(result, Uncertain):
        reason = "unknown_outcome"
        params.update(state="waiting")
    return params | transition(
        row,
        now,
        reason,
        "Check the original outcome."
        if reason == "unknown_outcome"
        else "Setup paused for review.",
        status="unknown" if reason == "unknown_outcome" else "needs_attention",
        reason=reason,
    )


class Worker:
    def __init__(self, engine, host: Host, adapter, clock, *, sender_key=None):
        self.sender_key = sender_key
        if adapter.deployment != host.deployment:
            raise ValueError("Wrong adapter deployment")
        self.engine = engine
        self.host = host
        self.adapter = adapter
        self.clock = clock
        self.owner = str(uuid4())
        self._lease_lock = Lock()

    def claim(self):
        with immediate_transaction(self.engine) as db:
            now = self.clock()
            row = _candidate(
                db, self.host.params() | dict(now=now, can_protect=self.sender_key is not None)
            )
            if row is None:
                return None
            job = Job(
                row,
                intent(row, self.host.deployment, fence=row.fence + 1),
                self.owner,
                row.revision + 1,
            )
            updated = db.execute(
                text("""UPDATE provisioning_jobs SET state='running',
                lease_owner=:owner,lease_until=:until,fence=:fence,revision=:revision
                WHERE operation_id=:op AND revision=:revision-1 AND fence=:fence-1"""),
                job.params(now),
            )
            if not updated.rowcount:
                return None
            ref = job.effect.effect_id + ":" + job.effect.fingerprint
            if (
                row.state == "running" or row.attempt or row.last_reason in ("retry", "reconcile")
            ) and row.effect_reference != ref:
                params = _schedule(job, now, Disagreement())
                db.execute(
                    text("""UPDATE provisioning_jobs SET state='needs_attention',
                    lease_owner=NULL,lease_until=NULL,last_reason=:reason,revision=revision+1
                    WHERE operation_id=:op"""),
                    params,
                )
                record(db, params)
                db.execute(
                    text("UPDATE control_meta SET registry_generation=registry_generation+1")
                )
                return None
            if not row.fence:
                db.execute(
                    text("UPDATE control_meta SET registry_generation=registry_generation+1")
                )
            record(db, transition(row, now, "step_claimed", LABELS[row.stage], ref=ref))
            return job

    def _current(self, db, job, now):
        return (
            db.execute(
                text(
                    OWNED
                    + """ AND j.host_id=:host AND j.operation_id=:op AND j.state='running'
            AND j.lease_owner=:owner AND j.fence=:fence AND j.revision=:revision
            AND j.lease_until>:now AND o.effect_reference=:intent"""
                ),
                self.host.params()
                | job.params(now)
                | dict(intent=job.effect.effect_id + ":" + job.effect.fingerprint),
            )
            .mappings()
            .first()
        )

    def renew(self, job):
        with self._lease_lock:
            with immediate_transaction(self.engine) as db:
                now = self.clock()
                if not self._current(db, job, now):
                    return False
                db.execute(
                    text(
                        "UPDATE provisioning_jobs SET lease_until=:until,revision=revision+1 "
                        "WHERE operation_id=:op"
                    ),
                    job.params(now),
                )
            job.revision += 1
            return True

    def _validated(self, db, row, result, now):
        from app.modules.host_agent.application.assignment_contracts import Assignment

        proof = result.protection
        scope = self.host.deployment
        assignment = Assignment.from_registry(row, scope.domain)
        refs = dict(
            db.execute(
                text(
                    "SELECT stage,evidence_ref FROM provisioning_receipts WHERE operation_id=:op AND target_revision=:rev"
                ),
                dict(op=row.operation_id, rev=row.assignment_revision),
            ).all()
        )
        expected = {
            stage: stage + ":" + assignment.digest for stage in ("prepare", "initialize", "verify")
        }
        expected["reserve"] = "commitment:" + row.operator_id
        if (
            not proof
            or refs != expected
            or proof.operator_point == proof.control_point
            or proof.profile != scope.profile
            or proof.assignment != assignment.digest
            or proof.reference != result.evidence_ref
            or not now - LEASE_MS <= proof.verified <= now
            or max(proof.captured, proof.control_captured) > proof.verified
        ):
            return Disagreement()
        return result

    def publish(self, job, result):
        with immediate_transaction(self.engine) as db:
            now = self.clock()
            current = self._current(db, job, now)
            if not current:
                return False
            if isinstance(result, Receipt) and current.stage == "protect":
                result = self._validated(db, current, result, now)
            if isinstance(result, Receipt):
                if not result.matches(job.effect):
                    result = Disagreement()
                else:
                    db.execute(
                        text("""INSERT INTO provisioning_receipts
                        (effect_id,operation_id,stage,target_revision,fingerprint,fence,evidence_ref,recorded_at)
                        VALUES (:effect_id,:operation_id,:stage,:target_revision,:fingerprint,:fence,:ref,:now)"""),
                        job.effect.model_dump() | dict(ref=result.evidence_ref, now=now),
                    )
            params = _schedule(job, now, result)
            db.execute(
                text("""UPDATE provisioning_jobs SET lease_owner=NULL,lease_until=NULL,
                stage=:stage,state=:state,attempt=:attempt,next_due_at=:due,last_reason=:reason,
                revision=revision+1 WHERE operation_id=:op"""),
                params,
            )
            if not isinstance(result, Receipt):
                params["ref"] = job.effect.effect_id + ":" + job.effect.fingerprint
                params["facts"] = json.dumps(
                    json.loads(params["facts"]) | dict(reference=params["ref"])
                )
            if params["state"] == "succeeded":
                from app.modules.hosted_admin.infrastructure.provision_ready import finalize

                params["result"] = finalize(db, current, result, self.sender_key, now)
            record(db, params)
            if params["state"] in ("waiting", "needs_attention") or job.row.last_reason in (
                "retry",
                "reconcile",
            ):
                db.execute(
                    text("UPDATE control_meta SET registry_generation=registry_generation+1")
                )
            if params["state"] == "needs_attention":
                LOG.warning("Provisioning paused %s %s", job.effect.operation_id, job.effect.stage)
            return True

    def _run(self, job, lost):
        effect = job.effect
        if effect.stage == "reserve":
            return Receipt(effect=effect, evidence_ref="commitment:" + effect.operator_id)
        if lost.is_set():
            raise Uncertain()
        found = self.adapter.inspect(effect)
        if found is not None:
            return found
        if job.row.last_reason == "reconcile":
            return Retryable()
        with self._lease_lock, self.engine.connect() as db:
            if lost.is_set() or not self._current(db, job, self.clock()):
                raise Uncertain()
        return self.adapter.apply(effect)

    def once(self):
        job = self.claim()
        if job is None:
            return False
        stop, lost = Event(), Event()
        thread = Thread(target=self._heartbeat, args=(job, stop, lost), daemon=True)
        thread.start()
        try:
            outcome = self._run(job, lost)
            if not isinstance(outcome, Receipt | Retryable):
                outcome = Uncertain()
        except (Retryable, Disagreement) as exc:
            outcome = exc
        except Exception as exc:
            LOG.warning(
                "Provisioning step failed unexpectedly %s %s (%s)",
                job.effect.operation_id,
                job.effect.stage,
                type(exc).__name__,
            )
            outcome = Uncertain()
        finally:
            stop.set()
            thread.join()
        return not lost.is_set() and self.publish(job, outcome)

    def _heartbeat(self, job, stop, lost):
        while not stop.wait(RENEW_SECONDS):
            try:
                if self.renew(job):
                    continue
            except Exception:
                LOG.error("Provisioning heartbeat unavailable")
            lost.set()
            return
