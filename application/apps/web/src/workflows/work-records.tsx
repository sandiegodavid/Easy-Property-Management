import type { components } from "@epm/contracts/generated";
import { useEffect, useRef, useState, type ReactNode } from "react";
import { findExpenseReplacement } from "./expense-form-values";

import { ConcernNextStep } from "./concern-next-step";
import {
  ConcernFiles,
  LinkConcernConversation,
  UnlinkConcernConversation,
} from "./concern-evidence";
import { useMutation, useQuery, type UseQueryResult } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { CoverageLinks } from "../shared/coverage";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { ConversationDetail } from "../shared/source-detail";
import { formatHomeTime, formatScheduledTime } from "../shared/home-time";
import { leaseStatusLabel } from "../shared/leasing-status";
import { useFormTimeZone } from "../shared/form-time-zone";
import { MoneyFacts, cents } from "./money-presentation";
import { formatUsd } from "../shared/presentation";
import { QuoteComparison } from "./quote-context";
import { MaintenanceAppointment } from "./maintenance-appointment";
import { WorkJournal } from "./work-journal";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useCapability } from "../app/capabilities";
import { CommandLinks, workflowUrl } from "./command";
import { History, readResult } from "./reads";
import { TaskOutcome, taskDeadlineLabel } from "./task-controls";
import { RelatedRecordMissing, useRelatedRecordMeta } from "./task-related-record";
import { prepaidCheckNextStep } from "./check-context";
import { ReadableFacts } from "./readable-facts";
import { EvidenceItem, evidenceStates } from "./evidence-item";

import { workUrl, type WorkKind } from "./work-links";
function RecordDisclosure({ count, children }: { count: number; children: ReactNode }) {
  const [open, setOpen] = useState(count > 0);
  if (count === 0) {
    return <p className="record-detail-note">None recorded.</p>;
  }
  return (
    <div className="record-disclosure">
      <button
        type="button"
        className="record-disclosure-toggle"
        aria-expanded={open}
        onClick={() => setOpen((current) => !current)}
      >
        {`${count} recorded`}
      </button>
      {open && children}
    </div>
  );
}

function humanWorkLabel(value: unknown) {
  return scalar(value)
    .replaceAll("_", " ")
    .replace(/^./, (letter) => letter.toUpperCase());
}
export async function loadWorkRecord(
  kind: WorkKind,
  id: string,
  signal?: AbortSignal,
  earlierOffset = 0,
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
            params: { path: { communication_id: id }, query: { earlierOffset } },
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
  const [page, setPage] = useState({ id, offset: 0 });
  const earlierOffset = page.id === id ? page.offset : 0;
  const result = useQuery({
    queryKey: scope.key("work-record", kind, id, earlierOffset),
    retry: false,
    queryFn: ({ signal }) => loadWorkRecord(kind, id, signal, earlierOffset),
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
  const origins = useQuery({
    queryKey: scope.key("concern-conversation-origins", id),
    enabled:
      kind === "communication" &&
      scope.canWrite &&
      value?.status === "recorded" &&
      value.direction === "inbound",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/owner-concerns/conversation-origins/{communication_id}", {
          signal,
          params: { path: { communication_id: id } },
        }),
      ),
  });
  const [conversationPage, setConversationPage] = useState({ id, offset: 0 });
  const offset = conversationPage.id === id ? conversationPage.offset : 0;
  const conversationsHeading = useRef<HTMLHeadingElement>(null);
  const [unlinkedConcern, setUnlinkedConcern] = useState<string>();
  const laterConversations = useQuery({
    queryKey: scope.key("concern-linked-conversations", id, offset),
    enabled: kind === "concern" && offset > 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/owner-concerns/{concern_id}/conversations", {
          signal,
          params: { path: { concern_id: id }, query: { offset } },
        }),
      ),
  });
  function concernFromConversation(origin: { propertyId: string; ownerId: string }) {
    return `/maintenance?${new URLSearchParams({
      workflow: "owner_concern.create",
      propertyId: origin.propertyId,
      ownerId: origin.ownerId,
      originatingCommunicationId: id,
    })}`;
  }
  const active = value && ["open", "in_progress"].includes(scalar(value.status));
  const checkTask = kind === "task" && active && value.relatedEntityType === "prepaid_check";
  const checkMeta = useRelatedRecordMeta(
    checkTask ? "prepaid_check" : "",
    checkTask ? scalar(value.relatedEntityId) : "",
  );
  const check = checkMeta.data?.check;
  const title =
    check?.reminderTaskId === id && check.reminderReviewTitle
      ? check.reminderReviewTitle
      : checkTask && !check && value.title === "Deposit prepaid check"
        ? "Review prepaid check"
        : scalar(value?.summary ?? value?.subject ?? value?.title);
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
      {result.error && (
        <div role="alert">
          <p>
            {value
              ? "Could not refresh this record. Showing the last loaded details."
              : `Current record unavailable: ${result.error.message}`}
          </p>
          {(kind === "concern" || kind === "communication" || kind === "task") && (
            <button type="button" onClick={() => void result.refetch()}>
              {kind === "task"
                ? "Retry task"
                : kind === "communication"
                  ? "Retry conversation"
                  : "Retry concern"}
            </button>
          )}
        </div>
      )}
      {value && (
        <>
          {kind === "issue" || kind === "task" || kind === "concern" ? (
            <header className="issue-detail-heading">
              <h2>{title}</h2>
              <div className="issue-detail-badges">
                <span className="record-pill">{humanWorkLabel(value.status)}</span>
                {(kind !== "concern" || value.priority !== "normal") && (
                  <span className="record-pill">{humanWorkLabel(value.priority)}</span>
                )}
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
              key={id}
              id={id}
              value={value}
              active={!!active}
              reminderZone={reminderZone}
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
                {origins.data?.length === 1 && (
                  <Link className="button-link" to={concernFromConversation(origins.data[0])}>
                    Record owner concern
                  </Link>
                )}
                {origins.data && origins.data.length > 1 && (
                  <details>
                    <summary>Record owner concern</summary>
                    <ul>
                      {origins.data.map((origin) => (
                        <li key={`${origin.propertyId}:${origin.ownerId}`}>
                          <Link to={concernFromConversation(origin)}>
                            {origin.propertyName} · {origin.ownerName}
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </details>
                )}
                {origins.isError && (
                  <button type="button" onClick={() => void origins.refetch()}>
                    Retry owner concern options
                  </button>
                )}
                {scope.canWrite && value.status === "recorded" && (
                  <Link
                    className="button-link"
                    to={`/tasks?workflow=task.create&relatedEntityType=communication&relatedEntityId=${id}`}
                  >
                    Add follow-up task
                  </Link>
                )}
                {scope.canWrite && value.status === "draft" && (
                  <DiscardConversationDraft
                    key={id}
                    id={id}
                    revision={Number(value.revision)}
                    onDiscarded={() => void result.refetch()}
                  />
                )}
              </section>
              {!!workChildren(value, "links").length && (
                <section className="conversation-related" aria-label="Related records">
                  <h3>Related records</h3>
                  <ul>
                    {workChildren(value, "links").map((item) => (
                      <li key={scalar(item.id)}>
                        <RelatedLink
                          kind={scalar(item.entityType)}
                          id={scalar(item.entityId)}
                          renewalLeaseId={scalar(record(item.context).leaseId) || undefined}
                          intakeLabel={
                            record(item.context).sourceKind
                              ? `${humanWorkLabel(record(item.context).sourceKind)} · ${formatHomeTime(scalar(record(item.context).occurredAtUtc))}`
                              : undefined
                          }
                        />
                        {!!record(item.context).supersededBySourceId && (
                          <Link
                            to={`/conversations?intake=true&source=${scalar(record(item.context).supersededBySourceId)}`}
                          >
                            View replacement source
                          </Link>
                        )}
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
                        <Link to={workUrl("task", scalar(item.id))}>{scalar(item.title)}</Link>{" "}
                        <span className="record-pill">{humanWorkLabel(item.status)}</span>
                        {!!item.dueAtUtc && (
                          <p className="record-detail-note">
                            Due:{" "}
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
              {(earlierOffset > 0 || !!workChildren(value, "earlierFollowUpTasks").length) && (
                <section
                  className="conversation-related"
                  aria-label="Follow-up tasks from earlier versions"
                >
                  <h3>Open follow-ups from earlier versions</h3>
                  {earlierOffset > 0 && (
                    <button onClick={() => setPage({ id, offset: earlierOffset - 50 })}>
                      Previous follow-ups
                    </button>
                  )}
                  {value.nextEarlierOffset != null && (
                    <button onClick={() => setPage({ id, offset: earlierOffset + 50 })}>
                      Next follow-ups
                    </button>
                  )}
                  <ul>
                    {workChildren(value, "earlierFollowUpTasks").map((task) => (
                      <li key={scalar(task.id)}>
                        <Link to={workUrl("task", scalar(task.id))}>{scalar(task.title)}</Link>
                        {" · From "}
                        <Link to={workUrl("communication", scalar(task.originConversationId))}>
                          {scalar(task.originSubject)}
                        </Link>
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
                        {key === "supersedesCommunicationId"
                          ? "View previous version"
                          : "View corrected conversation"}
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
              {active ? (
                <p>
                  <strong>Next step</strong> <ConcernNextStep value={value} />
                </p>
              ) : (
                <p>
                  <strong>{value.status === "resolved" ? "Resolved" : "Dismissed"}</strong>{" "}
                  {scalar(value.resolutionSummary ?? value.dismissalReason)}
                </p>
              )}
              <section className="record-detail-panel concern-detail-panel">
                <h3>Reported concern</h3>
                {!!value.description && (
                  <p className="record-narrative">{scalar(value.description)}</p>
                )}
                <ReadableFacts
                  value={value}
                  fields={[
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
                  ]}
                />
              </section>
              {value.status === "dismissed" && !record(value.successor).id && (
                <div className="lease-detail-actions">
                  <Link
                    className="button-link"
                    to={`${workflowUrl("owner_concern.create")}&replacesConcernId=${id}`}
                  >
                    Correct dismissed concern context
                  </Link>
                </div>
              )}
              <details className="record-detail-block">
                <summary>Current property and lease information</summary>
                <div className="lease-detail-actions">
                  <Link to={`/owners/${scalar(value.ownerPartyId)}/overview`}>View owner</Link>
                  <Link to={`/properties/${scalar(value.propertyId)}/overview`}>View property</Link>
                  {!!value.spaceId && (
                    <Link
                      to={`/properties/${scalar(value.propertyId)}/units#rental-${scalar(value.spaceId)}`}
                    >
                      View rental
                    </Link>
                  )}
                  {!!value.leaseId && (
                    <Link to={`/leases/${scalar(value.leaseId)}`}>View lease</Link>
                  )}
                  {!!value.tenantPartyId && (
                    <Link to={`/tenants?identity=${scalar(value.tenantPartyId)}`}>View tenant</Link>
                  )}
                </div>
                {!record(value.currentSourceState).propertyDisplayName && (
                  <p>Current property details are unavailable.</p>
                )}
                {record(value.currentSourceState).ownerRelationshipCurrent === false && (
                  <p>The recorded owner no longer owns this property.</p>
                )}
                {!!value.observedOccupancyStatus &&
                  !!record(value.currentSourceState).occupancyStatus &&
                  value.observedOccupancyStatus !==
                    record(value.currentSourceState).occupancyStatus && (
                    <p>Occupancy has changed since the concern was recorded.</p>
                  )}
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
                  ]}
                />
                {!!record(value.currentSourceState).leaseActualMoveOutOn && (
                  <p>The lease now has a recorded move-out date.</p>
                )}
                {!!record(value.currentSourceState).ownerArchived && (
                  <p>The recorded owner is archived.</p>
                )}
                {!!value.tenantPartyId &&
                  record(value.currentSourceState).tenantParticipationActive === false && (
                    <p>The recorded tenant is no longer an active participant on this lease.</p>
                  )}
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
              {!active && record(value.successor).id ? (
                <p>
                  This concern was replaced.{" "}
                  <Link to={workUrl("concern", scalar(record(value.successor).id))}>
                    View replacement concern
                  </Link>
                </p>
              ) : (
                !active &&
                record(value.currentSourceState).propertyStatus !== "active" && (
                  <p>
                    {record(value.currentSourceState).propertyStatus === "archived"
                      ? "This concern cannot be reopened while the property is archived."
                      : "Check the property's status before reopening this concern."}
                  </p>
                )
              )}
              {(active ||
                (!record(value.successor).id &&
                  record(value.currentSourceState).propertyStatus === "active")) && (
                <CommandLinks
                  target={id}
                  asButtons
                  title="Concern actions"
                  labels={
                    value.status === "in_progress"
                      ? { "owner_concern.open": "Return to open" }
                      : undefined
                  }
                  dropdown
                  keys={
                    active
                      ? [
                          "owner_concern.patch",
                          value.status === "open"
                            ? "owner_concern.in_progress"
                            : "owner_concern.open",
                          "owner_concern.resolved",
                          "owner_concern.dismissed",
                        ]
                      : record(value.currentSourceState).propertyStatus === "active" &&
                          !record(value.successor).id
                        ? ["owner_concern.open"]
                        : []
                  }
                />
              )}
              <section className="record-detail-block">
                <div className="record-detail-heading">
                  <h3>Follow-up tasks</h3>
                  <div className="lease-detail-actions">
                    {active && scope.canWrite && (
                      <Link className="button-link" to={workflowUrl("owner_concern.follow_up", id)}>
                        Add follow-up task
                      </Link>
                    )}
                    {!!workChildren(value, "followUpTasks").length && (
                      <Link to={`/tasks?entityType=owner_concern&entityId=${id}`}>
                        View all follow-up tasks
                      </Link>
                    )}
                  </div>
                </div>
                {!workChildren(value, "followUpTasks").length && (
                  <p>No follow-up tasks recorded.</p>
                )}
                {workChildren(value, "followUpTasks").map((item) => (
                  <div className="record-detail-row" key={scalar(item.id)}>
                    <Link to={workUrl("task", scalar(item.id))}>{scalar(item.title)}</Link>{" "}
                    <span className="record-pill">{humanWorkLabel(item.status)}</span>{" "}
                    <span>{item.concernFollowUp ? "Concern follow-up" : "Related task"}</span>{" "}
                    {!!item.priority && (
                      <span className="record-pill">{humanWorkLabel(item.priority)}</span>
                    )}
                    <p className="record-detail-note">
                      {item.followUpAtUtc
                        ? `Follow up ${formatScheduledTime(scalar(item.followUpAtUtc), scalar(item.followUpTimezone))}`
                        : item.dueAtUtc
                          ? `Due ${taskDeadlineLabel(item)}`
                          : "No due date."}
                    </p>
                  </div>
                ))}
              </section>
              {["predecessor", "successor"].map(
                (key) =>
                  record(value[key]).id && (
                    <p key={key}>
                      {key === "predecessor" ? "Previous concern" : "Replacement concern"}:{" "}
                      <Link to={workUrl("concern", scalar(record(value[key]).id))}>
                        {scalar(record(value[key]).summary)}
                      </Link>{" "}
                      <span className="record-pill">
                        {humanWorkLabel(record(value[key]).status)}
                      </span>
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
          {kind === "concern" && <ConcernFiles id={id} />}
          {(kind === "issue" || kind === "concern") && (
            <>
              <section
                className={kind === "issue" ? "issue-detail-section" : undefined}
                aria-label="Linked conversations"
              >
                <div className="record-detail-heading">
                  <h3 ref={conversationsHeading} tabIndex={-1}>
                    Conversations
                  </h3>
                  {scope.canWrite && (
                    <Link
                      className="button-link"
                      to={`${workflowUrl("communication.create")}&entityType=${kind === "issue" ? "maintenance_issue" : "owner_concern"}&entityId=${id}`}
                    >
                      {kind === "concern" ? "Log conversation" : "Record linked conversation"}
                    </Link>
                  )}
                </div>
                <p className="issue-section-footer-link">
                  <Link
                    to={`/conversations?entityType=${kind === "issue" ? "maintenance_issue" : "owner_concern"}&entityId=${id}`}
                  >
                    All linked conversations
                  </Link>
                </p>
                {kind === "concern" && <LinkConcernConversation id={id} />}
                {unlinkedConcern === id && <p role="status">Conversation unlinked.</p>}
                {kind === "concern" && offset > 0 && laterConversations.isPending && (
                  <p role="status">Loading linked conversations…</p>
                )}
                {kind === "concern" && offset > 0 && laterConversations.isError && (
                  <p role="alert">
                    Linked conversations are unavailable.{" "}
                    <button type="button" onClick={() => void laterConversations.refetch()}>
                      Retry conversations
                    </button>
                  </p>
                )}
                {kind === "concern" && (
                  <p className="record-detail-note">
                    {scalar(value.linkedCommunicationCount, "0")}{" "}
                    {value.linkedCommunicationCount === 1
                      ? "linked conversation"
                      : "linked conversations"}
                  </p>
                )}
                {(kind === "concern" && offset > 0
                  ? (laterConversations.data ?? []).map(record)
                  : workChildren(
                      value,
                      kind === "issue" ? "communications" : "recentCommunications",
                    )
                ).map((item) => (
                  <div className="record-detail-row" key={scalar(item.id)}>
                    <Link to={workUrl("communication", scalar(item.id))}>
                      {scalar(item.subject)}
                    </Link>{" "}
                    <span className="record-pill">{humanWorkLabel(item.status)}</span>
                    {kind === "concern" &&
                      !!item.occurredAtUtc &&
                      ` · ${formatHomeTime(scalar(item.occurredAtUtc))}`}
                    {kind === "concern" && !!item.channel && ` · ${humanWorkLabel(item.channel)}`}
                    {kind === "concern" && item.id === value.originatingCommunicationId && (
                      <span className="record-pill">Original conversation</span>
                    )}
                    {kind === "concern" &&
                      item.id ===
                        record(value.originatingCommunicationState).supersededByCommunicationId && (
                        <span className="record-pill">Corrected conversation</span>
                      )}
                    {kind === "concern" &&
                      (item.canUnlink ? (
                        <UnlinkConcernConversation
                          id={id}
                          communicationId={scalar(item.id)}
                          linkId={scalar(item.linkId)}
                          onUnlinked={() => {
                            setUnlinkedConcern(id);
                            conversationsHeading.current?.focus();
                            if (offset >= Number(value.linkedCommunicationCount) - 1)
                              setConversationPage({ id, offset: Math.max(0, offset - 20) });
                          }}
                        />
                      ) : (
                        <p className="record-detail-note">
                          {item.id === value.originatingCommunicationId
                            ? "To change the original conversation, correct the concern."
                            : "To change a link recorded with the conversation, use Correct record in Conversations."}
                        </p>
                      ))}
                  </div>
                ))}
                {kind === "concern" &&
                  (offset > 0 || Number(value.linkedCommunicationCount) > 20) && (
                    <nav aria-label="Linked conversation pages">
                      {offset > 0 && (
                        <button
                          type="button"
                          onClick={() => setConversationPage({ id, offset: offset - 20 })}
                        >
                          Newer conversations
                        </button>
                      )}
                      <span> Page {offset / 20 + 1} </span>
                      {offset + 20 < Number(value.linkedCommunicationCount) && (
                        <button
                          type="button"
                          onClick={() => setConversationPage({ id, offset: offset + 20 })}
                        >
                          Older conversations
                        </button>
                      )}
                    </nav>
                  )}
              </section>
            </>
          )}
          {kind !== "issue" && kind !== "task" && (
            <History
              presentation="timeline"
              snapshotFields={
                kind === "concern"
                  ? [
                      "summary",
                      "description",
                      "priority",
                      "status",
                      "resolutionSummary",
                      "dismissalReason",
                      "correctionReason",
                      "reopenReason",
                      "resolvedAtUtc",
                    ]
                  : undefined
              }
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
  const { scope } = useWorkspace();
  const canWritePortfolio = useCapability("portfolio.write");
  const canWriteFiles = useCapability("files.write");
  const canWrite = scope.workspaceCanWrite && canWritePortfolio;
  const canUpload = scope.workspaceCanWrite && canWriteFiles;
  const id = scalar(value.id);
  const location = useLocation();
  const navigate = useNavigate();
  const reporter = record(value.reporter);
  useEffect(() => {
    if (!location.hash) return;
    let anchor: string;
    try {
      anchor = decodeURIComponent(location.hash.slice(1));
    } catch {
      return;
    }
    const target = document.getElementById(anchor);
    if (!target) return;
    target.scrollIntoView({ behavior: "smooth", block: "start" });
  }, [location.hash, location.key, id]);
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
            <dt>Reported by</dt>
            <dd>
              {reporter.subjectKind === "local_operator"
                ? "You"
                : scalar(reporter.displayName, "Name unavailable")}
              {reporter.role ? ` · ${humanWorkLabel(reporter.role)}` : ""}
            </dd>
          </div>
          <div className="issue-fact-wide">
            <dt>Recorded</dt>
            <dd>
              {formatScheduledTime(scalar(value.reportedAtUtc), scalar(value.reportedTimezone, ""))}
            </dd>
          </div>
        </dl>
        <p className="issue-detail-description">{scalar(value.description)}</p>
        {!!value.inspectionObservationId && (
          <RelatedLink kind="condition_observation" id={scalar(value.inspectionObservationId)} />
        )}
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
        {(() => {
          const costSummary = record(value.costSummary);
          const hasAny =
            costSummary.latestEstimateMinor != null ||
            costSummary.acceptedQuoteMinor != null ||
            Number(costSummary.linkedExpensesMinor ?? 0) > 0;
          if (!hasAny) return null;
          const variance =
            costSummary.varianceMinor != null ? Number(costSummary.varianceMinor) : null;
          return (
            <dl className="issue-detail-facts" aria-label="Cost summary">
              {costSummary.latestEstimateMinor != null && (
                <div>
                  <dt>Latest estimate</dt>
                  <dd>{formatUsd(cents(Number(costSummary.latestEstimateMinor)))}</dd>
                </div>
              )}
              {costSummary.acceptedQuoteMinor != null && (
                <div>
                  <dt>Accepted quote</dt>
                  <dd>{formatUsd(cents(Number(costSummary.acceptedQuoteMinor)))}</dd>
                </div>
              )}
              <div>
                <dt>Linked paid expenses</dt>
                <dd>{formatUsd(cents(Number(costSummary.linkedExpensesMinor ?? 0)))}</dd>
              </div>
              {variance !== null && (
                <div>
                  <dt>Variance</dt>
                  <dd>
                    {variance > 0 ? "+" : variance < 0 ? "-" : ""}
                    {formatUsd(cents(Math.abs(variance)))}
                  </dd>
                </div>
              )}
            </dl>
          );
        })()}
      </div>
      <div className="issue-detail-actions">
        {active && (
          <button
            type="button"
            className={value.status === "open" ? "issue-primary-action" : undefined}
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
              {active && canWrite && (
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
                {item.dueAtUtc ? (
                  <p className="record-detail-note">Due: {taskDeadlineLabel(item)}</p>
                ) : (
                  <p>No due date.</p>
                )}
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
                {active && canWrite && action && (
                  <Link className="button-link" to={action.to}>
                    {action.label}
                  </Link>
                )}
              </div>
              <RecordDisclosure count={items.length}>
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
                          {canUpload && (
                            <p>
                              <Link
                                state={{ returnTo: workUrl("issue", id) }}
                                to={`${workflowUrl("file.upload")}&entityType=${key === "appointments" ? "maintenance_appointment" : key === "assignments" ? "maintenance_assignment" : "maintenance_cost_context"}&entityId=${scalar(item.id)}&purpose=${key === "appointments" ? "appointment_document" : "supporting_document"}`}
                              >
                                Attach supporting document
                              </Link>
                            </p>
                          )}
                        </article>
                      );
                    })()
                  ),
                )}
              </RecordDisclosure>
            </section>
          );
        })}
      </div>
      <QuoteComparison
        id={id}
        active={active && canWrite}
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
        <div className="record-detail-heading">
          <h3>Photos and documents</h3>
          {canUpload && (
            <Link
              className="button-link"
              state={{ returnTo: workUrl("issue", id) }}
              to={`${workflowUrl("file.upload")}&entityType=maintenance_issue&entityId=${id}`}
            >
              Attach issue evidence
            </Link>
          )}
        </div>
        <EvidenceLinks items={workChildren(value, "files")} issueId={id} />
        {!workChildren(value, "files").some((item) => !item.archivedAt) && (
          <p className="record-detail-note">No issue evidence attached.</p>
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
  const [detailsOpen, setDetailsOpen] = useState(false);
  const expenseId = scalar(item.expenseId);
  const summary = record(item.expense);
  const isVoidedLink = active && !item.archivedAt && scalar(summary.lifecycleStatus) === "voided";
  const detail = useQuery({
    queryKey: scope.key("linked-expense-detail", expenseId),
    enabled: (detailsOpen || isVoidedLink) && !!expenseId,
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
  const replacement = expense ? findExpenseReplacement(expense) : undefined;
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
      <MoneyFacts
        value={summary}
        fields={["netAmountMinor", "occurredOn"]}
        labels={{ netAmountMinor: "Net expense", occurredOn: "Paid on" }}
      />
      {active && !item.archivedAt && !!replacement?.id && (
        <p className="field-hint">
          This linked expense was voided and replaced.{" "}
          <Link
            className="button-link"
            to={`${workflowUrl("maintenance.expense.link", issueId)}&replacesLinkId=${scalar(item.id)}&expenseId=${scalar(replacement.id)}`}
          >
            Review replacement link
          </Link>
        </p>
      )}
      <details onToggle={(event) => setDetailsOpen(event.currentTarget.open)}>
        <summary>Payment details</summary>
        {detailsOpen && detail.isPending && <p role="status">Loading payment details…</p>}
        {detail.isError && (
          <p role="alert">
            Payment details are unavailable.{" "}
            <button type="button" onClick={() => void detail.refetch()}>
              Retry payment details
            </button>
          </p>
        )}
        {expense?.description && <p className="record-narrative">{expense.description}</p>}
        {expense && (
          <MoneyFacts
            value={{ ...expense, category: expense.category.displayName }}
            fields={[
              "amount",
              ...(hasRefunds ? ["activeRefundedAmount", "netAmount"] : []),
              "category",
              "reference",
              "notes",
            ]}
            labels={{ amount: "Paid", activeRefundedAmount: "Refunded", netAmount: "Net expense" }}
          />
        )}
      </details>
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
}: {
  id: string;
  value: Record<string, unknown>;
  active: boolean;
  reminderZone: { timeZone?: string; pending: boolean; error?: unknown };
}) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const rawAnchor = params.get("reminder") ?? undefined;
  const anchor = rawAnchor && rawAnchor !== id ? rawAnchor : undefined;
  const [selection, setSelection] = useState<{
    anchor?: string;
    view: "pending" | "history" | "all";
  }>();
  const view =
    selection?.anchor === anchor && selection
      ? selection.view
      : anchor
        ? "all"
        : active
          ? "pending"
          : "history";
  const [pagination, setPagination] = useState<{ key: string; pages: string[] }>();
  const focusAnchor = selection?.anchor === anchor ? undefined : anchor;
  const focusedReminder = useRef<string | undefined>(undefined);
  const filterKey = `${view}:${focusAnchor ?? ""}`;
  const pages = pagination?.key === filterKey ? pagination.pages : [];
  const cursor = pages.at(-1) || undefined;
  const reminders = useQuery({
    queryKey: scope.key("task-reminders", id, view, cursor, focusAnchor),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tasks/{task_id}/reminder-page", {
          signal,
          params: {
            path: { task_id: id },
            query: { view, cursor, anchor: pages.length ? undefined : focusAnchor },
          },
        }),
      ),
  });
  useEffect(() => {
    if (!focusAnchor) {
      focusedReminder.current = undefined;
      return;
    }
    if (
      focusedReminder.current === focusAnchor ||
      !reminders.data?.items.some((item) => item.id === focusAnchor)
    )
      return;
    const item = document.getElementById(`task-reminder-${focusAnchor}`);
    if (!item) return;
    focusedReminder.current = focusAnchor;
    item.focus({ preventScroll: true });
    item.scrollIntoView({ block: "nearest" });
  }, [focusAnchor, reminders.data]);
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
        <RelatedLink
          kind={scalar(value.relatedEntityType)}
          id={scalar(value.relatedEntityId)}
          showCheckReview={active}
          unavailableFallback={scalar(value.relatedLabel)}
        />
        <TaskOutcome value={value} />
        <div className="task-primary-actions">
          {scope.canWrite && (value.status === "open" || !active) && (
            <CommandLinks
              target={id}
              asButtons
              collapsible={false}
              title="Task status actions"
              labels={{ "task.start": "Start" }}
              keys={active ? ["task.start"] : ["task.reopen"]}
            />
          )}
          {active && scope.canWrite && (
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
          {scope.canWrite &&
            value.status === "open" &&
            (reminders.isError ? (
              <p>Delete is unavailable until reminder status can be checked.</p>
            ) : reminders.data?.deleteBlocker === "active_reminders" ? (
              <p>
                Pending or acknowledged reminders prevent deletion. You can cancel this task to keep
                its history.
              </p>
            ) : reminders.data?.deleteBlocker === null ? (
              <CommandLinks
                target={id}
                asButtons
                collapsible={false}
                labels={{ "task.delete": "Delete" }}
                keys={["task.delete"]}
                title="Delete task"
              />
            ) : null)}
        </div>
      </section>
      {(active || !!value.isWaiting) && (
        <section className="child-record-card" aria-label="Waiting and follow-up">
          <header className="person-detail-section-heading">
            <h3>Waiting and follow-up</h3>
            {active && scope.canWrite && (
              <div className="task-primary-actions">
                <CommandLinks
                  target={id}
                  asButtons
                  collapsible={false}
                  title="Waiting actions"
                  labels={{
                    "task.waiting.set": value.isWaiting ? "Update waiting" : "Mark as waiting",
                    "task.waiting.reschedule": "Reschedule follow-up",
                    "task.waiting.clear": "Clear waiting",
                  }}
                  keys={
                    value.isWaiting
                      ? ["task.waiting.set", "task.waiting.reschedule", "task.waiting.clear"]
                      : ["task.waiting.set"]
                  }
                />
              </div>
            )}
          </header>
          {value.isWaiting ? (
            <>
              <ReadableFacts
                value={{
                  ...value,
                  followUpAt: value.followUpAt
                    ? formatScheduledTime(
                        scalar(value.followUpAt),
                        scalar(value.followUpTimezone, ""),
                      )
                    : null,
                }}
                fields={[
                  "waitingForLabel",
                  ...(value.followUpAt ? ["followUpAt"] : []),
                  "followUpState",
                ]}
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
        active={active}
        timeZone={reminderZone.timeZone}
        result={reminders}
        view={view}
        onView={(next) => {
          setSelection({ anchor, view: next });
          setPagination(undefined);
        }}
        page={pages.length + 1}
        onPrevious={() => setPagination({ key: filterKey, pages: pages.slice(0, -1) })}
        onNext={() => {
          if (reminders.data?.nextCursor)
            setPagination({ key: filterKey, pages: [...pages, reminders.data.nextCursor] });
        }}
      />
    </>
  );
}

function TaskReminders({
  id,
  active,
  timeZone,
  result,
  view,
  onView,
  page,
  onPrevious,
  onNext,
}: {
  id: string;
  active: boolean;
  timeZone?: string;
  result: UseQueryResult<components["schemas"]["TaskReminderPage"]>;
  view: "pending" | "history" | "all";
  onView: (view: "pending" | "history" | "all") => void;
  page: number;
  onPrevious: () => void;
  onNext: () => void;
}) {
  const { scope } = useWorkspace();
  return (
    <section className="record-detail-block" aria-label="Task reminders" id="task-reminders">
      <header className="person-detail-section-heading">
        <h3>Reminders</h3>
        {active && scope.canWrite && (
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
      <label>
        Show reminders
        <select value={view} onChange={(event) => onView(event.target.value as typeof view)}>
          <option value="pending">Scheduled and due</option>
          <option value="history">History</option>
          <option value="all">All reminders</option>
        </select>
      </label>
      {result.error && (
        <div role="alert">
          <p>
            {result.data
              ? "Could not refresh reminders. Showing the last loaded page."
              : `Reminders unavailable: ${result.error.message}`}
          </p>
          <button type="button" onClick={() => void result.refetch()}>
            Retry reminders
          </button>
        </div>
      )}
      {result.isPending && <p role="status">Loading reminders…</p>}
      {result.data?.items.length === 0 && (
        <p>{view === "history" ? "No reminder history." : "No reminders scheduled."}</p>
      )}
      {result.data?.items.map((item) => (
        <article
          className="child-record-card task-reminder-card"
          key={item.id}
          id={`task-reminder-${item.id}`}
          tabIndex={-1}
        >
          <header className="child-record-heading">
            <h4>
              Reminder · {formatScheduledTime(item.remindAtUtc, item.reminderTimeZone ?? timeZone)}
            </h4>
            <span className="record-pill">
              {item.status !== "pending"
                ? humanWorkLabel(item.status)
                : Date.parse(item.remindAtUtc) <= Date.parse(result.data.asOf)
                  ? "Due"
                  : "Scheduled"}
            </span>
          </header>
          {(item.acknowledgedAtUtc || item.dismissedAtUtc) && (
            <ReadableFacts
              value={{
                acknowledgedAtUtc: item.acknowledgedAtUtc
                  ? formatHomeTime(item.acknowledgedAtUtc)
                  : null,
                dismissedAtUtc: item.dismissedAtUtc ? formatHomeTime(item.dismissedAtUtc) : null,
              }}
              fields={[
                ...(item.acknowledgedAtUtc ? ["acknowledgedAtUtc"] : []),
                ...(item.dismissedAtUtc ? ["dismissedAtUtc"] : []),
              ]}
            />
          )}
          {active &&
            scope.canWrite &&
            (item.status === "pending" || item.status === "acknowledged") && (
              <CommandLinks
                target={id}
                child={item.id}
                asButtons
                collapsible={false}
                title="Reminder actions"
                labels={{
                  "task.reminder.acknowledge": "Acknowledge",
                  "task.reminder.dismiss": "Dismiss",
                }}
                keys={
                  item.status === "pending"
                    ? ["task.reminder.acknowledge", "task.reminder.dismiss"]
                    : ["task.reminder.dismiss"]
                }
              />
            )}
        </article>
      ))}
      {(page > 1 || result.data?.nextCursor) && (
        <nav className="task-page-actions" aria-label="Reminder pages">
          {page > 1 && (
            <button type="button" onClick={onPrevious}>
              Previous reminder page
            </button>
          )}
          <span>Page {page}</span>
          {result.data?.nextCursor && (
            <button type="button" onClick={onNext}>
              Next reminder page
            </button>
          )}
        </nav>
      )}
    </section>
  );
}
export function EvidenceLinks({
  items,
  issueId,
}: {
  items: Record<string, unknown>[];
  issueId?: string;
}) {
  return (
    <section aria-label="Evidence references">
      {items
        .filter((item) => !item.archivedAt)
        .map((item) => {
          const { storageState, integrityState, isAvailable } = evidenceStates(item);
          return (
            <EvidenceItem
              key={scalar(item.id)}
              name={scalar(item.originalName, "Supporting document")}
              state={storageState}
              integrityState={integrityState}
            >
              <Link to={`/money?file=${scalar(item.fileId)}`}>
                Review evidence metadata: {scalar(item.originalName)}
              </Link>
              {!isAvailable && " · Content unavailable; opening disabled"}
              {issueId && (
                <Link
                  to={`/maintenance?workflow=file.link.archive&target=${scalar(item.id)}&issueId=${issueId}`}
                >
                  Archive evidence association
                </Link>
              )}
            </EvidenceItem>
          );
        })}
    </section>
  );
}
function DiscardConversationDraft({
  id,
  revision,
  onDiscarded,
}: {
  id: string;
  revision: number;
  onDiscarded: () => void;
}) {
  const [confirm, setConfirm] = useState(false);
  const attempt = useRef<{ expectedRevision: number; idempotencyKey: string } | null>(null);
  const discard = useMutation({
    mutationFn: async () => {
      const body = (attempt.current ??= {
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
      });
      return readResult(
        await api.POST("/api/communications/{communication_id}/discard", {
          params: { path: { communication_id: id } },
          body,
        }),
      );
    },
    onSuccess: onDiscarded,
  });
  return confirm ? (
    <div className="space-archive-notice">
      <p>Discard this conversation draft? Its notes will no longer be editable.</p>
      {discard.error && <p role="alert">{discard.error.message}</p>}
      <button type="button" disabled={discard.isPending} onClick={() => discard.mutate()}>
        Confirm discard
      </button>{" "}
      <button type="button" disabled={discard.isPending} onClick={() => setConfirm(false)}>
        Keep draft
      </button>
    </div>
  ) : (
    <button type="button" onClick={() => setConfirm(true)}>
      Discard draft
    </button>
  );
}

function RelatedLink({
  kind,
  id,
  showCheckReview = false,
  renewalLeaseId,
  intakeLabel,
  unavailableFallback,
}: {
  kind: string;
  id: string;
  showCheckReview?: boolean;
  renewalLeaseId?: string;
  intakeLabel?: string;
  unavailableFallback?: string;
}) {
  const meta = useRelatedRecordMeta(kind, id, renewalLeaseId);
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
  const displayName = intakeLabel ?? meta.data?.label;
  const leaseId = meta.data?.leaseId;
  const check = meta.data?.check;
  if (meta.error instanceof RelatedRecordMissing && unavailableFallback !== undefined) {
    return <p role="status">{unavailableFallback || "Related record"} could not be found.</p>;
  }
  if (meta.isError && unavailableFallback !== undefined && kind !== "prepaid_check") {
    return (
      <p role="status">
        {unavailableFallback || "Related record"} is unavailable.{" "}
        <button type="button" onClick={() => void meta.refetch()}>
          Retry related record
        </button>
      </p>
    );
  }
  return url ? (
    <>
      {showCheckReview && check?.reminderReviewTitle && <p>{prepaidCheckNextStep(check)}</p>}
      {showCheckReview && kind === "prepaid_check" && meta.isError && (
        <p role="alert">
          Current check status is unavailable.{" "}
          <button type="button" onClick={() => void meta.refetch()}>
            Retry check status
          </button>
        </p>
      )}
      <p>
        Related {kindLabel}:{" "}
        <Link id={`related-${kind}-${id}`} data-restore-record-focus to={url}>
          {displayName ?? `View ${kindLabel}`}
        </Link>
        {meta.data?.archived && <span className="record-pill">Archived</span>}
        {leaseId && (
          <>
            {" · "}
            <Link to={`/leases/${leaseId}`}>View lease</Link>
          </>
        )}
      </p>
    </>
  ) : (
    <p>
      Related {kindLabel}: {displayName ?? "Record unavailable"}
    </p>
  );
}
