from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from uuid import uuid4

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.modules.finance.api.late_fee_router import build_router
from app.modules.finance.application.late_fee_ports import NightlyAssessmentAttempt
from app.modules.hosted_recovery.infrastructure.nightly_assessment_status import (
    MAX_STATUS_BYTES,
    NightlyAssessmentStatusStore,
)

CUTOFF = datetime(2026, 11, 29, 0, 15, tzinfo=UTC)


def _store(tmp_path, **overrides):
    return NightlyAssessmentStatusStore(
        tmp_path,
        **{
            "workspace_id": str(uuid4()),
            "source_generation": 1,
            "is_current_source": lambda: True,
            **overrides,
        },
    )


def test_latest_attempt_survives_reopen_and_is_bound_to_workspace_and_incarnation(tmp_path):
    store = _store(tmp_path)
    assert store.read() is None
    old = NightlyAssessmentAttempt(CUTOFF, CUTOFF, "completed")
    new = NightlyAssessmentAttempt(
        CUTOFF + timedelta(days=1), CUTOFF + timedelta(days=1, seconds=30), "timed_out"
    )
    store.publish(old)
    store.publish(new)
    store.publish(old)
    reopened = _store(tmp_path, workspace_id=str(store.workspace_id))
    assert reopened.read() == new
    assert store.path.stat().st_mode & 0o777 == 0o600
    assert _store(tmp_path).read() is None
    assert (
        _store(tmp_path, workspace_id=str(store.workspace_id), source_generation=2).read() is None
    )
    stale = _store(tmp_path, workspace_id=str(store.workspace_id), is_current_source=lambda: False)
    assert stale.read() is None
    stale.publish(NightlyAssessmentAttempt(new.cutoff, new.completed_at, "failed"))
    assert reopened.read() == new


@pytest.mark.parametrize(
    "content", [b"{", b" " * (MAX_STATUS_BYTES + 1), b'{"customer":"never return this"}']
)
def test_unreadable_record_returns_unavailable(tmp_path, content):
    store = _store(tmp_path)
    store.path.write_bytes(content)
    store.path.chmod(0o600)
    assert store.read() is None


def test_read_only_projection_exposes_attempt_without_scope_or_protection_fields(tmp_path):
    store = _store(tmp_path)
    app = FastAPI()
    app.include_router(
        build_router(
            object(),
            SimpleNamespace(ready=True, error=None, can_write=False),
            nightly_assessment_reader=store.read,
        )
    )
    with TestClient(app) as client:
        url = "/api/late-fees/nightly-status"
        assert client.get(url).json() == {"attempt": None}
        store.publish(NightlyAssessmentAttempt(CUTOFF, CUTOFF, "failed"))
        response = client.get(url)
        assert response.status_code == 200
        assert response.headers["cache-control"] == "no-store"
        assert response.json() == {
            "attempt": {
                "outcome": "failed",
                "cutoff": "2026-11-29T00:15:00Z",
                "completedAt": "2026-11-29T00:15:00Z",
            }
        }
        assert client.post(url).status_code == 405
