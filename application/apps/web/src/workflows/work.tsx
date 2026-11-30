import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { filterFormData } from "../shared/instant-filter";
import { useQuery } from "@tanstack/react-query";
import { PageAsOf } from "../shared/page-as-of";
import {
  IssueStatusCheckboxes,
  MaintenanceFilters,
  MaintenancePropertyFilter,
  parseIssueStatuses,
  serializeIssueStatuses,
  type IssueStatus,
} from "./maintenance-context";
import { ConcernFilters } from "./concern-filters";
import { MaintenanceEvidenceArchive } from "./maintenance-evidence";
import { useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { AttentionQueue } from "@epm/ui";
import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks } from "./command";
import { TaskCompletion, TaskOutcome } from "./task-controls";
import { readResult } from "./reads";
import { WorkCommand } from "./work-command";
import { WorkRecord } from "./work-records";
import { workUrl, type WorkKind } from "./work-links";
import { IntakeWorkspace } from "./intake";
import { formatHomeTime, formatHomeSchedule, formatScheduledTime } from "../shared/home-time";

export function WorkWorkspace({ kind = "issue" }: { kind?: WorkKind }) {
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
      className={current === "issue" ? "maintenance-directory" : undefined}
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
          <Link
            className="concern-create-link"
            to={`/maintenance?workflow=owner_concern.create${params.get("ownerId") ? `&ownerId=${encodeURIComponent(params.get("ownerId")!)}` : ""}`}
          >
            Record concern
          </Link>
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
          <h2>
            {current === "communication" ? "Conversations" : "Maintenance and owner concerns"}
          </h2>
          <p>
            Recording a conversation does not send a message. Completing a task or appointment does
            not resolve an issue or verify physical work.
          </p>
          <nav className="page-tabs" aria-label="Work views">
            <Link to="/maintenance">Issues</Link>{" "}
            <Link to="/maintenance?tab=concerns">Owner concerns</Link>{" "}
            <Link
              to="/conversations"
              aria-current={current === "communication" ? "page" : undefined}
            >
              Conversations
            </Link>{" "}
            <Link to="/conversations?intake=true">Retained sources</Link>{" "}
            <Link to="/tasks">Tasks</Link>
          </nav>
        </>
      )}
      {(current === "issue" || current === "concern") && (
        <nav className="page-tabs" aria-label="Maintenance views">
          <Link to="/maintenance" aria-current={current === "issue" ? "page" : undefined}>
            Issues
          </Link>
          <Link
            to="/maintenance?tab=concerns"
            aria-current={current === "concern" ? "page" : undefined}
          >
            Owner concerns
          </Link>
        </nav>
      )}
      <WorkDirectory key={current} kind={current} />
    </section>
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
  const propertyId = params.get("propertyId") ?? undefined;
  const entityType = params.get("entityType") ?? undefined;
  const entityId = params.get("entityId") ?? undefined;
  const follow = kind === "task" && params.get("followUps") === "true";
  const priority = params.get("priority") ?? undefined;
  const due = params.get("due") ?? undefined;
  const selectedIssueStatuses = kind === "issue" ? parseIssueStatuses(status) : [];
  const apiIssueStatus = selectedIssueStatuses.length === 1 ? selectedIssueStatuses[0] : undefined;
  const result = useQuery({
    queryKey: scope.key("work-directory", kind, params.toString()),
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
                  status: apiIssueStatus,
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
                  spaceId: params.get("spaceId") ?? undefined,
                  leaseId: params.get("leaseId") ?? undefined,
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
                  propertyId,
                  entityType,
                  entityId,
                  cursor,
                  pageSize: 25,
                  status: status as "draft" | "recorded" | "superseded" | undefined,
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
                      status,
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
  return (
    <section aria-label="Work directory">
      {kind === "communication" && <CommandLinks keys={["communication.create"]} />}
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
        <ConcernFilters key={params.toString()} />
      ) : (
        <DynamicFilterForm
          key={filterReset}
          onReset={
            kind === "issue"
              ? (event) => {
                  event.preventDefault();
                  setParams(
                    {},
                    {
                      state: navigationState,
                      replace: true,
                      preventScrollReset: true,
                      flushSync: true,
                    },
                  );
                  setFilterReset((value) => value + 1);
                }
              : undefined
          }
          className={kind === "issue" ? "maintenance-directory-filters" : undefined}
          aria-label={kind === "issue" ? "Maintenance filters" : undefined}
          onSubmit={(event) => {
            event.preventDefault();
            const data = filterFormData(event.currentTarget);
            const next = new URLSearchParams(params);
            next.delete("cursor");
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
            ]) {
              const raw = data.get(key);
              const value = typeof raw === "string" ? raw : "";
              if (value) next.set(key, value);
              else next.delete(key);
            }
            setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
          }}
        >
          {kind === "issue" ? (
            <input type="hidden" name="status" value={status ?? ""} />
          ) : (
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
          {(kind === "issue" || kind === "communication") && (
            <MaintenancePropertyFilter key={propertyId ?? "all"} />
          )}
          {kind === "issue" && <MaintenanceFilters />}
          {kind === "communication" && (
            <>
              <label>
                Related entity type
                <input name="entityType" defaultValue={entityType} />
              </label>
              <label>
                Related entity ID
                <input name="entityId" defaultValue={entityId} />
              </label>
            </>
          )}
          {kind === "communication" && (
            <>
              {[
                ["direction", "Direction", ["inbound", "outbound", "internal"]],
                ["channel", "Channel", ["phone", "email", "sms", "in_person", "letter", "other"]],
                [
                  "linkedTaskStatus",
                  "Follow-up Task status",
                  ["open", "in_progress", "completed", "cancelled"],
                ],
              ].map(([key, title, options]) => (
                <label key={key as string}>
                  {title}
                  <select name={key as string} defaultValue={params.get(key as string) ?? ""}>
                    <option value="">Any</option>
                    {(options as string[]).map((option) => (
                      <option key={option} value={option}>
                        {workLabel(option)}
                      </option>
                    ))}
                  </select>
                </label>
              ))}
              {[
                ["partyId", "Participant Party ID"],
                ["spaceId", "Space ID"],
                ["leaseId", "Lease ID"],
              ].map(([key, title]) => (
                <label key={key}>
                  {title}
                  <input name={key} maxLength={36} defaultValue={params.get(key) ?? ""} />
                </label>
              ))}
              <label>
                Recorded from (stored local date)
                <input
                  type="date"
                  name="occurredOnOrAfter"
                  defaultValue={params.get("occurredOnOrAfter") ?? ""}
                />
              </label>
              <label>
                Recorded to (stored local date)
                <input
                  type="date"
                  name="occurredOnOrBefore"
                  defaultValue={params.get("occurredOnOrBefore") ?? ""}
                />
              </label>
            </>
          )}
          {kind === "task" && (
            <>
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
              {(entityType || entityId) && (
                <button
                  type="button"
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    next.delete("entityType");
                    next.delete("entityId");
                    next.delete("cursor");
                    setParams(next, {
                      state: navigationState,
                      replace: true,
                      preventScrollReset: true,
                    });
                  }}
                >
                  Clear related record filter
                </button>
              )}
            </>
          )}
        </DynamicFilterForm>
      )}
      {result.isPending && (
        <p role="status">
          {kind === "issue" ? "Loading maintenance issues…" : "Loading work records…"}
        </p>
      )}
      {result.error && <p role="alert">Records unavailable: {result.error.message}</p>}
      {kind === "issue" && result.error && (
        <button type="button" onClick={() => void result.refetch()}>
          Retry loading issues
        </button>
      )}
      {result.data &&
        (() => {
          const visibleItems =
            kind === "issue"
              ? result.data.items.filter((item) =>
                  selectedIssueStatuses.includes(item.status as IssueStatus),
                )
              : result.data.items;
          return (
            <>
              {"matchingTotal" in result.data && (
                <p>{String(result.data.matchingTotal)} matching follow-ups</p>
              )}
              {"asOf" in result.data && <PageAsOf asOf={String(result.data.asOf)} />}
              {visibleItems.length === 0 && (
                <p className={kind === "issue" ? "maintenance-directory-empty" : undefined}>
                  {kind === "issue"
                    ? "No maintenance issues match these filters."
                    : kind === "task"
                      ? "No tasks match these filters."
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
                        <p>
                          Task deadline:{" "}
                          {record(item).dueAtUtc
                            ? formatScheduledTime(
                                scalar(record(item).dueAtUtc),
                                scalar(record(item).dueTimezone, ""),
                              )
                            : "Not recorded"}
                        </p>
                        <p>Priority: {workLabel(scalar(record(item).priority))}</p>
                        <Link to={workUrl("task", item.id)}>Review task and follow-up</Link>
                      </>
                    ),
                  }))}
                />
              ) : (
                <ul className={kind === "issue" ? "maintenance-issue-grid" : "work-directory-grid"}>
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
                      ) : (
                        <article className="work-directory-card">
                          <header className="work-directory-card-heading">
                            <h3>
                              <Link to={workUrl(kind, item.id)}>
                                {scalar(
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
                              <TaskCompletion
                                value={record(item)}
                                onMutated={() => {
                                  void result.refetch();
                                }}
                              />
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
                    next.set("cursor", result.data.nextCursor!);
                    setParams(next, { state: navigationState, preventScrollReset: true });
                  }}
                >
                  {kind === "issue"
                    ? "Next issues"
                    : kind === "task"
                      ? "Next tasks"
                      : "Next work page"}
                </button>
              )}
              {cursor && (
                <button
                  onClick={() => {
                    const next = new URLSearchParams(params);
                    next.delete("cursor");
                    setParams(next, { state: navigationState, preventScrollReset: true });
                  }}
                >
                  {kind === "issue" || kind === "task" ? "Back to first page" : "First work page"}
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
          [
            "Due",
            value.dueAtUtc
              ? formatScheduledTime(scalar(value.dueAtUtc), scalar(value.dueTimezone, ""))
              : "No due date",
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
            ["Priority", workLabel(scalar(value.priority))],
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
    </dl>
  );
}

function TaskSummaryBar() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const location = useLocation();
  const navigationState: unknown = location.state;
  const follow = params.get("followUps") === "true";
  const status = params.get("status") ?? "";
  const due = params.get("due") ?? "";
  const result = useQuery({
    queryKey: scope.key("task-work-summary"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tasks/summary", { signal, params: { query: { limitPerBucket: 10 } } }),
      ),
  });
  function selectView(view: "all" | "open" | "in_progress" | "waiting" | "completed") {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("due");
    next.delete("state");
    if (view === "waiting") {
      next.set("followUps", "true");
      next.delete("status");
    } else if (view === "all") {
      next.delete("followUps");
      next.delete("status");
    } else {
      next.delete("followUps");
      next.set("status", view);
    }
    setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
  }
  function toggleDue(bucket: "overdue" | "today" | "next7days") {
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("followUps");
    next.delete("state");
    if (status === "completed" || status === "cancelled") next.delete("status");
    if (due === bucket && !follow) next.delete("due");
    else next.set("due", bucket);
    setParams(next, { state: navigationState, replace: true, preventScrollReset: true });
  }
  const activeView = follow
    ? "waiting"
    : status === "open" || status === "in_progress" || status === "completed"
      ? status
      : "all";
  return (
    <section className="task-summary-bar" aria-label="Task views and deadlines">
      <div className="task-view-pills" role="group" aria-label="Task view">
        {(
          [
            ["all", "All tasks"],
            ["open", "Open"],
            ["in_progress", "In progress"],
            ["waiting", "Waiting"],
            ["completed", "Completed"],
          ] as const
        ).map(([key, label]) => (
          <button
            key={key}
            type="button"
            className="task-filter-chip"
            aria-pressed={activeView === key}
            onClick={() => selectView(key)}
          >
            {label}
          </button>
        ))}
      </div>
      {result.data && (
        <>
          <PageAsOf asOf={result.data.asOf} priority={1} />
          <div className="task-deadline-chips" role="group" aria-label="Deadline summary">
            {(
              [
                ["overdue", "Overdue", result.data.overdueTotal],
                ["today", "Due today", result.data.todayTotal],
                ["next7days", "Next 7 days", result.data.next7daysTotal],
              ] as const
            ).map(([bucket, label, total]) => (
              <button
                key={bucket}
                type="button"
                className="task-filter-chip"
                data-attention={bucket === "overdue" && total > 0 ? "true" : undefined}
                aria-pressed={!follow && due === bucket}
                onClick={() => toggleDue(bucket)}
              >
                {label} ({total})
              </button>
            ))}
          </div>
          {result.data.dueRemindersTotal > 0 && (
            <div className="task-due-reminders" aria-label="Due reminders">
              <strong>Due reminders ({result.data.dueRemindersTotal}):</strong>{" "}
              {result.data.dueReminders.map((item, index) => (
                <span key={item.id}>
                  {index > 0 ? " · " : ""}
                  <Link to={workUrl("task", item.taskId)}>{item.taskTitle}</Link> (
                  <time dateTime={item.remindAtUtc}>
                    {formatHomeSchedule({ at: item.remindAtUtc })}
                  </time>
                  )
                </span>
              ))}
            </div>
          )}
        </>
      )}
    </section>
  );
}
