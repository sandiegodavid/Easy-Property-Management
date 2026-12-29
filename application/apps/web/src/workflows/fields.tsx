import { fieldSchema, record, type RequestSchema } from "@epm/contracts/workflows";
import { useId, useState, type ReactNode } from "react";
import { leasingStatusLabels } from "../shared/leasing-status";
import { OfficialIdFields } from "./official-id-fields";
import {
  TimeZoneSelect,
  ZonedDateTimeInput,
  zonedInstant,
  zonedWallTime,
} from "../shared/zoned-date-time";
import { useDefaultTimeZone } from "../shared/form-time-zone";

export type Choice = { id: string; label: string; revision?: number; historical?: boolean };
export type Choices = Record<string, Choice[]>;
export function label(name: string) {
  const overrides: Record<string, string> = {
    displayName: "Display name",
    confirmed: "I confirm this action",
    confirmedNewParty: "I reviewed possible duplicates and confirm this is a new identity",
    doNotContact: "Do not contact",
    partyId: "Person or business",
    inlineParty: "Create owner identity here",
    expectedTenantRevision: "Displayed Tenant revision",
    expectedCategoryRevision: "Displayed category revision",
    referenceResolutions: "Resolve contact references",
    clear: "Clear this preference",
    ownerKind: "Ownership kind",
    partyKind: "Identity kind",
    effectiveOn: "Effective date",
    availability: "Availability",
    availabilityStatus: "Availability",
    availableNowCount: "Available now count",
    availableLaterCount: "Available later count",
    availableOn: "Available on",
    nearestAvailableOn: "Next available date",
    leaseLastCoveredOn: "Lease end (last covered day)",
    lastCoveredOn: "Last covered day",
    mailing_address: "Mailing address",
    sms: "SMS",
    "sms message": "SMS message",
    sms_message: "SMS message",
    local_operator: "You",
    "local operator": "You",
    methodKind: "Contact type",
    isPrimary: "Make primary for this contact type",
    contractEndsOn: "Contract end boundary (exclusive)",
    receivedByPartyId: "Received by",
    timelinessReviews: "Payment timing reviews",
    scheduleAnchorOn: "Billing cycle start date",
    isProrated: "Prorated",
    prorationNumeratorDays: "Prorated days billed",
    prorationDenominatorDays: "Total days in period",
    responsibilityEndsOn: "Rent responsibility ends",
    responsibilityEndsOnOverride: "Custom rent end date",
    responsibilityBoundaryOn: "Rent end date",
    responsibilityOverrideReason: "Rent end date override reason",
    resolvedAtUtc: "Resolved",
    dismissedAtUtc: "Dismissed",
    waitingClearedAtUtc: "Waiting cleared",
    receivedAtUtc: "Received",
    acknowledgedAtUtc: "Acknowledged",
    reportedAtUtc: "Reported",
    recordedAtUtc: "Recorded",
    dueAtUtc: "Due",
    followUpAtUtc: "Follow-up",
    createdAtUtc: "Created",
    updatedAtUtc: "Updated",
    deletedAtUtc: "Deleted",
  };
  return (
    overrides[name] ??
    name
      .replace(/([A-Z])/g, (letter) => ` ${letter.toLowerCase()}`)
      .replace(/\s+at\s+utc$/i, "")
      .replace(/^./, (letter) => letter.toUpperCase())
  );
}
function seed(schema: RequestSchema): unknown {
  const shape = fieldSchema(schema);
  if (shape.default !== undefined) return shape.default;
  if (shape.type === "object") return {};
  if (shape.type === "array") return [];
  if (shape.type === "boolean") return false;
  return "";
}
const DOLLAR_STRING_FIELDS = new Set(["amount", "calculatorPrincipal"]);
const DOLLAR_INPUT_PATTERN = /^\$?(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d{1,2})?$/;

export function normalizeDollarString(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed || !DOLLAR_INPUT_PATTERN.test(trimmed)) return raw;
  const cleaned = trimmed.replace(/^\$/, "").replaceAll(",", "");
  const [wholeRaw, fracRaw = ""] = cleaned.split(".");
  const whole = BigInt(wholeRaw).toString();
  const frac = fracRaw.padEnd(2, "0");
  return `${whole}.${frac}`;
}

export function clean(schema: RequestSchema, value: unknown, key?: string): unknown {
  const shape = fieldSchema(schema);
  if (value === undefined || value === "") return undefined;
  if (value === null) return null;
  if (shape.type === "string" && typeof value === "string" && key && DOLLAR_STRING_FIELDS.has(key))
    return normalizeDollarString(value);
  if (shape.type === "object") {
    const additionalSchema =
      shape.additionalProperties && typeof shape.additionalProperties === "object"
        ? shape.additionalProperties
        : undefined;
    const allowAdditional = Boolean(additionalSchema) || shape.additionalProperties === true;
    return Object.fromEntries(
      Object.entries(record(value))
        .filter(([childKey]) => !!shape.properties?.[childKey] || allowAdditional)
        .filter(
          ([childKey]) =>
            childKey !== "availableOn" || record(value).availabilityStatus === "available_on",
        )
        .map(([childKey, child]) => {
          const childSchema = shape.properties?.[childKey] ?? additionalSchema;
          return [childKey, childSchema ? clean(childSchema, child, childKey) : child];
        })
        .filter(([, child]) => child !== undefined),
    );
  }
  if (shape.type === "array" && Array.isArray(value))
    return value.map((child) => clean(shape.items ?? {}, child));
  return value;
}

type RenderField = (field: {
  key: string;
  value: unknown;
  required: boolean;
  onChange: (next: unknown) => void;
}) => ReactNode | undefined;

export function Fields({
  schema,
  value,
  onChange,
  path = "",
  choices = {},
  disabled = false,
  showChangeControls = true,
  compactChangeControls = false,
  fieldLabels = {},
  fieldHints = {},
  dateMinimums = {},
  arrayLabels = {},
  renderField,
}: {
  schema: RequestSchema;
  value: unknown;
  onChange: (value: unknown) => void;
  path?: string;
  choices?: Choices;
  disabled?: boolean;
  showChangeControls?: boolean;
  compactChangeControls?: boolean;
  fieldLabels?: Record<string, string>;
  fieldHints?: Record<string, string>;
  dateMinimums?: Record<string, string>;
  arrayLabels?: Record<
    string,
    {
      item: string;
      add: string;
      remove: string;
      addInHeading?: boolean;
      removeInHeading?: boolean;
      itemClassName?: string;
    }
  >;
  renderField?: RenderField;
}) {
  const arrayId = useId();
  const defaultZone = useDefaultTimeZone();
  const [displayZones, setDisplayZones] = useState<Record<string, string>>({});
  const shape = fieldSchema(schema);
  if (shape.type !== "object") return null;
  const values = record(value);
  return (
    <>
      {Object.entries(shape.properties ?? {})
        .filter(
          ([key]) =>
            !(key === "extension" && values.methodKind && values.methodKind !== "phone") &&
            !(
              path === "reporter" &&
              values.subjectKind !== "party" &&
              ["partyId", "historicalSelectionConfirmed", "historicalSelectionReason"].includes(key)
            ) &&
            !(key === "otherPaymentMethodNote" && values.paymentMethodKind !== "other") &&
            !(key === "sourceName" && values.sourceKind !== "other") &&
            !(key === "categoryDetail" && values.category !== "other") &&
            !(
              ["followUpAt", "followUpAtUtc", "followUpTimezone"].includes(key) &&
              values.clearFollowUp === true
            ) &&
            !(key === "availableOn" && values.availabilityStatus !== "available_on") &&
            ![
              "expectedRevision",
              "expectedLeaseRevision",
              "expectedPropertyRevision",
              "idempotencyKey",
              "expectedRentLedgerRevision",
              "taskReviewToken",
            ].includes(key),
        )
        .map(([key, child]) => {
          const current = values[key],
            childShape = fieldSchema(child),
            name =
              fieldLabels[key] ??
              (key === "value" && values.methodKind === "mailing_address"
                ? "Mailing address"
                : key === "value" && values.methodKind === "email"
                  ? "Email"
                  : key === "value" && values.methodKind === "phone"
                    ? "Phone number"
                    : /^[0-9a-f-]{36}$/.test(key)
                      ? (childShape.title ?? label(key))
                      : label(key));
          const fieldPath = path ? `${path}.${key}` : key;
          const update = (next: unknown) => {
            const replacement = { ...values };
            if (key === "availabilityStatus" && next !== "available_on")
              delete replacement.availableOn;
            if (key === "methodKind" && next !== "phone") delete replacement.extension;
            if (path === "reporter") {
              if (key === "partyId" && next !== current) {
                delete replacement.historicalSelectionConfirmed;
                delete replacement.historicalSelectionReason;
              }
              if (key === "role" && (next === "manager" || next === "staff"))
                replacement.subjectKind = "local_operator";
              if (key === "role" && next === "tenant") replacement.subjectKind = "party";
              if (
                (key === "subjectKind" && next === "local_operator") ||
                replacement.subjectKind === "local_operator"
              ) {
                delete replacement.partyId;
                delete replacement.historicalSelectionConfirmed;
                delete replacement.historicalSelectionReason;
              }
            }
            if (key === "category" && next !== "other") delete replacement.categoryDetail;
            if (key === "sourceKind" && next !== "other") delete replacement.sourceName;
            if (key === "clearFollowUp" && next === true) {
              delete replacement.followUpAt;
              delete replacement.followUpAtUtc;
              delete replacement.followUpTimezone;
            }
            if (
              key === "paymentMethodKind" &&
              next !== values.paymentMethodKind &&
              next !== "other"
            ) {
              delete replacement.otherPaymentMethodNote;
            }
            if (key === "partyId" && next) delete replacement.inlineParty;
            if (key === "inlineParty" && next) delete replacement.partyId;
            if (key === "ownerKind" && next === "local_operator") {
              delete replacement.partyId;
              delete replacement.inlineParty;
            }
            if (next === undefined) delete replacement[key];
            else replacement[key] = next;
            if (["entryKind", "correctedEntryKind"].includes(key)) {
              const effective =
                replacement.entryKind === "correction"
                  ? replacement.correctedEntryKind
                  : replacement.entryKind;
              if (replacement.entryKind !== "correction") {
                delete replacement.correctedEntryKind;
                delete replacement.correctsEntryId;
                delete replacement.correctionReason;
              }
              for (const field of [
                "outcomeStatus",
                "outcomeSummary",
                "followUpRequired",
                "operatorVerified",
              ])
                if (effective !== "work_completed") delete replacement[field];
              if (effective === "work_completed") {
                replacement.followUpRequired ??= false;
                replacement.operatorVerified ??= false;
              }
            }
            onChange(replacement);
          };
          const custom = renderField?.({
            key,
            value: current,
            required: !!shape.required?.includes(key),
            onChange: update,
          });
          if (custom !== undefined)
            return (
              <div className="workflow-field" key={key}>
                {custom}
              </div>
            );
          const nullable = child.anyOf?.some((item) => item.type === "null");
          const clearedWithControl = showChangeControls && current === null;
          const options = choices[key];
          if ((key === "partyId" || key === "inlineParty") && values.ownerKind === "local_operator")
            return null;
          if (childShape.type === "object")
            return (
              <fieldset key={key}>
                <legend>{name}</legend>
                {current === undefined ? (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      update(
                        key === "occupancy" && childShape.properties?.effectiveOn
                          ? {
                              effectiveOn:
                                dateMinimums.effectiveOn ?? new Date().toLocaleDateString("en-CA"),
                              ...record(seed(child)),
                            }
                          : seed(child),
                      )
                    }
                  >
                    Add {name.toLowerCase()}
                  </button>
                ) : (
                  <>
                    <Fields
                      schema={childShape}
                      value={current}
                      onChange={update}
                      path={fieldPath}
                      choices={choices}
                      disabled={disabled}
                      showChangeControls={showChangeControls}
                      fieldLabels={fieldLabels}
                      fieldHints={fieldHints}
                      dateMinimums={dateMinimums}
                      arrayLabels={arrayLabels}
                      renderField={renderField}
                      compactChangeControls={compactChangeControls}
                    />
                    {!shape.required?.includes(key) && (
                      <button type="button" disabled={disabled} onClick={() => update(undefined)}>
                        Omit {name.toLowerCase()}
                      </button>
                    )}
                  </>
                )}
              </fieldset>
            );
          if (childShape.type === "array") {
            if (key === "officialIds")
              return (
                <OfficialIdFields
                  key={key}
                  value={current}
                  onChange={update}
                  disabled={disabled}
                  required={
                    Boolean(shape.required?.includes(key)) || (childShape.minItems ?? 0) > 0
                  }
                  documentTypes={
                    fieldSchema(childShape.items ?? {}).properties?.documentType?.enum ?? []
                  }
                  allowsFullNumber={
                    !!fieldSchema(childShape.items ?? {}).properties?.documentNumber
                  }
                />
              );
            const items: unknown[] = Array.isArray(current) ? current : [];
            const labels = arrayLabels[key];
            const itemName = labels?.item ?? name;
            const arrayRequired =
              Boolean(shape.required?.includes(key)) || (childShape.minItems ?? 0) > 0;
            const arrayHeading = arrayRequired ? `${name} (required)` : name;
            const arrayHeadingId = labels?.addInHeading ? `${arrayId}-${key}` : undefined;
            const add = (
              <button
                type="button"
                disabled={disabled || items.length >= Math.min(childShape.maxItems ?? 100, 100)}
                onClick={() => update([...items, seed(childShape.items ?? {})])}
              >
                {labels?.add ?? `Add ${name.toLowerCase()} entry`}
              </button>
            );
            return (
              <fieldset key={key} aria-labelledby={arrayHeadingId}>
                {arrayHeadingId ? (
                  <legend className="workflow-array-heading">
                    <span id={arrayHeadingId}>{arrayHeading}</span>
                    {add}
                  </legend>
                ) : (
                  <legend>{arrayHeading}</legend>
                )}
                {items.map((item, index) => {
                  const headingId = labels?.removeInHeading
                    ? `${arrayId}-${key}-${index}`
                    : undefined;
                  const remove = (
                    <button
                      type="button"
                      disabled={disabled}
                      aria-describedby={headingId}
                      className={headingId ? "workflow-array-remove" : undefined}
                      onClick={() => update(items.filter((_, position) => position !== index))}
                    >
                      {labels?.remove ?? `Remove ${name.toLowerCase()} ${index + 1}`}
                    </button>
                  );
                  return (
                    <fieldset
                      key={index}
                      aria-labelledby={headingId}
                      className={labels?.itemClassName}
                    >
                      {headingId ? (
                        <legend className="workflow-array-heading">
                          <span id={headingId}>
                            {itemName} {index + 1}
                          </span>
                          {remove}
                        </legend>
                      ) : (
                        <legend>
                          {itemName} {index + 1}
                        </legend>
                      )}
                      {fieldSchema(childShape.items ?? {}).type === "object" ? (
                        <Fields
                          schema={childShape.items ?? {}}
                          value={item}
                          onChange={(next) =>
                            update(items.map((old, position) => (position === index ? next : old)))
                          }
                          path={`${fieldPath}.${index}`}
                          choices={choices}
                          disabled={disabled}
                          showChangeControls={showChangeControls}
                          fieldLabels={fieldLabels}
                          arrayLabels={arrayLabels}
                          renderField={renderField}
                          compactChangeControls={compactChangeControls}
                        />
                      ) : (
                        <label>
                          {itemName} {index + 1}
                          <select
                            value={typeof item === "string" ? item : ""}
                            disabled={disabled}
                            onChange={(event) =>
                              update(
                                items.map((old, position) =>
                                  position === index ? event.target.value : old,
                                ),
                              )
                            }
                          >
                            <option value="">
                              {key === "receivedByPartyId" ? "You (default)" : "Choose…"}
                            </option>
                            {(options ?? []).map((option) => (
                              <option key={option.id} value={option.id}>
                                {option.label}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      {!headingId && remove}
                    </fieldset>
                  );
                })}
                {!arrayHeadingId && add}
              </fieldset>
            );
          }
          const changeOptions = (
            <>
              {showChangeControls && nullable && (
                <label>
                  <input
                    type="checkbox"
                    disabled={disabled}
                    checked={current === null}
                    onChange={(event) => update(event.target.checked ? null : undefined)}
                  />
                  Clear {name.toLowerCase()}
                </label>
              )}
              {showChangeControls &&
                !shape.required?.includes(key) &&
                current !== undefined &&
                current !== null && (
                  <button type="button" disabled={disabled} onClick={() => update(undefined)}>
                    Leave {name.toLowerCase()} unchanged / omit
                  </button>
                )}
            </>
          );
          const zoneFields: Record<string, string> = {
            dueTimezone: "Due time zone",
            remindTimezone: "Reminder time zone",
            followUpTimezone: "Follow up timezone",
            occurredTimezone: "Time zone",
          };
          const instantFields: Record<string, [string, string]> = {
            dueAtUtc: ["Due at", "dueTimezone"],
            remindAtUtc: ["Remind at", "remindTimezone"],
            followUpAt: ["Follow up at", "followUpTimezone"],
            occurredAtUtc: ["When it happened", "occurredTimezone"],
          };
          if (zoneFields[key])
            return (
              <div className="workflow-field" key={key}>
                <TimeZoneSelect
                  label={zoneFields[key]}
                  value={typeof current === "string" && current ? current : defaultZone}
                  required={shape.required?.includes(key)}
                  disabled={disabled}
                  onChange={(next) => {
                    if (
                      key === "dueTimezone" &&
                      values.isAllDay === true &&
                      typeof values.dueAtUtc === "string" &&
                      values.dueAtUtc !== ""
                    ) {
                      const day = zonedWallTime(
                        values.dueAtUtc,
                        typeof current === "string" && current ? current : defaultZone,
                      ).slice(0, 10);
                      onChange({
                        ...values,
                        dueTimezone: next,
                        dueAtUtc: zonedInstant(`${day}T00:00:00`, next),
                      });
                    } else update(next);
                  }}
                />
                {changeOptions}
              </div>
            );
          if (instantFields[key]) {
            const [title, zoneKey] = instantFields[key];
            const hasZoneField = !!shape.properties?.[zoneKey];
            const timeZone =
              typeof values[zoneKey] === "string" && values[zoneKey]
                ? values[zoneKey]
                : (displayZones[fieldPath] ?? defaultZone);
            return (
              <div className="workflow-field" key={key}>
                <ZonedDateTimeInput
                  label={title}
                  value={typeof current === "string" ? current : ""}
                  timeZone={timeZone}
                  required={shape.required?.includes(key)}
                  disabled={disabled}
                  onChange={(next) =>
                    onChange({
                      ...values,
                      [key]: next || (nullable ? null : undefined),
                      ...(hasZoneField
                        ? { [zoneKey]: next ? timeZone : nullable ? null : undefined }
                        : {}),
                      ...(key === "dueAtUtc" ? { isAllDay: false } : {}),
                    })
                  }
                />
                {!hasZoneField && (
                  <details className="task-exact-time-details">
                    <summary>Time zone ({timeZone})</summary>
                    <TimeZoneSelect
                      label={zoneFields[zoneKey]}
                      value={timeZone}
                      disabled={disabled}
                      onChange={(next) =>
                        setDisplayZones((zones) => ({ ...zones, [fieldPath]: next }))
                      }
                    />
                  </details>
                )}
                {changeOptions}
              </div>
            );
          }
          const minimum = dateMinimums[key];
          const beforeMinimum =
            !!minimum && typeof current === "string" && !!current && current < minimum;
          const hint = beforeMinimum
            ? "This date is before today in the property’s time zone."
            : fieldHints[key];
          const hintId = hint ? `${arrayId}-hint-${key}` : undefined;
          const fieldId = `${arrayId}-field-${key}`;
          return (
            <div className="workflow-field" key={key}>
              {childShape.type === "boolean" ? (
                <label>
                  <input
                    aria-describedby={hintId}
                    type="checkbox"
                    disabled={disabled}
                    checked={current === true}
                    onChange={(event) => update(event.target.checked)}
                  />
                  {name}
                </label>
              ) : (
                <label htmlFor={fieldId}>
                  {name}
                  {shape.required?.includes(key) && " (required)"}
                  {childShape.enum || options ? (
                    <select
                      id={fieldId}
                      name={key}
                      aria-describedby={hintId}
                      disabled={disabled || clearedWithControl}
                      value={typeof current === "string" ? current : ""}
                      onChange={(event) => {
                        const selected = event.target.value;
                        if (key === "categoryId") {
                          const choice = options?.find((item) => item.id === selected);
                          onChange({
                            ...values,
                            categoryId: selected,
                            expectedCategoryRevision: choice?.revision,
                          });
                        } else update(selected);
                      }}
                    >
                      <option value="">
                        {key === "receivedByPartyId" ? "You (default)" : "Choose…"}
                      </option>
                      {childShape.enum
                        ? childShape.enum.map((option) => (
                            <option key={option} value={option}>
                              {leasingStatusLabels[String(option)] ??
                                {
                                  local_operator: "You",
                                  party: "Person or business",
                                  individual: "Person",
                                  organization: "Organization",
                                  nsf_fee: "NSF fee",
                                }[String(option)] ??
                                label(String(option).replaceAll("_", " "))}
                            </option>
                          ))
                        : options?.map((option) => (
                            <option key={option.id} value={option.id}>
                              {option.label}
                            </option>
                          ))}
                    </select>
                  ) : childShape.maxLength &&
                    childShape.maxLength > 500 &&
                    (key !== "value" || values.methodKind === "mailing_address") ? (
                    <textarea
                      id={fieldId}
                      name={key}
                      aria-describedby={hintId}
                      disabled={disabled || clearedWithControl}
                      maxLength={childShape.maxLength}
                      value={typeof current === "string" ? current : ""}
                      onChange={(event) => update(event.target.value)}
                    />
                  ) : (
                    <input
                      id={fieldId}
                      name={key}
                      aria-describedby={hintId}
                      aria-invalid={beforeMinimum || undefined}
                      disabled={disabled || clearedWithControl}
                      type={
                        childShape.type === "integer"
                          ? "number"
                          : childShape.format === "date"
                            ? "date"
                            : key === "value" && values.methodKind === "phone"
                              ? "tel"
                              : key === "value" && values.methodKind === "email"
                                ? "email"
                                : "text"
                      }
                      inputMode={
                        childShape.type === "integer"
                          ? "numeric"
                          : childShape.type === "string" && DOLLAR_STRING_FIELDS.has(key)
                            ? "decimal"
                            : undefined
                      }
                      required={
                        key === "availableOn" && values.availabilityStatus === "available_on"
                      }
                      min={minimum ?? childShape.minimum}
                      max={childShape.maximum}
                      maxLength={childShape.maxLength}
                      value={
                        typeof current === "string" || typeof current === "number" ? current : ""
                      }
                      onBlur={() => {
                        if (
                          childShape.type === "string" &&
                          DOLLAR_STRING_FIELDS.has(key) &&
                          typeof current === "string" &&
                          current.trim() !== ""
                        ) {
                          const normalized = normalizeDollarString(current);
                          if (normalized !== current) update(normalized);
                        }
                      }}
                      onChange={(event) =>
                        update(
                          childShape.type === "integer" && event.target.value !== ""
                            ? Number(event.target.value)
                            : event.target.value,
                        )
                      }
                    />
                  )}
                </label>
              )}
              {hint && (
                <p className="field-hint" id={hintId}>
                  {hint}
                </p>
              )}
              {compactChangeControls &&
              showChangeControls &&
              (nullable ||
                (!shape.required?.includes(key) && current !== undefined && current !== null)) ? (
                <details className="field-change-options" open={current === null}>
                  <summary>Clear or keep {name.toLowerCase()}</summary>
                  {changeOptions}
                </details>
              ) : (
                changeOptions
              )}
            </div>
          );
        })}
    </>
  );
}
