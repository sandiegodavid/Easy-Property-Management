import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useWorkspace } from "../app/workspace-gate";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { CommandLinks } from "./command";
import { readResult } from "./reads";

export function TenantDirectory() {
  const { scope } = useWorkspace();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const search = params.get("q") ?? "";
  const cursor = params.get("cursor") ?? undefined;
  const archived = params.get("archived") === "true";
  const filterKey = params.toString();
  const [entry, setEntry] = useState({ key: filterKey, value: search });
  const input = entry.key === filterKey ? entry.value : search;
  const hasActiveFilters = Boolean(search || archived);
  const hasSearch = input.trim().length >= 2;
  const browsing = !hasSearch && input.trim() === "";
  const current = (hasSearch || browsing) && input.trim() === search;
  const results = useQuery({
    queryKey: scope.key("tenant-directory", search, cursor, archived, browsing),
    enabled: current,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET(browsing ? "/api/operator/tenants" : "/api/operator/search", {
          signal,
          params: {
            query: browsing
              ? { limit: 20, cursor, includeArchived: archived }
              : { q: search, group: "tenants", limit: 20, cursor, includeArchived: archived },
          },
        }),
      ),
  });
  const group = current ? results.data?.groups.tenants : undefined;
  function restart() {
    if (cursor) {
      const next = new URLSearchParams(params);
      next.delete("cursor");
      setParams(next, { preventScrollReset: true });
    } else void results.refetch();
  }
  const clearTenantFilters = () => {
    setEntry({ key: "", value: "" });
    setParams({}, { replace: true, preventScrollReset: true, flushSync: true });
  };
  return (
    <section className="tenant-directory" aria-label="Tenant directory">
      <header className="tenant-directory-heading">
        <h2>Tenants</h2>
        <CommandLinks
          keys={["tenant.create"]}
          title="Tenant actions"
          asButtons
          collapsible={false}
        />
      </header>
      <DynamicFilterForm
        className="tenant-directory-filters"
        aria-label="Tenant filters"
        onSubmit={(event) => {
          const data = new FormData(event.currentTarget);
          const next = new URLSearchParams();
          const value = data.get("q");
          const query = typeof value === "string" ? value.trim() : "";
          if (query) next.set("q", query);
          if (data.get("archived") === "on") next.set("archived", "true");
          setParams(next, { replace: true, preventScrollReset: true });
        }}
      >
        <FilterBarSheet
          title="Filters"
          activeCount={archived ? 1 : 0}
          onBeforeClose={filterError}
          showClear={hasActiveFilters}
          onClear={clearTenantFilters}
          activeChips={
            archived ? (
              <FilterChip
                label="Include archived tenants"
                onRemove={() => {
                  const next = new URLSearchParams(params);
                  next.delete("archived");
                  next.delete("cursor");
                  setParams(next, { replace: true, preventScrollReset: true });
                }}
              />
            ) : undefined
          }
          primarySlot={
            <div className="tenant-directory-search">
              <label htmlFor="tenant-search">Search tenants</label>
              <input
                id="tenant-search"
                type="search"
                enterKeyHint="search"
                name="q"
                value={input}
                onChange={(event) => setEntry({ key: filterKey, value: event.target.value })}
                placeholder="Search by name"
                minLength={2}
                maxLength={240}
                aria-describedby="tenant-search-hint"
              />
              <span id="tenant-search-hint">Type at least 2 characters to filter by name.</span>
            </div>
          }
        >
          <label className="tenant-directory-archived">
            <input
              key={archived ? "archived-on" : "archived-off"}
              type="checkbox"
              name="archived"
              defaultChecked={archived}
            />
            Include archived tenants
          </label>
          {hasActiveFilters && (
            <button
              type="button"
              className="secondary-button ui-filter-inline-clear"
              onClick={clearTenantFilters}
            >
              Clear filters
            </button>
          )}
        </FilterBarSheet>
      </DynamicFilterForm>
      {!hasSearch && input.trim() !== "" ? (
        <div className="tenant-directory-empty">
          <p>Enter at least 2 characters to search by name.</p>
        </div>
      ) : (
        <section aria-label="Tenant search results" className="tenant-directory-results">
          {(!current || results.isFetching) && <p role="status">Loading tenants…</p>}
          {current && results.error && (
            <div className="tenant-directory-empty" role="alert">
              <h3>{browsing ? "Tenant list is unavailable" : "Tenant search is unavailable"}</h3>
              <p>Try again to load {browsing ? "the tenant list" : "matching tenants"}.</p>
              <button type="button" onClick={restart}>
                {browsing ? "Retry loading tenants" : "Retry search"}
              </button>
            </div>
          )}
          {group?.availability === "unavailable" && (
            <div className="tenant-directory-empty" role="alert">
              <h3>{browsing ? "Tenant list is unavailable" : "Tenant search is unavailable"}</h3>
              <button type="button" onClick={restart}>
                {browsing ? "Retry loading tenants" : "Retry search"}
              </button>
            </div>
          )}
          {group?.availability === "available" && (
            <>
              {!!group.matchingTotal && (
                <p className="tenant-directory-count" role="status">
                  {group.matchingTotal} {browsing ? "" : "matching "}
                  {group.matchingTotal === 1 ? "tenant" : "tenants"}
                </p>
              )}
              {group.items?.length ? (
                <ul className="tenant-directory-grid">
                  {group.items.map((item) => (
                    <li key={item.sourceId}>
                      <Link
                        className="tenant-directory-card"
                        to={`/tenants?identity=${item.sourceId}`}
                        state={{ returnTo: location.pathname + location.search }}
                        aria-label={item.label}
                      >
                        <div className="tenant-directory-card-heading">
                          <h3>{item.label}</h3>
                          {item.archived && (
                            <span className="tenant-directory-badge">Archived</span>
                          )}
                        </div>
                        {item.context && item.context !== "Tenant" && (
                          <p className="tenant-directory-card-property">{item.context}</p>
                        )}
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <div className="tenant-directory-empty">
                  {browsing && !archived ? (
                    <>
                      <h3>No tenants yet</h3>
                      {scope.canWrite ? (
                        <p>
                          <Link to="/tenants?workflow=tenant.create">Create a tenant</Link> to get
                          started.
                        </p>
                      ) : (
                        <p>No tenant records have been created yet.</p>
                      )}
                    </>
                  ) : (
                    <>
                      <h3>No tenants found</h3>
                      <p>Try another name{archived ? "." : " or include archived tenants."}</p>
                    </>
                  )}
                </div>
              )}
              {(cursor || group.nextCursor) && (
                <nav className="tenant-directory-pagination" aria-label="Tenant pages">
                  {cursor && (
                    <button type="button" onClick={restart}>
                      Back to first page
                    </button>
                  )}
                  {group.nextCursor && (
                    <button
                      type="button"
                      onClick={() => {
                        const next = new URLSearchParams(params);
                        next.set("cursor", group.nextCursor!);
                        setParams(next, { preventScrollReset: true });
                      }}
                    >
                      Next tenants
                    </button>
                  )}
                </nav>
              )}
            </>
          )}
        </section>
      )}
    </section>
  );
}
