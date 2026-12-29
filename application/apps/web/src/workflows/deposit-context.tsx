import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { record, scalar, workflows, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { Fields, label as labelText, normalizeDollarString } from "./fields";
import { readResult } from "./reads";
import { DeductionEvidenceStatus, deductionEvidenceIssues } from "./deduction-evidence";
import {
  collectedDepositMinor,
  depositDraftTotals,
  depositQueueStages,
  depositSettlementState,
  heldDepositMinor,
} from "./deposit-settlement-state";
import { cents, MoneyFacts } from "./money-presentation";
import { moneyRecordUrl } from "./money-records";
import { ParentBackLink, SourceWorkflowLink } from "../shared/home-navigation";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { formatDate, formatUsd } from "../shared/presentation";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { partyNames } from "../shared/party-names";

function minor(value: unknown) {
  const text = scalar(value, "");
  if (!/^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$/.test(text)) return undefined;
  return BigInt(text.replace(".", ""));
}
const calculatorFields = ["calculatorPrincipal", "annualRateBasisPoints", "startsOn", "endsOn"];
function interestPreview(values: Record<string, unknown>) {
  const principal = minor(values.calculatorPrincipal),
    rate = Number(values.annualRateBasisPoints);
  const startText = scalar(values.startsOn, ""),
    endText = scalar(values.endsOn, "");
  if (![startText, endText].every((value) => /^\d{4}-\d{2}-\d{2}$/.test(value))) return undefined;
  const start = Date.parse(`${startText}T00:00:00Z`),
    end = Date.parse(`${endText}T00:00:00Z`);
  if (
    !Number.isFinite(start) ||
    !Number.isFinite(end) ||
    new Date(start).toISOString().slice(0, 10) !== startText ||
    new Date(end).toISOString().slice(0, 10) !== endText
  )
    return undefined;
  const days = (end - start) / 86_400_000;
  if (
    !principal ||
    !Number.isInteger(rate) ||
    rate < 1 ||
    rate > 100_000 ||
    days < 1 ||
    days > 36_600
  )
    return undefined;
  const denominator = 10_000n * 365n;
  const rounded = (principal * BigInt(rate) * BigInt(days) + denominator / 2n) / denominator;
  return { days, amount: cents(rounded), overflow: rounded > 9_999_999_999n };
}
export function creditReady(values: Record<string, unknown>) {
  if (
    !calculatorFields.some(
      (field) => values[field] !== undefined && values[field] !== null && values[field] !== "",
    )
  )
    return !values.overrideReason;
  const preview = interestPreview(values);
  return (
    values.kind === "interest" &&
    !!preview &&
    !preview.overflow &&
    Boolean(minor(values.amount)) &&
    (minor(values.amount) !== minor(preview.amount)
      ? !!scalar(values.overrideReason, "").trim()
      : !values.overrideReason)
  );
}
function basisPointsToPercentText(value: unknown) {
  return typeof value === "number" && Number.isInteger(value) && value >= 1 && value <= 100_000
    ? String(value / 100)
    : "";
}
function percentTextToBasisPoints(text: string) {
  const trimmed = text.trim();
  if (!trimmed || !/^(?:\d+(?:\.\d{0,2})?|\.\d{1,2})$/.test(trimmed)) return undefined;
  const parsed = Number(trimmed);
  if (!Number.isFinite(parsed)) return undefined;
  const basisPoints = Math.round(parsed * 100);
  return basisPoints >= 1 && basisPoints <= 100_000 ? basisPoints : undefined;
}
export function DepositSettlementFields({
  formKey,
  account,
  schema,
  values,
  disabled,
  onChange,
  fieldHints,
}: {
  formKey: string;
  account: Record<string, unknown>;
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
  fieldHints?: Record<string, string>;
}) {
  const properties = schema.properties ?? {};
  const leaseStatus = scalar(account.leaseStatus);
  const actualMoveOutOn = scalar(account.actualMoveOutOn);
  const settlementDueOn = scalar(values.settlementDueOn);
  const needsEarlySettlement =
    (formKey === "finance.deposit_settlement.create" ||
      formKey === "finance.deposit_settlement.create_for_lease") &&
    (!["ended", "terminated", "void"].includes(leaseStatus) ||
      (leaseStatus !== "void" && !actualMoveOutOn));
  const showEarlySettlement =
    "eligibilityOverrideConfirmed" in properties &&
    (needsEarlySettlement ||
      values.eligibilityOverrideConfirmed === true ||
      Boolean(scalar(values.eligibilityOverrideReason, "").trim()));
  const needsDeadlineOverride = Boolean(
    actualMoveOutOn && settlementDueOn && settlementDueOn < actualMoveOutOn,
  );
  const showDeadlineOverride =
    "deadlineOverrideConfirmed" in properties &&
    (needsDeadlineOverride ||
      values.deadlineOverrideConfirmed === true ||
      Boolean(scalar(values.deadlineOverrideReason, "").trim()));
  const detailProperties = Object.fromEntries(
    ["settlementDueOn", "legalRuleReference", "reviewNotes"]
      .filter((key) => key in properties)
      .map((key) => [key, properties[key]]),
  );
  const earlyProperties = Object.fromEntries(
    [
      "eligibilityOverrideConfirmed",
      ...(values.eligibilityOverrideConfirmed === true ||
      Boolean(scalar(values.eligibilityOverrideReason, "").trim())
        ? ["eligibilityOverrideReason"]
        : []),
    ]
      .filter((key) => key in properties)
      .map((key) => [key, properties[key]]),
  );
  const deadlineProperties = Object.fromEntries(
    [
      "deadlineOverrideConfirmed",
      ...(values.deadlineOverrideConfirmed === true ||
      Boolean(scalar(values.deadlineOverrideReason, "").trim())
        ? ["deadlineOverrideReason"]
        : []),
    ]
      .filter((key) => key in properties)
      .map((key) => [key, properties[key]]),
  );
  const updateSettlement = (next: Record<string, unknown>) => {
    const updated = { ...next };
    for (const key of ["settlementDueOn", "legalRuleReference"]) {
      if (values[key] !== undefined && updated[key] === undefined) updated[key] = null;
    }
    if (
      values.eligibilityOverrideConfirmed === true &&
      updated.eligibilityOverrideConfirmed === false
    ) {
      updated.eligibilityOverrideReason = undefined;
    }
    if (values.deadlineOverrideConfirmed === true && updated.deadlineOverrideConfirmed === false) {
      updated.deadlineOverrideReason = undefined;
    }
    onChange(updated);
  };
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Settlement details">
        <h4>Settlement details</h4>
        {actualMoveOutOn && (
          <p className="field-hint">Move-out recorded for {formatDate(actualMoveOutOn)}.</p>
        )}
        {typeof account.suggestedSettlementDueOn === "string" && (
          <p className="field-hint">
            Suggested from the lease terms: {formatDate(account.suggestedSettlementDueOn)}
            {" · "}
            {String(account.depositReturnWindowDays)} days after the first vacant day.
            {values.settlementDueOn !== account.suggestedSettlementDueOn && (
              <>
                {" "}
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() =>
                    updateSettlement({
                      ...values,
                      settlementDueOn: account.suggestedSettlementDueOn,
                    })
                  }
                >
                  Use suggested deadline
                </button>
              </>
            )}
          </p>
        )}
        {typeof account.depositRuleReference === "string" && (
          <p className="field-hint">
            Lease term reference: {account.depositRuleReference}
            {values.legalRuleReference !== account.depositRuleReference && (
              <>
                {" "}
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() =>
                    updateSettlement({
                      ...values,
                      legalRuleReference: account.depositRuleReference,
                    })
                  }
                >
                  Use lease reference
                </button>
              </>
            )}
          </p>
        )}
        <Fields
          schema={{ ...schema, properties: detailProperties }}
          value={values}
          onChange={(next) => updateSettlement(record(next))}
          disabled={disabled}
          showChangeControls={false}
          fieldLabels={{ settlementDueOn: "Settlement deadline" }}
          fieldHints={{
            reviewNotes: "Optional internal notes for preparing or reviewing this settlement.",
            ...fieldHints,
          }}
        />
      </section>
      {(showEarlySettlement || showDeadlineOverride) && (
        <section className="tidy-form-section" aria-label="Timing exceptions">
          <h4>Timing exceptions</h4>
          {showEarlySettlement && (
            <>
              <p className="field-hint">
                This lease is still active or does not have a recorded move-out date. If the tenant
                has moved out, record move-out on the lease first — or confirm below to prepare the
                settlement early.
              </p>
              <Fields
                schema={{ ...schema, properties: earlyProperties }}
                value={values}
                onChange={(next) => updateSettlement(record(next))}
                disabled={disabled}
                showChangeControls={false}
                fieldHints={fieldHints}
              />
            </>
          )}
          {showDeadlineOverride && (
            <>
              <p className="field-hint">
                The settlement deadline is earlier than the recorded move-out date
                {actualMoveOutOn ? ` (${formatDate(actualMoveOutOn)})` : ""}. Confirm below and
                explain why.
              </p>
              <Fields
                schema={{ ...schema, properties: deadlineProperties }}
                value={values}
                onChange={(next) => updateSettlement(record(next))}
                disabled={disabled}
                showChangeControls={false}
                fieldHints={fieldHints}
              />
            </>
          )}
        </section>
      )}
    </div>
  );
}
export function DepositCreditFields({
  schema,
  values,
  disabled,
  onChange,
  fieldHints,
  suggestedRate,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
  fieldHints?: Record<string, string>;
  suggestedRate?: number;
}) {
  const properties = schema.properties ?? {};
  const isInterest = values.kind === "interest";
  const preview = isInterest ? interestPreview(values) : undefined;
  const rateHintId = useId();
  const [rateDraft, setRateDraft] = useState<{ basisPoints: unknown; text: string } | null>(null);
  const rateText =
    rateDraft && rateDraft.basisPoints === values.annualRateBasisPoints
      ? rateDraft.text
      : basisPointsToPercentText(values.annualRateBasisPoints);
  const rateInvalid = rateText.trim() !== "" && percentTextToBasisPoints(rateText) === undefined;
  const enteredAmountMinor = minor(values.amount);
  const amountDiffersFromCalculated = Boolean(
    isInterest &&
    preview &&
    !preview.overflow &&
    enteredAmountMinor !== undefined &&
    enteredAmountMinor !== minor(preview.amount),
  );
  const showOverrideReason =
    isInterest &&
    (amountDiffersFromCalculated || Boolean(scalar(values.overrideReason, "").trim()));
  const detailProperties = Object.fromEntries(
    (isInterest ? ["kind", "description"] : ["kind", "description", "amount"])
      .filter((key) => key in properties)
      .map((key) => [key, properties[key]]),
  );
  const amountProperties = Object.fromEntries(
    ["amount", ...(showOverrideReason ? ["overrideReason"] : [])]
      .filter((key) => key in properties)
      .map((key) => [key, properties[key]]),
  );
  const principalProperties = Object.fromEntries(
    ["calculatorPrincipal"].filter((key) => key in properties).map((key) => [key, properties[key]]),
  );
  const rangeProperties = Object.fromEntries(
    ["startsOn", "endsOn"].filter((key) => key in properties).map((key) => [key, properties[key]]),
  );
  const hasCalculatorValues =
    calculatorFields.some(
      (field) => values[field] !== undefined && values[field] !== null && values[field] !== "",
    ) || rateText.trim() !== "";
  const clearCalculator = () => {
    setRateDraft(null);
    onChange({
      ...values,
      calculatorPrincipal: undefined,
      annualRateBasisPoints: undefined,
      startsOn: undefined,
      endsOn: undefined,
      overrideReason: undefined,
    });
  };
  const updateCredit = (next: Record<string, unknown>) => {
    if (next.kind === "other") {
      setRateDraft(null);
      onChange({
        ...next,
        description:
          scalar(next.description) === "Security deposit interest" ? "" : next.description,
        calculatorPrincipal: undefined,
        annualRateBasisPoints: undefined,
        startsOn: undefined,
        endsOn: undefined,
        overrideReason: undefined,
      });
      return;
    }
    if (
      next.kind === "interest" &&
      values.kind !== "interest" &&
      !scalar(next.description).trim()
    ) {
      onChange({ ...next, description: "Security deposit interest" });
      return;
    }
    if (preview && minor(next.amount) === minor(preview.amount) && next.overrideReason) {
      onChange({ ...next, overrideReason: undefined });
      return;
    }
    onChange(next);
  };
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Credit details">
        <h4>Credit details</h4>
        <Fields
          schema={{ ...schema, properties: detailProperties }}
          value={values}
          onChange={(next) => updateCredit(record(next))}
          disabled={disabled}
          showChangeControls={false}
          fieldHints={{
            description: "Give this credit a short name that will make sense on the statement.",
            ...fieldHints,
          }}
        />
      </section>
      {isInterest && (
        <>
          <section className="tidy-form-section" aria-label="Simple interest calculator">
            <h4>Simple interest calculator</h4>
            <p className="field-hint">
              Uses a 365-day year from the start date up to the day before the end date. If the
              statutory or bank rate changed during the lease, add one interest credit per date
              range — or leave these blank to enter actual bank interest directly.
            </p>
            {(suggestedRate !== undefined ||
              Boolean(
                values.calculatorPrincipal ||
                values.annualRateBasisPoints != null ||
                values.startsOn ||
                values.endsOn,
              )) && (
              <p className="field-hint">
                {suggestedRate !== undefined && (
                  <>
                    Annual interest rate in the lease: {suggestedRate / 100}%.
                    {suggestedRate > 0 && values.annualRateBasisPoints !== suggestedRate && (
                      <>
                        {" "}
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => {
                            setRateDraft(null);
                            onChange({ ...values, annualRateBasisPoints: suggestedRate });
                          }}
                        >
                          Use lease rate
                        </button>
                      </>
                    )}
                  </>
                )}
                {Boolean(
                  values.calculatorPrincipal ||
                  values.annualRateBasisPoints != null ||
                  values.startsOn ||
                  values.endsOn,
                ) && (
                  <>
                    {" "}
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => {
                        setRateDraft(null);
                        const next = { ...values };
                        delete next.calculatorPrincipal;
                        delete next.annualRateBasisPoints;
                        delete next.startsOn;
                        delete next.endsOn;
                        onChange(next);
                      }}
                    >
                      Clear calculator
                    </button>
                  </>
                )}
              </p>
            )}
            <Fields
              schema={{ ...schema, properties: principalProperties }}
              value={values}
              onChange={(next) => onChange(record(next))}
              disabled={disabled}
              showChangeControls={false}
              fieldHints={{
                calculatorPrincipal:
                  "Deposit balance earning interest, in dollars (for example, 1000.00).",
              }}
            />
            {"annualRateBasisPoints" in properties && (
              <div className="field-control">
                <label>
                  Annual interest rate (%)
                  <input
                    type="text"
                    inputMode="decimal"
                    placeholder="e.g. 5 or 2.25"
                    disabled={disabled}
                    aria-describedby={rateHintId}
                    aria-invalid={rateInvalid || undefined}
                    value={rateText}
                    onChange={(event) => {
                      const text = event.target.value;
                      const bp = text.trim() === "" ? undefined : percentTextToBasisPoints(text);
                      setRateDraft({ basisPoints: bp, text });
                      onChange({
                        ...values,
                        annualRateBasisPoints: bp,
                      });
                    }}
                  />
                </label>
                <p className="field-hint" id={rateHintId}>
                  {rateInvalid
                    ? "Enter a percentage from 0.01 to 1000 (up to 2 decimal places)."
                    : "Annual percentage rate (for example, 5 for 5% or 2.25 for 2.25%)."}
                </p>
              </div>
            )}
            <Fields
              schema={{ ...schema, properties: rangeProperties }}
              value={values}
              onChange={(next) => onChange(record(next))}
              disabled={disabled}
              showChangeControls={false}
              fieldHints={{
                startsOn: "First day interest accrues (inclusive).",
                endsOn: "End of the date range (counts up to the day before this date).",
              }}
            />
            {hasCalculatorValues && !disabled && (
              <div className="lease-detail-actions">
                <button type="button" onClick={clearCalculator}>
                  Clear calculator inputs
                </button>
              </div>
            )}
            <InterestCreditReview values={values} locked={disabled} onChange={onChange} />
          </section>
          <section className="tidy-form-section" aria-label="Credit amount">
            <h4>Credit amount</h4>
            <Fields
              schema={{ ...schema, properties: amountProperties }}
              value={values}
              onChange={(next) => updateCredit(record(next))}
              disabled={disabled}
              showChangeControls={false}
              fieldHints={{
                ...fieldHints,
                amount:
                  preview && !preview.overflow
                    ? `Calculated interest is ${formatUsd(preview.amount)}. Use the button above to fill this amount, or enter a different amount with an override reason.`
                    : (fieldHints?.amount ?? "Enter the amount to add to the refund in dollars."),
                overrideReason:
                  "Required when the applied credit differs from the calculated interest.",
              }}
            />
          </section>
        </>
      )}
    </div>
  );
}
function InterestCreditReview({
  values,
  locked,
  onChange,
}: {
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  if (values.kind !== "interest") return null;
  const preview = interestPreview(values);
  const enteredAmount = minor(values.amount);
  const matchesCalculated = Boolean(preview && enteredAmount === minor(preview.amount));
  const differsFromCalculated = Boolean(
    preview && enteredAmount !== undefined && enteredAmount !== minor(preview.amount),
  );
  return (
    <section
      className="record-detail-panel deposit-credit-review"
      aria-label="Simple interest review"
    >
      <h5>Calculated interest</h5>
      {preview ? (
        <>
          <p>
            {preview.days} days · Calculated interest: {formatUsd(preview.amount)}
          </p>
          <p>
            Principal: {formatUsd(scalar(values.calculatorPrincipal))} · Annual rate:{" "}
            {Number(values.annualRateBasisPoints) / 100}% · {formatDate(scalar(values.startsOn))} to{" "}
            {formatDate(scalar(values.endsOn))}
          </p>
          {preview.overflow ? (
            <p role="alert">Calculation exceeds the permitted credit amount.</p>
          ) : (
            <>
              {differsFromCalculated ? (
                <p role="alert">
                  Credit amount below differs from the calculation. Click Use calculated interest or
                  enter an override reason below.
                </p>
              ) : matchesCalculated ? (
                <p className="field-hint">Credit amount below matches the calculated interest.</p>
              ) : (
                <p className="field-hint">
                  Click Use calculated interest to fill the Credit amount field below.
                </p>
              )}
              <div className="lease-detail-actions">
                <button
                  type="button"
                  disabled={locked || preview.amount === "0.00" || matchesCalculated}
                  onClick={() =>
                    onChange({ ...values, amount: preview.amount, overrideReason: undefined })
                  }
                >
                  Use calculated interest
                </button>
              </div>
            </>
          )}
        </>
      ) : (
        <p>Enter the principal, annual rate and date range to calculate interest.</p>
      )}
    </section>
  );
}

export function depositDuplicates(
  formKey: string,
  values: Record<string, unknown>,
  children: Record<string, unknown>[],
) {
  const receipt = formKey === "finance.deposit_receipt.create",
    refund = formKey === "finance.deposit_refund.create";
  if (!receipt && !refund) return [];
  const amount = normalizeDollarString(scalar(values.amount));
  if (!minor(amount) || !values[receipt ? "receivedOn" : "paidOn"]) return [];
  return children
    .filter(
      (item) =>
        !item.voidedAt &&
        item[receipt ? "receivedOn" : "paidOn"] === values[receipt ? "receivedOn" : "paidOn"] &&
        item.amount === amount &&
        (item[receipt ? "receivedFromPartyId" : "recipientPartyId"] ?? null) ===
          (values[receipt ? "receivedFromPartyId" : "recipientPartyId"] || null),
    )
    .slice(0, 10);
}

export function depositPaymentProblem(
  formKey: string,
  values: Record<string, unknown>,
  account: Record<string, unknown>,
  settlement: Record<string, unknown> | undefined,
  today: string | undefined,
) {
  const receipt =
    formKey === "finance.deposit_receipt.create" ||
    formKey === "finance.deposit_receipt.create_for_lease";
  const refund = formKey === "finance.deposit_refund.create";
  if (!receipt && !refund) return;
  if (refund && !values.recipientPartyId) return "Choose who received the refund.";
  if (receipt && values.receivedByKind === "party" && !values.receivedByPartyId)
    return "Choose who received the deposit.";
  const amount = minor(normalizeDollarString(scalar(values.amount)));
  if (!amount) return "Enter a valid payment amount greater than zero.";
  const date = scalar(values[receipt ? "receivedOn" : "paidOn"]);
  if (!date) return "Enter the date the payment was made.";
  if (today && date > today) return "Enter today’s date or an earlier date for this property.";
  if (refund && settlement) {
    const { remaining } = depositSettlementState(settlement);
    if (remaining !== undefined && amount > remaining)
      return "Enter an amount within the remaining approved refund.";
  }
  const agreed = minor(account.agreedAmount);
  const collected = collectedDepositMinor(account);
  if (
    receipt &&
    agreed !== undefined &&
    collected !== undefined &&
    collected + amount > agreed &&
    !(values.overageConfirmed === true && scalar(values.overageReason).trim())
  )
    return "Confirm and explain the deposit overage.";
  if (values.historicalPartyConfirmed && !scalar(values.historicalPartyReason).trim())
    return "Explain why the archived person or business was selected.";
  if (
    receipt &&
    ["ended", "terminated", "void"].includes(scalar(account.leaseStatus)) &&
    !(values.historicalEntryConfirmed === true && scalar(values.historicalEntryReason).trim())
  )
    return "Confirm and explain the historical deposit payment.";
  if (values.historicalEntryConfirmed && !scalar(values.historicalEntryReason).trim())
    return "Explain why this deposit was recorded after the lease ended.";
  if (values.recipientOverrideConfirmed && !scalar(values.recipientOverrideReason).trim())
    return "Explain why the refund went to a different recipient.";
}

function DepositCompletionContext({
  settlement,
  accountId,
}: {
  settlement: Record<string, unknown>;
  accountId: string;
}) {
  const { action, remaining, unsettled } = depositSettlementState(settlement);
  const id = scalar(settlement.id);
  return (
    <>
      {unsettled !== undefined && unsettled > 0n ? (
        <p>
          <SourceWorkflowLink to={moneyRecordUrl("settlement", id)}>
            Review settlement corrections
          </SourceWorkflowLink>{" "}
          for the new deposit receipts.
        </p>
      ) : action === "finance.deposit_refund.create" && remaining !== undefined ? (
        <p>
          {formatUsd(cents(remaining))} still to refund.{" "}
          <SourceWorkflowLink to={workflowUrl(action, accountId, id)}>
            Record deposit refund
          </SourceWorkflowLink>
        </p>
      ) : action === "finance.deposit_settlement.complete" ? (
        <p>
          {settlement.refundDue === "0.00"
            ? "Confirm that no refund is due. Completing the settlement closes it without recording a payment."
            : "The recorded refunds match the approved amount. Confirm to close the settlement."}
        </p>
      ) : (
        <p>
          <SourceWorkflowLink to={moneyRecordUrl("settlement", id)}>
            View settlement
          </SourceWorkflowLink>
        </p>
      )}
    </>
  );
}

type CopyField = "copyDeductionIds" | "copyCreditIds" | "copySourceIds" | "copyFileLinkIds";

function ReplacementSettlementItems({
  prior,
  account,
  values,
  locked,
  onChange,
}: {
  prior: Record<string, unknown>;
  account: Record<string, unknown>;
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const list = (value: unknown) => (Array.isArray(value) ? value.map(record) : []);
  const selected = (key: CopyField) =>
    Array.isArray(values[key])
      ? values[key].filter((id): id is string => typeof id === "string")
      : [];
  const warnings = Array.isArray(prior.sourceWarnings) ? prior.sourceWarnings : [];
  const deductions = list(prior.deductions);
  const credits = list(prior.credits);
  const chosenDeductions = selected("copyDeductionIds");
  const sum = (rows: Record<string, unknown>[], key: CopyField) =>
    rows
      .filter((row) => selected(key).includes(scalar(row.id)))
      .reduce((total, row) => total + (minor(row.amount) ?? 0n), 0n);
  const held = heldDepositMinor(account);
  const oldRefunds = minor(account.activeRefundedAmount);
  const chosenCredits = sum(credits, "copyCreditIds");
  const chosenDeductionAmount = sum(deductions, "copyDeductionIds");
  const difference =
    held !== undefined && oldRefunds !== undefined
      ? held + chosenCredits - chosenDeductionAmount - oldRefunds
      : undefined;
  const toggle = (
    key: CopyField,
    id: string,
    checked: boolean,
    deduction?: Record<string, unknown>,
  ) => {
    const next = {
      ...values,
      [key]: checked ? [...selected(key), id] : selected(key).filter((item) => item !== id),
    };
    if (!checked && deduction) {
      const sources = new Set(list(deduction.sources).map((item) => scalar(item.id)));
      const files = new Set(list(deduction.evidence).map((item) => scalar(item.linkId)));
      next.copySourceIds = selected("copySourceIds").filter((item) => !sources.has(item));
      next.copyFileLinkIds = selected("copyFileLinkIds").filter((item) => !files.has(item));
    }
    onChange(next);
  };

  return (
    <section className="tidy-form-section" aria-label="Replacement draft preview">
      <h4>Replacement draft preview</h4>
      <MoneyFacts
        value={{
          received: held !== undefined ? cents(held) : account.activeReceivedAmount,
          copiedCredits: cents(chosenCredits),
          copiedDeductions: cents(chosenDeductionAmount),
          alreadyRefunded: account.activeRefundedAmount,
          remaining: difference !== undefined && difference >= 0n ? cents(difference) : undefined,
        }}
        fields={["received", "copiedCredits", "copiedDeductions", "alreadyRefunded", "remaining"]}
        labels={{ received: "Current deposit held", remaining: "Proposed remaining refund" }}
      />
      {difference !== undefined && difference < 0n && (
        <p>
          The selected lines and recorded refunds exceed the current deposit funds. Review the draft
          before approval.
        </p>
      )}
      {(deductions.length > 0 || credits.length > 0) && (
        <fieldset disabled={locked}>
          <legend>Copy items from the original settlement (optional)</legend>
          <p>Choose what to carry forward. Review the new draft and approve it separately.</p>
          {deductions.map((deduction) => {
            const id = scalar(deduction.id);
            return (
              <div key={id}>
                <label>
                  <input
                    type="checkbox"
                    checked={chosenDeductions.includes(id)}
                    onChange={(event) =>
                      toggle("copyDeductionIds", id, event.target.checked, deduction)
                    }
                  />
                  {scalar(deduction.description)} · {formatUsd(scalar(deduction.amount))}
                </label>
                {chosenDeductions.includes(id) && (
                  <ul>
                    {list(deduction.sources).map((source) => {
                      const sourceId = scalar(source.id);
                      const unavailable =
                        warnings.includes(`missing_source:${sourceId}`) ||
                        warnings.includes(`historical_source:${sourceId}`);
                      return (
                        <li key={sourceId}>
                          <label>
                            <input
                              type="checkbox"
                              disabled={
                                unavailable && !selected("copySourceIds").includes(sourceId)
                              }
                              checked={selected("copySourceIds").includes(sourceId)}
                              onChange={(event) =>
                                toggle("copySourceIds", sourceId, event.target.checked)
                              }
                            />
                            {scalar(source.sourceSummary)}
                            {unavailable
                              ? " · Review again in the new draft"
                              : source.sourceKind === "expense"
                                ? " · Confirm reuse"
                                : ""}
                          </label>
                        </li>
                      );
                    })}
                    {list(deduction.evidence).map((file) => {
                      const linkId = scalar(file.linkId);
                      const unavailable = !!file.archivedAt || file.available !== true;
                      return (
                        <li key={linkId}>
                          <label>
                            <input
                              type="checkbox"
                              disabled={
                                unavailable && !selected("copyFileLinkIds").includes(linkId)
                              }
                              checked={selected("copyFileLinkIds").includes(linkId)}
                              onChange={(event) =>
                                toggle("copyFileLinkIds", linkId, event.target.checked)
                              }
                            />
                            {scalar(file.originalName)}
                            {unavailable ? " · Unavailable for copying" : ""}
                          </label>
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            );
          })}
          {credits.map((credit) => {
            const id = scalar(credit.id);
            return (
              <label key={id}>
                <input
                  type="checkbox"
                  checked={selected("copyCreditIds").includes(id)}
                  onChange={(event) => toggle("copyCreditIds", id, event.target.checked)}
                />
                {scalar(credit.description)} · {formatUsd(scalar(credit.amount))}
              </label>
            );
          })}
        </fieldset>
      )}
    </section>
  );
}

export function DepositContext({
  formKey,
  account,
  selected,
  children,
  values,
  locked,
  onChange,
}: {
  formKey: string;
  account: Record<string, unknown>;
  selected: Record<string, unknown> | undefined;
  children: Record<string, unknown>[];
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const propertyId = scalar(account.propertyId, "");
  const property = useQuery({
    queryKey: scope.key("deposit-property-context", propertyId),
    enabled: !!propertyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  const rentalName = property.data?.spaces.find(
    (space) => space.id === account.spaceId,
  )?.displayName;
  const candidates = depositDuplicates(formKey, values, children);
  const settlement = selected?.status
    ? selected
    : children.find((item) => item.id === account.settlementId);
  const lines = (key: string) =>
    Array.isArray(settlement?.[key]) ? (settlement[key] as unknown[]).map(record) : [];
  const priorId =
    formKey === "finance.deposit_settlement.create" ? scalar(values.replacesSettlementId) : "";
  const prior = useQuery({
    queryKey: scope.key("deposit-replacement-review", account.id, priorId),
    enabled: !!priorId,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/security-deposit-settlements/{settlement_id}", {
        signal,
        params: { path: { settlement_id: priorId } },
      });
      const original = readResult(result);
      if (original.accountId !== account.id || original.status !== "voided")
        throw new Error("Select a voided settlement from this security deposit.");
      return record(original);
    },
  });
  const received = heldDepositMinor(account) ?? 0n;
  const payment =
    formKey === "finance.deposit_receipt.create" ||
    formKey === "finance.deposit_receipt.create_for_lease" ||
    formKey === "finance.deposit_refund.create";
  return (
    <section aria-label="Deposit review">
      <h3>{settlement ? "Deposit and settlement" : "Security deposit"}</h3>
      {property.data && formKey !== "finance.deposit_settlement.approve" && (
        <p>
          {property.data.displayName}
          {rentalName && rentalName !== property.data.displayName && <> · {rentalName}</>}
          {typeof account.leaseId === "string" && (
            <>
              {" · "}
              <SourceWorkflowLink to={`/leases/${account.leaseId}`}>View lease</SourceWorkflowLink>
            </>
          )}
        </p>
      )}
      {property.error && <p role="alert">Property context unavailable: {property.error.message}</p>}
      {!payment && formKey !== "finance.deposit_settlement.approve" && (
        <>
          <MoneyFacts
            value={{
              ...account,
              transferredInAmount:
                account.transferredInAmount && account.transferredInAmount !== "0.00"
                  ? account.transferredInAmount
                  : undefined,
              transferredOutAmount:
                account.transferredOutAmount && account.transferredOutAmount !== "0.00"
                  ? account.transferredOutAmount
                  : undefined,
            }}
            fields={[
              "agreedAmount",
              "activeReceivedAmount",
              "transferredInAmount",
              "transferredOutAmount",
              "activeRefundedAmount",
              "varianceAmount",
            ]}
            labels={{
              agreedAmount: "Agreed deposit",
              activeReceivedAmount: "Deposit received",
              transferredInAmount: "Transferred in",
              transferredOutAmount: "Transferred out",
              activeRefundedAmount: "Already refunded",
              varianceAmount: "Difference from agreed deposit",
            }}
          />
          {settlement && (
            <MoneyFacts
              value={settlement}
              fields={["settlementDueOn", "refundDue"]}
              labels={{ settlementDueOn: "Settlement deadline", refundDue: "Approved refund" }}
            />
          )}
        </>
      )}
      {(formKey === "finance.deposit_settlement.create" ||
        formKey === "finance.deposit_settlement.create_for_lease") && (
        <section aria-label="Settlement timing">
          <p>
            After saving the draft, you can review the receipts and add any deductions, credits, and
            evidence.
          </p>
        </section>
      )}
      {priorId && (
        <section aria-label="Original settlement">
          <h4>Original settlement</h4>
          {prior.isPending && <p role="status">Loading original settlement…</p>}
          {prior.isError && (
            <div role="alert">
              <p>The original settlement could not be loaded.</p>
              <button type="button" onClick={() => void prior.refetch()}>
                Retry original settlement
              </button>
            </div>
          )}
          {prior.data && (
            <>
              <MoneyFacts
                value={prior.data}
                fields={["voidReason", "settlementDueOn", "refundDue"]}
                labels={{ refundDue: "Previously approved refund" }}
              />
              <SourceWorkflowLink to={moneyRecordUrl("settlement", priorId)}>
                View original settlement
              </SourceWorkflowLink>
              <ReplacementSettlementItems
                prior={prior.data}
                account={account}
                values={values}
                locked={locked}
                onChange={onChange}
              />
            </>
          )}
        </section>
      )}
      {formKey === "finance.deposit_settlement.complete" && settlement && (
        <DepositCompletionContext settlement={settlement} accountId={scalar(account.id)} />
      )}
      {formKey === "finance.deposit_settlement.approve" && settlement && (
        <DepositSettlementBalance
          settlement={settlement}
          deductionsHref={moneyRecordUrl("settlement", scalar(settlement.id))}
        />
      )}
      {formKey === "finance.deposit_settlement.approve" &&
        lines("deductions")
          .filter(
            (deduction) =>
              (deductionEvidenceIssues(deduction)?.some((issue) => issue.blocking) ?? true) ||
              (Array.isArray(deduction.sources) &&
                deduction.sources.some(
                  (source) => typeof record(source).currentAmount === "string",
                )),
          )
          .map((deduction) => (
            <section key={scalar(deduction.id)} aria-label={scalar(deduction.description)}>
              <h4>{scalar(deduction.description)}</h4>
              <DeductionEvidenceStatus deduction={deduction} />
            </section>
          ))}
      {formKey === "finance.deposit_settlement.approve" && received === 0n && (
        <p>
          There are no recorded deposit receipts. Confirm that you reviewed this before approving.
        </p>
      )}
      {selected &&
        (formKey === "finance.deposit_receipt.void" ||
          formKey === "finance.deposit_refund.void") && (
          <section aria-label="Correction preview">
            <h4>Correction preview</h4>
            <MoneyFacts
              value={selected}
              fields={["receivedOn", "paidOn", "amount", "receivedFromName", "recipientName"]}
            />
            {(() => {
              const receipt = formKey === "finance.deposit_receipt.void";
              const before = minor(
                receipt ? account.activeReceivedAmount : account.activeRefundedAmount,
              );
              const amount = minor(selected.amount);
              return before !== undefined && amount !== undefined ? (
                <MoneyFacts
                  value={{ before: cents(before), after: cents(before - amount) }}
                  fields={["before", "after"]}
                  labels={{
                    before: receipt ? "Currently received" : "Currently refunded",
                    after: receipt ? "Received after void" : "Refunded after void",
                  }}
                />
              ) : null;
            })()}
            {typeof selected.authorizedBySettlementId === "string" && (
              <SourceWorkflowLink
                to={moneyRecordUrl("settlement", selected.authorizedBySettlementId)}
              >
                View affected settlement
              </SourceWorkflowLink>
            )}
          </section>
        )}
      {formKey === "finance.deposit_receipt.void" && (
        <p>
          Voiding this receipt removes its amount from the deposit received. The original remains in
          payment history.
        </p>
      )}
      {formKey === "finance.deposit_refund.void" && (
        <p>
          Voiding this refund removes its amount from recorded refunds. An approved settlement may
          show a refund balance again.
        </p>
      )}
      {formKey === "finance.deposit_settlement.void" && (
        <p>
          Voiding this settlement keeps the original in history. Any payments already refunded still
          count. After voiding, review the security deposit to see whether a replacement is needed.
        </p>
      )}
      {candidates.length > 0 && (
        <section aria-label="Possible duplicate deposit payments">
          <h3>Review possible duplicate payments</h3>
          <div className="tidy-form-grid tidy-form-grid--two-col">
            <article>
              <h4>Payment you entered</h4>
              <MoneyFacts
                value={{
                  ...values,
                  person: candidates[0]?.receivedFromName ?? candidates[0]?.recipientName,
                }}
                fields={["receivedOn", "paidOn", "person", "amount", "reference"]}
              />
            </article>
            <div>
              {candidates.map((item) => (
                <article key={scalar(item.id)}>
                  <h4>Recorded payment</h4>
                  <MoneyFacts
                    value={item}
                    fields={[
                      "receivedOn",
                      "paidOn",
                      "amount",
                      "receivedFromName",
                      "recipientName",
                      "reference",
                    ]}
                  />
                  <SourceWorkflowLink
                    id={`duplicate-deposit-payment-${scalar(item.id)}`}
                    data-restore-record-focus
                    to={`${moneyRecordUrl("deposit", scalar(account.id))}#deposit-payment-${scalar(item.id)}`}
                  >
                    View recorded payment
                  </SourceWorkflowLink>
                </article>
              ))}
            </div>
          </div>
          <button
            type="button"
            disabled={locked}
            onClick={() => onChange({ ...values, duplicateConfirmed: true })}
          >
            Record separate deposit payment
          </button>
        </section>
      )}
    </section>
  );
}

export function DepositEvidenceArchive() {
  const [params] = useSearchParams();
  const target = params.get("target"),
    accountId = params.get("accountId"),
    settlementId = params.get("settlementId");
  const { scope } = useWorkspace();
  const context = useQuery({
    queryKey: scope.key("deposit-evidence-archive", target, accountId, settlementId),
    enabled: !!target && !!accountId && !!settlementId,
    queryFn: async ({ signal }) => {
      const link = readResult(
        await api.GET("/api/file-links/{link_id}", {
          signal,
          params: { path: { link_id: target! } },
        }),
      );
      const settlement = readResult(
        await api.GET("/api/security-deposit-settlements/{settlement_id}", {
          signal,
          params: { path: { settlement_id: settlementId! } },
        }),
      );
      if (
        settlement.accountId !== accountId ||
        !(
          (link.entityType === "security_deposit_settlement" && link.entityId === settlement.id) ||
          (link.entityType === "security_deposit_deduction" &&
            settlement.deductions.some((item) => item.id === link.entityId))
        )
      )
        throw new Error("Evidence does not belong to this deposit settlement.");
      return link;
    },
  });
  if (!target || !accountId || !settlementId)
    return <p role="alert">Select evidence from its deposit settlement.</p>;
  if (context.isPending) return <p role="status">Loading deposit evidence association…</p>;
  if (context.error)
    return (
      <div role="alert">
        <p>{context.error.message}</p>
        <button type="button" onClick={() => void context.refetch()}>
          Retry evidence association
        </button>
      </div>
    );
  const link = context.data;
  return (
    <>
      <ParentBackLink to={moneyRecordUrl("settlement", settlementId)} />
      {link.archivedAt && (
        <p>This association is already archived. Its file and history remain retained.</p>
      )}
      <p>
        Archive only this evidence association. The file, deposit records and contextual reason
        remain retained.
      </p>
      <CommandLoader
        definition={workflows.find((item) => item.formKey === "file.link.archive")!}
        sourceId={target}
        revision={link.revision}
        canSubmit={() => !link.archivedAt}
        showParentLink={false}
        returnTo={moneyRecordUrl("settlement", settlementId)}
        reviewSource={async () => {
          const current = readResult(
            await api.GET("/api/file-links/{link_id}", { params: { path: { link_id: target } } }),
          );
          return { revision: current.revision, value: current };
        }}
      />
    </>
  );
}

export function DepositFilters() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const [moreOpened, setMoreOpened] = useState(false);
  const propertyId = params.get("propertyId") ?? "";
  const leaseId = params.get("leaseId") ?? "";
  const ownerId = params.get("ownerId") ?? "";
  const propertyLocked = Boolean(leaseId || ownerId);
  function apply(next: URLSearchParams) {
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      flushSync: true,
      state: location.state as unknown,
    });
  }
  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("depositPages");
    if (key === "propertyId") next.delete("spaceId");
    if (key === "deadlineState") {
      next.delete("dueWithinDays");
      if (value === "soon") {
        next.delete(key);
        next.set("dueWithinDays", "7");
        apply(next);
        return;
      }
    }
    if (value) next.set(key, value);
    else next.delete(key);
    apply(next);
  }
  const clearFilters = () => {
    const next = new URLSearchParams({ tab: "deposits" });
    for (const key of propertyLocked
      ? ["leaseId", "propertyId", "ownerId"]
      : ["leaseId", "ownerId"]) {
      const value = params.get(key);
      if (value) next.set(key, value);
    }
    apply(next);
  };
  const deadlineChoice =
    params.get("dueWithinDays") === "7" ? "soon" : (params.get("deadlineState") ?? "");
  const deadlineLabels: Record<string, string> = {
    overdue: "Overdue",
    due_today: "Due today",
    soon: "Due in 7 days or overdue",
    due: "Future deadlines",
    complete: "Completed",
  };
  const chips: { key: string; label: string }[] = [];
  if (!propertyLocked && propertyId) chips.push({ key: "propertyId", label: "Property" });
  if (deadlineChoice)
    chips.push({
      key: "deadlineState",
      label: `Deadline: ${deadlineLabels[deadlineChoice] ?? deadlineChoice}`,
    });
  const settlementStatus = params.get("settlementStatus");
  if (settlementStatus)
    chips.push({ key: "settlementStatus", label: `Settlement: ${labelText(settlementStatus)}` });
  const unresolvedBalance = params.get("unresolvedBalance");
  if (unresolvedBalance)
    chips.push({
      key: "unresolvedBalance",
      label: unresolvedBalance === "true" ? "Balance: Unresolved" : "Balance: Resolved",
    });
  if (params.get("spaceId")) chips.push({ key: "spaceId", label: "Unit" });
  const hasClearableFilters = Boolean(params.get("queueStage") || chips.length > 0);
  return (
    <div className="money-directory-filters">
      <FilterBarSheet
        title="Deposit filters"
        activeCount={chips.length}
        onClear={clearFilters}
        showClear={hasClearableFilters}
        primarySlot={
          <label>
            Next step
            <select
              name="queueStage"
              value={params.get("queueStage") ?? ""}
              onChange={(event) => update("queueStage", event.target.value)}
            >
              <option value="">All deposits</option>
              {depositQueueStages.map(({ value, label }) => (
                <option key={value} value={value}>
                  {label}
                </option>
              ))}
            </select>
          </label>
        }
        activeChips={
          chips.length > 0 ? (
            <>
              {chips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => update(chip.key, "")}
                />
              ))}
            </>
          ) : undefined
        }
      >
        {!leaseId && (
          <MoneyPropertySelect
            searchable
            value={propertyId}
            onSelect={(id) => update("propertyId", id)}
          />
        )}
        <label>
          Settlement deadline
          <select
            name="deadlineChoice"
            onChange={(event) => update("deadlineState", event.target.value)}
            value={deadlineChoice}
          >
            <option value="">Any deadline</option>
            <option value="overdue">Overdue</option>
            <option value="due_today">Due today</option>
            <option value="soon">Due in the next 7 days or overdue</option>
            <option value="due">Future deadlines</option>
            <option value="complete">Completed</option>
          </select>
        </label>
        <MoneyMoreFilters
          fields={["spaceId", "settlementStatus", "unresolvedBalance"]}
          onOpen={() => setMoreOpened(true)}
        >
          {[
            ["settlementStatus", "Settlement status", ["draft", "approved", "completed"]],
            ["unresolvedBalance", "Unresolved deposit balance", ["true", "false"]],
          ].map(([key, label, options]) => (
            <label key={key as string}>
              {label as string}
              <select
                name={key as string}
                value={params.get(key as string) ?? ""}
                onChange={(event) => update(key as string, event.target.value)}
              >
                <option value="">Any</option>
                {(options as string[]).map((option) => (
                  <option key={option} value={option}>
                    {option === "true"
                      ? "Unresolved"
                      : option === "false"
                        ? "Resolved"
                        : labelText(option)}
                  </option>
                ))}
              </select>
            </label>
          ))}
          <MoneySpaceFilter enabled={moreOpened} onSelect={(id) => update("spaceId", id)} />
        </MoneyMoreFilters>
      </FilterBarSheet>
      {hasClearableFilters && (
        <button type="button" className="ui-filter-inline-clear" onClick={clearFilters}>
          Clear filters
        </button>
      )}
    </div>
  );
}

function useDepositLeaseParticipants(account: Record<string, unknown>) {
  const { scope } = useWorkspace();
  const leaseId = scalar(account.leaseId);
  return useQuery({
    queryKey: scope.key("deposit-lease-participants", leaseId),
    enabled: !!leaseId,
    retry: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      );
      const ids = [...new Set(lease.participants.map((p) => p.tenantPartyId))];
      if (!ids.length) return [];
      const names = await partyNames(ids, signal);
      const roles = new Map(
        lease.participants.map((person) => [person.tenantPartyId, person.participantRole]),
      );
      return ids.flatMap((id) => {
        const name = names.get(id);
        return name ? [{ id, name, role: roles.get(id)?.replaceAll("_", " ") }] : [];
      });
    },
  });
}

function DepositPaymentAmount({
  kind,
  remaining,
  value,
  disabled,
  onChange,
}: {
  kind: "receipt" | "refund";
  remaining: bigint | undefined;
  value: unknown;
  disabled: boolean;
  onChange: (value: string | undefined) => void;
}) {
  const previewId = useId();
  const text = scalar(value);
  const normalized = normalizeDollarString(text);
  const amount = minor(normalized);
  const after =
    remaining !== undefined && amount !== undefined && amount > 0n ? remaining - amount : undefined;
  const collection = kind === "receipt";
  const label = collection ? "Still to collect" : "Refund still due";
  const balance = after ?? remaining;
  const preview =
    balance === undefined
      ? "Balance unavailable."
      : balance < 0n
        ? `${collection ? "Collected overage" : "Amount over the approved refund"} ${after === undefined ? "now" : "after this payment"} · ${formatUsd(cents(-balance))}`
        : `${label} ${after === undefined ? "now" : collection ? "after this payment" : "after this refund"} · ${formatUsd(cents(balance))}`;
  return (
    <div className="workflow-field">
      <label>
        Amount (required)
        <input
          type="text"
          inputMode="decimal"
          maxLength={40}
          required
          disabled={disabled}
          placeholder="0.00"
          value={text}
          aria-describedby={previewId}
          onChange={(event) => onChange(event.target.value || undefined)}
          onBlur={() => {
            if (text !== normalized) onChange(normalized);
          }}
        />
      </label>
      <p className="field-hint" role="status" id={previewId}>
        {preview}
      </p>
      {remaining !== undefined && remaining > 0n && (
        <p className="field-hint">
          <button type="button" disabled={disabled} onClick={() => onChange(cents(remaining))}>
            Use remaining {collection ? "agreed deposit" : "refund"} ({formatUsd(cents(remaining))})
          </button>
        </p>
      )}
    </div>
  );
}

export function DepositRefundFields({
  account,
  settlement,
  children,
  schema,
  values,
  disabled,
  onChange,
}: {
  account: Record<string, unknown>;
  settlement: Record<string, unknown> | undefined;
  children: Record<string, unknown>[];
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState<string>();
  useEffect(() => {
    const timer = setTimeout(() => {
      setQuery(search.trim());
      setCursor(undefined);
    }, 200);
    return () => clearTimeout(timer);
  }, [search]);
  const historical =
    values.historicalPartyConfirmed === true && !!scalar(values.historicalPartyReason).trim();
  const parties = useQuery({
    queryKey: scope.key("deposit-refund-party-selection", query, historical, cursor),
    enabled: !!query,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { search: query, includeArchived: historical, limit: 10, cursor } },
        }),
      ),
  });
  const tenants = useDepositLeaseParticipants(account);
  const payers = new Map(
    children.flatMap((item) =>
      typeof item.receivedFromPartyId === "string" && typeof item.receivedFromName === "string"
        ? [[item.receivedFromPartyId, item.receivedFromName] as const]
        : [],
    ),
  );
  const recipientId = scalar(values.recipientPartyId);
  const selectedName =
    tenants.data?.find((person) => person.id === recipientId)?.name ?? payers.get(recipientId);
  const recipient = useQuery({
    queryKey: scope.key("deposit-refund-recipient", recipientId),
    enabled: !!recipientId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: recipientId } },
        }),
      ),
  });
  const select = (id: string) => {
    onChange({ ...values, recipientPartyId: id, duplicateConfirmed: undefined });
    setSearch("");
    setQuery("");
    setCursor(undefined);
  };
  const properties = schema.properties ?? {};
  const remaining =
    settlement?.status === "approved" ? depositSettlementState(settlement).remaining : undefined;
  const details = {
    paidOn: properties.paidOn,
    reference: properties.reference,
    notes: properties.notes,
  };
  const recipientOutsideLease =
    !!recipientId &&
    tenants.isSuccess &&
    !tenants.data.some((person) => person.id === recipientId) &&
    !payers.has(recipientId);
  const showRecipientExceptions =
    recipientOutsideLease ||
    !!recipient.data?.archivedAt ||
    values.recipientOverrideConfirmed === true ||
    historical;
  const overrides = {
    recipientOverrideConfirmed: properties.recipientOverrideConfirmed,
    recipientOverrideReason: properties.recipientOverrideReason,
    historicalPartyConfirmed: properties.historicalPartyConfirmed,
    historicalPartyReason: properties.historicalPartyReason,
  };
  return (
    <div className="tidy-form-sections">
      <fieldset className="tidy-form-section" disabled={disabled}>
        <legend>Refund recipient</legend>
        {recipientId && (
          <p>
            Selected recipient ·{" "}
            {selectedName ??
              recipient.data?.displayName ??
              (recipient.isError ? "Name unavailable" : "Loading name…")}
          </p>
        )}
        <div className="comm-search-hits">
          {[...payers].map(([id, name]) => (
            <button key={id} type="button" disabled={recipientId === id} onClick={() => select(id)}>
              Use deposit payer {name}
            </button>
          ))}
          {tenants.data
            ?.filter((person) => !payers.has(person.id))
            .map((person) => (
              <button
                key={person.id}
                type="button"
                disabled={recipientId === person.id}
                onClick={() => select(person.id)}
              >
                Use {person.name}
                {person.role ? ` (${person.role})` : ""}
              </button>
            ))}
        </div>
        {tenants.isError && (
          <p>Tenant choices are unavailable. Search for the recipient by name.</p>
        )}
        <label>
          Find a person or business
          <input
            type="search"
            maxLength={240}
            value={search}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        {query && parties.isFetching && <p role="status">Searching…</p>}
        {parties.isError && <p role="alert">Recipient search unavailable.</p>}
        {parties.data?.items.length === 0 && <p role="status">No matching people or businesses.</p>}
        <div className="comm-search-hits">
          {parties.data?.items.map((party) => (
            <button key={party.id} type="button" onClick={() => select(party.id)}>
              Select {party.displayName}
              {party.archivedAt ? " (archived)" : ""}
            </button>
          ))}
        </div>
        {parties.data?.nextCursor && (
          <button type="button" onClick={() => setCursor(parties.data?.nextCursor ?? undefined)}>
            Next people and businesses
          </button>
        )}
        {cursor && (
          <button type="button" onClick={() => setCursor(undefined)}>
            First people and businesses
          </button>
        )}
        <details className="tidy-form-section" open={showRecipientExceptions || undefined}>
          <summary>Recipient exceptions</summary>
          {recipientOutsideLease && (
            <p>
              This recipient is outside the lease and deposit payer list. Confirm and explain the
              selection.
            </p>
          )}
          {recipient.data?.archivedAt && (
            <p>Confirm and explain why this archived recipient was selected.</p>
          )}
          <Fields
            schema={{ ...schema, properties: overrides }}
            value={values}
            disabled={disabled}
            onChange={(next) => onChange(record(next))}
            showChangeControls={false}
          />
        </details>
      </fieldset>
      <section className="tidy-form-section" aria-label="Refund details">
        <h3>Refund details</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <DepositPaymentAmount
            kind="refund"
            remaining={remaining}
            value={values.amount}
            disabled={disabled}
            onChange={(amount) => onChange({ ...values, amount, duplicateConfirmed: undefined })}
          />
          <Fields
            schema={{ ...schema, properties: details }}
            value={values}
            disabled={disabled}
            onChange={(next) =>
              onChange({
                ...record(next),
                duplicateConfirmed:
                  record(next).paidOn === values.paidOn ? values.duplicateConfirmed : undefined,
              })
            }
            showChangeControls={false}
            fieldHints={{ paidOn: "Use the date you sent the refund." }}
          />
        </div>
      </section>
    </div>
  );
}

export function DepositReceiptFields({
  account,
  children,
  values,
  disabled,
  onChange,
}: {
  account: Record<string, unknown>;
  children: Record<string, unknown>[];
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const payerId = scalar(values.receivedFromPartyId, "");
  const receiverId = scalar(values.receivedByPartyId, "");
  const [partySearch, setPartySearch] = useState("");
  const [partyQuery, setPartyQuery] = useState<string>();
  const [partyCursor, setPartyCursor] = useState<string>();
  const [receiverSearch, setReceiverSearch] = useState("");
  const [receiverQuery, setReceiverQuery] = useState("");
  const includeArchivedParties =
    values.historicalPartyConfirmed === true && !!scalar(values.historicalPartyReason, "").trim();

  useEffect(() => {
    const trimmed = partySearch.trim();
    const timer = setTimeout(() => {
      setPartyQuery(trimmed || undefined);
      setPartyCursor(undefined);
    }, 200);
    return () => clearTimeout(timer);
  }, [partySearch]);

  useEffect(() => {
    const trimmed = receiverSearch.trim();
    const timer = setTimeout(() => setReceiverQuery(trimmed), 200);
    return () => clearTimeout(timer);
  }, [receiverSearch]);

  const partyResults = useQuery({
    queryKey: scope.key(
      "deposit-receipt-party-selection",
      partyQuery,
      includeArchivedParties,
      partyCursor,
    ),
    enabled: partyQuery !== undefined,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: {
            query: {
              search: partyQuery!,
              includeArchived: includeArchivedParties,
              limit: 10,
              cursor: partyCursor,
            },
          },
        }),
      ),
  });

  const receiverResults = useQuery({
    queryKey: scope.key(
      "deposit-receipt-receiver-selection",
      receiverQuery,
      includeArchivedParties,
    ),
    enabled: values.receivedByKind === "party" && receiverQuery.length > 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: {
            query: {
              search: receiverQuery,
              includeArchived: includeArchivedParties,
              limit: 10,
            },
          },
        }),
      ),
  });
  const leaseTenants = useDepositLeaseParticipants(account);
  const payer = useQuery({
    queryKey: scope.key("deposit-receipt-payer", payerId),
    enabled: !!payerId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: payerId } },
        }),
      ),
  });
  const receiver = useQuery({
    queryKey: scope.key("deposit-receipt-receiver", receiverId),
    enabled: values.receivedByKind === "party" && !!receiverId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: receiverId } },
        }),
      ),
  });

  const priorPayers = new Map(
    children.flatMap((item) =>
      typeof item.receivedFromPartyId === "string" && typeof item.receivedFromName === "string"
        ? [[item.receivedFromPartyId, item.receivedFromName] as const]
        : [],
    ),
  );
  const priorRecipients = new Map(
    children.flatMap((item) =>
      typeof item.receivedByPartyId === "string" && typeof item.receivedByName === "string"
        ? [[item.receivedByPartyId, item.receivedByName] as const]
        : [],
    ),
  );
  const agreedMinor = minor(account.agreedAmount);
  const collectedMinor = collectedDepositMinor(account);
  const remainingMinor =
    agreedMinor === undefined || collectedMinor === undefined
      ? undefined
      : agreedMinor - collectedMinor;
  const enteredMinor = minor(normalizeDollarString(scalar(values.amount)));
  const isOverage =
    (remainingMinor !== undefined && enteredMinor !== undefined && enteredMinor > remainingMinor) ||
    values.overageConfirmed === true;
  const hasHistorical =
    ["ended", "terminated", "void"].includes(scalar(account.leaseStatus)) ||
    values.historicalEntryConfirmed === true ||
    values.historicalPartyConfirmed === true ||
    !!scalar(values.historicalEntryReason) ||
    !!scalar(values.historicalPartyReason);

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Payer and recipient">
        <h3>Payer &amp; recipient</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="deposit-party-card">
            <div className="deposit-party-card-header">
              <strong>Received from (payer)</strong>
              {payerId && (
                <span className="deposit-party-selected">
                  <span className="record-pill">
                    {payer.data?.displayName ?? priorPayers.get(payerId) ?? "Selected payer"}
                  </span>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onChange({
                        ...values,
                        receivedFromPartyId: null,
                        duplicateConfirmed: undefined,
                      })
                    }
                  >
                    Clear
                  </button>
                </span>
              )}
            </div>
            {leaseTenants.isError && (
              <p>Tenant choices are unavailable. Search for the payer by name below.</p>
            )}
            {!!leaseTenants.data?.length && (
              <div className="comm-search-hits">
                {leaseTenants.data.map((tenant) => (
                  <button
                    key={tenant.id}
                    type="button"
                    disabled={disabled || payerId === tenant.id}
                    onClick={() =>
                      onChange({
                        ...values,
                        receivedFromPartyId: tenant.id,
                        duplicateConfirmed: undefined,
                      })
                    }
                  >
                    {payerId === tenant.id
                      ? `${tenant.name} (selected)`
                      : `Use ${tenant.name} (${tenant.role})`}
                  </button>
                ))}
              </div>
            )}
            {[...priorPayers]
              .filter(([id]) => !leaseTenants.data?.some((tenant) => tenant.id === id))
              .map(([id, name]) => (
                <button
                  key={id}
                  type="button"
                  disabled={disabled || payerId === id}
                  onClick={() =>
                    onChange({ ...values, receivedFromPartyId: id, duplicateConfirmed: undefined })
                  }
                >
                  Use previous payer {name}
                </button>
              ))}
            <div className="workflow-field">
              <label>
                Find a person or business
                <input
                  type="search"
                  maxLength={240}
                  disabled={disabled}
                  placeholder="Type a name to search another payer…"
                  value={partySearch}
                  onChange={(event) => setPartySearch(event.target.value)}
                />
              </label>
            </div>
            {partyQuery && partyResults.isFetching && <p role="status">Searching…</p>}
            {partyResults.error && (
              <p role="alert">
                Find a person or business unavailable: {partyResults.error.message}
              </p>
            )}
            {partyQuery && partyResults.data?.items.length === 0 && (
              <p role="status">No matching people or businesses.</p>
            )}
            {partyQuery && !!partyResults.data?.items.length && (
              <div className="comm-search-hits">
                {partyResults.data.items.map((item) => (
                  <button
                    key={item.id}
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      onChange({
                        ...values,
                        receivedFromPartyId: item.id,
                        duplicateConfirmed: undefined,
                      });
                      setPartySearch("");
                    }}
                  >
                    Select {item.displayName}
                  </button>
                ))}
              </div>
            )}
            {partyQuery && partyResults.data?.nextCursor && (
              <button
                type="button"
                disabled={disabled}
                onClick={() => setPartyCursor(partyResults.data?.nextCursor ?? undefined)}
              >
                Next people and businesses
              </button>
            )}
            {partyQuery && partyCursor && (
              <button type="button" disabled={disabled} onClick={() => setPartyCursor(undefined)}>
                First people and businesses
              </button>
            )}
          </div>
          <div className="deposit-party-card">
            <div className="deposit-party-card-header">
              <strong>Received by</strong>
              {values.receivedByKind === "party" && receiverId && (
                <span className="deposit-party-selected">
                  <span className="record-pill">
                    {receiver.data?.displayName ??
                      priorRecipients.get(receiverId) ??
                      "Selected recipient"}
                  </span>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => onChange({ ...values, receivedByPartyId: null })}
                  >
                    Clear
                  </button>
                </span>
              )}
            </div>
            <div className="workflow-field">
              <label>
                Recipient type
                <select
                  disabled={disabled}
                  value={scalar(values.receivedByKind, "local_operator")}
                  onChange={(event) => {
                    const nextKind = event.target.value;
                    onChange({
                      ...values,
                      receivedByKind: nextKind,
                      ...(nextKind === "local_operator" ? { receivedByPartyId: null } : {}),
                    });
                  }}
                >
                  <option value="local_operator">You</option>
                  <option value="party">Another person or business</option>
                </select>
              </label>
            </div>
            {[...priorRecipients].map(([id, name]) => (
              <button
                key={id}
                type="button"
                disabled={disabled || receiverId === id}
                onClick={() =>
                  onChange({ ...values, receivedByKind: "party", receivedByPartyId: id })
                }
              >
                Received by {name}
              </button>
            ))}
            {values.receivedByKind === "party" && (
              <>
                <div className="workflow-field">
                  <label>
                    Find recipient by name
                    <input
                      type="search"
                      maxLength={240}
                      disabled={disabled}
                      placeholder="Type a name to search recipient…"
                      value={receiverSearch}
                      onChange={(event) => setReceiverSearch(event.target.value)}
                    />
                  </label>
                </div>
                {receiverQuery.length > 0 && receiverResults.isFetching && (
                  <p role="status">Searching…</p>
                )}
                {receiverResults.error && (
                  <p role="alert">Recipient search unavailable: {receiverResults.error.message}</p>
                )}
                {receiverQuery.length > 0 && receiverResults.data?.items.length === 0 && (
                  <p role="status">No matching people or businesses.</p>
                )}
                {receiverQuery.length > 0 && !!receiverResults.data?.items.length && (
                  <div className="comm-search-hits">
                    {receiverResults.data.items.map((item) => (
                      <button
                        key={item.id}
                        type="button"
                        disabled={disabled}
                        onClick={() => {
                          onChange({
                            ...values,
                            receivedByKind: "party",
                            receivedByPartyId: item.id,
                          });
                          setReceiverSearch("");
                          setReceiverQuery("");
                        }}
                      >
                        Received by {item.displayName}
                      </button>
                    ))}
                  </div>
                )}
              </>
            )}
          </div>
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Payment details">
        <h3>Payment details</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <DepositPaymentAmount
            kind="receipt"
            remaining={remainingMinor}
            value={values.amount}
            disabled={disabled}
            onChange={(amount) => onChange({ ...values, amount, duplicateConfirmed: undefined })}
          />
          <div className="workflow-field">
            <label>
              Received on (required)
              <input
                type="date"
                required
                disabled={disabled}
                value={scalar(values.receivedOn)}
                onChange={(event) =>
                  onChange({
                    ...values,
                    receivedOn: event.target.value || undefined,
                    duplicateConfirmed: undefined,
                  })
                }
              />
            </label>
          </div>
          <div className="workflow-field">
            <label>
              Reference (optional)
              <input
                type="text"
                maxLength={200}
                disabled={disabled}
                placeholder="Check #, transfer ID, etc."
                value={scalar(values.reference)}
                onChange={(event) => onChange({ ...values, reference: event.target.value || null })}
              />
            </label>
          </div>
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Notes">
        <div className="workflow-field">
          <label>
            Notes (optional)
            <textarea
              rows={3}
              maxLength={4000}
              disabled={disabled}
              placeholder="Optional notes about this deposit payment…"
              value={scalar(values.notes)}
              onChange={(event) => onChange({ ...values, notes: event.target.value || null })}
            />
          </label>
        </div>
      </section>
      {isOverage && (
        <section className="tidy-form-section" aria-label="Deposit overage confirmation">
          <h3>Deposit overage confirmation</h3>
          <p className="field-hint">
            This payment brings total deposits above the agreed deposit (
            {formatUsd(cents(agreedMinor ?? 0n))}). Confirm and explain the overage to continue.
          </p>
          <div className="workflow-field">
            <label>
              <input
                type="checkbox"
                disabled={disabled}
                checked={values.overageConfirmed === true}
                onChange={(event) =>
                  onChange({ ...values, overageConfirmed: event.target.checked })
                }
              />{" "}
              Overage confirmed
            </label>
          </div>
          <div className="workflow-field">
            <label>
              Overage reason
              <textarea
                rows={2}
                maxLength={1000}
                disabled={disabled}
                value={scalar(values.overageReason)}
                onChange={(event) =>
                  onChange({ ...values, overageReason: event.target.value || null })
                }
              />
            </label>
          </div>
        </section>
      )}
      <details className="tidy-form-section" open={hasHistorical || undefined}>
        <summary>Historical entry or archived party overrides (optional)</summary>
        <div className="workflow-field">
          <label>
            <input
              type="checkbox"
              disabled={disabled}
              checked={values.historicalEntryConfirmed === true}
              onChange={(event) =>
                onChange({ ...values, historicalEntryConfirmed: event.target.checked })
              }
            />{" "}
            Historical entry confirmed
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Historical entry reason
            <input
              type="text"
              maxLength={1000}
              disabled={disabled}
              value={scalar(values.historicalEntryReason)}
              onChange={(event) =>
                onChange({ ...values, historicalEntryReason: event.target.value || null })
              }
            />
          </label>
        </div>
        <div className="workflow-field">
          <label>
            <input
              type="checkbox"
              disabled={disabled}
              checked={values.historicalPartyConfirmed === true}
              onChange={(event) =>
                onChange({ ...values, historicalPartyConfirmed: event.target.checked })
              }
            />{" "}
            Historical party confirmed (allow archived people or businesses)
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Historical party reason
            <input
              type="text"
              maxLength={1000}
              disabled={disabled}
              value={scalar(values.historicalPartyReason)}
              onChange={(event) =>
                onChange({ ...values, historicalPartyReason: event.target.value || null })
              }
            />
          </label>
        </div>
      </details>
    </div>
  );
}

function SettlementApprovalBlockers({
  settlement,
  deductionsHref,
}: {
  settlement: Record<string, unknown>;
  deductionsHref?: string;
}) {
  const { scope } = useWorkspace();
  const id = scalar(settlement.id);
  const accountId = scalar(settlement.accountId);
  const blockers = Array.isArray(settlement.approvalBlockers)
    ? settlement.approvalBlockers.map(record)
    : [];
  if (!blockers.length) return null;
  return (
    <section aria-label="Before approval">
      <h4>Before approval</h4>
      <ul>
        {blockers.map((blocker, index) => (
          <li key={index}>
            {blocker.deductionId ? (
              deductionsHref ? (
                <SourceWorkflowLink
                  to={`${deductionsHref}#deduction-${scalar(blocker.deductionId)}`}
                >
                  {scalar(blocker.description)}
                </SourceWorkflowLink>
              ) : (
                <a href={`#deduction-${scalar(blocker.deductionId)}`}>
                  {scalar(blocker.description)}
                </a>
              )
            ) : (
              <strong>{scalar(blocker.description)}</strong>
            )}
            {" · "}
            {scalar(blocker.message)}
            {!blocker.deductionId &&
              (scalar(blocker.description) === "Settlement timing" ? (
                scope.canWrite &&
                id &&
                accountId && (
                  <>
                    {" "}
                    <SourceWorkflowLink
                      to={workflowUrl("finance.deposit_settlement.patch", accountId, id)}
                    >
                      Review settlement timing
                    </SourceWorkflowLink>
                  </>
                )
              ) : (
                <>
                  {" "}
                  {deductionsHref ? (
                    <SourceWorkflowLink to={`${deductionsHref}#settlement-deductions`}>
                      Review settlement lines
                    </SourceWorkflowLink>
                  ) : (
                    <a href="#settlement-deductions">Review settlement lines</a>
                  )}
                </>
              ))}
          </li>
        ))}
      </ul>
    </section>
  );
}

export function DepositSettlementBalance({
  settlement,
  deductionsHref,
}: {
  settlement: Record<string, unknown>;
  deductionsHref?: string;
}) {
  const isDraft = settlement.status === "draft";
  const lines = (key: string) =>
    Array.isArray(settlement[key]) ? settlement[key].map(record) : [];
  const draftTotals = isDraft ? depositDraftTotals(settlement) : undefined;
  const received = isDraft ? draftTotals?.received : minor(settlement.receiptTotal);
  const credits = isDraft ? draftTotals?.credits : minor(settlement.creditTotal);
  const deductions = isDraft ? draftTotals?.deductions : minor(settlement.deductionTotal);
  const approved = minor(settlement.refundDue);
  const { refunded, remaining: balance, unsettled } = depositSettlementState(settlement);
  const calculated = isDraft ? draftTotals?.proposed : approved;
  const status = scalar(settlement.status);
  const inspectionWarnings = Array.isArray(settlement.inspectionWarnings)
    ? settlement.inspectionWarnings
    : [];
  const sourceWarnings = Array.isArray(settlement.sourceWarnings) ? settlement.sourceWarnings : [];

  return (
    <section className="record-detail-panel" aria-label="Settlement calculation">
      <h3>{isDraft ? "Proposed refund" : "Settlement amounts"}</h3>
      <p>{[settlement.propertyName, settlement.rentalName].filter(Boolean).join(" · ")}</p>
      <MoneyFacts
        value={settlement}
        fields={["actualMoveOutOn", "settlementDueOn"]}
        labels={{
          actualMoveOutOn: "Move-out recorded for",
          settlementDueOn: "Settlement deadline",
        }}
      />
      {typeof settlement.leaseId === "string" && (
        <SourceWorkflowLink to={`/leases/${settlement.leaseId}`}>View lease</SourceWorkflowLink>
      )}
      {calculated !== undefined && (
        <MoneyFacts
          value={{
            depositReceived: cents(received!),
            credits: cents(credits!),
            deductions: cents(deductions!),
            refund: cents(isDraft ? (draftTotals?.proposedRefund ?? 0n) : (approved ?? calculated)),
            tenantOwes:
              isDraft && (draftTotals?.tenantOwes ?? 0n) > 0n
                ? cents(draftTotals!.tenantOwes!)
                : !isDraft && scalar(settlement.tenantOwes) && settlement.tenantOwes !== "0.00"
                  ? scalar(settlement.tenantOwes)
                  : undefined,
          }}
          fields={["depositReceived", "credits", "deductions", "refund", "tenantOwes"]}
          labels={{
            refund: isDraft ? "Proposed refund" : "Approved refund",
            tenantOwes: "Balance owed by tenant",
          }}
        />
      )}
      {inspectionWarnings.length > 0 && typeof settlement.leaseId === "string" && (
        <p>
          {[
            inspectionWarnings.includes("missing_pre_move_in_inspection") &&
              "Move-in inspection not finalized",
            inspectionWarnings.includes("missing_post_move_out_inspection") &&
              "Move-out inspection not finalized",
          ]
            .filter(Boolean)
            .join(" · ")}
          .{" "}
          <SourceWorkflowLink to={`/leases/${settlement.leaseId}#condition-reports`}>
            Review inspections
          </SourceWorkflowLink>
        </p>
      )}
      {!isDraft && sourceWarnings.length > 0 && (
        <p>
          Some linked evidence has changed since it was recorded. Review the affected deduction
          sources below.
        </p>
      )}
      {isDraft && (
        <SettlementApprovalBlockers settlement={settlement} deductionsHref={deductionsHref} />
      )}
      {isDraft && refunded !== undefined && (
        <MoneyFacts
          value={{
            refunded: cents(refunded),
            proposedRefundStillDue:
              calculated !== undefined && calculated >= refunded
                ? cents(calculated - refunded)
                : undefined,
          }}
          fields={["refunded", "proposedRefundStillDue"]}
          labels={{
            refunded: "Already refunded",
            proposedRefundStillDue: "Still to refund if approved",
          }}
        />
      )}
      {lines("includedReceipts").length > 0 && (
        <details>
          <summary>
            {isDraft ? "Receipts included in the proposal" : "Receipts captured at approval"}
          </summary>
          {lines("includedReceipts").map((receipt) => (
            <MoneyFacts
              key={scalar(receipt.id)}
              value={receipt}
              fields={["receivedOn", "payer", "amount"]}
            />
          ))}
        </details>
      )}
      {!isDraft && (
        <MoneyFacts
          value={{
            refunded: refunded === undefined ? undefined : cents(refunded),
            refundStillDue:
              status !== "voided" && balance !== undefined && balance >= 0n
                ? cents(balance)
                : undefined,
            refundedOverApproved:
              status !== "voided" && balance !== undefined && balance < 0n
                ? cents(-balance)
                : undefined,
          }}
          fields={["refunded", "refundStillDue", "refundedOverApproved"]}
        />
      )}
      {status === "voided" && refunded !== undefined && refunded > 0n && (
        <p>Recorded refunds still count after voiding the settlement.</p>
      )}
      {["approved", "completed"].includes(status) && unsettled !== undefined && unsettled > 0n && (
        <p>
          {formatUsd(cents(unsettled))} in new deposit receipts needs a replacement settlement. Use
          Settlement corrections to void this settlement before preparing the replacement.
          {status === "approved" &&
            balance !== undefined &&
            balance > 0n &&
            " You can still record a refund against the current approval."}
        </p>
      )}
    </section>
  );
}

export function DepositDetailContext({ account }: { account: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const propertyId = scalar(account.propertyId, "");
  const spaceId = scalar(account.spaceId, "");
  const leaseId = scalar(account.leaseId, "");

  const property = useQuery({
    queryKey: scope.key("deposit-detail-property", propertyId),
    enabled: !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });

  const lease = useQuery({
    queryKey: scope.key("lease-record", leaseId),
    enabled: !!leaseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const settlementId = scalar(account.settlementId, "");
  const replacementSourceId = scalar(account.replacementSourceSettlementId);
  const accountId = scalar(account.id, "");
  const settlement = useQuery({
    queryKey: scope.key("deposit-account-approved-settlement", settlementId),
    enabled:
      !!settlementId &&
      (account.settlementStatus === "approved" || account.unresolvedBalance === true),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposit-settlements/{settlement_id}", {
          signal,
          params: { path: { settlement_id: settlementId } },
        }),
      ),
  });
  const agreed = minor(account.agreedAmount);
  const received = minor(account.activeReceivedAmount);
  const transferredIn = minor(account.transferredInAmount) ?? 0n;
  const variance =
    agreed !== undefined && received !== undefined ? received + transferredIn - agreed : undefined;
  const hasShortfall = variance !== undefined && variance < 0n;
  const extraPayment = variance !== undefined && variance >= 0n;
  const currentSettlement =
    !settlement.isError && settlement.data && settlement.data.status === account.settlementStatus
      ? depositSettlementState(settlement.data)
      : undefined;
  const refundRemaining = currentSettlement?.remaining;
  const canPrepare =
    lease.data?.status === "void" ||
    ((lease.data?.status === "ended" || lease.data?.status === "terminated") &&
      !!lease.data.actualMoveOutOn);
  const receiptAction = "finance.deposit_receipt.create";
  const prepareAction = "finance.deposit_settlement.create";
  const primaryAction = settlementId
    ? currentSettlement?.action
    : replacementSourceId
      ? undefined
      : lease.data
        ? canPrepare
          ? prepareAction
          : hasShortfall
            ? receiptAction
            : undefined
        : undefined;
  const otherActions = (
    settlementId || replacementSourceId ? [receiptAction] : [receiptAction, prepareAction]
  ).filter(
    (action) => action !== primaryAction && (action !== receiptAction || variance !== undefined),
  );
  const collection = {
    agreedAmount: account.agreedAmount,
    activeReceivedAmount: account.activeReceivedAmount,
    transferredInAmount:
      account.transferredInAmount && account.transferredInAmount !== "0.00"
        ? account.transferredInAmount
        : undefined,
    transferredOutAmount:
      account.transferredOutAmount && account.transferredOutAmount !== "0.00"
        ? account.transferredOutAmount
        : undefined,
    stillToCollect: hasShortfall ? cents(-variance) : undefined,
    collectedOverage: variance !== undefined && variance > 0n ? cents(variance) : undefined,
  };

  if (!propertyId && !leaseId) return null;

  const matchedSpace = property.data?.spaces.find((space) => space.id === spaceId);
  const lastDay = lease.data ? leaseLastCoveredOn(lease.data.contractEndsOn) : null;
  const term = lease.data?.terms.find((item) => item.id === account.leaseTermId);
  const currentTerm = lease.data?.terms
    .slice()
    .reverse()
    .find((item) => item.effectiveOn <= scalar(property.data?.effectiveLocalDate));

  return (
    <>
      <section className="record-detail-panel" aria-label="Property and lease">
        <dl className="ui-facts">
          {propertyId && (
            <div>
              <dt>Property</dt>
              <dd>
                {property.data ? (
                  <>
                    <Link to={`/properties/${propertyId}/overview`}>
                      {property.data.displayName}
                    </Link>
                    {matchedSpace &&
                      (property.data.spaces.length > 1 ||
                        matchedSpace.displayName !== property.data.displayName) && (
                        <> · {matchedSpace.displayName}</>
                      )}
                  </>
                ) : property.error ? (
                  <Link to={`/properties/${propertyId}/overview`}>View property</Link>
                ) : (
                  "Loading property…"
                )}
              </dd>
            </div>
          )}
          {leaseId && (
            <div>
              <dt>Lease</dt>
              <dd>
                {lease.data ? (
                  <>
                    <Link to={`/leases/${leaseId}`}>
                      {formatDate(lease.data.contractStartsOn)} –{" "}
                      {lastDay ? formatDate(lastDay) : "Month-to-month"}
                    </Link>{" "}
                    <span className="record-pill">{leaseStatusLabel(lease.data.status)}</span>
                  </>
                ) : lease.error ? (
                  <Link to={`/leases/${leaseId}`}>View lease</Link>
                ) : (
                  "Loading lease…"
                )}
              </dd>
            </div>
          )}
        </dl>
        {term && currentTerm && term.id !== currentTerm.id && (
          <p>
            This account uses the deposit agreed in the lease terms effective{" "}
            {formatDate(term.effectiveOn)}.
          </p>
        )}
      </section>
      <section className="record-detail-panel" aria-label="Deposit balance and next step">
        <h3>{settlementId ? "Settlement" : "Deposit collection"}</h3>
        {variance === 0n && <p className="record-pill">Deposit fully received</p>}
        {settlementId && (
          <MoneyFacts
            value={{
              settlementStatus: account.settlementStatus,
              refundDue: currentSettlement ? settlement.data?.refundDue : undefined,
              activeRefundedAmount: account.activeRefundedAmount,
              refundStillDue:
                refundRemaining !== undefined && refundRemaining >= 0n
                  ? cents(refundRemaining)
                  : undefined,
            }}
            fields={["settlementStatus", "refundDue", "activeRefundedAmount", "refundStillDue"]}
            labels={{ refundDue: "Approved refund", activeRefundedAmount: "Refunded" }}
          />
        )}
        {!settlementId && (
          <MoneyFacts
            value={collection}
            fields={Object.keys(collection)}
            labels={{ agreedAmount: "Agreed deposit", activeReceivedAmount: "Received" }}
          />
        )}
        {lease.isError && !settlementId && (
          <div role="alert">
            <p>Lease status is unavailable. Retry to check the next step.</p>
            <button type="button" onClick={() => void lease.refetch()}>
              Retry lease status
            </button>
          </div>
        )}
        {lease.isPending && !settlementId && <p role="status">Checking the next step…</p>}
        {settlement.isError && (
          <div role="alert">
            <p>The settlement balance is unavailable.</p>
            <button type="button" onClick={() => void settlement.refetch()}>
              Retry settlement
            </button>
          </div>
        )}
        {settlement.isEnabled && settlement.isPending && (
          <p role="status">Checking the settlement balance…</p>
        )}
        {currentSettlement?.unsettled !== undefined && currentSettlement.unsettled > 0n && (
          <p>
            {formatUsd(cents(currentSettlement.unsettled))} in new deposit receipts needs a
            replacement settlement.
          </p>
        )}
        <div className="workflow-actions-inline">
          {primaryAction && (
            <CommandLinks
              keys={[primaryAction]}
              target={accountId}
              child={settlementId || undefined}
              title="Next deposit action"
              collapsible={false}
              asButtons
            />
          )}
          {replacementSourceId && scope.canWrite && (
            <SourceWorkflowLink
              className="button-link"
              to={moneyRecordUrl("settlement", replacementSourceId)}
            >
              Review voided settlement
            </SourceWorkflowLink>
          )}
          {settlementId && (
            <SourceWorkflowLink
              className="button-link"
              to={moneyRecordUrl("settlement", settlementId)}
            >
              {account.settlementStatus === "draft" ? "Continue settlement" : "Review settlement"}
            </SourceWorkflowLink>
          )}
        </div>
        {(!lease.isPending || settlementId) && (!lease.isError || settlementId) && (
          <CommandLinks
            keys={otherActions}
            target={accountId}
            title="More deposit actions"
            labels={extraPayment ? { [receiptAction]: "Record extra deposit payment" } : undefined}
            asButtons
          />
        )}
        {settlementId && (
          <details className="record-disclosure">
            <summary>Deposit collection</summary>
            <MoneyFacts
              value={collection}
              fields={Object.keys(collection)}
              labels={{ agreedAmount: "Agreed deposit", activeReceivedAmount: "Received" }}
            />
          </details>
        )}
      </section>
    </>
  );
}
