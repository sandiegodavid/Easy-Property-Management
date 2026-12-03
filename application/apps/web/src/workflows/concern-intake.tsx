import { useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { fieldSchema, record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { usePropertyRecord } from "../shared/use-property-record";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate } from "../shared/presentation";
import { formatHomeTime } from "../shared/home-time";
import { SourceWorkflowLink } from "../shared/home-navigation";
import { Fields } from "./fields";
import { ZonedDateTimeInput } from "../shared/zoned-date-time";
import { readResult } from "./reads";

export function ConcernIntake({
  schema,
  value,
  disabled,
  onChange,
  onEligibilityChange,
}: {
  schema: RequestSchema;
  value: Record<string, unknown>;
  disabled: boolean;
  onEligibilityChange: (problem: string | undefined) => void;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const propertyId = scalar(value.propertyId);
  const ownerId = scalar(value.ownerPartyId);
  const rentalId = scalar(value.spaceId);
  const leaseId = scalar(value.leaseId);
  const type = scalar(value.concernType);
  const needsRental = ["lease", "tenant", "vacancy"].includes(type);
  const needsLease = type === "lease" || type === "tenant";
  const owner = useQuery({
    queryKey: scope.key("concern-intake-owner-name", ownerId),
    enabled: !!ownerId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: ownerId } },
        }),
      ),
  });
  const properties = useInfiniteQuery({
    queryKey: scope.key("concern-intake-owner-properties", ownerId),
    enabled: !!ownerId && !propertyId,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) => {
      const result = readResult(
        await api.GET("/api/operator/owners/{subject_id}/overview", {
          signal,
          params: {
            path: { subject_id: ownerId },
            query: {
              section: "properties",
              relationshipScope: "current",
              sectionLimit: 10,
              cursor: pageParam,
            },
          },
        }),
      );
      const section = result.sections.properties;
      if (section?.kind !== "properties" || section.availability !== "available")
        throw new Error("Current properties are unavailable.");
      return section;
    },
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const allProperties = useInfiniteQuery({
    queryKey: scope.key("concern-intake-properties"),
    staleTime: 30_000,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "active", limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const propertyChoices = allProperties.data?.pages.flatMap((page) => page.items) ?? [];
  const property = usePropertyRecord(propertyId);
  const today = property.data?.effectiveLocalDate;
  const owners =
    property.data?.ownerships.filter(
      (item) =>
        item.ownerKind === "client_owner" &&
        item.partyId &&
        item.party &&
        !item.party.archivedAt &&
        today &&
        item.startsOn <= today &&
        (!item.endsOn || item.endsOn > today),
    ) ?? [];
  const rentals = property.data?.spaces.filter((item) => item.status === "active") ?? [];
  const defaultOwner = owners.length === 1 ? owners[0].partyId : undefined;
  const defaultRental = needsRental && rentals.length === 1 ? rentals[0].id : undefined;
  useEffect(() => {
    const chooseOwner = !ownerId && defaultOwner;
    const chooseRental = !rentalId && defaultRental;
    if (disabled || (!chooseOwner && !chooseRental)) return;
    onChange({
      ...value,
      ...(chooseOwner ? { ownerPartyId: chooseOwner } : {}),
      ...(chooseRental ? { spaceId: chooseRental } : {}),
    });
  }, [disabled, defaultOwner, defaultRental, ownerId, rentalId, value, onChange]);

  const leases = useInfiniteQuery({
    queryKey: scope.key("concern-intake-leases", propertyId, rentalId),
    enabled: needsLease && !!propertyId && !!rentalId,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: {
            query: {
              propertyId,
              spaceId: rentalId,
              limit: 25,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const lease = useQuery({
    queryKey: scope.key("concern-intake-selected-lease", leaseId),
    enabled: needsLease && !!leaseId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const tenantIds = [
    ...new Set(
      lease.data?.participants
        .filter((item) => today && item.startsOn <= today && (!item.endsOn || item.endsOn > today))
        .map((item) => item.tenantPartyId) ?? [],
    ),
  ];
  const tenants = useQuery({
    queryKey: scope.key("concern-intake-tenants", tenantIds),
    enabled: type === "tenant" && tenantIds.length > 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/names", {
          signal,
          params: { query: { ids: tenantIds } },
        }),
      ),
  });
  const [showConversations, setShowConversations] = useState(false);
  const [originSearch, setOriginSearch] = useState("");
  const [originQuery, setOriginQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setOriginQuery(originSearch.trim()), 250);
    return () => clearTimeout(timer);
  }, [originSearch]);
  const conversations = useInfiniteQuery({
    queryKey: scope.key("concern-intake-conversations", propertyId, ownerId, originQuery),
    enabled:
      showConversations &&
      !!propertyId &&
      !!ownerId &&
      originQuery === originSearch.trim() &&
      owners.some((owner) => owner.partyId === ownerId),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/owner-concerns/origin-conversation-choices", {
          signal,
          params: { query: { propertyId, ownerId, q: originQuery, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const originId = scalar(value.originatingCommunicationId);
  const origin = useQuery({
    queryKey: scope.key("concern-intake-origin", originId),
    enabled: !!originId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/communications/{communication_id}", {
          signal,
          params: { path: { communication_id: originId } },
        }),
      ),
  });
  const originOptions =
    originQuery === originSearch.trim()
      ? (conversations.data?.pages.flatMap((page) => page.items) ?? [])
      : [];
  if (origin.data && !originOptions.some((item) => item.id === originId))
    originOptions.unshift(origin.data);
  const originContexts = useQuery({
    queryKey: scope.key("concern-origin-contexts", originId),
    enabled: !!originId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/owner-concerns/conversation-origins/{communication_id}", {
          signal,
          params: { path: { communication_id: originId } },
        }),
      ),
  });
  const invalidOrigin =
    !!originContexts.data &&
    !originContexts.data.some((item) => item.propertyId === propertyId && item.ownerId === ownerId);
  const follow = record(value.followUp);
  const followSchema = schema.properties?.followUp;
  const zone = property.data?.timeZone;
  const deadlineZone = scalar(follow.dueTimezone, zone);
  const leaseOptions =
    leases.data?.pages.flatMap((page) =>
      page.items
        .filter((item) => ["executed", "ended", "terminated"].includes(item.status))
        .map(({ id, contractStartsOn, contractEndsOn, status }) => ({
          id,
          contractStartsOn,
          contractEndsOn,
          status,
        })),
    ) ?? [];
  if (lease.data && !leaseOptions.some((item) => item.id === lease.data.id)) {
    const { id, contractStartsOn, contractEndsOn, status } = lease.data;
    leaseOptions.unshift({ id, contractStartsOn, contractEndsOn, status });
  }
  const eligibilityProblem = property.isError
    ? "Retry loading the selected property."
    : originId && (origin.isError || originContexts.isError || invalidOrigin)
      ? "Choose an available originating conversation or clear the selection."
      : propertyId && property.isPending
        ? "Checking the selected property…"
        : property.data?.status === "archived"
          ? "Choose an active property."
          : ownerId && property.data && !owners.some((item) => item.partyId === ownerId)
            ? "Choose a current owner for this property."
            : rentalId && property.data && !rentals.some((item) => item.id === rentalId)
              ? "Choose an active rental for this property."
              : needsLease && leaseId && lease.isError
                ? "Retry loading the selected lease."
                : needsLease && leaseId && lease.isPending
                  ? "Checking the selected lease…"
                  : needsLease && lease.data && lease.data.spaceId !== rentalId
                    ? "Choose a lease for this rental."
                    : needsLease &&
                        lease.data &&
                        !["executed", "ended", "terminated"].includes(lease.data.status)
                      ? "Choose an executed or previously ended lease."
                      : type === "tenant" &&
                          value.tenantPartyId &&
                          !tenantIds.includes(scalar(value.tenantPartyId))
                        ? "Choose a current participant on this lease."
                        : undefined;
  useEffect(
    () => onEligibilityChange(eligibilityProblem),
    [eligibilityProblem, onEligibilityChange],
  );

  const fields = (keys: string[]) => (
    <Fields
      schema={{
        ...schema,
        properties: Object.fromEntries(
          keys
            .filter((key) => schema.properties?.[key])
            .map((key) => [key, schema.properties![key]]),
        ),
      }}
      value={value}
      onChange={(next) => onChange(record(next))}
      disabled={disabled}
      showChangeControls={false}
    />
  );
  function selectProperty(id: string, preserveOwner = false) {
    if (id === propertyId) return;
    onChange({
      ...value,
      propertyId: id || undefined,
      ...(preserveOwner ? {} : { ownerPartyId: undefined }),
      spaceId: undefined,
      leaseId: undefined,
      tenantPartyId: undefined,
      originatingCommunicationId: undefined,
    });
  }
  return (
    <div className="maintenance-create-sections">
      <fieldset className="maintenance-create-section">
        <legend>Property and people</legend>
        <div className="maintenance-create-grid">
          <div>
            <label>
              Property (required)
              <select
                value={propertyId}
                disabled={disabled}
                aria-busy={allProperties.isFetching}
                onChange={(event) => selectProperty(event.target.value)}
              >
                <option value="">Choose a property</option>
                {!!propertyId && !propertyChoices.some((item) => item.id === propertyId) && (
                  <option value={propertyId}>
                    {property.data?.displayName ?? "Selected property"}
                    {property.data?.status === "archived" ? " · Archived" : ""}
                  </option>
                )}
                {propertyChoices.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.displayName}
                  </option>
                ))}
              </select>
            </label>
            {allProperties.isPending && <p role="status">Loading properties…</p>}
            {allProperties.isError && (
              <p role="alert">
                Properties unavailable.{" "}
                <button type="button" onClick={() => void allProperties.refetch()}>
                  Retry properties
                </button>
              </p>
            )}
            {allProperties.hasNextPage && (
              <button
                type="button"
                disabled={disabled || allProperties.isFetchingNextPage}
                onClick={() => void allProperties.fetchNextPage()}
              >
                More properties
              </button>
            )}
          </div>
          {ownerId && !propertyId && (
            <div>
              <label>
                Current properties for {owner.data?.displayName ?? "this owner"}
                <select
                  value=""
                  disabled={disabled || properties.isPending}
                  onChange={(event) => selectProperty(event.target.value, true)}
                >
                  <option value="">Choose a current property</option>
                  {properties.data?.pages
                    .flatMap((page) => page.items ?? [])
                    .filter((item) => item.status === "active")
                    .map((item) => (
                      <option key={item.id} value={item.id}>
                        {item.displayName}
                      </option>
                    ))}
                </select>
              </label>
              {properties.isError && (
                <button type="button" onClick={() => void properties.refetch()}>
                  Retry current properties
                </button>
              )}
              {properties.hasNextPage && (
                <button
                  type="button"
                  disabled={properties.isFetchingNextPage || disabled}
                  onClick={() => void properties.fetchNextPage()}
                >
                  More current properties
                </button>
              )}
            </div>
          )}
          <label>
            Owner (required)
            <select
              value={ownerId}
              disabled={disabled || !property.data}
              onChange={(event) =>
                onChange({
                  ...value,
                  ownerPartyId: event.target.value || undefined,
                  originatingCommunicationId: undefined,
                })
              }
            >
              <option value="">Choose a current owner</option>
              {!!ownerId && !owners.some((item) => item.partyId === ownerId) && (
                <option value={ownerId} disabled>
                  {owner.data?.displayName ?? "Previously selected owner"}
                </option>
              )}
              {owners.map((item) => (
                <option key={item.id} value={item.partyId!}>
                  {item.party!.displayName}
                </option>
              ))}
            </select>
          </label>
          {property.isError && (
            <p role="alert">
              Property details unavailable.{" "}
              <button type="button" onClick={() => void property.refetch()}>
                Retry property
              </button>
            </p>
          )}
          {property.data && !owners.length && (
            <p>
              This property has no current client owner.{" "}
              <SourceWorkflowLink to={`/properties/${propertyId}/overview`}>
                Review property ownership
              </SourceWorkflowLink>
              .
            </p>
          )}
          {property.data &&
            owners.length > 0 &&
            !!ownerId &&
            !owners.some((item) => item.partyId === ownerId) && (
              <p>Choose a current owner for this property.</p>
            )}
          <label>
            Concern type (required)
            <select
              value={type}
              disabled={disabled}
              onChange={(event) => {
                const concernType = event.target.value;
                const keepLease = ["lease", "tenant"].includes(concernType);
                onChange({
                  ...value,
                  concernType: concernType || undefined,
                  leaseId: keepLease ? value.leaseId : undefined,
                  tenantPartyId: concernType === "tenant" ? value.tenantPartyId : undefined,
                });
              }}
            >
              <option value="">Choose a concern type</option>
              <option value="general_rental">General rental</option>
              <option value="vacancy">Vacancy</option>
              <option value="lease">Lease</option>
              <option value="tenant">Tenant</option>
            </select>
          </label>
          {!!type && (
            <label>
              Home, unit or suite ({needsRental ? "required" : "optional"})
              <select
                value={rentalId}
                disabled={disabled || !property.data}
                onChange={(event) =>
                  onChange({
                    ...value,
                    spaceId: event.target.value || undefined,
                    leaseId: undefined,
                    tenantPartyId: undefined,
                  })
                }
              >
                <option value="">Choose a rental</option>
                {rentals.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.displayName}
                  </option>
                ))}
              </select>
            </label>
          )}
          {needsLease && (
            <div>
              <label>
                Lease period (required)
                <select
                  value={leaseId}
                  disabled={disabled || !rentalId}
                  onChange={(event) =>
                    onChange({
                      ...value,
                      leaseId: event.target.value || undefined,
                      tenantPartyId: undefined,
                    })
                  }
                >
                  <option value="">Choose a lease period</option>
                  {leaseOptions.map((item) => {
                    const end = leaseLastCoveredOn(item.contractEndsOn);
                    return (
                      <option key={item.id} value={item.id}>
                        {formatDate(item.contractStartsOn)} – {end ? formatDate(end) : "Open-ended"}{" "}
                        · {leaseStatusLabel(item.status)}
                      </option>
                    );
                  })}
                </select>
              </label>
              {leases.isFetching && <p role="status">Loading lease periods…</p>}
              {(leases.isError || lease.isError) && (
                <p role="alert">
                  Lease information unavailable.{" "}
                  <button
                    type="button"
                    onClick={() => {
                      void leases.refetch();
                      if (leaseId) void lease.refetch();
                    }}
                  >
                    Retry lease information
                  </button>
                </p>
              )}
              {leases.isSuccess && !leaseOptions.length && (
                <p>No eligible lease periods on this page.</p>
              )}
              {leases.hasNextPage && (
                <button
                  type="button"
                  disabled={disabled || leases.isFetchingNextPage}
                  onClick={() => void leases.fetchNextPage()}
                >
                  More lease periods
                </button>
              )}
            </div>
          )}
          {type === "tenant" && (
            <div>
              <label>
                Tenant (required)
                <select
                  value={scalar(value.tenantPartyId)}
                  disabled={disabled || !lease.data}
                  onChange={(event) =>
                    onChange({ ...value, tenantPartyId: event.target.value || undefined })
                  }
                >
                  <option value="">Choose a lease participant</option>
                  {tenants.data?.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.displayName}
                    </option>
                  ))}
                </select>
              </label>
              {tenants.isError && (
                <p role="alert">
                  Tenant names unavailable.{" "}
                  <button type="button" onClick={() => void tenants.refetch()}>
                    Retry tenant names
                  </button>
                </p>
              )}
              {lease.data && !tenantIds.length && (
                <p>No current participants found for this lease.</p>
              )}
            </div>
          )}
        </div>
      </fieldset>
      <fieldset className="maintenance-create-section">
        <legend>Concern details</legend>
        <div className="maintenance-create-grid">
          {fields(["summary", "description", "priority"])}
        </div>
      </fieldset>
      <details
        className="maintenance-create-section"
        onToggle={(event) => setShowConversations(event.currentTarget.open)}
      >
        <summary>Follow-up and additional context</summary>
        <label>
          Find originating conversation by subject
          <input
            type="search"
            maxLength={240}
            value={originSearch}
            disabled={disabled || !propertyId || !ownerId}
            onChange={(event) => setOriginSearch(event.target.value)}
          />
        </label>
        <label>
          Originating conversation (optional)
          <select
            value={scalar(value.originatingCommunicationId)}
            disabled={disabled || !propertyId || !ownerId}
            onChange={(event) =>
              onChange({ ...value, originatingCommunicationId: event.target.value || undefined })
            }
          >
            <option value="">No originating conversation</option>
            {originId && !originOptions.some((item) => item.id === originId) && (
              <option value={originId}>Selected originating conversation</option>
            )}
            {originOptions.map((item) => (
              <option key={item.id} value={item.id}>
                {item.subject} · {item.channel.replaceAll("_", " ")} ·{" "}
                {formatHomeTime(item.occurredAtUtc)}
              </option>
            ))}
          </select>
        </label>
        {conversations.isError && (
          <p role="alert">
            Conversations unavailable.{" "}
            <button type="button" onClick={() => void conversations.refetch()}>
              Retry conversations
            </button>
          </p>
        )}
        {conversations.hasNextPage && (
          <button
            type="button"
            disabled={disabled || conversations.isFetchingNextPage}
            onClick={() => void conversations.fetchNextPage()}
          >
            More conversations
          </button>
        )}
        {showConversations && conversations.isSuccess && !originOptions.length && (
          <p>No matching inbound conversations with this owner.</p>
        )}
        {(origin.isError || invalidOrigin) && (
          <p role="alert">
            Choose a current inbound conversation from this owner, or clear the original
            conversation.
          </p>
        )}
        {followSchema && (
          <fieldset className="maintenance-create-section">
            <legend>Follow-up task</legend>
            {value.followUp ? (
              <>
                <Fields
                  schema={{
                    ...fieldSchema(followSchema),
                    properties: Object.fromEntries(
                      Object.entries(fieldSchema(followSchema).properties ?? {}).filter(
                        ([key]) => key !== "dueAtUtc" && key !== "dueTimezone",
                      ),
                    ),
                  }}
                  value={follow}
                  disabled={disabled}
                  onChange={(next) => onChange({ ...value, followUp: next })}
                  showChangeControls={false}
                />
                {zone && (
                  <ZonedDateTimeInput
                    label="Due at"
                    value={scalar(follow.dueAtUtc)}
                    timeZone={deadlineZone}
                    disabled={disabled}
                    onChange={(dueAtUtc) =>
                      onChange({
                        ...value,
                        followUp: {
                          ...follow,
                          dueAtUtc: dueAtUtc || undefined,
                          dueTimezone: dueAtUtc ? deadlineZone : undefined,
                        },
                      })
                    }
                  />
                )}
                {!!follow.dueAtUtc && zone && (
                  <div>
                    <p>Deadline time zone: {deadlineZone.replaceAll("_", " ")}</p>
                    {zone !== deadlineZone && (
                      <button
                        type="button"
                        disabled={disabled}
                        onClick={() =>
                          onChange({
                            ...value,
                            followUp: { ...follow, dueTimezone: zone },
                          })
                        }
                      >
                        Display in the new property’s time zone
                      </button>
                    )}
                  </div>
                )}
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onChange({ ...value, followUp: undefined })}
                >
                  Remove follow-up task
                </button>
              </>
            ) : (
              <button
                type="button"
                disabled={disabled}
                onClick={() => onChange({ ...value, followUp: { priority: "normal" } })}
              >
                Add follow-up task
              </button>
            )}
          </fieldset>
        )}
      </details>
      {!!value.replacesConcernId && (
        <fieldset className="maintenance-create-section">
          <legend>Why the context needs correcting</legend>
          {fields(["correctionReason"])}
        </fieldset>
      )}
      {value.duplicateConfirmed !== undefined && (
        <fieldset className="maintenance-create-section">
          <legend>Separate concern</legend>
          {fields(["duplicateConfirmed", "duplicateReason"])}
        </fieldset>
      )}
    </div>
  );
}
