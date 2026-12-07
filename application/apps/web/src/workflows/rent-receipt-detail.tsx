import { useQueries, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { cents, MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { readResult } from "./reads";
import { RentPrintSheet } from "./rent-print";

import { CommandLinks } from "./command";

export function RentReceiptVoidImpact({
  receipt,
  bankReturn = false,
}: {
  receipt?: Record<string, unknown>;
  bankReturn?: boolean;
}) {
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
  if (!receipt) return null;
  const heading = bankReturn ? "Effect of the bank return" : "Effect of voiding this payment";
  const remainingCredit = Number(receipt.unappliedAmountMinor ?? 0);
  return (
    <section className="record-detail-panel rent-void-impact" aria-label={heading}>
      <h3>{heading}</h3>
      <p>
        These amounts will be removed from the payments applied to rent. The original receipt stays
        in history.
      </p>
      {remainingCredit > 0 && (
        <p>{formatUsd(cents(remainingCredit))} in unapplied tenant credit will be removed.</p>
      )}
      {!!receipt.pairedLateFeeReceiptId && (
        <p>
          The linked late-fee payment remains recorded. Review that receipt separately if the bank
          returned the combined payment.
        </p>
      )}
      {amounts.length > 0 && (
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
                    ? `Still due afterward ${formatUsd(cents(period.data.outstandingAmountMinor + Number(allocation.amountMinor)))}`
                    : period.isError
                      ? "Resulting balance unavailable"
                      : "Checking resulting balance…"}
                </span>
              </li>
            );
          })}
        </ul>
      )}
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
        {!item.voidedAt && item.prepaidCheckId ? (
          <p>
            <Link to={`/money?record=check&id=${scalar(item.prepaidCheckId)}`}>
              Review return on the prepaid check
            </Link>
          </p>
        ) : !item.voidedAt &&
          ["check", "bank_transfer", "automatic_bank_payment"].includes(
            scalar(item.paymentMethodKind),
          ) ? (
          <CommandLinks
            keys={["finance.rent_receipt.return_nsf"]}
            child={receiptId}
            target={leaseId}
            collapsible={false}
            asButtons
          />
        ) : null}
        {!!item.voidedAt && (
          <p className="record-detail-note">
            <strong>
              {isNsf
                ? `This payment was returned (NSF)${item.returnedOn ? ` on ${formatDate(scalar(item.returnedOn))}` : ""}.`
                : "This payment was voided."}
            </strong>{" "}
            It no longer counts toward received rent.{" "}
            {item.voidReason ? `Reason: ${scalar(item.voidReason)}` : ""}
          </p>
        )}
      </section>
      <section className="record-detail-section" aria-label="Applied to rent">
        <h3>Applied to rent</h3>
        {isNsf && scope.canWrite && allocations.length > 0 && (
          <ul aria-label="One-off charge options">
            {allocations.map((row) => (
              <li key={scalar(row.id)}>
                <Link
                  to={`/money?workflow=finance.rent_adjustment.create&target=${leaseId}&child=${scalar(row.expectationId)}&category=nsf_fee`}
                >
                  Review one-off charge for {formatDate(scalar(row.expectationPeriodStartsOn))} –{" "}
                  {formatDate(scalar(row.expectationPeriodEndsOn))}
                </Link>
              </li>
            ))}
          </ul>
        )}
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
                  <th scope="col">Applied on</th>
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
                    <td>{formatDate(scalar(allocation.appliedOn ?? item.receivedOn))}</td>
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
            {isNsf ? "Returned (NSF)" : item.voidedAt ? "Voided" : "Recorded"}
            {isNsf && !!item.returnedOn && " · " + formatDate(scalar(item.returnedOn))}
          </p>
          <ul>
            {allocations.map((allocation) => (
              <li key={scalar(allocation.id)}>
                {rentPeriodLabel({
                  periodStartsOn: scalar(allocation.expectationPeriodStartsOn),
                  periodEndsOn: scalar(allocation.expectationPeriodEndsOn),
                })}{" "}
                · {formatUsd(cents(scalar(allocation.amountMinor)))}
                {allocation.appliedAsCredit === true &&
                  !!allocation.appliedOn &&
                  " · Credit applied " + formatDate(scalar(allocation.appliedOn))}
              </li>
            ))}
          </ul>
          {!item.voidedAt && unappliedMinor > 0 && (
            <p>Unapplied tenant credit: {formatUsd(cents(unappliedMinor))}</p>
          )}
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
