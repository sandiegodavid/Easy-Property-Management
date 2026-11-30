import { record, scalar } from "@epm/contracts/workflows";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { readResult } from "./reads";
import { MoneyFacts } from "./money-presentation";

export function ExpenseDetail({ item }: { item: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const payerId = scalar(item.paidByPartyId);
  const payer = useQuery({
    queryKey: scope.key("expense-payer", payerId),
    enabled: !!payerId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: payerId } },
        }),
      ),
  });
  const expenseId = scalar(item.id);
  const linkedIssues = useQuery({
    queryKey: scope.key("expense-linked-issue", expenseId),
    enabled: !!expenseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues", {
          signal,
          params: { query: { expenseId, pageSize: 5 } },
        }),
      ),
  });
  const linkedIssue = linkedIssues.data?.items[0];
  const providerPartyId = scalar(item.providerPartyId);
  const hasRefunds =
    Boolean(item.activeRefundedAmount) && scalar(item.activeRefundedAmount) !== "0.00";
  return (
    <>
      <p className="record-detail-subtitle">
        <Link to={`/properties/${scalar(item.propertyId)}/overview`}>
          {scalar(record(item.property).displayName, "Property")}
        </Link>
        {record(item.space).displayName ? ` · ${scalar(record(item.space).displayName)}` : ""}
      </p>
      <section className="record-detail-panel" aria-label="Expense summary">
        <h3>{scalar(item.description, "Recorded payment")}</h3>
        <MoneyFacts
          value={item}
          fields={hasRefunds ? ["amount", "activeRefundedAmount", "netAmount"] : ["amount"]}
          labels={{ amount: "Paid", activeRefundedAmount: "Refunded", netAmount: "Net expense" }}
        />
        {providerPartyId && (
          <p className="record-detail-note">
            Paid to:{" "}
            <Link to={`/providers/${providerPartyId}/details`}>
              {scalar(item.payeeName, "View provider")}
            </Link>
          </p>
        )}
        {linkedIssue && (
          <p className="record-detail-note">
            Maintenance issue:{" "}
            <Link to={`/maintenance?record=issue&id=${linkedIssue.id}`}>{linkedIssue.summary}</Link>{" "}
            <span className="record-pill">
              {linkedIssue.status
                .replaceAll("_", " ")
                .replace(/^./, (letter) => letter.toUpperCase())}
            </span>
          </p>
        )}
        <MoneyFacts
          value={{
            ...item,
            category: record(item.category).displayName,
            paidBy:
              item.paidByKind === "local_operator"
                ? "You"
                : (payer.data?.displayName ??
                  (payer.error ? "Payer details unavailable" : "Loading payer…")),
          }}
          fields={[
            ...(!providerPartyId ? ["payeeName"] : []),
            "paidOn",
            "category",
            "paidBy",
            "lifecycleStatus",
            "reference",
            ...(item.notes ? ["notes"] : []),
            ...(item.voidedAt ? ["voidReason"] : []),
          ]}
          labels={{ payeeName: "Paid to", lifecycleStatus: "Record status" }}
        />
      </section>
      <details className="record-detail-section">
        <summary>Record details</summary>
        <MoneyFacts
          value={{
            ...item,
            createdAt: formatHomeTime(scalar(item.createdAt)),
            updatedAt: formatHomeTime(scalar(item.updatedAt)),
          }}
          fields={["createdAt", "updatedAt"]}
        />
      </details>
    </>
  );
}

export function ExpenseCategoryDetail({ item }: { item: Record<string, unknown> }) {
  return (
    <section className="record-detail-panel" aria-label="Expense category details">
      <p className="record-status-label">
        {item.archivedAt ? "Archived category" : "Active category"}
      </p>
      <p>{scalar(item.description, "No description recorded.")}</p>
      <MoneyFacts value={item} fields={["displayOrder"]} labels={{ displayOrder: "List order" }} />
      <p className="record-detail-note">
        This category groups paid expenses. Editing it does not change recorded amounts.
      </p>
      <details>
        <summary>Record details</summary>
        <MoneyFacts
          value={{
            ...item,
            createdAt: formatHomeTime(scalar(item.createdAt)),
            updatedAt: formatHomeTime(scalar(item.updatedAt)),
            archivedAt: item.archivedAt ? formatHomeTime(scalar(item.archivedAt)) : null,
          }}
          fields={["createdAt", "updatedAt", ...(item.archivedAt ? ["archivedAt"] : [])]}
        />
      </details>
    </section>
  );
}
