import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import type { components } from "@epm/contracts/generated";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { leaseStatusLabel } from "../shared/leasing-status";
import { readResult } from "./reads";

const groups = {
  properties: "Property",
  spaces: "Rental unit",
  owners: "Owner",
  tenants: "Tenant",
  providers: "Service provider",
  leases: "Lease",
  maintenance: "Maintenance issue",
  owner_concerns: "Owner concern",
  prepaid_checks: "Prepaid check",
  expenses: "Expense",
} as const;

type GroupKey = keyof typeof groups;
type SearchGroupKey = "properties" | "spaces" | "owners" | "tenants" | "leases" | "maintenance";
const searchGroupSet = new Set<string>([
  "properties",
  "spaces",
  "owners",
  "tenants",
  "leases",
  "maintenance",
]);
function isSearchGroup(key: GroupKey): key is SearchGroupKey {
  return searchGroupSet.has(key);
}

interface RelatedOption {
  entityType: string;
  entityId: string;
  label: string;
  detail?: string;
}

export class RelatedRecordMissing extends Error {}

function readRelatedRecord<T>(response: { data?: T; error?: unknown; response: Response }): T {
  if (response.response.status === 404) throw new RelatedRecordMissing();
  return readResult(response);
}

export function useRelatedRecordMeta(
  entityType: string,
  entityId: string,
  renewalLeaseId?: string,
) {
  const { scope } = useWorkspace();
  const enabled = Boolean(entityType && entityId);
  return useQuery({
    queryKey: scope.key("related-record-meta", entityType, entityId, renewalLeaseId),
    enabled,
    queryFn: async ({
      signal,
    }): Promise<{
      label: string;
      url: string | null;
      leaseId?: string | null;
      propertyId?: string;
      spaceId?: string;
      observationName?: string;
      archived?: boolean;
      check?: components["schemas"]["PrepaidCheckDetailResponse"];
    }> => {
      switch (entityType) {
        case "condition_observation": {
          const report = readRelatedRecord(
            await api.GET("/api/condition-observations/{observation_id}/report", {
              signal,
              params: { path: { observation_id: entityId } },
            }),
          );
          const area = report.areas.find((room) =>
            room.observations.some((entry) => entry.id === entityId),
          );
          const entry = area?.observations.find((item) => item.id === entityId);
          if (!area || !entry) throw new RelatedRecordMissing();
          const space = readRelatedRecord(
            await api.GET("/api/spaces/{space_id}/status", {
              signal,
              params: { path: { space_id: report.spaceId } },
            }),
          );
          const observationName = `${area.displayName} · ${entry.itemName}`;
          return {
            label: `${space.displayName} · ${observationName}`,
            observationName,
            propertyId: space.propertyId,
            spaceId: report.spaceId,
            url: `/inspections/${report.id}?observation=${entityId}#observation-${entityId}`,
          };
        }
        case "property": {
          const item = readRelatedRecord(
            await api.GET("/api/properties/{property_id}", {
              signal,
              params: { path: { property_id: entityId } },
            }),
          );
          return {
            label: item.displayName || "Property",
            archived: Boolean(item.archivedAt),
            url: `/properties/${entityId}/overview`,
          };
        }
        case "space": {
          const item = readRelatedRecord(
            await api.GET("/api/spaces/{space_id}/status", {
              signal,
              params: { path: { space_id: entityId } },
            }),
          );
          return {
            label: item.displayName,
            archived: Boolean(item.archivedAt),
            url: `/properties/${item.propertyId}/units#rental-${entityId}`,
          };
        }
        case "renewal_option":
          return {
            label: "Renewal option",
            url: renewalLeaseId ? `/leases/${renewalLeaseId}#lease-renewal-${entityId}` : null,
          };
        case "lease": {
          const item = readRelatedRecord(
            await api.GET("/api/leases/{lease_id}", {
              signal,
              params: { path: { lease_id: entityId } },
            }),
          );
          let propName = "";
          let spaceName = "";
          if (item.spaceId) {
            try {
              const space = readRelatedRecord(
                await api.GET("/api/spaces/{space_id}/status", {
                  signal,
                  params: { path: { space_id: item.spaceId } },
                }),
              );
              spaceName = space.displayName;
              const prop = readRelatedRecord(
                await api.GET("/api/properties/{property_id}", {
                  signal,
                  params: { path: { property_id: space.propertyId } },
                }),
              );
              propName = prop.displayName;
            } catch {
              // Fall back to generic lease label if space/property lookup fails.
            }
          }
          const label = propName
            ? `Lease · ${propName}${spaceName ? ` (${spaceName})` : ""}`
            : "Lease";
          return { label, url: `/leases/${entityId}` };
        }
        case "party": {
          const item = readRelatedRecord(
            await api.GET("/api/parties/{party_id}", {
              signal,
              params: { path: { party_id: entityId } },
            }),
          );
          const rec = record(item);
          return {
            label: scalar(rec.displayName, "Person or organization"),
            archived: Boolean(rec.archivedAt),
            url: `/parties?identity=${entityId}`,
          };
        }
        case "maintenance_issue": {
          const item = readRelatedRecord(
            await api.GET("/api/maintenance-issues/{issue_id}", {
              signal,
              params: { path: { issue_id: entityId } },
            }),
          );
          return {
            label: item.summary || "Maintenance issue",
            url: `/maintenance?record=issue&id=${entityId}`,
          };
        }
        case "owner_concern": {
          const item = readRelatedRecord(
            await api.GET("/api/owner-concerns/{concern_id}", {
              signal,
              params: { path: { concern_id: entityId } },
            }),
          );
          return {
            label: item.summary || "Owner concern",
            url: `/maintenance?record=concern&id=${entityId}`,
          };
        }
        case "task": {
          const item = readRelatedRecord(
            await api.GET("/api/tasks/{task_id}", {
              signal,
              params: { path: { task_id: entityId } },
            }),
          );
          return {
            label: item.title || "Task",
            url: `/tasks?record=task&id=${entityId}`,
          };
        }
        case "prepaid_check": {
          const item = readRelatedRecord(
            await api.GET("/api/prepaid-checks/{check_id}", {
              signal,
              params: { path: { check_id: entityId } },
            }),
          );
          return {
            label: item.maskedReference
              ? `Prepaid check (${item.maskedReference})`
              : "Prepaid check",
            url: `/money?record=check&id=${entityId}`,
            leaseId: item.leaseId,
            check: item,
          };
        }
        case "rent_expectation": {
          const item = readRelatedRecord(
            await api.GET("/api/rent-expectations/{expectation_id}", {
              signal,
              params: { path: { expectation_id: entityId } },
            }),
          );
          return {
            label: `Rent period · ${formatDate(item.periodStartsOn)} – ${formatDate(item.periodEndsOn)}`,
            url: `/money?record=expectation&id=${entityId}`,
            leaseId: item.leaseId,
          };
        }
        case "rent_receipt": {
          const item = readRelatedRecord(
            await api.GET("/api/rent-receipts/{receipt_id}", {
              signal,
              params: { path: { receipt_id: entityId } },
            }),
          );
          return {
            label: `Rent receipt · ${formatDate(item.receivedOn)}`,
            url: `/money?record=receipt&id=${entityId}`,
            leaseId: item.leaseId,
          };
        }
        case "expense": {
          const item = readRelatedRecord(
            await api.GET("/api/expenses/{expense_id}", {
              signal,
              params: { path: { expense_id: entityId } },
            }),
          );
          return {
            label: `${formatUsd(item.amount)} · ${item.payeeName}`,
            url: `/money?record=expense&id=${entityId}`,
          };
        }
        case "communication": {
          const item = readRelatedRecord(
            await api.GET("/api/communications/{communication_id}", {
              signal,
              params: { path: { communication_id: entityId } },
            }),
          );
          return { label: item.subject, url: `/conversations?record=communication&id=${entityId}` };
        }
        case "intake_source":
          return {
            label: "Retained source",
            url: `/conversations?intake=true&source=${entityId}`,
          };
        default:
          return {
            label: entityType ? entityType.replaceAll("_", " ") : "Selected record",
            url:
              entityType === "expense"
                ? `/money?record=expense&id=${entityId}`
                : entityType === "deposit_account"
                  ? `/money?record=deposit&id=${entityId}`
                  : entityType === "deposit_settlement"
                    ? `/money?record=settlement&id=${entityId}`
                    : null,
          };
      }
    },
  });
}

export function TaskRelatedRecord({
  value,
  onChange,
  disabled,
  editing = false,
}: {
  value: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
  editing?: boolean;
}) {
  const { scope } = useWorkspace();
  const id = useId();
  const [group, setGroup] = useState<GroupKey>("properties");
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  const [cursor, setCursor] = useState<string>();

  const selectedType = scalar(value.relatedEntityType);
  const selectedId = scalar(value.relatedEntityId);
  const explicitLabel = scalar(value.relatedLabel);
  const resolvedMeta = useRelatedRecordMeta(
    !explicitLabel && selectedId ? selectedType : "",
    !explicitLabel && selectedId ? selectedId : "",
  );

  useEffect(() => {
    const timer = setTimeout(() => setQuery(input.trim()), 250);
    return () => clearTimeout(timer);
  }, [input]);

  const preloaded = useQuery({
    queryKey: scope.key("task-related-preload", group),
    enabled: group !== "spaces",
    queryFn: async ({ signal }): Promise<{ items: RelatedOption[]; hasMore: boolean }> => {
      switch (group) {
        case "properties": {
          const res = readResult(
            await api.GET("/api/properties", { signal, params: { query: { pageSize: 100 } } }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "property",
              entityId: item.id,
              label: item.displayName,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "owners": {
          const res = readResult(
            await api.GET("/api/operator/owners", { signal, params: { query: { limit: 100 } } }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "party",
              entityId: item.partyId,
              label: item.displayName,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "tenants": {
          // /api/operator/tenants caps limit at 50 (HTTP 422 above 50); falls back to search when nextCursor is present.
          const res = readResult(
            await api.GET("/api/operator/tenants", { signal, params: { query: { limit: 50 } } }),
          );
          const groupData = res.groups.tenants;
          return {
            items: (groupData.items ?? []).map((item) => ({
              entityType: "party",
              entityId: item.target.entityId,
              label: item.label,
            })),
            hasMore: Boolean(groupData.nextCursor),
          };
        }
        case "providers": {
          const res = readResult(
            await api.GET("/api/providers", {
              signal,
              params: { query: { limit: 100, archiveState: "active" } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "party",
              entityId: item.party.id,
              label: item.party.displayName,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "leases": {
          const res = readResult(
            await api.GET("/api/leases/directory", {
              signal,
              params: { query: { limit: 100 } },
            }),
          );
          return {
            items: res.items.map((item) => {
              const propName = item.propertyName ?? "Property unavailable";
              const spaceName = item.rentalName;
              const status = leaseStatusLabel(item.status);
              return {
                entityType: "lease",
                entityId: item.id,
                label: `${propName}${spaceName ? ` · ${spaceName}` : ""} (${status})`,
              };
            }),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "maintenance": {
          const res = readResult(
            await api.GET("/api/maintenance-issues", {
              signal,
              params: { query: { pageSize: 100 } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "maintenance_issue",
              entityId: item.id,
              label: `${item.summary} (${item.property.displayName})`,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "owner_concerns": {
          const res = readResult(
            await api.GET("/api/owner-concerns", {
              signal,
              params: { query: { pageSize: 100 } },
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
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "prepaid_checks": {
          const res = readResult(
            await api.GET("/api/prepaid-checks", {
              signal,
              params: { query: { pageSize: 100, newestFirst: true } },
            }),
          );
          return {
            items: res.items.map((item) => ({
              entityType: "prepaid_check",
              entityId: item.id,
              label: `${item.maskedReference ? `Check ${item.maskedReference}` : "Prepaid check"} · ${formatDate(item.checkDatedOn)} (${item.status})`,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        case "expenses": {
          const res = readResult(
            await api.GET("/api/expenses", {
              signal,
              params: { query: { pageSize: 100, newestFirst: true } },
            }),
          );
          const unique = [
            ...new Map(
              res.items.filter((item) => !item.voidedAt).map((item) => [item.id, item]),
            ).values(),
          ];
          return {
            items: unique.map((item) => ({
              entityType: "expense",
              entityId: item.id,
              label: `${formatUsd(item.amount)} · ${item.payeeName} · ${formatDate(item.paidOn)}`,
              detail: `${item.property.displayName} · ${item.category.displayName}${
                item.description ? ` — ${item.description}` : ""
              }`,
            })),
            hasMore: Boolean(res.nextCursor),
          };
        }
        default:
          return { items: [], hasMore: true };
      }
    },
  });

  const searchGroup: SearchGroupKey | null = isSearchGroup(group) ? group : null;
  const useSearchFallback =
    searchGroup !== null &&
    (searchGroup === "spaces" || Boolean(preloaded.error) || Boolean(preloaded.data?.hasMore));

  const results = useQuery({
    queryKey: scope.key("task-related-record", searchGroup, query, cursor),
    enabled:
      useSearchFallback && searchGroup !== null && query.length >= 2 && query === input.trim(),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/search", {
          signal,
          params: {
            query: { q: query, group: searchGroup!, limit: 10, includeArchived: false, cursor },
          },
        }),
      ),
  });
  const page =
    searchGroup !== null && query === input.trim() ? results.data?.groups[searchGroup] : undefined;

  const displayLabel =
    explicitLabel ||
    resolvedMeta.data?.label ||
    (resolvedMeta.isPending ? "Loading record…" : "Selected record");

  return (
    <fieldset>
      <legend>Related record (optional)</legend>
      {!!selectedId && (
        <p>
          Related to: <strong>{displayLabel}</strong>{" "}
          <button
            type="button"
            disabled={disabled}
            onClick={() =>
              onChange({
                ...value,
                relatedEntityType: editing ? null : undefined,
                relatedEntityId: editing ? null : undefined,
                relatedLabel: editing ? null : undefined,
              })
            }
          >
            Remove
          </button>
        </p>
      )}
      <div>
        <label htmlFor={`${id}-type`}>Record type</label>
        <select
          id={`${id}-type`}
          name="relatedRecordType"
          value={group}
          disabled={disabled}
          onChange={(event) => {
            setGroup(event.target.value as GroupKey);
            setInput("");
            setQuery("");
            setCursor(undefined);
          }}
        >
          {Object.entries(groups).map(([key, title]) => (
            <option key={key} value={key}>
              {title}
            </option>
          ))}
        </select>
      </div>
      {group === "expenses" ? (
        <div>
          <label htmlFor={`${id}-expense-filter`}>
            Find an expense
            <input
              id={`${id}-expense-filter`}
              type="search"
              value={input}
              disabled={disabled}
              placeholder="Filter by payee, amount, or date…"
              onChange={(event) => setInput(event.target.value)}
            />
          </label>
          {preloaded.isPending ? (
            <p role="status">Loading expenses…</p>
          ) : preloaded.error ? (
            <p role="alert">Expenses are unavailable. Try again.</p>
          ) : (
            (() => {
              const term = input.trim().toLowerCase();
              const all = preloaded.data?.items ?? [];
              const matches = term
                ? all.filter((item) =>
                    `${item.label} ${item.detail ?? ""}`.toLowerCase().includes(term),
                  )
                : all.slice(0, 10);
              if (all.length === 0) return <p className="field-hint">No expenses available.</p>;
              if (matches.length === 0) return <p className="field-hint">No matching expenses.</p>;
              const visible = matches.slice(0, 15);
              return (
                <>
                  <ul>
                    {visible.map((item) => (
                      <li key={item.entityId}>
                        <button
                          type="button"
                          disabled={disabled}
                          onClick={() => {
                            onChange({
                              ...value,
                              relatedEntityType: item.entityType,
                              relatedEntityId: item.entityId,
                              relatedLabel: item.label,
                            });
                            setInput("");
                          }}
                        >
                          Use {item.label}
                        </button>
                        {item.detail && <p className="field-hint">{item.detail}</p>}
                      </li>
                    ))}
                  </ul>
                  {matches.length > visible.length && (
                    <p className="field-hint">
                      Showing {visible.length} of {matches.length} matching expenses. Type more to
                      narrow.
                    </p>
                  )}
                  {!term && all.length > visible.length && (
                    <p className="field-hint">
                      Showing {visible.length} most recent expenses. Type to filter older ones.
                    </p>
                  )}
                </>
              );
            })()
          )}
        </div>
      ) : !useSearchFallback ? (
        <div>
          <label htmlFor={`${id}-select`}>{groups[group]}</label>
          {preloaded.isPending ? (
            <p role="status">Loading {groups[group].toLowerCase().replace(/y$/, "ie")}s…</p>
          ) : preloaded.data && preloaded.data.items.length === 0 ? (
            <p className="field-hint">
              No {groups[group].toLowerCase().replace(/y$/, "ie")}s available.
            </p>
          ) : (
            <select
              id={`${id}-select`}
              disabled={disabled}
              value={
                preloaded.data?.items.some((item) => item.entityId === selectedId) ? selectedId : ""
              }
              onChange={(event) => {
                const chosen = preloaded.data?.items.find(
                  (item) => item.entityId === event.target.value,
                );
                if (!chosen) {
                  onChange({
                    ...value,
                    relatedEntityType: editing ? null : undefined,
                    relatedEntityId: editing ? null : undefined,
                    relatedLabel: editing ? null : undefined,
                  });
                  return;
                }
                onChange({
                  ...value,
                  relatedEntityType: chosen.entityType,
                  relatedEntityId: chosen.entityId,
                  relatedLabel: chosen.label,
                });
              }}
            >
              <option value="">Choose a {groups[group].toLowerCase()}</option>
              {preloaded.data?.items.map((item) => (
                <option key={item.entityId} value={item.entityId}>
                  {item.label}
                </option>
              ))}
            </select>
          )}
        </div>
      ) : (
        <>
          <label>
            Find a {groups[group].toLowerCase()}
            <input
              type="search"
              value={input}
              disabled={disabled}
              maxLength={200}
              placeholder="Enter at least two characters"
              onChange={(event) => {
                setInput(event.target.value);
                setCursor(undefined);
              }}
            />
          </label>
          {results.isFetching && <p role="status">Finding records…</p>}
          {results.error && <p role="alert">Related records are unavailable. Try again.</p>}
          {page && page.items === null && (
            <p role="alert">Related records are unavailable. Try again.</p>
          )}
          {page?.items && (
            <>
              {!page.items.length && <p>No matching records.</p>}
              <ul>
                {page.items.map((hit) => (
                  <li key={hit.sourceId}>
                    <button
                      type="button"
                      disabled={disabled}
                      onClick={() => {
                        onChange({
                          ...value,
                          relatedEntityType: ["owner", "tenant"].includes(hit.target.entityType)
                            ? "party"
                            : hit.target.entityType,
                          relatedEntityId: hit.target.entityId,
                          relatedLabel: hit.label,
                        });
                        setInput("");
                        setCursor(undefined);
                      }}
                    >
                      Use {hit.label}
                    </button>
                    <p>{hit.context}</p>
                  </li>
                ))}
              </ul>
              {page.nextCursor && (
                <button
                  type="button"
                  disabled={disabled || results.isFetching}
                  onClick={() => setCursor(page.nextCursor ?? undefined)}
                >
                  More matching records
                </button>
              )}
              {cursor && (
                <button type="button" disabled={disabled} onClick={() => setCursor(undefined)}>
                  First matching records
                </button>
              )}
            </>
          )}
        </>
      )}
    </fieldset>
  );
}
