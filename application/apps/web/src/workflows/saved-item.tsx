import { useCallback, useId, type ReactNode } from "react";
import { record, scalar } from "@epm/contracts/workflows";
import { ItemReturnLink, SourceWorkflowLink } from "../shared/home-navigation";
import { formatRecordInstant } from "../shared/home-time";
import { OfficialIdList } from "../shared/official-identification";
import { cents } from "./money-presentation";
import { label } from "./fields";
import { formatDate, formatUsd } from "../shared/presentation";
import { sortLeaseParticipants } from "../shared/lease-participants";

const hidden =
  /(?:^id$|Ids?$|Json$|revision|fingerprint|correlation|idempotency|sha256|hash$|credential|password|secret|api.?key|token|normalized|^asOf$|^effectiveLocalDate$|^schemaVersion$|^documentNumber$|^lastFour$|^operation|^provenance$|^storage|^location$|^confidence$|^statusSummary$|^calculationSnapshot$|^calculationSteps$|^recordedAssignmentToWorkStartSeconds$|^accountActivityAsOf$|^sourceHref$|^sourceWarnings$|^propertyTimeZone$|^approvalBlockers$)/i;

const RESOLVED_PARTY_FIELDS: {
  idKey: string;
  snapshotKeys: string[];
  kindKey?: string;
}[] = [
  { idKey: "payerPartyId", snapshotKeys: ["payerName", "payerDisplayNameSnapshot"] },
  { idKey: "paidByPartyId", snapshotKeys: ["paidByName"], kindKey: "paidByKind" },
  { idKey: "receivedByPartyId", snapshotKeys: ["receivedByName"], kindKey: "receivedByKind" },
  { idKey: "receivedFromPartyId", snapshotKeys: ["receivedFromName"] },
  { idKey: "recipientPartyId", snapshotKeys: ["recipientName"] },
  { idKey: "ownerPartyId", snapshotKeys: ["ownerDisplayNameSnapshot", "ownerName", "party"] },
  { idKey: "providerPartyId", snapshotKeys: ["providerDisplayNameSnapshot", "provider"] },
  { idKey: "tenantPartyId", snapshotKeys: ["tenantDisplayNameSnapshot", "tenantName"] },
];

const DAY_COUNT_KEYS = new Set([
  "depositReturnWindowDays",
  "gracePeriodDays",
  "maxAccrualDays",
  "accrualDays",
  "dayCount",
  "prorationNumeratorDays",
  "prorationDenominatorDays",
]);
const headings: Record<string, string> = {
  party: "Name and identity",
  profile: "Profile",
  item: "Saved details",
  task: "Task",
  spaces: "Rental units",
  ownerships: "Owners",
  terms: "Rent terms",
  contactMethods: "Contact details",
  areas: "Checklist",
  observations: "Observations",
  category: "Category",
  allocations: "Allocations",
};

function fieldLabel(key: string) {
  const names: Record<string, string> = {
    displayName: "Name",
    displayValue: "Contact",
    isPrimary: "Primary contact",
    partyKind: "Type",
    spaceKind: "Rental type",
    inventoryLayout: "Rental layout",
    sharePercent: "Ownership share",
    ownerKind: "Owner",
    technicalStatus: "Evidence status",
    availableOn: "Available from",
    reportedAtUtc: "Recorded",
    raisedAtUtc: "Recorded",
    occurredAtUtc: "Occurred",
    recordedAtUtc: "Recorded",
    startsAtUtc: "Starts at",
    endsAtUtc: "Ends at",
    scheduledTimezone: "Time zone",
    entryNoticeSentAt: "Entry notice sent",
    entryNoticeMethod: "Entry notice method",
    entryNoticeNotes: "Entry notice notes",
    validThrough: "Valid through",
    sizeBytes: "File size",
    currencyCode: "Currency",
    subjectKind: "Subject",
    effectiveKind: "Entry type",
    dueAtUtc: "Due",
    dueTimezone: "Due time zone",
    createdAtUtc: "Created",
    updatedAtUtc: "Updated",
    occurredTimezone: "Time zone",
    propertyTimezoneSnapshot: "Time zone",
    timeZone: "Time zone",
    ownerDisplayNameSnapshot: "Owner",
    tenantDisplayNameSnapshot: "Tenant",
    propertyDisplayNameSnapshot: "Property",
    spaceDisplayNameSnapshot: "Rental unit",
    leaseDisplaySnapshot: "Lease",
    providerDisplayNameSnapshot: "Provider",
    providerSelectionStatusSnapshot: "Provider status",
    payerPartyId: "Payer",
    paidByPartyId: "Paid by",
    refundDue: "Approved refund",
    refundStillDue: "Refund still due",
    receivedByPartyId: "Received by",
    receivedFromPartyId: "Received from",
    recipientPartyId: "Recipient",
    ownerPartyId: "Owner",
    providerPartyId: "Provider",
    tenantPartyId: "Tenant",
    depositInterestRateBasisPoints: "Deposit interest rate",
    annualRateBasisPoints: "Annual interest rate",
    percentageBps: "Percentage rate",
    endOfTermBehavior: "At term end",
    depositReturnWindowDays: "Deposit return window",
    gracePeriodDays: "Grace period",
    maxAccrualDays: "Maximum accrual",
    accrualDays: "Accrual days",
    dayCount: "Days",
    prorationNumeratorDays: "Prorated days",
    prorationDenominatorDays: "Billing period days",
    hoa_dues: "HOA dues",
    maskedReference: "Reference",
    lifecycleStatus: "Status",
    paymentMethodKind: "Payment method",
    paymentMethodLabel: "Payment method",
    formulaKind: "Formula",
    roundingMode: "Rounding",
    ruleBasisSnapshot: "Rule basis",
    perPeriodMin: "Per-period minimum",
    perPeriodCap: "Per-period cap",
    flatAmount: "Flat fee",
    dailyAmount: "Daily fee",
    agreedAmount: "Agreed deposit",
    activeReceivedAmount: "Deposit received",
    activeRefundedAmount: "Refunded",
    calculatedAmount: "Calculated interest",
    calculatorPrincipal: "Principal",
    operatorConfirmedAt: "Confirmed",
  };
  return names[key] ?? label(key.replaceAll("_", " "));
}

function text(
  key: string,
  value: string | number | boolean,
  context: Record<string, unknown>,
  displayTimeZone?: string,
) {
  if (key === "sharePercent") return value === "Not recorded" ? value : `${Number(value)}%`;
  if (key === "depositInterestRateBasisPoints" && typeof value === "number")
    return `${value / 100}% (starting rate; subject to change at settlement)`;
  if ((key === "annualRateBasisPoints" || key === "percentageBps") && typeof value === "number")
    return `${value / 100}%`;
  if (DAY_COUNT_KEYS.has(key) && typeof value === "number")
    return `${value} ${value === 1 ? "day" : "days"}`;
  if (key === "prorationMethod") {
    const proration: Record<string, string> = {
      actual_days: "Actual days in the billing period",
      thirty_day_month: "30-day month",
      none: "No proration — charge full period",
    };
    return proration[String(value)] ?? String(value).replaceAll("_", " ");
  }
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (/Minor$/.test(key) && /^-?\d+$/.test(String(value))) return formatUsd(cents(value));
  if (
    /(?:amount|balance|total|principal|refundDue)$/i.test(key) &&
    typeof value === "string" &&
    /^-?\d+\.\d{2}$/.test(value)
  )
    return formatUsd(value);
  if (key === "sizeBytes" && typeof value === "number") {
    if (value < 1024) return `${value} B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)} KB`;
    return `${(value / (1024 * 1024)).toFixed(1)} MB`;
  }
  if (
    /(?:On|Date|_on|_date|validThrough)$/.test(key) &&
    typeof value === "string" &&
    /^\d{4}-\d\d-\d\d$/.test(value)
  )
    return formatDate(value);
  if (
    typeof value === "string" &&
    /^\d{4}-\d\d-\d\dT.*(?:Z|[+-]\d\d:\d\d)$/.test(value) &&
    Number.isFinite(Date.parse(value))
  )
    return formatRecordInstant(value, key, context, displayTimeZone);
  const words: Record<string, string> = {
    local_operator: "You",
    single_space: "Whole home",
    whole_home: "Whole home",
    whole_office: "Whole office",
    office_suite: "Office suite",
    office_suites: "Suites",
    available_now: "Available now",
    available_on: "Available later",
    unavailable: "Not available",
    not_available: "Not available",
    month_to_month: "Converts to month-to-month",
    fixed_end: "Ends on contract end date",
    renewal_required: "Renewal required",
    included_in_rent: "Included in rent",
    tenant_paid: "Tenant-paid",
    shared_or_other: "Shared or other",
    primary_tenant: "Primary tenant",
    co_tenant: "Co-tenant",
    guarantor: "Guarantor",
    business_signatory: "Business signatory",
    not_allowed: "Not allowed",
    with_written_consent: "With written consent",
    outdoor_only: "Outdoor only",
    flat_once: "Flat fee",
    percentage_once: "Percentage",
    flat_plus_daily: "Flat fee + daily accrual",
    daily_only: "Daily accrual",
    half_up: "Round half up",
    floor: "Round down",
    unpaid_rent: "Unpaid rent",
    scheduled_rent: "Scheduled rent",
    pre_move_in: "Pre-move-in",
    post_move_out: "Post-move-out",
    missing_pre_move_in_inspection: "Move-in inspection not finalized",
    missing_post_move_out_inspection: "Move-out inspection not finalized",
    not_present: "Not present",
    not_recorded: "Not recorded",
    ach: "ACH",
    bank_transfer: "Bank transfer",
    money_order: "Money order",
    zelle: "Zelle",
    venmo: "Venmo",
    paypal: "PayPal",
    in_progress: "In progress",
    under_review: "Under review",
    partially_paid: "Partially paid",
    paid_on_time: "Paid on time",
    paid_late: "Paid late",
    needs_review: "Needs review",
    plumbing: "Plumbing",
    electrical: "Electrical",
    heating_cooling: "Heating & cooling",
    appliance: "Appliance",
    structural: "Structural",
    safety_security: "Safety & security",
    pest: "Pest control",
    exterior_grounds: "Exterior & grounds",
    cleaning: "Cleaning",
    other: "Other",
    neutral: "Neutral",
    preferred: "Preferred",
    avoid: "Avoid",
    pending: "Pending",
    acknowledged: "Acknowledged",
    dismissed: "Dismissed",
    general_rental: "General rental",
    lease: "Lease",
    email_message: "Email message",
    sms_message: "SMS message",
    chat_message: "Chat message",
    operator_note: "Operator note",
    voice_transcript: "Voice transcript",
    person: "Person",
    low: "Low",
    normal: "Normal",
    high: "High",
    urgent: "Urgent",
    open: "Open",
    resolved: "Resolved",
    cancelled: "Cancelled",
    scheduled: "Scheduled",
    completed: "Completed",
    operator_estimate: "Operator estimate",
    work_reported: "Work reported",
    work_started: "Work started",
    progress_update: "Progress update",
    work_blocked: "Work blocked",
    work_completed: "Work completed",
    general_note: "General note",
    correction: "Correction",
    operator_observation: "Operator observation",
    provider_report: "Provider report",
    other_report: "Other report",
    in_person: "In person",
    email: "Email",
    sms: "SMS",
    phone: "Phone",
    written: "Written",
    portal: "Portal",
    owner: "Owner",
    tenant: "Tenant",
    manager: "Manager",
    staff: "Staff",
    vacancy: "Vacancy",
    active: "Active",
    archived: "Archived",
    draft: "Draft",
    void: "Void",
    voided: "Voided",
    recorded: "Recorded",
    withdrawn: "Withdrawn",
    declined: "Declined",
    accepted: "Accepted",
    superseded: "Superseded",
    discarded: "Discarded",
    processed: "Processed",
    vendor_invoice: "Vendor invoice",
    provider_quote: "Provider quote",
    external_item: "External item",
    third_party: "Third party",
    government_agency: "Government agency",
    insurance: "Insurance",
    hoa: "HOA",
    individual: "Individual",
    organization: "Organization",
    business: "Business",
    residential: "Residential",
    office: "Office",
    monthly: "Monthly",
    weekly: "Weekly",
    quarterly: "Quarterly",
    annual: "Annual",
    one_time: "One-time",
    check: "Check",
    cash: "Cash",
    wire: "Wire",
    card: "Card",
    inbound: "Inbound",
    outbound: "Outbound",
    occupied: "Occupied",
    vacant: "Vacant",
    owner_occupied: "Owner-occupied",
  };
  const rawText = String(value);
  if (words[rawText]) return words[rawText];
  const isEnumKey =
    /(?:Status|State|Kind|Type|Role|Outcome|Disposition|Category|Channel|Direction|Priority)(?:Snapshot)?$/i.test(
      key,
    ) ||
    /^(?:status|state|kind|type|role|outcome|disposition|category|channel|direction|priority|purpose|source|method|mode|scope|frequency|behavior)$/i.test(
      key,
    );
  if (isEnumKey && /^[a-z][a-z0-9_]*$/.test(rawText)) {
    return label(rawText.replaceAll("_", " "));
  }
  return rawText.replaceAll("_", " ");
}

/** Render only saved business data, never technical identifiers or unrestricted JSON. */
function SavedData({
  value,
  depth = 0,
  displayTimeZone,
  partyNames,
}: {
  value: unknown;
  depth?: number;
  displayTimeZone?: string;
  partyNames?: Map<string, string>;
}) {
  if (depth > 5) return null;
  const raw = record(value);
  const resolvedPartyFacts: [string, string][] = [];
  const suppressedKindKeys = new Set<string>();
  for (const { idKey, snapshotKeys, kindKey } of RESOLVED_PARTY_FIELDS) {
    const id = scalar(raw[idKey]);
    const resolved = id ? partyNames?.get(id) : undefined;
    if (resolved && !snapshotKeys.some((snap) => Boolean(raw[snap]))) {
      resolvedPartyFacts.push([idKey, resolved]);
      if (kindKey && raw[kindKey] === "party") {
        suppressedKindKeys.add(kindKey);
      }
    }
  }
  const entries = Object.entries(raw).filter(
    ([key, entry]) =>
      !(key === "value" && raw.displayValue) &&
      !(key === "paymentMethodKind" && raw.paymentMethodLabel) &&
      !(
        key === "currencyCode" &&
        entry === "USD" &&
        (raw.amountMinor != null || raw.amount != null)
      ) &&
      !(key === "subjectKind" && raw.displayName != null) &&
      !(key === "effectiveKind" && raw.entryKind === entry) &&
      !suppressedKindKeys.has(key) &&
      !(key === "updatedAt" && raw.createdAt === entry) &&
      (entry !== null || key === "sharePercent") &&
      entry !== undefined &&
      (key === "officialIds" || !hidden.test(key)) &&
      !(typeof entry === "string" && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(entry)),
  );
  const facts: [string, unknown][] = [
    ...resolvedPartyFacts,
    ...entries.filter(
      ([key, entry]) =>
        key === "sharePercent" || ["string", "number", "boolean"].includes(typeof entry),
    ),
  ];
  return (
    <>
      {!!facts.length && (
        <dl className="saved-item-facts">
          {facts.map(([key, entry]) => (
            <div key={key}>
              <dt>{key.endsWith("Minor") ? fieldLabel(key.slice(0, -5)) : fieldLabel(key)}</dt>
              <dd>
                {text(
                  key,
                  (entry ?? "Not recorded") as string | number | boolean,
                  record(value),
                  displayTimeZone,
                )}
              </dd>
            </div>
          ))}
        </dl>
      )}
      {entries
        .filter(([key, entry]) => key !== "sharePercent" && typeof entry === "object")
        .map(([key, entry]) => {
          if (key === "officialIds") {
            const ids = Array.isArray(entry)
              ? entry.map(record).map((id) => ({
                  documentType: scalar(id.documentType),
                  issuingCountry: scalar(id.issuingCountry),
                  lastFour: scalar(id.lastFour),
                  issuingRegion: typeof id.issuingRegion === "string" ? id.issuingRegion : null,
                  expiresOn: typeof id.expiresOn === "string" ? id.expiresOn : null,
                  documentNumber: typeof id.documentNumber === "string" ? id.documentNumber : null,
                }))
              : [];
            return ids.length ? (
              <section key={key}>
                <h3>Official identification</h3>
                <OfficialIdList items={ids} />
              </section>
            ) : null;
          }
          const rawRows: unknown[] = Array.isArray(entry)
            ? entry.filter((row) => key !== "ownerships" || !record(row).endsOn)
            : typeof entry === "object" && entry !== null && Object.keys(record(entry)).length === 0
              ? []
              : [entry];
          const rows: unknown[] =
            key === "participants"
              ? sortLeaseParticipants(
                  rawRows.map((row) => {
                    const obj = record(row);
                    return {
                      row,
                      id: scalar(obj.id),
                      tenantPartyId: scalar(obj.tenantPartyId),
                      participantRole: scalar(obj.participantRole),
                      startsOn: scalar(obj.startsOn),
                    };
                  }),
                  partyNames,
                ).map((item) => item.row)
              : rawRows;
          return rows.length ? (
            <section
              key={key}
              className="saved-item-section"
              aria-label={headings[key] ?? fieldLabel(key)}
            >
              <h3>{headings[key] ?? fieldLabel(key)}</h3>
              {rows.slice(0, 100).map((row, index) => {
                if (key === "ownerships" && typeof row === "object" && row !== null) {
                  const ownerRow = record(row);
                  const ownerParty = record(ownerRow.party);
                  const ownerTitle =
                    ownerRow.ownerKind === "local_operator"
                      ? "You"
                      : scalar(
                          ownerParty.displayName ??
                            ownerRow.ownerName ??
                            ownerRow.partyDisplayName ??
                            ownerRow.displayName,
                          "Owner",
                        );
                  const ownerType =
                    ownerRow.ownerKind === "local_operator"
                      ? undefined
                      : typeof ownerParty.partyKind === "string"
                        ? text("partyKind", ownerParty.partyKind, ownerParty, displayTimeZone)
                        : undefined;
                  const shareText =
                    ownerRow.sharePercent === null || ownerRow.sharePercent === undefined
                      ? "Not recorded"
                      : `${Number(ownerRow.sharePercent)}%`;
                  const contactMethods = Array.isArray(ownerParty.contactMethods)
                    ? ownerParty.contactMethods
                    : undefined;
                  const rest = Object.fromEntries(
                    Object.entries(ownerRow).filter(
                      ([field]) =>
                        ![
                          "ownerKind",
                          "ownerName",
                          "partyDisplayName",
                          "displayName",
                          "sharePercent",
                          "party",
                          "createdAt",
                          "updatedAt",
                        ].includes(field),
                    ),
                  );
                  if (contactMethods?.length) {
                    rest.contactMethods = contactMethods;
                  }
                  return (
                    <div key={index} className="saved-item-entry">
                      <div className="saved-item-entry-header">
                        <div className="saved-item-entry-title">
                          <strong>{ownerTitle}</strong>
                          {ownerType && <span className="record-pill">{ownerType}</span>}
                        </div>
                        <span className="record-pill">{shareText}</span>
                      </div>
                      <SavedData
                        value={rest}
                        depth={depth + 1}
                        displayTimeZone={displayTimeZone}
                        partyNames={partyNames}
                      />
                    </div>
                  );
                }
                if (key === "participants" && typeof row === "object" && row !== null) {
                  const participantRow = record(row);
                  const partyId = scalar(participantRow.tenantPartyId);
                  const participantName =
                    (partyId ? partyNames?.get(partyId) : undefined) ||
                    scalar(
                      participantRow.displayName ??
                        participantRow.tenantName ??
                        participantRow.partyDisplayName,
                      "Participant",
                    );
                  const roleLabel =
                    typeof participantRow.participantRole === "string"
                      ? text(
                          "participantRole",
                          participantRow.participantRole,
                          participantRow,
                          displayTimeZone,
                        )
                      : undefined;
                  const rest = Object.fromEntries(
                    Object.entries(participantRow).filter(
                      ([field]) =>
                        ![
                          "tenantPartyId",
                          "participantRole",
                          "displayName",
                          "tenantName",
                          "partyDisplayName",
                          "createdAt",
                          "updatedAt",
                          "createdAtUtc",
                          "updatedAtUtc",
                        ].includes(field),
                    ),
                  );
                  return (
                    <div key={index} className="saved-item-entry">
                      <div className="saved-item-entry-header">
                        <div className="saved-item-entry-title">
                          <strong>{participantName}</strong>
                          {roleLabel && <span className="record-pill">{roleLabel}</span>}
                        </div>
                      </div>
                      <SavedData
                        value={rest}
                        depth={depth + 1}
                        displayTimeZone={displayTimeZone}
                        partyNames={partyNames}
                      />
                    </div>
                  );
                }
                if (key === "spaces" && typeof row === "object" && row !== null) {
                  const spaceRow = record(row);
                  const unitName = scalar(spaceRow.displayName, "Rental unit");
                  const unitKind =
                    typeof spaceRow.spaceKind === "string"
                      ? text("spaceKind", spaceRow.spaceKind, spaceRow, displayTimeZone)
                      : undefined;
                  const unitStatus =
                    typeof spaceRow.status === "string"
                      ? text("status", spaceRow.status, spaceRow, displayTimeZone)
                      : undefined;
                  const occupancy = record(spaceRow.currentOccupancy);
                  const availability = record(spaceRow.availability);
                  const occStatus =
                    typeof occupancy.occupancyStatus === "string"
                      ? occupancy.occupancyStatus === "unknown"
                        ? "Not set"
                        : text(
                            "occupancyStatus",
                            occupancy.occupancyStatus,
                            occupancy,
                            displayTimeZone,
                          )
                      : undefined;
                  const occStartsOn =
                    typeof occupancy.startsOn === "string"
                      ? formatDate(occupancy.startsOn)
                      : undefined;
                  const rawAvail =
                    availability.effectiveStatus ??
                    availability.availabilityStatus ??
                    availability.recordedStatus;
                  const availStatus =
                    typeof rawAvail === "string"
                      ? rawAvail === "unknown"
                        ? "Not set"
                        : text("availabilityStatus", rawAvail, availability, displayTimeZone)
                      : undefined;
                  const availFrom =
                    typeof availability.availableOn === "string"
                      ? formatDate(availability.availableOn)
                      : undefined;
                  const notes =
                    typeof spaceRow.notes === "string" && spaceRow.notes.trim()
                      ? spaceRow.notes
                      : undefined;
                  return (
                    <div key={index} className="saved-item-entry">
                      <div className="saved-item-entry-header">
                        <div className="saved-item-entry-title">
                          <strong>{unitName}</strong>
                          {unitKind && unitKind.toLowerCase() !== unitName.toLowerCase() && (
                            <span className="record-pill">{unitKind}</span>
                          )}
                          {unitStatus && <span className="record-pill">{unitStatus}</span>}
                        </div>
                      </div>
                      <dl className="saved-item-facts">
                        {occStatus && (
                          <div>
                            <dt>Occupancy</dt>
                            <dd>
                              {occStatus}
                              {occStartsOn ? ` · since ${occStartsOn}` : ""}
                            </dd>
                          </div>
                        )}
                        {availStatus && (
                          <div>
                            <dt>Availability</dt>
                            <dd>
                              {availStatus}
                              {availFrom ? ` · from ${availFrom}` : ""}
                            </dd>
                          </div>
                        )}
                        {notes && (
                          <div>
                            <dt>Notes</dt>
                            <dd>{notes}</dd>
                          </div>
                        )}
                      </dl>
                    </div>
                  );
                }
                return (
                  <div key={index} className="saved-item-entry">
                    {typeof row === "string" ||
                    typeof row === "number" ||
                    typeof row === "boolean" ? (
                      <p>{text(key, row, record(value), displayTimeZone)}</p>
                    ) : (
                      <SavedData
                        value={row}
                        depth={depth + 1}
                        displayTimeZone={displayTimeZone}
                        partyNames={partyNames}
                      />
                    )}
                  </div>
                );
              })}
              {rows.length > 100 && <p>More details are available on the item page.</p>}
            </section>
          ) : null;
        })}
    </>
  );
}

export function SavedItem({
  title,
  value,
  destination,
  embedded = false,
  focusHeading = false,
  children,
  displayTimeZone,
  partyNames,
}: {
  title: string;
  value?: unknown;
  destination?: { to: string; label: string };
  embedded?: boolean;
  focusHeading?: boolean;
  children?: ReactNode;
  displayTimeZone?: string;
  partyNames?: Map<string, string>;
}) {
  const heading = useId();
  const focus = useCallback(
    (node: HTMLHeadingElement | null) => {
      if (focusHeading) node?.focus();
    },
    [focusHeading],
  );
  const Heading = embedded ? "h3" : "h2";
  return (
    <section className="saved-item" aria-labelledby={heading} data-embedded={embedded}>
      <header className="saved-item-heading" role="status">
        <Heading id={heading} ref={focus} tabIndex={focusHeading ? -1 : undefined}>
          {title}
        </Heading>
      </header>
      {value !== undefined && (
        <SavedData value={value} displayTimeZone={displayTimeZone} partyNames={partyNames} />
      )}
      {children}
      {destination && (
        <footer className="saved-item-actions">
          {embedded ? (
            <SourceWorkflowLink className="saved-item-return" to={destination.to}>
              {destination.label.replace(/^Back to /, "View ")}
            </SourceWorkflowLink>
          ) : (
            <ItemReturnLink className="saved-item-return" to={destination.to}>
              {destination.label}
            </ItemReturnLink>
          )}
        </footer>
      )}
    </section>
  );
}
