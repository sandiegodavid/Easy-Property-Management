import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { preferredHomeRefresh } from "../app/home-refresh";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "./home-navigation";
import { formatDate, formatUsd } from "./presentation";
import { readResult } from "../workflows/reads";

export function HomeDepositWork({
  propertyId,
  horizonDays,
}: {
  propertyId?: string;
  horizonDays: number;
}) {
  const { scope } = useWorkspace();
  const query = useQuery({
    queryKey: scope.key("home-deposit-work", propertyId, horizonDays),
    retry: false,
    refetchInterval: () => preferredHomeRefresh() * 60_000,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits", {
          signal,
          params: { query: { propertyId, attentionHorizonDays: horizonDays, pageSize: 3 } },
        }),
      ),
  });
  const filters = new URLSearchParams({
    tab: "deposits",
    attentionHorizonDays: String(horizonDays),
  });
  if (propertyId) filters.set("propertyId", propertyId);
  if (!query.isError && !query.data?.items.length) return null;
  return (
    <section aria-label="Deposit work" className="record-detail-panel home-deposit-work">
      <h3>Deposit work</h3>
      {query.isError ? (
        <div role="alert">
          <p>Deposit work is unavailable.</p>
          <button type="button" onClick={() => void query.refetch()}>
            Retry deposits
          </button>
        </div>
      ) : (
        <ul>
          {query.data?.items.map((item) => (
            <li key={item.id}>
              <Link
                to={
                  item.settlementId
                    ? `/money?record=settlement&id=${item.settlementId}`
                    : `/money?record=deposit&id=${item.id}`
                }
              >
                {item.propertyName} · {item.rentalName}
              </Link>
              <p className="ui-muted">
                {item.queueStage === "refund_due"
                  ? `Refund due ${formatUsd(item.queueAmount ?? "0.00")}`
                  : item.queueStage === "ready_to_complete"
                    ? "Ready to complete"
                    : item.queueStage === "needs_review"
                      ? "Needs review"
                      : item.queueReason === "prepare_settlement"
                        ? "Prepare settlement · No deadline recorded"
                        : "Review settlement"}
                {item.settlementDueOn && <> · Deadline {formatDate(item.settlementDueOn)}</>}
              </p>
            </li>
          ))}
        </ul>
      )}
      <Link to={`/money?${filters}`}>View deposit work queue</Link>
    </section>
  );
}
