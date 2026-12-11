import { useAppointmentClock } from "./appointment-clock";
import { useId } from "react";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { TimeZoneSelect, ZonedDateTimeInput } from "../shared/zoned-date-time";
import { useDefaultTimeZone } from "../shared/form-time-zone";
import { formatAppointmentRange } from "./maintenance-appointment";
import { Fields, type Choices } from "./fields";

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
  choices = {},
  rescheduleRequired = false,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (value: unknown) => void;
  disabled: boolean;
  choices?: Choices;
  rescheduleRequired?: boolean;
}) {
  const defaultZone = useDefaultTimeZone();
  const zone = scalar(value.scheduledTimezone) || defaultZone;
  const startsAtUtc = scalar(value.startsAtUtc);
  const endsAtUtc = scalar(value.endsAtUtc);
  const startMs = startsAtUtc ? Date.parse(startsAtUtc) : Number.NaN;
  const endMs = endsAtUtc ? Date.parse(endsAtUtc) : Number.NaN;
  const endBeforeStart = !Number.isNaN(startMs) && !Number.isNaN(endMs) && endMs <= startMs;
  const hasEntryNotice = Boolean(
    value.entryNoticeSentAt || value.entryNoticeMethod || value.entryNoticeNotes,
  );
  const hasProviderLink = Boolean(value.assignmentId || value.providerPartyId);
  const detailRequired = new Set(schema.required ?? []);
  if (rescheduleRequired) detailRequired.add("rescheduleReason");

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
            required: [...detailRequired],
            properties: Object.fromEntries(
              Object.entries(schema.properties ?? {}).filter(([key]) =>
                ["purpose", "instructions", "rescheduleReason"].includes(key),
              ),
            ),
          }}
          value={value}
          choices={choices}
          disabled={disabled}
          showChangeControls={false}
          onChange={(next) => onChange(record(next))}
        />
      </section>
      <details className="tidy-form-section" open={hasProviderLink || hasEntryNotice}>
        <summary>Provider link &amp; tenant entry notice (optional)</summary>
        <div className="tidy-form-grid">
          <Fields
            schema={{
              ...schema,
              properties: Object.fromEntries(
                Object.entries(schema.properties ?? {}).filter(([key]) =>
                  ["assignmentId", "providerPartyId"].includes(key),
                ),
              ),
            }}
            value={value}
            choices={choices}
            disabled={disabled}
            showChangeControls={false}
            fieldLabels={{
              assignmentId: "Provider assignment",
              providerPartyId: "Provider",
            }}
            onChange={(next) => onChange(record(next))}
          />
          <ZonedDateTimeInput
            label="Entry notice sent at"
            value={scalar(value.entryNoticeSentAt)}
            timeZone={zone}
            disabled={disabled}
            onChange={(next) =>
              onChange({
                ...value,
                entryNoticeSentAt: next || null,
                ...(next ? {} : { entryNoticeMethod: null }),
              })
            }
          />
          <Fields
            schema={{
              ...schema,
              properties: Object.fromEntries(
                Object.entries(schema.properties ?? {}).filter(([key]) =>
                  ["entryNoticeMethod", "entryNoticeNotes"].includes(key),
                ),
              ),
            }}
            value={value}
            disabled={disabled}
            showChangeControls={false}
            fieldLabels={{
              entryNoticeMethod: "Entry notice method",
              entryNoticeNotes: "Entry notice notes",
            }}
            onChange={(next) => onChange(record(next))}
          />
        </div>
      </details>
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
  const renderedAt = useAppointmentClock([Date.parse(scalar(appointment?.startsAtUtc))]);
  const futureWarningId = useId();
  const cancelled = value.cancelled === true;
  const confirmed = value.confirmed === true;
  const reason = scalar(value.reason);
  const startsAtUtc = scalar(appointment?.startsAtUtc);
  const startsAtMs = startsAtUtc ? Date.parse(startsAtUtc) : Number.NaN;
  const isFutureAppointment = !cancelled && Number.isFinite(startsAtMs) && startsAtMs > renderedAt;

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
        {isFutureAppointment && (
          <p id={futureWarningId} className="task-waiting-callout" role="alert">
            This appointment is scheduled for{" "}
            <strong>
              {formatAppointmentRange(
                startsAtUtc,
                scalar(appointment?.endsAtUtc),
                scalar(appointment?.scheduledTimezone, ""),
              )}
            </strong>
            , which is still in the future. Confirm completion only if the visit already took place
            early.
          </p>
        )}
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
              aria-describedby={isFutureAppointment ? futureWarningId : undefined}
              onChange={(event) => onChange({ ...value, confirmed: event.target.checked })}
            />
            I confirm this lifecycle change
          </label>
        </div>
      </section>
    </div>
  );
}
