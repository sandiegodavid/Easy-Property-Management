import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { formatDate, formatUsd } from "../shared/presentation";
import { normalizeDollarString } from "./fields";

export function expensePayers(
  property:
    components["schemas"]["app__modules__portfolio__api__router__PropertyResponse"] | undefined,
  paidOn: string,
) {
  if (!paidOn) return [];
  return (property?.ownerships ?? []).flatMap((period) =>
    period.ownerKind === "client_owner" &&
    period.party &&
    period.startsOn <= paidOn &&
    (!period.endsOn || paidOn < period.endsOn)
      ? [
          {
            id: period.party.id,
            name: period.party.displayName,
            archived: Boolean(period.party.archivedAt),
          },
        ]
      : [],
  );
}

export function expenseRefundMatches(
  values: Record<string, unknown>,
  refunds: Record<string, unknown>[],
) {
  return refunds.filter(
    (refund) =>
      !refund.voidedAt &&
      refund.receivedOn === values.receivedOn &&
      refund.amount === normalizeDollarString(scalar(values.amount)),
  );
}

export function expenseRefundDateProblem(
  receivedOn: string,
  paidOn: string,
  propertyToday?: string,
) {
  if (!receivedOn) return "Enter the date the refund was received.";
  if (paidOn && receivedOn < paidOn)
    return `The refund date must be on or after ${formatDate(paidOn)}, when the expense was paid.`;
  if (propertyToday && receivedOn > propertyToday)
    return "The refund date cannot be in the future for this property.";
}

export function expenseRefundAmountProblem(amount: string, remaining: string) {
  const normalized = normalizeDollarString(amount);
  if (!/^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$/.test(normalized) || Number(normalized) <= 0)
    return "Enter a refund amount greater than zero.";
  if (Number(normalized) > Number(remaining))
    return `The refund cannot exceed the remaining ${formatUsd(remaining)}.`;
}

export function findExpenseReplacement(expense: Record<string, unknown>) {
  const chain = Array.isArray(expense.correctionChain) ? expense.correctionChain : [];
  return chain.map(record).find((entry) => entry.replacesExpenseId === expense.id);
}

export function expenseRefundReportUrl(propertyId: string, receivedOn: string) {
  return `/money?${new URLSearchParams({
    tab: "reporting",
    report: "income",
    metric: "expenseRefundsReceived",
    propertyId,
    fromOn: receivedOn,
    throughOn: receivedOn,
    propertyState: "all",
  })}`;
}
