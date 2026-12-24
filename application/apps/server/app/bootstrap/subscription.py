"""Compose hosted subscription reads and transactional Portfolio admission."""

from contextlib import contextmanager
from functools import partial
from time import time_ns

from app.modules.hosted_access.api.unit_capacity import confirmed_decision
from app.modules.hosted_access.application.standalone_policy import (
    HostedEntitlementUnavailableError,
    StandaloneUnlimitedPolicy,
)
from app.modules.hosted_access.application.unit_capacity import CapacitySnapshot
from app.platform.api_errors import workspace_unavailable
from app.platform.workspace_guard import (
    WorkspaceGuardContentionError,
    WorkspaceGuardUnavailableError,
)

from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.portfolio.infrastructure.directory_reader import active_unit_count


restore_counter = active_unit_count


def subscription_reader(usage: UsageAccountingStore):
    return partial(usage.read_subscription, active_unit_count)


@contextmanager
def inventory_admission(app):
    """Hold the source policy guard until the owning business transaction exits."""
    source = getattr(app.state, "entitlement_policy", None)
    if isinstance(source, StandaloneUnlimitedPolicy):
        yield None
        return
    guard = getattr(app.state, "workspace_guard", None)
    if guard is None:
        raise workspace_unavailable("Workspace coordination is unavailable.")
    try:
        with guard.acquire(timeout_seconds=5):
            try:
                policy = source.read() if source is not None else None
            except HostedEntitlementUnavailableError:
                policy = None

            def stage(count):
                snapshot = CapacitySnapshot(count(), policy)

                def validate():
                    confirmed_decision(snapshot.evaluate(count(), now=time_ns() // 1_000_000))

                return validate

            yield stage
    except (WorkspaceGuardContentionError, WorkspaceGuardUnavailableError) as error:
        raise workspace_unavailable("Workspace coordination is unavailable.") from error
