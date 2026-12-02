import { useState } from "react";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar, fieldSchema, type RequestSchema } from "@epm/contracts/workflows";
import { readResult } from "./reads";
import { MoneyFacts } from "./money-presentation";
import { cents } from "./money-presentation";
import { formatUsd } from "../shared/presentation";

type Preview = components["schemas"]["SchedulePreviewResponse"];
function scheduleRequest(values: Record<string, unknown>) {
  return {
    leaseTermId: scalar(values.leaseTermId, ""),
    throughOn: scalar(values.throughOn, ""),
    scheduleAnchorOn: values.scheduleAnchorOn ? scalar(values.scheduleAnchorOn) : undefined,
    responsibilityEndsOnOverride: values.responsibilityEndsOnOverride
      ? scalar(values.responsibilityEndsOnOverride)
      : undefined,
    overrideReason: values.overrideReason ? scalar(values.overrideReason) : undefined,
    overrideConfirmed: values.overrideConfirmed === true,
  };
}
export function scheduleKey(values: Record<string, unknown>) {
  return JSON.stringify([values.expectedRevision, scheduleRequest(values)]);
}
export function RentScheduleContext({
  leaseId,
  lease,
  values,
  locked,
  onChange,
  onConfirm,
}: {
  leaseId: string;
  lease: Record<string, unknown>;
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
  onConfirm: (key: string | undefined) => void;
}) {
  const [preview, setPreview] = useState<{ key: string; data: Preview }>();
  const [error, setError] = useState<string>();
  const [loading, setLoading] = useState(false);
  const [confirmed, setConfirmed] = useState<string>();
  const key = scheduleKey(values);
  const current = preview?.key === key ? preview.data : undefined;
  const term = (Array.isArray(lease.terms) ? lease.terms : [])
    .map(record)
    .find((term) => term.id === values.leaseTermId);
  let suggestion = term ? scalar(term.effectiveOn) : undefined;
  if (term?.paymentFrequency === "monthly" && suggestion) {
    const [year, month] = suggestion.split("-").map(Number);
    let anchor = new Date(
      Date.UTC(
        year,
        month - 1,
        Math.min(Number(term.paymentDueDay), new Date(Date.UTC(year, month, 0)).getUTCDate()),
      ),
    );
    if (anchor.toISOString().slice(0, 10) < suggestion)
      anchor = new Date(
        Date.UTC(
          year,
          month,
          Math.min(Number(term.paymentDueDay), new Date(Date.UTC(year, month + 1, 0)).getUTCDate()),
        ),
      );
    suggestion = anchor.toISOString().slice(0, 10);
  }
  return (
    <section aria-label="Rent schedule preview">
      <h3>Review the rent schedule</h3>
      {term && (
        <MoneyFacts
          value={term}
          fields={["effectiveOn", "endsOn", "baseRentMinor", "paymentFrequency", "paymentDueDay"]}
        />
      )}
      {suggestion && (
        <p>
          Suggested recurrence anchor: {suggestion}{" "}
          <button
            type="button"
            disabled={locked}
            onClick={() => onChange({ ...values, scheduleAnchorOn: suggestion })}
          >
            Use suggested anchor
          </button>
        </p>
      )}
      {Boolean(values.responsibilityEndsOnOverride) && (
        <p>Confirm the change to the rent end date and enter a reason.</p>
      )}
      <button
        type="button"
        disabled={locked || loading || !values.leaseTermId || !values.throughOn}
        onClick={() => {
          void (async () => {
            setLoading(true);
            setError(undefined);
            onConfirm(undefined);
            setConfirmed(undefined);
            try {
              const data = readResult(
                await api.POST("/api/leases/{lease_id}/rent-expectations/preview", {
                  params: { path: { lease_id: leaseId } },
                  body: scheduleRequest(values),
                }),
              );
              if (data.rentLedgerRevision !== values.expectedRevision)
                throw new Error(
                  "The rent ledger changed. Review the current source before confirming.",
                );
              setPreview({ key, data });
            } catch (error) {
              setError(error instanceof Error ? error.message : "Schedule preview unavailable.");
            } finally {
              setLoading(false);
            }
          })();
        }}
      >
        Preview rent schedule
      </button>
      {loading && <p role="status">Loading rent schedule…</p>}
      {error && <p role="alert">{error}</p>}
      {!current && <p>Preview the rent schedule, then confirm it before saving.</p>}
      {current && (
        <>
          <MoneyFacts
            value={current}
            fields={[
              "timeZone",
              "termStartsOn",
              "termEndsOn",
              "responsibilityEndsOn",
              "actualMoveOutOn",
              "scheduleAnchorOn",
            ]}
          />
          <p>{current.items.length} new rent charges</p>
          {[...current.existingItems, ...current.items].map((item, index) => (
            <article key={index}>
              <p>{index < current.existingItems.length ? "Existing charge" : "New charge"}</p>
              <MoneyFacts
                value={item}
                fields={[
                  "lifecycleStatus",
                  "periodStartsOn",
                  "periodEndsOn",
                  "dueOn",
                  "expectedAmountMinor",
                  "responsibilityBoundaryOn",
                ]}
              />
              <p>
                {item.isProrated
                  ? `Prorated for ${item.prorationNumeratorDays} of ${item.prorationDenominatorDays} days.`
                  : "Full period"}
              </p>
            </article>
          ))}
          <label>
            <input
              type="checkbox"
              disabled={locked}
              checked={confirmed === key}
              onChange={(event) => {
                setConfirmed(event.target.checked ? key : undefined);
                onConfirm(event.target.checked ? key : undefined);
              }}
            />
            I confirm this anchor and every previewed period
          </label>
        </>
      )}
    </section>
  );
}

function integer(value: unknown): bigint | undefined {
  return typeof value === "number" && Number.isSafeInteger(value) ? BigInt(value) : undefined;
}
export function receiptBalance(values: Record<string, unknown>) {
  const amount = integer(values.amountMinor);
  const entries = Array.isArray(values.allocations) ? values.allocations.map(record) : [];
  const amounts = entries.map((entry) => integer(entry.amountMinor));
  const allocated = amounts.every((amount) => amount !== undefined)
    ? amounts.reduce<bigint>((sum, amount) => sum + amount, 0n)
    : undefined;
  return {
    amount,
    allocated,
    remaining: amount === undefined || allocated === undefined ? undefined : amount - allocated,
  };
}
export function ReceiptAllocationContext({ values }: { values: Record<string, unknown> }) {
  const totals = receiptBalance(values);
  return (
    <section aria-label="Receipt allocation totals" aria-live="polite">
      <h3>Receipt allocation totals</h3>
      <dl>
        {(
          [
            ["Receipt total", totals.amount],
            ["Allocated total", totals.allocated],
            ["Remaining balance", totals.remaining],
          ] as const
        ).map(([label, value]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>
              {value === undefined
                ? "Enter valid integer cents"
                : formatUsd(cents(value.toString()))}
            </dd>
          </div>
        ))}
      </dl>
      <p>Apply the full payment to open rent charges on this lease.</p>
    </section>
  );
}

export function paymentMethodProblem(values: Record<string, unknown>, schema: RequestSchema) {
  if (!values.paymentMethodKind) return "Select the actual method of a payment already received.";
  const note = scalar(values.otherPaymentMethodNote, "").trim();
  if (values.paymentMethodKind === "other" && (!note || note.length > 200))
    return "Other requires a 1–200 character explanation of the actual method.";
  if (values.paymentMethodKind !== "other" && note)
    return "An Other explanation belongs only to the Other method.";
  const reference = scalar(values.maskedReference, "").trim();
  const pattern = fieldSchema(schema.properties?.maskedReference ?? {}).pattern;
  if (reference && (reference.length > 80 || !pattern || !new RegExp(pattern).test(reference)))
    return "Masked reference must use * or • masking with at most 4 trailing digits (for example, Check **** 9182). Never enter raw account, routing or card numbers.";
  return undefined;
}
