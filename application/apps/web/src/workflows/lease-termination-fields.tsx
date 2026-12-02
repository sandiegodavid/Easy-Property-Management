import { useState } from "react";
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

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Termination request details">
        <h3>Request details</h3>
        <div className="tidy-form-grid">
          {fields(["reason", "noticeReceivedOn"])}
          {fields(["requestedTerminationOn", "expectedMoveOutOn"], (next) => {
            const prevReq = values.requestedTerminationOn;
            const nextReq = next.requestedTerminationOn;
            if (
              typeof nextReq === "string" &&
              nextReq &&
              nextReq !== prevReq &&
              !next.expectedMoveOutOn
            ) {
              onChange({ ...next, expectedMoveOutOn: nextReq });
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
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const feeWaived = values.feeWaived === true;
  const [feeText, setFeeText] = useState(() => centsToDollars(values.terminationFeeMinor));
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
    const trimmed = raw.trim();
    if (!trimmed) {
      const next = { ...values };
      delete next.terminationFeeMinor;
      delete next.currencyCode;
      onChange(next);
      return;
    }
    const minor = dollarCents(trimmed);
    if (minor != null && minor >= 0) {
      onChange({ ...values, terminationFeeMinor: minor, currencyCode: "USD" });
    }
  }

  function handleFeeBlur() {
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
          {fields([
            "proposedTerminationOn",
            "expectedMoveOutOn",
            "rentResponsibilityEndsOn",
            "responseDueOn",
          ])}
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Termination fee">
        <h3>Termination fee</h3>
        <div className="tidy-form-grid">
          {fields(["feeWaived"], (next) => {
            if (next.feeWaived === true) {
              setFeeText("");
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
              <label htmlFor="termination-fee-usd">Termination fee (USD)</label>
              <input
                id="termination-fee-usd"
                type="text"
                inputMode="decimal"
                placeholder="0.00"
                disabled={disabled}
                value={feeText}
                onChange={(event) => handleFeeChange(event.target.value)}
                onBlur={handleFeeBlur}
              />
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

  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Accept proposal">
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
                <dt>Termination fee</dt>
                <dd>
                  {selectedProposal.feeWaived
                    ? "Waived"
                    : selectedProposal.terminationFeeMinor != null
                      ? formatUsd(selectedProposal.terminationFeeMinor / 100)
                      : "None"}
                </dd>
              </div>
            </dl>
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
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Review status">
        <div className="tidy-form-grid">
          {fields(["status"])}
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
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  terminationCase?: TerminationCase;
}) {
  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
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
        <div className="tidy-form-grid">{fields(["actualMoveOutOn"])}</div>
        {fields(["confirmed"])}
      </section>
    </div>
  );
}
