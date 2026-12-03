import { useId } from "react";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, type Choices } from "./fields";
import { OwnerContactFields } from "./owner-contact-fields";

const SELECTION_STATUSES = [
  ["neutral", "No preference"],
  ["preferred", "Preferred"],
  ["avoid", "Avoid"],
] as const;

export function ProviderCreateFields({
  schema,
  values,
  choices,
  onChange,
  disabled,
  duplicateWarning,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  choices: Choices;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
  duplicateWarning?: string;
}) {
  const id = useId();
  const party = record(values.party);
  const partyKind = scalar(party.partyKind, "organization");
  const selectionStatus = scalar(values.selectionStatus, "neutral");
  const selectedCategories = Array.isArray(values.categoryIds)
    ? values.categoryIds.map(String)
    : [];
  const categoryOptions = choices.categoryIds ?? [];
  const showReason = selectionStatus !== "neutral" || Boolean(scalar(values.selectionReason));

  function updateParty(patch: Record<string, unknown>) {
    onChange({
      ...values,
      party: { ...party, ...patch },
    });
  }

  function toggleCategory(categoryId: string, checked: boolean) {
    const next = checked
      ? [...new Set([...selectedCategories, categoryId])]
      : selectedCategories.filter((item) => item !== categoryId);
    onChange({ ...values, categoryIds: next });
  }

  function fields(keys: string[], requiredKeys: string[] = []) {
    return (
      <Fields
        schema={{
          ...schema,
          required: [...new Set([...(schema.required ?? []), ...requiredKeys])],
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Provider identity">
        <h3>Identity</h3>
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-name`}>
            Display name (required)
            <input
              id={`${id}-name`}
              name="displayName"
              required
              maxLength={240}
              disabled={disabled}
              value={scalar(party.displayName)}
              onChange={(event) => updateParty({ displayName: event.target.value })}
            />
          </label>
          <label htmlFor={`${id}-kind`}>
            Provider type
            <select
              id={`${id}-kind`}
              name="partyKind"
              disabled={disabled}
              value={partyKind}
              onChange={(event) => updateParty({ partyKind: event.target.value })}
            >
              <option value="organization">Business</option>
              <option value="individual">Individual</option>
            </select>
          </label>
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Categories and preference">
        <h3>Categories &amp; preference</h3>
        {categoryOptions.length > 0 && (
          <fieldset disabled={disabled}>
            <legend>Categories (optional)</legend>
            <div className="tidy-form-grid">
              {categoryOptions.map((category) => (
                <label key={category.id}>
                  <input
                    type="checkbox"
                    checked={selectedCategories.includes(category.id)}
                    onChange={(event) => toggleCategory(category.id, event.target.checked)}
                  />{" "}
                  {category.label}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-pref`}>
            Preference
            <select
              id={`${id}-pref`}
              name="selectionStatus"
              disabled={disabled}
              value={selectionStatus}
              onChange={(event) => onChange({ ...values, selectionStatus: event.target.value })}
            >
              {SELECTION_STATUSES.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {showReason && (
            <label htmlFor={`${id}-reason`}>
              Preference reason
              <input
                id={`${id}-reason`}
                name="selectionReason"
                disabled={disabled}
                maxLength={1000}
                value={scalar(values.selectionReason)}
                onChange={(event) =>
                  onChange({ ...values, selectionReason: event.target.value || undefined })
                }
              />
            </label>
          )}
        </div>
        <label htmlFor={`${id}-notes`}>
          Notes (optional)
          <textarea
            id={`${id}-notes`}
            name="notes"
            rows={3}
            disabled={disabled}
            maxLength={4000}
            value={scalar(values.notes)}
            onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
          />
        </label>
      </section>

      <section className="tidy-form-section" aria-label="Contact details">
        <OwnerContactFields
          value={values.contacts}
          disabled={disabled}
          onChange={(contacts) => onChange({ ...values, contacts })}
        />
      </section>

      <section className="tidy-form-section" aria-label="Official identification">
        {fields(["officialIds"], ["officialIds"])}
      </section>

      {(duplicateWarning || values.confirmedNewParty === true) && (
        <section className="tidy-form-section" aria-label="Duplicate confirmation">
          {duplicateWarning && <p role="alert">{duplicateWarning}</p>}
          <label>
            <input
              type="checkbox"
              disabled={disabled}
              checked={values.confirmedNewParty === true}
              onChange={(event) => onChange({ ...values, confirmedNewParty: event.target.checked })}
            />{" "}
            Confirm this is a new provider (not a duplicate)
          </label>
        </section>
      )}
    </div>
  );
}

export function ProviderProfileFields({
  schema,
  values,
  onChange,
  disabled,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
}) {
  const id = useId();
  const selectionStatus = scalar(values.selectionStatus, "neutral");
  const showReason = selectionStatus !== "neutral" || Boolean(scalar(values.selectionReason));

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Preference and notes">
        <h3>Preference &amp; notes</h3>
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-pref`}>
            Preference
            <select
              id={`${id}-pref`}
              name="selectionStatus"
              disabled={disabled}
              value={selectionStatus}
              onChange={(event) => onChange({ ...values, selectionStatus: event.target.value })}
            >
              {SELECTION_STATUSES.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {showReason && (
            <label htmlFor={`${id}-reason`}>
              Preference reason
              <input
                id={`${id}-reason`}
                name="selectionReason"
                disabled={disabled}
                maxLength={1000}
                value={scalar(values.selectionReason)}
                onChange={(event) =>
                  onChange({ ...values, selectionReason: event.target.value || null })
                }
              />
            </label>
          )}
        </div>
        <label htmlFor={`${id}-notes`}>
          Notes (optional)
          <textarea
            id={`${id}-notes`}
            name="notes"
            rows={3}
            disabled={disabled}
            maxLength={4000}
            value={scalar(values.notes)}
            onChange={(event) => onChange({ ...values, notes: event.target.value || null })}
          />
        </label>
      </section>

      <section className="tidy-form-section" aria-label="Official identification">
        <Fields
          schema={{
            ...schema,
            required: [...new Set([...(schema.required ?? []), "officialIds"])],
            properties: schema.properties?.officialIds
              ? { officialIds: schema.properties.officialIds }
              : {},
          }}
          value={values}
          onChange={(next) => onChange(record(next))}
          disabled={disabled}
          showChangeControls={false}
        />
      </section>
    </div>
  );
}
