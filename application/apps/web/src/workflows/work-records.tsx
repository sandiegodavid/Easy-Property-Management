import { useMutation, useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { CoverageLinks } from "../shared/coverage";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { ConversationDetail } from "../shared/source-detail";
import { formatHomeTime, formatScheduledTime } from "../shared/home-time";
import { leaseStatusLabel } from "../shared/leasing-status";
import { useFormTimeZone } from "../shared/form-time-zone";
import { MoneyFacts } from "./money-presentation";
import { QuoteComparison } from "./quote-context";
import { MaintenanceAppointment } from "./maintenance-appointment";
import { WorkJournal } from "./work-journal";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, workflowUrl } from "./command";
import { History, readResult } from "./reads";
import { TaskOutcome } from "./task-controls";
import { useRelatedRecordMeta } from "./task-related-record";
import { ReadableFacts } from "./readable-facts";
import { EvidenceItem } from "./evidence-item";

import { workUrl, type WorkKind } from "./work-links";
function humanWorkLabel(value: unknown) {
  return scalar(value)
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());
}
function taskDeadlineLabel(value: Record<string, unknown>) {
  if (!value.dueAtUtc) return "No due date";
  if (value.isAllDay && value.dueTimezone)
    return new Intl.DateTimeFormat(undefined, {
      dateStyle: "long",
      timeZone: scalar(value.dueTimezone),
    }).format(new Date(scalar(value.dueAtUtc)));
  return formatScheduledTime(scalar(value.dueAtUtc), scalar(value.dueTimezone, ""));
}
export async function loadWorkRecord(
  kind: WorkKind,
  id: string,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  switch (kind) {
    case "issue":
      return record(
        readResult(
          await api.GET("/api/maintenance-issues/{issue_id}", {
            signal,
            params: { path: { issue_id: id } },
          }),
        ),
      );
    case "communication":
      return record(
        readResult(
          await api.GET("/api/communications/{communication_id}", {
            signal,
            params: { path: { communication_id: id } },
          }),
        ),
      );
    case "task":
      return record(
        readResult(
          await api.GET("/api/tasks/{task_id}", { signal, params: { path: { task_id: id } } }),
        ),
      );
    case "concern":
      return record(
        readResult(
          await api.GET("/api/owner-concerns/{concern_id}", {
            signal,
            params: { path: { concern_id: id } },
          }),
        ),
      );
  }
}
export function workChildren(value: Record<string, unknown>, key: string) {
  return Array.isArray(value[key]) ? (value[key] as unknown[]).map(record) : [];
}
export function WorkRecord({ kind, id }: { kind: WorkKind; id: string }) {
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("work-record", kind, id),
    retry: false,
    queryFn: ({ signal }) => loadWorkRecord(kind, id, signal),
  });
  const value = result.data;
  const reminderZone = useFormTimeZone({}, value ?? {}, kind === "task" && !!value);
  const conversationTimes = ["createdAt", "updatedAt", "recordedAt"].filter(
    (key, index, keys) =>
      value?.[key] &&
      Date.parse(scalar(value[key])) !== Date.parse(scalar(value.occurredAtUtc)) &&
      !keys
        .slice(0, index)
        .some(
          (prior) =>
            value[prior] && Date.parse(scalar(value[prior])) === Date.parse(scalar(value[key])),
        ),
  );
  const active = value && ["open", "in_progress"].includes(scalar(value.status));
  return (
    <section
      aria-label="Work record"
      className={
        kind === "communication"
          ? "conversation-record"
          : kind === "issue"
            ? "issue-detail"
            : undefined
      }
    >
      <p>
        <ParentBackLink
          to={
            kind === "task"
              ? "/tasks"
              : kind === "communication"
                ? "/conversations"
                : kind === "concern"
                  ? "/maintenance?tab=concerns"
                  : "/maintenance"
          }
        >
          {kind === "issue"
            ? "← Back to Maintenance"
            : kind === "communication"
              ? "← Back to Conversations"
              : kind === "task"
                ? "← Back to Tasks"
                : "← Back to Owner concerns"}
        </ParentBackLink>
      </p>
      {result.isPending && <p role="status">Loading current record…</p>}
      {result.error && <p role="alert">Current record unavailable: {result.error.message}</p>}
      {value && (
        <>
          {kind === "issue" || kind === "task" ? (
            <header className="issue-detail-heading">
              <h2>{scalar(value.summary ?? value.subject ?? value.title)}</h2>
              <div className="issue-detail-badges">
                <span className="record-pill">{humanWorkLabel(value.status)}</span>
                <span className="record-pill">{humanWorkLabel(value.priority)}</span>
                {kind === "task" && !!value.isWaiting && (
                  <span className="record-pill">Waiting</span>
                )}
              </div>
            </header>
          ) : (
            <h2>{scalar(value.summary ?? value.subject ?? value.title)}</h2>
          )}
          {!!value.propertyId && kind !== "issue" && (
            <CoverageLinks propertyId={scalar(value.propertyId)} />
          )}
          {!!value.propertyId && kind !== "issue" && (
            <p>
              <Link to={`/properties/${scalar(value.propertyId)}/maintenance`}>
                Property context
              </Link>
            </p>
          )}
          {!!value.leaseId && (
            <p>
              <Link to={`/leases/${scalar(value.leaseId)}`}>Lease context</Link>
            </p>
          )}
          {!!value.ownerPartyId && (
            <p>
              <Link to={`/owners/${scalar(value.ownerPartyId)}/overview`}>Owner context</Link>
            </p>
          )}
          {kind === "task" && (
            <TaskDetailSections
              id={id}
              value={value}
              active={!!active}
              reminderZone={reminderZone}
              onMutated={() => {
                void result.refetch();
              }}
            />
          )}
          {kind === "communication" && (
            <>
              <ConversationDetail
                showTitle={false}
                showFullLink={false}
                item={{
                  id,
                  subject: scalar(value.subject),
                  body: scalar(value.body, ""),
                  occurredAtUtc: scalar(value.occurredAtUtc),
                  occurredTimezone: scalar(value.occurredTimezone),
                  channel: scalar(value.channel),
                  direction: scalar(value.direction),
                  status: scalar(value.status),
                  participants: workChildren(value, "participants").map((item) => ({
                    id: scalar(item.id),
                    partyId: scalar(item.partyId),
                    role: scalar(item.role),
                    partyDisplayName: scalar(item.partyDisplayName),
                    contactDisplayValue: scalar(item.contactDisplayValue, ""),
                  })),
                }}
              />
              {!!value.correctionReason && (
                <p className="conversation-correction">
                  <strong>Reason for correction:</strong> {scalar(value.correctionReason)}
                </p>
              )}
              <p className="conversation-record-note">
                This is a manual conversation record; nothing is sent.
              </p>
              <section className="conversation-record-actions" aria-label="Conversation actions">
                <CommandLinks
                  target={id}
                  collapsible={false}
                  asButtons
                  labels={{
                    "communication.patch": "Edit draft",
                    "communication.draft.record": "Record conversation",
                    "communication.correct": "Correct record",
                  }}
                  keys={
                    value.status === "draft"
                      ? ["communication.patch", "communication.draft.record"]
                      : value.status === "recorded"
                        ? ["communication.correct"]
                        : []
                  }
                />
                {value.status !== "superseded" && (
                  <Link
                    className="button-link"
                    to={`/tasks?workflow=task.create&relatedEntityType=communication&relatedEntityId=${id}`}
                  >
                    Add follow-up task
                  </Link>
                )}
              </section>
              {!!workChildren(value, "links").length && (
                <section className="conversation-related" aria-label="Related records">
                  <h3>Related records</h3>
                  <ul>
                    {workChildren(value, "links").map((item) => (
                      <li key={scalar(item.id)}>
                        <RelatedLink kind={scalar(item.entityType)} id={scalar(item.entityId)} />
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {!!workChildren(value, "followUpTasks").length && (
                <section className="conversation-related" aria-label="Follow-up tasks">
                  <h3>Follow-up tasks</h3>
                  <ul>
                    {workChildren(value, "followUpTasks").map((item) => (
                      <li key={scalar(item.id)}>
                        <Link to={workUrl("task", scalar(item.id))}>{scalar(item.title)}</Link> ·{" "}
                        {humanWorkLabel(item.status)}
                        {!!item.dueAtUtc && (
                          <p>
                            {formatScheduledTime(
                              scalar(item.dueAtUtc),
                              scalar(item.dueTimezone, ""),
                            )}
                          </p>
                        )}
                      </li>
                    ))}
                  </ul>
                </section>
              )}
              {(["supersedesCommunicationId", "supersededByCommunicationId"] as const).map(
                (key) =>
                  value[key] && (
                    <p key={key}>
                      {key === "supersedesCommunicationId"
                        ? "Corrects an earlier record:"
                        : "Replaced by a corrected record:"}{" "}
                      <Link to={workUrl("communication", scalar(value[key]))}>
                        Conversation history
                      </Link>
                    </p>
                  ),
              )}
              {conversationTimes.length > 0 && (
                <details className="conversation-record-details">
                  <summary>Record details</summary>
                  <dl className="conversation-detail-meta">
                    {conversationTimes.map(
                      (key) =>
                        !!value[key] &&
                        Date.parse(scalar(value[key])) !==
                          Date.parse(scalar(value.occurredAtUtc)) && (
                          <div key={key}>
                            <dt>
                              {key === "createdAt"
                                ? "Added to app"
                                : key === "updatedAt"
                                  ? "Last updated"
                                  : "Saved to app"}
                            </dt>
                            <dd>
                              <time dateTime={scalar(value[key])}>
                                {formatHomeTime(scalar(value[key]))}
                              </time>
                            </dd>
                          </div>
                        ),
                    )}
                  </dl>
                </details>
              )}
            </>
          )}
          {kind === "concern" && (
            <>
              <p>
                A concern records what an owner reported, not a confirmed property status. Follow-up
                completion does not resolve it.
              </p>
              <section className="record-detail-panel concern-detail-panel">
                <h3>Reported concern</h3>
                <ReadableFacts
                  value={value}
                  fields={[
                    "status",
                    "priority",
                    "concernType",
                    "ownerDisplayNameSnapshot",
                    "propertyDisplayNameSnapshot",
                    "spaceDisplayNameSnapshot",
                    "leaseDisplaySnapshot",
                    "tenantDisplayNameSnapshot",
                    "raisedAtUtc",
                    "propertyTimezoneSnapshot",
                    "observedOccupancyStatus",
                    "observedAvailabilityStatus",
                    "observedAvailableOn",
                    "resolutionSummary",
                    "dismissalReason",
                  ]}
                />
                {!!value.description && (
                  <p className="record-narrative">{scalar(value.description)}</p>
                )}
              </section>
              {value.status === "dismissed" && !record(value.successor).id && (
                <p>
                  <Link to={`${workflowUrl("owner_concern.create")}&replacesConcernId=${id}`}>
                    Correct dismissed concern context
                  </Link>
                </p>
              )}
              <details className="record-detail-block">
                <summary>Current property and lease information</summary>
                <ReadableFacts
                  value={{
                    ...record(value.currentSourceState),
                    ...(record(value.currentSourceState).leaseStatus
                      ? {
                          leaseStatus: leaseStatusLabel(
                            scalar(record(value.currentSourceState).leaseStatus),
                          ),
                        }
                      : {}),
                  }}
                  fields={[
                    "ownerDisplayName",
                    "propertyDisplayName",
                    "propertyStatus",
                    "spaceDisplayName",
                    "spaceStatus",
                    "occupancyStatus",
                    "availabilityStatus",
                    "availableOn",
                    "leaseStatus",
                    "leaseActualMoveOutOn",
                    "tenantDisplayName",
                    ...(value.tenantPartyId
                      ? ["tenantArchived", "tenantProfileActive", "tenantParticipationActive"]
                      : []),
                    ...(record(value.currentSourceState).ownerArchived ? ["ownerArchived"] : []),
                  ]}
                />
              </details>
              {!!value.originatingCommunicationId && (
                <p>
                  <Link to={workUrl("communication", scalar(value.originatingCommunicationId))}>
                    Originating conversation
                  </Link>{" "}
                  ·{" "}
                  {scalar(record(value.originatingCommunicationState).status, "State unavailable")}
                </p>
              )}
              {!!record(value.originatingCommunicationState).supersededByCommunicationId && (
                <p>
                  <Link
                    to={workUrl(
                      "communication",
                      scalar(
                        record(value.originatingCommunicationState).supersededByCommunicationId,
                      ),
                    )}
                  >
                    Corrected originating conversation
                  </Link>
                </p>
              )}
              <CommandLinks
                target={id}
                asButtons
                collapsible={false}
                keys={
                  active
                    ? [
                        "owner_concern.patch",
                        ...(value.status === "open" ? ["owner_concern.in_progress"] : []),
                        "owner_concern.resolved",
                        "owner_concern.dismissed",
                        "owner_concern.follow_up",
                      ]
                    : ["owner_concern.open"]
                }
              />
              <section className="record-detail-block">
                <h3>Follow-up tasks</h3>
                {!workChildren(value, "followUpTasks").length && (
                  <p>No follow-up tasks recorded.</p>
                )}
                {workChildren(value, "followUpTasks").map((item) => (
                  <div className="record-detail-row" key={scalar(item.id)}>
                    <Link to={workUrl("task", scalar(item.id))}>{scalar(item.title)}</Link> ·{" "}
                    {humanWorkLabel(item.status)}
                    <ReadableFacts value={item} fields={["dueAtUtc", "priority"]} />
                  </div>
                ))}
              </section>
              <section aria-label="Recent concern conversations">
                <p>
                  {scalar(value.linkedCommunicationCount, "0")} retained conversation links; recent
                  preview only.
                </p>
                {workChildren(value, "recentCommunications").map((item) => (
                  <p key={scalar(item.id)}>
                    <Link to={workUrl("communication", scalar(item.id))}>
                      {scalar(item.subject)}
                    </Link>{" "}
                    <span className="record-pill">{humanWorkLabel(item.status)}</span>
                  </p>
                ))}
              </section>
              {["predecessor", "successor"].map(
                (key) =>
                  record(value[key]).id && (
                    <p key={key}>
                      {key}:{" "}
                      <Link to={workUrl("concern", scalar(record(value[key]).id))}>
                        Related concern
                      </Link>
                    </p>
                  ),
              )}
            </>
          )}
          {kind === "issue" && (
            <IssueDetails
              value={value}
              active={!!active}
              onMutated={() => {
                void result.refetch();
              }}
            />
          )}
          {(kind === "issue" || kind === "concern") && (
            <>
              <section
                className={kind === "issue" ? "issue-detail-section" : undefined}
                aria-label="Linked conversations"
              >
                {kind === "issue" && <h3>Conversations</h3>}
                <Link
                  to={`/conversations?entityType=${kind === "issue" ? "maintenance_issue" : "owner_concern"}&entityId=${id}`}
                >
                  All linked conversations
                </Link>
                <p>
                  <Link
                    to={`${workflowUrl("communication.create")}&entityType=${kind === "issue" ? "maintenance_issue" : "owner_concern"}&entityId=${id}`}
                  >
                    Record linked conversation
                  </Link>
                </p>
                {workChildren(
                  value,
                  kind === "issue" ? "communications" : "recentCommunications",
                ).map((item) => (
                  <p key={scalar(item.id)}>
                    <Link to={workUrl("communication", scalar(item.id))}>
                      {scalar(item.subject)}
                    </Link>{" "}
                    <span className="record-pill">{humanWorkLabel(item.status)}</span>
                  </p>
                ))}
              </section>
            </>
          )}
          {kind !== "issue" && kind !== "task" && (
            <History
              presentation={kind === "communication" ? "timeline" : undefined}
              kind={
                {
                  concern: "owner_concern",
                  communication: "communication",
                }[kind]
              }
              id={id}
            />
          )}
        </>
      )}
    </section>
  );
}
function IssueDetails({
  value,
  active,
  onMutated,
}: {
  value: Record<string, unknown>;
  active: boolean;
  onMutated: () => void;
}) {
  const id = scalar(value.id);
  const navigate = useNavigate();
  const reporter = record(value.reporter);
  const transition = useMutation({
    mutationFn: async (action: "start" | "return_to_open") => {
      const body = {
        expectedRevision: Number(value.revision ?? 0),
        idempotencyKey: crypto.randomUUID(),
      };
      return readResult(
        action === "start"
          ? await api.POST("/api/maintenance-issues/{issue_id}/start", {
              params: { path: { issue_id: id } },
              body,
            })
          : await api.POST("/api/maintenance-issues/{issue_id}/return-to-open", {
              params: { path: { issue_id: id } },
              body,
            }),
      );
    },
    onSuccess: onMutated,
  });
  const sectionActions: Record<string, { label: string; to: string }> = {
    appointments: {
      label: "Schedule appointment",
      to: workflowUrl("maintenance.appointment.create", id),
    },
    assignments: {
      label: "Assign provider",
      to: workflowUrl("maintenance.assignment.create", id),
    },
    costContexts: {
      label: "Add cost note",
      to: workflowUrl("maintenance.cost.create", id),
    },
    expenseLinks: {
      label: "Record or link expense",
      to: workflowUrl("maintenance.expense.link", id),
    },
  };
  return (
    <>
      <IssueProperty propertyId={scalar(value.propertyId)} />
      <div className="issue-detail-summary">
        <dl className="issue-detail-facts">
          <div>
            <dt>Category</dt>
            <dd>
              {humanWorkLabel(value.category)}
              {value.categoryDetail ? ` · ${scalar(value.categoryDetail)}` : ""}
            </dd>
          </div>
          <div>
            <dt>Recorded</dt>
            <dd>{formatHomeTime(scalar(value.reportedAtUtc))}</dd>
          </div>
          <div>
            <dt>Reported by</dt>
            <dd>
              {reporter.subjectKind === "local_operator"
                ? "You"
                : scalar(reporter.displayName, "Name unavailable")}
              {reporter.role ? ` · ${humanWorkLabel(reporter.role)}` : ""}
            </dd>
          </div>
        </dl>
        <p className="issue-detail-description">{scalar(value.description)}</p>
        {!!value.resolutionSummary && (
          <p>
            <strong>Resolution:</strong> {scalar(value.resolutionSummary)}
          </p>
        )}
        {!!value.cancellationReason && (
          <p>
            <strong>Cancellation reason:</strong> {scalar(value.cancellationReason)}
          </p>
        )}
      </div>
      <div className="issue-detail-actions">
        {active && (
          <button
            type="button"
            disabled={transition.isPending}
            onClick={() => transition.mutate(value.status === "open" ? "start" : "return_to_open")}
          >
            {transition.isPending
              ? "Updating…"
              : value.status === "open"
                ? "Start work"
                : "Return to open"}
          </button>
        )}
        <CommandLinks
          target={id}
          title="Issue actions"
          asButtons
          collapsible={false}
          labels={{
            "maintenance.issue.patch": "Edit issue",
            "maintenance.issue.resolve": "Resolve issue",
            "maintenance.issue.cancel": "Cancel issue",
            "maintenance.issue.reopen": "Reopen issue",
          }}
          keys={
            active
              ? ["maintenance.issue.patch", "maintenance.issue.resolve", "maintenance.issue.cancel"]
              : ["maintenance.issue.reopen"]
          }
        />
      </div>
      {transition.error && <p role="alert">{transition.error.message}</p>}
      <div className="issue-detail-grid">
        {(active || !!workChildren(value, "tasks").length) && (
          <section className="issue-detail-section" aria-label="Follow-up tasks">
            <div className="record-detail-heading">
              <h3>Follow-up tasks</h3>
              {active && (
                <Link className="button-link" to={workflowUrl("maintenance.follow_up.create", id)}>
                  Add follow-up task
                </Link>
              )}
            </div>
            {workChildren(value, "tasks").length === 0 && (
              <p className="record-detail-note">No follow-up tasks yet.</p>
            )}
            {workChildren(value, "tasks").map((item) => (
              <article className="child-record-card issue-child-card" key={scalar(item.id)}>
                <header className="child-record-heading">
                  <h4>
                    <Link to={workUrl("task", scalar(item.id))}>{scalar(item.title)}</Link>
                  </h4>
                  <span className="record-pill">{humanWorkLabel(item.status)}</span>
                </header>
                <ReadableFacts value={item} fields={["dueAtUtc", "dueTimezone"]} />
                {!item.dueAtUtc && <p>No due date.</p>}
              </article>
            ))}
          </section>
        )}
        {[
          [
            "appointments",
            "Appointments",
            [
              "startsAtUtc",
              "endsAtUtc",
              "scheduledTimezone",
              "status",
              "purpose",
              "outcomeNote",
              "cancellationReason",
            ],
            ["maintenance.appointment.update", "maintenance.appointment.finish"],
          ],
          [
            "assignments",
            "Provider assignments",
            [
              "providerDisplayNameSnapshot",
              "assignedAt",
              "endedAt",
              "instructions",
              "endReason",
              "quoteId",
              "providerSelectionStatusSnapshot",
              "selectionReason",
              "avoidOverrideReason",
              "replacesAssignmentId",
              "currentPartyState",
              "currentProviderProfileState",
            ],
            ["maintenance.assignment.end"],
          ],
          [
            "costContexts",
            "Budget & cost notes",
            [
              "label",
              "contextKind",
              "amountMinor",
              "observedOn",
              "voidedAt",
              "voidReason",
              "sourceNote",
              "replacesCostContextId",
            ],
            ["maintenance.cost.void"],
          ],
          [
            "expenseLinks",
            "Linked paid expenses",
            ["expenseId", "archivedAt", "archiveReason"],
            ["maintenance.expense.archive"],
          ],
        ].map(([key, title, fields, actions]) => {
          const action = sectionActions[String(key)];
          const items = workChildren(value, String(key)).filter(
            (item) => key !== "expenseLinks" || !item.archivedAt,
          );
          return (
            <section key={String(key)} aria-label={String(title)} className="issue-detail-section">
              <div className="record-detail-heading">
                <h3>{String(title)}</h3>
                {active && action && (
                  <Link className="button-link" to={action.to}>
                    {action.label}
                  </Link>
                )}
              </div>
              <details open={items.length > 0}>
                <summary>{items.length ? `${items.length} recorded` : "None recorded"}</summary>
                {items.map((item) =>
                  key === "expenseLinks" ? (
                    <LinkedExpenseCard
                      key={scalar(item.id)}
                      issueId={id}
                      item={item}
                      active={active}
                    />
                  ) : (
                    (() => {
                      const cardActions = (
                        <>
                          {key === "assignments" && !item.endedAt && active && (
                            <button
                              type="button"
                              onClick={() => {
                                void navigate(
                                  `${workflowUrl("maintenance.assignment.create", id)}&replacesAssignmentId=${scalar(item.id)}`,
                                );
                              }}
                            >
                              Reassign provider
                            </button>
                          )}
                          {key === "costContexts" && !!item.voidedAt && active && (
                            <button
                              type="button"
                              onClick={() => {
                                void navigate(
                                  `${workflowUrl("maintenance.cost.create", id)}&replacesCostContextId=${scalar(item.id)}`,
                                );
                              }}
                            >
                              Replace cost note
                            </button>
                          )}
                          {active &&
                            !item.archivedAt &&
                            !item.voidedAt &&
                            !item.withdrawnAt &&
                            !item.endedAt &&
                            key === "appointments" &&
                            item.status === "scheduled" && (
                              <>
                                <Link
                                  className="button-link"
                                  to={`${workflowUrl("maintenance.appointment.finish", id, scalar(item.id))}&outcome=complete`}
                                >
                                  Complete
                                </Link>
                                <Link
                                  className="button-link"
                                  to={`${workflowUrl("maintenance.appointment.finish", id, scalar(item.id))}&outcome=cancel`}
                                >
                                  Cancel
                                </Link>
                                <Link
                                  className="button-link"
                                  to={workflowUrl(
                                    "maintenance.appointment.update",
                                    id,
                                    scalar(item.id),
                                  )}
                                >
                                  Reschedule
                                </Link>
                              </>
                            )}
                          {active &&
                            !item.archivedAt &&
                            !item.voidedAt &&
                            !item.withdrawnAt &&
                            !item.endedAt &&
                            key !== "appointments" && (
                              <CommandLinks
                                asButtons
                                collapsible={false}
                                labels={{
                                  "maintenance.assignment.end": "End assignment",
                                  "maintenance.cost.void": "Void",
                                }}
                                target={id}
                                child={scalar(item.id)}
                                keys={actions as string[]}
                                title={`Actions for ${scalar(item.label ?? item.purpose ?? item.providerDisplayNameSnapshot, String(title))}`}
                              />
                            )}
                        </>
                      );
                      return (
                        <article
                          key={scalar(item.id)}
                          id={key === "appointments" ? `appointment-${scalar(item.id)}` : undefined}
                          className={
                            key === "appointments"
                              ? "maintenance-appointment-card"
                              : "child-record-card issue-child-card"
                          }
                        >
                          {key !== "appointments" && (
                            <header className="child-record-heading">
                              <div className="child-record-title-group">
                                <h4>
                                  {key === "assignments"
                                    ? scalar(
                                        item.providerDisplayNameSnapshot,
                                        "Provider assignment",
                                      )
                                    : scalar(item.label, "Estimate or cost note")}
                                </h4>
                                <span className="record-pill">
                                  {item.archivedAt
                                    ? "Archived"
                                    : item.voidedAt
                                      ? "Voided"
                                      : item.endedAt
                                        ? "Ended"
                                        : "Active"}
                                </span>
                              </div>
                              <div className="child-record-actions">{cardActions}</div>
                            </header>
                          )}
                          {key === "costContexts" ? (
                            <MoneyFacts
                              value={{
                                ...item,
                                contextKind: scalar(item.contextKind)
                                  .replaceAll("_", " ")
                                  .replace(/^\w/, (letter) => letter.toUpperCase()),
                                ...(item.voidedAt
                                  ? { voidedAt: formatHomeTime(scalar(item.voidedAt)) }
                                  : {}),
                              }}
                              fields={(fields as string[]).filter(
                                (field) =>
                                  item[field] != null && field !== "label" && !field.endsWith("Id"),
                              )}
                            />
                          ) : key === "appointments" ? (
                            <MaintenanceAppointment item={item} actions={cardActions} />
                          ) : (
                            <ReadableFacts
                              value={item}
                              fields={(fields as string[]).filter(
                                (field) =>
                                  item[field] != null &&
                                  field !== "providerDisplayNameSnapshot" &&
                                  !field.endsWith("Id"),
                              )}
                            />
                          )}
                          <EvidenceLinks items={workChildren(item, "files")} issueId={id} />
                          <p>
                            <Link
                              state={{ returnTo: workUrl("issue", id) }}
                              to={`${workflowUrl("file.upload")}&entityType=${key === "appointments" ? "maintenance_appointment" : key === "assignments" ? "maintenance_assignment" : "maintenance_cost_context"}&entityId=${scalar(item.id)}&purpose=${key === "appointments" ? "appointment_document" : "supporting_document"}`}
                            >
                              Attach supporting document
                            </Link>
                          </p>
                        </article>
                      );
                    })()
                  ),
                )}
              </details>
            </section>
          );
        })}
      </div>
      <QuoteComparison
        id={id}
        active={active}
        documents={(quoteId) => (
          <EvidenceLinks
            items={workChildren(
              workChildren(value, "quotes").find((quote) => quote.id === quoteId) ?? {},
              "files",
            )}
            issueId={id}
          />
        )}
      />
      <section className="issue-detail-section">
        <WorkJournal id={id} addUrl={workflowUrl("maintenance.journal.record", id)} />
      </section>
      <section className="issue-detail-section" aria-label="Issue evidence">
        <h3>Photos and documents</h3>
        <p>
          <Link
            state={{ returnTo: workUrl("issue", id) }}
            to={`${workflowUrl("file.upload")}&entityType=maintenance_issue&entityId=${id}`}
          >
            Attach issue evidence
          </Link>
        </p>
        <EvidenceLinks items={workChildren(value, "files")} issueId={id} />
        {!workChildren(value, "files").some((item) => !item.archivedAt) && (
          <p>No issue evidence attached.</p>
        )}
      </section>
    </>
  );
}
function LinkedExpenseCard({
  issueId,
  item,
  active,
}: {
  issueId: string;
  item: Record<string, unknown>;
  active: boolean;
}) {
  const { scope } = useWorkspace();
  const expenseId = scalar(item.expenseId);
  const summary = record(item.expense);
  const detail = useQuery({
    queryKey: scope.key("linked-expense-detail", expenseId),
    enabled: !!expenseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expenses/{expense_id}", {
          signal,
          params: { path: { expense_id: expenseId } },
        }),
      ),
  });
  const expense = detail.data;
  const payeeName = expense?.payeeName ?? scalar(summary.payeeSnapshot, "Paid expense");
  const hasRefunds =
    Boolean(expense?.activeRefundedAmount) && expense?.activeRefundedAmount !== "0.00";
  const statusText = item.archivedAt
    ? "Unlinked"
    : humanWorkLabel(expense?.lifecycleStatus ?? summary.lifecycleStatus ?? "Linked");

  return (
    <article className="child-record-card issue-child-card">
      <header className="child-record-heading">
        <div className="child-record-title-group">
          <h4>
            <Link to={`/money?record=expense&id=${expenseId}`}>{payeeName}</Link>
          </h4>
          <span className="record-pill">{statusText}</span>
        </div>
        {active && !item.archivedAt && (
          <div className="child-record-actions">
            <CommandLinks
              asButtons
              collapsible={false}
              labels={{ "maintenance.expense.archive": "Unlink" }}
              target={issueId}
              child={scalar(item.id)}
              keys={["maintenance.expense.archive"]}
              title={`Actions for ${payeeName}`}
            />
          </div>
        )}
      </header>
      {expense?.description && <p className="record-narrative">{expense.description}</p>}
      {expense ? (
        <MoneyFacts
          value={{
            amount: expense.amount,
            activeRefundedAmount: expense.activeRefundedAmount,
            netAmount: expense.netAmount,
            paidOn: expense.paidOn,
            category: expense.category.displayName,
            reference: expense.reference,
            notes: expense.notes,
          }}
          fields={[
            ...(hasRefunds ? ["amount", "activeRefundedAmount", "netAmount"] : ["amount"]),
            "paidOn",
            "category",
            ...(expense.reference ? ["reference"] : []),
            ...(expense.notes ? ["notes"] : []),
          ]}
          labels={{
            amount: "Paid",
            activeRefundedAmount: "Refunded",
            netAmount: "Net expense",
            paidOn: "Paid on",
          }}
        />
      ) : (
        <MoneyFacts
          value={summary}
          fields={["netAmountMinor", "occurredOn"]}
          labels={{ netAmountMinor: "Paid", occurredOn: "Paid on" }}
        />
      )}
      {!!item.archivedAt && <ReadableFacts value={item} fields={["archivedAt", "archiveReason"]} />}
      <EvidenceLinks items={workChildren(item, "files")} />
    </article>
  );
}

function IssueProperty({ propertyId }: { propertyId: string }) {
  const { scope } = useWorkspace();
  const property = useQuery({
    queryKey: scope.key("portfolio-record", propertyId),
    enabled: !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  return (
    <p className="issue-detail-property">
      <Link to={`/properties/${propertyId}/maintenance`}>
        {property.data?.displayName ?? "View property maintenance"}
      </Link>
      {property.error && <span role="status"> · Property name unavailable</span>}
    </p>
  );
}
function TaskDetailSections({
  id,
  value,
  active,
  reminderZone,
  onMutated,
}: {
  id: string;
  value: Record<string, unknown>;
  active: boolean;
  reminderZone: { timeZone?: string; pending: boolean; error?: unknown };
  onMutated: () => void;
}) {
  const { scope } = useWorkspace();
  const revision = Number(value.revision ?? 0);
  const transition = useMutation({
    mutationFn: async (action: "start" | "reopen" | "clear_waiting") => {
      const idempotencyKey = crypto.randomUUID();
      if (action === "start") {
        return readResult(
          await api.POST("/api/tasks/{task_id}/start", {
            params: { path: { task_id: id } },
            body: { expectedRevision: revision, idempotencyKey },
          }),
        );
      }
      if (action === "reopen") {
        return readResult(
          await api.POST("/api/tasks/{task_id}/reopen", {
            params: { path: { task_id: id } },
            body: { expectedRevision: revision, idempotencyKey, confirmed: true },
          }),
        );
      }
      return readResult(
        await api.POST("/api/tasks/{task_id}/waiting/clear", {
          params: { path: { task_id: id } },
          body: { expectedRevision: revision, idempotencyKey, confirmed: true },
        }),
      );
    },
    onSuccess: onMutated,
  });

  return (
    <>
      <section className="record-detail-panel task-summary-panel" aria-label="Task details">
        <p className="task-deadline">
          <span>Deadline</span>
          <strong>{taskDeadlineLabel(value)}</strong>
        </p>
        {(value.isAllDay || value.taskDeadlineState !== "none" || Boolean(value.dueTimezone)) && (
          <p className="task-deadline-state">
            {[
              value.isAllDay ? "All-day" : "",
              value.taskDeadlineState !== "none" ? humanWorkLabel(value.taskDeadlineState) : "",
              value.dueTimezone ? scalar(value.dueTimezone) : "",
            ]
              .filter(Boolean)
              .join(" · ")}
          </p>
        )}
        {!!value.notes && <p className="record-narrative">{scalar(value.notes)}</p>}
        <RelatedLink kind={scalar(value.relatedEntityType)} id={scalar(value.relatedEntityId)} />
        <TaskOutcome value={value} />
        <div className="task-primary-actions">
          {active && value.status === "open" && (
            <button
              type="button"
              className="action-button"
              disabled={!scope.canWrite || transition.isPending}
              onClick={() => transition.mutate("start")}
            >
              {transition.isPending && transition.variables === "start" ? "Starting…" : "Start"}
            </button>
          )}
          {!active && (
            <button
              type="button"
              className="action-button"
              disabled={!scope.canWrite || transition.isPending}
              onClick={() => transition.mutate("reopen")}
            >
              {transition.isPending && transition.variables === "reopen"
                ? "Reopening…"
                : "Reopen task"}
            </button>
          )}
          {active && (
            <CommandLinks
              target={id}
              asButtons
              collapsible={false}
              title="Task actions"
              labels={{
                "task.complete": "Complete task",
                "task.edit": "Edit",
                "task.cancel": "Cancel task",
              }}
              keys={["task.complete", "task.edit", "task.cancel"]}
            />
          )}
          <TaskDeleteAction id={id} status={scalar(value.status, "")} />
        </div>
        {transition.error && <p role="alert">{transition.error.message}</p>}
      </section>
      {(active || !!value.isWaiting) && (
        <section className="child-record-card" aria-label="Waiting and follow-up">
          <header className="person-detail-section-heading">
            <h3>Waiting and follow-up</h3>
            {active && (
              <div className="task-primary-actions">
                <CommandLinks
                  target={id}
                  asButtons
                  collapsible={false}
                  title="Waiting actions"
                  labels={{
                    "task.waiting.set": value.isWaiting ? "Update waiting" : "Mark as waiting",
                    "task.waiting.reschedule": "Reschedule follow-up",
                  }}
                  keys={
                    value.isWaiting
                      ? ["task.waiting.set", "task.waiting.reschedule"]
                      : ["task.waiting.set"]
                  }
                />
                {!!value.isWaiting && (
                  <button
                    type="button"
                    className="action-button"
                    disabled={!scope.canWrite || transition.isPending}
                    onClick={() => transition.mutate("clear_waiting")}
                  >
                    {transition.isPending && transition.variables === "clear_waiting"
                      ? "Clearing…"
                      : "Clear waiting"}
                  </button>
                )}
              </div>
            )}
          </header>
          {value.isWaiting ? (
            <>
              <ReadableFacts
                value={value}
                fields={["waitingForLabel", "followUpAt", "followUpTimezone", "followUpState"]}
              />
              {!value.followUpAt && <p>Follow-up not scheduled.</p>}
            </>
          ) : (
            <p className="record-detail-note">Not waiting on anyone.</p>
          )}
        </section>
      )}
      <TaskReminders
        id={id}
        revision={revision}
        active={active}
        timeZone={reminderZone.pending || reminderZone.error ? undefined : reminderZone.timeZone}
        pending={reminderZone.pending}
        unavailable={!!reminderZone.error}
        onMutated={onMutated}
      />
    </>
  );
}
function TaskDeleteAction({ id, status }: { id: string; status: string }) {
  const { scope } = useWorkspace();
  const reminders = useQuery({
    queryKey: scope.key("task-reminders", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tasks/{task_id}/reminders", {
          signal,
          params: { path: { task_id: id }, query: { limit: 100 } },
        }),
      ),
  });
  if (status !== "open") return null;
  if (reminders.isPending || reminders.data?.some((item) => item.status !== "dismissed"))
    return null;
  return (
    <CommandLinks
      target={id}
      asButtons
      collapsible={false}
      labels={{ "task.delete": "Delete" }}
      keys={["task.delete"]}
      title="Delete task"
    />
  );
}
function TaskReminders({
  id,
  revision,
  active,
  timeZone,
  pending,
  unavailable,
  onMutated,
}: {
  id: string;
  revision: number;
  active: boolean;
  timeZone?: string;
  pending: boolean;
  unavailable: boolean;
  onMutated: () => void;
}) {
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("task-reminders", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tasks/{task_id}/reminders", {
          signal,
          params: { path: { task_id: id }, query: { limit: 100 } },
        }),
      ),
  });
  const reminderAction = useMutation({
    mutationFn: async ({
      reminderId,
      kind,
    }: {
      reminderId: string;
      kind: "acknowledge" | "dismiss";
    }) => {
      const body = {
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
        confirmed: true,
      };
      return readResult(
        kind === "acknowledge"
          ? await api.POST("/api/tasks/{task_id}/reminders/{reminder_id}/acknowledge", {
              params: { path: { task_id: id, reminder_id: reminderId } },
              body,
            })
          : await api.POST("/api/tasks/{task_id}/reminders/{reminder_id}/dismiss", {
              params: { path: { task_id: id, reminder_id: reminderId } },
              body,
            }),
      );
    },
    onSuccess: () => {
      void result.refetch();
      onMutated();
    },
  });
  return (
    <section className="record-detail-block" aria-label="Task reminders" id="task-reminders">
      <header className="person-detail-section-heading">
        <h3>Reminders</h3>
        {active && (
          <CommandLinks
            target={id}
            asButtons
            collapsible={false}
            title="Reminder actions"
            labels={{ "task.reminder.add": "Add reminder" }}
            keys={["task.reminder.add"]}
          />
        )}
      </header>
      {result.error && <p role="alert">Reminders unavailable: {result.error.message}</p>}
      {reminderAction.error && <p role="alert">{reminderAction.error.message}</p>}
      {result.isPending && <p role="status">Loading reminders…</p>}
      {result.data?.length === 0 && <p>No reminders scheduled.</p>}
      {result.data?.length === 100 && (
        <p>Showing the first 100 reminders; this is not the complete history.</p>
      )}
      {result.data?.map((item) => (
        <article className="child-record-card task-reminder-card" key={item.id}>
          <header className="child-record-heading">
            <h4>
              Reminder ·{" "}
              {pending
                ? "Loading property time…"
                : unavailable
                  ? "Property time unavailable"
                  : formatScheduledTime(item.remindAtUtc, timeZone)}
            </h4>
            <span className="record-pill">{humanWorkLabel(item.status)}</span>
          </header>
          <ReadableFacts value={item} fields={["acknowledgedAtUtc", "dismissedAtUtc"]} />
          {active && item.status === "pending" && (
            <div className="task-primary-actions">
              <button
                type="button"
                className="action-button"
                disabled={!scope.canWrite || reminderAction.isPending}
                onClick={() => reminderAction.mutate({ reminderId: item.id, kind: "acknowledge" })}
              >
                Acknowledge
              </button>
              <button
                type="button"
                className="action-button"
                disabled={!scope.canWrite || reminderAction.isPending}
                onClick={() => reminderAction.mutate({ reminderId: item.id, kind: "dismiss" })}
              >
                Dismiss
              </button>
            </div>
          )}
        </article>
      ))}
    </section>
  );
}
function EvidenceLinks({ items, issueId }: { items: Record<string, unknown>[]; issueId?: string }) {
  return (
    <section aria-label="Evidence references">
      {items
        .filter((item) => !item.archivedAt)
        .map((item) => (
          <EvidenceItem
            key={scalar(item.id)}
            name={scalar(item.originalName, "Supporting document")}
            state={item.available === false ? "Unavailable" : scalar(item.storageState, "")}
          >
            <Link to={`/money?file=${scalar(item.fileId)}`}>
              Review evidence metadata: {scalar(item.originalName)}
            </Link>
            {item.available === false && " · Content unavailable; opening disabled"}
            {issueId && (
              <Link
                to={`/maintenance?workflow=file.link.archive&target=${scalar(item.id)}&issueId=${issueId}`}
              >
                Archive evidence association
              </Link>
            )}
          </EvidenceItem>
        ))}
    </section>
  );
}
function RelatedLink({ kind, id }: { kind: string; id: string }) {
  const meta = useRelatedRecordMeta(kind, id);
  if (!id) return null;
  const fallbackUrl =
    kind === "maintenance_issue"
      ? workUrl("issue", id)
      : kind === "owner_concern"
        ? workUrl("concern", id)
        : kind === "task"
          ? workUrl("task", id)
          : kind === "property"
            ? `/properties/${id}/overview`
            : kind === "lease"
              ? `/leases/${id}`
              : kind === "party"
                ? `/parties?identity=${id}`
                : kind === "rent_receipt"
                  ? `/money?record=receipt&id=${id}`
                  : kind === "rent_expectation"
                    ? `/money?record=expectation&id=${id}`
                    : kind === "prepaid_check"
                      ? `/money?record=check&id=${id}`
                      : kind === "expense"
                        ? `/money?record=expense&id=${id}`
                        : kind === "deposit_account"
                          ? `/money?record=deposit&id=${id}`
                          : kind === "deposit_settlement"
                            ? `/money?record=settlement&id=${id}`
                            : kind === "intake_source"
                              ? `/conversations?intake=true&source=${id}`
                              : null;
  const url = meta.data?.url ?? fallbackUrl;
  const kindLabel = kind.replaceAll("_", " ");
  const displayName = meta.data?.label;
  const leaseId = meta.data?.leaseId;
  return url ? (
    <p>
      Related {kindLabel}: <Link to={url}>{displayName ?? `View ${kindLabel}`}</Link>
      {leaseId && (
        <>
          {" · "}
          <Link to={`/leases/${leaseId}`}>View lease</Link>
        </>
      )}
    </p>
  ) : (
    <p>
      Related {kindLabel}: {displayName ?? id}
    </p>
  );
}
