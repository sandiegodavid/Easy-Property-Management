import { useEffect, useState, type ChangeEvent, type ReactNode } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { comparePropertyNames } from "./money-presentation";

export function MoneyPropertySelect({
  value,
  onSelect,
  searchable = false,
  loadAll = false,
}: {
  value: string;
  onSelect?: (value: string) => void;
  searchable?: boolean;
  loadAll?: boolean;
}) {
  const { scope } = useWorkspace();
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    if (!searchable) return;
    const timer = setTimeout(() => setQuery(search.trim()), 300);
    return () => clearTimeout(timer);
  }, [search, searchable]);
  const properties = useInfiniteQuery({
    queryKey: scope.key("money-filter-properties", query, loadAll),
    staleTime: 30_000,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "all", limit: 100, q: query, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const { fetchNextPage, hasNextPage, isError, isFetching } = properties;
  useEffect(() => {
    if (loadAll && hasNextPage && !isError && !isFetching) void fetchNextPage();
  }, [loadAll, hasNextPage, isError, isFetching, fetchNextPage]);
  const items = (properties.data?.pages.flatMap((page) => page.items) ?? []).sort((a, b) =>
    comparePropertyNames(a.displayName, b.displayName),
  );
  const needsName =
    (searchable || loadAll) && Boolean(value) && !items.some((item) => item.id === value);
  const selected = useQuery({
    queryKey: scope.key("portfolio-record", value),
    enabled: needsName,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: value } },
        }),
      ),
  });
  const select = (
    <label>
      Property
      <select
        name="propertyId"
        aria-busy={(searchable || loadAll) && isFetching}
        {...(onSelect
          ? {
              value,
              onChange: (event: ChangeEvent<HTMLSelectElement>) => {
                event.stopPropagation();
                onSelect(event.target.value);
              },
            }
          : { defaultValue: value })}
      >
        <option value="">All properties</option>
        {value && !items.some((property) => property.id === value) && (
          <option value={value}>{selected.data?.displayName ?? "Selected property"}</option>
        )}
        {items.map((property) => (
          <option key={property.id} value={property.id}>
            {property.displayName}
            {property.status === "archived" ? " · Archived" : ""}
          </option>
        ))}
      </select>
    </label>
  );
  if (!searchable && !(loadAll && isError)) return select;
  return (
    <div>
      {searchable && (
        <label>
          Find a property
          <input
            type="search"
            maxLength={240}
            value={search}
            onChange={(event) => {
              event.stopPropagation();
              setSearch(event.target.value);
            }}
          />
        </label>
      )}
      {select}
      {searchable && (
        <p role="status">
          {properties.isFetching
            ? "Loading properties…"
            : hasNextPage
              ? "Showing up to 100 properties. Search by name to narrow the list."
              : properties.isSuccess && !items.length
                ? "No properties match your search."
                : ""}
        </p>
      )}
      {isError && (
        <p role="alert">
          {properties.isFetchNextPageError
            ? "Some property choices could not be loaded."
            : "Property choices are unavailable."}{" "}
          <button
            type="button"
            onClick={() =>
              void (properties.isFetchNextPageError ? fetchNextPage() : properties.refetch())
            }
          >
            Retry loading properties
          </button>
        </p>
      )}
    </div>
  );
}

function MoneyNamedFilter({
  label,
  name,
  selected,
  options,
  busy,
  disabled = false,
  children,
  onSelect,
}: {
  label: string;
  name: string;
  selected: string;
  options: { id: string; name: string; archived: boolean }[];
  busy: boolean;
  disabled?: boolean;
  children?: ReactNode;
  onSelect?: (value: string) => void;
}) {
  return (
    <div>
      <label>
        {label}
        <select
          name={name}
          aria-busy={busy}
          disabled={disabled}
          {...(onSelect
            ? {
                value: selected,
                onChange: (event: ChangeEvent<HTMLSelectElement>) => onSelect(event.target.value),
              }
            : { defaultValue: selected })}
        >
          <option value="">Any</option>
          {options.map(({ id, name: option, archived }) => (
            <option key={id} value={id}>
              {option}
              {archived ? " · Archived" : ""}
            </option>
          ))}
        </select>
      </label>
      {children}
    </div>
  );
}

export function MoneySpaceFilter({
  enabled,
  onSelect,
  includeSingle = false,
}: {
  enabled: boolean;
  onSelect?: (value: string) => void;
  includeSingle?: boolean;
}) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const propertyId = params.get("propertyId");
  const selectedSpace = params.get("spaceId") ?? "";
  const property = useQuery({
    queryKey: scope.key("money-filter-spaces", propertyId),
    enabled: enabled && Boolean(propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId! } },
        }),
      ),
  });
  const spaceOptions = (property.data?.spaces ?? []).map((space) => ({
    id: space.id,
    name: space.displayName,
    archived: Boolean(property.data?.archivedAt || space.archivedAt),
  }));
  const spaceOutsideList = selectedSpace && !spaceOptions.some(({ id }) => id === selectedSpace);
  const space = useQuery({
    queryKey: scope.key("money-filter-space", selectedSpace),
    enabled: enabled && Boolean(spaceOutsideList),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: selectedSpace } },
        }),
      ),
  });
  if (spaceOutsideList) {
    spaceOptions.unshift({
      id: selectedSpace,
      name: space.data?.displayName ?? "Selected home, unit or suite",
      archived: Boolean(space.data?.archivedAt),
    });
  }
  if (
    !selectedSpace &&
    (!propertyId ||
      (!property.isError &&
        (!property.data || property.data.spaces.length < (includeSingle ? 1 : 2))))
  ) {
    return null;
  }
  return (
    <MoneyNamedFilter
      label="Home, unit or suite"
      name="spaceId"
      selected={selectedSpace}
      onSelect={onSelect}
      options={spaceOptions}
      busy={property.isFetching || space.isFetching}
    >
      {property.isError && !property.data && (
        <button type="button" onClick={() => void property.refetch()}>
          Retry loading units
        </button>
      )}
    </MoneyNamedFilter>
  );
}

export function MoneyPartyFilter({
  name,
  enabled,
  disabled = false,
  onSelect,
}: {
  name: "paidByPartyId" | "payerPartyId";
  enabled: boolean;
  disabled?: boolean;
  onSelect?: (value: string) => void;
}) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const selectedParty = disabled ? "" : (params.get(name) ?? "");
  const parties = useInfiniteQuery({
    queryKey: scope.key("money-filter-parties"),
    enabled: enabled && !disabled,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { includeArchived: true, limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const partyOptions = (parties.data?.pages ?? []).flatMap((page) =>
    page.items
      .filter((party) => Boolean(party.displayName?.trim()))
      .map((party) => ({
        id: party.id,
        name: party.displayName,
        archived: Boolean(party.archivedAt),
      })),
  );
  const partyOutsideList = selectedParty && !partyOptions.some(({ id }) => id === selectedParty);
  const party = useQuery({
    queryKey: scope.key("money-filter-party", selectedParty),
    enabled: enabled && Boolean(partyOutsideList),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: selectedParty } },
        }),
      ),
  });
  if (partyOutsideList) {
    partyOptions.unshift({
      id: selectedParty,
      name: party.data?.displayName ?? "Selected payer",
      archived: Boolean(party.data?.archivedAt),
    });
  }
  return (
    <MoneyNamedFilter
      key={String(disabled)}
      label="Payer"
      name={name}
      selected={selectedParty}
      options={partyOptions}
      busy={parties.isFetching}
      disabled={disabled}
      onSelect={onSelect}
    >
      {parties.hasNextPage && !disabled && (
        <button
          type="button"
          disabled={parties.isFetching}
          onClick={() => void parties.fetchNextPage()}
        >
          Load more payers
        </button>
      )}
      {parties.isError && !parties.data && (
        <button type="button" onClick={() => void parties.refetch()}>
          Retry loading payers
        </button>
      )}
    </MoneyNamedFilter>
  );
}
