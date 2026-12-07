import { useId, useState } from "react";
import type { components } from "@epm/contracts/generated";
import { record, type RequestSchema } from "@epm/contracts/workflows";
import { formatDate, formatUsd } from "../shared/presentation";
import { Fields, type Choices } from "./fields";
import { dollarCents } from "./receipt-fields";

type TerminationCase = components["schemas"]["TerminationCaseResponse"];

function subset(schema: RequestSchema, keys: string[]): RequestSchema {
  return {
    ...schema,
    properties: Object.fromEntries(
      keys.filter((key) => schema.properties?.[key]).map((key) => [key, schema.properties![key]]),
    ),
  };
}

function proposalFee(proposal: TerminationCase["proposals"][number]) {
  if (proposal.feeWaived) return "Waived";
  return proposal.terminationFeeMinor == null
    ? "None"
    : formatUsd(proposal.terminationFeeMinor / 100);
}

function centsToDollars(minor: unknown): string {
  if (typeof minor !== "number" || !Number.isFinite(minor)) return "";
  return (minor / 100).toFixed(2);
}

export function LeaseTerminationCreateFields({
  schema,
  values,
  disabled,
  onChange,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  function fields(keys: string[], handleChange?: (next: Record<string, unknown>) => void) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => (handleChange ?? onChange)(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  const [manualMoveOut, setManualMoveOut] = useState(
    !!values.expectedMoveOutOn && values.expectedMoveOutOn !== values.requestedTerminationOn,
  );
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Termination request details">
        <h3>Request details</h3>
        <div className="tidy-form-grid">
          {fields(["reason", "noticeReceivedOn"])}
          {fields(["requestedTerminationOn", "expectedMoveOutOn"], (next) => {
            if (next.expectedMoveOutOn !== values.expectedMoveOutOn) setManualMoveOut(true);
            if (next.requestedTerminationOn !== values.requestedTerminationOn && !manualMoveOut) {
              onChange({ ...next, expectedMoveOutOn: next.requestedTerminationOn });
              return;
            }
            onChange(next);
          })}
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Reference and notes">
        <h3>Reference and notes</h3>
        <div className="tidy-form-grid">
          {fields(["contractClauseReference", "tenantExplanation", "operatorNotes"])}
        </div>
      </section>
    </div>
  );
}

export function LeaseTerminationProposalFields({
  schema,
  values,
  disabled,
  onChange,
  onFeeValidity,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  onFeeValidity: (valid: boolean) => void;
}) {
  const feeWaived = values.feeWaived === true;
  const [feeText, setFeeText] = useState(() => centsToDollars(values.terminationFeeMinor));
  const feeId = useId();
  const [feeTouched, setFeeTouched] = useState(false);
  const invalidFee = !!feeText.trim() && dollarCents(feeText) === undefined;
  const [manualRentEnd, setManualRentEnd] = useState(
    !!values.rentResponsibilityEndsOn &&
      values.rentResponsibilityEndsOn !== values.proposedTerminationOn,
  );
  const hasOptionalTerms = Boolean(
    values.replacementTenantCondition || values.accessArrangement || values.otherTerms,
  );

  function fields(keys: string[], handleChange?: (next: Record<string, unknown>) => void) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => (handleChange ?? onChange)(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  function handleFeeChange(raw: string) {
    setFeeText(raw);
    const minor = dollarCents(raw);
    onFeeValidity(!raw.trim() || minor !== undefined);
    const next = { ...values };
    delete next.terminationFeeMinor;
    delete next.currencyCode;
    if (minor !== undefined) {
      next.terminationFeeMinor = minor;
      next.currencyCode = "USD";
    }
    onChange(next);
  }

  function handleFeeBlur() {
    setFeeTouched(true);
    const trimmed = feeText.trim();
    if (!trimmed) return;
    const minor = dollarCents(trimmed);
    if (minor != null && minor >= 0) {
      setFeeText((minor / 100).toFixed(2));
    }
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Proposed dates">
        <h3>Key dates</h3>
        <div className="tidy-form-grid">
          {fields(
            [
              "proposedTerminationOn",
              "expectedMoveOutOn",
              "rentResponsibilityEndsOn",
              "responseDueOn",
            ],
            (next) => {
              if (next.rentResponsibilityEndsOn !== values.rentResponsibilityEndsOn)
                setManualRentEnd(true);
              if (next.proposedTerminationOn !== values.proposedTerminationOn && !manualRentEnd)
                next.rentResponsibilityEndsOn = next.proposedTerminationOn;
              onChange(next);
            },
          )}
        </div>
        <p>If the last rent day is blank, rent runs through the proposed lease end.</p>
      </section>
      <section className="tidy-form-section" aria-label="Termination fee">
        <h3>Termination fee</h3>
        <p>This records the agreed fee. It does not post a charge or a payment.</p>
        <div className="tidy-form-grid">
          {fields(["feeWaived"], (next) => {
            if (next.feeWaived === true) {
              setFeeText("");
              setFeeTouched(false);
              onFeeValidity(true);
              const cleaned = { ...next };
              delete cleaned.terminationFeeMinor;
              delete cleaned.currencyCode;
              onChange(cleaned);
              return;
            }
            onChange(next);
          })}
          {!feeWaived && (
            <div className="workflow-field">
              <label htmlFor={feeId}>Termination fee (USD)</label>
              <input
                id={feeId}
                name="Termination fee (USD)"
                aria-invalid={feeTouched && invalidFee}
                aria-describedby={feeTouched && invalidFee ? `${feeId}-error` : undefined}
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                disabled={disabled}
                value={feeText}
                onChange={(event) => handleFeeChange(event.target.value)}
                onBlur={handleFeeBlur}
              />
              {feeTouched && invalidFee && (
                <p id={`${feeId}-error`}>
                  Enter USD with up to two decimal places, or leave the fee blank.
                </p>
              )}
            </div>
          )}
        </div>
      </section>
      <details
        className="tidy-form-section"
        open={hasOptionalTerms || undefined}
        aria-label="Optional conditions"
      >
        <summary>Optional conditions and terms</summary>
        <div className="tidy-form-grid">
          {fields(["replacementTenantCondition", "accessArrangement", "otherTerms"])}
        </div>
      </details>
    </div>
  );
}

export function LeaseTerminationAcceptFields({
  schema,
  values,
  disabled,
  onChange,
  choices,
  terminationCase,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  choices?: Choices;
  terminationCase?: TerminationCase;
}) {
  const selectedProposal = terminationCase?.proposals.find((p) => p.id === values.proposalId);
  const activeProposal = terminationCase?.proposals.find((p) => p.status === "accepted");
  const pastDue =
    selectedProposal?.responseDueOn &&
    typeof values.acceptedOn === "string" &&
    values.acceptedOn > selectedProposal.responseDueOn;

  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(value) => {
          const next = record(value);
          if (next.proposalId !== values.proposalId || next.acceptedOn !== values.acceptedOn)
            next.confirmed = false;
          onChange(next);
        }}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
        fieldLabels={{
          proposalId: "Proposal",
          ...(pastDue
            ? { confirmed: "I confirm the agreement was accepted after the response deadline" }
            : {}),
        }}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Accept proposal">
        {terminationCase?.status === "accepted" && (
          <p>
            Accepting this replacement preserves the previous version in history. Review any rent or
            checks based on the prior agreement after saving.
          </p>
        )}
        <div className="tidy-form-grid">{fields(["proposalId", "acceptedOn"])}</div>
        {selectedProposal && (
          <div className="record-detail-panel" aria-label="Selected proposal summary">
            <dl className="money-facts">
              <div>
                <dt>Proposed lease end</dt>
                <dd>{formatDate(selectedProposal.proposedTerminationOn)}</dd>
              </div>
              <div>
                <dt>Expected move-out</dt>
                <dd>{formatDate(selectedProposal.expectedMoveOutOn)}</dd>
              </div>
              <div>
                <dt>Rent responsibility through</dt>
                <dd>
                  {formatDate(
                    selectedProposal.rentResponsibilityEndsOn ??
                      selectedProposal.proposedTerminationOn,
                  )}
                </dd>
              </div>
              <div>
                <dt>Termination fee</dt>
                <dd>{proposalFee(selectedProposal)}</dd>
              </div>
            </dl>
            {activeProposal && activeProposal.id !== selectedProposal.id && (
              <p>
                Replaces proposal {activeProposal.proposalVersion}, with lease end{" "}
                {formatDate(activeProposal.proposedTerminationOn)} and rent through{" "}
                {formatDate(
                  activeProposal.rentResponsibilityEndsOn ?? activeProposal.proposedTerminationOn,
                )}
                , expected move-out {formatDate(activeProposal.expectedMoveOutOn)}, and fee{" "}
                {proposalFee(activeProposal)}.
              </p>
            )}
            {(["replacementTenantCondition", "accessArrangement", "otherTerms"] as const).map(
              (key) => {
                const name = {
                  replacementTenantCondition: "Replacement tenant",
                  accessArrangement: "Access arrangement",
                  otherTerms: "Other terms",
                }[key];
                const previous = activeProposal?.[key];
                const next = selectedProposal[key];
                if (!previous && !next) return null;
                return (
                  <p key={key}>
                    <strong>{name}</strong>{" "}
                    {previous && previous !== next ? `Previously: ${previous}. ` : ""}
                    {next ?? "Removed"}
                  </p>
                );
              },
            )}
            {pastDue && (
              <p>
                The response deadline was {formatDate(selectedProposal.responseDueOn!)}. Confirm
                that acceptance still took place.
              </p>
            )}
          </div>
        )}
        {fields(["confirmed"])}
      </section>
    </div>
  );
}

export function LeaseTerminationTransitionFields({
  schema,
  values,
  disabled,
  onChange,
  rescinding = false,
  withdrawingReplacement = false,
  caseStatus,
  directedDecision,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  rescinding?: boolean;
  withdrawingReplacement?: boolean;
  caseStatus?: string;
  directedDecision?: "under_review" | "declined" | "withdrawn";
  onChange: (next: Record<string, unknown>) => void;
}) {
  function fields(keys: string[]) {
    return (
      <Fields
        schema={{
          ...subset(schema, keys),
          properties: keys.includes("status")
            ? {
                status: {
                  ...schema.properties?.status,
                  enum:
                    caseStatus === "requested"
                      ? ["under_review", "withdrawn", "declined"]
                      : ["withdrawn", "declined"],
                },
              }
            : subset(schema, keys).properties,
        }}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
        fieldLabels={
          rescinding
            ? { operatorNotes: "Reason the agreement was rescinded" }
            : withdrawingReplacement
              ? { operatorNotes: "Reason the replacement was withdrawn" }
              : undefined
        }
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Review status">
        <div className="tidy-form-grid">
          {rescinding ? (
            <p>
              Record why the agreement was rescinded. The original lease terms apply again. Review
              any rent or checks based on the rescinded agreement.
            </p>
          ) : withdrawingReplacement ? (
            <p>The current accepted agreement stays in effect after this proposal is withdrawn.</p>
          ) : directedDecision ? (
            <p>
              {directedDecision === "under_review"
                ? "Mark this request as under review."
                : "This closes the request and any open proposal. The lease stays signed."}
            </p>
          ) : (
            fields(["status"])
          )}
          {fields(["operatorNotes"])}
        </div>
      </section>
    </div>
  );
}

export function LeaseTerminationCompleteFields({
  schema,
  values,
  disabled,
  onChange,
  terminationCase,
  recordedMoveOutOn,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  terminationCase?: TerminationCase;
  recordedMoveOutOn?: string | null;
}) {
  function fields(keys: string[], fieldLabels?: Record<string, string>) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
        fieldLabels={fieldLabels}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      {terminationCase && (
        <div className="record-detail-panel" aria-label="Accepted termination summary">
          <dl className="money-facts">
            {terminationCase.agreedTerminationOn && (
              <div>
                <dt>Agreed lease end</dt>
                <dd>{formatDate(terminationCase.agreedTerminationOn)}</dd>
              </div>
            )}
            <div>
              <dt>Expected move-out</dt>
              <dd>{formatDate(terminationCase.expectedMoveOutOn)}</dd>
            </div>
            {terminationCase.acceptedOn && (
              <div>
                <dt>Accepted on</dt>
                <dd>{formatDate(terminationCase.acceptedOn)}</dd>
              </div>
            )}
          </dl>
        </div>
      )}
      <section className="tidy-form-section" aria-label="Complete termination">
        <div className="space-archive-notice">
          <p>
            {recordedMoveOutOn
              ? `Use the recorded first vacant day, ${formatDate(recordedMoveOutOn)}. Correct the recorded vacancy from the lease if this date is wrong.`
              : "Enter the first day the unit was vacant after move-out. Completing termination updates the lease and occupancy."}
          </p>
        </div>
        {!recordedMoveOutOn && (
          <div className="tidy-form-grid">
            {fields(["actualMoveOutOn"], { actualMoveOutOn: "Move-out / first vacant date" })}
          </div>
        )}
        {terminationCase &&
          typeof values.actualMoveOutOn === "string" &&
          values.actualMoveOutOn !== terminationCase.expectedMoveOutOn && (
            <p>
              The vacancy date differs from the expected move-out. Review the agreed dates and the
              actual vacancy before saving.
            </p>
          )}
        {fields(["confirmed"], {
          confirmed: "I confirm the tenant has moved out and the termination is complete",
        })}
      </section>
    </div>
  );
}
