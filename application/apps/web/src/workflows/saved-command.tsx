import { api } from "@epm/contracts";
import { useQuery } from "@tanstack/react-query";
import { useCallback, useEffect, useState } from "react";
import { useLocation } from "react-router-dom";
import { record, scalar, type Workflow } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import type { Recovery } from "../shared/recovery";
import { loadWorkflowResult } from "./workflow-result";
import { SavedItem } from "./saved-item";
import { depositDraftTotals, depositSettlementState } from "./deposit-settlement-state";
import { MoneyFacts, cents } from "./money-presentation";
import { readResult } from "./reads";
import { SavedRentReceipt } from "./saved-rent-receipt";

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
    /\.(create|add|record|admit|import|attach|upload|assign|designate|link|patch|edit|update|correct|follow_up)$/.test(
      key,
    ) || key === "lease.term.replace"
  );
}

function subject(key: string) {
  const names: [string, string][] = [
    ["portfolio.ownerships", "Ownership"],
    ["portfolio.property", "Property"],
    ["portfolio.space", "Home or unit"],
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
    ["finance.deposit_account", "Deposit account"],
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
  if (/^portfolio\.(occupancy|availability)\./.test(form) || form === "portfolio.space.classify")
    return { to: back, label: "Back to property" };
  if (form === "file.upload") return { to: `/money?file=${id}`, label: "Back to evidence" };
  if (form === "file.link.archive")
    return {
      to: back,
      label: back.startsWith("/maintenance")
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
    if (
      back.split(/[?#]/, 1)[0] === `/owners/${parent}/overview` ||
      back.split(/[?#]/, 1)[0] === `/owners/${parent}/details`
    )
      return { to: `/owners/${parent}/overview`, label: "Back to owner" };
    return back.startsWith("/tenants")
      ? { to: back, label: "Back to tenant" }
      : { to: `/parties?identity=${parent}`, label: "Back to contact details" };
  }
  if (form.startsWith("tenant."))
    return { to: `/tenants?identity=${parent}`, label: "Back to tenant" };
  if (form.startsWith("provider.category."))
    return { to: "/settings/provider-categories", label: "Back to provider categories" };
  if (form.startsWith("provider."))
    return { to: `/providers/${parent}/details`, label: "Back to provider" };
  if (form.startsWith("intake."))
    return {
      to: `/conversations?intake=true&source=${scalar(item.sourceId, source ?? id)}`,
      label: "Back to retained source",
    };
  if (form.startsWith("lease."))
    return { to: `/leases/${scalar(item.leaseId, source ?? id)}`, label: "Back to lease" };
  if (form.startsWith("inspection.template."))
    return { to: "/leasing?templates=true", label: "Back to inspection templates" };
  if (form.startsWith("inspection."))
    return {
      to:
        form === "inspection.evidence.attach"
          ? back
          : `/inspections/${scalar(item.reportId, id || source)}`,
      label: "Back to inspection",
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
  if (form.startsWith("finance.deposit_refund.") && item.authorizedBySettlementId)
    return {
      to: `/money?record=settlement&id=${scalar(item.authorizedBySettlementId)}`,
      label: "Back to settlement",
    };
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
    label: `Back to ${kind === "report" ? "owner rent report" : kind === "category" ? "expense category" : kind === "check" ? "prepaid check" : kind === "receipt" ? "rent receipt" : kind === "deposit" ? "deposit account" : "expense"}`,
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
  const operation = recovery.receipt!.receiptId;
  const result = useQuery({
    queryKey: scope.key("saved-command", definition.formKey, operation),
    queryFn: ({ signal }) =>
      loadWorkflowResult(definition.formKey, operation, recovery.attemptKey!, signal),
    retry: false,
    staleTime: Infinity,
  });
  const name =
    definition.formKey === "party.patch"
      ? "Name"
      : definition.formKey === "party.create"
        ? "Contact"
        : subject(definition.formKey);
  const edited = /\.(patch|edit|update|correct|replace)$/.test(definition.formKey);
  const lifecycle = !savesItem(definition.formKey);
  const summary = record(recovery.receipt?.result);
  const target = scalar(summary.targetId ?? summary.resultId ?? summary.id);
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
    "finance.deposit_receipt.void": "Deposit receipt voided",
    "finance.deposit_refund.create": recovery.payload.replacesRefundId
      ? "Replacement refund recorded"
      : "Refund recorded",
    "finance.deposit_refund.void": "Refund voided",
  };
  const settlementTitle =
    definition.formKey === "finance.deposit_settlement.void"
      ? "Settlement voided"
      : definition.formKey === "finance.deposit_settlement.create" &&
          recovery.payload.replacesSettlementId
        ? "Replacement settlement prepared"
        : undefined;
  const savedDepositPayment = record(result.data);
  const replacementPayment =
    (definition.formKey === "finance.deposit_receipt.create" &&
      savedDepositPayment.replacesReceiptId) ||
    (definition.formKey === "finance.deposit_refund.create" &&
      savedDepositPayment.replacesRefundId);
  return (
    <SavedItem
      title={
        prepaidCheckDeposit
          ? scalar(recovery.payload.existingReceiptId)
            ? "Receipt linked"
            : "Check deposited"
          : scheduledCheck
            ? prepaidCheckReplacement
              ? "Check replaced"
              : "Check scheduled"
            : (checkRentConfirmation ??
              settlementTitle ??
              depositPaymentTitle[definition.formKey] ??
              (lifecycle
                ? `${definition.title} — complete`
                : `${name} ${edited ? "updated" : "saved"}`))
      }
      value={rentReceipt || scheduleZone?.pending || scheduleZone?.error ? undefined : result.data}
      displayTimeZone={scheduleZone?.timeZone}
      embedded={embedded}
      destination={
        rentReceipt
          ? { to: `/money?tab=rent&leaseId=${sourceId}`, label: "Back to rent" }
          : scheduledCheck
            ? scheduledCheckId
              ? {
                  to: `/money?record=check&id=${encodeURIComponent(scheduledCheckId)}`,
                  label: prepaidCheckReplacement ? "View replacement check" : "View prepaid check",
                }
              : undefined
            : destination(definition.formKey, result.data, target, sourceId, back)
      }
    >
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
      {rentReceipt && result.data !== undefined && (
        <SavedRentReceipt value={result.data} leaseId={sourceId!} />
      )}
      {voidedRentReceiptId && sourceId && (
        <Link
          className="button-link"
          to={`/money?workflow=finance.rent_receipt.create&target=${sourceId}&replacesReceiptId=${voidedRentReceiptId}`}
        >
          Record replacement
        </Link>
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
      {result.isPending && <p role="status">Loading saved {name.toLowerCase()} details…</p>}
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
      {result.data !== undefined && definition.formKey === "finance.expense.create" && (
        <p>
          Evidence is optional.{" "}
          <Link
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
    </SavedItem>
  );
}
