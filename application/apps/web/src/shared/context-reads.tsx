import { DynamicFilterForm } from "./dynamic-filter-form";
import { useId, useState } from "react";
import type { ReactNode } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "./home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { AsyncRegion } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { normalizeApiError } from "./mutations";
import { SourceDetail } from "./source-detail";
import { statusLabel } from "../workflows/portfolio-status";
import { PageAsOf } from "./page-as-of";
import { leaseLastCoveredOn } from "./lease-dates";
import { DisclosureHelp } from "./home-disclosure-help";
import { propertyUnitsLabel } from "./property-labels";
import { formatHomeTemporal, formatScheduledTime } from "./home-time";
import { ownershipShareLabel } from "./ownership-shares";
import { formatDate } from "./presentation";
import { CommandLinks } from "../workflows/command";
import { usePropertyRecord } from "./use-property-record";

type Schema = components["schemas"];
type Kind = "property" | "owner";
type Section = Schema["OverviewResponse"]["sections"][string];
type SectionKind = Section["kind"];
const ownerOverviewSections = new Set<SectionKind>(["tasks", "concerns", "coverage"]);
type Scope = "current" | "former" | "all";
type RentalUnit = { id: string; displayName: string; status: string };
const label = (value: string) =>
  value
    .replace(/([a-z])([A-Z])/g, (_: string, a: string, b: string) => `${a} ${b.toLowerCase()}`)
    .replaceAll("_", " ")
    .replace(/^\w/, (character) => character.toUpperCase());
const propertyLabels: Record<string, string> = {
  single_family_home: "Single-family home",
  single_space: "Whole home",
  whole_office: "Whole office",
  office_suites: "Office suites",
  self_owned: "Self-owned",
  managed_for_owner: "Managed for owner",
  mixed: "Co-owned",
};
const propertyLabel = (value: string) => propertyLabels[value] ?? label(value);
function rentalUnitStatusBadges(space: {
  occupancy: string;
  availability: string;
  availableOn?: string | null;
  needsAttention: boolean;
}): { label: string; attention?: boolean }[] {
  const unknownOccupancy = space.occupancy === "unknown";
  const unknownAvailability = space.availability === "unknown";
  if (unknownOccupancy && unknownAvailability) {
    return [{ label: "Occupancy and availability not set", attention: true }];
  }
  const leasingLabel = unknownAvailability
    ? "Availability not set"
    : space.availability === "available_on" && space.availableOn
      ? `${statusLabel(space.availability)} · ${space.availableOn}`
      : statusLabel(space.availability);
  const badges: { label: string; attention?: boolean }[] = [
    {
      label: unknownOccupancy ? "Occupancy not set" : statusLabel(space.occupancy),
      attention: unknownOccupancy,
    },
    { label: leasingLabel, attention: unknownAvailability },
  ];
  if (space.needsAttention && !unknownOccupancy && !unknownAvailability) {
    badges.push({ label: "Needs review", attention: true });
  }
  return badges;
}
class ReadFailure extends Error {
  constructor(
    readonly status: number,
    error: unknown,
  ) {
    super(normalizeApiError(status, error).message);
  }
}
function choice<T extends string>(value: string | null, choices: readonly T[], fallback: T): T {
  return choices.find((item) => item === value) ?? fallback;
}
const filterLabels: Record<string, string> = {
  state: "Status",
  ownershipContext: "Ownership",
  availability: "Availability",
  needsAttention: "Needs review",
  relationshipScope: "Ownership status",
  propertyState: "Property status",
};
function filterOptionLabel(name: string, option: string) {
  if (!option) return "Any";
  if (name === "ownershipContext") return propertyLabel(option);
  if (name === "occupancy") return option === "unknown" ? "Not set" : label(option);
  if (name === "availability") return option === "unknown" ? "Not set" : statusLabel(option);
  if (name === "needsAttention") return option === "true" ? "Yes" : "No";
  return label(option);
}
function Select({
  name,
  value,
  options,
}: {
  name: string;
  value: string;
  options: readonly string[];
}) {
  const id = useId();
  return (
    <div>
      <div className="filter-label">
        <label htmlFor={id}>{filterLabels[name] ?? label(name)}</label>
        {name === "availability" && (
          <DisclosureHelp
            label="About availability"
            text="Availability describes whether a property is open to a new tenancy, independent of current occupancy."
          />
        )}
      </div>
      <select key={value} id={id} name={name} defaultValue={value}>
        {options.map((option) => (
          <option key={option} value={option}>
            {filterOptionLabel(name, option)}
          </option>
        ))}
      </select>
    </div>
  );
}
function ReadError({ error, restart }: { error: Error; restart: () => void }) {
  return (
    <div role="alert">
      <p>
        {error instanceof ReadFailure && error.status === 409
          ? "This view changed or its continuation expired. Restart with the same filters."
          : error.message}
      </p>
      <button onClick={restart}>Refresh results</button>
    </div>
  );
}
function coverageTargetUrl(item: Schema["CoverageResult"], propertyId?: string) {
  if (item.area === "maintenance") {
    return `/coverage/${item.subjectKind}/${item.subjectId}/maintenance`;
  }
  const owningPropertyId =
    propertyId ?? (item.subjectKind === "property" ? item.subjectId : undefined);
  switch (item.area) {
    case "occupancy":
      return owningPropertyId
        ? `/properties/${owningPropertyId}/units`
        : `/coverage/${item.subjectKind}/${item.subjectId}/occupancy`;
    case "lease":
      return item.leaseId
        ? `/leases/${item.leaseId}/details`
        : owningPropertyId
          ? `/properties/${owningPropertyId}/leases`
          : `/coverage/${item.subjectKind}/${item.subjectId}/lease`;
    case "rent":
      return item.leaseId
        ? `/money?tab=rent&leaseId=${item.leaseId}`
        : owningPropertyId
          ? `/money?tab=rent&propertyId=${owningPropertyId}`
          : `/coverage/${item.subjectKind}/${item.subjectId}/rent`;
    case "deposit":
      return item.leaseId
        ? `/money?tab=deposits&leaseId=${item.leaseId}`
        : owningPropertyId
          ? `/money?tab=deposits&propertyId=${owningPropertyId}`
          : `/coverage/${item.subjectKind}/${item.subjectId}/deposit`;
  }
}

function ReviewCards({
  items,
  unitNames = {},
  disableNotApplicable = false,
  propertyId,
}: {
  items: Schema["CoverageResult"][];
  unitNames?: Record<string, string>;
  disableNotApplicable?: boolean;
  propertyId?: string;
}) {
  const priority = (item: Schema["CoverageResult"]) =>
    item.state === "missing_required_information" ? 0 : item.state === "needs_review" ? 1 : 2;
  return (
    <ul className="directory-coverage-list" aria-label="Information review areas">
      {[...items]
        .sort((a, b) => priority(a) - priority(b))
        .map((item) => {
          const content = (
            <>
              <span className="directory-coverage-area">Review {label(item.area)}</span>
              {unitNames[item.subjectId] && <span>{unitNames[item.subjectId]}</span>}
              <span className="directory-coverage-state" data-state={item.state ?? "unavailable"}>
                {label(item.state ?? "unavailable").replace(/^./, (character) =>
                  character.toUpperCase(),
                )}
              </span>
            </>
          );
          return (
            <li key={`${item.subjectId}:${item.area}`}>
              {disableNotApplicable && item.state === "not_applicable" ? (
                <div className="directory-coverage-card" data-state={item.state ?? "unavailable"}>
                  {content}
                </div>
              ) : (
                <Link
                  className="directory-coverage-card"
                  data-state={item.state ?? "unavailable"}
                  to={coverageTargetUrl(item, propertyId)}
                >
                  {content}
                </Link>
              )}
            </li>
          );
        })}
    </ul>
  );
}
function CoveragePreview({ preview }: { preview: Schema["CoveragePreview"] }) {
  const isProperty = preview.viewAll.subjectKind === "property";
  const propertyId = isProperty ? preview.viewAll.subjectId : undefined;
  const items = isProperty
    ? (preview.items ?? []).filter((item) => item.state !== "not_applicable")
    : (preview.items ?? []);
  return (
    <div className="directory-coverage">
      {!isProperty && <h4>Information review</h4>}
      {preview.availability === "unavailable" ? (
        <p>Information review unavailable.</p>
      ) : (
        <>
          <ReviewCards items={items} disableNotApplicable={isProperty} propertyId={propertyId} />
          {preview.hasMore && <p>Showing an information review preview.</p>}
        </>
      )}
      {!isProperty && (
        <Link
          to={`/owners/${preview.viewAll.subjectId}/overview?relationshipScope=${preview.viewAll.relationshipScope}#coverage`}
        >
          View information review
        </Link>
      )}
    </div>
  );
}
export function Directory({
  kind,
  headingAction,
  beforeFilters,
}: {
  kind: Kind;
  headingAction?: ReactNode;
  beforeFilters?: ReactNode;
}) {
  const location = useLocation();
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const state = choice(params.get("state"), ["active", "archived", "all"] as const, "active");
  const relationship = choice(
    params.get("relationshipScope"),
    ["current", "former", "all"] as const,
    "current",
  );
  const query = { q: params.get("q") ?? "", limit: 50, cursor: params.get("cursor") ?? undefined };
  const filterKey = params.toString();
  const [searchDraft, setSearchDraft] = useState({ key: filterKey, value: query.q });
  const search = searchDraft.key === filterKey ? searchDraft.value : query.q;
  function applyFilters(form: HTMLFormElement) {
    const next = new URLSearchParams();
    new FormData(form).forEach((value, key) => {
      if (typeof value === "string" && value) next.set(key, value);
    });
    setParams(next, { replace: true, preventScrollReset: true, state: location.state as unknown });
  }
  const result = useQuery({
    queryKey: scope.key("directory", kind, params.toString()),
    queryFn: async ({ signal }) => {
      const response =
        kind === "property"
          ? await api.GET("/api/operator/properties", {
              signal,
              params: {
                query: {
                  ...query,
                  status: state,
                  ownershipContext:
                    choice(
                      params.get("ownershipContext"),
                      ["", "self_owned", "managed_for_owner", "mixed"] as const,
                      "",
                    ) || undefined,
                  occupancy:
                    choice(
                      params.get("occupancy"),
                      ["", "occupied", "vacant", "unknown"] as const,
                      "",
                    ) || undefined,
                  availability:
                    choice(
                      params.get("availability"),
                      ["", "available_now", "available_on", "not_available", "unknown"] as const,
                      "",
                    ) || undefined,
                  needsAttention:
                    params.get("needsAttention") === "true"
                      ? true
                      : params.get("needsAttention") === "false"
                        ? false
                        : undefined,
                },
              },
            })
          : await api.GET("/api/operator/owners", {
              signal,
              params: {
                query: {
                  ...query,
                  archiveState: state,
                  relationshipScope: relationship,
                  propertyState: choice(
                    params.get("propertyState"),
                    ["active", "archived", "all"] as const,
                    "active",
                  ),
                },
              },
            });
      if (!response.data) throw new ReadFailure(response.response.status, response.error);
      return response.data;
    },
  });
  function cursor(value?: string | null) {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    if (value) next.set("cursor", value);
    setParams(next);
  }
  return (
    <>
      <div className="directory-heading">
        <h2>{kind === "property" ? "Properties" : "Owners"}</h2>
        {headingAction}
        {kind === "owner" && <Link to="/maintenance?tab=concerns">Owner concerns</Link>}
      </div>
      {beforeFilters}
      <DynamicFilterForm
        key={kind}
        className="read-filters"
        onSubmit={(event) => {
          event.preventDefault();
          applyFilters(event.currentTarget);
        }}
      >
        <label>
          {kind === "property" ? "Property name or address" : "Search"}
          <input
            name="q"
            value={search}
            onChange={(event) => setSearchDraft({ key: filterKey, value: event.target.value })}
            maxLength={240}
          />
        </label>
        <Select name="state" value={state} options={["active", "archived", "all"]} />
        {kind === "owner" ? (
          <>
            <Select
              name="relationshipScope"
              value={relationship}
              options={["current", "former", "all"]}
            />
            <Select
              name="propertyState"
              value={params.get("propertyState") ?? "active"}
              options={["active", "archived", "all"]}
            />
          </>
        ) : (
          <>
            <Select
              name="ownershipContext"
              value={params.get("ownershipContext") ?? ""}
              options={["", "self_owned", "managed_for_owner", "mixed"]}
            />
            <Select
              name="occupancy"
              value={params.get("occupancy") ?? ""}
              options={["", "occupied", "vacant", "unknown"]}
            />
            <Select
              name="availability"
              value={params.get("availability") ?? ""}
              options={["", "available_now", "available_on", "not_available", "unknown"]}
            />
            <Select
              name="needsAttention"
              value={params.get("needsAttention") ?? ""}
              options={["", "true", "false"]}
            />
          </>
        )}

        <button
          type="button"
          onClick={(event) => {
            event.currentTarget.form?.reset();
            setSearchDraft({ key: "", value: "" });
            setParams({}, { replace: true, preventScrollReset: true });
          }}
        >
          Clear filters
        </button>
      </DynamicFilterForm>
      {result.error ? (
        <ReadError
          error={result.error}
          restart={() => {
            if (params.has("cursor")) cursor();
            else void result.refetch();
          }}
        />
      ) : result.data ? (
        <>
          <p role="status">
            {result.data.matchingTotal} matching{" "}
            {kind === "property"
              ? result.data.matchingTotal === 1
                ? "property"
                : "properties"
              : result.data.matchingTotal === 1
                ? "owner"
                : "owners"}
            {result.isFetching ? " · Refreshing…" : ""}
          </p>
          <PageAsOf asOf={result.data.asOf} />
          {!result.data.items.length && <p>No matching records on this page.</p>}
          <ul className="context-cards">
            {result.data.items.map((item) =>
              "partyId" in item ? (
                <li key={item.partyId}>
                  <h3>
                    <Link
                      state={{ directory: location.pathname + location.search }}
                      to={`/owners/${item.partyId}/overview?relationshipScope=${relationship}`}
                    >
                      {item.displayName}
                    </Link>
                  </h3>
                  <p>
                    {item.partyKind === "individual" ? "Person" : "Organization"} ·{" "}
                    {item.archived ? "Archived" : "Active"} · {item.propertyCount} related
                    properties ({label(relationship)})
                  </p>
                  <ul>
                    {item.properties.map((property) => (
                      <li key={property.id}>
                        <Link to={`/properties/${property.id}/overview`}>
                          {property.displayName}
                        </Link>{" "}
                        · {[property.addressLine1, property.city].filter(Boolean).join(", ")} ·{" "}
                        {label(property.status)}
                      </li>
                    ))}
                  </ul>
                  <p>
                    {item.propertyCount > item.properties.length &&
                      "Showing a bounded property preview. "}
                    <Link
                      to={`/owners/${item.partyId}/properties?relationshipScope=${relationship}`}
                    >
                      View related properties
                    </Link>
                  </p>
                  <CoveragePreview preview={item.coverage} />
                </li>
              ) : (
                <li key={item.id}>
                  <h3>
                    <Link
                      state={{ directory: location.pathname + location.search }}
                      to={`/properties/${item.id}/overview`}
                    >
                      {item.displayName}
                    </Link>
                  </h3>
                  <p>
                    {[
                      item.addressLine1,
                      item.addressLine2,
                      item.city,
                      item.region,
                      item.postalCode,
                      item.countryCode,
                    ]
                      .filter(Boolean)
                      .join(", ")}
                  </p>
                  <div className="record-badges" aria-label="Property attributes">
                    <span className="record-pill">{label(item.status)}</span>
                    <span className="record-pill">{propertyLabel(item.propertyType)}</span>
                    <span className="record-pill">{propertyLabel(item.inventoryLayout)}</span>
                    <span className="record-pill">{propertyLabel(item.ownershipContext)}</span>
                  </div>
                  <p>
                    {item.ownerCount} {item.ownerCount === 1 ? "owner" : "owners"}
                    {item.ownershipContext === "self_owned" && " · You"} · {item.spaceCount}{" "}
                    {item.spaceCount === 1 ? "rental unit" : "rental units"}
                  </p>
                  <div className="property-card-recognition">
                    <section aria-label="Owners">
                      <h4>Owners</h4>
                      <ul>
                        {item.owners.map((owner) => (
                          <li key={owner.partyId ?? owner.ownerKind}>
                            {owner.ownerKind === "local_operator" ? (
                              "You"
                            ) : (
                              <Link to={`/owners/${owner.partyId}/overview`}>
                                {owner.displayName}
                              </Link>
                            )}
                            <span>
                              {" "}
                              ·{" "}
                              {owner.sharePercent === null
                                ? "Share not recorded"
                                : ownershipShareLabel(owner.sharePercent)}
                            </span>
                          </li>
                        ))}
                        {item.ownerCount > item.owners.length && (
                          <li>
                            <Link to={`/properties/${item.id}/overview#relationships`}>
                              +{item.ownerCount - item.owners.length} more{" "}
                              {item.ownerCount - item.owners.length === 1 ? "owner" : "owners"}
                            </Link>
                          </li>
                        )}
                      </ul>
                    </section>
                    <section aria-label="Rental units">
                      <h4>Rental units</h4>
                      <ul className="property-card-unit-list">
                        {item.spaces.map((space) => (
                          <li key={space.id} className="property-card-unit-item">
                            <strong>{space.displayName}</strong>
                            <span className="record-badges">
                              {rentalUnitStatusBadges(space).map((badge) => (
                                <span
                                  key={badge.label}
                                  className="record-pill"
                                  data-attention={badge.attention ? "true" : undefined}
                                >
                                  {badge.label}
                                </span>
                              ))}
                            </span>
                          </li>
                        ))}
                      </ul>
                    </section>
                  </div>
                  {item.spaceCount > item.spaces.length && (
                    <p>
                      Showing {item.spaces.length} of {item.spaceCount} rental units. Open the
                      property for all rental units.
                    </p>
                  )}
                  <CoveragePreview preview={item.coverage} />
                </li>
              ),
            )}
          </ul>
          {result.data.nextCursor && (
            <button onClick={() => cursor(result.data?.nextCursor)}>Next page</button>
          )}
          {params.has("cursor") && <button onClick={() => cursor()}>First page</button>}
        </>
      ) : (
        <p role="status">Loading directory…</p>
      )}
    </>
  );
}

type ContextQuery = {
  relationshipScope: Scope;
  currentPropertyActivity?: boolean;
  fromOn?: string;
  throughOn?: string;
  sectionLimit: number;
};
export function ContextNavigator({ kind }: { kind: Kind }) {
  const location = useLocation();
  const base = kind === "property" ? "/properties" : "/owners";
  const state: unknown = location.state;
  const directory =
    state &&
    typeof state === "object" &&
    "directory" in state &&
    typeof state.directory === "string" &&
    (state.directory === base || state.directory.startsWith(`${base}?`))
      ? state.directory
      : base;
  return (
    <p>
      <ParentBackLink to={directory}>
        ← Back to {kind === "property" ? "Properties" : "Owners"}
      </ParentBackLink>
    </p>
  );
}
async function readOverview(
  kind: Kind,
  id: string,
  query: ContextQuery & { section?: SectionKind; cursor?: string; relationshipPropertyId?: string },
  signal: AbortSignal,
) {
  const response = await api.GET(
    kind === "property"
      ? "/api/operator/properties/{subject_id}/overview"
      : "/api/operator/owners/{subject_id}/overview",
    { signal, params: { path: { subject_id: id }, query } },
  );
  if (!response.data) throw new ReadFailure(response.response.status, response.error);
  return response.data;
}
const sourceLinkLabels: Record<Schema["EntityTarget"]["entityType"], string> = {
  property: "View property",
  space: "View rental unit",
  lease: "View lease",
  task: "View task",
  maintenance_issue: "View maintenance issue",
  communication: "View conversation",
  owner_concern: "View owner concern",
};
function SourceLink({ target, name }: { target: Schema["EntityTarget"]; name?: string }) {
  const location = useLocation();
  const state: unknown = location.state;
  const [params] = useSearchParams();
  const next = new URLSearchParams(params);
  next.set("sourceType", target.entityType);
  next.set("sourceId", target.entityId);
  const to =
    target.entityType === "property"
      ? `/properties/${target.entityId}/overview`
      : `?${next.toString()}#source-detail`;
  return (
    <Link to={to} state={state}>
      {sourceLinkLabels[target.entityType]}
      {name && <span className="ui-sr-only"> for {name}</span>}
    </Link>
  );
}
function LeaseTenants({ lease }: { lease: Schema["LeaseItem"] }) {
  const tenants = Array.isArray(lease.tenants) ? lease.tenants : null;
  return (
    <>
      {tenants ? (
        <>
          <p>Tenants{lease.tenantCount ? ` (${lease.tenantCount})` : ": None recorded"}</p>
          {!!tenants.length && (
            <ul>
              {tenants.map((tenant, index) => (
                <li key={`${tenant.partyId}:${index}`}>
                  <Link to={`/tenants?identity=${tenant.partyId}`}>{tenant.displayName}</Link>
                  {" · "}
                  {label(tenant.participantRole)} · {formatDate(tenant.startsOn)} through{" "}
                  {tenant.endsOn ? formatDate(leaseLastCoveredOn(tenant.endsOn)!) : "ongoing"}
                </li>
              ))}
            </ul>
          )}
          {lease.tenantCount > tenants.length && (
            <p>
              Showing {tenants.length} of {lease.tenantCount} tenants. View the lease for all
              participants.
            </p>
          )}
        </>
      ) : (
        <p>Tenant details are unavailable here. View the lease to see its participants.</p>
      )}
      <Link to={`/leases/${lease.id}/details`}>View lease</Link>
    </>
  );
}
function PropertyLeases({
  section,
  units,
  canStart,
  leaseScope,
}: {
  section: Schema["LeaseSection"];
  units: RentalUnit[];
  canStart: boolean;
  leaseScope: Scope;
}) {
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const location = useLocation();
  const groups = new Map(
    units.map((unit) => [unit.id, { unit, leases: [] as Schema["LeaseItem"][] }]),
  );
  for (const lease of section.items ?? []) {
    if (!groups.has(lease.spaceId)) {
      groups.set(lease.spaceId, {
        unit: { id: lease.spaceId, displayName: "Rental unit", status: "archived" },
        leases: [],
      });
    }
    groups.get(lease.spaceId)!.leases.push(lease);
  }
  return (
    <>
      <div className="property-leases-toolbar">
        <p>
          {section.matchingTotal} matching {section.matchingTotal === 1 ? "lease" : "leases"}.
          {section.nextCursor &&
            " More leases may appear under the same rental unit on the next page."}
        </p>
        <LeaseScopeFilter value={leaseScope} />
      </div>
      <div className="property-lease-groups">
        {[...groups.values()].map(({ unit, leases }) => (
          <section
            className="property-lease-group"
            key={unit.id}
            aria-label={`Leases for ${unit.displayName}`}
          >
            <header className="property-space-title-row">
              <h4>{unit.displayName}</h4>
              {canStart && unit.status === "active" && (
                <button
                  type="button"
                  disabled={!scope.canWrite}
                  onClick={() => {
                    void navigate(`/leasing?workflow=lease.create&spaceId=${unit.id}`, {
                      state: { returnTo: location.pathname + location.search },
                    });
                  }}
                >
                  Start lease draft
                </button>
              )}
            </header>
            {!leases.length && <p>No matching leases on this page.</p>}
            <ul className="context-item-cards">
              {leases.map((lease) => (
                <li key={lease.id}>
                  <div className="property-lease-badges">
                    <span className="record-pill">{label(lease.status)}</span>
                    <span className="record-pill">{label(lease.leaseKind)}</span>
                  </div>
                  <p>
                    Contract: {formatDate(lease.contractStartsOn)} through{" "}
                    {lease.contractEndsOn
                      ? formatDate(leaseLastCoveredOn(lease.contractEndsOn)!)
                      : "ongoing"}
                  </p>
                  {lease.actualMoveOutOn && <p>Move-out: {lease.actualMoveOutOn}</p>}
                  <LeaseTenants lease={lease} />
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>
    </>
  );
}
function OwnershipPeriodFacts({ period }: { period: Schema["OwnershipPeriod"] }) {
  return (
    <dl className="context-row-facts">
      <div>
        <dt>Ownership share</dt>
        <dd>{ownershipShareLabel(period.sharePercent)}</dd>
      </div>
      <div>
        <dt>From</dt>
        <dd>{formatDate(period.startsOn)}</dd>
      </div>
      <div>
        <dt>Ends</dt>
        <dd>{period.endsOn ? formatDate(period.endsOn) : "Ongoing"}</dd>
      </div>
    </dl>
  );
}

function OwnerPropertyHistory({
  ownerId,
  propertyId,
  displayedPeriod,
}: {
  ownerId: string;
  propertyId: string;
  displayedPeriod?: string;
}) {
  const { scope } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [cursor, setCursor] = useState<string>();
  const history = useQuery({
    queryKey: scope.key("owner-property-history", ownerId, propertyId, cursor),
    enabled: open,
    queryFn: ({ signal }) =>
      readOverview(
        "owner",
        ownerId,
        {
          section: "relationships",
          relationshipScope: "former",
          relationshipPropertyId: propertyId,
          sectionLimit: 10,
          cursor,
        },
        signal,
      ),
  });
  const section = history.data?.sections.relationships;
  const periods =
    section?.kind === "relationships"
      ? (section.items ?? []).filter((item) => item.id !== displayedPeriod)
      : [];
  return (
    <details
      className="owner-property-history"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>Ownership history</summary>
      {open &&
        (history.error ? (
          <ReadError
            error={history.error}
            restart={() => (cursor ? setCursor(undefined) : void history.refetch())}
          />
        ) : history.isPending ? (
          <p role="status">Loading ownership history…</p>
        ) : section?.availability !== "available" ? (
          <p role="alert">Ownership history is unavailable.</p>
        ) : (
          <>
            {periods.length > 0 ? (
              <ul>
                {periods.map((period) => (
                  <li key={period.id}>
                    <OwnershipPeriodFacts period={period} />
                  </li>
                ))}
              </ul>
            ) : (
              <p>No other past ownership periods.</p>
            )}
            {cursor && <button onClick={() => setCursor(undefined)}>First periods</button>}
            {"nextCursor" in section && section.nextCursor && (
              <button onClick={() => setCursor(section.nextCursor ?? undefined)}>
                Next periods
              </button>
            )}
          </>
        ))}
    </details>
  );
}

function OwnerProperties({ section }: { section: Schema["PropertySection"] }) {
  const items = section.items ?? [];
  if (!items.length) return <p>No matching properties.</p>;
  return (
    <>
      <p>
        {section.matchingTotal} {section.matchingTotal === 1 ? "property" : "properties"}
      </p>
      <ul className="context-item-cards">
        {items.map((item) => {
          const former = item.ownership?.relationshipState === "former";
          return (
            <li key={item.id}>
              <header className="context-row-heading">
                <h4>
                  <Link
                    to={`/properties/${item.id}/overview${former ? "?relationshipScope=all" : ""}`}
                  >
                    {item.displayName}
                  </Link>
                </h4>
                <div className="record-badges">
                  {item.ownership && (
                    <span className="record-pill">{label(item.ownership.relationshipState)}</span>
                  )}
                  {item.status === "archived" && <span className="record-pill">Archived</span>}
                </div>
              </header>
              {item.ownership && <OwnershipPeriodFacts period={item.ownership} />}
              {item.scheduledOwnership && (
                <div className="owner-property-scheduled">
                  <strong>Scheduled ownership</strong>
                  <OwnershipPeriodFacts period={item.scheduledOwnership} />
                </div>
              )}
              {(item.formerOwnershipCount ?? 0) > Number(former) && (
                <OwnerPropertyHistory
                  ownerId={section.viewAll.subjectId}
                  propertyId={item.id}
                  displayedPeriod={former ? item.ownership?.id : undefined}
                />
              )}
            </li>
          );
        })}
      </ul>
    </>
  );
}

function SectionContents({
  section,
  showOwnerOwnership,
  currentPropertyOwners = false,
  propertyContext = false,
  unitNames,
  rentalUnits = [],
  canStartLeases = false,
  leaseScope = "all",
  timeZone,
}: {
  section: Section;
  showOwnerOwnership: boolean;
  currentPropertyOwners?: boolean;
  propertyContext?: boolean;
  unitNames?: Record<string, string>;
  rentalUnits?: RentalUnit[];
  canStartLeases?: boolean;
  leaseScope?: Scope;
  timeZone?: string;
}) {
  if (section.kind === "properties" && showOwnerOwnership) {
    return <OwnerProperties section={section} />;
  }
  if (section.kind === "leases" && propertyContext) {
    return (
      <PropertyLeases
        section={section}
        units={rentalUnits}
        canStart={canStartLeases}
        leaseScope={leaseScope}
      />
    );
  }
  if (section.kind === "coverage" && propertyContext) {
    const items = (section.items ?? []).filter((item) => item.state !== "not_applicable");
    const needsReview = items.filter(
      (item) => item.state === "needs_review" || item.state === "missing_required_information",
    ).length;
    return (
      <>
        <p>
          {needsReview} {needsReview === 1 ? "item needs" : "items need"} review
          {(section.matchingTotal ?? 0) > items.length ? " on this page" : ""}
        </p>
        <ReviewCards
          items={items}
          unitNames={unitNames}
          disableNotApplicable
          propertyId={section.viewAll.subjectId}
        />
        {!items.length && <p>No information review areas on this page.</p>}
      </>
    );
  }
  if (section.kind === "money") {
    const { summary, viewAll } = section;
    if (!summary) return null;
    const { from_on: fromOn, through_on: throughOn } = summary.filters;
    const transactionFilters = new URLSearchParams(
      propertyContext
        ? { propertyId: viewAll.subjectId, dueFrom: fromOn, dueTo: throughOn }
        : {
            tab: "reports",
            ownerId: viewAll.subjectId,
            receivedFrom: fromOn,
            receivedTo: throughOn,
          },
    );
    return (
      <div className="property-money-summary">
        <div className="property-money-summary-heading">
          <p className="property-money-period">
            {fromOn} through {throughOn}
            <span>{summary.currency_code} · Property-local business dates</span>
          </p>
          <Link className="property-money-action" to={`/money?${transactionFilters}`}>
            View transactions
          </Link>
        </div>
        <dl className="property-money-metrics">
          {summary.metrics.map((metric) => (
            <div key={metric.metric}>
              <dt>{label(metric.metric)}</dt>
              <dd>
                {metric.amount} {summary.currency_code}
              </dd>
            </div>
          ))}
        </dl>
        <p className="property-money-note">
          Whole-property activity, not owner entitlement. Recorded ownership shares do not allocate
          payments or distributions. Scheduled checks and pending owner reports are not received
          income. Figures reflect current corrected records. Deposit obligations are current
          balances across all recorded dates, separate from period activity.
        </p>
      </div>
    );
  }
  return (
    <>
      <p>
        {currentPropertyOwners && section.kind === "relationships" ? (
          <>
            {section.matchingTotal} {section.matchingTotal === 1 ? "owner" : "owners"}
            {section.matchingTotal === 1 &&
              section.items?.some((item) => item.ownerKind === "local_operator") &&
              " · You"}
          </>
        ) : (
          `${section.matchingTotal} matching records`
        )}
      </p>
      {!section.items?.length && <p>No matching records on this page.</p>}
      <ul className="context-item-cards">
        {section.items?.map((item, index) => (
          <li key={"id" in item ? item.id : index}>
            <header className="context-row-heading">
              <h4>
                {"displayName" in item && item.displayName}
                {"title" in item && item.title}
                {"summary" in item && item.summary}
                {"subject" in item && item.subject}
                {"area" in item && label(item.area)}
                {"ownerKind" in item && (
                  <>
                    {item.ownerKind === "local_operator" ? (
                      "You"
                    ) : item.partyId ? (
                      <Link to={`/owners/${item.partyId}/overview`}>
                        {item.ownerName ?? "Owner"}
                      </Link>
                    ) : (
                      (item.ownerName ?? "Owner")
                    )}
                  </>
                )}
              </h4>
              <div className="record-badges">
                {"status" in item && <span className="record-pill">{label(item.status)}</span>}
                {"relationshipState" in item && (
                  <span className="record-pill">{label(item.relationshipState)}</span>
                )}
                {"occupancy" in item && (
                  <span className="record-pill">{statusLabel(item.occupancy)}</span>
                )}
                {"area" in item && (
                  <span className="record-pill">
                    {item.state ? label(item.state) : "State unavailable"}
                  </span>
                )}
              </div>
            </header>
            {"ownerKind" in item && (
              <dl className="context-row-facts">
                <div>
                  <dt>Ownership share</dt>
                  <dd>{ownershipShareLabel(item.sharePercent)}</dd>
                </div>
                <div>
                  <dt>From</dt>
                  <dd>{formatDate(item.startsOn)}</dd>
                </div>
                <div>
                  <dt>Through</dt>
                  <dd>{item.endsOn ? formatDate(item.endsOn) : "Ongoing"}</dd>
                </div>
              </dl>
            )}
            {"occupancy" in item && (
              <dl className="context-row-facts">
                <div>
                  <dt>Availability</dt>
                  <dd>{statusLabel(item.availability)}</dd>
                </div>
                {item.needsAttention && (
                  <div>
                    <dt>Status review</dt>
                    <dd>Needs review</dd>
                  </div>
                )}
              </dl>
            )}
            {"occupancyStartsOn" in item && (
              <>
                <dl className="context-row-facts">
                  <div>
                    <dt>Lease type</dt>
                    <dd>{label(item.leaseKind)}</dd>
                  </div>
                  <div>
                    <dt>Occupancy from</dt>
                    <dd>{item.occupancyStartsOn}</dd>
                  </div>
                  <div>
                    <dt>Move-out</dt>
                    <dd>{item.actualMoveOutOn ?? "Not recorded"}</dd>
                  </div>
                </dl>
                <LeaseTenants lease={item} />
              </>
            )}
            {"occurredAtUtc" in item && (
              <dl className="context-row-facts">
                <div>
                  <dt>Channel</dt>
                  <dd>{label(item.channel)}</dd>
                </div>
                <div>
                  <dt>Direction</dt>
                  <dd>{label(item.direction)}</dd>
                </div>
                <div>
                  <dt>Occurred</dt>
                  <dd>
                    <time dateTime={item.occurredAtUtc}>
                      {formatHomeTemporal({
                        at: item.occurredAtUtc,
                        timeZone: item.occurredTimezone,
                      })}
                    </time>
                  </dd>
                </div>
              </dl>
            )}
            {"dueAtUtc" in item && (
              <dl className="context-row-facts">
                <div>
                  <dt>Priority</dt>
                  <dd>{label(item.priority)}</dd>
                </div>
                <div>
                  <dt>Deadline status</dt>
                  <dd>{label(item.taskDeadlineState)}</dd>
                </div>
                <div>
                  <dt>Deadline</dt>
                  <dd>
                    {item.dueAtUtc ? (
                      <time dateTime={item.dueAtUtc}>
                        {formatScheduledTime(item.dueAtUtc, item.dueTimezone || timeZone)}
                      </time>
                    ) : (
                      "No deadline"
                    )}
                  </dd>
                </div>
                {item.waitingForLabel && (
                  <div>
                    <dt>Waiting for</dt>
                    <dd>{item.waitingForLabel}</dd>
                  </div>
                )}
                {item.followUpAtUtc && (
                  <div>
                    <dt>Follow-up</dt>
                    <dd>
                      <time dateTime={item.followUpAtUtc}>
                        {formatScheduledTime(item.followUpAtUtc, item.followUpTimezone || timeZone)}
                      </time>
                    </dd>
                  </div>
                )}
              </dl>
            )}
            {"target" in item && !("leaseKind" in item) && !("ownerKind" in item) && (
              <SourceLink
                target={item.target}
                name={
                  "title" in item
                    ? item.title
                    : "summary" in item
                      ? item.summary
                      : "subject" in item
                        ? item.subject
                        : "displayName" in item
                          ? item.displayName
                          : undefined
                }
              />
            )}
            {"area" in item && (
              <div className="context-row-review">
                <p>{label(item.availability)}</p>
                {!!item.causes.length && (
                  <ul>
                    {item.causes.map((cause) => (
                      <li key={cause}>{label(cause)}</li>
                    ))}
                  </ul>
                )}
                <Link to={coverageTargetUrl(item)}>Review {label(item.area)} information</Link>
              </div>
            )}
          </li>
        ))}
      </ul>
    </>
  );
}
function OverviewSection({
  initial,
  kind,
  id,
  query,
  unitNames,
  unitsLabel = "Units",
  canManageProperty = false,
  rentalUnits,
  timeZone,
  showOwnerOwnership = false,
}: {
  initial: Section;
  kind: Kind;
  id: string;
  query: ContextQuery;
  unitNames?: Record<string, string>;
  unitsLabel?: string;
  canManageProperty?: boolean;
  rentalUnits?: RentalUnit[];
  timeZone?: string;
  showOwnerOwnership?: boolean;
}) {
  const { scope } = useWorkspace();
  const [page, setPage] = useState<{ cursor?: string } | null>(null);
  const heading =
    initial.kind === "coverage"
      ? "Information review"
      : initial.kind === "spaces"
        ? unitsLabel
        : kind === "property" && initial.kind === "relationships"
          ? "Owners"
          : initial.kind === "concerns"
            ? "Owner concerns"
            : label(initial.kind).replace(/^./, (character) => character.toUpperCase());
  const result = useQuery({
    queryKey: scope.key("overview-section", kind, id, query, initial.kind, page),
    enabled: page !== null,
    queryFn: ({ signal }) =>
      readOverview(kind, id, { ...query, section: initial.kind, cursor: page?.cursor }, signal),
  });
  const section = page === null ? initial : result.data?.sections[initial.kind];
  const showHeading = !(
    (kind === "property" &&
      ["coverage", "leases", "money", "maintenance", "communications"].includes(initial.kind)) ||
    (kind === "owner" && ["money", "maintenance", "communications"].includes(initial.kind))
  );
  return (
    <section id={initial.kind} aria-label={`${heading} section`} className="context-section">
      {result.error ? (
        <>
          {showHeading && <h3>{heading}</h3>}
          {initial.kind === "money" && <MoneyPeriodFilter query={query} />}
          <ReadError
            error={result.error}
            restart={() => {
              if (page === null || page.cursor) setPage({});
              else void result.refetch();
            }}
          />
        </>
      ) : !section ? (
        <p role="status">Loading {heading.toLowerCase()}…</p>
      ) : (
        <>
          <AsyncRegion
            title={heading}
            showHeading={showHeading}
            headingAction={
              kind === "property" && section.kind === "relationships" ? (
                <div className="owners-heading-actions">
                  <RelationshipCheckboxes value={query.relationshipScope} />
                  {canManageProperty && (
                    <CommandLinks
                      keys={["portfolio.ownerships.replace"]}
                      target={id}
                      labels={{ "portfolio.ownerships.replace": "Change ownership" }}
                      title="Ownership actions"
                      asButtons
                      collapsible={false}
                    />
                  )}
                </div>
              ) : kind === "owner" && section.kind === "concerns" ? (
                <div className="owners-heading-actions">
                  <Link
                    className="concern-create-link"
                    to={`/maintenance?workflow=owner_concern.create&ownerId=${id}`}
                  >
                    Record concern
                  </Link>
                  <Link to={`/maintenance?tab=concerns&ownerId=${id}`}>View all concerns</Link>
                </div>
              ) : undefined
            }
            showCaptureTime={false}
            state={
              section.availability === "unavailable"
                ? {
                    kind: "unavailable",
                    message:
                      section.reasonCode === "money_period_required"
                        ? "Choose an explicit period to read money activity."
                        : "This source is unavailable. Other sections remain independent.",
                    recovery: (
                      <>
                        {section.kind === "money" && <MoneyPeriodFilter query={query} />}
                        {section.reasonCode !== "money_period_required" && (
                          <button
                            onClick={() => {
                              if (page === null || page.cursor) setPage({});
                              else void result.refetch();
                            }}
                          >
                            Retry section
                          </button>
                        )}
                      </>
                    ),
                  }
                : {
                    kind: result.isFetching ? "refreshing" : "success",
                    message: "Refreshing section…",
                    asOf: section.asOf,
                  }
            }
          >
            {section.kind === "money" && <MoneyPeriodFilter query={query} />}
            <SectionContents
              section={section}
              showOwnerOwnership={showOwnerOwnership}
              currentPropertyOwners={kind === "property" && query.relationshipScope === "current"}
              propertyContext={kind === "property"}
              unitNames={unitNames}
              rentalUnits={rentalUnits}
              canStartLeases={canManageProperty}
              leaseScope={query.relationshipScope}
              timeZone={timeZone}
            />
          </AsyncRegion>
          {"nextCursor" in section && section.nextCursor && (
            <button onClick={() => setPage({ cursor: section.nextCursor ?? undefined })}>
              Next {heading.toLowerCase()}
            </button>
          )}
          {page?.cursor && (
            <button onClick={() => setPage({})}>First {heading.toLowerCase()}</button>
          )}
        </>
      )}
    </section>
  );
}
function LeaseScopeFilter({ value }: { value: Scope }) {
  const [params, setParams] = useSearchParams();
  const state: unknown = useLocation().state;
  return (
    <label className="relationship-filter lease-scope-filter">
      <input
        type="checkbox"
        checked={value === "current"}
        onChange={(event) => {
          const next = new URLSearchParams(params);
          next.set("leaseScope", event.target.checked ? "current" : "all");
          next.delete("cursor");
          setParams(next, { state, preventScrollReset: true, replace: true });
        }}
      />{" "}
      Current leases only
    </label>
  );
}
function RelationshipCheckboxes({ value }: { value: Scope }) {
  const [params, setParams] = useSearchParams();
  const navigationState: unknown = useLocation().state;
  return (
    <div className="relationship-filter" role="group" aria-label="Include owners">
      {(["current", "former"] as const).map((option) => (
        <label key={option}>
          <input
            type="checkbox"
            checked={value === "all" || value === option}
            disabled={value === option}
            onChange={() => {
              const next = new URLSearchParams(params);
              next.set(
                "relationshipScope",
                value === "all" ? (option === "current" ? "former" : "current") : "all",
              );
              next.delete("cursor");
              setParams(next, { state: navigationState, preventScrollReset: true, replace: true });
            }}
          />
          {option === "current" ? "Current" : "Former"}
        </label>
      ))}
    </div>
  );
}
function MoneyPeriodFilter({ query }: { query: ContextQuery }) {
  const [params, setParams] = useSearchParams();
  const navigationState: unknown = useLocation().state;
  const [error, setError] = useState("");
  return (
    <DynamicFilterForm
      className="read-filters money-period-filter"
      aria-label="Money period"
      onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        const from = values.get("fromOn");
        const through = values.get("throughOn");
        if (typeof from !== "string" || typeof through !== "string" || from > through) {
          setError("Money from must be on or before Money through.");
          return;
        }
        setError("");
        const next = new URLSearchParams(params);
        next.set("fromOn", from);
        next.set("throughOn", through);
        next.delete("cursor");
        setParams(next, { state: navigationState, preventScrollReset: true, replace: true });
      }}
    >
      <label>
        Money from
        <input type="date" name="fromOn" defaultValue={query.fromOn} required />
      </label>
      <label>
        Money through
        <input type="date" name="throughOn" defaultValue={query.throughOn} required />
      </label>

      {error && <p role="alert">{error}</p>}
    </DynamicFilterForm>
  );
}
export function ContextOverview({ kind, tab = "overview" }: { kind: Kind; tab?: string }) {
  const { id = "" } = useParams();
  const { scope } = useWorkspace();
  const property = usePropertyRecord(id, kind === "property");
  const firstSpace = property.data?.spaces[0];
  const suiteCounts = property.data?.statusSummary;
  const unitNames = Object.fromEntries(
    (property.data?.spaces ?? []).map((unit) => [unit.id, unit.displayName]),
  );
  const [params, setParams] = useSearchParams();
  const ownerOverview = kind === "owner" && tab === "overview";
  const ownerProperties = kind === "owner" && tab === "properties";
  const propertyLeases = kind === "property" && tab === "leases";
  const relationshipScope =
    kind === "owner" && !ownerProperties
      ? "current"
      : choice(
          params.get(propertyLeases ? "leaseScope" : "relationshipScope"),
          ["current", "former", "all"] as const,
          propertyLeases ? "all" : "current",
        );
  const query: ContextQuery = {
    relationshipScope,
    currentPropertyActivity:
      kind === "owner" && !ownerOverview && !ownerProperties ? true : undefined,
    fromOn: params.get("fromOn") || undefined,
    throughOn: params.get("throughOn") || undefined,
    sectionLimit: 10,
  };
  const tabSections: Record<string, SectionKind> = {
    units: "spaces",
    conversations: "communications",
    leases: "leases",
    money: "money",
    maintenance: "maintenance",
    properties: "properties",
  };
  const section = tabSections[tab];
  const result = useQuery<Schema["OverviewResponse"]>({
    queryKey: scope.key("overview", kind, id, query, section),
    placeholderData: (previous: Schema["OverviewResponse"] | undefined) =>
      previous?.subject.id === id && previous.subject.kind === kind ? previous : undefined,
    queryFn: ({ signal }) => readOverview(kind, id, { ...query, section }, signal),
  });
  return (
    <>
      <SourceDetail />
      {ownerProperties && (
        <DynamicFilterForm
          className="read-filters"
          onSubmit={(event) => {
            event.preventDefault();
            const values = new FormData(event.currentTarget);
            const next = new URLSearchParams(params);
            values.forEach((value, key) => {
              if (typeof value === "string" && value) next.set(key, value);
            });
            next.delete("cursor");
            setParams(next, { replace: true, preventScrollReset: true });
          }}
        >
          <Select
            name="relationshipScope"
            value={relationshipScope}
            options={["current", "former", "all"]}
          />
        </DynamicFilterForm>
      )}
      {result.error ? (
        <ReadError
          error={result.error}
          restart={() => {
            void result.refetch();
          }}
        />
      ) : result.data ? (
        <>
          {result.data.subject.kind !== "property" && (
            <p>
              {result.data.subject.partyKind === "individual" ? "Person" : "Organization"} ·{" "}
              {result.data.subject.archived ? "Archived" : "Active"}
            </p>
          )}
          {result.isFetching && (
            <span className="context-refresh-status" role="status">
              Refreshing…
            </span>
          )}
          <PageAsOf asOf={result.data.asOf} />
          {kind === "property" && tab === "overview" && (
            <div
              className="property-overview-status"
              role="region"
              aria-label="Property status summary"
            >
              {property.data && suiteCounts ? (
                <>
                  {property.data.inventoryLayout !== "office_suites" && firstSpace ? (
                    <div className="record-badges">
                      {rentalUnitStatusBadges({
                        occupancy: firstSpace.currentOccupancy.occupancyStatus,
                        availability: firstSpace.availability.effectiveStatus,
                        availableOn: firstSpace.availability.availableOn
                          ? formatDate(firstSpace.availability.availableOn)
                          : null,
                        needsAttention: firstSpace.attentionReasons.length > 0,
                      }).map((badge) => (
                        <span
                          key={badge.label}
                          className="record-pill"
                          data-attention={badge.attention ? "true" : undefined}
                        >
                          {badge.label}
                        </span>
                      ))}
                    </div>
                  ) : (
                    <>
                      <div className="property-overview-suite-status">
                        <p>
                          <strong>{suiteCounts.activeSpaceCount}</strong>{" "}
                          {suiteCounts.activeSpaceCount === 1 ? "active suite" : "active suites"}
                        </p>
                        <dl className="property-overview-status-facts">
                          <div>
                            <dt>Occupancy</dt>
                            <dd>
                              <ul>
                                <li>{suiteCounts.occupiedCount} occupied</li>
                                <li>{suiteCounts.vacantCount} vacant</li>
                                <li>{suiteCounts.unknownOccupancyCount} need classification</li>
                              </ul>
                            </dd>
                          </div>
                          <div>
                            <dt>Availability</dt>
                            <dd>
                              <ul>
                                <li>{suiteCounts.availableNowCount} available now</li>
                                <li>{suiteCounts.availableLaterCount} available later</li>
                              </ul>
                            </dd>
                          </div>
                        </dl>
                      </div>
                      {suiteCounts.needsAttentionCount > 0 && (
                        <span className="record-pill" data-attention="true">
                          Needs review
                        </span>
                      )}
                    </>
                  )}
                </>
              ) : (
                <p role="status">
                  {property.error ? "Property status unavailable." : "Loading property status…"}
                </p>
              )}
            </div>
          )}
          {Object.values(result.data.sections)
            .filter((item) => {
              if (kind === "owner")
                return ownerOverview ? ownerOverviewSections.has(item.kind) : item.kind === section;
              return (
                tab !== "overview" ||
                !["spaces", "leases", "money", "maintenance", "communications"].includes(item.kind)
              );
            })
            .sort((a, b) =>
              kind === "property"
                ? Number(b.kind === "coverage") - Number(a.kind === "coverage")
                : 0,
            )
            .map((item) => (
              <OverviewSection
                key={`${kind}:${id}:${JSON.stringify(query)}:${item.kind}:${result.data?.sourceRevision}`}
                initial={item}
                kind={kind}
                id={id}
                query={query}
                showOwnerOwnership={ownerProperties}
                unitNames={unitNames}
                rentalUnits={property.data?.spaces}
                timeZone={property.data?.timeZone}
                canManageProperty={kind === "property" && property.data?.status === "active"}
                unitsLabel={
                  property.data ? propertyUnitsLabel(property.data.inventoryLayout) : "Units"
                }
              />
            ))}
        </>
      ) : (
        <p role="status">Loading workspace…</p>
      )}
    </>
  );
}
