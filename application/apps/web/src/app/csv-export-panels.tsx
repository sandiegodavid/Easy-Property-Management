import { useEffect, useId, useRef, useState } from "react";
import type {
  ExportChallengeResponse,
  ExportDatasetOutcomeContract,
  ExportDisclosureOptionsBody,
  ExportOperationResponse,
} from "./csv-export-api";
import { markStepUpPending } from "./hosted-step-up";

export const PENDING_EXPORT_STATES = new Set(["queued", "generating", "validating", "canceling"]);
export const DELIVERABLE_EXPORT_STATES = new Set(["complete", "partial"]);

export function isPendingExportState(state: string): boolean {
  return PENDING_EXPORT_STATES.has(state);
}

export function isDeliverableExportState(state: string): boolean {
  return DELIVERABLE_EXPORT_STATES.has(state);
}

export function exportStageLabel(state: string, stage: string | null | undefined): string {
  if (state === "complete") return "Ready";
  if (state === "partial") return "Ready (partial)";
  if (state === "canceling") return "Canceling";
  if (state === "canceled") return "Canceled";
  if (state === "failed") return "Failed";
  if (state === "interrupted") return "Interrupted";
  if (stage === "validating" || state === "validating") return "Checking files";
  if (stage === "generating" || state === "generating") return "Preparing records";
  return "Queued";
}

export function formatByteSize(bytes: number | null | undefined): string {
  if (typeof bytes !== "number" || !Number.isFinite(bytes) || bytes < 0) return "Unavailable";
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

export function formatTimestampWithZone(value: number | string | null | undefined): string {
  if (value === null || value === undefined || value === "") return "Unavailable";
  const date = typeof value === "number" ? new Date(value) : new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  try {
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "medium",
      timeZoneName: "short",
    }).format(date);
  } catch {
    return date.toISOString();
  }
}

export function artifactAvailabilityLabel(op: ExportOperationResponse, nowMs: number): string {
  if (isPendingExportState(op.lifecycleState)) {
    return exportStageLabel(op.lifecycleState, op.stage);
  }
  if (op.artifactState === "available") {
    if (typeof op.expiresAt === "number" && nowMs >= op.expiresAt) {
      return "Expired";
    }
    if (typeof op.expiresAt === "number") {
      const remainingMin = Math.max(1, Math.ceil((op.expiresAt - nowMs) / 60_000));
      return `Available (${remainingMin} min left)`;
    }
    return "Available";
  }
  if (op.artifactState === "expired") return "Expired";
  if (op.artifactState === "deleted") return "Deleted";
  if (op.artifactState === "invalidated") return "Invalidated";
  if (op.artifactState === "unavailable") return "Unavailable";
  return "No file";
}

function formatDisclosuresSummary(d: ExportDisclosureOptionsBody): string {
  const active: string[] = [];
  if (d.includePrivateNotes) active.push("Private internal notes");
  if (d.includeProviderReferences) active.push("Provider references / reputation links");
  if (d.includeCommunicationContent) active.push("Communication bodies");
  if (d.includeUnsentDrafts) active.push("Unsent message drafts");
  return active.length > 0 ? active.join(", ") : "Standard records only (no sensitive options)";
}

function formatMoneyMetricLabel(key: string): string {
  return key.replace(/_/g, " ").replace(/\b\w/g, (char) => char.toUpperCase());
}

function buildPartialWarningCopy(
  op: ExportOperationResponse,
  datasetLabelByKey: ReadonlyMap<string, string>,
): string {
  const included = op.datasets
    .filter((d) => d.selectionOrigin === "selected" && d.outcomeStatus === "included")
    .map((d) => datasetLabelByKey.get(d.datasetKey) ?? d.datasetKey);
  const missing = op.datasets
    .filter(
      (d) =>
        d.selectionOrigin === "selected" &&
        (d.outcomeStatus === "failed" || d.outcomeStatus === "skipped"),
    )
    .map((d) => datasetLabelByKey.get(d.datasetKey) ?? d.datasetKey);
  const readyPart =
    included.length > 0 ? `${included.join(", ")} are ready.` : "Some selected records are ready.";
  const missingPart =
    missing.length > 0
      ? `${missing.join(", ")} could not be included.`
      : "One or more selected categories could not be included.";
  const moneyMissing = op.datasets.some(
    (d) =>
      d.datasetKey === "money/financial_activity" &&
      (d.outcomeStatus === "failed" || d.outcomeStatus === "skipped"),
  );
  const moneyNote = moneyMissing ? " No financial totals are available." : "";
  return `Your export is incomplete. ${readyPart} ${missingPart}${moneyNote} Retry failed categories for a new snapshot or export all selected records again.`;
}

export function ActiveExportProgressPanel({
  operation,
  canceling,
  onCancel,
}: {
  operation: ExportOperationResponse;
  canceling: boolean;
  onCancel: (operationId: string) => void;
}) {
  const stage = exportStageLabel(operation.lifecycleState, operation.stage);
  const isAlreadyCanceling = operation.lifecycleState === "canceling";
  return (
    <section
      className="settings-card csv-export-active-panel"
      aria-live="polite"
      data-testid="csv-export-progress-panel"
    >
      <h3>Export in progress</h3>
      <dl className="csv-export-meta-list">
        <dt>Stage</dt>
        <dd data-testid="csv-export-stage-label">
          <strong>{stage}</strong>
        </dd>
        <dt>Support reference</dt>
        <dd>
          <code>{operation.supportReference}</code>
        </dd>
        <dt>Selected record types</dt>
        <dd>{operation.selectedDatasetCount}</dd>
        {operation.includedDatasetCount > 0 && (
          <>
            <dt>Files prepared so far</dt>
            <dd>{operation.includedDatasetCount}</dd>
          </>
        )}
        <dt>Started</dt>
        <dd>{formatTimestampWithZone(operation.startedAt ?? operation.createdAt)}</dd>
      </dl>
      <p className="ui-muted">
        You can leave Settings or close this tab safely; your export will keep running and appear
        here when you return.
      </p>
      <div className="settings-card-actions">
        <button
          type="button"
          disabled={canceling || isAlreadyCanceling}
          data-testid="csv-export-cancel-btn"
          onClick={() => onCancel(operation.operationId)}
        >
          {canceling || isAlreadyCanceling ? "Canceling…" : "Cancel export"}
        </button>
      </div>
    </section>
  );
}

export function ExportResultInspectionPanel({
  operation,
  accessMode,
  datasetLabelByKey,
  nowMs,
  downloading,
  downloadStartedNote,
  downloadChallenge,
  verifiedDownloadGrant,
  focusHeadingToken,
  onDownload,
  onDownloadWithVerifiedGrant,
  onSubmitDownloadManualGrant,
  onRetryFailed,
  onExportEverythingAgain,
  onRequestDelete,
  onStartNew,
}: {
  operation: ExportOperationResponse;
  accessMode: "hosted" | "standalone";
  datasetLabelByKey: ReadonlyMap<string, string>;
  nowMs: number;
  downloading: boolean;
  downloadStartedNote: string | null;
  downloadChallenge: ExportChallengeResponse | null;
  verifiedDownloadGrant: string | null;
  focusHeadingToken: number;
  onDownload: (operation: ExportOperationResponse) => void;
  onDownloadWithVerifiedGrant: (operation: ExportOperationResponse, grant: string) => void;
  onSubmitDownloadManualGrant: (operation: ExportOperationResponse, grant: string) => void;
  onRetryFailed: (operation: ExportOperationResponse) => void;
  onExportEverythingAgain: (operation: ExportOperationResponse) => void;
  onRequestDelete: (operation: ExportOperationResponse) => void;
  onStartNew: () => void;
}) {
  const [manualDownloadGrant, setManualDownloadGrant] = useState("");
  const resultHeadingRef = useRef<HTMLHeadingElement>(null);
  const lastFocusTokenRef = useRef(focusHeadingToken);

  useEffect(() => {
    if (focusHeadingToken !== lastFocusTokenRef.current) {
      lastFocusTokenRef.current = focusHeadingToken;
      resultHeadingRef.current?.focus();
    }
  }, [focusHeadingToken]);

  const isAvailable =
    operation.artifactState === "available" &&
    (typeof operation.expiresAt !== "number" || nowMs < operation.expiresAt);
  const isPartial = operation.lifecycleState === "partial";
  const isDeliverable = isDeliverableExportState(operation.lifecycleState);
  const relevantDatasets = operation.datasets.filter((d) => d.selectionOrigin !== "excluded");
  const summary = operation.protectedSummary;
  const downloadReauthUrl = downloadChallenge
    ? (downloadChallenge.reauthUrl ??
      `/auth/start?recent_challenge=${encodeURIComponent(downloadChallenge.challengeId)}&return_to=${encodeURIComponent("/settings/data/export")}`)
    : null;

  return (
    <section className="settings-card" data-testid="csv-export-result-panel">
      <h3 ref={resultHeadingRef} tabIndex={-1} data-testid="csv-export-result-heading">
        Export result — {exportStageLabel(operation.lifecycleState, operation.stage)}
      </h3>

      {isPartial && (
        <div
          role="alert"
          className="settings-card csv-export-error"
          data-testid="csv-partial-warning"
        >
          <p>{buildPartialWarningCopy(operation, datasetLabelByKey)}</p>
        </div>
      )}

      {!isDeliverable && (
        <p role="status" data-testid="csv-terminal-notice">
          {operation.lifecycleState === "canceled"
            ? "This export was canceled before finishing. No archive was created."
            : operation.lifecycleState === "interrupted"
              ? "This export was interrupted before finishing. Start a new export to try again."
              : "This export could not be completed. Start a new export with the same or a smaller selection."}
          {operation.reasonCode ? ` (Reason: ${operation.reasonCode})` : ""}
        </p>
      )}

      {isDeliverable && !isAvailable && (
        <p role="status" data-testid="csv-unavailable-artifact-notice">
          {operation.artifactState === "deleted"
            ? "The server copy of this export has been deleted. Any copy you already saved to your computer is unaffected."
            : operation.artifactState === "expired" ||
                (typeof operation.expiresAt === "number" && nowMs >= operation.expiresAt)
              ? "This export archive has expired and can no longer be downloaded. Start a new export to generate a fresh snapshot."
              : "This export archive is no longer available on the server. Start a new export to generate a fresh snapshot."}
        </p>
      )}

      <dl className="csv-export-meta-list">
        <dt>Support reference</dt>
        <dd>
          <code>{operation.supportReference}</code>
        </dd>
        <dt>Snapshot time</dt>
        <dd>{formatTimestampWithZone(operation.snapshotAtUtc ?? operation.createdAt)}</dd>
        <dt>Included options</dt>
        <dd>{formatDisclosuresSummary(operation.disclosures)}</dd>
        <dt>Included / failed record types</dt>
        <dd>
          {operation.includedDatasetCount} included · {operation.failedDatasetCount} failed
          {typeof operation.totalRowCount === "number"
            ? ` · ${operation.totalRowCount.toLocaleString()} total rows`
            : ""}
        </dd>
        {isDeliverable && (
          <>
            <dt>Package size</dt>
            <dd>{formatByteSize(operation.packageBytes)}</dd>
            <dt>Availability</dt>
            <dd data-testid="csv-artifact-availability">
              {artifactAvailabilityLabel(operation, nowMs)}
              {isAvailable && typeof operation.expiresAt === "number"
                ? ` — expires ${formatTimestampWithZone(operation.expiresAt)}`
                : ""}
            </dd>
          </>
        )}
      </dl>

      {summary && summary.warnings.length > 0 && (
        <div role="status" className="csv-export-warnings" data-testid="csv-result-warnings">
          <h4>Warnings</h4>
          <ul>
            {summary.warnings.map((warning) => (
              <li key={warning}>{warning}</li>
            ))}
          </ul>
        </div>
      )}

      {isAvailable && summary?.financialSummary && (
        <section className="settings-card" data-testid="csv-money-summary">
          <h4>Reconciled Money summary</h4>
          <p className="ui-muted">
            Snapshot as of {formatTimestampWithZone(summary.financialSummary.asOfUtc)}
            {summary.financialSummary.dateCoverageStart && summary.financialSummary.dateCoverageEnd
              ? ` · Date coverage: ${summary.financialSummary.dateCoverageStart} to ${summary.financialSummary.dateCoverageEnd}`
              : ""}
          </p>
          <dl className="csv-export-meta-list">
            {Object.entries(summary.financialSummary.metrics).map(([key, val]) => (
              <div key={key} className="csv-export-metric-pair">
                <dt>{formatMoneyMetricLabel(key)}</dt>
                <dd>{val}</dd>
              </div>
            ))}
          </dl>
          {summary.financialSummary.caveats.length > 0 && (
            <ul className="ui-muted">
              {summary.financialSummary.caveats.map((caveat) => (
                <li key={caveat}>{caveat}</li>
              ))}
            </ul>
          )}
        </section>
      )}

      {relevantDatasets.length > 0 && (
        <div className="csv-export-review-group">
          <h4>Files in this export</h4>
          <table className="csv-export-table csv-export-responsive-table">
            <caption>Files included, skipped, or failed in this export</caption>
            <thead>
              <tr>
                <th scope="col">Record type</th>
                <th scope="col">Scope</th>
                <th scope="col">Outcome</th>
                <th scope="col">Rows</th>
              </tr>
            </thead>
            <tbody>
              {relevantDatasets.map((ds: ExportDatasetOutcomeContract) => (
                <tr key={ds.datasetKey}>
                  <td data-label="Record type">
                    <strong>{datasetLabelByKey.get(ds.datasetKey) ?? ds.datasetKey}</strong>{" "}
                    <span className="ui-muted">({ds.datasetKey})</span>
                    {ds.reasonCode && <div className="ui-muted">Reason: {ds.reasonCode}</div>}
                    {ds.dependencyReasonCode && (
                      <div className="ui-muted">Dependency: {ds.dependencyReasonCode}</div>
                    )}
                  </td>
                  <td data-label="Scope">
                    {ds.selectionOrigin === "selected" ? "Chosen" : "Required reference"}
                  </td>
                  <td data-label="Outcome">
                    {ds.outcomeStatus}
                    {ds.warningCount > 0 ? ` (${ds.warningCount} warning(s))` : ""}
                  </td>
                  <td data-label="Rows">
                    {typeof ds.rowCount === "number" ? ds.rowCount.toLocaleString() : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {downloadStartedNote && (
        <div role="status" className="csv-export-status-note" data-testid="csv-download-started">
          <p>{downloadStartedNote}</p>
        </div>
      )}

      <div className="settings-card-actions csv-export-toolbar">
        {isDeliverable && isAvailable && verifiedDownloadGrant && (
          <button
            type="button"
            className="primary-action"
            disabled={downloading}
            data-testid="csv-verified-download-btn"
            onClick={() => onDownloadWithVerifiedGrant(operation, verifiedDownloadGrant)}
          >
            {downloading
              ? "Starting download…"
              : isPartial
                ? "Verification complete — Download partial export"
                : "Verification complete — Download export ZIP"}
          </button>
        )}
        {isDeliverable && isAvailable && !verifiedDownloadGrant && (
          <button
            type="button"
            className="primary-action"
            disabled={downloading}
            data-testid="csv-download-btn"
            onClick={() => onDownload(operation)}
          >
            {downloading
              ? "Starting download…"
              : isPartial
                ? "Download partial export"
                : "Download export ZIP"}
          </button>
        )}
        {isPartial && (
          <>
            <button
              type="button"
              data-testid="csv-retry-failed-btn"
              onClick={() => onRetryFailed(operation)}
            >
              Retry failed categories
            </button>
            <button
              type="button"
              data-testid="csv-export-all-again-btn"
              onClick={() => onExportEverythingAgain(operation)}
            >
              Export everything again
            </button>
          </>
        )}
        {isDeliverable && isAvailable && (
          <button
            type="button"
            data-testid="csv-delete-server-copy-btn"
            onClick={() => onRequestDelete(operation)}
          >
            Delete server copy
          </button>
        )}
        {(!isDeliverable || !isAvailable) && (
          <button type="button" className="primary-action" onClick={onStartNew}>
            Start a new export
          </button>
        )}
      </div>

      {accessMode === "hosted" && downloadChallenge && downloadReauthUrl && isAvailable && (
        <div className="settings-card" data-testid="csv-download-step-up-panel">
          <h4>Fresh verification required to download</h4>
          <p>
            Your initial 5-minute download verification window has elapsed. Complete fresh
            verification to start downloading this export before it expires.
          </p>
          <div className="settings-card-actions">
            <button
              type="button"
              onClick={() => {
                markStepUpPending(downloadChallenge.challengeId);
                window.open(
                  downloadReauthUrl,
                  "epm-export-download-verify",
                  "width=560,height=720",
                );
              }}
            >
              Open download verification window
            </button>
            <a
              href={downloadReauthUrl}
              onClick={() => markStepUpPending(downloadChallenge.challengeId)}
            >
              Continue verification in this tab
            </a>
          </div>
          <div className="settings-field-row">
            <label htmlFor="csv-manual-download-grant">
              Download verification grant (manual fallback)
            </label>
            <input
              id="csv-manual-download-grant"
              name="recentDownloadAuthGrant"
              type="text"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              value={manualDownloadGrant}
              onChange={(event) => setManualDownloadGrant(event.target.value)}
            />
          </div>
          <div className="settings-card-actions">
            <button
              type="button"
              disabled={downloading || manualDownloadGrant.trim().length < 16}
              onClick={() => {
                onSubmitDownloadManualGrant(operation, manualDownloadGrant.trim());
                setManualDownloadGrant("");
              }}
            >
              Verify and download
            </button>
          </div>
        </div>
      )}
    </section>
  );
}

export function RecentExportsPanel({
  operations,
  selectedOperationId,
  nowMs,
  loading,
  onSelectOperation,
  onRefresh,
}: {
  operations: readonly ExportOperationResponse[];
  selectedOperationId: string | null;
  nowMs: number;
  loading: boolean;
  onSelectOperation: (operationId: string) => void;
  onRefresh: () => void;
}) {
  return (
    <section className="settings-card" data-testid="csv-recent-exports">
      <div className="csv-export-category-row">
        <h3>Recent exports</h3>
        <button type="button" disabled={loading} onClick={onRefresh}>
          {loading ? "Refreshing…" : "Refresh history"}
        </button>
      </div>
      <p className="ui-muted">
        Showing up to your last 10 exports initiated in this workspace, newest first. Financial
        totals and file contents are never retained in history.
      </p>
      {operations.length === 0 ? (
        <p className="ui-muted">No recent CSV exports yet.</p>
      ) : (
        <table className="csv-export-table csv-export-responsive-table">
          <caption>Your recent CSV exports</caption>
          <thead>
            <tr>
              <th scope="col">Status</th>
              <th scope="col">Date</th>
              <th scope="col">Selection</th>
              <th scope="col">Availability</th>
              <th scope="col">Reference</th>
              <th scope="col">Details</th>
            </tr>
          </thead>
          <tbody>
            {operations.map((op) => {
              const isCurrent = op.operationId === selectedOperationId;
              return (
                <tr key={op.operationId} aria-current={isCurrent ? "true" : undefined}>
                  <td data-label="Status">
                    <strong>{exportStageLabel(op.lifecycleState, op.stage)}</strong>
                  </td>
                  <td data-label="Date">
                    {formatTimestampWithZone(op.snapshotAtUtc ?? op.createdAt)}
                  </td>
                  <td data-label="Selection">
                    {op.selectedDatasetCount} selected
                    {op.includedDatasetCount > 0 ? ` · ${op.includedDatasetCount} included` : ""}
                    {op.failedDatasetCount > 0 ? ` · ${op.failedDatasetCount} failed` : ""}
                  </td>
                  <td data-label="Availability">{artifactAvailabilityLabel(op, nowMs)}</td>
                  <td data-label="Reference">
                    <code>{op.supportReference}</code>
                  </td>
                  <td data-label="Details">
                    <button
                      type="button"
                      onClick={() => onSelectOperation(op.operationId)}
                      aria-label={`Inspect export ${op.supportReference}`}
                    >
                      {isCurrent ? "Viewing" : "Inspect"}
                    </button>
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </section>
  );
}

export function DeleteServerCopyDialog({
  operation,
  deleting,
  onConfirmDelete,
  onDismiss,
}: {
  operation: ExportOperationResponse | null;
  deleting: boolean;
  onConfirmDelete: (operation: ExportOperationResponse) => void;
  onDismiss: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const keepButtonRef = useRef<HTMLButtonElement>(null);
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (operation && !dialog.open) {
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
      dialog.returnValue = "";
      dialog.showModal();
      keepButtonRef.current?.focus();
    } else if (!operation && dialog.open) {
      dialog.close("");
    }
  }, [operation]);

  return (
    <dialog
      ref={dialogRef}
      className="csv-export-dialog"
      aria-labelledby={titleId}
      data-testid="csv-delete-dialog"
      onClose={() => {
        const dialog = dialogRef.current;
        const choice = dialog?.returnValue ?? "";
        if (dialog) dialog.returnValue = "";
        if (choice === "delete" && operation) {
          previousFocusRef.current = null;
          onConfirmDelete(operation);
        } else {
          const returnTarget = previousFocusRef.current;
          previousFocusRef.current = null;
          onDismiss();
          window.setTimeout(() => returnTarget?.focus(), 0);
        }
      }}
    >
      <h3 id={titleId}>Delete server copy of this export?</h3>
      <p>
        This permanently removes the temporary encrypted archive from the server
        {operation ? ` (Reference: ${operation.supportReference})` : ""} and stops any active
        download. Any ZIP file you already saved to your computer will not be affected.
      </p>
      <form method="dialog" className="settings-card-actions">
        <button ref={keepButtonRef} type="submit" value="cancel" disabled={deleting}>
          Keep server copy
        </button>
        <button type="submit" value="delete" className="primary-action" disabled={deleting}>
          {deleting ? "Deleting…" : "Delete server copy"}
        </button>
      </form>
    </dialog>
  );
}
