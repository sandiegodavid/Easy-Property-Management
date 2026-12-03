import { useEffect, useId, useMemo, useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { normalizeDollarString, type Choices } from "./fields";
import { readResult } from "./reads";
import { MoneyFacts } from "./money-presentation";
import {
  expensePayers,
  expenseRefundAmountProblem,
  expenseRefundDateProblem,
  expenseRefundMatches,
} from "./expense-form-values";

export function ExpenseCreateFields({
  values,
  choices,
  openSetup,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  choices: Choices;
  openSetup: (kind: "category" | "provider") => void;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const id = useId();
  const { scope } = useWorkspace();
  const [providerInput, setProviderInput] = useState("");
  const [providerQuery, setProviderQuery] = useState("");
  const [showArchived, setShowArchived] = useState(false);
  const automaticPaidOn = useRef<string | undefined>(undefined);
  const historical = showArchived || values.historicalEntryConfirmed === true;
  const propertyId = scalar(values.propertyId, "");
  const providerPartyId = scalar(values.providerPartyId, "");
  const paidByKind = scalar(values.paidByKind, "local_operator");
  const paidByPartyId = scalar(values.paidByPartyId, "");

  useEffect(() => {
    const timer = setTimeout(() => setProviderQuery(providerInput.trim()), 200);
    return () => clearTimeout(timer);
  }, [providerInput]);

  const properties = useInfiniteQuery({
    queryKey: scope.key("expense-property-choices", historical),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/properties", {
          signal,
          params: {
            query: {
              status: historical ? undefined : "active",
              pageSize: 100,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const propertyItems = useMemo(
    () => [
      ...new Map(
        (properties.data?.pages ?? [])
          .flatMap((page) => page.items)
          .map((item) => [item.id, item] as const),
      ).values(),
    ],
    [properties.data?.pages],
  );

  useEffect(() => {
    if (
      !propertyId &&
      !historical &&
      propertyItems.length === 1 &&
      !properties.hasNextPage &&
      !properties.isPending
    ) {
      onChange({ ...values, propertyId: propertyItems[0].id, spaceId: undefined });
    }
  }, [
    propertyId,
    historical,
    propertyItems,
    properties.hasNextPage,
    properties.isPending,
    onChange,
    values,
  ]);

  const property = useQuery({
    queryKey: scope.key("expense-selected-property", propertyId),
    enabled: /^[0-9a-f-]{36}$/.test(propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });

  const paidOn = scalar(values.paidOn);
  const propertyToday = property.data?.effectiveLocalDate;
  const payerOptions = expensePayers(property.data, paidOn);
  useEffect(() => {
    if (
      disabled ||
      !propertyToday ||
      (values.paidOn !== undefined && values.paidOn !== automaticPaidOn.current) ||
      propertyToday === paidOn
    )
      return;
    automaticPaidOn.current = propertyToday;
    onChange({ ...values, paidOn: propertyToday });
  }, [disabled, onChange, paidOn, propertyToday, values]);

  const selectedProvider = useQuery({
    queryKey: scope.key("expense-selected-provider", providerPartyId),
    enabled: /^[0-9a-f-]{36}$/.test(providerPartyId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers/{party_id}", {
          signal,
          params: { path: { party_id: providerPartyId }, query: { includeArchived: true } },
        }),
      ),
  });

  const searchedProviders = useInfiniteQuery({
    queryKey: scope.key("expense-provider-search", providerQuery, historical),
    enabled: providerQuery.length > 0,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              search: providerQuery,
              archiveState: historical ? "all" : "active",
              limit: 25,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const providerMatches = (searchedProviders.data?.pages ?? []).flatMap((page) => page.items);

  const visibleSpaces = (property.data?.spaces ?? []).filter(
    (space) => historical || !space.archivedAt,
  );
  const hasArchivedSelection = Boolean(
    choices.categoryId?.some((option) => option.id === values.categoryId && option.historical) ||
    property.data?.archivedAt ||
    property.data?.spaces.some((space) => space.id === values.spaceId && space.archivedAt) ||
    selectedProvider.data?.profile.archivedAt,
  );
  const categoryOptions = (choices.categoryId ?? []).filter(
    (option) => !option.historical || historical || option.id === values.categoryId,
  );
  const futureDate = Boolean(propertyToday && paidOn > propertyToday);
  const amount = scalar(values.amount);

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Expense details">
        <h3>Expense details</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-property`}>Property (required)</label>
            <select
              id={`${id}-property`}
              name="propertyId"
              required
              disabled={disabled}
              value={propertyId}
              onChange={(event) =>
                onChange({
                  ...values,
                  propertyId: event.target.value,
                  spaceId: undefined,
                  paidByPartyId: undefined,
                })
              }
            >
              <option value="">Choose a property</option>
              {propertyId && !propertyItems.some((item) => item.id === propertyId) && (
                <option value={propertyId}>
                  {property.data?.displayName ?? "Selected property"}
                </option>
              )}
              {propertyItems.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.displayName}
                  {item.status === "archived" ? " · Archived" : ""}
                </option>
              ))}
            </select>
            {properties.hasNextPage && (
              <p className="field-hint">
                <button
                  type="button"
                  disabled={disabled || properties.isFetchingNextPage}
                  onClick={() => void properties.fetchNextPage()}
                >
                  {properties.isFetchingNextPage ? "Loading more…" : "Load more properties"}
                </button>
              </p>
            )}
            {properties.error && (
              <p role="alert">Property choices unavailable: {properties.error.message}</p>
            )}
          </div>

          {visibleSpaces.length > 0 && (
            <div className="workflow-field">
              <label htmlFor={`${id}-space`}>Space (optional)</label>
              <select
                id={`${id}-space`}
                name="spaceId"
                disabled={disabled}
                value={scalar(values.spaceId, "")}
                onChange={(event) =>
                  onChange({ ...values, spaceId: event.target.value || undefined })
                }
              >
                <option value="">Whole property</option>
                {visibleSpaces.map((space) => (
                  <option key={space.id} value={space.id}>
                    {space.displayName}
                    {space.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </div>
          )}

          <div className="workflow-field">
            <label htmlFor={`${id}-category`}>Category (required)</label>
            <select
              id={`${id}-category`}
              name="categoryId"
              required
              disabled={disabled}
              value={scalar(values.categoryId, "")}
              onChange={(event) => onChange({ ...values, categoryId: event.target.value })}
            >
              <option value="">Choose a category</option>
              {categoryOptions.map((option) => (
                <option key={option.id} value={option.id}>
                  {option.label}
                </option>
              ))}
            </select>
            <p className="field-hint">
              <button type="button" disabled={disabled} onClick={() => openSetup("category")}>
                Add a category
              </button>
            </p>
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-paid-on`}>Paid on (required)</label>
            <input
              id={`${id}-paid-on`}
              name="paidOn"
              type="date"
              required
              disabled={disabled}
              value={paidOn}
              max={propertyToday}
              aria-invalid={futureDate}
              aria-describedby={futureDate ? `${id}-paid-on-help` : undefined}
              onChange={(event) => {
                automaticPaidOn.current = undefined;
                const date = event.target.value;
                const payerStillEligible = expensePayers(property.data, date).some(
                  (payer) => payer.id === paidByPartyId,
                );
                onChange({
                  ...values,
                  paidOn: date,
                  paidByPartyId: payerStillEligible ? paidByPartyId : undefined,
                });
              }}
            />
            {futureDate && (
              <p id={`${id}-paid-on-help`}>Use a date on or before {formatDate(propertyToday!)}.</p>
            )}
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-amount`}>Amount (USD) (required)</label>
            <input
              id={`${id}-amount`}
              name="amount"
              type="text"
              inputMode="decimal"
              required
              disabled={disabled}
              placeholder="0.00"
              value={amount}
              onChange={(event) => onChange({ ...values, amount: event.target.value })}
              onBlur={() => {
                if (amount.trim()) {
                  const normalized = normalizeDollarString(amount);
                  if (normalized !== amount) onChange({ ...values, amount: normalized });
                }
              }}
            />
          </div>

          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-description`}>Description (required)</label>
            <input
              id={`${id}-description`}
              name="description"
              required
              maxLength={500}
              disabled={disabled}
              placeholder="e.g. Water heater replacement"
              value={scalar(values.description)}
              onChange={(event) => onChange({ ...values, description: event.target.value })}
            />
          </div>
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Payee and payer">
        <h3>Payee &amp; payer</h3>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="deposit-party-card">
            <div className="deposit-party-card-header">
              <strong>Paid to (payee)</strong>
              {providerPartyId && (
                <span className="deposit-party-selected">
                  <span className="record-pill">
                    {selectedProvider.data?.party.displayName ?? "Saved provider"}
                    {selectedProvider.data?.profile.archivedAt ? " · Archived" : ""}
                  </span>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onChange({ ...values, providerPartyId: undefined, payeeName: "" })
                    }
                  >
                    Clear
                  </button>
                </span>
              )}
            </div>
            <div className="workflow-field">
              <label htmlFor={`${id}-provider-search`}>Saved provider (optional)</label>
              <input
                id={`${id}-provider-search`}
                type="search"
                maxLength={240}
                disabled={disabled}
                placeholder="Type a provider name to search…"
                value={providerInput}
                onChange={(event) => setProviderInput(event.target.value)}
              />
            </div>
            {providerQuery.length > 0 &&
              searchedProviders.isFetching &&
              !searchedProviders.isFetchingNextPage && <p role="status">Searching providers…</p>}
            {searchedProviders.error && (
              <p role="alert">Provider search unavailable: {searchedProviders.error.message}</p>
            )}
            {providerQuery.length > 0 &&
              !searchedProviders.isPending &&
              providerMatches.length === 0 && <p className="field-hint">No matching providers.</p>}
            {providerQuery.length > 0 && providerMatches.length > 0 && (
              <div className="comm-search-hits">
                {providerMatches.map((item) => (
                  <button
                    key={item.party.id}
                    type="button"
                    disabled={disabled || providerPartyId === item.party.id}
                    onClick={() => {
                      onChange({
                        ...values,
                        providerPartyId: item.party.id,
                        payeeName: undefined,
                      });
                      setProviderInput("");
                      setProviderQuery("");
                    }}
                  >
                    {providerPartyId === item.party.id
                      ? `${item.party.displayName} (selected)`
                      : `Use ${item.party.displayName}`}
                    {item.profile.selectionStatus === "preferred"
                      ? " · Preferred"
                      : item.profile.selectionStatus === "avoid"
                        ? " · Avoid"
                        : ""}
                    {item.profile.archivedAt ? " · Archived" : ""}
                  </button>
                ))}
              </div>
            )}
            {providerQuery.length > 0 && searchedProviders.hasNextPage && (
              <p className="field-hint">
                <button
                  type="button"
                  disabled={disabled || searchedProviders.isFetchingNextPage}
                  onClick={() => void searchedProviders.fetchNextPage()}
                >
                  {searchedProviders.isFetchingNextPage ? "Loading more…" : "More providers"}
                </button>
              </p>
            )}
            {!providerPartyId && (
              <div className="workflow-field">
                <label htmlFor={`${id}-payee`}>Merchant / payee name (required)</label>
                <input
                  id={`${id}-payee`}
                  name="payeeName"
                  required
                  maxLength={200}
                  disabled={disabled}
                  placeholder="e.g. Home Depot"
                  value={scalar(values.payeeName)}
                  onChange={(event) => onChange({ ...values, payeeName: event.target.value })}
                />
              </div>
            )}
            <p className="field-hint">
              <button type="button" disabled={disabled} onClick={() => openSetup("provider")}>
                Add a provider
              </button>
            </p>
          </div>

          <div className="deposit-party-card">
            <div className="workflow-field">
              <label htmlFor={`${id}-paid-by`}>Paid by</label>
              <select
                id={`${id}-paid-by`}
                disabled={disabled}
                required
                value={paidByKind === "party" ? paidByPartyId : "local_operator"}
                onChange={(event) =>
                  onChange({
                    ...values,
                    paidByKind:
                      event.target.value === "local_operator" ? "local_operator" : "party",
                    paidByPartyId:
                      event.target.value === "local_operator" ? undefined : event.target.value,
                  })
                }
              >
                <option value="local_operator">You</option>
                {paidByKind === "party" &&
                  !payerOptions.some((payer) => payer.id === paidByPartyId) && (
                    <option value="">Choose an eligible owner</option>
                  )}
                {payerOptions.map((payer) => (
                  <option key={payer.id} value={payer.id}>
                    {payer.name}
                    {payer.archived ? " · Archived" : ""}
                  </option>
                ))}
              </select>
              <p className="field-hint">Owner choices are based on the paid date.</p>
            </div>
          </div>
        </div>
      </section>

      <details className="tidy-form-section">
        <summary>Reference and notes</summary>
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-reference`}>Reference / invoice # (optional)</label>
            <input
              id={`${id}-reference`}
              name="reference"
              maxLength={200}
              disabled={disabled}
              placeholder="Invoice #, receipt #, or check #"
              value={scalar(values.reference)}
              onChange={(event) =>
                onChange({ ...values, reference: event.target.value || undefined })
              }
            />
          </div>
          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-notes`}>Notes (optional)</label>
            <textarea
              id={`${id}-notes`}
              name="notes"
              rows={3}
              maxLength={4000}
              disabled={disabled}
              placeholder="Optional notes about this expense…"
              value={scalar(values.notes)}
              onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
            />
          </div>
        </div>
      </details>

      <details
        className="tidy-form-section"
        open={hasArchivedSelection || values.historicalEntryConfirmed === true ? true : undefined}
      >
        <summary>Historical / archived entry (optional)</summary>
        <label>
          <input
            type="checkbox"
            checked={showArchived}
            disabled={disabled}
            onChange={(event) => setShowArchived(event.target.checked)}
          />{" "}
          Show archived properties, rentals, categories and providers
        </label>
        {hasArchivedSelection && (
          <p role="alert">
            Archived selection detected: confirm the historical entry and provide a reason before
            saving.
          </p>
        )}
        <label>
          <input
            type="checkbox"
            disabled={disabled}
            checked={values.historicalEntryConfirmed === true}
            onChange={(event) =>
              onChange({
                ...values,
                historicalEntryConfirmed: event.target.checked,
                ...(!event.target.checked ? { historicalEntryReason: undefined } : {}),
              })
            }
          />{" "}
          Record against an archived property, category, or provider
        </label>
        {values.historicalEntryConfirmed === true && (
          <div className="workflow-field">
            <label htmlFor={`${id}-historical-reason`}>Historical entry reason (required)</label>
            <input
              id={`${id}-historical-reason`}
              name="historicalEntryReason"
              required
              maxLength={1000}
              disabled={disabled}
              value={scalar(values.historicalEntryReason)}
              onChange={(event) =>
                onChange({ ...values, historicalEntryReason: event.target.value })
              }
            />
          </div>
        )}
      </details>
    </div>
  );
}

export function ExpensePatchFields({
  values,
  currentCategory,
  categories,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  currentCategory: string;
  categories: Choices[string];
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const id = useId();
  const category = scalar(values.categoryId);
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Expense category and notes">
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-category`}>Expense category</label>
            <select
              id={`${id}-category`}
              value={category}
              disabled={disabled}
              onChange={(event) =>
                onChange({
                  ...values,
                  categoryId: event.target.value || undefined,
                  categoryChangeReason: undefined,
                })
              }
            >
              <option value="">Keep {currentCategory}</option>
              {categories.map(({ id: categoryId, label }) => (
                <option key={categoryId} value={categoryId}>
                  {label}
                </option>
              ))}
            </select>
          </div>
          {category && (
            <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
              <label htmlFor={`${id}-reason`}>Category change reason</label>
              <textarea
                id={`${id}-reason`}
                required
                rows={2}
                maxLength={1000}
                disabled={disabled}
                placeholder="Explain why the expense category is being changed…"
                value={scalar(values.categoryChangeReason)}
                onChange={(event) =>
                  onChange({ ...values, categoryChangeReason: event.target.value })
                }
              />
              <p className="field-hint">Required when changing the category.</p>
            </div>
          )}
          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-notes`}>Notes</label>
            <textarea
              id={`${id}-notes`}
              name="notes"
              rows={4}
              maxLength={4000}
              disabled={disabled}
              placeholder="Optional notes about this expense…"
              value={scalar(values.notes)}
              onChange={(event) => onChange({ ...values, notes: event.target.value || null })}
            />
          </div>
        </div>
      </section>
    </div>
  );
}

export function ExpenseRefundFields({
  values,
  expense,
  refunds,
  propertyToday,
  replacingRefund,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  expense: Record<string, unknown>;
  refunds: Record<string, unknown>[];
  propertyToday?: string;
  replacingRefund?: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const id = useId();
  const amount = scalar(values.amount);
  const remainingRefundable = scalar(expense.netAmount, "0.00");
  const receivedOn = scalar(values.receivedOn);
  const paidOn = scalar(expense.paidOn);
  const dateProblem = receivedOn && expenseRefundDateProblem(receivedOn, paidOn, propertyToday);
  const amountProblem = amount && expenseRefundAmountProblem(amount, remainingRefundable);
  const matches = expenseRefundMatches(values, refunds);
  const canPreview = amount && !amountProblem;
  const entered = Number(normalizeDollarString(amount));
  const remainingAfter = (Number(remainingRefundable) - entered).toFixed(2);
  const refundedAfter = (Number(scalar(expense.activeRefundedAmount, "0.00")) + entered).toFixed(2);
  const canFullRefund = Number(remainingRefundable) > 0;
  function changeRefund(changes: Record<string, unknown>) {
    onChange({ ...values, ...changes, duplicateConfirmed: false });
  }
  return (
    <div className="tidy-form-sections">
      {replacingRefund && (
        <section className="tidy-form-section" aria-label="Replacement refund context">
          <p className="field-hint">
            Replacing voided refund of{" "}
            <strong>{formatUsd(scalar(replacingRefund.amount, "0.00"))}</strong>
            {replacingRefund.receivedOn
              ? ` originally received on ${formatDate(scalar(replacingRefund.receivedOn))}`
              : ""}
            .
          </p>
        </section>
      )}
      <section className="tidy-form-section" aria-label="Refund details">
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-amount`}>Refund amount (USD) (required)</label>
            <input
              id={`${id}-amount`}
              name="amount"
              type="text"
              inputMode="decimal"
              required
              disabled={disabled}
              placeholder="0.00"
              aria-invalid={Boolean(amountProblem)}
              aria-describedby={amountProblem ? `${id}-amount-error` : undefined}
              value={amount}
              onChange={(event) => changeRefund({ amount: event.target.value })}
              onBlur={() => {
                if (amount.trim()) {
                  const normalized = normalizeDollarString(amount);
                  if (normalized !== amount) onChange({ ...values, amount: normalized });
                }
              }}
            />
            {amountProblem && <p id={`${id}-amount-error`}>{amountProblem}</p>}
            {canFullRefund && (
              <p className="field-hint">
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => changeRefund({ amount: remainingRefundable })}
                >
                  Use remaining balance ({formatUsd(remainingRefundable)})
                </button>
              </p>
            )}
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-received-on`}>Received on (required)</label>
            <input
              id={`${id}-received-on`}
              name="receivedOn"
              type="date"
              required
              disabled={disabled}
              value={receivedOn}
              min={paidOn || undefined}
              max={propertyToday}
              aria-invalid={Boolean(dateProblem)}
              aria-describedby={dateProblem ? `${id}-date-error` : undefined}
              onChange={(event) => changeRefund({ receivedOn: event.target.value })}
            />
            {dateProblem && <p id={`${id}-date-error`}>{dateProblem}</p>}
          </div>
          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-notes`}>Notes (optional)</label>
            <textarea
              id={`${id}-notes`}
              name="notes"
              rows={3}
              maxLength={4000}
              disabled={disabled}
              placeholder="Optional notes about this refund…"
              value={scalar(values.notes)}
              onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
            />
          </div>
        </div>
      </section>
      {matches.length > 0 && (
        <section className="tidy-form-section" aria-label="Matching refunds">
          <h3>Matching refunds</h3>
          <ul>
            {matches.map((refund) => (
              <li key={scalar(refund.id)}>
                <Link
                  to={`/money?record=expense&id=${scalar(expense.id)}#expense-refund-${scalar(refund.id)}`}
                >
                  {formatDate(scalar(refund.receivedOn))} · {formatUsd(scalar(refund.amount))}
                </Link>
                {refund.notes ? ` · ${scalar(refund.notes)}` : ""}
              </li>
            ))}
          </ul>
          <label>
            <input
              type="checkbox"
              disabled={disabled}
              checked={values.duplicateConfirmed === true}
              onChange={(event) =>
                onChange({ ...values, duplicateConfirmed: event.target.checked })
              }
            />{" "}
            I confirm this is a separate refund
          </label>
        </section>
      )}
      <section className="tidy-form-section" aria-label="Refund impact">
        <h3>Refund impact</h3>
        <MoneyFacts
          value={{
            amount: expense.amount,
            alreadyRefunded: expense.activeRefundedAmount,
            remainingRefundable,
            netAmount: expense.netAmount,
            ...(canPreview ? { refundedAfter, remainingAfter, netAfter: remainingAfter } : {}),
          }}
          fields={[
            "amount",
            "alreadyRefunded",
            "remainingRefundable",
            "netAmount",
            ...(canPreview ? ["refundedAfter", "remainingAfter", "netAfter"] : []),
          ]}
          labels={{
            amount: "Paid",
            alreadyRefunded: "Already refunded",
            remainingRefundable: "Refundable now",
            netAmount: "Net expense now",
            refundedAfter: "Refunded after saving",
            remainingAfter: "Refundable after saving",
            netAfter: "Net expense after saving",
          }}
        />
      </section>
    </div>
  );
}

export function ExpenseCategoryFields({
  values,
  creating = false,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  creating?: boolean;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const id = useId();
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Category details">
        <div className="tidy-form-grid tidy-form-grid--two-col">
          <div className="workflow-field">
            <label htmlFor={`${id}-name`}>Display name{creating ? " (required)" : ""}</label>
            <input
              id={`${id}-name`}
              name="displayName"
              required={creating}
              maxLength={100}
              disabled={disabled}
              placeholder="e.g. Repairs & Maintenance"
              value={scalar(values.displayName)}
              onChange={(event) => onChange({ ...values, displayName: event.target.value })}
            />
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-order`}>List order (optional)</label>
            <input
              id={`${id}-order`}
              name="displayOrder"
              type="number"
              min={0}
              max={10000}
              disabled={disabled}
              placeholder="0"
              value={values.displayOrder == null ? "" : scalar(values.displayOrder)}
              onChange={(event) =>
                onChange({
                  ...values,
                  displayOrder: event.target.value === "" ? undefined : Number(event.target.value),
                })
              }
            />
            <p className="field-hint">Lower numbers appear first in category dropdowns.</p>
          </div>
          <div className="workflow-field" style={{ gridColumn: "1 / -1" }}>
            <label htmlFor={`${id}-description`}>Description (optional)</label>
            <textarea
              id={`${id}-description`}
              name="description"
              rows={3}
              maxLength={1000}
              disabled={disabled}
              placeholder="What kinds of expenses belong in this category?"
              value={scalar(values.description)}
              onChange={(event) =>
                onChange({
                  ...values,
                  description: event.target.value || (creating ? undefined : null),
                })
              }
            />
          </div>
        </div>
      </section>
    </div>
  );
}
