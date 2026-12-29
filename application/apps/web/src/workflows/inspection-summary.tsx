import { useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate } from "../shared/presentation";
import { workflowUrl } from "./command";
import { label } from "./fields";

function enumLabel(value: string) {
  return label(value.replaceAll("_", " "));
}
import { fetchOptionalLeaseDeposit, readResult } from "./reads";
import { InspectionLeaseBanner } from "./inspection-fields";
import { InspectionPhoto } from "./inspection-evidence";
import type { InspectionReport, InspectionComparison } from "./inspection-review";

export function InspectionHandoff({
  leaseId,
  id,
  kind,
}: {
  leaseId: string;
  id: string;
  kind: "inspection_observation" | "inspection_comparison";
}) {
  const { scope } = useWorkspace();
  const account = useQuery({
    queryKey: scope.key("inspection-deposit-handoff", leaseId),
    enabled: scope.canWrite,
    retry: false,
    queryFn: ({ signal }) => fetchOptionalLeaseDeposit(leaseId, signal),
  });
  const settlementId = account.data?.settlementId;
  const settlement = useQuery({
    queryKey: scope.key("inspection-deposit-settlement", settlementId),
    enabled: scope.canWrite && !!settlementId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposit-settlements/{settlement_id}", {
          signal,
          params: { path: { settlement_id: settlementId! } },
        }),
      ),
  });
  if (!scope.canWrite) return null;
  if (account.isError || settlement.isError)
    return (
      <span role="status">
        Deposit eligibility is unavailable.{" "}
        <button
          type="button"
          onClick={() => void (account.isError ? account.refetch() : settlement.refetch())}
        >
          Retry
        </button>
      </span>
    );
  if (account.isPending || (settlementId && settlement.isPending))
    return <span role="status">Checking deposit…</span>;
  const evidence = new URLSearchParams({ sourceKind: kind, sourceId: id });
  if (settlementId)
    return (
      <Link to={`/money?record=settlement&id=${settlementId}&${evidence}`}>
        {settlement.data?.status === "draft"
          ? "Review as deposit evidence"
          : "View deposit settlement"}
      </Link>
    );
  return (
    <Link
      to={
        account.data
          ? `${workflowUrl("finance.deposit_settlement.create", account.data.id)}&${evidence}`
          : `/money?workflow=finance.deposit_settlement.create_for_lease&leaseId=${leaseId}&${evidence}`
      }
    >
      Prepare settlement with this evidence
    </Link>
  );
}

function printInspection(sheet: HTMLElement | null) {
  if (!sheet) return;
  sheet.dataset.inspectionPrintTarget = "true";
  function clear() {
    if (sheet) delete sheet.dataset.inspectionPrintTarget;
  }
  window.addEventListener("afterprint", clear, { once: true });
  try {
    window.print();
  } catch (error) {
    window.removeEventListener("afterprint", clear);
    clear();
    throw error;
  }
}

export function InspectionPrint({
  report,
  participants,
}: {
  report: InspectionReport;
  participants?: Map<string, { name?: string; role: string }>;
}) {
  const [photos, setPhotos] = useState(false);
  const [notes, setNotes] = useState(false);
  const sheet = useRef<HTMLElement>(null);
  return (
    <details className="record-detail-section">
      <summary>Printable inspection</summary>
      <label>
        <input
          type="checkbox"
          checked={photos}
          onChange={(event) => setPhotos(event.target.checked)}
        />{" "}
        Include photo previews
      </label>
      <label>
        <input
          type="checkbox"
          checked={notes}
          onChange={(event) => setNotes(event.target.checked)}
        />{" "}
        Include report and observation notes
      </label>
      <section ref={sheet} className="deposit-print-sheet" aria-label="Inspection print preview">
        <h3>{report.reportKind === "pre_move_in" ? "Move-in" : "Move-out"} inspection</h3>
        <p>
          {formatDate(report.walkthroughOn)} · {enumLabel(report.status)} · Conducted by{" "}
          {report.conductedBy}
        </p>
        {report.supersedesReportId && (
          <p>
            Corrected version
            {notes && report.correctionReason ? ` · ${report.correctionReason}` : ""}
          </p>
        )}
        <InspectionLeaseBanner leaseId={report.leaseId} />
        {notes && report.generalNotes && <p>{report.generalNotes}</p>}
        {report.areas.map((area) => (
          <section key={area.id}>
            <h4>{area.displayName}</h4>
            {area.observations.map((item) => (
              <div key={item.id} className="inspection-print-item">
                <strong>{item.itemName}</strong> · {enumLabel(item.conditionState)}
                {item.cleanlinessState && ` · ${enumLabel(item.cleanlinessState)}`}
                {notes && item.notes && <p>{item.notes}</p>}
                <ul>
                  {[...item.files, ...item.priorFiles].map((file) => (
                    <li key={file.id}>
                      {file.originalName}
                      {item.priorFiles.includes(file) && " · From the original report"}
                      {!file.available && " · Unavailable"}
                      {photos && <InspectionPhoto file={file} print />}
                    </li>
                  ))}
                </ul>
              </div>
            ))}
          </section>
        ))}
        <h4>Acknowledgments</h4>
        {report.acknowledgments.length ? (
          <ul>
            {report.acknowledgments.map((item) => (
              <li key={item.id}>
                {participants?.get(item.leaseParticipantId)?.name ?? "Participant name unavailable"}{" "}
                · {enumLabel(item.status)}
              </li>
            ))}
          </ul>
        ) : (
          <p>No acknowledgments recorded.</p>
        )}
      </section>
      <button type="button" onClick={() => printInspection(sheet.current)}>
        Print inspection
      </button>
    </details>
  );
}

type ComparisonRow = InspectionComparison["comparisons"][number];

function comparisonObservation(report: InspectionReport | null, id: string | null) {
  for (const area of report?.areas ?? []) {
    const item = area.observations.find((item) => item.id === id);
    if (item) return { title: `${area.displayName} · ${item.itemName}`, item };
  }
  return { title: id ? "Earlier observation" : "No observation selected", item: null };
}

export function InspectionComparisonPanel({
  leaseId,
  hasPair,
}: {
  leaseId: string;
  hasPair: boolean;
}) {
  const { scope } = useWorkspace();
  const [photos, setPhotos] = useState(false);
  const [notes, setNotes] = useState(false);
  const sheet = useRef<HTMLElement>(null);
  const query = useQuery({
    queryKey: scope.key("inspection-comparison-summary", leaseId),
    enabled: hasPair,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/condition-comparison", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const item = query.data;
  const history = item?.previousComparisons ?? [];
  function observationCell(
    report: InspectionReport | null,
    id: string | null,
    print: boolean,
    label: string,
  ) {
    const { title, item: observation } = comparisonObservation(report, id);
    return (
      <td data-label={label}>
        <strong>{title}</strong>
        {observation && (
          <p>
            {enumLabel(observation.conditionState)}
            {observation.cleanlinessState && ` · ${enumLabel(observation.cleanlinessState)}`}
          </p>
        )}
        {print && notes && observation?.notes && <p>{observation.notes}</p>}
        {print && !!observation?.files.length && (
          <ul>
            {observation.files.map((file) => (
              <li key={file.id}>
                {file.originalName}
                {!file.available && " · Unavailable"}
                {photos && <InspectionPhoto file={file} print />}
              </li>
            ))}
          </ul>
        )}
      </td>
    );
  }
  function table(rows: ComparisonRow[], print = false) {
    const content = (
      <table className="receipt-allocation-table">
        <thead>
          <tr>
            <th scope="col">Move-in observation</th>
            <th scope="col">Move-out observation</th>
            <th scope="col">Result</th>
            {!print && scope.canWrite && <th scope="col">Follow-up</th>}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              {observationCell(
                item?.preReport ?? null,
                row.preObservationId,
                print,
                "Move-in observation",
              )}
              {observationCell(
                item?.postReport ?? null,
                row.postObservationId,
                print,
                "Move-out observation",
              )}
              <td data-label="Result">
                {enumLabel(row.comparisonState)}
                {(!print || notes) && row.operatorNotes && <p>{row.operatorNotes}</p>}
              </td>
              {!print && scope.canWrite && (
                <td data-label="Follow-up">
                  <InspectionHandoff leaseId={leaseId} id={row.id} kind="inspection_comparison" />
                </td>
              )}
            </tr>
          ))}
        </tbody>
      </table>
    );
    if (print) return content;
    return (
      <ResponsiveTable
        label="Condition comparison table"
        stickyFirstColumn
        stackOnMobile
        className="receipt-allocation-scroll"
      >
        {content}
      </ResponsiveTable>
    );
  }

  return (
    <section className="record-detail-panel" aria-label="Condition comparison">
      <h4>Condition comparison</h4>
      {!hasPair && <p>Finalize the move-in and move-out reports before comparing them.</p>}
      {hasPair && query.isPending && <p role="status">Checking comparison…</p>}
      {query.error && (
        <p role="alert">
          Comparison is unavailable.{" "}
          <button type="button" onClick={() => void query.refetch()}>
            Retry
          </button>
        </p>
      )}
      {item && (
        <>
          <p className="record-pill">
            {item.requiresFreshReview
              ? "Reports changed"
              : item.reviewed
                ? "Reviewed"
                : "Ready to compare"}
          </p>
          <p>
            {item.preReport && (
              <Link to={`/inspections/${item.preReport.id}`}>
                Move-in · {formatDate(item.preReport.walkthroughOn)}
              </Link>
            )}{" "}
            {item.postReport && (
              <Link to={`/inspections/${item.postReport.id}`}>
                Move-out · {formatDate(item.postReport.walkthroughOn)}
              </Link>
            )}
          </p>
          {scope.canWrite && (
            <Link className="button-link" to={workflowUrl("inspection.comparison.review", leaseId)}>
              Review condition comparison
            </Link>
          )}
          {item.comparisons.length > 0 && (
            <>
              {table(item.comparisons)}
              <details>
                <summary>Printable comparison</summary>
                <label>
                  <input
                    type="checkbox"
                    checked={photos}
                    onChange={(event) => setPhotos(event.target.checked)}
                  />{" "}
                  Include photo previews
                </label>
                <label>
                  <input
                    type="checkbox"
                    checked={notes}
                    onChange={(event) => setNotes(event.target.checked)}
                  />{" "}
                  Include observation and comparison notes
                </label>
                <section
                  ref={sheet}
                  className="deposit-print-sheet"
                  aria-label="Comparison print preview"
                >
                  <h3>Condition comparison</h3>
                  <InspectionLeaseBanner leaseId={leaseId} />
                  <p>
                    Move-in {formatDate(item.preReport?.walkthroughOn ?? "")} · Move-out{" "}
                    {formatDate(item.postReport?.walkthroughOn ?? "")}
                  </p>
                  {table(item.comparisons, true)}
                </section>
                <button type="button" onClick={() => printInspection(sheet.current)}>
                  Print comparison
                </button>
              </details>
            </>
          )}
          {history.length > 0 && (
            <details>
              <summary>Earlier comparison reviews</summary>
              <ul>
                {history.map((row) => {
                  const pre =
                    item.historicalReports.find((report) => report.id === row.preReportId) ?? null;
                  const post =
                    item.historicalReports.find((report) => report.id === row.postReportId) ?? null;
                  return (
                    <li key={row.id}>
                      <details>
                        <summary>
                          {formatDate(row.createdAt.slice(0, 10))} ·{" "}
                          {comparisonObservation(pre, row.preObservationId).title} /{" "}
                          {comparisonObservation(post, row.postObservationId).title}
                        </summary>
                        <p>{enumLabel(row.comparisonState)}</p>
                        {row.operatorNotes && <p>{row.operatorNotes}</p>}
                        <p>
                          <Link to={`/inspections/${row.preReportId}`}>
                            Move-in report · {formatDate(pre?.walkthroughOn ?? "")}
                          </Link>
                        </p>
                        <p>
                          <Link to={`/inspections/${row.postReportId}`}>
                            Move-out report · {formatDate(post?.walkthroughOn ?? "")}
                          </Link>
                        </p>
                      </details>
                    </li>
                  );
                })}
              </ul>
            </details>
          )}
        </>
      )}
    </section>
  );
}
