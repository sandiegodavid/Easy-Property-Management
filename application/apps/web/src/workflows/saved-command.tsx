import { tenantLeaseDraftPath } from "./tenant-create";
import { formatScheduledTime } from "../shared/home-time";
import { api } from "@epm/contracts";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { record, scalar, type Workflow } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { ItemReturnLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import type { Recovery } from "../shared/recovery";
import { loadWorkflowResult } from "./workflow-result";
import { SavedItem } from "./saved-item";
import { depositDraftTotals, depositSettlementState } from "./deposit-settlement-state";
import { MoneyFacts, cents } from "./money-presentation";
import { readResult } from "./reads";
import { expenseRefundReportUrl } from "./expense-form-values";
import { SavedRentReceipt } from "./saved-rent-receipt";
import { availabilityText } from "../shared/leasing-status";
import { partyNames } from "../shared/party-names";

const PARTY_ID_SNAPSHOT_KEYS: Record<string, string[]> = {
  tenantPartyId: ["tenantDisplayNameSnapshot", "tenantName"],
  payerPartyId: ["payerName", "payerDisplayNameSnapshot"],
  paidByPartyId: ["paidByName"],
  receivedByPartyId: ["receivedByName"],
  receivedFromPartyId: ["receivedFromName"],
  recipientPartyId: ["recipientName"],
  ownerPartyId: ["ownerDisplayNameSnapshot", "ownerName", "party"],
  providerPartyId: ["providerDisplayNameSnapshot", "provider"],
};

function collectResolvablePartyIds(value: unknown): string[] {
  const ids = new Set<string>();
  const walk = (node: unknown, depth: number) => {
    if (depth > 4 || node === null || node === undefined || typeof node !== "object") return;
    if (Array.isArray(node)) {
      for (const item of node) walk(item, depth + 1);
      return;
    }
    const obj = record(node);
    for (const [idKey, snapshotKeys] of Object.entries(PARTY_ID_SNAPSHOT_KEYS)) {
      const id = scalar(obj[idKey]);
      if (id && !snapshotKeys.some((snap) => Boolean(obj[snap]))) {
        ids.add(id);
      }
    }
    for (const child of Object.values(obj)) {
      if (child !== null && typeof child === "object") {
        walk(child, depth + 1);
      }
    }
  };
  walk(value, 0);
  return [...ids].sort();
}

export function useSaveCompletion() {
  const location = useLocation();
  const { scope } = useWorkspace();
  const key = `${scope.workspaceId}:${scope.runtimeEpoch}:${location.key}`;
  const [saved, setSaved] = useState<string>();
  const onSaved = useCallback(() => setSaved(key), [key]);
  return { completed: saved === key, onSaved };
}

function savesItem(key: string) {
  if (key.startsWith("portfolio.") && !/\.(property|space)\.(create|patch)$/.test(key))
    return key === "portfolio.ownerships.replace";
  if (key === "communication.draft.record") return false;
  return (
    /\.(create|create_for_lease|add|record|admit|import|attach|upload|assign|designate|link|patch|edit|update|correct|follow_up)$/.test(
      key,
    ) || key === "lease.term.replace"
  );
}

function subject(key: string) {
  const names: [string, string][] = [
    ["portfolio.ownerships", "Ownership"],
    ["portfolio.property", "Property"],
    ["portfolio.space", "Rental unit"],
    ["party.contact", "Contact details"],
    ["party", "Name and identity"],
    ["tenant", "Tenant"],
    ["provider.category_assignment", "Category assignment"],
    ["provider.category", "Provider category"],
    ["provider.work_history", "Work history"],
    ["provider.reputation_link", "Reputation link"],
    ["provider.reference", "Reference"],
    ["provider.service", "Service"],
    ["provider.area", "Service area"],
    ["provider", "Provider"],
    ["maintenance.follow_up", "Follow-up task"],
    ["maintenance.issue", "Maintenance issue"],
    ["maintenance.appointment", "Appointment"],
    ["maintenance.cost", "Cost context"],
    ["maintenance.quote", "Provider quote"],
    ["maintenance.assignment", "Provider assignment"],
    ["maintenance.expense", "Expense association"],
    ["maintenance.journal", "Work entry"],
    ["maintenance.reporter", "Issue reporter"],
    ["owner_concern.follow_up", "Follow-up task"],
    ["owner_concern", "Owner concern"],
    ["communication", "Conversation"],
    ["intake", "Retained source"],
    ["task.reminder", "Reminder"],
    ["task", "Task"],
    ["inspection.template", "Inspection template"],
    ["inspection.evidence", "Inspection evidence"],
    ["inspection", "Inspection"],
    ["lease.participant", "Lease participant"],
    ["lease.termination.proposal", "Termination proposal"],
    ["lease.termination", "Termination request"],
    ["lease.renewal", "Renewal option"],
    ["lease.term", "Rent terms"],
    ["lease", "Lease draft"],
    ["owner_rent_report", "Owner rent report"],
    ["finance.expense_category", "Expense category"],
    ["finance.expense_refund", "Expense refund"],
    ["finance.expense", "Expense"],
    ["finance.rent_receipt", "Rent receipt"],
    ["finance.prepaid_check", "Prepaid check"],
    ["finance.deposit_account", "Security deposit"],
    ["finance.deposit_settlement", "Deposit settlement"],
    ["finance.deposit_deduction_source", "Deduction source"],
    ["finance.deposit_deduction", "Settlement deduction"],
    ["finance.deposit_credit", "Settlement credit"],
    ["finance.deposit_refund", "Deposit refund"],
    ["finance.deposit_receipt", "Deposit receipt"],
    ["file", "Evidence"],
  ];
  return names.find(([prefix]) => key === prefix || key.startsWith(prefix + "."))?.[1] ?? "Item";
}

function destination(
  form: string,
  value: unknown,
  target: string,
  source: string | undefined,
  back: string,
) {
  const item = record(value),
    profile = record(item.profile),
    party = record(item.party);
  const id = scalar(item.id ?? item.sourceId, target);
  const parent = scalar(item.partyId ?? party.id ?? profile.partyId, source ?? id);
  if (
    (form === "portfolio.occupancy.correct" || form === "lease.patch") &&
    back.startsWith("/leasing?workflow=lease.execute&")
  )
    return { to: back, label: "Return to lease signing" };
  if (/^portfolio\.(occupancy|availability)\./.test(form) || form === "portfolio.space.classify")
    return { to: back, label: "Back to property" };
  if (form === "file.upload") {
    if (back.startsWith("/leases/")) return { to: back, label: "Back to lease" };
    if (back.startsWith("/maintenance"))
      return {
        to: back,
        label: back.includes("record=concern")
          ? "Back to owner concern"
          : "Back to maintenance issue",
      };
    return { to: `/money?file=${id}`, label: "Back to evidence" };
  }
  if (form === "file.link.archive")
    return {
      to: back,
      label: back.includes("record=concern")
        ? "Back to owner concern"
        : back.startsWith("/maintenance")
          ? "Back to maintenance issue"
          : back.startsWith("/leases")
            ? "Back to lease"
            : back.startsWith("/inspections")
              ? "Back to inspection"
              : "Back to record",
    };
  if (form.startsWith("portfolio."))
    return {
      to: `/properties/${scalar(item.propertyId, id)}/${/space\./.test(form) ? "units" : "overview"}`,
      label: "Back to property",
    };
  if (form.startsWith("party.")) {
    if (form === "party.create")
      return { to: `/parties?identity=${parent}`, label: "Back to contact details" };
    const backPath = back.split(/[?#]/, 1)[0];
    if (backPath === `/owners/${parent}/details`)
      return { to: back, label: "Back to owner details" };
    if (backPath === `/owners/${parent}/overview`) return { to: back, label: "Back to owner" };
    return back.startsWith("/tenants")
      ? { to: back, label: "Back to tenant" }
      : { to: `/parties?identity=${parent}`, label: "Back to contact details" };
  }
  if (form.startsWith("tenant."))
    return { to: `/tenants?identity=${parent}`, label: "Back to tenant" };
  if (form.startsWith("provider.category."))
    return { to: "/settings/provider-categories", label: "Back to provider categories" };
  if (form.startsWith("provider.")) {
    const preserveHistory = back.includes("history=true");
    return {
      to: `/providers/${parent}/details${preserveHistory ? "?history=true" : ""}`,
      label: "Back to provider",
    };
  }
  if (form.startsWith("intake."))
    return {
      to: `/conversations?intake=true&source=${scalar(item.sourceId, source ?? id)}`,
      label: "Back to retained source",
    };
  if (form.startsWith("lease."))
    return { to: `/leases/${scalar(item.leaseId, source ?? id)}`, label: "Back to lease" };
  if (form.startsWith("inspection.template."))
    return { to: "/leasing?templates=true", label: "Back to inspection templates" };
  if (form === "inspection.comparison.review")
    return { to: back, label: "Back to lease inspections" };
  if (form.startsWith("inspection."))
    return {
      to:
        form === "inspection.evidence.attach"
          ? back
          : `/inspections/${scalar(item.reportId, id || source)}`,
      label: "Back to inspection",
    };
  if (form === "owner_concern.create")
    return {
      to: `/maintenance?record=concern&id=${scalar(item.id, id)}`,
      label: "Back to owner concern",
    };
  if (form === "owner_concern.follow_up")
    return {
      to: `/maintenance?record=concern&id=${source ?? scalar(item.ownerConcernId, id)}`,
      label: "Back to owner concern",
    };
  if (form === "task.delete") return { to: "/tasks", label: "Back to Tasks" };
  if (
    form.startsWith("task.") ||
    /follow_up$/.test(form) ||
    form === "maintenance.follow_up.create"
  )
    return {
      to: `/tasks?record=task&id=${scalar(record(item.task ?? item.followUpTask).id, /\.(create|follow_up)$/.test(form) ? id : (source ?? id))}`,
      label: "Back to task",
    };
  if (form.startsWith("maintenance."))
    return {
      to: `/maintenance?record=issue&id=${source || scalar(item.issueId, id)}`,
      label: "Back to maintenance issue",
    };
  if (form.startsWith("communication."))
    return {
      to: `/conversations?record=communication&id=${source ?? id}`,
      label: "Back to conversation",
    };
  if (form.startsWith("owner_concern."))
    return { to: `/maintenance?record=concern&id=${source ?? id}`, label: "Back to owner concern" };
  if (form.startsWith("finance.rent_expectation."))
    return {
      to: `/money?tab=rent${source || scalar(item.leaseId) ? `&leaseId=${source ?? scalar(item.leaseId)}` : ""}`,
      label: "Back to rent",
    };
  if (form.startsWith("finance.deposit_settlement.") && item.id)
    return {
      to: `/money?record=settlement&id=${scalar(item.id)}`,
      label: form.endsWith(".void")
        ? "Review voided settlement"
        : item.replacesSettlementId && form.endsWith(".create")
          ? "View replacement settlement"
          : "View settlement",
    };
  if (form === "finance.deposit_deduction_source.add" && back.includes("record=settlement"))
    return { to: back, label: "Back to settlement" };
  if (/^finance\.deposit_(deduction|credit)\./.test(form) && item.settlementId)
    return {
      to: `/money?record=settlement&id=${scalar(item.settlementId)}${form.startsWith("finance.deposit_deduction.") && !form.endsWith(".delete") ? `#deduction-${scalar(item.id)}` : ""}`,
      label: "Back to settlement",
    };
  if (form.startsWith("finance.deposit_refund.") && item.authorizedBySettlementId)
    return {
      to: `/money?record=settlement&id=${scalar(item.authorizedBySettlementId)}`,
      label: "Back to settlement",
    };
  if (form.startsWith("finance.rent_adjustment."))
    return { to: "/money?record=expectation&id=" + id, label: "View rent period" };
  if (form === "finance.rent_credit.apply")
    return { to: "/money?tab=rent&leaseId=" + source, label: "Back to rent periods" };
  const kind = form.startsWith("owner_rent_report.")
    ? "report"
    : form.startsWith("finance.expense_category.")
      ? "category"
      : form.startsWith("finance.expense")
        ? "expense"
        : form.startsWith("finance.prepaid_check.")
          ? "check"
          : form.startsWith("finance.rent_receipt.")
            ? "receipt"
            : "deposit";
  return {
    to: `/money?record=${kind}&id=${scalar(item.expenseId ?? item.accountId, kind === "deposit" ? (source ?? id) : id)}`,
    label: `Back to ${kind === "report" ? "owner rent report" : kind === "category" ? "expense category" : kind === "check" ? "prepaid check" : kind === "receipt" ? "rent receipt" : kind === "deposit" ? "security deposit" : "expense"}`,
  };
}

function SavedDepositBalance({
  accountId,
  paymentId,
  formKey,
}: {
  accountId: string;
  paymentId: string;
  formKey: string;
}) {
  const { scope } = useWorkspace();
  const refund = formKey.startsWith("finance.deposit_refund.");
  const paymentVoid =
    formKey === "finance.deposit_receipt.void" || formKey === "finance.deposit_refund.void";
  const settlementVoid = formKey === "finance.deposit_settlement.void";
  const paymentPath = { path: { account_id: accountId } };
  const balance = useQuery({
    queryKey: scope.key("saved-deposit-balance", accountId, formKey, paymentId),
    retry: false,
    refetchOnMount: "always",
    queryFn: async ({ signal }) => {
      const account = readResult(
        await api.GET("/api/security-deposits/{account_id}", {
          signal,
          params: paymentPath,
        }),
      );
      const settlementId = account.settlementId;
      const settlement = settlementId
        ? readResult(
            await api.GET("/api/security-deposit-settlements/{settlement_id}", {
              signal,
              params: { path: { settlement_id: settlementId } },
            }),
          )
        : undefined;
      const state = settlement ? depositSettlementState(settlement) : undefined;
      const proposedRefund =
        settlement?.status === "draft" ? depositDraftTotals(settlement).proposed : undefined;
      const replacedBy = paymentVoid
        ? refund
          ? readResult(
              await api.GET("/api/security-deposits/{account_id}/refunds", {
                signal,
                params: paymentPath,
              }),
            ).find((item) => item.replacesRefundId === paymentId)?.id
          : readResult(
              await api.GET("/api/security-deposits/{account_id}/receipts", {
                signal,
                params: paymentPath,
              }),
            ).find((item) => item.replacesReceiptId === paymentId)?.id
        : undefined;
      const refundStillDue = state?.remaining;
      const needsReplacement =
        !!settlement?.approvedAt && state?.unsettled !== undefined && state.unsettled > 0n;
      const settlementUrl = `/money?record=settlement&id=${settlementId ?? ""}`;
      const destination = replacedBy
        ? {
            to: `/money?record=deposit&id=${accountId}#deposit-payment-${replacedBy}`,
            label: "View replacement payment",
          }
        : paymentVoid && !refund && scope.canWrite
          ? {
              to: `/money?workflow=finance.deposit_receipt.create&target=${accountId}&replacesReceiptId=${paymentId}`,
              label: "Record replacement deposit payment",
            }
          : paymentVoid &&
              refund &&
              scope.canWrite &&
              state?.action === "finance.deposit_refund.create"
            ? {
                to: `/money?workflow=finance.deposit_refund.create&target=${accountId}&child=${settlementId}&replacesRefundId=${paymentId}`,
                label: "Record replacement refund",
              }
            : settlementVoid &&
                !settlementId &&
                scope.canWrite &&
                account.replacementSourceSettlementId === paymentId
              ? {
                  to: `/money?workflow=finance.deposit_settlement.create&target=${accountId}&replacesSettlementId=${paymentId}`,
                  label: "Prepare replacement settlement",
                }
              : settlementId && (needsReplacement || paymentVoid || settlementVoid)
                ? {
                    to: settlementUrl,
                    label: settlementVoid
                      ? "View current settlement"
                      : "Review affected settlement",
                  }
                : settlementId &&
                    state?.action === "finance.deposit_settlement.complete" &&
                    scope.canWrite
                  ? {
                      to: `/money?workflow=finance.deposit_settlement.complete&target=${accountId}&child=${settlementId}`,
                      label: "Complete deposit settlement",
                    }
                  : undefined;
      return {
        activeReceivedAmount: account.activeReceivedAmount,
        activeRefundedAmount: account.activeRefundedAmount,
        depositStillToCollect: account.varianceAmount.startsWith("-")
          ? account.varianceAmount.slice(1)
          : "0.00",
        collectedOverage: Number(account.varianceAmount) > 0 ? account.varianceAmount : undefined,
        refundStillDue:
          refundStillDue !== undefined && refundStillDue >= 0n ? cents(refundStillDue) : undefined,
        refundedOverApproved:
          refundStillDue !== undefined && refundStillDue < 0n ? cents(-refundStillDue) : undefined,
        proposedRefund: proposedRefund === undefined ? undefined : cents(proposedRefund),
        needsReplacement,
        destination,
      };
    },
  });
  return (
    <section aria-label="Current deposit balance">
      {balance.isPending && <p role="status">Loading current deposit balance…</p>}
      {balance.isError && (
        <div role="alert">
          <p>Your change was saved. The current balance could not be loaded.</p>
          <button type="button" onClick={() => void balance.refetch()}>
            Retry balance
          </button>
        </div>
      )}
      {balance.data && (
        <MoneyFacts
          value={balance.data}
          fields={[
            "activeReceivedAmount",
            "activeRefundedAmount",
            "depositStillToCollect",
            "collectedOverage",
            "proposedRefund",
            "refundStillDue",
            "refundedOverApproved",
          ]}
          labels={{
            activeReceivedAmount: "Deposit received",
            activeRefundedAmount: "Refunded",
            proposedRefund: "Current proposed refund",
          }}
        />
      )}
      {balance.data?.needsReplacement && (
        <p>
          New deposit receipts need a replacement settlement. Review the settlement before
          completing it.
        </p>
      )}
      {balance.data?.destination && (
        <Link className="button-link" to={balance.data.destination.to}>
          {balance.data.destination.label}
        </Link>
      )}
    </section>
  );
}

function SavedLeaseMoneyActions({
  value,
  leaseId,
  historical,
}: {
  value: Record<string, unknown>;
  leaseId: string;
  historical: boolean;
}) {
  const { scope } = useWorkspace();
  const terms = Array.isArray(value.terms) ? (value.terms as unknown[]).map(record) : [];
  const hasDeposit = terms.some((term) => Number(term.agreedSecurityDepositMinor) > 0);
  const rent = useQuery({
    queryKey: scope.key("saved-lease-rent", leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId, pageSize: 1, includeVoided: true } },
        }),
      ),
  });
  const deposit = useQuery({
    queryKey: scope.key("lease-deposit-account", leaseId),
    enabled: hasDeposit,
    retry: false,
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/leases/{lease_id}/security-deposit", {
        signal,
        params: { path: { lease_id: leaseId } },
      });
      return response.response.status === 404 ? null : readResult(response);
    },
  });
  const lateFeePolicies = useQuery({
    queryKey: scope.key("lease-late-fee-policies", leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-policies", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const hasLateFeePolicy = Boolean(
    lateFeePolicies.data?.items.some((item) => item.status !== "voided"),
  );
  return (
    <div className="lease-detail-actions">
      {rent.isPending && <p role="status">Checking the rent schedule…</p>}
      {rent.isError && (
        <button type="button" onClick={() => void rent.refetch()}>
          Retry rent schedule
        </button>
      )}
      {rent.data?.items.length ? (
        <Link className="button-link" to={`/money?tab=rent&leaseId=${leaseId}`}>
          View rent
        </Link>
      ) : rent.isSuccess && scope.canWrite && terms.length > 0 ? (
        <Link
          className="button-link"
          to={`/money?workflow=finance.rent_expectation.synchronize&target=${leaseId}&leaseId=${leaseId}`}
        >
          {historical ? "Set up rent tracking" : "Set up rent schedule"}
        </Link>
      ) : null}
      {hasDeposit && deposit.isError && (
        <button type="button" onClick={() => void deposit.refetch()}>
          Retry security deposit
        </button>
      )}
      {deposit.data ? (
        <Link className="button-link" to={`/money?record=deposit&id=${deposit.data.id}`}>
          View security deposit
        </Link>
      ) : hasDeposit && deposit.data === null && scope.canWrite ? (
        <Link
          className="button-link"
          to={`/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${leaseId}`}
        >
          Record deposit payment
        </Link>
      ) : null}
      {lateFeePolicies.isSuccess && !hasLateFeePolicy && scope.canWrite && (
        <Link className="button-link" to={`/leases/${leaseId}?setupLateFees=1#late-fee-policy`}>
          Set up late-fee policy
        </Link>
      )}
    </div>
  );
}

export function SavedCommand({
  definition,
  recovery,
  sourceId,
  back,
  embedded,
  onSaved,
  scheduleZone,
}: {
  definition: Workflow;
  recovery: Recovery;
  sourceId?: string;
  back: string;
  embedded: boolean;
  onSaved?: () => void;
  scheduleZone?: { timeZone: string; pending: boolean; error: unknown };
}) {
  useEffect(() => onSaved?.(), [onSaved]);
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const expenseDraft = params.get("expenseDraft");
  const maintenanceReturn = params.get("maintenanceReturn");
  const maintenanceTarget = maintenanceReturn?.startsWith("/maintenance?")
    ? new URL(maintenanceReturn, window.location.origin)
    : undefined;

  const operation = recovery.receipt!.receiptId;
  const result = useQuery({
    queryKey: scope.key("saved-command", definition.formKey, operation),
    queryFn: ({ signal }) =>
      loadWorkflowResult(definition.formKey, operation, recovery.attemptKey!, signal),
    retry: false,
    staleTime: Infinity,
  });
  const savedProvider = record(result.data);
  const savedProviderId = scalar(
    record(savedProvider.party).id ??
      savedProvider.partyId ??
      record(savedProvider.profile).partyId ??
      sourceId,
  );
  if (
    maintenanceTarget &&
    savedProviderId &&
    ["provider.create", "provider.designate", "provider.restore"].includes(definition.formKey)
  )
    maintenanceTarget.searchParams.set("selectedMaintenanceProvider", savedProviderId);
  const resolvablePartyIds = collectResolvablePartyIds(result.data);
  const resolvedPartyNames = useQuery({
    queryKey: scope.key("saved-command-party-names", resolvablePartyIds.join(",")),
    enabled: resolvablePartyIds.length > 0,
    retry: false,
    queryFn: ({ signal }) => partyNames(resolvablePartyIds, signal),
  });
  const form = definition.formKey;
  const forwardsInspectionEvidence =
    [
      "finance.deposit_settlement.create",
      "finance.deposit_settlement.create_for_lease",
      "finance.deposit_deduction.create",
    ].includes(form) &&
    ["inspection_observation", "inspection_comparison"].includes(params.get("sourceKind") ?? "") &&
    Boolean(params.get("sourceId"));
  const inspectionEvidenceQuery = forwardsInspectionEvidence
    ? new URLSearchParams({
        sourceKind: params.get("sourceKind")!,
        sourceId: params.get("sourceId")!,
      })
    : null;
  const savedConversation = form.startsWith("communication.") ? record(result.data) : undefined;
  const conversationId = scalar(savedConversation?.id);
  const conversationDraft = savedConversation?.status === "draft";
  const conversationTasks = Array.isArray(savedConversation?.followUpTasks)
    ? savedConversation.followUpTasks.map(record)
    : [];
  const savedRental = record(result.data);
  const savedRentalId = scalar(savedRental.id);
  const recordedAvailability = record(savedRental.availability);
  const availabilitySaved =
    form === "portfolio.availability.change" ||
    (form === "portfolio.space.classify" && !!recovery.payload.availability);
  const restoredRental = useQuery({
    queryKey: scope.key("restored-rental-availability", savedRentalId),
    enabled: form === "portfolio.space.restore" && !!savedRentalId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: savedRentalId } },
        }),
      ),
  });
  const rentalPath =
    savedRentalId && savedRental.propertyId
      ? `/properties/${scalar(savedRental.propertyId)}/units#rental-${savedRentalId}`
      : "";
  const expenseSetupPick =
    definition.formKey === "finance.expense_category.create"
      ? ["createdExpenseCategory", scalar(record(result.data).id)]
      : definition.formKey === "provider.create"
        ? [
            "createdExpenseProvider",
            scalar(record(record(result.data).party).id ?? record(result.data).partyId),
          ]
        : undefined;
  const savedExpenseRefund =
    definition.formKey === "finance.expense_refund.create" ? record(result.data) : undefined;
  const refundProperty = useQuery({
    queryKey: scope.key("refund-confirmation-expense", sourceId),
    enabled: !!savedExpenseRefund?.id && !!sourceId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expenses/{expense_id}", {
          signal,
          params: { path: { expense_id: sourceId! } },
        }),
      ),
  });
  const name =
    definition.formKey === "party.patch"
      ? "Name"
      : definition.formKey === "party.create"
        ? "Contact"
        : subject(definition.formKey);
  const draftId = definition.formKey === "lease.create" ? scalar(record(result.data).id, "") : "";
  const historicalSigning = record(result.data).recordedAfterMoveIn === true;
  const concernTitle: Record<string, string> = {
    "owner_concern.create": recovery.payload.replacesConcernId
      ? "Corrected concern recorded"
      : "Owner concern recorded",
    "owner_concern.patch": "Owner concern updated",
    "owner_concern.in_progress": "Concern marked in progress",
    "owner_concern.resolved": "Concern resolved",
    "owner_concern.dismissed": "Concern dismissed",
    "owner_concern.open": recovery.payload.summary
      ? "Concern reopened"
      : "Concern returned to Open",
    "owner_concern.follow_up": "Follow-up task created",
  };
  const savedFollowUp = definition.formKey.startsWith("owner_concern.")
    ? record(record(result.data).followUpTask)
    : {};
  const edited = /\.(patch|edit|update|correct|replace)$/.test(definition.formKey);
  const lifecycle = !savesItem(definition.formKey);
  const summary = record(recovery.receipt?.result);
  const target = scalar(summary.targetId ?? summary.resultId ?? summary.id);
  const savedDestination = destination(form, result.data, target, sourceId, back);
  if (
    savedDestination &&
    inspectionEvidenceQuery &&
    savedDestination.to.startsWith("/money?record=settlement&")
  ) {
    const [path, hash] = savedDestination.to.split("#", 2);
    savedDestination.to = `${path}&${inspectionEvidenceQuery}${hash ? `#${hash}` : ""}`;
  }
  const removedConcernAttachment =
    definition.formKey === "file.link.archive" && back.includes("record=concern");
  const concernAttachment =
    definition.formKey === "file.upload" && recovery.payload.entityType === "owner_concern";
  const rentChangeTitle: Record<string, string> = {
    "finance.rent_adjustment.create": "Rent adjustment recorded",
    "finance.rent_adjustment.void": "Rent adjustment voided",
    "finance.rent_receipt.return_nsf": "Bank return recorded",
    "finance.rent_credit.apply": "Tenant credit applied",
  };
  const rentReceipt = definition.formKey === "finance.rent_receipt.create";
  const voidedRentReceiptId =
    definition.formKey === "finance.rent_receipt.void" ? scalar(record(result.data).id) : "";
  const prepaidCheckDeposit = definition.formKey === "finance.prepaid_check.deposit";
  const prepaidCheckCreate = definition.formKey === "finance.prepaid_check.create";
  const prepaidCheckReplacement = definition.formKey === "finance.prepaid_check.replace";
  const scheduledCheck = prepaidCheckCreate || prepaidCheckReplacement;
  const scheduledCheckId = scheduledCheck ? scalar(record(result.data).id) : "";
  const checkRentConfirmation =
    definition.formKey === "finance.prepaid_check.return"
      ? "Check returned"
      : definition.formKey === "finance.prepaid_check.void"
        ? "Check voided"
        : undefined;
  const depositReceiptId = prepaidCheckDeposit ? scalar(record(result.data).receiptId) : "";
  const affectedExpectationId = checkRentConfirmation
    ? scalar(record(result.data).expectationId)
    : "";
  const depositPaymentTitle: Record<string, string> = {
    "finance.deposit_receipt.create": recovery.payload.replacesReceiptId
      ? "Replacement deposit recorded"
      : "Deposit received",
    "finance.deposit_receipt.create_for_lease": "Deposit received",
    "finance.deposit_receipt.void": "Deposit receipt voided",
    "finance.deposit_refund.create": recovery.payload.replacesRefundId
      ? "Replacement refund recorded"
      : "Refund recorded",
    "finance.deposit_refund.void": "Refund voided",
  };
  const settlementTitles: Partial<Record<Workflow["formKey"], string>> = {
    "finance.deposit_settlement.create": "Settlement draft prepared",
    "finance.deposit_settlement.create_for_lease": "Settlement draft prepared",
    "finance.deposit_settlement.approve": "Settlement approved",
    "finance.deposit_settlement.complete": "Settlement completed",
  };
  const settlementTitle =
    definition.formKey === "finance.deposit_settlement.void"
      ? "Settlement voided"
      : definition.formKey === "finance.deposit_settlement.create" &&
          recovery.payload.replacesSettlementId
        ? "Replacement settlement prepared"
        : settlementTitles[definition.formKey];
  const savedDepositPayment = record(result.data);
  const replacementPayment =
    (definition.formKey === "finance.deposit_receipt.create" &&
      savedDepositPayment.replacesReceiptId) ||
    (definition.formKey === "finance.deposit_refund.create" &&
      savedDepositPayment.replacesRefundId);
  const transitionTitles: Record<string, string> = {
    under_review: "Termination request under review",
    declined: "Termination request declined",
    withdrawn: record(result.data).acceptedOn
      ? "Rescission recorded"
      : "Termination request withdrawn",
    withdraw_replacement: "Replacement proposal withdrawn",
  };
  const terminationTitles: Record<string, string | undefined> = {
    "lease.termination.create": "Termination request recorded",
    "lease.termination.proposal.add": "Termination proposal recorded",
    "lease.termination.proposal.accept": "Termination agreement accepted",
    "lease.termination.transition": transitionTitles[scalar(recovery.payload.status)],
    "lease.termination.complete": "Early termination completed",
    "lease.correct_move_out":
      recovery.payload.actualMoveOutOn === null
        ? "Early vacancy removed"
        : "Move-out date corrected",
  };
  const terminationTitle = terminationTitles[definition.formKey];
  const moveOutConfirmation = ["lease.termination.complete", "lease.correct_move_out"].includes(
    definition.formKey,
  );
  return (
    <SavedItem
      focusHeading={Boolean(rentChangeTitle[definition.formKey])}
      title={
        availabilitySaved
          ? "Availability saved"
          : removedConcernAttachment
            ? "Attachment removed"
            : concernAttachment
              ? "File attached"
              : prepaidCheckDeposit
                ? scalar(recovery.payload.existingReceiptId)
                  ? "Receipt linked"
                  : "Check deposited"
                : scheduledCheck
                  ? prepaidCheckReplacement
                    ? "Check replaced"
                    : "Check scheduled"
                  : (checkRentConfirmation ??
                    rentChangeTitle[definition.formKey] ??
                    settlementTitle ??
                    terminationTitle ??
                    depositPaymentTitle[definition.formKey] ??
                    concernTitle[definition.formKey] ??
                    (definition.formKey === "maintenance.appointment.finish"
                      ? recovery.payload.cancelled === true
                        ? "Appointment cancelled"
                        : "Appointment completed"
                      : undefined) ??
                    (definition.formKey === "lease.execute"
                      ? "Signed lease recorded"
                      : undefined) ??
                    (definition.formKey === "lease.operating_note.record"
                      ? recovery.payload.supersedesId
                        ? "Operating note corrected"
                        : "Operating note recorded"
                      : undefined) ??
                    (definition.formKey === "lease.early_move_out"
                      ? "Early move-out recorded"
                      : undefined) ??
                    (lifecycle
                      ? `${definition.title} — complete`
                      : `${name} ${edited ? "updated" : "saved"}`))
      }
      value={
        savedConversation ||
        availabilitySaved ||
        rentReceipt ||
        definition.formKey === "finance.rent_credit.apply" ||
        scheduleZone?.pending ||
        scheduleZone?.error
          ? undefined
          : result.data
      }
      displayTimeZone={scheduleZone?.timeZone}
      partyNames={resolvedPartyNames.data}
      embedded={embedded}
      destination={
        conversationId
          ? {
              to: `/conversations?record=communication&id=${conversationId}`,
              label: conversationDraft ? "View conversation draft" : "View conversation",
            }
          : availabilitySaved && rentalPath
            ? { to: rentalPath, label: "View rental" }
            : (definition.formKey === "lease.execute" ||
                  definition.formKey === "lease.early_move_out") &&
                sourceId
              ? { to: `/leases/${sourceId}`, label: "View lease" }
              : terminationTitle && sourceId
                ? {
                    to: `/leases/${sourceId}${moveOutConfirmation ? "#move-out" : "#lease-termination"}`,
                    label: moveOutConfirmation ? "Review move-out" : "Back to termination requests",
                  }
                : concernAttachment
                  ? {
                      to: `/maintenance?record=concern&id=${scalar(recovery.payload.entityId)}`,
                      label: "Back to owner concern",
                    }
                  : rentReceipt
                    ? { to: `/money?tab=rent&leaseId=${sourceId}`, label: "Back to rent" }
                    : scheduledCheck
                      ? scheduledCheckId
                        ? {
                            to: `/money?record=check&id=${encodeURIComponent(scheduledCheckId)}`,
                            label: prepaidCheckReplacement
                              ? "View replacement check"
                              : "View prepaid check",
                          }
                        : undefined
                      : savedDestination
      }
    >
      {availabilitySaved &&
        (result.isPending ? (
          <p role="status">Loading saved availability…</p>
        ) : result.error ? (
          <p role="alert">
            Saved availability details are unavailable. Open the rental to review the current
            status.
          </p>
        ) : (
          <section aria-label="Saved availability">
            <h3>{scalar(savedRental.displayName)}</h3>
            <p>
              {availabilityText(
                scalar(recordedAvailability.effectiveStatus),
                scalar(recordedAvailability.availableOn) || null,
              )}
            </p>
            {!!recordedAvailability.note && <p>{scalar(recordedAvailability.note)}</p>}
            {!!recovery.payload.occupancy && typeof recovery.payload.occupancy === "object" && (
              <p>
                Occupancy:{" "}
                {scalar(record(savedRental.currentOccupancy).occupancyStatus) === "vacant"
                  ? "Vacant"
                  : "Occupied"}
              </p>
            )}
            {back.startsWith("/coverage/") && (
              <ItemReturnLink to={back} className="button-link">
                Back to Information review
              </ItemReturnLink>
            )}
          </section>
        ))}
      {rentalPath && (form === "portfolio.space.create" || form === "portfolio.space.restore") && (
        <div className="lease-detail-actions">
          {restoredRental.data && (
            <p>
              Retained availability:{" "}
              {availabilityText(
                restoredRental.data.availability.effectiveStatus,
                restoredRental.data.availability.availableOn,
              )}
            </p>
          )}
          {form === "portfolio.space.restore" && restoredRental.error && (
            <p role="status">Retained availability could not be loaded.</p>
          )}
          {(form === "portfolio.space.create" ||
            restoredRental.data?.availability.sourceKind === "manual") && (
            <Link
              className="button-link"
              to={`/properties?workflow=portfolio.availability.change&target=${savedRentalId}`}
              state={{ returnTo: rentalPath }}
            >
              {form === "portfolio.space.create" ? "Set availability" : "Review availability"}
            </Link>
          )}
          {form === "portfolio.space.restore" && <Link to={rentalPath}>View restored rental</Link>}
        </div>
      )}
      {depositReceiptId && (
        <p>
          <Link to={`/money?record=receipt&id=${encodeURIComponent(depositReceiptId)}`}>
            View receipt
          </Link>
        </p>
      )}
      {affectedExpectationId && (
        <p>
          <Link to={`/money?record=expectation&id=${encodeURIComponent(affectedExpectationId)}`}>
            View rent due
          </Link>
        </p>
      )}
      {scheduleZone?.pending && <p role="status">Loading scheduling time zone…</p>}
      {!!scheduleZone?.error && (
        <p role="alert">
          Your change is saved, but the property's time zone could not be loaded. Reload this page
          to retry displaying its details.
        </p>
      )}
      {definition.formKey === "finance.rent_credit.apply" && result.data !== undefined && (
        <section aria-label="Credit application">
          <MoneyFacts
            value={record(result.data)}
            fields={["appliedAmountMinor", "appliedOn", "remainingUnappliedCreditMinor"]}
            labels={{
              appliedAmountMinor: "Credit applied",
              appliedOn: "Applied on",
              remainingUnappliedCreditMinor: "Credit remaining",
            }}
          />
          {Array.from(
            new Set(
              (Array.isArray(record(result.data).allocations)
                ? (record(result.data).allocations as unknown[]).map((row) =>
                    scalar(record(row).expectationId),
                  )
                : []
              ).filter(Boolean),
            ),
          ).map((id, index) => (
            <p key={id}>
              <Link to={"/money?record=expectation&id=" + id}>View rent period {index + 1}</Link>
            </p>
          ))}
        </section>
      )}
      {rentReceipt && result.data !== undefined && (
        <SavedRentReceipt value={result.data} leaseId={sourceId!} />
      )}
      {voidedRentReceiptId && sourceId && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/money?workflow=finance.rent_receipt.create&target=${sourceId}&replacesReceiptId=${voidedRentReceiptId}`}
          >
            Record replacement
          </Link>
        </div>
      )}
      {result.data !== undefined && definition.formKey === "finance.deposit_deduction.create" && (
        <p>Return to the deduction to attach a file or link a supporting record before approval.</p>
      )}
      {result.data !== undefined &&
        (definition.formKey === "finance.deposit_settlement.create" ||
          definition.formKey === "finance.deposit_settlement.create_for_lease") && (
          <p>
            Open the settlement to add any deductions, credits, or evidence and review the proposed
            refund before approval.
          </p>
        )}
      {result.data !== undefined &&
        (definition.formKey === "finance.deposit_settlement.approve" ||
          definition.formKey === "finance.deposit_settlement.complete") &&
        (() => {
          const settlement = record(result.data);
          const { approved, refunded, remaining } = depositSettlementState(settlement);
          const overRefunded = remaining !== undefined && remaining < 0n;
          return (
            <MoneyFacts
              value={{
                approvedRefund: approved !== undefined ? cents(approved) : "Unavailable",
                alreadyRefunded: refunded !== undefined ? cents(refunded) : "Unavailable",
                refundBalance:
                  remaining !== undefined
                    ? cents(overRefunded ? -remaining : remaining)
                    : "Unavailable",
              }}
              fields={["approvedRefund", "alreadyRefunded", "refundBalance"]}
              labels={{
                approvedRefund: "Approved refund",
                alreadyRefunded: "Already refunded",
                refundBalance: overRefunded ? "Refunded over approval" : "Refund still due",
              }}
            />
          );
        })()}
      {result.data !== undefined && definition.formKey === "finance.deposit_settlement.approve" && (
        <p>
          Open the settlement to check what remains to refund or whether it is ready to complete.
        </p>
      )}
      {result.data !== undefined &&
        definition.formKey === "finance.deposit_settlement.complete" && (
          <p>Open the completed settlement to review or print the deposit statement.</p>
        )}
      {result.data !== undefined &&
      (depositPaymentTitle[definition.formKey] ||
        definition.formKey === "finance.deposit_settlement.void" ||
        (definition.formKey === "finance.deposit_settlement.create" &&
          recovery.payload.replacesSettlementId)) ? (
        <SavedDepositBalance
          accountId={scalar(savedDepositPayment.accountId, sourceId)}
          paymentId={scalar(savedDepositPayment.id)}
          formKey={definition.formKey}
        />
      ) : null}
      {!!replacementPayment && (
        <Link
          to={`/money?record=deposit&id=${scalar(savedDepositPayment.accountId)}#deposit-payment-${scalar(savedDepositPayment.id)}`}
        >
          View replacement payment
        </Link>
      )}
      {result.isPending && (
        <p role="status">
          Loading saved{" "}
          {name.toLowerCase().endsWith("details")
            ? name.toLowerCase()
            : `${name.toLowerCase()} details`}
          …
        </p>
      )}
      {result.error && (
        <div role="alert">
          <p>
            {lifecycle ? "Your change is complete" : `Your ${name.toLowerCase()} was saved`}, but
            its details could not be loaded. No new save is needed.
          </p>
          <button type="button" onClick={() => void result.refetch()}>
            Retry saved {name.toLowerCase()} details
          </button>
        </div>
      )}
      {maintenanceTarget && savedProviderId && result.data !== undefined && (
        <p>
          <ItemReturnLink
            className="button-link"
            to={maintenanceTarget.pathname + maintenanceTarget.search}
          >
            Return to maintenance form
          </ItemReturnLink>
        </p>
      )}
      {expenseSetupPick?.[1] && expenseDraft && /^[0-9a-f-]{36}$/.test(expenseDraft) && (
        <p>
          <Link
            className="button-link"
            to={`/money?workflow=finance.expense.create&resume=${expenseDraft}&${expenseSetupPick[0]}=${expenseSetupPick[1]}`}
          >
            Return to expense draft
          </Link>
        </p>
      )}
      {!!savedExpenseRefund?.id && sourceId && (
        <section aria-label="Recorded refund">
          <MoneyFacts
            value={savedExpenseRefund}
            fields={["receivedOn", "amount"]}
            labels={{ receivedOn: "Refund received on", amount: "Refund recorded" }}
          />
          <div className="result-card-actions">
            <Link
              to={`/money?record=expense&id=${sourceId}#expense-refund-${scalar(savedExpenseRefund.id)}`}
            >
              View recorded refund
            </Link>
            {refundProperty.data && (
              <Link
                to={expenseRefundReportUrl(
                  refundProperty.data.propertyId,
                  scalar(savedExpenseRefund.receivedOn),
                )}
              >
                View refund in Reports
              </Link>
            )}
          </div>
        </section>
      )}
      {result.data !== undefined &&
        definition.formKey === "maintenance.journal.record" &&
        scalar(record(result.data).id) && (
          <p>
            <Link
              className="button-link"
              state={{ returnTo: savedDestination?.to ?? back }}
              to={`/money?workflow=file.upload&entityType=maintenance_work_journal_entry&entityId=${scalar(record(result.data).id)}&purpose=supporting_document`}
            >
              Attach evidence
            </Link>
          </p>
        )}
      {result.data !== undefined && definition.formKey === "finance.expense.create" && (
        <p>
          <Link
            className="button-link"
            to={`/money?workflow=file.upload&entityType=expense&entityId=${scalar(record(result.data).id)}&purpose=receipt`}
          >
            Add expense evidence
          </Link>
        </p>
      )}
      {result.data !== undefined && definition.formKey === "finance.deposit_account.create" && (
        <p>
          <Link
            className="button-link"
            to={`/money?workflow=finance.deposit_receipt.create&target=${scalar(record(result.data).id, target)}`}
          >
            Record deposit payment
          </Link>
        </p>
      )}
      {result.data !== undefined && definition.formKey === "portfolio.property.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/properties/${scalar(record(result.data).id, target)}/units`}
          >
            Set occupancy &amp; availability
          </Link>
          <Link
            className="button-link"
            to="/properties?workflow=portfolio.property.create"
            state={{ resetCommand: scalar(record(result.data).id, target) || "new" }}
          >
            Create another property
          </Link>
        </div>
      )}
      {draftId && (
        <div className="lease-detail-actions">
          <Link className="button-link" to={`/leases/${draftId}`}>
            Review signing requirements
          </Link>
          {scope.canWrite && (
            <Link className="button-link" to={`/leases/${draftId}?setupLateFees=1#late-fee-policy`}>
              Set up late-fee policy
            </Link>
          )}
        </div>
      )}
      {result.data !== undefined && definition.formKey === "lease.execute" && (
        <SavedLeaseMoneyActions
          leaseId={scalar(record(result.data).id, sourceId ?? target)}
          value={record(result.data)}
          historical={historicalSigning}
        />
      )}
      {result.data !== undefined &&
        (definition.formKey === "lease.end" ||
          definition.formKey === "lease.termination.complete") && (
          <div className="lease-detail-actions">
            <Link
              className="button-link"
              to={`/leases/${scalar(record(result.data).id, sourceId ?? target)}#condition-reports`}
            >
              Review move-out inspection
            </Link>
            <Link
              className="button-link"
              to={`/money?tab=deposits&leaseId=${scalar(record(result.data).id, sourceId ?? target)}`}
            >
              Review security deposit
            </Link>
            <Link
              className="button-link"
              to={`/money?tab=rent&leaseId=${scalar(record(result.data).id, sourceId ?? target)}`}
            >
              Review final rent
            </Link>
          </div>
        )}
      {result.data !== undefined && definition.formKey === "tenant.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            id="saved-tenant-start-lease"
            resumeFrom={`/tenants?workflow=tenant.create&resume=${recovery.id}`}
            data-restore-record-focus
            to={tenantLeaseDraftPath(scalar(record(result.data).id))}
          >
            Start lease draft
          </Link>
          <Link className="button-link" to="/tenants?workflow=tenant.create">
            Create another tenant
          </Link>
        </div>
      )}
      {result.data !== undefined && definition.formKey === "maintenance.issue.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/maintenance?workflow=maintenance.appointment.create&target=${scalar(record(result.data).id, target)}`}
          >
            Schedule appointment
          </Link>
          <Link
            className="button-link"
            to={`/maintenance?workflow=maintenance.assignment.create&target=${scalar(record(result.data).id, target)}`}
          >
            Assign provider
          </Link>
          <Link
            className="button-link"
            to={`/maintenance?workflow=maintenance.follow_up.create&target=${scalar(record(result.data).id, target)}`}
          >
            Add follow-up task
          </Link>
        </div>
      )}
      {definition.formKey === "owner_concern.open" && !!recovery.payload.summary && (
        <p>Reason for reopening: {scalar(recovery.payload.summary)}</p>
      )}
      {!!savedFollowUp.id && (
        <div className="lease-detail-actions">
          <p>{scalar(savedFollowUp.title)}</p>
          <Link className="button-link" to={`/tasks?record=task&id=${scalar(savedFollowUp.id)}`}>
            View task
          </Link>
        </div>
      )}
      {result.data !== undefined && definition.formKey === "owner_concern.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/maintenance?workflow=owner_concern.follow_up&target=${scalar(record(result.data).id, target)}`}
          >
            Add follow-up task
          </Link>
          <Link
            className="button-link"
            to={`/money?workflow=file.upload&entityType=owner_concern&entityId=${scalar(record(result.data).id, target)}`}
          >
            Attach supporting file
          </Link>
          <Link
            className="button-link"
            to={`/conversations?workflow=communication.create&entityType=owner_concern&entityId=${scalar(record(result.data).id, target)}`}
          >
            Record linked conversation
          </Link>
        </div>
      )}
      {conversationId && (
        <div className="saved-item-details">
          <p>
            <strong>{scalar(savedConversation?.subject)}</strong>
          </p>
          {conversationDraft ? (
            <p>
              Record this draft when the notes are ready. You can add a follow-up task at that
              point.
            </p>
          ) : (
            <p>
              Recorded{" "}
              {formatScheduledTime(
                scalar(savedConversation?.occurredAtUtc),
                scalar(savedConversation?.occurredTimezone),
              )}
            </p>
          )}
          {conversationTasks.map((task) => (
            <p key={scalar(task.id)}>
              Follow-up task:{" "}
              <Link to={`/tasks?record=task&id=${scalar(task.id)}`}>{scalar(task.title)}</Link>
            </p>
          ))}
        </div>
      )}
      {result.data !== undefined && definition.formKey === "task.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/tasks?workflow=task.reminder.add&target=${scalar(record(result.data).id, target)}`}
          >
            Add reminder
          </Link>
          <Link
            className="button-link"
            to="/tasks?workflow=task.create"
            state={{ resetCommand: scalar(record(result.data).id, target) || "new" }}
          >
            Create another task
          </Link>
        </div>
      )}
      {result.data !== undefined && definition.formKey === "provider.create" && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`/providers?workflow=provider.service.add&target=${scalar(record(record(result.data).party).id, target)}`}
          >
            Add service
          </Link>
          <Link
            className="button-link"
            to="/providers?workflow=provider.create"
            state={{ resetCommand: scalar(record(record(result.data).party).id, target) || "new" }}
          >
            Add another provider
          </Link>
        </div>
      )}
    </SavedItem>
  );
}
