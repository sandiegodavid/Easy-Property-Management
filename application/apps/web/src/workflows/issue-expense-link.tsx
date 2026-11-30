import { useId, useRef, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { useWorkspace } from "../app/workspace-gate";
import { normalizeDollarString } from "./fields";
import { readResult } from "./reads";
import { workChildren } from "./work-records";

function localTodayIso() {
  return new Date(Date.now() - new Date().getTimezoneOffset() * 60_000).toISOString().slice(0, 10);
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
  const spaceId = scalar(issue.spaceId) || undefined;
  const activeAssignment = workChildren(issue, "assignments").find((item) => !item.endedAt);
  const activeQuotes = workChildren(issue, "quotes").filter((item) => !item.withdrawnAt);
  const matchedQuote =
    (activeAssignment?.quoteId
      ? activeQuotes.find((item) => item.id === activeAssignment.quoteId)
      : undefined) ?? (activeQuotes.length === 1 ? activeQuotes[0] : undefined);

  const [categoryId, setCategoryId] = useState("");
  const [paidOn, setPaidOn] = useState(localTodayIso);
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
  const [duplicateConfirmed, setDuplicateConfirmed] = useState(false);
  const [createdExpenseId, setCreatedExpenseId] = useState<string>();
  const [formError, setFormError] = useState<string>();

  const expenseKeyRef = useRef<string>(crypto.randomUUID());
  const linkKeyRef = useRef<string>(crypto.randomUUID());

  const categories = useQuery({
    queryKey: scope.key("issue-expense-categories"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expense-categories", {
          signal,
          params: { query: { includeArchived: false } },
        }),
      ),
  });

  const providers = useQuery({
    queryKey: scope.key("issue-expense-providers"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: { query: { archiveState: "active", limit: 100 } },
        }),
      ),
  });

  const payers = useQuery({
    queryKey: scope.key("issue-expense-payers"),
    enabled: paidByKind === "party",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { includeArchived: false, limit: 100 } },
        }),
      ),
  });

  const submit = useMutation({
    mutationFn: async () => {
      let expenseId = createdExpenseId;
      if (!expenseId) {
        const normalizedAmount = normalizeDollarString(amount);
        if (!categoryId) throw new Error("Choose an expense category.");
        if (!paidOn) throw new Error("Choose the date paid.");
        if (!/^(?:0|[1-9][0-9]{0,7})\.[0-9]{2}$/.test(normalizedAmount))
          throw new Error("Enter a valid dollar amount (for example, 150 or 150.00).");
        if (!description.trim()) throw new Error("Enter a description for the expense.");
        if (!providerPartyId && !payeeName.trim())
          throw new Error("Choose a saved provider or enter a merchant / payee name.");
        if (paidByKind === "party" && !paidByPartyId)
          throw new Error("Choose who paid for this expense.");

        const body: components["schemas"]["ExpenseInput"] = {
          propertyId,
          ...(spaceId ? { spaceId } : {}),
          categoryId,
          paidOn,
          amount: normalizedAmount,
          currencyCode: "USD",
          description: description.trim(),
          paidByKind,
          ...(paidByKind === "party" ? { paidByPartyId } : {}),
          ...(providerPartyId ? { providerPartyId } : { payeeName: payeeName.trim() }),
          ...(reference.trim() ? { reference: reference.trim() } : {}),
          ...(notes.trim() ? { notes: notes.trim() } : {}),
          duplicateConfirmed,
          historicalEntryConfirmed: false,
          expectedRevision: 0,
          idempotencyKey: expenseKeyRef.current,
        };
        const created = readResult(await api.POST("/api/expenses", { body }));
        expenseId = created.id;
        setCreatedExpenseId(expenseId);
      }

      readResult(
        await api.POST("/api/maintenance-issues/{issue_id}/expense-links", {
          params: { path: { issue_id: issueId } },
          body: {
            expenseId,
            expectedRevision: revision,
            idempotencyKey: linkKeyRef.current,
          },
        }),
      );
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

  return (
    <form
      onSubmit={(event) => {
        event.preventDefault();
        setFormError(undefined);
        submit.mutate();
      }}
    >
      {formError && (
        <div role="alert" className="form-feedback">
          <strong>Couldn’t complete this action</strong>
          <p>{formError}</p>
          {createdExpenseId && (
            <p>
              The payment was already recorded in Money. Click below to finish linking it without
              creating a duplicate.
            </p>
          )}
          {!createdExpenseId && formError.toLowerCase().includes("duplicate") && (
            <label>
              <input
                type="checkbox"
                checked={duplicateConfirmed}
                disabled={disabled}
                onChange={(event) => {
                  setDuplicateConfirmed(event.target.checked);
                  expenseKeyRef.current = crypto.randomUUID();
                }}
              />{" "}
              Confirm this is a separate payment (not a duplicate)
            </label>
          )}
        </div>
      )}

      <div className="tidy-form-sections">
        <section className="tidy-form-section" aria-label="Payment details">
          <h3>Payment details</h3>
          <div className="tidy-form-grid">
            <div className="workflow-field">
              <label htmlFor={`${id}-category`}>Category (required)</label>
              <select
                id={`${id}-category`}
                required
                disabled={disabled || Boolean(createdExpenseId)}
                value={categoryId}
                onChange={(event) => setCategoryId(event.target.value)}
              >
                <option value="">Choose a category</option>
                {categories.data?.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.displayName}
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
                disabled={disabled || Boolean(createdExpenseId)}
                value={paidOn}
                onChange={(event) => setPaidOn(event.target.value)}
              />
            </div>

            <div className="workflow-field">
              <label htmlFor={`${id}-amount`}>Amount (USD) (required)</label>
              <input
                id={`${id}-amount`}
                type="text"
                inputMode="decimal"
                required
                disabled={disabled || Boolean(createdExpenseId)}
                placeholder="0.00"
                value={amount}
                onChange={(event) => setAmount(event.target.value)}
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
                disabled={disabled || Boolean(createdExpenseId)}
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
              <label htmlFor={`${id}-provider`}>Saved provider (optional)</label>
              <select
                id={`${id}-provider`}
                disabled={disabled || Boolean(createdExpenseId)}
                value={providerPartyId}
                onChange={(event) => {
                  setProviderPartyId(event.target.value);
                  if (event.target.value) setPayeeName("");
                }}
              >
                <option value="">None (enter merchant name)</option>
                {providers.data?.items.map((item) => (
                  <option key={item.party.id} value={item.party.id}>
                    {item.party.displayName}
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
                  disabled={disabled || Boolean(createdExpenseId)}
                  placeholder="e.g. Home Depot"
                  value={payeeName}
                  onChange={(event) => setPayeeName(event.target.value)}
                />
              </div>
            )}

            <div className="workflow-field">
              <label htmlFor={`${id}-paid-by-kind`}>Paid by</label>
              <select
                id={`${id}-paid-by-kind`}
                disabled={disabled || Boolean(createdExpenseId)}
                value={paidByKind}
                onChange={(event) => {
                  const next = event.target.value as "local_operator" | "party";
                  setPaidByKind(next);
                  if (next === "local_operator") setPaidByPartyId("");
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
                  required
                  disabled={disabled || Boolean(createdExpenseId)}
                  value={paidByPartyId}
                  onChange={(event) => setPaidByPartyId(event.target.value)}
                >
                  <option value="">Choose a person or business</option>
                  {payers.data?.items.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.displayName}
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
                maxLength={200}
                disabled={disabled || Boolean(createdExpenseId)}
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
                disabled={disabled || Boolean(createdExpenseId)}
                value={notes}
                onChange={(event) => setNotes(event.target.value)}
              />
            </div>
          </div>
        </section>
      </div>

      <div className="workflow-actions-inline">
        <button type="submit" disabled={disabled}>
          {submit.isPending
            ? createdExpenseId
              ? "Linking payment…"
              : "Recording & linking…"
            : createdExpenseId
              ? "Retry linking recorded payment"
              : "Record & link expense"}
        </button>
      </div>
    </form>
  );
}
