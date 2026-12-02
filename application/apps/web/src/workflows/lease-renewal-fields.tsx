import { record, type RequestSchema } from "@epm/contracts/workflows";
import { Fields } from "./fields";

function addMonthsIso(isoDate: string, months: number) {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!match) return undefined;
  const year = Number(match[1]);
  const monthIndex = Number(match[2]) - 1;
  const day = Number(match[3]);
  const targetMonth = monthIndex + months;
  const targetYear = year + Math.floor(targetMonth / 12);
  const normalizedMonth = ((targetMonth % 12) + 12) % 12;
  const lastDayOfMonth = new Date(Date.UTC(targetYear, normalizedMonth + 1, 0)).getUTCDate();
  const clampedDay = Math.min(day, lastDayOfMonth);
  const next = new Date(Date.UTC(targetYear, normalizedMonth, clampedDay));
  return next.toISOString().slice(0, 10);
}

function subset(schema: RequestSchema, keys: string[]): RequestSchema {
  return {
    ...schema,
    properties: Object.fromEntries(
      keys.filter((key) => schema.properties?.[key]).map((key) => [key, schema.properties![key]]),
    ),
  };
}

export function LeaseRenewalFields({
  schema,
  values,
  disabled,
  onChange,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const startsOn = typeof values.proposedStartsOn === "string" ? values.proposedStartsOn : "";
  const endsOn = typeof values.proposedEndsOn === "string" ? values.proposedEndsOn : "";

  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  function applyDuration(months: number | null) {
    if (months === null) {
      const next = { ...values };
      delete next.proposedEndsOn;
      onChange(next);
      return;
    }
    const end = addMonthsIso(startsOn, months);
    if (end) onChange({ ...values, proposedEndsOn: end });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Proposed renewal term">
        <h3>Proposed renewal term</h3>
        <div className="tidy-form-grid receipt-additional-grid">
          {fields(["proposedStartsOn"])}
          <div className="renewal-end-date-field">
            {fields(["proposedEndsOn"])}
            <div className="renewal-duration-presets" role="group" aria-label="Quick term lengths">
              <button
                type="button"
                disabled={disabled || !startsOn}
                onClick={() => applyDuration(12)}
              >
                +12 months
              </button>
              <button
                type="button"
                disabled={disabled || !startsOn}
                onClick={() => applyDuration(6)}
              >
                +6 months
              </button>
              {endsOn && (
                <button type="button" disabled={disabled} onClick={() => applyDuration(null)}>
                  Month-to-month
                </button>
              )}
            </div>
          </div>
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Deadlines and notes">
        <h3>Deadlines and notes</h3>
        <div className="tidy-form-grid">
          {fields(["noticeDueOn", "responseDueOn"])}
          {fields(["notes"])}
        </div>
      </section>
    </div>
  );
}

export function LeaseRenewalDecisionFields({
  schema,
  values,
  disabled,
  onChange,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => onChange(record(next))}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Renewal decision">
        <div className="tidy-form-grid">
          {fields(["status", "decidedOn"])}
          {fields(["notes"])}
        </div>
        {values.status === "exercised" && (
          <p className="field-hint">
            After saving, use <strong>Create renewal draft</strong> on the lease to draft the new
            lease with these dates.
          </p>
        )}
      </section>
    </div>
  );
}
