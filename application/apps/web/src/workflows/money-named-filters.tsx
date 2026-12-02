import type { ChangeEvent, ReactNode } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { comparePropertyNames } from "./money-presentation";

export function MoneyPropertySelect({
  value,
  onSelect,
}: {
  value: string;
  onSelect?: (value: string) => void;
}) {
  const { scope } = useWorkspace();
  const properties = useQuery({
    queryKey: scope.key("money-filter-properties"),
    staleTime: 30_000,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "all", limit: 100 } },
        }),
      ),
  });
  const items = [...(properties.data?.items ?? [])].sort((a, b) =>
    comparePropertyNames(a.displayName, b.displayName),
  );
  return (
    <label>
      Property
      <select
        name="propertyId"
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
          <option value={value}>Selected property</option>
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
}

function MoneyNamedFilter({
  label,
  name,
  selected,
  options,
  busy,
  disabled = false,
  children,
}: {
  label: string;
  name: string;
  selected: string;
  options: { id: string; name: string; archived: boolean }[];
  busy: boolean;
  disabled?: boolean;
  children?: ReactNode;
}) {
  return (
    <div>
      <label>
        {label}
        <select name={name} defaultValue={selected} aria-busy={busy} disabled={disabled}>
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

export function MoneySpaceFilter({ enabled }: { enabled: boolean }) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const propertyId = params.get("propertyId");
  const selectedSpace = params.get("spaceId") ?? "";
  const properties = useInfiniteQuery({
    queryKey: scope.key("money-filter-spaces", propertyId),
    enabled: enabled,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) => {
      if (propertyId) {
        const property = readResult(
          await api.GET("/api/properties/{property_id}", {
            signal,
            params: { path: { property_id: propertyId } },
          }),
        );
        return { items: [property], nextCursor: null };
      }
      return readResult(
        await api.GET("/api/properties", {
          signal,
          params: { query: { pageSize: 25, cursor: pageParam } },
        }),
      );
    },
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const spaceOptions = (properties.data?.pages ?? []).flatMap((page) =>
    page.items.flatMap((property) =>
      property.spaces.map((space) => ({
        id: space.id,
        name: propertyId ? space.displayName : `${property.displayName} · ${space.displayName}`,
        archived: Boolean(property.archivedAt || space.archivedAt),
      })),
    ),
  );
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
  return (
    <MoneyNamedFilter
      label="Home, unit or suite"
      name="spaceId"
      selected={selectedSpace}
      options={spaceOptions}
      busy={properties.isFetching}
    >
      {properties.hasNextPage && (
        <button
          type="button"
          disabled={properties.isFetching}
          onClick={() => void properties.fetchNextPage()}
        >
          Load more properties
        </button>
      )}
      {properties.isError && !properties.data && (
        <button type="button" onClick={() => void properties.refetch()}>
          Retry loading properties
        </button>
      )}
    </MoneyNamedFilter>
  );
}

export function MoneyPartyFilter({
  name,
  enabled,
  disabled = false,
}: {
  name: "paidByPartyId" | "payerPartyId";
  enabled: boolean;
  disabled?: boolean;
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
    page.items.map((party) => ({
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
