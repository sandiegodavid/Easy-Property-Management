import { useEffect, useRef, useState } from "react";
import { partyNames } from "../shared/party-names";
import { formatDate } from "../shared/presentation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, scalar, workflows, type Workflow } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { Fields, label } from "./fields";
import { useSaveCompletion } from "./saved-command";
import { readResult } from "./reads";
import { ReadableFacts } from "./readable-facts";
import { EvidenceItem } from "./evidence-item";
import {
  InspectionComparisonPanel,
  InspectionHandoff,
  InspectionPrint,
} from "./inspection-summary";
import { InspectionChecklist } from "./inspection-checklist";
import { InlineInspectionEvidence, InspectionPhoto } from "./inspection-evidence";
import {
  InspectionFinalizationSummary,
  inspectionBlocked,
  useInspectionReadiness,
  useInspectionParticipants,
} from "./inspection-review";
import {
  InspectionComparisonFields,
  InspectionFinalizeFields,
  InspectionLeaseBanner,
  InspectionReportFields,
} from "./inspection-fields";

type Report = components["schemas"]["ReportResponse"];
type Lease = components["schemas"]["LeaseResponse"];
type Template = components["schemas"]["TemplateResponse"];
const reportKindLabels: Record<Report["reportKind"], string> = {
  pre_move_in: "Move-in",
  post_move_out: "Move-out",
};
const reportStatusLabels: Record<Report["status"], string> = {
  draft: "Draft",
  finalized: "Finalized",
  superseded: "Superseded",
};

export function useLeaseInspectionReports(leaseId: string | undefined) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("inspection-list", leaseId),
    enabled: !!leaseId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/condition-reports", {
          signal,
          params: { path: { lease_id: leaseId! } },
        }),
      ),
  });
}

export function InspectionList({ lease }: { lease: Lease }) {
  const { scope } = useWorkspace();
  const reports = useLeaseInspectionReports(lease.id);
  return (
    <section id="condition-reports" aria-label="Lease inspections">
      <h3>Inspections</h3>
      <ReadableFacts
        value={reports.data?.attention ?? lease.inspectionAttention}
        fields={["preMoveIn", "postMoveOut"]}
      />
      {reports.data &&
        ["executed", "ended", "terminated"].includes(lease.status) &&
        (() => {
          const finalized = reports.data.reports.filter((report) => report.status === "finalized");
          const missing = (["pre_move_in", "post_move_out"] as const).filter(
            (kind) => !finalized.some((report) => report.reportKind === kind),
          );
          return (
            <>
              <div className="tidy-form-grid">
                {(["pre_move_in", "post_move_out"] as const).map((kind) => {
                  const title = reportKindLabels[kind];
                  const draft = reports.data.reports.find(
                    (report) => report.reportKind === kind && report.status === "draft",
                  );
                  const completed = finalized.find((report) => report.reportKind === kind);
                  const canStart =
                    kind === "pre_move_in" ? lease.status === "executed" : !!lease.actualMoveOutOn;
                  return (
                    <section
                      key={kind}
                      aria-label={`${title} inspection status`}
                      className="record-detail-panel"
                    >
                      <h4>{title}</h4>
                      {draft ? (
                        <Link className="button-link" to={`/inspections/${draft.id}`}>
                          {draft.supersedesReportId
                            ? "Continue correction"
                            : `Resume ${title.toLowerCase()} inspection`}
                        </Link>
                      ) : completed ? (
                        <Link to={`/inspections/${completed.id}`}>
                          View finalized {title.toLowerCase()} report
                        </Link>
                      ) : canStart && scope.canWrite ? (
                        <Link
                          className="button-link"
                          to={`${workflowUrl("inspection.report.create", lease.id)}&reportKind=${kind}`}
                        >
                          Start {title.toLowerCase()} inspection
                        </Link>
                      ) : (
                        <p>
                          {canStart
                            ? "No report recorded."
                            : kind === "post_move_out"
                              ? "Record actual move-out before starting this inspection."
                              : "Review the lease’s move-in history."}
                        </p>
                      )}
                      {draft && completed && (
                        <p>
                          <Link to={`/inspections/${completed.id}`}>
                            View current finalized report
                          </Link>
                        </p>
                      )}
                    </section>
                  );
                })}
              </div>
              <InspectionComparisonPanel leaseId={lease.id} hasPair={!missing.length} />
            </>
          );
        })()}
      {reports.isPending && <p role="status">Loading inspection reports…</p>}
      {reports.error && (
        <p role="alert">
          Inspections are unavailable: {reports.error.message}. The Lease result remains committed.{" "}
          <button type="button" onClick={() => void reports.refetch()}>
            Retry inspections
          </button>
        </p>
      )}
      {reports.data?.reports.length === 0 && <p>No inspection reports recorded.</p>}
      {reports.data?.reports.map((report) => (
        <article className="child-record-card" key={report.id}>
          <header className="child-record-heading">
            <h4>
              <Link to={`/inspections/${report.id}`}>
                {reportKindLabels[report.reportKind]} inspection ·{" "}
                {formatDate(report.walkthroughOn)}
              </Link>
            </h4>
            <span className="record-pill">{reportStatusLabels[report.status]}</span>
          </header>
          <ReadableFacts value={report} fields={["conductedBy", "finalizedAt"]} />
        </article>
      ))}
    </section>
  );
}

export function InspectionWorkspace() {
  const { id } = useParams();
  const [params] = useSearchParams();
  return params.get("workflow") === "file.link.archive" ? (
    <EvidenceArchive key={params.toString()} />
  ) : params.has("workflow") ? (
    <InspectionCommand key={params.toString()} />
  ) : id ? (
    <ReportRecord id={id} />
  ) : (
    <TemplateDirectory />
  );
}
function TemplateDirectory() {
  const { scope } = useWorkspace();
  const [search, setSearch] = useState("");
  const [applies, setApplies] = useState("");
  const [includeArchived, setIncludeArchived] = useState(false);
  const templates = useQuery({
    queryKey: scope.key("inspection-templates"),
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/condition-checklist-templates", { signal })),
  });
  return (
    <section aria-label="Inspection templates">
      <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>
      <header className="lease-detail-heading">
        <h2>Inspection templates</h2>
        <CommandLinks
          keys={["inspection.template.create"]}
          title="Template actions"
          asButtons
          collapsible={false}
        />
      </header>
      <div className="form-actions">
        <label>
          Find template{" "}
          <input type="search" value={search} onChange={(event) => setSearch(event.target.value)} />
        </label>
        <label>
          Applies to{" "}
          <select value={applies} onChange={(event) => setApplies(event.target.value)}>
            <option value="">All types</option>
            <option value="residential">Residential</option>
            <option value="office">Office</option>
            <option value="any">Any rental</option>
          </select>
        </label>
        <label>
          <input
            type="checkbox"
            checked={includeArchived}
            onChange={(event) => setIncludeArchived(event.target.checked)}
          />{" "}
          Include archived
        </label>
      </div>
      {templates.isPending && <p role="status">Loading templates…</p>}
      {templates.error && (
        <p role="alert">
          {templates.error.message}{" "}
          <button type="button" onClick={() => void templates.refetch()}>
            Retry
          </button>
        </p>
      )}
      {templates.data?.length === 0 && <p>No inspection templates recorded.</p>}
      {templates.data
        ?.filter(
          (item) =>
            (includeArchived || !item.archivedAt) &&
            (!applies || item.applicability === applies) &&
            item.displayName.toLowerCase().includes(search.trim().toLowerCase()),
        )
        .sort(
          (left, right) =>
            Number(Boolean(left.archivedAt)) - Number(Boolean(right.archivedAt)) ||
            left.displayName.localeCompare(right.displayName),
        )
        .map((item) => {
          const grouped = new Map<string, string[]>();
          for (const observation of item.items) {
            const list = grouped.get(observation.areaDisplayName) ?? [];
            list.push(observation.itemName);
            grouped.set(observation.areaDisplayName, list);
          }
          return (
            <article className="child-record-card" key={item.id}>
              <header className="child-record-heading">
                <div className="child-record-title-group">
                  <h3>{item.displayName}</h3>
                  <span className="record-pill">
                    {item.archivedAt
                      ? "Archived"
                      : item.applicability
                          .replaceAll("_", " ")
                          .replace(/^\w/, (l) => l.toUpperCase())}
                  </span>
                </div>
                {!item.archivedAt && (
                  <div className="child-record-actions">
                    <CommandLinks
                      target={item.id}
                      keys={["inspection.template.patch"]}
                      title={`Edit ${item.displayName}`}
                      labels={{ "inspection.template.patch": "Edit" }}
                      asButtons
                      collapsible={false}
                    />
                    {scope.canWrite && (
                      <>
                        <Link to={`${workflowUrl("inspection.template.create")}&copy=${item.id}`}>
                          Duplicate template
                        </Link>
                        <Link
                          to={`${workflowUrl("inspection.template.patch", item.id)}&archive=yes`}
                        >
                          Review archive
                        </Link>
                      </>
                    )}
                  </div>
                )}
              </header>
              {item.notes && <p>{item.notes}</p>}
              {grouped.size > 0 && (
                <details>
                  <summary>Preview checklist</summary>
                  <dl className="money-facts">
                    {[...grouped.entries()].map(([area, items]) => (
                      <div key={area}>
                        <dt>{area}</dt>
                        <dd>{items.join(", ")}</dd>
                      </div>
                    ))}
                  </dl>
                </details>
              )}
            </article>
          );
        })}
    </section>
  );
}

function ReportRecord({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const report = useQuery({
    queryKey: scope.key("inspection-record", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/condition-reports/{report_id}", {
          signal,
          params: { path: { report_id: id } },
        }),
      ),
  });
  const predecessorId = report.data?.supersedesReportId;
  const predecessor = useQuery({
    queryKey: scope.key("inspection-record", predecessorId),
    enabled: Boolean(predecessorId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/condition-reports/{report_id}", {
          signal,
          params: { path: { report_id: predecessorId! } },
        }),
      ),
  });
  const lineage = useQuery({
    queryKey: scope.key("inspection-list", report.data?.leaseId),
    enabled: Boolean(report.data && report.data.status !== "draft"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/condition-reports", {
          signal,
          params: { path: { lease_id: report.data!.leaseId } },
        }),
      ),
  });
  const participants = useInspectionParticipants(report.data?.leaseId ?? "");
  const readiness = useInspectionReadiness(report.data);
  const [params, setParams] = useSearchParams();
  const selectedRoom = params.get("room");
  const selectedObservation = params.get("observation");
  const unfinishedOnly = params.get("unfinished") === "yes";
  if (report.isPending || report.error)
    return (
      <>
        <ParentBackLink to="/leasing">← Back to Leasing</ParentBackLink>
        {report.error ? (
          <p role="alert">{report.error.message}</p>
        ) : (
          <p role="status">Loading inspection…</p>
        )}
      </>
    );
  const item = report.data;
  const successor = lineage.data?.reports.find((row) => row.supersedesReportId === item.id);
  const observations = item.areas.flatMap((area) => area.observations);
  const chosenArea =
    selectedRoom ??
    item.areas.find((area) =>
      area.observations.some((observation) => observation.id === selectedObservation),
    )?.id;
  const visible = item.areas.filter((area) => !chosenArea || area.id === chosenArea);
  const visibleObservations = visible
    .flatMap((area) => area.observations)
    .filter((observation) => !unfinishedOnly || !observation.isCompleted);
  const finalizationAvailable = readiness.data && !inspectionBlocked(readiness.data);
  function navigateRoom(areaId: string, observationId?: string) {
    const next = new URLSearchParams(params);
    if (areaId) next.set("room", areaId);
    else next.delete("room");
    if (observationId) next.set("observation", observationId);
    else next.delete("observation");
    setParams(next, { replace: true, preventScrollReset: true });
  }
  return (
    <section className="inspection-report" aria-label="Inspection report">
      <ParentBackLink to={`/leases/${item.leaseId}/inspections`}>
        ← Back to lease inspections
      </ParentBackLink>
      <header className="record-badges inspection-report-heading">
        <h2>{reportKindLabels[item.reportKind]} inspection</h2>
        <span className="record-pill">{reportStatusLabels[item.status]}</span>
      </header>
      <InspectionLeaseBanner leaseId={item.leaseId} />
      <ReadableFacts
        value={item}
        fields={[
          "walkthroughOn",
          "conductedBy",
          "tenantPresence",
          "generalNotes",
          "timingExceptionReason",
          "correctionReason",
          "finalizedAt",
        ]}
      />
      {item.status === "draft" && <InspectionFinalizationSummary report={item} query={readiness} />}
      <CommandLinks
        asButtons
        collapsible={false}
        target={id}
        keys={
          item.status === "draft"
            ? [
                "inspection.report.patch",
                "inspection.report.areas.replace",
                "inspection.report.acknowledge",
                ...(finalizationAvailable ? ["inspection.report.finalize"] : []),
              ]
            : item.status === "finalized"
              ? successor?.status === "draft"
                ? []
                : ["inspection.report.correct"]
              : []
        }
        labels={{
          "inspection.report.patch": "Edit details",
          "inspection.report.areas.replace": "Edit checklist",
          "inspection.report.acknowledge": "Acknowledgments",
          "inspection.report.finalize": "Finalize report",
          "inspection.report.correct": "Correct report",
        }}
        title="Report actions"
      />
      {item.supersedesReportId && (
        <Link to={`/inspections/${item.supersedesReportId}`}>
          Prior report and correction history
        </Link>
      )}
      {successor && (
        <p>
          <Link to={`/inspections/${successor.id}`}>
            {successor.status === "draft" ? "Continue correction" : "View corrected report"}
          </Link>
        </p>
      )}
      {item.status !== "draft" && (
        <InspectionPrint report={item} participants={participants.data} />
      )}
      {item.areas.length > 0 && item.status === "draft" && (
        <section aria-label="Walkthrough controls" className="record-detail-panel">
          <div className="form-actions">
            <label>
              Room
              <select
                value={chosenArea ?? ""}
                onChange={(event) => navigateRoom(event.target.value)}
              >
                <option value="">All rooms</option>
                {item.areas.map((area) => (
                  <option key={area.id} value={area.id}>
                    {area.displayName} ({area.observations.filter((row) => row.isCompleted).length}/
                    {area.observations.length} complete)
                  </option>
                ))}
              </select>
            </label>
            <label>
              <input
                type="checkbox"
                checked={unfinishedOnly}
                onChange={(event) => {
                  const next = new URLSearchParams(params);
                  if (event.target.checked) next.set("unfinished", "yes");
                  else next.delete("unfinished");
                  setParams(next, { replace: true, preventScrollReset: true });
                }}
              />{" "}
              Show unfinished observations
            </label>
          </div>
        </section>
      )}
      {visible.map((area) => (
        <article className="record-detail-block" key={area.id}>
          <h3>{area.displayName}</h3>
          {area.notes && <p>{area.notes}</p>}
          <div className="inspection-observation-grid">
            {area.observations
              .filter((observation) => visibleObservations.includes(observation))
              .map((observation) => (
                <InspectionObservationCard
                  key={observation.id}
                  report={item}
                  observation={observation}
                  predecessor={predecessor.data?.areas
                    .find((prior) => prior.normalizedName === area.normalizedName)
                    ?.observations.find(
                      (prior) => prior.normalizedName === observation.normalizedName,
                    )}
                  predecessorId={predecessorId ?? undefined}
                  spaceId={item.spaceId}
                  onNext={(() => {
                    const position = observations.findIndex(
                      (record) => record.id === observation.id,
                    );
                    const next = observations
                      .slice(position + 1)
                      .find((record) => !record.isCompleted);
                    return next
                      ? () => {
                          const room = item.areas.find(
                            (entry) => entry.id === next.conditionAreaId,
                          );
                          navigateRoom(chosenArea ? (room?.id ?? "") : "", next.id);
                          window.requestAnimationFrame(() => {
                            document.getElementById(`observation-${next.id}`)?.focus();
                          });
                        }
                      : undefined;
                  })()}
                />
              ))}
          </div>
        </article>
      ))}
      <InspectionAcknowledgments report={item} />
    </section>
  );
}

type Observation = Report["areas"][number]["observations"][number];
type ConditionState = Observation["conditionState"];
type CleanlinessState = NonNullable<Observation["cleanlinessState"]>;

const conditionOptions: { value: ConditionState; label: string }[] = [
  { value: "good", label: "Good" },
  { value: "fair", label: "Fair" },
  { value: "poor", label: "Poor" },
  { value: "damaged", label: "Damaged" },
  { value: "missing", label: "Missing" },
  { value: "not_tested", label: "Not tested" },
  { value: "not_applicable", label: "Not applicable" },
];

const cleanlinessOptions: { value: "" | CleanlinessState; label: string }[] = [
  { value: "", label: "Not set" },
  { value: "clean", label: "Clean" },
  { value: "needs_cleaning", label: "Needs cleaning" },
  { value: "not_assessed", label: "Not assessed" },
];

function InspectionObservationCard({
  report,
  observation,
  onNext,
  predecessor,
  predecessorId,
  spaceId,
}: {
  report: Report;
  observation: Observation;
  onNext?: () => void;
  predecessor?: Observation;
  predecessorId?: string;
  spaceId: string;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  type ObservationChanges = Omit<
    components["schemas"]["ObservationPatchRequest"],
    "expectedRevision" | "idempotencyKey"
  >;
  type Draft = { revision: number; values: ObservationChanges; key?: string };
  const storageKey = `inspection-observation:${scope.workspaceId}:${observation.id}`;
  const [draft, setDraft] = useState<Draft | null>(() => {
    if (report.status !== "draft" || !scope.canWrite) return null;
    try {
      return JSON.parse(sessionStorage.getItem(storageKey) ?? "null") as Draft | null;
    } catch {
      return null;
    }
  });
  const [checking, setChecking] = useState(false);
  const [retryOriginal, setRetryOriginal] = useState(false);
  const [feedback, setFeedback] = useState("");
  const step = useRef(false);
  const field = useRef<HTMLSelectElement>(null);
  const state = draft?.values;

  function store(next: Draft | null) {
    if (next) sessionStorage.setItem(storageKey, JSON.stringify(next));
    else sessionStorage.removeItem(storageKey);
    setDraft(next);
  }

  function showSaved(updated: Report) {
    queryClient.setQueryData(scope.key("inspection-record", report.id), updated);
    void queryClient.invalidateQueries({ queryKey: scope.key("inspection-readiness", report.id) });
    store(null);
    setFeedback("Observation saved.");
    if (step.current) onNext?.();
    step.current = false;
  }

  const patch = useMutation({
    mutationFn: async (attempt: Draft & { key: string }) => {
      const response = await api.PATCH("/api/condition-observations/{observation_id}", {
        params: { path: { observation_id: observation.id } },
        body: {
          expectedRevision: attempt.revision,
          idempotencyKey: attempt.key,
          ...attempt.values,
        },
      });
      if (response.response.status < 500 && !response.data)
        store({ revision: attempt.revision, values: attempt.values });
      return readResult(response);
    },
    onSuccess: showSaved,
  });

  function submit(values: ObservationChanges, advance = false) {
    step.current = advance;
    setRetryOriginal(false);
    setFeedback("");
    const attempt = {
      values,
      revision: draft?.revision ?? report.revision,
      key: draft?.key ?? crypto.randomUUID(),
    };
    store(attempt);
    patch.mutate(attempt);
  }

  async function reviewCurrent() {
    setChecking(true);
    try {
      if (draft?.key) {
        const response = await api.GET("/api/inspection-commands/by-key/{key}", {
          params: { path: { key: draft.key } },
        });
        if (response.data && "areas" in response.data.result) {
          showSaved(response.data.result);
        } else if (response.response.status === 404) {
          setRetryOriginal(true);
          setFeedback("No committed change found. Retry the original save.");
        } else {
          setFeedback("The original result is unavailable. Try checking again.");
        }
        return;
      }
      const updated = readResult(
        await api.GET("/api/condition-reports/{report_id}", {
          params: { path: { report_id: report.id } },
        }),
      );
      queryClient.setQueryData(scope.key("inspection-record", report.id), updated);
      if (draft) store({ ...draft, revision: updated.revision });
      patch.reset();
      setFeedback("Review your retained edits against the latest observation before saving.");
    } catch {
      setFeedback("The current inspection is unavailable. Your edits are retained.");
    } finally {
      setChecking(false);
    }
  }

  const editing = Boolean(draft);
  useEffect(() => {
    if (editing) field.current?.focus();
  }, [editing]);

  function openEdit() {
    store({
      revision: report.revision,
      values: {
        conditionState: observation.conditionState,
        cleanlinessState: observation.cleanlinessState,
        observedOn: observation.observedOn,
        notes: observation.notes,
        isCompleted: observation.isCompleted,
      },
    });
    patch.reset();
    setFeedback("");
  }

  function change(values: ObservationChanges) {
    if (draft && !draft.key) store({ ...draft, values: { ...draft.values, ...values } });
  }

  const isDraft = report.status === "draft" && scope.canWrite;

  return (
    <section
      className="child-record-card"
      aria-label={observation.itemName}
      id={`observation-${observation.id}`}
      tabIndex={-1}
    >
      <header className="child-record-heading">
        <h4>{observation.itemName}</h4>
        <span className="record-pill">{observation.isCompleted ? "Completed" : "Open"}</span>
      </header>
      {draft && state && isDraft ? (
        <form
          className="observation-edit-form"
          onSubmit={(event) => {
            event.preventDefault();
            submit(state);
          }}
        >
          <div className="observation-edit-grid">
            <label>
              Condition
              <select
                ref={field}
                value={state.conditionState ?? "not_tested"}
                disabled={patch.isPending || Boolean(draft.key)}
                onChange={(event) =>
                  change({ conditionState: event.target.value as ConditionState })
                }
              >
                {conditionOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Cleanliness
              <select
                value={state.cleanlinessState ?? ""}
                disabled={patch.isPending || Boolean(draft.key)}
                onChange={(event) =>
                  change({
                    cleanlinessState: (event.target.value || null) as CleanlinessState | null,
                  })
                }
              >
                {cleanlinessOptions.map((option) => (
                  <option key={option.value} value={option.value}>
                    {option.label}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Observed on
              <input
                type="date"
                value={state.observedOn ?? ""}
                disabled={patch.isPending || Boolean(draft.key)}
                onChange={(event) => change({ observedOn: event.target.value || null })}
              />
            </label>
          </div>
          <label>
            Notes
            <textarea
              rows={2}
              value={state.notes ?? ""}
              disabled={patch.isPending || Boolean(draft.key)}
              onChange={(event) => change({ notes: event.target.value })}
            />
          </label>
          <label className="observation-edit-checkbox">
            <input
              type="checkbox"
              checked={state.isCompleted ?? false}
              disabled={patch.isPending || Boolean(draft.key)}
              onChange={(event) => change({ isCompleted: event.target.checked })}
            />
            Completed
          </label>
          {patch.error && <p role="alert">{patch.error.message}</p>}
          <div className="observation-card-actions">
            <button
              type="submit"
              disabled={patch.isPending || Boolean(draft.key && !retryOriginal)}
            >
              {patch.isPending ? "Saving…" : draft.key ? "Retry original save" : "Save"}
            </button>
            {onNext && !draft.key && (
              <button
                type="button"
                disabled={patch.isPending}
                onClick={() => submit({ ...state, isCompleted: true }, true)}
              >
                Save and next
              </button>
            )}
            {(draft.key || patch.error || draft.revision !== report.revision) && (
              <button
                type="button"
                disabled={checking || patch.isPending}
                onClick={() => void reviewCurrent()}
              >
                {draft.key ? "Check original save" : "Review latest observation"}
              </button>
            )}
            <button
              type="button"
              disabled={patch.isPending || Boolean(draft.key)}
              onClick={() => store(null)}
            >
              Cancel
            </button>
          </div>
        </form>
      ) : (
        <>
          <ReadableFacts
            value={observation}
            fields={["conditionState", "cleanlinessState", "observedOn", "notes"]}
          />
          {patch.error && <p role="alert">{patch.error.message}</p>}
          {isDraft && (
            <div className="observation-card-actions">
              <button
                type="button"
                disabled={patch.isPending}
                onClick={() => submit({ isCompleted: !observation.isCompleted })}
              >
                {patch.isPending
                  ? "Saving…"
                  : observation.isCompleted
                    ? "Reopen"
                    : "Mark completed"}
              </button>
              <button type="button" disabled={patch.isPending} onClick={openEdit}>
                Edit
              </button>
              <Link
                className="button-link"
                aria-label={`Attach evidence for ${observation.itemName}`}
                to={`${workflowUrl("inspection.evidence.attach", observation.id)}&report=${report.id}`}
              >
                Attach evidence
              </Link>
            </div>
          )}
        </>
      )}
      {predecessor && predecessorId && (
        <details>
          <summary>Prior observation and evidence</summary>
          <ReadableFacts
            value={predecessor}
            fields={["conditionState", "cleanlinessState", "notes"]}
          />
          <Link to={`/inspections/${predecessorId}#observation-${predecessor.id}`}>
            View original observation
            {predecessor.files.length > 0 && ` · ${predecessor.files.length} files`}
          </Link>
        </details>
      )}
      {report.status === "finalized" && scope.canWrite && (
        <div className="form-actions">
          <InspectionHandoff
            leaseId={report.leaseId}
            id={observation.id}
            kind="inspection_observation"
          />
          <Link
            to={`/maintenance?workflow=maintenance.issue.create&spaceId=${spaceId}&inspection=${report.id}`}
          >
            Report a maintenance issue
          </Link>
          <Link
            to={`/tasks?workflow=task.create&relatedEntityType=space&relatedEntityId=${spaceId}&inspection=${report.id}`}
          >
            Add follow-up task
          </Link>
        </div>
      )}
      {feedback && <p role="status">{feedback}</p>}
      {isDraft && <InlineInspectionEvidence report={report} observationId={observation.id} />}
      {observation.files.map((file) => (
        <EvidenceItem key={file.id} name={file.originalName} state={file.storageState}>
          <Link to={`/money?file=${file.id}`}>Metadata and history: {file.originalName}</Link>{" "}
          {file.available ? (
            <FileDownload fileId={file.id} name={file.originalName}>
              Download {file.originalName}
            </FileDownload>
          ) : (
            <span>Content unavailable; opening disabled.</span>
          )}
          <InspectionPhoto file={file} />
          {report.status === "draft" &&
            file.links
              .filter((link) => link.entityId === observation.id && !link.archivedAt)
              .map((link) => (
                <Link key={link.id} to={workflowUrl("file.link.archive", link.id)}>
                  Archive evidence association for {file.originalName}
                </Link>
              ))}
        </EvidenceItem>
      ))}
    </section>
  );
}

function InspectionAcknowledgments({ report }: { report: Report }) {
  const participants = useInspectionParticipants(report.leaseId);
  return (
    <section className="record-detail-block">
      <h3>Acknowledgments</h3>
      <p>
        Acknowledgment records a response to the report separately from attendance at the
        walkthrough.
      </p>
      {participants.error && (
        <p role="alert">Participant names are unavailable. Acknowledgments remain visible.</p>
      )}
      {!report.acknowledgments.length && <p>No acknowledgments required for this walkthrough.</p>}
      {report.acknowledgments.map((ack) => {
        const participant = participants.data?.get(ack.leaseParticipantId);
        return (
          <article className="child-record-card" key={ack.id}>
            <h4>
              {participant ? (
                <Link to={`/tenants?identity=${participant.partyId}`}>
                  {participant.name ?? "Participant name unavailable"}
                </Link>
              ) : participants.isLoading ? (
                "Loading participant name…"
              ) : (
                "Participant name unavailable"
              )}
            </h4>
            {participant?.role && <p>{label(participant.role)}</p>}
            <ReadableFacts value={ack} fields={["status", "acknowledgedOn", "notes"]} />
          </article>
        );
      })}
    </section>
  );
}

function EvidenceArchive() {
  const [params] = useSearchParams();
  const target = params.get("target");
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const result = useQuery({
    queryKey: scope.key("evidence-archive-command-source", session, target),
    enabled: !!target,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const link = readResult(
        await api.GET("/api/file-links/{link_id}", {
          signal,
          params: { path: { link_id: target! } },
        }),
      );
      if (link.entityType !== "condition_observation")
        throw new Error("Select evidence visible in an inspection report.");
      const report = readResult(
        await api.GET("/api/condition-observations/{observation_id}/report", {
          signal,
          params: { path: { observation_id: link.entityId } },
        }),
      );
      return { link, report };
    },
  });
  if (!target) return <p role="alert">Select the evidence association first.</p>;
  if (result.isPending) return <p role="status">Loading evidence association…</p>;
  if (result.error) return <p role="alert">{result.error.message}</p>;
  const { link, report } = result.data;
  if (!params.has("resume") && (link.archivedAt || report.status !== "draft"))
    return (
      <p role="alert">Only active evidence associations on a draft inspection can be archived.</p>
    );
  return (
    <>
      <ParentBackLink to={`/inspections/${report.id}`} />
      <p>Remove the evidence link from this draft. The file stays in history.</p>
      <CommandLoader
        definition={workflows.find((item) => item.formKey === "file.link.archive")!}
        sourceId={target}
        revision={link.revision}
        showParentLink={false}
        returnTo={`/inspections/${report.id}`}
        reviewSource={async () => {
          const current = readResult(
            await api.GET("/api/file-links/{link_id}", { params: { path: { link_id: target } } }),
          );
          return { revision: current.revision, value: current };
        }}
      />
    </>
  );
}

function areasForReport(report: Report, retainIds = false) {
  return report.areas.map((area) => ({
    ...(retainIds ? { existingId: area.id } : {}),
    displayName: area.displayName,
    notes: area.notes,
    observations: area.observations.map((o) => ({
      ...(retainIds ? { existingId: o.id } : {}),
      itemName: o.itemName,
      conditionState: o.conditionState,
      cleanlinessState: o.cleanlinessState,
      observedOn: o.observedOn,
      isCompleted: o.isCompleted,
      notes: o.notes,
    })),
  }));
}
function areasForTemplate(template: Template) {
  const areas = new Map<
    string,
    { displayName: string; observations: { itemName: string; conditionState: string }[] }
  >();
  for (const item of template.items) {
    if (!areas.has(item.areaDisplayName))
      areas.set(item.areaDisplayName, { displayName: item.areaDisplayName, observations: [] });
    areas
      .get(item.areaDisplayName)!
      .observations.push({ itemName: item.itemName, conditionState: "not_tested" });
  }
  return [...areas.values()];
}

async function inspectionSource(definition: Workflow, target?: string, signal?: AbortSignal) {
  if (
    definition.sourceKind === "condition_report" ||
    definition.sourceKind === "condition_observation"
  ) {
    const report =
      definition.sourceKind === "condition_observation"
        ? readResult(
            await api.GET("/api/condition-observations/{observation_id}/report", {
              signal,
              params: { path: { observation_id: target! } },
            }),
          )
        : readResult(
            await api.GET("/api/condition-reports/{report_id}", {
              signal,
              params: { path: { report_id: target! } },
            }),
          );
    const initial: Record<string, unknown> = {};
    if (definition.formKey.endsWith(".patch") || definition.formKey.endsWith(".correct"))
      for (const key of Object.keys(definition.schema.properties ?? {}))
        if (key in report && !key.startsWith("expected") && key !== "correctionReason")
          initial[key] = record(report)[key];
    if (definition.formKey.endsWith(".correct") || definition.formKey.includes("areas"))
      initial.areas = areasForReport(report, definition.formKey.includes("areas"));
    let schema = definition.schema;
    if (definition.formKey.endsWith(".acknowledge")) {
      const leases = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: report.leaseId } },
        }),
      );
      const ack = definition.schema.properties!.acknowledgments;
      const item = typeof ack.additionalProperties === "object" ? ack.additionalProperties : {};
      const participants = leases.participants.filter(
        (p) => p.startsOn <= report.walkthroughOn && (!p.endsOn || p.endsOn > report.walkthroughOn),
      );
      const activeIds = new Set(participants.map((p) => p.id));
      const names = await partyNames(
        participants.map((p) => p.tenantPartyId),
        signal,
      );
      schema = {
        ...schema,
        properties: {
          ...schema.properties,
          acknowledgments: {
            type: "object",
            additionalProperties: false,
            required: participants.map((p) => p.id),
            properties: Object.fromEntries(
              participants.map((p) => [
                p.id,
                {
                  ...item,
                  title: `${names.get(p.tenantPartyId) ?? "Tenant name unavailable"} · ${p.participantRole.replaceAll("_", " ")} (${formatDate(p.startsOn)} – ${p.endsOn ? formatDate(p.endsOn) : "ongoing"})`,
                },
              ]),
            ),
          },
        },
      };
      initial.acknowledgments = Object.fromEntries(
        report.acknowledgments
          .filter((a) => activeIds.has(a.leaseParticipantId))
          .map((a) => [a.leaseParticipantId, { status: a.status, notes: a.notes }]),
      );
    }
    return {
      revision: report.revision,
      initial,
      value: report,
      report,
      template: null,
      comparison: null,
      schema,
      returnTo: `/inspections/${report.id}`,
    };
  }
  if (definition.sourceKind === "condition_template") {
    const templates = readResult(await api.GET("/api/condition-checklist-templates", { signal }));
    const template = templates.find((item) => item.id === target);
    if (!template) throw new Error("Inspection template not found.");
    return {
      revision: template.revision,
      initial: {
        displayName: template.displayName,
        applicability: template.applicability,
        notes: template.notes,
        areas: areasForTemplate(template),
      },
      value: template,
      template,
      report: null,
      comparison: null,
      schema: definition.schema,
      returnTo: "/leasing?templates=true",
    };
  }
  if (definition.sourceKind === "inspection_lease") {
    const reports = readResult(
      await api.GET("/api/leases/{lease_id}/condition-reports", {
        signal,
        params: { path: { lease_id: target! } },
      }),
    );
    const comparison =
      definition.formKey === "inspection.comparison.review"
        ? readResult(
            await api.GET("/api/leases/{lease_id}/condition-comparison", {
              signal,
              params: { path: { lease_id: target! } },
            }),
          )
        : null;
    return {
      revision: comparison?.revision ?? reports.revision,
      initial: comparison
        ? {
            comparisons: comparison.comparisons.map((c) => ({
              preObservationId: c.preObservationId,
              postObservationId: c.postObservationId,
              comparisonState: c.comparisonState,
              operatorNotes: c.operatorNotes,
            })),
          }
        : { reportKind: "pre_move_in", areas: [] },
      value: reports,
      template: null,
      report: null,
      comparison,
      schema: definition.schema,
      returnTo: `/leases/${target}/inspections`,
    };
  }
  return {
    revision: 0,
    initial: { applicability: "any", areas: [] },
    value: {},
    template: null,
    report: null,
    comparison: null,
    schema: definition.schema,
    returnTo: "/leasing?templates=true",
  };
}

function InspectionCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"))!;
  const target = params.get("target") ?? undefined;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const [browserToday] = useState(() => {
    const now = new Date();
    const y = now.getFullYear();
    const m = String(now.getMonth() + 1).padStart(2, "0");
    const d = String(now.getDate()).padStart(2, "0");
    return `${y}-${m}-${d}`;
  });
  const source = useQuery({
    queryKey: scope.key("inspection-command-source", session, target),
    enabled: !definition.sourceKind || !!target,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) => inspectionSource(definition, target, signal),
  });
  const templates = useQuery({
    queryKey: scope.key("inspection-template-choices"),
    enabled:
      definition.formKey === "inspection.report.create" ||
      (definition.formKey === "inspection.template.create" && params.has("copy")),
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/condition-checklist-templates", { signal })),
  });
  const rental = useQuery({
    queryKey: scope.key("inspection-create-rental", target),
    enabled: definition.formKey === "inspection.report.create" && !!target,
    retry: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: target! } },
        }),
      );
      const space = readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: lease.spaceId } },
        }),
      );
      return { lease, space };
    },
  });
  const finalization = useInspectionReadiness(
    definition.formKey === "inspection.report.finalize" ? source.data?.report : undefined,
  );
  if (!definition.formKey.startsWith("inspection."))
    return <p role="alert">Unsupported inspection workflow.</p>;
  if (definition.sourceKind && !target)
    return <p role="alert">Select the owning inspection record first.</p>;
  if (source.isPending || (definition.formKey === "inspection.report.create" && rental.isPending))
    return <p role="status">Loading displayed inspection…</p>;
  if (source.error)
    return (
      <p role="alert">
        {source.error.message}{" "}
        <button type="button" onClick={() => void source.refetch()}>
          Retry inspection
        </button>
      </p>
    );
  if (
    definition.formKey === "inspection.template.create" &&
    params.has("copy") &&
    templates.isPending
  )
    return <p role="status">Loading template to duplicate…</p>;
  if (
    definition.formKey === "inspection.template.create" &&
    params.has("copy") &&
    !templates.data?.some((entry) => entry.id === params.get("copy"))
  )
    return (
      <>
        <ParentBackLink to="/leasing?templates=true" />
        <p role="alert">The template to duplicate is unavailable.</p>
      </>
    );
  const item = source.data;
  const kind = params.get("reportKind");
  const copied = templates.data?.find((entry) => entry.id === params.get("copy"));
  const initial =
    definition.formKey === "inspection.report.create"
      ? {
          ...item.initial,
          walkthroughOn: rental.data?.space.effectiveLocalDate ?? browserToday,
          ...(kind === "post_move_out" ? { reportKind: kind } : {}),
        }
      : definition.formKey === "inspection.template.create" && copied
        ? {
            ...item.initial,
            displayName: `${copied.displayName} (copy)`,
            applicability: copied.applicability,
            notes: copied.notes,
            areas: areasForTemplate(copied),
          }
        : definition.formKey === "inspection.template.patch" && params.get("archive") === "yes"
          ? { ...item.initial, archived: true }
          : item.initial;
  const leaseId =
    item.report?.leaseId ?? (definition.sourceKind === "inspection_lease" ? target : undefined);
  const choices = {
    templateId:
      templates.data
        ?.filter(
          (t) =>
            !t.archivedAt &&
            (t.applicability === "any" ||
              !rental.data ||
              t.applicability ===
                (rental.data.lease.leaseKind === "commercial" ? "office" : "residential")),
        )
        .map((t) => ({ id: t.id, label: t.displayName })) ?? [],
    preObservationId:
      item.comparison?.preReport?.areas.flatMap((a) =>
        a.observations.map((o) => ({
          id: o.id,
          label: `${a.displayName}: ${o.itemName} · ${o.conditionState}`,
        })),
      ) ?? [],
    postObservationId:
      item.comparison?.postReport?.areas.flatMap((a) =>
        a.observations.map((o) => ({
          id: o.id,
          label: `${a.displayName}: ${o.itemName} · ${o.conditionState}`,
        })),
      ) ?? [],
  };
  return (
    <>
      {!completed && <ParentBackLink to={item.returnTo} />}
      {leaseId && <InspectionLeaseBanner leaseId={leaseId} />}
      {rental.isError && (
        <p role="status">
          The property’s date is unavailable. Check the suggested walkthrough date before saving.
        </p>
      )}
      {templates.error && (
        <p role="alert">Template choices are unavailable: {templates.error.message}</p>
      )}
      {item.comparison && (
        <>
          <p>
            {item.comparison.requiresFreshReview
              ? "The reports changed. Review the updated observations before saving."
              : "Pair the move-in and move-out observations you want to compare. Record any deductions separately in Money."}
          </p>
          {[item.comparison.preReport, item.comparison.postReport].map(
            (report) =>
              report && (
                <p key={report.id}>
                  <Link to={`/inspections/${report.id}`}>
                    {reportKindLabels[report.reportKind]} evidence
                  </Link>
                </p>
              ),
          )}
        </>
      )}
      <CommandLoader
        showParentLink={false}
        onSaved={onSaved}
        definition={{ ...definition, schema: item.schema }}
        sourceId={target}
        revision={item.revision}
        initial={initial}
        choices={choices}
        canSubmit={
          definition.formKey === "inspection.report.finalize"
            ? (values) =>
                Boolean(
                  finalization.data &&
                  !inspectionBlocked(finalization.data) &&
                  values.confirmed &&
                  (!finalization.data.timingReasonRequired ||
                    scalar(values.timingExceptionReason).trim()),
                )
            : undefined
        }
        renderFields={
          definition.formKey === "inspection.report.create" ||
          definition.formKey === "inspection.report.patch"
            ? (values, disabled, onChange) => (
                <InspectionReportFields
                  schema={item.schema}
                  values={values}
                  disabled={disabled}
                  onChange={onChange}
                  choices={choices}
                  isCreate={definition.formKey === "inspection.report.create"}
                  templateItems={templates.data}
                />
              )
            : definition.formKey === "inspection.report.areas.replace" && item.report
              ? (values, disabled, onChange) => (
                  <InspectionChecklist
                    schema={item.schema}
                    report={item.report}
                    values={values}
                    disabled={disabled}
                    onChange={onChange}
                  />
                )
              : definition.formKey === "inspection.report.acknowledge" ||
                  definition.formKey === "inspection.report.correct"
                ? (values, disabled, onChange) => (
                    <Fields
                      schema={item.schema}
                      value={values}
                      onChange={(next) => onChange(record(next))}
                      choices={choices}
                      disabled={disabled}
                      showChangeControls={false}
                      renderField={({ key }) => (key === "existingId" ? null : undefined)}
                    />
                  )
                : definition.formKey === "inspection.report.finalize"
                  ? (values, disabled, onChange) => (
                      <InspectionFinalizeFields
                        schema={item.schema}
                        values={values}
                        disabled={disabled}
                        onChange={onChange}
                        report={item.report}
                      />
                    )
                  : definition.formKey === "inspection.comparison.review"
                    ? (values, disabled, onChange) => (
                        <InspectionComparisonFields
                          schema={item.schema}
                          values={values}
                          disabled={disabled}
                          onChange={onChange}
                          choices={choices}
                          comparison={item.comparison}
                        />
                      )
                    : definition.formKey.startsWith("inspection.template.")
                      ? (values, disabled, onChange) => (
                          <Fields
                            schema={item.schema}
                            value={values}
                            onChange={(next) => onChange(record(next))}
                            disabled={disabled}
                            showChangeControls={false}
                            renderField={({ key }) => (key === "existingId" ? null : undefined)}
                          />
                        )
                      : undefined
        }
        returnTo={item.returnTo}
        reviewSource={async () => {
          const current = await inspectionSource(definition, target);
          return {
            revision: current.revision,
            value: current.value,
            accept: () => {
              scope.client.setQueryData(
                scope.key("inspection-command-source", session, target),
                current,
              );
            },
          };
        }}
      />
    </>
  );
}
import { FileDownload } from "../shared/file-download";
