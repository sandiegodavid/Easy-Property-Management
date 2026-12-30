import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useCapability } from "../app/capabilities";
import { readResult } from "./reads";
import { ReadableFacts } from "./readable-facts";
import { EvidenceItem, evidenceStates } from "./evidence-item";
import { workflowUrl } from "./command";
import { workUrl } from "./work-links";
import { SourceWorkflowLink } from "../shared/home-navigation";
import { formatHomeTime, formatHomeTemporal } from "../shared/home-time";

function workDuration(seconds: number) {
  const units = [
    [86400, "day"],
    [3600, "hour"],
    [60, "minute"],
    [1, "second"],
  ] as const;
  let remaining = Math.floor(Math.abs(seconds));
  const parts: string[] = [];
  for (const [size, name] of units) {
    const count = Math.floor(remaining / size);
    if (count) parts.push(`${count} ${name}${count === 1 ? "" : "s"}`);
    remaining %= size;
  }
  const duration = parts.join(" ") || "0 seconds";
  return seconds < 0 ? `${duration} before assignment` : duration;
}

export function journalProblem(values: Record<string, unknown>, terminal: boolean) {
  const correction = values.entryKind === "correction";
  const kind = correction ? values.correctedEntryKind : values.entryKind;
  if (terminal && values.historicalEntryConfirmed !== true)
    return "Confirm that this entry records past work on a closed issue.";
  if (values.sourceKind === "provider_report" && !values.assignmentId)
    return "Select the assignment for the provider who reported the work.";
  if (correction && (!values.correctsEntryId || !scalar(values.correctionReason, "").trim()))
    return "Select the entry you’re correcting and give a reason.";
  if (kind === "work_completed") {
    if (!values.outcomeStatus || !scalar(values.outcomeSummary, "").trim())
      return "Choose a work outcome and summarize what was done.";
    if (
      typeof values.operatorVerified !== "boolean" ||
      typeof values.followUpRequired !== "boolean"
    )
      return "Indicate whether you verified the work and whether it needs follow-up.";
  } else if (
    ["outcomeStatus", "outcomeSummary", "operatorVerified", "followUpRequired"].some(
      (key) => values[key] !== undefined && values[key] !== null,
    )
  )
    return "Outcome fields apply only to completed work.";
  return undefined;
}

export function JournalCommandContext({
  values,
  terminal,
}: {
  values: Record<string, unknown>;
  terminal: boolean;
}) {
  const problem = journalProblem(values, terminal);
  const correcting = values.entryKind === "correction";
  if (!problem && !correcting) return null;
  return (
    <section aria-label="Work journal guidance">
      {correcting && (
        <p>Enter the full corrected account. The original entry stays in the journal history.</p>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

export function WorkJournal({
  id,
  provider = false,
  addUrl,
}: {
  id: string;
  provider?: boolean;
  addUrl?: string;
}) {
  const { scope } = useWorkspace();
  const canWritePortfolio = useCapability("portfolio.write");
  const canWriteFiles = useCapability("files.write");
  const canWrite = scope.workspaceCanWrite && canWritePortfolio;
  const canUpload = scope.workspaceCanWrite && canWriteFiles;
  const [localCursor, setLocalCursor] = useState<string>();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const cursor = provider ? (params.get("workHistoryCursor") ?? undefined) : localCursor;
  function setCursor(value?: string) {
    if (!provider) {
      setLocalCursor(value);
      return;
    }
    const next = new URLSearchParams(params);
    if (value) next.set("workHistoryCursor", value);
    else next.delete("workHistoryCursor");
    setParams(next, { replace: true, preventScrollReset: true, state: location.state as unknown });
  }
  const result = useQuery({
    queryKey: scope.key("work-journal", provider, id, cursor),
    queryFn: async ({ signal }) =>
      readResult(
        provider
          ? await api.GET("/api/maintenance-work-journal", {
              signal,
              params: { query: { providerPartyId: id, pageSize: 20, cursor } },
            })
          : await api.GET("/api/maintenance-issues/{issue_id}/work-journal", {
              signal,
              params: { path: { issue_id: id }, query: { pageSize: 20, cursor } },
            }),
      ),
  });
  const cursorQuery = cursor ? `&journalCursor=${encodeURIComponent(cursor)}` : "";
  const Heading = provider ? "h4" : "h3";
  const EntryHeading = provider ? "h5" : "h4";
  return (
    <section aria-label={provider ? "Maintenance jobs" : "Work journal"}>
      <div className="record-detail-heading">
        <Heading>{provider ? "Maintenance jobs" : "Work journal"}</Heading>
        {addUrl && canWrite && (
          <Link className="button-link" to={addUrl}>
            Add work entry
          </Link>
        )}
      </div>
      {result.isPending && <p role="status">Loading work journal…</p>}
      {result.error && (
        <p role="alert">
          Work journal is unavailable.{" "}
          <button
            type="button"
            onClick={() => {
              if (cursor) setCursor(undefined);
              else void result.refetch();
            }}
          >
            Retry work journal
          </button>
        </p>
      )}
      {result.data?.items.length === 0 && <p>No work entries on this page.</p>}
      <ol className="work-journal-timeline">
        {result.data?.items.map((item) => (
          <li key={item.id}>
            <article>
              <time dateTime={item.occurredAtUtc}>
                {formatHomeTemporal({ at: item.occurredAtUtc, timeZone: item.occurredTimezone })}
              </time>
              <header className="child-record-heading">
                <EntryHeading>{item.summary}</EntryHeading>
                <span className="record-pill">
                  {item.isEffective ? "Current record" : "Superseded"}
                </span>
              </header>
              <ReadableFacts
                value={{
                  ...item,
                  recordedAtUtc: formatHomeTime(item.recordedAtUtc),
                  recordedAssignmentToWorkStartSeconds:
                    item.recordedAssignmentToWorkStartSeconds == null
                      ? null
                      : workDuration(item.recordedAssignmentToWorkStartSeconds),
                }}
                fields={[
                  "effectiveKind",
                  "sourceKind",
                  "assignmentId",
                  "providerDisplayNameSnapshot",
                  "occurredTimezone",
                  "recordedAtUtc",
                  "detail",
                  "outcomeStatus",
                  "outcomeSummary",
                  "followUpRequired",
                  "operatorVerified",
                  "correctsEntryId",
                  "correctionReason",
                  "assignedAt",
                  "quotedEarliestWorkStartOn",
                  "quotedEstimatedWorkFinishOn",
                  "recordedAssignmentToWorkStartSeconds",
                ].filter(
                  (field) =>
                    !field.endsWith("Id") &&
                    field !== "occurredTimezone" &&
                    record(item)[field] != null,
                )}
              />
              {!item.isEffective && (
                <p>Superseded factual entry; retained for context, not current completion.</p>
              )}
              {provider ? (
                <SourceWorkflowLink
                  id={`provider-journal-${item.id}`}
                  data-restore-record-focus
                  to={workUrl("issue", item.issueId)}
                >
                  Review owning issue: {item.issueSummary}
                </SourceWorkflowLink>
              ) : (
                <>
                  {item.files
                    .filter((file) => !file.archivedAt)
                    .map((file) => {
                      const { storageState, integrityState, isAvailable } = evidenceStates(file);
                      return (
                        <EvidenceItem
                          key={file.id}
                          name={file.originalName}
                          state={storageState}
                          integrityState={integrityState}
                        >
                          <Link to={`/money?file=${file.fileId}`}>
                            Review evidence metadata: {file.originalName}
                          </Link>
                          {!isAvailable && " · Content unavailable; opening disabled"}
                          {canUpload && (
                            <>
                              {" "}
                              <Link
                                to={`/maintenance?workflow=file.link.archive&target=${file.id}&issueId=${id}${cursorQuery}`}
                              >
                                Archive evidence association
                              </Link>
                            </>
                          )}
                        </EvidenceItem>
                      );
                    })}
                  {item.isEffective && (canWrite || canUpload) && (
                    <p>
                      {canWrite && (
                        <Link
                          to={`${workflowUrl("maintenance.journal.record", id)}&correctsEntryId=${item.id}${cursorQuery}`}
                        >
                          Correct work entry: {item.summary}
                        </Link>
                      )}
                      {canWrite && canUpload && " · "}
                      {canUpload && (
                        <Link
                          state={{ returnTo: workUrl("issue", id) }}
                          to={`${workflowUrl("file.upload")}&entityType=maintenance_work_journal_entry&entityId=${item.id}`}
                        >
                          Attach work evidence
                        </Link>
                      )}
                    </p>
                  )}
                </>
              )}
            </article>
          </li>
        ))}
      </ol>
      {result.data?.nextCursor && (
        <button onClick={() => setCursor(result.data.nextCursor!)}>Older work entries</button>
      )}
      {cursor && <button onClick={() => setCursor(undefined)}>First work page</button>}
    </section>
  );
}
