import { record, scalar } from "@epm/contracts/workflows";

function minor(value: unknown) {
  const amount = scalar(value);
  return /^\d+\.\d{2}$/.test(amount) ? BigInt(amount.replace(".", "")) : undefined;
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
  return { received, credits, deductions, proposed };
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
  return { refunded, remaining, unsettled, action };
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
