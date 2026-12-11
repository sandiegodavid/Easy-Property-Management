import { api } from "@epm/contracts";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate, formatUsd } from "../shared/presentation";
import { Dollars } from "./receipt-fields";
import { cents, rentPeriodLabel } from "./money-presentation";

type Credit = components["schemas"]["RentCreditSummaryResponse"];
type Period = components["schemas"]["ExpectationResponse"];
type Values = Record<string, unknown>;

function creditTargets(values: Values, periods: Period[]) {
  const targets = (Array.isArray(values.allocations) ? values.allocations.map(record) : []).map(
    (row) => ({
      expectationId: scalar(row.expectationId),
      amountMinor: typeof row.amountMinor === "number" ? row.amountMinor : 0,
    }),
  );
  const seen = new Set<string>();
  for (const target of targets) {
    const period = periods.find((candidate) => candidate.id === target.expectationId);
    if (!period || period.voidedAt || target.amountMinor <= 0 || seen.has(target.expectationId))
      return { problem: "Choose a different open rent period for each positive amount.", targets };
    if (target.amountMinor > period.outstandingAmountMinor)
      return { problem: "The amount is more than this rent period still owes.", targets };
    seen.add(target.expectationId);
  }
  return { targets, problem: undefined };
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
  if (credit) return creditTargets(values, periods).problem;
}

export function RentCreditPreview({
  leaseId,
  summary,
  values,
  periods,
  partial,
}: {
  leaseId: string;
  summary: Credit;
  values: Values;
  periods: Period[];
  partial: boolean;
}) {
  const { scope } = useWorkspace();
  const { targets, problem } = creditTargets(values, periods);
  const appliedOn = scalar(values.appliedOn);
  const preview = useQuery({
    queryKey: scope.key("rent-credit-plan", leaseId, appliedOn, JSON.stringify(targets)),
    enabled: Boolean(appliedOn && !problem && targets.length),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.POST("/api/leases/{lease_id}/rent-credits/preview", {
          signal,
          params: { path: { lease_id: leaseId } },
          body: { appliedOn, allocations: targets },
        }),
      ),
  });
  const total = preview.data?.appliedAmountMinor ?? 0;
  return (
    <section aria-label="Tenant credit review">
      <p>Available credit: {formatUsd(cents(summary.availableMinor))}.</p>
      {!periods.some((period) => period.outstandingAmountMinor > 0 && !period.voidedAt) && (
        <p>No open rent in the loaded periods. Review the lease rent schedule for more periods.</p>
      )}
      {partial && <p>More rent periods are available to load.</p>}
      {problem && <p>{problem}</p>}
      {preview.isFetching && <p role="status">Checking eligible receipts…</p>}
      {preview.error && <p>{preview.error.message}</p>}
      {total > 0 && (
        <p>
          Applying {formatUsd(cents(total))}. Credit left:{" "}
          {formatUsd(cents(summary.availableMinor - total))}.
        </p>
      )}
      {!!preview.data?.allocations.length && (
        <ul>
          {preview.data.allocations.map((allocation) => (
            <li key={allocation.receiptId + ":" + allocation.expectationId}>
              <Link to={"/money?record=receipt&id=" + allocation.receiptId}>
                Receipt from {formatDate(allocation.receivedOn)}
              </Link>
              {" · "}
              {formatUsd(cents(allocation.amountMinor))}
              {" to "}
              {rentPeriodLabel(periods.find((period) => period.id === allocation.expectationId)!)}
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
