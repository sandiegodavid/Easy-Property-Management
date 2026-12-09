"""Unit and pilot integration tests for the platform shared command-history kit."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
import json
from json import loads
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import create_engine, text

from app.modules.audit.application.recorder import AuditRecorder
from app.modules.audit.infrastructure.sqlite_repository import SQLiteAuditRepository
from app.modules.files.infrastructure.file_link_reader import SQLiteFileLinkReader
from app.modules.finance.infrastructure.receipt_transaction_operations import (
    SQLiteReceiptTransactionOperations,
)
from app.modules.inspections.infrastructure.context_reader import SQLiteInspectionContextReader
from app.modules.leases.application.service import (
    LeaseCreateCommand,
    LeaseService,
    ParticipantCommand,
    TermCommand,
)
from app.modules.leases.infrastructure.context_reader import SQLiteLeaseContextReader
from app.modules.leases.infrastructure.unit_of_work import (
    SQLiteLeaseParticipationGuard,
    SQLiteLeaseUnitOfWork,
)
from app.modules.leases.tests.commands import lease_command
from app.modules.owner_accounting.application.service import OwnerRentReportService
from app.modules.owner_accounting.domain.models import (
    OwnerRentReportCommand,
    RejectOwnerRentReportCommand,
)
from app.modules.owner_accounting.infrastructure.unit_of_work import (
    SQLiteOwnerRentReportUnitOfWork,
)
from app.modules.parties.application.service import SharedPartyFactory
from app.modules.parties.infrastructure.unit_of_work import (
    SQLitePartyOperations,
    SQLitePartyReadOperations,
)
from app.modules.portfolio.application.service import (
    OwnershipInput,
    PartyCreateCommand,
    PortfolioService,
    PropertyCreateCommand,
)
from app.modules.portfolio.infrastructure.context_reader import SQLitePortfolioContextReader
from app.modules.portfolio.infrastructure.time_zone import BundledAddressTimeZoneResolver
from app.modules.portfolio.infrastructure.unit_of_work import (
    SQLitePortfolioLeaseOperations,
    SQLitePortfolioUnitOfWork,
)
from app.modules.portfolio.tests.commands import inventory_command
from app.modules.tenants.application.service import (
    TenantCreateCommand,
    TenantService,
)
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantProfileAvailability,
    SQLiteTenantUnitOfWork,
)
from app.modules.workspace.application.service import WorkspaceService
from app.platform.command_history import (
    ChainValidatorConfig,
    CommandIdentityError,
    CommandSpec,
    CommandVariant,
    EventRule,
    canonical_json,
    canonical_utc,
    canonical_uuid,
    fingerprint,
    validate_command_chain,
    validate_command_concurrency,
)
from app.platform.config import LocalConfig
from app.platform.product_migrations import validate_latest_schema


def _setup_sqlite():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE audit_events ("
                "id TEXT PRIMARY KEY, entity_type TEXT, entity_id TEXT, "
                "action TEXT, before_snapshot TEXT, after_snapshot TEXT, "
                "correlation_id TEXT)"
            )
        )
    return engine


def test_envelope_identity_and_concurrency_validation() -> None:
    uid = str(uuid4())
    assert canonical_uuid(uid) == uid
    assert canonical_utc("2026-12-08T00:00:00+00:00").utcoffset().total_seconds() == 0
    validate_command_concurrency(0, uid)

    with pytest.raises(CommandIdentityError):
        canonical_uuid(uid.upper())
    with pytest.raises(CommandIdentityError):
        canonical_utc("2026-12-08T00:00:00")
    with pytest.raises(CommandIdentityError):
        validate_command_concurrency(-1, uid)
    with pytest.raises(CommandIdentityError):
        validate_command_concurrency(True, uid)  # type: ignore[arg-type]


def test_config_derives_entity_types_from_specs_variants_and_legacy() -> None:
    specs = {
        "create": CommandSpec(
            action="create",
            scope_kind="demo",
            target_kind="item",
            is_create=True,
            event_rules=(EventRule("item", "created"),),
        ),
        "branch": CommandSpec(
            action="branch",
            scope_kind="demo",
            target_kind="item",
            variants=(
                CommandVariant(
                    name="batch",
                    matcher=lambda _r, req, _res: req.get("mode") == "batch",
                    event_rules=(
                        EventRule("item", "updated", min_count=0, max_count=None),
                        EventRule(
                            "item_child", "synced", min_count=0, max_count=None, role="child"
                        ),
                    ),
                ),
            ),
            event_rules=(EventRule("item", "updated"),),
        ),
    }
    config = ChainValidatorConfig(
        specs=specs,
        operation_entity_type="item_op",
        aggregate_id_field="item_id",
        revision_field="rev",
        legacy_entity_types=frozenset({"legacy_item"}),
    )
    assert config.declared_entity_types() == ("item", "item_child", "item_op", "legacy_item")


def test_chain_validator_handles_variants_noops_and_orphans() -> None:
    engine = _setup_sqlite()
    agg_id = str(uuid4())
    op1 = str(uuid4())
    op2 = str(uuid4())
    corr1 = str(uuid4())
    corr2 = str(uuid4())
    key1 = str(uuid4())
    key2 = str(uuid4())

    req1 = canonical_json({"expectedRevision": 0, "mode": "create"})
    res1 = canonical_json({"id": agg_id, "rev": 1, "status": "pending"})
    row1 = {
        "id": op1,
        "item_id": agg_id,
        "idempotency_key": key1,
        "correlation_id": corr1,
        "action": "create",
        "expected_revision": 0,
        "result_revision": 1,
        "effective": 1,
        "request_json": req1,
        "request_fingerprint": fingerprint(req1),
        "response_json": res1,
        "response_fingerprint": fingerprint(res1),
    }
    req2 = canonical_json({"expectedRevision": 1, "mode": "noop"})
    res2 = canonical_json({"id": agg_id, "rev": 1, "status": "pending"})
    row2 = {
        "id": op2,
        "item_id": agg_id,
        "idempotency_key": key2,
        "correlation_id": corr2,
        "action": "patch",
        "expected_revision": 1,
        "result_revision": 1,
        "effective": 0,
        "request_json": req2,
        "request_fingerprint": fingerprint(req2),
        "response_json": res2,
        "response_fingerprint": fingerprint(res2),
    }

    with engine.begin() as conn:
        for op_row, corr in ((row1, corr1), (row2, corr2)):
            conn.execute(
                text(
                    "INSERT INTO audit_events VALUES "
                    "(:id, 'item_op', :eid, 'recorded', NULL, :after, :corr)"
                ),
                {
                    "id": str(uuid4()),
                    "eid": op_row["id"],
                    "after": canonical_json(op_row),
                    "corr": corr,
                },
            )
        conn.execute(
            text(
                "INSERT INTO audit_events VALUES "
                "(:id, 'item', :eid, 'created', NULL, :after, :corr)"
            ),
            {"id": str(uuid4()), "eid": agg_id, "after": res1, "corr": corr1},
        )

        specs = {
            "create": CommandSpec(
                action="create",
                scope_kind="demo",
                target_kind="item",
                is_create=True,
                event_rules=(EventRule("item", "created"),),
            ),
            "patch": CommandSpec(
                action="patch",
                scope_kind="demo",
                target_kind="item",
                noop_policy="allowed",
                noop_events="none",
                successor_predicate=lambda prev, _r, _req: prev["status"] == "pending",
                event_rules=(EventRule("item", "patched"),),
            ),
        }
        config = ChainValidatorConfig(
            specs=specs,
            operation_entity_type="item_op",
            aggregate_id_field="item_id",
            revision_field="rev",
        )
        validate_command_chain(
            conn,
            config=config,
            current_states={agg_id: loads(res2)},
            receipts=[row1, row2],
        )

        conn.execute(
            text(
                "INSERT INTO audit_events VALUES "
                "(:id, 'item', :eid, 'patched', :after, :after, :corr)"
            ),
            {"id": str(uuid4()), "eid": agg_id, "after": res2, "corr": str(uuid4())},
        )
        with pytest.raises(CommandIdentityError, match="immutable command history"):
            validate_command_chain(
                conn,
                config=config,
                current_states={agg_id: loads(res2)},
                receipts=[row1, row2],
            )


def test_owner_accounting_pilot_survives_validate_latest_schema(tmp_path) -> None:
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"localWorkspacePath": str(tmp_path / "ws")}), encoding="utf-8")
    ws = WorkspaceService(LocalConfig(cfg, tmp_path / "ws"))
    ws.initialize()
    db = ws.paths.database
    recorder = AuditRecorder(SQLiteAuditRepository(db))
    parties = SQLitePartyOperations(db)
    portfolio = PortfolioService(
        SQLitePortfolioUnitOfWork(db, recorder, party_operations=parties),
        time_zone_resolver=BundledAddressTimeZoneResolver(),
    )
    owner = portfolio.create_party(PartyCreateCommand("individual", "Pilot Owner"))
    prop = inventory_command(
        portfolio,
        "create_property",
        PropertyCreateCommand(
            "Pilot Home",
            "1 Main St",
            "Portland",
            "US",
            "single_family_home",
            (OwnershipInput("client_owner", party_id=owner.id),),
            region="OR",
        ),
    )
    space_id = portfolio.get_property(prop.id)["spaces"][0]["id"]
    tenant = TenantService(
        SQLiteTenantUnitOfWork(
            db,
            recorder,
            SQLiteLeaseParticipationGuard(),
            parties,
            SQLitePartyReadOperations(parties),
        ),
        SharedPartyFactory(),
    ).create(
        TenantCreateCommand(
            "individual",
            "Pilot Tenant",
            official_ids=(
                {"document_type": "passport", "issuing_country": "US", "last_four": "TEST"},
            ),
        ),
        expected_revision=0,
        idempotency_key=str(uuid4()),
    )
    today = datetime.now(ZoneInfo("America/Los_Angeles")).date()
    start_on = today.replace(day=1)
    now = datetime.combine(today, datetime.min.time(), UTC) + timedelta(hours=12)
    leases = LeaseService(
        SQLiteLeaseUnitOfWork(
            db,
            recorder,
            SQLiteTenantProfileAvailability(),
            SQLitePortfolioLeaseOperations(db),
            SQLiteInspectionContextReader(),
        )
    )
    lease = lease_command(
        leases,
        "create",
        LeaseCreateCommand(
            space_id,
            "residential",
            start_on,
            start_on + timedelta(days=365),
            start_on,
            TermCommand(100_000, "USD", "monthly", 1, 0),
            (ParticipantCommand(tenant["id"], "primary_tenant"),),
        ),
    )
    lease_command(
        leases,
        "execute",
        lease["id"],
        executed_on=today,
        confirmed=True,
        expected_revision=portfolio.get_space_status(space_id)["revision"],
        idempotency_key=str(uuid4()),
    )
    lease_ctx = SQLiteLeaseContextReader()
    portfolio_ctx = SQLitePortfolioContextReader()
    receipt_ops = SQLiteReceiptTransactionOperations(recorder, lease_ctx, portfolio_ctx, parties)
    service = OwnerRentReportService(
        SQLiteOwnerRentReportUnitOfWork(
            db,
            recorder,
            lease_ctx,
            portfolio_ctx,
            parties,
            SQLiteFileLinkReader(),
            receipt_ops,
        ),
        now=lambda: now,
    )
    created = service.create(
        OwnerRentReportCommand(
            lease_id=lease["id"],
            owner_party_id=owner.id,
            received_on=today.isoformat(),
            amount_minor=100_000,
            payment_method_kind="bank_transfer",
            idempotency_key=str(uuid4()),
            reported_at_utc=None,
            payment_method_label="Bank transfer",
            source_note="Initial claim",
        ),
        expected_revision=0,
    )
    patched = service.patch(
        created["id"],
        {"source_note": "Updated claim"},
        str(uuid4()),
        expected_revision=created["reportRevision"],
    )
    noop = service.patch(
        created["id"],
        {},
        str(uuid4()),
        expected_revision=patched["reportRevision"],
    )
    assert noop["reportRevision"] == patched["reportRevision"]
    service.reject(
        created["id"],
        RejectOwnerRentReportCommand(confirmed=True, reason="Unmatched payment"),
        str(uuid4()),
        expected_revision=noop["reportRevision"],
    )
    validate_latest_schema(db)
