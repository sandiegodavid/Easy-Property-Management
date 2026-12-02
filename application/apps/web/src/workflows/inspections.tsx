import { useState } from "react";
import { partyNames } from "../shared/party-names";
import { formatDate } from "../shared/presentation";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, workflows, type Workflow } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader, workflowUrl } from "./command";
import { Fields } from "./fields";
import { useSaveCompletion } from "./saved-command";
import { readResult } from "./reads";
import { ReadableFacts } from "./readable-facts";
import { EvidenceItem } from "./evidence-item";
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

export function InspectionList({ lease }: { lease: Lease }) {
  const { scope } = useWorkspace();
  const reports = useQuery({
    queryKey: scope.key("inspection-list", lease.id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/condition-reports", {
          signal,
          params: { path: { lease_id: lease.id } },
        }),
      ),
  });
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
          const kind = lease.status === "executed" ? "pre_move_in" : "post_move_out";
          const current = reports.data.reports.find(
            (report) => report.reportKind === kind && report.status === "draft",
          );
          const finalized = reports.data.reports.filter((report) => report.status === "finalized");
          const missing = (["pre_move_in", "post_move_out"] as const).filter(
            (required) => !finalized.some((report) => report.reportKind === required),
          );
          const hasReports = reports.data.reports.length > 0;
          const extraKeys = [
            ...(hasReports ? ["inspection.report.create"] : []),
            ...(!missing.length ? ["inspection.comparison.review"] : []),
          ];
          return (
            <>
              <div className="command-form-actions">
                {scope.canWrite &&
                  (current ? (
                    <Link className="button-link" to={`/inspections/${current.id}`}>
                      Resume {reportKindLabels[kind].toLowerCase()} inspection
                    </Link>
                  ) : (
                    !finalized.some((report) => report.reportKind === kind) && (
                      <Link
                        className="button-link"
                        to={`${workflowUrl("inspection.report.create", lease.id)}&reportKind=${kind}`}
                      >
                        Start {reportKindLabels[kind].toLowerCase()} inspection
                      </Link>
                    )
                  ))}
                {extraKeys.length > 0 && (
                  <CommandLinks
                    target={lease.id}
                    keys={extraKeys}
                    title="Inspection actions"
                    labels={{ "inspection.report.create": "Create another inspection draft" }}
                    asButtons
                    collapsible={false}
                  />
                )}
              </div>
              {hasReports && missing.length > 0 && (
                <p className="ui-muted">
                  To compare condition, finalize the{" "}
                  {missing.map((entry) => reportKindLabels[entry].toLowerCase()).join(" and ")}{" "}
                  {missing.length === 1 ? "report" : "reports"}.
                </p>
              )}
            </>
          );
        })()}
      {reports.isPending && <p role="status">Loading inspection reports…</p>}
      {reports.error && (
        <p role="alert">
          Inspections are unavailable: {reports.error.message}. The Lease result remains committed.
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
      {templates.isPending && <p role="status">Loading templates…</p>}
      {templates.error && <p role="alert">{templates.error.message}</p>}
      {templates.data?.length === 0 && <p>No inspection templates recorded.</p>}
      {templates.data?.map((item) => {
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
                </div>
              )}
            </header>
            {item.notes && <p>{item.notes}</p>}
            {grouped.size > 0 && (
              <dl className="money-facts">
                {[...grouped.entries()].map(([area, items]) => (
                  <div key={area}>
                    <dt>{area}</dt>
                    <dd>{items.join(", ")}</dd>
                  </div>
                ))}
              </dl>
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
          "acknowledgmentComplete",
          "timingExceptionReason",
          "correctionReason",
          "finalizedAt",
        ]}
      />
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
                "inspection.report.finalize",
              ]
            : item.status === "finalized"
              ? ["inspection.report.correct"]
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
      {item.areas.map((area) => (
        <article className="record-detail-block" key={area.id}>
          <h3>{area.displayName}</h3>
          {area.notes && <p>{area.notes}</p>}
          <div className="inspection-observation-grid">
            {area.observations.map((observation) => (
              <InspectionObservationCard
                key={observation.id}
                report={item}
                observation={observation}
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
}: {
  report: Report;
  observation: Observation;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState(false);
  const [conditionState, setConditionState] = useState<ConditionState>(observation.conditionState);
  const [cleanlinessState, setCleanlinessState] = useState<"" | CleanlinessState>(
    observation.cleanlinessState ?? "",
  );
  const [observedOn, setObservedOn] = useState(observation.observedOn ?? "");
  const [notes, setNotes] = useState(observation.notes ?? "");
  const [isCompleted, setIsCompleted] = useState(observation.isCompleted);

  const patch = useMutation({
    mutationFn: async (
      changes: Omit<
        components["schemas"]["ObservationPatchRequest"],
        "expectedRevision" | "idempotencyKey"
      >,
    ) =>
      readResult(
        await api.PATCH("/api/condition-observations/{observation_id}", {
          params: { path: { observation_id: observation.id } },
          body: {
            expectedRevision: report.revision,
            idempotencyKey: crypto.randomUUID(),
            ...changes,
          },
        }),
      ),
    onSuccess: (updated) => {
      queryClient.setQueryData(scope.key("inspection-record", report.id), updated);
      setEditing(false);
    },
  });

  function openEdit() {
    setConditionState(observation.conditionState);
    setCleanlinessState(observation.cleanlinessState ?? "");
    setObservedOn(observation.observedOn ?? "");
    setNotes(observation.notes ?? "");
    setIsCompleted(observation.isCompleted);
    patch.reset();
    setEditing(true);
  }

  const isDraft = report.status === "draft" && scope.canWrite;

  return (
    <section className="child-record-card" aria-label={observation.itemName}>
      <header className="child-record-heading">
        <h4>{observation.itemName}</h4>
        <span className="record-pill">{observation.isCompleted ? "Completed" : "Open"}</span>
      </header>
      {editing && isDraft ? (
        <form
          className="observation-edit-form"
          onSubmit={(event) => {
            event.preventDefault();
            patch.mutate({
              conditionState,
              cleanlinessState: cleanlinessState || null,
              observedOn: observedOn || undefined,
              notes: notes.trim() || null,
              isCompleted,
            });
          }}
        >
          <div className="observation-edit-grid">
            <label>
              Condition
              <select
                value={conditionState}
                disabled={patch.isPending}
                onChange={(event) => setConditionState(event.target.value as ConditionState)}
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
                value={cleanlinessState}
                disabled={patch.isPending}
                onChange={(event) =>
                  setCleanlinessState(event.target.value as "" | CleanlinessState)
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
                value={observedOn}
                disabled={patch.isPending}
                onChange={(event) => setObservedOn(event.target.value)}
              />
            </label>
          </div>
          <label>
            Notes
            <textarea
              rows={2}
              value={notes}
              disabled={patch.isPending}
              onChange={(event) => setNotes(event.target.value)}
            />
          </label>
          <label className="observation-edit-checkbox">
            <input
              type="checkbox"
              checked={isCompleted}
              disabled={patch.isPending}
              onChange={(event) => setIsCompleted(event.target.checked)}
            />
            Completed
          </label>
          {patch.error && <p role="alert">{patch.error.message}</p>}
          <div className="observation-card-actions">
            <button type="submit" disabled={patch.isPending}>
              {patch.isPending ? "Saving…" : "Save"}
            </button>
            <button type="button" disabled={patch.isPending} onClick={() => setEditing(false)}>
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
                onClick={() => patch.mutate({ isCompleted: !observation.isCompleted })}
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
  const { scope } = useWorkspace();
  const participants = useQuery({
    queryKey: scope.key("inspection-acknowledgment-names", report.leaseId),
    enabled: report.acknowledgments.length > 0,
    retry: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: report.leaseId } },
        }),
      );
      const ids = [...new Set(lease.participants.map((participant) => participant.tenantPartyId))];
      const names = new Map<string, string>();
      for (let offset = 0; offset < ids.length; offset += 100) {
        const rows = readResult(
          await api.GET("/api/parties/names", {
            signal,
            params: { query: { ids: ids.slice(offset, offset + 100) } },
          }),
        );
        for (const row of rows) names.set(row.id, row.displayName);
      }
      return new Map(
        lease.participants.map((participant) => [
          participant.id,
          { partyId: participant.tenantPartyId, name: names.get(participant.tenantPartyId) },
        ]),
      );
    },
  });
  return (
    <section className="record-detail-block">
      <h3>Acknowledgments</h3>
      {participants.error && (
        <p role="alert">Participant names are unavailable. Acknowledgments remain visible.</p>
      )}
      {!report.acknowledgments.length && <p>No acknowledgments recorded.</p>}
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
            <ReadableFacts value={ack} fields={["status", "notes"]} />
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

function areasForReport(report: Report) {
  return report.areas.map((area) => ({
    displayName: area.displayName,
    notes: area.notes,
    observations: area.observations.map((o) => ({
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
      initial.areas = areasForReport(report);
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
      revision: reports.revision,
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
  const [localToday] = useState(() => {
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
    enabled: definition.formKey === "inspection.report.create",
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/condition-checklist-templates", { signal })),
  });
  if (!definition.formKey.startsWith("inspection."))
    return <p role="alert">Unsupported inspection workflow.</p>;
  if (definition.sourceKind && !target)
    return <p role="alert">Select the owning inspection record first.</p>;
  if (source.isPending) return <p role="status">Loading displayed inspection…</p>;
  if (source.error) return <p role="alert">{source.error.message}</p>;
  const item = source.data;
  const kind = params.get("reportKind");
  const initial =
    definition.formKey === "inspection.report.create"
      ? {
          ...item.initial,
          walkthroughOn: localToday,
          ...(kind === "post_move_out" ? { reportKind: kind } : {}),
        }
      : item.initial;
  const leaseId =
    item.report?.leaseId ?? (definition.sourceKind === "inspection_lease" ? target : undefined);
  const choices = {
    templateId:
      templates.data
        ?.filter((t) => !t.archivedAt)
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
                  />
                )
              : definition.formKey === "inspection.report.finalize"
                ? (values, disabled, onChange) => (
                    <InspectionFinalizeFields
                      schema={item.schema}
                      values={values}
                      disabled={disabled}
                      onChange={onChange}
                      reportKind={item.report?.reportKind}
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
                  : undefined
        }
        returnTo={item.returnTo}
        reviewSource={async () => {
          const current = await inspectionSource(definition, target);
          return { revision: current.revision, value: current.value };
        }}
      />
    </>
  );
}
import { FileDownload } from "../shared/file-download";
