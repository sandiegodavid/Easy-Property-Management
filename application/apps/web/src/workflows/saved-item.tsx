import { useId, type ReactNode } from "react";
import { record, scalar } from "@epm/contracts/workflows";
import { ItemReturnLink, SourceWorkflowLink } from "../shared/home-navigation";
import { formatRecordInstant } from "../shared/home-time";
import { OfficialIdList } from "../shared/official-identification";
import { cents } from "./money-presentation";
import { label } from "./fields";
import { formatDate, formatUsd } from "../shared/presentation";

const hidden =
  /(?:^id$|Ids?$|revision|fingerprint|correlation|idempotency|sha256|credential|password|secret|api.?key|token|normalized|^asOf$|^effectiveLocalDate$|^schemaVersion$|^documentNumber$|^lastFour$|^operation|^provenance$|^storage|^location$|^confidence$|^statusSummary$)/i;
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
    occurredAtUtc: "Recorded",
    recordedAtUtc: "Recorded",
    dueAtUtc: "Due",
    dueTimezone: "Due time zone",
    createdAtUtc: "Created",
    updatedAtUtc: "Updated",
    occurredTimezone: "Time zone",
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
  if (typeof value === "boolean") return value ? "Yes" : "No";
  if (/Minor$/.test(key) && /^-?\d+$/.test(String(value))) return formatUsd(cents(value));
  if (
    /(?:amount|balance|total|principal|refundDue)$/i.test(key) &&
    typeof value === "string" &&
    /^-?\d+\.\d{2}$/.test(value)
  )
    return formatUsd(value);
  if (
    /(?:On|Date|_on|_date)$/.test(key) &&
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
    whole_office: "Whole office",
    office_suites: "Suites",
    available_now: "Available now",
    available_on: "Available later",
    unavailable: "Not available",
  };
  return words[String(value)] ?? String(value).replaceAll("_", " ");
}

/** Render only saved business data, never technical identifiers or unrestricted JSON. */
function SavedData({
  value,
  depth = 0,
  displayTimeZone,
}: {
  value: unknown;
  depth?: number;
  displayTimeZone?: string;
}) {
  if (depth > 5) return null;
  const entries = Object.entries(record(value)).filter(
    ([key, entry]) =>
      !(key === "value" && record(value).displayValue) &&
      !(key === "updatedAt" && record(value).createdAt === entry) &&
      (entry !== null || key === "sharePercent") &&
      entry !== undefined &&
      (key === "officialIds" || !hidden.test(key)) &&
      !(typeof entry === "string" && /^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$/i.test(entry)),
  );
  const facts = entries.filter(
    ([key, entry]) =>
      key === "sharePercent" || ["string", "number", "boolean"].includes(typeof entry),
  );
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
          const rows: unknown[] = Array.isArray(entry)
            ? entry.filter((row) => key !== "ownerships" || !record(row).endsOn)
            : [entry];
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
                      <SavedData value={rest} depth={depth + 1} displayTimeZone={displayTimeZone} />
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
                      <SavedData value={row} depth={depth + 1} displayTimeZone={displayTimeZone} />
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
  children,
  displayTimeZone,
}: {
  title: string;
  value?: unknown;
  destination?: { to: string; label: string };
  embedded?: boolean;
  children?: ReactNode;
  displayTimeZone?: string;
}) {
  const heading = useId();
  return (
    <section className="saved-item" aria-labelledby={heading} data-embedded={embedded}>
      <header className="saved-item-heading" role="status">
        {embedded ? <h3 id={heading}>{title}</h3> : <h2 id={heading}>{title}</h2>}
      </header>
      {value !== undefined && <SavedData value={value} displayTimeZone={displayTimeZone} />}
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
