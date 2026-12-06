import { useState, type FormEvent } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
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

type AdjustmentKind = "credit" | "charge";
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

function parseDollarsToCents(raw: string): number | null {
  const cleaned = raw.replace(/[$,\s]/g, "");
  if (!/^\d+(?:\.\d{1,2})?$/.test(cleaned)) return null;
  const minor = Math.round(Number(cleaned) * 100);
  return minor > 0 ? minor : null;
}

function todayIso(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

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
      <section aria-label="Applied payments" className="record-detail-section">
        <h3>Applied payments</h3>
        {active.length ? <RentPaymentRows entries={active} /> : <p>No payments applied.</p>}
      </section>
      {expectationId && leaseId && (
        <RentAdjustmentsPanel
          expectationId={expectationId}
          leaseId={leaseId}
          open={open}
          adjustments={adjustments}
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

function RentAdjustmentsPanel({
  expectationId,
  leaseId,
  open,
  adjustments,
}: {
  expectationId: string;
  leaseId: string;
  open: boolean;
  adjustments: Record<string, unknown>[];
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [showForm, setShowForm] = useState(false);
  const [kind, setKind] = useState<AdjustmentKind>("credit");
  const [category, setCategory] = useState<AdjustmentCategory>("concession");
  const [amountText, setAmountText] = useState("");
  const [effectiveOn, setEffectiveOn] = useState(todayIso);
  const [reason, setReason] = useState("");
  const [notes, setNotes] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [voidingId, setVoidingId] = useState<string | null>(null);
  const [voidReason, setVoidReason] = useState("");

  async function handleCreate(event: FormEvent) {
    event.preventDefault();
    const amountMinor = parseDollarsToCents(amountText);
    if (!amountMinor) {
      setError("Enter a positive dollar amount (e.g. 150.00).");
      return;
    }
    if (!reason.trim()) {
      setError("Enter a reason for this adjustment.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const rev = readResult(
        await api.GET("/api/leases/{lease_id}/rent-ledger", {
          params: { path: { lease_id: leaseId } },
        }),
      );
      readResult(
        await api.POST("/api/rent-expectations/{expectation_id}/adjustments", {
          params: { path: { expectation_id: expectationId } },
          body: {
            adjustmentKind: kind,
            category,
            amountMinor,
            effectiveOn,
            reason: reason.trim(),
            notes: notes.trim() || null,
            expectedRevision: rev.rentLedgerRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      setAmountText("");
      setReason("");
      setNotes("");
      setShowForm(false);
      await queryClient.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not save adjustment.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVoid(adjustmentId: string) {
    if (!voidReason.trim()) {
      setError("Enter a reason to void this adjustment.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const rev = readResult(
        await api.GET("/api/leases/{lease_id}/rent-ledger", {
          params: { path: { lease_id: leaseId } },
        }),
      );
      readResult(
        await api.POST("/api/rent-adjustments/{adjustment_id}/void", {
          params: { path: { adjustment_id: adjustmentId } },
          body: {
            confirmed: true,
            voidReason: voidReason.trim(),
            expectedRevision: rev.rentLedgerRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      setVoidingId(null);
      setVoidReason("");
      await queryClient.invalidateQueries();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Could not void adjustment.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section aria-label="Rent credits and adjustments" className="record-detail-section">
      <div className="record-title-line">
        <h3>Credits &amp; adjustments</h3>
        {open && scope.canWrite && !showForm && (
          <button type="button" onClick={() => setShowForm(true)}>
            Apply credit or charge
          </button>
        )}
      </div>
      {error && <p role="alert">{error}</p>}
      {showForm && (
        <form onSubmit={(e) => void handleCreate(e)} className="record-detail-panel">
          <div className="form-grid">
            <label>
              Type
              <select
                value={kind}
                onChange={(e) => {
                  const nextKind = e.target.value as AdjustmentKind;
                  setKind(nextKind);
                  setCategory(nextKind === "credit" ? "concession" : "nsf_fee");
                }}
              >
                <option value="credit">Credit / concession (reduces rent due)</option>
                <option value="charge">One-off charge (adds to rent due)</option>
              </select>
            </label>
            <label>
              Category
              <select
                value={category}
                onChange={(e) => setCategory(e.target.value as AdjustmentCategory)}
              >
                {(Object.keys(ADJUSTMENT_CATEGORY_LABELS) as AdjustmentCategory[]).map((key) => (
                  <option key={key} value={key}>
                    {ADJUSTMENT_CATEGORY_LABELS[key]}
                  </option>
                ))}
              </select>
            </label>
            <label>
              Amount ($)
              <input
                type="text"
                inputMode="decimal"
                placeholder="150.00"
                value={amountText}
                onChange={(e) => setAmountText(e.target.value)}
                required
              />
            </label>
            <label>
              Effective date
              <input
                type="date"
                value={effectiveOn}
                onChange={(e) => setEffectiveOn(e.target.value)}
                required
              />
            </label>
            <label>
              Reason
              <input
                type="text"
                maxLength={500}
                placeholder={
                  kind === "credit"
                    ? "e.g. AC outage credit or first-month concession"
                    : "e.g. Returned check bank fee"
                }
                value={reason}
                onChange={(e) => setReason(e.target.value)}
                required
              />
            </label>
            <label>
              Notes (optional)
              <input
                type="text"
                maxLength={2000}
                value={notes}
                onChange={(e) => setNotes(e.target.value)}
              />
            </label>
          </div>
          <div className="form-actions">
            <button type="submit" disabled={submitting}>
              {submitting ? "Saving…" : kind === "credit" ? "Save credit" : "Save charge"}
            </button>
            <button
              type="button"
              onClick={() => {
                setShowForm(false);
                setError(null);
              }}
            >
              Cancel
            </button>
          </div>
        </form>
      )}
      {adjustments.length ? (
        <ul className="rent-payment-rows">
          {adjustments.map((adj) => {
            const adjId = scalar(adj.id);
            const adjKind = scalar(adj.adjustmentKind);
            const adjCat = scalar(adj.category) as AdjustmentCategory;
            const isVoided = Boolean(adj.voidedAt);
            return (
              <li key={adjId} className="record-title-line">
                <span className="record-pill">
                  {adjKind === "credit" ? "Credit" : "Charge"} ·{" "}
                  {ADJUSTMENT_CATEGORY_LABELS[adjCat] ?? label(adjCat)}
                </span>
                <strong>
                  {adjKind === "credit" ? "-" : "+"}
                  {formatUsd(cents(scalar(adj.amountMinor)))}
                </strong>
                <span>{formatDate(scalar(adj.effectiveOn))}</span>
                <span>{scalar(adj.reason)}</span>
                {isVoided ? (
                  <span className="record-pill">Voided</span>
                ) : (
                  open &&
                  scope.canWrite &&
                  (voidingId === adjId ? (
                    <span className="form-actions">
                      <input
                        type="text"
                        placeholder="Reason to void"
                        value={voidReason}
                        onChange={(e) => setVoidReason(e.target.value)}
                      />
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={() => void handleVoid(adjId)}
                      >
                        Confirm void
                      </button>
                      <button
                        type="button"
                        onClick={() => {
                          setVoidingId(null);
                          setVoidReason("");
                        }}
                      >
                        Cancel
                      </button>
                    </span>
                  ) : (
                    <button type="button" onClick={() => setVoidingId(adjId)}>
                      Void
                    </button>
                  ))
                )}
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
