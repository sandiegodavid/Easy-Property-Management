import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { partyNames } from "../shared/party-names";
import { formatDate } from "../shared/presentation";
import { Fields, type Choices } from "./fields";
import { readResult } from "./reads";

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
  const primaryRoles = new Set(["primary_tenant", "business_signatory"]);
  const primary = lease.participants.filter((p) => primaryRoles.has(p.participantRole));
  const shown = primary.length ? primary : lease.participants;
  const tenantNames = shown
    .map((p) => names.get(p.tenantPartyId))
    .filter((name): name is string => Boolean(name));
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
          <dt>{tenantNames.length > 1 ? "Tenants" : "Tenant"}</dt>
          <dd>{tenantNames.length > 0 ? tenantNames.join(", ") : "No tenant recorded"}</dd>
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
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  choices?: Choices;
  isCreate: boolean;
}) {
  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Inspection details">
        <h3>Inspection details</h3>
        <div className="tidy-form-grid">
          {fields(
            isCreate
              ? ["reportKind", "walkthroughOn", "templateId", "conductedBy", "tenantPresence"]
              : ["walkthroughOn", "conductedBy", "tenantPresence"],
          )}
          {fields(["generalNotes"])}
        </div>
      </section>
      {isCreate && schema.properties?.areas && (
        <section className="tidy-form-section" aria-label="Areas and checklist">
          <h3>Areas and checklist</h3>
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
  reportKind,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  reportKind?: "pre_move_in" | "post_move_out";
}) {
  const timingLabel =
    reportKind === "pre_move_in"
      ? "Reason walkthrough was after move-in (optional)"
      : reportKind === "post_move_out"
        ? "Reason walkthrough was before move-out (optional)"
        : "Reason for off-schedule walkthrough (optional)";

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Finalize report">
        <Fields
          schema={subset(schema, ["timingExceptionReason", "confirmed"])}
          value={values}
          onChange={(next) => onChange(record(next))}
          disabled={disabled}
          showChangeControls={false}
          fieldLabels={{ timingExceptionReason: timingLabel }}
        />
      </section>
    </div>
  );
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

  function autoMatch() {
    const postByKey = new Map<string, { id: string; conditionState: string }>();
    for (const area of postAreas) {
      for (const obs of area.observations) {
        const key = `${area.displayName.trim().toLowerCase()}::${obs.itemName.trim().toLowerCase()}`;
        if (!postByKey.has(key))
          postByKey.set(key, { id: obs.id, conditionState: obs.conditionState });
      }
    }
    const existing = Array.isArray(values.comparisons)
      ? (values.comparisons as Record<string, unknown>[])
      : [];
    const pairedPre = new Set(
      existing.map((row) => (typeof row.preObservationId === "string" ? row.preObservationId : "")),
    );
    const added: Record<string, unknown>[] = [];
    for (const area of preAreas) {
      for (const obs of area.observations) {
        if (pairedPre.has(obs.id)) continue;
        const key = `${area.displayName.trim().toLowerCase()}::${obs.itemName.trim().toLowerCase()}`;
        const match = postByKey.get(key);
        if (!match) continue;
        added.push({
          preObservationId: obs.id,
          postObservationId: match.id,
          comparisonState:
            obs.conditionState === match.conditionState ? "unchanged" : "normal_wear",
          operatorNotes: null,
        });
      }
    }
    if (added.length > 0) {
      onChange({ ...values, comparisons: [...existing, ...added] });
    }
  }

  return (
    <div className="tidy-form-sections">
      {canAutoMatch && (
        <div className="command-form-actions">
          <button type="button" disabled={disabled} onClick={autoMatch}>
            Auto-match by room &amp; item
          </button>
        </div>
      )}
      <Fields
        schema={schema}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
      />
    </div>
  );
}
