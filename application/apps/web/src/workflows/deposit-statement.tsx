import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../app/workspace-gate";
import { partyNames } from "../shared/party-names";
import { record, scalar } from "@epm/contracts/workflows";
import { formatDate } from "../shared/presentation";
import { formatScheduledTime } from "../shared/home-time";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { label } from "./fields";
import { depositDraftTotals, depositSettlementState } from "./deposit-settlement-state";
import { cents, MoneyFacts } from "./money-presentation";

export function DepositStatement({ settlement }: { settlement: Record<string, unknown> }) {
  const [selected, setSelected] = useState<string[]>([]);
  const [open, setOpen] = useState(false);
  const { scope } = useWorkspace();
  const ids = Array.isArray(settlement.leasePartyIds)
    ? settlement.leasePartyIds.filter((id): id is string => typeof id === "string")
    : [];
  const names = useQuery({
    queryKey: scope.key("deposit-statement-parties", ids.join(",")),
    enabled: open && ids.length > 0,
    queryFn: ({ signal }) => partyNames(ids, signal),
  });
  const parties = ids
    .map((id) => names.data?.get(id))
    .filter(Boolean)
    .join(", ");
  const refunds = (Array.isArray(settlement.refunds) ? settlement.refunds.map(record) : []).filter(
    (item) => !item.voidedAt,
  );
  const lines = (key: string) =>
    Array.isArray(settlement[key]) ? settlement[key].map(record) : [];
  const draft = settlement.status === "draft";
  const deductions = lines("deductions");
  const evidenceFor = (deduction: Record<string, unknown>) => [
    ...(Array.isArray(deduction.sources)
      ? deduction.sources.map(record).map((source) => ({
          id: scalar(source.id),
          name: scalar(source.sourceSummary),
        }))
      : []),
    ...(Array.isArray(deduction.evidence)
      ? deduction.evidence
          .map(record)
          .filter((file) => !file.archivedAt)
          .map((file) => ({
            id: scalar(file.linkId),
            name: file.available
              ? scalar(file.originalName)
              : `${scalar(file.originalName)} (file unavailable)`,
          }))
      : []),
  ];
  const evidence = deductions.flatMap((deduction) =>
    evidenceFor(deduction).map((item) => ({ ...item, deduction: scalar(deduction.description) })),
  );
  const { remaining, refunded } = depositSettlementState(settlement);
  const draftTotals = draft ? depositDraftTotals(settlement) : undefined;
  const balance =
    draftTotals?.proposed !== undefined && refunded !== undefined
      ? draftTotals.proposed - refunded
      : remaining;
  const leaseEnd = leaseLastCoveredOn(scalar(settlement.leaseEndsOn) || null);
  const versionDate = scalar(settlement.approvedAt || settlement.updatedAt);
  const activityAsOf = scalar(settlement.accountActivityAsOf);
  const zone = scalar(settlement.propertyTimeZone) || undefined;
  const outsideApproval = lines("receiptsOutsideApproval");
  return (
    <details
      className="record-detail-panel"
      onToggle={(event) => setOpen(event.currentTarget.open)}
    >
      <summary>Preview deposit statement</summary>
      {evidence.length > 0 && (
        <fieldset>
          <legend>Evidence references to include</legend>
          {evidence.map((item) => (
            <label key={item.id}>
              <input
                type="checkbox"
                checked={selected.includes(item.id)}
                onChange={(event) =>
                  setSelected((current) =>
                    event.target.checked
                      ? [...current, item.id]
                      : current.filter((id) => id !== item.id),
                  )
                }
              />
              {item.name} · {item.deduction}
            </label>
          ))}
        </fieldset>
      )}
      <section className="deposit-print-sheet" aria-label="Deposit statement preview">
        <h3>Security deposit statement</h3>
        <p>{[settlement.propertyName, settlement.rentalName].filter(Boolean).join(" · ")}</p>
        <p>
          {label(scalar(settlement.status))} settlement
          {settlement.replacesSettlementId ? " · Replacement" : ""}
          {settlement.replacedBySettlementId ? " · Superseded by a replacement" : ""}
        </p>
        <dl className="ui-facts">
          <div>
            <dt>Settlement reference</dt>
            <dd>DS-{scalar(settlement.id).replaceAll("-", "").slice(0, 12).toUpperCase()}</dd>
          </div>
          <div>
            <dt>Lease parties</dt>
            <dd>
              {parties || (ids.length && names.isPending ? "Loading names…" : "Names unavailable")}
            </dd>
          </div>
          <div>
            <dt>Lease dates</dt>
            <dd>
              {formatDate(scalar(settlement.leaseStartsOn))} –{" "}
              {leaseEnd ? formatDate(leaseEnd) : "Month-to-month"}
            </dd>
          </div>
          <div>
            <dt>Move-out date</dt>
            <dd>
              {settlement.actualMoveOutOn
                ? formatDate(scalar(settlement.actualMoveOutOn))
                : "Not recorded"}
            </dd>
          </div>
          <div>
            <dt>{settlement.approvedAt ? "Version approved" : "Version last updated"}</dt>
            <dd>
              <time dateTime={versionDate}>{formatScheduledTime(versionDate, zone)}</time>
            </dd>
          </div>
          <div>
            <dt>Settlement deadline</dt>
            <dd>{formatDate(scalar(settlement.settlementDueOn))}</dd>
          </div>
          {!!settlement.forwardingAddress && (
            <div>
              <dt>Forwarding address</dt>
              <dd>{scalar(settlement.forwardingAddress)}</dd>
            </div>
          )}
          {!!settlement.noticeSentOn && (
            <div>
              <dt>Notice sent</dt>
              <dd>
                {formatDate(scalar(settlement.noticeSentOn))}
                {settlement.noticeDeliveryMethod
                  ? ` · ${label(scalar(settlement.noticeDeliveryMethod).replaceAll("_", " "))}`
                  : ""}
                {settlement.noticeReference ? ` · ${scalar(settlement.noticeReference)}` : ""}
              </dd>
            </div>
          )}
        </dl>
        <h4>
          {draft
            ? "Draft calculation"
            : settlement.approvedAt
              ? "Calculation recorded at approval"
              : "Voided before approval"}
        </h4>
        <MoneyFacts
          value={{
            ...settlement,
            proposed:
              draftTotals?.proposedRefund === undefined
                ? undefined
                : cents(draftTotals.proposedRefund),
            tenantOwesDisplay:
              draft && (draftTotals?.tenantOwes ?? 0n) > 0n
                ? cents(draftTotals!.tenantOwes!)
                : !draft && scalar(settlement.tenantOwes) && settlement.tenantOwes !== "0.00"
                  ? scalar(settlement.tenantOwes)
                  : undefined,
          }}
          fields={
            draft
              ? ["proposedReceiptTotal", "proposed", "tenantOwesDisplay"]
              : ["receiptTotal", "creditTotal", "deductionTotal", "refundDue", "tenantOwesDisplay"]
          }
          labels={{
            proposedReceiptTotal: "Deposit received",
            proposed: "Proposed refund",
            receiptTotal: "Deposit received",
            refundDue: "Approved refund",
            tenantOwesDisplay: "Balance owed by tenant",
          }}
        />
        {lines("includedReceipts").length > 0 && (
          <>
            <h4>
              {draft
                ? "Deposit receipts in this proposal"
                : "Deposit receipts captured at approval"}
            </h4>
            {lines("includedReceipts").map((receipt) => (
              <MoneyFacts
                key={scalar(receipt.id)}
                value={receipt}
                fields={["receivedOn", "payer", "amount"]}
              />
            ))}
          </>
        )}
        {[
          ["credits", "Credits"],
          ["deductions", "Deductions"],
        ].map(([key, heading]) => {
          const entries = lines(key).filter((item) => !item.voidedAt);
          if (!entries.length) return null;
          return (
            <section key={key}>
              <h4>{heading}</h4>
              {entries.map((item) => {
                const references =
                  key === "deductions"
                    ? evidenceFor(item).filter(({ id }) => selected.includes(id))
                    : [];
                return (
                  <div key={scalar(item.id)}>
                    <MoneyFacts value={item} fields={["description", "amount"]} />
                    {references.length > 0 && (
                      <>
                        <p>Evidence references for {scalar(item.description)}</p>
                        <ul>
                          {references.map(({ id, name }) => (
                            <li key={id}>{name}</li>
                          ))}
                        </ul>
                      </>
                    )}
                  </div>
                );
              })}
            </section>
          );
        })}
        <section aria-label="Security deposit activity">
          <h4>Security deposit activity</h4>
          {activityAsOf && (
            <p>
              As of <time dateTime={activityAsOf}>{formatScheduledTime(activityAsOf, zone)}</time>
            </p>
          )}
          {balance !== undefined && settlement.status !== "voided" && (
            <MoneyFacts
              value={{ balance: cents(draft || balance >= 0n ? balance : -balance) }}
              fields={["balance"]}
              labels={{
                balance: draft
                  ? "Proposed balance after recorded refunds"
                  : balance >= 0n
                    ? "Refund still due"
                    : "Refunded over approval",
              }}
            />
          )}
          <h5>Recorded refunds for this security deposit</h5>
          {refunds.length === 0 && <p>No refunds recorded.</p>}
          {refunds.map((refund) => (
            <div key={scalar(refund.id)}>
              <MoneyFacts
                value={refund}
                fields={["paidOn", "amount", "recipientName"]}
                labels={{ recipientName: "Refunded to" }}
              />
              {refund.authorizedBySettlementId === settlement.id ? (
                <p>Authorized by this settlement</p>
              ) : (
                <p>
                  Authorized by{" "}
                  <Link
                    to={`/money?record=settlement&id=${scalar(refund.authorizedBySettlementId)}`}
                  >
                    another settlement
                  </Link>
                </p>
              )}
            </div>
          ))}
          {outsideApproval.length > 0 && (
            <section aria-label="Receipts outside this approval">
              <h4>Receipts outside this approval</h4>
              <p>These recorded receipts are separate from the approved refund calculation.</p>
              <MoneyFacts
                value={{ receiptsOutsideApprovalTotal: settlement.unsettledReceiptAmount }}
                fields={["receiptsOutsideApprovalTotal"]}
                labels={{ receiptsOutsideApprovalTotal: "Total outside this approval" }}
              />
              {outsideApproval.map((receipt) => (
                <MoneyFacts
                  key={scalar(receipt.id)}
                  value={receipt}
                  fields={["receivedOn", "payer", "amount"]}
                />
              ))}
            </section>
          )}
        </section>
      </section>
      <button
        type="button"
        disabled={ids.length > 0 && names.isPending}
        onClick={() => window.print()}
      >
        Print deposit statement
      </button>
    </details>
  );
}
