import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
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
  const rent = useQuery({
    queryKey: scope.key("outstanding-rent", propertyId, rentCursor),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { propertyId, cursor: rentCursor, pageSize: 20, status: "open" } },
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

  return (
    <>
      <p>
        Current balances for {propertyId ? "the selected property" : "all properties"}, including
        archived records.
      </p>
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
              timing: `Due ${formatDate(row.dueOn)}${row.daysOverdue ? ` · ${row.daysOverdue} days overdue` : ""}`,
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
                  <div className="reporting-table-scroll" role="region" aria-labelledby={key}>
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
                            <td>
                              <Link to={`/leases/${row.leaseId}`}>View lease</Link>
                            </td>
                            <td>{row.timing}</td>
                            <td>
                              <Link to={row.url}>{formatUsd(cents(row.amount))}</Link>
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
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
