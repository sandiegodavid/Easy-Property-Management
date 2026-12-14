import { record, scalar } from "@epm/contracts/workflows";

function minor(value: unknown) {
  const amount = scalar(value);
  return /^\d+\.\d{2}$/.test(amount) ? BigInt(amount.replace(".", "")) : undefined;
}

export function collectedDepositMinor(account: Record<string, unknown>) {
  const received = minor(account.activeReceivedAmount);
  if (received === undefined) return undefined;
  const transferredIn = minor(account.transferredInAmount) ?? 0n;
  return received + transferredIn;
}

export function heldDepositMinor(account: Record<string, unknown>) {
  const collected = collectedDepositMinor(account);
  if (collected === undefined) return undefined;
  const transferredOut = minor(account.transferredOutAmount) ?? 0n;
  const net = collected - transferredOut;
  return net > 0n ? net : 0n;
}

export function depositDraftTotals(settlement: Record<string, unknown>) {
  const received = minor(settlement.proposedReceiptTotal);
  const total = (key: string) =>
    Array.isArray(settlement[key])
      ? settlement[key].map(record).reduce((sum, item) => sum + (minor(item.amount) ?? 0n), 0n)
      : undefined;
  const credits = total("credits");
  const deductions = total("deductions");
  const proposed =
    received !== undefined && credits !== undefined && deductions !== undefined
      ? received + credits - deductions
      : undefined;
  const proposedRefund = proposed !== undefined ? (proposed > 0n ? proposed : 0n) : undefined;
  const tenantOwes = proposed !== undefined ? (proposed < 0n ? -proposed : 0n) : undefined;
  return { received, credits, deductions, proposed, proposedRefund, tenantOwes };
}

export function depositSettlementState(settlement: Record<string, unknown>) {
  const refunds = Array.isArray(settlement.refunds)
    ? settlement.refunds.map(record).filter((refund) => !refund.voidedAt)
    : undefined;
  const amounts = refunds?.map((refund) => minor(refund.amount));
  // Finance counts active refunds across the account, including prior settlements.
  const refunded = amounts?.every((amount) => amount !== undefined)
    ? amounts.reduce((total, amount) => total + (amount ?? 0n), 0n)
    : undefined;
  const approved = minor(settlement.refundDue);
  const remaining =
    approved !== undefined && refunded !== undefined ? approved - refunded : undefined;
  const unsettled = minor(settlement.unsettledReceiptAmount);
  const action =
    settlement.status !== "approved" || remaining === undefined || unsettled === undefined
      ? undefined
      : remaining > 0n
        ? "finance.deposit_refund.create"
        : remaining === 0n && unsettled === 0n
          ? "finance.deposit_settlement.complete"
          : undefined;
  return { approved, refunded, remaining, unsettled, action };
}

export function depositCompletionProblem(settlement: Record<string, unknown> | undefined) {
  if (!settlement) return "The current settlement could not be checked.";
  if (settlement.status !== "approved") return "Only an approved settlement can be completed.";
  const { action, remaining, unsettled } = depositSettlementState(settlement);
  if (action === "finance.deposit_settlement.complete") return;
  if (remaining === undefined || unsettled === undefined)
    return "The current balance could not be checked.";
  if (unsettled > 0n) return "Review the new receipts and prepare a replacement settlement.";
  if (remaining > 0n) return "Record the remaining refund before completing this settlement.";
  return "Review the recorded refunds before completing this settlement.";
}

export const depositQueueStages = [
  { value: "needs_review", label: "Needs review" },
  { value: "refund_due", label: "Refund due" },
  { value: "ready_to_complete", label: "Ready to complete" },
  { value: "ready_for_settlement", label: "Ready for settlement" },
  { value: "to_collect", label: "To collect" },
  { value: "holding", label: "No action needed" },
  { value: "completed", label: "Completed" },
] as const;
