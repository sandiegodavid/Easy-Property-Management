import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";

const groups = {
  properties: "Property",
  spaces: "Rental unit",
  owners: "Owner",
  tenants: "Tenant",
  leases: "Lease",
  maintenance: "Maintenance issue",
} as const;

type GroupKey = keyof typeof groups;

interface RelatedOption {
  entityType: string;
  entityId: string;
  label: string;
  detail?: string;
}

export function useRelatedRecordMeta(entityType: string, entityId: string) {
  const { scope } = useWorkspace();
  const enabled = Boolean(entityType && entityId);
  return useQuery({
    queryKey: scope.key("related-record-meta", entityType, entityId),
    enabled,
    queryFn: async ({ signal }): Promise<{ label: string; url: string | null }> => {
      switch (entityType) {
        case "property": {
          const item = readResult(
            await api.GET("/api/properties/{property_id}", {
              signal,
              params: { path: { property_id: entityId } },
            }),
          );
          return {
            label: item.displayName || "Property",
            url: `/properties/${entityId}/overview`,
          };
        }
        case "lease": {
          const item = readResult(
            await api.GET("/api/leases/{lease_id}", {
              signal,
              params: { path: { lease_id: entityId } },
            }),
          );
          const rec = record(item);
          const propName = scalar(rec.propertyDisplayName);
          const spaceName = scalar(rec.spaceDisplayName);
          const label = propName
            ? `Lease · ${propName}${spaceName ? ` (${spaceName})` : ""}`
            : "Lease";
          return { label, url: `/leases/${entityId}` };
        }
        case "party": {
          const item = readResult(
            await api.GET("/api/parties/{party_id}", {
              signal,
              params: { path: { party_id: entityId } },
            }),
          );
          const rec = record(item);
          return {
            label: scalar(rec.displayName, "Person / Party"),
            url: `/parties?identity=${entityId}`,
          };
        }
        case "maintenance_issue": {
          const item = readResult(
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
          const item = readResult(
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
          const item = readResult(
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
        default:
          return {
            label: entityType ? entityType.replaceAll("_", " ") : "Selected record",
            url:
              entityType === "rent_receipt"
                ? `/money?record=receipt&id=${entityId}`
                : entityType === "rent_expectation"
                  ? `/money?record=expectation&id=${entityId}`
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
        case "leases": {
          const res = readResult(
            await api.GET("/api/leases/directory", {
              signal,
              params: { query: { limit: 100 } },
            }),
          );
          return {
            items: res.items.map((item) => {
              const rec = record(item);
              const propName = scalar(rec.propertyDisplayName, "Property");
              const spaceName = scalar(rec.spaceDisplayName);
              const status = scalar(rec.status);
              return {
                entityType: "lease",
                entityId: item.id,
                label: `${propName}${spaceName ? ` · ${spaceName}` : ""}${status ? ` (${status})` : ""}`,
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
        default:
          return { items: [], hasMore: true };
      }
    },
  });

  const useSearchFallback =
    group === "spaces" || Boolean(preloaded.error) || Boolean(preloaded.data?.hasMore);

  const results = useQuery({
    queryKey: scope.key("task-related-record", group, query, cursor),
    enabled: useSearchFallback && query.length >= 2 && query === input.trim(),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/search", {
          signal,
          params: { query: { q: query, group, limit: 10, includeArchived: false, cursor } },
        }),
      ),
  });
  const page = query === input.trim() ? results.data?.groups[group] : undefined;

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
      {!useSearchFallback ? (
        <div>
          <label htmlFor={`${id}-select`}>{groups[group]}</label>
          {preloaded.isPending ? (
            <p role="status">Loading {groups[group].toLowerCase()}s…</p>
          ) : preloaded.data && preloaded.data.items.length === 0 ? (
            <p className="field-hint">No {groups[group].toLowerCase()}s available.</p>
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
