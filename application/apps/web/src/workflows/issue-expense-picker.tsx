import { useEffect, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { formatDate, formatUsd } from "../shared/presentation";
import { normalizeDollarString } from "./fields";
import { readResult } from "./reads";

export function IssueExpensePicker({
  issue,
  values,
  disabled,
  onChange,
}: {
  issue: Record<string, unknown>;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const propertyId = scalar(issue.propertyId);
  const spaceId = scalar(issue.spaceId) || undefined;
  const expenseId = scalar(values.expenseId);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [paidOn, setPaidOn] = useState("");
  const [amount, setAmount] = useState("");
  const normalized = normalizeDollarString(amount);
  const validAmount = !amount || (/^\d{1,8}\.\d{2}$/.test(normalized) && Number(normalized) > 0);
  useEffect(() => {
    const timer = setTimeout(() => setQuery(search.trim()), 250);
    return () => clearTimeout(timer);
  }, [search]);
  const expenses = useInfiniteQuery({
    queryKey: scope.key("issue-linkable-expenses", propertyId, spaceId, query, paidOn, normalized),
    initialPageParam: undefined as string | undefined,
    enabled: !!propertyId && validAmount,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/expenses", {
          signal,
          params: {
            query: {
              propertyId,
              spaceId,
              includePropertyWide: !!spaceId,
              withoutMaintenanceLink: true,
              search: query || undefined,
              paidFrom: paidOn || undefined,
              paidTo: paidOn || undefined,
              exactAmount: amount ? normalized : undefined,
              pageSize: 25,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const options = expenses.data?.pages.flatMap((page) => page.items) ?? [];
  const selected = useQuery({
    queryKey: scope.key("money-record", "expense", expenseId),
    enabled: !!expenseId && !options.some((item) => item.id === expenseId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expenses/{expense_id}", {
          signal,
          params: { path: { expense_id: expenseId } },
        }),
      ),
  });
  const selectedLabel = selected.data
    ? `${selected.data.payeeName} · ${formatDate(selected.data.paidOn)} · ${formatUsd(selected.data.amount)}`
    : "Previously selected expense";
  return (
    <section className="tidy-form-section" aria-label="Find a paid expense">
      <div className="tidy-form-grid">
        <label>
          Search by payee or description
          <input
            type="search"
            value={search}
            maxLength={200}
            disabled={disabled}
            onChange={(event) => setSearch(event.target.value)}
          />
        </label>
        <label>
          Paid on
          <input
            type="date"
            value={paidOn}
            disabled={disabled}
            onChange={(event) => setPaidOn(event.target.value)}
          />
        </label>
        <label>
          Amount (USD)
          <input
            inputMode="decimal"
            value={amount}
            disabled={disabled}
            aria-invalid={!validAmount}
            onChange={(event) => setAmount(event.target.value)}
          />
        </label>
      </div>
      <label>
        Expense (required)
        <select
          required
          disabled={disabled}
          value={expenseId}
          onChange={(event) =>
            onChange({ ...values, expenseId: event.target.value || undefined, confirmed: false })
          }
        >
          <option value="">Choose an expense</option>
          {expenseId && !options.some((item) => item.id === expenseId) && (
            <option value={expenseId}>{selectedLabel}</option>
          )}
          {options.map((item) => (
            <option key={item.id} value={item.id}>
              {item.payeeName} · {formatDate(item.paidOn)} · {formatUsd(item.amount)}
            </option>
          ))}
        </select>
      </label>
      {Boolean(values.replacesLinkId) && (
        <label>
          <input
            type="checkbox"
            disabled={disabled}
            checked={values.confirmed === true}
            onChange={(event) => onChange({ ...values, confirmed: event.target.checked })}
          />{" "}
          Transfer the link to this replacement expense
        </label>
      )}
      <p className="field-hint">Shows unlinked, active expenses for this property and rental.</p>
      {!validAmount && <p role="status">Enter an amount in dollars to filter expenses.</p>}
      {expenses.isFetching && <p role="status">Loading expenses…</p>}
      {expenses.isSuccess && validAmount && options.length === 0 && (
        <p>No eligible expenses match.</p>
      )}
      {expenses.isError && (
        <p role="alert">
          Expenses are unavailable.{" "}
          <button type="button" onClick={() => void expenses.refetch()}>
            Retry loading expenses
          </button>
        </p>
      )}
      {expenses.hasNextPage && validAmount && (
        <button
          type="button"
          disabled={expenses.isFetching}
          onClick={() => void expenses.fetchNextPage()}
        >
          Load more expenses
        </button>
      )}
    </section>
  );
}
