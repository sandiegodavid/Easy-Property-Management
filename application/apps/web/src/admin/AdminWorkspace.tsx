import { ProvisionProgress } from "./ProvisionProgress";
import { AdminTeamBreakGlass } from "./AdminTeamBreakGlass";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ReviewedOperator, pendingAdmission, admissionKey } from "./ReviewedOperator";
import { AdminRecovery } from "./AdminRecovery";
import {
  formatEnvironmentLabel,
  formatWorkspaceUrl,
  LocalEnvironmentNotice,
} from "./LocalEnvironmentNotice";
import {
  AdminApiError,
  adminFetch,
  formatMegabytes,
  formatProtectionLabel,
  formatTimestamp,
  type AdminBootstrapResponse,
  type AdminDetailResponse,
  type AdminListResponse,
  type AdminSession,
  type IntegrityInspectionResponse,
  type IntegrityRemediationResponse,
  type IntegritySuggestedAction,
  type IssuedInvitationResponse,
  type OperationOutcome,
  type OperatorSummary,
  type StorageBudgetResponse,
} from "./admin-api";

type ViewState =
  | { kind: "list" }
  | { kind: "add" }
  | { kind: "detail"; operatorId: string }
  | { kind: "recovery" };

interface AddFormDraft {
  displayName: string;
  email: string;
  slug: string;
  supportContact: string;
  releaseId: string;
  initialData: "empty" | "synthetic";
  seedBundle: string;
}

function createKey(prefix: string): string {
  const random =
    typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
      ? crypto.randomUUID()
      : `${Date.now()}`;
  return `${prefix}-${random}`;
}

function ProvisioningStatus({
  status,
}: {
  status: AdminBootstrapResponse["provisioning"] | undefined;
}) {
  if (!status) return null;
  const local = status.environment === "local_docker";
  const workerLabel = status.workerHealth === "verified" ? "Worker verified" : "Worker unverified";
  if (status.automationMode === "review")
    return (
      <section className="status-banner" aria-label="Provisioning status">
        <LocalEnvironmentNotice local={local} />
        <p role="status">
          {status.blockers.length ? status.blockers.join(" ") : "Ready for review"}
        </p>
      </section>
    );
  return (
    <section className="status-banner" aria-label="Provisioning prerequisites">
      <LocalEnvironmentNotice local={local} />
      <details>
        <summary>Automatic onboarding disabled · {status.blockers.length} setup checks</summary>
        <p>
          {local ? "Local only · Test inbox" : "Hosted · Transactional email"} · {workerLabel}
        </p>
        <ul>
          {status.blockers.map((reason) => (
            <li key={reason}>{reason}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

function formatShortDigest(digest?: string | null): string | null {
  if (!digest) return null;
  const clean = digest.replace(/^sha256:/, "").trim();
  return clean ? clean.slice(0, 12) : null;
}

function formatReleaseRef(ref: string | null | undefined, id: string): string {
  const trimmed = ref?.trim();
  return trimmed ? trimmed : id.slice(0, 8);
}

interface FormattedOperatorRelease {
  tablePrimary: string;
  tableSecondary: string | null;
  statusLabel: string | null;
  runningLabel: string | null;
  runningDigestShort: string | null;
  targetLabel: string;
  targetDigestShort: string | null;
  showTargetSeparately: boolean;
}

function formatOperatorRelease(op: OperatorSummary): FormattedOperatorRelease {
  const targetLabel = formatReleaseRef(op.release_artifact_ref, op.release_id);
  const targetDigestShort = formatShortDigest(op.release_artifact_digest);
  const hasObserved = Boolean(op.observed_release_id);
  const runningLabel = op.observed_release_id
    ? formatReleaseRef(op.observed_release_artifact_ref, op.observed_release_id)
    : null;
  const runningDigestShort = formatShortDigest(op.observed_release_artifact_digest);
  const mismatched = hasObserved && op.observed_release_id !== op.release_id;
  const state = op.deployment_state ?? null;

  if (state === "needs_attention" || state === "unknown") {
    const statusLabel = state === "needs_attention" ? "Needs attention" : "Status unknown";
    return {
      tablePrimary: statusLabel,
      tableSecondary: runningLabel
        ? `Running ${runningLabel} · Target ${targetLabel}`
        : `Target ${targetLabel}`,
      statusLabel,
      runningLabel,
      runningDigestShort,
      targetLabel,
      targetDigestShort,
      showTargetSeparately: true,
    };
  }
  if (state === "applying") {
    return {
      tablePrimary: "Updating",
      tableSecondary: runningLabel
        ? `Running ${runningLabel} → ${targetLabel}`
        : `Target ${targetLabel}`,
      statusLabel: "Updating",
      runningLabel,
      runningDigestShort,
      targetLabel,
      targetDigestShort,
      showTargetSeparately: true,
    };
  }
  if (state === "pending" || (!hasObserved && state !== "applied")) {
    return {
      tablePrimary: state === "pending" ? "Pending" : targetLabel,
      tableSecondary: state === "pending" ? `Target ${targetLabel}` : targetDigestShort,
      statusLabel: state === "pending" ? "Pending" : null,
      runningLabel: null,
      runningDigestShort: null,
      targetLabel,
      targetDigestShort,
      showTargetSeparately: true,
    };
  }
  if (mismatched && runningLabel) {
    return {
      tablePrimary: runningLabel,
      tableSecondary: `Target ${targetLabel}`,
      statusLabel: "Out of sync",
      runningLabel,
      runningDigestShort,
      targetLabel,
      targetDigestShort,
      showTargetSeparately: true,
    };
  }
  return {
    tablePrimary: runningLabel ?? targetLabel,
    tableSecondary: runningDigestShort ?? targetDigestShort,
    statusLabel: null,
    runningLabel: runningLabel ?? targetLabel,
    runningDigestShort: runningDigestShort ?? targetDigestShort,
    targetLabel,
    targetDigestShort,
    showTargetSeparately: false,
  };
}

type Snapshot<T> = { key: object; data?: T; error?: string; pending: boolean };

// A snapshot is valid only for its request path and latest refresh.
function useAdminSnapshot<T>(
  path: string | null,
  lifetime: (data: T) => number | null | undefined,
) {
  const key = useMemo(() => ({ path }), [path]);
  const [snapshot, setSnapshot] = useState<Snapshot<T>>();
  const sequence = useRef<symbol | null>(null);
  const timer = useRef<number | undefined>(undefined);
  const refresh = useCallback(
    async function read() {
      if (!path || document.visibilityState !== "visible") return;
      const request = Symbol();
      sequence.current = request;
      window.clearTimeout(timer.current);
      const started = Date.now();
      setSnapshot((previous) => ({
        key,
        pending: true,
        data: previous?.key === key ? previous.data : undefined,
      }));
      try {
        const data = await adminFetch<T>(path);
        if (request !== sequence.current || document.visibilityState !== "visible") return;
        const ttl = lifetime(data);
        const remaining = ttl == null ? null : ttl - (Date.now() - started);
        if (remaining !== null && remaining <= 0) {
          setSnapshot({ key, pending: true });
          timer.current = window.setTimeout(() => void read(), 250);
          return;
        }
        setSnapshot({ key, data, pending: false });
        if (remaining !== null) timer.current = window.setTimeout(() => void read(), remaining);
      } catch (error) {
        if (request === sequence.current)
          setSnapshot((previous) => ({
            key,
            data: previous?.key === key ? previous.data : undefined,
            pending: false,
            error: error instanceof Error ? error.message : "Snapshot unavailable.",
          }));
      }
    },
    [key, path, lifetime],
  );
  useEffect(() => {
    if (!path) return;
    let active = true;
    function resume() {
      if (!active) return;
      if (document.visibilityState === "visible") void refresh();
      else {
        sequence.current = null;
        window.clearTimeout(timer.current);
      }
    }
    void Promise.resolve().then(() => {
      if (active) void refresh();
    });
    document.addEventListener("visibilitychange", resume);
    window.addEventListener("pageshow", resume);
    return () => {
      active = false;
      sequence.current = null;
      window.clearTimeout(timer.current);
      document.removeEventListener("visibilitychange", resume);
      window.removeEventListener("pageshow", resume);
    };
  }, [path, refresh]);
  const current = snapshot?.key === key ? snapshot : undefined;
  return { data: current?.data, error: current?.error, pending: current?.pending ?? true, refresh };
}

function listLifetime(data: AdminListResponse) {
  return data.unit_totals?.expires_in_ms;
}
function detailLifetime(data: AdminDetailResponse) {
  return data.operator.units?.expires_in_ms;
}

function UnitUsage({
  operator,
  unverified = false,
}: {
  operator: OperatorSummary;
  unverified?: boolean;
}) {
  const { units, effective_plan_code: plan, effective_max_units: limit } = operator;
  if (!units || units.state === "unavailable" || units.active_units === null)
    return (
      <span>
        Usage unavailable{plan && (limit === null ? " · Unlimited" : ` · Limit of ${limit}`)}
      </span>
    );
  return (
    <>
      {units.review_required && !unverified && units.state === "known" && (
        <strong>Admin review required · Over limit for 30 days</strong>
      )}
      <strong>
        {units.active_units}
        {plan && (limit === null ? " · Unlimited" : ` of ${limit}`)}
      </strong>
      <div>
        {unverified || units.state === "stale" ? "Stale · Last known" : "Known"} ·{" "}
        {formatTimestamp(units.measured_at)}
      </div>
    </>
  );
}

export function AdminWorkspace({
  session,
  onSessionRefresh,
  onEnvironmentChange,
}: {
  session: AdminSession;
  onSessionRefresh?: (next: AdminSession) => void;
  onEnvironmentChange?: (env: "hosted" | "local_docker") => void;
}) {
  const [view, changeView] = useState<ViewState>(() => ({
    kind: "list",
  }));
  const currentView = useRef(view);
  function setView(next: ViewState) {
    currentView.current = next;
    setDetailBusy(false);
    changeView(next);
    resetInspection();
  }
  const [bootstrap, setBootstrap] = useState<AdminBootstrapResponse | null>(null);
  const [bootstrapError, setBootstrapError] = useState("");
  const [storageBudget, setStorageBudget] = useState<StorageBudgetResponse | null>(null);
  const [search, setSearch] = useState("");
  const [setupFilter, setSetupFilter] = useState("all");
  const [accessFilter, setAccessFilter] = useState("all");
  const [cursor, setCursor] = useState<string | null>(null);

  const [draft, setDraft] = useState<AddFormDraft>({
    displayName: "",
    email: "",
    slug: "",
    supportContact: "",
    releaseId: "",
    initialData: "empty",
    seedBundle: "",
  });
  const [draftKey, setDraftKey] = useState(() => createKey("create-operator"));
  const [submittingAdd, setSubmittingAdd] = useState(false);
  const [addFeedback, setAddFeedback] = useState("");

  const params = new URLSearchParams({
    limit: "20",
    setup_state: setupFilter,
    access_state: accessFilter,
  });
  if (search.trim()) params.set("search", search.trim());
  if (cursor) params.set("cursor", cursor);
  const directory = useAdminSnapshot(
    view.kind === "list" ? `/api/admin/operators?${params}` : null,
    listLifetime,
  );
  const { pending: loadingList, error: listError } = directory;
  const listData = loadingList || listError ? undefined : directory.data;
  const record = useAdminSnapshot(
    view.kind === "detail" ? `/api/admin/operators/${view.operatorId}` : null,
    detailLifetime,
  );
  const detail =
    view.kind === "detail" && record.data?.operator.operator_id === view.operatorId
      ? record.data
      : undefined;
  const detailError = record.data && !detail ? "Unexpected operator" : record.error;
  const [detailBusy, setDetailBusy] = useState(false);
  const [detailStatus, setDetailStatus] = useState("");
  const [issuedInvite, setIssuedInvite] = useState<IssuedInvitationResponse | null>(null);
  const [inviteDelivered, setInviteDelivered] = useState(false);
  const [repairConfirmChecked, setRepairConfirmChecked] = useState(false);
  const [repairKey, setRepairKey] = useState(() => createKey("repair-runtime"));
  const [repairOperation, setRepairOperation] = useState<OperationOutcome | null>(null);
  const [integrityReport, setIntegrityReport] = useState<IntegrityInspectionResponse | null>(null);
  const [integrityError, setIntegrityError] = useState("");
  const [integrityBusy, setIntegrityBusy] = useState(false);
  const [integrityStatus, setIntegrityStatus] = useState("");
  const [consentRef, setConsentRef] = useState("");
  const [approvalReason, setApprovalReason] = useState("");
  const [remedyConfirmed, setRemedyConfirmed] = useState(false);
  const [repairTarget, setRepairTarget] = useState("");
  const [remedyKey, setRemedyKey] = useState(() => crypto.randomUUID());
  function resetInspection() {
    setIntegrityReport(null);
    setIntegrityError("");
    setIntegrityStatus("");
    setIntegrityBusy(false);
    selectRepair("");
  }
  function selectRepair(key: string) {
    setRepairTarget(key);
    setConsentRef("");
    setApprovalReason("");
    setRemedyConfirmed(false);
    setRemedyKey(crypto.randomUUID());
  }
  const sectionHeading = useRef<HTMLHeadingElement>(null);

  const loadBootstrap = useCallback(async () => {
    try {
      const data = await adminFetch<AdminBootstrapResponse>("/api/admin/bootstrap");
      setBootstrap(data);
      if (data.provisioning?.environment) {
        onEnvironmentChange?.(data.provisioning.environment);
      }
      setBootstrapError("");
      setDraft((prev) => ({
        ...prev,
        releaseId: prev.releaseId || data.qualifiedOperatorReleases[0]?.release_id || "",
      }));
    } catch (error) {
      setBootstrapError(
        error instanceof Error ? error.message : "Deployment metadata is unavailable.",
      );
    }
  }, [onEnvironmentChange]);

  const budgetSeqRef = useRef(0);

  const loadStorageBudget = useCallback(() => {
    const seq = ++budgetSeqRef.current;
    return adminFetch<StorageBudgetResponse>("/api/admin/storage-budget").then(
      (data) => {
        if (seq === budgetSeqRef.current) setStorageBudget(data);
      },
      () => {
        if (seq === budgetSeqRef.current) setStorageBudget(null);
      },
    );
  }, []);

  async function loadDetail(operatorId: string) {
    if (currentView.current !== view || view.kind !== "detail" || view.operatorId !== operatorId)
      return;
    void loadStorageBudget();
    await record.refresh();
  }

  useEffect(() => {
    let active = true;
    void adminFetch<AdminBootstrapResponse>("/api/admin/bootstrap").then(
      (data) => {
        if (!active) return;
        if (pendingAdmission(data)) {
          currentView.current = { kind: "add" };
          changeView(currentView.current);
        }
        setBootstrap(data);
        setBootstrapError("");
        setDraft((prev) => ({
          ...prev,
          releaseId: prev.releaseId || data.qualifiedOperatorReleases[0]?.release_id || "",
        }));
      },
      (error: unknown) => {
        if (!active) return;
        setBootstrapError(
          error instanceof Error ? error.message : "Deployment metadata is unavailable.",
        );
      },
    );
    return () => {
      active = false;
    };
  }, []);

  useEffect(() => {
    if (view.kind === "list" || view.kind === "detail")
      void Promise.resolve().then(loadStorageBudget);
  }, [view, loadStorageBudget]);

  useEffect(() => {
    sectionHeading.current?.focus();
  }, [view]);

  async function submitAdd(event: React.FormEvent) {
    event.preventDefault();
    if (!bootstrap?.freePolicy || !bootstrap.admissionCommitment) {
      setAddFeedback("Pinned Free policy or host capacity profile is unavailable.");
      return;
    }
    setSubmittingAdd(true);
    setAddFeedback("");
    try {
      const outcome = await adminFetch<{ operation: { operation_id: string } }>(
        "/api/admin/operators",
        {
          method: "POST",
          csrf: session.csrfToken,
          body: {
            idempotencyKey: draftKey,
            expectedRevision: bootstrap.registryGeneration,
            displayName: draft.displayName.trim(),
            email: draft.email.trim(),
            slug: draft.slug.trim().toLowerCase(),
            supportContact: draft.supportContact.trim(),
            releaseId: draft.releaseId,
            policyId: bootstrap.freePolicy.policy_id,
            admissionCommitment: bootstrap.admissionCommitment,
            initialData: draft.initialData,
            seedBundle: draft.initialData === "synthetic" ? draft.seedBundle.trim() || null : null,
          },
        },
      );
      setAddFeedback(
        `Operator queued for manual provisioning (operation ${outcome.operation.operation_id}).`,
      );
      setDraft({
        displayName: "",
        email: "",
        slug: "",
        supportContact: draft.supportContact,
        releaseId: bootstrap.qualifiedOperatorReleases[0]?.release_id || "",
        initialData: "empty",
        seedBundle: "",
      });
      setDraftKey(createKey("create-operator"));
      await loadBootstrap();
      setCursor(null);
      setView({ kind: "list" });
    } catch (error) {
      if (error instanceof AdminApiError && error.status === 409) {
        void loadBootstrap();
      }
      if (error instanceof AdminApiError && error.limitingResources.length > 0) {
        setAddFeedback(
          `${error.message} Limiting resources: ${error.limitingResources.join(", ")}.`,
        );
      } else {
        setAddFeedback(
          error instanceof Error
            ? error.message
            : "Creation outcome is uncertain. Keep your input and check the directory before retrying.",
        );
      }
    } finally {
      setSubmittingAdd(false);
    }
  }

  async function handleRefreshSource() {
    if (!detail) return;
    setDetailBusy(true);
    setDetailStatus("");
    try {
      const outcome = await adminFetch<{ state: string; error_code?: string | null }>(
        `/api/admin/operators/${detail.operator.operator_id}/refresh`,
        {
          method: "POST",
          csrf: session.csrfToken,
          body: {
            idempotencyKey: createKey("refresh-source"),
            expectedRevision: detail.operatorRevision ?? detail.operator.operation?.revision ?? 1,
          },
        },
      );
      if (currentView.current !== view) return;
      setDetailStatus(
        outcome.state === "succeeded"
          ? "Source observation refreshed."
          : `Source refresh needs attention (${outcome.error_code ?? "source_unreachable"}).`,
      );
      await loadDetail(detail.operator.operator_id);
    } catch (error) {
      if (currentView.current !== view) return;
      setDetailStatus(error instanceof Error ? error.message : "Source refresh failed.");
    } finally {
      if (currentView.current === view) setDetailBusy(false);
    }
  }

  async function handleIssueInvitation() {
    if (!detail) return;
    setDetailBusy(true);
    setDetailStatus("");
    setInviteDelivered(false);
    try {
      const issued = await adminFetch<IssuedInvitationResponse>(
        `/api/admin/operators/${detail.operator.operator_id}/invitations`,
        {
          method: "POST",
          csrf: session.csrfToken,
          body: {
            idempotencyKey: createKey("issue-invitation"),
            expectedRevision: detail.operatorRevision ?? detail.operator.operation?.revision ?? 1,
          },
        },
      );
      if (currentView.current !== view) return;
      setIssuedInvite(issued);
      setDetailStatus("Invitation issued. Share the one-time link and confirm delivery.");
      await loadDetail(detail.operator.operator_id);
    } catch (error) {
      if (currentView.current !== view) return;
      setDetailStatus(error instanceof Error ? error.message : "Invitation could not be issued.");
    } finally {
      if (currentView.current === view) setDetailBusy(false);
    }
  }

  async function handleMarkDelivered() {
    if (!detail || !issuedInvite?.invitationId) return;
    setDetailBusy(true);
    try {
      await adminFetch(
        `/api/admin/operators/${detail.operator.operator_id}/invitations/${issuedInvite.invitationId}/delivered`,
        {
          method: "POST",
          csrf: session.csrfToken,
          body: { expectedRevision: 1 },
        },
      );
      if (currentView.current !== view) return;
      setIssuedInvite(null);
      setInviteDelivered(true);
      setDetailStatus("Invitation marked delivered.");
    } catch (error) {
      if (currentView.current !== view) return;
      setDetailStatus(
        error instanceof Error ? error.message : "Could not confirm invitation delivery.",
      );
    } finally {
      if (currentView.current === view) setDetailBusy(false);
    }
  }

  async function handleRepairRuntime() {
    if (!detail || !repairConfirmChecked) return;
    const op = detail.operator;
    if (!op.binding_id || typeof op.resource_generation !== "number") {
      setDetailStatus(
        "Runtime repair is unavailable because the operator binding metadata is missing.",
      );
      return;
    }
    setDetailBusy(true);
    setDetailStatus("");
    try {
      const outcome = await adminFetch<OperationOutcome>(
        `/api/admin/operators/${op.operator_id}/repair-runtime`,
        {
          method: "POST",
          csrf: session.csrfToken,
          body: {
            idempotencyKey: repairKey,
            expectedRevision: detail.operatorRevision ?? op.operation?.revision ?? 1,
            bindingId: op.binding_id,
            releaseId: op.release_id,
            expectedResourceGeneration: op.resource_generation,
          },
        },
      );
      if (currentView.current !== view) return;
      setRepairOperation(outcome);
      setRepairConfirmChecked(false);
      setRepairKey(createKey("repair-runtime"));
      setDetailStatus(
        `Runtime repair operation ${outcome.operation.operation_id} recorded (${outcome.state}).`,
      );
      await loadDetail(op.operator_id);
    } catch (error) {
      if (currentView.current !== view) return;
      setDetailStatus(
        error instanceof Error
          ? error.message
          : "Runtime repair outcome is uncertain. Check operation status before retrying.",
      );
    } finally {
      if (currentView.current === view) setDetailBusy(false);
    }
  }

  async function handleCheckOperationStatus(operationId: string) {
    setDetailBusy(true);
    setDetailStatus("");
    try {
      const outcome = await adminFetch<OperationOutcome>(`/api/admin/operations/${operationId}`);
      if (currentView.current !== view) return;
      setRepairOperation(outcome);
      setDetailStatus(
        `Operation ${outcome.operation.operation_id} (${outcome.operation.kind}): ${outcome.state}${outcome.error_code ? ` (${outcome.error_code})` : ""}.`,
      );
    } catch (error) {
      if (currentView.current !== view) return;
      setDetailStatus(error instanceof Error ? error.message : "Could not look up operation.");
    } finally {
      if (currentView.current === view) setDetailBusy(false);
    }
  }

  if (view.kind === "recovery") {
    return (
      <AdminRecovery
        session={session}
        onBack={() => {
          setView({ kind: "list" });
        }}
      />
    );
  }

  if (view.kind === "add" && !bootstrap)
    return (
      <div role="status">
        {bootstrapError || "Checking deployment…"}
        {bootstrapError && <button onClick={() => void loadBootstrap()}>Resume check</button>}
      </div>
    );
  if (
    view.kind === "add" &&
    bootstrap &&
    (pendingAdmission(bootstrap) || bootstrap.provisioning?.automationMode === "review")
  ) {
    return (
      <ReviewedOperator
        key={admissionKey(bootstrap)}
        bootstrap={bootstrap}
        session={session}
        onSessionRefresh={onSessionRefresh}
        reload={loadBootstrap}
        cancel={() => setView({ kind: "list" })}
        open={(operatorId) => {
          setDetailStatus("Capacity reserved. Access stays off until verification and claim.");
          setCursor(null);
          setView({ kind: "detail", operatorId });
          void loadBootstrap();
        }}
      />
    );
  }
  if (view.kind === "add") {
    return (
      <div className="admin-panel">
        <button
          type="button"
          className="link-button"
          onClick={() => {
            setView({ kind: "list" });
          }}
        >
          ← Back to operators
        </button>
        <h2 tabIndex={-1} ref={sectionHeading}>
          Add operator
        </h2>
        <ProvisioningStatus status={bootstrap?.provisioning} />
        <div className="summary-strip" aria-label="Plan and capacity summary">
          <p>
            <strong>Plan:</strong> Free pilot (unmetered fair-use evidence storage)
          </p>
          <p>
            <strong>Host capacity:</strong>{" "}
            {bootstrap?.capacity.available
              ? `${bootstrap.capacity.profileRef} (snapshot r${bootstrap.capacity.snapshotRevision}, ${bootstrap.capacity.commitmentCount} commitments)`
              : "Capacity observation unavailable"}
          </p>
        </div>
        {bootstrapError && (
          <div className="action-row" role="alert">
            <span>{bootstrapError}</span>
            <button type="button" className="secondary" onClick={() => void loadBootstrap()}>
              Retry metadata
            </button>
          </div>
        )}
        {addFeedback && <p role="alert">{addFeedback}</p>}
        <form
          onSubmit={(event) => {
            void submitAdd(event);
          }}
        >
          <label htmlFor="op-name">Display name</label>
          <input
            id="op-name"
            type="text"
            required
            maxLength={120}
            value={draft.displayName}
            onChange={(event) => setDraft({ ...draft, displayName: event.target.value })}
          />
          <label htmlFor="op-email">Invited email</label>
          <input
            id="op-email"
            type="email"
            required
            maxLength={254}
            value={draft.email}
            onChange={(event) => setDraft({ ...draft, email: event.target.value })}
          />
          <label htmlFor="op-slug">Workspace slug</label>
          <input
            id="op-slug"
            type="text"
            required
            maxLength={63}
            pattern="[a-z0-9](?:[a-z0-9-]*[a-z0-9])?"
            value={draft.slug}
            onChange={(event) => setDraft({ ...draft, slug: event.target.value })}
          />
          <label htmlFor="op-support">Support contact</label>
          <input
            id="op-support"
            type="email"
            required
            maxLength={254}
            value={draft.supportContact}
            onChange={(event) => setDraft({ ...draft, supportContact: event.target.value })}
          />
          <label htmlFor="op-release">Qualified Operator release</label>
          <select
            id="op-release"
            required
            value={draft.releaseId}
            onChange={(event) => setDraft({ ...draft, releaseId: event.target.value })}
          >
            {(bootstrap?.qualifiedOperatorReleases ?? []).map((rel) => (
              <option key={rel.release_id} value={rel.release_id}>
                {rel.artifact_ref} ({rel.release_id.slice(0, 8)})
              </option>
            ))}
          </select>
          <fieldset className="radio-group">
            <legend>Initial workspace data</legend>
            <label>
              <input
                type="radio"
                name="initialData"
                value="empty"
                checked={draft.initialData === "empty"}
                onChange={() => setDraft({ ...draft, initialData: "empty", seedBundle: "" })}
              />{" "}
              Empty workspace (default)
            </label>
            <label>
              <input
                type="radio"
                name="initialData"
                value="synthetic"
                checked={draft.initialData === "synthetic"}
                onChange={() => setDraft({ ...draft, initialData: "synthetic" })}
              />{" "}
              Synthetic sample portfolio
            </label>
          </fieldset>
          {draft.initialData === "synthetic" && (
            <>
              <label htmlFor="op-seed">Pinned seed bundle reference</label>
              <input
                id="op-seed"
                type="text"
                required
                placeholder="synthetic-demo-v1:<sha256>"
                value={draft.seedBundle}
                onChange={(event) => setDraft({ ...draft, seedBundle: event.target.value })}
              />
            </>
          )}
          <div className="action-row">
            <button type="submit" disabled={submittingAdd || !session.csrfToken}>
              {submittingAdd ? "Creating operator…" : "Create operator"}
            </button>
          </div>
        </form>
      </div>
    );
  }

  if (view.kind === "detail") {
    const op = detail?.operator.operator_id === view.operatorId ? detail.operator : undefined;
    const inviteAction = detail?.actions.find((a) => a.action === "admin_reissue_invitation");
    const claimUrl =
      op && issuedInvite?.invitationId && issuedInvite.token && bootstrap
        ? `https://${op.slug}.${bootstrap.publicBaseDomain}/auth/start#invitation=${encodeURIComponent(issuedInvite.invitationId)}&token=${encodeURIComponent(issuedInvite.token)}`
        : null;
    return (
      <div className="admin-panel">
        <button
          type="button"
          className="link-button"
          onClick={() => {
            setIssuedInvite(null);
            setInviteDelivered(false);
            setDetailStatus("");
            setView({ kind: "list" });
          }}
        >
          ← Back to operators
        </button>
        <h2 tabIndex={-1} ref={sectionHeading}>
          {op ? op.display_name : "Operator details"}
        </h2>
        {detailError && (
          <p role="alert">
            {detailError}{" "}
            <button type="button" onClick={() => void record.refresh()}>
              Retry
            </button>
          </p>
        )}
        {detailStatus && <p role="status">{detailStatus}</p>}
        {op && detail && (
          <div className="detail-grid">
            {op.provision_operation_id && (
              <ProvisionProgress
                key={op.provision_operation_id}
                id={op.provision_operation_id}
                csrf={session.csrfToken}
                workspaceScheme={bootstrap?.provisioning?.workspaceScheme}
                workspaceHostSuffix={bootstrap?.provisioning?.workspaceHostSuffix}
              />
            )}
            <article className="card">
              <h3>Assignment & access</h3>
              <p>
                <strong>Slug:</strong> {op.slug}
              </p>
              <p>
                <strong>Workspace URL:</strong>{" "}
                {formatWorkspaceUrl(bootstrap?.provisioning, op.slug, bootstrap?.publicBaseDomain)}
              </p>
              {!op.provision_operation_id && (
                <p>
                  <strong>Setup state:</strong> {op.setup_state}
                </p>
              )}
              <p>
                <strong>Desired access:</strong> {op.desired_enabled ? "Enabled" : "Disabled"}
              </p>
              <p>
                <strong>Cached source access:</strong>{" "}
                {op.access.data
                  ? `${op.access.data.effective_enabled ? "Enabled" : "Disabled"} (${formatTimestamp(op.access.freshness?.as_of)})`
                  : "Unavailable"}
              </p>
              {(() => {
                const rel = formatOperatorRelease(op);
                return (
                  <>
                    <p>
                      <strong>Running release:</strong>{" "}
                      {rel.runningLabel ? (
                        <>
                          <code>{rel.runningLabel}</code>
                          {rel.runningDigestShort && (
                            <span className="muted"> ({rel.runningDigestShort})</span>
                          )}
                          {op.release_observed_at != null && (
                            <span className="muted">
                              {" "}
                              · observed {formatTimestamp(op.release_observed_at)}
                            </span>
                          )}
                        </>
                      ) : (
                        "Not yet observed"
                      )}
                    </p>
                    {rel.statusLabel && (
                      <p>
                        <strong>Deployment status:</strong> {rel.statusLabel}
                      </p>
                    )}
                    {rel.showTargetSeparately && (
                      <p>
                        <strong>Target release:</strong> <code>{rel.targetLabel}</code>
                        {rel.targetDigestShort && (
                          <span className="muted"> ({rel.targetDigestShort})</span>
                        )}
                      </p>
                    )}
                    <p className="muted">
                      <strong>Release ID:</strong> <code>{op.release_id}</code>
                    </p>
                  </>
                );
              })()}
            </article>

            <article className="card">
              <h3>Readiness checks ({detail.readiness.data?.state ?? "unavailable"})</h3>
              <ul className="gate-list">
                {(detail.readiness.data?.checks ?? []).map((gate) => (
                  <li key={gate.name}>
                    <strong>{gate.name}:</strong> {gate.state}
                  </li>
                ))}
              </ul>
            </article>

            <article className="card">
              <h3>Active units</h3>
              <UnitUsage operator={op} unverified={record.pending || Boolean(detailError)} />
            </article>
            {detail.subscription && (
              <article className="card" data-testid="admin-subscription-card">
                <h3>Subscription &amp; policy</h3>
                <p>
                  <strong>Effective policy:</strong>{" "}
                  {detail.subscription.effective_plan_code
                    ? `${detail.subscription.effective_plan_code} v${detail.subscription.effective_policy_version} · ${
                        detail.subscription.effective_max_units === null
                          ? "Unlimited"
                          : `${detail.subscription.effective_max_units} units`
                      } (${detail.subscription.effective_lifecycle}, rev ${detail.subscription.effective_policy_revision})`
                    : "Not confirmed yet"}
                </p>
                <p>
                  <strong>Delivery status:</strong>{" "}
                  <span data-testid="admin-subscription-status">
                    {detail.subscription.dispatch_status}
                  </span>
                </p>
                {detail.subscription.dispatch_status !== "confirmed" && (
                  <p>
                    <strong>Target policy:</strong>{" "}
                    {`${detail.subscription.desired_plan_code} v${detail.subscription.desired_policy_version} · ${
                      detail.subscription.desired_max_units === null
                        ? "Unlimited"
                        : `${detail.subscription.desired_max_units} units`
                    } (${detail.subscription.desired_lifecycle}, rev ${detail.subscription.desired_assignment_revision})`}
                  </p>
                )}
              </article>
            )}

            <article className="card">
              <h3>Internal storage &amp; protection</h3>
              <p>
                <strong>SQLite usage:</strong>{" "}
                {op.usage.data && typeof op.usage.data.sqlite_bytes === "number"
                  ? `${formatMegabytes(op.usage.data.sqlite_bytes)} (${formatTimestamp(op.usage.freshness?.as_of)})`
                  : "Unavailable"}
              </p>
              <p>
                <strong>R2 evidence (internal):</strong>{" "}
                {op.usage.data && typeof op.usage.data.r2_dedup_bytes === "number"
                  ? `${formatMegabytes(op.usage.data.r2_dedup_bytes)}${
                      typeof op.usage.data.r2_object_count === "number"
                        ? ` (${op.usage.data.r2_object_count} objects)`
                        : ""
                    }`
                  : "Unavailable"}
              </p>
              {(() => {
                const opAlerts = (storageBudget?.activeAlerts ?? []).filter(
                  (a) => a.scope === op.operator_id,
                );
                if (!opAlerts.length) return null;
                return (
                  <p role="status" data-testid="admin-operator-fair-use-alerts">
                    <strong>Fair-use alerts:</strong>{" "}
                    {opAlerts.map((a) => `${a.kind} (${a.severity})`).join(", ")}
                  </p>
                );
              })()}
              <p>
                <strong>Backup protection:</strong>{" "}
                {(() => {
                  const prot = formatProtectionLabel(op.protection);
                  return (
                    <>
                      <span aria-hidden="true">{prot.icon} </span>
                      {prot.label}
                      {prot.detail ? ` (${prot.detail})` : ""}
                    </>
                  );
                })()}
              </p>
              <button
                type="button"
                disabled={detailBusy || !session.csrfToken}
                onClick={() => {
                  void handleRefreshSource();
                }}
              >
                Refresh source
              </button>
            </article>

            <article className="card">
              <h3>Runtime repair</h3>
              <p className="muted">
                Replaces only the Operator container from a qualified image while retaining IDs,
                workspace files, access/recovery stores, and encryption key references. Does not
                create an empty database or restore customer data.
              </p>
              <label>
                <input
                  type="checkbox"
                  checked={repairConfirmChecked}
                  onChange={(event) => setRepairConfirmChecked(event.target.checked)}
                />{" "}
                I understand this stops and replaces the Operator runtime container only.
              </label>
              <div className="action-row">
                <button
                  type="button"
                  disabled={
                    detailBusy ||
                    !repairConfirmChecked ||
                    !session.csrfToken ||
                    !op.binding_id ||
                    typeof op.resource_generation !== "number"
                  }
                  onClick={() => {
                    void handleRepairRuntime();
                  }}
                >
                  Repair runtime
                </button>
                {!op.provision_operation_id &&
                  (repairOperation?.operation.operation_id ??
                    op.operation?.operation.operation_id) && (
                    <button
                      type="button"
                      className="secondary"
                      disabled={detailBusy}
                      onClick={() => {
                        const targetId =
                          repairOperation?.operation.operation_id ??
                          op.operation?.operation.operation_id;
                        if (targetId) void handleCheckOperationStatus(targetId);
                      }}
                    >
                      Check operation status
                    </button>
                  )}
              </div>
              {repairOperation && (
                <p>
                  <strong>Tracked operation:</strong> {repairOperation.operation.kind} —{" "}
                  {repairOperation.state} (<code>{repairOperation.operation.operation_id}</code>)
                </p>
              )}
            </article>

            {!op.provision_operation_id && (
              <article className="card">
                <h3>Manual provisioning & invitations</h3>
                {op.operation ? (
                  <p>
                    <strong>Latest operation:</strong> {op.operation.operation.kind} —{" "}
                    {op.operation.state} (<code>{op.operation.operation.operation_id}</code>)
                  </p>
                ) : (
                  <p>No operations recorded.</p>
                )}
                <button
                  type="button"
                  disabled={detailBusy || !inviteAction?.enabled || !session.csrfToken}
                  onClick={() => {
                    void handleIssueInvitation();
                  }}
                >
                  Issue / reissue invitation
                </button>
                {!inviteAction?.enabled && (
                  <p className="muted">
                    Invitation issuance is available once provisioning completes (ready_for_claim).
                  </p>
                )}
                {claimUrl && (
                  <div className="invite-box">
                    <p>
                      <strong>One-time claim link:</strong>
                    </p>
                    <code>{claimUrl}</code>
                    <button
                      type="button"
                      disabled={detailBusy}
                      onClick={() => {
                        void handleMarkDelivered();
                      }}
                    >
                      Mark delivered
                    </button>
                  </div>
                )}
                {inviteDelivered && <p>Delivery confirmed.</p>}
              </article>
            )}

            <article className="card">
              <h3>Workspace integrity & remediation</h3>
              <div className="action-row">
                <button
                  type="button"
                  className="secondary"
                  disabled={integrityBusy}
                  onClick={() => {
                    resetInspection();
                    setIntegrityBusy(true);
                    setIntegrityError("");
                    setIntegrityStatus("");
                    void adminFetch<IntegrityInspectionResponse>(
                      `/api/admin/operators/${op.operator_id}/integrity`,
                    )
                      .then((report) => {
                        if (currentView.current !== view) return;
                        setIntegrityReport(report);
                        setIntegrityStatus(
                          report.status === "ok"
                            ? "All modules healthy."
                            : `${report.degraded_modules.length} module(s) degraded.`,
                        );
                      })
                      .catch((error: unknown) => {
                        if (currentView.current !== view) return;
                        setIntegrityError(
                          error instanceof Error ? error.message : "Integrity inspection failed.",
                        );
                      })
                      .finally(() => {
                        if (currentView.current === view) setIntegrityBusy(false);
                      });
                  }}
                >
                  Inspect integrity
                </button>
                <button
                  type="button"
                  className="secondary"
                  disabled={integrityBusy || !session.csrfToken}
                  onClick={() => {
                    resetInspection();
                    setIntegrityBusy(true);
                    setIntegrityError("");
                    setIntegrityStatus("");
                    void adminFetch<IntegrityInspectionResponse>(
                      `/api/admin/operators/${op.operator_id}/integrity/check`,
                      {
                        method: "POST",
                        csrf: session.csrfToken,
                      },
                    )
                      .then((report) => {
                        if (currentView.current !== view) return;
                        setIntegrityReport(report);
                        setIntegrityStatus(
                          report.status === "ok"
                            ? "Re-check passed: all modules healthy."
                            : `Re-check complete: ${report.degraded_modules.length} module(s) degraded.`,
                        );
                      })
                      .catch((error: unknown) => {
                        if (currentView.current !== view) return;
                        setIntegrityError(
                          error instanceof Error ? error.message : "Integrity re-check failed.",
                        );
                      })
                      .finally(() => {
                        if (currentView.current === view) setIntegrityBusy(false);
                      });
                  }}
                >
                  Re-check live
                </button>
              </div>
              {integrityStatus && <p role="status">{integrityStatus}</p>}
              {integrityError && <p role="alert">{integrityError}</p>}
              {integrityReport && (
                <div>
                  <p>
                    <strong>Status:</strong> {integrityReport.status} ·{" "}
                    <strong>Pre-fix backup:</strong>{" "}
                    {integrityReport.backup_ready
                      ? `Verified (${integrityReport.last_point_id ?? "current"})`
                      : "Backup required before repair"}
                  </p>
                  {!integrityReport.backup_ready && integrityReport.degraded_modules.length > 0 && (
                    <p className="muted">
                      Capture a verified off-host backup first:{" "}
                      <code>
                        /opt/epm/pilot0/operator_backup_runner.py --slug {op.slug} --force
                      </code>
                    </p>
                  )}
                  {integrityReport.degraded_modules.map((mod) => (
                    <div key={mod.module} className="invite-box">
                      <p>
                        <strong>{mod.label}</strong> (<code>{mod.module}</code>, {mod.accessMode}) ·
                        Ref: <code>{mod.supportReference}</code>
                      </p>
                      <p>{mod.safeSummary}</p>
                      {mod.suggestedActions.map((action: IntegritySuggestedAction) => {
                        const key = JSON.stringify([
                          op.operator_id,
                          mod.module,
                          action.actionId,
                          action.targetId,
                          action.expectedTargetRevision,
                          action.findingDigest,
                        ]);
                        return (
                          <div key={key}>
                            <p>{action.summary}</p>
                            {repairTarget !== key ? (
                              <button disabled={integrityBusy} onClick={() => selectRepair(key)}>
                                Review repair
                              </button>
                            ) : (
                              <fieldset disabled={integrityBusy}>
                                <label>
                                  Written operator consent reference (H06 D10)
                                  <input
                                    type="text"
                                    value={consentRef}
                                    onChange={(event) => {
                                      setConsentRef(event.target.value);
                                      setRemedyConfirmed(false);
                                      setRemedyKey(crypto.randomUUID());
                                    }}
                                    placeholder="e.g. email-consent-2026-12-09"
                                  />
                                </label>
                                <label>
                                  Approval reason
                                  <input
                                    type="text"
                                    value={approvalReason}
                                    onChange={(event) => {
                                      setApprovalReason(event.target.value);
                                      setRemedyConfirmed(false);
                                      setRemedyKey(crypto.randomUUID());
                                    }}
                                    placeholder="Why this repair is approved"
                                  />
                                </label>
                                <label>
                                  <input
                                    type="checkbox"
                                    checked={remedyConfirmed}
                                    onChange={(event) => setRemedyConfirmed(event.target.checked)}
                                  />{" "}
                                  Confirm deterministic repair ({action.actionId}) on{" "}
                                  <code>{action.targetId}</code> (rev{" "}
                                  {action.expectedTargetRevision})
                                </label>
                                <button
                                  type="button"
                                  disabled={
                                    integrityBusy ||
                                    !integrityReport.backup_ready ||
                                    !remedyConfirmed ||
                                    !consentRef.trim() ||
                                    !approvalReason.trim() ||
                                    !session.csrfToken
                                  }
                                  onClick={() => {
                                    setIntegrityBusy(true);
                                    setIntegrityError("");
                                    setIntegrityStatus("");
                                    void adminFetch<IntegrityRemediationResponse>(
                                      `/api/admin/operators/${op.operator_id}/integrity/remediate`,
                                      {
                                        method: "POST",
                                        csrf: session.csrfToken,
                                        body: {
                                          actionId: action.actionId,
                                          targetId: action.targetId,
                                          expectedTargetRevision: action.expectedTargetRevision,
                                          expectedFindingDigest: action.findingDigest,
                                          consentReference: consentRef.trim(),
                                          approvalReason: approvalReason.trim(),
                                          idempotencyKey: remedyKey,
                                        },
                                      },
                                    )
                                      .then((reply) => {
                                        if (currentView.current !== view) return;
                                        if (reply.applied) {
                                          setIntegrityStatus(
                                            reply.recheck_cleared
                                              ? "Repair applied and module cleared live."
                                              : "Repair applied; remaining findings require review.",
                                          );
                                          setIntegrityReport((prev) =>
                                            prev
                                              ? {
                                                  ...prev,
                                                  status:
                                                    reply.remaining_degraded_modules.length > 0
                                                      ? "degraded"
                                                      : "ok",
                                                  degraded_modules:
                                                    reply.remaining_degraded_modules,
                                                }
                                              : prev,
                                          );
                                          selectRepair("");
                                        } else {
                                          setIntegrityError(
                                            reply.message ||
                                              reply.code ||
                                              "Repair was not applied.",
                                          );
                                        }
                                      })
                                      .catch((error: unknown) => {
                                        if (currentView.current !== view) return;
                                        setIntegrityError(
                                          error instanceof Error
                                            ? error.message
                                            : "Remediation failed.",
                                        );
                                      })
                                      .finally(() => {
                                        if (currentView.current === view) setIntegrityBusy(false);
                                      });
                                  }}
                                >
                                  Approve & apply repair
                                </button>
                              </fieldset>
                            )}
                          </div>
                        );
                      })}
                    </div>
                  ))}
                </div>
              )}
            </article>

            <AdminTeamBreakGlass
              key={op.operator_id}
              operatorId={op.operator_id}
              slug={op.slug}
              provisioning={bootstrap?.provisioning}
              publicBaseDomain={bootstrap?.publicBaseDomain}
              csrf={session.csrfToken}
              onSessionRefresh={onSessionRefresh}
              onMutated={() => void record.refresh()}
            />
          </div>
        )}
      </div>
    );
  }

  const items: OperatorSummary[] = listData?.directory.data?.items ?? [];
  const total = listData?.directory.data?.matching_total;
  return (
    <div className="admin-panel">
      <div className="toolbar">
        <h2 tabIndex={-1} ref={sectionHeading}>
          Operators{typeof total === "number" ? ` (${total})` : ""}
        </h2>
        {bootstrap?.provisioning && (
          <strong>{formatEnvironmentLabel(bootstrap.provisioning.environment)}</strong>
        )}
        <div className="action-row">
          <button
            type="button"
            disabled={
              !bootstrap?.provisioning ||
              (bootstrap.provisioning.environment === "local_docker" &&
                bootstrap.provisioning.automationMode !== "review")
            }
            onClick={() => {
              setAddFeedback("");
              void loadBootstrap();
              setView({ kind: "add" });
            }}
          >
            Add operator
          </button>
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setView({ kind: "recovery" });
            }}
          >
            Control recovery
          </button>
          <button
            type="button"
            className="secondary"
            disabled={loadingList}
            onClick={() => {
              void loadBootstrap();
              void loadStorageBudget();
              void directory.refresh();
            }}
          >
            Refresh list
          </button>
        </div>
      </div>

      <ProvisioningStatus status={bootstrap?.provisioning} />
      {bootstrapError && (
        <div className="action-row" role="status">
          <span>{bootstrapError}</span>
          <button type="button" className="secondary" onClick={() => void loadBootstrap()}>
            Retry metadata
          </button>
        </div>
      )}
      {listError && <p role="alert">{listError}</p>}

      <section
        className="summary-strip"
        aria-label="Pilot 0 cohort health, headroom, and maintenance overview"
        data-testid="admin-cohort-overview"
      >
        {(() => {
          const isProtected = (op: OperatorSummary) => {
            const p = op.protection.data;
            return (
              op.protection.state === "ready" &&
              p != null &&
              (p.state === "healthy" ||
                p.state === "unchanged" ||
                (p.status === "protected" && p.state !== "overdue" && p.state !== "unknown"))
            );
          };
          const protectedCount = items.filter(isProtected).length;
          const degradedCount = items.length - protectedCount;
          const totalLabel =
            typeof total === "number" ? `${total} operator${total === 1 ? "" : "s"}` : "—";
          return (
            <>
              <p>
                <strong>Cohort:</strong> {totalLabel} (page: {items.length} shown,{" "}
                {items.filter((op) => op.setup_state === "active").length} active,{" "}
                {items.filter((op) => op.setup_state === "needs_attention").length} needing
                attention)
              </p>
              <p>
                <strong>Protection health (this page):</strong> {protectedCount} protected,{" "}
                {degradedCount} degraded / unavailable
              </p>
            </>
          );
        })()}
        <p>
          <strong>Host headroom:</strong>{" "}
          {bootstrap?.capacity.available
            ? `${bootstrap.capacity.profileRef} (snapshot r${bootstrap.capacity.snapshotRevision}, ${bootstrap.capacity.commitmentCount} commitments)`
            : "Capacity review required"}
        </p>
        <p>
          <strong>Maintenance policy:</strong> Shared Pilot 0 announced window (Free pilot)
        </p>
        <div data-testid="admin-storage-budget-summary">
          <p>
            <strong>Cloud storage &amp; budget (internal):</strong>{" "}
            {storageBudget?.available && storageBudget.badge ? (
              <>
                <code>{storageBudget.badge}</code>
                {storageBudget.combinedTotalUsd && storageBudget.envelopeUsd
                  ? ` · $${storageBudget.combinedTotalUsd} / $${storageBudget.envelopeUsd} (${storageBudget.envelope ?? "envelope"})`
                  : ""}
              </>
            ) : (
              "Unavailable"
            )}
          </p>
          {storageBudget?.activeAlerts && storageBudget.activeAlerts.length > 0 && (
            <ul aria-label="Active storage and budget alerts">
              {storageBudget.activeAlerts.map((alert) => (
                <li key={`${alert.scope}:${alert.kind}`}>
                  <strong>{alert.kind}</strong> ({alert.severity}): {alert.summary}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <search className="filters" aria-label="Filter operators">
        <div className="field">
          <label htmlFor="filter-search">Search</label>
          <input
            id="filter-search"
            name="search"
            type="search"
            placeholder="Name, slug, or email"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            value={search}
            onChange={(event) => {
              setCursor(null);
              setSearch(event.target.value);
            }}
          />
        </div>
        <div className="field">
          <label htmlFor="filter-setup">Setup state</label>
          <select
            id="filter-setup"
            name="setup"
            value={setupFilter}
            onChange={(event) => {
              setCursor(null);
              setSetupFilter(event.target.value);
            }}
          >
            <option value="all">All setup states</option>
            <option value="in_progress">In progress</option>
            <option value="pending">Pending</option>
            <option value="preparing">Preparing</option>
            <option value="ready_for_claim">Awaiting claim</option>
            <option value="active">Active</option>
            <option value="needs_attention">Needs attention</option>
            <option value="retired">Retired</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="filter-access">Source access</label>
          <select
            id="filter-access"
            name="access"
            value={accessFilter}
            onChange={(event) => {
              setCursor(null);
              setAccessFilter(event.target.value);
            }}
          >
            <option value="all">All access states</option>
            <option value="enabled">Enabled</option>
            <option value="disabled">Disabled</option>
            <option value="unknown">Unknown / unavailable</option>
          </select>
        </div>
      </search>

      {!loadingList && listData?.unit_totals && (
        <p aria-label="Unit coverage">
          <strong>Active units · {listData.unit_totals.active_units ?? "Unavailable"}</strong>{" "}
          across {listData.unit_totals.known} current reports · {listData.unit_totals.stale} stale ·{" "}
          {listData.unit_totals.unavailable} unavailable
        </p>
      )}
      {loadingList ? (
        <p role="status">Loading operators…</p>
      ) : listError ? null : items.length === 0 ? (
        <p>No operators match the current filters.</p>
      ) : (
        <div className="table-wrap">
          <table>
            <thead>
              <tr>
                <th>Operator</th>
                <th>Setup</th>
                <th>Source access</th>
                <th>Effective plan</th>
                <th>Active units</th>
                <th>Internal storage</th>
                <th>Protection</th>
                <th>Integrity</th>
                <th>Release</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.operator_id}>
                  <td>
                    <strong>{item.display_name}</strong>
                    <div className="muted">{item.slug}</div>
                  </td>
                  <td>
                    {item.operation?.state === "unknown" && item.provision_operation_id
                      ? "Checking outcome"
                      : item.setup_state === "preparing"
                        ? item.invitation_delivery === "Activating"
                          ? "Activating"
                          : "Setting up"
                        : item.setup_state.replaceAll("_", " ")}
                    {item.invitation_delivery && item.invitation_delivery !== "Activating" && (
                      <div>Invitation · {item.invitation_delivery}</div>
                    )}
                  </td>
                  <td>
                    {item.access.data
                      ? item.access.data.effective_enabled
                        ? "Enabled"
                        : "Disabled"
                      : "Unavailable"}
                  </td>
                  <td>
                    {item.effective_plan_code ? (
                      <>
                        {item.effective_plan_code}
                        <div>{item.effective_lifecycle}</div>
                      </>
                    ) : (
                      "Unconfirmed"
                    )}
                  </td>
                  <td>
                    <UnitUsage operator={item} />
                  </td>
                  <td>
                    {item.usage.data ? (
                      <>
                        <span>
                          SQLite{" "}
                          {typeof item.usage.data.sqlite_bytes === "number"
                            ? formatMegabytes(item.usage.data.sqlite_bytes)
                            : "Unavailable"}
                        </span>
                        <div className="muted">
                          R2{" "}
                          {typeof item.usage.data.r2_dedup_bytes === "number"
                            ? `${formatMegabytes(item.usage.data.r2_dedup_bytes)}${
                                typeof item.usage.data.r2_object_count === "number"
                                  ? ` · ${item.usage.data.r2_object_count} obj`
                                  : ""
                              }`
                            : "Unavailable"}
                        </div>
                        {(storageBudget?.activeAlerts ?? [])
                          .filter((a) => a.scope === item.operator_id)
                          .map((a) => (
                            <div key={a.kind} className="muted">
                              Alert: {a.kind}
                            </div>
                          ))}
                      </>
                    ) : (
                      "Unavailable"
                    )}
                  </td>
                  <td>
                    {(() => {
                      const prot = formatProtectionLabel(item.protection);
                      return (
                        <>
                          <span aria-hidden="true">{prot.icon} </span>
                          {prot.label}
                          {prot.detail && <div className="muted">{prot.detail}</div>}
                        </>
                      );
                    })()}
                  </td>
                  <td>
                    {item.degraded_modules == null
                      ? "Unknown"
                      : item.degraded_modules.length === 0
                        ? "Healthy"
                        : `Degraded (${item.degraded_modules.length})`}
                  </td>
                  <td>
                    {(() => {
                      const rel = formatOperatorRelease(item);
                      return (
                        <>
                          <span>{rel.tablePrimary}</span>
                          {rel.tableSecondary && <div className="muted">{rel.tableSecondary}</div>}
                        </>
                      );
                    })()}
                  </td>
                  <td>
                    <button
                      type="button"
                      className="secondary"
                      onClick={() => {
                        setIssuedInvite(null);
                        setInviteDelivered(false);
                        setDetailStatus("");
                        setRepairOperation(null);
                        setRepairConfirmChecked(false);
                        setRepairKey(createKey("repair-runtime"));
                        setView({ kind: "detail", operatorId: item.operator_id });
                      }}
                    >
                      {item.provision_operation_id &&
                      item.setup_state !== "active" &&
                      item.setup_state !== "retired"
                        ? "View progress"
                        : "Inspect"}
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {listData?.nextCursor && (
        <div className="action-row">
          <button
            type="button"
            className="secondary"
            onClick={() => {
              setCursor(listData.nextCursor ?? null);
            }}
          >
            Next page
          </button>
        </div>
      )}
    </div>
  );
}
