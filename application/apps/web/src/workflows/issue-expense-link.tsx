import { useId, useState } from "react";
import { useMutation, useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { record, scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { mutation, MutationFailure } from "../shared/mutations";
import { useWorkspace } from "../app/workspace-gate";
import { normalizeDollarString } from "./fields";
import {
  ExpenseDuplicateReview,
  expenseDuplicateConflict,
  expenseDuplicateKey,
} from "./expense-duplicate-review";
import { expensePayers } from "./expense-form-values";
import { readResult } from "./reads";
import { workChildren } from "./work-records";

type PendingExpense = {
  expenseKey: string;
  linkKey: string;
  revision: number;
  expenseId?: string;
  body?: components["schemas"]["ExpenseInput"];
  terminal?: boolean;
};

function readPendingExpense(key: string): PendingExpense | undefined {
  try {
    const stored = window.sessionStorage.getItem(key);
    if (!stored) return undefined;
    const value: unknown = JSON.parse(stored);
    const { expenseKey, linkKey, revision, expenseId } = record(value);
    if (
      typeof expenseKey === "string" &&
      typeof linkKey === "string" &&
      typeof revision === "number" &&
      Number.isSafeInteger(revision) &&
      revision >= 0 &&
      (expenseId === undefined || typeof expenseId === "string")
    )
      return {
        expenseKey,
        linkKey,
        revision,
        expenseId,
        terminal: record(value).terminal === true,
        body: record(value).body as PendingExpense["body"],
      };
  } catch {
    // The form checks storage availability again before starting a payment.
  }
  return undefined;
}

export function IssueRecordAndLinkExpense({
  issueId,
  issue,
  revision,
  onLinked,
}: {
  issueId: string;
  issue: Record<string, unknown>;
  revision: number;
  onLinked: () => void;
}) {
  const id = useId();
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();

  const propertyId = scalar(issue.propertyId);
  const issueSpaceId = scalar(issue.spaceId);
  const [spaceId, setSpaceId] = useState(issueSpaceId);
  const [showArchived, setShowArchived] = useState(false);
  const activeAssignment = workChildren(issue, "assignments").find((item) => !item.endedAt);
  const activeQuotes = workChildren(issue, "quotes").filter((item) => !item.withdrawnAt);
  const matchedQuote =
    (activeAssignment?.quoteId
      ? activeQuotes.find((item) => item.id === activeAssignment.quoteId)
      : undefined) ?? (activeQuotes.length === 1 ? activeQuotes[0] : undefined);

  const [categoryId, setCategoryId] = useState("");
  const [paidOn, setPaidOn] = useState<string>();
  const [amount, setAmount] = useState(() =>
    matchedQuote?.amountMinor != null ? (Number(matchedQuote.amountMinor) / 100).toFixed(2) : "",
  );
  const [description, setDescription] = useState(() => scalar(issue.summary));
  const [providerPartyId, setProviderPartyId] = useState(() =>
    scalar(activeAssignment?.providerPartyId),
  );
  const [payeeName, setPayeeName] = useState("");
  const [paidByKind, setPaidByKind] = useState<"local_operator" | "party">("local_operator");
  const [paidByPartyId, setPaidByPartyId] = useState("");
  const [reference, setReference] = useState("");
  const [notes, setNotes] = useState("");
  const [duplicateReview, setDuplicateReview] =
    useState<ReturnType<typeof expenseDuplicateConflict>>();
  const [confirmedReview, setConfirmedReview] = useState<string>();
  const pendingKey = `epm:issue-expense:${scope.workspaceId}:${issueId}`;
  const [pending, setPending] = useState(() => readPendingExpense(pendingKey));
  const [formError, setFormError] = useState<string>();

  function remember(attempt: PendingExpense) {
    try {
      window.sessionStorage.setItem(pendingKey, JSON.stringify(attempt));
    } catch {
      throw new Error("Allow browser session storage to safely resume this payment after reload.");
    }
    setPending(attempt);
  }

  function clearPending() {
    window.sessionStorage.removeItem(pendingKey);
    setPending(undefined);
  }

  function changePayment(
    change: Partial<{ paidOn: string; amount: string; providerPartyId: string; payeeName: string }>,
  ) {
    const payment = { propertyId, paidOn: effectivePaidOn, amount, providerPartyId, payeeName };
    const next = { ...payment, ...change };
    if (expenseDuplicateKey(payment) !== expenseDuplicateKey(next) && duplicateReview) {
      setDuplicateReview(undefined);
      setConfirmedReview(undefined);
      setFormError(undefined);
    }
    if (change.paidOn !== undefined) {
      setPaidOn(next.paidOn);
      if (!expensePayers(property.data, next.paidOn).some((payer) => payer.id === paidByPartyId))
        setPaidByPartyId("");
    }
    setAmount(next.amount);
    setProviderPartyId(next.providerPartyId);
    setPayeeName(next.payeeName);
  }

  const categories = useQuery({
    queryKey: scope.key("issue-expense-categories", showArchived),
    enabled: !pending,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expense-categories", {
          signal,
          params: { query: { includeArchived: showArchived } },
        }),
      ),
  });

  const [search, setSearch] = useState("");
  const [retryPayment, setRetryPayment] = useState(false);
  const providers = useInfiniteQuery({
    queryKey: scope.key("issue-expense-providers", showArchived, search),
    initialPageParam: undefined as string | undefined,

    enabled: !pending,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              cursor: pageParam,
              search: search.trim() || undefined,
              archiveState: showArchived ? "all" : "active",
              limit: 100,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const providerOptions: {
    party: { id: string; displayName: string };
    profile: { archivedAt?: string | null };
  }[] = providers.data?.pages.flatMap((p) => p.items) ?? [];
  const selectedProvider = useQuery({
    queryKey: scope.key("issue-expense-selected", providerPartyId),
    enabled:
      !!providerPartyId && !pending && !providerOptions.some((p) => p.party.id === providerPartyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers/{party_id}", {
          signal,
          params: { path: { party_id: providerPartyId }, query: { includeArchived: true } },
        }),
      ),
  });
  if (
    selectedProvider.data?.party.id === providerPartyId &&
    !providerOptions.some((p) => p.party.id === providerPartyId)
  )
    providerOptions.unshift(selectedProvider.data);
  const missingProvider =
    !!providerPartyId && !providerOptions.some((p) => p.party.id === providerPartyId);
  const property = useQuery({
    queryKey: scope.key("portfolio-record", propertyId),
    enabled: !pending && Boolean(propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  const propertyToday = property.data?.effectiveLocalDate;
  const effectivePaidOn = paidOn ?? propertyToday ?? "";
  const payerOptions = expensePayers(property.data, effectivePaidOn);
  const futureDate = Boolean(propertyToday && effectivePaidOn > propertyToday);
  const archivedReference = Boolean(
    categories.data?.some((item) => item.id === categoryId && item.archivedAt) ||
    property.data?.archivedAt ||
    property.data?.spaces.some((space) => space.id === spaceId && space.archivedAt) ||
    providerOptions.some((item) => item.party.id === providerPartyId && item.profile.archivedAt),
  );
  const [historicalReason, setHistoricalReason] = useState("");

  const submit = useMutation({
    mutationFn: async () => {
      scope.requireWrite();
      let attempt = pending;
      if (!attempt) {
        const normalizedAmount = normalizeDollarString(amount);
        if (!categoryId) throw new Error("Choose an expense category.");
        if (!effectivePaidOn) throw new Error("Choose the date paid.");
        if (futureDate) throw new Error("Paid date cannot be in the future for the property.");
        if (archivedReference && !historicalReason.trim())
          throw new Error("Enter a reason for the historical expense.");
        if (!/^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$/.test(normalizedAmount))
          throw new Error("Enter a valid dollar amount (for example, 150 or 150.00).");
        if (!description.trim()) throw new Error("Enter a description for the expense.");
        if (missingProvider) throw new Error("Review the selected provider before saving.");
        if (!providerPartyId && !payeeName.trim())
          throw new Error("Choose a saved provider or enter a merchant / payee name.");
        if (paidByKind === "party" && !paidByPartyId)
          throw new Error("Choose who paid for this expense.");

        attempt = { expenseKey: crypto.randomUUID(), linkKey: crypto.randomUUID(), revision };
        const body: components["schemas"]["ExpenseInput"] = {
          propertyId,
          ...(spaceId ? { spaceId } : {}),
          categoryId,
          paidOn: effectivePaidOn,
          amount: normalizedAmount,
          currencyCode: "USD",
          description: description.trim(),
          paidByKind,
          ...(paidByKind === "party" ? { paidByPartyId } : {}),
          ...(providerPartyId ? { providerPartyId } : { payeeName: payeeName.trim() }),
          ...(reference.trim() ? { reference: reference.trim() } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
          duplicateConfirmed: !!confirmedReview,
          duplicateReviewToken: confirmedReview,
          historicalEntryConfirmed: archivedReference,
          ...(archivedReference ? { historicalEntryReason: historicalReason.trim() } : {}),
          expectedRevision: 0,
          idempotencyKey: attempt.expenseKey,
        };
        attempt = { ...attempt, body };
        remember(attempt);
        try {
          const created = await mutation(async () => {
            const response = await api.POST("/api/expenses", { body });
            const duplicate = expenseDuplicateConflict(response.error);
            if (duplicate) {
              setDuplicateReview(duplicate);
              setConfirmedReview(undefined);
            }
            return response;
          });
          attempt = { ...attempt, body: undefined, expenseId: created.id };
          remember(attempt);
        } catch (error) {
          if (error instanceof MutationFailure && !error.outcomeUnknown) clearPending();
          throw error;
        }
      }

      let expenseId = attempt.expenseId;
      if (!expenseId) {
        const response = await api.GET("/api/finance/command-operations/{idempotency_key}", {
          params: { path: { idempotency_key: attempt.expenseKey } },
        });
        if (response.response.status === 404) {
          const body = attempt.body;
          if (!body || body.idempotencyKey !== attempt.expenseKey || body.propertyId !== propertyId)
            throw new Error(
              "No payment found. The original details are unavailable. Review Money before continuing.",
            );
          if (!retryPayment) {
            setRetryPayment(true);
            throw new Error("No payment found. Retry the original payment with the same details.");
          }
          try {
            const created = await mutation(() => api.POST("/api/expenses", { body }));
            expenseId = created.id;
          } catch (error) {
            if (
              error instanceof MutationFailure &&
              !error.outcomeUnknown &&
              [400, 422].includes(error.status)
            ) {
              clearPending();
              setRetryPayment(false);
            }
            throw error;
          }
        } else {
          const receipt = readResult(response);
          if (receipt.scopeKind !== "expense" || receipt.action !== "record_expense")
            throw new Error("The original payment could not be confirmed.");
          expenseId = receipt.scopeId;
        }
        attempt = { ...attempt, body: undefined, expenseId };
        remember(attempt);
      }

      scope.requireWrite();
      const { linkKey, revision: linkRevision } = attempt;
      try {
        await mutation(() =>
          api.POST("/api/maintenance-issues/{issue_id}/expense-links", {
            params: { path: { issue_id: issueId } },
            body: {
              expenseId,
              expectedRevision: linkRevision,
              idempotencyKey: linkKey,
              confirmed: false,
            },
          }),
        );
      } catch (error) {
        if (error instanceof MutationFailure && error.problem.code === "stale_revision") {
          const latest = Number(error.problem.currentRevision);
          if (Number.isSafeInteger(latest) && latest > linkRevision) {
            remember({ ...attempt, linkKey: crypto.randomUUID(), revision: latest });
            throw new Error("The issue changed. Try linking the recorded payment again.");
          }
        }
        if (
          error instanceof MutationFailure &&
          !error.outcomeUnknown &&
          [400, 404, 409, 422].includes(error.status)
        )
          remember({ ...attempt, terminal: true });
        throw error;
      }
      clearPending();
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scope.key("work-record", "issue", issueId) });
      onLinked();
    },
    onError: (error) => {
      setFormError(error.message);
    },
  });

  const disabled = !scope.canWrite || submit.isPending;

  if (pending)
    return (
      <section className="tidy-form-section" aria-label="Resume linking a payment">
        <p role="status">
          {pending.terminal
            ? "The payment is saved in Money. You can close this failed link without removing the payment."
            : pending.expenseId
              ? "Payment recorded in Money. Finish linking it to this issue."
              : "The payment needs checking. Check the original attempt before recording another payment."}
        </p>
        {formError && <p role="alert">{formError}</p>}
        <div className="workflow-actions-inline">
          {pending.expenseId && (
            <Link to={`/money?record=expense&id=${pending.expenseId}`}>View recorded expense</Link>
          )}
          {pending.terminal && pending.expenseId && (
            <button
              disabled={disabled}
              onClick={() => {
                clearPending();
                onLinked();
              }}
            >
              Close without linking
            </button>
          )}
          <button
            type="button"
            disabled={disabled}
            onClick={() => {
              setFormError(undefined);
              submit.mutate();
            }}
          >
            {submit.isPending
              ? "Finishing payment link…"
              : pending.expenseId
                ? "Retry linking recorded payment"
                : retryPayment
                  ? "Retry original payment"
                  : "Check recorded payment"}
          </button>
        </div>
      </section>
    );

  return (
    <form
      className="command-editor"
      aria-label="Record and link expense"
      onSubmit={(event) => {
        event.preventDefault();
        setFormError(undefined);
        submit.mutate();
      }}
    >
      <h2>Record and link expense</h2>
      {formError && (
        <div role="alert" className="form-feedback">
          <strong>Couldn’t complete this action</strong>
          <p>{formError}</p>
        </div>
      )}

      {duplicateReview && (
        <ExpenseDuplicateReview
          candidates={duplicateReview.candidates}
          confirmed={confirmedReview === duplicateReview.reviewToken}
          onConfirm={
            disabled
              ? undefined
              : () => {
                  setConfirmedReview(duplicateReview.reviewToken);
                  setFormError(undefined);
                }
          }
        />
      )}

      <div className="tidy-form-sections">
        <section className="tidy-form-section" aria-label="Payment details">
          <h3>Payment details</h3>
          <div className="tidy-form-grid">
            {issueSpaceId && (
              <div className="workflow-field">
                <label htmlFor={`${id}-space`}>Rental</label>
                <select
                  id={`${id}-space`}
                  value={spaceId}
                  disabled={disabled}
                  onChange={(event) => setSpaceId(event.target.value)}
                >
                  <option value="">Whole property</option>
                  <option value={issueSpaceId}>
                    {property.data?.spaces.find((item) => item.id === issueSpaceId)?.displayName ??
                      "Issue rental"}
                  </option>
                </select>
              </div>
            )}
            <div className="workflow-field">
              <label htmlFor={`${id}-category`}>Category (required)</label>
              <select
                id={`${id}-category`}
                required
                disabled={disabled}
                value={categoryId}
                onChange={(event) => setCategoryId(event.target.value)}
              >
                <option value="">Choose a category</option>
                {categories.data?.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.displayName}
                    {item.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
              {categories.data?.length === 0 && (
                <p className="field-hint">
                  No categories yet. <Link to="/money?tab=categories">Add a category</Link>
                </p>
              )}
            </div>

            <div className="workflow-field">
              <label htmlFor={`${id}-paid-on`}>Paid on (required)</label>
              <input
                id={`${id}-paid-on`}
                type="date"
                required
                disabled={disabled}
                value={effectivePaidOn}
                max={propertyToday}
                aria-invalid={futureDate}
                onChange={(event) => changePayment({ paidOn: event.target.value })}
              />
            </div>

            <div className="workflow-field">
              <label htmlFor={`${id}-amount`}>Amount (USD) (required)</label>
              <input
                id={`${id}-amount`}
                type="text"
                inputMode="decimal"
                required
                disabled={disabled}
                placeholder="0.00"
                value={amount}
                onChange={(event) => changePayment({ amount: event.target.value })}
                onBlur={() => {
                  if (amount.trim()) {
                    const normalized = normalizeDollarString(amount);
                    if (normalized !== amount) setAmount(normalized);
                  }
                }}
              />
            </div>

            <div className="workflow-field">
              <label htmlFor={`${id}-description`}>Description (required)</label>
              <input
                id={`${id}-description`}
                required
                maxLength={500}
                disabled={disabled}
                value={description}
                onChange={(event) => setDescription(event.target.value)}
              />
            </div>
          </div>
        </section>

        <section className="tidy-form-section" aria-label="Payee and payer">
          <h3>Payee &amp; payer</h3>
          <div className="tidy-form-grid">
            <div className="workflow-field">
              <label>
                Find provider
                <input type="search" value={search} onChange={(e) => setSearch(e.target.value)} />
              </label>
              {providers.hasNextPage && (
                <button type="button" onClick={() => void providers.fetchNextPage()}>
                  More providers
                </button>
              )}
              {providers.isError && (
                <button type="button" onClick={() => void providers.refetch()}>
                  Retry providers
                </button>
              )}
              {missingProvider && (
                <p role="alert">Check the assigned provider or choose another before saving.</p>
              )}
              <label htmlFor={`${id}-provider`}>Saved provider (optional)</label>
              <select
                id={`${id}-provider`}
                disabled={disabled}
                value={providerPartyId}
                onChange={(event) => {
                  changePayment({
                    providerPartyId: event.target.value,
                    ...(event.target.value ? { payeeName: "" } : {}),
                  });
                }}
              >
                {missingProvider && (
                  <option value={providerPartyId}>Assigned provider unavailable</option>
                )}
                <option value="">None (enter merchant name)</option>
                {providerOptions.map((item) => (
                  <option key={item.party.id} value={item.party.id}>
                    {item.party.displayName}
                    {item.profile.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </div>

            {!providerPartyId && (
              <div className="workflow-field">
                <label htmlFor={`${id}-payee`}>Merchant / payee name (required)</label>
                <input
                  id={`${id}-payee`}
                  required
                  maxLength={200}
                  disabled={disabled}
                  placeholder="e.g. Home Depot"
                  value={payeeName}
                  onChange={(event) => changePayment({ payeeName: event.target.value })}
                />
              </div>
            )}

            <div className="workflow-field">
              <label htmlFor={`${id}-paid-by-kind`}>Paid by</label>
              <select
                id={`${id}-paid-by-kind`}
                disabled={disabled}
                value={paidByKind}
                onChange={(event) => {
                  const next = event.target.value as "local_operator" | "party";
                  setPaidByKind(next);
                  if (next === "local_operator") setPaidByPartyId("");
                }}
              >
                <option value="local_operator">You</option>
                <option value="party">Property owner</option>
              </select>
            </div>

            {paidByKind === "party" && (
              <div className="workflow-field">
                <label htmlFor={`${id}-paid-by-party`}>Who paid (required)</label>
                <select
                  id={`${id}-paid-by-party`}
                  required
                  disabled={disabled}
                  value={paidByPartyId}
                  onChange={(event) => setPaidByPartyId(event.target.value)}
                >
                  <option value="">Choose a person or business</option>
                  {payerOptions.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name}
                      {item.archived ? " · Archived" : ""}
                    </option>
                  ))}
                </select>
              </div>
            )}
          </div>
        </section>

        <label className="field-hint">
          <input
            type="checkbox"
            checked={showArchived}
            disabled={disabled}
            onChange={(event) => {
              setShowArchived(event.target.checked);
              if (!event.target.checked) {
                if (categories.data?.some((item) => item.id === categoryId && item.archivedAt))
                  setCategoryId("");
                if (
                  providerOptions.some(
                    (item) => item.party.id === providerPartyId && item.profile.archivedAt,
                  )
                )
                  changePayment({ providerPartyId: "" });
              }
            }}
          />{" "}
          Show archived categories and providers
        </label>
        {archivedReference && (
          <div className="workflow-field">
            <label htmlFor={`${id}-historical`}>
              Why are you recording against an archived record?
            </label>
            <input
              id={`${id}-historical`}
              required
              maxLength={1000}
              value={historicalReason}
              onChange={(event) => setHistoricalReason(event.target.value)}
            />
          </div>
        )}
        <details className="tidy-form-section">
          <summary>Reference and notes</summary>
          <div className="tidy-form-grid">
            <div className="workflow-field">
              <label htmlFor={`${id}-reference`}>Reference / invoice # (optional)</label>
              <input
                id={`${id}-reference`}
                maxLength={200}
                disabled={disabled}
                value={reference}
                onChange={(event) => setReference(event.target.value)}
              />
            </div>
            <div className="workflow-field">
              <label htmlFor={`${id}-notes`}>Notes (optional)</label>
              <textarea
                id={`${id}-notes`}
                rows={3}
                maxLength={4000}
                disabled={disabled}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
            </div>
          </div>
        </details>
      </div>

      <div className="workflow-actions-inline" role="group" aria-label="Form actions">
        <button type="submit" disabled={disabled || missingProvider}>
          {submit.isPending ? "Recording & linking…" : "Record & link expense"}
        </button>
      </div>
    </form>
  );
}
