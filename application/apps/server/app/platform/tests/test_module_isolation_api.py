"""Slice 2 tests: router-level isolation, read-only vs blocked modes, Home degradation & probes."""

from __future__ import annotations

from http import HTTPStatus
import json
from pathlib import Path
from uuid import uuid4

from fastapi.testclient import TestClient

from app.bootstrap.api import create_app
from app.modules.hosted_access.infrastructure.health_probes import _make_handler
from app.modules.workspace.application.service import LocalConfig, WorkspaceService


def _create_workspace_config(tmp_path: Path) -> Path:
    config = tmp_path / "workspace-config.json"
    workspace = tmp_path / "workspace"
    config.write_text(json.dumps({"localWorkspacePath": str(workspace)}), encoding="utf-8")
    WorkspaceService(LocalConfig(config, workspace)).initialize()
    return config


def _client_headers() -> dict[str, str]:
    return {"Origin": "http://127.0.0.1:8000"}


def test_finance_tier2_blocks_direct_nested_and_transitive_routes_while_home_degrades(
    tmp_path: Path, monkeypatch
) -> None:
    config = _create_workspace_config(tmp_path)
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_finance_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("FIN-007 conflict")),
    )

    with TestClient(
        create_app(config),
        base_url="http://127.0.0.1:8000",
        headers=_client_headers(),
    ) as client:
        # Unrelated modules stay 200 OK.
        assert client.get("/api/properties").status_code == HTTPStatus.OK
        assert client.get("/api/providers").status_code == HTTPStatus.OK

        # Bootstrap surfaces safe non-PII degradedModules.
        boot = client.get("/api/operator/bootstrap")
        assert boot.status_code == HTTPStatus.OK
        degraded = boot.json()["degradedModules"]
        assert len(degraded) == 1
        assert degraded[0]["module"] == "finance"
        assert degraded[0]["accessMode"] == "blocked"
        assert degraded[0]["label"] == "Money"

        # Direct Finance routes AND nested lease-scoped Finance routes return 503 module_degraded.
        for path in (
            "/api/prepaid-checks",
            "/api/expense-categories",
            f"/api/leases/{uuid4()}/security-deposit",
        ):
            res = client.get(path)
            assert res.status_code == HTTPStatus.SERVICE_UNAVAILABLE, path
            assert res.json()["detail"]["code"] == "module_degraded"
            assert res.json()["detail"]["module"] == "finance"

        # Composed Home returns 200 OK with money degraded (never $0.00) and inventory available.
        home = client.get("/api/operator/home?fromOn=2026-12-01&throughOn=2026-12-31")
        assert home.status_code == HTTPStatus.OK
        home_body = home.json()
        assert home_body["money"]["status"] == "unavailable"
        assert home_body["inventory"]["status"] == "available"


def test_vendors_tier2_allows_read_only_get_with_header_and_blocks_writes(
    tmp_path: Path, monkeypatch
) -> None:
    config = _create_workspace_config(tmp_path)
    monkeypatch.setattr(
        "app.platform.product_migrations.validate_vendor_all_data",
        lambda _conn: (_ for _ in ()).throw(ValueError("VEND-001 drift")),
    )

    with TestClient(
        create_app(config),
        base_url="http://127.0.0.1:8000",
        headers=_client_headers(),
    ) as client:
        # Safe GET stays 200 OK with X-EPM-Module-Degraded header.
        read_res = client.get("/api/providers")
        assert read_res.status_code == HTTPStatus.OK
        assert read_res.headers.get("X-EPM-Module-Degraded") == "vendors"

        # Write is blocked with 503 module_degraded.
        write_res = client.post(
            "/api/provider-categories",
            json={"displayName": "Plumbing", "idempotencyKey": str(uuid4())},
        )
        assert write_res.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert write_res.json()["detail"]["code"] == "module_degraded"
        assert write_res.json()["detail"]["module"] == "vendors"
        assert write_res.json()["detail"]["accessMode"] == "read_only"


def test_health_ready_probe_reports_degraded_modules_with_200_when_tier1_healthy() -> None:
    handler_cls = _make_handler(lambda: True, degraded_modules_reader=lambda: ["finance"])
    captured: list[tuple[int, dict[str, object]]] = []

    class _StubHandler(handler_cls):
        def __init__(self, path: str) -> None:
            self.path = path

        def _send_json(self, status_code: int, payload: dict[str, object]) -> None:
            captured.append((status_code, payload))

    _StubHandler("/health/ready").do_GET()
    assert captured == [
        (
            HTTPStatus.OK,
            {
                "status": "degraded",
                "tier1Ready": True,
                "degradedModules": ["finance"],
            },
        )
    ]


def test_operator_integrity_guards_are_scoped(tmp_path, monkeypatch):
    config = _create_workspace_config(tmp_path)

    def fail(_connection):
        raise ValueError("Operator validation failed")

    monkeypatch.setattr("app.platform.product_migrations.validate_operator_recovery_data", fail)
    monkeypatch.setattr("app.platform.product_migrations.validate_operator_coverage_data", fail)
    with TestClient(
        create_app(config), base_url="http://127.0.0.1:8000", headers=_client_headers()
    ) as client:
        response = client.get("/api/operator/recovery")
        assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert response.json()["detail"]["module"] == "operator_recovery"
        recovery_write = client.put(
            f"/api/operator/recovery/{uuid4()}",
            json={
                "formKey": "property.create",
                "schemaVersion": 1,
                "payload": {},
                "expectedRevision": 0,
                "idempotencyKey": str(uuid4()),
            },
        )
        assert recovery_write.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        property_result = client.post(
            "/api/properties",
            json={
                "displayName": "Coverage isolation home",
                "addressLine1": "101 Example St",
                "city": "Portland",
                "region": "OR",
                "postalCode": "97201",
                "countryCode": "US",
                "timeZone": "America/Los_Angeles",
                "propertyType": "single_family_home",
                "ownerships": [{"ownerKind": "local_operator"}],
                "expectedPropertyRevision": 0,
                "idempotencyKey": str(uuid4()),
            },
        )
        assert property_result.is_success, property_result.text
        property_id = property_result.json()["id"]
        coverage = f"/api/operator/coverage/property/{property_id}/maintenance"
        current = client.get(coverage)
        assert current.status_code == HTTPStatus.OK
        assert current.headers["X-EPM-Module-Degraded"] == "operator_coverage"
        response = client.post(
            coverage + "/reviews",
            json={
                "reason": "Review",
                "idempotencyKey": str(uuid4()),
                "expectedEvidenceRevision": current.json()["evidenceRevision"],
            },
        )
        assert response.status_code == HTTPStatus.SERVICE_UNAVAILABLE
        assert response.json()["detail"]["module"] == "operator_coverage"
        assert client.get("/api/operator/bootstrap").status_code == HTTPStatus.OK
        assert client.get("/api/operator/preferences").status_code == HTTPStatus.OK
