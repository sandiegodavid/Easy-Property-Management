import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatScheduledTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { api } from "@epm/contracts";
import { workflows, record, scalar, type Workflow } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLoader, workflowUrl } from "./command";
import { useSaveCompletion } from "./saved-command";
import { IdentityLookup, readResult } from "./reads";
import { Fields, type Choices } from "./fields";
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
  ownerId?: string,
): Promise<Source> {
  const result: Source = { revision: 0, value: {}, children: [], choices: {} };
  if (definition.formKey === "owner_concern.create" && ownerId) {
    const owner = readResult(
      await api.GET("/api/parties/{party_id}", {
        signal,
        params: { path: { party_id: ownerId } },
      }),
    );
    result.choices.ownerPartyId = [{ id: owner.id, label: owner.displayName }];
  }
  if (definition.sourceKind) {
    if (!target) throw new Error("Select the owning record before this command.");
    result.value = await loadWorkRecord(sourceKind(definition), target, signal);
    result.revision = Number(result.value.revision);
    if (definition.sourceKind === "maintenance_issue") {
      for (const key of ["appointments", "quotes", "assignments", "costContexts", "expenseLinks"])
        result.children.push(...workChildren(result.value, key));
      result.choices.quoteId = workChildren(result.value, "quotes")
        .filter((item) => !item.withdrawnAt)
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
        .filter((item) => !!item.withdrawnAt)
        .map((item) => ({
          id: scalar(item.id),
          label: `${scalar(item.providerDisplayNameSnapshot)} · ${scalar(item.label)}`,
        }));
      result.choices.replacesCostContextId = workChildren(result.value, "costContexts")
        .filter((item) => !!item.voidedAt)
        .map((item) => ({
          id: scalar(item.id),
          label: `${scalar(item.label)} · ${scalar(item.contextKind).replaceAll("_", " ")}`,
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
            label: `${item.effectiveKind} · ${item.summary}`,
          }));
      }
    }
    if (definition.childKey === "reminderId") {
      result.children = readResult(
        await api.GET("/api/tasks/{task_id}/reminders", {
          signal,
          params: { path: { task_id: target }, query: { limit: 100 } },
        }),
      ).map(record);
    }
  }
  if (["maintenance.issue.create", "owner_concern.create"].includes(definition.formKey)) {
    const properties = readResult(
      await api.GET("/api/properties", {
        signal,
        params: {
          query: {
            pageSize: 100,
            status: definition.formKey === "owner_concern.create" ? undefined : "active",
          },
        },
      }),
    );
    result.choices.propertyId = properties.items.map((item) => ({
      id: item.id,
      label: `${item.displayName}${item.status === "archived" ? " · Archived" : ""}`,
    }));
    result.properties = properties.items;
  }
  if (["maintenance.quote.create", "maintenance.assignment.create"].includes(definition.formKey)) {
    const providers = readResult(
      await api.GET("/api/providers", {
        signal,
        params: { query: { limit: 100, archiveState: "active" } },
      }),
    );
    result.choices.providerPartyId = providers.items.map((item) => ({
      id: item.party.id,
      label: `${item.party.displayName}${
        item.profile.selectionStatus === "neutral"
          ? ""
          : item.profile.selectionStatus === "preferred"
            ? " · Preferred"
            : " · Avoid"
      }`,
    }));
  }
  if (definition.formKey === "maintenance.expense.link") {
    const expenses = readResult(
      await api.GET("/api/expenses", {
        signal,
        params: { query: { propertyId: scalar(result.value.propertyId), pageSize: 100 } },
      }),
    );
    result.choices.expenseId = expenses.items
      .filter((item) => !item.voidedAt)
      .map((item) => ({
        id: item.id,
        label: `${formatUsd(item.amount)} · ${item.payeeName} · ${formatDate(item.paidOn)}`,
      }));
  }
  return result;
}
export function WorkCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const [params] = useSearchParams();
  const location = useLocation();
  const navigate = useNavigate();
  const { scope } = useWorkspace();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? undefined,
    child = params.get("child") ?? undefined;
  const [identities, setIdentities] = useState<Choices["partyId"]>([]);
  const [nowMs] = useState(() => Date.now());
  const [expenseLinkMode, setExpenseLinkMode] = useState<"record" | "existing">("record");
  const resume = params.get("resume");
  const priorConcern = useQuery({
    queryKey: scope.key("concern-replacement-command-source", params.get("replacesConcernId")),
    enabled:
      definition?.formKey === "owner_concern.create" && params.has("replacesConcernId") && !resume,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: async ({ signal }) => {
      const prior = await loadWorkRecord("concern", params.get("replacesConcernId")!, signal);
      if (prior.status !== "dismissed" || record(prior.successor).id)
        throw new Error("Select a dismissed concern without a replacement.");
      return prior;
    },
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
  const loaded = useQuery({
    queryKey: scope.key(
      "work-command-source",
      definition?.formKey,
      target,
      child,
      params.get("journalCursor"),
      params.get("ownerId"),
    ),
    enabled: !!definition,
    queryFn: ({ signal }) =>
      source(
        definition!,
        target,
        signal,
        params.get("journalCursor") ?? undefined,
        params.get("ownerId") ?? undefined,
      ),
    retry: false,
  });
  if (
    !definition ||
    !["task.", "maintenance.", "communication.", "owner_concern."].some((prefix) =>
      definition.formKey.startsWith(prefix),
    )
  )
    return <p role="alert">Unknown work command.</p>;
  if (loaded.isPending) return <p role="status">Loading command context…</p>;
  if (priorConcern.isEnabled && priorConcern.isPending)
    return <p role="status">Loading retained concern context…</p>;
  if (priorConcern.error) return <p role="alert">{priorConcern.error.message}</p>;
  if (communicationIssue.isEnabled && communicationIssue.isPending)
    return <p role="status">Loading issue reporter context…</p>;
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
    return <p role="alert">Command context unavailable: {loaded.error.message}</p>;
  const context: Source = loaded.data ?? {
    revision: Number(saved.data?.payload.expectedRevision ?? saved.data?.baseSourceRevision ?? 0),
    value: {},
    choices: {},
    children: [],
  };
  let initial: Record<string, unknown> = {};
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
      ...(!resume && params.get("relatedEntityType")
        ? { relatedEntityType: params.get("relatedEntityType") }
        : {}),
      ...(!resume && params.get("relatedEntityId")
        ? { relatedEntityId: params.get("relatedEntityId") }
        : {}),
    };
  }
  if (definition.formKey === "maintenance.issue.create")
    initial = { priority: "normal", reporter: { role: "manager", subjectKind: "local_operator" } };
  if (definition.formKey === "owner_concern.create") {
    initial.priority = "normal";
    if (!resume && params.get("ownerId")) initial.ownerPartyId = params.get("ownerId");
    if (params.get("independentReview") === "true" && !resume) {
      const retained = record(record(location.state).concernReview);
      for (const key of [
        "ownerPartyId",
        "propertyId",
        "spaceId",
        "leaseId",
        "tenantPartyId",
        "concernType",
        "summary",
        "description",
        "priority",
        "historicalSelectionConfirmed",
        "historicalSelectionReason",
      ])
        if (retained[key] !== undefined) initial[key] = retained[key];
      initial.duplicateConfirmed = false;
    }
    if (priorConcern.data) {
      for (const key of [
        "ownerPartyId",
        "propertyId",
        "spaceId",
        "leaseId",
        "tenantPartyId",
        "concernType",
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
      occurredAtUtc: intake?.occurredAtContext ?? new Date().toISOString(),
      record: true,
      participants:
        communicationIssue.data?.reporter.subjectKind === "party" &&
        communicationIssue.data.reporter.partyId
          ? [{ partyId: communicationIssue.data.reporter.partyId, role: "reporter" }]
          : params.get("participantId")
            ? [{ partyId: params.get("participantId"), role: "sender" }]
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
  if (definition.formKey === "maintenance.cost.create" && params.has("replacesCostContextId")) {
    const previous = context.children.find(
      (item) => item.id === params.get("replacesCostContextId"),
    );
    if (!previous?.voidedAt)
      return <p role="alert">Select a voided cost context from this issue.</p>;
    for (const key of ["contextKind", "label", "observedOn", "sourceNote"])
      initial[key] = previous[key] ?? undefined;
    initial.replacesCostContextId = previous.id;
  }
  if (definition.formKey === "maintenance.quote.create" && params.has("replacesQuoteId")) {
    const previous = context.children.find((item) => item.id === params.get("replacesQuoteId"));
    if (!previous?.withdrawnAt)
      return <p role="alert">Select a withdrawn quote from this issue for replacement.</p>;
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
  if (
    ["maintenance.issue.resolve", "maintenance.issue.cancel", "maintenance.issue.reopen"].includes(
      definition.formKey,
    )
  ) {
    initial.confirmed = true;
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
        ["startsAtUtc", "endsAtUtc", "scheduledTimezone", "purpose", "instructions"].map((key) => [
          key,
          current[key],
        ]),
      );
  }
  const contextualParty = workChildren(context.value, "participants").map((item) => ({
    id: scalar(item.partyId),
    label: scalar(item.partyDisplayName),
  }));
  const parentTarget =
    definition.formKey === "communication.create" && communicationIssue.data
      ? workUrl("issue", communicationIssue.data.id)
      : target
        ? workUrl(sourceKind(definition), target)
        : definition.formKey.startsWith("task.")
          ? "/tasks"
          : definition.formKey.startsWith("communication.")
            ? "/conversations"
            : definition.formKey === "owner_concern.create" && params.get("ownerId")
              ? `/owners/${params.get("ownerId")}/overview`
              : "/maintenance";
  const choices = {
    ...context.choices,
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
    definition.formKey === "maintenance.issue.resolve"
      ? workChildren(context.value, "appointments").filter(
          (item) =>
            scalar(item.status) === "scheduled" && Date.parse(scalar(item.startsAtUtc)) > nowMs,
        )
      : [];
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
      {!(completed && definition.formKey === "task.delete") && <ParentBackLink to={parentTarget} />}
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
                  <span>{scalar(context.value.status).replaceAll("_", " ")}</span>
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
      {!completed && definition.formKey === "maintenance.expense.link" && !resume && target && (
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
      definition.formKey === "maintenance.expense.link" &&
      !resume &&
      target &&
      expenseLinkMode === "record" ? (
        <IssueRecordAndLinkExpense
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
          definition={definition}
          timeZoneSource={context.value}
          sourceId={target}
          childId={child}
          revision={context.revision}
          initial={initial}
          choices={choices}
          canSubmit={(values) =>
            definition.formKey === "maintenance.appointment.create" ||
            definition.formKey === "maintenance.appointment.update"
              ? !(
                  scalar(values.startsAtUtc) &&
                  scalar(values.endsAtUtc) &&
                  Date.parse(scalar(values.endsAtUtc)) <= Date.parse(scalar(values.startsAtUtc))
                )
              : definition.formKey === "maintenance.issue.resolve"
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
              ? (values, locked, onChange) => (
                  <QuoteCommandContext
                    values={values}
                    source={context.value}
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
                                !quote.withdrawnAt,
                            )
                            .map((quote) => ({ id: scalar(quote.id), label: scalar(quote.label) })),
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
                            <>
                              {scalar(context.value.waitingForKind, "") && (
                                <p className="task-waiting-callout" role="note">
                                  Currently waiting on{" "}
                                  <strong>
                                    {scalar(context.value.waitingForLabel, "an external item")}
                                  </strong>{" "}
                                  — completing this task will automatically clear the waiting state
                                  {scalar(context.value.followUpAt, "") ? " and follow-up" : ""}.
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
                            </>
                          )
                        : undefined
          }
          choicesForValues={(values) =>
            context.properties
              ? {
                  ...choices,
                  ...(definition.formKey === "owner_concern.create"
                    ? {
                        ownerPartyId: [
                          ...new Map(
                            [
                              ...(values.ownerPartyId
                                ? [
                                    {
                                      id: scalar(values.ownerPartyId),
                                      label: "Selected owner — see details below",
                                    },
                                  ]
                                : []),
                              ...(context.properties
                                .find((property) => property.id === values.propertyId)
                                ?.ownerships.filter((owner) => owner.partyId && owner.party)
                                .map((owner) => ({
                                  id: owner.partyId!,
                                  label: owner.party!.displayName,
                                })) ?? []),
                              ...(context.choices.ownerPartyId ?? []),
                              ...identities,
                            ].map((item) => [item.id, item]),
                          ).values(),
                        ],
                      }
                    : {}),
                  spaceId:
                    context.properties
                      .find((property) => property.id === values.propertyId)
                      ?.spaces.filter(
                        (space) =>
                          definition.formKey === "owner_concern.create" ||
                          space.status === "active",
                      )
                      .map((space) => ({
                        id: space.id,
                        label: `${space.displayName}${space.status === "archived" ? " · Archived" : ""}`,
                      })) ?? [],
                }
              : choices
          }
          renderContext={(values, locked, onChange) =>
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
                  <QuoteCommandContext values={values} source={context.value} />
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
              <ConcernContext values={values} />
            ) : null
          }
          returnTo={parentTarget}
          reviewSource={
            definition.sourceKind
              ? async () => {
                  const latest = await source(definition, target);
                  return { revision: latest.revision, value: latest.value };
                }
              : undefined
          }
          checkSource={async (values) => {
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
              const latest = await source(definition, target);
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
