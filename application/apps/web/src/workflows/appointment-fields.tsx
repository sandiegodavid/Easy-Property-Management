import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { TimeZoneSelect, ZonedDateTimeInput } from "../shared/zoned-date-time";
import { useDefaultTimeZone } from "../shared/form-time-zone";
import { formatAppointmentRange } from "./maintenance-appointment";
import { Fields } from "./fields";

const DURATION_PRESETS = [
  { label: "+30 min", minutes: 30 },
  { label: "+1 hr", minutes: 60 },
  { label: "+2 hrs", minutes: 120 },
] as const;

export function AppointmentFields({
  schema,
  value,
  onChange,
  disabled,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (value: unknown) => void;
  disabled: boolean;
}) {
  const defaultZone = useDefaultTimeZone();
  const zone = scalar(value.scheduledTimezone) || defaultZone;
  const startsAtUtc = scalar(value.startsAtUtc);
  const endsAtUtc = scalar(value.endsAtUtc);
  const startMs = startsAtUtc ? Date.parse(startsAtUtc) : Number.NaN;
  const endMs = endsAtUtc ? Date.parse(endsAtUtc) : Number.NaN;
  const endBeforeStart = !Number.isNaN(startMs) && !Number.isNaN(endMs) && endMs <= startMs;

  function applyDuration(minutes: number) {
    if (Number.isNaN(startMs)) return;
    const nextEnd = new Date(startMs + minutes * 60_000).toISOString().replace(".000Z", "Z");
    onChange({ ...value, endsAtUtc: nextEnd, scheduledTimezone: zone });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Appointment schedule">
        <h3>Appointment schedule</h3>
        <div className="tidy-form-grid">
          <ZonedDateTimeInput
            label="Starts at"
            required
            value={startsAtUtc}
            timeZone={zone}
            disabled={disabled}
            onChange={(next) => onChange({ ...value, startsAtUtc: next, scheduledTimezone: zone })}
          />
          <ZonedDateTimeInput
            label="Ends at"
            value={endsAtUtc}
            timeZone={zone}
            disabled={disabled}
            onChange={(next) =>
              onChange({ ...value, endsAtUtc: next || null, scheduledTimezone: zone })
            }
          />
        </div>
        {!Number.isNaN(startMs) && (
          <div className="appointment-duration-presets" role="group" aria-label="Duration presets">
            <span className="field-hint">Set end time:</span>
            {DURATION_PRESETS.map((preset) => (
              <button
                key={preset.minutes}
                type="button"
                disabled={disabled}
                onClick={() => applyDuration(preset.minutes)}
              >
                {preset.label}
              </button>
            ))}
            {!!endsAtUtc && (
              <button
                type="button"
                disabled={disabled}
                onClick={() => onChange({ ...value, endsAtUtc: null, scheduledTimezone: zone })}
              >
                Clear end time
              </button>
            )}
          </div>
        )}
        {endBeforeStart && <p role="alert">End time must be after the start time.</p>}
        <div className="appointment-timezone-row">
          <TimeZoneSelect
            value={zone}
            disabled={disabled}
            onChange={(next) => onChange({ ...value, scheduledTimezone: next })}
          />
        </div>
        <p className="record-detail-note">
          Leave the end time blank if it’s unknown. Changing the time zone shows the same
          appointment time in the selected zone.
        </p>
      </section>
      <section className="tidy-form-section" aria-label="Appointment details">
        <h3>Appointment details</h3>
        <Fields
          schema={{
            ...schema,
            properties: Object.fromEntries(
              Object.entries(schema.properties ?? {}).filter(
                ([key]) => !["startsAtUtc", "endsAtUtc", "scheduledTimezone"].includes(key),
              ),
            ),
          }}
          value={value}
          disabled={disabled}
          showChangeControls={false}
          onChange={(next) => onChange(record(next))}
        />
      </section>
    </div>
  );
}

export function AppointmentFinishFields({
  value,
  onChange,
  disabled,
  appointment,
}: {
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  disabled: boolean;
  appointment?: Record<string, unknown>;
}) {
  const cancelled = value.cancelled === true;
  const confirmed = value.confirmed === true;
  const reason = scalar(value.reason);

  return (
    <div className="tidy-form-sections">
      {appointment && (
        <section className="lease-renewal-banner" aria-label="Appointment summary">
          <div>
            <strong>{scalar(appointment.purpose, "Appointment")}</strong>
            <p className="field-hint">
              {formatAppointmentRange(
                scalar(appointment.startsAtUtc),
                scalar(appointment.endsAtUtc),
                scalar(appointment.scheduledTimezone, ""),
              )}
            </p>
            {!!appointment.instructions && (
              <p className="field-hint">Instructions: {scalar(appointment.instructions)}</p>
            )}
          </div>
        </section>
      )}
      <section className="tidy-form-section" aria-label="Appointment outcome">
        <fieldset className="appointment-outcome-toggle">
          <legend>Outcome</legend>
          <label>
            <input
              type="radio"
              name="appointmentOutcome"
              checked={!cancelled}
              disabled={disabled}
              onChange={() => onChange({ ...value, cancelled: false })}
            />
            Completed
          </label>
          <label>
            <input
              type="radio"
              name="appointmentOutcome"
              checked={cancelled}
              disabled={disabled}
              onChange={() => onChange({ ...value, cancelled: true })}
            />
            Cancelled
          </label>
        </fieldset>
        <div className="workflow-field">
          <label>
            {cancelled ? "Cancellation reason (required)" : "Visit outcome note (optional)"}
            <textarea
              rows={3}
              maxLength={1000}
              disabled={disabled}
              required={cancelled}
              placeholder={
                cancelled
                  ? "Explain why this appointment was cancelled"
                  : "Optional summary of what happened during the visit"
              }
              value={reason}
              onChange={(event) => onChange({ ...value, reason: event.target.value })}
            />
          </label>
        </div>
        <div className="workflow-field">
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              disabled={disabled}
              onChange={(event) => onChange({ ...value, confirmed: event.target.checked })}
            />
            I confirm this lifecycle change
          </label>
        </div>
      </section>
    </div>
  );
}
