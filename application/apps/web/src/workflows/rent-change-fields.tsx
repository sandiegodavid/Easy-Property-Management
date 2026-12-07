import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate, formatUsd } from "../shared/presentation";
import { Dollars } from "./receipt-fields";
import { cents, rentPeriodLabel } from "./money-presentation";

type Credit = components["schemas"]["RentCreditSummaryResponse"];
type Period = components["schemas"]["ExpectationResponse"];
type Values = Record<string, unknown>;

function reviewCredit(credit: Credit, values: Values, periods: Period[]) {
  const sources = credit.sources.map((source) => ({ ...source, applied: 0 }));
  const targets = (Array.isArray(values.allocations) ? values.allocations.map(record) : [])
    .map((row) => ({
      id: scalar(row.expectationId),
      amount: typeof row.amountMinor === "number" ? row.amountMinor : 0,
    }))
    .sort((a, b) => a.id.localeCompare(b.id));
  let problem: string | undefined;
  let total = 0;
  const seen = new Set<string>();
  for (const target of targets) {
    const period = periods.find((candidate) => candidate.id === target.id);
    if (!period || target.amount <= 0 || seen.has(target.id)) {
      problem = "Choose a different open rent period for each positive amount.";
      break;
    }
    seen.add(target.id);
    if (target.amount > period.outstandingAmountMinor) {
      problem = "The amount is more than this rent period still owes.";
      break;
    }
    let remaining = target.amount;
    for (const source of sources) {
      if (source.receivedOn > scalar(values.appliedOn) || source.expectationIds.includes(target.id))
        continue;
      const take = Math.min(remaining, source.availableMinor - source.applied);
      source.applied += take;
      remaining -= take;
      if (!remaining) break;
    }
    if (remaining) {
      problem =
        "There is not enough eligible credit for this period. A receipt already applied here cannot be used again, and receipts must be dated on or before the application date.";
      break;
    }
    total += target.amount;
  }
  return { sources, total, problem };
}

export function rentChangeProblem({
  values,
  today,
  adjustment,
  bankReturn,
  selected,
  credit,
  periods,
}: {
  values: Values;
  today?: string;
  adjustment: boolean;
  bankReturn: boolean;
  selected?: Values;
  credit?: Credit;
  periods: Period[];
}) {
  const date = scalar(values[adjustment ? "effectiveOn" : bankReturn ? "returnedOn" : "appliedOn"]);
  if (today && date > today) return "Choose today or an earlier date for this property.";
  if (bankReturn && date < scalar(selected?.receivedOn))
    return "The return date must be on or after the received date.";
  if (adjustment) {
    if (typeof values.amountMinor !== "number" || values.amountMinor <= 0)
      return "Enter a positive dollar amount.";
    if (
      values.adjustmentKind === "credit" &&
      values.amountMinor > Number(selected?.outstandingAmountMinor)
    )
      return "Enter a credit no greater than the amount still due.";
  }
  if (credit) return reviewCredit(credit, values, periods).problem;
}

export function RentCreditPreview({
  summary,
  values,
  periods,
  partial,
  loadSources,
  loadingSources,
  sourceLoadFailed,
}: {
  summary: Credit;
  values: Values;
  periods: Period[];
  partial: boolean;
  loadSources: () => void;
  loadingSources: boolean;
  sourceLoadFailed: boolean;
}) {
  const { sources, total, problem } = reviewCredit(summary, values, periods);
  return (
    <section aria-label="Tenant credit review">
      <p>Available credit: {formatUsd(cents(summary.availableMinor))}.</p>
      {!periods.some((period) => period.outstandingAmountMinor > 0 && !period.voidedAt) && (
        <p>No open rent in the loaded periods. Review the lease rent schedule for more periods.</p>
      )}
      {partial && <p>More rent periods are available to load.</p>}
      {summary.nextSourceOffset != null && (
        <p>
          More credit receipts are available.{" "}
          <button type="button" onClick={loadSources} disabled={loadingSources}>
            {sourceLoadFailed ? "Retry loading credit receipts" : "Load more credit receipts"}
          </button>
        </p>
      )}
      {problem ? (
        <p>{problem}</p>
      ) : (
        total > 0 && (
          <p>
            Applying {formatUsd(cents(total))}. Credit left:{" "}
            {formatUsd(cents(summary.availableMinor - total))}.
          </p>
        )
      )}
      {sources.some((source) => source.applied > 0) && !problem && (
        <ul>
          {sources
            .filter((source) => source.applied > 0)
            .map((source) => (
              <li key={source.receiptId}>
                <Link to={"/money?record=receipt&id=" + source.receiptId}>
                  Receipt from {formatDate(source.receivedOn)}
                </Link>
                {" · "}
                {formatUsd(cents(source.applied))}
              </li>
            ))}
        </ul>
      )}
      {periods.some((period) => period.outstandingAmountMinor > 0 && !period.voidedAt) && (
        <details>
          <summary>Review open rent balances</summary>
          <ul>
            {periods
              .filter((period) => period.outstandingAmountMinor > 0 && !period.voidedAt)
              .map((period) => (
                <li key={period.id}>
                  {rentPeriodLabel(period)} · {formatUsd(cents(period.outstandingAmountMinor))} due
                </li>
              ))}
          </ul>
        </details>
      )}
    </section>
  );
}

export function RentCreditFields({
  values,
  periods,
  locked,
  onChange,
}: {
  values: Values;
  periods: Period[];
  locked: boolean;
  onChange: (values: Values) => void;
}) {
  const allocations = Array.isArray(values.allocations) ? values.allocations.map(record) : [];
  const selected = new Set(allocations.map((row) => row.expectationId));
  const open = periods.filter((period) => !period.voidedAt && period.outstandingAmountMinor > 0);
  return (
    <fieldset>
      <legend>Apply credit to rent periods</legend>
      {allocations.map((row, index) => (
        <div className="form-grid" key={index}>
          <label>
            Rent period {index + 1}
            <select
              value={scalar(row.expectationId)}
              required
              disabled={locked}
              onChange={(event) =>
                onChange({
                  ...values,
                  allocations: allocations.map((item, i) =>
                    i === index
                      ? { ...item, expectationId: event.target.value || undefined }
                      : item,
                  ),
                })
              }
            >
              <option value="">Choose a rent period</option>
              {!!row.expectationId && !open.some((period) => period.id === row.expectationId) && (
                <option value={scalar(row.expectationId)}>
                  Previously selected period is unavailable
                </option>
              )}
              {open
                .filter((period) => period.id === row.expectationId || !selected.has(period.id))
                .map((period) => (
                  <option key={period.id} value={period.id}>
                    {rentPeriodLabel(period)} · {formatUsd(cents(period.outstandingAmountMinor))}{" "}
                    due
                  </option>
                ))}
            </select>
          </label>
          <Dollars
            name={`Credit amount ${index + 1} (USD)`}
            value={row.amountMinor}
            disabled={locked}
            onChange={(amountMinor) =>
              onChange({
                ...values,
                allocations: allocations.map((item, i) =>
                  i === index ? { ...item, amountMinor } : item,
                ),
              })
            }
          />
          <button
            type="button"
            disabled={locked}
            onClick={() =>
              onChange({
                ...values,
                allocations: allocations.filter((_, i) => i !== index),
              })
            }
          >
            Remove period {index + 1}
          </button>
        </div>
      ))}
      <button
        type="button"
        disabled={locked || allocations.length >= Math.min(open.length, 100)}
        onClick={() => onChange({ ...values, allocations: [...allocations, {}] })}
      >
        Add rent period
      </button>
    </fieldset>
  );
}
