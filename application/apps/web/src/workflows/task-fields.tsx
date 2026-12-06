import { useId, useState } from "react";
import { type RequestSchema, scalar } from "@epm/contracts/workflows";
import { type Choices } from "./fields";
import { TaskRelatedRecord } from "./task-related-record";
import { TimeZoneSelect, ZonedDateTimeInput, zonedInstant } from "../shared/zoned-date-time";
import { useDefaultTimeZone } from "../shared/form-time-zone";

function localDateOffset(days: number, timeZone: string) {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(new Date());
  const [year, month, day] = ["year", "month", "day"].map((part) =>
    Number(parts.find((item) => item.type === part)?.value),
  );
  return new Date(Date.UTC(year, month - 1, day + days)).toISOString().slice(0, 10);
}

function localMorningOffset(days: number, timeZone: string) {
  return zonedInstant(`${localDateOffset(days, timeZone)}T09:00:00`, timeZone);
}

const PRIORITIES = [
  ["low", "Low"],
  ["normal", "Normal"],
  ["high", "High"],
  ["urgent", "Urgent"],
] as const;

const WAITING_KINDS = [
  ["person", "Person"],
  ["organization", "Organization"],
  ["event", "Event"],
  ["other", "Other"],
] as const;

export function TaskCreateFields({
  value,
  onChange,
  disabled,
  editing = false,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  choices: Choices;
  disabled: boolean;
  editing?: boolean;
}) {
  const id = useId();
  const defaultZone = useDefaultTimeZone();
  const timeZone =
    typeof value.dueTimezone === "string" && value.dueTimezone ? value.dueTimezone : defaultZone;
  let dueDate = "";
  if (typeof value.dueAtUtc === "string" && value.dueAtUtc) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone: typeof value.dueTimezone === "string" ? value.dueTimezone : timeZone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).formatToParts(new Date(value.dueAtUtc));
      dueDate = ["year", "month", "day"]
        .map((part) => parts.find((item) => item.type === part)?.value)
        .join("-");
    } catch {
      // Retain incomplete advanced input for validation without breaking the form.
    }
  }

  function setAllDayDate(isoDate: string) {
    if (!isoDate) {
      if (editing) {
        onChange({
          ...value,
          dueAtUtc: null,
          dueTimezone: null,
          isAllDay: false,
        });
      } else {
        const next = { ...value };
        delete next.dueAtUtc;
        delete next.dueTimezone;
        next.isAllDay = false;
        onChange(next);
      }
      return;
    }
    onChange({
      ...value,
      dueAtUtc: zonedInstant(`${isoDate}T00:00:00`, timeZone),
      dueTimezone: timeZone,
      isAllDay: true,
    });
  }

  return (
    <>
      <div>
        <label htmlFor={`${id}-title`}>Title</label>
        <input
          id={`${id}-title`}
          name="title"
          required
          maxLength={255}
          disabled={disabled}
          value={scalar(value.title)}
          onChange={(event) => onChange({ ...value, title: event.target.value })}
        />
      </div>
      <div className="task-due-date-field">
        <label htmlFor={`${id}-due-date`}>Due date (optional)</label>
        <input
          id={`${id}-due-date`}
          type="date"
          value={dueDate}
          disabled={disabled}
          onChange={(event) => setAllDayDate(event.target.value)}
        />
        <div className="review-date-presets" role="group" aria-label="Quick due date presets">
          {(
            [
              [0, "Today"],
              [1, "Tomorrow"],
              [3, "+3 days"],
              [7, "+7 days"],
            ] as const
          ).map(([days, label]) => (
            <button
              key={label}
              type="button"
              disabled={disabled}
              onClick={() => setAllDayDate(localDateOffset(days, timeZone))}
            >
              {label}
            </button>
          ))}
          {dueDate && (
            <button type="button" disabled={disabled} onClick={() => setAllDayDate("")}>
              Clear
            </button>
          )}
        </div>
      </div>
      <div>
        <label htmlFor={`${id}-priority`}>Priority</label>
        <select
          id={`${id}-priority`}
          name="priority"
          disabled={disabled}
          value={scalar(value.priority, "normal")}
          onChange={(event) => onChange({ ...value, priority: event.target.value })}
        >
          {PRIORITIES.map(([key, label]) => (
            <option key={key} value={key}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <div>
        <label htmlFor={`${id}-notes`}>Notes (optional)</label>
        <textarea
          id={`${id}-notes`}
          name="notes"
          rows={3}
          maxLength={10000}
          disabled={disabled}
          value={scalar(value.notes)}
          onChange={(event) =>
            onChange({
              ...value,
              notes: event.target.value || (editing ? null : undefined),
            })
          }
        />
      </div>
      <TaskRelatedRecord value={value} onChange={onChange} disabled={disabled} editing={editing} />
      <details className="task-exact-time-details">
        <summary>Exact time &amp; time zone</summary>
        <ZonedDateTimeInput
          label="Due at"
          value={typeof value.dueAtUtc === "string" ? value.dueAtUtc : ""}
          timeZone={timeZone}
          disabled={disabled}
          onChange={(next) =>
            onChange({
              ...value,
              dueAtUtc: next || (editing ? null : undefined),
              dueTimezone: next ? timeZone : editing ? null : undefined,
              isAllDay: false,
            })
          }
        />
        <TimeZoneSelect
          label="Due time zone"
          value={timeZone}
          disabled={disabled}
          onChange={(next) =>
            onChange({
              ...value,
              dueTimezone: next,
              ...(value.isAllDay === true && dueDate
                ? { dueAtUtc: zonedInstant(`${dueDate}T00:00:00`, next) }
                : {}),
            })
          }
        />
      </details>
    </>
  );
}

export function TaskWaitingFields({
  formKey,
  value,
  onChange,
  disabled,
}: {
  formKey: "task.waiting.set" | "task.waiting.reschedule";
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
}) {
  const id = useId();
  const defaultZone = useDefaultTimeZone();
  const [selectedZone, setSelectedZone] = useState<string>();
  const timeZone =
    typeof value.followUpTimezone === "string" && value.followUpTimezone
      ? value.followUpTimezone
      : (selectedZone ?? defaultZone);
  const followUpAt = typeof value.followUpAt === "string" ? value.followUpAt : "";

  function setFollowUp(nextUtc: string | null) {
    if (!nextUtc) {
      onChange({
        ...value,
        followUpAt: null,
        followUpTimezone: null,
        ...(formKey === "task.waiting.reschedule" ? { clearFollowUp: true } : {}),
      });
      return;
    }
    onChange({
      ...value,
      followUpAt: nextUtc,
      followUpTimezone: timeZone,
      ...(formKey === "task.waiting.reschedule" ? { clearFollowUp: false } : {}),
    });
  }

  return (
    <>
      {formKey === "task.waiting.set" && (
        <>
          <div>
            <label htmlFor={`${id}-kind`}>Waiting for type</label>
            <select
              id={`${id}-kind`}
              name="waitingForKind"
              disabled={disabled}
              value={scalar(value.waitingForKind, "person")}
              onChange={(event) => onChange({ ...value, waitingForKind: event.target.value })}
            >
              {WAITING_KINDS.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          <div>
            <label htmlFor={`${id}-label`}>Who or what you’re waiting for</label>
            <input
              id={`${id}-label`}
              name="waitingForLabel"
              required
              maxLength={255}
              disabled={disabled}
              placeholder="e.g. Plumber quote, Tenant signed addendum"
              value={scalar(value.waitingForLabel)}
              onChange={(event) => onChange({ ...value, waitingForLabel: event.target.value })}
            />
          </div>
        </>
      )}
      <div className="task-due-date-field">
        <ZonedDateTimeInput
          label={
            formKey === "task.waiting.reschedule" ? "Follow-up time" : "Follow-up time (optional)"
          }
          value={followUpAt}
          timeZone={timeZone}
          disabled={disabled}
          onChange={(next) => setFollowUp(next || null)}
        />
        <div className="review-date-presets" role="group" aria-label="Quick follow-up presets">
          {(
            [
              [1, "Tomorrow 9 AM"],
              [3, "+3 days"],
              [7, "+7 days"],
            ] as const
          ).map(([days, label]) => (
            <button
              key={label}
              type="button"
              disabled={disabled}
              onClick={() => setFollowUp(localMorningOffset(days, timeZone))}
            >
              {label}
            </button>
          ))}
          {(followUpAt || formKey === "task.waiting.reschedule") && (
            <button type="button" disabled={disabled} onClick={() => setFollowUp(null)}>
              Remove follow-up date
            </button>
          )}
        </div>
        {formKey === "task.waiting.reschedule" && value.clearFollowUp === true && (
          <p className="field-hint">Follow-up time will be cleared when you save.</p>
        )}
      </div>
      <details className="task-exact-time-details">
        <summary>Time zone ({timeZone})</summary>
        <TimeZoneSelect
          label="Follow-up time zone"
          value={timeZone}
          disabled={disabled}
          onChange={(next) => {
            setSelectedZone(next);
            if (followUpAt) onChange({ ...value, followUpTimezone: next });
          }}
        />
      </details>
    </>
  );
}

export function TaskReminderFields({
  value,
  onChange,
  disabled,
}: {
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
}) {
  const defaultZone = useDefaultTimeZone();
  const timeZone = defaultZone;
  const remindAtUtc = typeof value.remindAtUtc === "string" ? value.remindAtUtc : "";

  return (
    <div className="task-due-date-field">
      <ZonedDateTimeInput
        label="Remind at"
        required
        value={remindAtUtc}
        timeZone={timeZone}
        disabled={disabled}
        onChange={(next) => onChange({ ...value, remindAtUtc: next })}
      />
      <p className="field-hint">Reminder time zone {timeZone}</p>
      <div className="review-date-presets" role="group" aria-label="Quick reminder presets">
        <button
          type="button"
          disabled={disabled}
          onClick={() =>
            onChange({
              ...value,
              remindAtUtc: new Date(Date.now() + 3_600_000).toISOString(),
            })
          }
        >
          In 1 hour
        </button>
        {(
          [
            [1, "Tomorrow 9 AM"],
            [3, "+3 days"],
            [7, "+7 days"],
          ] as const
        ).map(([days, label]) => (
          <button
            key={label}
            type="button"
            disabled={disabled}
            onClick={() =>
              onChange({
                ...value,
                remindAtUtc: localMorningOffset(days, timeZone),
              })
            }
          >
            {label}
          </button>
        ))}
      </div>
    </div>
  );
}
