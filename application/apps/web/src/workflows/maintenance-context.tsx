import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { useId, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import { api } from "@epm/contracts";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { filterError } from "../shared/dynamic-filter-form";
import { readResult } from "./reads";
import { InstantFilter } from "../shared/instant-filter";

export function MaintenanceContext({
  formKey,
  values,
  source,
}: {
  formKey: string;
  values: Record<string, unknown>;
  source: Record<string, unknown>;
}) {
  const { scope } = useWorkspace();
  const propertyId = scalar(source.propertyId ?? values.propertyId, "");
  const property = useQuery({
    queryKey: scope.key("maintenance-property-clock", propertyId),
    enabled: !!propertyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  if (formKey === "maintenance.issue.create")
    return property.data || property.error ? (
      <div className="maintenance-create-note" role="note" aria-label="Property context">
        {property.data && (
          <p>
            {property.data.displayName} · {property.data.timeZone}
          </p>
        )}
        {property.error && (
          <p role="alert">
            Property details are unavailable. Check your property selection before saving.
          </p>
        )}
      </div>
    ) : null;
  return property.data ? <p className="record-detail-note">{property.data.displayName}</p> : null;
}

export function MaintenanceFilters({
  resetKey = 0,
  onClear,
  onRemoveFilter,
  propertyControl,
}: {
  resetKey?: number;
  onClear?: () => void;
  onRemoveFilter?: (key: string) => void;
  propertyControl?: ReactNode;
}) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const [moreOpened, setMoreOpened] = useState(false);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const reporterSelectRef = useRef<HTMLSelectElement>(null);
  const propertyId = params.get("propertyId") ?? "";
  const selectedReporterPartyId = params.get("reporterPartyId") ?? "";
  const reporterParties = useInfiniteQuery({
    queryKey: scope.key("maintenance-filter-reporter-parties"),
    enabled: moreOpened || Boolean(selectedReporterPartyId),
    retry: false,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { limit: 50, includeArchived: true, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const reporterOptions = reporterParties.data?.pages.flatMap((page) => page.items) ?? [];
  const hasSelectedReporter = reporterOptions.some((item) => item.id === selectedReporterPartyId);
  useLayoutEffect(() => {
    if (reporterSelectRef.current) reporterSelectRef.current.value = selectedReporterPartyId;
  }, [selectedReporterPartyId, hasSelectedReporter, reporterOptions.length]);
  const selectedProperty = useQuery({
    queryKey: scope.key("maintenance-filter-property-spaces", propertyId),
    enabled: !!propertyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  const spaces = selectedProperty.data?.spaces ?? [];
  const hasActiveFilters = [
    "search",
    "sortBy",
    "propertyId",
    "status",
    "category",
    "priority",
    "spaceId",
    "reporterPartyId",
    "reporterRole",
    "reporterSubjectKind",
    "hasEvidence",
    "hasLinkedExpense",
    "hasActiveTask",
    "reportedFrom",
    "reportedTo",
    "appointmentFrom",
    "appointmentTo",
  ].some((key) => Boolean(params.get(key)));
  const handleClear = () => {
    if (searchInputRef.current) searchInputRef.current.value = "";
    onClear?.();
  };
  const issueChips: { key: string; label: string }[] = [];
  if (propertyId) issueChips.push({ key: "propertyId", label: "Property" });
  const sortBy = params.get("sortBy");
  if (sortBy && sortBy !== "priority")
    issueChips.push({ key: "sortBy", label: `Sort: ${filterLabel(sortBy)}` });
  const spaceIdParam = params.get("spaceId");
  if (spaceIdParam) {
    const matchedSpace = spaces.find((item) => item.id === spaceIdParam)?.displayName;
    issueChips.push({
      key: "spaceId",
      label: matchedSpace ? `Rental: ${matchedSpace}` : "Rental",
    });
  }
  const category = params.get("category");
  if (category) issueChips.push({ key: "category", label: `Category: ${filterLabel(category)}` });
  const priority = params.get("priority");
  if (priority) issueChips.push({ key: "priority", label: `Priority: ${filterLabel(priority)}` });
  const reporterRole = params.get("reporterRole");
  if (reporterRole)
    issueChips.push({ key: "reporterRole", label: `Reporter: ${filterLabel(reporterRole)}` });
  const reporterSubjectKind = params.get("reporterSubjectKind");
  if (reporterSubjectKind)
    issueChips.push({
      key: "reporterSubjectKind",
      label: reporterSubjectKind === "local_operator" ? "Reported by: You" : "Reported by: Contact",
    });
  if (selectedReporterPartyId)
    issueChips.push({ key: "reporterPartyId", label: "Reporter contact" });
  if (params.get("hasEvidence"))
    issueChips.push({
      key: "hasEvidence",
      label: params.get("hasEvidence") === "true" ? "Has evidence" : "No evidence",
    });
  if (params.get("hasLinkedExpense"))
    issueChips.push({
      key: "hasLinkedExpense",
      label: params.get("hasLinkedExpense") === "true" ? "Has expense" : "No expense",
    });
  if (params.get("hasActiveTask"))
    issueChips.push({
      key: "hasActiveTask",
      label: params.get("hasActiveTask") === "true" ? "Has task" : "No task",
    });
  if (params.get("reportedFrom")) issueChips.push({ key: "reportedFrom", label: "Recorded from" });
  if (params.get("reportedTo")) issueChips.push({ key: "reportedTo", label: "Recorded through" });
  if (params.get("appointmentFrom"))
    issueChips.push({ key: "appointmentFrom", label: "Appointment from" });
  if (params.get("appointmentTo"))
    issueChips.push({ key: "appointmentTo", label: "Appointment through" });

  return (
    <>
      <FilterBarSheet
        title="Maintenance filters"
        activeCount={issueChips.length}
        onBeforeClose={filterError}
        onClear={handleClear}
        showClear={hasActiveFilters}
        primarySlot={
          <label>
            Search
            <input
              ref={searchInputRef}
              type="search"
              enterKeyHint="search"
              name="search"
              maxLength={200}
              placeholder="Summary, description, reporter…"
              defaultValue={params.get("search") ?? ""}
            />
          </label>
        }
        activeChips={
          issueChips.length > 0 && onRemoveFilter ? (
            <>
              {issueChips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => onRemoveFilter(chip.key)}
                />
              ))}
            </>
          ) : undefined
        }
      >
        <div className="ui-filter-reset-group" key={resetKey}>
          {propertyControl}
          <label>
            Sort by
            <select name="sortBy" defaultValue={params.get("sortBy") ?? "priority"}>
              <option value="priority">Priority (default)</option>
              <option value="reported_newest">Newest reported</option>
              <option value="reported_oldest">Oldest reported</option>
              <option value="updated_newest">Recently updated</option>
            </select>
          </label>
          {propertyId && spaces.length > 0 && (
            <label>
              Rental
              <select key={propertyId} name="spaceId" defaultValue={params.get("spaceId") ?? ""}>
                <option value="">All rentals</option>
                {spaces.map((space) => (
                  <option key={space.id} value={space.id}>
                    {space.displayName}
                    {space.status === "archived" ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </label>
          )}
          <label>
            Issue category
            <select name="category" defaultValue={params.get("category") ?? ""}>
              <option value="">Any</option>
              {[
                "plumbing",
                "electrical",
                "heating_cooling",
                "appliance",
                "structural",
                "safety_security",
                "pest",
                "exterior_grounds",
                "cleaning",
                "other",
              ].map((value) => (
                <option key={value} value={value}>
                  {filterLabel(value)}
                </option>
              ))}
            </select>
          </label>
          <label>
            Issue priority
            <select name="priority" defaultValue={params.get("priority") ?? ""}>
              <option value="">Any</option>
              {["low", "normal", "high", "urgent"].map((value) => (
                <option key={value} value={value}>
                  {filterLabel(value)}
                </option>
              ))}
            </select>
          </label>
          {(!propertyId || spaces.length === 0) && (
            <input type="hidden" name="spaceId" value={params.get("spaceId") ?? ""} />
          )}
          {!propertyId && params.has("spaceId") && (
            <p className="maintenance-date-hint">
              Limited to the selected home, unit or suite. Use Clear filters to see other issues.
            </p>
          )}
          <details
            className="maintenance-more-filters"
            onToggle={(event) => {
              if (event.currentTarget.open) setMoreOpened(true);
            }}
          >
            <summary>More filters</summary>
            <div className="maintenance-filter-details">
              <label>
                Reporter role
                <select name="reporterRole" defaultValue={params.get("reporterRole") ?? ""}>
                  <option value="">Any</option>
                  {["owner", "tenant", "manager", "staff"].map((role) => (
                    <option key={role} value={role}>
                      {filterLabel(role)}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Reported by
                <select
                  name="reporterSubjectKind"
                  defaultValue={params.get("reporterSubjectKind") ?? ""}
                >
                  <option value="">Any</option>
                  <option value="party">Named contact</option>
                  <option value="local_operator">You</option>
                </select>
              </label>
              <div>
                <label>
                  Reporter contact
                  <select
                    ref={reporterSelectRef}
                    name="reporterPartyId"
                    aria-busy={reporterParties.isFetching}
                    defaultValue={selectedReporterPartyId}
                  >
                    <option value="">Any contact</option>
                    {selectedReporterPartyId &&
                      !reporterOptions.some((item) => item.id === selectedReporterPartyId) && (
                        <option value={selectedReporterPartyId}>Selected contact</option>
                      )}
                    {reporterOptions.map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.displayName}
                        {item.archivedAt ? " · Archived" : ""}
                      </option>
                    ))}
                  </select>
                </label>
                {reporterParties.hasNextPage && (
                  <button
                    type="button"
                    disabled={reporterParties.isFetchingNextPage}
                    onClick={() => void reporterParties.fetchNextPage()}
                  >
                    Load more contacts
                  </button>
                )}
                {reporterParties.isError && (
                  <p role="alert">
                    {reporterParties.isFetchNextPageError
                      ? "Some reporter contacts could not be loaded."
                      : "Reporter contacts are unavailable."}{" "}
                    <button
                      type="button"
                      onClick={() =>
                        void (reporterParties.isFetchNextPageError
                          ? reporterParties.fetchNextPage()
                          : reporterParties.refetch())
                      }
                    >
                      Retry loading contacts
                    </button>
                  </p>
                )}
              </div>
              {[
                ["hasEvidence", "Has photos or documents"],
                ["hasLinkedExpense", "Has linked expense"],
                ["hasActiveTask", "Has active task"],
              ].map(([key, title]) => (
                <label key={key}>
                  {title}
                  <select name={key} defaultValue={params.get(key) ?? ""}>
                    <option value="">Any</option>
                    <option value="true">Yes</option>
                    <option value="false">No</option>
                  </select>
                </label>
              ))}
              {[
                ["reportedFrom", "Recorded from"],
                ["reportedTo", "Recorded through"],
                ["appointmentFrom", "Appointment from"],
                ["appointmentTo", "Appointment through"],
              ].map(([key, title]) => (
                <InstantFilter key={key} name={key} label={title} value={params.get(key) ?? ""} />
              ))}
            </div>
          </details>
        </div>
      </FilterBarSheet>
      {hasActiveFilters && (
        <button className="maintenance-clear-filters ui-filter-inline-clear" type="reset">
          Clear filters
        </button>
      )}
    </>
  );
}

function filterLabel(value: string) {
  return value.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase());
}

export function MaintenancePropertyFilter() {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const selected = params.get("propertyId") ?? "";
  const id = useId();
  const property = useQuery({
    queryKey: scope.key("maintenance-filter-property", selected),
    enabled: !!selected,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: selected } },
        }),
      ),
  });
  const results = useInfiniteQuery({
    queryKey: scope.key("maintenance-filter-properties"),
    staleTime: 30_000,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "all", limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const selectRef = useRef<HTMLSelectElement>(null);
  const choices = results.data?.pages.flatMap((page) => page.items) ?? [];
  const hasSelectedChoice = choices.some((item) => item.id === selected);
  useLayoutEffect(() => {
    if (selectRef.current) selectRef.current.value = selected;
  }, [selected, hasSelectedChoice, choices.length]);
  return (
    <div className="maintenance-property-filter">
      <label htmlFor={id}>Property</label>
      <select
        ref={selectRef}
        id={id}
        name="propertyId"
        defaultValue={selected}
        aria-busy={results.isFetching}
      >
        <option value="">All properties</option>
        {selected && !hasSelectedChoice && (
          <option value={selected}>{property.data?.displayName ?? "Selected property"}</option>
        )}
        {choices.map((item) => (
          <option key={item.id} value={item.id}>
            {item.displayName}
            {item.status === "archived" ? " · Archived" : ""}
          </option>
        ))}
      </select>
      {results.isPending && <p role="status">Loading properties…</p>}
      {results.error && (
        <p role="alert">
          Properties unavailable.{" "}
          <button type="button" onClick={() => void results.refetch()}>
            Retry properties
          </button>
        </p>
      )}
      {results.hasNextPage && (
        <button
          type="button"
          disabled={results.isFetching}
          onClick={() => void results.fetchNextPage()}
        >
          Load more properties
        </button>
      )}
      {selected && property.isError && <span role="alert">Selected property is unavailable.</span>}
    </div>
  );
}

export const ALL_ISSUE_STATUSES = ["open", "in_progress", "resolved", "cancelled"] as const;
export type IssueStatus = (typeof ALL_ISSUE_STATUSES)[number];

const ISSUE_STATUS_LABELS: Record<IssueStatus, string> = {
  open: "Open",
  in_progress: "In progress",
  resolved: "Resolved",
  cancelled: "Cancelled",
};

export function parseIssueStatuses(raw: string | null | undefined): IssueStatus[] {
  if (!raw) return [...ALL_ISSUE_STATUSES];
  const parsed = raw
    .split(",")
    .map((item) => item.trim())
    .filter((item): item is IssueStatus =>
      (ALL_ISSUE_STATUSES as readonly string[]).includes(item),
    );
  return parsed.length ? [...new Set(parsed)] : [...ALL_ISSUE_STATUSES];
}

export function serializeIssueStatuses(selected: readonly IssueStatus[]): string {
  if (selected.length === 0 || selected.length === ALL_ISSUE_STATUSES.length) return "";
  return ALL_ISSUE_STATUSES.filter((status) => selected.includes(status)).join(",");
}

export function IssueStatusCheckboxes({
  selected,
  onChange,
}: {
  selected: readonly IssueStatus[];
  onChange: (next: IssueStatus[]) => void;
}) {
  return (
    <div className="relationship-filter" role="group" aria-label="Issue status">
      {ALL_ISSUE_STATUSES.map((status) => {
        const checked = selected.includes(status);
        return (
          <label key={status}>
            <input
              type="checkbox"
              checked={checked}
              disabled={checked && selected.length === 1}
              onChange={(event) => {
                const next = event.target.checked
                  ? ALL_ISSUE_STATUSES.filter((item) => item === status || selected.includes(item))
                  : selected.filter((item) => item !== status);
                onChange(next.length ? next : [status]);
              }}
            />{" "}
            {ISSUE_STATUS_LABELS[status]}
          </label>
        );
      })}
    </div>
  );
}
