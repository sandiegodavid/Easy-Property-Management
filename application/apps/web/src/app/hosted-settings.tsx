import { Link, useLocation } from "react-router-dom";
import type { components } from "@epm/contracts/hosted-usage";
import { useCallback, useEffect, useState, type FormEvent } from "react";
import { HostedRecovery } from "./hosted-recovery";
import { useCapability, useCurrentMember } from "./capabilities";
import { checkHostedResponse, hostedCsrfToken, managedHostedMode } from "./hosted-session-state";

type SectionFreshness = {
  state?: string;
  as_of?: number | null;
  source_revision?: string | null;
  error_code?: string | null;
};

type EvidenceIntegritySummary = {
  totalCount?: number;
  verifiedCount?: number;
  verificationPendingCount: number;
  missingCount: number;
  quarantinedCount: number;
  canRetryVerification?: boolean;
};

type VerifyEvidenceResponse = {
  processedCount: number;
  verifiedInRunCount: number;
  deferredCount: number;
  retryAfterSeconds?: number | null;
  complete: boolean;
  evidenceIntegrity?: EvidenceIntegritySummary | null;
  canExportWorkspace?: boolean;
};

type ProtectionData = {
  status: "protected" | "degraded";
  state?: "healthy" | "unchanged" | "overdue" | "unavailable" | "unknown" | null;
  last_verified_at?: number | null;
  point_age_ms?: number | null;
  proof_ref?: string | null;
};

type MaintenanceData = {
  message?: string | null;
  starts_at?: number | string | null;
  ends_at?: number | string | null;
};

type HostedSettingsPayload = {
  surface: string;
  scope?: { workspace_id: string };
  delivery_owner?: string;
  subscription: components["schemas"]["SubscriptionUsage"] | null;
  usage: {
    state: string;
    data: components["schemas"]["StorageUsage"] | null;
    freshness?: SectionFreshness | null;
  };
  protection: {
    state: string;
    data: ProtectionData | null;
    freshness?: SectionFreshness | null;
  };
  support_contact: string | null;
  maintenance: {
    state: string;
    data: MaintenanceData | null;
    freshness?: SectionFreshness | null;
  };

  evidenceIntegrity?: EvidenceIntegritySummary | null;
  canExportWorkspace?: boolean;
};

type LoadState =
  | { status: "loading" }
  | { status: "ready"; payload: HostedSettingsPayload }
  | { status: "error"; message: string };

function formatPlanName(plan: string): string {
  return plan.charAt(0).toUpperCase() + plan.slice(1);
}

function formatEpochMs(epochMs: number): string {
  return new Date(epochMs).toISOString();
}

function formatWindowBoundary(value: number | string | null | undefined): string | null {
  if (typeof value === "number" && Number.isFinite(value)) return formatEpochMs(value);
  if (typeof value === "string" && value.trim()) return value;
  return null;
}

function isMaintenanceInProgressRevision(sourceRevision: string | null | undefined): boolean {
  return (
    typeof sourceRevision === "string" && sourceRevision.startsWith("maintenance:in_progress:")
  );
}

function overageStage(plan: NonNullable<HostedSettingsPayload["subscription"]>) {
  const days =
    plan.overage_since && plan.measured_at ? (plan.measured_at - plan.overage_since) / 86400000 : 0;
  return days >= 30 ? "Admin review required" : days >= 7 ? "Reminder" : "Over plan limit";
}

function OverLimitNotice({ payload }: { payload: HostedSettingsPayload }) {
  const plan = payload.subscription;
  const [dismissed, setDismissed] = useState("");
  if (!plan?.overage || plan.measurement_state !== "known" || !plan.access_allowed) return null;
  const label = overageStage(plan);
  const key = [
    "unit-notice",
    payload.scope?.workspace_id,
    plan.policy_revision,
    plan.overage_since,
    label,
  ].join(":");
  if (dismissed === key) return null;
  try {
    if (sessionStorage.getItem(key)) return null;
  } catch {
    // Component state still supports dismissal without browser storage.
  }
  return (
    <aside role="status" className="hosted-maintenance-banner">
      <strong>{label}</strong> · {plan.overage} over the unit limit. You can keep working with
      existing rentals. <Link to="/properties?units=all">Manage units</Link>{" "}
      <button
        type="button"
        onClick={() => {
          setDismissed(key);
          try {
            sessionStorage.setItem(key, "1");
          } catch {
            // Keep this dismissal in memory.
          }
        }}
      >
        Dismiss
      </button>
    </aside>
  );
}

export function HostedMaintenanceBanner() {
  const { pathname } = useLocation();
  const [settings, setSettings] = useState<HostedSettingsPayload>();
  const hosted = managedHostedMode();
  const [notice, setNotice] = useState<{
    inProgress: boolean;
    message: string;
    windowLabel: string | null;
  } | null>(null);

  useEffect(() => {
    if (!hosted) return;
    let active = true;
    let controller: AbortController | null = null;
    const refresh = () => {
      if (!active || document.visibilityState === "hidden") return;
      controller?.abort();
      controller = new AbortController();
      fetchHostedSettings(controller.signal, "low")
        .then((payload) => {
          if (!active) return;
          setSettings(payload);
          if (payload.maintenance.state === "ready" && payload.maintenance.data?.message) {
            const start = formatWindowBoundary(payload.maintenance.data.starts_at);
            const end = formatWindowBoundary(payload.maintenance.data.ends_at);
            setNotice({
              inProgress: isMaintenanceInProgressRevision(
                payload.maintenance.freshness?.source_revision,
              ),
              message: payload.maintenance.data.message,
              windowLabel: start && end ? `${start} – ${end}` : null,
            });
          } else {
            setNotice(null);
          }
        })
        .catch(() => {
          // Non-blocking banner: never interrupt active workspace editing on background fetch error.
        });
    };
    refresh();
    const timer = window.setInterval(refresh, 60_000);
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      window.clearInterval(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
      controller?.abort();
    };
  }, [hosted]);

  if (!hosted) return null;
  if (!notice)
    return pathname === "/home" && settings ? <OverLimitNotice payload={settings} /> : null;

  return (
    <div
      role="status"
      aria-live="polite"
      data-testid={
        notice.inProgress ? "hosted-maintenance-in-progress" : "hosted-maintenance-announced"
      }
      className="hosted-maintenance-banner"
    >
      <strong>
        {notice.inProgress ? "Updating your workspace" : "Scheduled maintenance window"}
      </strong>
      {": "}
      <span>{notice.message}</span>
      {notice.inProgress && (
        <span> Unfinished drafts are preserved; retry explicitly after the update completes.</span>
      )}
      {notice.windowLabel && <span> ({notice.windowLabel})</span>}
    </div>
  );
}

async function fetchHostedSettings(
  signal?: AbortSignal,
  priority: RequestPriority = "auto",
): Promise<HostedSettingsPayload> {
  const response = await fetch("/api/hosted/settings", {
    method: "GET",
    credentials: "same-origin",
    headers: { Accept: "application/json" },
    signal,
    priority,
  });
  await checkHostedResponse(response);
  if (!response.ok) {
    throw new Error("Workspace plan and storage details are currently unavailable.");
  }
  return (await response.json()) as HostedSettingsPayload;
}

function PlanUnits({ plan }: { plan: NonNullable<HostedSettingsPayload["subscription"]> }) {
  const {
    active_units: used,
    max_units: limit,
    available_units: free,
    overage,
    measured_at: measured,
  } = plan;
  const known = plan.measurement_state === "known" && used !== null;
  const near = known && limit !== null && (used * 5 >= limit * 4 || free === 1);
  return (
    <>
      <dt>Active units</dt>
      <dd>
        {known ? (
          <Link to="/properties?units=all">
            <strong>
              {used}
              {limit !== null ? ` of ${limit}` : ""}
            </strong>{" "}
            · View unit breakdown
          </Link>
        ) : (
          <>
            Count unavailable{limit !== null && ` · Limit of ${limit}`} ·{" "}
            <Link to="/properties?units=all">View unit breakdown</Link>
          </>
        )}
        {limit === null ? (
          <p>Unlimited units</p>
        ) : (
          known &&
          free !== null && (
            <p className={near ? "unit-capacity-alert" : undefined}>
              {overage
                ? `${overage} over the limit`
                : `${free} ${free === 1 ? "unit" : "units"} available`}
            </p>
          )
        )}
        {!!overage && plan.access_allowed && (
          <p>
            {overageStage(plan)}. Keep working with existing rentals. Resolve the excess before
            adding units.
          </p>
        )}
        {known && measured !== null && (
          <small className="ui-muted">
            Measured{" "}
            <time dateTime={formatEpochMs(measured)}>{new Date(measured).toLocaleString()}</time>
          </small>
        )}
      </dd>
    </>
  );
}

export function HostedSettings() {
  const hosted = managedHostedMode();
  const canRestore = useCapability("workspace.recovery.restore");
  const canExport = useCapability("workspace.export.full");
  const canExportCsv = useCapability("workspace.export.csv");
  const currentMember = useCurrentMember();
  const canSeeCsvEntry = canExportCsv || currentMember?.role === "administrator";
  const [state, setState] = useState<LoadState>({ status: "loading" });
  const [refreshing, setRefreshing] = useState(false);
  const [verifyingEvidence, setVerifyingEvidence] = useState(false);
  const [verifyStatus, setVerifyStatus] = useState<string>("");
  const [exportPassphrase, setExportPassphrase] = useState("");
  const [exporting, setExporting] = useState(false);
  const [exportStatus, setExportStatus] = useState("");
  const [exportError, setExportError] = useState("");

  useEffect(() => {
    if (!hosted) return;
    const controller = new AbortController();
    let active = true;
    fetchHostedSettings(controller.signal)
      .then((payload) => {
        if (active) setState({ status: "ready", payload });
      })
      .catch((error: unknown) => {
        if (!active || controller.signal.aborted) return;
        setState({
          status: "error",
          message:
            error instanceof Error
              ? error.message
              : "Workspace plan and storage details are currently unavailable.",
        });
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [hosted]);

  const refresh = useCallback(async () => {
    setRefreshing(true);
    try {
      const payload = await fetchHostedSettings();
      setState({ status: "ready", payload });
    } catch (error) {
      setState({
        status: "error",
        message:
          error instanceof Error
            ? error.message
            : "Workspace plan and storage details are currently unavailable.",
      });
    } finally {
      setRefreshing(false);
    }
  }, []);

  const retryEvidenceVerification = useCallback(async () => {
    setVerifyingEvidence(true);
    setVerifyStatus("");
    try {
      const headers: Record<string, string> = { Accept: "application/json" };
      const csrf = hostedCsrfToken();
      if (csrf) headers["X-EPM-CSRF"] = csrf;
      const response = await fetch("/api/hosted/settings/verify-evidence", {
        method: "POST",
        credentials: "same-origin",
        headers,
      });
      await checkHostedResponse(response);
      if (!response.ok) {
        throw new Error("Restored evidence verification could not be started right now.");
      }
      const outcome = (await response.json()) as VerifyEvidenceResponse;
      if (outcome.evidenceIntegrity) {
        setState((prev) =>
          prev.status === "ready"
            ? {
                status: "ready",
                payload: { ...prev.payload, evidenceIntegrity: outcome.evidenceIntegrity },
              }
            : prev,
        );
      }
      if (outcome.deferredCount > 0) {
        const waitHint =
          typeof outcome.retryAfterSeconds === "number" && outcome.retryAfterSeconds > 0
            ? ` Retry in ${outcome.retryAfterSeconds}s.`
            : " Retry when storage is available.";
        setVerifyStatus(
          `Verified ${outcome.verifiedInRunCount} of ${outcome.processedCount + outcome.deferredCount} pending file(s); ${outcome.deferredCount} deferred.${waitHint}`,
        );
      } else if (outcome.complete) {
        setVerifyStatus(
          `Verification complete (${outcome.verifiedInRunCount} file(s) verified in this pass).`,
        );
      } else {
        setVerifyStatus(
          `Verified ${outcome.verifiedInRunCount} file(s) in this batch; more pending files remain.`,
        );
      }
    } catch (error) {
      setVerifyStatus(
        error instanceof Error
          ? error.message
          : "Restored evidence verification could not be completed.",
      );
    } finally {
      setVerifyingEvidence(false);
    }
  }, []);

  const handleExportWorkspace = useCallback(
    async (event: FormEvent) => {
      event.preventDefault();
      if (!exportPassphrase.trim()) return;
      setExporting(true);
      setExportError("");
      setExportStatus("");
      try {
        const headers: Record<string, string> = { "Content-Type": "application/json" };
        const csrf = hostedCsrfToken();
        if (csrf) headers["X-EPM-CSRF"] = csrf;
        const response = await fetch("/api/hosted/settings/export", {
          method: "POST",
          credentials: "same-origin",
          headers,
          body: JSON.stringify({ passphrase: exportPassphrase }),
        });
        await checkHostedResponse(response);
        if (!response.ok) {
          const parsed = (await response.json().catch(() => null)) as {
            error?: { message?: string };
            detail?: { message?: string };
          } | null;
          throw new Error(
            parsed?.error?.message ??
              parsed?.detail?.message ??
              "Workspace export could not be created right now.",
          );
        }
        const blob = await response.blob();
        const url = URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = "epm-workspace-export.epmb";
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        URL.revokeObjectURL(url);
        setExportPassphrase("");
        setExportStatus("Encrypted workspace export downloaded.");
      } catch (error) {
        setExportError(
          error instanceof Error ? error.message : "Workspace export could not be created.",
        );
      } finally {
        setExporting(false);
      }
    },
    [exportPassphrase],
  );

  if (!hosted) return null;

  return (
    <>
      <section className="settings-card" aria-labelledby="hosted-settings-heading">
        <h3 id="hosted-settings-heading">Workspace plan and protection</h3>
        {state.status === "loading" && <p role="status">Loading workspace plan and protection…</p>}
        {state.status === "error" && (
          <div>
            <p role="alert">{state.message}</p>
            <button type="button" disabled={refreshing} onClick={() => void refresh()}>
              {refreshing ? "Refreshing…" : "Retry"}
            </button>
          </div>
        )}
        {state.status === "ready" && (
          <div>
            <dl>
              <dt>Plan</dt>
              <dd data-testid="hosted-plan-summary">
                {state.payload.subscription
                  ? formatPlanName(state.payload.subscription.plan) +
                    " · " +
                    formatPlanName(state.payload.subscription.lifecycle)
                  : "Plan unavailable"}
              </dd>
              {state.payload.subscription && <PlanUnits plan={state.payload.subscription} />}
            </dl>
            <h4>Files and storage</h4>
            <div data-testid="hosted-fair-use-summary">
              <p>Unlimited storage included, subject to fair use.</p>
              <details>
                <summary>Fair use and upload limits</summary>
                <p>
                  Each email can be up to 25 MB. Documents, photos and audio can be up to 50 MB
                  each, and videos up to 100 MB each.
                </p>
                <p>
                  Large bursts of uploads may be temporarily limited. Wait before retrying or{" "}
                  <a href="#workspace-support">contact support about fair use</a>.
                </p>
              </details>
            </div>
            <h4>Protection and recovery</h4>
            <dl>
              {state.payload.evidenceIntegrity &&
                (state.payload.evidenceIntegrity.verificationPendingCount > 0 ||
                  state.payload.evidenceIntegrity.missingCount > 0 ||
                  state.payload.evidenceIntegrity.quarantinedCount > 0) && (
                  <>
                    <dt>Restored evidence status</dt>
                    <dd data-testid="hosted-evidence-integrity-summary">
                      {state.payload.evidenceIntegrity.verificationPendingCount > 0 && (
                        <div>
                          <p role="status">
                            {state.payload.evidenceIntegrity.verificationPendingCount} file(s)
                            pending full integrity verification after restore
                            {typeof state.payload.evidenceIntegrity.verifiedCount === "number" &&
                            typeof state.payload.evidenceIntegrity.totalCount === "number"
                              ? ` (${state.payload.evidenceIntegrity.verifiedCount} of ${state.payload.evidenceIntegrity.totalCount} verified)`
                              : ""}
                            .
                          </p>
                          {state.payload.evidenceIntegrity.canRetryVerification !== false && (
                            <button
                              type="button"
                              disabled={verifyingEvidence}
                              onClick={() => void retryEvidenceVerification()}
                            >
                              {verifyingEvidence
                                ? "Verifying restored evidence…"
                                : "Verify pending evidence"}
                            </button>
                          )}
                        </div>
                      )}
                      {verifyStatus && (
                        <p role="status" data-testid="hosted-evidence-verify-status">
                          {verifyStatus}
                        </p>
                      )}
                      {state.payload.evidenceIntegrity.missingCount > 0 && (
                        <p role="alert">
                          {state.payload.evidenceIntegrity.missingCount} restored file(s) are
                          missing from evidence storage.
                        </p>
                      )}
                      {state.payload.evidenceIntegrity.quarantinedCount > 0 && (
                        <p role="alert">
                          {state.payload.evidenceIntegrity.quarantinedCount} file(s) failed
                          integrity verification and are quarantined.
                        </p>
                      )}
                      {(state.payload.evidenceIntegrity.missingCount > 0 ||
                        state.payload.evidenceIntegrity.quarantinedCount > 0) && (
                        <p>Keep your original files and contact support before replacing them.</p>
                      )}
                    </dd>
                  </>
                )}

              <dt>Backup protection</dt>
              <dd>
                {state.payload.protection.state === "ready" && state.payload.protection.data ? (
                  <p>
                    {state.payload.protection.data.state === "unchanged"
                      ? "Protected — unchanged since verified point"
                      : state.payload.protection.data.status === "protected"
                        ? "Protected"
                        : "Degraded"}
                    {typeof state.payload.protection.data.last_verified_at === "number"
                      ? ` — latest verified point: ${formatEpochMs(state.payload.protection.data.last_verified_at)}`
                      : ""}
                  </p>
                ) : (
                  <p>Protection unavailable. Refresh to check again.</p>
                )}
              </dd>

              <dt id="workspace-support">Support contact</dt>
              <dd>{state.payload.support_contact ?? "Contact your workspace administrator."}</dd>

              {state.payload.maintenance.state === "ready" &&
                state.payload.maintenance.data?.message && (
                  <>
                    <dt>Maintenance notice</dt>
                    <dd>
                      <p>
                        <strong>
                          {isMaintenanceInProgressRevision(
                            state.payload.maintenance.freshness?.source_revision,
                          )
                            ? "Updating your workspace: "
                            : "Scheduled window: "}
                        </strong>
                        {state.payload.maintenance.data.message}
                      </p>
                      {(() => {
                        const start = formatWindowBoundary(
                          state.payload.maintenance.data.starts_at,
                        );
                        const end = formatWindowBoundary(state.payload.maintenance.data.ends_at);
                        return start && end ? (
                          <p className="ui-muted">
                            Window: {start} – {end}
                          </p>
                        ) : null;
                      })()}
                    </dd>
                  </>
                )}
            </dl>
            {state.payload.subscription?.plan === "pilot" && (
              <p className="ui-muted" data-testid="pilot0-disclosure">
                No automatic charges. The pilot will continue for at least 30 days and one full rent
                cycle after notice. Free invitation-only pilot · Best-effort support · 24-hour
                nightly backup objective with platform-managed encryption keys (not zero-knowledge)
                · Shared announced maintenance window · No contractual SLA.
              </p>
            )}
            <button type="button" disabled={refreshing} onClick={() => void refresh()}>
              {refreshing ? "Refreshing…" : "Refresh workspace status"}
            </button>
          </div>
        )}
      </section>
      {state.status === "ready" &&
        (canSeeCsvEntry || (state.payload.canExportWorkspace && canExport)) && (
          <section
            className="settings-card"
            aria-labelledby="hosted-export-heading"
            data-testid="hosted-export-section"
          >
            <h3 id="hosted-export-heading">Data &amp; Backup</h3>
            {canSeeCsvEntry && (
              <div className="csv-export-entry" data-testid="hosted-csv-export-entry">
                <h4>Export CSV</h4>
                {canExportCsv ? (
                  <>
                    <p className="ui-muted">
                      Download a spreadsheet-readable CSV ZIP of selected business records for
                      analysis, accountant handoff, or migration. CSV exports cannot be used to
                      restore a workspace.
                    </p>
                    <div className="settings-card-actions">
                      <Link to="/settings/data/export" className="primary-action">
                        Export CSV
                      </Link>
                    </div>
                  </>
                ) : (
                  <p className="ui-muted" data-testid="hosted-csv-admin-only-note">
                    Only the workspace Primary can export workspace records to CSV.
                  </p>
                )}
              </div>
            )}
            {state.payload.canExportWorkspace && canExport && (
              <details>
                <summary>Export encrypted workspace archive</summary>
                <p className="ui-muted">
                  Primary owners can download an encrypted portable archive (.epmb) for backup and
                  workspace restore, containing business records and non-secret member display
                  names. Authentication credentials, emails, and sessions are never included.
                </p>
                <form onSubmit={(event) => void handleExportWorkspace(event)}>
                  <div className="settings-field-row">
                    <label htmlFor="hosted-export-passphrase">Export passphrase</label>
                    <input
                      id="hosted-export-passphrase"
                      type="password"
                      autoComplete="new-password"
                      minLength={12}
                      required
                      value={exportPassphrase}
                      onChange={(event) => setExportPassphrase(event.target.value)}
                      placeholder="At least 12 characters"
                    />
                  </div>
                  <div className="settings-card-actions">
                    <button
                      type="submit"
                      className="primary-action"
                      disabled={exporting || exportPassphrase.length < 12}
                    >
                      {exporting ? "Preparing export…" : "Download encrypted export"}
                    </button>
                  </div>
                </form>
                {exportStatus && <p role="status">{exportStatus}</p>}
                {exportError && <p role="alert">{exportError}</p>}
              </details>
            )}
          </section>
        )}
      {canRestore && <HostedRecovery embedded />}
    </>
  );
}
