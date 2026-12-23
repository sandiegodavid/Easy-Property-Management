import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { workUrl } from "./work-links";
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

type AdjustmentCategory =
  | "concession"
  | "repair_credit"
  | "habitability_credit"
  | "utility_pass_through"
  | "nsf_fee"
  | "other";

const ADJUSTMENT_CATEGORY_LABELS: Record<AdjustmentCategory, string> = {
  concession: "Concession",
  repair_credit: "Repair credit",
  habitability_credit: "Habitability credit",
  utility_pass_through: "Utility pass-through",
  nsf_fee: "NSF / returned payment fee",
  other: "Other",
};

export function RentExpectationDetail({ item }: { item: Record<string, unknown> }) {
  const expectationId = scalar(item.id, "");
  const leaseId = scalar(item.leaseId, "");
  const propertyId = scalar(item.propertyId, "");
  const displayed: Record<string, unknown> = {
    ...item,
    ...(item.settledByCredit === true ? { settlementStatus: "Covered by credits" } : {}),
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
  const adjustments = Array.isArray(item.adjustments) ? item.adjustments.map(record) : [];
  const chargeBreakdown = Array.isArray(item.chargeBreakdown)
    ? item.chargeBreakdown.map(record)
    : [];
  const creditsMinor = Number(item.creditsMinor ?? 0);
  const chargesMinor = Number(item.chargesMinor ?? 0);
  const hasAdjustments = creditsMinor > 0 || chargesMinor > 0;
  return (
    <>
      <div className="record-title-line">
        {propertyId && item.propertyName ? (
          <Link to={`/properties/${propertyId}/overview`}>{scalar(item.propertyName)}</Link>
        ) : (
          <span>Property name unavailable</span>
        )}
        {!!item.rentalName && <span>{scalar(item.rentalName)}</span>}
        {leaseId && <Link to={`/leases/${leaseId}`}>View lease</Link>}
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
                ...(item.settlementStatus === "unpaid" &&
                !item.isPartialPeriod &&
                !item.isProrated &&
                !check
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
            ...(hasAdjustments ? ["netExpectedAmountMinor"] : []),
            ...(open ? ["receivedAmountMinor"] : []),
            "settlementStatus",
            "timelinessStatus",
            "dueOn",
            "voidedAt",
            "voidReason",
          ].filter((key) => displayed[key] != null)}
          labels={{
            expectedAmountMinor: hasAdjustments ? "Original rent expected" : "Rent expected",
            netExpectedAmountMinor: "Net rent due",
            receivedAmountMinor: "Paid toward this rent",
            settlementStatus: "Payment status",
            timelinessStatus: "Payment timing",
            dueOn: "Due date",
          }}
        />
        {chargeBreakdown.length > 0 && (
          <div className="record-detail-note">
            <strong>Itemized rent:</strong>{" "}
            {chargeBreakdown
              .map(
                (line) =>
                  `${scalar(line.label)} ${formatUsd(cents(scalar(line.billedAmountMinor)))}`,
              )
              .join(" · ")}
          </div>
        )}
        {check && (
          <div className="record-title-line">
            <Link to={`/money?record=check&id=${check.id}`}>View prepaid check</Link>
            <PrepaidCheckStatus check={check} rentPaid={item.settlementStatus === "paid"} />
          </div>
        )}
      </section>
      {canRecord && ["late", "missed"].includes(scalar(item.timelinessStatus)) && (
        <RentFollowUp id={expectationId} propertyId={propertyId} leaseId={leaseId} />
      )}
      <section
        id="rent-applied-payments"
        aria-label="Applied payments"
        className="record-detail-section"
      >
        <h3>Applied payments</h3>
        {active.length ? <RentPaymentRows entries={active} /> : <p>No payments applied.</p>}
      </section>
      {expectationId && leaseId && (
        <RentAdjustmentsPanel
          expectationId={expectationId}
          leaseId={leaseId}
          open={open}
          adjustments={adjustments}
          outstanding={Number(item.outstandingAmountMinor)}
        />
      )}
      {expectationId && leaseId && (
        <ExpectationLateFeesPanel expectationId={expectationId} leaseId={leaseId} />
      )}
      <details className="record-detail-section">
        <summary>Rent calculation details</summary>
        {item.isPartialPeriod === true && !item.isProrated && (
          <p>Full rent charged for a partial billing period.</p>
        )}

        <MoneyFacts
          value={displayed}
          fields={[
            "scheduleAnchorOn",
            "occurrenceStartsOn",
            "occurrenceEndsOn",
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

function RentFollowUp({
  id,
  propertyId,
  leaseId,
}: {
  id: string;
  propertyId: string;
  leaseId: string;
}) {
  const { scope } = useWorkspace();
  const linked = useQuery({
    queryKey: scope.key("rent-follow-up", id),
    retry: false,
    queryFn: async ({ signal }) => {
      const [tasks, conversations] = await Promise.all([
        api.GET("/api/tasks", {
          signal,
          params: {
            query: { relatedEntityType: "rent_expectation", relatedEntityId: id, pageSize: 5 },
          },
        }),
        api.GET("/api/communications", {
          signal,
          params: {
            query: {
              entityType: "rent_expectation",
              entityId: id,
              status: "recorded",
              pageSize: 5,
            },
          },
        }),
      ]);
      return { tasks: readResult(tasks), conversations: readResult(conversations) };
    },
  });
  const entity = `entityType=rent_expectation&entityId=${id}`;
  return (
    <section aria-label="Rent follow-up" className="record-detail-section">
      <h3>Rent follow-up</h3>
      {linked.isPending && <p role="status">Loading linked follow-up…</p>}
      {linked.isError && (
        <p role="alert">
          Linked follow-up is unavailable.{" "}
          <button type="button" onClick={() => void linked.refetch()}>
            Retry
          </button>
        </p>
      )}
      {linked.data && (
        <ul>
          {linked.data.tasks.items.map((task) => (
            <li key={task.id}>
              <Link to={workUrl("task", task.id)}>{task.title}</Link> · {label(task.status)}
            </li>
          ))}
          {linked.data.conversations.items.map((conversation) => (
            <li key={conversation.id}>
              <Link to={workUrl("communication", conversation.id)}>{conversation.subject}</Link>
            </li>
          ))}
          {linked.data.tasks.nextCursor && (
            <li>
              <Link to={`/tasks?${entity}`}>View all linked tasks</Link>
            </li>
          )}
          {linked.data.conversations.nextCursor && (
            <li>
              <Link to={`/conversations?${entity}`}>View all linked conversations</Link>
            </li>
          )}
        </ul>
      )}
      {scope.canWrite && (
        <div className="form-actions">
          <Link
            className="button-link"
            to={`/tasks?workflow=task.create&relatedEntityType=rent_expectation&relatedEntityId=${id}`}
          >
            Add follow-up task
          </Link>
          <Link
            to={`/conversations?workflow=communication.create&${entity}&propertyId=${propertyId}&leaseId=${leaseId}`}
          >
            Log a conversation
          </Link>
        </div>
      )}
    </section>
  );
}

function RentPaymentRows({ entries }: { entries: Record<string, unknown>[] }) {
  return (
    <ul className="rent-payment-rows">
      {entries.map((entry) => {
        const date = scalar(entry.receivedOn);
        return (
          <li key={scalar(entry.allocationId)} className="record-title-line">
            <time dateTime={date}>Received {formatDate(date)}</time>
            {entry.appliedAsCredit === true && (
              <span>Credit applied {formatDate(scalar(entry.appliedOn))}</span>
            )}
            <strong>{formatUsd(cents(scalar(entry.amountMinor)))}</strong>
            {!!entry.paymentMethodKind && (
              <span>{label(scalar(entry.paymentMethodKind).replaceAll("_", " "))}</span>
            )}
            {entry.receiptLifecycleStatus === "voided" && (
              <span className="record-pill">
                {entry.reversalKind === "nsf_returned"
                  ? "Returned (NSF)" +
                    (entry.returnedOn ? " " + formatDate(scalar(entry.returnedOn)) : "")
                  : "Voided"}
              </span>
            )}
            <Link to={`/money?record=receipt&id=${scalar(entry.receiptId)}`}>View receipt</Link>
          </li>
        );
      })}
    </ul>
  );
}

function RentAdjustmentsPanel({
  expectationId,
  leaseId,
  open,
  adjustments,
  outstanding,
}: {
  expectationId: string;
  leaseId: string;
  open: boolean;
  adjustments: Record<string, unknown>[];
  outstanding: number;
}) {
  return (
    <section className="record-detail-section" aria-label="Rent adjustments">
      <div className="record-title-line">
        <h3>Rent adjustments</h3>
        {open && (
          <CommandLinks
            keys={["finance.rent_adjustment.create"]}
            target={leaseId}
            child={expectationId}
            collapsible={false}
            asButtons
          />
        )}
      </div>
      {adjustments.length ? (
        <ul className="rent-payment-rows">
          {adjustments.map((adj) => {
            const adjId = scalar(adj.id);
            const credit = adj.adjustmentKind === "credit";
            const category = scalar(adj.category) as AdjustmentCategory;
            return (
              <li key={adjId} className="record-title-line">
                <span className="record-pill">
                  {credit ? "Credit" : "Charge"} ·{" "}
                  {ADJUSTMENT_CATEGORY_LABELS[category] ?? label(category)}
                </span>
                <strong>
                  {credit ? "−" : "+"}
                  {formatUsd(cents(scalar(adj.amountMinor)))}
                </strong>
                <span>{formatDate(scalar(adj.effectiveOn))}</span>
                <span>{scalar(adj.reason)}</span>
                {adj.voidedAt ? (
                  <span>Voided · {scalar(adj.voidReason)}</span>
                ) : open && !credit && Number(adj.amountMinor) > outstanding ? (
                  <span>
                    Payments already cover part of this charge.{" "}
                    <a href="#rent-applied-payments">Review applied payments</a>
                  </span>
                ) : open ? (
                  <CommandLinks
                    keys={["finance.rent_adjustment.void"]}
                    target={leaseId}
                    child={adjId}
                    collapsible={false}
                  />
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p>No credits or one-off charges recorded for this rent period.</p>
      )}
    </section>
  );
}
