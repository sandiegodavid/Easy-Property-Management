import { useState, type ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { cents, rentPeriodLabel } from "./money-presentation";
import { readResult } from "./reads";

export function RentPrintSheet({ title, children }: { title: string; children: ReactNode }) {
  return (
    <>
      <section className="deposit-print-sheet" aria-label={title}>
        <h3>{title}</h3>
        {children}
      </section>
      <button type="button" onClick={() => window.print()}>
        Print {title.toLowerCase()}
      </button>
    </>
  );
}

export function LeaseRentStatement({
  leaseId,
  property,
  rental,
}: {
  leaseId: string;
  property?: string;
  rental?: string;
}) {
  const { scope } = useWorkspace();
  const [range, setRange] = useState<{ dueFrom: string; dueTo: string }>();
  const statement = useQuery({
    queryKey: scope.key("lease-rent-statement", leaseId, range),
    enabled: Boolean(range),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId, ...range, includeVoided: true, pageSize: 500 } },
        }),
      ),
  });
  return (
    <details className="record-detail-section">
      <summary>Rent statement</summary>
      <form
        className="money-directory-filters"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const dueFrom = scalar(data.get("dueFrom"));
          const dueTo = scalar(data.get("dueTo"));
          if (dueTo < dueFrom) {
            const end = event.currentTarget.elements.namedItem("dueTo");
            if (end instanceof HTMLInputElement) {
              end.setCustomValidity("Choose an end date on or after the start date.");
              end.reportValidity();
            }
            return;
          }
          setRange({ dueFrom, dueTo });
        }}
        onChange={(event) => {
          const end = event.currentTarget.elements.namedItem("dueTo");
          if (end instanceof HTMLInputElement) end.setCustomValidity("");
        }}
      >
        <label>
          Rent due from <input name="dueFrom" type="date" required />
        </label>
        <label>
          Rent due through <input name="dueTo" type="date" required />
        </label>
        <button type="submit">Prepare statement</button>
      </form>
      {range && statement.isPending && <p role="status">Preparing rent statement…</p>}
      {statement.isError && (
        <p role="alert">
          The statement is unavailable.{" "}
          <button type="button" onClick={() => void statement.refetch()}>
            Retry
          </button>
        </p>
      )}
      {statement.data?.nextCursor && (
        <p role="status">Choose a shorter date range to print the complete statement.</p>
      )}
      {range && statement.data && !statement.data.nextCursor && (
        <RentPrintSheet title="Rent statement">
          <p>{[property, rental].filter(Boolean).join(" · ")}</p>
          <p>
            Rent due {formatDate(range.dueFrom)} through {formatDate(range.dueTo)}. Balances reflect
            current adjustments and payments as of printing. Late fees and deposits are separate.
          </p>
          <ResponsiveTable
            label="Statement periods"
            stickyFirstColumn
            scrollHint="Swipe horizontally to view all columns"
            className="receipt-allocation-scroll"
          >
            <table className="receipt-allocation-table">
              <thead>
                <tr>
                  <th scope="col">Rent period</th>
                  <th scope="col">Due</th>
                  <th scope="col">Expected</th>
                  <th scope="col">Payments applied</th>
                  <th scope="col">Still due</th>
                </tr>
              </thead>
              <tbody>
                {statement.data.items.map((period) => (
                  <tr key={period.id}>
                    <th scope="row">{rentPeriodLabel(period)}</th>
                    <td>{formatDate(period.dueOn)}</td>
                    <td>
                      {period.chargeBreakdown?.length ? (
                        period.chargeBreakdown.map((line, index) => (
                          <div key={index}>
                            {line.label} {formatUsd(cents(line.billedAmountMinor))}
                          </div>
                        ))
                      ) : (
                        <div>Original rent {formatUsd(cents(period.expectedAmountMinor))}</div>
                      )}
                      {period.adjustments?.map((adjustment) => (
                        <div key={adjustment.id}>
                          {adjustment.adjustmentKind === "credit" ? "Credit" : "Charge"}{" "}
                          {formatUsd(cents(adjustment.amountMinor))} ·{" "}
                          {formatDate(adjustment.effectiveOn)}
                          {adjustment.voidedAt && " · Voided"}
                        </div>
                      ))}
                      <strong>
                        Net rent{" "}
                        {formatUsd(
                          cents(period.netExpectedAmountMinor ?? period.expectedAmountMinor),
                        )}
                      </strong>
                      {period.voidedAt && " · Voided"}
                    </td>
                    <td>
                      {period.allocationSummaries.map((entry) => (
                        <div key={entry.allocationId}>
                          Received {formatDate(entry.receivedOn)} ·{" "}
                          {formatUsd(cents(entry.amountMinor))}
                          {entry.appliedAsCredit &&
                            entry.appliedOn &&
                            " · Credit applied " + formatDate(entry.appliedOn)}
                          {entry.reversalKind === "nsf_returned"
                            ? " · Returned (NSF)" +
                              (entry.returnedOn ? " " + formatDate(entry.returnedOn) : "")
                            : entry.receiptLifecycleStatus === "voided" && " · Voided"}
                        </div>
                      ))}
                      <strong>
                        Active payments {formatUsd(cents(period.receivedAmountMinor))}
                      </strong>
                    </td>
                    <td>
                      {period.voidedAt ? "Voided" : formatUsd(cents(period.outstandingAmountMinor))}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ResponsiveTable>
          {!statement.data.items.length && <p>No recorded rent periods in this range.</p>}
        </RentPrintSheet>
      )}
    </details>
  );
}
