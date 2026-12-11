import type { components } from "@epm/contracts/generated";

type Schema = components["schemas"];
type Source = Schema["SourceTarget"]["source"];
type Item = Schema["HomeItem"];

export const reviewConcernLabel = "Review concern";
export const viewConcernFollowUpLabel = "View follow-up task";

// Navigation adapters only. The owning page reloads current facts and decides
// which commands are allowed; a Home capture never authorizes a mutation.
const actions = {
  review_task: "View",
  record_payment: "Record payment",
  review_late_fee: "Review late fee",
  review_deposit: "View security deposit",
  review_issue: "Review issue",
  review_report: "Review report",
  review_concern: reviewConcernLabel,
  review_lease: "Review lease",
  review_inspection: "Review inspection",
  review_appointment: "View",
  review_coverage: "Review information",
} satisfies Record<Item["nextAction"]["kind"], string>;

export function homeActionLabel(item: Item) {
  if (item.source.kind === "deposit_account" && item.source.settlementId) return "View settlement";
  if (item.source.kind === "inspection") {
    switch (item.source.workAction) {
      case "start":
        return "Start inspection";
      case "continue":
        return "Continue inspection";
      case "correct":
        return "Continue correction";
      case "review":
        return "Review comparison";
      case "await_move_out":
        return "Review draft";
    }
  }
  return actions[item.nextAction.kind];
}

function homeSourceUrl(source: Source): string | null {
  const id = encodeURIComponent(source.id);
  switch (source.kind) {
    case "task":
      return `/tasks?record=task&id=${id}`;
    case "maintenance_issue":
      return `/maintenance?record=issue&id=${id}`;
    case "owner_concern":
      return `/maintenance?record=concern&id=${id}`;
    case "owner_rent_report":
      return `/money?record=report&id=${id}`;
    case "rent_expectation":
      return `/money?record=expectation&id=${id}`;
    case "late_fee_assessment":
      return `/money?record=late_fee_assessment&id=${id}`;
    case "deposit_account":
      return source.settlementId
        ? `/money?record=settlement&id=${encodeURIComponent(source.settlementId)}`
        : `/money?record=deposit&id=${id}`;
    case "lease":
      return `/leases/${id}`;
    case "inspection":
      return source.reportId
        ? `/inspections/${encodeURIComponent(source.reportId)}`
        : source.leaseId
          ? `/leases/${encodeURIComponent(source.leaseId)}/inspections#condition-reports`
          : `/leasing?inspectionWork=yes`;
    case "coverage":
      return `/coverage/${source.subjectKind}/${id}/${source.area}`;
    case "maintenance_appointment":
      return null; // Requires the explicit owning issue, never a guessed parent.
  }
}

export function homeItemUrl(item: Item): string | null {
  const source = item.nextAction.target.source;
  if (source.kind === "lease" && item.reasons.some((reason) => reason.code === "lease_review")) {
    return `${homeSourceUrl(source)}#lease-next-action`;
  }
  return source.kind === "maintenance_appointment"
    ? item.relatedSource?.source.kind === "maintenance_issue"
      ? `${homeSourceUrl(item.relatedSource.source)}#appointment-${source.id}`
      : null
    : homeSourceUrl(source);
}
