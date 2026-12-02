import { record, scalar } from "@epm/contracts/workflows";
import { formatDate, formatUsd } from "../shared/presentation";
import { label } from "./fields";
import { cents } from "./money-presentation";
import { depositDraftTotals } from "./deposit-settlement-state";

export type ApprovalChange = {
  field: string;
  before: string;
  after: string;
};

const rows = (value: unknown) => (Array.isArray(value) ? value.map(record) : []);

function proposalFacts(settlement: Record<string, unknown> | undefined) {
  const facts = new Map<string, { field: string; display: string; identity?: string }>();
  if (!settlement) return facts;
  const add = (key: string, field: string, display: string, identity?: string) =>
    facts.set(key, { field, display, identity });
  const { received, credits, deductions, proposed } = depositDraftTotals(settlement);
  add("status", "Settlement status", label(scalar(settlement.status)));
  for (const [field, value] of [
    ["Settlement deadline", settlement.settlementDueOn],
    ["Recorded move-out", settlement.actualMoveOutOn],
  ] as const)
    if (typeof value === "string") add(field, field, formatDate(value));
  for (const [field, value] of [
    ["Deposit received", received],
    ["Total credits", credits],
    ["Total deductions", deductions],
    ["Proposed refund", proposed],
  ] as const)
    if (value !== undefined) add(field, field, formatUsd(cents(value)));
  for (const [key, field] of [
    ["legalRuleReference", "Deadline source"],
    ["reviewNotes", "Review notes"],
    ["eligibilityOverrideReason", "Early settlement reason"],
    ["deadlineOverrideReason", "Early deadline reason"],
  ] as const)
    if (typeof settlement[key] === "string") add(key, field, settlement[key]);
  for (const receipt of rows(settlement.includedReceipts)) {
    add(
      `receipt:${scalar(receipt.id)}`,
      "Included receipt",
      [formatDate(scalar(receipt.receivedOn)), formatUsd(scalar(receipt.amount)), receipt.payer]
        .filter(Boolean)
        .join(" · "),
    );
  }
  for (const refund of rows(settlement.refunds).filter((item) => !item.voidedAt)) {
    add(
      `refund:${scalar(refund.id)}`,
      "Recorded refund",
      [formatDate(scalar(refund.paidOn)), formatUsd(scalar(refund.amount)), refund.recipientName]
        .filter(Boolean)
        .join(" · "),
    );
  }
  const addEvidenceFile = (file: Record<string, unknown>, field: string) =>
    add(
      `file:${scalar(file.linkId)}`,
      field,
      [file.originalName, label(scalar(file.storageState, "unknown"))].filter(Boolean).join(" · "),
      scalar(file.verifiedAt),
    );
  for (const file of rows(settlement.evidence).filter((entry) => !entry.archivedAt)) {
    addEvidenceFile(file, "Settlement evidence");
  }
  for (const [key, field] of [
    ["credits", "Credit"],
    ["deductions", "Deduction"],
  ] as const) {
    for (const item of rows(settlement[key])) {
      const id = scalar(item.id);
      const description = scalar(item.description);
      add(
        `${key}:${id}`,
        field,
        [description, formatUsd(scalar(item.amount)), item.rationale].filter(Boolean).join(" · "),
        scalar(item.updatedAt),
      );
      for (const source of rows(item.sources)) {
        add(
          `source:${scalar(source.id)}`,
          `Evidence for ${description}`,
          [
            source.sourceSummary,
            source.outstandingAmount != null
              ? `Outstanding ${formatUsd(scalar(source.outstandingAmount))}`
              : undefined,
            source.historicalConfirmed ? "Historical source reviewed" : undefined,
            source.historicalReason,
          ]
            .filter(Boolean)
            .join(" · "),
          JSON.stringify([
            source.outstandingAmount,
            source.sourceHref,
            source.duplicateUseConfirmed,
          ]),
        );
      }
      for (const file of rows(item.evidence).filter((entry) => !entry.archivedAt)) {
        addEvidenceFile(file, `Evidence for ${description}`);
      }
      const issues = rows(item.evidenceIssues)
        .map((issue) => [issue.label, issue.message].filter(Boolean).join(" · "))
        .sort()
        .join("; ");
      if (issues) add(`issues:${id}`, `Evidence review for ${description}`, issues);
    }
  }
  const blockers = rows(settlement.approvalBlockers)
    .map((item) => scalar(item.message))
    .sort();
  if (blockers.length) add("blockers", "Approval blockers", blockers.join("; "));
  return facts;
}

export function approvalChanges(
  previous: Record<string, unknown> | undefined,
  current: Record<string, unknown> | undefined,
): ApprovalChange[] {
  const before = proposalFacts(previous);
  const after = proposalFacts(current);
  return [...new Set([...before.keys(), ...after.keys()])].flatMap((key) => {
    const old = before.get(key);
    const next = after.get(key);
    if (old?.display === next?.display && old?.identity === next?.identity) return [];
    return [
      {
        field: next?.field ?? old!.field,
        before: old?.display ?? "—",
        after:
          next?.display === old?.display ? `${next?.display} (updated)` : (next?.display ?? "—"),
      },
    ];
  });
}
