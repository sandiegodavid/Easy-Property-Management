"""Slice A1 tests: selection graph, dependency closure, Tier 2 blocking & privacy fixtures."""

from __future__ import annotations

import pytest

from app.modules.exports.application.registry import ExportRegistry, ExportRegistryConfig
from app.modules.exports.domain.exclusions import is_prohibited_entity_type
from app.modules.exports.domain.models import (
    DisclosureFlag,
    DisclosureOptions,
    ExportFieldDescriptor,
    ExportPlanError,
    FieldKind,
    Milestone,
)
from app.modules.exports.domain.privacy import (
    check_field_privacy,
    evaluate_field_disclosure,
    validate_masked_payment_reference,
    validate_public_url,
)


def _registry_a() -> ExportRegistry:
    return ExportRegistry(ExportRegistryConfig(active_milestones=frozenset({Milestone.A})))


def _registry_ab() -> ExportRegistry:
    return ExportRegistry(
        ExportRegistryConfig(active_milestones=frozenset({Milestone.A, Milestone.B}))
    )


def test_default_selection_and_category_expansion_exclude_opt_ins_and_reference_only() -> None:
    reg = _registry_a()
    defaults = reg.default_selection_keys()
    # 27 Milestone A datasets minus 2 opt-in provider files minus 1 reference-only workspace_members
    assert len(defaults) == 24
    assert "people/provider_references" not in defaults
    assert "people/provider_reputation_links" not in defaults
    assert "people/workspace_members" not in defaults

    people_defaults = reg.expand_category("people")
    assert "people/parties" in people_defaults
    assert "people/providers" in people_defaults
    assert "people/provider_references" not in people_defaults
    assert "people/provider_reputation_links" not in people_defaults
    assert "people/workspace_members" not in people_defaults

    with pytest.raises(ExportPlanError) as exc_unavail:
        reg.expand_category("maintenance")
    assert exc_unavail.value.code == "unavailable_category"


def test_selection_walks_required_parent_edges_only_and_orders_children_first() -> None:
    reg = _registry_a()
    # Contract example: choosing Leases + Money adds referenced Spaces and Properties only.
    plan = reg.plan_selection(["leases/leases", "money/financial_activity"])
    assert plan.selected_datasets == ("leases/leases", "money/financial_activity")
    assert plan.required_datasets == ("portfolio/properties", "portfolio/spaces")
    assert "people/parties" not in plan.required_datasets
    assert "people/party_contacts" not in plan.required_datasets
    assert plan.has_runnable_selection is True

    order = reg.execution_order(plan.runnable_datasets)
    assert order.index("leases/leases") < order.index("portfolio/spaces")
    assert order.index("portfolio/spaces") < order.index("portfolio/properties")

    # Deep chain: recurring_charges -> lease_terms -> leases -> spaces -> properties
    deep_plan = reg.plan_selection(["leases/recurring_charges"])
    assert deep_plan.required_datasets == (
        "portfolio/properties",
        "portfolio/spaces",
        "leases/leases",
        "leases/lease_terms",
    )

    # Lease operating notes pulls reference-only workspace_members automatically.
    notes_plan = reg.plan_selection(["leases/lease_operating_notes"])
    assert "people/workspace_members" in notes_plan.required_datasets
    assert "leases/leases" in notes_plan.required_datasets

    # Milestone B chains: observations -> areas -> reports; file_links -> files; issue_expenses -> issues only
    reg_ab = _registry_ab()
    obs_plan = reg_ab.plan_selection(["inspections/observations"])
    assert obs_plan.required_datasets == ("inspections/reports", "inspections/areas")
    link_plan = reg_ab.plan_selection(["documents/file_links"])
    assert link_plan.required_datasets == ("documents/files",)
    exp_link_plan = reg_ab.plan_selection(["maintenance/issue_expenses"])
    assert exp_link_plan.required_datasets == ("maintenance/issues",)
    assert "money/financial_activity" not in exp_link_plan.required_datasets


def test_invalid_selections_and_disclosures_are_rejected() -> None:
    reg_a = _registry_a()
    reg_ab = _registry_ab()

    with pytest.raises(ExportPlanError) as exc_empty:
        reg_a.plan_selection([])
    assert exc_empty.value.code == "empty_selection"

    with pytest.raises(ExportPlanError) as exc_dup:
        reg_a.plan_selection(["portfolio/properties", "portfolio/properties"])
    assert exc_dup.value.code == "duplicate_dataset"

    with pytest.raises(ExportPlanError) as exc_unknown:
        reg_a.plan_selection(["portfolio/nonexistent"])
    assert exc_unknown.value.code == "unknown_dataset"

    with pytest.raises(ExportPlanError) as exc_b_on_a:
        reg_a.plan_selection(["maintenance/issues"])
    assert exc_b_on_a.value.code == "unavailable_dataset"

    with pytest.raises(ExportPlanError) as exc_ref_only:
        reg_a.plan_selection(["people/workspace_members"])
    assert exc_ref_only.value.code == "dataset_not_selectable"

    # Provider opt-in files require include_provider_references=True.
    with pytest.raises(ExportPlanError) as exc_opt_in:
        reg_a.plan_selection(["people/provider_references"])
    assert exc_opt_in.value.code == "disclosure_required"

    allowed_provider = reg_a.plan_selection(
        ["people/provider_references"],
        disclosures=DisclosureOptions(include_provider_references=True),
    )
    assert allowed_provider.selected_datasets == ("people/provider_references",)
    assert allowed_provider.required_datasets == ("people/parties", "people/providers")

    # Inapplicable disclosures are rejected.
    with pytest.raises(ExportPlanError) as exc_no_priv:
        reg_a.plan_selection(
            ["people/parties"],
            disclosures=DisclosureOptions(include_private_notes=True),
        )
    assert exc_no_priv.value.code == "inapplicable_disclosure"

    with pytest.raises(ExportPlanError) as exc_no_comm:
        reg_ab.plan_selection(
            ["portfolio/properties"],
            disclosures=DisclosureOptions(include_communication_content=True),
        )
    assert exc_no_comm.value.code == "inapplicable_disclosure"

    with pytest.raises(ExportPlanError) as exc_no_prov:
        reg_a.plan_selection(
            ["portfolio/properties"],
            disclosures=DisclosureOptions(include_provider_references=True),
        )
    assert exc_no_prov.value.code == "inapplicable_disclosure"

    # Resetting sensitive options clears all 4 flags for reuse/retry.
    assert DisclosureOptions.reset_sensitive().any_enabled() is False


def test_tier2_read_blocked_withholds_affected_datasets_and_prunes_orphan_dependencies() -> None:
    reg = _registry_a()

    # Blocked Finance withholds Money without suppressing independent Leases/Portfolio.
    plan = reg.plan_selection(
        ["leases/leases", "money/financial_activity"],
        read_blocked_modules=frozenset({"finance"}),
    )
    assert plan.selected_datasets == ("leases/leases",)
    assert plan.required_datasets == ("portfolio/properties", "portfolio/spaces")
    assert len(plan.blocked_datasets) == 1
    assert plan.blocked_datasets[0].dataset_key == "money/financial_activity"
    assert plan.blocked_datasets[0].reason_code == "source_module_read_blocked"
    assert plan.blocked_datasets[0].blocked_by_module == "finance"
    assert plan.has_runnable_selection is True

    # Blocked owner_accounting also withholds Money (never reads blocked module).
    owner_acct_plan = reg.plan_selection(
        ["money/financial_activity"],
        read_blocked_modules=frozenset({"owner_accounting"}),
    )
    assert owner_acct_plan.has_runnable_selection is False
    assert owner_acct_plan.blocked_datasets[0].blocked_by_module == "owner_accounting"

    # Blocked Portfolio skips dependent Leases AND prunes orphan spaces/properties dependencies.
    pruned = reg.plan_selection(
        ["leases/leases", "people/parties"],
        read_blocked_modules=frozenset({"portfolio"}),
    )
    assert pruned.selected_datasets == ("people/parties",)
    assert pruned.required_datasets == ()
    assert len(pruned.blocked_datasets) == 1
    assert pruned.blocked_datasets[0].dataset_key == "leases/leases"
    assert pruned.blocked_datasets[0].reason_code == "required_dependency_blocked"
    assert pruned.blocked_datasets[0].blocked_by_module == "portfolio"


def test_field_disclosure_rules_and_draft_content_intersection() -> None:
    reg_ab = _registry_ab()
    prop_desc = reg_ab.get("portfolio/properties").descriptor
    id_field = prop_desc.fields[0]
    notes_field = prop_desc.fields[-1]
    comm_desc = reg_ab.get("communications/communications").descriptor
    body_field = next(f for f in comm_desc.fields if f.name == "body")

    off = DisclosureOptions()
    priv_on = DisclosureOptions(include_private_notes=True)
    content_only = DisclosureOptions(include_communication_content=True)
    drafts_only = DisclosureOptions(include_unsent_communication_drafts=True)
    both_comm = DisclosureOptions(
        include_communication_content=True,
        include_unsent_communication_drafts=True,
    )

    # Required-only rows only emit required_when_parent columns.
    assert evaluate_field_disclosure(id_field, off, is_required_only_row=True) is True
    assert evaluate_field_disclosure(notes_field, priv_on, is_required_only_row=True) is False
    assert evaluate_field_disclosure(notes_field, off) is False
    assert evaluate_field_disclosure(notes_field, priv_on) is True

    # Communication subject/body and unsent draft intersection.
    assert evaluate_field_disclosure(body_field, off) is False
    assert evaluate_field_disclosure(body_field, content_only, is_unsent_draft=False) is True
    assert evaluate_field_disclosure(body_field, content_only, is_unsent_draft=True) is False
    assert evaluate_field_disclosure(body_field, drafts_only, is_unsent_draft=True) is False
    assert evaluate_field_disclosure(body_field, both_comm, is_unsent_draft=True) is True


def test_privacy_fixtures_block_secrets_urls_locators_and_never_echo_raw_values() -> None:
    # Prohibited entity types for links/documents
    for entity in ("intake_source", "ai_draft", "operator_recovery_record", "audit_event"):
        assert is_prohibited_entity_type(entity) is True
    for allowed_entity in ("property", "space", "lease", "maintenance_issue", "expense"):
        assert is_prohibited_entity_type(allowed_entity) is False

    # Public URL allowlist & secret-link rejection
    assert validate_public_url("https://www.yelp.com/biz/acme-plumbing") is None
    assert validate_public_url("http://example.org/reviews/123") is None
    assert validate_public_url("file:///etc/passwd") == "prohibited_url_scheme"
    assert validate_public_url("javascript:alert(1)") == "prohibited_url_scheme"
    assert validate_public_url("r2://epm-evidence/op1/blob") == "prohibited_url_scheme"
    assert validate_public_url("https://user:pass@example.com/a") == "prohibited_url_credentials"
    assert validate_public_url("https://127.0.0.1:8080/internal") == "prohibited_private_url_host"
    assert validate_public_url("https://10.0.0.5/doc") == "prohibited_private_url_host"
    assert (
        validate_public_url("https://example.com/file?X-Amz-Signature=deadbeef")
        == "prohibited_url_secret_param"
    )
    assert (
        validate_public_url("https://example.com/file?token=secret123")
        == "prohibited_url_secret_param"
    )

    # Masked payment reference allowlist
    assert validate_masked_payment_reference("****1234") is None
    assert validate_masked_payment_reference("••••4242") is None
    assert validate_masked_payment_reference("Check #1042") is None
    assert validate_masked_payment_reference("4111111111111111") == "prohibited_bank_or_card_data"
    assert validate_masked_payment_reference("1234567890") == "prohibited_raw_payment_reference"

    # Field privacy scanner catches prohibited patterns without echoing raw values.
    optional_note = ExportFieldDescriptor("notes", FieldKind.TEXT, nullable=True)
    required_url = ExportFieldDescriptor("url", FieldKind.PUBLIC_URL, nullable=False)
    samples = [
        ("SSN 123-45-6789 on file", "prohibited_official_identifier"),
        ("SSN ***-**-6789", "prohibited_official_identifier"),
        ("Card 4111-1111-1111-1111", "prohibited_bank_or_card_data"),
        ("Routing 021000021", "prohibited_bank_or_card_data"),
        ("-----BEGIN RSA PRIVATE KEY-----\nabc", "prohibited_private_key"),
        (
            "eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTYifQ.abcdefghijklmnop",
            "prohibited_credential_token",
        ),
        ("sk_live_1234567890abcdef1234", "prohibited_credential_token"),
        ("r2://epm-evidence/deployments/p0/operators/op1/abc", "prohibited_storage_locator"),
        ("sha256:" + "a" * 64, "prohibited_content_hash"),
        ("staged at /var/lib/epm/spool/op1/tmp.zip", "prohibited_staging_path"),
    ]
    for raw_text, expected_code in samples:
        res = check_field_privacy(optional_note, raw_text)
        assert res.allowed is False
        assert res.violation is not None
        assert res.violation.code == expected_code
        assert res.violation.is_required_field is False
        assert raw_text not in repr(res.violation)

    # Required field privacy violation flags is_required_field=True (fail file, not omit).
    bad_url = check_field_privacy(required_url, "https://example.com/p?token=supersecret")
    assert bad_url.allowed is False
    assert bad_url.violation is not None
    assert bad_url.violation.is_required_field is True
    assert "supersecret" not in repr(bad_url.violation)


def test_selection_digest_changes_when_disclosures_or_selection_change() -> None:
    reg = _registry_a()
    plan_default = reg.plan_selection(["portfolio/properties"])
    plan_priv = reg.plan_selection(
        ["portfolio/properties"],
        disclosures=DisclosureOptions(include_private_notes=True),
    )
    assert plan_default.selection_digest != plan_priv.selection_digest
    assert plan_default.applicable_disclosures == (DisclosureFlag.PRIVATE_NOTES,)
