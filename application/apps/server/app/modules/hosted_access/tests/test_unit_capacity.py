"""SUB-003 Slice 1. Decisions never reserve capacity or authorize a business write."""

from dataclasses import replace
from unittest.mock import Mock

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.platform.api_errors import register_api_error_handlers
from app.modules.hosted_access.api.unit_capacity import capacity_router
from app.modules.hosted_access.application.standalone_policy import (
    HostedEffectivePolicy,
    HostedEntitlementUnavailableError,
    StandaloneUnlimitedPolicy,
)
from app.modules.hosted_access.application.unit_capacity import CapacitySnapshot


def growth():
    return HostedEffectivePolicy(
        policy_id="00000000-0000-4000-8000-000000000001",
        plan_code="growth",
        policy_version=1,
        max_units=25,
        storage_mode="unmetered_fair_use",
        lifecycle="active",
        effective_at=100,
        expires_at=None,
        policy_revision=7,
    )


@pytest.mark.parametrize(
    ("plan", "limit"),
    [
        ("starter", 10),
        ("growth", 25),
        ("professional", 50),
        ("business", 100),
        ("trial", 100),
        ("custom", 2),
    ],
)
def test_last_slot_preview_and_staged_recount(plan, limit):
    policy = replace(growth(), plan_code=plan, max_units=limit)
    snapshot = CapacitySnapshot(limit - 1, policy)
    last = snapshot.preview(1, now=100)
    assert last.allowed and last.available == 1 and last.resulting == limit
    assert last == snapshot.evaluate(limit, now=100)
    staged = snapshot.evaluate(limit + 1, now=100)
    assert staged.reason == "unit_limit_exceeded" and staged.excess == 1
    assert staged == snapshot.preview(2, now=100)
    assert CapacitySnapshot(limit, policy).preview(1, now=100).available == 0


@pytest.mark.parametrize(("delta", "excess"), [(0, 7), (-2, 5), (-7, 0), (-8, 0), (1, 8)])
def test_overage_allows_only_non_growth(delta, excess):
    decision = CapacitySnapshot(32, growth()).preview(delta, now=100)
    assert decision.allowed == (delta <= 0)
    assert decision.excess == excess and decision.required == max(0, delta)
    assert decision.available == 0


@pytest.mark.parametrize(
    "policy", [StandaloneUnlimitedPolicy(), replace(growth(), plan_code="pilot", max_units=None)]
)
def test_explicit_unlimited(policy):
    result = CapacitySnapshot(100, policy).preview(1, now=100)
    assert result.allowed and result.resulting == 101 and result.excess == 0
    assert result.limit is result.available is None


@pytest.mark.parametrize("lifecycle", ["trial", "grace", "active"])
def test_subscription_window_rechecked_before_capacity(lifecycle):
    policy = replace(growth(), lifecycle=lifecycle, expires_at=200)
    snapshot = CapacitySnapshot(25, policy)
    assert snapshot.preview(1, now=99).reason == "subscription_restricted"
    assert snapshot.preview(1, now=199).reason == "unit_limit_exceeded"
    assert snapshot.evaluate(26, now=200).reason == "subscription_restricted"
    assert snapshot.evaluate(24, now=200).reason == "subscription_restricted"


@pytest.mark.parametrize("lifecycle", ["expired", "cancelled"])
def test_inactive_access_precedes_overage(lifecycle):
    result = CapacitySnapshot(32, replace(growth(), lifecycle=lifecycle)).preview(1, now=100)
    assert result.reason == "subscription_restricted"


def test_missing_terms_never_mean_unlimited():
    snapshot = CapacitySnapshot(1, replace(growth(), max_units=None))
    assert snapshot.preview(1, now=100).reason == "hosted_entitlement_unavailable"
    assert not CapacitySnapshot.capture(None, lambda: 0).preview(1, now=100).allowed
    with pytest.raises(ValueError):
        snapshot.preview(-2, now=100)
    with pytest.raises(ValueError):
        snapshot.preview(True, now=100)


def test_preview_http_outcomes_and_single_live_read():
    app = FastAPI()
    register_api_error_handlers(app)
    count = Mock(return_value=23)
    runtime = Mock(ready=True, error=None)
    runtime.is_module_blocked.return_value = False
    app.include_router(capacity_router(runtime, count))
    source = Mock()
    app.state.entitlement_policy = source
    source.read.side_effect = [
        growth(),
        replace(growth(), max_units=27, policy_revision=8),
        replace(growth(), lifecycle="expired"),
        HostedEntitlementUnavailableError("private"),
    ]
    with TestClient(app) as client:
        path = "/api/portfolio/unit-capacity?delta=4"
        conflict = client.get(path)
        assert conflict.status_code == 409
        detail = conflict.json()["detail"]
        assert detail["code"] == detail["reason"] == "unit_limit_exceeded"
        assert detail["outcome"] == "rejected"
        assert (detail["current"], detail["required"], detail["available"]) == (23, 4, 2)
        assert (detail["resulting"], detail["excess"], detail["policy_revision"]) == (27, 2, 7)
        assert "policy_id" not in detail
        allowed = client.get(path)
        assert allowed.status_code == 200 and allowed.json()["policy_revision"] == 8
        assert allowed.headers["cache-control"] == "no-store"
        restricted = client.get(path)
        assert (
            restricted.status_code == 403
            and restricted.json()["detail"]["code"] == "subscription_restricted"
        )
        missing = client.get(path)
        assert (
            missing.status_code == 503
            and missing.json()["detail"]["code"] == "hosted_entitlement_unavailable"
        )
        assert "private" not in missing.text and missing.json()["detail"]["excess"] is None
        assert missing.json()["detail"]["outcome"] == "rejected"
        invalid = client.get("/api/portfolio/unit-capacity?delta=1.5")
        assert invalid.status_code == 422
        assert invalid.json()["detail"]["code"] == "request_validation"
        runtime.ready = False
        unavailable = client.get(path)
        assert unavailable.status_code == 503
        assert unavailable.json()["detail"]["code"] == "workspace_unavailable"
        assert set(unavailable.json()["detail"]) == {"code", "message"}
        assert count.call_count == source.read.call_count == 4
