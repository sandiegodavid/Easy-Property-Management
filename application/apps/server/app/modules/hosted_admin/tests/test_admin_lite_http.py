"""H04.3 Admin-lite HTTP API and SharedIdentityManifest v2 gateway allowlist tests."""

from __future__ import annotations

from pathlib import Path
import re
from uuid import uuid4

from fastapi.testclient import TestClient
from pydantic import ValidationError
import pytest
from sqlalchemy import text

from app.modules.host_agent.application.auth_routes import (
    ADMIN_IDENTITY_ROUTES,
    ADMIN_LITE_ROUTES,
    ADMIN_H07_ROUTES,
    SharedIdentityManifest,
)
from app.modules.host_agent.application.capacity import CapacitySnapshot
from app.modules.host_agent.application.ingress import IngressProjection
from app.modules.host_agent.infrastructure.auth_projection import (
    VerifiedAuthEndpoint,
    _uri_pattern,
    auth_config,
)
from app.modules.host_agent.infrastructure.gateway import GatewaySettings
from app.modules.hosted_access.api.admin_identity import build_admin_identity_app
from app.modules.hosted_access.tests.test_identity_contracts import setup
from app.modules.hosted_admin.infrastructure.admin_control import (
    AdminControlService,
    SourceObservationReading,
)
from app.modules.hosted_admin.infrastructure.automation import (
    Deployment,
    Profile,
    Qualification,
    InstalledRelease,
)
from app.modules.hosted_admin.infrastructure.capacity_store import (
    record_capacity_snapshot,
    register_capacity_profile,
)
from app.modules.hosted_admin.infrastructure.policy_bootstrap import (
    PILOT_V1_USABLE_BYTES,
    bootstrap_pilot_v1_policy,
)
from app.modules.hosted_admin.infrastructure.schema_store import DeploymentMetadata, bind_deployment
from app.modules.hosted_admin.tests.test_admin_control import (
    RELEASE_ID,
    capacity_profile,
    free_budget,
    host_resources,
)
from app.platform.sqlite_engine import immediate_transaction

pytest_plugins = ("app.modules.hosted_access.tests.test_admin_sessions",)

APPLICATION = Path(__file__).resolve().parents[6]
DEPLOYMENT_ID = "00000000-0000-4000-8000-000000000201"
MANIFEST_ID = "00000000-0000-4000-8000-000000000202"
ENDPOINT_ID = "00000000-0000-4000-8000-000000000203"
HASH_A = "a" * 64
HTTP_OK = 200
HTTP_CREATED = 201
HTTP_BAD_REQUEST = 400
HTTP_UNAUTHORIZED = 401
HTTP_CONFLICT = 409
HTTP_UNPROCESSABLE = 422
EXPECTED_V2_ADMIN_ROUTES = 11
EXPECTED_USAGE_BYTES = 12_345


def _seed_admin_control(service, tick, domain="epmdemo.xyz") -> tuple[AdminControlService, str]:
    now = tick[0]
    with immediate_transaction(service.engine) as connection:
        bind_deployment(
            connection,
            DeploymentMetadata(
                deployment_id=DEPLOYMENT_ID,
                public_base_domain=domain,
                login_origin=f"https://login.{domain}",
                registry_generation=1,
                created_at=100,
            ),
            application_directory=APPLICATION,
        )
        policy, _ = bootstrap_pilot_v1_policy(
            connection, created_at=100, application_directory=APPLICATION
        )
        connection.execute(
            text(
                "INSERT INTO main.qualified_releases ("
                "release_id, component, artifact_kind, artifact_digest, artifact_ref, "
                "compatibility_manifest_ref, compatibility_manifest_sha256, "
                "business_schema_revision, access_schema_revision, recovery_schema_revision, "
                "qualification_ref, state, qualified_at, revision"
                ") VALUES ("
                ":id, 'operator', 'oci_image', :digest, 'operator-image:v1', "
                "'manifest-v1', :mhash, 'biz_1', 'access_0001_initial', 'rec_1', "
                "'qual-v1', 'qualified', 100, 1"
                ")"
            ),
            {"id": RELEASE_ID, "digest": "d" * 64, "mhash": "f" * 64},
        )
        profile = capacity_profile()
        budget = free_budget()
        register_capacity_profile(connection, profile, budget, created_at=100)
        total, available, shared_observed = host_resources(operator_slots=4)
        record_capacity_snapshot(
            connection,
            CapacitySnapshot(
                revision=1,
                observed_at=now - 10_000,
                complete=True,
                profile_ref=profile.reference,
                profile_revision=profile.revision,
                total=total,
                available=available,
                shared_observed=shared_observed,
            ),
        )
    control = AdminControlService(
        service.engine,
        clock=lambda: tick[0],
        issuer=service.provider.setup.realm.alias,
        application_directory=APPLICATION,
        provisioning=Deployment(profile=Profile.HOSTED, deployment_id=DEPLOYMENT_ID),
        source_inspector=lambda _op, _ws, _ep: SourceObservationReading(
            effective_enabled=False,
            usage_bytes=EXPECTED_USAGE_BYTES,
            usable_bytes=PILOT_V1_USABLE_BYTES,
            source_revision=2,
            observed_at=tick[0] - 100,
        ),
    )
    return control, policy.policy_id


def _sign_in(browser: TestClient, token, tick) -> str:
    now = tick[0]
    tick[0] -= 20_000
    start = browser.get("/auth/start")
    tick[0] = now
    assert start.status_code == HTTP_OK
    complete = browser.post(
        "/auth/complete",
        json={"attemptId": start.json()["attemptId"], "token": token.get_secret_value()},
        headers={"Origin": setup().origins.admin},
    )
    assert complete.status_code == HTTP_OK
    return complete.json()["csrfToken"]


def _create_payload(boot_data: dict, *, operator_id: str, slug: str, key: str) -> dict:
    return {
        "idempotencyKey": key,
        "expectedRevision": boot_data["registryGeneration"],
        "operatorId": operator_id,
        "displayName": "Redwood Properties",
        "email": f"{slug}@example.invalid",
        "slug": slug,
        "supportContact": "support@epmdemo.xyz",
        "releaseId": RELEASE_ID,
        "policyId": boot_data["freePolicy"]["policy_id"],
        "admissionCommitment": boot_data["admissionCommitment"],
        "initialData": "empty",
    }


def test_admin_lite_http_create_list_detail_and_refresh(composition):
    service, token, tick, _, _ = composition
    service.provider.setup.origins = setup().origins
    control, _ = _seed_admin_control(service, tick)
    browser = TestClient(
        build_admin_identity_app(service, admin_control=control),
        base_url=setup().origins.admin,
    )

    assert browser.get("/api/admin/bootstrap").status_code == HTTP_UNAUTHORIZED
    assert browser.get("/api/admin/operators").status_code == HTTP_UNAUTHORIZED

    csrf = _sign_in(browser, token, tick)
    admin_headers = {"Origin": setup().origins.admin, "X-CSRF-Token": csrf}

    boot = browser.get("/api/admin/bootstrap")
    assert boot.status_code == HTTP_OK
    assert boot.headers["cache-control"] == "no-store"
    boot_data = boot.json()
    assert boot_data["provisioning"]["automationMode"] == "disabled"
    assert boot_data["provisioning"]["environment"] == "hosted"
    assert boot_data["deploymentId"] == DEPLOYMENT_ID
    assert boot_data["freePolicy"]["usable_bytes"] == PILOT_V1_USABLE_BYTES
    assert len(boot_data["qualifiedOperatorReleases"]) == 1

    operator_id = str(uuid4())
    create_body = _create_payload(
        boot_data, operator_id=operator_id, slug="redwood", key="http-create-1"
    )
    assert (
        browser.post(
            "/api/admin/operators", json=create_body, headers={"Origin": setup().origins.admin}
        ).status_code
        == HTTP_UNAUTHORIZED
    )
    assert (
        browser.post(
            "/api/admin/operators",
            json=create_body,
            headers={"Origin": "https://evil.invalid", "X-CSRF-Token": csrf},
        ).status_code
        == HTTP_UNAUTHORIZED
    )

    forged = browser.post(
        "/api/admin/operators",
        json=create_body | {"profile": "local_docker"},
        headers=admin_headers,
    )
    assert forged.status_code == HTTP_UNPROCESSABLE
    created = browser.post("/api/admin/operators", json=create_body, headers=admin_headers)
    assert created.status_code == HTTP_CREATED
    replayed = browser.post("/api/admin/operators", json=create_body, headers=admin_headers)
    assert replayed.status_code == HTTP_CREATED
    assert replayed.json() == created.json()

    conflict = browser.post(
        "/api/admin/operators",
        json={**create_body, "slug": "redwood-other"},
        headers=admin_headers,
    )
    assert conflict.status_code == HTTP_CONFLICT

    listed = browser.get("/api/admin/operators?limit=10")
    assert listed.status_code == HTTP_OK
    assert listed.json()["directory"]["data"]["matching_total"] == 1
    assert browser.get("/api/admin/operators/not-a-uuid").status_code == HTTP_BAD_REQUEST

    detail = browser.get(f"/api/admin/operators/{operator_id}")
    assert detail.status_code == HTTP_OK
    assert detail.json()["operator"]["slug"] == "redwood"

    refreshed = browser.post(
        f"/api/admin/operators/{operator_id}/refresh",
        json={"idempotencyKey": "refresh-1", "expectedRevision": 1},
        headers=admin_headers,
    )
    assert refreshed.status_code == HTTP_OK
    assert refreshed.json()["state"] == "succeeded"
    detail_after = browser.get(f"/api/admin/operators/{operator_id}").json()
    assert detail_after["operator"]["usage"]["data"]["used_bytes"] == EXPECTED_USAGE_BYTES


def test_admin_lite_http_invitations_and_delivery(composition):
    service, token, tick, _, _ = composition
    service.provider.setup.origins = setup().origins
    control, _ = _seed_admin_control(service, tick)
    browser = TestClient(
        build_admin_identity_app(service, admin_control=control),
        base_url=setup().origins.admin,
    )
    csrf = _sign_in(browser, token, tick)
    admin_headers = {"Origin": setup().origins.admin, "X-CSRF-Token": csrf}

    boot_data = browser.get("/api/admin/bootstrap").json()
    operator_id = str(uuid4())
    create_body = _create_payload(
        boot_data, operator_id=operator_id, slug="sequoia", key="http-create-seq"
    )
    assert (
        browser.post("/api/admin/operators", json=create_body, headers=admin_headers).status_code
        == HTTP_CREATED
    )

    invite_req = {"idempotencyKey": "invite-1", "expectedRevision": 1}
    assert (
        browser.post(
            f"/api/admin/operators/{operator_id}/invitations",
            json=invite_req,
            headers=admin_headers,
        ).status_code
        == HTTP_CONFLICT
    )
    with immediate_transaction(service.engine) as conn:
        conn.execute(
            text(
                "UPDATE main.component_deployments SET state='applied', "
                "observed_release_id=:rel, observation_ref='host:1', observed_at=:now "
                "WHERE operator_id=:op"
            ),
            {"rel": RELEASE_ID, "now": tick[0], "op": operator_id},
        )
        conn.execute(
            text("UPDATE main.operators SET setup_state='ready_for_claim' WHERE operator_id=:op"),
            {"op": operator_id},
        )
    issued = browser.post(
        f"/api/admin/operators/{operator_id}/invitations",
        json=invite_req,
        headers=admin_headers,
    )
    assert issued.status_code == HTTP_CREATED
    inv_id = issued.json()["invitationId"]
    assert issued.json()["token"] is not None
    replayed_inv = browser.post(
        f"/api/admin/operators/{operator_id}/invitations",
        json=invite_req,
        headers=admin_headers,
    )
    assert replayed_inv.status_code == HTTP_OK
    assert replayed_inv.json()["token"] is None

    delivered = browser.post(
        f"/api/admin/operators/{operator_id}/invitations/{inv_id}/delivered",
        json={"expectedRevision": 1},
        headers=admin_headers,
    )
    assert delivered.status_code == HTTP_OK
    assert delivered.json()["state"] == "sent"


def test_shared_identity_manifest_v2_and_gateway_uuid_patterns():
    base = dict(
        component_id=MANIFEST_ID,
        artifact_sha256=HASH_A,
        private_endpoint_id=ENDPOINT_ID,
        central_origin="https://login.epmdemo.xyz",
        admin_origin="https://admin.epmdemo.xyz",
        owning_login_origin="https://login.epmdemo.xyz",
    )
    with pytest.raises(ValidationError):
        SharedIdentityManifest(
            **base,
            route_policy="separate_exact_host_method_allowlists_v1",
            admin_routes=ADMIN_LITE_ROUTES,
        )
    with pytest.raises(ValidationError):
        SharedIdentityManifest(
            **base,
            route_policy="separate_exact_host_method_allowlists_v2",
            admin_routes=ADMIN_IDENTITY_ROUTES,
        )

    v4 = SharedIdentityManifest(
        **base,
        route_policy="separate_exact_host_method_allowlists_v4",
        admin_routes=ADMIN_H07_ROUTES,
    )
    close = "/api/admin/operators/attempts/{operation_id}/resolve-or-close"
    assert ("POST", close) in v4.admin_routes
    assert re.fullmatch(_uri_pattern(close), close.format(operation_id=MANIFEST_ID))
    assert not re.fullmatch(_uri_pattern(close), close.format(operation_id="bad"))
    manifest_v2 = SharedIdentityManifest(
        **base,
        route_policy="separate_exact_host_method_allowlists_v2",
        admin_routes=ADMIN_LITE_ROUTES,
    )
    assert len(manifest_v2.admin_routes) == EXPECTED_V2_ADMIN_ROUTES

    endpoint = VerifiedAuthEndpoint(
        manifest=manifest_v2,
        address="172.18.0.10",
        port=8443,
        tls_name="admin.internal",
        admin_assets=("/assets/admin.js",),
    )
    config = auth_config(
        IngressProjection(records=()),
        GatewaySettings(admin_socket=Path("/run/epm/caddy.sock"), gateway_uid=900),
        shared=endpoint,
        login_origin="https://login.epmdemo.xyz",
    )
    routes = config["apps"]["http"]["servers"]["gateway"]["routes"]
    admin_routes = [
        route
        for route in routes
        if route.get("match", [{}])[0].get("host") == ["admin.epmdemo.xyz"]
    ]
    assert len(admin_routes) == EXPECTED_V2_ADMIN_ROUTES + 2

    detail_re = re.compile(_uri_pattern("/api/admin/operators/{operator_id}"))
    assert detail_re.fullmatch(f"/api/admin/operators/{DEPLOYMENT_ID}")
    assert detail_re.fullmatch(f"/api/admin/operators/{DEPLOYMENT_ID}?foo=1")
    assert not detail_re.fullmatch("/api/admin/operators/ABCDEF00-0000-4000-8000-000000000201")
    assert not detail_re.fullmatch("/api/admin/operators/../session")
    assert not detail_re.fullmatch("/api/admin/operators/not-a-uuid")
    assert not detail_re.fullmatch(f"/api/admin/operators/{DEPLOYMENT_ID}/extra")

    delivered_re = re.compile(
        _uri_pattern("/api/admin/operators/{operator_id}/invitations/{invitation_id}/delivered")
    )
    assert delivered_re.fullmatch(
        f"/api/admin/operators/{DEPLOYMENT_ID}/invitations/{MANIFEST_ID}/delivered"
    )
    assert not delivered_re.fullmatch(
        f"/api/admin/operators/{DEPLOYMENT_ID}/invitations/bad/delivered"
    )


def test_review_http(composition):
    service, token, tick, _, _ = composition
    service.provider.setup.origins = setup().origins
    control, _ = _seed_admin_control(service, tick, "stedana.com")
    control.qualification = Qualification(
        deployment=control.provisioning,
        host_id=DEPLOYMENT_ID,
        valid_until=tick[0] + 1_000_000,
        revision=1,
        route_slots=2,
        worker_verified=True,
        recovery_verified=True,
        delivery_verified=True,
        routes_verified=True,
        rollout_verified=True,
        eligible_emails=("oak@example.invalid",),
        releases=(
            InstalledRelease(
                release_id=RELEASE_ID, digest="d" * 64, seed_digest="a" * 64, seed_bytes=1000
            ),
        ),
    )
    browser = TestClient(
        build_admin_identity_app(service, admin_control=control), base_url=setup().origins.admin
    )
    headers = {"Origin": setup().origins.admin, "X-CSRF-Token": _sign_in(browser, token, tick)}
    status = browser.get("/api/admin/bootstrap").json()["provisioning"]
    assert status["automationMode"] == "review"
    assert status["blockers"] == []
    assert RELEASE_ID in status["samples"]
    pair = dict(operationId=str(uuid4()), idempotencyKey=str(uuid4()))
    draft = pair | dict(
        displayName="Oak",
        slug="oak",
        email="oak@example.invalid",
        supportContact="help@example.invalid",
        initialData="synthetic",
        releaseId=RELEASE_ID,
    )
    path = "/api/admin/operators"
    assert browser.post(path + "/preview", json=draft).status_code == HTTP_UNAUTHORIZED
    assert (
        browser.post(path + "/preview", json=draft | {"plan": "paid"}, headers=headers).status_code
        == HTTP_UNPROCESSABLE
    )
    preview = browser.post(path + "/preview", json=draft, headers=headers)
    assert preview.status_code == HTTP_OK, preview.text
    assert preview.json()["workspaceUrl"] == "https://oak.stedana.com"
    body = draft | dict(reviewRef=preview.json()["reviewRef"], automaticInvite=True)
    original = control.qualification
    pin = original.releases[0].model_copy(update={"seed_digest": "b" * 64})
    control.qualification = original.model_copy(update={"releases": (pin,)})
    changed = browser.post(path, json=body, headers=headers)
    assert changed.status_code == HTTP_CONFLICT
    assert "sample bundle" in changed.json()["message"]
    control.qualification = original
    created = browser.post(path, json=body, headers=headers)
    assert created.status_code == HTTP_CREATED, created.text
    assert browser.get(created.headers["location"]).json() == created.json()
    resolve = path + "/attempts/" + pair["operationId"] + "/resolve-or-close"
    assert browser.post(resolve, json=pair, headers=headers).json() == created.json()
    assert (
        browser.get(path + "/" + created.json()["operatorId"]).json()["operator"]["setup_state"]
        == "pending"
    )
    for _ in range(2):
        assert browser.post("/api/admin/capacity/refresh", headers=headers, json={}).json() == {
            "state": "pending"
        }
    with service.engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM capacity_refresh_requests")) == 1
        assert (
            db.scalar(
                text("SELECT count(*) FROM admin_audit WHERE action='request_capacity_refresh'")
            )
            == 1
        )
    from app.modules.hosted_admin.infrastructure.provision_worker import Worker, Host, Uncertain

    worker = Worker(
        control.engine,
        Host(control.provisioning, DEPLOYMENT_ID),
        control.qualification,
        control.clock,
    )
    assert worker.once()
    assert worker.publish(worker.claim(), Uncertain())
    location = created.headers["location"]
    progress = browser.get(location).json()["progress"]
    assert progress["action"] == "reconcile"
    action = dict(
        expectedRevision=progress["revision"],
        reason="Inspect existing storage",
        actionKey=str(uuid4()),
    )
    assert (
        browser.post(location + "/retry", json=action, headers=headers).status_code == HTTP_CONFLICT
    )
    assert browser.post(location + "/reconcile", json=action).status_code == HTTP_UNAUTHORIZED
    for _ in range(2):
        assert (
            browser.post(location + "/reconcile", json=action, headers=headers).status_code == 202
        )
    assert browser.get(location).json()["progress"]["action"] is None


def test_deployment_custom_domain_validation_and_admin_entry_loader(tmp_path):
    from cryptography.hazmat.primitives.asymmetric.x25519 import X25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
    from pydantic import ValidationError

    from app.modules.hosted_access.infrastructure.admin_entry import (
        AdminDeployment,
        _load_provisioning_config,
    )

    dep_id = "905d8ac7-5ee2-4dbe-b848-d94894f7d25b"
    assert Deployment(profile=Profile.HOSTED, deployment_id=dep_id).domain == "stedana.com"
    candidate = Deployment(
        profile=Profile.HOSTED, deployment_id=dep_id, custom_domain="epmdemo.xyz"
    )
    assert candidate.domain == "epmdemo.xyz"
    for bad in ("https://epmdemo.xyz", "EPMDEMO.XYZ", "epmdemo.xyz/path", "localhost"):
        with pytest.raises(ValidationError):
            Deployment(profile=Profile.HOSTED, deployment_id=dep_id, custom_domain=bad)

    qual_path = tmp_path / "qualification.json"
    qual = Qualification(
        deployment=candidate,
        host_id=dep_id,
        valid_until=9_999_999_999_999,
        revision=1,
        releases=(
            InstalledRelease(
                release_id="2848c333-3413-46cb-a43b-32900d0ec0da",
                digest="6" * 64,
            ),
        ),
        eligible_emails=("demoa.epm@gmail.com",),
        route_slots=4,
        worker_verified=True,
        recovery_verified=True,
        delivery_verified=True,
        routes_verified=True,
        rollout_verified=True,
    )
    qual_path.write_text(qual.model_dump_json(), encoding="utf-8")
    qual_path.chmod(0o600)

    pub_path = tmp_path / "sender-public"
    pub_bytes = (
        X25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    )
    pub_path.write_bytes(pub_bytes)
    pub_path.chmod(0o600)

    cfg = AdminDeployment(
        database=tmp_path / "admin.sqlite",
        writer_lock=tmp_path / "writer.lock",
        setup=tmp_path / "setup.json",
        provider_configuration=tmp_path / "provider.json",
        bearer_file=tmp_path / "bearer",
        mail_key_file=tmp_path / "mail-key",
        deployment_id=dep_id,
        application_directory=tmp_path,
        support_contact="support@epmdemo.xyz",
        public_base_domain="epmdemo.xyz",
        qualification_file=qual_path,
        sender_public_key_file=pub_path,
    )
    loaded_dep, loaded_qual, loaded_key = _load_provisioning_config(cfg)
    assert loaded_dep == candidate
    assert loaded_qual == qual
    assert loaded_key is not None
    assert loaded_key.public_bytes(Encoding.Raw, PublicFormat.Raw) == pub_bytes
