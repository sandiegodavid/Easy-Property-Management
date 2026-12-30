import { DepositStatement } from "./deposit-statement";
import {
  DepositReceiptNsfAction,
  RefundDeliveryStatusControl,
  SettlementNoticeAndDisputePanel,
  DepositCarryovers,
} from "./deposit-fin013-panels";
import { DeductionEvidenceStatus, deductionsBlockApproval } from "./deduction-evidence";
import { useLocation } from "react-router-dom";
import { useQuery } from "@tanstack/react-query";
import { useEffect } from "react";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useCapability } from "../app/capabilities";
import { CommandLinks, workflowUrl } from "./command";
import { label } from "./fields";
import { formatUsd } from "../shared/presentation";
import { readResult } from "./reads";
export { MoneyFacts } from "./money-presentation";
import { cents, MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { CheckContext } from "./check-context";
import { depositSettlementState } from "./deposit-settlement-state";
import { DepositDetailContext, DepositSettlementBalance } from "./deposit-context";
import { OwnerReportDetailContext } from "./owner-report-context";
import { RentExpectationDetail } from "./rent-expectation-detail";
import { RentReceiptDetail } from "./rent-receipt-detail";
import { findExpenseReplacement } from "./expense-form-values";
import { ExpenseDetail, ExpenseCategoryDetail } from "./expense-detail";
import { EvidenceItem, evidenceStates } from "./evidence-item";
import { LateFeeReceiptActions } from "./late-fees";
import { moneyDetailFields, moneyChildFields } from "./money-detail-fields";

export type MoneyKind =
  | "expectation"
  | "receipt"
  | "late_fee_receipt"
  | "late_fee_assessment"
  | "expense"
  | "check"
  | "report"
  | "deposit"
  | "settlement"
  | "category";

const receiptLabels = {
  receiptLifecycleStatus: "Payment status",
  financiallyEffective: "Counts toward received rent",
};

export function moneyRecordUrl(kind: MoneyKind, id: string) {
  return `/money?record=${kind}&id=${encodeURIComponent(id)}`;
}

export async function loadMoneyRecord(
  kind: MoneyKind,
  id: string,
  signal?: AbortSignal,
): Promise<Record<string, unknown>> {
  switch (kind) {
    case "expectation":
      return record(
        readResult(
          await api.GET("/api/rent-expectations/{expectation_id}", {
            signal,
            params: { path: { expectation_id: id } },
          }),
        ),
      );
    case "receipt":
      return record(
        readResult(
          await api.GET("/api/rent-receipts/{receipt_id}", {
            signal,
            params: { path: { receipt_id: id } },
          }),
        ),
      );
    case "late_fee_receipt":
      return record(
        readResult(
          await api.GET("/api/late-fee-receipts/{receipt_id}", {
            signal,
            params: { path: { receipt_id: id } },
          }),
        ),
      );
    case "late_fee_assessment":
      return record(
        readResult(
          await api.GET("/api/late-fee-assessments/{assessment_id}", {
            signal,
            params: { path: { assessment_id: id } },
          }),
        ),
      );
    case "expense":
      return record(
        readResult(
          await api.GET("/api/expenses/{expense_id}", {
            signal,
            params: { path: { expense_id: id } },
          }),
        ),
      );
    case "check":
      return record(
        readResult(
          await api.GET("/api/prepaid-checks/{check_id}", {
            signal,
            params: { path: { check_id: id } },
          }),
        ),
      );
    case "report":
      return record(
        readResult(
          await api.GET("/api/owner-rent-reports/{report_id}", {
            signal,
            params: { path: { report_id: id } },
          }),
        ),
      );
    case "deposit":
      return record(
        readResult(
          await api.GET("/api/security-deposits/{account_id}", {
            signal,
            params: { path: { account_id: id } },
          }),
        ),
      );
    case "settlement":
      return record(
        readResult(
          await api.GET("/api/security-deposit-settlements/{settlement_id}", {
            signal,
            params: { path: { settlement_id: id } },
          }),
        ),
      );
    case "category": {
      const items = readResult(
        await api.GET("/api/expense-categories", {
          signal,
          params: { query: { includeArchived: true } },
        }),
      );
      const item = items.find((item) => item.id === id);
      if (!item) throw new Error("Expense category unavailable.");
      return record(item);
    }
  }
}

export function MoneyRecord({
  kind,
  id,
}: {
  kind: Exclude<MoneyKind, "late_fee_assessment">;
  id: string;
}) {
  const evidenceContext = new URLSearchParams(useLocation().search);
  const inspectionSourceKind = evidenceContext.get("sourceKind");
  const inspectionSourceId = evidenceContext.get("sourceId");
  const inspectionEvidence =
    inspectionSourceId &&
    ["inspection_observation", "inspection_comparison"].includes(inspectionSourceKind ?? "");
  const { scope } = useWorkspace();
  const canWritePortfolio = useCapability("portfolio.write");
  const canWriteFiles = useCapability("files.write");
  const canWrite = scope.workspaceCanWrite && canWritePortfolio;
  const canUpload = scope.workspaceCanWrite && canWriteFiles;
  const query = useQuery({
    queryKey: scope.key("money-record", kind, id),
    queryFn: ({ signal }) => loadMoneyRecord(kind, id, signal),
    refetchInterval: kind === "check" ? 60_000 : false,
  });
  if (!query.data || (query.error && kind !== "late_fee_receipt"))
    return (
      <>
        <ParentBackLink to={kind === "check" ? "/money?tab=checks" : "/money"}>
          {kind === "check" ? "← Back to Scheduled checks" : "← Back to Money"}
        </ParentBackLink>
        {query.error ? (
          <div role="alert">
            <p>{query.error.message}</p>
            {(kind === "settlement" || kind === "late_fee_receipt" || kind === "check") && (
              <button type="button" onClick={() => void query.refetch()}>
                {kind === "settlement"
                  ? "Retry settlement"
                  : kind === "check"
                    ? "Retry scheduled check"
                    : "Retry loading fee receipt"}
              </button>
            )}
          </div>
        ) : (
          <p role="status">Loading money record…</p>
        )}
      </>
    );
  const item = query.data,
    leaseId = scalar(item.leaseId),
    accountId = kind === "deposit" ? id : scalar(item.accountId);
  const rentActions =
    kind === "receipt"
      ? ["finance.rent_receipt.void"]
      : kind === "check"
        ? item.status === "scheduled"
          ? [
              ...(item.canDeposit === true ? ["finance.prepaid_check.deposit"] : []),
              "finance.prepaid_check.void",
            ]
          : item.status === "deposited"
            ? ["finance.prepaid_check.return"]
            : (item.status === "returned" || item.status === "voided") &&
                !item.replacedByPrepaidCheckId
              ? ["finance.prepaid_check.replace"]
              : []
        : [];
  return (
    <section
      aria-label="Money record"
      className={
        ["expectation", "receipt", "expense", "category", "report", "deposit"].includes(kind)
          ? "rent-detail"
          : undefined
      }
    >
      <ParentBackLink
        to={
          kind === "expectation" && leaseId
            ? `/money?tab=rent&leaseId=${leaseId}`
            : kind === "deposit"
              ? `/money?tab=deposits&leaseId=${leaseId}`
              : kind === "settlement" && accountId
                ? moneyRecordUrl("deposit", accountId)
                : kind === "check"
                  ? "/money?tab=checks"
                  : kind === "category"
                    ? "/money?tab=categories"
                    : "/money"
        }
      >
        ← Back to{" "}
        {kind === "expectation"
          ? "rent"
          : kind === "check"
            ? "Scheduled checks"
            : kind === "category"
              ? "Expense categories"
              : kind === "deposit"
                ? "deposits"
                : kind === "settlement"
                  ? "security deposit"
                  : "Money"}
      </ParentBackLink>
      <header className="record-detail-heading">
        <h2>
          {kind === "expectation"
            ? rentPeriodLabel({
                periodStartsOn: scalar(item.periodStartsOn),
                periodEndsOn: scalar(item.periodEndsOn),
              })
            : kind === "category"
              ? scalar(item.displayName, "Expense category")
              : kind === "expense"
                ? "Paid expense"
                : kind === "receipt"
                  ? "Rent payment"
                  : kind === "late_fee_receipt"
                    ? "Late-fee payment"
                    : ({
                        check: "Scheduled check",
                        report: "Owner report",
                        deposit: "Security deposit",
                        settlement: "Settlement",
                      }[kind] ?? label(kind))}
        </h2>
        {rentActions.length > 0 && (!item.voidedAt || kind === "check") && (
          <CommandLinks
            keys={rentActions}
            target={leaseId}
            child={id}
            title="Rent ledger actions"
            collapsible={false}
            asButtons
            labels={{
              "finance.prepaid_check.deposit":
                item.rentPaid === true && item.linkableReceipt
                  ? "Link existing receipt"
                  : "Deposit prepaid check",
              "finance.rent_receipt.void": "Void & replace payment",
            }}
          />
        )}
      </header>
      {kind === "expectation" ? (
        <RentExpectationDetail item={item} />
      ) : kind === "receipt" ? (
        <RentReceiptDetail item={item} />
      ) : kind === "expense" ? (
        <ExpenseDetail item={item} />
      ) : kind === "category" ? (
        <ExpenseCategoryDetail item={item} />
      ) : kind === "deposit" ? (
        <>
          <DepositDetailContext account={item} />
          <DepositCarryovers accountId={id} revision={Number(item.depositAccountRevision)} />
        </>
      ) : (
        <>
          {kind === "report" && <OwnerReportDetailContext report={item} />}
          {kind === "settlement" && <DepositSettlementBalance settlement={item} />}
          <MoneyFacts
            value={item}
            fields={moneyDetailFields[kind]}
            labels={{
              ownerDisplayNameSnapshot: "Owner",
              currentOwnerState: "Current owner status",
              reportedAtUtc: "Recorded",
              propertyTimezoneSnapshot: "Property time zone",
              ...receiptLabels,
              agreedAmount: "Agreed deposit",
              activeReceivedAmount: "Deposits received",
              activeRefundedAmount: "Deposits refunded",
            }}
          />
        </>
      )}
      {kind === "check" && <CheckContext check={item} showNextStep />}
      {(kind === "check" || kind === "settlement") && (
        <nav aria-label="Correction history">
          {(kind === "check"
            ? ["replacesPrepaidCheckId", "replacedByPrepaidCheckId"]
            : ["replacesSettlementId", "replacedBySettlementId"]
          ).map((key, index) =>
            item[key] ? (
              <Link key={key} to={moneyRecordUrl(kind, scalar(item[key]))}>
                {index === 0 ? "Previous" : "Replacement"}{" "}
                {kind === "check" ? "check" : "settlement"}
              </Link>
            ) : null,
          )}
        </nav>
      )}
      {kind === "expense" && !item.voidedAt && (canWrite || canUpload) && (
        <div className="lease-detail-actions">
          <CommandLinks
            keys={[
              "finance.expense.patch",
              ...(Number(item.netAmount) > 0 ? ["finance.expense_refund.create"] : []),
              ...(Number(item.activeRefundedAmount) > 0 ? [] : ["finance.expense.void"]),
            ]}
            target={id}
            asButtons
            collapsible={false}
            labels={{
              "finance.expense.patch": "Edit expense context",
              "finance.expense_refund.create": "Record refund",
              "finance.expense.void": "Void expense",
            }}
          />
          {canWrite && (
            <Link
              className="button-link"
              to={`/tasks?workflow=task.create&relatedEntityType=expense&relatedEntityId=${id}`}
            >
              Add task
            </Link>
          )}
          {canUpload && (
            <Link
              className="button-link"
              to={`${workflowUrl("file.upload")}&entityType=expense&entityId=${id}`}
            >
              Attach supporting evidence to this record
            </Link>
          )}
        </div>
      )}
      {kind === "expense" &&
        !!item.voidedAt &&
        (Boolean(findExpenseReplacement(item)) || canWrite || canUpload) && (
          <div className="lease-detail-actions">
            {findExpenseReplacement(item) ? (
              <Link
                className="button-link"
                to={moneyRecordUrl("expense", scalar(findExpenseReplacement(item)?.id))}
              >
                View replacement expense
              </Link>
            ) : canWrite ? (
              <Link
                className="button-link"
                to={`${workflowUrl("finance.expense.create")}&replacesExpenseId=${id}&propertyId=${scalar(item.propertyId)}`}
              >
                Record replacement expense
              </Link>
            ) : null}
            {canUpload && (
              <Link
                className="button-link"
                to={`${workflowUrl("file.upload")}&entityType=expense&entityId=${id}`}
              >
                Attach supporting evidence to this record
              </Link>
            )}
          </div>
        )}
      {kind === "receipt" && !!item.voidedAt && !item.replacementReceiptId && canWrite && (
        <div className="lease-detail-actions">
          <Link
            className="button-link"
            to={`${workflowUrl("finance.rent_receipt.create", leaseId)}&replacesReceiptId=${id}`}
          >
            Record replacement rent receipt
          </Link>
        </div>
      )}
      {kind === "late_fee_receipt" && !!item.pairedRentReceiptId && (
        <section className="record-detail-panel" aria-label="Combined payment">
          <h3>Combined payment</h3>
          <p>
            Rent {formatUsd(cents(scalar(item.pairedRentAmountMinor)))} · Late fees{" "}
            {formatUsd(cents(scalar(item.amountMinor)))}
            {item.pairedRentVoided ? " · Rent payment voided" : ""}
          </p>
          <Link to={moneyRecordUrl("receipt", scalar(item.pairedRentReceiptId))}>
            View rent receipt
          </Link>
        </section>
      )}
      {kind === "late_fee_receipt" && (
        <>
          {query.error && (
            <p role="alert">
              Couldn’t verify the current fee receipt.{" "}
              <button type="button" onClick={() => void query.refetch()}>
                Retry loading fee receipt
              </button>
            </p>
          )}
          <LateFeeReceiptActions
            receipt={item}
            canVerify={query.isSuccess}
            onMutated={() => {
              void query.refetch();
              void scope.client.invalidateQueries({
                queryKey: scope.key("portfolio-late-fee-assessments"),
              });
              void scope.client.invalidateQueries({
                queryKey: scope.key("late-fee-assessment-detail"),
              });
              void scope.client.invalidateQueries({
                queryKey: scope.key("expectation-late-fee-assessments"),
              });
              if (leaseId) {
                void scope.client.invalidateQueries({
                  queryKey: scope.key("lease-late-fee-assessments", leaseId),
                });
                void scope.client.invalidateQueries({
                  queryKey: scope.key("lease-late-fee-policies", leaseId),
                });
              }
            }}
          />
        </>
      )}
      {kind === "category" && (
        <CommandLinks
          asButtons
          collapsible={false}
          keys={
            item.archivedAt
              ? ["finance.expense_category.restore"]
              : ["finance.expense_category.patch", "finance.expense_category.archive"]
          }
          target={id}
        />
      )}
      {kind === "report" && (
        <div className="lease-detail-actions">
          {item.status === "pending" && (
            <CommandLinks
              asButtons
              collapsible={false}
              keys={[
                "owner_rent_report.patch",
                "owner_rent_report.verify",
                "owner_rent_report.reject",
              ]}
              target={id}
            />
          )}
          {item.status !== "pending" && (
            <Link
              className="button-link"
              to={`${workflowUrl("owner_rent_report.create")}&replacesReportId=${id}&leaseId=${leaseId}`}
            >
              Record correction report
            </Link>
          )}
          {!!item.verifiedReceiptId && (
            <Link
              className="button-link"
              to={moneyRecordUrl("receipt", scalar(item.verifiedReceiptId))}
            >
              Verified Finance receipt
            </Link>
          )}
          <Link
            className="button-link"
            to={`${workflowUrl("file.upload")}&entityType=owner_rent_report&entityId=${id}`}
          >
            Attach supporting evidence to this record
          </Link>
        </div>
      )}
      {kind === "report" && (
        <>
          <p>
            A retained Owner claim is not income. Only the active Finance receipt counts; voiding it
            leaves this verification history financially ineffective.
          </p>
          {(["priorReportId", "replacementReportId"] as const).map(
            (key) =>
              item[key] && (
                <p key={key}>
                  {key === "priorReportId" ? "Prior report" : "Replacement report"}:{" "}
                  <Link to={moneyRecordUrl("report", scalar(item[key]))}>
                    Review report history
                  </Link>
                </p>
              ),
          )}
          {item.replacementReceiptId && (
            <Link to={moneyRecordUrl("receipt", scalar(item.replacementReceiptId))}>
              Replacement Finance receipt
            </Link>
          )}
        </>
      )}
      {kind === "deposit" && (
        <DepositHistory
          id={id}
          revision={Number(item.depositAccountRevision ?? 0)}
          settlements={item.settlementHistory}
          currentSettlementId={scalar(item.settlementId)}
        />
      )}
      {kind === "settlement" && <SettlementActions settlement={item} accountId={accountId} />}
      {kind === "settlement" && (
        <SettlementNoticeAndDisputePanel accountId={accountId} settlement={item} />
      )}
      {kind === "settlement" && <DepositStatement key={id} settlement={item} />}
      {[
        "allocations",
        "receiptAllocations",
        "refunds",
        "deductions",
        "credits",
        "correctionChain",
      ].map(
        (name) =>
          !(kind === "receipt" && name === "allocations") &&
          !(kind === "expense" && (name === "refunds" || name === "correctionChain")) &&
          Array.isArray(item[name]) && (
            <section
              key={name}
              id={
                kind === "settlement" && name === "deductions" ? "settlement-deductions" : undefined
              }
              aria-label={label(name)}
            >
              <div className="record-title-line">
                <h3>{label(name)}</h3>
                {kind === "settlement" &&
                  item.status === "draft" &&
                  (name === "deductions" || name === "credits") &&
                  (inspectionEvidence && name === "deductions" ? (
                    <Link
                      className="button-link"
                      to={`${workflowUrl("finance.deposit_deduction.create", accountId, id)}&${new URLSearchParams({ sourceKind: inspectionSourceKind!, sourceId: inspectionSourceId })}`}
                    >
                      Add deduction
                    </Link>
                  ) : (
                    <CommandLinks
                      keys={[
                        name === "deductions"
                          ? "finance.deposit_deduction.create"
                          : "finance.deposit_credit.create",
                      ]}
                      target={accountId}
                      child={id}
                      asButtons
                      collapsible={false}
                    />
                  ))}
              </div>
              {(item[name] as unknown[]).map((entry) => {
                const child = record(entry),
                  childId = scalar(child.id ?? child.receiptId ?? child.allocationId);
                return (
                  <article
                    key={childId}
                    id={name === "deductions" ? `deduction-${childId}` : undefined}
                  >
                    {name === "deductions" && <h4>{scalar(child.description)}</h4>}
                    <MoneyFacts
                      value={child}
                      fields={moneyChildFields[name]}
                      labels={{
                        amountMinor: name === "refunds" ? "Refund amount" : "Amount applied",
                        ...receiptLabels,
                      }}
                    />
                    {name === "credits" && child.calculatorPrincipal != null && (
                      <details>
                        <summary>Interest calculation</summary>
                        <MoneyFacts
                          value={{
                            ...child,
                            annualRate: `${Number(child.annualRateBasisPoints) / 100}%`,
                          }}
                          fields={[
                            "calculatorPrincipal",
                            "annualRate",
                            "startsOn",
                            "endsOn",
                            "dayCount",
                            "calculatedAmount",
                            "overrideReason",
                          ]}
                          labels={{
                            calculatorPrincipal: "Principal",
                            annualRate: "Annual interest rate",
                            dayCount: "Days of interest",
                            calculatedAmount: "Calculated interest",
                          }}
                        />
                      </details>
                    )}
                    {(!!child.expectationId || !!child.receiptId) && (
                      <div className="money-record-links">
                        {!!child.expectationId && (
                          <Link to={moneyRecordUrl("expectation", scalar(child.expectationId))}>
                            Allocated expectation
                          </Link>
                        )}
                        {!!child.expectationId && !!child.receiptId && " "}
                        {!!child.receiptId && (
                          <Link
                            to={moneyRecordUrl(
                              kind === "late_fee_receipt" ? "late_fee_receipt" : "receipt",
                              scalar(child.receiptId),
                            )}
                          >
                            Recorded receipt for this allocation
                          </Link>
                        )}
                      </div>
                    )}
                    {kind === "settlement" &&
                      item.status === "draft" &&
                      name === "deductions" &&
                      inspectionEvidence && (
                        <Link
                          className="button-link"
                          to={`${workflowUrl("finance.deposit_deduction_source.add", accountId, childId)}&${new URLSearchParams({ sourceKind: inspectionSourceKind!, sourceId: inspectionSourceId })}`}
                        >
                          Review selected inspection evidence
                        </Link>
                      )}
                    {kind === "settlement" &&
                      item.status === "draft" &&
                      (name === "deductions" || name === "credits") && (
                        <CommandLinks
                          asButtons
                          collapsible={false}
                          keys={
                            name === "deductions"
                              ? [
                                  "finance.deposit_deduction.update",
                                  "finance.deposit_deduction.delete",
                                  "finance.deposit_deduction_source.add",
                                ]
                              : ["finance.deposit_credit.update", "finance.deposit_credit.delete"]
                          }
                          target={accountId}
                          child={childId}
                        />
                      )}
                    {kind === "settlement" &&
                      name === "refunds" &&
                      !child.voidedAt &&
                      (item.refundVoidBlockedBySettlementId ? (
                        <p>
                          To correct this refund, start by voiding its completed settlement.{" "}
                          {item.refundVoidBlockedBySettlementId !== id && (
                            <Link
                              to={moneyRecordUrl(
                                "settlement",
                                scalar(item.refundVoidBlockedBySettlementId),
                              )}
                            >
                              Review completed settlement
                            </Link>
                          )}
                        </p>
                      ) : child.authorizedBySettlementId !== id ? (
                        <Link
                          to={moneyRecordUrl("settlement", scalar(child.authorizedBySettlementId))}
                        >
                          View settlement that authorized this refund
                        </Link>
                      ) : item.status === "completed" ? (
                        <p>
                          To correct this refund, start by voiding its completed settlement under
                          Settlement corrections.
                        </p>
                      ) : (
                        <CommandLinks
                          asButtons
                          collapsible={false}
                          keys={["finance.deposit_refund.void"]}
                          target={accountId}
                          child={childId}
                        />
                      ))}
                    {kind === "settlement" && name === "refunds" && !child.voidedAt && (
                      <RefundDeliveryStatusControl accountId={accountId} refund={child} />
                    )}
                    {kind === "settlement" &&
                      name === "refunds" &&
                      !!child.voidedAt &&
                      depositSettlementState(item).action === "finance.deposit_refund.create" &&
                      !child.replacedByRefundId && (
                        <Link
                          to={`${workflowUrl("finance.deposit_refund.create", accountId, id)}&replacesRefundId=${childId}`}
                        >
                          Record replacement deposit refund
                        </Link>
                      )}
                    {name === "deductions" && (
                      <>
                        {item.status === "draft" && <DeductionEvidenceStatus deduction={child} />}
                        <MoneyEvidence
                          value={child.evidence}
                          archiveContext={
                            item.status === "draft" ? { accountId, settlementId: id } : undefined
                          }
                        />
                        {Array.isArray(child.evidence) &&
                          child.evidence.some((entry) => !!record(entry).archivedAt) && (
                            <details>
                              <summary>Archived deduction evidence history</summary>
                              <MoneyEvidence value={child.evidence} history />
                            </details>
                          )}
                        {item.status === "draft" && (
                          <Link
                            to={`${workflowUrl("file.upload")}&entityType=security_deposit_deduction&entityId=${childId}&accountId=${accountId}`}
                          >
                            Attach deduction evidence
                          </Link>
                        )}
                        {Array.isArray(child.sources) &&
                          child.sources.map((source) => {
                            const fact = record(source);
                            return (
                              <article key={scalar(fact.id)}>
                                <MoneyFacts
                                  value={fact}
                                  fields={[
                                    "sourceKind",
                                    "sourceSummary",
                                    "outstandingAmount",
                                    "historicalConfirmed",
                                    "historicalReason",
                                  ]}
                                />
                                {typeof fact.sourceHref === "string" && (
                                  <Link to={fact.sourceHref}>View evidence record</Link>
                                )}
                                {item.status === "draft" && (
                                  <CommandLinks
                                    asButtons
                                    collapsible={false}
                                    keys={["finance.deposit_deduction_source.delete"]}
                                    target={accountId}
                                    child={scalar(fact.id)}
                                  />
                                )}
                              </article>
                            );
                          })}
                      </>
                    )}
                  </article>
                );
              })}
            </section>
          ),
      )}
      <MoneyEvidence
        value={item.activeEvidence ?? item.files ?? item.evidence}
        allowArchive={kind === "expense" || kind === "report"}
        archiveContext={
          kind === "settlement" && item.status === "draft"
            ? { accountId, settlementId: id }
            : undefined
        }
      />
      {(Array.isArray(item.archivedEvidence) || Array.isArray(item.files)) && (
        <details>
          <summary>Archived evidence history</summary>
          <MoneyEvidence value={item.archivedEvidence ?? item.files} history />
        </details>
      )}
    </section>
  );
}
export function MoneyEvidence({
  value,
  history = false,
  allowArchive = false,
  archiveContext,
}: {
  value: unknown;
  history?: boolean;
  allowArchive?: boolean;
  archiveContext?: { accountId: string; settlementId: string };
}) {
  if (!Array.isArray(value)) return null;
  return (
    <section aria-label="Supporting evidence">
      <h3>Supporting evidence</h3>
      {value
        .filter((entry) => !!(record(entry).archivedAt ?? record(entry).archived_at) === history)
        .map((value) => {
          const item = record(value),
            fileId = scalar(item.fileId ?? item.file_id ?? item.id);
          const { storageState, integrityState, isAvailable } = evidenceStates(item);
          const canDownload = isAvailable && !history;
          return (
            <EvidenceItem
              key={scalar(item.linkId ?? item.id ?? fileId)}
              name={scalar(item.originalName ?? item.original_name, "Supporting evidence")}
              state={storageState}
              integrityState={integrityState}
              archivedAssociation={history}
            >
              {history && (
                <p className="evidence-item-note">
                  Archived association:{" "}
                  {scalar(item.archiveReason ?? item.archive_reason, "Retained history")}
                </p>
              )}
              {!history && !isAvailable && (
                <p className="evidence-item-note">
                  Content availability must be verified before opening.
                </p>
              )}
              {canDownload && <FileDownload fileId={fileId}>Download evidence</FileDownload>}{" "}
              <Link to={`/money?file=${fileId}`}>Evidence metadata and history</Link>
              {allowArchive && !history && (
                <Link
                  to={`/money?workflow=file.link.archive&target=${scalar(item.linkId ?? item.id)}${item.entity_type === "owner_rent_report" ? "&reportEvidence=true" : ""}`}
                >
                  Archive evidence association
                </Link>
              )}
              {archiveContext && !history && (
                <Link
                  to={`/money?workflow=file.link.archive&target=${scalar(item.linkId)}&accountId=${archiveContext.accountId}&settlementId=${archiveContext.settlementId}`}
                >
                  Archive deposit evidence association
                </Link>
              )}
            </EvidenceItem>
          );
        })}
    </section>
  );
}
function SettlementActions({
  settlement,
  accountId,
}: {
  settlement: Record<string, unknown>;
  accountId: string;
}) {
  const { scope } = useWorkspace();
  const id = scalar(settlement.id);
  const { action, remaining, unsettled } = depositSettlementState(settlement);
  const approvalBlocked = settlement.status === "draft" && deductionsBlockApproval(settlement);
  const voided = settlement.status === "voided";
  const checkReplacement = voided && !settlement.replacedBySettlementId && scope.canWrite;
  const account = useQuery({
    queryKey: scope.key("money-record", "deposit", accountId),
    enabled: checkReplacement,
    retry: false,
    queryFn: ({ signal }) => loadMoneyRecord("deposit", accountId, signal),
  });
  if (!scope.canWrite) return null;
  return (
    <section className="record-detail-panel" aria-label="Settlement actions">
      <h3>Next step</h3>
      {settlement.status === "draft" && (
        <>
          <p>
            {approvalBlocked
              ? "Review the items under Before approval. Edit the settlement to resolve timing or totals, or open the affected deduction to review its evidence."
              : "Add any remaining deductions or credits, then approve when the proposed refund and its supporting records are ready."}
          </p>
          <CommandLinks
            asButtons
            collapsible={false}
            target={accountId}
            child={id}
            keys={
              approvalBlocked
                ? ["finance.deposit_settlement.patch"]
                : ["finance.deposit_settlement.patch", "finance.deposit_settlement.approve"]
            }
          />
        </>
      )}
      {action && (
        <>
          <p>
            {action === "finance.deposit_refund.create"
              ? "After sending a refund, record the actual amount and date here. If you refund in installments, record each payment separately."
              : settlement.refundDue === "0.00"
                ? "No refund is due. Complete the settlement to close it."
                : "The recorded refunds match the approved amount. Complete the settlement to close it."}
          </p>
          <CommandLinks
            asButtons
            collapsible={false}
            target={accountId}
            child={id}
            keys={[action]}
          />
        </>
      )}
      {settlement.status === "completed" && unsettled === 0n && (
        <p>This settlement is closed. Open Preview deposit statement to review or print it.</p>
      )}
      {settlement.status === "approved" &&
        !action &&
        (remaining === undefined || unsettled === undefined) && (
          <p role="alert">
            Settlement payment readiness is unavailable. Reload the settlement to check its current
            balance.
          </p>
        )}
      {settlement.status === "approved" && remaining !== undefined && remaining < 0n && (
        <p>
          Recorded refunds exceed the approved refund. Review the refund records before completing
          this settlement.
        </p>
      )}
      {!voided && (
        <CommandLinks
          asButtons
          target={accountId}
          child={id}
          title="Settlement corrections"
          keys={["finance.deposit_settlement.void"]}
        />
      )}
      {checkReplacement && account.isPending && (
        <p role="status">Checking replacement availability…</p>
      )}
      {checkReplacement && account.isError && (
        <div role="alert">
          <p>Replacement availability could not be checked.</p>
          <button type="button" onClick={() => void account.refetch()}>
            Retry security deposit
          </button>
        </div>
      )}
      {checkReplacement &&
        account.isSuccess &&
        (account.data.settlementId ? (
          <Link to={moneyRecordUrl("settlement", scalar(account.data.settlementId))}>
            View current settlement
          </Link>
        ) : (
          <Link
            className="button-link"
            to={`${workflowUrl("finance.deposit_settlement.create", accountId)}&replacesSettlementId=${id}`}
          >
            Prepare replacement settlement
          </Link>
        ))}
    </section>
  );
}

function DepositHistory({
  id,
  revision,
  settlements,
  currentSettlementId,
}: {
  id: string;
  revision: number;
  settlements: unknown;
  currentSettlementId: string;
}) {
  const { hash } = useLocation();
  const { scope } = useWorkspace();
  const receipts = useQuery({
    queryKey: scope.key("deposit-receipt-history", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits/{account_id}/receipts", {
          signal,
          params: { path: { account_id: id } },
        }),
      ),
  });
  const refunds = useQuery({
    queryKey: scope.key("deposit-refund-history", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits/{account_id}/refunds", {
          signal,
          params: { path: { account_id: id } },
        }),
      ),
  });
  useEffect(() => {
    if (!hash.startsWith("#deposit-payment-")) return;
    document.getElementById(hash.slice(1))?.focus();
  }, [hash, receipts.data, refunds.data]);
  const payments = [
    ...(receipts.data ?? []).map((receipt) => ({
      kind: "receipt" as const,
      date: receipt.receivedOn,
      person: receipt.receivedFromName,
      replacement: receipt.replacedByReceiptId,
      ...receipt,
    })),
    ...(refunds.data ?? []).map((refund) => ({
      kind: "refund" as const,
      date: refund.paidOn,
      person: refund.recipientName,
      replacement: refund.replacedByRefundId,
      ...refund,
    })),
  ].sort((left, right) => right.date.localeCompare(left.date) || left.id.localeCompare(right.id));
  const renderPayment = (payment: (typeof payments)[number]) => (
    <article
      key={payment.id}
      className="record-detail-panel"
      id={`deposit-payment-${payment.id}`}
      tabIndex={-1}
    >
      <h4>
        {payment.kind === "receipt" ? "Deposit received" : "Refund paid"}
        {payment.kind === "receipt" && payment.reversalKind === "nsf_return" && (
          <>
            {" "}
            <span className="record-pill">Returned (NSF)</span>
          </>
        )}
      </h4>
      <MoneyFacts
        value={{
          ...payment,
          status:
            payment.kind === "receipt" && payment.reversalKind === "nsf_return"
              ? "Returned (NSF)"
              : payment.voidedAt
                ? "voided"
                : "recorded",
        }}
        fields={
          payment.kind === "receipt" && payment.returnedOn
            ? ["date", "amount", "person", "maskedReference", "status", "returnedOn", "voidReason"]
            : ["date", "amount", "person", "maskedReference", "status", "voidReason"]
        }
        labels={{
          person: payment.kind === "receipt" ? "Paid by" : "Refunded to",
          maskedReference: "Reference",
          returnedOn: "Bank return date",
        }}
      />
      {payment.kind === "receipt" && payment.capturedBySettlementId && (
        <p>
          This receipt is included in the settlement. Void the settlement before correcting the
          receipt.{" "}
          <Link to={moneyRecordUrl("settlement", payment.capturedBySettlementId)}>
            Review settlement correction
          </Link>
        </p>
      )}
      {payment.kind === "receipt" &&
        !payment.capturedBySettlementId &&
        payment.lifecycleStatus === "active" && (
          <>
            <CommandLinks
              asButtons
              collapsible={false}
              keys={["finance.deposit_receipt.void"]}
              target={id}
              child={payment.id}
            />
            <DepositReceiptNsfAction
              accountId={id}
              receiptId={payment.id}
              revision={revision}
              defaultDate={payment.receivedOn}
            />
          </>
        )}
      {payment.kind === "receipt" && payment.voidedAt && !payment.replacement && (
        <Link
          to={`${workflowUrl("finance.deposit_receipt.create", id)}&replacesReceiptId=${payment.id}`}
        >
          Record replacement deposit receipt
        </Link>
      )}
      {payment.kind === "refund" && (
        <Link to={moneyRecordUrl("settlement", payment.authorizedBySettlementId)}>
          View settlement for this refund
        </Link>
      )}
      {payment.replacement && (
        <Link to={`${moneyRecordUrl("deposit", id)}#deposit-payment-${payment.replacement}`}>
          View replacement payment
        </Link>
      )}
      {(payment.kind === "receipt" ? payment.replacesReceiptId : payment.replacesRefundId) && (
        <Link
          to={`${moneyRecordUrl("deposit", id)}#deposit-payment-${payment.kind === "receipt" ? payment.replacesReceiptId : payment.replacesRefundId}`}
        >
          View original payment
        </Link>
      )}
    </article>
  );
  const current = payments.filter((payment) => !payment.voidedAt);
  const voided = payments.filter((payment) => !!payment.voidedAt);
  return (
    <section className="record-detail-panel" aria-label="Deposit activity">
      <h3>Deposit activity</h3>
      {receipts.error && (
        <p role="alert">
          Deposit receipt history unavailable: {receipts.error.message}{" "}
          <button type="button" onClick={() => void receipts.refetch()}>
            Retry receipt history
          </button>
        </p>
      )}
      {refunds.error && (
        <p role="alert">
          Deposit refund history unavailable: {refunds.error.message}{" "}
          <button type="button" onClick={() => void refunds.refetch()}>
            Retry refund history
          </button>
        </p>
      )}
      {(receipts.isPending || refunds.isPending) && <p role="status">Loading deposit activity…</p>}
      {(receipts.error || refunds.error) && <p>The deposit timeline below may be incomplete.</p>}
      {receipts.isSuccess && refunds.isSuccess && current.length === 0 && (
        <p>No current deposit receipts or refunds.</p>
      )}
      <DepositTimeline
        accountId={id}
        settlements={settlements}
        currentSettlementId={currentSettlementId}
        payments={payments}
      />
      {current.map(renderPayment)}
      {voided.length > 0 && (
        <details
          open={voided.some((payment) => hash === `#deposit-payment-${payment.id}`) || undefined}
        >
          <summary>Voided payment history ({voided.length})</summary>
          {voided.map(renderPayment)}
        </details>
      )}
    </section>
  );
}

function DepositTimeline({
  accountId,
  settlements,
  currentSettlementId,
  payments,
}: {
  accountId: string;
  settlements: unknown;
  currentSettlementId: string;
  payments: {
    id: string;
    kind: "receipt" | "refund";
    date: string;
    voidedAt?: string | null;
    voidReason?: string | null;
  }[];
}) {
  const events = [
    ...payments.flatMap((payment) => {
      const url = `${moneyRecordUrl("deposit", accountId)}#deposit-payment-${payment.id}`;
      const recorded = payment.kind === "receipt" ? "Deposit received" : "Refund recorded";
      return [
        { key: payment.id, date: payment.date, label: recorded, url, reason: null },
        ...(payment.voidedAt
          ? [
              {
                key: `${payment.id}-voided`,
                date: payment.voidedAt,
                label: payment.kind === "receipt" ? "Receipt voided" : "Refund voided",
                url,
                reason: payment.voidReason,
              },
            ]
          : []),
      ];
    }),
    ...(Array.isArray(settlements)
      ? settlements.map(record).flatMap((item) => {
          const id = scalar(item.id),
            url = moneyRecordUrl("settlement", id);
          return [
            ["createdAt", "Settlement prepared"],
            ["approvedAt", "Settlement approved"],
            ["completedAt", "Settlement completed"],
            ["voidedAt", "Settlement voided"],
          ]
            .filter(([field]) => item[field])
            .map(([field, event]) => ({
              key: `${id}-${field}`,
              date: scalar(item[field]),
              url,
              label: id === currentSettlementId ? `${event} · Current settlement` : event,
              reason: field === "voidedAt" ? scalar(item.reason) : null,
            }));
        })
      : []),
  ].sort((left, right) => right.date.localeCompare(left.date) || right.key.localeCompare(left.key));
  return events.length ? (
    <details>
      <summary>Deposit timeline</summary>
      <ol>
        {events.map((event) => (
          <li key={event.key}>
            <Link to={event.url}>{event.label}</Link>
            <MoneyFacts value={event} fields={["date", "reason"]} />
          </li>
        ))}
      </ol>
    </details>
  ) : null;
}

import { FileDownload } from "../shared/file-download";
