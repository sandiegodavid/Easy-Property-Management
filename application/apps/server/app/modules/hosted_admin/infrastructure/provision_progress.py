"""Safe progress reads and idempotent requests for the private worker."""

from hashlib import sha256
import json
from uuid import UUID, uuid5

from sqlalchemy import text

from app.modules.hosted_admin.application.errors import AdminConflictError, AdminControlError
from app.modules.hosted_admin.infrastructure.provision_worker import (
    OWNED,
    LABELS,
    record,
    transition,
)
from app.platform.hosted_contracts.values import Contract, CanonicalId, Revision, Explanation
from app.platform.sqlite_engine import immediate_transaction


class Action(Contract):
    expectedRevision: Revision
    actionKey: CanonicalId
    reason: Explanation


def _allowed(row):
    if not row or row.desired_access != "enabled" or row.access_epoch != row.current_epoch:
        return None
    if row.state == "waiting" and row.last_reason == "unknown_outcome":
        return "reconcile"
    if row.state == "needs_attention" and row.last_reason in (
        "retry_exhausted",
        "absence_verified",
    ):
        return "retry"
    return None


def progress(db, op):
    row = (
        db.execute(
            text("""SELECT j.*,p.desired_access,p.access_epoch AS current_epoch,p.revision AS current_revision,
        o.created_at,o.updated_at FROM provisioning_jobs j JOIN operators p USING(operator_id)
        JOIN operations o ON o.operation_id=j.operation_id WHERE j.operation_id=:op"""),
            {"op": op},
        )
        .mappings()
        .one()
    )
    events = (
        db.execute(
            text("""SELECT sequence,safe_summary,recorded_at FROM operation_events
        WHERE operation_id=:op ORDER BY sequence DESC LIMIT 30"""),
            {"op": op},
        )
        .mappings()
        .all()
    )
    completed = db.execute(
        text(
            "SELECT stage,recorded_at FROM provisioning_receipts "
            "WHERE operation_id=:op ORDER BY recorded_at, rowid"
        ),
        {"op": op},
    ).all()
    return dict(
        stage=LABELS.get(row.stage, "Verification"),
        state="disabled"
        if row.desired_access != "enabled" or row.current_epoch != row.access_epoch
        else row.state,
        revision=row.revision,
        started=row.created_at,
        updated=row.updated_at,
        nextDue=row.next_due_at,
        reason=row.last_reason,
        action=_allowed(row) if row.current_revision == row.assignment_revision else None,
        events=[dict(e) for e in reversed(events)],
        completed=[dict(label=LABELS[r.stage], at=r.recorded_at) for r in completed],
    )


def _check_previous(db, key, actor, digest):
    previous = db.execute(
        text("SELECT actor_ref,safe_facts_json FROM admin_audit WHERE audit_id=:id"), {"id": key}
    ).first()
    if not previous:
        return False
    if previous.actor_ref != actor or json.loads(previous.safe_facts_json).get("digest") != digest:
        raise AdminConflictError()
    return True


def enqueue(control, actor, op, kind, data):
    action = Action.model_validate(data)
    reason = action.reason.strip()
    if not reason or kind not in ("retry", "reconcile"):
        raise AdminControlError("invalid_action", "Provide a reason.", status=422)
    scope = control.provisioning
    if not scope:
        raise AdminConflictError()
    key = str(uuid5(UUID(scope.deployment_id), "action:" + action.actionKey))
    digest = sha256((op + kind + action.model_dump_json()).encode()).hexdigest()
    who = "admin:" + actor.principal_id
    with immediate_transaction(control.engine) as db:
        now = control.clock()
        control.verify_actor(db, actor, now=now, sensitive=True)
        if _check_previous(db, key, who, digest):
            return
        if db.scalar(
            text("""SELECT 1 FROM admin_audit WHERE operation_id=:op
            AND action=:action AND recorded_at>:start"""),
            dict(op=op, action=kind + "_requested", start=now - 60000),
        ):
            raise AdminControlError(
                "action_limit",
                "Wait one minute before requesting another check or retry.",
                status=429,
            )
        params = dict(
            op=op,
            profile=scope.profile.value,
            deployment=scope.deployment_id,
        )
        row = db.execute(text(OWNED + " AND j.operation_id=:op"), params).mappings().first()
        if _allowed(row) != kind or row.revision != action.expectedRevision:
            raise AdminConflictError("progress_changed", "Refresh progress before trying again.")
        db.execute(
            text("""UPDATE provisioning_jobs SET state='pending',next_due_at=:now,
            revision=revision+1,attempt=0,last_reason=:kind WHERE operation_id=:op"""),
            dict(now=now, kind=kind, op=op),
        )
        values = transition(
            row,
            now,
            kind + "_requested",
            "Check requested" if kind == "reconcile" else "Retry requested",
            actor=who,
            audit=key,
        )
        values["facts"] = json.dumps(
            json.loads(values["facts"]) | dict(digest=digest, admin_reason=reason)
        )
        record(db, values)
        db.execute(text("UPDATE control_meta SET registry_generation=registry_generation+1"))
