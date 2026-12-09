import { fieldSchema, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useId } from "react";
import { label } from "./fields";
import { usStateCode, usStates } from "../shared/us-states";
import { TimeZoneSelect } from "../shared/zoned-date-time";

export function PropertyEditFields({
  schema,
  value,
  onChange,
  disabled,
  creating = false,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  disabled: boolean;
  creating?: boolean;
}) {
  const id = useId();
  const currentTimeZone = typeof value.timeZone === "string" ? value.timeZone : "";
  const currentRegion = typeof value.region === "string" ? value.region : "";
  const selectedState = usStateCode(currentRegion);

  function updateField(key: string, next: string) {
    onChange({
      ...value,
      [key]:
        next === "" && ["addressLine2", "region", "postalCode", "notes"].includes(key)
          ? creating
            ? undefined
            : null
          : next,
    });
  }

  function maxLen(key: string) {
    return fieldSchema(schema.properties?.[key] ?? {}).maxLength;
  }

  return (
    <div className="tidy-form-sections property-edit-sections">
      <section className="tidy-form-section" aria-label="Property details">
        {creating && <h3>Property details</h3>}
        <div className="workflow-field">
          <label htmlFor={`${id}-name`}>
            {label("displayName")}
            {creating && " (required)"}
          </label>
          <input
            id={`${id}-name`}
            name="displayName"
            value={scalar(value.displayName)}
            disabled={disabled}
            maxLength={maxLen("displayName")}
            required
            onChange={(event) => updateField("displayName", event.target.value)}
          />
        </div>
        <div className="workflow-field">
          <label htmlFor={`${id}-notes`}>{label("notes")} (optional)</label>
          <textarea
            id={`${id}-notes`}
            name="notes"
            rows={3}
            value={scalar(value.notes)}
            disabled={disabled}
            maxLength={maxLen("notes")}
            onChange={(event) => updateField("notes", event.target.value)}
          />
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Address and time zone">
        <h3>Address</h3>
        <div className="property-address-street-row">
          <div className="workflow-field">
            <label htmlFor={`${id}-addr1`}>
              {label("addressLine1")}
              {creating && " (required)"}
            </label>
            <input
              id={`${id}-addr1`}
              name="addressLine1"
              value={scalar(value.addressLine1)}
              disabled={disabled}
              maxLength={maxLen("addressLine1")}
              required
              onChange={(event) => updateField("addressLine1", event.target.value)}
            />
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-addr2`}>{label("addressLine2")} (optional)</label>
            <input
              id={`${id}-addr2`}
              name="addressLine2"
              value={scalar(value.addressLine2)}
              disabled={disabled}
              maxLength={maxLen("addressLine2")}
              onChange={(event) => updateField("addressLine2", event.target.value)}
            />
          </div>
        </div>
        <div className="property-address-city-row">
          <div className="workflow-field">
            <label htmlFor={`${id}-city`}>
              {label("city")}
              {creating && " (required)"}
            </label>
            <input
              id={`${id}-city`}
              name="city"
              value={scalar(value.city)}
              disabled={disabled}
              maxLength={maxLen("city")}
              required
              onChange={(event) => updateField("city", event.target.value)}
            />
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-state`}>State</label>
            <select
              id={`${id}-state`}
              name="region"
              value={selectedState}
              disabled={disabled}
              autoComplete="address-level1"
              onChange={(event) => updateField("region", event.target.value)}
            >
              <option value="">Choose a state</option>
              {currentRegion && !usStates.some(([code]) => code === selectedState) && (
                <option value={currentRegion}>{currentRegion} (current value)</option>
              )}
              {usStates.map(([code, name]) => (
                <option key={code} value={code}>
                  {name}
                </option>
              ))}
            </select>
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-postal`}>{label("postalCode")}</label>
            <input
              id={`${id}-postal`}
              name="postalCode"
              value={scalar(value.postalCode)}
              disabled={disabled}
              maxLength={maxLen("postalCode")}
              pattern={
                typeof value.countryCode !== "string" ||
                value.countryCode.trim().toUpperCase() === "US"
                  ? "^\\d{5}(-\\d{4})?$"
                  : undefined
              }
              title={
                typeof value.countryCode !== "string" ||
                value.countryCode.trim().toUpperCase() === "US"
                  ? "Enter a 5-digit US ZIP code or ZIP+4 (e.g., 94105 or 94105-1234)."
                  : undefined
              }
              onChange={(event) => updateField("postalCode", event.target.value)}
            />
          </div>
        </div>
        <details className="task-exact-time-details">
          <summary>Time zone override ({currentTimeZone || "Determine from address"})</summary>
          <TimeZoneSelect
            label="Property time zone"
            emptyOption="Determine from address"
            value={currentTimeZone}
            disabled={disabled}
            onChange={(next) =>
              onChange({ ...value, timeZone: next || (creating ? undefined : null) })
            }
          />
        </details>
      </section>
    </div>
  );
}

export function SpaceFields({
  schema,
  value,
  onChange,
  disabled,
  editing = false,
  kind = "suite",
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  disabled: boolean;
  editing?: boolean;
  kind?: string;
}) {
  const id = useId();
  const title = kind.charAt(0).toUpperCase() + kind.slice(1);
  function maxLen(key: string) {
    return fieldSchema(schema.properties?.[key] ?? {}).maxLength;
  }
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label={`${title} details`}>
        <h3>{title} details</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-name`}>{title} name</label>
            <input
              id={`${id}-name`}
              name="displayName"
              required
              disabled={disabled}
              maxLength={maxLen("displayName")}
              value={scalar(value.displayName)}
              onChange={(event) => onChange({ ...value, displayName: event.target.value })}
            />
          </div>
          {kind === "suite" && (
            <div className="workflow-field">
              <label htmlFor={`${id}-floor`}>Suite or floor (optional)</label>
              <input
                id={`${id}-floor`}
                name="suiteOrFloor"
                disabled={disabled}
                maxLength={maxLen("suiteOrFloor")}
                value={scalar(value.suiteOrFloor)}
                onChange={(event) =>
                  onChange({
                    ...value,
                    suiteOrFloor: event.target.value || (editing ? null : undefined),
                  })
                }
              />
            </div>
          )}
          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-notes`}>Notes (optional)</label>
            <textarea
              id={`${id}-notes`}
              name="notes"
              rows={3}
              disabled={disabled}
              maxLength={maxLen("notes")}
              value={scalar(value.notes)}
              onChange={(event) =>
                onChange({
                  ...value,
                  notes: event.target.value || (editing ? null : undefined),
                })
              }
            />
          </div>
        </div>
      </section>
    </div>
  );
}
