import { useState } from "react";
import { useInfiniteQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { formatDate, formatUsd } from "../shared/presentation";
import { Fields, type Choices } from "./fields";
import { cents, rentPeriodLabel } from "./money-presentation";
import { readResult } from "./reads";
import { receiptBalance } from "./rent-context";

type Period = components["schemas"]["ExpectationResponse"];
export type RentReceipt = components["schemas"]["ReceiptPageResponse"]["items"][number];
export type ReceiptPeriods = components["schemas"]["ExpectationPageResponse"];

/** Parse dollars exactly; never round extra decimal places or use float multiplication. */
export function dollarCents(text: string): number | undefined {
  const trimmed = text.trim();
  if (!/^(?:(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d{0,2})?|\.\d{1,2})$/.test(trimmed)) return;
  const normalized = trimmed.startsWith(".") ? `0${trimmed}` : trimmed;
  const [whole, fraction = ""] = normalized.replaceAll(",", "").split(".");
  const amount = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0"));
  return amount <= BigInt(Number.MAX_SAFE_INTEGER) ? Number(amount) : undefined;
}

export function Dollars({
  name,
  value,
  onChange,
  disabled,
  retainInvalid = true,
  required = true,
}: {
  name: string;
  value: unknown;
  onChange: (value: number | string) => void;
  disabled: boolean;
  retainInvalid?: boolean;
  required?: boolean;
}) {
  const display = typeof value === "number" ? formatUsd(cents(value)).slice(4) : scalar(value);
  // Preserve the typing cursor and trailing decimal until blur. External edits
  // (e.g. Allocate remaining) still replace the displayed value immediately.
  const [editing, setEditing] = useState<{ text: string; value: unknown }>();
  return (
    <label>
      {name}
      <input
        name={name}
        type="text"
        inputMode="decimal"
        required={required}
        maxLength={40}
        disabled={disabled}
        value={editing && editing.value === value ? editing.text : display}
        onChange={(event) => {
          const text = event.target.value;
          if (!/^[0-9,.\s-]*$/.test(text)) return;
          const amount = dollarCents(text);
          const next = amount ?? (retainInvalid ? text : "");
          setEditing({ text, value: next });
          onChange(next);
        }}
        onBlur={() => {
          if (editing?.value !== "" || !editing.text) setEditing(undefined);
        }}
      />
    </label>
  );
}

export function receiptProblem(values: Record<string, unknown>) {
  if (
    typeof values.amountMinor !== "number" ||
    !Number.isSafeInteger(values.amountMinor) ||
    values.amountMinor <= 0
  )
    return "Enter a payment amount greater than zero in USD, with no more than two decimal places.";
  const allocations = Array.isArray(values.allocations) ? values.allocations.map(record) : [];
  const allowCredit = values.allowUnappliedCredit === true;
  if (!allocations.length && !allowCredit)
    return "Select at least one rent period in Apply payment to rent, or keep the payment as tenant credit.";
  if (
    allocations.some(
      (row) =>
        typeof row.amountMinor !== "number" ||
        !Number.isSafeInteger(row.amountMinor) ||
        row.amountMinor <= 0,
    )
  )
    return "Enter an allocation greater than zero for each selected rent period, with no more than two decimal places.";
  const rem = receiptBalance(values).remaining;
  if (rem === undefined || rem < 0n || (!allowCredit && rem !== 0n))
    return "Check Receipt allocation totals: allocate the full payment or keep the remainder as tenant credit.";
}

export function ReceiptFields({
  schema,
  values,
  onChange: update,
  locked,
  choices,
  leaseId,
  periods,
  selected,
  revision,
  duplicates = [],
  startWithAutomaticAllocation = false,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (values: Record<string, unknown>) => void;
  locked: boolean;
  choices: Choices;
  leaseId: string;
  periods: ReceiptPeriods;
  selected?: Period;
  revision: number;
  duplicates?: RentReceipt[];
  startWithAutomaticAllocation?: boolean;
}) {
  const matchingDuplicates = duplicates.filter(
    (receipt) =>
      receipt.receivedOn === values.receivedOn &&
      receipt.amountMinor === Number(values.amountMinor) &&
      (receipt.receivedByPartyId ?? null) === (values.receivedByPartyId || null),
  );
  function onChange(next: Record<string, unknown>) {
    const changed = [
      "receivedOn",
      "amountMinor",
      "paymentMethodKind",
      "maskedReference",
      "receivedByPartyId",
      "allocations",
    ].some((key) => next[key] !== values[key]);
    update(
      changed && values.duplicateConfirmed
        ? { ...next, duplicateConfirmed: false, duplicateReason: undefined }
        : next,
    );
  }
  const { scope } = useWorkspace();
  const [automaticAllocation, setAutomaticAllocation] = useState(startWithAutomaticAllocation);
  const pages = useInfiniteQuery({
    queryKey: scope.key("receipt-period-choices", leaseId, revision),
    initialPageParam: null as string | null,
    initialData: { pages: [periods], pageParams: [null] },
    staleTime: Infinity,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId, pageSize: 100, cursor: pageParam ?? undefined } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const all = new Map(
    pages.data.pages.flatMap((page) => page.items).map((period) => [period.id, period]),
  );
  if (selected && !all.has(selected.id)) all.set(selected.id, selected);
  const allocations = Array.isArray(values.allocations) ? values.allocations.map(record) : [];
  const automaticPeriod =
    automaticAllocation &&
    selected &&
    allocations.length === 1 &&
    allocations[0].expectationId === selected.id
      ? all.get(selected.id)
      : undefined;
  const open = [...all.values()]
    .sort((a, b) => a.periodStartsOn.localeCompare(b.periodStartsOn) || a.id.localeCompare(b.id))
    .filter(
      (period) =>
        !period.voidedAt &&
        (period.outstandingAmountMinor > 0 ||
          allocations.some((row) => row.expectationId === period.id)),
    );
  const unknown = allocations.filter((row) => !all.has(scalar(row.expectationId)));
  const totals = receiptBalance(values);
  const remaining = totals.remaining;
  const next =
    remaining !== undefined && remaining > 0n
      ? open.find((period) => {
          const allocation = allocations.find((row) => row.expectationId === period.id);
          return !allocation && allocations.length >= 100
            ? false
            : BigInt(period.outstandingAmountMinor) -
                BigInt(typeof allocation?.amountMinor === "number" ? allocation.amountMinor : 0) >=
                remaining;
        })
      : undefined;
  function allocate(id: string, amount: unknown) {
    setAutomaticAllocation(false);
    onChange({
      ...values,
      allocations: [
        ...allocations.filter((row) => row.expectationId !== id),
        { expectationId: id, amountMinor: amount },
      ],
    });
  }
  function fields(keys: string[]) {
    return (
      <Fields
        schema={{
          ...schema,
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={values}
        onChange={(next) => {
          const updated = { ...record(next) };
          if (updated.paymentMethodKind !== values.paymentMethodKind) {
            delete updated.maskedReference;
            delete updated.paymentMethodLabel;
          }
          onChange(updated);
        }}
        choices={choices}
        disabled={locked}
        showChangeControls={false}
      />
    );
  }
  const selectedPeriods = open.filter((period) =>
    allocations.some((row) => row.expectationId === period.id),
  );
  const otherOpenPeriods = open.filter(
    (period) => !allocations.some((row) => row.expectationId === period.id),
  );
  const visiblePeriods = selectedPeriods.length > 0 ? selectedPeriods : open;
  const collapsiblePeriods = selectedPeriods.length > 0 ? otherOpenPeriods : [];

  function renderPeriod(period: (typeof open)[number]) {
    const row = allocations.find((item) => item.expectationId === period.id);
    const check = period.prepaidCheck;
    return (
      <div className="receipt-period" key={period.id}>
        <label>
          <input
            type="checkbox"
            checked={!!row}
            disabled={locked || (!row && allocations.length >= 100)}
            onChange={(event) => {
              if (event.target.checked) allocate(period.id, period.outstandingAmountMinor);
              else {
                setAutomaticAllocation(false);
                onChange({
                  ...values,
                  allocations: allocations.filter((item) => item.expectationId !== period.id),
                });
              }
            }}
          />
          {rentPeriodLabel(period)} — {formatUsd(cents(period.outstandingAmountMinor))} due
        </label>
        {row && (
          <Dollars
            name={`Allocation (USD) for ${rentPeriodLabel(period)}`}
            value={row.amountMinor}
            disabled={locked}
            onChange={(amount) => allocate(period.id, amount)}
          />
        )}
        {row &&
          typeof row.amountMinor === "number" &&
          row.amountMinor < period.outstandingAmountMinor && (
            <p className="field-hint">
              {formatUsd(cents(period.outstandingAmountMinor - row.amountMinor))} still due after
              this payment
            </p>
          )}
        {row && check?.status === "scheduled" && (
          <p className="receipt-scheduled-check-note">
            A prepaid check is already scheduled for this period. If this payment came from that
            check, record the deposit from the check record. If rent was paid another way, you can
            continue here.{" "}
            <Link
              to={`/money?record=check&id=${encodeURIComponent(check.id)}`}
              target="_blank"
              rel="noopener"
            >
              View prepaid check (opens in a new tab)
            </Link>
          </p>
        )}
      </div>
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Payment received">
        <h3>Payment received</h3>
        <div className="tidy-form-grid">
          <Dollars
            name="Amount (USD)"
            value={values.amountMinor}
            onChange={(amountMinor) => {
              if (
                !automaticPeriod ||
                automaticPeriod.voidedAt ||
                automaticPeriod.outstandingAmountMinor <= 0 ||
                typeof amountMinor !== "number" ||
                amountMinor <= 0
              ) {
                onChange({ ...values, amountMinor });
                return;
              }
              onChange({
                ...values,
                amountMinor,
                allocations: [
                  {
                    expectationId: automaticPeriod.id,
                    amountMinor: Math.min(amountMinor, automaticPeriod.outstandingAmountMinor),
                  },
                ],
              });
            }}
            disabled={locked}
          />
          {fields(["receivedOn", "paymentMethodKind"])}
        </div>
        {values.paymentMethodKind === "other" && fields(["otherPaymentMethodNote"])}
      </section>
      {(matchingDuplicates.length > 0 || values.duplicateConfirmed === true) && (
        <section
          className="tidy-form-section receipt-duplicate-callout"
          aria-label="Duplicate payment review"
        >
          <h3>Possible duplicate payment</h3>
          <p>
            A rent payment for this date and amount already exists on this lease. Confirm below only
            if this is a separate payment.
          </p>
          {!!matchingDuplicates.length && (
            <ul className="rent-payment-rows">
              {matchingDuplicates.map((item) => (
                <li key={item.id}>
                  {formatDate(item.receivedOn)} · {formatUsd(cents(item.amountMinor))} ·{" "}
                  {item.paymentMethodKind.replaceAll("_", " ")}
                  {item.maskedReference && ` · ${item.maskedReference}`}
                  <ul>
                    {item.allocations.map((part) => (
                      <li key={part.id}>
                        {rentPeriodLabel({
                          periodStartsOn: part.expectationPeriodStartsOn,
                          periodEndsOn: part.expectationPeriodEndsOn,
                        })}
                      </li>
                    ))}
                  </ul>
                  <Link to={`/money?record=receipt&id=${item.id}`} target="_blank" rel="noopener">
                    View receipt (opens in a new tab)
                  </Link>
                </li>
              ))}
            </ul>
          )}
          <div className="receipt-duplicate-override">
            <label>
              <input
                type="checkbox"
                checked={values.duplicateConfirmed === true}
                disabled={locked}
                onChange={(event) =>
                  onChange({
                    ...values,
                    duplicateConfirmed: event.target.checked,
                    ...(event.target.checked ? {} : { duplicateReason: undefined }),
                  })
                }
              />{" "}
              Confirm recording a separate rent payment
            </label>
            {values.duplicateConfirmed === true && fields(["duplicateReason"])}
          </div>
        </section>
      )}
      <section className="tidy-form-section" aria-label="Apply payment to rent">
        <h3>Apply payment to rent</h3>
        <div className="receipt-periods">{visiblePeriods.map(renderPeriod)}</div>
        {collapsiblePeriods.length > 0 && (
          <details className="receipt-additional-details">
            <summary>Other open rent periods ({collapsiblePeriods.length})</summary>
            <div className="receipt-periods">{collapsiblePeriods.map(renderPeriod)}</div>
          </details>
        )}
        {!open.length && <p>No open rent periods on this page.</p>}
        {remaining !== undefined && remaining > 0n && !next && !pages.hasNextPage && (
          <p className="field-hint">
            Apply the remainder across eligible periods, if available. If the current schedule
            cannot cover the full payment, review the rent schedule before recording it.
          </p>
        )}
        {unknown.map((row, index) => (
          <div className="receipt-period" key={scalar(row.expectationId)}>
            <p>
              A saved rent period is not on this page. Load more periods or review the current rent
              ledger. Your allocation is preserved.
            </p>
            <Dollars
              name={`Allocation (USD) for saved period ${index + 1}`}
              value={row.amountMinor}
              disabled={locked}
              onChange={(amount) => allocate(scalar(row.expectationId), amount)}
            />
            <button
              type="button"
              disabled={locked}
              onClick={() =>
                onChange({ ...values, allocations: allocations.filter((item) => item !== row) })
              }
            >
              Remove saved period {index + 1}
            </button>
          </div>
        ))}
        {pages.error && (
          <p role="alert">More rent periods could not be loaded. Your entries are unchanged.</p>
        )}
        {pages.hasNextPage && (
          <button
            type="button"
            disabled={locked || pages.isFetchingNextPage}
            onClick={() => void pages.fetchNextPage()}
          >
            Load more rent periods
          </button>
        )}
        <div
          className="receipt-allocation-status"
          role="region"
          aria-label="Receipt allocation totals"
          aria-live="polite"
        >
          <span
            className="record-pill"
            data-attention={remaining !== undefined && remaining !== 0n ? "true" : undefined}
          >
            {remaining === undefined
              ? "Enter amounts in USD"
              : remaining === 0n
                ? "Fully allocated"
                : remaining > 0n
                  ? `${formatUsd(cents(remaining))} not yet allocated`
                  : `Over-allocated by ${formatUsd(cents(-remaining))}`}
          </span>
          {next && (
            <button
              type="button"
              disabled={locked}
              onClick={() => {
                const row = allocations.find((row) => row.expectationId === next.id);
                allocate(
                  next.id,
                  Number(remaining) + (typeof row?.amountMinor === "number" ? row.amountMinor : 0),
                );
              }}
            >
              Allocate remaining {formatUsd(cents(remaining!))} to {rentPeriodLabel(next)}
            </button>
          )}
          {remaining !== undefined && remaining > 0n && (
            <label className="receipt-unapplied-credit-toggle">
              <input
                type="checkbox"
                checked={values.allowUnappliedCredit === true}
                disabled={locked}
                onChange={(event) =>
                  onChange({ ...values, allowUnappliedCredit: event.target.checked })
                }
              />{" "}
              Keep remaining {formatUsd(cents(remaining))} as tenant credit for future rent
            </label>
          )}
        </div>
      </section>
      <details className="tidy-form-section receipt-additional-details">
        <summary>Additional details</summary>
        <div className="receipt-additional-body">
          <div className="tidy-form-grid receipt-additional-grid">
            {fields(["paymentMethodLabel"])}
            <div className="receipt-masked-reference-field">
              {fields(["maskedReference"])}
              <p className="field-hint">
                Use * or • masking with up to 4 trailing digits (e.g. Check **** 9182).
              </p>
            </div>
            {fields(["receivedByPartyId"])}
          </div>
          <div className="receipt-additional-notes">{fields(["notes"])}</div>
        </div>
      </details>
    </div>
  );
}
