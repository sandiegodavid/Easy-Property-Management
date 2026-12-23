import { useEffect, useId, useState } from "react";
import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@epm/contracts";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useDefaultTimeZone } from "../shared/form-time-zone";
import { formatDate, formatUsd } from "../shared/presentation";
import { formatHomeTime } from "../shared/home-time";
import { TimeZoneSelect, ZonedDateTimeInput } from "../shared/zoned-date-time";
import { readResult } from "./reads";
import { useRelatedRecordMeta } from "./task-related-record";

const DIRECTION_OPTIONS = [
  { value: "inbound", label: "Inbound" },
  { value: "outbound", label: "Outbound" },
  { value: "internal", label: "Internal" },
] as const;

const CHANNEL_OPTIONS = [
  { value: "phone", label: "Phone" },
  { value: "email", label: "Email" },
  { value: "sms", label: "SMS" },
  { value: "in_person", label: "In person" },
  { value: "letter", label: "Letter" },
  { value: "other", label: "Other" },
] as const;

const ROLE_OPTIONS = [
  { value: "sender", label: "Sender" },
  { value: "recipient", label: "Recipient" },
  { value: "reporter", label: "Reporter" },
  { value: "other", label: "Other" },
] as const;

const LINK_GROUPS = {
  properties: "Property",
  leases: "Lease",
  maintenance: "Maintenance issue",
  owner_concerns: "Owner concern",
  tenants: "Tenant",
  owners: "Owner",
  spaces: "Rental unit",
  intake_sources: "Retained source",
  rent_periods: "Rent period",
  rent_receipts: "Rent receipt",
  renewal_options: "Renewal option",
  tasks: "Task",
} as const;

type LinkGroupKey = keyof typeof LINK_GROUPS;

function ParticipantRow({
  participant,
  index,
  disabled,
  onUpdate,
  onRemove,
}: {
  participant: Record<string, unknown>;
  index: number;
  disabled: boolean;
  onUpdate: (next: Record<string, unknown>) => void;
  onRemove: () => void;
}) {
  const { scope } = useWorkspace();
  const partyId = scalar(participant.partyId, "");
  const party = useQuery({
    queryKey: scope.key("communication-participant", partyId),
    enabled: !!partyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: partyId } },
        }),
      ),
  });
  const contacts = (party.data?.contactMethods ?? []).filter((contact) => !contact.archivedAt);

  return (
    <div className="comm-participant-row">
      <div className="comm-participant-header">
        <div>
          <strong>
            {party.data?.displayName ?? (party.isPending ? "Loading…" : `Participant ${index + 1}`)}
          </strong>
          {party.data?.archivedAt && (
            <span className="field-hint"> — archived; cannot use for a new recording</span>
          )}
        </div>
        <div className="comm-participant-header-actions">
          {partyId && (
            <Link
              className="button-link"
              to={`/parties?identity=${partyId}`}
              target="_blank"
              rel="noreferrer"
            >
              View / edit profile
            </Link>
          )}
          <button type="button" disabled={disabled} onClick={onRemove}>
            Remove
          </button>
        </div>
      </div>
      {party.error && <p role="alert">Identity unavailable: {party.error.message}</p>}
      <div className="comm-participant-fields">
        <label>
          Role
          <select
            disabled={disabled}
            value={scalar(participant.role, "recipient")}
            onChange={(event) => onUpdate({ ...participant, role: event.target.value })}
          >
            {ROLE_OPTIONS.map((option) => (
              <option key={option.value} value={option.value}>
                {option.label}
              </option>
            ))}
          </select>
        </label>
        <label>
          Contact method
          <select
            disabled={disabled || !party.data || !!party.data.archivedAt}
            value={scalar(participant.partyContactMethodId, "")}
            onChange={(event) =>
              onUpdate({
                ...participant,
                partyContactMethodId: event.target.value || undefined,
              })
            }
          >
            <option value="">No contact selected</option>
            {contacts.map((contact) => (
              <option key={contact.id} value={contact.id}>
                {contact.methodKind} · {contact.displayValue}
              </option>
            ))}
          </select>
        </label>
      </div>
    </div>
  );
}

function LinkedRecordRow({
  entityType,
  entityId,
  disabled,
  onRemove,
}: {
  entityType: string;
  entityId: string;
  disabled: boolean;
  onRemove: () => void;
}) {
  const meta = useRelatedRecordMeta(entityType, entityId);
  const typeLabel = entityType.replaceAll("_", " ");
  return (
    <li className="comm-link-row">
      <span>
        <strong>{meta.data?.label ?? (meta.isPending ? "Loading…" : typeLabel)}</strong>{" "}
        <span className="field-hint">({typeLabel})</span>
      </span>
      <button type="button" disabled={disabled} onClick={onRemove}>
        Remove
      </button>
    </li>
  );
}

function AddRelatedRecordPicker({
  existing,
  disabled,
  onAdd,
}: {
  existing: Record<string, unknown>[];
  disabled: boolean;
  onAdd: (link: { entityType: string; entityId: string }) => void;
}) {
  const { scope } = useWorkspace();
  const id = useId();
  const [group, setGroup] = useState<LinkGroupKey>("properties");
  const [selectedLease, setSelectedLease] = useState("");
  const leaseScoped =
    group === "renewal_options" || group === "rent_periods" || group === "rent_receipts";
  const [searchInput, setSearchInput] = useState("");
  const [searchQuery, setSearchQuery] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setSearchQuery(searchInput.trim()), 250);
    return () => clearTimeout(timer);
  }, [searchInput]);

  const linkedLeases = useInfiniteQuery({
    queryKey: scope.key("comm-related-leases"),
    enabled: leaseScoped,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: { query: { limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const preloaded = useInfiniteQuery({
    queryKey: scope.key("comm-link-preload", group, selectedLease),
    enabled: group !== "spaces" && (!leaseScoped || !!selectedLease),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({
      signal,
      pageParam,
    }): Promise<{
      items: { entityType: string; entityId: string; label: string }[];
      nextCursor?: string | null;
    }> => {
      switch (group) {
        case "properties": {
          const res = readResult(
            await api.GET("/api/properties", {
              signal,
              params: { query: { pageSize: 50, cursor: pageParam } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "property",
              entityId: item.id,
              label: item.displayName,
            })),
            nextCursor: res.nextCursor,
          };
        }
        case "leases": {
          const res = readResult(
            await api.GET("/api/leases/directory", {
              signal,
              params: { query: { limit: 50, cursor: pageParam } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "lease",
              entityId: item.id,
              label: `${item.propertyName ?? "Property"}${item.rentalName ? ` · ${item.rentalName}` : ""}`,
            })),
            nextCursor: res.nextCursor,
          };
        }
        case "maintenance": {
          const res = readResult(
            await api.GET("/api/maintenance-issues", {
              signal,
              params: { query: { pageSize: 50, cursor: pageParam } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "maintenance_issue",
              entityId: item.id,
              label: `${item.summary} (${item.property.displayName})`,
            })),
            nextCursor: res.nextCursor,
          };
        }
        case "owner_concerns": {
          const res = readResult(
            await api.GET("/api/owner-concerns", {
              signal,
              params: { query: { pageSize: 50, cursor: pageParam } },
            }),
          );
          return {
            items: res.items
              .filter((item) => item.status === "open" || item.status === "in_progress")
              .map((item) => ({
                entityType: "owner_concern",
                entityId: item.id,
                label: `${item.summary} (${item.propertyDisplayNameSnapshot})`,
              })),
            nextCursor: res.nextCursor,
          };
        }
        case "tenants": {
          const res = readResult(
            await api.GET("/api/operator/tenants", {
              signal,
              params: { query: { limit: 50, cursor: pageParam } },
            }),
          );
          return {
            nextCursor: res.groups.tenants.nextCursor,
            items: (res.groups.tenants.items ?? []).map((item) => ({
              entityType: "party",
              entityId: item.target.entityId,
              label: item.label,
            })),
          };
        }
        case "owners": {
          const res = readResult(
            await api.GET("/api/operator/owners", {
              signal,
              params: { query: { limit: 50, cursor: pageParam } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "party",
              entityId: item.partyId,
              label: item.displayName,
            })),
            nextCursor: res.nextCursor,
          };
        }
        case "tasks": {
          const result = readResult(
            await api.GET("/api/tasks", {
              signal,
              params: { query: { pageSize: 50, cursor: pageParam } },
            }),
          );
          return {
            items: result.items.map((item) => ({
              entityType: "task",
              entityId: item.id,
              label: item.title,
            })),
            nextCursor: result.nextCursor,
          };
        }
        case "rent_periods": {
          const result = readResult(
            await api.GET("/api/rent-expectations", {
              signal,
              params: {
                query: {
                  pageSize: 50,
                  cursor: pageParam,
                  newestFirst: true,
                  leaseId: selectedLease,
                },
              },
            }),
          );
          return {
            items: result.items.map((item) => ({
              entityType: "rent_expectation",
              entityId: item.id,
              label: `${formatDate(item.periodStartsOn)} – ${formatDate(item.periodEndsOn)}`,
            })),
            nextCursor: result.nextCursor,
          };
        }
        case "rent_receipts": {
          const result = readResult(
            await api.GET("/api/rent-receipts", {
              signal,
              params: {
                query: {
                  pageSize: 50,
                  cursor: pageParam,
                  newestFirst: true,
                  leaseId: selectedLease,
                },
              },
            }),
          );
          return {
            items: result.items.map((item) => ({
              entityType: "rent_receipt",
              entityId: item.id,
              label: `${formatDate(item.receivedOn)} · ${formatUsd(item.amountMinor / 100)}`,
            })),
            nextCursor: result.nextCursor,
          };
        }
        case "renewal_options": {
          const result = readResult(
            await api.GET("/api/leases/{lease_id}", {
              signal,
              params: { path: { lease_id: selectedLease } },
            }),
          );
          return {
            items: result.renewalOptions.map((item) => ({
              entityType: "renewal_option",
              entityId: item.id,
              label: `Renewal from ${formatDate(item.proposedStartsOn)}`,
            })),
          };
        }
        case "intake_sources": {
          const res = readResult(
            await api.GET("/api/intake/sources", {
              signal,
              params: { query: { limit: 50, cursor: pageParam, technicalStatus: "ready" } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "intake_source",
              entityId: item.sourceId,
              label: `${item.sourceKind.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase())} · ${formatHomeTime(item.occurredAtUtc)}`,
            })),
            nextCursor: res.nextCursor,
          };
        }
        default:
          return { items: [] };
      }
    },
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const spaceSearch = useQuery({
    queryKey: scope.key("comm-link-space-search", searchQuery),
    enabled: group === "spaces" && searchQuery.length >= 2,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/search", {
          signal,
          params: { query: { q: searchQuery, group: "spaces", limit: 10, includeArchived: false } },
        }),
      ),
  });

  const options = preloaded.data?.pages.flatMap((page) => page.items) ?? [];
  const isLinked = (entityType: string, entityId: string) =>
    existing.some((item) => item.entityType === entityType && item.entityId === entityId);

  return (
    <div className="comm-link-picker">
      <div className="tidy-form-grid">
        <label htmlFor={`${id}-type`}>
          Add related record
          <select
            id={`${id}-type`}
            value={group}
            disabled={disabled}
            onChange={(event) => {
              setGroup(event.target.value as LinkGroupKey);
              setSearchInput("");
              setSearchQuery("");
            }}
          >
            {Object.entries(LINK_GROUPS).map(([key, title]) => (
              <option key={key} value={key}>
                {title}
              </option>
            ))}
          </select>
        </label>
        {leaseScoped && (
          <label>
            Lease for related record
            <select
              value={selectedLease}
              onChange={(event) => setSelectedLease(event.target.value)}
              disabled={disabled}
            >
              <option value="">Choose a lease</option>
              {linkedLeases.data?.pages
                .flatMap((page) => page.items)
                .map((lease) => (
                  <option key={lease.id} value={lease.id}>
                    {lease.propertyName} · {lease.rentalName} · {formatDate(lease.contractStartsOn)}
                  </option>
                ))}
            </select>
          </label>
        )}
        {leaseScoped && linkedLeases.hasNextPage && (
          <button
            type="button"
            disabled={disabled || linkedLeases.isFetchingNextPage}
            onClick={() => void linkedLeases.fetchNextPage()}
          >
            Load more leases
          </button>
        )}
        {group === "spaces" ? (
          <label htmlFor={`${id}-space`}>
            Find rental unit
            <input
              id={`${id}-space`}
              type="search"
              value={searchInput}
              disabled={disabled}
              placeholder="Type at least 2 characters…"
              onChange={(event) => setSearchInput(event.target.value)}
            />
          </label>
        ) : (
          <label htmlFor={`${id}-select`}>
            {LINK_GROUPS[group]}
            <select
              id={`${id}-select`}
              disabled={disabled || preloaded.isPending}
              value=""
              onChange={(event) => {
                const chosen = options.find((item) => item.entityId === event.target.value);
                if (chosen && !isLinked(chosen.entityType, chosen.entityId)) {
                  onAdd({ entityType: chosen.entityType, entityId: chosen.entityId });
                }
              }}
            >
              <option value="">
                {preloaded.isPending
                  ? `Loading ${LINK_GROUPS[group].toLowerCase().replace(/y$/, "ie")}s…`
                  : `Choose a ${LINK_GROUPS[group].toLowerCase()} to link`}
              </option>
              {options
                .filter((item) => !isLinked(item.entityType, item.entityId))
                .map((item) => (
                  <option key={item.entityId} value={item.entityId}>
                    {item.label}
                  </option>
                ))}
            </select>
          </label>
        )}
      </div>
      {preloaded.hasNextPage && (
        <button
          type="button"
          disabled={disabled || preloaded.isFetchingNextPage}
          onClick={() => void preloaded.fetchNextPage()}
        >
          Load more related records
        </button>
      )}
      {group === "spaces" && spaceSearch.data?.groups.spaces.items && (
        <div className="comm-search-hits">
          {spaceSearch.data.groups.spaces.items.map((hit) => (
            <button
              key={hit.sourceId}
              type="button"
              disabled={disabled || isLinked(hit.target.entityType, hit.target.entityId)}
              onClick={() => {
                onAdd({ entityType: hit.target.entityType, entityId: hit.target.entityId });
                setSearchInput("");
                setSearchQuery("");
              }}
            >
              + {hit.label}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}

export function CommunicationFields({
  formKey,
  schema,
  values,
  disabled,
  onChange,
}: {
  formKey: string;
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const defaultZone = useDefaultTimeZone();
  const occurredZone = scalar(values.occurredTimezone) || defaultZone;
  const [partyFilterInput, setPartyFilterInput] = useState("");
  const [partyFilter, setPartyFilter] = useState("");
  const [showNewParty, setShowNewParty] = useState(false);
  const [newPartyName, setNewPartyName] = useState("");
  const [newPartyKind, setNewPartyKind] = useState<"individual" | "organization">("individual");
  const [newPartyPhone, setNewPartyPhone] = useState("");
  const [newPartyEmail, setNewPartyEmail] = useState("");

  useEffect(() => {
    const timer = setTimeout(() => setPartyFilter(partyFilterInput.trim()), 200);
    return () => clearTimeout(timer);
  }, [partyFilterInput]);

  const parties = useInfiniteQuery({
    queryKey: scope.key("communication-party-selection", partyFilter),
    enabled: partyFilter.length > 0,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: {
            query: {
              search: partyFilter,
              cursor: pageParam,
              limit: 25,
              includeArchived: false,
            },
          },
        }),
      ),
    getNextPageParam: (lastPage) => lastPage.nextCursor ?? undefined,
  });

  const participants = Array.isArray(values.participants) ? values.participants.map(record) : [];

  const createParty = useMutation({
    mutationFn: async (input: {
      displayName: string;
      partyKind: "individual" | "organization";
      phone: string;
      email: string;
    }) => {
      const contacts: {
        methodKind: "phone" | "email";
        value: string;
        isPrimary: boolean;
      }[] = [];
      if (input.phone.trim()) {
        contacts.push({ methodKind: "phone", value: input.phone.trim(), isPrimary: true });
      }
      if (input.email.trim()) {
        contacts.push({ methodKind: "email", value: input.email.trim(), isPrimary: true });
      }
      const created = readResult(
        await api.POST("/api/parties", {
          body: {
            expectedRevision: 0,
            idempotencyKey: crypto.randomUUID(),
            partyKind: input.partyKind,
            displayName: input.displayName,
            contacts,
            confirmedNewParty: true,
          },
        }),
      );
      let defaultContactId: string | undefined;
      if (contacts.length > 0) {
        try {
          const detail = readResult(
            await api.GET("/api/parties/{party_id}", {
              params: { path: { party_id: created.id } },
            }),
          );
          defaultContactId = detail.contactMethods?.[0]?.id;
        } catch {
          // ParticipantRow will still load contact methods independently.
        }
      }
      return { id: created.id, defaultContactId };
    },
    onSuccess: ({ id: createdId, defaultContactId }) => {
      onChange({
        ...values,
        participants: [
          ...participants,
          {
            partyId: createdId,
            role: values.direction === "inbound" ? "sender" : "recipient",
            ...(defaultContactId ? { partyContactMethodId: defaultContactId } : {}),
          },
        ],
      });
      setNewPartyName("");
      setNewPartyPhone("");
      setNewPartyEmail("");
      setShowNewParty(false);
      void queryClient.invalidateQueries({
        queryKey: scope.key("communication-party-selection"),
      });
    },
  });

  const trimmedNewPartyName = newPartyName.trim();
  const partyOptions = [
    ...new Map(
      (parties.data?.pages ?? [])
        .flatMap((page) => page.items)
        .map((item) => [item.id, item] as const),
    ).values(),
  ].sort((a, b) => a.displayName.localeCompare(b.displayName));
  const links = Array.isArray(values.links) ? values.links.map(record) : [];
  const hasFollowUpSchema = Boolean(schema.properties?.followUp);
  const followUp =
    values.followUp && typeof values.followUp === "object" ? record(values.followUp) : null;
  const followUpZone = scalar(followUp?.dueTimezone) || occurredZone;
  const isCreate = formKey === "communication.create";
  const isCorrect = formKey === "communication.correct";

  return (
    <div className="tidy-form-sections">
      {isCorrect && (
        <section className="tidy-form-section" aria-label="Correction reason">
          <h3>Reason for correction</h3>
          <div className="workflow-field">
            <label>
              Correction reason (required)
              <textarea
                rows={2}
                maxLength={1000}
                required
                disabled={disabled}
                placeholder="Explain what is being corrected from the original record"
                value={scalar(values.correctionReason)}
                onChange={(event) => onChange({ ...values, correctionReason: event.target.value })}
              />
            </label>
          </div>
        </section>
      )}

      <section className="tidy-form-section" aria-label="Conversation details">
        <h3>Conversation details</h3>
        <div className="tidy-form-grid">
          <label>
            Direction (required)
            <select
              disabled={disabled}
              value={scalar(values.direction, "inbound")}
              onChange={(event) => onChange({ ...values, direction: event.target.value })}
            >
              {DIRECTION_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Channel (required)
            <select
              disabled={disabled}
              value={scalar(values.channel, "phone")}
              onChange={(event) => onChange({ ...values, channel: event.target.value })}
            >
              {CHANNEL_OPTIONS.map((option) => (
                <option key={option.value} value={option.value}>
                  {option.label}
                </option>
              ))}
            </select>
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Subject (required)
            <input
              type="text"
              required
              maxLength={240}
              disabled={disabled}
              placeholder="Short summary of the call, email, or message"
              value={scalar(values.subject)}
              onChange={(event) => onChange({ ...values, subject: event.target.value })}
            />
          </label>
        </div>
        <div className="workflow-field">
          <label>
            Message / notes (required)
            <textarea
              rows={4}
              required
              maxLength={10000}
              disabled={disabled}
              placeholder="Key details discussed or received"
              value={scalar(values.body)}
              onChange={(event) => onChange({ ...values, body: event.target.value })}
            />
          </label>
        </div>
        {isCreate && (
          <fieldset className="appointment-outcome-toggle">
            <legend>Save mode</legend>
            <label>
              <input
                type="radio"
                name="communicationSaveMode"
                checked={values.record === true}
                disabled={disabled}
                onChange={() => onChange({ ...values, record: true })}
              />
              Record immediately
            </label>
            <label>
              <input
                type="radio"
                name="communicationSaveMode"
                checked={values.record !== true}
                disabled={disabled}
                onChange={() => onChange({ ...values, record: false, followUp: undefined })}
              />
              Save as draft
            </label>
          </fieldset>
        )}
      </section>

      <section className="tidy-form-section" aria-label="Participants">
        <h3>Participants</h3>
        {participants.length === 0 ? (
          <p className="field-hint">
            Add at least one person or business involved in this conversation.
          </p>
        ) : (
          <div className="comm-participants-list">
            {participants.map((participant, index) => (
              <ParticipantRow
                key={`${index}:${scalar(participant.partyId)}`}
                participant={participant}
                index={index}
                disabled={disabled}
                onUpdate={(next) =>
                  onChange({
                    ...values,
                    participants: participants.map((item, pos) => (pos === index ? next : item)),
                  })
                }
                onRemove={() =>
                  onChange({
                    ...values,
                    participants: participants.filter((_, pos) => pos !== index),
                  })
                }
              />
            ))}
          </div>
        )}
        <div className="workflow-field">
          <label>
            Add existing participant
            <input
              type="search"
              maxLength={200}
              disabled={disabled || createParty.isPending || participants.length >= 100}
              placeholder="Type a name to search and add…"
              value={partyFilterInput}
              onChange={(event) => setPartyFilterInput(event.target.value)}
            />
          </label>
          {partyFilter.length > 0 && parties.isFetching && !parties.isFetchingNextPage && (
            <p role="status">Searching…</p>
          )}
          {parties.error && <p role="alert">Directory unavailable: {parties.error.message}</p>}
          {partyFilter.length > 0 && !parties.isPending && partyOptions.length === 0 && (
            <p className="field-hint">No matching people or businesses found.</p>
          )}
          {partyFilter.length > 0 && partyOptions.length > 0 && (
            <div className="comm-search-hits">
              {partyOptions.map((party) => {
                const alreadyAdded = participants.some((item) => item.partyId === party.id);
                return (
                  <button
                    key={party.id}
                    type="button"
                    disabled={disabled || alreadyAdded || participants.length >= 100}
                    onClick={() => {
                      onChange({
                        ...values,
                        participants: [
                          ...participants,
                          {
                            partyId: party.id,
                            role: values.direction === "inbound" ? "sender" : "recipient",
                          },
                        ],
                      });
                      setPartyFilterInput("");
                      setPartyFilter("");
                    }}
                  >
                    {alreadyAdded
                      ? `${party.displayName} (already added)`
                      : `+ ${party.displayName}`}
                  </button>
                );
              })}
            </div>
          )}
          {partyFilter.length > 0 && parties.hasNextPage && (
            <p className="field-hint">
              Showing {partyOptions.length} matches.{" "}
              <button
                type="button"
                disabled={disabled || parties.isFetchingNextPage}
                onClick={() => void parties.fetchNextPage()}
              >
                {parties.isFetchingNextPage ? "Loading more…" : "Load more results"}
              </button>
            </p>
          )}
          {scope.canWrite && !showNewParty && (
            <p className="field-hint">
              <button
                type="button"
                disabled={disabled || participants.length >= 100}
                onClick={() => {
                  setShowNewParty(true);
                  if (createParty.error) createParty.reset();
                }}
              >
                + Create new person or business
              </button>
            </p>
          )}
          {scope.canWrite && showNewParty && (
            <div className="comm-quick-create-party">
              <p className="field-hint">Create a new person or business and add as participant:</p>
              <div className="comm-quick-create-fields">
                <input
                  type="text"
                  aria-label="New participant name"
                  placeholder="Name (required)"
                  maxLength={200}
                  disabled={disabled || createParty.isPending}
                  value={newPartyName}
                  onChange={(event) => {
                    setNewPartyName(event.target.value);
                    if (createParty.error) createParty.reset();
                  }}
                />
                <select
                  aria-label="New participant type"
                  disabled={disabled || createParty.isPending}
                  value={newPartyKind}
                  onChange={(event) =>
                    setNewPartyKind(event.target.value as "individual" | "organization")
                  }
                >
                  <option value="individual">Person</option>
                  <option value="organization">Business</option>
                </select>
                <input
                  type="tel"
                  aria-label="Phone (optional)"
                  placeholder="Phone (optional)"
                  disabled={disabled || createParty.isPending}
                  value={newPartyPhone}
                  onChange={(event) => setNewPartyPhone(event.target.value)}
                />
                <input
                  type="email"
                  aria-label="Email (optional)"
                  placeholder="Email (optional)"
                  disabled={disabled || createParty.isPending}
                  value={newPartyEmail}
                  onChange={(event) => setNewPartyEmail(event.target.value)}
                />
                <button
                  type="button"
                  disabled={
                    disabled ||
                    createParty.isPending ||
                    !trimmedNewPartyName ||
                    participants.length >= 100
                  }
                  onClick={() =>
                    createParty.mutate({
                      displayName: trimmedNewPartyName,
                      partyKind: newPartyKind,
                      phone: newPartyPhone,
                      email: newPartyEmail,
                    })
                  }
                >
                  {createParty.isPending ? "Adding…" : "Create & add"}
                </button>
                <button
                  type="button"
                  disabled={createParty.isPending}
                  onClick={() => {
                    setShowNewParty(false);
                    setNewPartyName("");
                    setNewPartyPhone("");
                    setNewPartyEmail("");
                    if (createParty.error) createParty.reset();
                  }}
                >
                  Cancel
                </button>
              </div>
              <p className="field-hint">
                The new contact profile is saved even if you leave this conversation unfinished.
              </p>
              {createParty.error && <p role="alert">{createParty.error.message}</p>}
            </div>
          )}
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Related records">
        <h3>Related records (optional)</h3>
        {links.length > 0 && (
          <ul className="comm-links-list">
            {links.map((link, index) => (
              <LinkedRecordRow
                key={`${scalar(link.entityType)}:${scalar(link.entityId)}:${index}`}
                entityType={scalar(link.entityType)}
                entityId={scalar(link.entityId)}
                disabled={disabled}
                onRemove={() =>
                  onChange({
                    ...values,
                    links: links.filter((_, pos) => pos !== index),
                  })
                }
              />
            ))}
          </ul>
        )}
        <AddRelatedRecordPicker
          existing={links}
          disabled={disabled}
          onAdd={(link) => onChange({ ...values, links: [...links, link] })}
        />
      </section>

      {isCreate && values.record !== true && (
        <p className="field-hint">You can add a follow-up task when you record this draft.</p>
      )}
      {hasFollowUpSchema && (!isCreate || values.record === true) && (
        <section className="tidy-form-section" aria-label="Follow-up task">
          <label className="observation-edit-checkbox">
            <input
              type="checkbox"
              checked={followUp !== null}
              disabled={disabled}
              onChange={(event) =>
                onChange({
                  ...values,
                  followUp: event.target.checked ? { title: "" } : undefined,
                })
              }
            />
            <strong>Create a follow-up task</strong>
          </label>
          {followUp !== null && (
            <div className="comm-followup-fields">
              <div className="workflow-field">
                <label>
                  Follow-up task title (required)
                  <input
                    type="text"
                    required
                    maxLength={240}
                    disabled={disabled}
                    placeholder="e.g., Call tenant back with plumber ETA"
                    value={scalar(followUp.title)}
                    onChange={(event) =>
                      onChange({
                        ...values,
                        followUp: { ...followUp, title: event.target.value },
                      })
                    }
                  />
                </label>
              </div>
              <div className="workflow-field">
                <ZonedDateTimeInput
                  label="Due at"
                  value={scalar(followUp.dueAtUtc)}
                  timeZone={followUpZone}
                  disabled={disabled}
                  onChange={(next) =>
                    onChange({
                      ...values,
                      followUp: {
                        ...followUp,
                        dueAtUtc: next || undefined,
                        dueTimezone: next ? followUpZone : undefined,
                      },
                    })
                  }
                />
                <details className="task-exact-time-details">
                  <summary>Time zone ({followUpZone})</summary>
                  <TimeZoneSelect
                    label="Due time zone"
                    value={followUpZone}
                    disabled={disabled}
                    onChange={(next) =>
                      onChange({
                        ...values,
                        followUp: { ...followUp, dueTimezone: next },
                      })
                    }
                  />
                </details>
              </div>
              <div className="workflow-field">
                <label>
                  Notes (optional)
                  <textarea
                    rows={2}
                    maxLength={10000}
                    disabled={disabled}
                    value={scalar(followUp.notes)}
                    onChange={(event) =>
                      onChange({
                        ...values,
                        followUp: { ...followUp, notes: event.target.value || undefined },
                      })
                    }
                  />
                </label>
              </div>
            </div>
          )}
        </section>
      )}
    </div>
  );
}
