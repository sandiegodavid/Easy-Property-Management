import { record, scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import {
  cents,
  MoneyFacts,
  PrepaidCheckStatus,
  type RentPrepaidCheckSummary,
} from "./money-presentation";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { label } from "./fields";
import { CommandLinks } from "./command";
import { ExpectationLateFeesPanel } from "./late-fees";

export function RentExpectationDetail({ item }: { item: Record<string, unknown> }) {
  const expectationId = scalar(item.id, "");
  const leaseId = scalar(item.leaseId, "");
  const propertyId = scalar(item.propertyId, "");
  const displayed = {
    ...item,
    ...Object.fromEntries(
      ["createdAt", "updatedAt", "voidedAt"]
        .filter((key) => item[key])
        .map((key) => [key, formatHomeTime(scalar(item[key]))]),
    ),
  };
  const check = item.prepaidCheck as RentPrepaidCheckSummary | null | undefined;
  const open = !item.voidedAt;
  const canRecord = open && Number(item.outstandingAmountMinor) > 0;
  const allocations = (Array.isArray(item.allocationSummaries) ? item.allocationSummaries : [])
    .map(record)
    .sort((a, b) => scalar(b.receivedOn).localeCompare(scalar(a.receivedOn)));
  const active = allocations.filter((entry) => entry.receiptLifecycleStatus === "active");
  const voided = allocations.filter((entry) => entry.receiptLifecycleStatus === "voided");
  const reviews = Array.isArray(item.timelinessReviews) ? item.timelinessReviews.map(record) : [];
  return (
    <>
      <div className="record-title-line">
        {propertyId && item.propertyName ? (
          <Link to={`/properties/${propertyId}/overview`}>{scalar(item.propertyName)}</Link>
        ) : (
          <span>Property name unavailable</span>
        )}
        {!!item.rentalName && <span>{scalar(item.rentalName)}</span>}
      </div>
      <section className="record-detail-panel rent-period-balance" aria-label="Rent balance">
        <div className="record-title-line rent-period-actions">
          <MoneyFacts
            value={displayed}
            fields={open ? ["outstandingAmountMinor"] : ["lifecycleStatus"]}
            labels={{ outstandingAmountMinor: "Still due", lifecycleStatus: "Record status" }}
          />
          {canRecord && (
            <CommandLinks
              keys={[
                "finance.rent_receipt.create",
                ...(item.settlementStatus === "unpaid" && !item.isProrated && !check
                  ? ["finance.prepaid_check.create"]
                  : []),
              ]}
              title="Rent ledger actions"
              target={leaseId}
              child={expectationId}
              collapsible={false}
              asButtons
              labels={{
                "finance.rent_receipt.create": "Record payment",
                "finance.prepaid_check.create": "Record prepaid check",
              }}
            />
          )}
          {open && (
            <CommandLinks
              keys={["finance.rent_expectation.timeliness_review", "finance.rent_expectation.void"]}
              title="More actions"
              target={leaseId}
              child={expectationId}
              labels={{
                "finance.rent_expectation.timeliness_review": "Review payment timing",
                "finance.rent_expectation.void": "Void rent expectation",
              }}
            />
          )}
        </div>
        <MoneyFacts
          value={displayed}
          fields={[
            "expectedAmountMinor",
            ...(open ? ["receivedAmountMinor"] : []),
            "settlementStatus",
            "timelinessStatus",
            "dueOn",
            "voidedAt",
            "voidReason",
          ].filter((key) => displayed[key] != null)}
          labels={{
            expectedAmountMinor: "Rent expected",
            receivedAmountMinor: "Paid toward this rent",
            settlementStatus: "Payment status",
            timelinessStatus: "Payment timing",
            dueOn: "Due date",
          }}
        />
        {check && (
          <div className="record-title-line">
            <Link to={`/money?record=check&id=${check.id}`}>View prepaid check</Link>
            <PrepaidCheckStatus check={check} rentPaid={item.settlementStatus === "paid"} />
          </div>
        )}
      </section>
      <section aria-label="Applied payments" className="record-detail-section">
        <h3>Applied payments</h3>
        {active.length ? <RentPaymentRows entries={active} /> : <p>No payments applied.</p>}
      </section>
      {expectationId && leaseId && (
        <ExpectationLateFeesPanel expectationId={expectationId} leaseId={leaseId} />
      )}
      <details className="record-detail-section">
        <summary>Rent calculation details</summary>
        <MoneyFacts
          value={displayed}
          fields={[
            "scheduleAnchorOn",
            "isProrated",
            "prorationNumeratorDays",
            "prorationDenominatorDays",
            "responsibilityBoundaryOn",
            "responsibilityOverrideReason",
            "createdAt",
            "updatedAt",
          ].filter((key) => displayed[key] != null)}
        />
      </details>
      {(voided.length > 0 || reviews.length > 0) && (
        <details className="record-detail-section">
          <summary>Payment and timing history</summary>
          {voided.length > 0 && <RentPaymentRows entries={voided} />}
          {reviews.length > 0 && (
            <section aria-label="Payment timing reviews">
              <h3>Payment timing reviews</h3>
              {reviews.map((review) => (
                <MoneyFacts
                  key={scalar(review.id)}
                  value={{ ...review, createdAt: formatHomeTime(scalar(review.createdAt)) }}
                  fields={["decision", "reason", "createdAt"]}
                />
              ))}
            </section>
          )}
        </details>
      )}
    </>
  );
}

function RentPaymentRows({ entries }: { entries: Record<string, unknown>[] }) {
  return (
    <ul className="rent-payment-rows">
      {entries.map((entry) => {
        const date = scalar(entry.receivedOn);
        return (
          <li key={scalar(entry.allocationId)} className="record-title-line">
            <time dateTime={date}>{formatDate(date)}</time>
            <strong>{formatUsd(cents(scalar(entry.amountMinor)))}</strong>
            {!!entry.paymentMethodKind && <span>{label(scalar(entry.paymentMethodKind))}</span>}
            {entry.receiptLifecycleStatus === "voided" && (
              <span className="record-pill">Voided</span>
            )}
            <Link to={`/money?record=receipt&id=${scalar(entry.receiptId)}`}>View receipt</Link>
          </li>
        );
      })}
    </ul>
  );
}
