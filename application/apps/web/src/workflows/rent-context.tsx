import { prorationLabels } from "./lease-fields";
import { useState } from "react";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import type { components } from "@epm/contracts/generated";
import { record, scalar, fieldSchema, type RequestSchema } from "@epm/contracts/workflows";
import { readResult } from "./reads";
import { cents, MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { formatDate, formatUsd } from "../shared/presentation";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";

type Preview = components["schemas"]["SchedulePreviewResponse"];
type ScheduleBlocker = components["schemas"]["ScheduleBlocker"];

function RentScheduleBlocker({ blocker, leaseId }: { blocker: ScheduleBlocker; leaseId: string }) {
  const displayRange = (period: { periodStartsOn: string; periodEndsOn: string }) =>
    `${formatDate(period.periodStartsOn)} – ${formatDate(period.periodEndsOn)}`;
  return (
    <section aria-label="Affected rent records" className="record-detail-panel">
      <h4>Review before synchronizing</h4>
      <dl className="workflow-facts">
        <div>
          <dt>Approved rent through</dt>
          <dd>
            {blocker.approvedResponsibilityEndsOn
              ? formatDate(blocker.approvedResponsibilityEndsOn)
              : "No fixed date"}
          </dd>
        </div>
        <div>
          <dt>Proposed rent through</dt>
          <dd>
            {blocker.proposedResponsibilityEndsOn
              ? formatDate(blocker.proposedResponsibilityEndsOn)
              : "No fixed date"}
          </dd>
        </div>
        {blocker.proposedPeriod && (
          <div>
            <dt>Proposed rent period</dt>
            <dd>{displayRange(blocker.proposedPeriod)}</dd>
          </div>
        )}
        {blocker.confirmedScheduleAnchorOn && (
          <div>
            <dt>Confirmed billing cycle start</dt>
            <dd>{formatDate(blocker.confirmedScheduleAnchorOn)}</dd>
          </div>
        )}
      </dl>
      {blocker.affectedRecords.length > 0 && (
        <ul>
          {blocker.affectedRecords.map((row) => (
            <li key={`${row.expectationId}:${row.periodStartsOn}`}>
              <Link to={`/money?record=expectation&id=${row.expectationId}`}>
                {row.kind === "coverage_extension" ? "Coverage" : "Rent charge"} {displayRange(row)}
              </Link>
              {row.lifecycleStatus === "voided" && " · Voided"}
              {row.kind === "charge" && ` · Received ${formatUsd(cents(row.receivedAmountMinor))}`}
              {row.prepaidCheck && (
                <>
                  {" "}
                  ·{" "}
                  <Link to={`/money?record=check&id=${row.prepaidCheck.id}`}>
                    View prepaid check
                  </Link>{" "}
                  ({row.prepaidCheck.status}, {formatDate(row.prepaidCheck.checkDatedOn)})
                </>
              )}
            </li>
          ))}
        </ul>
      )}
      {blocker.affectedRecordCount > blocker.affectedRecords.length && (
        <Link to={`/money?tab=rent&leaseId=${leaseId}`}>View all lease rent periods</Link>
      )}
    </section>
  );
}
function scheduleRequest(values: Record<string, unknown>) {
  return {
    leaseTermId: scalar(values.leaseTermId, ""),
    throughOn: scalar(values.throughOn, ""),
    trackingStartsOn: values.trackingStartsOn ? scalar(values.trackingStartsOn) : undefined,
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

export function rentScheduleSuggestedAnchor(term: Record<string, unknown>) {
  if (term.paymentFrequency !== "monthly" || !term.effectiveOn) return;
  const [year, month] = scalar(term.effectiveOn).split("-").map(Number);
  const dueDay = Number(term.paymentDueDay);
  const dueDate = (index: number) =>
    new Date(
      Date.UTC(year, index, Math.min(dueDay, new Date(Date.UTC(year, index + 1, 0)).getUTCDate())),
    )
      .toISOString()
      .slice(0, 10);
  const first = dueDate(month - 1);
  return first < scalar(term.effectiveOn) ? dueDate(month) : first;
}

function ScheduleChargeTable({ items, caption }: { items: Preview["items"]; caption: string }) {
  return (
    <>
      <p className="ui-muted quote-comparison-caption">{caption}</p>
      <ResponsiveTable
        label={caption}
        stickyFirstColumn
        stackOnMobile
        className="receipt-allocation-scroll"
      >
        <table className="receipt-allocation-table rent-schedule-preview-table">
          <caption className="ui-sr-only">{caption}</caption>
          <thead>
            <tr>
              <th scope="col">Rent period</th>
              <th scope="col">Due date</th>
              <th scope="col">Rent expected</th>
            </tr>
          </thead>
          <tbody>
            {items.map((item) => (
              <tr key={`${item.periodStartsOn}:${item.periodEndsOn}:${item.dueOn}`}>
                <th scope="row">
                  {rentPeriodLabel(item)}
                  {item.lifecycleStatus === "voided" && <span className="record-pill">Voided</span>}
                </th>
                <td data-label="Due date">{formatDate(item.dueOn)}</td>
                <td
                  data-label="Rent expected"
                  className={
                    !item.isPartialPeriod && !item.isProrated ? "ui-stacked-amount" : undefined
                  }
                >
                  {formatUsd(cents(item.expectedAmountMinor))}
                  {item.isPartialPeriod && !item.isProrated && (
                    <p>Partial period charged in full</p>
                  )}
                  {item.isPartialPeriod &&
                    item.prorationMethod === "thirty_day_month" &&
                    item.prorationNumeratorDays === 30 && (
                      <p>30-day cap reached. Full rent applies to this partial period.</p>
                    )}
                  {item.isProrated && (
                    <details>
                      <summary>Prorated</summary>
                      {item.prorationNumeratorDays} of {item.prorationDenominatorDays} days
                      {item.occurrenceStartsOn && item.occurrenceEndsOn && (
                        <p>
                          Billing period {formatDate(item.occurrenceStartsOn)} –{" "}
                          {formatDate(item.occurrenceEndsOn)}
                        </p>
                      )}
                    </details>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </ResponsiveTable>
    </>
  );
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
  const [blocker, setBlocker] = useState<{ key: string; data: ScheduleBlocker }>();
  const [loading, setLoading] = useState(false);
  const [confirmed, setConfirmed] = useState<string>();
  const key = scheduleKey(values);
  const current = preview?.key === key ? preview.data : undefined;
  const term = (Array.isArray(lease.terms) ? lease.terms : [])
    .map(record)
    .find((term) => term.id === values.leaseTermId);
  return (
    <section className="tidy-form-section" aria-label="Rent schedule preview">
      <h3>Review the rent schedule</h3>
      {term && (
        <MoneyFacts
          value={{
            ...term,
            endsOn: term.endsOn ? (leaseLastCoveredOn(scalar(term.endsOn)) ?? term.endsOn) : null,
          }}
          fields={["effectiveOn", "endsOn", "baseRentMinor", "paymentFrequency", "paymentDueDay"]}
          labels={{ endsOn: "Lease end date" }}
        />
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
            setPreview(undefined);
            setBlocker(undefined);
            onConfirm(undefined);
            setConfirmed(undefined);
            try {
              const result = await api.POST("/api/leases/{lease_id}/rent-expectations/preview", {
                params: { path: { lease_id: leaseId } },
                body: scheduleRequest(values),
              });
              const detail =
                result.error && "detail" in result.error ? result.error.detail : undefined;
              setBlocker(
                detail && "scheduleBlocker" in detail && detail.scheduleBlocker
                  ? { key, data: detail.scheduleBlocker }
                  : undefined,
              );
              const data = readResult(result);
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
      {blocker?.key === key && <RentScheduleBlocker blocker={blocker.data} leaseId={leaseId} />}
      {!current && <p>Preview the rent schedule, then confirm it before saving.</p>}
      {current && (
        <>
          <p>Proration method: {prorationLabels[current.prorationMethod]}</p>
          {current.coverageExtensions?.map((item) => (
            <p key={item.id}>
              {formatDate(item.periodStartsOn)} – {formatDate(item.periodEndsOn)} · Coverage only,
              no new charge
            </p>
          ))}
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
          {current.items.length ? (
            <ScheduleChargeTable items={current.items} caption="New rent charges" />
          ) : (
            <p>No new rent charges through this date.</p>
          )}
          {current.existingItems.length > 0 && (
            <details>
              <summary>Existing rent charges ({current.existingItems.length})</summary>
              <ScheduleChargeTable items={current.existingItems} caption="Existing rent charges" />
            </details>
          )}
          <label>
            <input
              type="checkbox"
              disabled={locked}
              checked={confirmed === key}
              onChange={(event) => {
                onChange({
                  ...values,
                  scheduleReviewFingerprint: event.target.checked
                    ? current.scheduleReviewFingerprint
                    : undefined,
                });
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

export function ReceiptRemainingNote({ values }: { values: Record<string, unknown> }) {
  const { remaining } = receiptBalance(values);
  if (remaining === undefined || remaining === 0n) return null;
  return (
    <p className="field-hint">
      {remaining > 0n
        ? values.allowUnappliedCredit === true
          ? `${formatUsd(cents(remaining))} will be kept as tenant credit.`
          : `Allocate the remaining ${formatUsd(cents(remaining))} before recording the payment.`
        : `Reduce the allocation total by ${formatUsd(cents(-remaining))} before recording the payment.`}
    </p>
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
