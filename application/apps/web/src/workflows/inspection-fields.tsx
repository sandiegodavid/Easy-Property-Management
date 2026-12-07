import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { fieldSchema, record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { partyNames } from "../shared/party-names";
import { participantRoleLabel, sortLeaseParticipants } from "../shared/lease-participants";
import { formatDate } from "../shared/presentation";
import { Fields, type Choices } from "./fields";
import { InspectionPhoto } from "./inspection-evidence";
import { readResult } from "./reads";
import {
  InspectionFinalizationSummary,
  useInspectionReadiness,
  type InspectionReport,
} from "./inspection-review";

type ComparisonResponse = components["schemas"]["ComparisonResponse"];

function subset(schema: RequestSchema, keys: string[]): RequestSchema {
  return {
    ...schema,
    properties: Object.fromEntries(
      keys.filter((key) => schema.properties?.[key]).map((key) => [key, schema.properties![key]]),
    ),
  };
}

export function InspectionLeaseBanner({ leaseId }: { leaseId: string }) {
  const { scope } = useWorkspace();
  const context = useQuery({
    queryKey: scope.key("inspection-lease-banner", leaseId),
    retry: false,
    queryFn: async ({ signal }) => {
      const lease = readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      );
      const [spaceResponse, names] = await Promise.all([
        api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: lease.spaceId } },
        }),
        partyNames(
          lease.participants.map((p) => p.tenantPartyId),
          signal,
        ),
      ]);
      const space = readResult(spaceResponse);
      const property = readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: space.propertyId } },
        }),
      );
      return { lease, space, property, names };
    },
  });

  if (!context.data) return null;
  const { lease, space, property, names } = context.data;
  const orderedParticipants = sortLeaseParticipants(lease.participants, names);
  const participantSummaries = orderedParticipants
    .map((p) => {
      const name = names.get(p.tenantPartyId);
      return name ? `${name} (${participantRoleLabel(p.participantRole)})` : null;
    })
    .filter((entry): entry is string => Boolean(entry));
  const lastDay = leaseLastCoveredOn(lease.contractEndsOn);
  const termText = lastDay
    ? `${formatDate(lease.contractStartsOn)} – ${formatDate(lastDay)}`
    : `${formatDate(lease.contractStartsOn)} · Month-to-month`;

  return (
    <section className="record-detail-panel lease-renewal-context" aria-label="Lease summary">
      <dl className="money-facts">
        <div>
          <dt>Rental</dt>
          <dd>
            {property.displayName} · {space.displayName}
          </dd>
        </div>
        <div>
          <dt>{orderedParticipants.length > 1 ? "Participants" : "Tenant"}</dt>
          <dd>
            {participantSummaries.length > 0
              ? participantSummaries.join(", ")
              : "No tenant recorded"}
          </dd>
        </div>
        <div>
          <dt>Lease term</dt>
          <dd>{termText}</dd>
        </div>
      </dl>
    </section>
  );
}

export function InspectionReportFields({
  schema,
  values,
  disabled,
  onChange,
  choices,
  isCreate,
  lockReportKind = false,
  templateItems,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  choices?: Choices;
  isCreate: boolean;
  lockReportKind?: boolean;
  templateItems?: components["schemas"]["TemplateResponse"][];
}) {
  const selectedTemplate = templateItems?.find((template) => template.id === values.templateId);
  function fields(keys: string[], fieldDisabled = disabled) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={fieldDisabled}
        showChangeControls={false}
        renderField={({ key }) => (key === "existingId" ? null : undefined)}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Inspection details">
        <h3>Inspection details</h3>
        {isCreate && values.reportKind === "post_move_out" && (
          <p>
            Enter the planned or actual walkthrough date. Record actual move-out and confirm the
            walkthrough before finalizing.
          </p>
        )}
        <div className="tidy-form-grid">
          {isCreate && fields(["reportKind"], disabled || lockReportKind)}
          {fields(["walkthroughOn", "conductedBy", "tenantPresence"])}
          {fields(["generalNotes"])}
        </div>
      </section>
      {isCreate && schema.properties?.areas && (
        <section className="tidy-form-section" aria-label="Areas and checklist">
          <h3>Areas and checklist</h3>
          <label>
            Checklist template
            <select
              disabled={disabled}
              value={scalar(values.templateId)}

              onChange={(event) =>
                onChange({ ...values, templateId: event.target.value || undefined })
              }
            >
              <option value="">Start blank</option>
              {Boolean(values.templateId) &&
                !choices?.templateId?.some((item) => item.id === values.templateId) && (
                  <option value={scalar(values.templateId)} disabled>
                    Previously selected template unavailable
                  </option>
                )}
              {(choices?.templateId ?? []).map((item) => (
                <option key={item.id} value={item.id}>
                  {item.label}
                </option>
              ))}
            </select>
          </label>
          {selectedTemplate && (
            <details>
              <summary>Preview {selectedTemplate.displayName}</summary>
              <ul>
                {selectedTemplate.items.map((item) => (
                  <li key={item.id}>
                    {item.areaDisplayName} · {item.itemName}
                  </li>
                ))}
              </ul>
            </details>
          )}
          {Boolean(values.templateId) && (
            <p className="field-hint">
              Areas will be copied from the selected template; you can leave custom areas empty or
              add extra areas below.
            </p>
          )}
          {fields(["areas"])}
        </section>
      )}
    </div>
  );
}

export function InspectionFinalizeFields({
  schema,
  values,
  disabled,
  onChange,
  report,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  report?: InspectionReport | null;
}) {
  const readiness = useInspectionReadiness(report);
  const reportKind = report?.reportKind;
  const timingLabel =
    reportKind === "pre_move_in"
      ? "Reason walkthrough was after move-in (required)"
      : reportKind === "post_move_out"
        ? "Reason walkthrough was before move-out (required)"
        : "Reason for off-schedule walkthrough (required)";

  return (
    <div className="tidy-form-sections">
      {report && <InspectionFinalizationSummary report={report} query={readiness} />}
      <section className="tidy-form-section" aria-label="Finalize report">
        <p>
          Finalizing locks the checklist, acknowledgments and attached evidence. Later corrections
          create a new version.
        </p>
        <Fields
          schema={subset(
            schema,
            readiness.data?.timingReasonRequired
              ? ["timingExceptionReason", "confirmed"]
              : ["confirmed"],
          )}
          value={values}
          onChange={(next) => onChange(record(next))}
          disabled={disabled}
          showChangeControls={false}
          fieldLabels={{
            timingExceptionReason: timingLabel,
            confirmed: "I confirm this inspection is ready to finalize",
          }}
        />
      </section>
    </div>
  );
}

export function comparisonErrors(values: Record<string, unknown>) {
  const rows = Array.isArray(values.comparisons) ? values.comparisons.map(record) : [];
  const selected = { preObservationId: new Set<unknown>(), postObservationId: new Set<unknown>() };
  return rows.map((row) => {
    if (!row.preObservationId && !row.postObservationId)
      return "Select a move-in or move-out observation.";
    let duplicate = false;
    for (const key of ["preObservationId", "postObservationId"] as const) {
      if (row[key]) {
        duplicate ||= selected[key].has(row[key]);
        selected[key].add(row[key]);
      }
    }
    if (duplicate) return "An observation can be selected only once.";
    if (!row.comparisonState) return "Choose a result for this comparison.";
    if (
      ["possible_tenant_damage", "not_comparable"].includes(scalar(row.comparisonState)) &&
      !scalar(row.operatorNotes).trim()
    )
      return "Add a note explaining this result.";
    return "";
  });
}

export function InspectionComparisonFields({
  schema,
  values,
  disabled,
  onChange,
  choices,
  comparison,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  choices?: Choices;
  comparison?: ComparisonResponse | null;
}) {
  const preAreas = comparison?.preReport?.areas ?? [];
  const postAreas = comparison?.postReport?.areas ?? [];
  const canAutoMatch = preAreas.length > 0 && postAreas.length > 0;

  const observations = (areas: typeof preAreas) =>
    areas.flatMap((area) =>
      area.observations.map((observation) => ({
        ...observation,
        key: `${area.displayName.trim().toLowerCase()}::${observation.itemName.trim().toLowerCase()}`,
        name: `${area.displayName}: ${observation.itemName}`,
      })),
    );
  const moveIn = observations(preAreas);
  const moveOut = observations(postAreas);
  const existing = Array.isArray(values.comparisons)
    ? (values.comparisons as Record<string, unknown>[]).map(record)
    : [];
  const errors = comparisonErrors(values);
  const preIds = new Set(existing.map((row) => row.preObservationId));
  const postIds = new Set(existing.map((row) => row.postObservationId));
  const pairs = moveIn.flatMap((observation) => {
    if (
      preIds.has(observation.id) ||
      moveIn.filter(({ key }) => key === observation.key).length !== 1
    )
      return [];
    const matches = moveOut.filter(({ key }) => key === observation.key);
    if (matches.length !== 1 || postIds.has(matches[0].id)) return [];
    return [{ before: observation, after: matches[0] }];
  });

  const observedById = new Map([...moveIn, ...moveOut].map((row) => [row.id, row]));
  const byCondition = (id: unknown) => (typeof id === "string" ? observedById.get(id) : undefined);
  function autoMatch() {
    const added = pairs.map(({ before, after }) => ({
      preObservationId: before.id,
      postObservationId: after.id,
      comparisonState:
        before.conditionState === after.conditionState &&
        before.cleanlinessState === after.cleanlinessState &&
        before.notes === after.notes &&
        before.files.length === 0 &&
        after.files.length === 0
          ? "unchanged"
          : undefined,
    }));
    if (added.length) onChange({ ...values, comparisons: [...existing, ...added] });
  }

  return (
    <div className="tidy-form-sections">
      {canAutoMatch && (
        <div className="command-form-actions">
          <button type="button" disabled={disabled || !pairs.length} onClick={autoMatch}>
            Auto-match by room &amp; item
          </button>
          <p>Matching pairs items by name. Choose the condition result for every difference.</p>
          {(moveIn.length > preIds.size + pairs.length ||
            moveOut.length > postIds.size + pairs.length) && (
            <p>
              Some items have no unique match. Review those items and pair them manually if
              appropriate.
            </p>
          )}
        </div>
      )}
      {(moveIn.some((row) => !preIds.has(row.id)) ||
        moveOut.some((row) => !postIds.has(row.id))) && (
        <details>
          <summary>Unpaired observations</summary>
          <div className="tidy-form-grid">
            {[
              { title: "Move-in", rows: moveIn, paired: preIds },
              { title: "Move-out", rows: moveOut, paired: postIds },
            ].map(({ title, rows, paired }) => (
              <div key={title}>
                <h4>{title}</h4>
                <ul>
                  {rows
                    .filter((item) => !paired.has(item.id))
                    .map((item) => (
                      <li key={item.id}>{item.name}</li>
                    ))}
                </ul>
              </div>
            ))}
          </div>
        </details>
      )}
      {existing.map((row, index) => {
        const before = byCondition(row.preObservationId);
        const after = byCondition(row.postObservationId);
        const comparisons = fieldSchema(schema.properties?.comparisons ?? {});
        return (
          <fieldset className="tidy-form-section" key={index}>
            <legend>{after?.name ?? before?.name ?? `Comparison ${index + 1}`}</legend>
            <div className="tidy-form-grid">
              {[
                { title: "Move-in", item: before },
                { title: "Move-out", item: after },
              ].map(({ title, item }) => (
                <div key={title} className="record-detail-panel">
                  <h4>{title}</h4>
                  {item ? (
                    <>
                      <p>
                        {item.name} · {item.conditionState.replaceAll("_", " ")}
                        {item.cleanlinessState &&
                          ` · ${item.cleanlinessState.replaceAll("_", " ")}`}
                      </p>
                      {item.notes && <p>{item.notes}</p>}
                      {item.files.map((file) => (
                        <div key={file.id}>
                          {file.originalName}
                          {!file.available && " · Unavailable"}
                          <InspectionPhoto file={file} />
                        </div>
                      ))}
                    </>
                  ) : (
                    <p>No current observation selected.</p>
                  )}
                </div>
              ))}
            </div>
            {errors[index] && <p id={`comparison-error-${index}`}>{errors[index]}</p>}
            {!!before !== !!after && <p>Only one side is selected for this comparison.</p>}
            <div className="tidy-form-grid">
              <Fields
                schema={comparisons.items ?? {}}
                fieldLabels={{
                  preObservationId: "Move-in observation",
                  postObservationId: "Move-out observation",
                }}
                value={row}
                onChange={(next) => {
                  const changes = record(next);
                  if (
                    changes.preObservationId !== row.preObservationId ||
                    changes.postObservationId !== row.postObservationId
                  ) {
                    delete changes.comparisonState;
                  }
                  onChange({
                    ...values,
                    comparisons: existing.map((old, position) =>
                      index === position ? changes : old,
                    ),
                  });
                }}
                choices={{
                  ...choices,
                  preObservationId:
                    choices?.preObservationId?.filter(
                      (item) => item.id === row.preObservationId || !preIds.has(item.id),
                    ) ?? [],
                  postObservationId:
                    choices?.postObservationId?.filter(
                      (item) => item.id === row.postObservationId || !postIds.has(item.id),
                    ) ?? [],
                }}
                disabled={disabled}
                showChangeControls={false}
              />
            </div>
            <button
              type="button"
              disabled={disabled}
              onClick={() =>
                onChange({
                  ...values,
                  comparisons: existing.filter((_, position) => position !== index),
                })
              }
            >
              Remove comparison {index + 1}
            </button>
          </fieldset>
        );
      })}
      <button
        type="button"
        disabled={disabled || existing.length >= 100}
        onClick={() => onChange({ ...values, comparisons: [...existing, {}] })}
      >
        Add comparisons entry
      </button>
    </div>
  );
}
