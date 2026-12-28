import { record, scalar } from "@epm/contracts/workflows";
import { ResponsiveTable } from "@epm/ui";
import { useEffect } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useLocation } from "react-router-dom";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { CommandLinks, workflowUrl } from "./command";
import { readResult } from "./reads";
import { expenseRefundReportUrl } from "./expense-form-values";
import { ReplacementExpenseEvidence } from "./replacement-expense-evidence";
import { MoneyFacts } from "./money-presentation";

export function ExpenseDetail({ item }: { item: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const { hash } = useLocation();
  useEffect(() => {
    if (!hash.startsWith("#expense-refund-")) return;
    document.getElementById(hash.slice(1))?.focus();
  }, [hash, item.id]);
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
  const refunds = Array.isArray(item.refunds) ? item.refunds.map(record) : [];
  const nextOffset =
    typeof item.nextCorrectionOffset === "number" ? item.nextCorrectionOffset : undefined;
  const corrections = useInfiniteQuery({
    queryKey: scope.key("expense-corrections", expenseId, item.expenseRevision, nextOffset),
    enabled: false,
    initialPageParam: nextOffset ?? 0,
    queryFn: ({ signal, pageParam }) =>
      api
        .GET("/api/expenses/{expense_id}/corrections", {
          signal,
          params: { path: { expense_id: expenseId }, query: { offset: pageParam } },
        })
        .then(readResult),
    getNextPageParam: (page) => page.nextOffset ?? undefined,
  });
  const correctionChain = [
    ...(Array.isArray(item.correctionChain) ? item.correctionChain.map(record) : []),
    ...(corrections.data?.pages.flatMap((page) => page.items.map(record)) ?? []),
  ];
  const replacesExpenseId = scalar(item.replacesExpenseId);
  const showCorrectionHistory = correctionChain.length > 1 || Boolean(replacesExpenseId);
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
          value={{ ...item, refundable: item.voidedAt ? "0.00" : item.netAmount }}
          fields={[
            "amount",
            ...(hasRefunds ? ["activeRefundedAmount", "netAmount"] : []),
            "refundable",
          ]}
          labels={{
            amount: "Paid",
            activeRefundedAmount: "Refunded",
            netAmount: "Net expense",
            refundable: "Remaining refundable",
          }}
        />
        {!item.voidedAt && hasRefunds && (
          <p className="record-detail-note">Void any active refunds before voiding this expense.</p>
        )}
        {providerPartyId && (
          <p className="record-detail-note">
            Paid to:{" "}
            <Link to={`/providers/${providerPartyId}/details`}>
              {scalar(item.payeeName, "View provider")}
            </Link>
          </p>
        )}
        {linkedIssues.isError && (
          <p role="alert">
            The linked issue is unavailable.{" "}
            <button type="button" onClick={() => void linkedIssues.refetch()}>
              Retry linked issue
            </button>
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
      {refunds.length > 0 && (
        <section className="record-detail-section" aria-label="Refunds">
          <h3>Refunds</h3>
          <ResponsiveTable
            label="Recorded refunds for this expense"
            stickyFirstColumn
            stackOnMobile
            className="receipt-allocation-scroll"
          >
            <table className="receipt-allocation-table">
              <caption className="ui-sr-only">Recorded refunds for this expense</caption>
              <thead>
                <tr>
                  <th scope="col">Date received</th>
                  <th scope="col">Amount</th>
                  <th scope="col">Status</th>
                  <th scope="col">Notes</th>
                  {!item.voidedAt && <th scope="col">Actions</th>}
                </tr>
              </thead>
              <tbody>
                {refunds.map((refund) => {
                  const refundId = scalar(refund.id);
                  const isVoided = Boolean(refund.voidedAt);
                  const original = scalar(refund.replacesRefundId);
                  const replacement = refunds.find((entry) => entry.replacesRefundId === refundId);
                  return (
                    <tr key={refundId} id={`expense-refund-${refundId}`} tabIndex={-1}>
                      <th scope="row">{formatDate(scalar(refund.receivedOn))}</th>
                      <td data-label="Amount" className="ui-stacked-amount">
                        {formatUsd(scalar(refund.amount, "0.00"))}
                      </td>
                      <td data-label="Status">
                        <span className="record-pill">{isVoided ? "Voided" : "Active"}</span>
                        {isVoided && !!refund.voidReason && (
                          <div className="field-hint">{scalar(refund.voidReason)}</div>
                        )}
                      </td>
                      <td data-label="Notes">
                        {scalar(refund.notes, "—")}
                        {original && (
                          <div>
                            <Link
                              to={`/money?record=expense&id=${expenseId}#expense-refund-${original}`}
                            >
                              View original refund
                            </Link>
                          </div>
                        )}
                        {replacement && (
                          <div>
                            <Link
                              to={`/money?record=expense&id=${expenseId}#expense-refund-${scalar(replacement.id)}`}
                            >
                              View replacement refund
                            </Link>
                          </div>
                        )}
                        {!isVoided && (
                          <div>
                            <Link
                              to={expenseRefundReportUrl(
                                scalar(item.propertyId),
                                scalar(refund.receivedOn),
                              )}
                            >
                              View refund in Reports
                            </Link>
                          </div>
                        )}
                      </td>
                      {!item.voidedAt && (
                        <td data-label="Actions">
                          {!isVoided ? (
                            <CommandLinks
                              asButtons
                              collapsible={false}
                              keys={["finance.expense_refund.void"]}
                              target={expenseId}
                              child={refundId}
                            />
                          ) : !replacement && Number(item.netAmount) > 0 ? (
                            <Link
                              className="button-link"
                              to={`${workflowUrl("finance.expense_refund.create", expenseId)}&replacesRefundId=${refundId}`}
                            >
                              Record replacement refund
                            </Link>
                          ) : null}
                        </td>
                      )}
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </ResponsiveTable>
        </section>
      )}
      {showCorrectionHistory && (
        <section className="record-detail-section" aria-label="Correction history">
          <h3>Correction history</h3>
          {correctionChain.length > 1 ? (
            <ResponsiveTable
              label="Expense correction chain"
              stickyFirstColumn
              stackOnMobile
              className="receipt-allocation-scroll"
            >
              <table className="receipt-allocation-table">
                <caption className="ui-sr-only">Expense correction chain</caption>
                <thead>
                  <tr>
                    <th scope="col">Paid on</th>
                    <th scope="col">Amount</th>
                    <th scope="col">Status</th>
                    <th scope="col">Record</th>
                  </tr>
                </thead>
                <tbody>
                  {correctionChain.map((entry) => {
                    const entryId = scalar(entry.id);
                    const isCurrent = entryId === expenseId;
                    const isVoided = entry.lifecycleStatus === "voided";
                    return (
                      <tr key={entryId}>
                        <th scope="row">{formatDate(scalar(entry.paidOn))}</th>
                        <td data-label="Amount" className="ui-stacked-amount">
                          {formatUsd(scalar(entry.amount, "0.00"))}
                        </td>
                        <td data-label="Status">
                          <span className="record-pill">{isVoided ? "Voided" : "Active"}</span>
                          {isVoided && !!entry.voidReason && (
                            <div className="field-hint">{scalar(entry.voidReason)}</div>
                          )}
                        </td>
                        <td data-label="Record">
                          {isCurrent ? (
                            "Viewing"
                          ) : (
                            <Link to={`/money?record=expense&id=${entryId}`}>View expense</Link>
                          )}
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </ResponsiveTable>
          ) : (
            <p className="record-detail-note">
              Replaces{" "}
              <Link to={`/money?record=expense&id=${replacesExpenseId}`}>
                the original voided expense
              </Link>
              .
            </p>
          )}
          {(corrections.data ? corrections.hasNextPage : nextOffset !== undefined) && (
            <button
              type="button"
              disabled={corrections.isFetchingNextPage}
              onClick={() => void corrections.fetchNextPage()}
            >
              {corrections.isFetchNextPageError
                ? "Retry correction history"
                : "Load more corrections"}
            </button>
          )}
        </section>
      )}
      {scope.canWrite && !item.voidedAt && replacesExpenseId && (
        <ReplacementExpenseEvidence expense={item} />
      )}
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
      <MoneyFacts
        value={item}
        fields={["displayOrder", "expenseCount"]}
        labels={{ displayOrder: "List order", expenseCount: "Linked expenses" }}
      />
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
