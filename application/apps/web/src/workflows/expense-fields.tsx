import { useEffect, useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { normalizeDollarString, type Choices } from "./fields";
import { moneyRecordUrl } from "./money-records";
import { readResult } from "./reads";

export function ExpenseCreateFields({
  values,
  choices,
  disabled,
  onChange,
  candidates,
}: {
  values: Record<string, unknown>;
  choices: Choices;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
  candidates: components["schemas"]["ExpenseDuplicateCandidate"][];
}) {
  const id = useId();
  const { scope } = useWorkspace();
  const [providerSearch, setProviderSearch] = useState("");
  const [search, setSearch] = useState<string>();
  const [providerCursor, setProviderCursor] = useState<string>();

  const historical =
    values.historicalEntryConfirmed === true && !!scalar(values.historicalEntryReason, "").trim();
  const propertyId = scalar(values.propertyId, "");
  const providerPartyId = scalar(values.providerPartyId, "");
  const paidByKind = scalar(values.paidByKind, "local_operator");

  const properties = useQuery({
    queryKey: scope.key("expense-property-choices", historical),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties", {
          signal,
          params: { query: { status: historical ? undefined : "active", pageSize: 100 } },
        }),
      ),
  });

  useEffect(() => {
    if (
      !propertyId &&
      !historical &&
      properties.data &&
      properties.data.items.length === 1 &&
      !properties.data.nextCursor
    ) {
      onChange({ ...values, propertyId: properties.data.items[0].id, spaceId: undefined });
    }
  }, [propertyId, historical, properties.data, onChange, values]);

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

  const preloadedProviders = useQuery({
    queryKey: scope.key("expense-provider-preload", historical),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              archiveState: historical ? "all" : "active",
              limit: 100,
            },
          },
        }),
      ),
  });
  const useProviderSearch =
    Boolean(preloadedProviders.error) || Boolean(preloadedProviders.data?.nextCursor);
  const searchedProviders = useQuery({
    queryKey: scope.key("expense-provider-search", search, historical, providerCursor),
    enabled: useProviderSearch && search !== undefined,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              search,
              archiveState: historical ? "all" : "active",
              limit: 25,
              cursor: providerCursor,
            },
          },
        }),
      ),
  });

  const payers = useQuery({
    queryKey: scope.key("expense-payer-choices", historical),
    enabled: paidByKind === "party",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { includeArchived: historical, limit: 100 } },
        }),
      ),
  });

  const visibleSpaces = (property.data?.spaces ?? []).filter(
    (space) => historical || !space.archivedAt,
  );
  const hasArchivedSelection = Boolean(
    property.data?.archivedAt ||
    property.data?.spaces.some((space) => space.id === values.spaceId && space.archivedAt),
  );
  const categoryOptions = choices.categoryId ?? [];
  const amount = scalar(values.amount);

  return (
    <div className="tidy-form-sections">
      {candidates.length > 0 && (
        <section className="tidy-form-section" aria-label="Possible duplicate expenses">
          <h3>Possible duplicate expense</h3>
          {candidates.map((item) => (
            <p key={item.id}>
              {formatDate(item.paidOn)} · {formatUsd(item.amount)} · {item.payeeName} ·{" "}
              {item.description}{" "}
              <Link to={moneyRecordUrl("expense", item.id)}>Open existing expense</Link>
            </p>
          ))}
          <button
            type="button"
            disabled={disabled}
            onClick={() => onChange({ ...values, duplicateConfirmed: true })}
          >
            Record separately
          </button>
          {values.duplicateConfirmed === true && <p>Separate payment confirmed.</p>}
        </section>
      )}

      <section className="tidy-form-section" aria-label="Expense details">
        <h3>Expense details</h3>
        <div className="tidy-form-grid">
          <div className="workflow-field">
            <label htmlFor={`${id}-property`}>Property (required)</label>
            <select
              id={`${id}-property`}
              name="propertyId"
              required
              disabled={disabled}
              value={
                properties.data?.items.some((item) => item.id === propertyId) ? propertyId : ""
              }
              onChange={(event) =>
                onChange({ ...values, propertyId: event.target.value, spaceId: undefined })
              }
            >
              <option value="">Choose a property</option>
              {properties.data?.items.map((item) => (
                <option key={item.id} value={item.id}>
                  {item.displayName}
                  {item.status === "archived" ? " · Archived" : ""}
                </option>
              ))}
            </select>
            {properties.error && (
              <p role="alert">Property choices unavailable: {properties.error.message}</p>
            )}
          </div>

          {visibleSpaces.length > 1 && (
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
            {categoryOptions.length === 0 && (
              <p className="field-hint">
                No categories yet. <Link to="/money?tab=categories">Add a category</Link>
              </p>
            )}
          </div>

          <div className="workflow-field">
            <label htmlFor={`${id}-paid-on`}>Paid on (required)</label>
            <input
              id={`${id}-paid-on`}
              name="paidOn"
              type="date"
              required
              disabled={disabled}
              value={scalar(values.paidOn)}
              onChange={(event) => onChange({ ...values, paidOn: event.target.value })}
            />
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

          <div className="workflow-field">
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
        <div className="tidy-form-grid">
          {!useProviderSearch ? (
            <div className="workflow-field">
              <label htmlFor={`${id}-provider`}>Saved provider (optional)</label>
              <select
                id={`${id}-provider`}
                name="providerPartyId"
                disabled={disabled}
                value={providerPartyId}
                onChange={(event) => {
                  const chosen = event.target.value;
                  if (chosen) {
                    onChange({ ...values, providerPartyId: chosen, payeeName: undefined });
                  } else {
                    onChange({ ...values, providerPartyId: undefined });
                  }
                }}
              >
                <option value="">None (enter merchant name)</option>
                {preloadedProviders.data?.items.map((item) => (
                  <option key={item.party.id} value={item.party.id}>
                    {item.party.displayName}
                    {item.profile.selectionStatus === "preferred"
                      ? " · Preferred"
                      : item.profile.selectionStatus === "avoid"
                        ? " · Avoid"
                        : ""}
                    {item.profile.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
              <p className="field-hint">
                <Link to="/providers?workflow=provider.create">+ New provider</Link>
              </p>
            </div>
          ) : (
            <div className="workflow-field">
              <label htmlFor={`${id}-provider-search`}>Search saved provider</label>
              <input
                id={`${id}-provider-search`}
                maxLength={240}
                disabled={disabled}
                value={providerSearch}
                onChange={(event) => setProviderSearch(event.target.value)}
              />
              <button
                type="button"
                disabled={disabled}
                onClick={() => {
                  setSearch(providerSearch);
                  setProviderCursor(undefined);
                }}
              >
                Search providers
              </button>
              {searchedProviders.data?.items.map((item) => (
                <p key={item.party.id}>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() =>
                      onChange({ ...values, providerPartyId: item.party.id, payeeName: undefined })
                    }
                  >
                    Use {item.party.displayName}
                  </button>
                </p>
              ))}
              {searchedProviders.data?.nextCursor && (
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => setProviderCursor(searchedProviders.data?.nextCursor ?? undefined)}
                >
                  More providers
                </button>
              )}
              {!!providerPartyId && (
                <button
                  type="button"
                  disabled={disabled}
                  onClick={() => onChange({ ...values, providerPartyId: undefined, payeeName: "" })}
                >
                  Clear saved provider
                </button>
              )}
            </div>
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

          <div className="workflow-field">
            <label htmlFor={`${id}-paid-by-kind`}>Paid by</label>
            <select
              id={`${id}-paid-by-kind`}
              name="paidByKind"
              disabled={disabled}
              value={paidByKind}
              onChange={(event) => {
                const nextKind = event.target.value;
                onChange({
                  ...values,
                  paidByKind: nextKind,
                  ...(nextKind === "local_operator" ? { paidByPartyId: undefined } : {}),
                });
              }}
            >
              <option value="local_operator">You</option>
              <option value="party">Person or business</option>
            </select>
          </div>

          {paidByKind === "party" && (
            <div className="workflow-field">
              <label htmlFor={`${id}-paid-by-party`}>Who paid (required)</label>
              <select
                id={`${id}-paid-by-party`}
                name="paidByPartyId"
                required
                disabled={disabled}
                value={scalar(values.paidByPartyId, "")}
                onChange={(event) => onChange({ ...values, paidByPartyId: event.target.value })}
              >
                <option value="">Choose a person or business</option>
                {payers.data?.items.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.displayName}
                    {item.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </div>
          )}
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Reference and notes">
        <h3>Reference &amp; notes</h3>
        <div className="tidy-form-grid">
          <div className="workflow-field">
            <label htmlFor={`${id}-reference`}>Reference / invoice # (optional)</label>
            <input
              id={`${id}-reference`}
              name="reference"
              maxLength={200}
              disabled={disabled}
              value={scalar(values.reference)}
              onChange={(event) =>
                onChange({ ...values, reference: event.target.value || undefined })
              }
            />
          </div>
          <div className="workflow-field">
            <label htmlFor={`${id}-notes`}>Notes (optional)</label>
            <textarea
              id={`${id}-notes`}
              name="notes"
              rows={3}
              maxLength={4000}
              disabled={disabled}
              value={scalar(values.notes)}
              onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
            />
          </div>
        </div>
      </section>

      <details
        className="tidy-form-section"
        open={hasArchivedSelection || values.historicalEntryConfirmed === true}
      >
        <summary>Historical / archived entry (optional)</summary>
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
        {categories.map(({ id, label }) => (
          <option key={id} value={id}>
            {label}
          </option>
        ))}
      </select>
      {category && (
        <>
          <label htmlFor={`${id}-reason`}>Category change reason</label>
          <textarea
            id={`${id}-reason`}
            required
            maxLength={1000}
            disabled={disabled}
            value={scalar(values.categoryChangeReason)}
            onChange={(event) => onChange({ ...values, categoryChangeReason: event.target.value })}
          />
        </>
      )}
      <label htmlFor={`${id}-notes`}>Notes</label>
      <textarea
        id={`${id}-notes`}
        name="notes"
        rows={4}
        maxLength={4000}
        disabled={disabled}
        value={scalar(values.notes)}
        onChange={(event) => onChange({ ...values, notes: event.target.value || null })}
      />
    </div>
  );
}

export function ExpenseRefundFields({
  values,
  disabled,
  onChange,
}: {
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const id = useId();
  const amount = scalar(values.amount);
  return (
    <div className="tidy-form-grid">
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
      <div className="workflow-field">
        <label htmlFor={`${id}-received-on`}>Received on (required)</label>
        <input
          id={`${id}-received-on`}
          name="receivedOn"
          type="date"
          required
          disabled={disabled}
          value={scalar(values.receivedOn)}
          onChange={(event) => onChange({ ...values, receivedOn: event.target.value })}
        />
      </div>
      <div className="workflow-field">
        <label htmlFor={`${id}-notes`}>Notes (optional)</label>
        <textarea
          id={`${id}-notes`}
          name="notes"
          rows={3}
          maxLength={4000}
          disabled={disabled}
          value={scalar(values.notes)}
          onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
        />
      </div>
    </div>
  );
}
