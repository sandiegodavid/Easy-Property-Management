"""SQLAlchemy metadata owned by LEASE-001."""

from sqlalchemy import Boolean, CheckConstraint, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column

from app.platform.sqlalchemy_models import LocalBase


class LeaseModel(LocalBase):
    __tablename__ = "leases"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    space_id: Mapped[str] = mapped_column(ForeignKey("spaces.id"), nullable=False)
    lease_kind: Mapped[str] = mapped_column(String, nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    contract_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    contract_ends_on: Mapped[str | None] = mapped_column(String)
    occupancy_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    executed_on: Mapped[str | None] = mapped_column(String)
    actual_move_out_on: Mapped[str | None] = mapped_column(String)
    end_reason: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)
    lease_revision: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    utilities: Mapped[str] = mapped_column(String, nullable=False, server_default=text("'{}'"))
    max_occupants: Mapped[int | None] = mapped_column(Integer)
    pet_policy: Mapped[str | None] = mapped_column(String)
    smoking_policy: Mapped[str | None] = mapped_column(String)
    subletting_policy: Mapped[str | None] = mapped_column(String)
    short_stay_policy: Mapped[str | None] = mapped_column(String)
    renters_insurance_required: Mapped[bool | None] = mapped_column(Boolean)
    renters_insurance_min_liability_minor: Mapped[int | None] = mapped_column(Integer)
    early_termination_terms: Mapped[str | None] = mapped_column(String)
    policy_notes: Mapped[str | None] = mapped_column(String)

    __table_args__ = (
        CheckConstraint("json_valid(utilities) AND json_type(utilities) = 'object'"),
        CheckConstraint(
            "max_occupants IS NULL OR (typeof(max_occupants) = 'integer' AND max_occupants BETWEEN 1 AND 100)"
        ),
        CheckConstraint(
            "pet_policy IS NULL OR (lease_kind = 'residential' AND pet_policy IN ('not_allowed', 'allowed', 'allowed_with_approval'))"
        ),
        CheckConstraint(
            "smoking_policy IS NULL OR smoking_policy IN ('not_allowed', 'outdoor_only', 'allowed')"
        ),
        CheckConstraint(
            "subletting_policy IS NULL OR subletting_policy IN ('not_allowed', 'with_written_consent', 'allowed')"
        ),
        CheckConstraint(
            "short_stay_policy IS NULL OR short_stay_policy IN ('not_allowed', 'with_written_consent', 'allowed')"
        ),
        CheckConstraint(
            "renters_insurance_required IS NULL OR (lease_kind = 'residential' AND renters_insurance_required IN (0, 1))"
        ),
        CheckConstraint(
            "renters_insurance_min_liability_minor IS NULL OR (renters_insurance_required IS 1 AND typeof(renters_insurance_min_liability_minor) = 'integer' AND renters_insurance_min_liability_minor BETWEEN 1 AND 9999999999)"
        ),
        CheckConstraint(
            "early_termination_terms IS NULL OR length(trim(early_termination_terms)) BETWEEN 1 AND 1000"
        ),
        CheckConstraint("policy_notes IS NULL OR length(trim(policy_notes)) BETWEEN 1 AND 2000"),
        CheckConstraint("typeof(lease_revision) = 'integer' AND lease_revision >= 1"),
        CheckConstraint("lease_kind IN ('residential', 'commercial')"),
        CheckConstraint("status IN ('draft', 'executed', 'ended', 'terminated', 'void')"),
        CheckConstraint(
            "end_reason IS NULL OR end_reason IN ('contract_completed', 'early_termination', 'mutual_termination', 'other')"
        ),
        CheckConstraint("contract_ends_on IS NULL OR contract_ends_on > contract_starts_on"),
        CheckConstraint("occupancy_starts_on >= contract_starts_on"),
        CheckConstraint(
            "(status = 'draft' AND executed_on IS NULL AND actual_move_out_on IS NULL AND end_reason IS NULL) OR (status = 'executed' AND executed_on IS NOT NULL AND actual_move_out_on IS NULL AND end_reason IS NULL) OR (status = 'ended' AND executed_on IS NOT NULL AND actual_move_out_on IS NOT NULL AND end_reason IS NOT NULL AND end_reason = 'contract_completed') OR (status = 'terminated' AND executed_on IS NOT NULL AND actual_move_out_on IS NOT NULL AND end_reason IS NOT NULL AND end_reason IN ('early_termination', 'mutual_termination', 'other')) OR (status = 'void' AND actual_move_out_on IS NULL AND end_reason IS NULL)"
        ),
        Index(
            "leases_space_status_dates",
            "space_id",
            "status",
            "contract_starts_on",
            "contract_ends_on",
        ),
    )


class LeaseCommandOperationModel(LocalBase):
    __tablename__ = "lease_command_operations"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    idempotency_key: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    action: Mapped[str] = mapped_column(String, nullable=False)
    expected_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    result_revision: Mapped[int] = mapped_column(Integer, nullable=False)
    effective: Mapped[int] = mapped_column(Integer, nullable=False)
    request_json: Mapped[str] = mapped_column(String, nullable=False)
    request_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    response_json: Mapped[str] = mapped_column(String, nullable=False)
    response_fingerprint: Mapped[str] = mapped_column(String, nullable=False)
    correlation_id: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("typeof(expected_revision) = 'integer' AND expected_revision >= 0"),
        CheckConstraint(
            "typeof(result_revision) = 'integer' AND result_revision >= 1 AND result_revision = expected_revision + effective"
        ),
        CheckConstraint("typeof(effective) = 'integer' AND effective IN (0, 1)"),
        CheckConstraint("length(trim(idempotency_key)) BETWEEN 1 AND 200"),
        CheckConstraint(
            "length(request_fingerprint) = 64 AND request_fingerprint NOT GLOB '*[^0-9a-f]*'"
        ),
        CheckConstraint(
            "length(response_fingerprint) = 64 AND response_fingerprint NOT GLOB '*[^0-9a-f]*'"
        ),
        Index(
            "lease_commands_lease_revision",
            "lease_id",
            "result_revision",
            unique=True,
            sqlite_where=text("effective = 1"),
        ),
    )


class LeaseTermModel(LocalBase):
    __tablename__ = "lease_term_versions"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    effective_on: Mapped[str] = mapped_column(String, nullable=False)
    ends_on: Mapped[str | None] = mapped_column(String)
    base_rent_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    currency_code: Mapped[str] = mapped_column(String, nullable=False)
    payment_frequency: Mapped[str] = mapped_column(String, nullable=False)
    payment_due_day: Mapped[int | None] = mapped_column(Integer)
    agreed_security_deposit_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    proration_method: Mapped[str] = mapped_column(
        String, nullable=False, server_default=text("'actual_days'")
    )
    notice_clause: Mapped[str | None] = mapped_column(String)
    end_of_term_behavior: Mapped[str | None] = mapped_column(String)
    deposit_return_window_days: Mapped[int | None] = mapped_column(Integer)
    deposit_interest_rate_basis_points: Mapped[int | None] = mapped_column(Integer)
    deposit_rule_reference: Mapped[str | None] = mapped_column(String)

    __table_args__ = (
        CheckConstraint("proration_method IN ('actual_days', 'thirty_day_month', 'none')"),
        CheckConstraint("proration_method != 'thirty_day_month' OR payment_frequency = 'monthly'"),
        CheckConstraint("notice_clause IS NULL OR length(trim(notice_clause)) BETWEEN 1 AND 1000"),
        CheckConstraint(
            "end_of_term_behavior IS NULL OR (ends_on IS NOT NULL AND end_of_term_behavior IN ('month_to_month', 'fixed_end', 'renewal_required'))"
        ),
        CheckConstraint(
            "deposit_return_window_days IS NULL OR (typeof(deposit_return_window_days) = 'integer' AND deposit_return_window_days BETWEEN 0 AND 365)"
        ),
        CheckConstraint(
            "deposit_interest_rate_basis_points IS NULL OR (typeof(deposit_interest_rate_basis_points) = 'integer' AND deposit_interest_rate_basis_points BETWEEN 0 AND 100000)"
        ),
        CheckConstraint(
            "deposit_rule_reference IS NULL OR length(trim(deposit_rule_reference)) BETWEEN 1 AND 500"
        ),
        CheckConstraint("ends_on IS NULL OR ends_on > effective_on"),
        CheckConstraint("typeof(base_rent_minor) = 'integer' AND base_rent_minor > 0"),
        CheckConstraint("length(currency_code) = 3 AND currency_code GLOB '[A-Z][A-Z][A-Z]'"),
        CheckConstraint("payment_frequency IN ('monthly', 'weekly')"),
        CheckConstraint(
            "(payment_frequency = 'monthly' AND payment_due_day BETWEEN 1 AND 31) OR (payment_frequency = 'weekly' AND payment_due_day IS NULL)"
        ),
        CheckConstraint("agreed_security_deposit_minor >= 0"),
        Index("lease_terms_lease_dates", "lease_id", "effective_on", "ends_on"),
    )


class LeaseTermRecurringChargeModel(LocalBase):
    __tablename__ = "lease_term_recurring_charges"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_term_id: Mapped[str] = mapped_column(ForeignKey("lease_term_versions.id"), nullable=False)
    charge_kind: Mapped[str] = mapped_column(String, nullable=False)
    label: Mapped[str] = mapped_column(String, nullable=False)
    amount_minor: Mapped[int] = mapped_column(Integer, nullable=False)
    prorate: Mapped[bool] = mapped_column(Integer, nullable=False, server_default="1")
    sort_order: Mapped[int] = mapped_column(Integer, nullable=False, server_default="0")
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    __table_args__ = (
        CheckConstraint("charge_kind IN ('pet_rent', 'parking', 'storage', 'utility', 'other')"),
        CheckConstraint("length(trim(label)) BETWEEN 1 AND 100"),
        CheckConstraint("typeof(amount_minor) = 'integer' AND amount_minor > 0"),
        CheckConstraint("prorate IN (0, 1)"),
        CheckConstraint("typeof(sort_order) = 'integer' AND sort_order >= 0"),
        Index("lease_term_recurring_charges_term", "lease_term_id", "sort_order", "id"),
    )


class LeaseOperatingNoteModel(LocalBase):
    __tablename__ = "lease_operating_notes"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    category: Mapped[str] = mapped_column(String, nullable=False)
    effective_on: Mapped[str] = mapped_column(String, nullable=False)
    note: Mapped[str] = mapped_column(String, nullable=False)
    source_reference: Mapped[str | None] = mapped_column(String)
    actor_kind: Mapped[str] = mapped_column(String, nullable=False)
    actor_reference: Mapped[str | None] = mapped_column(String)
    recorded_at: Mapped[str] = mapped_column(String, nullable=False)
    supersedes_id: Mapped[str | None] = mapped_column(ForeignKey("lease_operating_notes.id"))
    correction_reason: Mapped[str | None] = mapped_column(String)
    __table_args__ = (
        CheckConstraint("category IN ('permission', 'insurance', 'utilities', 'other')"),
        CheckConstraint("length(trim(note)) BETWEEN 1 AND 2000"),
        CheckConstraint(
            "source_reference IS NULL OR length(trim(source_reference)) BETWEEN 1 AND 500"
        ),
        CheckConstraint(
            "(supersedes_id IS NULL AND correction_reason IS NULL) OR (supersedes_id IS NOT NULL AND correction_reason IS NOT NULL AND length(trim(correction_reason)) BETWEEN 1 AND 1000)"
        ),
        Index("lease_operating_notes_history", "lease_id", "recorded_at", "id"),
        Index("lease_operating_notes_superseded", "supersedes_id", unique=True),
    )


LEASE_NOTE_TRIGGERS = tuple(
    f"CREATE TRIGGER lease_operating_notes_no_{action} BEFORE {action.upper()} ON lease_operating_notes BEGIN SELECT RAISE(ABORT, 'Lease operating notes are append-only'); END"
    for action in ("update", "delete")
)


class LeaseParticipantModel(LocalBase):
    __tablename__ = "lease_participants"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    tenant_party_id: Mapped[str] = mapped_column(
        ForeignKey("tenant_profiles.party_id"), nullable=False
    )
    participant_role: Mapped[str] = mapped_column(String, nullable=False)
    starts_on: Mapped[str] = mapped_column(String, nullable=False)
    ends_on: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "participant_role IN ('primary_tenant', 'co_tenant', 'guarantor', 'business_signatory')"
        ),
        CheckConstraint("ends_on IS NULL OR ends_on > starts_on"),
        Index("lease_participants_lease_dates", "lease_id", "starts_on", "ends_on"),
        Index("lease_participants_tenant_dates", "tenant_party_id", "starts_on", "ends_on"),
    )


class LeaseRenewalOptionModel(LocalBase):
    __tablename__ = "lease_renewal_options"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    proposed_starts_on: Mapped[str] = mapped_column(String, nullable=False)
    proposed_ends_on: Mapped[str | None] = mapped_column(String)
    notice_due_on: Mapped[str | None] = mapped_column(String)
    response_due_on: Mapped[str | None] = mapped_column(String)
    decided_on: Mapped[str | None] = mapped_column(String)
    notes: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        CheckConstraint("status IN ('open', 'exercised', 'declined', 'expired', 'withdrawn')"),
        CheckConstraint("proposed_ends_on IS NULL OR proposed_ends_on > proposed_starts_on"),
        CheckConstraint(
            "(status = 'open' AND decided_on IS NULL) OR (status != 'open' AND decided_on IS NOT NULL)"
        ),
        Index(
            "lease_renewals_lease_status_dates",
            "lease_id",
            "status",
            "notice_due_on",
            "response_due_on",
        ),
    )


class LeaseTerminationCaseModel(LocalBase):
    __tablename__ = "lease_termination_cases"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    lease_id: Mapped[str] = mapped_column(ForeignKey("leases.id"), nullable=False)
    status: Mapped[str] = mapped_column(String, nullable=False)
    reason: Mapped[str] = mapped_column(String, nullable=False)
    notice_received_on: Mapped[str] = mapped_column(String, nullable=False)
    requested_termination_on: Mapped[str] = mapped_column(String, nullable=False)
    expected_move_out_on: Mapped[str] = mapped_column(String, nullable=False)
    agreed_termination_on: Mapped[str | None] = mapped_column(String)
    accepted_on: Mapped[str | None] = mapped_column(String)
    completed_on: Mapped[str | None] = mapped_column(String)
    tenant_explanation: Mapped[str | None] = mapped_column(String)
    contract_clause_reference: Mapped[str | None] = mapped_column(String)
    operator_notes: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)
    updated_at: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        CheckConstraint(
            "status IN ('requested', 'under_review', 'proposed', 'accepted', 'withdrawn', 'declined', 'completed')"
        ),
        CheckConstraint(
            "reason IN ('job_relocation', 'military', 'habitability', 'mutual', 'other')"
        ),
        CheckConstraint(
            "(status IN ('accepted', 'completed') AND agreed_termination_on IS NOT NULL AND accepted_on IS NOT NULL) OR (status NOT IN ('accepted', 'completed') AND completed_on IS NULL)"
        ),
        CheckConstraint(
            "(status = 'completed' AND completed_on IS NOT NULL) OR status != 'completed'"
        ),
        Index(
            "lease_termination_cases_lease_status", "lease_id", "status", "requested_termination_on"
        ),
    )


class LeaseTerminationProposalModel(LocalBase):
    __tablename__ = "lease_termination_proposals"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    termination_case_id: Mapped[str] = mapped_column(
        ForeignKey("lease_termination_cases.id"), nullable=False
    )
    proposal_version: Mapped[int] = mapped_column(Integer, nullable=False)
    proposed_termination_on: Mapped[str] = mapped_column(String, nullable=False)
    expected_move_out_on: Mapped[str] = mapped_column(String, nullable=False)
    rent_responsibility_ends_on: Mapped[str | None] = mapped_column(String)
    termination_fee_minor: Mapped[int | None] = mapped_column(Integer)
    currency_code: Mapped[str | None] = mapped_column(String)
    fee_waived: Mapped[bool] = mapped_column(Integer, nullable=False)
    replacement_tenant_condition: Mapped[str | None] = mapped_column(String)
    access_arrangement: Mapped[str | None] = mapped_column(String)
    other_terms: Mapped[str | None] = mapped_column(String)
    response_due_on: Mapped[str | None] = mapped_column(String)
    status: Mapped[str] = mapped_column(String, nullable=False)
    decided_on: Mapped[str | None] = mapped_column(String)
    created_at: Mapped[str] = mapped_column(String, nullable=False)

    __table_args__ = (
        CheckConstraint("proposal_version > 0"),
        CheckConstraint("termination_fee_minor IS NULL OR termination_fee_minor >= 0"),
        CheckConstraint("fee_waived IN (0, 1)"),
        CheckConstraint(
            "(termination_fee_minor IS NULL AND currency_code IS NULL) OR (termination_fee_minor IS NOT NULL AND length(currency_code) = 3 AND currency_code GLOB '[A-Z][A-Z][A-Z]')"
        ),
        CheckConstraint(
            "status IN ('open', 'accepted', 'rejected', 'countered', 'withdrawn', 'expired')"
        ),
        CheckConstraint(
            "(status = 'open' AND decided_on IS NULL) OR (status != 'open' AND decided_on IS NOT NULL)"
        ),
        Index(
            "lease_termination_proposals_case_version",
            "termination_case_id",
            "proposal_version",
            unique=True,
        ),
    )
