import { Fragment, useEffect } from "react";
import { InspectionWork } from "../workflows/inspection-work";
import { ConcernNextStep } from "../workflows/concern-next-step";
import { DynamicFilterForm, filterError } from "./dynamic-filter-form";
import { useId, useState } from "react";
import type { ReactNode } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "./home-navigation";
import { api } from "@epm/contracts";
import { record } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { AsyncRegion, FilterBarSheet, FilterChip } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { normalizeApiError } from "./mutations";
import { SourceDetail } from "./source-detail";
import { propertyStatusRefreshMs, statusLabel } from "../workflows/portfolio-status";
import { leaseLastCoveredOn } from "./lease-dates";
import { hasCurrentLeaseOccupancy, leaseStatusLabel } from "./leasing-status";
import { DisclosureHelp } from "./home-disclosure-help";
import { formatHomeTemporal, formatHomeTime, formatScheduledTime } from "./home-time";
import { ownershipShareLabel } from "./ownership-shares";
import { formatDate, formatUsd } from "./presentation";
import { CommandLinks } from "../workflows/command";
import {
  ALL_ISSUE_STATUSES,
  IssueStatusCheckboxes,
  type IssueStatus,
} from "../workflows/maintenance-context";
import { usePropertyRecord } from "./use-property-record";
import { PropertyLeaseDrafts, type RentalDrafts } from "./property-lease-drafts";
import { coverageMoneyAction } from "./coverage-money-action";
import { History, readResult } from "../workflows/reads";
import { workUrl, type WorkKind } from "../workflows/work-links";

type Schema = components["schemas"];
type Kind = "property" | "owner";
type Section = Exclude<Schema["OverviewResponse"]["sections"][string], { kind: "spaces" }>;
type SectionKind = Section["kind"];
const ownerOverviewSections = new Set<SectionKind>(["tasks", "concerns", "coverage"]);
const propertyOverviewSections = new Set<SectionKind>([
  "relationships",
  "maintenance",
  ...ownerOverviewSections,
]);
type Scope = "current" | "former" | "all" | "scheduled";
type RentalUnit = Pick<
  Schema["SpaceStatusResponse"],
  "id" | "displayName" | "status" | "currentOccupancy"
>;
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
      ? `${statusLabel(space.availability)} · ${formatDate(space.availableOn)}`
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
function ReadError({
  error,
  restart,
  message,
}: {
  error: Error;
  restart: () => void;
  message?: string;
}) {
  return (
    <div role="alert">
      <p>
        {error instanceof ReadFailure && error.status === 409
          ? "This view changed or its continuation expired. Restart with the same filters."
          : (message ?? error.message)}
      </p>
      <button onClick={restart}>{message ? "Retry" : "Refresh results"}</button>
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
        ? `/leases/${item.leaseId}`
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

function directoryReviewAction(item: Schema["CoverageResult"], propertyId: string) {
  if (item.area === "occupancy") {
    const missingAvailability = item.causes.includes("availability_unknown");
    const needsOccupancyReview = item.causes.includes("occupancy_unknown_or_conflicting");
    if (missingAvailability && !needsOccupancyReview)
      return {
        label: "Set availability",
        to: `/properties?workflow=portfolio.availability.change&target=${item.subjectId}`,
      };
    return {
      label:
        needsOccupancyReview && !missingAvailability
          ? "Review occupancy"
          : "Review occupancy and availability",
      to: coverageTargetUrl(item, propertyId),
    };
  }
  if (
    (item.area === "rent" || item.area === "deposit") &&
    item.leaseId &&
    !item.causes.includes("lease_context_missing") &&
    !item.causes.includes("lease_context_ambiguous_or_missing_term")
  )
    return coverageMoneyAction(item.area, item.leaseId, item.causes);
  return {
    label: "Review lease records",
    to: item.leaseId ? `/leases/${item.leaseId}` : `/properties/${propertyId}/leases`,
  };
}

function maintenanceReviewHint(item: Schema["CoverageResult"]): string | undefined {
  if (item.area !== "maintenance" || item.state !== "needs_review") return undefined;
  if (item.causes.includes("source_changed") || item.trigger === "source_changed")
    return "Updated since last review";
  if (item.causes.includes("review_date_reached") || item.trigger === "review_date_reached")
    return "Scheduled check-in due";
  return "Not yet reviewed";
}

function PropertyMaintenanceBanner({
  propertyId,
  canManage,
}: {
  propertyId: string;
  canManage: boolean;
}) {
  const { scope } = useWorkspace();
  const coverage = useQuery({
    queryKey: scope.key("coverage", "property", propertyId, "maintenance"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/coverage/{kind}/{subject_id}/{area}", {
          signal,
          params: { path: { kind: "property", subject_id: propertyId, area: "maintenance" } },
        }),
      ),
  });
  const reviews = useQuery({
    queryKey: scope.key("coverage-reviews", "property", propertyId, "maintenance"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/coverage/{kind}/{subject_id}/{area}/reviews", {
          signal,
          params: { path: { kind: "property", subject_id: propertyId, area: "maintenance" } },
        }),
      ),
  });
  const current = coverage.data;
  const latestReview = reviews.data?.items[0];
  const needsReview = current?.availability === "available" && current.state === "needs_review";
  const recordedReviewAt =
    current?.availability === "available" ? current.lastManualReviewAt : null;
  const reason =
    current?.causes.includes("source_changed") || current?.trigger === "source_changed"
      ? "Maintenance records changed since your last review."
      : current?.causes.includes("review_date_reached") ||
          current?.trigger === "review_date_reached"
        ? "Your scheduled maintenance check-in date has arrived."
        : "No maintenance review has been recorded yet. Even with no issues listed, confirm that maintenance records are up to date.";
  if (!needsReview && !recordedReviewAt && !canManage) return null;
  return (
    <div className="property-maintenance-header">
      {needsReview ? (
        <div className="property-maintenance-review-banner" role="status">
          <p>{reason}</p>
          {canManage && (
            <Link to={`/coverage/property/${propertyId}/maintenance`}>
              Record maintenance review
            </Link>
          )}
        </div>
      ) : recordedReviewAt ? (
        <div className="property-maintenance-review-summary">
          <p>
            Last maintenance review:{" "}
            <time dateTime={recordedReviewAt}>{formatHomeTime(recordedReviewAt)}</time>
            {latestReview?.nextReviewOn && <> · Next review: {latestReview.nextReviewOn}</>}
          </p>
          <Link to={`/coverage/property/${propertyId}/maintenance`}>View review history</Link>
        </div>
      ) : null}
      {canManage && (
        <div className="property-maintenance-actions">
          <Link to={`/maintenance?workflow=maintenance.issue.create&propertyId=${propertyId}`}>
            Record new issue
          </Link>
          <Link
            to={`/tasks?workflow=task.create&relatedEntityType=property&relatedEntityId=${propertyId}`}
          >
            Add task
          </Link>
        </div>
      )}
    </div>
  );
}

function PropertyMaintenanceIssues({ propertyId }: { propertyId: string }) {
  const { scope } = useWorkspace();
  const [selectedStatuses, setSelectedStatuses] = useState<IssueStatus[]>([...ALL_ISSUE_STATUSES]);
  const [cursor, setCursor] = useState<string>();
  const apiStatus = selectedStatuses.length === 1 ? selectedStatuses[0] : undefined;
  const result = useQuery({
    queryKey: scope.key("property-maintenance-issues", propertyId, apiStatus ?? "all", cursor),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues", {
          signal,
          params: {
            query: {
              propertyId,
              status: apiStatus,
              pageSize: 25,
              cursor,
            },
          },
        }),
      ),
  });
  const visibleItems = (result.data?.items ?? []).filter((item) =>
    selectedStatuses.includes(item.status as IssueStatus),
  );
  return (
    <div aria-label="Property maintenance issues">
      <IssueStatusCheckboxes
        selected={selectedStatuses}
        onChange={(next) => {
          setSelectedStatuses(next);
          setCursor(undefined);
        }}
      />
      {result.isPending && <p role="status">Loading maintenance issues…</p>}
      {result.error && (
        <ReadError
          error={result.error}
          message="Maintenance issues could not load."
          restart={() => void result.refetch()}
        />
      )}
      {result.data && (
        <>
          {visibleItems.length === 0 ? (
            <p className="maintenance-directory-empty">
              {selectedStatuses.length < ALL_ISSUE_STATUSES.length
                ? "No maintenance issues match the selected statuses for this property."
                : "No maintenance issues recorded for this property."}
            </p>
          ) : (
            <ul className="maintenance-issue-grid">
              {visibleItems.map((item) => (
                <li key={item.id}>
                  <Link
                    className="maintenance-issue-card"
                    id={`property-issue-${item.id}`}
                    data-restore-record-focus
                    to={`/maintenance?record=issue&id=${item.id}`}
                  >
                    <div className="maintenance-issue-card-heading">
                      <h3>{item.summary}</h3>
                      <span className={`maintenance-issue-status issue-status-${item.status}`}>
                        {label(item.status)}
                      </span>
                    </div>
                    {item.space && (
                      <p className="maintenance-issue-property">{item.space.displayName}</p>
                    )}
                    <div className="maintenance-issue-tags">
                      <span
                        className={`maintenance-issue-priority issue-priority-${item.priority}`}
                      >
                        {label(item.priority)} priority
                      </span>
                      <span>{label(item.category)}</span>
                    </div>
                    <p className="maintenance-issue-reported">
                      Recorded {formatHomeTime(item.reportedAtUtc)} · {item.reporter.displayName}
                    </p>
                  </Link>
                </li>
              ))}
            </ul>
          )}
          {result.data.nextCursor && (
            <button type="button" onClick={() => setCursor(result.data?.nextCursor ?? undefined)}>
              Next issues
            </button>
          )}
          {cursor && (
            <button type="button" onClick={() => setCursor(undefined)}>
              Back to first page
            </button>
          )}
        </>
      )}
    </div>
  );
}

function ReviewCards({
  items,
  unitNames = {},
  disableNotApplicable = false,
  propertyId,
  directoryActions = false,
  showProperty = false,
}: {
  items: Schema["CoverageResult"][];
  unitNames?: Record<string, string>;
  disableNotApplicable?: boolean;
  propertyId?: string;
  directoryActions?: boolean;
  showProperty?: boolean;
}) {
  const priority = (item: Schema["CoverageResult"]) =>
    item.state === "missing_required_information" ? 0 : item.state === "needs_review" ? 1 : 2;
  return (
    <ul className="directory-coverage-list" aria-label="Information review areas">
      {[...items]
        .sort((a, b) => priority(a) - priority(b))
        .map((item) => {
          const actionPropertyId = propertyId ?? item.propertyId;
          const action =
            directoryActions && actionPropertyId
              ? directoryReviewAction(item, actionPropertyId)
              : { label: `Review ${label(item.area)}`, to: coverageTargetUrl(item, propertyId) };
          const unitName = item.subjectName ?? unitNames[item.subjectId];
          const propertyName =
            (directoryActions || showProperty) && !propertyId ? item.propertyName : undefined;
          const hint = maintenanceReviewHint(item);
          const content = (
            <>
              <span className="directory-coverage-area">{action.label}</span>
              {(propertyName || unitName) && (
                <span>{[propertyName, unitName].filter(Boolean).join(" · ")}</span>
              )}
              {hint && <span className="directory-coverage-hint">{hint}</span>}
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
                  to={action.to}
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
  const { subjectKind, subjectId, relationshipScope } = preview.viewAll;
  const isProperty = subjectKind === "property";
  const items = (preview.items ?? []).filter(
    (item) =>
      item.area !== "maintenance" &&
      (item.state === "needs_review" || item.state === "missing_required_information"),
  );
  if (preview.availability === "available" && !items.length) return null;
  const historicalOwner = !isProperty && relationshipScope !== "current";
  const overviewPath = `/${isProperty ? "properties" : "owners"}/${subjectId}/overview`;
  const more = historicalOwner
    ? `/owners/${subjectId}/properties?relationshipScope=${relationshipScope}`
    : `${overviewPath}?relationshipScope=${relationshipScope}#coverage`;
  return (
    <div className="directory-coverage">
      {!isProperty && <h4>Information review</h4>}
      {preview.availability === "unavailable" ? (
        <p>Information review unavailable.</p>
      ) : (
        <>
          <ReviewCards
            items={items}
            propertyId={isProperty ? subjectId : undefined}
            directoryActions
          />
          {preview.hasMore && (
            <Link to={more}>
              {historicalOwner
                ? "Review related properties"
                : `View all ${preview.matchingTotal} items to review`}
            </Link>
          )}
        </>
      )}
    </div>
  );
}
function PropertyDirectoryFilter({
  value,
  state,
  applyFilters,
}: {
  value: string;
  state: "active" | "archived" | "all";
  applyFilters: (form: HTMLFormElement) => void;
}) {
  const id = useId();
  const { scope } = useWorkspace();
  const [search, setSearch] = useState("");
  const [requestedSearch, setRequestedSearch] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setRequestedSearch(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);
  const properties = useInfiniteQuery({
    queryKey: scope.key("property-directory-filter", state, requestedSearch),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: {
            query: { status: state, q: requestedSearch, limit: 20, cursor: pageParam },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const choices = properties.data?.pages
    .flatMap((page) => page.items)
    .sort((a, b) => a.displayName.localeCompare(b.displayName));
  const missingSelected = Boolean(value) && !choices?.some((item) => item.id === value);
  const selected = usePropertyRecord(value, missingSelected);
  return (
    <div className="maintenance-property-filter">
      <label htmlFor={`${id}-search`}>Find a property</label>
      <input
        id={`${id}-search`}
        type="search"
        enterKeyHint="search"
        value={search}
        maxLength={240}
        onChange={(event) => {
          event.stopPropagation();
          setSearch(event.target.value);
        }}
        onKeyDown={(event) => {
          if (event.key !== "Enter") return;
          event.preventDefault();
          const form = event.currentTarget.form;
          if (!form) return;
          const hiddenQ = form.querySelector<HTMLInputElement>('input[name="q"]');
          const trimmed = search.trim();
          if (hiddenQ) {
            hiddenQ.value = trimmed;
            applyFilters(form);
          } else {
            const temp = document.createElement("input");
            temp.type = "hidden";
            temp.name = "q";
            temp.value = trimmed;
            form.appendChild(temp);
            applyFilters(form);
            temp.remove();
          }
        }}
      />
      <label htmlFor={id}>Property</label>
      <select
        id={id}
        name="propertyId"
        value={value}
        aria-busy={properties.isFetching}
        onChange={(event) => {
          event.stopPropagation();
          const form = event.currentTarget.form;
          if (form) applyFilters(form);
        }}
      >
        <option value="">All properties</option>
        {missingSelected && (
          <option value={value}>
            {selected.data?.displayName ??
              (selected.isError ? "Property unavailable" : "Loading selected property…")}
          </option>
        )}
        {choices?.map((item) => (
          <option key={item.id} value={item.id}>
            {item.displayName} · {item.addressLine1}, {item.city}
            {item.status === "archived" ? " · Archived" : ""}
          </option>
        ))}
      </select>
      {properties.isError && (
        <p role="alert">
          Property choices are unavailable.{" "}
          <button type="button" onClick={() => void properties.refetch()}>
            Retry
          </button>
        </p>
      )}
      {properties.hasNextPage && (
        <button
          type="button"
          disabled={properties.isFetching}
          onClick={() => void properties.fetchNextPage()}
        >
          Load more properties
        </button>
      )}
    </div>
  );
}

export function Directory({
  kind,
  headingAction,
  headingAside,
  beforeFilters,
}: {
  kind: Kind;
  headingAction?: ReactNode;
  headingAside?: ReactNode;
  beforeFilters?: ReactNode;
}) {
  const location = useLocation();
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const state = choice(params.get("state"), ["active", "archived", "all"] as const, "active");
  const relationship = choice(
    params.get("relationshipScope"),
    ["current", "former", "scheduled", "all"] as const,
    kind === "owner" && state === "archived" ? "all" : "current",
  );
  const defaultPropertyState = state === "archived" ? "all" : "active";
  const propertyState = choice(
    params.get("propertyState"),
    ["active", "archived", "all"] as const,
    defaultPropertyState,
  );
  const propertyId = kind === "property" ? (params.get("propertyId") ?? "") : "";
  const query = {
    q: propertyId ? "" : (params.get("q") ?? ""),
    limit: 50,
    cursor: params.get("cursor") ?? undefined,
  };
  const filteredRentals =
    kind === "property" && !!(params.get("occupancy") || params.get("availability"));
  const filterKey = params.toString();
  const [searchDraft, setSearchDraft] = useState({ key: filterKey, value: query.q });
  const search = searchDraft.key === filterKey ? searchDraft.value : query.q;
  function applyFilters(form: HTMLFormElement) {
    const next = new URLSearchParams();
    new FormData(form).forEach((value, key) => {
      if (typeof value === "string" && value) next.set(key, value);
    });
    if (next.has("propertyId")) next.delete("q");
    if (kind === "owner" && state !== "archived" && next.get("state") === "archived") {
      next.set("relationshipScope", "all");
      next.set("propertyState", "all");
    }
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      state: { ...record(location.state), directoryPages: [] },
    });
  }
  const result = useQuery({
    queryKey: scope.key("directory", kind, params.toString()),
    refetchInterval: kind === "property" && !query.cursor ? propertyStatusRefreshMs : false,
    queryFn: async ({ signal }) => {
      const response =
        kind === "property"
          ? await api.GET("/api/operator/properties", {
              signal,
              params: {
                query: {
                  ...query,
                  propertyId: propertyId || undefined,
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
                  propertyState,
                },
              },
            });
      if (!response.data) throw new ReadFailure(response.response.status, response.error);
      return response.data;
    },
  });
  const paging = (location.state as { directoryPages?: string[] } | null)?.directoryPages ?? [];
  function cursor(value?: string | null, pages: string[] = []) {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    if (value) next.set("cursor", value);
    setParams(next, { state: { ...record(location.state), directoryPages: pages } });
  }
  const hasActiveFilters =
    Boolean(query.q) ||
    state !== "active" ||
    (kind === "property"
      ? Boolean(
          params.get("ownershipContext") ||
          propertyId ||
          params.get("occupancy") ||
          params.get("availability") ||
          params.get("needsAttention"),
        )
      : relationship !== "current" || propertyState !== "active");
  const secondaryActiveCount =
    (state !== "active" ? 1 : 0) +
    (kind === "property"
      ? [
          params.get("ownershipContext"),
          params.get("occupancy"),
          params.get("availability"),
          params.get("needsAttention"),
        ].filter(Boolean).length
      : (relationship !== "current" ? 1 : 0) + (propertyState !== "active" ? 1 : 0));
  const clearDirectoryFilters = () => {
    setSearchDraft({ key: "", value: "" });
    setParams({}, { replace: true, preventScrollReset: true });
  };
  const removeDirectoryFilter = (key: string) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    next.delete("cursor");
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      state: { ...record(location.state), directoryPages: [] },
    });
  };
  const secondaryChips: { key: string; label: string }[] = [];
  if (state !== "active") {
    secondaryChips.push({ key: "state", label: `Status: ${filterOptionLabel("state", state)}` });
  }
  if (kind === "owner") {
    if (relationship !== "current") {
      secondaryChips.push({
        key: "relationshipScope",
        label: `Ownership status: ${filterOptionLabel("relationshipScope", relationship)}`,
      });
    }
    if (propertyState !== "active") {
      secondaryChips.push({
        key: "propertyState",
        label: `Property status: ${filterOptionLabel("propertyState", propertyState)}`,
      });
    }
  } else {
    for (const field of [
      "ownershipContext",
      "occupancy",
      "availability",
      "needsAttention",
    ] as const) {
      const value = params.get(field);
      if (value) {
        secondaryChips.push({
          key: field,
          label: `${filterLabels[field] ?? label(field)}: ${filterOptionLabel(field, value)}`,
        });
      }
    }
  }
  return (
    <>
      <div className="directory-heading">
        <h2>{kind === "property" ? "Properties" : "Owners"}</h2>
        {headingAside}
        {headingAction}
        {kind === "owner" && (
          <Link className="button-link" to="/maintenance?tab=concerns">
            Owner concerns
          </Link>
        )}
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
        <FilterBarSheet
          title="Filters"
          activeCount={secondaryActiveCount}
          onBeforeClose={filterError}
          showClear={hasActiveFilters}
          onClear={clearDirectoryFilters}
          activeChips={
            secondaryChips.length > 0 ? (
              <>
                {secondaryChips.map((chip) => (
                  <FilterChip
                    key={chip.key}
                    label={chip.label}
                    onRemove={() => removeDirectoryFilter(chip.key)}
                  />
                ))}
              </>
            ) : undefined
          }
          primarySlot={
            kind === "property" ? (
              <>
                <PropertyDirectoryFilter
                  key={hasActiveFilters ? "filtered" : "all"}
                  value={propertyId}
                  state={state}
                  applyFilters={applyFilters}
                />
                {query.q && <input type="hidden" name="q" value={query.q} />}
              </>
            ) : (
              <label>
                Search owners
                <input
                  type="search"
                  enterKeyHint="search"
                  name="q"
                  value={search}
                  placeholder="Search by name"
                  onChange={(event) =>
                    setSearchDraft({ key: filterKey, value: event.target.value })
                  }
                  maxLength={240}
                />
              </label>
            )
          }
        >
          <Select name="state" value={state} options={["active", "archived", "all"]} />
          {kind === "owner" ? (
            <>
              <Select
                name="relationshipScope"
                value={relationship}
                options={["current", "former", "scheduled", "all"]}
              />
              <Select
                name="propertyState"
                value={propertyState}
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

          {hasActiveFilters && (
            <button
              type="button"
              className="ui-filter-inline-clear"
              onClick={(event) => {
                event.currentTarget.form?.reset();
                clearDirectoryFilters();
              }}
            >
              Clear filters
            </button>
          )}
        </FilterBarSheet>
      </DynamicFilterForm>
      {kind === "property" && query.q && (
        <p>
          Search results for “{query.q}”{" "}
          <button
            type="button"
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("q");
              next.delete("cursor");
              setParams(next, {
                replace: true,
                state: { ...record(location.state), directoryPages: [] },
              });
            }}
          >
            Remove search
          </button>
        </p>
      )}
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
          {!result.data.items.length && (
            <p>
              {kind === "owner" && !hasActiveFilters ? (
                <>
                  No owners have a current relationship with an active property. Choose All under
                  Ownership status to include former and scheduled owners.
                </>
              ) : kind === "property" && !hasActiveFilters ? (
                <>
                  No properties yet.{" "}
                  <Link to="/properties?workflow=portfolio.property.create">Create a property</Link>{" "}
                  to get started.
                </>
              ) : (
                "No matching records on this page."
              )}
            </p>
          )}
          <ul className="context-cards">
            {result.data.items.map((item) =>
              "partyId" in item ? (
                <li key={item.partyId}>
                  <h3>
                    <Link
                      id={`owner-directory-${item.partyId}`}
                      data-restore-record-focus
                      state={{ directory: location.pathname + location.search }}
                      to={`/owners/${item.partyId}/overview?relationshipScope=${relationship}`}
                    >
                      {item.displayName}
                    </Link>
                  </h3>
                  <div className="record-badges">
                    {item.partyKind === "organization" && (
                      <span className="record-pill">Organization</span>
                    )}
                    {item.archived && <span className="record-pill">Archived</span>}
                    <span className="record-pill">
                      {item.propertyCount} {item.propertyCount === 1 ? "property" : "properties"}
                    </span>
                  </div>
                  <ul>
                    {item.properties.map((property) => (
                      <li key={property.id}>
                        <Link
                          id={`owner-preview-${item.partyId}-${property.id}`}
                          data-restore-record-focus
                          to={`/properties/${property.id}/overview`}
                        >
                          {property.displayName}
                        </Link>{" "}
                        · {[property.addressLine1, property.city].filter(Boolean).join(", ")}
                        {property.status === "archived" && " · Archived"}
                      </li>
                    ))}
                    {item.propertyCount > item.properties.length && (
                      <li>
                        <Link
                          id={`owner-more-${item.partyId}`}
                          data-restore-record-focus
                          to={`/owners/${item.partyId}/properties?relationshipScope=${relationship}`}
                        >
                          +{item.propertyCount - item.properties.length} more{" "}
                          {item.propertyCount - item.properties.length === 1
                            ? "property"
                            : "properties"}
                        </Link>
                      </li>
                    )}
                  </ul>
                  <CoveragePreview preview={item.coverage} />
                </li>
              ) : (
                <li key={item.id}>
                  <h3>
                    <Link
                      state={{ directory: location.pathname + location.search }}
                      id={`property-card-${item.id}`}
                      data-restore-record-focus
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
                    {item.status === "archived" && <span className="record-pill">Archived</span>}
                    <span className="record-pill">{propertyLabel(item.propertyType)}</span>
                    <span className="record-pill">{propertyLabel(item.inventoryLayout)}</span>
                    <span className="record-pill">{propertyLabel(item.ownershipContext)}</span>
                  </div>
                  <div className="property-card-recognition">
                    <section aria-label="Owners">
                      <h4>
                        {item.ownerCount} {item.ownerCount === 1 ? "Owner" : "Owners"}
                      </h4>
                      <ul>
                        {item.owners.map((owner) => (
                          <li key={owner.partyId ?? owner.ownerKind}>
                            {owner.ownerKind === "local_operator" ? (
                              "You"
                            ) : (
                              <Link
                                id={`property-card-${item.id}-owner-${owner.partyId}`}
                                data-restore-record-focus
                                to={`/owners/${owner.partyId}/overview`}
                              >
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
                            <Link
                              id={`property-card-${item.id}-more-owners`}
                              data-restore-record-focus
                              to={`/properties/${item.id}/overview#relationships`}
                            >
                              +{item.ownerCount - item.owners.length} more{" "}
                              {item.ownerCount - item.owners.length === 1 ? "owner" : "owners"}
                            </Link>
                          </li>
                        )}
                      </ul>
                    </section>
                    <section aria-label="Rental units">
                      <h4>
                        {item.spaceCount} {filteredRentals ? "matching " : ""}
                        {item.spaceCount === 1 ? "Rental Unit" : "Rental Units"}
                      </h4>
                      <ul className="property-card-unit-list">
                        {item.spaces.map((space) => (
                          <li key={space.id} className="property-card-unit-item">
                            <Link
                              id={`property-card-${item.id}-rental-${space.id}`}
                              data-restore-record-focus
                              to={`/properties/${item.id}/units#rental-${space.id}`}
                            >
                              {space.displayName}
                            </Link>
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
                      Showing {item.spaces.length} of {item.spaceCount}{" "}
                      {filteredRentals ? "matching " : ""}
                      rental units. Open the property for all rental units.
                    </p>
                  )}
                  <CoveragePreview preview={item.coverage} />
                </li>
              ),
            )}
          </ul>
          {params.has("cursor") && (
            <button onClick={() => cursor(paging.at(-1), paging.slice(0, -1))}>
              {paging.length ? "Previous page" : "First page"}
            </button>
          )}
          {result.data.nextCursor && (
            <button
              onClick={() => cursor(result.data?.nextCursor, [...paging, query.cursor ?? ""])}
            >
              Next page
            </button>
          )}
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
const sourceLinkLabels: Record<WorkKind, string> = {
  task: "View task",
  issue: "View maintenance issue",
  communication: "View conversation",
  concern: "View owner concern",
};
const workSourceKinds: Partial<Record<Schema["EntityTarget"]["entityType"], WorkKind>> = {
  task: "task",
  owner_concern: "concern",
  maintenance_issue: "issue",
  communication: "communication",
};
const workSections = new Set<SectionKind>(["tasks", "concerns", "maintenance", "communications"]);

function WorkSourceLink({ target, name }: { target: Schema["EntityTarget"]; name: string }) {
  const workKind = workSourceKinds[target.entityType];
  if (!workKind) return null;
  return (
    <Link
      to={workUrl(workKind, target.entityId)}
      id={`context-record-${target.entityType}-${target.entityId}`}
      data-restore-record-focus
    >
      {sourceLinkLabels[workKind]}
      <span className="ui-sr-only"> for {name}</span>
    </Link>
  );
}
function LeaseTenants({
  lease,
  showLink = true,
}: {
  lease: Schema["LeaseItem"];
  showLink?: boolean;
}) {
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
      {showLink && <Link to={`/leases/${lease.id}`}>View lease</Link>}
    </>
  );
}
function PropertyLeases({
  section,
  units,
  canStart: canManageProperty,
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
  function startDraft(unitId: string) {
    void navigate(`/leasing?workflow=lease.create&spaceId=${unitId}`, {
      state: { returnTo: location.pathname + location.search },
    });
  }
  const groups = new Map<
    string,
    {
      name: string;
      drafts?: RentalDrafts;
      priorLeaseId: string | null;
      canStart: boolean;
      leases: Schema["LeaseItem"][];
    }
  >(
    units.map((unit) => [
      unit.id,
      {
        name: unit.displayName,
        drafts: unit.status === "active" ? section.draftCandidates?.[unit.id] : undefined,
        priorLeaseId:
          unit.currentOccupancy.sourceId &&
          section.vacancyLeases?.[unit.currentOccupancy.sourceId] === "executed"
            ? unit.currentOccupancy.sourceId
            : null,
        canStart:
          canManageProperty &&
          unit.status === "active" &&
          !hasCurrentLeaseOccupancy(unit.currentOccupancy),
        leases: [],
      },
    ]),
  );
  for (const lease of section.items ?? []) {
    if (!groups.has(lease.spaceId)) {
      groups.set(lease.spaceId, {
        name: "Rental unit",
        drafts: undefined,
        priorLeaseId: null,
        canStart: false,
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
        {[...groups.entries()].map(([unitId, { name, canStart, drafts, priorLeaseId, leases }]) => (
          <section className="property-lease-group" key={unitId} aria-label={`Leases for ${name}`}>
            <header className="property-space-title-row">
              <h4>{name}</h4>
              {canStart && !drafts && section.draftCandidates && (
                <button type="button" disabled={!scope.canWrite} onClick={() => startDraft(unitId)}>
                  Start lease draft
                </button>
              )}
            </header>
            {drafts && (
              <PropertyLeaseDrafts
                drafts={drafts}
                canWrite={scope.canWrite && canManageProperty}
                propertyId={section.viewAll.subjectId}
                unitId={unitId}
                alternateAction={
                  canStart &&
                  scope.canWrite && (
                    <button type="button" onClick={() => startDraft(unitId)}>
                      Start another draft
                    </button>
                  )
                }
              />
            )}
            {priorLeaseId && (
              <p>
                Move-out is recorded.{" "}
                <Link to={`/leases/${priorLeaseId}#move-out`}>Review the prior lease</Link> and
                finish its ending before signing a new lease.
              </p>
            )}
            {!leases.length && <p>No matching leases on this page.</p>}
            <ul className="context-item-cards">
              {leases.map((lease) => (
                <li key={lease.id}>
                  <div className="property-lease-card-header">
                    <div className="property-lease-badges">
                      <span className="record-pill">{leaseStatusLabel(lease.status)}</span>
                      <span className="record-pill">{label(lease.leaseKind)}</span>
                    </div>
                    <Link to={`/leases/${lease.id}`}>View lease</Link>
                  </div>
                  <p>
                    Contract: {formatDate(lease.contractStartsOn)} through{" "}
                    {lease.contractEndsOn
                      ? formatDate(leaseLastCoveredOn(lease.contractEndsOn)!)
                      : "ongoing"}
                  </p>
                  {lease.actualMoveOutOn && <p>Move-out: {formatDate(lease.actualMoveOutOn)}</p>}
                  <LeaseTenants lease={lease} showLink={false} />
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

function ScheduledOwnership({ propertyId }: { propertyId: string }) {
  const { scope } = useWorkspace();
  const [open, setOpen] = useState(false);
  const timeline = useQuery({
    queryKey: scope.key("owner-scheduled-transfers", propertyId),
    enabled: open,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/properties/{property_id}", {
        signal,
        params: { path: { property_id: propertyId }, query: { includeOwnershipTimeline: true } },
      });
      if (!response.data) throw new ReadFailure(response.response.status, response.error);
      return response.data;
    },
  });
  const scheduled = (timeline.data?.ownershipTimeline ?? []).filter(
    (period) => period.startsOn > (timeline.data?.effectiveLocalDate ?? ""),
  );
  const dates = [...new Set(scheduled.map((period) => period.startsOn))].sort();
  return (
    <details onToggle={(event) => setOpen(event.currentTarget.open)}>
      <summary>Scheduled ownership changes</summary>
      {open &&
        (timeline.error ? (
          <ReadError error={timeline.error} restart={() => void timeline.refetch()} />
        ) : timeline.isPending ? (
          <p role="status">Loading scheduled changes…</p>
        ) : dates.length === 0 ? (
          <p>No scheduled changes.</p>
        ) : (
          <ul>
            {dates.map((date) => (
              <li key={date}>
                <strong>{formatDate(date)}</strong>
                <ul>
                  {scheduled
                    .filter((item) => item.startsOn === date)
                    .map((item) => (
                      <li key={item.id}>
                        {item.ownerKind === "local_operator" ? "You" : item.party?.displayName} ·{" "}
                        {ownershipShareLabel(item.sharePercent)}
                      </li>
                    ))}
                </ul>
                {scope.canWrite && timeline.data?.status === "active" && (
                  <div className="owners-heading-actions">
                    {(["reschedule", "cancel"] as const).map((action) => (
                      <Link
                        key={action}
                        className="button-link"
                        to={`/properties?${new URLSearchParams({
                          workflow: "portfolio.ownerships.replace",
                          target: propertyId,
                          scheduledFrom: date,
                          scheduleAction: action,
                        })}`}
                      >
                        {action === "cancel"
                          ? "Cancel scheduled ownership"
                          : "Reschedule ownership"}
                      </Link>
                    ))}
                  </div>
                )}
              </li>
            ))}
          </ul>
        ))}
    </details>
  );
}

function OwnerProperties({ section }: { section: Schema["PropertySection"] }) {
  const items = section.items ?? [];
  if (!items.length) return <p>No matching properties for this ownership status.</p>;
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
                    id={`owner-property-${item.id}`}
                    data-restore-record-focus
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
                  {item.status === "active" && (
                    <CommandLinks
                      keys={["portfolio.ownerships.replace"]}
                      target={item.id}
                      labels={{ "portfolio.ownerships.replace": "Change ownership" }}
                      title={`Ownership actions for ${item.displayName}`}
                      asButtons
                      collapsible={false}
                    />
                  )}
                </div>
              </header>
              {item.ownership && <OwnershipPeriodFacts period={item.ownership} />}
              {item.scheduledOwnership && (
                <div className="owner-property-scheduled">
                  <strong>Scheduled ownership</strong>
                  <OwnershipPeriodFacts period={item.scheduledOwnership} />
                </div>
              )}
              {!former && <ScheduledOwnership propertyId={item.id} />}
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
  currentPropertyOwners = false,
  propertyContext = false,
  unitNames,
  rentalUnits = [],
  canStartLeases = false,
  leaseScope = "all",
  timeZone,
}: {
  section: Section;
  currentPropertyOwners?: boolean;
  propertyContext?: boolean;
  unitNames?: Record<string, string>;
  rentalUnits?: RentalUnit[];
  canStartLeases?: boolean;
  leaseScope?: Scope;
  timeZone?: string;
}) {
  if (section.kind === "properties") {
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
  if (section.kind === "coverage") {
    const items = section.items ?? [];
    const needsReview = (item: Schema["CoverageResult"]) =>
      item.state === "needs_review" || item.state === "missing_required_information";
    const actionable = items.filter(needsReview);
    const completed = propertyContext ? [] : items.filter((item) => !needsReview(item));
    if (!actionable.length && !completed.length) return null;
    return (
      <>
        <p>
          {actionable.length} {actionable.length === 1 ? "item needs" : "items need"} review
          {(section.matchingTotal ?? 0) > (section.items?.length ?? 0) ? " on this page" : ""}
        </p>
        <ReviewCards
          items={actionable}
          unitNames={unitNames}
          disableNotApplicable
          showProperty={!propertyContext}
          propertyId={propertyContext ? section.viewAll.subjectId : undefined}
        />
        {!!completed.length && (
          <details>
            <summary>Show completed reviews</summary>
            <ReviewCards
              items={completed}
              unitNames={unitNames}
              disableNotApplicable
              showProperty
            />
          </details>
        )}
      </>
    );
  }
  if (section.kind === "money") {
    const { summary, viewAll } = section;
    if (!summary) return null;
    const { from_on: fromOn, through_on: throughOn } = summary.filters;
    const transactionFilters = new URLSearchParams({
      tab: "reporting",
      [propertyContext ? "propertyId" : "ownerId"]: viewAll.subjectId,
      fromOn,
      throughOn,
      ...(propertyContext ? { propertyState: "all" } : {}),
    });
    return (
      <div className="property-money-summary">
        <div className="property-money-summary-heading">
          <p className="property-money-period">
            {formatDate(fromOn)} through {formatDate(throughOn)}
            <span>{summary.currency_code} · Property-local business dates</span>
          </p>
          <Link
            id={`context-${viewAll.subjectId}-transactions`}
            data-restore-record-focus
            className="property-money-action"
            to={`/money?${transactionFilters}`}
          >
            View transactions
          </Link>
        </div>
        <dl className="property-money-metrics">
          {summary.metrics.map((metric) => (
            <div key={metric.metric}>
              <dt>
                {[
                  "rent_received",
                  "expenses_paid",
                  "expense_refunds_received",
                  "net_recorded_expenses",
                  "recorded_deposit_obligation",
                  "late_fees_received",
                  "operating_receipts",
                  "operating_receipts_less_net_expenses",
                ].includes(metric.metric) ? (
                  <Link
                    to={`/money?${new URLSearchParams({ tab: "reporting", [propertyContext ? "propertyId" : "ownerId"]: viewAll.subjectId, fromOn, throughOn, propertyState: "all", metric: metric.metric.replace(/_([a-z])/g, (_, letter: string) => letter.toUpperCase()) })}`}
                  >
                    {label(metric.metric)}
                  </Link>
                ) : (
                  label(metric.metric)
                )}
              </dt>
              <dd>{formatUsd(metric.amount)}</dd>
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
  const items = section.items ?? [];
  const ownerConversations = section.kind === "communications" && !propertyContext;
  const groups = ownerConversations
    ? [
        {
          title: "Current property activity",
          items: items.filter((item) => !("ownerOnly" in item && item.ownerOnly)),
        },
        {
          title: "Owner-only conversations",
          items: items.filter((item) => "ownerOnly" in item && item.ownerOnly),
        },
      ].filter((group) => group.items.length)
    : [{ title: "", items }];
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
      {groups.map((group) => (
        <Fragment key={group.title}>
          {group.title && <h4>{group.title}</h4>}
          <ul className="context-item-cards">
            {group.items.map((item, index) => (
              <li key={"id" in item ? item.id : index}>
                <header className="context-row-heading">
                  <h4>
                    {"title" in item && item.title}
                    {"summary" in item && item.summary}
                    {"subject" in item && item.subject}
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
                    {"occupancyStartsOn" in item && (
                      <Link to={`/leases/${item.id}`}>
                        {label(item.leaseKind)} lease · {formatDate(item.contractStartsOn)}
                        {item.contractEndsOn
                          ? ` – ${formatDate(leaseLastCoveredOn(item.contractEndsOn)!)}`
                          : " · Month-to-month"}
                      </Link>
                    )}
                  </h4>
                  <div className="record-badges">
                    {"status" in item && (
                      <span className="record-pill">
                        {"occupancyStartsOn" in item
                          ? leaseStatusLabel(item.status)
                          : label(item.status)}
                      </span>
                    )}
                    {"relationshipState" in item && (
                      <span className="record-pill">{label(item.relationshipState)}</span>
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
                {"occupancyStartsOn" in item && (
                  <>
                    <dl className="context-row-facts">
                      <div>
                        <dt>Lease type</dt>
                        <dd>{label(item.leaseKind)}</dd>
                      </div>
                      <div>
                        <dt>Occupancy from</dt>
                        <dd>{formatDate(item.occupancyStartsOn)}</dd>
                      </div>
                      <div>
                        <dt>Move-out</dt>
                        <dd>
                          {item.actualMoveOutOn ? formatDate(item.actualMoveOutOn) : "Not recorded"}
                        </dd>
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
                            {formatScheduledTime(
                              item.followUpAtUtc,
                              item.followUpTimezone || timeZone,
                            )}
                          </time>
                        </dd>
                      </div>
                    )}
                  </dl>
                )}
                {"concernType" in item && ["open", "in_progress"].includes(item.status) && (
                  <p>
                    <strong>Next step</strong> <ConcernNextStep value={item} />
                  </p>
                )}
                {"target" in item && !("leaseKind" in item) && !("ownerKind" in item) && (
                  <WorkSourceLink
                    target={item.target}
                    name={
                      "title" in item ? item.title : "summary" in item ? item.summary : item.subject
                    }
                  />
                )}
              </li>
            ))}
          </ul>
        </Fragment>
      ))}
    </>
  );
}
function OverviewSection({
  initial,
  kind,
  id,
  query,
  sourceRevision,
  unitNames,
  canManageProperty = false,
  ownerArchived = false,
  ownerCanRecordConcern = true,
  rentalUnits,
  timeZone,
}: {
  initial: Section;
  kind: Kind;
  id: string;
  query: ContextQuery;
  sourceRevision?: string;
  unitNames?: Record<string, string>;
  canManageProperty?: boolean;
  ownerArchived?: boolean;
  ownerCanRecordConcern?: boolean;
  rentalUnits?: RentalUnit[];
  timeZone?: string;
}) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const resetKey = `${JSON.stringify(query)}:${sourceRevision ?? ""}`;
  const [pageState, setPageState] = useState<{ key: string; cursor?: string } | null>(null);
  const cursorKey = workSections.has(initial.kind) ? `${initial.kind}Cursor` : undefined;
  const savedCursor = cursorKey ? params.get(cursorKey) : null;
  const page = savedCursor
    ? { cursor: savedCursor }
    : pageState && pageState.key === resetKey
      ? { cursor: pageState.cursor }
      : null;
  const setPage = (next: { cursor?: string } | null) => {
    if (cursorKey && (savedCursor || next?.cursor)) {
      const updated = new URLSearchParams(params);
      if (next?.cursor) updated.set(cursorKey, next.cursor);
      else updated.delete(cursorKey);
      setParams(updated, {
        state: location.state as unknown,
        replace: true,
        preventScrollReset: true,
      });
    }
    setPageState(next ? { key: resetKey, cursor: next.cursor } : null);
  };
  const heading =
    initial.kind === "coverage"
      ? "Information review"
      : kind === "property" && initial.kind === "relationships"
        ? "Owners"
        : initial.kind === "concerns"
          ? "Owner concerns"
          : label(initial.kind);
  const result = useQuery({
    queryKey: scope.key("overview-section", kind, id, query, initial.kind, page),
    enabled: page !== null,
    queryFn: ({ signal }) =>
      readOverview(kind, id, { ...query, section: initial.kind, cursor: page?.cursor }, signal),
  });
  const pagedSection = result.data?.sections[initial.kind];
  const section =
    page === null ? initial : pagedSection?.kind === initial.kind ? pagedSection : undefined;
  const showHeading = !(
    (kind === "property" &&
      ["coverage", "leases", "money", "maintenance", "communications"].includes(initial.kind)) ||
    (kind === "owner" && ["money", "maintenance", "communications"].includes(initial.kind))
  );
  return (
    <section id={initial.kind} aria-label={`${heading} section`} className="context-section">
      {initial.kind === "money" && (
        <>
          {kind === "owner" && (
            <div className="owners-heading-actions">
              <Link
                className="button-link"
                to={`/money?${new URLSearchParams({ tab: "reports", ownerId: id, ...(query.fromOn ? { receivedFrom: query.fromOn } : {}), ...(query.throughOn ? { receivedTo: query.throughOn } : {}) })}`}
              >
                View owner rent reports
              </Link>
            </div>
          )}
          <MoneyPeriodFilter query={query} />
        </>
      )}
      {initial.kind === "communications" && (
        <div className="owners-heading-actions">
          {scope.canWrite && !ownerArchived && (
            <Link
              className="button-link"
              to={
                kind === "property"
                  ? `/conversations?workflow=communication.create&entityType=property&entityId=${id}`
                  : `/conversations?workflow=communication.create&entityType=party&entityId=${id}&participantId=${id}`
              }
            >
              Record conversation
            </Link>
          )}
          <Link
            className="button-link"
            to={
              kind === "property"
                ? `/conversations?entityType=property&entityId=${id}`
                : `/conversations?entityType=party&entityId=${id}`
            }
          >
            Filter in Conversations
          </Link>
        </div>
      )}
      {result.error ? (
        <>
          {showHeading && <h3>{heading}</h3>}
          <ReadError
            error={result.error}
            message={kind === "property" ? `${heading} could not load.` : undefined}
            restart={() => {
              if (
                result.error instanceof ReadFailure &&
                result.error.status === 409 &&
                page?.cursor
              )
                setPage(null);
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
              ) : section.kind === "concerns" ? (
                <div className="owners-heading-actions">
                  {scope.canWrite && ownerCanRecordConcern && (
                    <Link
                      className="concern-create-link"
                      to={`/maintenance?workflow=owner_concern.create&${kind === "owner" ? "ownerId" : "propertyId"}=${id}`}
                    >
                      Record concern
                    </Link>
                  )}
                  <Link
                    to={`/maintenance?tab=concerns&${kind === "owner" ? "ownerId" : "propertyId"}=${id}`}
                  >
                    {kind === "owner" ? "View owner concerns" : "View property concerns"}
                  </Link>
                </div>
              ) : kind === "owner" &&
                section.kind === "tasks" &&
                scope.canWrite &&
                !ownerArchived ? (
                <div className="owners-heading-actions">
                  <Link
                    className="button-link"
                    to={`/tasks?workflow=task.create&relatedEntityType=party&relatedEntityId=${id}`}
                  >
                    Add task
                  </Link>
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
                    recovery:
                      section.reasonCode !== "money_period_required" ? (
                        <button
                          onClick={() => {
                            if (page === null || page.cursor) setPage({});
                            else void result.refetch();
                          }}
                        >
                          Retry section
                        </button>
                      ) : undefined,
                  }
                : {
                    kind: result.isFetching ? "refreshing" : "success",
                    message: "Refreshing section…",
                    asOf: section.asOf,
                  }
            }
          >
            {kind === "property" && section.kind === "maintenance" ? (
              <>
                <PropertyMaintenanceBanner
                  propertyId={id}
                  canManage={scope.canWrite && canManageProperty}
                />
                <PropertyMaintenanceIssues propertyId={id} />
              </>
            ) : (
              <SectionContents
                section={section}
                currentPropertyOwners={kind === "property" && query.relationshipScope === "current"}
                propertyContext={kind === "property"}
                unitNames={unitNames}
                rentalUnits={rentalUnits}
                canStartLeases={canManageProperty}
                leaseScope={query.relationshipScope}
                timeZone={timeZone}
              />
            )}
          </AsyncRegion>
          {kind === "property" && section.kind === "relationships" && canManageProperty && (
            <ScheduledOwnership propertyId={id} />
          )}
          {!(kind === "property" && section.kind === "maintenance") &&
            "nextCursor" in section &&
            section.nextCursor && (
              <button onClick={() => setPage({ cursor: section.nextCursor ?? undefined })}>
                Next {heading.toLowerCase()}
              </button>
            )}
          {!(kind === "property" && section.kind === "maintenance") && page?.cursor && (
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
function RelationshipCheckboxes({
  value,
  ariaLabel = "Include owners",
}: {
  value: Scope;
  ariaLabel?: string;
}) {
  const [params, setParams] = useSearchParams();
  const navigationState: unknown = useLocation().state;
  return (
    <div className="relationship-filter" role="group" aria-label={ariaLabel}>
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
              for (const section of workSections) next.delete(`${section}Cursor`);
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
  const invalidUrlOrder =
    Boolean(query.fromOn) && Boolean(query.throughOn) && query.fromOn! > query.throughOn!;
  const alertMessage =
    error || (invalidUrlOrder ? "Money from must be on or before Money through." : "");
  return (
    <DynamicFilterForm
      className="read-filters money-period-filter"
      aria-label="Money period"
      onChange={(event) => {
        const values = new FormData(event.currentTarget);
        const from = values.get("fromOn");
        const through = values.get("throughOn");
        if (
          typeof from === "string" &&
          typeof through === "string" &&
          from &&
          through &&
          from > through
        ) {
          setError("Money from must be on or before Money through.");
        } else {
          setError("");
        }
      }}
      onSubmit={(event) => {
        event.preventDefault();
        const values = new FormData(event.currentTarget);
        const from = values.get("fromOn");
        const through = values.get("throughOn");
        if (
          typeof from !== "string" ||
          typeof through !== "string" ||
          !from ||
          !through ||
          from > through
        ) {
          setError("Money from must be on or before Money through.");
          return;
        }
        setError("");
        const next = new URLSearchParams(params);
        next.set("fromOn", from);
        next.set("throughOn", through);
        next.delete("cursor");
        for (const section of workSections) next.delete(`${section}Cursor`);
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

      {alertMessage && <p role="alert">{alertMessage}</p>}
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
  const navigationState: unknown = useLocation().state;
  const ownerOverview = kind === "owner" && tab === "overview";
  const ownerProperties = kind === "owner" && tab === "properties";
  const propertyLeases = kind === "property" && tab === "leases";
  const relationshipScope =
    kind === "owner" && !ownerProperties
      ? "current"
      : choice(
          params.get(propertyLeases ? "leaseScope" : "relationshipScope"),
          ownerProperties
            ? (["current", "former", "scheduled", "all"] as const)
            : (["current", "former", "all"] as const),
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
  const tabSections: Partial<Record<string, SectionKind>> = {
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
        <div className="read-filters">
          <DynamicFilterForm
            onSubmit={(event) => {
              event.preventDefault();
              const next = new URLSearchParams(params);
              const scopeValue = new FormData(event.currentTarget).get("relationshipScope");
              if (typeof scopeValue !== "string") return;
              next.set("relationshipScope", scopeValue);
              next.delete("cursor");
              setParams(next, { state: navigationState, preventScrollReset: true, replace: true });
            }}
          >
            <Select
              name="relationshipScope"
              value={relationshipScope}
              options={["current", "former", "scheduled", "all"]}
            />
          </DynamicFilterForm>
        </div>
      )}
      {result.error ? (
        <ReadError
          error={result.error}
          message={kind === "property" ? "Property activity could not load." : undefined}
          restart={() => {
            void result.refetch();
          }}
        />
      ) : result.data ? (
        <>
          {result.isFetching && (
            <span className="context-refresh-status" role="status">
              Refreshing…
            </span>
          )}
          {kind === "property" && tab === "leases" && <InspectionWork key={id} propertyId={id} />}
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
                      {firstSpace.attentionReasons.length > 0 && (
                        <Link to={`/properties/${id}/units`}>
                          Update occupancy &amp; availability
                        </Link>
                      )}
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
                        <div className="record-badges">
                          <span className="record-pill" data-attention="true">
                            Needs review
                          </span>
                          <Link to={`/properties/${id}/units`}>
                            Update occupancy &amp; availability
                          </Link>
                        </div>
                      )}
                    </>
                  )}
                </>
              ) : property.error ? (
                <ReadError
                  error={property.error}
                  message="Property status could not load."
                  restart={() => void property.refetch()}
                />
              ) : (
                <p role="status">Loading property status…</p>
              )}
            </div>
          )}
          {kind === "property" && tab === "overview" && property.data && (
            <section className="property-details-panel" aria-label="Property information">
              <div className="property-setup-actions" data-status={property.data.status}>
                <CommandLinks
                  target={id}
                  keys={
                    property.data.status === "archived"
                      ? ["portfolio.property.restore"]
                      : ["portfolio.property.patch", "portfolio.property.archive"]
                  }
                  title="Property actions"
                  labels={{
                    "portfolio.property.patch": "Edit property",
                  }}
                  collapsible={false}
                  asButtons
                />
                {property.data.status === "active" && scope.canWrite && (
                  <>
                    <Link
                      className="button-link"
                      to={`/money?workflow=finance.expense.create&propertyId=${id}`}
                    >
                      Record expense
                    </Link>
                    <Link
                      className="button-link"
                      to={`/tasks?workflow=task.create&relatedEntityType=property&relatedEntityId=${id}`}
                    >
                      Add task
                    </Link>
                  </>
                )}
              </div>
              <dl className="ui-facts">
                <div>
                  <dt>Property type</dt>
                  <dd>{statusLabel(property.data.propertyType)}</dd>
                </div>
                <div>
                  <dt>Inventory layout</dt>
                  <dd>{statusLabel(property.data.inventoryLayout)}</dd>
                </div>
                <div>
                  <dt>Time zone</dt>
                  <dd>{property.data.timeZone}</dd>
                </div>
                <div>
                  <dt>Status</dt>
                  <dd>{statusLabel(property.data.status)}</dd>
                </div>
              </dl>
              {property.data.notes && (
                <p className="property-details-notes">{property.data.notes}</p>
              )}
              <History
                kind="property"
                id={id}
                snapshotFields={[
                  "displayName",
                  "addressLine1",
                  "city",
                  "region",
                  "status",
                  "notes",
                ]}
              />
            </section>
          )}
          {Object.values(result.data.sections)
            .filter((item): item is Section => {
              if (item.kind === "spaces") return false;
              if (tab !== "overview") return item.kind === section;
              const overviewSections =
                kind === "property" ? propertyOverviewSections : ownerOverviewSections;
              if (!overviewSections.has(item.kind)) return false;
              if (
                kind === "property" &&
                item.kind === "coverage" &&
                item.availability === "available" &&
                !item.nextCursor &&
                !(item.items ?? []).some(
                  (entry) =>
                    entry.state === "needs_review" ||
                    entry.state === "missing_required_information",
                )
              ) {
                return false;
              }
              return true;
            })
            .sort((a, b) =>
              kind === "property"
                ? Number(b.kind === "coverage") - Number(a.kind === "coverage")
                : 0,
            )
            .map((item) => (
              <OverviewSection
                key={`${kind}:${id}:${item.kind}`}
                initial={item}
                kind={kind}
                id={id}
                query={query}
                sourceRevision={result.data?.sourceRevision}
                unitNames={unitNames}
                rentalUnits={property.data?.spaces}
                timeZone={property.data?.timeZone}
                canManageProperty={kind === "property" && property.data?.status === "active"}
                ownerArchived={
                  result.data?.subject.kind === "owner" && result.data.subject.archived
                }
                ownerCanRecordConcern={
                  kind === "property"
                    ? property.data?.status === "active" &&
                      property.data.ownerships.some(
                        (ownership) =>
                          ownership.ownerKind === "client_owner" &&
                          !!ownership.party &&
                          !ownership.party.archivedAt,
                      )
                    : result.data?.subject.kind === "owner" &&
                      !result.data.subject.archived &&
                      result.data.subject.hasActiveProperty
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
