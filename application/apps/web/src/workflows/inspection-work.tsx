import { useSearchParams } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate } from "../shared/presentation";
import { workflowUrl } from "./command";
import { readResult } from "./reads";

export function InspectionWork({
  propertyId,
  spaceId,
  expanded = false,
}: {
  propertyId?: string;
  spaceId?: string;
  expanded?: boolean;
}) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const pages = expanded ? params.getAll("inspectionPage") : [];
  const cursor = pages.at(-1);
  function setPages(pages: string[]) {
    const next = new URLSearchParams(params);
    next.delete("inspectionPage");
    for (const page of pages) next.append("inspectionPage", page);
    setParams(next, { preventScrollReset: true });
  }
  const result = useQuery({
    queryKey: scope.key("inspection-work", propertyId, spaceId, cursor, expanded),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/inspection-work", {
          signal,
          params: { query: { propertyId, spaceId, cursor, limit: expanded ? 20 : 3 } },
        }),
      ),
  });
  if (!expanded && !result.isError && !result.data?.items.length) return null;
  const viewAll = new URLSearchParams({ inspectionWork: "yes" });
  if (propertyId) viewAll.set("propertyId", propertyId);
  if (spaceId) viewAll.set("spaceId", spaceId);

  return (
    <section aria-label="Inspection work" className="record-detail-panel">
      {expanded && <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>}
      {expanded ? <h2>Inspection work</h2> : <h3>Inspection work</h3>}
      {expanded && result.isPending && <p role="status">Checking inspections…</p>}
      {result.isError && (
        <p role="alert">
          Inspection work is unavailable.{" "}
          <button type="button" onClick={() => void result.refetch()}>
            Retry
          </button>
          {pages.length > 0 && (
            <button type="button" onClick={() => setPages([])}>
              First page
            </button>
          )}
        </p>
      )}
      {expanded && result.data?.items.length === 0 && <p>No inspections need attention.</p>}
      {!!result.data?.items.length && (
        <ul className="rent-payment-rows">
          {result.data.items.map((item) => {
            const type = item.kind === "pre_move_in" ? "move-in" : "move-out";
            const href = item.reportId
              ? `/inspections/${item.reportId}`
              : item.kind === "comparison"
                ? scope.canWrite
                  ? workflowUrl("inspection.comparison.review", item.leaseId)
                  : `/leases/${item.leaseId}/inspections#condition-reports`
                : scope.canWrite
                  ? `${workflowUrl("inspection.report.create", item.leaseId)}&reportKind=${item.kind}`
                  : `/leases/${item.leaseId}/inspections#condition-reports`;
            return (
              <li className="record-title-line" key={item.key}>
                <strong>
                  {item.propertyName} · {item.rentalName}
                </strong>
                <Link to={href}>
                  {item.action === "review"
                    ? "Review condition comparison"
                    : item.action === "correct"
                      ? `Continue ${type} correction`
                      : item.action === "await_move_out"
                        ? "Review draft awaiting actual move-out"
                        : item.action === "continue"
                          ? `Continue ${type} inspection`
                          : scope.canWrite
                            ? `Start ${type} inspection`
                            : `Review ${type} inspection status`}
                </Link>
                {item.date && <time dateTime={item.date}>{formatDate(item.date)}</time>}
              </li>
            );
          })}
        </ul>
      )}
      {!expanded && !!result.data?.nextCursor && (
        <Link to={`/leasing?${viewAll}`}>View all inspection work</Link>
      )}
      {expanded && (
        <div className="form-actions">
          {pages.length > 0 && (
            <button type="button" onClick={() => setPages(pages.slice(0, -1))}>
              Previous inspection page
            </button>
          )}
          {result.data?.nextCursor && (
            <button type="button" onClick={() => setPages([...pages, result.data.nextCursor!])}>
              Next inspection page
            </button>
          )}
        </div>
      )}
    </section>
  );
}
