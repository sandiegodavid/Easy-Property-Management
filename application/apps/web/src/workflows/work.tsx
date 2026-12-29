import { TaskRelatedRecord } from "./task-related-record";
import { ConcernNextStep } from "./concern-next-step";
import { formatDate } from "../shared/presentation";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { filterFormData } from "../shared/instant-filter";
import { useQuery } from "@tanstack/react-query";
import {
  IssueStatusCheckboxes,
  MaintenanceFilters,
  MaintenancePropertyFilter,
  parseIssueStatuses,
  serializeIssueStatuses,
} from "./maintenance-context";
import { ConcernFilters } from "./concern-filters";
import { MaintenanceEvidenceArchive } from "./maintenance-evidence";
import { useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { AttentionQueue, FilterBarSheet, FilterChip, ScrollStrip } from "@epm/ui";
import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks } from "./command";
import { TaskCompletion, TaskOutcome, taskDeadlineLabel } from "./task-controls";
import { readResult } from "./reads";
import { WorkCommand } from "./work-command";
import { WorkRecord } from "./work-records";
import { useRelatedRecordMeta } from "./task-related-record";
import { workUrl, type WorkKind } from "./work-links";
import { IntakeWorkspace } from "./intake";
import { formatHomeTime, formatScheduledTime } from "../shared/home-time";

const ALL_TASK_STATUSES = ["open", "in_progress", "completed", "cancelled"] as const;
type TaskStatus = (typeof ALL_TASK_STATUSES)[number];
const DEFAULT_TASK_STATUSES: readonly TaskStatus[] = ["open", "in_progress"];
const TASK_STATUS_LABELS: Record<TaskStatus, string> = {
  open: "Open",
  in_progress: "In progress",
  completed: "Completed",
  cancelled: "Cancelled",
};

function parseTaskStatuses(raw: string | null): TaskStatus[] {
  if (!raw) return [...DEFAULT_TASK_STATUSES];
  const parsed = raw
    .split(",")
    .map((item) => item.trim())
    .filter((item): item is TaskStatus => (ALL_TASK_STATUSES as readonly string[]).includes(item));
  return parsed.length
    ? ALL_TASK_STATUSES.filter((item) => parsed.includes(item))
    : [...DEFAULT_TASK_STATUSES];
}

function serializeTaskStatuses(statuses: readonly TaskStatus[]): string | undefined {
  if (
    statuses.length === DEFAULT_TASK_STATUSES.length &&
    DEFAULT_TASK_STATUSES.every((item) => statuses.includes(item))
  ) {
    return undefined;
  }
  return statuses.join(",");
}

export function WorkWorkspace({ kind = "issue" }: { kind?: WorkKind }) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const path = useParams();
  if (params.get("workflow") === "file.link.archive")
    return <MaintenanceEvidenceArchive key={params.toString()} />;
  if (params.get("intake") === "true" || params.get("workflow")?.startsWith("intake."))
    return <IntakeWorkspace />;
  if (params.has("workflow")) return <WorkCommand key={params.toString()} />;
  const selected = params.get("record") as WorkKind | null;
  if (selected && !["issue", "task", "communication", "concern"].includes(selected))
    return <p role="alert">Unknown work record kind.</p>;
  const id = params.get("id") ?? path.id;
  if (id) return <WorkRecord kind={selected ?? kind} id={id} />;
  const tab = params.get("tab");
  const current = tab === "concerns" ? "concern" : tab === "conversations" ? "communication" : kind;
  return (
    <section
      aria-label="Work workspace"
      className={current === "issue" || current === "concern" ? "maintenance-directory" : undefined}
    >
      {current === "issue" ? (
        <header className="maintenance-directory-heading">
          <h2>Maintenance</h2>
          <CommandLinks
            keys={["maintenance.issue.create"]}
            title="Maintenance actions"
            asButtons
            collapsible={false}
          />
        </header>
      ) : current === "concern" ? (
        <header className="maintenance-directory-heading">
          <h2>Owner concerns</h2>
          {scope.canWrite && (
            <Link
              className="concern-create-link"
              to={`/maintenance?${new URLSearchParams([
                ["workflow", "owner_concern.create"],
                ...[
                  "ownerId",
                  "propertyId",
                  "spaceId",
                  "leaseId",
                  "tenantPartyId",
                  "concernType",
                ].flatMap((key) => (params.get(key) ? [[key, params.get(key)!]] : [])),
              ])}`}
            >
              Record concern
            </Link>
          )}
        </header>
      ) : current === "task" ? (
        <>
          <ParentBackLink to="/home">← Back to Home</ParentBackLink>
          <header className="maintenance-directory-heading">
            <h2>Tasks</h2>
            <CommandLinks
              keys={["task.create"]}
              title="Task actions"
              asButtons
              collapsible={false}
            />
          </header>
          <TaskSummaryBar />
        </>
      ) : (
        <>
          <header className="maintenance-directory-heading">
            <h2>Conversations</h2>
            {!scope.canWrite ? null : params.get("entityType") && params.get("entityId") ? (
              <Link
                className="concern-create-link"
                to={`/conversations?workflow=communication.create&entityType=${encodeURIComponent(params.get("entityType")!)}&entityId=${encodeURIComponent(params.get("entityId")!)}`}
              >
                Record conversation
              </Link>
            ) : (
              <CommandLinks
                keys={["communication.create"]}
                title="Conversation actions"
                labels={{ "communication.create": "Record conversation" }}
                asButtons
                collapsible={false}
              />
            )}
          </header>
          <ScrollStrip
            className="page-tabs"
            aria-label="Conversation views"
            activeKey="conversations"
          >
            <Link to="/conversations" aria-current="page">
              Conversations
            </Link>
            <Link to="/conversations?intake=true">Retained sources</Link>
          </ScrollStrip>
        </>
      )}
      {(current === "issue" || current === "concern") && (
        <ScrollStrip className="page-tabs" aria-label="Maintenance views" activeKey={current}>
          <Link to="/maintenance" aria-current={current === "issue" ? "page" : undefined}>
            Issues
          </Link>
          <Link
            to="/maintenance?tab=concerns"
            aria-current={current === "concern" ? "page" : undefined}
          >
            Owner concerns
          </Link>
        </ScrollStrip>
      )}
      <WorkDirectory key={current} kind={current} />
    </section>
  );
}

function ConversationParticipantFilter({
  selected,
  onSelect,
}: {
  selected: string;
  onSelect: (id: string) => void;
}) {
  const { scope } = useWorkspace();
  const [search, setSearch] = useState("");
  const match = useRelatedRecordMeta(selected ? "party" : "", selected);
  const options = useQuery({
    queryKey: scope.key("conversation-filter-participants", search.trim()),
    enabled: search.trim().length >= 2,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { search: search.trim(), limit: 25, includeArchived: true } },
        }),
      ),
  });
  return (
    <div>
      <input type="hidden" name="partyId" value={selected} />
      {selected && (
        <p>
          Participant: {match.data?.label ?? "Selected participant"}{" "}
          <button type="button" onClick={() => onSelect("")}>
            Remove participant filter
          </button>
        </p>
      )}
      <label>
        Find participant by name
        <input
          type="search"
          maxLength={200}
          value={search}
          onChange={(event) => setSearch(event.target.value)}
        />
      </label>
      {options.isError && (
        <p role="alert">
          Participants unavailable.{" "}
          <button type="button" onClick={() => void options.refetch()}>
            Retry
          </button>
        </p>
      )}
      {!!options.data?.items.length && (
        <label>
          Participant
          <select
            value={selected}
            onChange={(event) => {
              event.stopPropagation();
              onSelect(event.target.value);
            }}
          >
            <option value="">Choose a participant</option>
            {options.data.items.map((party) => (
              <option key={party.id} value={party.id}>
                {party.displayName}
              </option>
            ))}
          </select>
        </label>
      )}
    </div>
  );
}

function WorkDirectory({ kind }: { kind: WorkKind }) {
  const [filterReset, setFilterReset] = useState(0);
  const { scope } = useWorkspace();
  const location = useLocation();
  const navigationState: unknown = location.state;
  const [params, setParams] = useSearchParams();
  const status = params.get("status") ?? undefined;
  const cursor = params.get("cursor") ?? undefined;
  const priorPages = params.getAll("previousCursor");
  const propertyId = params.get("propertyId") ?? undefined;
  const recordedFrom = params.get("raisedLocalOnOrAfter");
  const recordedThrough = params.get("raisedLocalOnOrBefore");
  const invalidConcernDates =
    kind === "concern" && !!recordedFrom && !!recordedThrough && recordedFrom > recordedThrough;
  const legacyScope =
    kind === "communication"
      ? params.has("spaceId")
        ? "space"
        : params.has("leaseId")
          ? "lease"
          : undefined
      : undefined;
  const entityType = params.get("entityType") ?? legacyScope;
  const entityId =
    params.get("entityId") ??
    (legacyScope
      ? (params.get(legacyScope === "space" ? "spaceId" : "leaseId") ?? undefined)
      : undefined);
  const linkedConversationScope = kind === "communication" && !!entityType && !!entityId;
  const follow = kind === "task" && params.get("followUps") === "true";
  const priority = params.get("priority") ?? undefined;
  const due = params.get("due") ?? undefined;
  const selectedIssueStatuses = kind === "issue" ? parseIssueStatuses(status) : [];
  const selectedTaskStatuses = kind === "task" ? parseTaskStatuses(status ?? null) : [];
  const apiTaskStatus = selectedTaskStatuses.join(",") || undefined;
  const result = useQuery({
    queryKey: scope.key("work-directory", kind, params.toString()),
    enabled: !invalidConcernDates,
    refetchInterval: kind === "concern" && !cursor ? 30_000 : false,
    retry: false,
    queryFn: async ({ signal }) => {
      switch (kind) {
        case "issue":
          return readResult(
            await api.GET("/api/maintenance-issues", {
              signal,
              params: {
                query: {
                  propertyId,
                  cursor,
                  pageSize: 25,
                  status: selectedIssueStatuses.length === 1 ? selectedIssueStatuses[0] : undefined,
                  statuses:
                    selectedIssueStatuses.length > 1 &&
                    serializeIssueStatuses(selectedIssueStatuses)
                      ? selectedIssueStatuses
                      : undefined,
                  spaceId: params.get("spaceId") ?? undefined,
                  reporterRole:
                    (params.get("reporterRole") as
                      "owner" | "tenant" | "manager" | "staff" | undefined) || undefined,
                  reporterSubjectKind:
                    (params.get("reporterSubjectKind") as "party" | "local_operator" | undefined) ||
                    undefined,
                  reporterPartyId: params.get("reporterPartyId") ?? undefined,
                  category:
                    (params.get("category") as components["schemas"]["IssueInput"]["category"]) ||
                    undefined,
                  priority: priority as "low" | "normal" | "high" | "urgent" | undefined,
                  reportedFrom: params.get("reportedFrom") ?? undefined,
                  reportedTo: params.get("reportedTo") ?? undefined,
                  appointmentFrom: params.get("appointmentFrom") ?? undefined,
                  appointmentTo: params.get("appointmentTo") ?? undefined,
                  hasEvidence: params.has("hasEvidence")
                    ? params.get("hasEvidence") === "true"
                    : undefined,
                  hasLinkedExpense: params.has("hasLinkedExpense")
                    ? params.get("hasLinkedExpense") === "true"
                    : undefined,
                  hasActiveTask: params.has("hasActiveTask")
                    ? params.get("hasActiveTask") === "true"
                    : undefined,
                  search: params.get("search") || undefined,
                  sortBy:
                    (params.get("sortBy") as
                      | "priority"
                      | "reported_newest"
                      | "reported_oldest"
                      | "updated_newest"
                      | null) || undefined,
                },
              },
            }),
          );
        case "concern":
          return readResult(
            await api.GET("/api/owner-concerns", {
              signal,
              params: {
                query: {
                  propertyId,
                  ownerPartyId: params.get("ownerId") ?? undefined,
                  q: params.get("q") ?? undefined,
                  queue:
                    (params.get("queue") as
                      "active" | "needs_action" | "waiting" | "closed" | "all" | null) ??
                    (status ? undefined : "active"),
                  activeTask: params.has("activeTask")
                    ? params.get("activeTask") === "true"
                    : undefined,
                  linkedCommunication: params.has("linkedCommunication")
                    ? params.get("linkedCommunication") === "true"
                    : undefined,

                  tenantPartyId: params.get("tenantPartyId") ?? undefined,
                  concernType:
                    (params.get("concernType") as
                      "general_rental" | "lease" | "tenant" | "vacancy" | undefined) || undefined,
                  priority:
                    (params.get("priority") as "low" | "normal" | "high" | "urgent" | undefined) ||
                    undefined,
                  raisedLocalOnOrAfter: params.get("raisedLocalOnOrAfter") ?? undefined,
                  raisedLocalOnOrBefore: params.get("raisedLocalOnOrBefore") ?? undefined,
                  cursor,
                  pageSize: 25,
                  status: status as "open" | "in_progress" | "resolved" | "dismissed" | undefined,
                },
              },
            }),
          );
        case "communication":
          return readResult(
            await api.GET("/api/communications", {
              signal,
              params: {
                query: {
                  propertyId: linkedConversationScope ? undefined : propertyId,
                  entityType: linkedConversationScope ? entityType : undefined,
                  entityId: linkedConversationScope ? entityId : undefined,
                  cursor,
                  pageSize: 25,
                  status: (status || "recorded") as
                    "draft" | "recorded" | "superseded" | "discarded",
                  partyId: params.get("partyId") ?? undefined,
                  spaceId: params.get("spaceId") ?? undefined,
                  leaseId: params.get("leaseId") ?? undefined,
                  direction:
                    (params.get("direction") as "inbound" | "outbound" | "internal" | undefined) ||
                    undefined,
                  channel:
                    (params.get("channel") as
                      "phone" | "email" | "sms" | "in_person" | "letter" | "other" | undefined) ||
                    undefined,
                  occurredOnOrAfter: params.get("occurredOnOrAfter") ?? undefined,
                  occurredOnOrBefore: params.get("occurredOnOrBefore") ?? undefined,
                  linkedTaskStatus:
                    (params.get("linkedTaskStatus") as
                      "open" | "in_progress" | "completed" | "cancelled" | undefined) || undefined,
                },
              },
            }),
          );
        case "task":
          return follow
            ? readResult(
                await api.GET("/api/tasks/follow-ups", {
                  signal,
                  params: {
                    query: {
                      limit: 25,
                      cursor,
                      priority: priority as "low" | "normal" | "high" | "urgent" | undefined,
                      relatedEntityType: entityType,
                      relatedEntityId: entityId,
                      state:
                        (params.get("state") as
                          "scheduled" | "due" | "overdue" | "unscheduled" | undefined) || undefined,
                    },
                  },
                }),
              )
            : readResult(
                await api.GET("/api/tasks", {
                  signal,
                  params: {
                    query: {
                      pageSize: 25,
                      cursor,
                      status: apiTaskStatus,
                      priority,
                      due,
                      includeVoided: true,
                      relatedEntityType: entityType,
                      relatedEntityId: entityId,
                    },
                  },
                }),
              );
      }
    },
  });
  const statuses =
    kind === "communication"
      ? ["draft", "recorded", "superseded"]
      : [
          "open",
          "in_progress",
          kind === "task" ? "completed" : "resolved",
          kind === "concern" ? "dismissed" : "cancelled",
        ];
  const entityMeta = useRelatedRecordMeta(
    kind === "communication" && entityType && entityId ? entityType : "",
    kind === "communication" && entityType && entityId ? entityId : "",
  );
  const commExtraFilterCount =
    (params.get("occurredOnOrAfter") ? 1 : 0) + (params.get("occurredOnOrBefore") ? 1 : 0);
  const hasCommExtraFilters = commExtraFilterCount > 0;
  const hasCommFilters = Boolean(
    status ||
    propertyId ||
    params.get("direction") ||
    params.get("channel") ||
    hasCommExtraFilters ||
    params.get("partyId") ||
    params.get("linkedTaskStatus") ||
    params.get("spaceId") ||
    params.get("leaseId"),
  );

  return (
    <section aria-label="Work directory">
      {kind === "communication" && entityType && entityId && (
        <div className="conversation-scope-banner" role="region" aria-label="Filtered record">
          <div>
            <span className="conversation-scope-kicker">Filtered to {workLabel(entityType)}</span>
            <strong>
              {entityMeta.data?.url ? (
                <Link to={entityMeta.data.url}>{entityMeta.data.label}</Link>
              ) : (
                (entityMeta.data?.label ??
                (entityMeta.isError ? "Linked record unavailable" : "Loading record…"))
              )}
            </strong>
          </div>
          <div className="conversation-scope-actions">
            {entityMeta.data?.url && (
              <Link className="button-link" to={entityMeta.data.url}>
                ← Back to {workLabel(entityType).toLowerCase()}
              </Link>
            )}
            {entityMeta.isError && (
              <button type="button" onClick={() => void entityMeta.refetch()}>
                Retry linked record
              </button>
            )}
            <button
              type="button"
              onClick={() => {
                const next = new URLSearchParams(params);
                for (const key of [
                  "entityType",
                  "entityId",
                  "propertyId",
                  "spaceId",
                  "leaseId",
                  "cursor",
                  "previousCursor",
                ])
                  next.delete(key);
                setParams(next, {
                  state: navigationState,
                  replace: true,
                  preventScrollReset: true,
                });
              }}
            >
              Show all conversations
            </button>
          </div>
        </div>
      )}
      {kind === "issue" && (
        <IssueStatusCheckboxes
          selected={selectedIssueStatuses}
          onChange={(next) => {
            const updated = new URLSearchParams(params);
            updated.delete("cursor");
            const serialized = serializeIssueStatuses(next);
            if (serialized) updated.set("status", serialized);
            else updated.delete("status");
            setParams(updated, {
              state: navigationState,
              replace: true,
              preventScrollReset: true,
            });
          }}
        />
      )}
      {kind === "concern" ? (
        <ConcernFilters />
      ) : (
        (() => {
          const clearIssueOrCommFilters = () => {
            const next = new URLSearchParams();
            if (kind === "communication" && entityType && entityId) {
              next.set("entityType", entityType);
              next.set("entityId", entityId);
            }
            setParams(next, {
              state: navigationState,
              replace: true,
              preventScrollReset: true,
              flushSync: true,
            });
            setFilterReset((value) => value + 1);
          };
          const removeWorkFilter = (key: string) => {
            const next = new URLSearchParams(params);
            next.delete(key);
            if (key === "propertyId") next.delete("spaceId");
            if (key === "entityId") {
              next.delete("entityType");
              next.delete("reminderPage");
            }
            next.delete("cursor");
            next.delete("previousCursor");
            setParams(next, {
              state: navigationState,
              replace: true,
              preventScrollReset: true,
              flushSync: true,
            });
            setFilterReset((value) => value + 1);
          };
          const commChips: { key: string; label: string }[] = [];
          if (kind === "communication") {
            if (!linkedConversationScope && propertyId)
              commChips.push({ key: "propertyId", label: "Property" });
            if (params.get("partyId")) commChips.push({ key: "partyId", label: "Participant" });
            const linkedTask = params.get("linkedTaskStatus") as TaskStatus | null;
            if (linkedTask)
              commChips.push({
                key: "linkedTaskStatus",
                label: `Follow-up: ${TASK_STATUS_LABELS[linkedTask] ?? linkedTask}`,
              });
            const direction = params.get("direction");
            if (direction)
              commChips.push({ key: "direction", label: `Direction: ${workLabel(direction)}` });
            const channel = params.get("channel");
            if (channel)
              commChips.push({ key: "channel", label: `Channel: ${workLabel(channel)}` });
            const occAfter = params.get("occurredOnOrAfter");
            if (occAfter) commChips.push({ key: "occurredOnOrAfter", label: `From: ${occAfter}` });
            const occBefore = params.get("occurredOnOrBefore");
            if (occBefore) commChips.push({ key: "occurredOnOrBefore", label: `To: ${occBefore}` });
          }
          const taskChips: { key: string; label: string }[] = [];
          const clearTaskFilters = () => {
            const next = new URLSearchParams(params);
            for (const key of [
              "priority",
              "due",
              "state",
              "status",
              "entityType",
              "entityId",
              "reminderPage",
              "cursor",
              "previousCursor",
            ])
              next.delete(key);
            setParams(next, {
              state: navigationState,
              replace: true,
              preventScrollReset: true,
              flushSync: true,
            });
            setFilterReset((value) => value + 1);
          };
          const hasTaskFilters = Boolean(
            priority || due || params.get("state") || params.get("status") || entityId,
          );
          if (kind === "task") {
            if (!follow && due) {
              const dueLabels: Record<string, string> = {
                overdue: "Overdue",
                today: "Today",
                next7days: "Next 7 days",
                nodate: "No due date",
              };
              taskChips.push({ key: "due", label: `Due: ${dueLabels[due] ?? due}` });
            }
            const followState = params.get("state");
            if (follow && followState)
              taskChips.push({ key: "state", label: `Follow-up: ${workLabel(followState)}` });
            if (entityId) taskChips.push({ key: "entityId", label: "Related record" });
          }
          return (
            <DynamicFilterForm
              onReset={
                kind === "issue" || kind === "communication"
                  ? (event) => {
                      event.preventDefault();
                      clearIssueOrCommFilters();
                    }
                  : undefined
              }
              className={
                kind === "issue" || kind === "communication" || kind === "task"
                  ? "maintenance-directory-filters"
                  : undefined
              }
              aria-label={
                kind === "issue"
                  ? "Maintenance filters"
                  : kind === "communication"
                    ? "Conversation filters"
                    : kind === "task"
                      ? "Task filters"
                      : undefined
              }
              onSubmit={(event) => {
                event.preventDefault();
                const data = filterFormData(event.currentTarget);
                const next = new URLSearchParams(params);
                next.delete("cursor");
                next.delete("previousCursor");
                for (const key of [
                  "status",
                  "propertyId",
                  "ownerId",
                  "entityType",
                  "entityId",
                  "state",
                  "followUps",
                  "priority",
                  "due",
                  "partyId",
                  "spaceId",
                  "leaseId",
                  "tenantPartyId",
                  "concernType",
                  "raisedLocalOnOrAfter",
                  "raisedLocalOnOrBefore",
                  "direction",
                  "channel",
                  "occurredOnOrAfter",
                  "occurredOnOrBefore",
                  "linkedTaskStatus",
                  "category",
                  "reporterRole",
                  "reporterSubjectKind",
                  "reporterPartyId",
                  "reportedFrom",
                  "reportedTo",
                  "appointmentFrom",
                  "appointmentTo",
                  "hasEvidence",
                  "hasLinkedExpense",
                  "hasActiveTask",
                  "search",
                  "sortBy",
                ]) {
                  if (kind === "task" && ["followUps", "entityType", "entityId"].includes(key))
                    continue;
                  const raw = data.get(key);
                  const value = typeof raw === "string" ? raw : "";
                  if (value && !(key === "sortBy" && value === "priority")) next.set(key, value);
                  else next.delete(key);
                }
                setParams(next, {
                  state: navigationState,
                  replace: true,
                  preventScrollReset: true,
                });
              }}
            >
              {kind === "issue" || kind === "task" ? (
                <input type="hidden" name="status" value={status ?? ""} />
              ) : kind === "communication" ? null : (
                <label>
                  Status
                  <select name="status" defaultValue={status ?? ""}>
                    <option value="">All statuses</option>
                    {statuses.map((item) => (
                      <option key={item} value={item}>
                        {workLabel(item)}
                      </option>
                    ))}
                  </select>
                </label>
              )}
              {kind === "issue" && (
                <MaintenanceFilters
                  resetKey={filterReset}
                  onClear={clearIssueOrCommFilters}
                  onRemoveFilter={removeWorkFilter}
                  propertyControl={<MaintenancePropertyFilter />}
                />
              )}
              {kind === "communication" && (
                <>
                  <input type="hidden" name="entityType" value={entityType ?? ""} />
                  <input type="hidden" name="entityId" value={entityId ?? ""} />
                  <input type="hidden" name="spaceId" value={params.get("spaceId") ?? ""} />
                  <input type="hidden" name="leaseId" value={params.get("leaseId") ?? ""} />
                  <FilterBarSheet
                    title="Conversation filters"
                    activeCount={commChips.length}
                    onBeforeClose={filterError}
                    onClear={clearIssueOrCommFilters}
                    showClear={hasCommFilters}
                    primarySlot={
                      <div className="ui-filter-reset-group" key={`comm-primary:${filterReset}`}>
                        <label>
                          Status
                          <select name="status" defaultValue={status ?? ""}>
                            <option value="">Current conversations</option>
                            <option value="draft">Drafts</option>
                            <option value="superseded">Correction history</option>
                            <option value="discarded">Discarded drafts</option>
                            {status === "recorded" && <option value="recorded">Recorded</option>}
                          </select>
                        </label>
                      </div>
                    }
                    activeChips={
                      commChips.length > 0 ? (
                        <>
                          {commChips.map((chip) => (
                            <FilterChip
                              key={chip.key}
                              label={chip.label}
                              onRemove={() => removeWorkFilter(chip.key)}
                            />
                          ))}
                        </>
                      ) : undefined
                    }
                  >
                    <div className="ui-filter-reset-group" key={`comm-secondary:${filterReset}`}>
                      {!linkedConversationScope && <MaintenancePropertyFilter />}
                      <ConversationParticipantFilter
                        selected={params.get("partyId") ?? ""}
                        onSelect={(partyId) => {
                          const next = new URLSearchParams(params);
                          if (partyId) next.set("partyId", partyId);
                          else next.delete("partyId");
                          next.delete("cursor");
                          next.delete("previousCursor");
                          setParams(next, {
                            replace: true,
                            state: navigationState,
                            preventScrollReset: true,
                          });
                        }}
                      />
                      <label>
                        Follow-up status
                        <select
                          name="linkedTaskStatus"
                          defaultValue={params.get("linkedTaskStatus") ?? ""}
                        >
                          <option value="">Any follow-up status</option>
                          {ALL_TASK_STATUSES.map((status) => (
                            <option key={status} value={status}>
                              {TASK_STATUS_LABELS[status]}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Direction
                        <select name="direction" defaultValue={params.get("direction") ?? ""}>
                          <option value="">Any direction</option>
                          {["inbound", "outbound", "internal"].map((option) => (
                            <option key={option} value={option}>
                              {workLabel(option)}
                            </option>
                          ))}
                        </select>
                      </label>
                      <label>
                        Channel
                        <select name="channel" defaultValue={params.get("channel") ?? ""}>
                          <option value="">Any channel</option>
                          {["phone", "email", "sms", "in_person", "letter", "other"].map(
                            (option) => (
                              <option key={option} value={option}>
                                {workLabel(option)}
                              </option>
                            ),
                          )}
                        </select>
                      </label>
                      <details className="maintenance-more-filters" open={hasCommExtraFilters}>
                        <summary>
                          {commExtraFilterCount > 0
                            ? `More filters (${commExtraFilterCount})`
                            : "More filters"}
                        </summary>
                        <div className="conversation-more-filters-grid">
                          <label>
                            Recorded from
                            <input
                              type="date"
                              name="occurredOnOrAfter"
                              defaultValue={params.get("occurredOnOrAfter") ?? ""}
                            />
                          </label>
                          <label>
                            Recorded to
                            <input
                              type="date"
                              name="occurredOnOrBefore"
                              defaultValue={params.get("occurredOnOrBefore") ?? ""}
                            />
                          </label>
                        </div>
                      </details>
                    </div>
                  </FilterBarSheet>
                  {hasCommFilters && (
                    <button
                      type="reset"
                      className="maintenance-clear-filters ui-filter-inline-clear"
                    >
                      Clear filters
                    </button>
                  )}
                </>
              )}
              {kind === "task" && (
                <>
                  <FilterBarSheet
                    title="Task filters"
                    activeCount={taskChips.length}
                    onBeforeClose={filterError}
                    onClear={clearTaskFilters}
                    showClear={hasTaskFilters}
                    primarySlot={
                      <div className="ui-filter-reset-group" key={`task-primary:${filterReset}`}>
                        <label>
                          Priority
                          <select name="priority" defaultValue={priority ?? ""}>
                            <option value="">All priorities</option>
                            {["low", "normal", "high", "urgent"].map((item) => (
                              <option key={item} value={item}>
                                {workLabel(item)}
                              </option>
                            ))}
                          </select>
                        </label>
                      </div>
                    }
                    activeChips={
                      taskChips.length > 0 ? (
                        <>
                          {taskChips.map((chip) => (
                            <FilterChip
                              key={chip.key}
                              label={chip.label}
                              onRemove={() => removeWorkFilter(chip.key)}
                            />
                          ))}
                        </>
                      ) : undefined
                    }
                  >
                    <div className="ui-filter-reset-group" key={`task-secondary:${filterReset}`}>
                      {!follow && (
                        <label>
                          Due period
                          <select name="due" defaultValue={due ?? ""}>
                            <option value="">All due dates</option>
                            <option value="overdue">Overdue</option>
                            <option value="today">Today</option>
                            <option value="next7days">Next 7 days</option>
                            <option value="nodate">No due date</option>
                          </select>
                        </label>
                      )}
                      {follow && (
                        <label>
                          Follow-up state
                          <select name="state" defaultValue={params.get("state") ?? ""}>
                            <option value="">All follow-ups</option>
                            {["scheduled", "due", "overdue", "unscheduled"].map((item) => (
                              <option key={item} value={item}>
                                {workLabel(item)}
                              </option>
                            ))}
                          </select>
                        </label>
                      )}
                      <details
                        className="task-scope-filter"
                        open={!!entityId}
                        onChange={(event) => event.stopPropagation()}
                      >
                        <summary>
                          {entityId ? "Related record filter applied" : "Filter by related record"}
                        </summary>
                        <TaskRelatedRecord
                          value={{ relatedEntityType: entityType, relatedEntityId: entityId }}
                          disabled={false}
                          onChange={(value) => {
                            const next = new URLSearchParams(params);
                            next.delete("cursor");
                            next.delete("previousCursor");
                            next.delete("reminderPage");
                            if (value.relatedEntityId && value.relatedEntityType) {
                              next.set("entityType", scalar(value.relatedEntityType));
                              next.set("entityId", scalar(value.relatedEntityId));
                            } else {
                              next.delete("entityType");
                              next.delete("entityId");
                            }
                            setParams(next, {
                              state: navigationState,
                              replace: true,
                              preventScrollReset: true,
                            });
                          }}
                        />
                      </details>
                    </div>
                  </FilterBarSheet>
                  {hasTaskFilters && (
                    <button
                      type="button"
                      className="secondary-button ui-filter-inline-clear"
                      onClick={clearTaskFilters}
                    >
                      Clear filters
                    </button>
                  )}
                </>
              )}
            </DynamicFilterForm>
          );
        })()
      )}
      {result.isPending && !invalidConcernDates && (
        <p role="status">
          {kind === "issue" ? "Loading maintenance issues…" : "Loading work records…"}
        </p>
      )}
      {result.error && <p role="alert">Records unavailable: {result.error.message}</p>}
      {result.error && (kind === "concern" || kind === "task") && cursor ? (
        <button
          type="button"
          onClick={() => {
            const first = new URLSearchParams(params);
            first.delete("cursor");
            first.delete("previousCursor");
            setParams(first, { replace: true, state: navigationState, preventScrollReset: true });
          }}
        >
          {kind === "task" ? "Back to first tasks page" : "Back to first concerns page"}
        </button>
      ) : (
        result.error && (
          <button type="button" onClick={() => void result.refetch()}>
            {kind === "issue"
              ? "Retry loading issues"
              : kind === "task"
                ? "Retry loading tasks"
                : kind === "communication"
                  ? "Retry loading conversations"
                  : "Retry loading concerns"}
          </button>
        )
      )}
      {result.data &&
        (() => {
          const visibleItems = result.data.items;
          return (
            <>
              {"matchingTotal" in result.data && (
                <p>{String(result.data.matchingTotal)} matching follow-ups</p>
              )}
              {visibleItems.length === 0 && (
                <p className={kind === "issue" ? "maintenance-directory-empty" : undefined}>
                  {kind === "issue"
                    ? "No maintenance issues match these filters."
                    : kind === "task"
                      ? result.data.nextCursor
                        ? "No matches on this page. Continue to check the next page."
                        : "No tasks match these filters."
                      : "No matching items on this page."}
                </p>
              )}
              {follow && "asOf" in result.data && "matchingTotal" in result.data ? (
                <AttentionQueue
                  showCaptureTime={false}
                  kind="waiting"
                  asOf={String(result.data.asOf)}
                  total={Number(result.data.matchingTotal)}
                  emptyMessage="No matching recorded follow-ups."
                  items={result.data.items.map((item) => ({
                    sourceKey: `task:${item.id}`,
                    title: scalar(record(item).title),
                    status: workLabel(scalar(record(item).followUpState)),
                    summary: `Waiting for ${scalar(record(item).waitingForLabel)} · ${workLabel(scalar(record(item).taskDeadlineState))}`,
                    renderDetails: () => (
                      <>
                        <p>
                          Follow-up:{" "}
                          {record(item).followUpAt
                            ? formatScheduledTime(
                                scalar(record(item).followUpAt),
                                scalar(record(item).followUpTimezone, ""),
                              )
                            : "Not scheduled"}
                        </p>
                        <p>Task deadline: {taskDeadlineLabel(record(item))}</p>
                        <p>Priority: {workLabel(scalar(record(item).priority))}</p>
                        <Link to={workUrl("task", item.id)}>Review task and follow-up</Link>
                      </>
                    ),
                  }))}
                />
              ) : (
                <ul
                  className={
                    kind === "issue" || kind === "communication"
                      ? "maintenance-issue-grid"
                      : "work-directory-grid"
                  }
                >
                  {visibleItems.map((item) => (
                    <li key={item.id}>
                      {kind === "issue" && "reporter" in item ? (
                        <Link className="maintenance-issue-card" to={workUrl("issue", item.id)}>
                          <div className="maintenance-issue-card-heading">
                            <h3>{item.summary}</h3>
                            <span
                              className={`maintenance-issue-status issue-status-${item.status}`}
                            >
                              {workLabel(item.status)}
                            </span>
                          </div>
                          <p className="maintenance-issue-property">
                            {item.property.displayName}
                            {item.space ? ` · ${item.space.displayName}` : ""}
                          </p>
                          <div className="maintenance-issue-tags">
                            <span
                              className={`maintenance-issue-priority issue-priority-${item.priority}`}
                            >
                              {workLabel(item.priority)} priority
                            </span>
                            <span>{workLabel(item.category)}</span>
                          </div>
                          <p className="maintenance-issue-reported">
                            Recorded {formatHomeTime(item.reportedAtUtc)} ·{" "}
                            {item.reporter.displayName}
                          </p>
                        </Link>
                      ) : kind === "communication" && "channel" in item ? (
                        <Link
                          className="maintenance-issue-card conversation-card"
                          aria-labelledby={`conversation-title-${item.id}`}
                          to={workUrl("communication", item.id)}
                        >
                          <div className="maintenance-issue-card-heading">
                            <h3 id={`conversation-title-${item.id}`}>{item.subject}</h3>
                            <span
                              className={`maintenance-issue-status conversation-status-${item.status}`}
                            >
                              {workLabel(item.status)}
                            </span>
                          </div>
                          <div className="maintenance-issue-tags">
                            <span>{workLabel(item.direction)}</span>
                            <span>{workLabel(item.channel)}</span>
                            {"followUpCount" in item && item.followUpCount > 0 && (
                              <span>
                                {item.followUpCount}{" "}
                                {item.followUpCount === 1 ? "follow-up" : "follow-ups"}
                              </span>
                            )}
                          </div>
                          <p className="maintenance-issue-reported">
                            {formatScheduledTime(item.occurredAtUtc, item.occurredTimezone)}
                            {item.participants.length > 0 &&
                              ` · ${item.participants.map((p) => p.partyDisplayName).join(", ")}`}
                          </p>
                        </Link>
                      ) : (
                        <article className="work-directory-card">
                          <header className="work-directory-card-heading">
                            <h3>
                              <Link
                                to={workUrl(kind, item.id)}
                                id={`${kind}-card-${item.id}`}
                                data-restore-record-focus
                              >
                                {kind === "task" &&
                                record(item).relatedEntityType === "prepaid_check" &&
                                record(item).title === "Deposit prepaid check" &&
                                ["open", "in_progress"].includes(item.status)
                                  ? "Review prepaid check"
                                  : scalar(
                                      record(item).summary ??
                                        record(item).subject ??
                                        record(item).title,
                                    )}
                              </Link>
                            </h3>
                            <span className="maintenance-issue-status">
                              {workLabel(item.status)}
                            </span>
                          </header>
                          <WorkDirectoryFacts kind={kind} value={record(item)} />
                          {kind === "task" && (
                            <>
                              <TaskOutcome value={record(item)} />
                              {scope.canWrite && <TaskCompletion value={record(item)} />}
                            </>
                          )}
                        </article>
                      )}
                    </li>
                  ))}
                </ul>
              )}
              {result.data.nextCursor && (
                <button
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    if (kind === "concern" || kind === "task")
                      next.append("previousCursor", cursor ?? "");
                    next.set("cursor", result.data.nextCursor!);
                    setParams(next, { state: navigationState, preventScrollReset: true });
                  }}
                >
                  {kind === "issue"
                    ? "Next issues"
                    : kind === "task"
                      ? "Next tasks"
                      : kind === "communication"
                        ? "Next conversations"
                        : "Next concerns"}
                </button>
              )}
              {(kind === "concern" || kind === "task") && cursor && priorPages.length > 0 && (
                <button
                  type="button"
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    next.delete("previousCursor");
                    const previous = priorPages.at(-1);
                    if (previous) next.set("cursor", previous);
                    else next.delete("cursor");
                    priorPages.slice(0, -1).forEach((item) => next.append("previousCursor", item));
                    setParams(next, { state: navigationState, preventScrollReset: true });
                  }}
                >
                  {kind === "task" ? "Previous tasks" : "Previous concerns"}
                </button>
              )}
              {cursor && (
                <button
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    next.delete("cursor");
                    next.delete("previousCursor");
                    setParams(next, { state: navigationState, preventScrollReset: true });
                  }}
                >
                  {kind === "issue" || kind === "task" ? "Back to first page" : "First concerns"}
                </button>
              )}
            </>
          );
        })()}
    </section>
  );
}

function workLabel(value: string) {
  return value.replaceAll("_", " ").replace(/^\w/, (letter) => letter.toUpperCase());
}

function WorkDirectoryFacts({ kind, value }: { kind: WorkKind; value: Record<string, unknown> }) {
  const facts =
    kind === "task"
      ? [
          ["Priority", workLabel(scalar(value.priority))],
          ["Due", taskDeadlineLabel(value)],
          [
            "Deadline status",
            value.taskDeadlineState &&
            !["none", "inactive"].includes(scalar(value.taskDeadlineState))
              ? workLabel(scalar(value.taskDeadlineState))
              : "",
          ],
          ["Waiting for", scalar(value.waitingForLabel)],
          [
            "Follow-up",
            value.isWaiting
              ? value.followUpAt
                ? formatScheduledTime(scalar(value.followUpAt), scalar(value.followUpTimezone))
                : "Not scheduled"
              : "",
          ],
          ["Related to", scalar(value.relatedLabel)],
        ]
      : kind === "communication"
        ? [
            ["Channel", workLabel(scalar(value.channel))],
            ["Direction", workLabel(scalar(value.direction))],
            ["Recorded", value.occurredAtUtc ? formatHomeTime(scalar(value.occurredAtUtc)) : ""],
          ]
        : [
            ["Property", scalar(value.propertyDisplayNameSnapshot)],
            ["Owner", scalar(value.ownerDisplayNameSnapshot)],
            ["Concern", workLabel(scalar(value.concernType))],
            ["Rental", scalar(value.spaceDisplayNameSnapshot)],
            [
              "Lease",
              scalar(value.leaseDisplaySnapshot).replace(
                /^Lease (\d{4}-\d{2}-\d{2})$/,
                (_, date: string) => `From ${formatDate(date)}`,
              ),
            ],
            ["Priority", value.priority !== "normal" ? workLabel(scalar(value.priority)) : ""],
            ["Conversations", scalar(value.linkedCommunicationCount, "0")],
            ["Recorded", value.raisedAtUtc ? formatHomeTime(scalar(value.raisedAtUtc)) : ""],
          ];
  return (
    <dl className="work-directory-facts">
      {facts
        .filter(([, text]) => text)
        .map(([label, text]) => (
          <div key={label}>
            <dt>{label}</dt>
            <dd>{text}</dd>
          </div>
        ))}
      {kind === "concern" && ["open", "in_progress"].includes(scalar(value.status)) && (
        <div>
          <dt>Next step</dt>
          <dd>
            <ConcernNextStep value={value} />
          </dd>
        </div>
      )}
    </dl>
  );
}

function TaskSummaryBar() {
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigationState: unknown = location.state;
  const follow = params.get("followUps") === "true";
  const selected = parseTaskStatuses(params.get("status"));
  const entityType = params.get("entityType");
  const entityId = params.get("entityId");

  function updateStatuses(nextStatuses: TaskStatus[]) {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("previousCursor");
    next.delete("followUps");
    next.delete("state");
    const serialized = serializeTaskStatuses(nextStatuses);
    if (serialized) next.set("status", serialized);
    else next.delete("status");
    setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
  }

  function toggleWaiting(checked: boolean) {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("previousCursor");
    next.delete("due");
    next.delete("state");
    if (checked) {
      next.set("followUps", "true");
      next.delete("status");
    } else {
      next.delete("followUps");
    }
    setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
  }

  return (
    <section className="task-summary-bar" aria-label="Task status filters">
      <div className="relationship-filter" role="group" aria-label="Task status">
        {ALL_TASK_STATUSES.map((statusKey) => {
          const checked = !follow && selected.includes(statusKey);
          return (
            <label key={statusKey}>
              <input
                type="checkbox"
                checked={checked}
                disabled={checked && selected.length === 1}
                onChange={(event) => {
                  const base = follow ? [] : selected;
                  const next = event.target.checked
                    ? ALL_TASK_STATUSES.filter((item) => item === statusKey || base.includes(item))
                    : base.filter((item) => item !== statusKey);
                  updateStatuses(next.length ? next : [statusKey]);
                }}
              />{" "}
              {TASK_STATUS_LABELS[statusKey]}
            </label>
          );
        })}
        <label>
          <input
            type="checkbox"
            checked={follow}
            onChange={(event) => toggleWaiting(event.target.checked)}
          />{" "}
          Waiting / Follow-ups
        </label>
      </div>
      <TaskDueReminders
        key={`${entityType ?? ""}:${entityId ?? ""}`}
        entityType={entityType}
        entityId={entityId}
      />
    </section>
  );
}

function TaskDueReminders({
  entityType,
  entityId,
}: {
  entityType: string | null;
  entityId: string | null;
}) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const navigationState: unknown = useLocation().state;
  const pages = params.getAll("reminderPage");
  const cursor = pages.at(-1);

  function setPages(nextPages: string[]) {
    const next = new URLSearchParams(params);
    next.delete("reminderPage");
    nextPages.forEach((page) => next.append("reminderPage", page));
    setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
  }
  const result = useQuery({
    queryKey: scope.key("task-due-reminders", entityType, entityId, cursor),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tasks/due-reminders", {
          signal,
          params: {
            query: {
              cursor,
              ...(entityType && entityId
                ? { relatedEntityType: entityType, relatedEntityId: entityId }
                : {}),
            },
          },
        }),
      ),
  });
  if (result.isPending) return <p role="status">Loading due reminders…</p>;
  const data = result.data;
  const readError = result.error && (
    <div role="alert">
      <p>
        {data
          ? "Could not refresh due reminders. Showing the last loaded page."
          : "Due reminders unavailable."}
      </p>
      <button type="button" onClick={() => void result.refetch()}>
        Retry due reminders
      </button>
      {cursor && (
        <button type="button" onClick={() => setPages([])}>
          Back to first reminders page
        </button>
      )}
    </div>
  );
  if (!data?.matchingTotal && !cursor) return readError;
  if (!data) return readError;
  return (
    <section className="task-due-reminders" aria-label="Due reminders">
      <h3>Due reminders ({data.matchingTotal})</h3>
      {readError}
      <p>{entityId ? "For the selected related record" : "Across all tasks"}</p>
      <ul>
        {data.items.map((item) => (
          <li key={item.id}>
            <Link
              id={`due-task-reminder-${item.id}`}
              data-restore-record-focus
              to={`${workUrl("task", item.taskId)}&reminder=${item.id}#task-reminder-${item.id}`}
            >
              {item.taskTitle} ·{" "}
              <time dateTime={item.remindAtUtc}>
                {formatScheduledTime(item.remindAtUtc, item.reminderTimeZone)}
              </time>
            </Link>
          </li>
        ))}
      </ul>
      {(cursor || data?.nextCursor) && (
        <nav className="task-page-actions" aria-label="Due reminder pages">
          {cursor && (
            <button type="button" onClick={() => setPages(pages.slice(0, -1))}>
              Previous due reminders
            </button>
          )}
          <span>Page {pages.length + 1}</span>
          {data?.nextCursor && (
            <button type="button" onClick={() => setPages([...pages, data.nextCursor!])}>
              Next due reminders
            </button>
          )}
        </nav>
      )}
    </section>
  );
}
