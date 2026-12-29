"""Publish the assignment attested by the initialization receipt in the Ready transaction."""

from sqlalchemy import text
from app.modules.hosted_access.application.source_contracts import initialization_id


def confirm_initial(db, operation_id, policy, now):
    result = db.execute(
        text("""UPDATE workspace_subscriptions AS s SET
      dispatch_status='confirmed',effective_policy_id=:pid,effective_plan_code=:plan_code,
      effective_policy_version=:policy_version,effective_max_units=:max_units,
      effective_max_members=:max_members,
      effective_storage_mode=:storage_mode,effective_lifecycle=:subscription_lifecycle,
      effective_starts_at=:subscription_effective_at,effective_expires_at=:subscription_expires_at,
      effective_policy_revision=1,effective_receipt_ref=:receipt,effective_confirmed_at=:now,
      updated_at=:now,revision=revision+1
      WHERE desired_assignment_revision=1 AND desired_policy_id=:pid
      AND desired_lifecycle=:subscription_lifecycle AND desired_effective_at=:subscription_effective_at
      AND desired_expires_at IS :subscription_expires_at AND dispatch_status='pending'
      AND EXISTS(SELECT 1 FROM operations o JOIN operators p USING(operator_id)
      JOIN workspace_policies w ON w.policy_id=p.desired_policy_id
      WHERE o.operation_id=:op AND o.kind='provision' AND o.operator_id=s.operator_id
      AND p.workspace_id=s.workspace_id AND p.access_epoch=o.access_epoch
      AND w.policy_id=:pid AND w.plan_code=:plan_code AND w.policy_version=:policy_version
      AND w.max_units IS :max_units AND w.max_members=:max_members
      AND w.storage_mode=:storage_mode AND w.usable_bytes IS NULL)
      """),
        policy.model_dump()
        | dict(
            pid=policy.policy_id,
            op=operation_id,
            now=now,
            receipt="source-receipt:" + initialization_id(operation_id),
        ),
    )
    if result.rowcount != 1:
        raise ValueError("Provisioned policy does not match the pending assignment")
