import { FilterBarSheet, FilterChip } from "@epm/ui";
import { DynamicFilterForm } from "./dynamic-filter-form";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { Link, useLocation, useParams, useSearchParams } from "react-router-dom";
import { useWorkspace } from "../app/workspace-gate";
import { HomeCollection } from "./home-sections";
import { collections, collectionTitles, HomeBackLink, useHomeScroll } from "./home-navigation";
import { homeFilters, homeParams, useHomeItems } from "./home-transport";
import { HomePropertyFilter, useSelectedProperty } from "./home-property-filter";

function CollectionPage({ collection }: { collection: (typeof collections)[number] }) {
  const { bootstrap, scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams(),
    location = useLocation();
  const navigationState: unknown = location.state;
  const state =
    navigationState && typeof navigationState === "object"
      ? (navigationState as Record<string, unknown>)
      : {};
  const previous = Array.isArray(state.homeCollectionPrevious)
    ? state.homeCollectionPrevious.filter(
        (value): value is string | null => value === null || typeof value === "string",
      )
    : [];
  const filters = homeFilters(params, bootstrap.serverTimeUtc);
  const selectedProperty = useSelectedProperty(filters.propertyId);
  const requested = Number(params.get("limit") ?? 50);
  const limit = Number.isInteger(requested) && requested >= 1 && requested <= 100 ? requested : 50;
  const [limitEntry, setLimitEntry] = useState({ synced: limit, value: String(limit) });
  if (limitEntry.synced !== limit) setLimitEntry({ synced: limit, value: String(limit) });
  const limitValue = limitEntry.synced === limit ? limitEntry.value : String(limit);
  const cursor =
    params.get("cursor") ??
    (typeof state.homeCollectionCursor === "string" ? state.homeCollectionCursor : undefined);
  const normalized = homeParams(filters);
  normalized.set("limit", String(limit));
  if (params.has("cursor")) normalized.set("cursor", params.get("cursor")!);
  const query = normalized.toString();
  const read = useHomeItems(collection, filters, limit, cursor);
  useHomeScroll(!!read.value && !read.updating);
  useEffect(() => {
    if (params.toString() !== query) setParams(query, { replace: true, state: navigationState });
  }, [params, query, setParams, navigationState]);
  function updateFilterParams(
    overrides: Partial<Record<"propertyId" | "horizonDays" | "limit", string>>,
  ) {
    const changed = new URLSearchParams(query);
    for (const [key, value] of Object.entries(overrides)) {
      if (value === undefined) continue;
      if (key === "propertyId" && value === "") changed.delete(key);
      else changed.set(key, value);
    }
    changed.delete("cursor");
    setParams(changed, {
      state: { ...state, homeCollectionCursor: undefined, homeCollectionPrevious: [] },
      replace: true,
      preventScrollReset: true,
    });
  }
  function restart() {
    void queryClient.invalidateQueries({ queryKey: scope.key("home-property-choices") });
    const next = new URLSearchParams(query);
    next.delete("cursor");
    if (cursor)
      setParams(next, {
        state: { ...state, homeCollectionCursor: undefined, homeCollectionPrevious: [] },
      });
    else read.retry();
  }
  const activeCount =
    (filters.propertyId ? 1 : 0) + (filters.horizonDays !== 7 ? 1 : 0) + (limit !== 50 ? 1 : 0);
  const activeChips =
    activeCount > 0 ? (
      <>
        {filters.propertyId && (
          <FilterChip
            label={`Property: ${selectedProperty.data?.displayName ?? "Property filter"}`}
            onRemove={() => updateFilterParams({ propertyId: "" })}
          />
        )}
        {filters.horizonDays !== 7 && (
          <FilterChip
            label={`Horizon: ${filters.horizonDays} days`}
            onRemove={() => updateFilterParams({ horizonDays: "7" })}
          />
        )}
        {limit !== 50 && (
          <FilterChip
            label={`Page size: ${limit}`}
            onRemove={() => updateFilterParams({ limit: "50" })}
          />
        )}
      </>
    ) : undefined;
  const next = new URLSearchParams(query);
  next.delete("cursor");
  return (
    <section aria-label="Home collection page">
      <HomeBackLink className="parent-back-link" fallback={`/home?${homeParams(filters)}`}>
        ← Back to Home
      </HomeBackLink>
      <h2>{collectionTitles[collection]}</h2>
      <div className="home-collection-toolbar">
        <DynamicFilterForm
          className="home-collection-filters"
          aria-label="Collection filters"
          onSubmit={(event) => {
            event.preventDefault();
            const data = new FormData(event.currentTarget);
            const field = (name: string) => {
              const value = data.get(name);
              return typeof value === "string" ? value : "";
            };
            updateFilterParams({
              propertyId: field("propertyId"),
              horizonDays: field("horizonDays"),
              limit: field("limit"),
            });
          }}
        >
          <FilterBarSheet
            title="Collection filters"
            activeCount={activeCount}
            activeChips={activeChips}
            showClear={activeCount > 0}
            onClear={() => updateFilterParams({ propertyId: "", horizonDays: "7", limit: "50" })}
          >
            <HomePropertyFilter propertyId={filters.propertyId} horizonDays={filters.horizonDays} />
            <label>
              Upcoming horizon
              <select
                name="horizonDays"
                value={filters.horizonDays}
                onChange={(event) => {
                  event.stopPropagation();
                  updateFilterParams({ horizonDays: event.target.value });
                }}
              >
                <option value="7">7 days</option>
                <option value="30">30 days</option>
                <option value="90">90 days</option>
              </select>
            </label>
            <label className="home-collection-limit">
              Page size
              <input
                type="number"
                inputMode="numeric"
                name="limit"
                value={limitValue}
                onChange={(event) => setLimitEntry({ synced: limit, value: event.target.value })}
                min={1}
                max={100}
                required
              />
            </label>
          </FilterBarSheet>
        </DynamicFilterForm>
        <button disabled={read.updating} onClick={restart}>
          Refresh collection
        </button>
      </div>
      {read.status === 409 ? (
        <div role="alert">
          This collection changed or its continuation expired. Refresh collection to continue with
          the same filters.
        </div>
      ) : (
        <HomeCollection
          showHeading={false}
          title={collectionTitles[collection]}
          collection={read.value?.result}
          read={read}
        />
      )}
      <nav aria-label="Collection pages" className="home-collection-pagination">
        {previous.length > 0 && (
          <Link
            className="button-link"
            to={`?${next}`}
            state={{
              ...state,
              homeCollectionCursor: previous.at(-1),
              homeCollectionPrevious: previous.slice(0, -1),
            }}
          >
            ← Previous
          </Link>
        )}
        <span>Page {previous.length + 1}</span>
        {read.kind === "available" &&
          read.value?.result.status === "available" &&
          read.value.result.nextCursor && (
            <Link
              className="button-link"
              state={{
                ...state,
                homeCollectionCursor: read.value.result.nextCursor,
                homeCollectionPrevious: [...previous, cursor ?? null],
              }}
              to={`?${next}`}
            >
              Next →
            </Link>
          )}
      </nav>
    </section>
  );
}

export function HomeCollectionPage() {
  const { bootstrap } = useWorkspace();
  const { collection } = useParams();
  if (!bootstrap.capabilities.includes("operator.home"))
    return <p role="alert">Home collections are unavailable. No records have been loaded.</p>;
  const selected = collections.find((kind) => kind === collection);
  return selected ? (
    <CollectionPage key={selected} collection={selected} />
  ) : (
    <p role="alert">Unknown Home collection.</p>
  );
}
