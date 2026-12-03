import { fieldSchema, record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, type Choices } from "./fields";
import { PropertyEditFields } from "./property-edit-fields";
import { OwnershipFields } from "./ownership-fields";

function subset(schema: RequestSchema, keys: string[]): RequestSchema {
  return {
    ...schema,
    properties: Object.fromEntries(
      Object.entries(schema.properties ?? {}).filter(([key]) => keys.includes(key)),
    ),
  };
}

export function PropertyCreateFields({
  schema,
  value,
  onChange,
  choices,
  disabled,
  onAddingChange,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  choices: Choices;
  disabled: boolean;
  onAddingChange: (pending: boolean) => void;
}) {
  const rentals = Array.isArray(value.spaces) ? value.spaces.map(record) : [];
  const suites = value.inventoryLayout === "office_suites";
  const rentalSchema = fieldSchema(schema.properties?.spaces ?? {}).items ?? {};
  return (
    <>
      <PropertyEditFields
        schema={schema}
        value={value}
        onChange={onChange}
        disabled={disabled}
        creating
      />
      <fieldset className="property-create-section">
        <legend>Property type and rental layout</legend>
        <div className="property-create-layout">
          <label>
            Property type (required)
            <select
              disabled={disabled}
              value={scalar(value.propertyType, "")}
              onChange={(event) => {
                const next: Record<string, unknown> = {
                  ...value,
                  propertyType: event.target.value,
                };
                delete next.inventoryLayout;
                delete next.spaces;
                onChange(next);
              }}
            >
              <option value="single_family_home">Single-family home</option>
              <option value="condo">Condo</option>
              <option value="townhome">Townhome</option>
              <option value="office">Office</option>
            </select>
          </label>
          {value.propertyType === "office" && (
            <label>
              Rental layout
              <select
                disabled={disabled}
                value={scalar(value.inventoryLayout, "whole_office")}
                onChange={(event) => {
                  const next: Record<string, unknown> = {
                    ...value,
                    inventoryLayout: event.target.value,
                  };
                  if (event.target.value === "office_suites") next.spaces = [{ displayName: "" }];
                  else delete next.spaces;
                  onChange(next);
                }}
              >
                <option value="whole_office">One whole office</option>
                <option value="office_suites">Individually rented suites</option>
              </select>
            </label>
          )}
        </div>
        <p className="property-edit-hint">
          {suites
            ? "Add a suite for each space you rent separately."
            : value.propertyType === "office"
              ? "This creates one rental for the whole office."
              : "This creates one rental for the whole home."}
        </p>
        {(suites || rentals.length > 0) &&
          rentals.map((rental, index) => {
            const updateRental = (patch: Record<string, unknown>) =>
              onChange({
                ...value,
                spaces: rentals.map((item, position) =>
                  position === index ? { ...item, ...patch } : item,
                ),
              });
            return (
              <fieldset key={index} className="property-create-child">
                <legend>{suites ? `Suite ${index + 1}` : "Rental details"}</legend>
                <div className="tidy-form-grid tidy-form-grid--two-col">
                  <div className="workflow-field">
                    <label>
                      Display name (required)
                      <input
                        name="displayName"
                        required
                        disabled={disabled}
                        maxLength={
                          fieldSchema(rentalSchema.properties?.displayName ?? {}).maxLength
                        }
                        value={scalar(rental.displayName)}
                        onChange={(event) => updateRental({ displayName: event.target.value })}
                      />
                    </label>
                  </div>
                  <div className="workflow-field">
                    <label>
                      Suite or floor (optional)
                      <input
                        name="suiteOrFloor"
                        disabled={disabled}
                        maxLength={
                          fieldSchema(rentalSchema.properties?.suiteOrFloor ?? {}).maxLength
                        }
                        value={scalar(rental.suiteOrFloor)}
                        onChange={(event) =>
                          updateRental({ suiteOrFloor: event.target.value || undefined })
                        }
                      />
                    </label>
                  </div>
                  <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
                    <label>
                      Notes (optional)
                      <textarea
                        name="notes"
                        rows={2}
                        disabled={disabled}
                        maxLength={fieldSchema(rentalSchema.properties?.notes ?? {}).maxLength}
                        value={scalar(rental.notes)}
                        onChange={(event) =>
                          updateRental({ notes: event.target.value || undefined })
                        }
                      />
                    </label>
                  </div>
                </div>
                <details>
                  <summary>Initial occupancy and availability (optional)</summary>
                  <Fields
                    schema={subset(fieldSchema(rentalSchema), ["occupancy", "availability"])}
                    value={rental}
                    disabled={disabled}
                    showChangeControls={false}
                    onChange={(next) =>
                      onChange({
                        ...value,
                        spaces: rentals.map((item, position) =>
                          position === index ? record(next) : item,
                        ),
                      })
                    }
                  />
                </details>
                {suites && rentals.length > 1 && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onChange({
                        ...value,
                        spaces: rentals.filter((_, position) => position !== index),
                      })
                    }
                  >
                    Remove suite {index + 1}
                  </button>
                )}
                {!suites && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      const next = { ...value };
                      delete next.spaces;
                      onChange(next);
                    }}
                  >
                    Use default rental
                  </button>
                )}
              </fieldset>
            );
          })}
        {suites && (
          <button
            type="button"
            disabled={disabled || rentals.length >= 100}
            onClick={() => onChange({ ...value, spaces: [...rentals, { displayName: "" }] })}
          >
            Add suite
          </button>
        )}
        {!suites && !rentals.length && (
          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              onChange({
                ...value,
                spaces: [
                  {
                    displayName: value.propertyType === "office" ? "Whole office" : "Whole home",
                  },
                ],
              })
            }
          >
            Customize rental details
          </button>
        )}
      </fieldset>
      <OwnershipFields
        mode="create"
        value={value}
        onChange={onChange}
        choices={choices}
        disabled={disabled}
        onAddingChange={onAddingChange}
      />
    </>
  );
}
