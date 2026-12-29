import { useEffect, useId, useLayoutEffect, useRef, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { MaintenancePropertyFilter } from "./maintenance-context";
import { readResult } from "./reads";

function NameFilter({
  name,
  label,
  group,
  selected,
}: {
  name: string;
  label: string;
  group: "owners" | "tenants";
  selected: string;
}) {
  const { scope } = useWorkspace();
  const inputId = useId();
  const [choice, setChoice] = useState({ id: selected, label: "" });
  const [prevSelected, setPrevSelected] = useState(selected);
  const [text, setText] = useState("");
  const [search, setSearch] = useState("");
  const [looking, setLooking] = useState(false);
  if (prevSelected !== selected) {
    setPrevSelected(selected);
    if (choice.id !== selected) {
      setChoice({ id: selected, label: "" });
      setText("");
      setLooking(false);
    }
  }
  useEffect(() => {
    const timer = setTimeout(() => setSearch(text.trim()), 250);
    return () => clearTimeout(timer);
  }, [text]);
  const current = useQuery({
    queryKey: scope.key("concern-filter-name", group, selected),
    enabled: !!selected,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: selected } },
        }),
      ),
  });
  const results = useQuery({
    queryKey: scope.key("concern-filter-search", group, search),
    enabled: looking && search.length >= 2 && search === text.trim(),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/search", {
          signal,
          params: { query: { q: search, group, includeArchived: true, limit: 10 } },
        }),
      ),
  });
  return (
    <div className="maintenance-property-filter">
      <label htmlFor={inputId}>{label}</label>
      <input type="hidden" name={name} value={choice.id} />
      <input
        id={inputId}
        type="search"
        enterKeyHint="search"
        maxLength={240}
        autoComplete="off"
        placeholder={`Find ${label.toLowerCase()} by name`}
        value={looking ? text : choice.label || (choice.id ? current.data?.displayName : "") || ""}
        onChange={(event) => {
          event.stopPropagation();
          setText(event.target.value);
          setLooking(!!event.target.value.trim());
          if (!event.target.value.trim() && choice.id) {
            const form = event.currentTarget.form;
            setChoice({ id: "", label: "" });
            requestAnimationFrame(() => form?.requestSubmit());
          }
        }}
      />
      {current.error && (
        <p role="alert">
          Selected {label.toLowerCase()} details are unavailable.{" "}
          <button type="button" onClick={() => void current.refetch()}>
            Retry name
          </button>
        </p>
      )}
      {looking && (
        <div className="maintenance-property-results">
          {text.trim().length < 2 && <p>Enter at least 2 characters.</p>}
          {results.isFetching && <p role="status">Searching…</p>}
          {results.error && (
            <p role="alert">
              Search unavailable.{" "}
              <button type="button" onClick={() => void results.refetch()}>
                Retry search
              </button>
            </p>
          )}
          {search === text.trim() && search.length >= 2 && results.data && (
            <>
              {results.data.groups[group]?.availability === "unavailable" ? (
                <p role="alert">
                  Search unavailable.{" "}
                  <button type="button" onClick={() => void results.refetch()}>
                    Retry search
                  </button>
                </p>
              ) : (
                <>
                  {results.data.groups[group]?.items?.map((item) => (
                    <button
                      key={item.sourceId}
                      type="button"
                      onClick={(event) => {
                        const form = event.currentTarget.form;
                        setChoice({ id: item.sourceId, label: item.label });
                        setLooking(false);
                        requestAnimationFrame(() => form?.requestSubmit());
                      }}
                    >
                      {item.label}
                      {item.archived ? " · Archived" : ""}
                    </button>
                  ))}
                  {!results.data.groups[group]?.items?.length && <p>No matching names.</p>}
                  {!!results.data.groups[group]?.nextCursor && (
                    <p>Showing 10 matches. Refine the name to narrow the results.</p>
                  )}
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

export function ConcernFilters() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const [resetCount, setResetCount] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);
  const suiteSelectRef = useRef<HTMLSelectElement>(null);
  const leaseSelectRef = useRef<HTMLSelectElement>(null);
  const propertyId = params.get("propertyId") ?? "";
  const ownerId = params.get("ownerId") ?? "";
  const spaceId = params.get("spaceId") ?? "";
  const leaseId = params.get("leaseId") ?? "";
  const type = params.get("concernType") ?? "";
  const [leasePage, setLeasePage] = useState<{ key: string; cursor?: string }>({ key: "" });
  const contextKey = `${propertyId}:${ownerId}:${spaceId}`;
  const cursor = leasePage.key === contextKey ? leasePage.cursor : undefined;
  const property = useQuery({
    queryKey: scope.key("concern-filter-property", propertyId),
    enabled: !!propertyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  const showSuite = property.data?.propertyType === "office";
  const showLease = type === "lease" || type === "tenant";
  const membership = useQuery({
    queryKey: scope.key("concern-filter-owner-property", ownerId, propertyId),
    enabled: showLease && !!ownerId && !!propertyId,
    queryFn: async ({ signal }) => {
      const result = readResult(
        await api.GET("/api/operator/owners/{subject_id}/overview", {
          signal,
          params: {
            path: { subject_id: ownerId },
            query: {
              section: "relationships",
              relationshipScope: "all",
              relationshipPropertyId: propertyId,
              sectionLimit: 1,
            },
          },
        }),
      );
      const section = result.sections.relationships;
      if (section?.kind !== "relationships" || section.availability !== "available")
        throw new Error("Ownership information unavailable.");
      return !!section.items?.length;
    },
    retry: false,
  });
  const leases = useQuery({
    queryKey: scope.key("concern-filter-leases", propertyId, spaceId, cursor),
    retry: false,
    enabled: showLease && !!propertyId && (!ownerId || membership.data === true),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: { query: { propertyId, spaceId: spaceId || undefined, limit: 25, cursor } },
        }),
      ),
  });
  const periods =
    !ownerId || membership.data === true
      ? (leases.data?.items ?? []).filter((item) =>
          ["executed", "ended", "terminated"].includes(item.status),
        )
      : [];
  const spaceCount = property.data?.spaces.length ?? 0;
  useLayoutEffect(() => {
    if (suiteSelectRef.current) suiteSelectRef.current.value = spaceId;
  }, [spaceId, propertyId, spaceCount]);
  useLayoutEffect(() => {
    if (leaseSelectRef.current) leaseSelectRef.current.value = leaseId;
  }, [leaseId, propertyId, spaceId, periods.length]);
  const selectedLease = useQuery({
    queryKey: scope.key("concern-filter-selected-lease", leaseId),
    enabled: showLease && !!leaseId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const participantIds = [
    ...new Set(selectedLease.data?.participants.map((item) => item.tenantPartyId) ?? []),
  ];
  const participants = useQuery({
    queryKey: scope.key("concern-filter-lease-participants", participantIds),
    enabled: participantIds.length > 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/names", {
          signal,
          params: { query: { ids: participantIds } },
        }),
      ),
  });
  function periodLabel(item: {
    contractStartsOn: string;
    contractEndsOn: string | null;
    spaceId: string;
    status: string;
  }) {
    const end = leaseLastCoveredOn(item.contractEndsOn);
    return `${formatDate(item.contractStartsOn)} – ${end ? formatDate(end) : "Open-ended"} · ${property.data?.spaces.find((rental) => rental.id === item.spaceId)?.displayName ?? "Rental"} · ${leaseStatusLabel(item.status)}`;
  }
  const advancedKeys = [
    "tenantPartyId",
    "priority",
    "raisedLocalOnOrAfter",
    "raisedLocalOnOrBefore",
    "activeTask",
    "linkedCommunication",
  ];
  const advancedCount = advancedKeys.filter((key) => params.has(key)).length;
  const hasActiveFilters =
    advancedCount > 0 ||
    ["q", "queue", "ownerId", "propertyId", "spaceId", "concernType", "leaseId", "status"].some(
      (key) => Boolean(params.get(key)),
    );
  const from = params.get("raisedLocalOnOrAfter");
  const through = params.get("raisedLocalOnOrBefore");
  const invalidDates = !!from && !!through && from > through;
  const queue = params.get("queue") ?? (params.has("status") ? "all" : "");
  const queueLabel =
    {
      "": "Active concerns",
      needs_action: "Needs action",
      waiting: "Waiting",
      closed: "Closed concerns",
      all: "All concerns",
    }[queue] ?? "Owner concerns";
  function resetFilters(keepScope: boolean) {
    const next = new URLSearchParams({ tab: "concerns" });
    if (keepScope && ownerId) next.set("ownerId", ownerId);
    if (keepScope && propertyId) next.set("propertyId", propertyId);
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      flushSync: true,
      state: location.state as unknown,
    });
    if (searchInputRef.current) searchInputRef.current.value = "";
    setResetCount((count) => count + 1);
  }
  function removeConcernFilter(key: string) {
    const next = new URLSearchParams(params);
    next.delete(key);
    if (key === "propertyId") {
      next.delete("spaceId");
      next.delete("leaseId");
      next.delete("tenantPartyId");
    }
    if (key === "ownerId" || key === "spaceId" || key === "concernType") {
      next.delete("leaseId");
      next.delete("tenantPartyId");
    }
    if (key === "leaseId") next.delete("tenantPartyId");
    next.delete("cursor");
    next.delete("previousCursor");
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      flushSync: true,
      state: location.state as unknown,
    });
    setResetCount((count) => count + 1);
  }
  const concernChips: { key: string; label: string }[] = [];
  if (params.get("queue")) concernChips.push({ key: "queue", label: queueLabel });
  if (ownerId) concernChips.push({ key: "ownerId", label: "Owner" });
  if (propertyId)
    concernChips.push({
      key: "propertyId",
      label: property.data?.displayName ? `Property: ${property.data.displayName}` : "Property",
    });
  if (spaceId) concernChips.push({ key: "spaceId", label: "Suite" });
  if (type)
    concernChips.push({
      key: "concernType",
      label: `Type: ${type.replaceAll("_", " ")}`,
    });
  if (leaseId) concernChips.push({ key: "leaseId", label: "Lease period" });
  const statusVal = params.get("status");
  if (statusVal)
    concernChips.push({
      key: "status",
      label: `Status: ${statusVal.replaceAll("_", " ")}`,
    });
  if (params.get("tenantPartyId")) concernChips.push({ key: "tenantPartyId", label: "Tenant" });
  if (params.get("priority"))
    concernChips.push({ key: "priority", label: `Priority: ${params.get("priority")}` });
  if (from) concernChips.push({ key: "raisedLocalOnOrAfter", label: `From: ${from}` });
  if (through) concernChips.push({ key: "raisedLocalOnOrBefore", label: `Through: ${through}` });
  if (params.get("activeTask"))
    concernChips.push({
      key: "activeTask",
      label: params.get("activeTask") === "true" ? "Has active task" : "No active task",
    });
  if (params.get("linkedCommunication"))
    concernChips.push({
      key: "linkedCommunication",
      label:
        params.get("linkedCommunication") === "true"
          ? "Has linked conversation"
          : "No linked conversation",
    });
  return (
    <DynamicFilterForm
      className="maintenance-directory-filters"
      aria-label="Owner concern filters"
      onSubmit={(event) => {
        event.preventDefault();
        const next = new URLSearchParams({ tab: "concerns" });
        new FormData(event.currentTarget).forEach((value, key) => {
          if (typeof value === "string" && value) next.set(key, value);
        });
        if ((next.get("propertyId") ?? "") !== propertyId) {
          next.delete("spaceId");
          next.delete("leaseId");
          next.delete("tenantPartyId");
        }
        if ((next.get("ownerId") ?? "") !== ownerId) {
          next.delete("leaseId");
          next.delete("tenantPartyId");
        }
        if ((next.get("spaceId") ?? "") !== spaceId) {
          next.delete("leaseId");
          next.delete("tenantPartyId");
        }
        if ((next.get("leaseId") ?? "") !== leaseId) next.delete("tenantPartyId");
        if ((next.get("concernType") ?? "") !== type) {
          next.delete("leaseId");
          next.delete("tenantPartyId");
        }
        setParams(next, {
          replace: true,
          preventScrollReset: true,
          state: location.state as unknown,
        });
      }}
      onReset={(event) => {
        event.preventDefault();
        resetFilters(false);
      }}
    >
      <p className="maintenance-date-hint">
        Showing {queueLabel.toLowerCase()}
        {hasActiveFilters ? " with the selected filters" : ""}.
      </p>
      <FilterBarSheet
        title="Concern filters"
        activeCount={concernChips.length}
        onBeforeClose={filterError}
        onClear={() => resetFilters(false)}
        showClear={hasActiveFilters}
        primarySlot={
          <label>
            Search concern subjects
            <input
              ref={searchInputRef}
              type="search"
              enterKeyHint="search"
              name="q"
              maxLength={240}
              defaultValue={params.get("q") ?? ""}
            />
          </label>
        }
        activeChips={
          concernChips.length > 0 ? (
            <>
              {concernChips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => removeConcernFilter(chip.key)}
                />
              ))}
            </>
          ) : undefined
        }
      >
        <div className="ui-filter-reset-group" key={resetCount}>
          <label>
            Show
            <select
              name="queue"
              defaultValue={params.get("queue") ?? (params.has("status") ? "all" : "")}
            >
              <option value="">Active concerns</option>
              <option value="needs_action">Needs action</option>
              <option value="waiting">Waiting</option>
              <option value="closed">Closed concerns</option>
              <option value="all">All concerns</option>
            </select>
          </label>
          <NameFilter name="ownerId" label="Owner" group="owners" selected={ownerId} />
          <div className="concern-filter-group">
            <MaintenancePropertyFilter />
            {showSuite && (
              <label>
                Suite
                <select ref={suiteSelectRef} name="spaceId" key={propertyId} defaultValue={spaceId}>
                  <option value="">All suites</option>
                  {property.data?.spaces.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.displayName}
                      {item.status === "archived" ? " · Archived" : ""}
                    </option>
                  ))}
                </select>
              </label>
            )}
            {property.error && <p role="alert">Property details are unavailable. Try again.</p>}
          </div>
          <div className="concern-filter-group">
            <label>
              Concern type
              <select name="concernType" defaultValue={type}>
                <option value="">Any type</option>
                {[
                  ["general_rental", "General rental"],
                  ["lease", "Lease"],
                  ["tenant", "Tenant"],
                  ["vacancy", "Vacancy"],
                ].map(([value, title]) => (
                  <option key={value} value={value}>
                    {title}
                  </option>
                ))}
              </select>
            </label>
            {showLease && (
              <div>
                <label>
                  Lease period
                  <select
                    ref={leaseSelectRef}
                    name="leaseId"
                    key={`${propertyId}:${spaceId}`}
                    defaultValue={leaseId}
                    disabled={!propertyId}
                  >
                    <option value="">All lease periods</option>
                    {leaseId && !periods.some((item) => item.id === leaseId) && (
                      <option value={leaseId}>
                        {selectedLease.data
                          ? periodLabel(selectedLease.data)
                          : "Selected lease period"}
                      </option>
                    )}
                    {periods.map((item) => (
                      <option key={item.id} value={item.id}>
                        {periodLabel(item)}
                      </option>
                    ))}
                  </select>
                </label>
                {!propertyId ? (
                  <p>Select a property to see lease periods.</p>
                ) : leases.isFetching || membership.isFetching ? (
                  <p role="status">Loading lease periods…</p>
                ) : leases.error || membership.error ? (
                  <p role="alert">Lease periods are unavailable. Try again.</p>
                ) : (
                  !periods.length && <p>No matching lease periods on this page.</p>
                )}
                {!!leases.data?.nextCursor && (
                  <button
                    type="button"
                    onClick={() =>
                      setLeasePage({
                        key: contextKey,
                        cursor: leases.data?.nextCursor ?? undefined,
                      })
                    }
                  >
                    More lease periods
                  </button>
                )}
                {!!cursor && (
                  <button type="button" onClick={() => setLeasePage({ key: contextKey })}>
                    First lease periods
                  </button>
                )}
                {(leases.error || membership.error) && (
                  <button
                    type="button"
                    onClick={() =>
                      void (membership.error ? membership.refetch() : leases.refetch())
                    }
                  >
                    Retry lease periods
                  </button>
                )}
                {selectedLease.error && <p role="alert">Selected lease details are unavailable.</p>}
              </div>
            )}
          </div>
          <label>
            Status
            <select name="status" defaultValue={params.get("status") ?? ""}>
              <option value="">All statuses</option>
              {[
                ["open", "Open"],
                ["in_progress", "In progress"],
                ["resolved", "Resolved"],
                ["dismissed", "Dismissed"],
              ].map(([value, title]) => (
                <option key={value} value={value}>
                  {title}
                </option>
              ))}
            </select>
          </label>
          <details className="maintenance-more-filters" open={advancedCount > 0 || undefined}>
            <summary>More filters{advancedCount ? ` (${advancedCount})` : ""}</summary>
            <div className="maintenance-filter-details">
              {leaseId ? (
                <div>
                  <label>
                    Tenant
                    <select
                      name="tenantPartyId"
                      key={leaseId}
                      value={params.get("tenantPartyId") ?? ""}
                      onChange={(event) => {
                        event.stopPropagation();
                        event.currentTarget.form?.requestSubmit();
                      }}
                    >
                      <option value="">All lease participants</option>
                      {!!params.get("tenantPartyId") &&
                        !participants.data?.some(
                          (item) => item.id === params.get("tenantPartyId"),
                        ) && <option value={params.get("tenantPartyId")!}>Selected tenant</option>}
                      {participants.data?.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.displayName}
                        </option>
                      ))}
                    </select>
                  </label>
                  {participants.isFetching && <p role="status">Loading lease participants…</p>}
                  {(selectedLease.error || participants.error) && (
                    <p role="alert">Lease participants unavailable.</p>
                  )}
                </div>
              ) : (
                <NameFilter
                  name="tenantPartyId"
                  label="Tenant"
                  group="tenants"
                  selected={params.get("tenantPartyId") ?? ""}
                />
              )}
              <label>
                Priority
                <select name="priority" defaultValue={params.get("priority") ?? ""}>
                  <option value="">Any priority</option>
                  {[
                    ["low", "Low"],
                    ["normal", "Normal"],
                    ["high", "High"],
                    ["urgent", "Urgent"],
                  ].map(([value, title]) => (
                    <option key={value} value={value}>
                      {title}
                    </option>
                  ))}
                </select>
              </label>
              <label>
                Recorded from
                <input
                  type="date"
                  name="raisedLocalOnOrAfter"
                  defaultValue={params.get("raisedLocalOnOrAfter") ?? ""}
                />
              </label>
              <label>
                Recorded through
                <input
                  type="date"
                  name="raisedLocalOnOrBefore"
                  defaultValue={params.get("raisedLocalOnOrBefore") ?? ""}
                />
              </label>
              {[
                ["activeTask", "Active follow-up tasks"],
                ["linkedCommunication", "Linked conversations"],
              ].map(([key, label]) => (
                <label key={key}>
                  {label}
                  <select name={key} defaultValue={params.get(key) ?? ""}>
                    <option value="">Any</option>
                    <option value="true">Present</option>
                    <option value="false">None</option>
                  </select>
                </label>
              ))}
            </div>
            {invalidDates && (
              <p role="alert">The end of the date range must be on or after the start.</p>
            )}
          </details>
        </div>
      </FilterBarSheet>
      {hasActiveFilters && (
        <button type="reset" className="ui-filter-inline-clear">
          Clear filters
        </button>
      )}
      {(ownerId || propertyId) &&
      (advancedCount ||
        params.has("q") ||
        params.has("queue") ||
        params.has("status") ||
        type ||
        spaceId ||
        leaseId) ? (
        <button type="button" onClick={() => resetFilters(true)}>
          Keep owner and property only
        </button>
      ) : null}
    </DynamicFilterForm>
  );
}
