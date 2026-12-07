import { record, type RequestSchema } from "@epm/contracts/workflows";
import { Fields } from "./fields";
import {
  addLeaseMonthsExclusive,
  leaseExclusiveEnd,
  leaseLastCoveredOn,
} from "../shared/lease-dates";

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
  const notice = typeof values.noticeDueOn === "string" ? values.noticeDueOn : "";
  const response = typeof values.responseDueOn === "string" ? values.responseDueOn : "";
  const checkDeadlines =
    (!!notice && !!response && notice > response) ||
    (!!startsOn && ((!!notice && notice > startsOn) || (!!response && response > startsOn)));

  function fields(keys: string[]) {
    return (
      <Fields
        schema={subset(schema, keys)}
        value={values}
        onChange={(next) => {
          const changed = record(next);
          for (const key of keys) {
            if (
              key !== "proposedStartsOn" &&
              (changed[key] === "" || changed[key] === undefined) &&
              values[key] != null
            ) {
              changed[key] = null;
            }
          }
          onChange(changed);
        }}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  function applyDuration(months: number | null) {
    if (months === null) {
      onChange({ ...values, proposedEndsOn: null });
      return;
    }
    const end = addLeaseMonthsExclusive(startsOn, months);
    if (end) onChange({ ...values, proposedEndsOn: end });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Proposed renewal term">
        <h3>Proposed renewal term</h3>
        <div className="tidy-form-grid receipt-additional-grid">
          {fields(["proposedStartsOn"])}
          <div className="renewal-end-date-field">
            <label>
              Proposed lease ends on
              <input
                name="proposedEndsOn"
                type="date"
                disabled={disabled}
                value={endsOn ? (leaseLastCoveredOn(endsOn) ?? "") : ""}
                onChange={(event) =>
                  onChange({
                    ...values,
                    proposedEndsOn: event.target.value
                      ? leaseExclusiveEnd(event.target.value)
                      : null,
                  })
                }
              />
            </label>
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
                  Clear fixed end date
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
        {checkDeadlines && (
          <p>Check the notice and response dates against the proposed start and the agreement.</p>
        )}
      </section>
    </div>
  );
}

export function LeaseRenewalDecisionFields({
  schema,
  values,
  disabled,
  onChange,
  correcting,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  correcting: boolean;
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
        fieldLabels={{
          correctDecision: "I confirm this corrects the recorded decision",
          notes: "Decision notes",
        }}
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
        {correcting && (
          <>
            <p>The previous outcome remains in the lease’s audit history.</p>
            {fields(["correctDecision"])}
          </>
        )}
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
