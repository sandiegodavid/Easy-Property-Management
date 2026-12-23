"""Compose hosted Settings with the Portfolio-owned unit query."""

from functools import partial

from app.modules.hosted_access.infrastructure.usage_accounting import UsageAccountingStore
from app.modules.portfolio.infrastructure.directory_reader import active_unit_count


def subscription_reader(usage: UsageAccountingStore):
    return partial(usage.read_subscription, active_unit_count)
