import { useCallback, useEffect, useId, useRef, useState, type FormEvent } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { workflows } from "@epm/contracts/workflows";
import { useWorkspace } from "./workspace-gate";
import { roleLabel, useCapability, useCurrentMember, type MemberRole } from "./capabilities";
import {
  checkHostedResponse,
  hostedCsrfToken,
  hostedMode,
  managedHostedMode,
  pauseHostedSession,
} from "./hosted-session-state";
import {
  clearStepUpPending,
  deliverStepUpGrantToOpener,
  markStepUpPending,
  readStepUpHash,
  stepUpChannelName,
  takePendingStepUpPopup,
} from "./hosted-step-up";
import { normalizeApiError } from "../shared/mutations";
import { RecoveryController } from "../shared/recovery";
import { formatHomeTime } from "../shared/home-time";
import { workflowUrl } from "../workflows/command";

type TeamMemberItem = {
  memberId: string;
  displayName: string;
  role: MemberRole;
  isCurrentUser: boolean;
  canEditDisplayName: boolean;
  email?: string;
  joinedAt?: string | null;
  lastActiveAt?: string | null;
  canChangeRole?: boolean;
  canRemove?: boolean;
  canSignOutDevices?: boolean;
};

type PendingInviteItem = {
  inviteId: string;
  email: string;
  displayName: string;
  role: Exclude<MemberRole, "primary">;
  invitedByMemberId: string;
  invitedByName: string;
  createdAt: string | null;
  expiresAt: string | null;
  deliveryMode: string;
  canRevoke: boolean;
  canReissue: boolean;
};

type PendingTransferView = {
  transferId: string;
  fromMemberId: string;
  fromMemberName: string;
  toMemberId: string;
  toMemberName: string;
  expiresAt: string | null;
  canCancel: boolean;
  canRespond: boolean;
};

type PendingBreakGlassView = {
  breakGlassId: string;
  targetKind: "promote_admin" | "rebind_email";
  cooldownEndsAt: string | null;
};

type TeamOverviewPayload = {
  seats: {
    activeCount: number;
    pendingInviteCount: number;
    totalCount: number;
    maxMembers: number;
    overSeatLimit: boolean;
  };
  currentMember: { memberId: string; role: MemberRole };
  members: TeamMemberItem[];
  pendingInvites: PendingInviteItem[];
  pendingPrimaryTransfer: PendingTransferView | null;
  pendingBreakGlass: PendingBreakGlassView | null;
};

type StepUpChallenge = {
  kind: "initiate_transfer" | "accept_transfer" | "veto_break_glass";
  challengeId: string;
  expiresAt: string | null;
  stepUpUrl: string;
  targetId: string;
  idempotencyKey: string;
};

type IssuedInviteNotice = {
  email: string;
  role: Exclude<MemberRole, "primary">;
  inviteUrl: string;
  expiresAt: string | null;
};

type ConfirmDialogState =
  | { kind: "remove_member"; member: TeamMemberItem }
  | { kind: "leave_workspace" }
  | { kind: "close_orphan"; record: components["schemas"]["RecoveryMetadata"]; title: string };

const STEP_UP_STORAGE_KEY = "epm-team-step-up-pending";

function createIdempotencyKey(): string {
  return crypto.randomUUID();
}

function buildTeamStepUpUrl(challengeId: string): string {
  const returnTo = `${window.location.pathname}${window.location.search}`;
  const params = new URLSearchParams({
    recent_challenge: challengeId,
    return_to: returnTo,
  });
  return `/auth/start?${params.toString()}`;
}

function savePendingChallenge(challenge: StepUpChallenge | null) {
  try {
    if (challenge) sessionStorage.setItem(STEP_UP_STORAGE_KEY, JSON.stringify(challenge));
    else sessionStorage.removeItem(STEP_UP_STORAGE_KEY);
  } catch {
    // Keep challenge in memory when browser storage is unavailable.
  }
}

function loadPendingChallenge(): StepUpChallenge | null {
  try {
    const raw = sessionStorage.getItem(STEP_UP_STORAGE_KEY);
    if (!raw) return null;
    const parsed = JSON.parse(raw) as Partial<StepUpChallenge>;
    if (
      parsed &&
      typeof parsed.challengeId === "string" &&
      typeof parsed.targetId === "string" &&
      typeof parsed.idempotencyKey === "string" &&
      (parsed.kind === "initiate_transfer" ||
        parsed.kind === "accept_transfer" ||
        parsed.kind === "veto_break_glass")
    ) {
      return {
        kind: parsed.kind,
        challengeId: parsed.challengeId,
        expiresAt: typeof parsed.expiresAt === "string" ? parsed.expiresAt : null,
        stepUpUrl:
          typeof parsed.stepUpUrl === "string"
            ? parsed.stepUpUrl
            : buildTeamStepUpUrl(parsed.challengeId),
        targetId: parsed.targetId,
        idempotencyKey: parsed.idempotencyKey,
      };
    }
    return null;
  } catch {
    return null;
  }
}

async function teamFetch<T>(
  path: string,
  options?: {
    method?: "GET" | "POST" | "PATCH" | "DELETE";
    body?: object;
    signal?: AbortSignal;
  },
): Promise<T> {
  const method = options?.method ?? (options?.body ? "POST" : "GET");
  const csrf = hostedCsrfToken();
  const headers: Record<string, string> = { Accept: "application/json" };
  if (options?.body) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-EPM-CSRF"] = csrf;
  const response = await fetch(path, {
    method,
    credentials: "same-origin",
    headers,
    body: options?.body ? JSON.stringify(options.body) : undefined,
    signal: options?.signal,
  });
  await checkHostedResponse(response);
  const parsed: unknown = await response.json().catch(() => null);
  if (!response.ok) {
    throw new Error(normalizeApiError(response.status, parsed).message);
  }
  return parsed as T;
}

function formatDateTime(value: string | null | undefined): string {
  if (!value) return "Unavailable";
  return formatHomeTime(value);
}

function TeamConfirmDialog({
  state,
  busy,
  onCancel,
  onConfirm,
}: {
  state: ConfirmDialogState | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const cancelRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (state && !dialog.open) {
      dialog.returnValue = "";
      dialog.showModal();
      cancelRef.current?.focus();
    } else if (!state && dialog.open) {
      dialog.close();
      dialog.returnValue = "";
    }
  }, [state]);

  const heading =
    state?.kind === "remove_member"
      ? `Remove ${state.member.displayName}?`
      : state?.kind === "leave_workspace"
        ? "Leave this workspace?"
        : state?.kind === "close_orphan"
          ? `Close uncommitted ${state.title.toLowerCase()}?`
          : "";

  const description =
    state?.kind === "remove_member"
      ? `Removing ${state.member.displayName} immediately revokes all of their active sessions and discards their unfinished drafts. Historical records remain attributed to them as a former member.`
      : state?.kind === "leave_workspace"
        ? "Leaving immediately revokes all of your active sessions and discards your unfinished drafts. You will need a new invitation to regain access."
        : state?.kind === "close_orphan"
          ? "This checks whether the interrupted submission already succeeded before closing the uncommitted attempt. Existing official records are never deleted."
          : "";

  const confirmLabel =
    state?.kind === "remove_member"
      ? "Remove member"
      : state?.kind === "leave_workspace"
        ? "Leave workspace"
        : "Close uncommitted attempt";

  return (
    <dialog
      ref={dialogRef}
      className="managed-security-dialog"
      aria-labelledby={titleId}
      onClose={() => {
        if (dialogRef.current) dialogRef.current.returnValue = "";
        onCancel();
      }}
    >
      {state && (
        <div className="team-dialog-body">
          <h1 id={titleId} className="team-dialog-title">
            {heading}
          </h1>
          <p>{description}</p>
          <div className="settings-card-actions">
            <button
              ref={cancelRef}
              type="button"
              disabled={busy}
              onClick={() => {
                if (dialogRef.current?.open) dialogRef.current.close("cancel");
                else onCancel();
              }}
            >
              Cancel
            </button>
            <button
              type="button"
              className="button-danger"
              disabled={busy}
              onClick={() => {
                onConfirm();
              }}
            >
              {busy ? "Working…" : confirmLabel}
            </button>
          </div>
        </div>
      )}
    </dialog>
  );
}

function OrphanedReconciliationsSection({
  onRequestClose,
  refreshToken,
}: {
  onRequestClose: (record: components["schemas"]["RecoveryMetadata"], title: string) => void;
  refreshToken: number;
}) {
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const canReconcile = useCapability("recovery.orphaned.reconcile");
  const [busyId, setBusyId] = useState<string | null>(null);
  const [statusMessage, setStatusMessage] = useState("");
  const [errorMessage, setErrorMessage] = useState("");

  const orphaned = useQuery({
    queryKey: scope.key("orphaned-recovery-list", refreshToken),
    enabled: canReconcile,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/operator/recovery", {
        signal,
        params: { query: { limit: 50, orphaned: true } },
      });
      if (!result.data) {
        throw new Error(normalizeApiError(result.response.status, result.error).message);
      }
      return result.data;
    },
  });

  if (!canReconcile) return null;
  const items = (orphaned.data?.items ?? []).filter((item) => item.status === "outcome_unknown");
  if (!orphaned.isError && items.length === 0) return null;

  async function handleCheckResult(record: components["schemas"]["RecoveryMetadata"]) {
    setBusyId(record.id);
    setErrorMessage("");
    setStatusMessage("");
    try {
      scope.requireWrite();
      const current = await api.GET("/api/operator/recovery/{record_id}", {
        params: { path: { record_id: record.id } },
      });
      if (!current.data) throw new Error("This recovery record could not be loaded.");
      const saved = current.data;
      if (saved.revision !== record.revision || saved.status !== record.status) {
        await orphaned.refetch();
        throw new Error("This form changed. Review the refreshed list before continuing.");
      }
      const controller = new RecoveryController(
        scope,
        record.id,
        {
          formKey: saved.formKey as components["schemas"]["RecoveryInput"]["formKey"],
          schemaVersion: saved.schemaVersion,
          sourceKind: saved.sourceKind as components["schemas"]["RecoveryInput"]["sourceKind"],
          sourceId: saved.sourceId,
          baseSourceRevision: saved.baseSourceRevision,
        },
        saved.payload,
        saved,
      );
      try {
        if (hostedMode()) {
          try {
            await controller.claimEditing();
          } catch (claimError) {
            await orphaned.refetch();
            throw claimError;
          }
        }
        await controller.reconcile();
        const targetUrl =
          saved.formKey === "coverage.review"
            ? `/coverage/reviews/${saved.id}`
            : `${workflowUrl(saved.formKey, saved.sourceId ?? undefined)}&resume=${saved.id}`;
        await navigate(targetUrl);
      } catch (cause) {
        if (controller.getSnapshot().command === "committed") {
          setStatusMessage("The original submission already completed.");
          await orphaned.refetch();
          return;
        }
        throw cause;
      } finally {
        controller.dispose();
      }
    } catch (cause) {
      setErrorMessage(cause instanceof Error ? cause.message : "Could not check original result.");
    } finally {
      setBusyId(null);
    }
  }

  return (
    <section
      className="settings-card"
      aria-labelledby="orphaned-reconciliations-heading"
      data-testid="team-orphaned-reconciliations"
    >
      <h3 id="orphaned-reconciliations-heading">Orphaned pending reconciliations</h3>
      <p className="ui-muted">
        Removed members left interrupted submissions whose outcome was not confirmed. Check the
        original result or close uncommitted attempts.
      </p>
      {statusMessage && <p role="status">{statusMessage}</p>}
      {errorMessage && <p role="alert">{errorMessage}</p>}
      {orphaned.error && <p role="alert">{orphaned.error.message}</p>}
      <ul className="result-card-list">
        {items.map((record) => {
          const workflow = workflows.find((item) => item.formKey === record.formKey);
          const title =
            workflow?.title ??
            (record.formKey === "coverage.review" ? "Information review" : "Saved submission");
          return (
            <li key={record.id} className="child-record-card">
              <header className="child-record-heading">
                <strong>
                  {title}
                  {record.label ? ` · ${record.label}` : ""}
                </strong>
                <span className="record-pill" data-status={record.status}>
                  Submission needs checking
                </span>
              </header>
              <p className="ui-muted">Saved {formatDateTime(record.savedAt)}</p>
              <div className="settings-card-actions">
                <button
                  type="button"
                  disabled={busyId !== null}
                  onClick={() => void handleCheckResult(record)}
                >
                  {busyId === record.id ? "Checking…" : "Check original result"}
                </button>
                <button
                  type="button"
                  className="button-danger"
                  disabled={busyId !== null}
                  onClick={() => onRequestClose(record, title)}
                >
                  Close uncommitted attempt
                </button>
              </div>
            </li>
          );
        })}
      </ul>
    </section>
  );
}

export function HostedTeamSettings() {
  const { scope, refetchBootstrap } = useWorkspace();
  const currentMember = useCurrentMember();
  const canManage = useCapability("team.manage_standard");
  const isPrimary = currentMember?.role === "primary";
  const [stepUpPopup] = useState(takePendingStepUpPopup);
  const [stepUpDelivered, setStepUpDelivered] = useState<boolean | null>(null);
  const [overview, setOverview] = useState<TeamOverviewPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState("");
  const [busy, setBusy] = useState(false);
  const [actionStatus, setActionStatus] = useState("");
  const [actionError, setActionError] = useState("");
  const [inviteEmail, setInviteEmail] = useState("");
  const [inviteDisplayName, setInviteDisplayName] = useState("");
  const [inviteRole, setInviteRole] = useState<Exclude<MemberRole, "primary">>("editor");
  const [issuedInvite, setIssuedInvite] = useState<IssuedInviteNotice | null>(null);
  const [copyStatus, setCopyStatus] = useState("");
  const [nameDrafts, setNameDrafts] = useState<Record<string, string>>({});
  const [roleDrafts, setRoleDrafts] = useState<Record<string, Exclude<MemberRole, "primary">>>({});
  const [transferTargetId, setTransferTargetId] = useState("");
  const [revokeOutgoingSessions, setRevokeOutgoingSessions] = useState(false);
  const [acceptConfirmed, setAcceptConfirmed] = useState(false);
  const [activeChallenge, setActiveChallenge] = useState<StepUpChallenge | null>(
    loadPendingChallenge,
  );
  const [recentAuthGrant, setRecentAuthGrant] = useState("");
  const [confirmDialog, setConfirmDialog] = useState<ConfirmDialogState | null>(null);
  const [orphanRefreshToken, setOrphanRefreshToken] = useState(0);

  const applyTeamPayload = useCallback(
    (data: TeamOverviewPayload, options?: { forceSync?: boolean; resetMemberId?: string }) => {
      const forceSync = options?.forceSync ?? false;
      const resetMemberId = options?.resetMemberId;
      setOverview(data);
      setLoadError("");
      setNameDrafts((prev) => {
        const next: Record<string, string> = {};
        for (const member of data.members) {
          next[member.memberId] =
            forceSync || resetMemberId === member.memberId
              ? member.displayName
              : (prev[member.memberId] ?? member.displayName);
        }
        return next;
      });
      setRoleDrafts((prev) => {
        const next: Record<string, Exclude<MemberRole, "primary">> = {};
        for (const member of data.members) {
          if (member.role !== "primary") {
            next[member.memberId] =
              forceSync || resetMemberId === member.memberId
                ? member.role
                : (prev[member.memberId] ?? member.role);
          }
        }
        return next;
      });
    },
    [],
  );

  const loadTeam = useCallback(
    async (options?: { signal?: AbortSignal; forceSync?: boolean; resetMemberId?: string }) => {
      setLoadError("");
      try {
        const data = await teamFetch<TeamOverviewPayload>("/api/hosted/team", {
          signal: options?.signal,
        });
        applyTeamPayload(data, {
          forceSync: options?.forceSync,
          resetMemberId: options?.resetMemberId,
        });
      } catch (error) {
        if (options?.signal?.aborted) return;
        setLoadError(error instanceof Error ? error.message : "Could not load workspace team.");
      } finally {
        if (!options?.signal?.aborted) setLoading(false);
      }
    },
    [applyTeamPayload],
  );

  useEffect(() => {
    if (!stepUpPopup) return;
    return deliverStepUpGrantToOpener(stepUpPopup, setStepUpDelivered);
  }, [stepUpPopup]);

  useEffect(() => {
    if (stepUpPopup) return;
    const controller = new AbortController();
    let active = true;
    teamFetch<TeamOverviewPayload>("/api/hosted/team", { signal: controller.signal })
      .then((data) => {
        if (active) applyTeamPayload(data);
      })
      .catch((error: unknown) => {
        if (!active || controller.signal.aborted) return;
        setLoadError(error instanceof Error ? error.message : "Could not load workspace team.");
      })
      .finally(() => {
        if (active && !controller.signal.aborted) setLoading(false);
      });
    return () => {
      active = false;
      controller.abort();
    };
  }, [applyTeamPayload, stepUpPopup]);

  useEffect(() => {
    if (!activeChallenge) return;
    const expectedId = activeChallenge.challengeId;
    const acceptGrant = (grant: string, challengeId: string | null | undefined) => {
      const trimmed = grant.trim();
      if (trimmed.length < 16) return false;
      if (challengeId && challengeId !== expectedId) return false;
      setRecentAuthGrant(trimmed);
      setActionStatus("Fresh Google verification received. Complete the confirmation below.");
      return true;
    };
    const captureHash = () => {
      const parsed = readStepUpHash();
      if (!parsed) return;
      if (acceptGrant(parsed.grant, parsed.challengeId)) {
        window.history.replaceState(
          null,
          "",
          `${window.location.pathname}${window.location.search}`,
        );
      }
    };
    captureHash();
    const onMessage = (event: MessageEvent) => {
      if (event.origin !== window.location.origin) return;
      const data = event.data as { type?: unknown; challengeId?: unknown; grant?: unknown } | null;
      if (
        data?.type === "epm-recent-auth-grant" &&
        typeof data.grant === "string" &&
        acceptGrant(data.grant, typeof data.challengeId === "string" ? data.challengeId : null)
      ) {
        window.focus();
      }
    };
    let channel: BroadcastChannel | null = null;
    if (typeof BroadcastChannel !== "undefined") {
      channel = new BroadcastChannel(stepUpChannelName);
      channel.addEventListener("message", (event: MessageEvent) => {
        const data = event.data as {
          type?: unknown;
          challengeId?: unknown;
          grant?: unknown;
        } | null;
        if (
          data?.type === "epm-recent-auth-grant" &&
          typeof data.grant === "string" &&
          acceptGrant(data.grant, typeof data.challengeId === "string" ? data.challengeId : null)
        ) {
          channel?.postMessage({ type: "epm-recent-auth-ack", challengeId: expectedId });
          window.focus();
        }
      });
    }
    window.addEventListener("message", onMessage);
    window.addEventListener("hashchange", captureHash);
    return () => {
      channel?.close();
      window.removeEventListener("message", onMessage);
      window.removeEventListener("hashchange", captureHash);
    };
  }, [activeChallenge]);

  function launchStepUpPopup(challenge: StepUpChallenge) {
    const url = buildTeamStepUpUrl(challenge.challengeId);
    const popup = window.open("about:blank", "_blank", "popup,width=520,height=680");
    if (!popup) {
      clearStepUpPending();
      savePendingChallenge(challenge);
      window.location.assign(url);
    } else {
      markStepUpPending(challenge.challengeId);
      popup.opener = null;
      popup.location.replace(url);
      setActionStatus("Complete fresh Google verification in the sign-in window to continue.");
    }
  }

  function clearStepUpState() {
    setActiveChallenge(null);
    setRecentAuthGrant("");
    savePendingChallenge(null);
  }

  async function refreshBootstrap() {
    await refetchBootstrap();
  }

  async function handleInviteSubmit(event: FormEvent) {
    event.preventDefault();
    if (!inviteEmail.trim()) return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    setCopyStatus("");
    try {
      const result = await teamFetch<{
        inviteUrl: string | null;
        email: string;
        role: Exclude<MemberRole, "primary">;
        expiresAt: string | null;
      }>("/api/hosted/team/invites", {
        method: "POST",
        body: {
          email: inviteEmail.trim(),
          role: inviteRole,
          displayName: inviteDisplayName.trim() || null,
          idempotencyKey: createIdempotencyKey(),
        },
      });
      if (result.inviteUrl) {
        setIssuedInvite({
          email: result.email,
          role: result.role,
          inviteUrl: result.inviteUrl,
          expiresAt: result.expiresAt,
        });
      }
      setInviteEmail("");
      setInviteDisplayName("");
      setActionStatus(`Invitation created for ${result.email}.`);
      await loadTeam();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not create invitation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleReissueInvite(invite: PendingInviteItem) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    setCopyStatus("");
    try {
      const result = await teamFetch<{
        inviteUrl: string | null;
        email: string;
        role: Exclude<MemberRole, "primary">;
        expiresAt: string | null;
      }>(`/api/hosted/team/invites/${encodeURIComponent(invite.inviteId)}/reissue`, {
        method: "POST",
        body: { idempotencyKey: createIdempotencyKey() },
      });
      if (result.inviteUrl) {
        setIssuedInvite({
          email: result.email,
          role: result.role,
          inviteUrl: result.inviteUrl,
          expiresAt: result.expiresAt,
        });
      }
      setActionStatus(`Invitation link reissued for ${result.email}.`);
      await loadTeam();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not reissue invitation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeInvite(invite: PendingInviteItem) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(`/api/hosted/team/invites/${encodeURIComponent(invite.inviteId)}`, {
        method: "DELETE",
        body: { idempotencyKey: createIdempotencyKey() },
      });
      setActionStatus(`Invitation for ${invite.email} revoked.`);
      await loadTeam();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not revoke invitation.");
    } finally {
      setBusy(false);
    }
  }

  async function handleSaveDisplayName(member: TeamMemberItem) {
    const nextName = (nameDrafts[member.memberId] ?? "").trim();
    if (!nextName) {
      setActionError("Display name cannot be empty.");
      return;
    }
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(
        `/api/hosted/team/members/${encodeURIComponent(member.memberId)}/display-name`,
        {
          method: "PATCH",
          body: { displayName: nextName },
        },
      );
      setActionStatus(`Updated display name to ${nextName}.`);
      await loadTeam({ resetMemberId: member.memberId });
      await refreshBootstrap();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not update display name.");
    } finally {
      setBusy(false);
    }
  }

  async function handleChangeRole(member: TeamMemberItem) {
    const nextRole = roleDrafts[member.memberId];
    if (!nextRole || nextRole === member.role) return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(`/api/hosted/team/members/${encodeURIComponent(member.memberId)}/role`, {
        method: "PATCH",
        body: { role: nextRole, idempotencyKey: createIdempotencyKey() },
      });
      setActionStatus(`Changed ${member.displayName} to ${roleLabel(nextRole)}.`);
      await loadTeam({ resetMemberId: member.memberId });
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not update role.");
    } finally {
      setBusy(false);
    }
  }

  async function handleRevokeMemberSessions(member: TeamMemberItem) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(
        `/api/hosted/team/members/${encodeURIComponent(member.memberId)}/revoke-sessions`,
        {
          method: "POST",
          body: { idempotencyKey: createIdempotencyKey() },
        },
      );
      setActionStatus(`Signed out all devices for ${member.displayName}.`);
      await loadTeam();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not sign out member devices.");
    } finally {
      setBusy(false);
    }
  }

  async function executeConfirmedAction() {
    if (!confirmDialog) return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      if (confirmDialog.kind === "remove_member") {
        const target = confirmDialog.member;
        await teamFetch(`/api/hosted/team/members/${encodeURIComponent(target.memberId)}`, {
          method: "DELETE",
          body: { idempotencyKey: createIdempotencyKey() },
        });
        setConfirmDialog(null);
        setActionStatus(`${target.displayName} was removed and signed out.`);
        setOrphanRefreshToken((value) => value + 1);
        await loadTeam();
      } else if (confirmDialog.kind === "leave_workspace") {
        await teamFetch("/api/hosted/team/leave", {
          method: "POST",
          body: { idempotencyKey: createIdempotencyKey() },
        });
        setConfirmDialog(null);
        pauseHostedSession("You have left this workspace and been signed out.");
      } else if (confirmDialog.kind === "close_orphan") {
        const record = confirmDialog.record;
        scope.requireWrite();
        const current = await api.GET("/api/operator/recovery/{record_id}", {
          params: { path: { record_id: record.id } },
        });
        if (!current.data) throw new Error("This recovery record could not be loaded.");
        const saved = current.data;
        if (saved.revision !== record.revision || saved.status !== record.status) {
          setConfirmDialog(null);
          setOrphanRefreshToken((value) => value + 1);
          throw new Error("This form changed. Review the refreshed list before continuing.");
        }
        const controller = new RecoveryController(
          scope,
          record.id,
          {
            formKey: saved.formKey as components["schemas"]["RecoveryInput"]["formKey"],
            schemaVersion: saved.schemaVersion,
            sourceKind: saved.sourceKind as components["schemas"]["RecoveryInput"]["sourceKind"],
            sourceId: saved.sourceId,
            baseSourceRevision: saved.baseSourceRevision,
          },
          saved.payload,
          saved,
        );
        try {
          if (hostedMode()) {
            try {
              await controller.claimEditing();
            } catch (claimError) {
              setOrphanRefreshToken((value) => value + 1);
              throw claimError;
            }
          }
          await controller.discard();
          setConfirmDialog(null);
          setActionStatus("Uncommitted attempt closed.");
          setOrphanRefreshToken((value) => value + 1);
        } catch (cause) {
          if (controller.getSnapshot().command === "committed") {
            setConfirmDialog(null);
            setActionStatus(
              "This submission already completed. Closing the attempt does not delete the official record.",
            );
            setOrphanRefreshToken((value) => value + 1);
            return;
          }
          throw cause;
        } finally {
          controller.dispose();
        }
      }
    } catch (error) {
      setConfirmDialog(null);
      setActionError(error instanceof Error ? error.message : "Action could not be completed.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBeginInitiateTransfer(targetMemberId: string) {
    if (!targetMemberId) return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      const result = await teamFetch<{
        challengeId: string;
        expiresAt: string | null;
        stepUpUrl: string;
      }>("/api/hosted/team/primary-transfer/begin-initiate", {
        method: "POST",
        body: { toMemberId: targetMemberId },
      });
      const challenge: StepUpChallenge = {
        kind: "initiate_transfer",
        challengeId: result.challengeId,
        expiresAt: result.expiresAt,
        stepUpUrl: result.stepUpUrl,
        targetId: targetMemberId,
        idempotencyKey: createIdempotencyKey(),
      };
      setActiveChallenge(challenge);
      setRecentAuthGrant("");
      savePendingChallenge(challenge);
      launchStepUpPopup(challenge);
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not start Primary transfer verification.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteInitiateTransfer(event: FormEvent) {
    event.preventDefault();
    if (!activeChallenge || activeChallenge.kind !== "initiate_transfer" || !recentAuthGrant.trim())
      return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch("/api/hosted/team/primary-transfer", {
        method: "POST",
        body: {
          toMemberId: activeChallenge.targetId,
          challengeId: activeChallenge.challengeId,
          recentAuthGrant: recentAuthGrant.trim(),
          idempotencyKey: activeChallenge.idempotencyKey,
        },
      });
      clearStepUpState();
      setActionStatus("Primary ownership transfer offer sent. It expires in 72 hours.");
      await loadTeam();
      await refreshBootstrap();
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not initiate Primary transfer.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCancelTransfer(transferId: string) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(`/api/hosted/team/primary-transfer/${encodeURIComponent(transferId)}`, {
        method: "DELETE",
        body: { idempotencyKey: createIdempotencyKey() },
      });
      clearStepUpState();
      setActionStatus("Pending Primary transfer cancelled.");
      await loadTeam();
      await refreshBootstrap();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not cancel Primary transfer.");
    } finally {
      setBusy(false);
    }
  }

  async function handleBeginAcceptTransfer(transferId: string) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      const result = await teamFetch<{
        challengeId: string;
        expiresAt: string | null;
        stepUpUrl: string;
      }>(`/api/hosted/team/primary-transfer/${encodeURIComponent(transferId)}/begin-accept`, {
        method: "POST",
      });
      const challenge: StepUpChallenge = {
        kind: "accept_transfer",
        challengeId: result.challengeId,
        expiresAt: result.expiresAt,
        stepUpUrl: result.stepUpUrl,
        targetId: transferId,
        idempotencyKey: createIdempotencyKey(),
      };
      setActiveChallenge(challenge);
      setRecentAuthGrant("");
      savePendingChallenge(challenge);
      launchStepUpPopup(challenge);
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not start acceptance verification.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteAcceptTransfer(event: FormEvent) {
    event.preventDefault();
    if (
      !activeChallenge ||
      activeChallenge.kind !== "accept_transfer" ||
      !acceptConfirmed ||
      !recentAuthGrant.trim()
    )
      return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(
        `/api/hosted/team/primary-transfer/${encodeURIComponent(activeChallenge.targetId)}/accept`,
        {
          method: "POST",
          body: {
            challengeId: activeChallenge.challengeId,
            recentAuthGrant: recentAuthGrant.trim(),
            revokeOutgoingOtherSessions: revokeOutgoingSessions,
            idempotencyKey: activeChallenge.idempotencyKey,
          },
        },
      );
      clearStepUpState();
      setAcceptConfirmed(false);
      setRevokeOutgoingSessions(false);
      setActionStatus("You are now the Primary owner of this workspace.");
      await loadTeam();
      await refreshBootstrap();
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not accept Primary transfer.");
    } finally {
      setBusy(false);
    }
  }

  async function handleDeclineTransfer(transferId: string) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(
        `/api/hosted/team/primary-transfer/${encodeURIComponent(transferId)}/decline`,
        {
          method: "POST",
          body: { idempotencyKey: createIdempotencyKey() },
        },
      );
      clearStepUpState();
      setActionStatus("Primary transfer offer declined.");
      await loadTeam();
      await refreshBootstrap();
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not decline Primary transfer.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function handleBeginVetoBreakGlass(breakGlassId: string) {
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      const result = await teamFetch<{
        challengeId: string;
        expiresAt: string | null;
        stepUpUrl: string;
      }>(`/api/hosted/team/break-glass/${encodeURIComponent(breakGlassId)}/begin-veto`, {
        method: "POST",
      });
      const challenge: StepUpChallenge = {
        kind: "veto_break_glass",
        challengeId: result.challengeId,
        expiresAt: result.expiresAt,
        stepUpUrl: result.stepUpUrl,
        targetId: breakGlassId,
        idempotencyKey: createIdempotencyKey(),
      };
      setActiveChallenge(challenge);
      setRecentAuthGrant("");
      savePendingChallenge(challenge);
      launchStepUpPopup(challenge);
    } catch (error) {
      setActionError(error instanceof Error ? error.message : "Could not start veto verification.");
    } finally {
      setBusy(false);
    }
  }

  async function handleCompleteVetoBreakGlass(event: FormEvent) {
    event.preventDefault();
    if (!activeChallenge || activeChallenge.kind !== "veto_break_glass" || !recentAuthGrant.trim())
      return;
    setBusy(true);
    setActionError("");
    setActionStatus("");
    try {
      await teamFetch(
        `/api/hosted/team/break-glass/${encodeURIComponent(activeChallenge.targetId)}/veto`,
        {
          method: "POST",
          body: {
            challengeId: activeChallenge.challengeId,
            recentAuthGrant: recentAuthGrant.trim(),
            idempotencyKey: activeChallenge.idempotencyKey,
          },
        },
      );
      clearStepUpState();
      setActionStatus("Break-glass Primary transfer vetoed and permanently cancelled.");
      await loadTeam();
      await refreshBootstrap();
    } catch (error) {
      setActionError(
        error instanceof Error ? error.message : "Could not veto break-glass transfer.",
      );
    } finally {
      setBusy(false);
    }
  }

  async function copyInviteUrl() {
    if (!issuedInvite) return;
    try {
      await navigator.clipboard.writeText(issuedInvite.inviteUrl);
      setCopyStatus("Invite link copied to clipboard.");
    } catch {
      setCopyStatus("Select and copy the invite link above.");
    }
  }

  if (stepUpPopup) {
    return (
      <section className="settings-card" aria-labelledby="team-step-up-heading">
        <h2 id="team-step-up-heading">Fresh authentication verified</h2>
        <p role="status">
          {stepUpDelivered === false
            ? "The original Settings tab was not found. Close this window or return to Settings → Team."
            : "You can close this window and return to Settings → Team."}
        </p>
        <div className="settings-card-actions">
          <button type="button" onClick={() => window.close()}>
            Close window
          </button>
          <Link to="/settings/team">Open Team settings</Link>
        </div>
      </section>
    );
  }

  if (!managedHostedMode() && !currentMember) {
    return (
      <section className="settings-card" aria-labelledby="team-unavailable-heading">
        <h2 id="team-unavailable-heading">Team</h2>
        <p>Team membership is available in hosted multi-user workspaces.</p>
      </section>
    );
  }

  const eligibleAdmins = (overview?.members ?? []).filter(
    (member) => member.role === "administrator" && !member.isCurrentUser,
  );
  const eligibleTransferTargets =
    eligibleAdmins.length > 0
      ? eligibleAdmins
      : (overview?.members ?? []).filter((member) => !member.isCurrentUser);

  const selectedTransferTarget = eligibleTransferTargets.some(
    (member) => member.memberId === transferTargetId,
  )
    ? transferTargetId
    : (eligibleTransferTargets[0]?.memberId ?? "");

  return (
    <div className="settings-page" data-testid="hosted-team-page">
      <header className="settings-header">
        <div>
          <h2>Team</h2>
          {overview && canManage && (
            <p className="ui-muted" data-testid="team-seat-summary">
              {overview.seats.totalCount} of {overview.seats.maxMembers} team seats used (
              {overview.seats.activeCount} active, {overview.seats.pendingInviteCount} pending)
            </p>
          )}
          {overview && !canManage && (
            <p className="ui-muted">Workspace members and assigned roles.</p>
          )}
        </div>
        <button
          type="button"
          disabled={busy || loading}
          onClick={() => void loadTeam({ forceSync: true })}
        >
          Refresh team
        </button>
      </header>

      {overview?.seats.overSeatLimit && canManage && (
        <div role="alert" className="hosted-maintenance-banner" data-testid="team-overage-banner">
          <strong>
            {overview.seats.activeCount} of {overview.seats.maxMembers} team seats in use
          </strong>{" "}
          — existing members stay active, but you must remove members or upgrade before inviting new
          members.
        </div>
      )}

      {actionStatus && (
        <p role="status" data-testid="team-action-status">
          {actionStatus}
        </p>
      )}
      {actionError && (
        <p role="alert" data-testid="team-action-error">
          {actionError}
        </p>
      )}
      {loading && <p role="status">Loading workspace team…</p>}
      {loadError && (
        <p role="alert">
          {loadError}{" "}
          <button type="button" onClick={() => void loadTeam({ forceSync: true })}>
            Retry
          </button>
        </p>
      )}

      {overview?.pendingBreakGlass && isPrimary && (
        <section
          id="break-glass-veto"
          className="settings-card team-alert-card"
          aria-labelledby="break-glass-veto-heading"
          data-testid="team-break-glass-veto"
        >
          <h3 id="break-glass-veto-heading">Break-glass Primary transfer staged</h3>
          <p role="alert">
            A platform administrator staged a break-glass Primary ownership transfer (
            {overview.pendingBreakGlass.targetKind === "promote_admin"
              ? "promote an Administrator"
              : "rebind Primary email"}
            ). Cooldown ends {formatDateTime(overview.pendingBreakGlass.cooldownEndsAt)}. If you
            still have access to this workspace, cancel this transfer now.
          </p>
          {activeChallenge?.kind === "veto_break_glass" &&
          activeChallenge.targetId === overview.pendingBreakGlass.breakGlassId ? (
            <form onSubmit={(event) => void handleCompleteVetoBreakGlass(event)}>
              <div className="settings-field-row">
                <label htmlFor="veto-grant-input">Fresh Google verification grant</label>
                <input
                  id="veto-grant-input"
                  type="text"
                  required
                  value={recentAuthGrant}
                  onChange={(event) => setRecentAuthGrant(event.target.value)}
                  placeholder="Populated automatically after Google verification"
                />
              </div>
              <div className="settings-card-actions">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => launchStepUpPopup(activeChallenge)}
                >
                  Open Google verification
                </button>
                <button
                  type="submit"
                  className="primary-action"
                  disabled={busy || !recentAuthGrant.trim()}
                >
                  {busy ? "Cancelling…" : "Confirm cancellation (veto transfer)"}
                </button>
                <button type="button" disabled={busy} onClick={clearStepUpState}>
                  Dismiss
                </button>
              </div>
            </form>
          ) : (
            <button
              type="button"
              className="primary-action"
              disabled={busy}
              onClick={() =>
                void handleBeginVetoBreakGlass(overview.pendingBreakGlass!.breakGlassId)
              }
            >
              Cancel transfer (I still have access)
            </button>
          )}
        </section>
      )}

      {overview?.pendingPrimaryTransfer?.canRespond && (
        <section
          id="primary-custody"
          className="settings-card"
          aria-labelledby="incoming-transfer-heading"
          data-testid="team-incoming-transfer"
        >
          <h3 id="incoming-transfer-heading">Incoming Primary ownership transfer</h3>
          <p role="status">
            <strong>{overview.pendingPrimaryTransfer.fromMemberName}</strong> has offered to
            transfer Primary ownership to you (expires{" "}
            {formatDateTime(overview.pendingPrimaryTransfer.expiresAt)}). Accepting grants full
            workspace custody (billing, restore, full export, and team administration) and changes{" "}
            {overview.pendingPrimaryTransfer.fromMemberName} to Administrator.
          </p>
          {activeChallenge?.kind === "accept_transfer" &&
          activeChallenge.targetId === overview.pendingPrimaryTransfer.transferId ? (
            <form onSubmit={(event) => void handleCompleteAcceptTransfer(event)}>
              <div className="settings-field-row">
                <label htmlFor="accept-grant-input">Fresh Google verification grant</label>
                <input
                  id="accept-grant-input"
                  type="text"
                  required
                  value={recentAuthGrant}
                  onChange={(event) => setRecentAuthGrant(event.target.value)}
                  placeholder="Populated automatically after Google verification"
                />
              </div>
              <label className="team-checkbox-label">
                <input
                  type="checkbox"
                  checked={revokeOutgoingSessions}
                  onChange={(event) => setRevokeOutgoingSessions(event.target.checked)}
                />{" "}
                Sign out the outgoing Primary&apos;s other sessions upon transfer
              </label>
              <label className="team-checkbox-label">
                <input
                  type="checkbox"
                  checked={acceptConfirmed}
                  onChange={(event) => setAcceptConfirmed(event.target.checked)}
                />{" "}
                I understand I will become the Primary workspace owner and{" "}
                {overview.pendingPrimaryTransfer.fromMemberName} will become an Administrator.
              </label>
              <div className="settings-card-actions">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => launchStepUpPopup(activeChallenge)}
                >
                  Open Google verification
                </button>
                <button
                  type="submit"
                  className="primary-action"
                  disabled={busy || !acceptConfirmed || !recentAuthGrant.trim()}
                >
                  {busy ? "Accepting…" : "Accept Primary ownership"}
                </button>
                <button type="button" disabled={busy} onClick={clearStepUpState}>
                  Cancel
                </button>
              </div>
            </form>
          ) : (
            <div className="settings-card-actions">
              <button
                type="button"
                className="primary-action"
                disabled={busy}
                onClick={() =>
                  void handleBeginAcceptTransfer(overview.pendingPrimaryTransfer!.transferId)
                }
              >
                Review &amp; Accept
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() =>
                  void handleDeclineTransfer(overview.pendingPrimaryTransfer!.transferId)
                }
              >
                Decline
              </button>
            </div>
          )}
        </section>
      )}

      {overview && (
        <section className="settings-card" aria-labelledby="active-members-heading">
          <h3 id="active-members-heading">Active members</h3>
          <div className="team-member-list" data-testid="team-members-list">
            {overview.members.map((member) => {
              const assignableRoles: Exclude<MemberRole, "primary">[] = isPrimary
                ? ["administrator", "editor", "reader"]
                : ["editor", "reader"];
              return (
                <details
                  key={member.memberId}
                  className="team-member-row"
                  data-testid={`team-member-${member.memberId}`}
                >
                  <summary className="team-member-summary">
                    <span className="team-member-identity">
                      <strong>{member.displayName}</strong>
                      {member.isCurrentUser && <span className="ui-muted"> (You)</span>}
                    </span>
                    <span className="record-pill">{roleLabel(member.role)}</span>
                  </summary>
                  <div className="team-member-details">
                    <dl>
                      {member.email && (
                        <>
                          <dt>Email</dt>
                          <dd>{member.email}</dd>
                        </>
                      )}
                      {member.joinedAt && (
                        <>
                          <dt>Joined</dt>
                          <dd>{formatDateTime(member.joinedAt)}</dd>
                        </>
                      )}
                      {member.lastActiveAt && (
                        <>
                          <dt>Last active</dt>
                          <dd>{formatDateTime(member.lastActiveAt)}</dd>
                        </>
                      )}
                    </dl>
                    {member.canEditDisplayName && (
                      <div className="team-inline-action">
                        <label htmlFor={`member-name-${member.memberId}`}>Display name</label>
                        <input
                          id={`member-name-${member.memberId}`}
                          type="text"
                          maxLength={120}
                          value={nameDrafts[member.memberId] ?? member.displayName}
                          onChange={(event) =>
                            setNameDrafts((prev) => ({
                              ...prev,
                              [member.memberId]: event.target.value,
                            }))
                          }
                        />
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleSaveDisplayName(member)}
                        >
                          Save name
                        </button>
                      </div>
                    )}
                    {member.canChangeRole && member.role !== "primary" && (
                      <div className="team-inline-action">
                        <label htmlFor={`member-role-${member.memberId}`}>Role</label>
                        <select
                          id={`member-role-${member.memberId}`}
                          value={roleDrafts[member.memberId] ?? member.role}
                          onChange={(event) =>
                            setRoleDrafts((prev) => ({
                              ...prev,
                              [member.memberId]: event.target.value as Exclude<
                                MemberRole,
                                "primary"
                              >,
                            }))
                          }
                        >
                          {assignableRoles.map((roleOption) => (
                            <option key={roleOption} value={roleOption}>
                              {roleLabel(roleOption)}
                            </option>
                          ))}
                        </select>
                        <button
                          type="button"
                          disabled={busy || roleDrafts[member.memberId] === member.role}
                          onClick={() => void handleChangeRole(member)}
                        >
                          Update role
                        </button>
                      </div>
                    )}
                    <div className="settings-card-actions">
                      {member.canSignOutDevices && (
                        <button
                          type="button"
                          disabled={busy}
                          onClick={() => void handleRevokeMemberSessions(member)}
                        >
                          Sign out all devices
                        </button>
                      )}
                      {member.canRemove && (
                        <button
                          type="button"
                          className="button-danger"
                          disabled={busy}
                          onClick={() => setConfirmDialog({ kind: "remove_member", member })}
                        >
                          Remove member
                        </button>
                      )}
                      {member.isCurrentUser && member.role !== "primary" && (
                        <button
                          type="button"
                          className="button-danger"
                          disabled={busy}
                          onClick={() => setConfirmDialog({ kind: "leave_workspace" })}
                        >
                          Leave workspace
                        </button>
                      )}
                    </div>
                  </div>
                </details>
              );
            })}
          </div>
        </section>
      )}

      {overview && canManage && (
        <section className="settings-card" aria-labelledby="invite-member-heading">
          <h3 id="invite-member-heading">Invite team member</h3>
          <form onSubmit={(event) => void handleInviteSubmit(event)} data-testid="team-invite-form">
            <div className="settings-field-row">
              <label htmlFor="invite-email">Email</label>
              <input
                id="invite-email"
                type="email"
                required
                maxLength={254}
                value={inviteEmail}
                onChange={(event) => setInviteEmail(event.target.value)}
                placeholder="teammate@example.com"
              />
            </div>
            <div className="settings-field-row">
              <label htmlFor="invite-display-name">Display name (optional)</label>
              <input
                id="invite-display-name"
                type="text"
                maxLength={120}
                value={inviteDisplayName}
                onChange={(event) => setInviteDisplayName(event.target.value)}
                placeholder="Jane Doe"
              />
            </div>
            <div className="settings-field-row">
              <label htmlFor="invite-role">Role</label>
              <select
                id="invite-role"
                value={inviteRole}
                onChange={(event) =>
                  setInviteRole(event.target.value as Exclude<MemberRole, "primary">)
                }
              >
                {isPrimary && <option value="administrator">Administrator</option>}
                <option value="editor">Editor</option>
                <option value="reader">Reader</option>
              </select>
            </div>
            <div className="settings-card-actions">
              <button
                type="submit"
                className="primary-action"
                disabled={busy || overview.seats.totalCount >= overview.seats.maxMembers}
              >
                {busy ? "Creating invite…" : "Create invite link"}
              </button>
            </div>
          </form>

          {issuedInvite && (
            <div
              className="team-invite-link-panel"
              role="region"
              aria-label="Copy-once invite link"
              data-testid="team-invite-link-panel"
            >
              <p>
                <strong>One-time invite link ({roleLabel(issuedInvite.role)}):</strong>
              </p>
              <p className="ui-muted">
                This link is shown only once and expires in 7 days. Share it securely with the
                invited member — they must sign in with <strong>{issuedInvite.email}</strong>.
              </p>
              <code data-testid="team-invite-url">{issuedInvite.inviteUrl}</code>
              <div className="settings-card-actions">
                <button type="button" onClick={() => void copyInviteUrl()}>
                  Copy link
                </button>
                <button type="button" onClick={() => setIssuedInvite(null)}>
                  Hide link
                </button>
              </div>
              {copyStatus && <p role="status">{copyStatus}</p>}
            </div>
          )}
        </section>
      )}

      {overview && canManage && (
        <section
          className="settings-card"
          aria-labelledby="pending-invites-heading"
          data-testid="team-pending-invites"
        >
          <h3 id="pending-invites-heading">Pending invites</h3>
          {overview.pendingInvites.length === 0 ? (
            <p className="ui-muted">No pending invitations.</p>
          ) : (
            <ul className="result-card-list">
              {overview.pendingInvites.map((invite) => (
                <li key={invite.inviteId} className="child-record-card">
                  <header className="child-record-heading">
                    <strong>{invite.email}</strong>
                    <span className="record-pill">{roleLabel(invite.role)}</span>
                  </header>
                  <p className="ui-muted">
                    Invited by {invite.invitedByName} · Expires {formatDateTime(invite.expiresAt)}
                  </p>
                  <div className="settings-card-actions">
                    {invite.canReissue && (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => void handleReissueInvite(invite)}
                      >
                        Reissue link
                      </button>
                    )}
                    {invite.canRevoke && (
                      <button
                        type="button"
                        className="button-danger"
                        disabled={busy}
                        onClick={() => void handleRevokeInvite(invite)}
                      >
                        Revoke invite
                      </button>
                    )}
                  </div>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}

      {overview && isPrimary && (
        <section
          id="primary-custody"
          className="settings-card"
          aria-labelledby="primary-custody-heading"
          data-testid="team-primary-custody"
        >
          <h3 id="primary-custody-heading">Primary custody</h3>
          <details open={Boolean(overview.pendingPrimaryTransfer)}>
            <summary>Transfer Primary ownership</summary>
            <p className="ui-muted">
              Transferring Primary ownership requires fresh Google verification by both you and the
              recipient. Upon acceptance, you will become an Administrator.
            </p>
            {overview.pendingPrimaryTransfer ? (
              <div>
                <p role="status">
                  Pending transfer to{" "}
                  <strong>{overview.pendingPrimaryTransfer.toMemberName}</strong> (expires{" "}
                  {formatDateTime(overview.pendingPrimaryTransfer.expiresAt)}).
                </p>
                {overview.pendingPrimaryTransfer.canCancel && (
                  <button
                    type="button"
                    className="button-danger"
                    disabled={busy}
                    onClick={() =>
                      void handleCancelTransfer(overview.pendingPrimaryTransfer!.transferId)
                    }
                  >
                    Cancel pending transfer
                  </button>
                )}
              </div>
            ) : eligibleTransferTargets.length === 0 ? (
              <p className="ui-muted">
                Invite and activate another team member before transferring Primary ownership.
              </p>
            ) : activeChallenge?.kind === "initiate_transfer" ? (
              <form onSubmit={(event) => void handleCompleteInitiateTransfer(event)}>
                <div className="settings-field-row">
                  <label htmlFor="initiate-grant-input">Fresh Google verification grant</label>
                  <input
                    id="initiate-grant-input"
                    type="text"
                    required
                    value={recentAuthGrant}
                    onChange={(event) => setRecentAuthGrant(event.target.value)}
                    placeholder="Populated automatically after Google verification"
                  />
                </div>
                <div className="settings-card-actions">
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => launchStepUpPopup(activeChallenge)}
                  >
                    Open Google verification
                  </button>
                  <button
                    type="submit"
                    className="primary-action"
                    disabled={busy || !recentAuthGrant.trim()}
                  >
                    {busy ? "Sending offer…" : "Send Primary transfer offer"}
                  </button>
                  <button type="button" disabled={busy} onClick={clearStepUpState}>
                    Cancel
                  </button>
                </div>
              </form>
            ) : (
              <div>
                <div className="settings-field-row">
                  <label htmlFor="transfer-target-select">New Primary owner</label>
                  <select
                    id="transfer-target-select"
                    value={selectedTransferTarget}
                    onChange={(event) => setTransferTargetId(event.target.value)}
                  >
                    {eligibleTransferTargets.map((member) => (
                      <option key={member.memberId} value={member.memberId}>
                        {member.displayName} ({roleLabel(member.role)})
                      </option>
                    ))}
                  </select>
                </div>
                {eligibleAdmins.length > 0 && (
                  <p className="ui-muted">
                    When Administrators exist, Primary ownership must be transferred to an active
                    Administrator.
                  </p>
                )}
                <div className="settings-card-actions">
                  <button
                    type="button"
                    className="primary-action"
                    disabled={busy || !selectedTransferTarget}
                    onClick={() => {
                      setTransferTargetId(selectedTransferTarget);
                      void handleBeginInitiateTransfer(selectedTransferTarget);
                    }}
                  >
                    Start Primary transfer
                  </button>
                </div>
              </div>
            )}
          </details>
        </section>
      )}

      <OrphanedReconciliationsSection
        refreshToken={orphanRefreshToken}
        onRequestClose={(record, title) =>
          setConfirmDialog({ kind: "close_orphan", record, title })
        }
      />

      <TeamConfirmDialog
        state={confirmDialog}
        busy={busy}
        onCancel={() => {
          if (!busy) setConfirmDialog(null);
        }}
        onConfirm={() => void executeConfirmedAction()}
      />
    </div>
  );
}
