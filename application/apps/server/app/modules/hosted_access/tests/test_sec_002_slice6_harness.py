"""Focused tests for SEC-002 Slice 6 non-production multi-user fixture harness guards."""

from __future__ import annotations

import sys
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.modules.hosted_access.infrastructure.destination_identity import DestinationIdentity
from app.modules.hosted_access.infrastructure.dev_team_harness import (
    COOKIES,
    HARNESS_OPT_IN_ENV,
    assert_non_production_harness_allowed,
    multi_user_fixture_harness,
)


def _write_headers(client: TestClient, origin: str) -> dict[str, str]:
    cookie = client.cookies.get(COOKIES.operator)
    assert cookie is not None
    return {"Origin": origin, "X-EPM-CSRF": DestinationIdentity.csrf_token(cookie)}


def test_harness_hard_blocked_in_production_even_with_opt_in():
    with pytest.raises(RuntimeError, match="forbidden when EPM_ENV=production"):
        assert_non_production_harness_allowed({"EPM_ENV": "production", HARNESS_OPT_IN_ENV: "1"})
    with pytest.raises(RuntimeError, match="forbidden when EPM_ENV=production"):
        assert_non_production_harness_allowed({"EPM_ENV": " PROD ", HARNESS_OPT_IN_ENV: "1"})


def test_harness_requires_explicit_opt_in_flag():
    with pytest.raises(RuntimeError, match=HARNESS_OPT_IN_ENV):
        assert_non_production_harness_allowed({"EPM_ENV": "development"})
    with pytest.raises(RuntimeError, match=HARNESS_OPT_IN_ENV):
        assert_non_production_harness_allowed({})


def test_harness_server_entrypoint_fails_closed_without_opt_in(tmp_path, monkeypatch):
    scripts_dir = str(Path(__file__).resolve().parents[6] / "scripts")
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)
    import multi_user_harness_server

    monkeypatch.delenv(HARNESS_OPT_IN_ENV, raising=False)
    monkeypatch.delenv("EPM_ENV", raising=False)
    with pytest.raises(RuntimeError, match=HARNESS_OPT_IN_ENV):
        multi_user_harness_server.test_serve_multi_user_harness(tmp_path)


def test_harness_seeds_all_four_roles_and_live_switching(tmp_path):
    env = {"EPM_ENV": "test", HARNESS_OPT_IN_ENV: "1"}
    with multi_user_fixture_harness(tmp_path, env=env) as state:
        with TestClient(state.app, base_url=state.origin) as client:
            ready = client.get("/__test__/ready")
            assert ready.status_code == 200
            members = ready.json()["members"]
            assert set(members.keys()) == {"primary", "administrator", "editor", "reader"}

            for role in ("primary", "administrator", "editor", "reader"):
                sw = client.get(f"/__test__/switch/{role}", follow_redirects=False)
                assert sw.status_code == 303
                boot = client.get("/api/operator/bootstrap")
                assert boot.status_code == 200
                current = boot.json()["currentMember"]
                assert current["role"] == role
                assert current["memberId"] == members[role]


def test_harness_invite_claim_transfer_break_glass_veto_and_restore(tmp_path):
    env = {"EPM_ENV": "test", HARNESS_OPT_IN_ENV: "1"}
    with multi_user_fixture_harness(tmp_path, env=env) as state:
        with TestClient(state.app, base_url=state.origin) as client:
            members = client.get("/__test__/ready").json()["members"]
            assert client.get("/__test__/switch/primary", follow_redirects=False).status_code == 303

            # 1. Invite + real DestinationIdentity claim
            inv = client.post(
                "/api/hosted/team/invites",
                headers=_write_headers(client, state.origin),
                json={
                    "email": "taylor.new@example.invalid",
                    "displayName": "Taylor New",
                    "role": "editor",
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert inv.status_code == 201, inv.text
            claimed = client.post(
                "/__test__/invite-claim",
                json={
                    "inviteUrl": inv.json()["inviteUrl"],
                    "email": "taylor.new@example.invalid",
                },
            )
            assert claimed.status_code == 200, claimed.text
            new_member_id = claimed.json()["memberId"]
            assert claimed.json()["displayName"] == "Taylor New"

            # 2. Primary transfer with real /__test__/step-up grants
            begin_init = client.post(
                "/api/hosted/team/primary-transfer/begin-initiate",
                headers=_write_headers(client, state.origin),
                json={"toMemberId": members["administrator"]},
            )
            assert begin_init.status_code == 200, begin_init.text
            grant_init = client.post(
                "/__test__/step-up",
                json={"challengeId": begin_init.json()["challengeId"]},
            ).json()["grant"]
            initiated = client.post(
                "/api/hosted/team/primary-transfer",
                headers=_write_headers(client, state.origin),
                json={
                    "toMemberId": members["administrator"],
                    "challengeId": begin_init.json()["challengeId"],
                    "recentAuthGrant": grant_init,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert initiated.status_code == 201, initiated.text
            transfer_id = initiated.json()["transferId"]

            # Switch to Administrator and verify export is denied before acceptance
            assert (
                client.get("/__test__/switch/administrator", follow_redirects=False).status_code
                == 303
            )
            denied_export = client.post(
                "/api/hosted/settings/export",
                headers=_write_headers(client, state.origin),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert denied_export.status_code == 403

            begin_acc = client.post(
                f"/api/hosted/team/primary-transfer/{transfer_id}/begin-accept",
                headers=_write_headers(client, state.origin),
            )
            assert begin_acc.status_code == 200, begin_acc.text
            grant_acc = client.post(
                "/__test__/step-up",
                json={"challengeId": begin_acc.json()["challengeId"]},
            ).json()["grant"]
            accepted = client.post(
                f"/api/hosted/team/primary-transfer/{transfer_id}/accept",
                headers=_write_headers(client, state.origin),
                json={
                    "challengeId": begin_acc.json()["challengeId"],
                    "recentAuthGrant": grant_acc,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert accepted.status_code == 200, accepted.text
            assert (
                client.get("/api/operator/bootstrap").json()["currentMember"]["role"] == "primary"
            )

            # New Primary can export workspace
            ok_export = client.post(
                "/api/hosted/settings/export",
                headers=_write_headers(client, state.origin),
                json={"passphrase": "correct-horse-battery-staple"},
            )
            assert ok_export.status_code == 200
            assert len(ok_export.content) > 64

            # 3. Stage break-glass + Primary veto
            staged = client.post(
                "/__test__/stage-break-glass",
                json={"targetMemberId": members["primary"], "reasonRef": "harness-consent-01"},
            )
            assert staged.status_code == 200, staged.text
            bg_id = staged.json()["breakGlassId"]
            begin_veto = client.post(
                f"/api/hosted/team/break-glass/{bg_id}/begin-veto",
                headers=_write_headers(client, state.origin),
            )
            assert begin_veto.status_code == 200, begin_veto.text
            grant_veto = client.post(
                "/__test__/step-up",
                json={"challengeId": begin_veto.json()["challengeId"]},
            ).json()["grant"]
            vetoed = client.post(
                f"/api/hosted/team/break-glass/{bg_id}/veto",
                headers=_write_headers(client, state.origin),
                json={
                    "challengeId": begin_veto.json()["challengeId"],
                    "recentAuthGrant": grant_veto,
                    "idempotencyKey": str(uuid4()),
                },
            )
            assert vetoed.status_code == 200, vetoed.text
            bg_state = client.get("/__test__/break-glass-state").json()["transfers"]
            assert bg_state[0]["state"] == "vetoed"

            # 4. Remove invited member + simulate restore
            removed = client.request(
                "DELETE",
                f"/api/hosted/team/members/{new_member_id}",
                headers=_write_headers(client, state.origin),
                json={"idempotencyKey": str(uuid4())},
            )
            assert removed.status_code == 200, removed.text
            restored = client.post("/__test__/simulate-restore")
            assert restored.status_code == 200
            assert client.get("/api/operator/bootstrap").status_code == 401
            assert (
                client.get(
                    f"/__test__/session-cookie/{new_member_id}", follow_redirects=False
                ).status_code
                == 404
            )
