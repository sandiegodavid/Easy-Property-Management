import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate, formatUsd } from "../shared/presentation";
import { MoneyResultsPager, readMoneyPropertyContexts } from "./money-property-pages";
import { cents } from "./money-presentation";
import { readResult } from "./reads";
import { dollarCents } from "./receipt-fields";

export function RentPaymentLookup({
  propertyId,
  leaseId,
}: {
  propertyId?: string;
  leaseId?: string;
}) {
  const { scope } = useWorkspace();
  const [criteria, setCriteria] = useState<{
    receivedFrom?: string;
    receivedTo?: string;
    amountMinor?: number;
    voidedOnly?: boolean;
  }>();
  const [cursor, setCursor] = useState<string>();
  const [resetCount, setResetCount] = useState(0);
  const result = useQuery({
    queryKey: scope.key("rent-payment-lookup", propertyId, leaseId, criteria, cursor),
    enabled: Boolean(criteria),
    retry: false,
    queryFn: async ({ signal }) => {
      const page = readResult(
        await api.GET("/api/rent-receipts", {
          signal,
          params: {
            query: { ...criteria, propertyId, leaseId, cursor, pageSize: 20, newestFirst: true },
          },
        }),
      );
      const leases = [...new Set(page.items.map((item) => item.leaseId))];
      const context = leases.length
        ? await readMoneyPropertyContexts([], leases, signal)
        : undefined;
      return { ...page, context };
    },
  });
  return (
    <details className="rent-payment-lookup">
      <summary>Find a payment</summary>
      <p className="muted">
        {leaseId
          ? "Search recorded rent payments for this lease by amount or date received."
          : propertyId
            ? "Search recorded rent payments for this property by amount or date received."
            : "Search recorded rent payments across all properties by amount or date received."}
      </p>
      <form
        key={resetCount}
        className="money-directory-filters"
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const from = scalar(data.get("receivedFrom"));
          const through = scalar(data.get("receivedTo"));
          if (from && through && through < from) {
            const field = event.currentTarget.elements.namedItem("receivedTo") as HTMLInputElement;
            field.setCustomValidity("Choose an end date on or after the start date.");
            field.reportValidity();
            return;
          }
          const amount = scalar(data.get("amount"));
          setCursor(undefined);
          setCriteria({
            receivedFrom: from || undefined,
            receivedTo: through || undefined,
            amountMinor: amount ? dollarCents(amount) : undefined,
            voidedOnly: data.get("recordStatus") === "voided" || undefined,
          });
        }}
      >
        <label>
          Amount (USD)
          <input
            name="amount"
            type="number"
            inputMode="decimal"
            min="0.01"
            max="999999999.99"
            step="0.01"
            placeholder="e.g. 1500.00"
          />
        </label>
        <label>
          Received from
          <input
            name="receivedFrom"
            type="date"
            onChange={(event) => {
              const field = event.currentTarget.form?.elements.namedItem("receivedTo");
              if (field instanceof HTMLInputElement) field.setCustomValidity("");
            }}
          />
        </label>
        <label>
          Received to
          <input
            name="receivedTo"
            type="date"
            onChange={(event) => event.target.setCustomValidity("")}
          />
        </label>
        <label>
          Record status
          <select name="recordStatus" defaultValue="active">
            <option value="active">Active payments</option>
            <option value="voided">Voided and returned payments</option>
          </select>
        </label>
        <div className="money-filter-actions">
          <button type="submit">Find payments</button>
          {criteria && (
            <button
              type="button"
              className="secondary-button"
              onClick={() => {
                setCriteria(undefined);
                setCursor(undefined);
                setResetCount((count) => count + 1);
              }}
            >
              Clear
            </button>
          )}
        </div>
      </form>
      {result.isFetching && <p role="status">Looking for payments…</p>}
      {result.isError && (
        <p role="alert">
          Payments are unavailable.{" "}
          <button type="button" onClick={() => void result.refetch()}>
            Retry
          </button>
        </p>
      )}
      {result.data?.items.length === 0 && <p>No matching payments.</p>}
      {!!result.data?.items.length && (
        <ul className="rent-payment-rows">
          {result.data.items.map((item) => {
            const context = result.data.context;
            const name = context?.propertyNames[context.leaseProperties[item.leaseId]];
            return (
              <li className="record-title-line" key={item.id}>
                <Link to={`/money?record=receipt&id=${item.id}`}>
                  {formatDate(item.receivedOn)}
                </Link>
                <strong>{formatUsd(cents(item.amountMinor))}</strong>
                <span>{name ?? "Property name unavailable"}</span>
                {item.voidedAt && (
                  <span className="record-pill">
                    {item.reversalKind === "nsf_returned"
                      ? "Returned (NSF)" +
                        (item.returnedOn ? " " + formatDate(item.returnedOn) : "")
                      : "Voided"}
                  </span>
                )}
              </li>
            );
          })}
        </ul>
      )}
      <MoneyResultsPager cursor={cursor} nextCursor={result.data?.nextCursor} onPage={setCursor} />
    </details>
  );
}
