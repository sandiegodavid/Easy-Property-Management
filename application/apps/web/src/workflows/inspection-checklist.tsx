import { fieldSchema, record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { Fields } from "./fields";
import type { InspectionReport } from "./inspection-review";

function rows(value: unknown) {
  return Array.isArray(value) ? value.map(record) : [];
}

function moved<T>(items: T[], index: number, direction: number) {
  const result = [...items];
  const next = index + direction;
  [result[index], result[next]] = [result[next], result[index]];
  return result;
}

export function InspectionChecklist({
  schema,
  values,
  onChange,
  disabled,
  report,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (values: Record<string, unknown>) => void;
  disabled: boolean;
  report: InspectionReport;
}) {
  const areaSchema = fieldSchema(fieldSchema(schema.properties?.areas ?? {}).items ?? {});
  const itemSchema = fieldSchema(
    fieldSchema(areaSchema.properties?.observations ?? {}).items ?? {},
  );
  const areas = rows(values.areas);
  const protectedIds = new Set(
    report.areas
      .flatMap((area) => area.observations)
      .filter(
        (item) =>
          item.hasRetainedEvidence ||
          item.files.some((file) =>
            file.links.some((link) => link.entityId === item.id && !link.archivedAt),
          ),
      )
      .map((item) => item.id),
  );
  const update = (areas: Record<string, unknown>[]) => onChange({ ...values, areas });

  return (
    <section aria-label="Inspection checklist" className="tidy-form-sections">
      <p>
        Rename, reorder, or add rooms and items. Existing observations keep their attachments. Items
        with active or archived evidence can be edited but cannot be removed.
      </p>
      {areas.map((area, index) => {
        const observations = rows(area.observations);
        const replaceArea = (next: Record<string, unknown>) =>
          update(areas.map((current, position) => (index === position ? next : current)));
        return (
          <fieldset key={scalar(area.existingId, String(index))} className="tidy-form-section">
            <legend>{scalar(area.displayName) || `Area ${index + 1}`}</legend>
            <div className="tidy-form-grid">
              <Fields
                schema={{
                  ...areaSchema,
                  properties: {
                    displayName: areaSchema.properties?.displayName ?? {},
                    notes: areaSchema.properties?.notes ?? {},
                  },
                }}
                value={area}
                onChange={(value) => replaceArea(record(value))}
                disabled={disabled}
                showChangeControls={false}
              />
            </div>
            <div className="form-actions inspection-checklist-actions">
              <button
                type="button"
                disabled={disabled || index === 0}
                onClick={() => update(moved(areas, index, -1))}
              >
                Move area up
              </button>
              <button
                type="button"
                disabled={disabled || index === areas.length - 1}
                onClick={() => update(moved(areas, index, 1))}
              >
                Move area down
              </button>
              <button
                type="button"
                className="button-danger"
                disabled={
                  disabled || observations.some((item) => protectedIds.has(scalar(item.existingId)))
                }
                onClick={() => update(areas.filter((_, position) => position !== index))}
              >
                Remove area
              </button>
            </div>
            {observations.map((item, itemIndex) => {
              const id = scalar(item.existingId);
              const updateItems = (observations: Record<string, unknown>[]) =>
                replaceArea({ ...area, observations });
              return (
                <fieldset className="tidy-form-section" key={id || itemIndex}>
                  <legend>{scalar(item.itemName) || `Observation ${itemIndex + 1}`}</legend>
                  <div className="tidy-form-grid">
                    <Fields
                      schema={itemSchema}
                      value={item}
                      onChange={(value) =>
                        updateItems(
                          observations.map((current, position) =>
                            position === itemIndex ? record(value) : current,
                          ),
                        )
                      }
                      disabled={disabled}
                      showChangeControls={false}
                      renderField={({ key }) =>
                        ["existingId", "priorObservationId", "usePriorEvidence"].includes(key)
                          ? null
                          : undefined
                      }
                    />
                  </div>
                  {Boolean(item.priorObservationId) && (
                    <label>
                      <input
                        type="checkbox"
                        disabled={disabled}
                        checked={item.usePriorEvidence === true}
                        onChange={(event) =>
                          updateItems(
                            observations.map((current, position) =>
                              position === itemIndex
                                ? { ...current, usePriorEvidence: event.target.checked }
                                : current,
                            ),
                          )
                        }
                      />
                      Reference files from the original observation
                    </label>
                  )}
                  <div className="form-actions inspection-checklist-actions">
                    <button
                      type="button"
                      disabled={disabled || itemIndex === 0}
                      onClick={() => updateItems(moved(observations, itemIndex, -1))}
                    >
                      Move observation up
                    </button>
                    <button
                      type="button"
                      disabled={disabled || itemIndex === observations.length - 1}
                      onClick={() => updateItems(moved(observations, itemIndex, 1))}
                    >
                      Move observation down
                    </button>
                    <button
                      type="button"
                      className="button-danger"
                      disabled={disabled || protectedIds.has(id)}
                      onClick={() =>
                        updateItems(observations.filter((_, position) => position !== itemIndex))
                      }
                    >
                      Remove observation
                    </button>
                    {protectedIds.has(id) && (
                      <Link to={`/inspections/${report.id}#observation-${id}`}>
                        Review attached evidence
                      </Link>
                    )}
                  </div>
                </fieldset>
              );
            })}
            <button
              type="button"
              disabled={disabled || observations.length >= 100}
              onClick={() =>
                replaceArea({
                  ...area,
                  observations: [
                    ...observations,
                    { itemName: "", conditionState: "not_tested", isCompleted: false },
                  ],
                })
              }
            >
              Add observation
            </button>
          </fieldset>
        );
      })}
      <button
        type="button"
        disabled={disabled || areas.length >= 100}
        onClick={() => update([...areas, { displayName: "", observations: [] }])}
      >
        Add area
      </button>
    </section>
  );
}
