import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import {
  AdminApiError,
  adminFetch,
  formatTimestamp,
  type AdminBootstrapResponse,
  type AdminBreakGlassActionResponse,
  type AdminBreakGlassTransfer,
  type AdminOperatorTeamResponse,
  type AdminSession,
} from "./admin-api";
import { formatWorkspaceUrl } from "./LocalEnvironmentNotice";

export function AdminTeamBreakGlass({
  operatorId,
  slug,
  provisioning,
  publicBaseDomain,
  csrf,
  onSessionRefresh,
  onMutated,
}: {
  operatorId: string;
  slug: string;
  provisioning?: AdminBootstrapResponse["provisioning"];
  publicBaseDomain?: string;
  csrf?: string;
  onSessionRefresh?: (next: AdminSession) => void;
  onMutated: () => void;
}) {
  const [team, setTeam] = useState<AdminOperatorTeamResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");
  const [localCsrf, setLocalCsrf] = useState(csrf);
  const [renewRequired, setRenewRequired] = useState(false);
  const [dialogOpen, setDialogOpen] = useState(false);
  const [targetMemberId, setTargetMemberId] = useState("");
  const [targetEmail, setTargetEmail] = useState("");
  const [reasonRef, setReasonRef] = useState("");
  const [emergencyOverride, setEmergencyOverride] = useState(false);
  const [stageKey, setStageKey] = useState(() => crypto.randomUUID());
  const [replacementClaim, setReplacementClaim] = useState<{
    invitationId: string | null;
    token: string;
    expiresAt: number | null;
  } | null>(null);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelBtnRef = useRef<HTMLButtonElement>(null);
  const dialogTitleId = useId();

  const loadTeam = useCallback(
    async (signal?: AbortSignal) => {
      setLoadError("");
      try {
        const data = await adminFetch<AdminOperatorTeamResponse>(
          `/api/admin/operators/${encodeURIComponent(operatorId)}/team`,
        );
        if (signal?.aborted) return;
        setTeam(data);
      } catch (error) {
        if (signal?.aborted) return;
        setLoadError(
          error instanceof Error ? error.message : "Team routing roster is currently unavailable.",
        );
      } finally {
        if (!signal?.aborted) setLoading(false);
      }
    },
    [operatorId],
  );

  useEffect(() => {
    let active = true;
    adminFetch<AdminOperatorTeamResponse>(
      `/api/admin/operators/${encodeURIComponent(operatorId)}/team`,
    )
      .then((data) => {
        if (!active) return;
        setTeam(data);
        setLoadError("");
      })
      .catch((error: unknown) => {
        if (!active) return;
        setLoadError(
          error instanceof Error ? error.message : "Team routing roster is currently unavailable.",
        );
      })
      .finally(() => {
        if (active) setLoading(false);
      });
    return () => {
      active = false;
    };
  }, [operatorId]);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (dialogOpen && !dialog.open) {
      dialog.returnValue = "";
      dialog.showModal();
      cancelBtnRef.current?.focus();
    } else if (!dialogOpen && dialog.open) {
      dialog.close();
      dialog.returnValue = "";
    }
  }, [dialogOpen]);

  const activeAdmins = (team?.routingRoster ?? []).filter(
    (row): row is AdminOperatorTeamResponse["routingRoster"][number] & { memberId: string } =>
      row.status === "active" && row.role === "administrator" && typeof row.memberId === "string",
  );
  const targetKind: "promote_admin" | "rebind_email" =
    activeAdmins.length > 0 ? "promote_admin" : "rebind_email";
  const effectiveTargetMemberId = activeAdmins.some((row) => row.memberId === targetMemberId)
    ? targetMemberId
    : (activeAdmins[0]?.memberId ?? "");
  const openTransfer = (team?.breakGlassTransfers ?? []).find(
    (item) => item.state === "cooldown_pending" || item.state === "pending_claim",
  );

  const effectiveCsrf = localCsrf ?? csrf;

  const handleMutationError = (error: unknown, fallback: string) => {
    if (error instanceof AdminApiError && [401, 403].includes(error.status)) {
      setRenewRequired(true);
    }
    setErrorMessage(error instanceof Error ? error.message : fallback);
  };

  async function handleRefreshAdminSession() {
    setBusy(true);
    try {
      const next = await adminFetch<AdminSession>("/api/admin/session");
      setLocalCsrf(next.csrfToken);
      onSessionRefresh?.(next);
      setRenewRequired(false);
      setErrorMessage("");
      setStatusMessage("Admin session refreshed. Retry the break-glass action.");
    } catch (error) {
      handleMutationError(error, "Could not refresh Admin session.");
    } finally {
      setBusy(false);
    }
  }

  async function handleStageSubmit(event: FormEvent) {
    event.preventDefault();
    if (!effectiveCsrf || !reasonRef.trim()) return;
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const body =
        targetKind === "promote_admin"
          ? {
              targetKind: "promote_admin",
              targetMemberId: effectiveTargetMemberId,
              reasonRef: reasonRef.trim(),
              emergencyOverride,
              idempotencyKey: stageKey,
            }
          : {
              targetKind: "rebind_email",
              targetEmail: targetEmail.trim(),
              reasonRef: reasonRef.trim(),
              emergencyOverride,
              idempotencyKey: stageKey,
            };
      const result = await adminFetch<AdminBreakGlassActionResponse>(
        `/api/admin/operators/${encodeURIComponent(operatorId)}/break-glass/stage`,
        { method: "POST", csrf: effectiveCsrf, body },
      );
      setDialogOpen(false);
      setReasonRef("");
      setTargetEmail("");
      setEmergencyOverride(false);
      setStageKey(crypto.randomUUID());
      setRenewRequired(false);
      setStatusMessage(
        result.emergencyOverride
          ? `Break-glass transfer ${result.breakGlassId} staged with emergency override (ready to execute).`
          : `Break-glass transfer ${result.breakGlassId} staged. Cooldown ends ${formatTimestamp(result.cooldownEndsAt)}.`,
      );
      await loadTeam();
      onMutated();
    } catch (error) {
      handleMutationError(error, "Could not stage break-glass transfer.");
    } finally {
      setBusy(false);
    }
  }

  async function handleExecute(transfer: AdminBreakGlassTransfer) {
    if (!effectiveCsrf) return;
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      const result = await adminFetch<AdminBreakGlassActionResponse>(
        `/api/admin/operators/${encodeURIComponent(operatorId)}/break-glass/${encodeURIComponent(transfer.breakGlassId)}/execute`,
        {
          method: "POST",
          csrf: effectiveCsrf,
          body: { idempotencyKey: crypto.randomUUID() },
        },
      );
      setRenewRequired(false);
      if (result.token) {
        setReplacementClaim({
          invitationId: result.invitationId ?? null,
          token: result.token,
          expiresAt: result.expiresAt ?? null,
        });
      }
      setStatusMessage(
        result.state === "pending_claim"
          ? "Workspace fenced for replacement Primary claim. Share the one-time claim token below securely."
          : `Break-glass transfer ${result.breakGlassId} executed (${result.state}).`,
      );
      await loadTeam();
      onMutated();
    } catch (error) {
      handleMutationError(error, "Could not execute break-glass transfer.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCancel(transfer: AdminBreakGlassTransfer) {
    if (!effectiveCsrf) return;
    setBusy(true);
    setErrorMessage("");
    setStatusMessage("");
    try {
      await adminFetch<AdminBreakGlassActionResponse>(
        `/api/admin/operators/${encodeURIComponent(operatorId)}/break-glass/${encodeURIComponent(transfer.breakGlassId)}/cancel`,
        {
          method: "POST",
          csrf: effectiveCsrf,
          body: { idempotencyKey: crypto.randomUUID() },
        },
      );
      setRenewRequired(false);
      setReplacementClaim(null);
      setStatusMessage(`Break-glass transfer ${transfer.breakGlassId} cancelled.`);
      await loadTeam();
      onMutated();
    } catch (error) {
      handleMutationError(error, "Could not cancel break-glass transfer.");
    } finally {
      setBusy(false);
    }
  }

  const workspaceBaseUrl = formatWorkspaceUrl(provisioning, slug, publicBaseDomain);
  const claimUrl =
    replacementClaim?.invitationId &&
    replacementClaim.token &&
    /^https?:\/\//.test(workspaceBaseUrl)
      ? `${workspaceBaseUrl.replace(/\/$/, "")}/auth/start#invitation=${encodeURIComponent(replacementClaim.invitationId)}&token=${encodeURIComponent(replacementClaim.token)}`
      : null;

  return (
    <article className="card card-span-full" data-testid="admin-team-routing-card">
      <div className="header-bar">
        <h3>Team &amp; Routing</h3>
        <div className="action-row">
          <button
            type="button"
            className="secondary"
            disabled={loading || busy}
            onClick={() => void loadTeam()}
          >
            Refresh team
          </button>
          <button
            type="button"
            disabled={loading || busy || !effectiveCsrf || Boolean(openTransfer)}
            onClick={() => {
              setErrorMessage("");
              setStageKey(crypto.randomUUID());
              setDialogOpen(true);
            }}
          >
            Break-Glass Primary Transfer
          </button>
        </div>
      </div>

      {statusMessage && (
        <p role="status" data-testid="admin-break-glass-status">
          {statusMessage}
        </p>
      )}
      {errorMessage && (
        <p role="alert" data-testid="admin-break-glass-error">
          {errorMessage}
        </p>
      )}
      {renewRequired && (
        <p data-testid="admin-break-glass-renew">
          <a href={`${window.location.pathname}#renew-mfa`} target="_blank" rel="noreferrer">
            Sign in again with MFA in another tab
          </a>{" "}
          <button
            type="button"
            className="secondary"
            disabled={busy}
            onClick={() => void handleRefreshAdminSession()}
          >
            Refresh Admin session
          </button>
        </p>
      )}
      {loading && <p role="status">Loading team routing roster…</p>}
      {loadError && (
        <p role="status">
          {loadError}{" "}
          <button type="button" className="secondary" onClick={() => void loadTeam()}>
            Retry
          </button>
        </p>
      )}

      {team && (
        <>
          <p>
            <strong>Primary:</strong> {team.primary.displayName} ({team.primary.email}) ·{" "}
            <strong>Setup:</strong> {team.primary.setupState} · <strong>Epoch:</strong>{" "}
            {team.primary.accessEpoch}
          </p>
          <p data-testid="admin-team-seats">
            <strong>Seats:</strong> {team.seats.activeCount} active ·{" "}
            {team.seats.pendingInviteCount} pending · {team.seats.maxMembers} max
          </p>

          {replacementClaim && (
            <div className="invite-box" data-testid="admin-break-glass-claim-token">
              <p>
                <strong>One-time replacement Primary claim token:</strong>
              </p>
              <p className="muted">
                Shown once. Workspace remains fenced until the replacement Primary completes claim
                {replacementClaim.expiresAt
                  ? ` (expires ${formatTimestamp(replacementClaim.expiresAt)})`
                  : ""}
                .
              </p>
              <code>{claimUrl ?? replacementClaim.token}</code>
            </div>
          )}

          {team.routingRoster.length === 0 ? (
            <p className="muted">No synced routing entries recorded yet.</p>
          ) : (
            <div className="table-wrap">
              <table>
                <thead>
                  <tr>
                    <th scope="col">Role</th>
                    <th scope="col">Status</th>
                    <th scope="col">Email key</th>
                    <th scope="col">Member ID</th>
                    <th scope="col">Routing ID</th>
                    <th scope="col">Claimed</th>
                  </tr>
                </thead>
                <tbody>
                  {team.routingRoster.map((row) => (
                    <tr key={row.routingId}>
                      <td>{row.role}</td>
                      <td>{row.status}</td>
                      <td>
                        <code>{row.emailKey}</code>
                      </td>
                      <td>{row.memberId ? <code>{row.memberId}</code> : "—"}</td>
                      <td>
                        <code>{row.routingId}</code>
                      </td>
                      <td>{row.claimedAt ? formatTimestamp(row.claimedAt) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          {team.breakGlassTransfers.length > 0 && (
            <div data-testid="admin-break-glass-history">
              <h4>Break-glass transfers</h4>
              <ul className="gate-list">
                {team.breakGlassTransfers.map((transfer) => (
                  <li key={transfer.breakGlassId}>
                    <strong>{transfer.state}</strong> ({transfer.targetKind}) · Ref:{" "}
                    <code>{transfer.reasonRef}</code> · Cooldown ends{" "}
                    {formatTimestamp(transfer.cooldownEndsAt)}
                    {transfer.emergencyOverride ? " · Emergency override" : ""}
                    {(transfer.state === "cooldown_pending" ||
                      transfer.state === "pending_claim") && (
                      <div className="action-row">
                        {transfer.state === "cooldown_pending" && (
                          <button
                            type="button"
                            disabled={busy || !effectiveCsrf}
                            onClick={() => void handleExecute(transfer)}
                          >
                            Execute transfer
                          </button>
                        )}
                        <button
                          type="button"
                          className="secondary"
                          disabled={busy || !effectiveCsrf}
                          onClick={() => void handleCancel(transfer)}
                        >
                          Cancel transfer
                        </button>
                      </div>
                    )}
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}

      <dialog
        ref={dialogRef}
        className="admin-break-glass-dialog"
        aria-labelledby={dialogTitleId}
        data-testid="admin-break-glass-dialog"
        onClose={() => {
          if (dialogRef.current) dialogRef.current.returnValue = "";
          setDialogOpen(false);
        }}
      >
        <h1 id={dialogTitleId} className="admin-dialog-title">
          Break-Glass Primary Transfer
        </h1>
        <p className="muted">
          Staging notifies the active Primary with a 7-day workspace banner and step-up veto window
          before custody can change. Requires MFA + recent Admin authentication and an H06 D10
          written-consent reference recorded in <code>admin_audit</code>.
        </p>
        {errorMessage && <p role="alert">{errorMessage}</p>}
        {renewRequired && (
          <p data-testid="admin-break-glass-dialog-renew">
            <a href={`${window.location.pathname}#renew-mfa`} target="_blank" rel="noreferrer">
              Sign in again with MFA in another tab
            </a>{" "}
            <button
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => void handleRefreshAdminSession()}
            >
              Refresh Admin session
            </button>
          </p>
        )}
        <form onSubmit={(event) => void handleStageSubmit(event)}>
          {targetKind === "promote_admin" ? (
            <div className="field">
              <label htmlFor="bg-target-admin">Target active Administrator</label>
              <select
                id="bg-target-admin"
                required
                value={effectiveTargetMemberId}
                onChange={(event) => setTargetMemberId(event.target.value)}
              >
                {activeAdmins.map((admin) => (
                  <option key={admin.memberId} value={admin.memberId}>
                    {admin.emailKey} ({admin.memberId.slice(0, 8)})
                  </option>
                ))}
              </select>
              <p className="field-hint">
                Because active Administrators exist, break-glass must promote an existing
                Administrator.
              </p>
            </div>
          ) : (
            <div className="field">
              <label htmlFor="bg-target-email">Replacement verified Primary email</label>
              <input
                id="bg-target-email"
                type="email"
                required
                maxLength={254}
                value={targetEmail}
                onChange={(event) => setTargetEmail(event.target.value)}
                placeholder="replacement-owner@example.com"
              />
              <p className="field-hint">
                No active Administrators exist. Executing will fence workspace access until the
                replacement Primary claims ownership.
              </p>
            </div>
          )}

          <div className="field">
            <label htmlFor="bg-reason-ref">Written consent reference (H06 D10)</label>
            <input
              id="bg-reason-ref"
              type="text"
              required
              maxLength={120}
              value={reasonRef}
              onChange={(event) => setReasonRef(event.target.value)}
              placeholder="e.g. ticket-4821-consent-2026-12-29"
            />
          </div>

          <label className="choice-label">
            <input
              type="checkbox"
              checked={emergencyOverride}
              onChange={(event) => setEmergencyOverride(event.target.checked)}
            />{" "}
            Emergency override (waive 7-day cooldown — requires documented emergency justification
            in the consent reference)
          </label>

          <div className="action-row">
            <button
              ref={cancelBtnRef}
              type="button"
              className="secondary"
              disabled={busy}
              onClick={() => {
                if (dialogRef.current?.open) dialogRef.current.close("cancel");
                else setDialogOpen(false);
              }}
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={
                busy ||
                !effectiveCsrf ||
                !reasonRef.trim() ||
                (targetKind === "promote_admin" ? !effectiveTargetMemberId : !targetEmail.trim())
              }
            >
              {busy ? "Staging…" : "Stage break-glass transfer"}
            </button>
          </div>
        </form>
      </dialog>
    </article>
  );
}
