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
from app.modules.finance.application.command_specs import FINANCE_CORE_COMMAND_SPECS
from app.modules.finance.application.commands import (
    validate_command_concurrency as validate_finance_concurrency,
)
from app.modules.finance.domain.models import FinanceValidationError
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
    OwnerReportError,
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
from app.modules.portfolio.tests.commands import create_party, inventory_command
from app.modules.tenants.application.service import (
    TenantCreateCommand,
    TenantService,
)
from app.modules.tenants.infrastructure.unit_of_work import (
    SQLiteTenantProfileAvailability,
    SQLiteTenantUnitOfWork,
)
from app.modules.vendors.application.service import (
    ProviderCategoryCommand,
    ProviderCategoryPatchCommand,
    ProviderService,
)
from app.modules.vendors.infrastructure.unit_of_work import SQLiteProviderUnitOfWork
from app.modules.workspace.application.service import WorkspaceService
from app.platform.command_history import (
    ChainValidatorConfig,
    CommandIdentityError,
    CommandSpec,
    CommandSpecViolationError,
    CommandVariant,
    EmittedAudit,
    EventRule,
    ListReceiptStorage,
    ProofContext,
    ReceiptAdapter,
    SpecAuditScope,
    SpecCommandHooks,
    SpecCommandOutcome,
    SpecCommandRequest,
    ValidationInputs,
    VariantContext,
    bounded_nonblank_key,
    canonical_json,
    canonical_utc,
    canonical_uuid,
    execute_spec_command,
    fingerprint,
    validate_command_chain,
    validate_command_concurrency,
)
from app.platform.config import LocalConfig
from app.platform.product_migrations import ProductSchemaError, validate_latest_schema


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
            is_create=True,
            event_rules=(EventRule("item", "created"),),
        ),
        "branch": CommandSpec(
            action="branch",
            variants=(
                CommandVariant(
                    name="batch",
                    matcher=lambda _r, req, _res: req.get("mode") == "batch",
                    event_rules=(
                        EventRule("item", "updated", min_count=0, max_count=None, role="business"),
                        EventRule(
                            "item_child", "synced", min_count=0, max_count=None, role="business"
                        ),
                    ),
                ),
            ),
            event_rules=(EventRule("item", "updated"),),
        ),
    }
    config = ChainValidatorConfig(
        specs=specs,
        adapter=ReceiptAdapter.for_aggregate_field(
            operation_entity_type="item_op",
            aggregate_id_field="item_id",
            revision_field="rev",
        ),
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
        "created_at": "2026-12-08T00:00:00+00:00",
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
        "created_at": "2026-12-08T00:01:00+00:00",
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
                is_create=True,
                event_rules=(EventRule("item", "created"),),
            ),
            "patch": CommandSpec(
                action="patch",
                noop_policy="allowed",
                noop_events="none",
                successor_predicate=lambda prev, _r, _req: prev["status"] == "pending",
                event_rules=(EventRule("item", "patched"),),
            ),
        }
        config = ChainValidatorConfig(
            specs=specs,
            adapter=ReceiptAdapter.for_aggregate_field(
                operation_entity_type="item_op",
                aggregate_id_field="item_id",
                revision_field="rev",
            ),
        )
        validate_command_chain(
            conn,
            config=config,
            storage=ListReceiptStorage([row1, row2]),
            inputs=ValidationInputs(current_states={agg_id: loads(res2)}),
        )

        conn.execute(
            text(
                "INSERT INTO audit_events VALUES "
                "(:id, 'item', :eid, 'patched', :after, :after, :corr)"
            ),
            {"id": str(uuid4()), "eid": agg_id, "after": res2, "corr": str(uuid4())},
        )
        with pytest.raises(CommandIdentityError, match="Orphan audit event"):
            validate_command_chain(
                conn,
                config=config,
                storage=ListReceiptStorage([row1, row2]),
                inputs=ValidationInputs(current_states={agg_id: loads(res2)}),
            )


def _setup_sqlite_with_actor():
    engine = create_engine("sqlite:///:memory:")
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE audit_events ("
                "id TEXT PRIMARY KEY, entity_type TEXT, entity_id TEXT, "
                "action TEXT, before_snapshot TEXT, after_snapshot TEXT, "
                "correlation_id TEXT, actor_kind TEXT)"
            )
        )
    return engine


def test_envelope_ensure_ascii_bounded_key_and_utc_modes() -> None:
    assert canonical_json({"name": "Café — VIP"}, ensure_ascii=False) == '{"name":"Café — VIP"}'
    assert canonical_json({"name": "Café — VIP"}, ensure_ascii=True) == (
        '{"name":"Caf\\u00e9 \\u2014 VIP"}'
    )
    assert bounded_nonblank_key("lease-key-1") == "lease-key-1"
    with pytest.raises(CommandIdentityError):
        bounded_nonblank_key("  padded  ")
    with pytest.raises(CommandIdentityError):
        bounded_nonblank_key("x" * 201)
    assert canonical_utc("2026-12-08T00:00:00Z", strict_isoformat=False).utcoffset() == timedelta(0)
    with pytest.raises(CommandIdentityError):
        canonical_utc("2026-12-08T00:00:00Z", strict_isoformat=True)


def test_spec_invariants_reject_invalid_combinations() -> None:
    with pytest.raises(ValueError, match="noop_events"):
        CommandSpec(action="bad", noop_policy="never", noop_events="unchanged_chain_snapshot")
    with pytest.raises(ValueError, match="multiple chain_snapshot"):
        CommandSpec(
            action="bad",
            event_rules=(
                EventRule("a", "created", role="chain_snapshot"),
                EventRule("b", "created", role="chain_snapshot"),
            ),
        )
    with pytest.raises(ValueError, match="min_count"):
        EventRule("a", "created", min_count=-1)


def test_validator_rejects_rogue_extra_action_and_supports_multi_rule_and_children() -> None:
    engine = _setup_sqlite_with_actor()
    agg_id = str(uuid4())
    child_id = str(uuid4())
    foreign_unrelated_id = str(uuid4())
    op_id = str(uuid4())
    corr_id = str(uuid4())
    key = str(uuid4())
    req = canonical_json({"expectedRevision": 0, "withChild": True}, ensure_ascii=False)
    res = canonical_json({"id": agg_id, "rev": 1, "name": "Café"}, ensure_ascii=False)
    row = {
        "id": op_id,
        "item_id": agg_id,
        "idempotency_key": key,
        "correlation_id": corr_id,
        "action": "create",
        "expected_revision": 0,
        "result_revision": 1,
        "effective": 1,
        "request_json": req,
        "request_fingerprint": fingerprint(req),
        "response_json": res,
        "response_fingerprint": fingerprint(res),
        "created_at": "2026-12-08T00:00:00+00:00",
    }
    seen_proof_events: list[tuple[str, str]] = []

    def proof(ctx: ProofContext) -> None:
        seen_proof_events.extend(
            (str(ev["entity_type"]), str(ev["action"])) for ev in ctx.correlated_events
        )

    specs = {
        "create": CommandSpec(
            action="create",
            is_create=True,
            noop_policy="never",
            event_rules=(EventRule("item", "created", role="chain_snapshot"),),
            variants=(
                CommandVariant(
                    name="with_child",
                    matcher=lambda ctx: bool(ctx.request.get("withChild")),
                    event_rules=(
                        EventRule("item", "created", role="chain_snapshot"),
                        EventRule("item", "follow_up", role="business", match_scope="aggregate"),
                        EventRule(
                            "shared_task",
                            "created",
                            role="business",
                            match_scope="correlated",
                            owned=False,
                        ),
                    ),
                ),
            ),
            proof=proof,
        )
    }
    adapter = ReceiptAdapter.for_aggregate_field(
        operation_entity_type="item_op",
        aggregate_id_field="item_id",
        revision_field="rev",
        ensure_ascii=False,
        allowed_actor_kinds=frozenset({"local_operator"}),
    )
    config = ChainValidatorConfig(specs=specs, adapter=adapter)

    with engine.begin() as conn:
        for ev_type, eid, action, after, corr in (
            ("item_op", op_id, "recorded", canonical_json(row, ensure_ascii=False), corr_id),
            ("item", agg_id, "created", res, corr_id),
            ("item", agg_id, "follow_up", res, corr_id),
            ("shared_task", child_id, "created", canonical_json({"id": child_id}), corr_id),
            # Unrelated foreign task from another module must NOT trigger orphan failure.
            (
                "shared_task",
                foreign_unrelated_id,
                "created",
                canonical_json({"id": foreign_unrelated_id}),
                str(uuid4()),
            ),
        ):
            conn.execute(
                text(
                    "INSERT INTO audit_events VALUES "
                    "(:id, :et, :eid, :act, NULL, :after, :corr, 'local_operator')"
                ),
                {
                    "id": str(uuid4()),
                    "et": ev_type,
                    "eid": eid,
                    "act": action,
                    "after": after,
                    "corr": corr,
                },
            )

        validate_command_chain(
            conn,
            config=config,
            storage=ListReceiptStorage([row]),
            inputs=ValidationInputs(current_states={agg_id: loads(res)}),
        )
        assert seen_proof_events == [
            ("item", "created"),
            ("item", "follow_up"),
            ("shared_task", "created"),
        ]

        # Rogue extra action on the same (entity_type, agg_id, correlation_id) MUST fail.
        conn.execute(
            text(
                "INSERT INTO audit_events VALUES "
                "(:id, 'item', :eid, 'rogue_tamper', NULL, :after, :corr, 'local_operator')"
            ),
            {"id": str(uuid4()), "eid": agg_id, "after": res, "corr": corr_id},
        )
        with pytest.raises(CommandIdentityError, match="unexpected correlated audit"):
            validate_command_chain(
                conn,
                config=config,
                storage=ListReceiptStorage([row]),
                inputs=ValidationInputs(current_states={agg_id: loads(res)}),
            )


def test_validator_derived_noop_and_envelope_tamper_checks() -> None:
    engine = _setup_sqlite()
    agg_id = str(uuid4())
    op_id = str(uuid4())
    corr_id = str(uuid4())
    key = str(uuid4())
    seed = {"id": agg_id, "rev": 1, "status": "open"}
    req = canonical_json({"expectedRevision": 1})
    res = canonical_json(seed)
    row = {
        "id": op_id,
        "item_id": agg_id,
        "idempotency_key": key,
        "correlation_id": corr_id,
        "action": "touch",
        "expected_revision": 1,
        "result_revision": 1,
        "effective": 0,
        "request_json": req,
        "request_fingerprint": fingerprint(req),
        "response_json": res,
        "response_fingerprint": fingerprint(res),
        "created_at": "2026-12-08T00:00:00+00:00",
    }
    specs = {
        "touch": CommandSpec(
            action="touch",
            noop_policy="derived",
            event_rules=(EventRule("item", "updated", role="chain_snapshot"),),
        )
    }
    adapter = ReceiptAdapter.for_aggregate_field(
        operation_entity_type="item_op",
        aggregate_id_field="item_id",
        revision_field="rev",
    )
    config = ChainValidatorConfig(specs=specs, adapter=adapter)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO audit_events VALUES "
                "(:id, 'item_op', :eid, 'recorded', NULL, :after, :corr)"
            ),
            {"id": str(uuid4()), "eid": op_id, "after": canonical_json(row), "corr": corr_id},
        )
        # Derived noop with zero business events succeeds against seeded initial_states.
        validate_command_chain(
            conn,
            config=config,
            storage=ListReceiptStorage([row]),
            inputs=ValidationInputs(initial_states={agg_id: seed}, current_states={agg_id: seed}),
        )

        # Tampered effective=2 must fail.
        bad_effective = {**row, "effective": 2, "result_revision": 3}
        with pytest.raises(CommandIdentityError, match="effective flag"):
            validate_command_chain(
                conn,
                config=config,
                storage=ListReceiptStorage([bad_effective]),
                inputs=ValidationInputs(
                    initial_states={agg_id: seed}, current_states={agg_id: seed}
                ),
            )

        # Duplicate receipt ID must fail.
        with pytest.raises(CommandIdentityError, match="Duplicate command receipt"):
            validate_command_chain(
                conn,
                config=config,
                storage=ListReceiptStorage([row, row]),
                inputs=ValidationInputs(
                    initial_states={agg_id: seed}, current_states={agg_id: seed}
                ),
            )


def test_runner_spec_audit_scope_enforces_spec_before_commit() -> None:
    spec = CommandSpec(
        action="patch",
        noop_policy="never",
        event_rules=(EventRule("item", "updated", role="chain_snapshot"),),
    )
    adapter = ReceiptAdapter.for_aggregate_field(
        operation_entity_type="item_op",
        aggregate_id_field="item_id",
        revision_field="rev",
    )
    recorded_audits: list[dict[str, object]] = []
    stored_receipts: list[dict[str, object]] = []
    agg_id = str(uuid4())
    key = str(uuid4())

    def record_change(**kwargs):
        recorded_audits.append(kwargs)

    # Emitting an undeclared audit fails immediately.
    scope = SpecAuditScope(spec=spec, correlation_id=str(uuid4()), record_change=record_change)
    with pytest.raises(CommandSpecViolationError, match="undeclared audit"):
        scope.emit(EmittedAudit("item", agg_id, "deleted", before=None, after={}))

    req = SpecCommandRequest(
        action="patch",
        expected_revision=1,
        idempotency_key=key,
        request_payload={"expectedRevision": 1},
        committed_at="2026-12-08T00:00:00+00:00",
    )

    # Missing required audit fails before receipt is stored.
    with pytest.raises(CommandSpecViolationError, match="expected at least 1"):
        execute_spec_command(
            spec,
            adapter,
            req,
            SpecCommandHooks(
                load_prior=lambda _k: None,
                load_current_revision=lambda: 1,
                record_change=record_change,
                mutate=lambda _scope, _corr, _op: SpecCommandOutcome(
                    response={"id": agg_id, "rev": 2},
                    effective=True,
                    aggregate_entity_id=agg_id,
                ),
                build_receipt=lambda base: {**base, "item_id": agg_id},
                store_receipt=lambda r: stored_receipts.append(dict(r)),
                on_idempotency_conflict=lambda _p: RuntimeError("conflict"),
            ),
        )
    assert stored_receipts == []

    # Valid emission stores receipt, writes marker, and replays idempotently.
    result = execute_spec_command(
        spec,
        adapter,
        req,
        SpecCommandHooks(
            load_prior=lambda _k: None,
            load_current_revision=lambda: 1,
            record_change=record_change,
            mutate=lambda s, _corr, _op: (
                s.emit_chain_snapshot(agg_id, before={"rev": 1}, after={"rev": 2}),
                SpecCommandOutcome(
                    response={"id": agg_id, "rev": 2},
                    effective=True,
                    aggregate_entity_id=agg_id,
                ),
            )[1],
            build_receipt=lambda base: {**base, "item_id": agg_id},
            store_receipt=lambda r: stored_receipts.append(dict(r)),
            on_idempotency_conflict=lambda _p: RuntimeError("conflict"),
        ),
    )
    assert result == {"id": agg_id, "rev": 2}
    assert len(stored_receipts) == 1
    assert recorded_audits[-1]["entity_type"] == "item_op"
    assert recorded_audits[-1]["action"] == "recorded"

    replayed = execute_spec_command(
        spec,
        adapter,
        req,
        SpecCommandHooks(
            load_prior=lambda k: stored_receipts[0] if k == key else None,
            load_current_revision=lambda: 99,
            record_change=record_change,
            mutate=lambda _s, _c, _o: pytest.fail("replay must not re-run mutation"),
            build_receipt=lambda base: base,
            store_receipt=lambda _r: pytest.fail("replay must not store receipt"),
            on_idempotency_conflict=lambda _p: RuntimeError("conflict"),
        ),
    )
    assert replayed == result


def test_owner_accounting_maps_identity_error_and_rejects_rogue_audit(tmp_path) -> None:
    cfg = tmp_path / "config.json"
    cfg.write_text(json.dumps({"localWorkspacePath": str(tmp_path / "ws")}), encoding="utf-8")
    ws = WorkspaceService(LocalConfig(cfg, tmp_path / "ws"))
    ws.initialize()
    db = ws.paths.database
    recorder = AuditRecorder(SQLiteAuditRepository(db))
    parties = SQLitePartyOperations(db)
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
        )
    )
    with pytest.raises(OwnerReportError, match="canonical UUID"):
        service.command_operation("not-a-uuid")

    # Verify non-ASCII provider category create, replay, and validate_latest_schema (P0 regression).
    providers = ProviderService(
        SQLiteProviderUnitOfWork(db, recorder, parties, SQLitePartyReadOperations(parties)),
        SharedPartyFactory(),
    )
    create_key = str(uuid4())
    created = providers.create_category(
        ProviderCategoryCommand(
            display_name="Café & Plumbing — Élite",
            description="Spécialité française",
            display_order=10,
            idempotency_key=create_key,
        ),
        expected_revision=0,
    )
    replayed = providers.create_category(
        ProviderCategoryCommand(
            display_name="Café & Plumbing — Élite",
            description="Spécialité française",
            display_order=10,
            idempotency_key=create_key,
        ),
        expected_revision=0,
    )
    assert replayed == created
    providers.update_category(
        created["category"]["id"],
        ProviderCategoryPatchCommand(description="Updated — café"),
        expected_revision=created["revision"],
        idempotency_key=str(uuid4()),
    )
    validate_latest_schema(db)

    # Confirm persisted JSON preserved literal UTF-8 (ensure_ascii=False).
    engine = create_engine(f"sqlite:///{db}")
    with engine.connect() as conn:
        raw_req = conn.execute(
            text("SELECT request_json FROM provider_category_command_operations LIMIT 1")
        ).scalar_one()
        assert "Café & Plumbing — Élite" in raw_req

        # Inject a rogue extra audit action on provider_category under the same correlation.
        op = (
            conn.execute(
                text(
                    "SELECT category_id, correlation_id "
                    "FROM provider_category_command_operations LIMIT 1"
                )
            )
            .mappings()
            .one()
        )
    with engine.begin() as conn:
        recorder.record_change(
            conn.connection.driver_connection,
            entity_type="provider_category",
            entity_id=op["category_id"],
            action="rogue_action",
            before=None,
            after={"tampered": True},
            reason="tamper",
            correlation_id=op["correlation_id"],
        )
    with pytest.raises(ProductSchemaError):
        validate_latest_schema(db)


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
    owner = create_party(portfolio, PartyCreateCommand("individual", "Pilot Owner"))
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


def test_finance_spec_enforcement_and_concurrency_error_messages() -> None:
    with pytest.raises(FinanceValidationError, match="non-negative integer"):
        validate_finance_concurrency(-1, str(uuid4()))
    with pytest.raises(FinanceValidationError, match="canonical UUID"):
        validate_finance_concurrency(0, "not-a-uuid")

    spec = FINANCE_CORE_COMMAND_SPECS["expense:record_expense"]
    scope = SpecAuditScope(
        spec=spec,
        correlation_id=str(uuid4()),
        record_change=lambda **_kwargs: None,
    )
    with pytest.raises(CommandSpecViolationError, match="undeclared audit"):
        scope.emit(EmittedAudit("expense", str(uuid4()), "rogue_action", before=None, after={}))

    scope.observe(EmittedAudit("finance_command_scope", str(uuid4()), "command_applied"))
    with pytest.raises(CommandSpecViolationError, match="expected at least 1"):
        scope.verify_before_commit(
            effective=True,
            aggregate_entity_id=str(uuid4()),
            ctx=VariantContext(row={}, request={}, response={}, previous=None),
        )
