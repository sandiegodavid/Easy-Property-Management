import { UnitCapacity, useUnitCapacity } from "./unit-capacity";
import type { components } from "@epm/contracts/generated";
import {
  ExpenseDuplicateReview,
  expenseDuplicateConflict,
  expenseDuplicateInput,
  expenseDuplicateKey,
} from "./expense-duplicate-review";
import { ReadableFacts } from "./readable-facts";
import {
  createElement,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useWatch } from "react-hook-form";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import {
  ParentBackLink,
  SourceWorkflowLink as Link,
  useSourceNavigationState,
} from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { ResponsiveTable, StickyActionBar } from "@epm/ui";
import { formatUploadResponseError, validateUploadFile } from "../shared/upload-validation";
import { CAMERA_DRAFT_HINT, EvidenceFilePicker } from "../shared/evidence-file-picker";
import {
  workflows,
  dispatchWorkflow,
  record,
  scalar,
  type Workflow,
} from "@epm/contracts/workflows";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../app/workspace-gate";
import { hasMemberCapability, requiredCapabilityForWorkflow } from "../app/capabilities";
import { FormTimeZone, useFormTimeZone } from "../shared/form-time-zone";
import { useRecoverableForm, RecoveryNavigation } from "../shared/use-recoverable-form";
import { mutation } from "../shared/mutations";
import type { Recovery } from "../shared/recovery";
import { clean, Fields, type Choices } from "./fields";
import { Facts, readResult } from "./reads";
import { MoneyFacts } from "./money-presentation";
import type { ApprovalChange } from "./deposit-approval-review";
import { TaskCreateFields, TaskReminderFields, TaskWaitingFields } from "./task-fields";
import { ConcernIntake } from "./concern-intake";
import { MaintenanceCreateFields } from "./maintenance-create-fields";
import { GroupedCommandFields } from "./grouped-command-fields";
import { WorkCommandFields, hasWorkCommandFields } from "./work-command-fields";
import { AppointmentFields } from "./appointment-fields";
import { PropertyEditFields, SpaceFields } from "./property-edit-fields";
import { PropertyCreateFields } from "./property-create-fields";
import { OwnershipFields, ownershipProposalDiffers } from "./ownership-fields";
import { ownershipShareProblem } from "../shared/ownership-shares";
import { SavedCommand } from "./saved-command";
import { FormFeedback, fieldName, validateForm } from "./form-feedback";
import { DraftSaveStatus, draftSaveLabel } from "../shared/draft-save-status";
import { formatDate } from "../shared/presentation";

const workflowIntroductions: Partial<Record<Workflow["formKey"], string>> = {
  "provider.create": "Use a saved contact or enter a new person or business.",
  "provider.designate": "Add a Provider role to this shared contact.",
  "maintenance.issue.start": "Use the work journal to record progress after starting the issue.",
  "maintenance.issue.resolve":
    "Finish or cancel scheduled appointments before resolving the issue.",
  "maintenance.issue.cancel": "The issue’s history remains available after cancellation.",
  "maintenance.issue.reopen": "Give a reason for reopening this issue.",
  "maintenance.issue.return_to_open": "Move this issue from In progress back to Open.",
  "maintenance.reporter.correct": "Select who reported the issue and explain the correction.",
  "maintenance.appointment.create":
    "Schedule a visit for this issue and add any access instructions.",
  "maintenance.appointment.update":
    "Enter a reschedule reason if you change the start or end time.",
  "maintenance.appointment.finish":
    "Confirm the visit is complete, or select Cancelled and enter a reason. Resolve the issue separately.",
  "maintenance.quote.create":
    "Record a provider's offer so you can compare its scope, price and proposed dates.",
  "maintenance.assignment.create": "Choose a provider and add any work instructions.",
  "maintenance.assignment.end": "Give a reason for ending this provider’s assignment.",
  "maintenance.cost.create":
    "Record an estimate or reported cost. Record actual spending separately as a paid expense.",
  "maintenance.cost.void": "Give a reason for voiding this estimate or reported cost.",
  "maintenance.expense.link":
    "Choose a paid expense for this property. Each expense can be linked to one issue at a time.",
  "maintenance.expense.archive": "Removing the link leaves the paid expense in Money.",
  "maintenance.follow_up.create": "Create a task to track the next step for this issue.",
  "maintenance.journal.record":
    "Record what happened, when it happened, and who reported it. You can attach evidence after saving.",
  "maintenance.quote.withdraw": "Withdraw an offer that is no longer valid.",
  "maintenance.quote.decline": "Decline an offer that was not selected.",
  "communication.create": "Log a conversation that took place outside the app.",
  "communication.patch":
    "Save your changes to the draft. To add it to conversation history, use Record conversation from the draft’s page.",
  "communication.draft.record":
    "Add this draft to conversation history. You can create a follow-up task at the same time.",
  "communication.correct":
    "Explain what you’re correcting. The original conversation and its follow-up tasks stay in history.",
  "task.create": "Open Exact time & time zone to set a deadline at a specific time of day.",
  "task.edit": "Open Exact time & time zone to set a deadline at a specific time of day.",
  "task.start": "Starting the task keeps its deadline and reminders in place.",
  "task.complete":
    "Add an outcome note if useful. Completing the task clears pending reminders and waiting status.",
  "task.cancel": "Cancel a task you no longer need. Its outcome note stays in history.",
  "task.reopen":
    "Reopening brings the task back to your active list. Add any reminders you still need.",
  "task.delete": "Deleting removes the task from the task list.",
  "task.reminder.add":
    "Choose when the reminder should appear. The task’s deadline stays the same.",
  "task.reminder.acknowledge": "Mark this reminder as seen. The task stays active.",
  "task.reminder.dismiss": "Remove this reminder from the queue. The task stays active.",
  "task.waiting.set":
    "Say who or what you’re waiting for. Set a follow-up time if you want to check back later.",
  "task.waiting.clear":
    "Clear what you’re waiting for and any scheduled follow-up. The task stays active.",
  "task.waiting.reschedule":
    "Choose a new time or select Remove follow-up date to leave it unscheduled. The task deadline stays the same.",
  "owner_concern.create":
    "Choose the property’s current owner. The concern’s time is recorded when you save.",
  "owner_concern.patch": "The original owner, property, and recorded time stay the same.",
  "owner_concern.in_progress": "Confirm when you begin addressing this concern.",
  "owner_concern.open":
    "Move this concern back to Open. If it was closed, give a reason for reopening it.",
  "owner_concern.resolved":
    "Summarize how you addressed the concern. Manage any outstanding follow-up tasks separately.",
  "owner_concern.dismissed":
    "Explain why this concern no longer needs action. It stays in history.",
  "owner_concern.follow_up":
    "Name the next step and add a deadline if needed. Resolve the concern separately.",
  "maintenance.issue.patch":
    "Update issue details and reporter information together. A reporter change requires a correction reason. The property and issue status stay unchanged.",
  "finance.expense.create":
    "Record an expense you’ve already paid. Use Maintenance to track estimates.",
  "finance.expense.void":
    "Give a reason for voiding a payment recorded in error. Record money returned to you as a refund instead.",
  "finance.expense_refund.create": "Enter the amount and date of the refund you received.",
  "finance.expense_category.archive":
    "Archived categories stay on existing expenses and are hidden when you record a new expense.",
  "finance.expense_category.restore":
    "Restore the category so it can be selected for new expenses.",
  "finance.rent_expectation.void": "Give a reason for removing this charge from rent due.",
  "finance.rent_receipt.create":
    "Choose the rent periods this payment covers. You can adjust the amount applied to each period.",
  "finance.rent_receipt.void":
    "Rent receipts are immutable. Void this receipt to remove its payments from rent totals; if you are updating details such as a masked reference or note, the next screen lets you record a replacement pre-filled with the current details.",
  "finance.prepaid_check.deposit":
    "Record the deposit date. If you already recorded a payment for this check, select its existing receipt.",
  "finance.prepaid_check.return": "Record when the check was returned and why.",
  "finance.deposit_settlement.approve":
    "Approval locks in the reviewed amounts and evidence. Record any refund separately after sending it.",
  "finance.deposit_refund.create": "Enter the amount and date of the refund you sent.",
  "owner_rent_report.create":
    "Use Received on for the date the owner received the payment. Only a verified rent receipt counts as income.",
  "owner_rent_report.patch": "Use Received on for the date the owner received the payment.",
  "owner_rent_report.reject": "Explain why you’re rejecting the report. It stays in history.",
  "lease.create":
    "Use the dates in the lease agreement. Leave Lease ends on blank for an open-ended lease.",
  "lease.participant.add":
    "Enter the dates this tenant participates in the lease. Leave blank to match the lease dates.",
  "lease.participant.update":
    "Update participation dates or notes. Leave Ends on blank to match the lease end.",
  "lease.participant.remove":
    "Remove a tenant added in error. To keep their participation history, edit their end date instead.",
  "lease.execute":
    "Enter the date the lease was signed. Occupancy follows the move-in date in the lease.",
  "lease.end":
    "Enter the tenant’s actual move-out date, even if it differs from the contract end date.",
  "lease.early_move_out":
    "Record verified vacancy while the lease and rent terms remain in effect.",
  "lease.terminate": "Record the actual move-out date and the reason the lease ended early.",
  "lease.void":
    "Use Void to correct an invalid lease record. Use Record lease end or Terminate lease to record a move-out.",
  "lease.renewal.add": "Enter the proposed term and any deadlines for notice or response.",
  "lease.renewal.decide":
    "Record the decision and its date. If the renewal is exercised, record the new lease separately.",
  "lease.termination.create":
    "Enter when notice was received, the requested lease end date, and when the tenant expects to move out.",
  "lease.termination.proposal.add":
    "Use the expected move-out date for the tenant’s departure. Use the proposed termination date for the contract end.",
  "lease.termination.proposal.accept":
    "Select the proposal the parties agreed to and enter the date they accepted it.",
  "lease.termination.complete":
    "Enter the date the tenant actually moved out after meeting the agreed conditions.",
  "inspection.report.create":
    "Pick the inspection type and walkthrough date. Select a template to start with its checklist.",
  "inspection.report.areas.replace":
    "Review the checklist before saving. Renaming or moving an item keeps its evidence attached.",
  "inspection.report.acknowledge":
    "Record one acknowledgment for every lease participant active on the walkthrough date.",
  "inspection.report.finalize":
    "Review the observations and acknowledgments before finalizing. Later changes require a correction draft.",
  "inspection.report.correct":
    "Explain the correction. The original stays in history while you prepare and finalize the corrected draft.",
  "inspection.evidence.attach": "Choose a file that documents the selected observation.",
  "inspection.template.patch":
    "Template changes apply to new inspections. Existing inspections keep their saved checklists.",
  "portfolio.property.archive":
    "Archiving also archives the property’s active rentals. The property and rental history remain available.",
  "portfolio.property.restore": "Restore the property and its rentals that were archived with it.",
  "portfolio.space.restore": "Return this rental to the property’s active rental list.",
  "portfolio.space.classify":
    "Set the occupancy or availability that is missing. You can set both at once.",
  "portfolio.availability.change":
    "Choose Available later to set the first date the rental will be available.",
  "portfolio.occupancy.change": "A future date schedules the change in the property’s time zone.",
  "portfolio.occupancy.cancel": "Remove the scheduled change and keep the current occupancy.",
  "portfolio.occupancy.replace":
    "Choose the occupancy status and date that should replace the scheduled change.",
  "portfolio.occupancy.reschedule":
    "Update the status or note, or choose another future date in the property’s time zone.",
  "portfolio.occupancy.correct": "Correct the recorded status or note and explain why.",
};

export function workflowUrl(formKey: string, sourceId?: string, childId?: string) {
  const params = new URLSearchParams({ workflow: formKey });
  if (sourceId) params.set("target", sourceId);
  if (childId) params.set("child", childId);
  const family = formKey.startsWith("task.")
    ? "tasks"
    : formKey.startsWith("communication.") || formKey.startsWith("intake.")
      ? "conversations"
      : formKey.startsWith("maintenance.") || formKey.startsWith("owner_concern.")
        ? "maintenance"
        : formKey.startsWith("portfolio.")
          ? "properties"
          : formKey.startsWith("provider.")
            ? "providers"
            : formKey.startsWith("finance.") ||
                formKey.startsWith("owner_rent_report.") ||
                formKey === "file.upload"
              ? "money"
              : formKey.startsWith("lease.") ||
                  formKey.startsWith("inspection.") ||
                  formKey === "file.link.archive"
                ? "leasing"
                : formKey.startsWith("tenant.")
                  ? "tenants"
                  : "parties";
  return `/${family}?${params}`;
}

function toPayload(definition: Workflow, body: Record<string, unknown>, child?: string) {
  const values = { ...body };
  delete values.idempotencyKey;
  let payload = values;
  if (definition.formKey.startsWith("lease.")) {
    const { expectedLeaseRevision, expectedRevision, ...rest } = values;
    payload = { ...rest, expectedRevision: expectedLeaseRevision };
    if (expectedRevision !== undefined) payload.expectedSpaceRevision = expectedRevision;
  }
  if (definition.nesting === "changes") {
    const { expectedPropertyRevision, ...changes } = values;
    payload = { expectedPropertyRevision, changes };
  }
  if (definition.nesting === "occupancy") {
    const { occupancy, ...rest } = values;
    payload = { ...record(occupancy), ...rest };
  }
  if (definition.nesting === "financialChanges") {
    const { expectedRevision, ...changes } = values;
    payload = { expectedRevision, changes };
  }
  if (definition.formKey === "owner_rent_report.verify") {
    const { expectedRentLedgerRevision, ...rest } = payload;
    payload = { ...rest, expectedLedgerRevision: expectedRentLedgerRevision };
  }
  if (definition.formKey === "finance.deposit_settlement.complete") {
    const { confirmed, zeroDollarClosureConfirmed, ...rest } = payload;
    void zeroDollarClosureConfirmed;
    payload = { ...rest, ...(confirmed === undefined ? {} : { zeroRefundConfirmed: confirmed }) };
  }
  if (definition.formKey === "finance.rent_receipt.create") delete payload.leaseId;
  if (definition.formKey === "file.upload") delete payload.sizeBytes;
  if (
    definition.formKey === "maintenance.journal.record" &&
    (payload.correctedEntryKind ?? payload.entryKind) === "work_completed"
  ) {
    if (payload.operatorVerified === undefined) payload.operatorVerified = false;
    if (payload.followUpRequired === undefined) payload.followUpRequired = false;
  }
  if (["task.create", "maintenance.issue.create"].includes(definition.formKey))
    delete payload.expectedRevision;
  if (definition.formKey.startsWith("task.waiting.")) {
    const { waitingForKind, waitingForLabel, followUpAt, ...rest } = payload;
    payload = {
      ...rest,
      ...(waitingForKind === undefined ? {} : { kind: waitingForKind }),
      ...(waitingForLabel === undefined ? {} : { label: waitingForLabel }),
      ...(followUpAt === undefined ? {} : { followUpAtUtc: followUpAt }),
    };
  }
  if (definition.childKey) payload[definition.childKey] = child;
  return payload;
}
function propertyAddressKey(values: Record<string, unknown>) {
  return JSON.stringify(
    ["addressLine1", "addressLine2", "city", "region", "postalCode", "countryCode"].map((field) =>
      scalar(values[field]),
    ),
  );
}

function concernDuplicateKey(values: Record<string, unknown>) {
  return JSON.stringify(
    ["ownerPartyId", "propertyId", "concernType", "spaceId", "leaseId", "tenantPartyId"].map(
      (field) => scalar(values[field]),
    ),
  );
}

function toBody(
  definition: Workflow,
  payload: Record<string, unknown>,
  key?: string,
  sourceId?: string,
) {
  const values = { ...payload };
  if (definition.childKey) delete values[definition.childKey];
  let body = values;
  if (definition.formKey.startsWith("lease.")) {
    const { expectedRevision, expectedSpaceRevision, ...rest } = values;
    body = { ...rest, expectedLeaseRevision: expectedRevision };
    if (expectedSpaceRevision !== undefined) body.expectedRevision = expectedSpaceRevision;
  }
  if (definition.nesting === "changes") {
    const { changes, ...rest } = values;
    body = { ...rest, ...record(changes) };
  }
  if (definition.nesting === "occupancy") {
    const { reason, expectedRevision, ...occupancy } = values;
    body = { reason, expectedRevision, occupancy };
  }
  if (definition.nesting === "financialChanges") {
    const { changes, ...rest } = values;
    body = { ...rest, ...record(changes) };
  }
  if (definition.formKey === "owner_rent_report.verify") {
    const { expectedLedgerRevision, ...rest } = body;
    body = { ...rest, expectedRentLedgerRevision: expectedLedgerRevision };
  }
  if (definition.formKey === "finance.deposit_settlement.complete") {
    const { zeroRefundConfirmed, ...rest } = body;
    body = { ...rest, confirmed: zeroRefundConfirmed };
  }
  if (definition.formKey === "finance.rent_receipt.create" && sourceId) body.leaseId = sourceId;
  if (["task.create", "maintenance.issue.create"].includes(definition.formKey))
    body.expectedRevision = 0;
  if (definition.formKey.startsWith("task.waiting.")) {
    const { kind, label, followUpAtUtc, ...rest } = body;
    body = {
      ...rest,
      ...(kind === undefined ? {} : { waitingForKind: kind }),
      ...(label === undefined ? {} : { waitingForLabel: label }),
      ...(followUpAtUtc === undefined ? {} : { followUpAt: followUpAtUtc }),
    };
  }
  return key ? { ...body, idempotencyKey: key } : body;
}

export function CommandLinks({
  keys,
  target,
  child,
  query,
  title = "Actions",
  labels = {},
  collapsible = true,
  asButtons = false,
  buttonLinks = false,
  dropdown = false,
}: {
  keys: string[];
  target?: string;
  child?: string;
  query?: Record<string, string | undefined>;
  title?: string;
  labels?: Record<string, string>;
  collapsible?: boolean;
  asButtons?: boolean;
  buttonLinks?: boolean;
  dropdown?: boolean;
}) {
  const { bootstrap, scope } = useWorkspace();
  const location = useLocation();
  const navigate = useNavigate();
  const navigationState = useSourceNavigationState();
  const permittedKeys = keys.filter((key) =>
    hasMemberCapability(bootstrap, requiredCapabilityForWorkflow(key)),
  );
  const buildUrl = (key: string) => {
    const base = workflowUrl(key, target, child);
    if (!query) return base;
    const extra = new URLSearchParams();
    for (const [paramKey, paramValue] of Object.entries(query)) {
      if (paramValue) extra.set(paramKey, paramValue);
    }
    const suffix = extra.toString();
    return suffix ? `${base}${base.includes("?") ? "&" : "?"}${suffix}` : base;
  };
  if (!scope.workspaceCanWrite) return <p>Workspace writes are unavailable.</p>;
  if (permittedKeys.length === 0) return null;
  if (dropdown)
    return (
      <label className="workflow-action-select">
        {title}
        <select
          value=""
          onChange={(event) => {
            const url = buildUrl(event.target.value);
            void navigate(url, {
              state: navigationState({ returnTo: location.pathname + location.search }, url),
            });
          }}
        >
          <option value="" disabled>
            Choose an action…
          </option>
          {permittedKeys.map((key) => {
            const item = workflows.find((entry) => entry.formKey === key);
            return item ? (
              <option key={key} value={key}>
                {labels[key] ?? item.title}
              </option>
            ) : null;
          })}
        </select>
      </label>
    );
  const actions = (
    <nav aria-label={title} className={collapsible ? undefined : "workflow-actions-inline"}>
      {permittedKeys.map((key) => {
        const definition = workflows.find((item) => item.formKey === key);
        const restoreContactFocus = key.startsWith("party.") || key.startsWith("provider.");
        return (
          definition &&
          (asButtons ? (
            <button
              key={key}
              type="button"
              data-workflow={key}
              id={restoreContactFocus ? `action-${key}-${child ?? target}` : undefined}
              data-restore-record-focus={restoreContactFocus ? true : undefined}
              onClick={(event) => {
                const url = buildUrl(key);
                void navigate(url, {
                  state: navigationState(
                    { returnTo: location.pathname + location.search },
                    url,
                    event.currentTarget,
                  ),
                });
              }}
            >
              {labels[key] ?? definition.title}
            </button>
          ) : (
            <Link
              key={key}
              className={buttonLinks ? "button-link" : undefined}
              to={buildUrl(key)}
              state={{ returnTo: location.pathname + location.search }}
            >
              {labels[key] ?? definition.title}
            </Link>
          ))
        );
      })}
    </nav>
  );
  return collapsible ? (
    <details className="workflow-actions">
      <summary>{title}</summary>
      {actions}
    </details>
  ) : (
    actions
  );
}

type SourceReview = {
  revision: number;
  value: unknown;
  previousValue?: Record<string, unknown>;
  spaceRevision?: number;
  relatedRevisions?: Record<string, number>;
  approvalChanges?: ApprovalChange[];
  accept?: () => void;
};

type CommandHostBaseProps = {
  definition: Workflow;
  submitLabel?: string;
  propertyTimeZone?: string;
  restoredUnits?: number;
  portfolioLocalDate?: string;
  retainedOpeningDate?: string;
  rentalKind?: string;
  timeZoneSource?: Record<string, unknown>;
  ownershipTimeline?: components["schemas"]["OwnershipResponse"][];
  sourceId?: string;
  childId?: string;
  revision: number;
  choicesForValues?: (values: Record<string, unknown>) => Choices;
  returnTo?: string;
  onSaved?: () => void;
  onDuplicateParty?: (payload: Record<string, unknown>, ids: string[]) => void;
  reviewSource?: (values?: Record<string, unknown>) => Promise<SourceReview>;
  checkSource?: (values: Record<string, unknown>) => Promise<void>;
  canSubmit?: (values: Record<string, unknown>) => boolean;
  submitBlockedReason?: (values: Record<string, unknown>) => string | undefined;
  renderContext?: (
    values: Record<string, unknown>,
    locked: boolean,
    onChange: (values: Record<string, unknown>) => void,
    openRelatedSetup: (to: string, selectsProvider?: boolean) => void,
  ) => ReactNode;
  renderFields?: (
    values: Record<string, unknown>,
    locked: boolean,
    onChange: (values: Record<string, unknown>) => void,
    openExpenseSetup: (kind: "category" | "provider") => void,
    openRelatedSetup: (to: string, selectsProvider?: boolean) => void,
  ) => ReactNode;
};

type CommandLoaderProps = CommandHostBaseProps & {
  initial?: Record<string, unknown>;
  choices?: Choices;
  showParentLink?: boolean;
  embedded?: boolean;
};

type CommandEditorProps = CommandHostBaseProps & {
  initial: Record<string, unknown>;
  choices: Choices;
  recovered?: Recovery;
  showParentLink: boolean;
  embedded: boolean;
};

export function CommandLoader({
  definition,
  submitLabel,
  propertyTimeZone,
  restoredUnits,
  portfolioLocalDate,
  retainedOpeningDate,
  ownershipTimeline,
  rentalKind,
  timeZoneSource,
  sourceId,
  childId,
  revision,
  initial = {},
  choices = {},
  choicesForValues,
  returnTo,
  showParentLink = true,
  embedded = false,
  onSaved,
  onDuplicateParty,
  reviewSource,
  checkSource,
  renderContext,
  renderFields,
  canSubmit,
  submitBlockedReason,
}: CommandLoaderProps) {
  const { bootstrap, scope } = useWorkspace();
  const location = useLocation();
  const requiredCap = requiredCapabilityForWorkflow(definition.formKey);
  const [blockedAtEntry] = useState(() => !hasMemberCapability(bootstrap, requiredCap));
  const resetCommand = (location.state as { resetCommand?: number } | null)?.resetCommand ?? "";
  const [params] = useSearchParams();
  const recoveryId = params.get("resume");
  const recovery = useQuery({
    queryKey: scope.key("workflow-recovery", recoveryId),
    enabled: !!recoveryId && !blockedAtEntry,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/operator/recovery/{record_id}", {
        signal,
        params: { path: { record_id: recoveryId! } },
      });
      if (!response.data) throw new Error("Could not load this unfinished form.");
      if (
        response.data.formKey !== definition.formKey ||
        response.data.sourceId !== (sourceId ?? null)
      )
        throw new Error("This form belongs to a different workflow or source.");
      return response.data;
    },
  });
  if (blockedAtEntry) {
    return (
      <section
        className="settings-card"
        aria-label="Read-only access"
        data-testid="read-only-access-notice"
      >
        <ParentBackLink to={returnTo ?? "/home"}>← Back</ParentBackLink>
        <h2>Read-only access</h2>
        <p>Your workspace role does not permit creating or editing this record.</p>
      </section>
    );
  }
  if (recoveryId && recovery.isPending) return <p role="status">Loading unfinished form…</p>;
  if (recovery.error) return <p role="alert">{recovery.error.message}</p>;
  const selectedChild =
    childId ??
    (definition.childKey && recovery.data
      ? scalar(recovery.data.payload[definition.childKey])
      : undefined);
  return (
    <CommandEditor
      key={`${scope.workspaceId}:${scope.runtimeEpoch}:${definition.formKey}:${sourceId}:${selectedChild}:${recoveryId}:${resetCommand}`}
      definition={definition}
      submitLabel={submitLabel}
      propertyTimeZone={propertyTimeZone}
      restoredUnits={restoredUnits}
      portfolioLocalDate={portfolioLocalDate}
      retainedOpeningDate={retainedOpeningDate}
      ownershipTimeline={ownershipTimeline}
      rentalKind={rentalKind}
      timeZoneSource={timeZoneSource}
      sourceId={sourceId}
      childId={selectedChild}
      revision={revision}
      initial={initial}
      choices={choices}
      choicesForValues={choicesForValues}
      recovered={recovery.data}
      returnTo={returnTo}
      showParentLink={showParentLink}
      embedded={embedded}
      onSaved={onSaved}
      onDuplicateParty={onDuplicateParty}
      reviewSource={reviewSource}
      checkSource={checkSource}
      renderContext={renderContext}
      renderFields={renderFields}
      canSubmit={canSubmit}
      submitBlockedReason={submitBlockedReason}
    />
  );
}

function CommandEditor({
  definition,
  submitLabel,
  propertyTimeZone,
  restoredUnits,
  portfolioLocalDate,
  retainedOpeningDate,
  ownershipTimeline,
  rentalKind,
  timeZoneSource = {},
  sourceId,
  childId,
  revision,
  initial,
  choices,
  choicesForValues,
  recovered,
  returnTo,
  showParentLink,
  embedded,
  onSaved,
  onDuplicateParty,
  reviewSource,
  checkSource,
  renderContext,
  renderFields,
  canSubmit,
  submitBlockedReason,
}: CommandEditorProps) {
  const { scope } = useWorkspace();
  const submitHintId = useId();
  const navigate = useNavigate();
  const [concernEligibility, setConcernEligibility] = useState<string>();
  const [showSubmitted, setShowSubmitted] = useState(false);
  const [recoveryBusy, setRecoveryBusy] = useState(false);
  const location = useLocation();
  const addingContact = definition.formKey === "party.contact.add";
  const editingContact = definition.formKey === "party.contact.update";
  const removingContact = definition.formKey === "party.contact.archive";
  const personEdit =
    definition.formKey === "party.patch" || addingContact || editingContact || removingContact;
  const hasContextNavigation =
    [
      "portfolio.ownerships.replace",
      "portfolio.property.patch",
      "portfolio.space.patch",
      "portfolio.property.create",
      "portfolio.space.archive",
      "portfolio.space.classify",
      "portfolio.availability.change",
      "portfolio.occupancy.change",
    ].includes(definition.formKey) || personEdit;
  const commandTitle = addingContact
    ? "Add contact details"
    : editingContact
      ? "Edit contact details"
      : removingContact
        ? "Remove contact details"
        : definition.formKey === "party.patch"
          ? "Edit name and identity"
          : definition.formKey === "provider.create"
            ? "Add provider"
            : definition.title;
  const editSubject = /^Edit (.+)$/i.exec(commandTitle)?.[1];
  const correctionSubject = /^Correct (.+)$/i.exec(commandTitle)?.[1];
  const [id] = useState(() => recovered?.id ?? crypto.randomUUID());
  const [error, setError] = useState<string>();
  const [sourceCheckFailed, setSourceCheckFailed] = useState(false);
  const [feedbackAttempt, setFeedbackAttempt] = useState(0);
  const [review, setReview] = useState<SourceReview>();
  const [reviewedOwnershipTimeline, setReviewedOwnershipTimeline] =
    useState<typeof ownershipTimeline>();
  const checkingApproval = useRef(false);
  const settlementApproval = definition.formKey === "finance.deposit_settlement.approve";
  const focusApprovalReview = useCallback(
    (heading: HTMLHeadingElement | null) => {
      if (settlementApproval) heading?.focus();
    },
    [settlementApproval],
  );
  const [attachment, setAttachment] = useState<File>();
  const [intakeFiles, setIntakeFiles] = useState<File[]>([]);
  const [clearedRecoveredFile, setClearedRecoveredFile] = useState(false);
  const [clearedRecoveredIntake, setClearedRecoveredIntake] = useState(false);
  const evidenceFileInputRef = useRef<HTMLInputElement>(null);
  const evidenceCameraInputRef = useRef<HTMLInputElement>(null);
  const intakeFileInputRef = useRef<HTMLInputElement>(null);
  const intakeCameraInputRef = useRef<HTMLInputElement>(null);
  const [selecting, setSelecting] = useState(false);
  const [addingOwner, setAddingOwner] = useState(false);
  const [ownershipReviewRequired, setOwnershipReviewRequired] = useState(
    () =>
      definition.formKey === "portfolio.ownerships.replace" &&
      recovered?.status === "active" &&
      !!ownershipTimeline &&
      ownershipProposalDiffers(
        ownershipTimeline,
        toBody(definition, recovered.payload, undefined, sourceId),
      ),
  );
  const evidence =
    definition.formKey === "inspection.evidence.attach" || definition.formKey === "file.upload";
  const [removalConfirmed, setRemovalConfirmed] = useState(false);
  const requiresRemovalConfirmation =
    definition.formKey === "lease.participant.remove" ||
    (definition.formKey.startsWith("finance.") && definition.formKey.endsWith(".delete"));
  const [candidates, setCandidates] = useState<string[]>([]);
  const [receiptCandidates, setReceiptCandidates] = useState<string[]>([]);
  const creatingProperty = definition.formKey === "portfolio.property.create";
  const [propertyReview, setPropertyReview] = useState<{
    key: string;
    token: string;
    candidates: Record<string, unknown>[];
  }>();
  const creatingConcern = definition.formKey === "owner_concern.create";
  const [concernReview, setConcernReview] = useState<
    | {
        key: string;
        reviewToken: string;
        candidates: Record<string, unknown>[];
      }
    | undefined
  >(() => {
    const stored = record(record(location.state).duplicateConcernReview);
    return recovered?.id === stored.draftId &&
      typeof stored.key === "string" &&
      typeof stored.reviewToken === "string" &&
      Array.isArray(stored.candidates)
      ? {
          key: stored.key,
          reviewToken: stored.reviewToken,
          candidates: stored.candidates.map(record),
        }
      : undefined;
  });
  const [concernSuccessor, setConcernSuccessor] = useState<string>();
  const [expenseReview, setExpenseReview] = useState<{
    key: string;
    reviewToken: string;
    candidates: Record<string, unknown>[];
  }>();
  const revisionField =
    definition.sourceKind === "property" || definition.formKey === "portfolio.property.create"
      ? "expectedPropertyRevision"
      : definition.formKey.startsWith("lease.")
        ? "expectedLeaseRevision"
        : "expectedRevision";
  const occupancyCorrection = definition.formKey === "portfolio.occupancy.correct";
  const correctionDate = occupancyCorrection ? scalar(record(initial.occupancy).effectiveOn) : "";
  const keepCorrectionDate = useCallback(
    (values: Record<string, unknown>) =>
      correctionDate
        ? { ...values, occupancy: { ...record(values.occupancy), effectiveOn: correctionDate } }
        : values,
    [correctionDate],
  );
  const project = useCallback(
    (values: { data: Record<string, unknown> }) => {
      const cleaned = record(clean(definition.schema, keepCorrectionDate(values.data)));
      if (Array.isArray(cleaned.ownerships)) {
        cleaned.ownerships = cleaned.ownerships.map((entry) => {
          const item = record(entry);
          const rawShare = item.sharePercent;
          if (rawShare !== null && rawShare !== undefined && rawShare !== "") {
            const shareText =
              typeof rawShare === "string" || typeof rawShare === "number"
                ? String(rawShare).trim()
                : "";
            const num = Number(shareText);
            const validShare =
              shareText !== "" &&
              Number.isFinite(num) &&
              num > 0 &&
              num <= 100 &&
              /^\d{1,3}(\.\d{1,2})?$/.test(shareText);
            if (!validShare) return { ...item, sharePercent: null };
          }
          return item;
        });
      }
      return toPayload(definition, cleaned, childId);
    },
    [definition, childId, keepCorrectionDate],
  );
  const { form, controller, state, blocker } = useRecoverableForm<{
    data: Record<string, unknown>;
  }>({
    id,
    identity: {
      formKey: definition.formKey,
      schemaVersion: 1,
      sourceKind: definition.sourceKind,
      sourceId: sourceId ?? null,
      baseSourceRevision: definition.sourceKind ? String(revision) : null,
    },
    initial: {
      data: recovered
        ? {
            ...(definition.formKey === "portfolio.property.create"
              ? { countryCode: "US", duplicateReviewToken: "check" }
              : {}),
            ...toBody(definition, recovered.payload, undefined, sourceId),
          }
        : { ...initial, [revisionField]: revision },
    },
    recovered,
    project,
  });
  const values = useWatch({ control: form.control, name: "data" }) ?? {};
  const capacityDelta =
    definition.formKey === "portfolio.property.create"
      ? values.inventoryLayout === "office_suites" && Array.isArray(values.spaces)
        ? values.spaces.length
        : 1
      : definition.formKey === "portfolio.space.create" ||
          definition.formKey === "portfolio.space.restore"
        ? 1
        : restoredUnits;
  const preview = useUnitCapacity(
    state.command === "outcome_unknown" || state.command === "committed"
      ? undefined
      : capacityDelta,
    state.command === "rejected" ? String(state.record?.revision) : undefined,
  );
  const [editBlocked, setEditBlocked] = useState(false);
  const choosingMaintenanceProvider = [
    "maintenance.assignment.create",
    "maintenance.quote.create",
  ].includes(definition.formKey);
  const creatingExpense = definition.formKey === "finance.expense.create";
  const maintenanceProviderSetup = useRef(false);
  useEffect(() => {
    if (
      !choosingMaintenanceProvider ||
      recovered?.status !== "active" ||
      state.editAuthority === "required" ||
      maintenanceProviderSetup.current
    )
      return;
    const params = new URLSearchParams(location.search);
    const provider = params.get("selectedMaintenanceProvider");
    if (!provider || params.get("providerSetupRevision") !== String(recovered.revision)) return;
    maintenanceProviderSetup.current = true;
    const next = {
      ...form.getValues("data"),
      providerPartyId: provider,
      ...(definition.formKey === "maintenance.assignment.create"
        ? {
            quoteId: undefined,
            selectionReason: undefined,
            directAssignmentConfirmed: true,
            avoidOverrideConfirmed: undefined,
            avoidOverrideReason: undefined,
          }
        : {}),
    };
    form.setValue("data", next);
    controller.edit(project({ data: next }));
    void controller
      .flush()
      .catch((failure: unknown) =>
        setError(
          failure instanceof Error ? failure.message : "Could not save the selected provider.",
        ),
      );
  }, [
    choosingMaintenanceProvider,
    recovered,
    state.editAuthority,
    definition.formKey,
    form,
    controller,
    project,
    location.search,
  ]);
  const setupSelection = useRef(false);
  useEffect(() => {
    if (
      !creatingExpense ||
      !recovered ||
      recovered.status !== "active" ||
      state.editAuthority === "required" ||
      setupSelection.current
    )
      return;
    const params = new URLSearchParams(location.search);
    const category = params.get("createdExpenseCategory");
    const provider = params.get("createdExpenseProvider");
    if (!category && !provider) return;
    setupSelection.current = true;
    form.setValue("data", {
      ...form.getValues("data"),
      ...(category ? { categoryId: category } : {}),
      ...(provider
        ? {
            providerPartyId: provider,
            payeeName: undefined,
            duplicateConfirmed: false,
            duplicateReviewToken: undefined,
          }
        : {}),
    });
    params.delete("createdExpenseCategory");
    params.delete("createdExpenseProvider");
    void controller
      .flush()
      .then(() => navigate(`/money?${params}`, { replace: true }))
      .catch((failure: unknown) =>
        setError(failure instanceof Error ? failure.message : "Could not save the expense draft."),
      );
  }, [
    creatingExpense,
    recovered,
    state.editAuthority,
    form,
    controller,
    location.search,
    navigate,
  ]);

  const pendingPropertyReview =
    propertyReview?.key === propertyAddressKey(values) ? propertyReview : undefined;
  const displayedExpenseReview =
    creatingExpense && expenseReview?.key === expenseDuplicateKey(values)
      ? expenseReview
      : undefined;
  const displayedConcernReview =
    creatingConcern && concernReview?.key === concernDuplicateKey(values)
      ? concernReview
      : undefined;
  const concernCandidates = displayedConcernReview?.candidates ?? [];
  const currentConcernReview =
    !!displayedConcernReview && displayedConcernReview.reviewToken === values.duplicateReviewToken;
  function changeFields(next: Record<string, unknown>) {
    if (creatingProperty && propertyAddressKey(values) !== propertyAddressKey(next)) {
      setPropertyReview(undefined);
      form.setValue("data", { ...next, duplicateReviewToken: "check" });
      return;
    }
    if (creatingConcern && concernDuplicateKey(values) !== concernDuplicateKey(next)) {
      setConcernReview(undefined);
      form.setValue("data", {
        ...next,
        duplicateConfirmed: undefined,
        duplicateReason: undefined,
        duplicateReviewToken: undefined,
      });
      return;
    }
    if (creatingExpense && expenseDuplicateKey(values) !== expenseDuplicateKey(next)) {
      setExpenseReview(undefined);
      form.setValue("data", {
        ...next,
        duplicateConfirmed: false,
        duplicateReviewToken: undefined,
      });
      return;
    }
    form.setValue("data", next);
  }
  async function reviewExpenseBeforeSave() {
    const key = expenseDuplicateKey(values);
    const review = readResult(
      await api.POST("/api/expenses/duplicate-review", {
        body: expenseDuplicateInput(values),
      }),
    );
    const current = form.getValues("data");
    if (key !== expenseDuplicateKey(current)) {
      throw new Error("Payment details changed during review. Save again to check for duplicates.");
    }
    const token = review.reviewToken;
    setExpenseReview(
      token ? { key, reviewToken: token, candidates: review.candidates } : undefined,
    );
    if (token && (current.duplicateConfirmed !== true || current.duplicateReviewToken !== token))
      throw new Error("Review the current matching expenses before recording a separate payment.");
  }

  const leasingDocumentUpload =
    definition.formKey === "file.upload" &&
    ["lease", "lease_termination_case"].includes(scalar(values.entityType));
  const concernAttachment =
    definition.formKey === "file.upload" && values.entityType === "owner_concern";
  const leasingEvidence =
    leasingDocumentUpload || definition.formKey === "inspection.evidence.attach";
  const defaultZone = useFormTimeZone(
    values,
    timeZoneSource,
    definition.formKey.startsWith("task.reminder.") ||
      /dueTimezone|remindAtUtc|scheduledTimezone|followUpTimezone/.test(
        JSON.stringify(definition.schema),
      ),
    propertyTimeZone,
  );
  const locked =
    recoveryBusy ||
    state.editAuthority === "required" ||
    defaultZone.pending ||
    !!defaultZone.error ||
    state.command === "submitting" ||
    state.command === "outcome_unknown" ||
    state.command === "committed" ||
    state.draft === "conflicted";
  async function dispatch(saved: Recovery, headers?: Record<string, string>) {
    const key = saved.attemptKey;
    if (!key) throw new Error("Prepare the original command identity first.");
    return mutation<unknown>(async () => {
      if (definition.formKey === "intake.source.import") {
        const manifest = saved.payload.attachments as {
          role: "source_attachment" | "raw_source";
          contentSha256: string;
        }[];
        if (intakeFiles.length !== manifest.length)
          throw new Error("Reselect every original attachment in order.");
        for (const [index, file] of intakeFiles.entries()) {
          const metadata = await evidenceMetadata(file);
          if (metadata.contentSha256 !== manifest[index].contentSha256)
            throw new Error("Selected evidence does not match the saved attachment manifest.");
        }
        const { expectedRevision, attachments, ...metadata } = saved.payload;
        void expectedRevision;
        void attachments;
        const body = new FormData();
        body.append("metadata", JSON.stringify({ ...metadata, idempotencyKey: key }));
        body.append("attachmentRoles", JSON.stringify(manifest.map((entry) => entry.role)));
        for (const file of intakeFiles) body.append("files", file);
        return api.POST("/api/intake/sources/import", {
          body: { metadata: "", files: [] },
          bodySerializer: () => body,
          headers,
        });
      }
      if (evidence) {
        if (!attachment) throw new Error("Reselect the original evidence before retrying.");
        const selected = await evidenceMetadata(attachment);
        for (const key of Object.keys(selected).filter(
          (key) => definition.formKey !== "file.upload" || key !== "sizeBytes",
        ))
          if (selected[key] !== saved.payload[key])
            throw new Error(
              "Selected evidence does not match the saved file. Reselect the original file.",
            );
        const body = new FormData();
        body.append("file", attachment);
        body.append("purpose", scalar(saved.payload.purpose));
        if (definition.formKey === "file.upload") {
          body.append("entity_type", scalar(saved.payload.entityType));
          body.append("entity_id", scalar(saved.payload.entityId));
          body.append("idempotency_key", key);
          const uploaded = await api.POST("/api/files", {
            body: {
              file: "",
              entity_type: scalar(saved.payload.entityType),
              entity_id: scalar(saved.payload.entityId),
              purpose: scalar(saved.payload.purpose),
              idempotency_key: key,
            },
            bodySerializer: () => body,
            headers,
          });
          return enrichUploadError(uploaded);
        }
        body.append("expected_revision", scalar(saved.payload.expectedRevision));
        body.append("idempotency_key", key);
        const attached = await api.POST("/api/condition-observations/{observation_id}/evidence", {
          params: { path: { observation_id: sourceId! } },
          body: {
            file: "",
            purpose: saved.payload.purpose as "condition_photo" | "supporting_document",
            expected_revision: Number(saved.payload.expectedRevision),
            idempotency_key: key,
          },
          bodySerializer: () => body,
          headers,
        });
        return enrichUploadError(attached);
      }
      const response = await dispatchWorkflow(
        definition.formKey,
        sourceId ?? "",
        scalar(saved.payload[definition.childKey ?? ""], childId),
        toBody(definition, saved.payload, key, sourceId),
        headers,
      );
      const identifiers = record(record(response.error).detail).candidatePartyIds;
      const detail = record(record(response.error).detail);
      if (
        creatingProperty &&
        detail.code === "portfolio_duplicate_review" &&
        typeof detail.reviewToken === "string" &&
        Array.isArray(detail.candidates)
      ) {
        setPropertyReview({
          key: propertyAddressKey(saved.payload),
          token: detail.reviewToken,
          candidates: detail.candidates.map(record),
        });
      }
      if (
        creatingConcern &&
        typeof detail.reviewToken === "string" &&
        Array.isArray(detail.candidates)
      ) {
        setConcernReview({
          key: concernDuplicateKey(saved.payload),
          reviewToken: detail.reviewToken,
          candidates: detail.candidates.map(record),
        });
      }
      if (creatingConcern && typeof detail.successorId === "string")
        setConcernSuccessor(detail.successorId);
      if (definition.formKey === "owner_rent_report.verify") {
        const ids = record(detail.details).candidateReceiptIds;
        if (Array.isArray(ids))
          setReceiptCandidates(
            ids.filter((id): id is string => typeof id === "string").slice(0, 10),
          );
      }
      const duplicate = creatingExpense ? expenseDuplicateConflict(response.error) : undefined;
      if (duplicate) setExpenseReview({ ...duplicate, key: expenseDuplicateKey(saved.payload) });
      if (Array.isArray(identifiers)) {
        const ids = identifiers
          .filter((item): item is string => typeof item === "string")
          .slice(0, 10);
        if (onDuplicateParty) onDuplicateParty(saved.payload, ids);
        else setCandidates(ids);
      }
      return response;
    });
  }
  function openRelatedSetup(to: string, selectsProvider = false) {
    setRecoveryBusy(true);
    void action(async () => {
      await controller.flush();
      if (
        controller.getSnapshot().draft === "failed" ||
        controller.getSnapshot().draft === "conflicted"
      )
        throw new Error("Save this unfinished form before opening the related record.");
      const resume = new URLSearchParams(location.search);
      resume.set("resume", controller.id);
      resume.delete("selectedMaintenanceProvider");
      if (selectsProvider)
        resume.set(
          "providerSetupRevision",
          String(controller.getSnapshot().record?.revision ?? ""),
        );
      const returnTo = `${location.pathname}?${resume}`;
      const url = new URL(to, window.location.origin);
      if (selectsProvider) url.searchParams.set("maintenanceReturn", returnTo);
      const previousHandoff = new URLSearchParams(location.search).get("maintenanceReturn");
      if (previousHandoff && url.searchParams.get("workflow")?.startsWith("provider."))
        url.searchParams.set("maintenanceReturn", previousHandoff);
      await navigate(url.pathname + url.search + url.hash, { state: { returnTo } });
    }).finally(() => setRecoveryBusy(false));
  }

  function openExpenseSetup(kind: "category" | "provider") {
    setRecoveryBusy(true);
    void action(async () => {
      await controller.flush();
      const setup =
        kind === "category"
          ? "/money?workflow=finance.expense_category.create"
          : "/providers?workflow=provider.create";
      await navigate(`${setup}&expenseDraft=${controller.id}`, {
        state: { returnTo: `/money?workflow=finance.expense.create&resume=${controller.id}` },
      });
    }).finally(() => setRecoveryBusy(false));
  }

  async function action(operation: () => Promise<unknown>) {
    setError(undefined);
    try {
      await operation();
      const deletedTask =
        definition.formKey === "task.delete" &&
        sourceId &&
        controller.getSnapshot().command === "committed"
          ? sourceId
          : undefined;
      const deletedTaskReads = deletedTask
        ? [scope.key("work-record", "task", deletedTask), scope.key("task-reminders", deletedTask)]
        : [];
      for (const queryKey of deletedTaskReads) {
        scope.client.removeQueries({ queryKey });
      }
      if (
        sourceId &&
        controller.getSnapshot().command === "committed" &&
        (definition.sourceKind === "party" || definition.sourceKind === "tenant")
      ) {
        scope.client.removeQueries({
          queryKey: scope.key("identity-record", sourceId),
          exact: true,
        });
        if (definition.sourceKind === "tenant") {
          scope.client.removeQueries({
            queryKey: scope.key("tenant-record", sourceId),
            exact: true,
          });
        }
      }
      await scope.client.invalidateQueries({
        predicate: (query) =>
          query.queryKey[0] === scope.workspaceId &&
          !scalar(query.queryKey[2]).endsWith("command-source") &&
          query.queryKey[2] !== "saved-command" &&
          query.queryKey[2] !== "workflow-recovery" &&
          query.queryKey[2] !== "recovery",
        refetchType: "all",
      });
      await scope.client.invalidateQueries({
        predicate: (query) =>
          query.queryKey[0] === scope.workspaceId &&
          scalar(query.queryKey[2]).endsWith("command-source"),
        refetchType: "none",
      });
    } catch (cause) {
      setError(cause instanceof Error ? cause.message : "Command failed.");
      setFeedbackAttempt((attempt) => attempt + 1);
      await scope.client.invalidateQueries({
        predicate: (query) =>
          query.queryKey[0] === scope.workspaceId &&
          !scalar(query.queryKey[2]).endsWith("command-source") &&
          query.queryKey[2] !== "saved-command" &&
          query.queryKey[2] !== "recovery" &&
          query.queryKey[2] !== "workflow-recovery",
      });
    }
  }
  async function readCurrent() {
    if (!sourceId) throw new Error("This command has no current source.");
    if (reviewSource) {
      setReview(await reviewSource(values));
      return;
    }
    switch (definition.sourceKind) {
      case "lease": {
        const lease = readResult(
          await api.GET("/api/leases/{lease_id}", { params: { path: { lease_id: sourceId } } }),
        );
        const space =
          "expectedRevision" in (definition.schema.properties ?? {})
            ? readResult(
                await api.GET("/api/spaces/{space_id}/status", {
                  params: { path: { space_id: lease.spaceId } },
                }),
              )
            : undefined;
        setReview({ revision: lease.leaseRevision, value: lease, spaceRevision: space?.revision });
        break;
      }
      case "property": {
        const changingOwnership = definition.formKey === "portfolio.ownerships.replace";
        const item = readResult(
          await api.GET("/api/properties/{property_id}", {
            params: {
              path: { property_id: sourceId },
              query: changingOwnership ? { includeOwnershipTimeline: true } : undefined,
            },
          }),
        );
        setReview({
          revision: item.propertyRevision,
          value: item,
          accept: changingOwnership
            ? () => setReviewedOwnershipTimeline(item.ownershipTimeline ?? undefined)
            : undefined,
        });
        break;
      }
      case "space": {
        const item = readResult(
          await api.GET("/api/spaces/{space_id}/status", {
            params: { path: { space_id: sourceId } },
          }),
        );
        setReview({ revision: item.revision, value: item });
        break;
      }
      case "party": {
        const item = readResult(
          await api.GET("/api/parties/{party_id}", { params: { path: { party_id: sourceId } } }),
        );
        setReview({ revision: item.revision, value: item });
        break;
      }
      case "tenant": {
        const item = readResult(
          await api.GET("/api/tenants/{party_id}", { params: { path: { party_id: sourceId } } }),
        );
        setReview({ revision: item.profile.revision, value: item.profile });
        break;
      }
      case "provider": {
        const item = readResult(
          await api.GET("/api/providers/{party_id}", { params: { path: { party_id: sourceId } } }),
        );
        setReview({ revision: item.profile.revision, value: item.profile });
        break;
      }
      case "provider_category": {
        const items = readResult(
          await api.GET("/api/provider-categories", { params: { query: { archiveState: "all" } } }),
        );
        const item = items.find((value) => value.id === sourceId);
        if (!item) throw new Error("Category unavailable.");
        setReview({ revision: item.revision, value: item });
        break;
      }
    }
  }
  const back =
    typeof record(location.state).returnTo === "string"
      ? String(record(location.state).returnTo)
      : (returnTo ??
        (definition.sourceKind === "property"
          ? `/properties/${sourceId}/overview`
          : definition.sourceKind === "space"
            ? `/properties?space=${sourceId}`
            : definition.sourceKind === "provider"
              ? `/providers/${sourceId}/details`
              : definition.sourceKind === "tenant"
                ? `/tenants?identity=${sourceId}`
                : definition.sourceKind === "party"
                  ? `/parties?identity=${sourceId}`
                  : `/${definition.formKey.startsWith("provider.") ? "providers" : definition.formKey.startsWith("tenant.") ? "tenants" : definition.formKey.startsWith("party.") ? "parties" : definition.formKey.startsWith("lease.") || definition.formKey.startsWith("inspection.") ? "leasing" : "properties"}`));
  const currentSourceAction =
    definition.sourceKind &&
    state.command !== "outcome_unknown" &&
    state.command !== "committed" &&
    state.command !== "submitting" ? (
      <button
        type="button"
        onClick={() => {
          void action(readCurrent);
        }}
      >
        {personEdit
          ? "Check latest contact record"
          : definition.formKey === "portfolio.ownerships.replace"
            ? "Check latest property record"
            : definition.formKey.startsWith("task.")
              ? "Review current task"
              : definition.formKey.startsWith("owner_concern.")
                ? "Review latest concern"
                : settlementApproval
                  ? "Refresh approval review"
                  : "Refresh latest record"}
      </button>
    ) : null;
  const submitValues =
    creatingConcern && !currentConcernReview
      ? {
          ...values,
          duplicateConfirmed: undefined,
          duplicateReason: undefined,
          duplicateReviewToken: undefined,
        }
      : values;
  const submitHint = scope.canWrite
    ? (concernEligibility ?? submitBlockedReason?.(submitValues))
    : undefined;
  const saveActions = (
    <>
      <button
        type="submit"
        aria-describedby={submitHint ? submitHintId : undefined}
        disabled={
          !scope.canWrite ||
          selecting ||
          addingOwner ||
          preview.blocked ||
          ownershipReviewRequired ||
          (settlementApproval && !!review) ||
          !!submitHint ||
          (!!pendingPropertyReview &&
            values.duplicateReviewToken !== pendingPropertyReview.token) ||
          canSubmit?.(values) === false
        }
      >
        {submitLabel ??
          (definition.formKey === "communication.create"
            ? values.record === true
              ? "Record conversation"
              : "Save as draft"
            : definition.formKey === "maintenance.issue.patch"
              ? "Save issue changes"
              : definition.formKey === "maintenance.issue.start"
                ? "Start work"
                : definition.formKey === "maintenance.issue.resolve"
                  ? "Resolve issue"
                  : definition.formKey === "maintenance.issue.cancel"
                    ? "Cancel issue"
                    : definition.formKey === "maintenance.quote.withdraw"
                      ? "Withdraw quote"
                      : definition.formKey === "maintenance.quote.decline"
                        ? "Decline quote"
                        : removingContact
                          ? "Remove contact details"
                          : editingContact
                            ? "Save contact details"
                            : definition.formKey === "party.patch"
                              ? "Save name and identity"
                              : definition.formKey === "portfolio.ownerships.replace"
                                ? "Save ownership change"
                                : definition.formKey === "portfolio.availability.change"
                                  ? "Save availability"
                                  : definition.formKey === "portfolio.occupancy.change"
                                    ? "Save occupancy"
                                    : editSubject
                                      ? `Save ${editSubject.toLowerCase()} changes`
                                      : correctionSubject
                                        ? `Save ${correctionSubject.toLowerCase()} correction`
                                        : commandTitle)}
      </button>
      {submitHint && (
        <span id={submitHintId} className="command-submit-hint">
          {submitHint}
        </span>
      )}
      {state.draft === "failed" && (
        <button
          type="button"
          disabled={!scope.canWrite || addingOwner}
          onClick={() => {
            void action(() => controller.flush());
          }}
        >
          {draftSaveLabel(state.draft)}
        </button>
      )}
      <button
        type="button"
        disabled={recoveryBusy || addingOwner || selecting || !scope.canWrite}
        onClick={() => {
          setRecoveryBusy(true);
          void action(async () => {
            await controller.flush();
            await navigate("/settings/recovery");
          }).finally(() => setRecoveryBusy(false));
        }}
      >
        Save and close
      </button>
      <button
        type="button"
        disabled={recoveryBusy || !scope.canWrite}
        onClick={() => {
          if (
            !window.confirm(
              "Discard this saved form? This removes unfinished input, not an official record.",
            )
          )
            return;
          setRecoveryBusy(true);
          void action(async () => {
            await controller.discard();
            await navigate(recovered ? "/settings/recovery" : back);
          }).finally(() => setRecoveryBusy(false));
        }}
      >
        Discard changes
      </button>
    </>
  );
  if (state.command === "committed" && state.record?.receipt)
    return (
      <SavedCommand
        definition={definition}
        recovery={state.record}
        sourceId={sourceId}
        back={back}
        embedded={embedded}
        onSaved={onSaved}
        scheduleZone={defaultZone}
      />
    );
  const blockedEntry =
    preview.decision?.available === 0 &&
    preview.decision.reason === "unit_limit_exceeded" &&
    !editBlocked &&
    controller.isPristine &&
    !recovered &&
    !locked;
  const capacityPanel = capacityDelta !== undefined && !locked && (
    <UnitCapacity
      preview={preview}
      close={() => void navigate(back)}
      edit={blockedEntry ? () => setEditBlocked(true) : undefined}
      manage={controller.isPristine ? undefined : () => openRelatedSetup("/properties?units=all")}
    />
  );
  if (blockedEntry)
    return (
      <section aria-label={commandTitle}>
        <h2>{commandTitle}</h2>
        {capacityPanel}
      </section>
    );
  return createElement(
    FormTimeZone.Provider,
    { value: defaultZone.timeZone },
    <section aria-label={commandTitle} className="command-editor">
      {defaultZone.pending && <p role="status">Loading property time zone…</p>}
      {defaultZone.error && (
        <p role="alert">Could not load the property's time zone. Reload the form to try again.</p>
      )}
      {showParentLink && !hasContextNavigation && <ParentBackLink to={back} />}
      <h2>{commandTitle}</h2>
      {capacityPanel}
      <RecoveryNavigation controller={controller} blocker={blocker} showActions={false} />
      {state.command === "outcome_unknown" && (
        <section aria-label="Submission needs checking">
          <p role="status">Submission needs checking</p>
          <h3>Check whether your submission completed</h3>
          <p>
            Your submitted information is saved and protected. Check the result before changing it
            or trying again.
          </p>
          {(evidence || definition.formKey === "intake.source.import") && (
            <p className="field-hint">
              If the original photo came from your camera and cannot be reselected, check the owning
              record to confirm whether the upload committed. If it did not commit, discard this
              unfinished submission and start a new upload.
            </p>
          )}
          <div className="result-card-actions">
            <button
              type="button"
              disabled={recoveryBusy || !scope.canWrite}
              onClick={() => {
                setRecoveryBusy(true);
                void action(() => controller.reconcile()).finally(() => setRecoveryBusy(false));
              }}
            >
              {recoveryBusy ? "Checking submission…" : "Check submission"}
            </button>
            <button
              type="button"
              disabled={recoveryBusy || !scope.canWrite}
              onClick={() => {
                if (
                  !window.confirm(
                    "Discard this submission? We will check for a completed record first. If it has not committed, its old request will be closed before the saved input is discarded.",
                  )
                )
                  return;
                setRecoveryBusy(true);
                void action(async () => {
                  await controller.discard();
                  await navigate(recovered ? "/settings/recovery" : back);
                }).finally(() => setRecoveryBusy(false));
              }}
            >
              Discard changes
            </button>
            <button
              type="button"
              disabled={recoveryBusy || !scope.canWrite}
              onClick={() => {
                if (
                  !window.confirm(
                    "Return to editing? The app will close the old request first so it cannot create a duplicate. A completed submission cannot be changed here.",
                  )
                )
                  return;
                setRecoveryBusy(true);
                void action(() => controller.returnToEditing()).finally(() =>
                  setRecoveryBusy(false),
                );
              }}
            >
              Fix and continue
            </button>
            <button
              type="button"
              aria-expanded={showSubmitted}
              onClick={() => setShowSubmitted(!showSubmitted)}
            >
              View submitted information
            </button>
          </div>
        </section>
      )}
      {(workflowIntroductions[definition.formKey] ||
        (!/^(finance|owner_rent_report|lease|inspection|portfolio)\./.test(definition.formKey) &&
          !(definition.formKey === "file.link.archive" && location.pathname === "/leasing") &&
          !leasingDocumentUpload)) && (
        <p>
          {addingContact
            ? "Choose email, phone number or mailing address, then enter the details. Add an optional label, such as Work or Mobile. The first contact of each type is automatically primary. These contact details are shared wherever this person or organization appears in the app."
            : editingContact
              ? "Update the contact details or make this the primary contact for its type. Saving a primary contact replaces the previous primary of that type. To switch away from a primary contact, make another contact of that type primary."
              : removingContact
                ? "Remove this contact from active use and retain its history. If it is primary and other contacts of the same type exist, make another primary first. Any role preferences that use this contact must be explicitly replaced or cleared below."
                : definition.formKey === "party.patch"
                  ? "Update the name used throughout the app. Contact details and existing relationships stay unchanged."
                  : definition.formKey === "maintenance.issue.create"
                    ? "Describe the issue, choose the property, and record who reported it. You can add appointments, quotes and evidence after saving."
                    : (workflowIntroductions[definition.formKey] ??
                      "Review the displayed record and make an explicit change. Saved input is an unfinished form, not an official record.")}
        </p>
      )}
      {((settlementApproval && !review) ||
        sourceCheckFailed ||
        state.draft === "conflicted" ||
        state.problem?.code === "task_review_required" ||
        state.problem?.code === "recovery_source_changed" ||
        state.problem?.code === "stale_revision" ||
        state.problem?.code === "lease_conflict" ||
        state.problem?.code === "finance_revision_conflict" ||
        state.problem?.code === "revision_conflict") &&
        currentSourceAction}
      <FormFeedback
        focusKey={feedbackAttempt}
        title={
          state.command === "rejected" && !Object.keys(state.problem?.fieldErrors ?? {}).length
            ? "Couldn’t complete this action"
            : undefined
        }
        message={
          [
            error ?? state.error,
            ...Object.entries(state.problem?.fieldErrors ?? {}).map(
              ([name, errors]) => `${fieldName(name)}: ${errors.join(" ")}`,
            ),
          ]
            .filter(Boolean)
            .join("\n") || undefined
        }
      />
      {pendingPropertyReview && (
        <section aria-label="Possible duplicate properties" className="record-panel">
          <h3>Review properties at this address</h3>
          <ul>
            {pendingPropertyReview.candidates.map((candidate) => (
              <li key={scalar(candidate.id)}>
                <button
                  type="button"
                  disabled={locked || recoveryBusy}
                  onClick={() => openRelatedSetup(`/properties/${scalar(candidate.id)}/overview`)}
                >
                  Open {scalar(candidate.displayName)}
                </button>
                {candidate.status === "archived" ? " · Archived" : " · Active"}
              </li>
            ))}
          </ul>
          <label>
            <input
              name="keepSeparateProperty"
              type="checkbox"
              checked={values.duplicateReviewToken === pendingPropertyReview.token}
              disabled={locked}
              onChange={(event) =>
                form.setValue("data", {
                  ...values,
                  duplicateReviewToken: event.target.checked
                    ? pendingPropertyReview.token
                    : "check",
                })
              }
            />{" "}
            Keep this as a separate property
          </label>
        </section>
      )}
      {candidates.length > 0 && (
        <section aria-label="Possible duplicate identities">
          <h3>Review possible duplicate identities</h3>
          <p>
            The server has not confirmed a new record. Review these shared identities before
            deciding whether a separate identity is needed.
          </p>
          {candidates.map((candidate) => (
            <p key={candidate}>
              <Link to={`/parties?identity=${candidate}`}>Review identity {candidate}</Link>
            </p>
          ))}
        </section>
      )}
      {receiptCandidates.length > 0 && (
        <section aria-label="Possible duplicate rent receipts">
          <h3>Review existing rent receipts</h3>
          <p>
            No new income was recorded. Review the matching receipt and explicitly choose adoption;
            there is no independent-payment override for Owner reports.
          </p>
          {receiptCandidates.map((id) => (
            <p key={id}>
              <Link to={`/money?record=receipt&id=${id}`}>Review existing receipt {id}</Link>
            </p>
          ))}
          <Link
            to={`/money?workflow=owner_rent_report.verify&target=${sourceId}&receiptMode=existing`}
          >
            Start explicit adoption review
          </Link>
        </section>
      )}
      {concernSuccessor && (
        <Link to={`/maintenance?record=concern&id=${concernSuccessor}`}>
          View replacement concern
        </Link>
      )}
      {concernCandidates.length > 0 && (
        <section aria-label="Possible duplicate concerns">
          <h3>Review existing Owner concerns</h3>
          <p>
            Open an existing concern to continue there. If yours is separate, explain why it needs
            its own record.
          </p>
          {concernCandidates.map((candidate) => (
            <article className="record-detail-row" key={scalar(candidate.id)}>
              <Link
                id={`similar-concern-${scalar(candidate.id)}`}
                data-restore-record-focus
                to={`/maintenance?record=concern&id=${scalar(candidate.id)}`}
                resumeFrom={`/maintenance?workflow=owner_concern.create&resume=${id}`}
                state={{ duplicateConcernReview: { draftId: id, ...displayedConcernReview } }}
              >
                {scalar(candidate.summary)}
              </Link>
              <ReadableFacts
                value={candidate}
                fields={[
                  "ownerDisplayNameSnapshot",
                  "propertyDisplayNameSnapshot",
                  "spaceDisplayNameSnapshot",
                  "concernType",
                  "status",
                  "raisedAtUtc",
                ]}
              />
            </article>
          ))}
          {(!currentConcernReview || values.duplicateConfirmed === undefined) && (
            <button
              type="button"
              disabled={locked}
              onClick={() =>
                form.setValue("data", {
                  ...values,
                  duplicateConfirmed: false,
                  duplicateReviewToken: displayedConcernReview?.reviewToken,
                  duplicateReason: undefined,
                })
              }
            >
              Keep as a separate concern
            </button>
          )}
        </section>
      )}
      {displayedExpenseReview && (
        <ExpenseDuplicateReview
          candidates={displayedExpenseReview.candidates}
          confirmed={
            values.duplicateConfirmed === true &&
            values.duplicateReviewToken === displayedExpenseReview.reviewToken
          }
          onConfirm={
            locked
              ? undefined
              : () => {
                  setError(undefined);
                  form.setValue("data", {
                    ...form.getValues("data"),
                    duplicateConfirmed: true,
                    duplicateReviewToken: displayedExpenseReview.reviewToken,
                  });
                }
          }
        />
      )}
      <form
        noValidate
        hidden={state.command === "outcome_unknown" && !showSubmitted}
        onSubmit={(event) => {
          event.preventDefault();
          if (preview.blocked) return;
          if (
            ownershipReviewRequired ||
            ((choosingMaintenanceProvider || definition.formKey.startsWith("provider.")) &&
              submitHint)
          )
            return;
          if (
            ["portfolio.property.create", "portfolio.ownerships.replace"].includes(
              definition.formKey,
            ) &&
            ownershipShareProblem(values.ownerships)
          )
            return;
          const formElement = event.currentTarget;
          void action(async () => {
            const currentValues = record(form.getValues("data"));
            const currentSubmitValues =
              definition.formKey === "finance.rent_receipt.create"
                ? { ...currentValues, leaseId: sourceId }
                : currentValues;
            for (const element of Array.from(formElement.elements)) {
              if (
                (element instanceof HTMLInputElement ||
                  element instanceof HTMLSelectElement ||
                  element instanceof HTMLTextAreaElement) &&
                element.validity.customError
              ) {
                throw new Error(element.validationMessage);
              }
            }
            if (evidence && !attachment)
              throw new Error("Select the evidence file before submitting.");
            if (definition.formKey === "intake.source.import") {
              if (intakeFiles.length === 0)
                throw new Error("Select at least one file before importing.");
              const hasRecoveredAttachments =
                Array.isArray(recovered?.payload.attachments) &&
                recovered.payload.attachments.length > 0;
              const savedManifest = (
                hasRecoveredAttachments && !clearedRecoveredIntake
                  ? Array.isArray(state.record?.payload.attachments) &&
                    state.record.payload.attachments.length > 0
                    ? state.record.payload.attachments
                    : recovered.payload.attachments
                  : Array.isArray(currentValues.attachments)
                    ? currentValues.attachments
                    : []
              ) as { role: string; contentSha256: string }[];
              if (savedManifest.length > 0) {
                if (intakeFiles.length !== savedManifest.length)
                  throw new Error("Reselect every original attachment in order.");
                for (const [index, file] of intakeFiles.entries()) {
                  const metadata = await evidenceMetadata(file);
                  if (metadata.contentSha256 !== savedManifest[index].contentSha256)
                    throw new Error(
                      "Selected evidence does not match the saved attachment manifest.",
                    );
                }
              }
            }
            if (portfolioLocalDate) {
              const availability =
                definition.formKey === "portfolio.space.classify"
                  ? record(values.availability)
                  : values;
              if (availability.availabilityStatus === "available_on") {
                const date = scalar(availability.availableOn);
                if (!date) throw new Error("Available later requires an opening date.");
                if (date < portfolioLocalDate && date !== retainedOpeningDate)
                  throw new Error(
                    "A leasing date cannot be in the past. Choose today or a future date for Available later.",
                  );
              }
            }
            if (requiresRemovalConfirmation && !removalConfirmed)
              throw new Error("Confirm removal of this Lease participant.");
            if (
              definition.formKey === "finance.expense.patch" &&
              scalar(values.categoryId) &&
              !scalar(values.categoryChangeReason).trim()
            )
              throw new Error("Enter a reason for the category change.");
            if (definition.formKey === "finance.rent_receipt.create" && checkSource)
              await checkSource(values);
            if (creatingConcern && displayedConcernReview && !currentConcernReview)
              throw new Error("Review the matching concerns before saving.");
            if (creatingConcern && !currentConcernReview && values.duplicateReviewToken) {
              form.setValue("data", {
                ...values,
                duplicateReviewToken: undefined,
                duplicateConfirmed: undefined,
                duplicateReason: undefined,
              });
            }
            if (definition.formKey === "owner_concern.patch") {
              const patchErrors: string[] = [];
              if (!scalar(currentValues.summary).trim())
                patchErrors.push("Choose or enter summary.");
              if (!scalar(currentValues.description).trim())
                patchErrors.push("Choose or enter description.");
              if (patchErrors.length) throw new Error(patchErrors.join("\n"));
            }
            const validationSchema =
              creatingExpense && !scalar(currentValues.providerPartyId)
                ? {
                    ...definition.schema,
                    required: [...new Set([...(definition.schema.required ?? []), "payeeName"])],
                  }
                : definition.schema;
            validateForm(validationSchema, {
              ...record(clean(definition.schema, keepCorrectionDate(currentValues))),
              idempotencyKey: crypto.randomUUID(),
            });
            if (creatingExpense) await reviewExpenseBeforeSave();
            const syncPayloadBeforeSubmit = () => {
              const current = controller.getSnapshot();
              if (
                (current.command === "editing" || current.command === "rejected") &&
                current.draft !== "conflicted" &&
                (!current.record || current.record.status === "active")
              ) {
                controller.edit(project({ data: currentValues }), 0);
              }
            };
            if (settlementApproval && reviewSource) {
              if (checkingApproval.current || review || submitHint) return;
              checkingApproval.current = true;
              try {
                const latest = await reviewSource();
                if (
                  latest.revision !== Number(values[revisionField]) ||
                  !values.approvalFingerprint ||
                  record(latest.value).approvalFingerprint !== values.approvalFingerprint ||
                  latest.approvalChanges?.length
                ) {
                  setReview(latest);
                  return;
                }
                syncPayloadBeforeSubmit();
                await controller.submit(dispatch);
              } finally {
                checkingApproval.current = false;
              }
              return;
            }
            if (checkSource && definition.formKey !== "finance.rent_receipt.create") {
              try {
                await checkSource({
                  ...currentSubmitValues,
                  ...(definition.childKey && childId ? { [definition.childKey]: childId } : {}),
                });
                setSourceCheckFailed(false);
              } catch (cause) {
                setSourceCheckFailed(true);
                throw cause;
              }
            }
            syncPayloadBeforeSubmit();
            await controller.submit(dispatch);
          });
        }}
      >
        {(() => {
          const hasRequestedFields =
            requiresRemovalConfirmation ||
            evidence ||
            definition.formKey === "intake.source.import" ||
            Boolean(renderFields) ||
            Object.keys(definition.schema.properties ?? {}).some(
              (key) => !["expectedRevision", "idempotencyKey"].includes(key),
            );
          if (!hasRequestedFields) return null;
          return (
            <fieldset disabled={locked || !scope.canWrite}>
              <legend>Requested change</legend>
              {requiresRemovalConfirmation && (
                <label>
                  <input
                    type="checkbox"
                    checked={removalConfirmed}
                    onChange={(event) => setRemovalConfirmed(event.target.checked)}
                  />
                  {definition.formKey === "lease.participant.remove"
                    ? "I confirm removal of this Lease participant"
                    : "I confirm deletion of this draft settlement child"}
                </label>
              )}
              {evidence && (
                <>
                  {(() => {
                    const requiresOriginalMatch = Boolean(
                      recovered?.payload.contentSha256 &&
                      (!clearedRecoveredFile || state.command === "outcome_unknown"),
                    );
                    const canClearDraftFile = Boolean(
                      recovered?.payload.contentSha256 &&
                      state.command !== "outcome_unknown" &&
                      !locked &&
                      !clearedRecoveredFile &&
                      values.contentSha256,
                    );
                    const handleEvidenceFiles = (selected: File[], source: "file" | "camera") => {
                      const sibling =
                        source === "file"
                          ? evidenceCameraInputRef.current
                          : evidenceFileInputRef.current;
                      if (sibling) sibling.value = "";
                      const file = selected[0];
                      setAttachment(undefined);
                      if (!file) return;
                      setSelecting(true);
                      void evidenceMetadata(file)
                        .then((metadata) => {
                          if (
                            requiresOriginalMatch &&
                            Object.entries(metadata).some(
                              ([key, value]) =>
                                (definition.formKey !== "file.upload" || key !== "sizeBytes") &&
                                recovered?.payload[key] !== value,
                            )
                          )
                            throw new Error("Selected evidence does not match the saved file.");
                          form.setValue("data", { ...form.getValues("data"), ...metadata });
                          setAttachment(file);
                          setError(undefined);
                        })
                        .catch((cause: unknown) => {
                          if (evidenceFileInputRef.current) evidenceFileInputRef.current.value = "";
                          if (evidenceCameraInputRef.current)
                            evidenceCameraInputRef.current.value = "";
                          setError(
                            cause instanceof Error ? cause.message : "Could not read evidence.",
                          );
                        })
                        .finally(() => setSelecting(false));
                    };
                    return (
                      <>
                        <p>
                          {leasingEvidence || concernAttachment
                            ? requiresOriginalMatch
                              ? "Reselect the original file to continue."
                              : "Keep the original file so you can reselect it if you resume this form."
                            : "Files are never saved in unfinished forms. After restart, reselect the original file; its name, size and SHA-256 must match before replay."}
                        </p>
                        {canClearDraftFile && (
                          <p>
                            <button
                              type="button"
                              className="secondary-button"
                              disabled={selecting}
                              onClick={() => {
                                setClearedRecoveredFile(true);
                                setAttachment(undefined);
                                setError(undefined);
                                const nextData = { ...form.getValues("data") };
                                delete nextData.originalName;
                                delete nextData.mediaType;
                                delete nextData.sizeBytes;
                                delete nextData.contentSha256;
                                form.setValue("data", nextData);
                                if (evidenceFileInputRef.current)
                                  evidenceFileInputRef.current.value = "";
                                if (evidenceCameraInputRef.current)
                                  evidenceCameraInputRef.current.value = "";
                              }}
                            >
                              Clear saved file and choose another
                            </button>
                          </p>
                        )}
                        <EvidenceFilePicker
                          fileLabel="Evidence file (required)"
                          cameraLabel="Take a photo"
                          fileInputRef={evidenceFileInputRef}
                          cameraInputRef={evidenceCameraInputRef}
                          disabled={selecting}
                          cameraHint={!locked ? CAMERA_DRAFT_HINT : undefined}
                          onFiles={handleEvidenceFiles}
                        />
                      </>
                    );
                  })()}
                  {definition.formKey === "file.upload" &&
                  (values.entityType === "maintenance_issue" || concernAttachment) ? (
                    values.originalName && (
                      <dl className="money-facts">
                        <div>
                          <dt>Selected file</dt>
                          <dd>{scalar(values.originalName)}</dd>
                        </div>
                        <div>
                          <dt>Type</dt>
                          <dd>{scalar(values.mediaType)}</dd>
                        </div>
                        <div>
                          <dt>Size</dt>
                          <dd>{scalar(values.sizeBytes)} bytes</dd>
                        </div>
                      </dl>
                    )
                  ) : (
                    <Facts
                      value={values}
                      fields={
                        leasingEvidence
                          ? ["originalName"]
                          : ["originalName", "mediaType", "sizeBytes", "contentSha256"]
                      }
                    />
                  )}
                </>
              )}
              {definition.formKey === "intake.source.import" && (
                <>
                  {(() => {
                    const hasRecoveredIntakeAttachments =
                      Array.isArray(recovered?.payload.attachments) &&
                      recovered.payload.attachments.length > 0;
                    const requiresOriginalManifest = Boolean(
                      hasRecoveredIntakeAttachments &&
                      (!clearedRecoveredIntake || state.command === "outcome_unknown"),
                    );
                    const canClearDraftIntake = Boolean(
                      hasRecoveredIntakeAttachments &&
                      state.command !== "outcome_unknown" &&
                      !locked &&
                      !clearedRecoveredIntake &&
                      Array.isArray(values.attachments) &&
                      values.attachments.length > 0,
                    );
                    const clearIntakeRefs = () => {
                      if (intakeFileInputRef.current) intakeFileInputRef.current.value = "";
                      if (intakeCameraInputRef.current) intakeCameraInputRef.current.value = "";
                    };
                    const handleIntakeFiles = (selected: File[], source: "file" | "camera") => {
                      const sibling =
                        source === "file"
                          ? intakeCameraInputRef.current
                          : intakeFileInputRef.current;
                      if (sibling) sibling.value = "";
                      setIntakeFiles([]);
                      if (!selected.length) return;
                      if (
                        selected.length > 20 ||
                        selected.some((file) => file.size > 50 * 1024 * 1024) ||
                        selected.reduce((sum, file) => sum + file.size, 0) > 100 * 1024 * 1024
                      ) {
                        clearIntakeRefs();
                        setError(
                          "Select at most 20 files, each at most 50 MiB, totaling at most 100 MiB.",
                        );
                        return;
                      }
                      setSelecting(true);
                      void Promise.all(selected.map(evidenceMetadata))
                        .then((metadata) => {
                          if (
                            selected.length > 20 ||
                            selected.reduce((sum, file) => sum + file.size, 0) > 100 * 1024 * 1024
                          )
                            throw new Error("Select at most 20 files totaling at most 100 MiB.");
                          const previous = (
                            requiresOriginalManifest &&
                            Array.isArray(state.record?.payload.attachments) &&
                            state.record.payload.attachments.length > 0
                              ? state.record.payload.attachments
                              : (form.getValues("data").attachments ?? [])
                          ) as {
                            role: string;
                            contentSha256: string;
                          }[];
                          if (
                            requiresOriginalManifest &&
                            (previous.length !== metadata.length ||
                              previous.some(
                                (entry, index) =>
                                  entry.contentSha256 !== metadata[index].contentSha256,
                              ))
                          )
                            throw new Error(
                              "Selected evidence does not match the saved attachment manifest.",
                            );
                          form.setValue("data", {
                            ...form.getValues("data"),
                            attachments: metadata.map((item, index) => ({
                              role: previous[index]?.role ?? "source_attachment",
                              contentSha256: item.contentSha256,
                            })),
                          });
                          setIntakeFiles(selected);
                          setError(undefined);
                        })
                        .catch((cause: unknown) => {
                          clearIntakeRefs();
                          setError(
                            cause instanceof Error
                              ? cause.message
                              : "Could not read source attachments.",
                          );
                        })
                        .finally(() => setSelecting(false));
                    };
                    return (
                      <>
                        <p>
                          Files are not saved in unfinished forms. Reselect the original bytes in
                          the same order after restart. Choose the role for each attachment below.
                        </p>
                        {canClearDraftIntake && (
                          <p>
                            <button
                              type="button"
                              className="secondary-button"
                              disabled={selecting}
                              onClick={() => {
                                setClearedRecoveredIntake(true);
                                setIntakeFiles([]);
                                setError(undefined);
                                form.setValue("data", {
                                  ...form.getValues("data"),
                                  attachments: [],
                                });
                                if (intakeFileInputRef.current)
                                  intakeFileInputRef.current.value = "";
                                if (intakeCameraInputRef.current)
                                  intakeCameraInputRef.current.value = "";
                              }}
                            >
                              Clear saved files and choose others
                            </button>
                          </p>
                        )}
                        <EvidenceFilePicker
                          fileLabel="Source attachment files"
                          cameraLabel="Take a photo"
                          multiple
                          fileInputRef={intakeFileInputRef}
                          cameraInputRef={intakeCameraInputRef}
                          disabled={selecting}
                          cameraHint={!locked ? CAMERA_DRAFT_HINT : undefined}
                          onFiles={handleIntakeFiles}
                        />
                      </>
                    );
                  })()}
                  {(Array.isArray(values.attachments) ? values.attachments : []).map(
                    (entry, index) => (
                      <label key={index}>
                        Attachment {index + 1} role
                        <select
                          value={scalar(record(entry).role)}
                          onChange={(event) => {
                            const attachments = [
                              ...(values.attachments as Record<string, unknown>[]),
                            ];
                            attachments[index] = { ...record(entry), role: event.target.value };
                            form.setValue("data", { ...values, attachments });
                          }}
                        >
                          <option value="source_attachment">Source attachment</option>
                          <option value="raw_source">Raw source</option>
                        </select>
                        <span>{scalar(record(entry).contentSha256)}</span>
                      </label>
                    ),
                  )}
                </>
              )}
              {concernAttachment ? null : renderFields ? (
                renderFields(
                  creatingConcern && !currentConcernReview
                    ? { ...values, duplicateConfirmed: undefined, duplicateReason: undefined }
                    : values,
                  locked,
                  changeFields,
                  openExpenseSetup,
                  openRelatedSetup,
                )
              ) : ["maintenance.appointment.create", "maintenance.appointment.update"].includes(
                  definition.formKey,
                ) ? (
                <AppointmentFields
                  schema={definition.schema}
                  value={values}
                  choices={choicesForValues?.(values) ?? choices}
                  rescheduleRequired={
                    definition.formKey === "maintenance.appointment.update" &&
                    (scalar(values.startsAtUtc) !== scalar(initial.startsAtUtc) ||
                      scalar(values.endsAtUtc) !== scalar(initial.endsAtUtc))
                  }
                  onChange={(next) => form.setValue("data", record(next))}
                  disabled={locked}
                />
              ) : hasWorkCommandFields(definition.formKey) &&
                (definition.formKey !== "file.upload" ||
                  values.entityType === "maintenance_issue") ? (
                <WorkCommandFields
                  formKey={definition.formKey}
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", record(next))}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                />
              ) : definition.formKey === "task.create" || definition.formKey === "task.edit" ? (
                <TaskCreateFields
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                  editing={definition.formKey === "task.edit"}
                />
              ) : definition.formKey === "task.waiting.set" ||
                definition.formKey === "task.waiting.reschedule" ? (
                <TaskWaitingFields
                  formKey={definition.formKey}
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  disabled={locked}
                />
              ) : definition.formKey === "task.reminder.add" ? (
                <TaskReminderFields
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  disabled={locked}
                />
              ) : definition.formKey === "owner_concern.create" ? (
                <ConcernIntake
                  schema={definition.schema}
                  value={
                    currentConcernReview
                      ? values
                      : {
                          ...values,
                          duplicateConfirmed: undefined,
                          duplicateReason: undefined,
                        }
                  }
                  disabled={locked}
                  onEligibilityChange={setConcernEligibility}
                  onChange={changeFields}
                />
              ) : definition.formKey === "maintenance.issue.create" ? (
                <MaintenanceCreateFields
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", record(next))}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                />
              ) : [
                  "maintenance.issue.patch",
                  "finance.expense_category.create",
                  "finance.expense_category.patch",
                ].includes(definition.formKey) ? (
                <GroupedCommandFields
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", record(next))}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                  formKey={definition.formKey}
                  originalReporter={initial.reporter}
                />
              ) : definition.formKey === "portfolio.property.create" ? (
                <PropertyCreateFields
                  schema={definition.schema}
                  value={values}
                  onChange={changeFields}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                  onAddingChange={setAddingOwner}
                />
              ) : definition.formKey === "portfolio.ownerships.replace" ? (
                <OwnershipFields
                  timeZone={propertyTimeZone}
                  timeline={reviewedOwnershipTimeline ?? ownershipTimeline}
                  reviewRequired={ownershipReviewRequired}
                  onReviewRequired={setOwnershipReviewRequired}
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  choices={choices}
                  disabled={locked}
                  onAddingChange={setAddingOwner}
                />
              ) : definition.formKey === "portfolio.property.patch" ? (
                <PropertyEditFields
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  disabled={locked}
                />
              ) : definition.formKey === "portfolio.space.create" ||
                definition.formKey === "portfolio.space.patch" ? (
                <SpaceFields
                  schema={definition.schema}
                  value={values}
                  onChange={(next) => form.setValue("data", next)}
                  disabled={locked}
                  editing={definition.formKey === "portfolio.space.patch"}
                  kind={rentalKind}
                />
              ) : (
                <Fields
                  schema={
                    addingContact || editingContact
                      ? {
                          ...definition.schema,
                          properties: Object.fromEntries(
                            ["methodKind", "value", "extension", "label", "isPrimary"]
                              .filter((key) => !!definition.schema.properties?.[key])
                              .map((key) => [key, definition.schema.properties![key]]),
                          ),
                        }
                      : evidence
                        ? {
                            ...definition.schema,
                            properties: { purpose: definition.schema.properties!.purpose },
                          }
                        : definition.formKey.startsWith("intake.")
                          ? {
                              ...definition.schema,
                              properties: Object.fromEntries(
                                Object.entries(definition.schema.properties ?? {}).filter(
                                  ([key]) =>
                                    ![
                                      "expectedEvidenceRevisionId",
                                      "expectedStatus",
                                      "attachments",
                                    ].includes(key),
                                ),
                              ),
                            }
                          : definition.schema
                  }
                  value={values}
                  onChange={(next) => form.setValue("data", record(next))}
                  choices={choicesForValues?.(values) ?? choices}
                  disabled={locked}
                  showChangeControls={
                    definition.method.toLowerCase() === "patch" &&
                    !(addingContact || editingContact)
                  }
                  dateMinimums={
                    portfolioLocalDate
                      ? {
                          availableOn:
                            values.availableOn === retainedOpeningDate && retainedOpeningDate
                              ? retainedOpeningDate
                              : portfolioLocalDate,
                          effectiveOn: portfolioLocalDate,
                        }
                      : undefined
                  }
                  fieldHints={
                    portfolioLocalDate
                      ? {
                          availableOn: `Choose ${formatDate(portfolioLocalDate)} or a later date in the property’s time zone.`,
                          ...(definition.formKey === "portfolio.occupancy.change" && {
                            effectiveOn: "Choose a day without another occupancy transition.",
                          }),
                        }
                      : undefined
                  }
                  renderField={
                    occupancyCorrection
                      ? ({ key }) => {
                          if (key !== "effectiveOn") return undefined;
                          const submitted = state.command === "outcome_unknown";
                          const date = submitted
                            ? scalar(state.record?.payload.effectiveOn)
                            : correctionDate;
                          return (
                            <>
                              <p>
                                {submitted ? "Submitted effective date" : "Recorded effective date"}{" "}
                                <strong>
                                  <time dateTime={date}>{formatDate(date)}</time>
                                </strong>
                              </p>
                              {!submitted && (
                                <p className="field-hint">
                                  The occupancy record keeps this date.
                                  {back.startsWith("/leasing?workflow=lease.execute&") &&
                                    " The tenant’s actual move-in date comes from the lease draft."}
                                </p>
                              )}
                            </>
                          );
                        }
                      : undefined
                  }
                />
              )}
            </fieldset>
          );
        })()}
        {renderContext?.(values, locked, (next) => form.setValue("data", next), openRelatedSetup)}
        {!locked && (
          <StickyActionBar
            scope={embedded ? "inline" : "page"}
            disabled={locked || state.draft === "conflicted" || Boolean(review)}
            ariaLabel="Form actions"
            className="command-form-actions"
          >
            {saveActions}
            <DraftSaveStatus
              draft={state.draft}
              command={state.command}
              savedAt={state.record?.savedAt}
              pristine={controller.isPristine}
            />
          </StickyActionBar>
        )}
        {locked && state.command !== "outcome_unknown" && (
          <DraftSaveStatus
            draft={state.draft}
            command={state.command}
            savedAt={state.record?.savedAt}
            pristine={controller.isPristine}
          />
        )}
      </form>
      {state.command === "outcome_unknown" && (
        <>
          <button
            disabled={recoveryBusy || !scope.canWrite}
            onClick={() => {
              void action(() => controller.replay(dispatch));
            }}
          >
            Retry same submission
          </button>
        </>
      )}
      {state.draft === "conflicted" && (
        <p>
          Your input is retained. Use the review action to check the latest revision before saving.
        </p>
      )}
      {review && (
        <section aria-label="Current source review">
          <h3 tabIndex={settlementApproval ? -1 : undefined} ref={focusApprovalReview}>
            {settlementApproval ? "Review settlement changes" : "Current source information"}
          </h3>
          {review.approvalChanges &&
            (review.approvalChanges.length ? (
              <ResponsiveTable
                label="Settlement changes comparison"
                stackOnMobile
                className="deposit-approval-comparison"
              >
                <table>
                  <thead>
                    <tr>
                      <th scope="col">Changed item</th>
                      <th scope="col">When opened or last reviewed</th>
                      <th scope="col">Latest</th>
                    </tr>
                  </thead>
                  <tbody>
                    {review.approvalChanges.map(({ field, before, after }, index) => (
                      <tr key={index}>
                        <th scope="row">{field}</th>
                        <td data-label="When opened or last reviewed">{before}</td>
                        <td data-label="Latest">{after}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </ResponsiveTable>
            ) : (
              <p>The latest review found no changes to the displayed settlement details.</p>
            ))}
          {review.previousValue &&
            ["owner_concern.resolved", "owner_concern.dismissed"].includes(definition.formKey) && (
              <p>
                Latest open follow-up count:{" "}
                {scalar(record(review.value).activeFollowUpCount, "Unavailable")}.
              </p>
            )}
          {review.previousValue &&
            (definition.formKey.startsWith("lease.") ? (
              <div className="tidy-form-sections">
                <section className="tidy-form-section">
                  <h4>When you opened the lease</h4>
                  <ReadableFacts
                    value={review.previousValue}
                    fields={["occupancyStartsOn", "occupancyStatus", "reviewMessage"].filter(
                      (key) => review.previousValue?.[key] !== record(review.value)[key],
                    )}
                  />
                </section>
                <section className="tidy-form-section">
                  <h4>Latest lease occupancy</h4>
                  <ReadableFacts
                    value={review.value}
                    fields={["occupancyStartsOn", "occupancyStatus", "reviewMessage"].filter(
                      (key) => review.previousValue?.[key] !== record(review.value)[key],
                    )}
                  />
                </section>
              </div>
            ) : (
              <div className="tidy-form-sections">
                <section className="tidy-form-section">
                  <h4>When you opened the concern</h4>
                  <ReadableFacts
                    value={review.previousValue}
                    fields={[
                      "summary",
                      "description",
                      "status",
                      "priority",
                      "resolutionSummary",
                      "dismissalReason",
                    ].filter((key) => review.previousValue?.[key] !== record(review.value)[key])}
                  />
                </section>
                <section className="tidy-form-section">
                  <h4>Latest concern</h4>
                  <ReadableFacts
                    value={review.value}
                    fields={[
                      "summary",
                      "description",
                      "status",
                      "priority",
                      "resolutionSummary",
                      "dismissalReason",
                    ].filter((key) => review.previousValue?.[key] !== record(review.value)[key])}
                  />
                </section>
              </div>
            ))}
          {definition.formKey.startsWith("intake.") && (
            <>
              <Facts
                value={review.value}
                fields={[
                  "sourceRevision",
                  "evidenceRevisionId",
                  "technicalStatus",
                  "attentionStatus",
                ]}
              />
              <Facts
                value={record(review.value).evidence}
                fields={["subject", "body", "occurredAtContext"]}
              />
            </>
          )}
          <Facts
            value={review.value}
            fields={
              definition.formKey.startsWith("task.")
                ? ["title", "description", "priority", "status", "updatedAtUtc"]
                : definition.formKey.startsWith("owner_concern.")
                  ? ["summary", "description", "status", "priority", "updatedAtUtc"]
                  : [
                      "displayName",
                      "status",
                      "archivedAt",
                      "updatedAt",
                      "selectionStatus",
                      "notes",
                    ].filter((key) => key in record(review.value))
            }
          />
          {definition.formKey.startsWith("finance.deposit_") && !settlementApproval && (
            <MoneyFacts
              value={review.value}
              fields={[
                "activeReceivedAmount",
                "activeRefundedAmount",
                "settlementDueOn",
                "approvedRefund",
                "remainingRefund",
              ]}
              labels={{
                activeReceivedAmount: "Deposit received",
                activeRefundedAmount: "Refunded",
                settlementDueOn: "Settlement deadline",
                remainingRefund: "Refund still due",
              }}
            />
          )}
          <p>
            {settlementApproval
              ? "Use the latest proposal, then confirm approval again."
              : "Your requested business fields remain unchanged. Only the concurrency revision will change after you confirm this review."}
          </p>
          <button
            onClick={() => {
              void action(async () => {
                let savedRecord: Recovery | undefined;
                if (state.record) {
                  const response = await api.GET("/api/operator/recovery/{record_id}", {
                    params: { path: { record_id: id } },
                  });
                  if (!response.data && response.response.status !== 404)
                    throw new Error("Could not check the saved form.");
                  savedRecord = response.data;
                }
                controller.reviewSource(
                  savedRecord,
                  review.revision,
                  definition.formKey.startsWith("lease.") ? "expectedRevision" : revisionField,
                );
                form.setValue("data", {
                  ...values,
                  [revisionField]: review.revision,
                  ...(settlementApproval
                    ? {
                        confirmed: false,
                        approvalFingerprint: record(review.value).approvalFingerprint,
                      }
                    : review.previousValue && "confirmed" in values
                      ? { confirmed: false }
                      : {}),
                  ...(["owner_concern.resolved", "owner_concern.dismissed"].includes(
                    definition.formKey,
                  )
                    ? { taskReviewToken: record(review.value).taskReviewToken, confirmed: false }
                    : {}),
                  ...(definition.formKey.startsWith("intake.")
                    ? {
                        expectedEvidenceRevisionId: record(review.value).evidenceRevisionId,
                        expectedStatus: record(review.value).attentionStatus,
                      }
                    : {}),
                  ...(definition.formKey === "finance.expense_refund.create"
                    ? { duplicateConfirmed: false }
                    : {}),
                  ...(definition.formKey === "provider.category_assignment.restore"
                    ? { confirmed: false }
                    : {}),
                  ...review.relatedRevisions,
                  ...(review.spaceRevision === undefined
                    ? {}
                    : { expectedRevision: review.spaceRevision }),
                });
                await controller.flush();
                review.accept?.();
                setReview(undefined);
                setSourceCheckFailed(false);
              });
            }}
          >
            {settlementApproval
              ? "Use latest proposal"
              : "Keep my edits with this reviewed revision"}
          </button>
        </section>
      )}
    </section>,
  );
}

function enrichUploadError<T extends { error?: unknown; response: Response }>(result: T): T {
  if (!result.error && result.response.ok) return result;
  const status = result.response.status;
  if (![413, 415, 422, 429, 503].includes(status)) return result;
  const formatted = formatUploadResponseError(
    status,
    result.error,
    result.response.headers.get("Retry-After"),
  );
  const existing = record(record(result.error).detail);
  return {
    ...result,
    error: {
      detail: {
        ...existing,
        message: formatted,
      },
    },
  };
}

async function evidenceMetadata(file: File): Promise<Record<string, unknown>> {
  const validationError = validateUploadFile(file);
  if (validationError) throw new Error(validationError);
  const originalName = file.name.normalize("NFC").trim();
  if (
    !originalName ||
    [".", ".."].includes(originalName) ||
    /[#%/\\\p{Cc}]/u.test(originalName) ||
    new TextEncoder().encode(originalName).length > 180
  )
    throw new Error(
      "Evidence needs a safe display filename of at most 180 UTF-8 bytes without #, %, slashes, or control characters.",
    );
  const declaredType = file.type.trim().toLowerCase();
  const mediaType =
    /^[a-z0-9!#$&^_.+-]+\/[a-z0-9!#$&^_.+-]+(?:;[a-z0-9!#$&^_.+-]+=[a-z0-9!#$&^_.+-]+)*$/.test(
      declaredType,
    )
      ? declaredType
      : "application/octet-stream";
  const hash = await crypto.subtle.digest("SHA-256", await file.arrayBuffer());
  return {
    originalName,
    mediaType,
    sizeBytes: file.size,
    contentSha256: Array.from(new Uint8Array(hash), (value) =>
      value.toString(16).padStart(2, "0"),
    ).join(""),
  };
}
