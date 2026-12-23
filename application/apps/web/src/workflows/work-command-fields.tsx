import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { TimeZoneSelect, ZonedDateTimeInput, zonedInstant } from "../shared/zoned-date-time";
import { useDefaultTimeZone } from "../shared/form-time-zone";
import { Fields, type Choices } from "./fields";

function localDateOffset(days: number, timeZone: string) {
  const target = new Date(Date.now() + days * 86_400_000);
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(target);
  return ["year", "month", "day"]
    .map((part) => parts.find((item) => item.type === part)?.value)
    .join("-");
}

type Group = [string, string[], string?];
const groups: Record<string, Group[]> = {
  "maintenance.issue.start": [
    ["Start work", [], "Move this issue to In progress. This does not record a completed repair."],
  ],
  "maintenance.issue.resolve": [["Resolution", ["reason"], "Describe how the issue was resolved."]],
  "maintenance.issue.cancel": [
    ["Cancellation", ["reason"], "Explain why this issue is being cancelled."],
  ],
  "maintenance.issue.reopen": [
    ["Reopen issue", ["reason"], "Explain why this issue is being reopened."],
  ],
  "maintenance.quote.create": [
    ["Provider and offer", ["providerPartyId", "label", "receivedOn"]],
    ["Scope and price", ["scopeSummary", "amount"]],
    [
      "Optional schedule and terms",
      [
        "earliestWorkStartOn",
        "estimatedWorkFinishOn",
        "validThrough",
        "termsNotes",
        "replacesQuoteId",
      ],
      "If you enter proposed work dates, enter both the start and finish.",
    ],
  ],
  "maintenance.assignment.create": [
    [
      "Provider selection",
      ["providerPartyId", "quoteId", "selectionReason", "directAssignmentConfirmed"],
    ],
    ["Work instructions", ["instructions"]],
    ["Replace an assignment", ["replacesAssignmentId", "replacementConfirmed", "endReason"]],
    ["Assign a provider marked Avoid", ["avoidOverrideConfirmed", "avoidOverrideReason"]],
  ],
  "maintenance.cost.create": [
    ["Cost information", ["contextKind", "label", "amount", "observedOn"]],
    ["Source and corrections", ["sourceNote", "replacesCostContextId"]],
  ],
  "maintenance.expense.link": [["Paid expense", ["expenseId"]]],
  "maintenance.follow_up.create": [["Follow-up task", ["title", "notes", "priority"]]],
  "maintenance.journal.record": [
    [
      "Work entry",
      ["entryKind", "sourceKind", "assignmentId", "occurredAtUtc", "summary", "detail"],
    ],
    ["Work outcome", ["outcomeStatus", "outcomeSummary", "operatorVerified", "followUpRequired"]],
    [
      "Correction or historical entry",
      ["correctsEntryId", "correctedEntryKind", "correctionReason", "historicalEntryConfirmed"],
    ],
  ],
  "maintenance.quote.withdraw": [
    [
      "Withdraw quote",
      ["reason", "confirmed"],
      "The original quote and supporting documents remain in history.",
    ],
  ],
  "maintenance.quote.decline": [
    [
      "Decline quote",
      ["reason", "confirmed"],
      "The declined quote and supporting documents remain in history.",
    ],
  ],
  "communication.create": [
    ["Conversation", ["subject", "body", "channel", "direction"]],
    ["People and related records", ["participants", "links"]],
    [
      "Record and follow up",
      ["record", "followUp"],
      "Select Record to add the conversation to history now. Leave it unchecked to save a draft.",
    ],
  ],
  "file.upload": [
    [
      "Attachment purpose",
      ["purpose"],
      "Attach supporting evidence to this maintenance issue. Files must be no larger than 50 MiB.",
    ],
  ],
};

export function hasWorkCommandFields(key: string) {
  return key in groups;
}

export function WorkCommandFields({
  formKey,
  schema,
  value,
  onChange,
  choices,
  disabled,
  providerSelectionStatus,
  issueTerminal = false,
}: {
  formKey: string;
  schema: RequestSchema;
  value: Record<string, unknown>;
  onChange: (value: unknown) => void;
  choices: Choices;
  disabled: boolean;
  providerSelectionStatus?: string;
  issueTerminal?: boolean;
}) {
  const defaultZone = useDefaultTimeZone();
  const assignment = formKey === "maintenance.assignment.create";
  function update(next: unknown) {
    if (formKey === "maintenance.cost.create") {
      const updated = { ...record(next) };
      if (updated.contextKind !== value.contextKind && updated.replacesCostContextId) {
        delete updated.replacesCostContextId;
      }
      return onChange(updated);
    }
    if (!assignment) return onChange(next);
    const updated = { ...record(next) };
    if (updated.providerPartyId !== value.providerPartyId) {
      delete updated.quoteId;
      delete updated.selectionReason;
      delete updated.directAssignmentConfirmed;
      delete updated.avoidOverrideConfirmed;
      delete updated.avoidOverrideReason;
    }
    if (updated.quoteId) delete updated.directAssignmentConfirmed;
    else if (updated.providerPartyId) updated.directAssignmentConfirmed = true;
    if (updated.replacesAssignmentId !== value.replacesAssignmentId) {
      delete updated.replacementConfirmed;
      delete updated.endReason;
    }
    onChange(updated);
  }

  return (
    <div className="tidy-form-sections">
      {groups[formKey]?.map(([title, keys, hint]) => {
        const effectiveKind =
          value.entryKind === "correction" ? value.correctedEntryKind : value.entryKind;
        if (
          formKey === "maintenance.journal.record" &&
          title === "Work outcome" &&
          effectiveKind !== "work_completed"
        )
          return null;
        const visible = keys.filter(
          (key) =>
            !(
              formKey === "maintenance.journal.record" &&
              value.entryKind !== "correction" &&
              ["correctsEntryId", "correctedEntryKind", "correctionReason"].includes(key)
            ) &&
            !(
              formKey === "maintenance.journal.record" &&
              key === "historicalEntryConfirmed" &&
              !issueTerminal &&
              value.historicalEntryConfirmed !== true
            ) &&
            !(
              formKey === "maintenance.quote.create" &&
              key === "replacesQuoteId" &&
              !value.replacesQuoteId &&
              !choices.replacesQuoteId?.length
            ) &&
            !(
              formKey === "maintenance.cost.create" &&
              key === "replacesCostContextId" &&
              !value.replacesCostContextId &&
              !choices.replacesCostContextId?.length
            ) &&
            !(
              key === "links" &&
              Array.isArray(value.links) &&
              value.links.length === 1 &&
              record(value.links[0]).entityType === "maintenance_issue"
            ) &&
            (!assignment || assignmentFieldVisible(key, value, choices, providerSelectionStatus)),
        );
        if (keys.length > 0 && visible.length === 0) return null;
        const collapsible =
          formKey === "maintenance.quote.create" && title === "Optional schedule and terms";
        const dynamicRequired = new Set(schema.required ?? []);
        if (formKey === "maintenance.journal.record" && effectiveKind === "work_completed") {
          dynamicRequired.add("outcomeStatus");
          dynamicRequired.add("outcomeSummary");
        }
        if (
          formKey === "maintenance.assignment.create" &&
          value.providerPartyId &&
          providerSelectionStatus &&
          providerSelectionStatus !== "preferred"
        ) {
          dynamicRequired.add("selectionReason");
        }
        const body = (
          <>
            {hint && <p className="record-detail-note">{hint}</p>}
            <div className="tidy-form-grid">
              <Fields
                schema={{
                  ...schema,
                  required: [...dynamicRequired],
                  properties: Object.fromEntries(
                    visible
                      .filter((key) => schema.properties?.[key])
                      .map((key) => [key, schema.properties![key]]),
                  ),
                }}
                value={value}
                onChange={update}
                choices={choices}
                disabled={disabled}
                showChangeControls={false}
                fieldLabels={{
                  amount: "Amount (USD)",
                  providerPartyId: "Provider",
                  quoteId: "Quote",
                  directAssignmentConfirmed: "Assign without a quote",
                  selectionReason: "Why did you choose this provider?",
                  replacementConfirmed: "End the current assignment",
                  endReason: "Why are you replacing this assignment?",
                  avoidOverrideConfirmed: "Assign this provider anyway",
                  avoidOverrideReason: "Why are you making an exception?",
                  expenseId: "Paid expense",
                  assignmentId: "Provider assignment",
                  replacesAssignmentId: "Previous assignment",
                  replacesQuoteId: "Original quote",
                  replacesCostContextId: "Previous cost record",
                  correctsEntryId: "Entry being corrected",
                }}
              />
            </div>
          </>
        );
        if (collapsible) {
          const hasAny = visible.some((key) => value[key] != null && value[key] !== "");
          return (
            <details className="tidy-form-section" key={title} open={hasAny}>
              <summary>{title}</summary>
              {body}
            </details>
          );
        }
        return (
          <section className="tidy-form-section" aria-label={title} key={title}>
            <h3>{title}</h3>
            {body}
          </section>
        );
      })}
      {formKey === "maintenance.follow_up.create" && (
        <FollowUpDeadlineSection
          value={value}
          onChange={(next) => onChange(next)}
          disabled={disabled}
          defaultZone={defaultZone}
        />
      )}
    </div>
  );
}

function FollowUpDeadlineSection({
  value,
  onChange,
  disabled,
  defaultZone,
}: {
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
  defaultZone: string;
}) {
  const timeZone =
    typeof value.dueTimezone === "string" && value.dueTimezone ? value.dueTimezone : defaultZone;
  let dueDate = "";
  if (typeof value.dueAtUtc === "string" && value.dueAtUtc) {
    try {
      const parts = new Intl.DateTimeFormat("en-US", {
        timeZone,
        year: "numeric",
        month: "2-digit",
        day: "2-digit",
      }).formatToParts(new Date(value.dueAtUtc));
      dueDate = ["year", "month", "day"]
        .map((part) => parts.find((item) => item.type === part)?.value)
        .join("-");
    } catch {
      // Keep incomplete input editable.
    }
  }
  function setDate(isoDate: string) {
    if (!isoDate) {
      const next = { ...value };
      delete next.dueAtUtc;
      delete next.dueTimezone;
      onChange(next);
      return;
    }
    onChange({
      ...value,
      dueAtUtc: zonedInstant(`${isoDate}T17:00:00`, timeZone),
      dueTimezone: timeZone,
    });
  }
  return (
    <section className="tidy-form-section" aria-label="Deadline">
      <h3>Deadline</h3>
      <div className="task-due-date-field">
        <label>
          Due date (optional)
          <input
            type="date"
            value={dueDate}
            disabled={disabled}
            onChange={(event) => setDate(event.target.value)}
          />
        </label>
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
              onClick={() => setDate(localDateOffset(days, timeZone))}
            >
              {label}
            </button>
          ))}
          {dueDate && (
            <button type="button" disabled={disabled} onClick={() => setDate("")}>
              Clear
            </button>
          )}
        </div>
      </div>
      <details>
        <summary>Exact time &amp; time zone ({timeZone})</summary>
        <div className="tidy-form-grid">
          <ZonedDateTimeInput
            label="Due at"
            value={scalar(value.dueAtUtc)}
            timeZone={timeZone}
            disabled={disabled}
            onChange={(next) =>
              onChange({
                ...value,
                dueAtUtc: next || null,
                dueTimezone: next ? timeZone : null,
              })
            }
          />
          <TimeZoneSelect
            value={timeZone}
            disabled={disabled}
            onChange={(next) => onChange({ ...value, dueTimezone: next })}
          />
        </div>
      </details>
    </section>
  );
}

function assignmentFieldVisible(
  key: string,
  value: Record<string, unknown>,
  choices: Choices,
  selectionStatus?: string,
) {
  switch (key) {
    case "quoteId":
      return !!value.quoteId || !!choices.quoteId?.length;
    case "directAssignmentConfirmed":
      return false;
    case "selectionReason":
      return !!value.providerPartyId;
    case "replacesAssignmentId":
      return !!value.replacesAssignmentId || !!choices.replacesAssignmentId?.length;
    case "replacementConfirmed":
    case "endReason":
      return !!value.replacesAssignmentId;
    case "avoidOverrideConfirmed":
    case "avoidOverrideReason":
      return selectionStatus === "avoid" || value[key] != null;
    default:
      return true;
  }
}
