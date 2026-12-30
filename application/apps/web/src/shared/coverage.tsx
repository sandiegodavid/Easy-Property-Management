import { useState } from "react";
import { PageAsOf } from "./page-as-of";
import { useQuery } from "@tanstack/react-query";
import { Navigate, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "./home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { useCapability } from "../app/capabilities";
import { readResult } from "../workflows/reads";
import { useRecoverableForm, RecoveryNavigation } from "./use-recoverable-form";
import { mutation } from "./mutations";
import type { Recovery } from "./recovery";
import { formatHomeTime } from "./home-time";
import { formatDate } from "./presentation";
import { rentableUnitLabel } from "./property-labels";
import { DraftSaveStatus, draftSaveLabel } from "./draft-save-status";
import { FormFeedback } from "../workflows/form-feedback";
import { coverageMoneyAction } from "./coverage-money-action";

type Coverage = components["schemas"]["CoverageResult"];
type Area = Coverage["area"];
type Kind = Coverage["subjectKind"];
type ReviewValues = {
  subjectKind: Kind;
  subjectId: string;
  area: Area;
  expectedEvidenceRevision: string;
  basis: "acknowledged" | "not_applicable";
  reason: string;
  nextReviewOn: string;
};
const projectReview = (values: ReviewValues) => ({
  ...values,
  nextReviewOn: values.nextReviewOn || null,
});
const explain: Record<Area, string> = {
  occupancy:
    "Review occupancy and availability. If either is unset or incorrect, follow the link below to update the property’s records.",
  lease:
    "Occupied rentals need an applicable lease and term. Review the lease source to resolve missing context.",
  rent: "Rent tracking needs a confirmed schedule for a signed lease. Relevant term changes require review or synchronization.",
  deposit: "Applicable deposit tracking must exist and agree with the lease terms.",
  maintenance:
    "Review recorded issues explicitly. An empty issue list does not establish the absence of problems.",
};
const words = (value: string) => value.replaceAll("_", " ");
const causeLabels: Partial<Record<Coverage["causes"][number], string>> = {
  availability_unknown: "Availability hasn’t been set.",
  occupancy_unknown_or_conflicting: "Occupancy is unset or has conflicting records.",
  manual_review_required: "No maintenance review has been recorded yet.",
  source_changed: "Maintenance records changed since the last review.",
  review_date_reached: "Scheduled next review date has arrived.",
  lease_context_missing: "No applicable lease is linked to this rental unit.",
  no_current_executed_lease: "No current signed lease is recorded.",
  lease_context_ambiguous_or_missing_term: "Lease term is missing or ambiguous.",
  rent_expectations_missing: "Rent schedule has not been set up.",
  rent_synchronization_required: "Rent schedule needs to be updated to match the lease.",
  deposit_account_missing: "Deposit tracking has not been set up.",
  deposit_terms_changed: "Lease deposit terms changed and need review.",
};
const triggerLabels: Record<NonNullable<Coverage["trigger"]>, string> = {
  manual_review_required: "No review has been recorded yet.",
  source_changed: "Records changed since the last review.",
  review_date_reached: "Scheduled next review date has arrived.",
};

function addDaysToIsoDate(baseDate: string, days: number): string {
  const [year, month, day] = baseDate.split("-").map(Number);
  const date = new Date(Date.UTC(year, month - 1, day + days));
  return date.toISOString().slice(0, 10);
}

function addMonthsToIsoDate(baseDate: string, months: number): string {
  const [year, month, day] = baseDate.split("-").map(Number);
  const targetMonthIndex = month - 1 + months;
  const targetYear = year + Math.floor(targetMonthIndex / 12);
  const normalizedMonth = ((targetMonthIndex % 12) + 12) % 12;
  const lastDayOfTargetMonth = new Date(Date.UTC(targetYear, normalizedMonth + 1, 0)).getUTCDate();
  return new Date(Date.UTC(targetYear, normalizedMonth, Math.min(day, lastDayOfTargetMonth)))
    .toISOString()
    .slice(0, 10);
}

function MaintenanceIssuesPreview({ propertyId }: { propertyId: string }) {
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("coverage-maintenance-issues", propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues", {
          signal,
          params: { query: { propertyId, pageSize: 10 } },
        }),
      ),
  });
  const items = result.data?.items ?? [];
  const counts = items.reduce<Record<string, number>>((acc, item) => {
    acc[item.status] = (acc[item.status] ?? 0) + 1;
    return acc;
  }, {});
  return (
    <section
      className="information-review-card information-review-issues"
      aria-label="Recorded maintenance issues"
    >
      <h4>Recorded maintenance issues</h4>
      {result.isPending ? (
        <p role="status">Loading maintenance issues…</p>
      ) : result.error ? (
        <p role="alert">Could not load maintenance issues: {result.error.message}</p>
      ) : items.length === 0 ? (
        <p className="information-review-intro">
          No maintenance issues are recorded for this property. Confirm that no unreported issues
          exist before recording your review.
        </p>
      ) : (
        <>
          <div className="information-review-badges">
            {(["open", "in_progress", "resolved", "cancelled"] as const)
              .filter((status) => (counts[status] ?? 0) > 0)
              .map((status) => (
                <span
                  key={status}
                  className="record-pill"
                  data-attention={
                    status === "open" || status === "in_progress" ? "true" : undefined
                  }
                >
                  {counts[status]} {words(status)}
                </span>
              ))}
          </div>
          <ul className="information-review-issue-list">
            {items.map((issue) => (
              <li key={issue.id} className="information-review-issue-row">
                <div className="information-review-issue-main">
                  <Link to={`/maintenance/issues/${issue.id}`}>{issue.summary}</Link>
                  {issue.space?.displayName && (
                    <span className="information-review-issue-meta">{issue.space.displayName}</span>
                  )}
                </div>
                <div className="information-review-issue-pills">
                  <span
                    className="record-pill"
                    data-attention={
                      issue.status === "open" || issue.status === "in_progress" ? "true" : undefined
                    }
                  >
                    {words(issue.status)}
                  </span>
                  {(issue.priority === "high" || issue.priority === "urgent") && (
                    <span className="record-pill" data-attention="true">
                      {words(issue.priority)}
                    </span>
                  )}
                </div>
              </li>
            ))}
          </ul>
          {result.data?.nextCursor && (
            <p className="information-review-intro">
              Showing the first {items.length} issues.{" "}
              <Link to={`/maintenance?propertyId=${propertyId}`}>View all issues</Link>.
            </p>
          )}
        </>
      )}
    </section>
  );
}

function OccupancyResolution({
  current,
  space,
  unitName,
  unitsLabel,
}: {
  current: Coverage;
  space: components["schemas"]["SpaceStatusResponse"];
  unitName: string;
  unitsLabel: string;
}) {
  const { scope } = useWorkspace();
  const missingLeasing = current.causes.includes("availability_unknown");
  const unknownOccupancy =
    space.currentOccupancy.occupancyStatus === "unknown" &&
    space.currentOccupancy.sourceKind === "manual";
  const conflict = space.attentionReasons.some((reason) => reason.code === "source_conflict");
  const onlyLeasingMissing =
    !conflict &&
    missingLeasing &&
    !unknownOccupancy &&
    !current.causes.includes("occupancy_unknown_or_conflicting");
  const onlyOccupancyMissing = !conflict && unknownOccupancy && !missingLeasing;
  const classifyBoth = !conflict && unknownOccupancy && missingLeasing;

  let label = "Review occupancy and availability";
  let targetUrl = `/properties/${space.propertyId}/units#rental-${space.id}`;
  let guidance = `Review the current records in the property’s ${unitsLabel} tab. Lease-owned occupancy must be changed through its lease; conflicting records need review before changes.`;

  if (onlyLeasingMissing) {
    label = scope.canWrite ? "Set availability" : "View occupancy and availability";
    targetUrl = scope.canWrite
      ? `/properties?workflow=portfolio.availability.change&target=${space.id}`
      : `/properties/${space.propertyId}/units#rental-${space.id}`;
    guidance = `Choose whether this ${unitName} is not available, available now, or available from a future date.`;
  } else if (onlyOccupancyMissing) {
    label = scope.canWrite ? "Set occupancy" : "View occupancy and availability";
    targetUrl = scope.canWrite
      ? `/properties?workflow=portfolio.space.classify&target=${space.id}&axis=occupancy`
      : `/properties/${space.propertyId}/units#rental-${space.id}`;
    guidance = `Record whether this ${unitName} is occupied or vacant.`;
  } else if (classifyBoth) {
    label = scope.canWrite ? "Set occupancy and availability" : "View occupancy and availability";
    targetUrl = scope.canWrite
      ? `/properties?workflow=portfolio.space.classify&target=${space.id}`
      : `/properties/${space.propertyId}/units#rental-${space.id}`;
    guidance = `Record whether this ${unitName} is occupied or vacant and choose its availability.`;
  }

  return (
    <>
      <p>{guidance}</p>
      <Link
        className="information-review-primary"
        to={targetUrl}
        state={{ returnTo: `/coverage/space/${space.id}/occupancy` }}
      >
        {label}
      </Link>
    </>
  );
}

function CoverageResolution({
  current,
  unitName,
  unitsLabel,
}: {
  current: Coverage;
  unitName: string;
  unitsLabel: string;
}) {
  const { scope } = useWorkspace();
  const target = current.resolutionRoute;
  const space = useQuery({
    queryKey: scope.key("coverage-resolution-space", target?.entityId),
    enabled:
      current.applicability !== "not_applicable" &&
      target?.entityType === "space" &&
      (target.section === "occupancy" || !current.leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: target!.entityId } },
        }),
      ),
  });
  if (current.applicability === "not_applicable")
    return <p>No setup is needed for the current records.</p>;
  if (!target) return <p>Source resolution context is unavailable.</p>;
  if (target.section === "occupancy")
    return (
      <>
        {space.error && (
          <p role="alert">Current property context unavailable: {space.error.message}</p>
        )}
        {space.isPending && <p role="status">Loading current property context…</p>}
        {space.data && (
          <OccupancyResolution
            current={current}
            space={space.data}
            unitName={unitName}
            unitsLabel={unitsLabel}
          />
        )}
      </>
    );
  if (target.section === "maintenance")
    return <Link to={`/maintenance?propertyId=${target.entityId}`}>Review maintenance issues</Link>;
  if (
    target.section === "lease" ||
    current.causes.includes("lease_context_missing") ||
    current.causes.includes("lease_context_ambiguous_or_missing_term")
  ) {
    if (current.leaseId)
      return <Link to={`/leases/${current.leaseId}`}>Review lease and terms</Link>;
    if (space.error)
      return <p role="alert">Current property context unavailable: {space.error.message}</p>;
    if (!space.data) return <p role="status">Loading current property context…</p>;
    return <Link to={`/properties/${space.data.propertyId}/leases`}>Review property leases</Link>;
  }
  if (!current.leaseId)
    return (
      <p>
        Lease context is unavailable. Review the property’s leases before setting up money records.
      </p>
    );
  const action = coverageMoneyAction(target.section, current.leaseId, current.causes);
  const actionRequiresWrite = action.to.includes("workflow=");
  return (
    <>
      {(!actionRequiresWrite || scope.canWrite) && (
        <Link className="information-review-primary" to={action.to}>
          {action.label}
        </Link>
      )}
      <Link to={`/leases/${current.leaseId}`}>Review lease and terms</Link>
    </>
  );
}
function ReviewEditor({
  current,
  recovered,
  refresh,
}: {
  current: Coverage;
  recovered?: Recovery;
  refresh: () => void;
}) {
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const [id] = useState(() => recovered?.id ?? crypto.randomUUID());
  const [error, setError] = useState<string>();
  const [receipt, setReceipt] = useState<Coverage>();
  const [showSubmitted, setShowSubmitted] = useState(false);
  const [checking, setChecking] = useState(false);
  const [recoveryBusy, setRecoveryBusy] = useState(false);
  const payload = recovered?.payload;
  const { form, controller, state, blocker } = useRecoverableForm<ReviewValues>({
    id,
    identity: {
      formKey: "coverage.review",
      schemaVersion: 1,
      sourceKind: null,
      sourceId: null,
      baseSourceRevision: null,
    },
    initial: {
      subjectKind: current.subjectKind,
      subjectId: current.subjectId,
      area: current.area,
      expectedEvidenceRevision:
        typeof payload?.expectedEvidenceRevision === "string"
          ? payload.expectedEvidenceRevision
          : current.evidenceRevision!,
      basis: payload?.basis === "not_applicable" ? "not_applicable" : "acknowledged",
      reason: typeof payload?.reason === "string" ? payload.reason : "",
      nextReviewOn: recovered
        ? typeof payload?.nextReviewOn === "string"
          ? payload.nextReviewOn
          : ""
        : current.area === "maintenance"
          ? addDaysToIsoDate(
              current.effectiveLocalDate ?? new Date().toISOString().slice(0, 10),
              90,
            )
          : "",
    },
    recovered,
    project: projectReview,
  });
  const displayed = form.watch("expectedEvidenceRevision");
  const changed = displayed !== current.evidenceRevision;
  const maintenanceIssues = useQuery({
    queryKey: scope.key("coverage-maintenance-issues", current.subjectId),
    enabled: current.area === "maintenance",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues", {
          signal,
          params: { query: { propertyId: current.subjectId, pageSize: 10 } },
        }),
      ),
  });
  const noMaintenanceIssues =
    current.area === "maintenance" &&
    maintenanceIssues.isSuccess &&
    maintenanceIssues.data.items.length === 0;
  const suggestedReason =
    current.area === "maintenance"
      ? noMaintenanceIssues
        ? "Verified no open or unreported maintenance issues"
        : "Checked open issues and confirmed no unreported repairs"
      : undefined;
  const original = useQuery({
    queryKey: scope.key("coverage-original", state.record?.attemptKey),
    enabled: state.command === "committed" && !!state.record?.attemptKey,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/coverage/operations/{key}", {
          signal,
          params: { path: { key: state.record!.attemptKey! } },
        }),
      ),
  });
  async function dispatch(record: Recovery, headers?: Record<string, string>) {
    const values = record.payload;
    const result = await mutation(() =>
      api.POST("/api/operator/coverage/{kind}/{subject_id}/{area}/reviews", {
        params: {
          path: { kind: current.subjectKind, subject_id: current.subjectId, area: current.area },
        },
        headers,
        body: {
          expectedEvidenceRevision: String(values.expectedEvidenceRevision),
          basis: values.basis === "not_applicable" ? "not_applicable" : "acknowledged",
          reason: String(values.reason),
          nextReviewOn: typeof values.nextReviewOn === "string" ? values.nextReviewOn : null,
          idempotencyKey: record.attemptKey!,
        },
      }),
    );
    setReceipt(result);
    refresh();
  }
  async function action(operation: () => Promise<void>) {
    setError(undefined);
    try {
      await operation();
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Review failed.");
      refresh();
    }
  }
  const locked =
    checking ||
    state.editAuthority === "required" ||
    state.command === "submitting" ||
    state.command === "outcome_unknown" ||
    state.command === "committed";
  const committed = state.command === "committed";
  const confirmation = receipt ?? original.data;
  const recordedReason = form.getValues("reason").trim();
  const recordedNextReviewOn = form.getValues("nextReviewOn");
  return (
    <section className="information-review-editor" aria-label="Information review form">
      <h3>{committed ? "Review recorded" : `Review ${words(current.area)}`}</h3>
      {committed ? (
        <div className="information-review-committed">
          {confirmation && (
            <p className="information-review-confirmation">
              Recorded review: {words(confirmation.state ?? "unavailable")} ·{" "}
              <time dateTime={confirmation.asOf}>{formatHomeTime(confirmation.asOf)}</time>
            </p>
          )}
          {original.error && (
            <p role="alert">Original review receipt unavailable: {original.error.message}</p>
          )}
          {(recordedReason || recordedNextReviewOn) && (
            <dl className="information-review-facts">
              {recordedReason && (
                <div>
                  <dt>Review note</dt>
                  <dd>{recordedReason}</dd>
                </div>
              )}
              {recordedNextReviewOn && (
                <div>
                  <dt>Next review date</dt>
                  <dd>{recordedNextReviewOn}</dd>
                </div>
              )}
            </dl>
          )}
          {current.subjectKind === "property" && (
            <div className="result-card-actions">
              <Link
                className="information-review-primary"
                to={`/properties/${current.subjectId}/overview`}
              >
                Back to property
              </Link>
              {current.area === "maintenance" && (
                <Link to={`/properties/${current.subjectId}/maintenance`}>Open Maintenance</Link>
              )}
            </div>
          )}
        </div>
      ) : (
        <>
          {state.command === "outcome_unknown" && (
            <section aria-label="Submission needs checking">
              <h4>Check whether your review was recorded</h4>
              <p>
                Your submitted information is saved and protected. Check its result before changing
                it.
              </p>
              <button
                type="button"
                disabled={checking || !scope.canWrite}
                onClick={() => {
                  setChecking(true);
                  void action(() => controller.reconcile()).finally(() => setChecking(false));
                }}
              >
                Check submission
              </button>
              <button
                type="button"
                disabled={checking || !scope.canWrite}
                onClick={() => {
                  if (
                    !window.confirm(
                      "Close the old review submission before returning to editing? A completed review cannot be changed here.",
                    )
                  )
                    return;
                  setChecking(true);
                  void action(() => controller.returnToEditing()).finally(() => setChecking(false));
                }}
              >
                Fix and continue
              </button>
              <button
                type="button"
                disabled={checking || !scope.canWrite}
                onClick={() => {
                  setChecking(true);
                  void action(() => controller.replay(dispatch)).finally(() => setChecking(false));
                }}
              >
                Retry same submission
              </button>
              <button
                type="button"
                aria-expanded={showSubmitted}
                onClick={() => setShowSubmitted(!showSubmitted)}
              >
                View submitted information
              </button>
              <RecoveryNavigation controller={controller} blocker={blocker} />
            </section>
          )}

          <p className="information-review-intro">
            {current.area === "maintenance"
              ? noMaintenanceIssues
                ? "Confirm that there are no unrecorded maintenance issues for this property."
                : "Confirm that the recorded maintenance issues above are complete and up to date. This does not modify individual issues."
              : "Record your review of the information shown above. This does not change the underlying records."}
          </p>
          {changed && (
            <>
              <p role="alert">
                Source information changed. Your review edits are retained. Review the latest facts
                before accepting their evidence revision.
              </p>
              <details className="information-review-revision">
                <summary>Source reference</summary>
                <p>Evidence revision: {displayed}</p>
              </details>
              {!locked && current.evidenceRevision && (
                <button
                  type="button"
                  onClick={() => {
                    setError(undefined);
                    try {
                      controller.reviewEvidenceRevision(current.evidenceRevision!);
                      form.setValue("expectedEvidenceRevision", current.evidenceRevision!, {
                        shouldDirty: true,
                      });
                    } catch (cause) {
                      setError(
                        cause instanceof Error
                          ? cause.message
                          : "Could not update evidence revision.",
                      );
                    }
                  }}
                >
                  Use displayed evidence revision
                </button>
              )}
            </>
          )}
          <form
            hidden={state.command === "outcome_unknown" && !showSubmitted}
            onSubmit={(event) => {
              void form.handleSubmit(() => void action(() => controller.submit(dispatch)))(event);
            }}
          >
            <fieldset disabled={locked || state.draft === "conflicted" || !scope.canWrite}>
              {current.applicability === "not_applicable" && (
                <label>
                  Review basis
                  <select {...form.register("basis")}>
                    <option value="acknowledged">Acknowledged</option>
                    <option value="not_applicable">Not applicable</option>
                  </select>
                </label>
              )}
              <label>
                Review reason
                <textarea
                  required
                  maxLength={1000}
                  placeholder={
                    suggestedReason
                      ? `${suggestedReason} (Tab to fill)`
                      : "Add a brief note about what you reviewed"
                  }
                  onKeyDown={(event) => {
                    if (
                      suggestedReason &&
                      event.key === "Tab" &&
                      !event.shiftKey &&
                      !event.altKey &&
                      !event.ctrlKey &&
                      !event.metaKey &&
                      !event.currentTarget.value.trim()
                    ) {
                      event.preventDefault();
                      form.setValue("reason", suggestedReason, {
                        shouldDirty: true,
                        shouldValidate: true,
                      });
                    }
                  }}
                  {...form.register("reason", {
                    required: true,
                    validate: (value) => !!value.trim(),
                  })}
                />
              </label>
              <div className="information-review-date-field">
                <label>
                  Next review date (optional)
                  <input
                    type="date"
                    min={current.effectiveLocalDate ?? undefined}
                    {...form.register("nextReviewOn")}
                  />
                </label>
                <div
                  className="information-review-date-presets"
                  role="group"
                  aria-label="Date presets"
                >
                  {[
                    { label: "+30 days", compute: (base: string) => addDaysToIsoDate(base, 30) },
                    { label: "+90 days", compute: (base: string) => addDaysToIsoDate(base, 90) },
                    { label: "+6 months", compute: (base: string) => addMonthsToIsoDate(base, 6) },
                  ].map((preset) => (
                    <button
                      key={preset.label}
                      type="button"
                      onClick={() => {
                        const base =
                          current.effectiveLocalDate ?? new Date().toISOString().slice(0, 10);
                        form.setValue("nextReviewOn", preset.compute(base), {
                          shouldDirty: true,
                        });
                      }}
                    >
                      {preset.label}
                    </button>
                  ))}
                  {form.watch("nextReviewOn") && (
                    <button
                      type="button"
                      onClick={() => form.setValue("nextReviewOn", "", { shouldDirty: true })}
                    >
                      Clear
                    </button>
                  )}
                </div>
              </div>
            </fieldset>
            <div className="command-form-actions" role="group" aria-label="Form actions">
              <button
                type="submit"
                disabled={
                  locked ||
                  recoveryBusy ||
                  !scope.canWrite ||
                  changed ||
                  current.availability !== "available"
                }
              >
                Record review
              </button>
              {state.draft === "failed" && (
                <button
                  type="button"
                  disabled={locked || recoveryBusy || !scope.canWrite}
                  onClick={() => void action(() => controller.flush())}
                >
                  {draftSaveLabel(state.draft)}
                </button>
              )}
              {!["committed", "submitting", "outcome_unknown"].includes(state.command) && (
                <>
                  <button
                    type="button"
                    disabled={recoveryBusy || checking || !scope.canWrite}
                    onClick={() => {
                      setRecoveryBusy(true);
                      void action(async () => {
                        await controller.flush();
                        await navigate("/settings/recovery");
                      }).finally(() => setRecoveryBusy(false));
                    }}
                  >
                    Save and close
                  </button>
                  <button
                    type="button"
                    disabled={recoveryBusy || checking || !scope.canWrite}
                    onClick={() => {
                      if (
                        !window.confirm(
                          "Discard this unfinished form? Existing official records will not be deleted.",
                        )
                      )
                        return;
                      setRecoveryBusy(true);
                      void action(async () => {
                        await controller.discard();
                        await navigate("/settings/recovery");
                      }).finally(() => setRecoveryBusy(false));
                    }}
                  >
                    Discard…
                  </button>
                </>
              )}
              <DraftSaveStatus
                draft={state.draft}
                command={state.command}
                savedAt={state.record?.savedAt}
                pristine={controller.isPristine}
              />
            </div>
          </form>
          <FormFeedback message={error ?? state.error} />
          {state.command !== "outcome_unknown" && (
            <RecoveryNavigation controller={controller} blocker={blocker} showActions={false} />
          )}
        </>
      )}
    </section>
  );
}
function CoveragePanel({
  kind,
  id,
  area,
  propertyName,
  unitsLabel = "Home, Office, or Suites",
  unitName = "rental",
}: {
  kind: Kind;
  id: string;
  area: Area;
  propertyName?: string;
  unitsLabel?: string;
  unitName?: string;
}) {
  const { scope } = useWorkspace();
  const canWriteCoverage = useCapability("coverage.write");
  const canEditReview = scope.workspaceCanWrite && canWriteCoverage;
  const [params, setParams] = useSearchParams();
  const [editing, setEditing] = useState(false);
  const resume = params.get("reviewResume") ?? undefined;
  const result = useQuery({
    queryKey: scope.key("coverage", kind, id, area),
    refetchInterval: 60_000,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/coverage/{kind}/{subject_id}/{area}", {
          signal,
          params: { path: { kind, subject_id: id, area } },
        }),
      ),
  });
  const recovery = useQuery({
    queryKey: scope.key("coverage-resume", resume),
    enabled: !!resume,
    queryFn: async ({ signal }) => {
      const value = readResult(
        await api.GET("/api/operator/recovery/{record_id}", {
          signal,
          params: { path: { record_id: resume! } },
        }),
      );
      if (
        value.formKey !== "coverage.review" ||
        !["active", "outcome_unknown", "reconciled"].includes(value.status) ||
        value.payload.subjectKind !== kind ||
        value.payload.subjectId !== id ||
        value.payload.area !== area
      )
        throw new Error("This review form belongs to a different subject or area.");
      return value;
    },
  });
  const reviews = useQuery({
    queryKey: scope.key("coverage-reviews", kind, id, area),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/coverage/{kind}/{subject_id}/{area}/reviews", {
          signal,
          params: { path: { kind, subject_id: id, area } },
        }),
      ),
  });
  const reviewHistory = reviews.data?.items ?? [];
  const latestReview = reviewHistory[0];
  const previousReviews = reviewHistory.slice(1);
  const refreshAll = () => {
    void result.refetch();
    void reviews.refetch();
    if (area === "maintenance") {
      void scope.client.invalidateQueries({
        queryKey: scope.key("coverage-maintenance-issues", id),
      });
    }
  };
  const current = result.data;
  if (
    area === "maintenance" &&
    current?.availability === "available" &&
    current.state === "needs_review" &&
    !editing
  ) {
    setEditing(true);
  }
  return (
    <section className="information-review-panel" aria-label={`${words(area)} information review`}>
      <header className="information-review-heading">
        <div>
          <h2>
            {words(area).replace(/^./, (character) => character.toUpperCase())} information review
          </h2>
          <p>{explain[area]}</p>
        </div>
      </header>
      {propertyName && <p className="information-review-property">{propertyName}</p>}
      {result.error ? (
        <p role="alert">{result.error.message}</p>
      ) : !current ? (
        <p role="status">Loading information review…</p>
      ) : current.availability === "unavailable" ? (
        <p role="alert">Information review source unavailable; no state can be inferred.</p>
      ) : (
        <>
          <div className="information-review-grid">
            <section className="information-review-card" aria-label="Current information">
              <h4>Current information</h4>
              <div className="information-review-badges">
                <span
                  className="information-review-badge"
                  data-state={current.state ?? "unavailable"}
                >
                  {words(current.state ?? "unavailable").replace(/^./, (character) =>
                    character.toUpperCase(),
                  )}
                </span>
              </div>
              {current.causes.length > 0 && (
                <ul className="information-review-reasons">
                  {current.causes.map((cause) => (
                    <li key={cause}>{causeLabels[cause] ?? words(cause)}</li>
                  ))}
                </ul>
              )}
              {current.trigger && current.causes.length === 0 && (
                <p className="information-review-prompt" role="status">
                  {triggerLabels[current.trigger] ?? words(current.trigger)}
                </p>
              )}
              {area !== "maintenance" && (
                <div className="information-review-sources">
                  <h4>
                    {current.applicability === "not_applicable" ? "No setup needed" : "Next step"}
                  </h4>
                  <CoverageResolution
                    current={current}
                    unitName={unitName}
                    unitsLabel={unitsLabel}
                  />
                </div>
              )}
            </section>
            <PageAsOf asOf={current.asOf} />
            <section className="information-review-card" aria-label="Review details">
              <h4>{area === "occupancy" ? "Review history" : "Review details"}</h4>
              <dl className="information-review-facts">
                {area !== "maintenance" && (
                  <div>
                    <dt>Property-local date</dt>
                    <dd>
                      {current.effectiveLocalDate
                        ? formatDate(current.effectiveLocalDate)
                        : "Unavailable"}
                    </dd>
                  </div>
                )}
                <div>
                  <dt>{area === "maintenance" ? "Last reviewed" : "Last manual review"}</dt>
                  <dd>
                    {current.lastManualReviewAt ? (
                      <time dateTime={current.lastManualReviewAt}>
                        {formatHomeTime(current.lastManualReviewAt)}
                      </time>
                    ) : (
                      "Not recorded"
                    )}
                  </dd>
                </div>
                {latestReview && (
                  <div>
                    <dt>Next review due</dt>
                    <dd>{latestReview.nextReviewOn ?? "Not scheduled"}</dd>
                  </div>
                )}
                {latestReview && (
                  <div>
                    <dt>Last review note</dt>
                    <dd>{latestReview.reason}</dd>
                  </div>
                )}
              </dl>
              {previousReviews.length > 0 && (
                <details className="information-review-history">
                  <summary>Earlier reviews ({previousReviews.length})</summary>
                  <ul className="information-review-history-list">
                    {previousReviews.map((entry) => (
                      <li key={entry.id}>
                        <div className="information-review-history-meta">
                          <time dateTime={entry.recordedAt}>
                            {formatHomeTime(entry.recordedAt)}
                          </time>
                          {entry.nextReviewOn && <span>Next review: {entry.nextReviewOn}</span>}
                        </div>
                        <p>{entry.reason}</p>
                      </li>
                    ))}
                  </ul>
                </details>
              )}
              <p className="information-review-intro">
                {area === "occupancy"
                  ? "Optional: record that you checked this information. A review note does not change occupancy or availability, or resolve missing information."
                  : area === "maintenance"
                    ? "Check the recorded issues below, then record your review to confirm maintenance records are up to date."
                    : "Fix missing information in the source records first. Acknowledging a review does not fill required gaps."}
              </p>
              {!editing && !resume && canEditReview && (
                <button type="button" onClick={() => setEditing(true)}>
                  {area === "occupancy" ? "Add review note" : `Review ${words(area)} information`}
                </button>
              )}
            </section>
          </div>
          {area === "maintenance" && <MaintenanceIssuesPreview propertyId={id} />}
        </>
      )}
      {current && (!resume || recovery.data) && (editing || resume) && (
        <ReviewEditor
          key={`${kind}:${id}:${area}:${resume}`}
          current={current}
          recovered={recovery.data}
          refresh={refreshAll}
        />
      )}
      {recovery.error && <p role="alert">{recovery.error.message}</p>}
      {resume && (
        <button
          onClick={() => {
            const next = new URLSearchParams(params);
            next.delete("reviewResume");
            setParams(next);
          }}
        >
          Close saved review
        </button>
      )}
    </section>
  );
}

export function CoverageLinks({ propertyId, spaceId }: { propertyId?: string; spaceId?: string }) {
  return (
    <nav aria-label="Information review">
      {propertyId && (
        <Link to={`/coverage/property/${propertyId}/maintenance`}>
          Maintenance information review
        </Link>
      )}
      {spaceId &&
        (["occupancy", "lease", "rent", "deposit"] as const).map((area) => (
          <Link key={area} to={`/coverage/space/${spaceId}/${area}`}>
            {words(area).replace(/^./, (character) => character.toUpperCase())} information review
          </Link>
        ))}
    </nav>
  );
}

function ReviewPropertyPage({ kind, id, area }: { kind: Kind; id: string; area: Area }) {
  const { scope } = useWorkspace();
  const space = useQuery({
    queryKey: scope.key("coverage-resolution-space", id),
    enabled: kind === "space",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: id } },
        }),
      ),
  });
  const propertyId = kind === "property" ? id : space.data?.propertyId;
  const property = useQuery({
    queryKey: scope.key("portfolio-record", propertyId),
    enabled: !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId! } },
        }),
      ),
  });
  const back = propertyId ? (
    <ParentBackLink to={`/properties/${propertyId}/overview`}>
      ← Back to {property.data?.displayName ?? "property"}
    </ParentBackLink>
  ) : space.error ? (
    <p role="alert">Property navigation unavailable: {space.error.message}</p>
  ) : (
    <p role="status">Loading property navigation…</p>
  );
  return (
    <div className="information-review-page">
      {back}
      <CoveragePanel
        kind={kind}
        id={id}
        area={area}
        propertyName={property.data?.displayName}
        unitsLabel="Occupancy & availability"
        unitName={space.data ? rentableUnitLabel(space.data.spaceKind) : undefined}
      />
    </div>
  );
}

export function CoveragePage() {
  const { kind, id = "", area } = useParams();
  const areas: Area[] = ["occupancy", "lease", "rent", "deposit", "maintenance"];
  const selected = areas.find((value) => value === area);
  if (
    !selected ||
    (kind !== "property" && kind !== "space") ||
    (selected === "maintenance") !== (kind === "property")
  )
    return <p role="alert">This information review subject and area combination is unavailable.</p>;
  return <ReviewPropertyPage key={`${kind}:${id}:${area}`} kind={kind} id={id} area={selected} />;
}

export function CoverageResume() {
  const { id = "" } = useParams();
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("coverage-resume", id),
    queryFn: async ({ signal }) => {
      const value = readResult(
        await api.GET("/api/operator/recovery/{record_id}", {
          signal,
          params: { path: { record_id: id } },
        }),
      );
      if (value.formKey !== "coverage.review")
        throw new Error("This saved form is not an information review.");
      if (!["active", "outcome_unknown", "reconciled"].includes(value.status))
        throw new Error("This saved review is no longer reusable.");
      return value;
    },
  });
  const payload = result.data?.payload;
  return payload ? (
    <Navigate
      replace
      to={`/coverage/${String(payload.subjectKind)}/${String(payload.subjectId)}/${String(payload.area)}?reviewResume=${id}`}
    />
  ) : (
    <p role={result.error ? "alert" : "status"}>
      {result.error?.message ?? "Loading saved review…"}
    </p>
  );
}
