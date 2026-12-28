import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { cents } from "./money-presentation";
import { moneyRecordUrl } from "./money-records";
import { readResult } from "./reads";

export function OutstandingBalances({ propertyId }: { propertyId?: string }) {
  const { scope } = useWorkspace();
  const state: unknown = useLocation().state;
  const [params, setParams] = useSearchParams();
  const rentCursor = params.get("rentCursor") ?? undefined;
  const feeCursor = params.get("feeCursor") ?? undefined;
  const rentBand = (["today", "overdue"] as const).find((band) => band === params.get("rentBand"));
  const totals = useQuery({
    queryKey: scope.key("outstanding-report-totals", propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/money/outstanding-totals", {
          signal,
          params: { query: { propertyIds: propertyId ? [propertyId] : [] } },
        }),
      ),
  });
  const rent = useQuery({
    queryKey: scope.key("outstanding-rent", propertyId, rentCursor, rentBand),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: {
            query: {
              propertyId,
              cursor: rentCursor,
              pageSize: 20,
              status: "open",
              dueBand: rentBand,
            },
          },
        }),
      ),
  });
  const fees = useQuery({
    queryKey: scope.key("outstanding-late-fees", propertyId, feeCursor),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments", {
          signal,
          params: {
            query: { propertyId, cursor: feeCursor, pageSize: 20, settlementStatus: "open" },
          },
        }),
      ),
  });
  function changePage(key: string, cursor?: string) {
    const next = new URLSearchParams(params);
    if (cursor) next.set(key, cursor);
    else next.delete(key);
    setParams(next, { state });
  }

  function rentView(band?: "today" | "overdue") {
    const target = new URLSearchParams(params);
    target.delete("rentCursor");
    if (band) target.set("rentBand", band);
    else target.delete("rentBand");
    return `/money?${target}#rentCursor`;
  }

  return (
    <>
      <p>
        Current balances for {propertyId ? "the selected property" : "all properties"}, including
        archived records.
      </p>
      {totals.isPending && <p role="status">Loading balance totals…</p>}
      {totals.isError && (
        <p role="alert">
          Balance totals are unavailable.{" "}
          <button type="button" onClick={() => void totals.refetch()}>
            Retry balance totals
          </button>
        </p>
      )}
      {totals.data && !totals.isError && (
        <section aria-label="Outstanding balance totals">
          <p>
            Totals as of <time dateTime={totals.data.asOf}>{formatHomeTime(totals.data.asOf)}</time>
          </p>
          <dl>
            {(
              [
                ["rent", "Rent due"],
                ["due_today", "Rent due today"],
                ["overdue", "Overdue rent"],
                ["fees", "Unpaid late fees"],
              ] as const
            ).map(([key, title]) => {
              const balance = totals.data.balances[key];
              if (!balance) return null;
              return (
                <div key={key}>
                  <dt>{title}</dt>
                  <dd>
                    <Link
                      to={
                        key === "fees"
                          ? `/money?${params}#feeCursor`
                          : rentView(
                              key === "due_today"
                                ? "today"
                                : key === "overdue"
                                  ? "overdue"
                                  : undefined,
                            )
                      }
                    >
                      {formatUsd(balance.amount)} · {balance.count}{" "}
                      {balance.count === 1 ? "record" : "records"}
                      <span className="ui-sr-only"> for {title.toLowerCase()}</span>
                    </Link>
                  </dd>
                </div>
              );
            })}
          </dl>
        </section>
      )}
      {(
        [
          {
            name: "Rent due",
            key: "rentCursor",
            query: rent,
            rows: (rent.data?.items ?? []).map((row) => ({
              id: row.id,
              property: row.propertyName,
              unit: row.rentalName,
              leaseId: row.leaseId,
              timing: `Due ${formatDate(row.dueOn)}${row.daysOverdue ? ` · ${row.daysOverdue} ${row.daysOverdue === 1 ? "day" : "days"} overdue` : ""}`,
              amount: row.outstandingAmountMinor,
              url: moneyRecordUrl("expectation", row.id),
            })),
          },
          {
            name: "Unpaid late fees",
            key: "feeCursor",
            query: fees,
            rows: (fees.data?.items ?? []).map((row) => ({
              id: row.id,
              property: row.propertyName,
              unit: row.rentalName,
              leaseId: row.leaseId,
              timing: `Assessed for ${formatDate(row.asOfDate)}`,
              amount: row.remainingBalanceMinor,
              url: moneyRecordUrl("late_fee_assessment", row.id),
            })),
          },
        ] as const
      ).map(({ name, key, query, rows }) => (
        <section key={key}>
          <h4 id={key}>{name}</h4>
          {key === "rentCursor" && rentBand && (
            <p>
              {rentBand === "today" ? "Due today" : "Overdue only"} ·{" "}
              <Link to={rentView()}>Show all rent due</Link>
            </p>
          )}
          {query.isPending && <p role="status">Loading {name.toLowerCase()}…</p>}
          {query.isError ? (
            <p role="alert">
              {query.error.message}{" "}
              <button
                type="button"
                onClick={() => (params.has(key) ? changePage(key) : void query.refetch())}
              >
                Reload {name.toLowerCase()}
              </button>
            </p>
          ) : (
            query.data && (
              <>
                <p>
                  As of <time dateTime={query.data.asOf}>{formatHomeTime(query.data.asOf)}</time>
                </p>
                {rows.length === 0 ? (
                  <p>No {name.toLowerCase()} found.</p>
                ) : (
                  <ResponsiveTable
                    label={name}
                    stickyFirstColumn
                    stackOnMobile
                    className="reporting-table-scroll"
                  >
                    <table className="reporting-table">
                      <thead>
                        <tr>
                          <th scope="col">Property and unit</th>
                          <th scope="col">Lease</th>
                          <th scope="col">Timing</th>
                          <th scope="col">Balance</th>
                        </tr>
                      </thead>
                      <tbody>
                        {rows.map((row) => (
                          <tr key={row.id}>
                            <th scope="row">
                              {[row.property, row.unit].filter(Boolean).join(" · ") || "See lease"}
                            </th>
                            <td data-label="Lease">
                              <Link to={`/leases/${row.leaseId}`}>View lease</Link>
                            </td>
                            <td data-label="Timing">{row.timing}</td>
                            <td data-label="Balance" className="ui-stacked-amount">
                              <Link
                                to={row.url}
                                id={`report-balance-${key}-${row.id}`}
                                data-restore-record-focus
                              >
                                {formatUsd(cents(row.amount))}
                              </Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </ResponsiveTable>
                )}
                {params.has(key) && (
                  <button type="button" onClick={() => changePage(key)}>
                    First {name.toLowerCase()} page
                  </button>
                )}
                {query.data.nextCursor && (
                  <button
                    type="button"
                    onClick={() => changePage(key, query.data.nextCursor ?? undefined)}
                  >
                    Next {name.toLowerCase()} page
                  </button>
                )}
              </>
            )
          )}
        </section>
      ))}
    </>
  );
}
