import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate, formatUsd } from "../shared/presentation";
import { normalizeDollarString } from "./fields";

export function expenseDuplicateInput(
  values: Record<string, unknown>,
): components["schemas"]["ExpenseDuplicateReviewInput"] {
  const provider = scalar(values.providerPartyId);
  return {
    propertyId: scalar(values.propertyId),
    paidOn: scalar(values.paidOn),
    amount: normalizeDollarString(scalar(values.amount)),
    ...(provider ? { providerPartyId: provider } : { payeeName: scalar(values.payeeName).trim() }),
  };
}

export function expenseDuplicateKey(values: Record<string, unknown>) {
  const input = expenseDuplicateInput(values);
  return JSON.stringify({
    ...input,
    payeeName: input.payeeName?.normalize("NFKC").toLowerCase(),
  });
}

export function expenseDuplicateConflict(error: unknown) {
  const detail = record(record(error).detail);
  return detail.code === "possible_duplicate_expense" &&
    typeof detail.reviewToken === "string" &&
    Array.isArray(detail.candidates)
    ? { reviewToken: detail.reviewToken, candidates: detail.candidates.map(record) }
    : undefined;
}

export function ExpenseDuplicateReview({
  candidates,
  confirmed,
  onConfirm,
}: {
  candidates: Record<string, unknown>[];
  confirmed: boolean;
  onConfirm?: () => void;
}) {
  return (
    <section className="tidy-form-section" aria-label="Possible duplicate expenses">
      <h3>Possible duplicate expenses</h3>
      <p>Review the matching expenses before recording a separate payment.</p>
      {candidates.map((item) => (
        <p key={scalar(item.id)}>
          <strong>{formatDate(scalar(item.paidOn))}</strong> · {formatUsd(scalar(item.amount))} ·{" "}
          {scalar(item.payeeName)} — {scalar(item.description)}{" "}
          <Link to={`/money?record=expense&id=${encodeURIComponent(scalar(item.id))}`}>
            Open existing expense
          </Link>
        </p>
      ))}
      {confirmed ? (
        <p role="status">Separate payment confirmed. Save to record it.</p>
      ) : onConfirm ? (
        <button type="button" onClick={onConfirm}>
          Record separately
        </button>
      ) : null}
    </section>
  );
}
