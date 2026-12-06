import { useState, type FormEvent } from "react";
import { useQueries, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { cents, MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { readResult } from "./reads";
import { RentPrintSheet } from "./rent-print";

function todayLocalIso(): string {
  const now = new Date();
  const y = now.getFullYear();
  const m = String(now.getMonth() + 1).padStart(2, "0");
  const d = String(now.getDate()).padStart(2, "0");
  return `${y}-${m}-${d}`;
}

export function RentReceiptVoidImpact({ receipt }: { receipt?: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const amounts = Array.isArray(receipt?.allocations) ? receipt.allocations.map(record) : [];
  const current = useQueries({
    queries: amounts.map((allocation) => {
      const id = scalar(allocation.expectationId);
      return {
        queryKey: scope.key("receipt-void-impact", id),
        enabled: Boolean(id),
        retry: false,
        queryFn: async ({ signal }: { signal: AbortSignal }) =>
          readResult(
            await api.GET("/api/rent-expectations/{expectation_id}", {
              signal,
              params: { path: { expectation_id: id } },
            }),
          ),
      };
    }),
  });
  if (!receipt || !Array.isArray(receipt.allocations) || !receipt.allocations.length) return null;
  return (
    <section
      className="record-detail-panel rent-void-impact"
      aria-label="Effect of voiding this payment"
    >
      <h3>Effect of voiding this payment</h3>
      <p>
        These amounts will be removed from the payments applied to rent. The original receipt stays
        in history.
      </p>
      <ul className="rent-payment-rows">
        {amounts.map((allocation, index) => {
          const period = current[index];
          return (
            <li key={scalar(allocation.id)} className="record-title-line">
              <strong>
                {rentPeriodLabel({
                  periodStartsOn: scalar(allocation.expectationPeriodStartsOn),
                  periodEndsOn: scalar(allocation.expectationPeriodEndsOn),
                })}
              </strong>
              <span>{formatUsd(cents(scalar(allocation.amountMinor)))} removed</span>
              <span>
                {period.data
                  ? `Still due after voiding ${formatUsd(cents(period.data.outstandingAmountMinor + Number(allocation.amountMinor)))}`
                  : period.isError
                    ? "Resulting balance unavailable"
                    : "Checking resulting balance…"}
              </span>
            </li>
          );
        })}
      </ul>
      <div className="form-actions">
        {!!receipt.prepaidCheckId && (
          <Link
            to={`/money?record=check&id=${scalar(receipt.prepaidCheckId)}`}
            target="_blank"
            rel="noopener"
          >
            Review prepaid check (opens in a new tab)
          </Link>
        )}
        {Array.isArray(receipt.ownerReportIds) &&
          receipt.ownerReportIds.map((id) => (
            <Link
              key={scalar(id)}
              to={`/money?record=report&id=${scalar(id)}`}
              target="_blank"
              rel="noopener"
            >
              Review owner report (opens in a new tab)
            </Link>
          ))}
        {!!receipt.pairedLateFeeReceiptId && (
          <Link
            to={`/money?record=late_fee_receipt&id=${scalar(receipt.pairedLateFeeReceiptId)}`}
            target="_blank"
            rel="noopener"
          >
            Review linked late-fee payment (opens in a new tab)
          </Link>
        )}
        {!!receipt.hasRelatedLateFeeAssessments && (
          <Link
            to={`/money?tab=late_fees&leaseId=${scalar(receipt.leaseId)}`}
            target="_blank"
            rel="noopener"
          >
            Review affected late-fee assessments (opens in a new tab)
          </Link>
        )}
      </div>
    </section>
  );
}

export function RentReceiptDetail({ item }: { item: Record<string, unknown> }) {
  const { scope } = useWorkspace();
  const leaseId = scalar(item.leaseId, "");
  const receiverId = scalar(item.receivedByPartyId, "");
  const context = useQuery({
    queryKey: scope.key("money-property-contexts", [], [leaseId]),
    enabled: !!leaseId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/money/property-contexts", {
          signal,
          params: { query: { leaseIds: [leaseId] } },
        }),
      ),
  });
  const receiver = useQuery({
    queryKey: scope.key("receipt-receiver", receiverId),
    enabled: !!receiverId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: receiverId } },
        }),
      ),
  });
  const lease = useQuery({
    queryKey: scope.key("print-rent-lease", leaseId),
    enabled: Boolean(leaseId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
  const spaceId = lease.data?.spaceId;
  const rental = useQuery({
    queryKey: scope.key("print-rent-space", spaceId),
    enabled: Boolean(spaceId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: spaceId! } },
        }),
      ),
  });
  const propertyId = context.data?.leaseProperties[leaseId];
  const allocations = Array.isArray(item.allocations) ? item.allocations.map(record) : [];
  const isNsf = item.reversalKind === "nsf_returned";
  const receiptId = scalar(item.id, "");
  const unappliedMinor = Number(item.unappliedAmountMinor ?? 0);
  const queryClient = useQueryClient();
  const [showNsfForm, setShowNsfForm] = useState(false);
  const [returnedOn, setReturnedOn] = useState(todayLocalIso);
  const [nsfReason, setNsfReason] = useState("Insufficient funds (NSF)");
  const [nsfConfirmed, setNsfConfirmed] = useState(false);
  const [nsfSubmitting, setNsfSubmitting] = useState(false);
  const [nsfError, setNsfError] = useState<string | null>(null);

  async function handleReturnNsf(event: FormEvent) {
    event.preventDefault();
    if (!nsfConfirmed) {
      setNsfError("Confirm that this payment was returned unpaid by the bank.");
      return;
    }
    if (!nsfReason.trim()) {
      setNsfError("Enter the bank return reason.");
      return;
    }
    setNsfSubmitting(true);
    setNsfError(null);
    try {
      const rev = readResult(
        await api.GET("/api/leases/{lease_id}/rent-ledger", {
          params: { path: { lease_id: leaseId } },
        }),
      );
      readResult(
        await api.POST("/api/rent-receipts/{receipt_id}/return-nsf", {
          params: { path: { receipt_id: receiptId } },
          body: {
            confirmed: true,
            returnedOn,
            reason: nsfReason.trim(),
            expectedRevision: rev.rentLedgerRevision,
            idempotencyKey: crypto.randomUUID(),
          },
        }),
      );
      setShowNsfForm(false);
      await queryClient.invalidateQueries();
    } catch (err) {
      setNsfError(err instanceof Error ? err.message : "Could not record returned payment.");
    } finally {
      setNsfSubmitting(false);
    }
  }

  return (
    <>
      {(propertyId || leaseId) && (
        <p className="record-context-link">
          {propertyId && (
            <Link to={`/properties/${propertyId}/overview`}>
              {context.data?.propertyNames[propertyId] ?? "View property"}
            </Link>
          )}
          {propertyId && leaseId && " · "}
          {leaseId && <Link to={`/leases/${leaseId}`}>View lease</Link>}
        </p>
      )}
      {context.error && (
        <p role="status">Property context is unavailable. The payment record is shown below.</p>
      )}
      <section className="record-detail-panel" aria-label="Payment summary">
        <MoneyFacts
          value={{
            ...item,
            receiptStatus: isNsf ? "Returned (NSF)" : item.voidedAt ? "Voided" : "Recorded",
          }}
          fields={[
            "amountMinor",
            "receivedOn",
            "receiptStatus",
            ...(isNsf && item.returnedOn ? ["returnedOn"] : []),
            ...(!item.voidedAt && unappliedMinor > 0 ? ["unappliedAmountMinor"] : []),
            "paymentMethodKind",
            "paymentMethodLabel",
            "maskedReference",
            "otherPaymentMethodNote",
          ].filter(
            (key) => key === "receiptStatus" || key === "unappliedAmountMinor" || item[key] != null,
          )}
          labels={{
            amountMinor: "Amount received",
            receivedOn: "Date received",
            receiptStatus: "Status",
            returnedOn: "Returned on",
            unappliedAmountMinor: "Unapplied tenant credit",
            paymentMethodKind: "Payment method",
            paymentMethodLabel: "Method details",
            maskedReference: "Payment reference",
            otherPaymentMethodNote: "Payment method note",
          }}
        />
        {!!item.notes && <p className="receipt-notes">{scalar(item.notes)}</p>}
        {!item.voidedAt && !item.prepaidCheckId && scope.canWrite && (
          <div className="form-actions">
            {!showNsfForm && (
              <button type="button" onClick={() => setShowNsfForm(true)}>
                Record returned / NSF payment
              </button>
            )}
          </div>
        )}
        {showNsfForm && !item.voidedAt && (
          <form onSubmit={(e) => void handleReturnNsf(e)} className="record-detail-panel">
            <h3>Record returned / NSF payment</h3>
            <p>
              Reverses this payment as returned by the bank, reopens the linked rent period balance,
              and keeps a distinct NSF record in payment history.
            </p>
            {nsfError && <p role="alert">{nsfError}</p>}
            <div className="form-grid">
              <label>
                Bank return date
                <input
                  type="date"
                  min={scalar(item.receivedOn, "")}
                  value={returnedOn}
                  onChange={(e) => setReturnedOn(e.target.value)}
                  required
                />
              </label>
              <label>
                Return reason
                <input
                  type="text"
                  maxLength={1000}
                  value={nsfReason}
                  onChange={(e) => setNsfReason(e.target.value)}
                  required
                />
              </label>
            </div>
            <label>
              <input
                type="checkbox"
                checked={nsfConfirmed}
                onChange={(e) => setNsfConfirmed(e.target.checked)}
              />{" "}
              I confirm this payment was returned unpaid (NSF / bounced)
            </label>
            <div className="form-actions">
              <button type="submit" disabled={nsfSubmitting}>
                {nsfSubmitting ? "Recording…" : "Confirm returned / NSF"}
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowNsfForm(false);
                  setNsfError(null);
                }}
              >
                Cancel
              </button>
            </div>
          </form>
        )}
        {!!item.voidedAt && (
          <p className="record-detail-note">
            <strong>
              {isNsf
                ? `This payment was returned (NSF)${item.returnedOn ? ` on ${formatDate(scalar(item.returnedOn))}` : ""}.`
                : "This payment was voided."}
            </strong>{" "}
            It no longer counts toward received rent.{" "}
            {item.voidReason ? `Reason: ${scalar(item.voidReason)}` : ""}
            {isNsf && allocations.length > 0 && (
              <>
                {" "}
                <Link to={`/money?record=expectation&id=${scalar(allocations[0].expectationId)}`}>
                  Add NSF fee charge on reopened rent period
                </Link>
              </>
            )}
          </p>
        )}
      </section>
      <section className="record-detail-section" aria-label="Applied to rent">
        <h3>Applied to rent</h3>
        <p>
          {item.voidedAt
            ? "Original allocations are retained below for history; they no longer reduce the rent balance."
            : "This payment was applied to the following rent periods."}
        </p>
        {allocations.length ? (
          <div className="receipt-allocation-scroll">
            <table className="receipt-allocation-table">
              <caption>{item.voidedAt ? "Original rent allocations" : "Rent allocations"}</caption>
              <thead>
                <tr>
                  <th scope="col">Rental period</th>
                  <th scope="col">Due date</th>
                  <th scope="col">{item.voidedAt ? "Originally applied" : "Amount applied"}</th>
                </tr>
              </thead>
              <tbody>
                {allocations.map((allocation) => (
                  <tr key={scalar(allocation.id)}>
                    <th scope="row">
                      <Link to={`/money?record=expectation&id=${scalar(allocation.expectationId)}`}>
                        {formatDate(scalar(allocation.expectationPeriodStartsOn))} –{" "}
                        {formatDate(scalar(allocation.expectationPeriodEndsOn))}
                      </Link>
                    </th>
                    <td>{formatDate(scalar(allocation.expectationDueOn))}</td>
                    <td>
                      {typeof allocation.amountMinor === "number"
                        ? formatUsd(cents(allocation.amountMinor))
                        : "Amount unavailable"}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        ) : (
          <p>No rent allocations recorded.</p>
        )}
      </section>
      {!!item.replacesReceiptId && (
        <p>
          <Link to={`/money?record=receipt&id=${scalar(item.replacesReceiptId)}`}>
            View the original voided payment
          </Link>
        </p>
      )}
      {!!item.replacementReceiptId && (
        <Link
          to={`/money?record=receipt&id=${scalar(item.activeReplacementReceiptId || item.replacementReceiptId)}`}
        >
          View replacement payment
        </Link>
      )}
      {!!item.prepaidCheckId && (
        <p>
          <Link to={`/money?record=check&id=${scalar(item.prepaidCheckId)}`}>
            View prepaid check
          </Link>
        </p>
      )}
      {Array.isArray(item.ownerReportIds) &&
        item.ownerReportIds.map((id) => (
          <p key={scalar(id)}>
            <Link to={`/money?record=report&id=${scalar(id)}`}>View verified owner report</Link>
          </p>
        ))}
      {!!item.pairedLateFeeReceiptId && (
        <section aria-label="Combined payment" className="record-detail-panel">
          <h3>Combined payment</h3>
          <p>
            Rent {formatUsd(cents(scalar(item.amountMinor)))} · Late fees{" "}
            {formatUsd(cents(scalar(item.pairedLateFeeAmountMinor)))}
            {item.pairedLateFeeVoided ? " · Late-fee payment voided" : ""}
          </p>
          <Link to={`/money?record=late_fee_receipt&id=${scalar(item.pairedLateFeeReceiptId)}`}>
            View late-fee receipt
          </Link>
        </section>
      )}
      <details className="record-detail-section">
        <summary>Printable receipt</summary>
        <RentPrintSheet title="Rent payment receipt">
          <p>
            {[propertyId && context.data?.propertyNames[propertyId], rental.data?.displayName]
              .filter(Boolean)
              .join(" · ")}
          </p>
          <p>
            {formatDate(scalar(item.receivedOn))} · {formatUsd(cents(scalar(item.amountMinor)))} ·{" "}
            {item.voidedAt ? "Voided" : "Recorded"}
          </p>
          <ul>
            {allocations.map((allocation) => (
              <li key={scalar(allocation.id)}>
                {rentPeriodLabel({
                  periodStartsOn: scalar(allocation.expectationPeriodStartsOn),
                  periodEndsOn: scalar(allocation.expectationPeriodEndsOn),
                })}{" "}
                · {formatUsd(cents(scalar(allocation.amountMinor)))}
              </li>
            ))}
          </ul>
          <p>Amounts on this receipt are for rent.</p>
        </RentPrintSheet>
      </details>
      <details className="record-detail-section">
        <summary>Record details</summary>
        <MoneyFacts
          value={{
            createdAt: item.createdAt ? formatHomeTime(scalar(item.createdAt)) : null,
            voidedAt: item.voidedAt ? formatHomeTime(scalar(item.voidedAt)) : null,
            receivedBy: receiverId
              ? (receiver.data?.displayName ??
                (receiver.error ? "Recipient details unavailable" : "Loading recipient…"))
              : null,
          }}
          fields={[
            "createdAt",
            ...(item.voidedAt ? ["voidedAt"] : []),
            ...(receiverId ? ["receivedBy"] : []),
          ]}
          labels={{ createdAt: "Recorded", voidedAt: "Voided", receivedBy: "Received by" }}
        />
      </details>
    </>
  );
}
