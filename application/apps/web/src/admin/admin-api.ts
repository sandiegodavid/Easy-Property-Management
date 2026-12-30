import type { components as Hosted } from "@epm/contracts/hosted-usage";
export interface AdminSession {
  expiresAt: number;
  recentAuthRequired?: boolean;
  csrfToken?: string;
}

export interface Freshness {
  state: "known" | "stale" | "unknown" | "unavailable";
  as_of?: number | null;
  source_revision?: string | null;
  error_code?: string | null;
}

export interface Section<T> {
  state: "loading" | "ready" | "refreshing" | "stale" | "failed" | "unavailable";
  data?: T | null;
  freshness?: Freshness | null;
}

export interface ActionState {
  action: string;
  enabled: boolean;
  reason?: string | null;
}

export interface OperationOutcome {
  operation: {
    operation_id: string;
    kind: string;
    idempotency_key: string;
  };
  state: string;
  revision: number;
  observed_at: number;
  error_code?: string | null;
}

export interface OperatorSummary {
  effective_plan_code: string | null;
  effective_lifecycle: string | null;
  effective_max_units: number | null;
  units: {
    review_required?: boolean;
    expires_in_ms: number | null;
    state: "known" | "stale" | "unavailable";
    active_units: number | null;
    measured_at: number | null;
  };
  invitation_delivery?: string | null;
  provision_operation_id?: string | null;
  operator_id: string;
  workspace_id: string;
  display_name: string;
  slug: string;
  setup_state: string;
  desired_enabled: boolean;
  access: Section<{ effective_enabled: boolean }>;
  usage: Section<Hosted["schemas"]["StorageUsage"]>;
  protection: Section<{
    status: "protected" | "degraded";
    state?: string;
    last_verified_at?: number | null;
    last_captured_at?: number | null;
    last_checked_at?: number | null;
    point_age_ms?: number | null;
    proof_ref?: string | null;
  }>;
  degraded_modules?: string[] | null;
  release_id: string;
  release_artifact_ref?: string | null;
  release_artifact_digest?: string | null;
  observed_release_id?: string | null;
  observed_release_artifact_ref?: string | null;
  observed_release_artifact_digest?: string | null;
  release_observed_at?: number | null;
  deployment_state?: "pending" | "applying" | "applied" | "needs_attention" | "unknown" | null;
  binding_id?: string | null;
  resource_generation?: number | null;
  operation?: OperationOutcome | null;
  actions: ActionState[];
}

export interface IntegritySuggestedAction {
  actionId: string;
  targetId: string;
  expectedTargetRevision: number;
  findingDigest: string;
  summary: string;
}

export interface IntegrityFindingView {
  validator: string;
  code: string;
  targetKind: string;
  targetId: string;
  targetRevision: number | null;
  details: Record<string, string | number | boolean | null>;
}

export interface DegradedModuleReportView {
  module: string;
  label: string;
  accessMode: "blocked" | "read_only";
  diagnosticCode: string;
  safeSummary: string;
  detectedAtUtc: string;
  findingDigest: string;
  supportReference: string;
  findings: IntegrityFindingView[];
  suggestedActions: IntegritySuggestedAction[];
}

export interface IntegrityInspectionResponse {
  status: "ok" | "degraded";
  degraded_modules: DegradedModuleReportView[];
  backup_ready: boolean;
  last_point_id?: string | null;
  last_verified_at?: number | null;
  dirty_since?: number | null;
  observed_at: number;
}

export interface IntegrityRemediationResponse {
  applied: boolean;
  code?: string | null;
  message?: string | null;
  action_id: string;
  target_id: string;
  replayed: boolean;
  recheck_cleared: boolean;
  pre_remediation_backup_ref?: string | null;
  remaining_degraded_modules: DegradedModuleReportView[];
  observed_at: number;
}

export interface AdminListResponse {
  unit_totals: {
    expires_in_ms: number | null;
    active_units: number | null;
    known: number;
    stale: number;
    unavailable: number;
  } | null;
  directory: Section<{
    items: OperatorSummary[];
    matching_total: number | null;
    freshness: Freshness;
  }>;
  nextCursor?: string | null;
  actions: ActionState[];
}

export interface ReadinessGate {
  name: string;
  state: "passed" | "pending" | "failed" | "unavailable";
  evidence_ref?: string | null;
}

export interface WorkspaceSubscriptionDetail {
  desired_policy_id: string;
  desired_plan_code: string;
  desired_policy_version: number;
  desired_max_units: number | null;
  desired_lifecycle: string;
  desired_assignment_revision: number;
  dispatch_status: "pending" | "confirmed" | "rejected" | "checking";
  effective_policy_id: string | null;
  effective_plan_code: string | null;
  effective_policy_version: number | null;
  effective_max_units: number | null;
  effective_lifecycle: string | null;
  effective_policy_revision: number | null;
  effective_receipt_ref: string | null;
  effective_confirmed_at: number | null;
}

export interface AdminDetailResponse {
  operator: OperatorSummary;
  operatorRevision?: number;
  readiness: Section<{
    state: "pending" | "ready" | "failed" | "unavailable";
    checks: ReadinessGate[];
  }>;
  subscription?: WorkspaceSubscriptionDetail | null;
  refresh_operation?: OperationOutcome | null;
  actions: ActionState[];
}

export interface AdminBootstrapResponse {
  provisioning: {
    environment: "hosted" | "local_docker";
    automationMode: "disabled" | "review";
    samples?: Record<string, number>;
    workerHealth: "unverified" | "verified";
    deliveryChannel: "test_inbox" | "transactional_email";
    verificationScope: "local_only" | "hosted";
    workspaceScheme?: "http" | "https";
    workspaceHostSuffix?: string;
    prerequisites?: {
      worker: "verified" | "unverified";
      recovery: "verified" | "unverified";
      delivery: "verified" | "unverified";
      routes: "verified" | "unverified";
      rollout: "verified" | "unverified";
    };
    eligibility?: {
      mode: "local_synthetic" | "test_user_restricted" | "unknown";
      status: "verified" | "unknown";
    };
    seedOptions: string[];
    legacyOperations: number;
    missingCommitments: number;
    capacityStatus:
      "within_candidate_envelope" | "unavailable" | "insufficient" | "insufficient_memory";
    blockers: string[];
  };
  deploymentId: string;
  principalId: string;
  publicBaseDomain: string;
  loginOrigin: string;
  registryGeneration: number;
  freePolicy: {
    policy_id: string;
    plan_code: string;
    policy_version: number;
    quota_mode?: "unmetered_fair_use";
    usable_bytes: number | null;
  } | null;
  qualifiedOperatorReleases: {
    release_id: string;
    artifact_ref: string;
    artifact_digest: string;
    qualified_at: number;
  }[];
  admissionCommitment: Record<string, unknown> | null;
  capacity: {
    available: boolean;
    profileRef?: string;
    profileRevision?: number;
    snapshotRevision?: number;
    ageSeconds?: number;
    observedAt?: number;
    commitmentCount?: number;
  };
}

export interface StorageBudgetAlertItem {
  scope: string;
  kind: string;
  severity: string;
  summary: string;
}

export interface StorageBudgetResponse {
  available: boolean;
  envelope?: string | null;
  badge: "ok" | "warning_80" | "exceeded_100" | "unavailable" | null;
  gcpSubBudgetBadge?: "ok" | "warning_80" | "exceeded_100" | "unavailable" | null;
  inputsStatus?: string | null;
  missingOrStaleInputs?: string[];
  combinedTotalUsd?: string | null;
  envelopeUsd?: string | null;
  gcpGrossUsd?: string | null;
  cloudflareTotalUsd?: string | null;
  activeAlerts: StorageBudgetAlertItem[];
}

export interface IssuedInvitationResponse {
  outcome: OperationOutcome;
  invitationId: string | null;
  token: string | null;
  expiresAt: number | null;
}

export interface AdminTeamRoutingRow {
  routingId: string;
  memberId: string | null;
  inviteId: string | null;
  emailKey: string;
  role: "primary" | "administrator" | "editor" | "reader";
  status: "active" | "invited" | "removed";
  claimedAt: number | null;
  expiresAt: number | null;
  updatedAt: number;
  sourceRevision: number;
}

export interface AdminBreakGlassTransfer {
  breakGlassId: string;
  operatorId: string;
  operationId: string;
  targetKind: "promote_admin" | "rebind_email";
  targetMemberId: string | null;
  targetEmailKey: string | null;
  reasonRef: string;
  emergencyOverride: boolean;
  initiatedByAdminId: string;
  cooldownEndsAt: number;
  state: "cooldown_pending" | "vetoed" | "pending_claim" | "completed" | "cancelled";
  createdAt: number;
  resolvedAt: number | null;
  revision: number;
}

export interface AdminOperatorTeamResponse {
  operatorId: string;
  workspaceId: string;
  primary: {
    displayName: string;
    email: string;
    emailKey: string;
    subjectPresent: boolean;
    setupState: string;
    accessEpoch: number;
  };
  seats: {
    activeCount: number;
    pendingInviteCount: number;
    maxMembers: number;
  };
  routingRoster: AdminTeamRoutingRow[];
  breakGlassTransfers: AdminBreakGlassTransfer[];
}

export interface AdminBreakGlassActionResponse extends AdminBreakGlassTransfer {
  replayed?: boolean;
  invitationId?: string | null;
  token?: string | null;
  expiresAt?: number | null;
}

export class AdminApiError extends Error {
  code: string;
  status: number;
  limitingResources: string[];

  constructor(code: string, message: string, status: number, limitingResources: string[] = []) {
    super(message);
    this.code = code;
    this.status = status;
    this.limitingResources = limitingResources;
  }
}

export async function adminFetch<T>(
  path: string,
  options?: { method?: "GET" | "POST"; body?: object; csrf?: string },
): Promise<T> {
  const method = options?.method ?? (options?.body ? "POST" : "GET");
  const response = await fetch(path, {
    signal: AbortSignal.timeout(10_000),
    method,
    credentials: "same-origin",
    headers: {
      ...(options?.body ? { "Content-Type": "application/json" } : {}),
      ...(options?.csrf ? { "X-CSRF-Token": options.csrf } : {}),
    },
    body: options?.body ? JSON.stringify(options.body) : undefined,
  });
  const parsed = (await response.json().catch(() => ({}))) as {
    code?: string;
    message?: string;
    limitingResources?: string[];
  };
  if (!response.ok) {
    throw new AdminApiError(
      parsed.code ?? "request_failed",
      parsed.message ?? "The request could not be completed.",
      response.status,
      parsed.limitingResources ?? [],
    );
  }
  return parsed as T;
}

export function formatMegabytes(bytes: number): string {
  return `${(bytes / 1_000_000).toFixed(2)} MB`;
}

export interface AdminControlPoint {
  resource_id: string;
  revision?: number;
  state?: string;
  captured_at?: number | null;
  verified_at?: number | null;
  summary?: {
    captured_at?: number | null;
    verified_at?: number | null;
    admin_schema_revision?: string | null;
  } | null;
}

export interface AdminControlRecoveryStatus {
  pendingAcceptance?: { operationId: string; phase: string } | null;
  mode: "normal" | "recovery";
  reason: string | null;
  activeAdminResourceRef: string | null;
  catalog: {
    items: AdminControlPoint[];
    freshness?: Freshness | null;
  };
}

export interface AdminControlPreview {
  previewId: string;
  pointId: string;
  deploymentId: string;
  sourceGeneration: number;
  selectedCapturedAt: number;
  selectedVerifiedAt: number;
  exactRequestHash: string;
  expiresAt: number;
}

export function formatProtectionLabel(protection: OperatorSummary["protection"]): {
  icon: string;
  label: string;
  detail: string | null;
} {
  const data = protection.data;
  if (!data) {
    return {
      icon: "!",
      label: protection.state === "unavailable" ? "Unavailable" : "Unknown",
      detail: protection.freshness?.error_code ?? null,
    };
  }
  const rawState = data.state ?? (data.status === "protected" ? "healthy" : "overdue");
  const asOf = data.last_verified_at ?? protection.freshness?.as_of ?? null;
  switch (rawState) {
    case "healthy":
      return {
        icon: "✓",
        label: "Protected",
        detail: asOf ? `Verified ${formatTimestamp(asOf)}` : null,
      };
    case "unchanged":
      return {
        icon: "✓",
        label: "Protected — unchanged",
        detail: asOf ? `Verified ${formatTimestamp(asOf)}` : null,
      };
    case "overdue":
    case "degraded":
      return {
        icon: "⚠",
        label: "Degraded",
        detail: asOf ? `Last verified ${formatTimestamp(asOf)}` : "Verification overdue",
      };
    case "unknown":
      return { icon: "?", label: "Unknown", detail: null };
    default:
      return { icon: "!", label: "Unavailable", detail: null };
  }
}

export function formatTimestamp(ms: number | null | undefined): string {
  if (typeof ms !== "number" || !Number.isFinite(ms)) return "Unavailable";
  return new Date(ms).toLocaleString();
}
