import { useEffect } from "react";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, type Choices } from "./fields";
import { ReporterFields } from "./reporter-context";

export function MaintenanceCreateFields({
  schema,
  value,
  onChange,
  choices,
  disabled,
  concern,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (value: unknown) => void;
  choices?: Choices;
  disabled: boolean;
  concern: boolean;
}) {
  useEffect(() => {
    if (!concern || !value.propertyId || value.ownerPartyId) return;
    const ownerChoices = choices?.ownerPartyId ?? [];
    if (ownerChoices.length === 1) {
      onChange({ ...value, ownerPartyId: ownerChoices[0].id });
    }
  }, [concern, value, choices?.ownerPartyId, onChange]);

  function handleChange(next: unknown) {
    const updated = { ...record(next) };
    if (updated.propertyId !== value.propertyId) {
      delete updated.spaceId;
      if (concern) {
        delete updated.ownerPartyId;
        delete updated.concernType;
        delete updated.leaseId;
        delete updated.tenantPartyId;
      } else {
        updated.reporter = { role: "manager", subjectKind: "local_operator" };
      }
    } else if (!concern && updated.spaceId !== value.spaceId) {
      const currentReporter = record(updated.reporter);
      if (currentReporter.role === "tenant") {
        updated.reporter = { role: "tenant", subjectKind: "party" };
      }
    }
    onChange(updated);
  }
  const groups: [string, string[]][] = [
    [
      "Property and people",
      [
        "propertyId",
        "spaceId",
        ...(concern ? ["ownerPartyId", "concernType", "leaseId", "tenantPartyId"] : []),
      ],
    ],
    [
      concern ? "Concern details" : "Issue details",
      ["summary", "description", "category", "categoryDetail", "priority"],
    ],
  ];
  const used = new Set([...groups.flatMap(([, keys]) => keys), ...(!concern ? ["reporter"] : [])]);
  const remaining = Object.keys(schema.properties ?? {}).filter(
    (key) => !used.has(key) && !["expectedRevision", "idempotencyKey"].includes(key),
  );
  function fields(keys: string[]) {
    return (
      <Fields
        schema={{
          ...schema,
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={value}
        onChange={handleChange}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
        fieldLabels={{
          propertyId: "Property",
          spaceId: "Home, unit or suite (optional)",
          ownerPartyId: "Owner",
          tenantPartyId: "Tenant",
          leaseId: "Lease",
          subjectKind: "Reported by",
          partyId: "Reporter",
          role: "Reporter role",
        }}
      />
    );
  }
  return (
    <div className="maintenance-create-sections">
      {groups.map(([title, keys]) => (
        <section key={title} aria-label={title} className="maintenance-create-section">
          <h3>{title}</h3>
          <div className="maintenance-create-grid">{fields(keys)}</div>
        </section>
      ))}
      {!concern && (
        <section aria-label="Reported by" className="maintenance-create-section">
          <h3>Reported by</h3>
          <ReporterFields
            value={value}
            onChange={(next) => onChange(next)}
            disabled={disabled}
            propertyId={scalar(value.propertyId, "") || undefined}
            spaceId={scalar(value.spaceId, "") || undefined}
          />
        </section>
      )}
      {remaining.length > 0 && (
        <details className="maintenance-create-section">
          <summary>Follow-up and additional context</summary>
          {fields(remaining)}
        </details>
      )}
    </div>
  );
}
