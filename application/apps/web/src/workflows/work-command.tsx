import { useRelatedRecordMeta } from "./task-related-record";
import { ZonedDateTimeInput } from "../shared/zoned-date-time";
import { useAppointmentClock } from "./appointment-clock";
import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatScheduledTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { api } from "@epm/contracts";
import { workflows, record, scalar, type Workflow } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLoader, workflowUrl } from "./command";
import { useSaveCompletion } from "./saved-command";
import { IdentityLookup, readResult } from "./reads";
import { Fields, label, type Choices } from "./fields";
import { loadWorkRecord, workChildren } from "./work-records";
import { workUrl, type WorkKind } from "./work-links";
import { CommunicationContext } from "./communication-context";
import { CommunicationFields } from "./communication-fields";
import { MaintenanceContext } from "./maintenance-context";
import { ReporterContext, reporterProblem, reporterChanged } from "./reporter-context";
import { QuoteCommandContext, assignmentProblem, quoteProblem } from "./quote-context";
import { WorkCommandFields } from "./work-command-fields";
import { GroupedCommandFields } from "./grouped-command-fields";
import { JournalCommandContext, journalProblem } from "./work-journal";
import { ConcernContext, concernProblem } from "./concern-context";
import { IssueExpensePicker } from "./issue-expense-picker";
import { IssueRecordAndLinkExpense } from "./issue-expense-link";
import { AppointmentFinishFields } from "./appointment-fields";
import type { components } from "@epm/contracts/generated";

function UnlinkExpenseSummary({ link }: { link?: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const expenseId = scalar(link?.expenseId);
  const summary = record(link?.expense);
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
  if (!link) return null;
  const expense = detail.data;
  const payee = expense?.payeeName ?? scalar(summary.payeeSnapshot, "Paid expense");
  const amount = expense
    ? formatUsd(expense.amount)
    : summary.netAmountMinor != null
      ? formatUsd((Number(summary.netAmountMinor) / 100).toFixed(2))
      : "";
  const paidOn = expense?.paidOn
    ? formatDate(expense.paidOn)
    : summary.occurredOn
      ? formatDate(scalar(summary.occurredOn))
      : "";
  return (
    <section className="record-detail-panel" aria-label="Expense to unlink">
      <h3>{payee}</h3>
      {expense?.description && <p className="record-narrative">{expense.description}</p>}
      <p className="record-detail-note">
        {[amount, paidOn, expense?.category.displayName].filter(Boolean).join(" · ")}
      </p>
    </section>
  );
}

function sourceKind(definition: Workflow): WorkKind {
  return definition.sourceKind === "task"
    ? "task"
    : definition.sourceKind === "communication"
      ? "communication"
      : definition.sourceKind === "owner_concern"
        ? "concern"
        : "issue";
}
type Source = {
  revision: number;
  value: Record<string, unknown>;
  children: Record<string, unknown>[];
  choices: Choices;
  properties?: components["schemas"]["app__modules__portfolio__api__router__PropertyResponse"][];
};
async function source(
  definition: Workflow,
  target?: string,
  signal?: AbortSignal,
  journalCursor?: string,
  reminderId?: string,
): Promise<Source> {
  const result: Source = { revision: 0, value: {}, children: [], choices: {} };
  if (definition.sourceKind) {
    if (!target) throw new Error("Select the owning record before this command.");
    result.value = await loadWorkRecord(sourceKind(definition), target, signal);
    result.revision = Number(result.value.revision);
    if (definition.sourceKind === "maintenance_issue") {
      for (const key of ["appointments", "quotes", "assignments", "costContexts", "expenseLinks"])
        result.children.push(...workChildren(result.value, key));
      result.choices.quoteId = workChildren(result.value, "quotes")
        .filter((item) => !item.withdrawnAt && !item.declinedAt)
        .map((item) => ({
          id: scalar(item.id),
          label: `${scalar(item.providerDisplayNameSnapshot)} · ${scalar(item.label)}`,
        }));
      result.choices.assignmentId = workChildren(result.value, "assignments").map((item) => ({
        id: scalar(item.id),
        label: `${scalar(item.providerDisplayNameSnapshot)} · ${item.endedAt ? "Ended" : "Current"}`,
      }));
      result.choices.replacesAssignmentId = workChildren(result.value, "assignments")
        .filter((item) => !item.endedAt)
        .map((item) => ({ id: scalar(item.id), label: scalar(item.providerDisplayNameSnapshot) }));
      result.choices.replacesQuoteId = workChildren(result.value, "quotes")
        .filter((item) => !!item.withdrawnAt || !!item.declinedAt)
        .map((item) => ({
          id: scalar(item.id),
          label: `${scalar(item.providerDisplayNameSnapshot)} · ${scalar(item.label)}`,
        }));
      result.choices.replacesCostContextId = workChildren(result.value, "costContexts")
        .filter((item) => !!item.voidedAt)
        .map((item) => ({
          id: scalar(item.id),
          label: `${scalar(item.label)} · ${label(scalar(item.contextKind).replaceAll("_", " "))}`,
        }));
      if (definition.formKey === "maintenance.journal.record") {
        const page = readResult(
          await api.GET("/api/maintenance-issues/{issue_id}/work-journal", {
            signal,
            params: { path: { issue_id: target }, query: { pageSize: 20, cursor: journalCursor } },
          }),
        );
        result.children.push(...page.items.map(record));
        result.choices.correctsEntryId = page.items
          .filter((item) => item.isEffective)
          .map((item) => ({
            id: item.id,
            label: `${label(item.effectiveKind.replaceAll("_", " "))} · ${item.summary}`,
          }));
      }
    }
    if (definition.childKey === "reminderId" && reminderId) {
      const page = readResult(
        await api.GET("/api/tasks/{task_id}/reminder-page", {
          signal,
          params: { path: { task_id: target }, query: { anchor: reminderId, limit: 1 } },
        }),
      );
      result.children = page.items.filter((item) => item.id === reminderId).map(record);
    }
  }
  if (definition.formKey === "maintenance.issue.create") {
    const allProperties: NonNullable<Source["properties"]> = [];
    let cursor: string | undefined;
    for (let pageCount = 0; pageCount < 20; pageCount += 1) {
      const page = readResult(
        await api.GET("/api/properties", {
          signal,
          params: {
            query: {
              pageSize: 100,
              cursor,
              status: "active",
            },
          },
        }),
      );
      allProperties.push(...page.items);
      if (!page.nextCursor) break;
      cursor = page.nextCursor;
    }
    result.choices.propertyId = allProperties.map((item) => ({
      id: item.id,
      label: `${item.displayName}${item.status === "archived" ? " · Archived" : ""}`,
    }));
    result.properties = allProperties;
  }
  return result;
}
export function WorkCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const { scope } = useWorkspace();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const closingConcern = ["owner_concern.resolved", "owner_concern.dismissed"].includes(
    definition?.formKey ?? "",
  );
  const target = params.get("target") ?? undefined,
    child = params.get("child") ?? undefined;
  const [providerChoice, setProviderChoice] = useState<{ id: string; label: string }>();
  const [providerEligibility, setProviderEligibility] = useState<{
    id: string;
    problem?: string;
  }>();
  const [reviewedConcern, setReviewedConcern] = useState<Source>();
  const [identities, setIdentities] = useState<Choices["partyId"]>([]);

  const transferExpenseLink = params.get("replacesLinkId");
  const [expenseLinkMode, setExpenseLinkMode] = useState<"record" | "existing">(
    transferExpenseLink ? "existing" : "record",
  );
  const resume = params.get("resume");
  const saved = useQuery({
    queryKey: scope.key("workflow-recovery", resume),
    enabled: !!resume,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/recovery/{record_id}", {
          signal,
          params: { path: { record_id: resume! } },
        }),
      ),
    retry: false,
  });
  const predecessorId = scalar(
    saved.data?.payload.replacesConcernId ?? params.get("replacesConcernId"),
  );
  const priorConcern = useQuery({
    queryKey: scope.key("concern-replacement-command-source", predecessorId),
    enabled: definition?.formKey === "owner_concern.create" && !!predecessorId,
    queryFn: ({ signal }) => loadWorkRecord("concern", predecessorId, signal),
  });
  const communicationIssue = useQuery({
    queryKey: scope.key("communication-issue-reporter", params.get("entityId")),
    enabled:
      definition?.formKey === "communication.create" &&
      params.get("entityType") === "maintenance_issue" &&
      !!params.get("entityId") &&
      !resume,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues/{issue_id}", {
          signal,
          params: { path: { issue_id: params.get("entityId")! } },
        }),
      ),
  });
  const communicationConcern = useQuery({
    queryKey: scope.key("communication-concern", params.get("entityId")),
    enabled:
      definition?.formKey === "communication.create" &&
      params.get("entityType") === "owner_concern" &&
      !!params.get("entityId") &&
      !resume,
    queryFn: ({ signal }) => loadWorkRecord("concern", params.get("entityId")!, signal),
  });
  const communicationIntakeSource = useQuery({
    queryKey: scope.key("communication-intake-source", params.get("entityId")),
    enabled:
      definition?.formKey === "communication.create" &&
      params.get("entityType") === "intake_source" &&
      !!params.get("entityId") &&
      !resume,
    retry: false,
    gcTime: 0,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/intake/sources/{source_id}", {
          signal,
          params: { path: { source_id: params.get("entityId")! } },
        }),
      ),
  });
  const reminderId = child ?? scalar(saved.data?.payload.reminderId);
  const providerChoices = useQuery({
    queryKey: scope.key("maintenance-provider-choices"),
    enabled: [
      "maintenance.quote.create",
      "maintenance.assignment.create",
      "maintenance.appointment.create",
      "maintenance.appointment.update",
    ].includes(definition?.formKey ?? ""),
    retry: false,
    queryFn: async ({ signal }) => {
      const page = readResult(
        await api.GET("/api/providers", {
          signal,
          params: { query: { limit: 100, archiveState: "active" } },
        }),
      );
      return page.items.map((item) => ({
        id: item.party.id,
        label:
          item.party.displayName +
          (item.profile.selectionStatus === "preferred"
            ? " · Preferred"
            : item.profile.selectionStatus === "avoid"
              ? " · Avoid"
              : ""),
      }));
    },
  });
  const observationSource =
    params.get("observation") ??
    (params.get("relatedEntityType") === "condition_observation"
      ? params.get("relatedEntityId")
      : null);
  const inspectionSource = useRelatedRecordMeta("condition_observation", observationSource ?? "");
  const loaded = useQuery({
    queryKey: scope.key(
      "work-command-source",
      definition?.formKey,
      target,
      child,
      reminderId,
      params.get("journalCursor"),
      params.get("ownerId"),
    ),
    enabled: !!definition,
    staleTime: 0,
    gcTime: 0,
    queryFn: ({ signal }) =>
      source(
        definition!,
        target,
        signal,
        params.get("journalCursor") ?? undefined,
        reminderId || undefined,
      ),
    retry: false,
  });
  const nowMs = useAppointmentClock(
    workChildren(loaded.data?.value ?? {}, "appointments").map((a) =>
      Date.parse(scalar(a.startsAtUtc)),
    ),
  );
  if (
    !definition ||
    !["task.", "maintenance.", "communication.", "owner_concern."].some((prefix) =>
      definition.formKey.startsWith(prefix),
    )
  )
    return <p role="alert">Unknown work command.</p>;
  if (
    loaded.isPending ||
    (!completed && loaded.isFetching && !loaded.isFetchedAfterMount) ||
    (observationSource && inspectionSource.isPending)
  )
    return <p role="status">Loading command context…</p>;
  if (observationSource && inspectionSource.isError)
    return (
      <p role="alert">
        The inspection observation is unavailable.{" "}
        <button type="button" onClick={() => void inspectionSource.refetch()}>
          Retry inspection
        </button>
      </p>
    );
  if (priorConcern.isEnabled && priorConcern.isPending)
    return <p role="status">Loading retained concern context…</p>;

  if (communicationIssue.isEnabled && communicationIssue.isPending)
    return <p role="status">Loading issue reporter context…</p>;
  if (communicationConcern.isEnabled && communicationConcern.isPending)
    return <p role="status">Loading concern context…</p>;
  if (communicationConcern.error) return <p role="alert">Concern context unavailable.</p>;
  if (communicationIssue.error)
    return <p role="alert">Issue context unavailable: {communicationIssue.error.message}</p>;
  if (communicationIntakeSource.isEnabled && communicationIntakeSource.isPending)
    return <p role="status">Loading retained source context…</p>;
  if (communicationIntakeSource.error)
    return (
      <p role="alert">
        Retained source context unavailable: {communicationIntakeSource.error.message}
      </p>
    );
  const originalOnly =
    !!saved.data &&
    saved.data.formKey === definition.formKey &&
    saved.data.sourceId === (target ?? null) &&
    ["outcome_unknown", "reconciled"].includes(saved.data.status);
  if (loaded.error && resume && saved.isPending)
    return <p role="status">Loading original attempt…</p>;
  if (loaded.error && !originalOnly)
    return (
      <p role="alert">
        Command context unavailable.{" "}
        <button type="button" onClick={() => void loaded.refetch()}>
          Retry command context
        </button>
      </p>
    );
  const context: Source = reviewedConcern ??
    loaded.data ?? {
      revision: Number(saved.data?.payload.expectedRevision ?? saved.data?.baseSourceRevision ?? 0),
      value: {},
      choices: {},
      children: [],
    };
  const returnToOpen =
    definition.formKey === "owner_concern.open" && context.value.status === "in_progress";
  const closedFollowUp =
    definition.formKey === "owner_concern.follow_up" &&
    ["resolved", "dismissed"].includes(scalar(context.value.status));
  const canReopenConcern =
    record(context.value.currentSourceState).propertyStatus === "active" &&
    !record(context.value.successor).id;
  let initial: Record<string, unknown> = closingConcern
    ? { taskReviewToken: context.value.taskReviewToken }
    : {};
  if (definition.formKey === "maintenance.expense.link" && transferExpenseLink) {
    initial = {
      replacesLinkId: transferExpenseLink,
      expenseId: params.get("expenseId") ?? undefined,
    };
  }
  if (
    definition.formKey.endsWith(".patch") ||
    definition.formKey === "task.edit" ||
    (context.value.isWaiting === true &&
      ["task.waiting.set", "task.waiting.reschedule"].includes(definition.formKey)) ||
    definition.formKey === "communication.correct"
  )
    initial = Object.fromEntries(
      Object.keys(definition.schema.properties ?? {})
        .filter(
          (key) =>
            context.value[key] !== undefined &&
            !(context.value[key] === null && definition.schema.required?.includes(key)) &&
            !key.startsWith("expected") &&
            key !== "idempotencyKey",
        )
        .map((key) => [key, context.value[key]]),
    );
  if (definition.formKey === "task.waiting.set" && !initial.waitingForKind) {
    initial = { ...initial, waitingForKind: "person" };
  }
  if (definition.formKey === "task.create") {
    initial = {
      priority: "normal",
      isAllDay: false,
      ...(!resume && inspectionSource.data
        ? {
            title: `Follow up on ${inspectionSource.data.observationName}`.slice(0, 240),
            relatedLabel: inspectionSource.data.label.slice(0, 255),
          }
        : {}),
      ...(!resume && params.get("relatedEntityType")
        ? { relatedEntityType: params.get("relatedEntityType") }
        : {}),
      ...(!resume && params.get("relatedEntityId")
        ? { relatedEntityId: params.get("relatedEntityId") }
        : {}),
    };
  }
  if (definition.formKey === "maintenance.issue.create") {
    const inspectionSpace = params.get("spaceId");
    const scopedProperty = params.get("propertyId");
    const inspectionProperty =
      params.has("inspection") &&
      context.properties?.find((item) => item.spaces.some((unit) => unit.id === inspectionSpace));
    initial = {
      priority: "normal",
      reporter: { role: "manager", subjectKind: "local_operator" },
      ...(!resume && inspectionSource.data
        ? {
            propertyId: inspectionSource.data.propertyId,
            spaceId: inspectionSource.data.spaceId,
            inspectionObservationId: observationSource,
            summary: `Inspection: ${inspectionSource.data.observationName}`.slice(0, 240),
          }
        : !resume && inspectionProperty
          ? { propertyId: inspectionProperty.id, spaceId: inspectionSpace }
          : !resume && scopedProperty
            ? {
                propertyId: scopedProperty,
                ...(inspectionSpace ? { spaceId: inspectionSpace } : {}),
              }
            : {}),
    };
  }
  if (definition.formKey === "owner_concern.create") {
    initial.priority = "normal";
    if (!resume) {
      if (params.get("ownerId")) initial.ownerPartyId = params.get("ownerId");
      for (const key of ["propertyId", "spaceId", "leaseId", "tenantPartyId", "concernType"]) {
        if (params.has(key)) initial[key] = params.get(key);
      }
      if (params.get("originatingCommunicationId"))
        initial.originatingCommunicationId = params.get("originatingCommunicationId");
    }
    if (priorConcern.data && !resume) {
      for (const key of [
        "ownerPartyId",
        "propertyId",
        "spaceId",
        "leaseId",
        "tenantPartyId",
        "concernType",
        "originatingCommunicationId",
        "summary",
        "description",
        "priority",
      ])
        initial[key] = priorConcern.data[key] ?? undefined;
      initial.replacesConcernId = priorConcern.data.id;
    }
  }
  if (["maintenance.reporter.correct", "maintenance.issue.patch"].includes(definition.formKey)) {
    const reporter = record(context.value.reporter);
    initial.reporter = {
      role: reporter.role,
      subjectKind: reporter.subjectKind,
      ...(reporter.partyId ? { partyId: reporter.partyId } : {}),
    };
  }
  if (definition.formKey === "communication.create") {
    const intake = communicationIntakeSource.data?.evidence;
    const intakeChannel =
      intake?.channel === "email"
        ? "email"
        : intake?.channel === "sms"
          ? "sms"
          : intake?.channel === "voice"
            ? "phone"
            : intake
              ? "other"
              : "phone";
    initial = {
      direction: intake?.channel === "internal" ? "internal" : "inbound",
      channel: intakeChannel,
      ...(intake?.subject ? { subject: intake.subject } : {}),
      ...(intake?.body ? { body: intake.body } : {}),
      record: true,
      participants:
        communicationIssue.data?.reporter.subjectKind === "party" &&
        communicationIssue.data.reporter.partyId
          ? [{ partyId: communicationIssue.data.reporter.partyId, role: "reporter" }]
          : communicationConcern.data?.ownerPartyId || params.get("participantId")
            ? [
                {
                  partyId: communicationConcern.data?.ownerPartyId ?? params.get("participantId"),
                  role: "sender",
                },
              ]
            : [],
      links: params.get("entityId")
        ? [{ entityType: params.get("entityType"), entityId: params.get("entityId") }]
        : [],
    };
  }
  if (definition.formKey === "maintenance.appointment.finish") {
    initial.cancelled = params.get("outcome") === "cancel";
  }
  if (definition.formKey === "maintenance.journal.record") {
    initial = {
      entryKind: "general_note",
      sourceKind: "operator_observation",
      occurredAtUtc: new Date().toISOString(),
    };
    if (params.has("correctsEntryId")) {
      const previous = context.children.find((item) => item.id === params.get("correctsEntryId"));
      if (!completed && !originalOnly && !previous?.isEffective)
        return (
          <>
            <ParentBackLink
              to={target ? `/maintenance?record=issue&id=${target}` : "/maintenance"}
            />
            <p role="alert">Select an effective entry from this journal page for correction.</p>
          </>
        );
      if (previous) {
        for (const key of [
          "assignmentId",
          "sourceKind",
          "occurredAtUtc",
          "summary",
          "detail",
          "outcomeStatus",
          "outcomeSummary",
          "followUpRequired",
          "operatorVerified",
        ])
          initial[key] = previous[key] ?? undefined;
        initial.entryKind = "correction";
        initial.correctsEntryId = previous.id;
        initial.correctedEntryKind = previous.effectiveKind;
      }
    }
  }
  if (definition.formKey === "maintenance.cost.create") {
    if (!resume) {
      const tz = scalar(record(context.value.property).timeZone, "") || undefined;
      try {
        const parts = new Intl.DateTimeFormat("en-US", {
          timeZone: tz,
          year: "numeric",
          month: "2-digit",
          day: "2-digit",
        }).formatToParts(new Date());
        initial.observedOn = ["year", "month", "day"]
          .map((part) => parts.find((item) => item.type === part)?.value)
          .join("-");
      } catch {
        initial.observedOn = new Date().toISOString().slice(0, 10);
      }
    }
    if (params.has("replacesCostContextId")) {
      const previous = context.children.find(
        (item) => item.id === params.get("replacesCostContextId"),
      );
      if (!previous?.voidedAt)
        return <p role="alert">Select a voided cost context from this issue.</p>;
      for (const key of ["contextKind", "label", "observedOn", "sourceNote"])
        initial[key] = previous[key] ?? undefined;
      initial.replacesCostContextId = previous.id;
    }
  }
  if (definition.formKey === "maintenance.quote.create" && params.has("replacesQuoteId")) {
    const previous = context.children.find((item) => item.id === params.get("replacesQuoteId"));
    if (!previous?.withdrawnAt && !previous?.declinedAt)
      return (
        <p role="alert">Select a withdrawn or declined quote from this issue for replacement.</p>
      );
    for (const key of [
      "providerPartyId",
      "label",
      "scopeSummary",
      "receivedOn",
      "validThrough",
      "earliestWorkStartOn",
      "estimatedWorkFinishOn",
      "termsNotes",
    ])
      initial[key] = previous[key] ?? undefined;
    initial.replacesQuoteId = previous.id;
  }
  if (definition.formKey === "maintenance.assignment.create") {
    for (const key of ["quoteId", "providerPartyId"])
      if (params.get(key)) initial[key] = params.get(key);
    if (initial.providerPartyId && !initial.quoteId) initial.directAssignmentConfirmed = true;
    if (params.has("replacesAssignmentId")) {
      const previous = context.children.find(
        (item) => item.id === params.get("replacesAssignmentId"),
      );
      if (!previous || previous.endedAt)
        return <p role="alert">Select the current assignment from this issue for reassignment.</p>;
      initial.replacesAssignmentId = previous.id;
    }
  }
  if (definition.formKey === "maintenance.appointment.update") {
    const current = context.children.find((item) => item.id === child);
    if (current)
      initial = Object.fromEntries(
        [
          "assignmentId",
          "providerPartyId",
          "startsAtUtc",
          "endsAtUtc",
          "scheduledTimezone",
          "purpose",
          "instructions",
          "entryNoticeSentAt",
          "entryNoticeMethod",
          "entryNoticeNotes",
        ].map((key) => [key, current[key]]),
      );
  }
  const contextualParty = workChildren(context.value, "participants").map((item) => ({
    id: scalar(item.partyId),
    label: scalar(item.partyDisplayName),
  }));
  const rentPeriod =
    definition.formKey === "task.create" && params.get("relatedEntityType") === "rent_expectation"
      ? params.get("relatedEntityId")
      : definition.formKey === "communication.create" &&
          params.get("entityType") === "rent_expectation"
        ? params.get("entityId")
        : null;
  const leaseParent =
    definition.formKey === "task.create" && params.get("relatedEntityType") === "lease"
      ? params.get("relatedEntityId")
      : definition.formKey === "communication.create" && params.get("entityType") === "lease"
        ? params.get("entityId")
        : null;
  const partyParent =
    definition.formKey === "task.create" && params.get("relatedEntityType") === "party"
      ? params.get("relatedEntityId")
      : definition.formKey === "communication.create" && params.get("entityType") === "party"
        ? params.get("entityId")
        : null;
  const inspectionParent = params.get("inspection");
  const parentTarget = inspectionParent
    ? (inspectionSource.data?.url ?? `/inspections/${encodeURIComponent(inspectionParent)}`)
    : rentPeriod
      ? `/money?record=expectation&id=${encodeURIComponent(rentPeriod)}`
      : leaseParent
        ? `/leases/${encodeURIComponent(leaseParent)}`
        : partyParent
          ? `/tenants?identity=${encodeURIComponent(partyParent)}`
          : definition.formKey === "communication.create" && communicationIssue.data
            ? workUrl("issue", communicationIssue.data.id)
            : communicationConcern.data
              ? workUrl("concern", scalar(communicationConcern.data.id))
              : target
                ? workUrl(sourceKind(definition), target)
                : definition.formKey.startsWith("task.")
                  ? "/tasks"
                  : definition.formKey.startsWith("communication.")
                    ? "/conversations"
                    : definition.formKey === "owner_concern.create" && params.get("ownerId")
                      ? `/owners/${params.get("ownerId")}/overview`
                      : definition.formKey === "owner_concern.create" && params.get("propertyId")
                        ? `/properties/${params.get("propertyId")}/overview`
                        : definition.formKey === "owner_concern.create"
                          ? "/maintenance?tab=concerns"
                          : "/maintenance";
  const choices = {
    ...context.choices,
    ...(providerChoices.isEnabled
      ? {
          providerPartyId: [
            ...(providerChoice &&
            !providerChoices.data?.some((item) => item.id === providerChoice.id)
              ? [providerChoice]
              : []),
            ...(providerChoices.data ?? []),
          ],
        }
      : {}),
    ...(identities.length || contextualParty.length
      ? {
          partyId: [...contextualParty, ...identities],
          ownerPartyId: [...(context.choices.ownerPartyId ?? []), ...identities],
        }
      : {}),
  };
  const recordTitle =
    definition.sourceKind === "task"
      ? scalar(context.value.title)
      : definition.sourceKind === "communication"
        ? scalar(context.value.subject)
        : definition.sourceKind === "owner_concern"
          ? scalar(context.value.summary)
          : "";
  const upcomingAppointments =
    definition.formKey === "maintenance.issue.resolve" ||
    definition.formKey === "maintenance.issue.cancel"
      ? workChildren(context.value, "appointments").filter(
          (item) =>
            scalar(item.status) === "scheduled" && Date.parse(scalar(item.startsAtUtc)) > nowMs,
        )
      : [];
  const hasOpenAssignment = workChildren(context.value, "assignments").some(
    (item) => !item.endedAt,
  );
  const resolveChoicesForValues = (values: Record<string, unknown>): Choices => {
    let next: Choices = choices;
    if (context.properties) {
      next = {
        ...next,
        spaceId:
          context.properties
            .find((property) => property.id === values.propertyId)
            ?.spaces.filter((space) => space.status === "active")
            .map((space) => ({
              id: space.id,
              label: `${space.displayName}${space.status === "archived" ? " · Archived" : ""}`,
            })) ?? [],
      };
    }
    if (definition.formKey === "maintenance.cost.create") {
      const selectedKind = scalar(values.contextKind, "");
      next = {
        ...next,
        replacesCostContextId: workChildren(context.value, "costContexts")
          .filter((item) => !!item.voidedAt && (!selectedKind || item.contextKind === selectedKind))
          .map((item) => ({
            id: scalar(item.id),
            label: `${scalar(item.label)} · ${label(scalar(item.contextKind).replaceAll("_", " "))}`,
          })),
      };
    }
    return next;
  };
  return (
    <div
      className={
        definition.formKey.startsWith("maintenance.") ||
        definition.formKey === "owner_concern.create" ||
        definition.formKey === "communication.create"
          ? "maintenance-create-command"
          : undefined
      }
    >
      {!(
        completed &&
        (definition.formKey === "task.delete" || definition.formKey.startsWith("maintenance."))
      ) && (
        <ParentBackLink to={parentTarget}>
          {inspectionParent
            ? "← Back to inspection"
            : rentPeriod
              ? "← Back to rent period"
              : undefined}
        </ParentBackLink>
      )}
      {!completed && communicationIssue.data && (
        <div className="selected-command-context">
          <strong>{communicationIssue.data.summary}</strong>
          <span>Linked maintenance issue</span>
        </div>
      )}
      {!completed && (
        <>
          {loaded.error && (
            <p role="alert">
              Current source unavailable. Only the original attempt can be reconciled or replayed;
              no new change can be submitted.
            </p>
          )}
          {definition.formKey.startsWith("maintenance.") &&
            definition.formKey !== "maintenance.issue.create" && (
              <>
                <div className="selected-command-context">
                  <strong>{scalar(context.value.summary)}</strong>
                  <span>
                    {scalar(context.value.status)
                      .replaceAll("_", " ")
                      .replace(/^\w/, (letter) => letter.toUpperCase())}
                  </span>
                </div>
                <MaintenanceContext
                  formKey={definition.formKey}
                  values={initial}
                  source={context.value}
                />
              </>
            )}
          {recordTitle && (
            <div className="selected-command-context">
              <strong>{recordTitle}</strong>
            </div>
          )}
          {definition.formKey === "maintenance.reporter.correct" && (
            <IdentityLookup
              onSelect={(id, displayName) =>
                setIdentities((current) => [
                  ...current.filter((item) => item.id !== id),
                  { id, label: displayName },
                ])
              }
            />
          )}
        </>
      )}
      {!completed &&
        definition.formKey === "maintenance.expense.link" &&
        !resume &&
        !transferExpenseLink &&
        target && (
          <div className="task-view-pills" role="group" aria-label="Paid expense mode">
            <button
              type="button"
              className="task-filter-chip"
              aria-pressed={expenseLinkMode === "record"}
              onClick={() => setExpenseLinkMode("record")}
            >
              Record &amp; link new payment
            </button>
            <button
              type="button"
              className="task-filter-chip"
              aria-pressed={expenseLinkMode === "existing"}
              onClick={() => setExpenseLinkMode("existing")}
            >
              Link existing expense
            </button>
          </div>
        )}
      {!completed &&
      !resume &&
      definition.formKey === "task.delete" &&
      scalar(context.value.status) !== "open" ? (
        <p role="alert">Only open tasks can be deleted.</p>
      ) : !completed &&
        !resume &&
        definition.formKey === "task.reminder.dismiss" &&
        child &&
        !["pending", "acknowledged"].includes(
          scalar(context.children.find((item) => item.id === child)?.status),
        ) ? (
        <p role="alert">Only pending or acknowledged reminders can be dismissed.</p>
      ) : !completed &&
        definition.formKey === "maintenance.expense.link" &&
        !resume &&
        target &&
        !transferExpenseLink &&
        expenseLinkMode === "record" ? (
        <IssueRecordAndLinkExpense
          key={target}
          issueId={target}
          issue={context.value}
          revision={context.revision}
          onLinked={() => {
            void navigate(parentTarget);
          }}
        />
      ) : (
        <CommandLoader
          onSaved={onSaved}
          showParentLink={false}
          definition={returnToOpen ? { ...definition, title: "Return to open" } : definition}
          submitLabel={returnToOpen ? "Return to open" : undefined}
          timeZoneSource={context.value}
          sourceId={target}
          childId={child}
          revision={context.revision}
          initial={initial}
          choices={choices}
          submitBlockedReason={
            definition.formKey === "maintenance.assignment.create"
              ? (values) => {
                  const selected = scalar(values.providerPartyId);
                  return !selected
                    ? "Choose a provider."
                    : providerEligibility?.id !== selected
                      ? "Checking provider eligibility…"
                      : providerEligibility.problem;
                }
              : closedFollowUp
                ? () =>
                    canReopenConcern
                      ? "This concern is closed. Reopen it before adding a follow-up task."
                      : "This concern is closed and can no longer accept follow-up tasks."
                : definition.formKey === "maintenance.appointment.update"
                  ? (values) => {
                      const startsChanged =
                        scalar(values.startsAtUtc) !== scalar(initial.startsAtUtc);
                      const endsChanged = scalar(values.endsAtUtc) !== scalar(initial.endsAtUtc);
                      return (startsChanged || endsChanged) &&
                        !scalar(values.rescheduleReason).trim()
                        ? "Enter a reschedule reason when changing appointment times."
                        : undefined;
                    }
                  : definition.formKey === "maintenance.issue.resolve" ||
                      definition.formKey === "maintenance.issue.cancel"
                    ? () =>
                        upcomingAppointments.some(
                          (a) => Date.parse(scalar(a.startsAtUtc)) > Date.now(),
                        )
                          ? `Complete or cancel the upcoming scheduled appointment before ${definition.formKey === "maintenance.issue.resolve" ? "resolving" : "cancelling"} this issue.`
                          : undefined
                    : definition.formKey === "maintenance.expense.link"
                      ? (values) =>
                          values.replacesLinkId && values.confirmed !== true
                            ? "Confirm that you want to transfer this expense link."
                            : undefined
                      : definition.formKey === "owner_concern.create"
                        ? (values) => {
                            if (
                              values.replacesConcernId &&
                              (!priorConcern.data ||
                                priorConcern.data.status !== "dismissed" ||
                                record(priorConcern.data.successor).id)
                            )
                              return "The prior concern is unavailable for correction. Review its latest record.";
                            if (values.replacesConcernId && !scalar(values.correctionReason).trim())
                              return "Enter a reason for correcting the concern.";
                            return concernProblem(values);
                          }
                        : undefined
          }
          canSubmit={(values) =>
            definition.formKey === "maintenance.appointment.create" ||
            definition.formKey === "maintenance.appointment.update"
              ? !(
                  scalar(values.startsAtUtc) &&
                  scalar(values.endsAtUtc) &&
                  Date.parse(scalar(values.endsAtUtc)) <= Date.parse(scalar(values.startsAtUtc))
                )
              : definition.formKey === "maintenance.issue.resolve" ||
                  definition.formKey === "maintenance.issue.cancel"
                ? upcomingAppointments.length === 0
                : definition.formKey === "owner_concern.create"
                  ? !concernProblem(values)
                  : definition.formKey === "maintenance.journal.record"
                    ? !journalProblem(
                        values,
                        ["resolved", "cancelled"].includes(scalar(context.value.status)),
                      )
                    : definition.formKey === "maintenance.quote.create"
                      ? !quoteProblem(values)
                      : ![
                          "maintenance.issue.create",
                          "maintenance.reporter.correct",
                          "maintenance.issue.patch",
                        ].includes(definition.formKey) ||
                        (!reporterProblem(values) &&
                          (definition.formKey !== "maintenance.issue.patch" ||
                            !reporterChanged(values, context.value.reporter) ||
                            !!scalar(values.reporterCorrectionReason, "").trim()))
          }
          renderFields={
            definition.formKey === "maintenance.assignment.create"
              ? (values, locked, onChange, _expenseSetup, openProviderSetup) => (
                  <QuoteCommandContext
                    values={values}
                    source={context.value}
                    onEligibility={setProviderEligibility}
                    onProviderChoice={setProviderChoice}
                    openProviderSetup={openProviderSetup}
                    retryProviderChoices={
                      providerChoices.error ? () => void providerChoices.refetch() : undefined
                    }
                    onSelectProvider={
                      locked
                        ? undefined
                        : (id) =>
                            onChange({
                              ...values,
                              providerPartyId: id,
                              quoteId: undefined,
                              selectionReason: undefined,
                              directAssignmentConfirmed: true,
                              avoidOverrideConfirmed: undefined,
                              avoidOverrideReason: undefined,
                            })
                    }
                    renderAssignment={(providerSelectionStatus) => (
                      <WorkCommandFields
                        formKey={definition.formKey}
                        schema={definition.schema}
                        value={values}
                        disabled={locked}
                        onChange={(next) => onChange(record(next))}
                        providerSelectionStatus={providerSelectionStatus}
                        choices={{
                          ...choices,
                          quoteId: workChildren(context.value, "quotes")
                            .filter(
                              (quote) =>
                                quote.providerPartyId === values.providerPartyId &&
                                !quote.withdrawnAt &&
                                !quote.declinedAt,
                            )
                            .map((quote) => ({
                              id: scalar(quote.id),
                              label: scalar(quote.label),
                            })),
                        }}
                      />
                    )}
                  />
                )
              : definition.formKey === "maintenance.issue.patch"
                ? (values, locked, onChange) => (
                    <GroupedCommandFields
                      schema={definition.schema}
                      value={values}
                      disabled={locked}
                      onChange={(next) => onChange(record(next))}
                      choices={choices}
                      formKey={definition.formKey}
                      originalReporter={initial.reporter}
                      propertyId={scalar(context.value.propertyId, "") || undefined}
                      spaceId={scalar(context.value.spaceId, "") || undefined}
                    />
                  )
                : definition.formKey === "maintenance.journal.record"
                  ? (values, locked, onChange) => (
                      <WorkCommandFields
                        formKey={definition.formKey}
                        schema={definition.schema}
                        value={values}
                        disabled={locked}
                        onChange={(next) => onChange(record(next))}
                        choices={choices}
                        issueTerminal={["resolved", "cancelled"].includes(
                          scalar(context.value.status),
                        )}
                      />
                    )
                  : [
                        "communication.create",
                        "communication.patch",
                        "communication.correct",
                      ].includes(definition.formKey)
                    ? (values, locked, onChange) => (
                        <CommunicationFields
                          formKey={definition.formKey}
                          schema={definition.schema}
                          values={values}
                          disabled={locked}
                          onChange={(next) => onChange(record(next))}
                        />
                      )
                    : definition.formKey === "communication.draft.record"
                      ? (values, locked, onChange) => (
                          <div className="tidy-form-sections">
                            <section
                              className="tidy-form-section"
                              aria-label="Record draft conversation"
                            >
                              <div className="space-archive-notice">
                                <p>
                                  Recording finalizes this draft into conversation history. This is
                                  a manual record—nothing is sent externally.
                                </p>
                              </div>
                              <Fields
                                schema={definition.schema}
                                value={values}
                                disabled={locked}
                                onChange={(next) => onChange(record(next))}
                                choices={choices}
                                showChangeControls={false}
                              />
                            </section>
                          </div>
                        )
                      : definition.formKey === "maintenance.appointment.finish"
                        ? (values, locked, onChange) => (
                            <AppointmentFinishFields
                              value={values}
                              disabled={locked}
                              onChange={(next) => onChange(record(next))}
                              appointment={context.children.find((item) => item.id === child)}
                            />
                          )
                        : definition.formKey === "task.complete"
                          ? (values, locked, onChange) => (
                              <div className="tidy-form-sections">
                                <section className="tidy-form-section" aria-label="Complete task">
                                  {scalar(context.value.waitingForKind, "") && (
                                    <p className="task-waiting-callout" role="note">
                                      Currently waiting on{" "}
                                      <strong>
                                        {scalar(context.value.waitingForLabel, "an external item")}
                                      </strong>{" "}
                                      — completing this task will automatically clear the waiting
                                      state
                                      {scalar(context.value.followUpAt, "") ? " and follow-up" : ""}
                                      .
                                    </p>
                                  )}
                                  <Fields
                                    schema={definition.schema}
                                    value={values}
                                    disabled={locked}
                                    onChange={(next) => onChange(record(next))}
                                    choices={choices}
                                    showChangeControls={false}
                                  />
                                </section>
                              </div>
                            )
                          : [
                                "task.cancel",
                                "task.delete",
                                "task.reopen",
                                "task.waiting.clear",
                              ].includes(definition.formKey)
                            ? (values, locked, onChange) => {
                                const notices: Record<string, string> = {
                                  "task.cancel":
                                    "Cancelling closes this task without completing it while keeping it in history.",
                                  "task.delete":
                                    "Deleting permanently removes this open task. This cannot be undone.",
                                };
                                const notice = notices[definition.formKey];
                                return (
                                  <div className="tidy-form-sections">
                                    <section
                                      className="tidy-form-section"
                                      aria-label="Task action details"
                                    >
                                      {notice && (
                                        <div className="space-archive-notice">
                                          <p>{notice}</p>
                                        </div>
                                      )}
                                      <Fields
                                        schema={definition.schema}
                                        value={values}
                                        disabled={locked}
                                        onChange={(next) => onChange(record(next))}
                                        choices={choices}
                                        showChangeControls={false}
                                      />
                                    </section>
                                  </div>
                                );
                              }
                            : [
                                  "maintenance.issue.resolve",
                                  "maintenance.issue.cancel",
                                  "maintenance.issue.reopen",
                                  "maintenance.assignment.end",
                                  "maintenance.cost.void",
                                  "maintenance.quote.withdraw",
                                  "maintenance.quote.decline",
                                  "maintenance.expense.archive",
                                ].includes(definition.formKey)
                              ? (values, locked, onChange) => {
                                  const notices: Record<string, string> = {
                                    "maintenance.issue.cancel":
                                      "Cancelling closes this issue without resolving it while keeping all history intact.",
                                    "maintenance.issue.reopen":
                                      "Reopening returns this issue to active maintenance tracking.",
                                    "maintenance.assignment.end":
                                      "Ending this assignment records that the provider is no longer assigned while keeping assignment history.",
                                    "maintenance.cost.void":
                                      "Voiding removes this cost note from active totals while retaining it in history.",
                                    "maintenance.quote.withdraw":
                                      "Withdrawing marks this quote inactive while preserving it for reference.",
                                    "maintenance.quote.decline":
                                      "Declining records that this quote was not selected while preserving it for reference.",
                                    "maintenance.expense.archive":
                                      "Unlinking removes the association from this issue; the paid expense remains in Money.",
                                  };
                                  const notice = notices[definition.formKey];
                                  const transitionSchema =
                                    [
                                      "maintenance.issue.resolve",
                                      "maintenance.issue.cancel",
                                    ].includes(definition.formKey) && !hasOpenAssignment
                                      ? {
                                          ...definition.schema,
                                          properties: Object.fromEntries(
                                            Object.entries(
                                              definition.schema.properties ?? {},
                                            ).filter(([key]) => key !== "endOpenAssignment"),
                                          ),
                                        }
                                      : definition.schema;
                                  return (
                                    <div className="tidy-form-sections">
                                      <section
                                        className="tidy-form-section"
                                        aria-label="Maintenance action details"
                                      >
                                        {notice && (
                                          <div className="space-archive-notice">
                                            <p>{notice}</p>
                                          </div>
                                        )}
                                        <Fields
                                          schema={transitionSchema}
                                          value={values}
                                          disabled={locked}
                                          onChange={(next) => onChange(record(next))}
                                          choices={choices}
                                          showChangeControls={false}
                                          fieldLabels={{
                                            endOpenAssignment:
                                              "Also end the current provider assignment",
                                          }}
                                        />
                                      </section>
                                    </div>
                                  );
                                }
                              : definition.formKey.startsWith("owner_concern.") &&
                                  definition.formKey !== "owner_concern.create"
                                ? (values, locked, onChange) => {
                                    const notices: Record<string, string> = {
                                      "owner_concern.dismissed":
                                        "Dismissing closes this concern without resolving it while keeping it in history. You can record a corrected concern afterward if needed.",
                                      "owner_concern.open": returnToOpen
                                        ? "Return this concern to the Open queue for triage."
                                        : "Reopening returns this owner concern to active tracking.",
                                    };
                                    const lifecycleLabels: Record<
                                      string,
                                      { confirmed: string; summary?: string }
                                    > = {
                                      "owner_concern.in_progress": {
                                        confirmed: "I confirm work on this concern has started",
                                      },
                                      "owner_concern.resolved": {
                                        confirmed: "I confirm this concern is resolved",
                                        summary: "How was this concern resolved?",
                                      },
                                      "owner_concern.dismissed": {
                                        confirmed: "I confirm this concern should be dismissed",
                                        summary: "Reason for dismissal",
                                      },
                                      "owner_concern.open": {
                                        confirmed: returnToOpen
                                          ? "I confirm this concern should return to Open"
                                          : "I confirm this concern should be reopened",
                                        summary: "Reason for reopening",
                                      },
                                    };
                                    const notice = notices[definition.formKey];
                                    const closing = closingConcern;
                                    const activeTasks = workChildren(
                                      context.value,
                                      "followUpTasks",
                                    ).filter((task) =>
                                      ["open", "in_progress"].includes(scalar(task.status)),
                                    );
                                    const openCount = context.value.activeFollowUpCount;
                                    const followUp =
                                      definition.formKey === "owner_concern.follow_up";
                                    const timeZone = scalar(context.value.propertyTimezoneSnapshot);
                                    const fields = Object.fromEntries(
                                      Object.entries(definition.schema.properties ?? {}).filter(
                                        ([key]) =>
                                          !["dueAtUtc", "dueTimezone", "taskReviewToken"].includes(
                                            key,
                                          ) && !(returnToOpen && key === "summary"),
                                      ),
                                    );
                                    return (
                                      <div className="tidy-form-sections">
                                        <section
                                          className="tidy-form-section"
                                          aria-label="Owner concern details"
                                        >
                                          {closedFollowUp && canReopenConcern && (
                                            <Link to={workflowUrl("owner_concern.open", target)}>
                                              Reopen owner concern
                                            </Link>
                                          )}
                                          {closing &&
                                            (openCount === null || openCount === undefined) && (
                                              <p role="status">
                                                The open follow-up count is unavailable.{" "}
                                                <Link
                                                  to={`/tasks?entityType=owner_concern&entityId=${target}`}
                                                >
                                                  Review follow-up tasks
                                                </Link>
                                                .
                                              </p>
                                            )}
                                          {closing &&
                                            typeof openCount === "number" &&
                                            openCount > 0 && (
                                              <>
                                                <p>
                                                  These related tasks stay open when you close the
                                                  concern. {openCount} open{" "}
                                                  {openCount === 1 ? "task" : "tasks"}.
                                                </p>
                                                <Link
                                                  to={`/tasks?entityType=owner_concern&entityId=${target}&status=open,in_progress`}
                                                >
                                                  View all open tasks
                                                </Link>
                                                <ul>
                                                  {activeTasks.slice(0, 5).map((task) => (
                                                    <li key={scalar(task.id)}>
                                                      <Link to={workUrl("task", scalar(task.id))}>
                                                        {scalar(task.title)}
                                                      </Link>
                                                      {task.concernFollowUp
                                                        ? " · Concern follow-up"
                                                        : " · Related task"}
                                                      {task.followUpAtUtc
                                                        ? ` · Follow up ${formatScheduledTime(scalar(task.followUpAtUtc), scalar(task.followUpTimezone, timeZone))}`
                                                        : task.dueAtUtc
                                                          ? ` · Due ${formatScheduledTime(scalar(task.dueAtUtc), scalar(task.dueTimezone, timeZone))}`
                                                          : ""}
                                                      {!!task.waitingForLabel &&
                                                        ` · Waiting for ${scalar(task.waitingForLabel)}`}
                                                    </li>
                                                  ))}
                                                </ul>
                                              </>
                                            )}
                                          {notice && (
                                            <div className="space-archive-notice">
                                              <p>{notice}</p>
                                            </div>
                                          )}
                                          <Fields
                                            schema={
                                              followUp || closing || returnToOpen
                                                ? { ...definition.schema, properties: fields }
                                                : definition.schema
                                            }
                                            value={values}
                                            disabled={locked}
                                            onChange={(next) => onChange(record(next))}
                                            fieldLabels={lifecycleLabels[definition.formKey] ?? {}}
                                            choices={resolveChoicesForValues(values)}
                                            showChangeControls={false}
                                          />
                                          {followUp && (
                                            <ZonedDateTimeInput
                                              label="Due at"
                                              value={scalar(values.dueAtUtc)}
                                              timeZone={scalar(values.dueTimezone, timeZone)}
                                              disabled={locked}
                                              onChange={(dueAtUtc) =>
                                                onChange({
                                                  ...values,
                                                  dueAtUtc: dueAtUtc || undefined,
                                                  dueTimezone: dueAtUtc
                                                    ? scalar(values.dueTimezone, timeZone)
                                                    : undefined,
                                                })
                                              }
                                            />
                                          )}
                                        </section>
                                      </div>
                                    );
                                  }
                                : definition.formKey === "maintenance.expense.link"
                                  ? (values, locked, onChange) => (
                                      <IssueExpensePicker
                                        issue={context.value}
                                        values={values}
                                        disabled={locked}
                                        onChange={onChange}
                                      />
                                    )
                                  : undefined
          }
          choicesForValues={resolveChoicesForValues}
          renderContext={(values, locked, onChange, openProviderSetup) =>
            definition.formKey.startsWith("communication.") &&
            !["communication.create", "communication.patch", "communication.correct"].includes(
              definition.formKey,
            ) ? (
              <CommunicationContext values={values} locked={locked} onChange={onChange} />
            ) : definition.formKey.startsWith("maintenance.") ? (
              <>
                {definition.formKey === "maintenance.issue.resolve" &&
                  upcomingAppointments.length > 0 && (
                    <div role="alert" className="form-feedback">
                      <strong>Complete or cancel upcoming appointments first</strong>
                      <p>
                        This issue has{" "}
                        {upcomingAppointments.length === 1
                          ? "an upcoming scheduled appointment"
                          : `${upcomingAppointments.length} upcoming scheduled appointments`}
                        . Finish or cancel {upcomingAppointments.length === 1 ? "it" : "them"}{" "}
                        before resolving the issue:
                      </p>
                      <ul>
                        {upcomingAppointments.map((appointment) => (
                          <li key={scalar(appointment.id)}>
                            {formatScheduledTime(
                              scalar(appointment.startsAtUtc),
                              scalar(appointment.scheduledTimezone, ""),
                            )}{" "}
                            ·{" "}
                            <Link
                              to={workflowUrl(
                                "maintenance.appointment.finish",
                                target,
                                scalar(appointment.id),
                              )}
                            >
                              Complete or cancel appointment
                            </Link>
                          </li>
                        ))}
                      </ul>
                    </div>
                  )}
                {definition.formKey === "maintenance.issue.create" && (
                  <MaintenanceContext
                    formKey={definition.formKey}
                    values={values}
                    source={context.value}
                  />
                )}
                {definition.formKey === "maintenance.journal.record" && (
                  <JournalCommandContext
                    values={values}
                    terminal={["resolved", "cancelled"].includes(scalar(context.value.status))}
                  />
                )}
                {definition.formKey === "maintenance.quote.create" && (
                  <QuoteCommandContext
                    values={values}
                    source={context.value}
                    openProviderSetup={openProviderSetup}
                    retryProviderChoices={
                      providerChoices.error ? () => void providerChoices.refetch() : undefined
                    }
                    onProviderChoice={setProviderChoice}
                    onSelectProvider={
                      locked ? undefined : (id) => onChange({ ...values, providerPartyId: id })
                    }
                  />
                )}
                {definition.formKey === "maintenance.expense.archive" && child && (
                  <UnlinkExpenseSummary
                    link={workChildren(context.value, "expenseLinks").find(
                      (item) => scalar(item.id) === child,
                    )}
                  />
                )}
                {definition.formKey === "maintenance.reporter.correct" && (
                  <ReporterContext
                    values={values}
                    source={context.value}
                    locked={locked}
                    onChange={onChange}
                  />
                )}
              </>
            ) : definition.formKey === "owner_concern.create" ? (
              <ConcernContext values={values} prior={priorConcern.data} />
            ) : null
          }
          returnTo={parentTarget}
          reviewSource={
            definition.sourceKind
              ? async () => {
                  const latest = await source(
                    definition,
                    target,
                    undefined,
                    undefined,
                    reminderId || undefined,
                  );
                  return {
                    revision: latest.revision,
                    value: latest.value,
                    accept: closingConcern ? () => setReviewedConcern(latest) : undefined,
                    previousValue: definition.formKey.startsWith("owner_concern.")
                      ? context.value
                      : undefined,
                  };
                }
              : undefined
          }
          checkSource={async (values) => {
            if (closingConcern) {
              const latest = await source(
                definition,
                target,
                undefined,
                undefined,
                reminderId || undefined,
              );
              if (values.taskReviewToken !== latest.value.taskReviewToken)
                throw new Error(
                  "Follow-up tasks changed. Review the latest concern before closing.",
                );
            }
            if (definition.formKey === "owner_concern.create") {
              const problem = concernProblem(values);
              if (problem) throw new Error(problem);
            }
            if (definition.formKey === "maintenance.journal.record") {
              const problem = journalProblem(
                values,
                ["resolved", "cancelled"].includes(scalar(context.value.status)),
              );
              if (problem) throw new Error(problem);
              if (values.correctsEntryId) {
                const latest = await source(
                  definition,
                  target,
                  undefined,
                  params.get("journalCursor") ?? undefined,
                );
                if (
                  !latest.children.some(
                    (item) => item.id === values.correctsEntryId && item.isEffective,
                  )
                )
                  throw new Error(
                    "Correction target is not effective on this issue's bounded journal page.",
                  );
              }
            }
            if (definition.formKey === "maintenance.quote.create") {
              const problem = quoteProblem(values);
              if (problem) throw new Error(problem);
            }
            if (definition.formKey === "maintenance.assignment.create") {
              const problem = assignmentProblem(values);
              if (problem) throw new Error(problem);
              const quote = context.children.find((item) => item.id === values.quoteId);
              if (values.quoteId && (!quote || quote.providerPartyId !== values.providerPartyId))
                throw new Error("Select a quote from this issue and Provider.");
            }
            if (
              [
                "maintenance.issue.create",
                "maintenance.reporter.correct",
                "maintenance.issue.patch",
              ].includes(definition.formKey)
            ) {
              const problem = reporterProblem(values);
              if (problem) throw new Error(problem);
              if (
                definition.formKey === "maintenance.issue.patch" &&
                reporterChanged(values, context.value.reporter) &&
                !scalar(values.reporterCorrectionReason, "").trim()
              )
                throw new Error("Give a reason for correcting the reporter.");
            }
            const selectedChild = definition.childKey
              ? scalar(values[definition.childKey], child)
              : undefined;
            if (selectedChild) {
              const latest = await source(
                definition,
                target,
                undefined,
                undefined,
                reminderId || undefined,
              );
              if (!latest.children.some((item) => item.id === selectedChild))
                throw new Error(
                  "The child record does not belong to this source, or lies beyond the bounded selection. Review it before submission.",
                );
            }
            if (
              definition.formKey === "maintenance.appointment.finish" &&
              values.cancelled === true &&
              !scalar(values.reason).trim()
            )
              throw new Error("Cancellation requires a reason.");
          }}
        />
      )}
    </div>
  );
}
