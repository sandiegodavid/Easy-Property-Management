import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { hostedMode } from "./hosted-session-state";
import { useWorkspace } from "./workspace-gate";
import { normalizeApiError } from "../shared/mutations";

type IntegrityReport = components["schemas"]["WorkspaceIntegrityResponse"];
type SuggestedAction = components["schemas"]["IntegrityActionResponse"];

function actionKey(moduleKey: string, action: SuggestedAction): string {
  return `${moduleKey}:${action.actionId}:${action.targetId}:${action.expectedTargetRevision}`;
}

export function LocalWorkspaceIntegrity() {
  const { bootstrap, scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [report, setReport] = useState<IntegrityReport | null>(null);
  const [busy, setBusy] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [passphrase, setPassphrase] = useState("");
  const [backupRef, setBackupRef] = useState("");
  const [selectedKey, setSelectedKey] = useState<string | null>(null);
  const [approvalReason, setApprovalReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [idempotencyKey, setIdempotencyKey] = useState<string>(() => crypto.randomUUID());

  const hasDegraded = (bootstrap.degradedModules?.length ?? 0) > 0;

  useEffect(() => {
    if (hostedMode() || !hasDegraded) return;
    let active = true;
    void api.GET("/api/workspace/integrity").then((result) => {
      if (!active) return;
      if (result.data) {
        setReport(result.data);
      } else {
        setErrorMessage(normalizeApiError(result.response.status, result.error).message);
      }
    });
    return () => {
      active = false;
    };
  }, [hasDegraded]);

  if (hostedMode()) return null;

  async function runCheck() {
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const result = await api.POST("/api/workspace/integrity/check");
      if (!result.data) {
        setErrorMessage(normalizeApiError(result.response.status, result.error).message);
        return;
      }
      setReport(result.data);
      setStatusMessage(
        result.data.degradedModules.length === 0
          ? "Workspace consistency check passed; all modules are healthy."
          : `Consistency check found ${result.data.degradedModules.length} degraded module(s).`,
      );
      await queryClient.invalidateQueries({ queryKey: ["operator-bootstrap"] });
    } finally {
      setBusy(false);
    }
  }

  async function capturePreFixBackup() {
    if (passphrase.length < 12) {
      setErrorMessage("Enter a backup passphrase of at least 12 characters.");
      return;
    }
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const result = await api.POST("/api/workspace/integrity/backup", {
        body: { passphrase },
      });
      if (!result.data) {
        setErrorMessage(normalizeApiError(result.response.status, result.error).message);
        return;
      }
      setBackupRef(result.data.archivePath);
      setPassphrase("");
      setStatusMessage(`Verified pre-fix backup created: ${result.data.archivePath}`);
    } finally {
      setBusy(false);
    }
  }

  function selectAction(key: string) {
    setSelectedKey(key);
    setConfirmed(false);
    setApprovalReason("");
    setIdempotencyKey(crypto.randomUUID());
    setErrorMessage("");
  }

  async function applyRepair(action: SuggestedAction) {
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const result = await api.POST("/api/workspace/integrity/remediate", {
        body: {
          actionId: action.actionId,
          targetId: action.targetId,
          expectedTargetRevision: action.expectedTargetRevision,
          expectedFindingDigest: action.findingDigest,
          approvalReason: approvalReason.trim(),
          preRemediationBackupRef: backupRef.trim(),
          idempotencyKey,
        },
      });
      if (!result.data) {
        setErrorMessage(normalizeApiError(result.response.status, result.error).message);
        return;
      }
      setReport({
        status: result.data.remainingDegradedModules.length > 0 ? "degraded" : "ok",
        degradedModules: result.data.remainingDegradedModules,
      });
      setSelectedKey(null);
      setConfirmed(false);
      setApprovalReason("");
      setStatusMessage(
        result.data.recheckCleared
          ? `Repair applied (${action.actionId}). Affected module restored to Healthy.`
          : `Repair applied (${action.actionId}). Remaining findings still need review.`,
      );
      await queryClient.invalidateQueries({ queryKey: ["operator-bootstrap"] });
    } finally {
      setBusy(false);
    }
  }

  const degradedModules = report?.degradedModules ?? [];

  return (
    <fieldset className="settings-card" data-testid="local-workspace-integrity">
      <legend>Data &amp; Backup · Workspace consistency</legend>
      <p className="ui-muted">
        Check local workspace data consistency and apply allowlisted deterministic repairs only
        after capturing a verified pre-fix backup.
      </p>
      <div className="settings-card-actions">
        <button type="button" disabled={busy} onClick={() => void runCheck()}>
          {busy ? "Checking…" : "Check workspace consistency"}
        </button>
      </div>
      {statusMessage && <p role="status">{statusMessage}</p>}
      {errorMessage && <p role="alert">{errorMessage}</p>}

      {degradedModules.length > 0 && (
        <div>
          <section aria-label="Step 1: Verified pre-fix backup">
            <h3>Step 1: Verified pre-fix backup</h3>
            <p className="ui-muted">
              Create a fresh encrypted backup of this workspace before applying a repair, or provide
              the path/file name of an existing verified backup created by this workspace.
            </p>
            <div className="settings-field-row">
              <label htmlFor="local-integrity-passphrase">Backup passphrase (12+ characters)</label>
              <input
                id="local-integrity-passphrase"
                type="password"
                autoComplete="new-password"
                value={passphrase}
                disabled={busy || !scope.canWrite}
                onChange={(event) => setPassphrase(event.target.value)}
              />
              <button
                type="button"
                disabled={busy || !scope.canWrite || passphrase.length < 12}
                onClick={() => void capturePreFixBackup()}
              >
                Create pre-fix backup
              </button>
            </div>
            <div className="settings-field-row">
              <label htmlFor="local-integrity-backup-ref">Verified backup path or file name</label>
              <input
                id="local-integrity-backup-ref"
                type="text"
                value={backupRef}
                disabled={busy}
                onChange={(event) => setBackupRef(event.target.value)}
                placeholder="/absolute/path/to/archive.epm-backup"
              />
            </div>
          </section>

          <section aria-label="Step 2: Review findings and apply repair">
            <h3>Step 2: Review findings and apply repair</h3>
            {degradedModules.map((mod) => (
              <div key={mod.module} data-testid={`local-degraded-module-${mod.module}`}>
                <p>
                  <strong>{mod.label}</strong> ({mod.accessMode}) · Reference:{" "}
                  <code>{mod.supportReference}</code>
                </p>
                <p className="ui-muted">{mod.safeSummary}</p>
                {mod.findings.length > 0 && (
                  <ul>
                    {mod.findings.map((finding) => (
                      <li key={`${finding.code}:${finding.targetId}`}>
                        <code>{finding.code}</code> · {finding.targetKind}{" "}
                        <code>{finding.targetId}</code> (rev {finding.targetRevision ?? "n/a"})
                      </li>
                    ))}
                  </ul>
                )}
                {mod.suggestedActions.length === 0 ? (
                  <p className="ui-muted">
                    No automatic repair is registered for this finding. Capture a backup and inspect
                    with <code>python -m app.platform.diagnose_workspace</code>.
                  </p>
                ) : (
                  mod.suggestedActions.map((action) => {
                    const key = actionKey(mod.module, action);
                    const isSelected = selectedKey === key;
                    return (
                      <div key={key}>
                        <p>{action.summary}</p>
                        {!isSelected ? (
                          <button
                            type="button"
                            disabled={busy || !scope.canWrite}
                            onClick={() => selectAction(key)}
                          >
                            Review repair
                          </button>
                        ) : (
                          <div
                            role="region"
                            aria-label="Confirm workspace repair"
                            data-testid="local-repair-confirmation"
                          >
                            <p>
                              Action: <code>{action.actionId}</code> · Target:{" "}
                              <code>{action.targetId}</code> · Expected revision:{" "}
                              <code>{action.expectedTargetRevision}</code>
                            </p>
                            <div className="settings-field-row">
                              <label htmlFor={`repair-reason-${key}`}>
                                Approval reason (required)
                              </label>
                              <input
                                id={`repair-reason-${key}`}
                                type="text"
                                value={approvalReason}
                                disabled={busy}
                                onChange={(event) => setApprovalReason(event.target.value)}
                              />
                            </div>
                            <label>
                              <input
                                type="checkbox"
                                checked={confirmed}
                                disabled={busy}
                                onChange={(event) => setConfirmed(event.target.checked)}
                              />{" "}
                              I have verified a pre-fix backup and confirm applying{" "}
                              <code>{action.actionId}</code> to <code>{action.targetId}</code>.
                            </label>
                            <div className="settings-card-actions">
                              <button
                                type="button"
                                className="primary-action"
                                disabled={
                                  busy ||
                                  !scope.canWrite ||
                                  !confirmed ||
                                  !backupRef.trim() ||
                                  !approvalReason.trim()
                                }
                                onClick={() => void applyRepair(action)}
                              >
                                Apply repair
                              </button>
                              <button
                                type="button"
                                disabled={busy}
                                onClick={() => setSelectedKey(null)}
                              >
                                Cancel
                              </button>
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })
                )}
              </div>
            ))}
          </section>
        </div>
      )}
    </fieldset>
  );
}
