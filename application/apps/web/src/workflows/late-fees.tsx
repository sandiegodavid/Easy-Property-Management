import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import {
  useInfiniteQuery,
  useQuery,
  useQueryClient,
  type QueryClient,
} from "@tanstack/react-query";
import { useLocation, useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import { FilterBarSheet, FilterChip, StickyActionBar } from "@epm/ui";
import type { components } from "@epm/contracts/generated";
import { scalar } from "@epm/contracts/workflows";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { managedHostedMode } from "../app/hosted-session-state";
import { useWorkspace } from "../app/workspace-gate";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { isStorageQuotaRejection, MutationFailure, normalizeApiError } from "../shared/mutations";
import { claimHostedDraftLease, recoveryApi } from "../shared/recovery";
import {
  cents,
  comparePropertyNames,
  MONEY_PAGE_SIZE,
  MoneyFacts,
  rentPeriodLabel,
} from "./money-presentation";
import { SavedItem } from "./saved-item";
import {
  MONEY_DIRECTORY_PAGE_SIZE,
  MoneyPropertyPages,
  readMoneyPropertyContexts,
  MoneyResultsPager,
} from "./money-property-pages";

import { dollarCents } from "./receipt-fields";
import { readResult } from "./reads";
import { MoneyPropertySelect } from "./money-named-filters";

type Policy = components["schemas"]["LateFeePolicyListItemResponse"];
type AssessmentListItem = components["schemas"]["LateFeeAssessmentListItemResponse"];
type AssessmentSummary = Omit<AssessmentListItem, "periodStartsOn" | "periodEndsOn">;
type AssessmentDetail = components["schemas"]["LateFeeAssessmentDetailResponse"];
type FormulaKind = Policy["formulaKind"];
type CalculationBasis = Policy["calculationBasis"];
type RoundingMode = Policy["roundingMode"];
type PaymentMethodKind = components["schemas"]["RecordLateFeeReceiptInput"]["paymentMethodKind"];
type FeeAllocation = { assessmentId: string; amountMinor: number };

function assessmentOption(fee: AssessmentListItem) {
  const period =
    fee.periodStartsOn && fee.periodEndsOn
      ? rentPeriodLabel({ periodStartsOn: fee.periodStartsOn, periodEndsOn: fee.periodEndsOn })
      : `As of ${formatDate(fee.asOfDate)}`;
  return [
    fee.propertyName,
    fee.rentalName,
    period,
    `Accrued ${formatDate(fee.accrualStartsOn)}–${formatDate(fee.accrualEndsOn)}`,
    `${usd(fee.remainingBalanceMinor)} open`,
  ]
    .filter(Boolean)
    .join(" · ");
}

function useOpenFeeTargets(leaseId: string, enabled = true) {
  const { scope } = useWorkspace();
  return useInfiniteQuery({
    queryKey: scope.key("open-fee-payment-targets", leaseId),
    enabled,
    initialPageParam: undefined as string | undefined,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments", {
          signal,
          params: { query: { leaseId, settlementStatus: "open", pageSize: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
}

function FeeTargetReadStatus({ query }: { query: ReturnType<typeof useOpenFeeTargets> }) {
  return (
    <>
      {query.isPending && <p role="status">Loading unpaid late fees…</p>}
      {query.isError && (
        <p role="alert">
          Couldn’t load unpaid late fees.{" "}
          <button type="button" onClick={() => void query.refetch()}>
            Retry loading late fees
          </button>
        </p>
      )}
    </>
  );
}

function ExtraFeeAllocations({
  items,
  allocations,
  primaryId,
  onChange,
  disabled,
}: {
  items: AssessmentListItem[];
  allocations: FeeAllocation[];
  primaryId: string;
  onChange: (allocations: FeeAllocation[]) => void;
  disabled: boolean;
}) {
  const [adding, setAdding] = useState(false);
  const choices = items.filter(
    (fee) => fee.id !== primaryId && !allocations.some((line) => line.assessmentId === fee.id),
  );
  return (
    <fieldset className="late-fee-action-wide combined-receipt-wide">
      <legend>Additional fee allocations</legend>
      {allocations.map((line) => {
        const fee = items.find((item) => item.id === line.assessmentId);
        return (
          <div key={line.assessmentId}>
            <label>
              {fee ? assessmentOption(fee) : "Assessment no longer available"} · allocation USD
              <input
                type="number"
                inputMode="decimal"
                min="0.01"
                step="0.01"
                max={fee ? fee.remainingBalanceMinor / 100 : undefined}
                value={line.amountMinor ? line.amountMinor / 100 : ""}
                required
                disabled={disabled}
                onChange={(event) => {
                  const amountMinor = dollarCents(event.target.value) ?? 0;
                  onChange(
                    allocations.map((item) =>
                      item.assessmentId === line.assessmentId ? { ...item, amountMinor } : item,
                    ),
                  );
                }}
              />
            </label>
            <button
              type="button"
              disabled={disabled}
              onClick={() =>
                onChange(allocations.filter((item) => item.assessmentId !== line.assessmentId))
              }
            >
              Remove allocation
            </button>
          </div>
        );
      })}
      {adding && choices.length > 0 ? (
        <label>
          Additional assessed late fee
          <select
            value=""
            disabled={disabled}
            onChange={(event) => {
              const fee = choices.find((item) => item.id === event.target.value);
              if (!fee) return;
              onChange([
                ...allocations,
                { assessmentId: fee.id, amountMinor: fee.remainingBalanceMinor },
              ]);
              setAdding(false);
            }}
          >
            <option value="">Choose a fee</option>
            {choices.map((fee) => (
              <option key={fee.id} value={fee.id}>
                {assessmentOption(fee)}
              </option>
            ))}
          </select>
        </label>
      ) : (
        choices.length > 0 && (
          <button type="button" disabled={disabled} onClick={() => setAdding(true)}>
            Add fee allocation
          </button>
        )
      )}
    </fieldset>
  );
}

function validFeeAllocations(allocations: FeeAllocation[], items: AssessmentListItem[]) {
  return allocations.every((line) => {
    const fee = items.find((item) => item.id === line.assessmentId);
    return fee && line.amountMinor > 0 && line.amountMinor <= fee.remainingBalanceMinor;
  });
}

const PAYMENT_STATUS_LABELS: Record<AssessmentSummary["settlementStatus"], string> = {
  paid: "Paid",
  partially_paid: "Partially paid",
  unpaid: "Unpaid",
  waived: "Waived",
  voided: "Voided",
};

const FORMULA_LABELS: Record<FormulaKind, string> = {
  fixed_flat: "Fixed flat fee",
  percentage_once: "Percentage once",
  daily_flat: "Daily flat fee",
  fixed_plus_daily_flat: "Initial flat + daily flat",
};

const BASIS_LABELS: Record<CalculationBasis, string> = {
  unpaid_rent_at_grace_end: "Unpaid rent at grace end",
  current_unpaid_rent: "Current unpaid rent",
  scheduled_rent: "Scheduled rent",
};

const PAYMENT_METHODS: { value: PaymentMethodKind; label: string }[] = [
  { value: "check", label: "Check" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "automatic_bank_payment", label: "Automatic bank payment (external)" },
  { value: "online_payment", label: "Online payment" },
  { value: "cash", label: "Cash" },
  { value: "other", label: "Other" },
];

const SAFE_MASKED_REFERENCE_PATTERN = /^(?:[A-Za-z][A-Za-z ]{0,59} )?[•*]{2,}(?:[ -]?[0-9]{1,4})?$/;
const MASKED_REFERENCE_ERROR =
  "Masked reference must use * or • masking with at most 4 trailing digits (for example, Check **** 9182 or •••• 9182).";

const lateFeeSubmissionTitles: Partial<Record<string, string>> = {
  "finance.late_fee_policy.create": "Save late-fee policy",
  "finance.late_fee_policy.void": "Void late-fee policy",
  "finance.late_fee_assessment.create": "Assess late fee",
  "finance.late_fee_assessment.waive": "Waive late fee",
  "finance.late_fee_assessment.void": "Void assessment",
  "finance.late_fee_lease_waiver.create": "Waive late fees for lease",
  "finance.late_fee_lease_waiver.revoke": "Resume automatic late fees",
  "finance.late_fee_receipt.create": "Record late-fee payment",
  "finance.late_fee_receipt.void": "Void late-fee payment",
  "finance.combined_receipt.create": "Record combined payment",
};

interface ActiveAttempt {
  recordId: string;
  revision: number;
  attemptKey: string;
}

async function fetchAllRecoveryRecords(
  signal?: AbortSignal,
): Promise<components["schemas"]["RecoveryPage"]["items"]> {
  const all: components["schemas"]["RecoveryPage"]["items"] = [];
  let cursor: string | undefined;
  for (let pageCount = 0; pageCount < 20; pageCount += 1) {
    const page: components["schemas"]["RecoveryPage"] = readResult(
      await api.GET("/api/operator/recovery", {
        signal,
        params: { query: { limit: 50, cursor } },
      }),
    );
    all.push(...page.items);
    if (!page.nextCursor) break;
    cursor = page.nextCursor;
  }
  return all;
}

function invalidateLateFeeBalances(
  queryClient: QueryClient,
  scope: ReturnType<typeof useWorkspace>["scope"],
) {
  for (const view of [
    "home",
    "home-attention",
    "home-items",
    "outstanding-late-fees",
    "outstanding-report-totals",
    "open-fee-payment-targets",
    "late-fee-assessment-detail",
  ]) {
    void queryClient.invalidateQueries({ queryKey: scope.key(view) });
  }
}

function useOpsRecoveryCommand(
  leaseId: string,
  formKey: components["schemas"]["RecoveryInput"]["formKey"],
  label: string,
  onRecovered: (recovery: components["schemas"]["RecoveryResponse"]) => void,
) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const submitting = useRef(false);
  const activeAttemptRef = useRef<ActiveAttempt | null>(null);
  const [status, setStatus] = useState<"editing" | "submitting" | "rejected" | "outcome_unknown">(
    "editing",
  );
  const [errorMessage, setErrorMessage] = useState<string | null>(null);

  const recoveryQuery = useQuery({
    queryKey: scope.key("lease-late-fee-recovery", leaseId),
    retry: false,
    queryFn: ({ signal }) => fetchAllRecoveryRecords(signal),
  });

  const unresolvedAttempt =
    status === "submitting"
      ? null
      : ((recoveryQuery.data ?? []).find(
          (item) =>
            item.sourceKind === "lease" &&
            item.sourceId === leaseId &&
            item.formKey === formKey &&
            item.status === "outcome_unknown",
        ) ?? null);

  const isOutcomeUnknown = status === "outcome_unknown" || unresolvedAttempt !== null;
  const recoveryCheckFailed = Boolean(recoveryQuery.error);

  async function execute<T>({
    expectedRevision,
    recoveryPayload,
    dispatch,
  }: {
    expectedRevision: number;
    recoveryPayload: Record<string, unknown>;
    dispatch: (
      idempotencyKey: string,
      headers?: Record<string, string>,
    ) => Promise<{ data?: T; error?: unknown; response: Response }>;
  }): Promise<{ ok: true; data?: T; attemptKey: string } | { ok: false; error?: unknown }> {
    if (status === "outcome_unknown" || activeAttemptRef.current !== null || unresolvedAttempt) {
      setErrorMessage(
        `A previous "${label}" submission has an unknown outcome. Check the committed outcome before submitting again.`,
      );
      return { ok: false };
    }
    if (submitting.current) return { ok: false };
    submitting.current = true;
    try {
      setStatus("submitting");
      // Exhaust all pages of live OPS-001 state before starting a new attempt; fail closed on error.
      try {
        const liveItems = await fetchAllRecoveryRecords();
        const livePending = liveItems.find(
          (item) =>
            item.sourceKind === "lease" &&
            item.sourceId === leaseId &&
            item.formKey === formKey &&
            item.status === "outcome_unknown",
        );
        if (livePending) {
          void queryClient.invalidateQueries({
            queryKey: scope.key("lease-late-fee-recovery", leaseId),
          });
          setStatus("outcome_unknown");
          setErrorMessage(
            `A previous "${label}" submission has an unknown outcome. Check the committed outcome before submitting again.`,
          );
          return { ok: false };
        }
      } catch {
        setStatus("rejected");
        setErrorMessage(
          "Unable to verify whether a previous submission is still pending. Retry once recovery checks are available.",
        );
        return { ok: false };
      }
      setErrorMessage(null);
      const recordId = crypto.randomUUID();
      const attemptKey = crypto.randomUUID();
      let prepared: components["schemas"]["RecoveryResponse"];
      let leaseToken: string | undefined;
      try {
        leaseToken = await claimHostedDraftLease(recordId, 0);
        const saved = await recoveryApi.save(
          recordId,
          {
            formKey,
            schemaVersion: 1,
            sourceKind: "lease",
            sourceId: leaseId,
            baseSourceRevision: String(expectedRevision),
            expectedRevision: 0,
            idempotencyKey: crypto.randomUUID(),
            payload: recoveryPayload,
          },
          leaseToken,
        );
        prepared = await recoveryApi.prepare(
          recordId,
          {
            expectedRevision: saved.revision,
            idempotencyKey: crypto.randomUUID(),
            attemptKey,
          },
          leaseToken,
        );
      } catch (error) {
        setStatus("rejected");
        setErrorMessage(extractApiError(error));
        return { ok: false, error };
      }

      const dispatchedKey = prepared.attemptKey ?? attemptKey;
      activeAttemptRef.current = {
        recordId: prepared.id,
        revision: prepared.revision,
        attemptKey: dispatchedKey,
      };

      try {
        const dispatchHeaders = leaseToken
          ? { "X-EPM-Draft-Lease": leaseToken, "X-EPM-Prepared-Form": prepared.id }
          : undefined;
        const response = await dispatch(dispatchedKey, dispatchHeaders);
        if (response.error) {
          const problem = normalizeApiError(response.response.status, response.error);
          if (
            response.response.status >= 500 &&
            !isStorageQuotaRejection(response.response.status, problem.code)
          ) {
            throw new Error(problem.message);
          }
          try {
            const editable = await recoveryApi.returnToEditing(
              prepared.id,
              {
                expectedRevision: prepared.revision,
                idempotencyKey: crypto.randomUUID(),
              },
              leaseToken,
            );
            await recoveryApi.discard(
              prepared.id,
              {
                expectedRevision: editable.revision,
                idempotencyKey: crypto.randomUUID(),
              },
              leaseToken,
            );
          } catch {
            // Non-fatal cleanup; server remains authoritative.
          }
          activeAttemptRef.current = null;
          void queryClient.invalidateQueries({
            queryKey: scope.key("lease-late-fee-recovery", leaseId),
          });
          setStatus("rejected");
          if (problem.code === "finance_revision_conflict") {
            await Promise.all(
              [
                "lease-late-fee-policies",
                "lease-late-fee-waiver",
                "late-fee-assessment-detail",
                "combined-receipt-open-rent",
                "open-fee-payment-targets",
                "money-record",
              ].map((view) => queryClient.invalidateQueries({ queryKey: scope.key(view) })),
            );
          }
          setErrorMessage(extractApiError(response.error));
          return { ok: false, error: response.error };
        }
        try {
          await recoveryApi.reconcile(
            prepared.id,
            {
              expectedRevision: prepared.revision,
              idempotencyKey: crypto.randomUUID(),
            },
            leaseToken,
          );
        } catch {
          // Finance already committed; OPS record will reconcile cleanly if checked later.
        }
        activeAttemptRef.current = null;
        queryClient.setQueryData<components["schemas"]["RecoveryMetadata"][]>(
          scope.key("lease-late-fee-recovery", leaseId),
          (previous) => previous?.filter((item) => item.id !== prepared.id),
        );
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setStatus("editing");
        setErrorMessage(null);
        invalidateLateFeeBalances(queryClient, scope);
        return { ok: true, data: response.data, attemptKey: dispatchedKey };
      } catch {
        setStatus("outcome_unknown");
        setErrorMessage(
          `The response for "${label}" was lost. Check the committed outcome before retrying to avoid duplicates.`,
        );
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        return { ok: false };
      }
    } finally {
      submitting.current = false;
    }
  }

  async function checkOutcome() {
    const active =
      activeAttemptRef.current ??
      (unresolvedAttempt
        ? {
            recordId: unresolvedAttempt.id,
            revision: unresolvedAttempt.revision,
            attemptKey: "",
          }
        : null);
    if (!active) return;
    setErrorMessage(null);
    let leaseToken: string | undefined;
    try {
      leaseToken = await claimHostedDraftLease(active.recordId, active.revision, true);
      const reconciled = await recoveryApi.reconcile(
        active.recordId,
        {
          expectedRevision: active.revision,
          idempotencyKey: crypto.randomUUID(),
        },
        leaseToken,
      );
      if (reconciled.status === "reconciled") {
        activeAttemptRef.current = null;
        setStatus("editing");
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        invalidateLateFeeBalances(queryClient, scope);
        onRecovered(reconciled);
        return;
      }
      if (reconciled.status === "active" || reconciled.status === "outcome_unknown") {
        const editable =
          reconciled.status === "outcome_unknown"
            ? await recoveryApi.returnToEditing(
                active.recordId,
                {
                  expectedRevision: reconciled.revision,
                  idempotencyKey: crypto.randomUUID(),
                },
                leaseToken,
              )
            : reconciled;
        await recoveryApi.discard(
          active.recordId,
          {
            expectedRevision: editable.revision,
            idempotencyKey: crypto.randomUUID(),
          },
          leaseToken,
        );
        activeAttemptRef.current = null;
        setStatus("editing");
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setErrorMessage(
          "No committed operation was found for this attempt. You may safely retry or cancel.",
        );
        return;
      }
      activeAttemptRef.current = {
        ...active,
        revision: reconciled.revision,
      };
      setErrorMessage("Outcome is still pending reconciliation. Try checking again.");
    } catch (error) {
      if (error instanceof MutationFailure && error.status === 409) {
        try {
          const editable = await recoveryApi.returnToEditing(
            active.recordId,
            {
              expectedRevision: active.revision,
              idempotencyKey: crypto.randomUUID(),
            },
            leaseToken,
          );
          await recoveryApi.discard(
            active.recordId,
            {
              expectedRevision: editable.revision,
              idempotencyKey: crypto.randomUUID(),
            },
            leaseToken,
          );
          activeAttemptRef.current = null;
          setStatus("editing");
          void queryClient.invalidateQueries({
            queryKey: scope.key("lease-late-fee-recovery", leaseId),
          });
          setErrorMessage(
            "No committed operation was found for this attempt. You may safely retry or cancel.",
          );
          return;
        } catch {
          // Fall through to generic connectivity error.
        }
      }
      setErrorMessage("Could not reach the server to check the committed outcome. Try again.");
    }
  }

  return {
    status: isOutcomeUnknown ? ("outcome_unknown" as const) : status,
    unresolvedAttempt,
    recoveryCheckFailed,
    retryRecoveryCheck: () => void recoveryQuery.refetch(),
    errorMessage:
      errorMessage ??
      (unresolvedAttempt
        ? `A previous "${label}" submission has an unknown outcome. Check the committed outcome before submitting again.`
        : recoveryCheckFailed
          ? "Unable to verify pending recovery operations. Retry before submitting."
          : null),
    setErrorMessage,
    execute,
    checkOutcome,
  };
}

function useAutoLateFeeSync({
  leaseId,
  propertyId,
  rentExpectationId,
  enabled = true,
  triggerKey = "",
  onCreated,
}: {
  leaseId?: string;
  propertyId?: string;
  rentExpectationId?: string;
  enabled?: boolean;
  triggerKey?: string;
  onCreated: () => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const onCreatedRef = useRef(onCreated);
  const [attempt, setAttempt] = useState(0);
  const syncKey = `${leaseId ?? ""}|${propertyId ?? ""}|${rentExpectationId ?? ""}|${triggerKey}|${attempt}`;
  const [outcome, setOutcome] = useState<{ key: string; count: number | null }>();
  const completedKey = useRef<string | undefined>(undefined);

  useEffect(() => {
    onCreatedRef.current = onCreated;
  }, [onCreated]);

  useEffect(() => {
    if (!enabled || !scope.canWrite) return;
    if (completedKey.current === syncKey) return;
    const controller = new AbortController();
    void api
      .POST("/api/late-fees/sync", {
        signal: controller.signal,
        body: {
          leaseId: leaseId ?? null,
          propertyId: propertyId ?? null,
          rentExpectationId: rentExpectationId ?? null,
        },
      })
      .then(readResult)
      .then(({ createdCount }) => {
        if (controller.signal.aborted) return;
        completedKey.current = syncKey;
        setOutcome({ key: syncKey, count: createdCount });
        if (createdCount > 0) {
          invalidateLateFeeBalances(queryClient, scope);
          onCreatedRef.current();
        }
      })
      .catch(() => {
        if (controller.signal.aborted) return;
        completedKey.current = syncKey;
        setOutcome({ key: syncKey, count: null });
      });
    return () => controller.abort();
  }, [enabled, scope, queryClient, leaseId, propertyId, rentExpectationId, syncKey]);

  if (!enabled || !scope.canWrite) return null;
  const target = rentExpectationId
    ? "this rent period"
    : leaseId
      ? "this lease"
      : propertyId
        ? "this property"
        : "this workspace";
  const count = outcome?.key === syncKey ? outcome.count : undefined;
  return (
    <div className="record-detail-note">
      <p role="status">
        {count === undefined
          ? `Checking ${target} for late fees…`
          : count === null
            ? `Couldn’t complete the late-fee check for ${target}. Showing saved fees.`
            : `Late-fee check complete for ${target}. ${count ? `${count} new ${count === 1 ? "fee was" : "fees were"} assessed.` : "No new fees were assessed."}`}
      </p>
      {count === null && (
        <button type="button" onClick={() => setAttempt(attempt + 1)}>
          Retry check
        </button>
      )}
    </div>
  );
}

function usd(minor: number): string {
  return formatUsd(cents(minor));
}

type CalculationStep = components["schemas"]["CalculationStepResponse"];

const ASSESSMENT_STEP_HEADINGS: Partial<Record<string, string>> = {
  grace_boundary: "Grace period",
  rent_balances: "Unpaid rent",
  calculation_basis: "Balance used",
  accrual_window: "Days charged",
  formula: "Fee calculation",
  per_period_min: "Minimum fee",
  per_period_cap: "Fee cap",
  minimum_threshold: "Minimum unpaid rent",
  delinquency_gate: "Unpaid rent check",
};

function numInput(inputs: Record<string, unknown>, key: string): number | null {
  const value = inputs[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function strInput(inputs: Record<string, unknown>, key: string): string | null {
  const value = inputs[key];
  return typeof value === "string" && value.length > 0 ? value : null;
}

function rentBalanceFacts(inputs: Record<string, unknown>): [string, string][] | null {
  const expected = numInput(inputs, "expectedAmountMinor");
  const paidGrace = numInput(inputs, "paidThroughGraceMinor");
  const paidAfter = numInput(inputs, "paidAfterGraceThroughAsOfMinor");
  if (expected === null || paidGrace === null || paidAfter === null) return null;
  return [
    ["Expected rent", usd(expected)],
    ["Paid through grace", usd(paidGrace)],
    ["Unpaid at grace end", usd(Math.max(0, expected - paidGrace))],
    ["Unpaid as of review", usd(Math.max(0, expected - paidGrace - paidAfter))],
  ];
}

type CalculationStepDescription = string | { text: string; facts: [string, string][] };

function describeCalculationStep(step: CalculationStep): CalculationStepDescription {
  const inputs = step.inputs ?? {};
  switch (step.stepCode) {
    case "grace_boundary": {
      const dueOn = strInput(inputs, "dueOn");
      const graceDays = numInput(inputs, "gracePeriodDays");
      const boundary = /(\d{4}-\d{2}-\d{2}); first_eligible_on = (\d{4}-\d{2}-\d{2})/.exec(
        step.expression,
      );
      if (dueOn && graceDays !== null && boundary) {
        const dueDate = formatDate(dueOn);
        const graceEnds = formatDate(boundary[1]);
        const firstEligible = formatDate(boundary[2]);
        const length = `${graceDays} ${graceDays === 1 ? "day" : "days"}`;
        return {
          text: `Due ${dueDate} + ${length} grace → grace ends ${graceEnds}; first eligible ${firstEligible}`,
          facts: [
            ["Rent due", dueDate],
            ["Grace period length", length],
            ["Grace period ends", graceEnds],
            ["First eligible for a fee", firstEligible],
          ],
        };
      }
      return step.expression;
    }
    case "rent_balances": {
      const facts = rentBalanceFacts(inputs);
      return facts
        ? { facts, text: facts.map(([label, value]) => `${label}: ${value}`).join(" · ") }
        : step.expression;
    }
    case "calculation_basis": {
      const basis = strInput(inputs, "calculationBasis") as CalculationBasis | null;
      if (step.resultMinor !== null && basis && basis in BASIS_LABELS) {
        const label = BASIS_LABELS[basis];
        const amount = usd(step.resultMinor);
        return { text: `${label}: ${amount}`, facts: [[label, amount]] };
      }
      return step.expression;
    }
    case "accrual_window": {
      const start = strInput(inputs, "accrualStartsOn");
      const end = strInput(inputs, "accrualEndsOn");
      const maxDays = numInput(inputs, "maxAccrualDays");
      const match = /= (\d+) day\(s\)/.exec(step.expression);
      if (start && end && match) {
        const firstDay = formatDate(start);
        const lastDay = formatDate(end);
        const capNote = maxDays !== null ? ` (max ${maxDays} day(s))` : "";
        const facts: [string, string][] = [
          ["First day charged", firstDay],
          ["Last day charged", lastDay],
          ["Days in this assessment", match[1]],
        ];
        if (maxDays !== null) facts.push(["Maximum days per rent period", String(maxDays)]);
        return {
          text: `${firstDay} – ${lastDay}: ${match[1]} delinquent day(s)${capNote}`,
          facts,
        };
      }
      return step.expression;
    }
    case "formula": {
      const flat = numInput(inputs, "flatAmountMinor");
      const daily = numInput(inputs, "dailyAmountMinor");
      const dailyDays = numInput(inputs, "dailyDays");
      const accrualDays = numInput(inputs, "accrualDays");
      const bps = numInput(inputs, "percentageBps");
      const basis = numInput(inputs, "basisAmountMinor");
      if (step.resultMinor === null) return step.expression;
      const fee = usd(step.resultMinor);
      const subtotal: [string, string] = ["Fee before adjustments", fee];
      if (flat !== null && daily !== null && dailyDays !== null) {
        return {
          text: `${usd(flat)} initial + (${dailyDays} day(s) × ${usd(daily)}/day) = ${fee}`,
          facts: [
            ["Initial fee", usd(flat)],
            ["Daily rate", `${usd(daily)} per day`],
            ["Additional days charged", String(dailyDays)],
            subtotal,
          ],
        };
      }
      if (daily !== null && accrualDays !== null) {
        return {
          text: `${accrualDays} day(s) × ${usd(daily)}/day = ${fee}`,
          facts: [
            ["Daily rate", `${usd(daily)} per day`],
            ["Days charged", String(accrualDays)],
            subtotal,
          ],
        };
      }
      if (basis !== null && bps !== null) {
        const rate = `${(bps / 100).toFixed(2)}%`;
        return {
          text: `${usd(basis)} × ${rate} = ${fee}`,
          facts: [["Balance used", usd(basis)], ["Fee rate", rate], subtotal],
        };
      }
      if (flat !== null) {
        return {
          text: `Fixed flat fee = ${fee}`,
          facts: [["Fixed flat fee", usd(flat)]],
        };
      }
      return step.expression;
    }
    case "per_period_min": {
      const raw = numInput(inputs, "rawMinor");
      const minFee = numInput(inputs, "perPeriodMinMinor");
      if (raw !== null && minFee !== null && step.resultMinor !== null) {
        return {
          text: `max(${usd(raw)}, ${usd(minFee)} minimum) = ${usd(step.resultMinor)}`,
          facts: [
            ["Fee before minimum", usd(raw)],
            ["Minimum per rent period", usd(minFee)],
            ["Fee after minimum", usd(step.resultMinor)],
          ],
        };
      }
      return step.expression;
    }
    case "per_period_cap": {
      const afterMin = numInput(inputs, "afterMinMinor");
      const cap = numInput(inputs, "perPeriodCapMinor");
      const prior = numInput(inputs, "previouslyAssessedMinor");
      if (afterMin !== null && cap !== null && prior !== null && step.resultMinor !== null) {
        const facts: [string, string][] = [
          ["Fee before cap", usd(afterMin)],
          ["Cap per rent period", usd(cap)],
        ];
        if (prior > 0) {
          const remaining = numInput(inputs, "remainingCapMinor") ?? Math.max(0, cap - prior);
          facts.push(
            ["Previously assessed", usd(prior)],
            ["Cap available before this fee", usd(remaining)],
          );
        }
        facts.push(["Fee after cap", usd(step.resultMinor)]);
        return {
          text:
            prior > 0
              ? `min(${usd(afterMin)}, ${usd(cap)} cap − ${usd(prior)} prior) = ${usd(step.resultMinor)}`
              : `min(${usd(afterMin)}, ${usd(cap)} cap) = ${usd(step.resultMinor)}`,
          facts,
        };
      }
      return step.expression;
    }
    case "minimum_threshold": {
      const gate = numInput(inputs, "gateAmountMinor");
      const threshold = numInput(inputs, "minimumUnpaidThresholdMinor");
      if (gate !== null && threshold !== null) {
        return {
          text: `Unpaid rent ${usd(gate)} is below ${usd(threshold)} threshold → ${usd(0)}`,
          facts: [
            ["Unpaid rent", usd(gate)],
            ["Minimum unpaid rent for a fee", usd(threshold)],
            ["Fee", usd(0)],
          ],
        };
      }
      return step.expression;
    }
    case "delinquency_gate":
      return {
        text: `No unpaid rent remains → ${usd(0)}`,
        facts: [
          ["Unpaid rent", usd(0)],
          ["Fee", usd(0)],
        ],
      };
    default:
      return step.expression;
  }
}

function percentToBps(text: string): number | undefined {
  const trimmed = text.trim();
  if (!/^\d+(?:\.\d{0,2})?$/.test(trimmed)) return undefined;
  const [whole, frac = ""] = trimmed.split(".");
  const bps = Number(whole) * 100 + Number(frac.padEnd(2, "0"));
  return Number.isSafeInteger(bps) && bps >= 1 && bps <= 10_000 ? bps : undefined;
}

function formulaSummary(policy: Policy): string {
  if (policy.formulaKind === "fixed_flat" && policy.flatAmountMinor !== null) {
    return `${usd(policy.flatAmountMinor)} flat`;
  }
  if (policy.formulaKind === "percentage_once" && policy.percentageBps !== null) {
    return `${(policy.percentageBps / 100).toFixed(2)}% of ${BASIS_LABELS[policy.calculationBasis].toLowerCase()}`;
  }
  if (policy.formulaKind === "daily_flat" && policy.dailyAmountMinor !== null) {
    return `${usd(policy.dailyAmountMinor)}/day`;
  }
  if (
    policy.formulaKind === "fixed_plus_daily_flat" &&
    policy.flatAmountMinor !== null &&
    policy.dailyAmountMinor !== null
  ) {
    return `${usd(policy.flatAmountMinor)} initial + ${usd(policy.dailyAmountMinor)}/day`;
  }
  return FORMULA_LABELS[policy.formulaKind];
}

function extractApiError(error: unknown): string {
  if (error && typeof error === "object") {
    const detail = (error as { detail?: unknown }).detail;
    if (detail && typeof detail === "object" && "message" in detail) {
      return String(detail.message);
    }
    if (typeof detail === "string") return detail;
    if ("message" in error && typeof error.message === "string") {
      return (error as { message: string }).message;
    }
  }
  return "The request could not be completed. Retry or check the recorded outcome.";
}

function isDuplicateReceiptError(error: unknown): boolean {
  if (!error || typeof error !== "object") return false;
  const detail = (error as { detail?: unknown }).detail;
  if (detail && typeof detail === "object") {
    const code = "code" in detail ? String(detail.code) : "";
    const msg = "message" in detail ? String(detail.message).toLowerCase() : "";
    if (code === "likely_duplicate_receipt" || msg.includes("duplicate")) return true;
  }
  return false;
}

export function LeasePendingRecoveryBanner({
  leaseId,
  onRecovered,
}: {
  leaseId: string;
  onRecovered: (recovery: components["schemas"]["RecoveryResponse"]) => void;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [message, setMessage] = useState<string | null>(null);
  const [checking, setChecking] = useState(false);

  const recoveryQuery = useQuery({
    queryKey: scope.key("lease-late-fee-recovery", leaseId),
    retry: false,
    queryFn: ({ signal }) => fetchAllRecoveryRecords(signal),
  });

  const pendingOps = (recoveryQuery.data ?? []).filter(
    (item) =>
      item.sourceKind === "lease" &&
      item.sourceId === leaseId &&
      Object.hasOwn(lateFeeSubmissionTitles, item.formKey) &&
      item.status === "outcome_unknown",
  );

  if (recoveryQuery.error) {
    return (
      <div className="record-detail-panel" role="alert" aria-label="Pending operation recovery">
        <h4>Pending late-fee operation recovery unavailable</h4>
        <p>
          We couldn’t check for unfinished late-fee submissions. Retry before saving another change.
        </p>
        <button type="button" onClick={() => void recoveryQuery.refetch()}>
          Retry recovery check
        </button>
      </div>
    );
  }

  if (pendingOps.length === 0) return null;

  async function verifyOp(item: { id: string; revision: number }) {
    setChecking(true);
    setMessage(null);
    let leaseToken: string | undefined;
    try {
      leaseToken = await claimHostedDraftLease(item.id, item.revision, true);
      const reconciled = await recoveryApi.reconcile(
        item.id,
        {
          expectedRevision: item.revision,
          idempotencyKey: crypto.randomUUID(),
        },
        leaseToken,
      );
      if (reconciled.status === "reconciled") {
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setMessage("The previous submission saved successfully.");
        onRecovered(reconciled);
      } else if (reconciled.status === "active" || reconciled.status === "outcome_unknown") {
        const editable =
          reconciled.status === "outcome_unknown"
            ? await recoveryApi.returnToEditing(
                item.id,
                {
                  expectedRevision: reconciled.revision,
                  idempotencyKey: crypto.randomUUID(),
                },
                leaseToken,
              )
            : reconciled;
        await recoveryApi.discard(
          item.id,
          {
            expectedRevision: editable.revision,
            idempotencyKey: crypto.randomUUID(),
          },
          leaseToken,
        );
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setMessage("The previous submission did not save. You can submit again.");
      } else {
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setMessage("The result is still pending. Try checking again.");
      }
    } catch (error) {
      if (error instanceof MutationFailure && error.status === 409) {
        try {
          const editable = await recoveryApi.returnToEditing(
            item.id,
            {
              expectedRevision: item.revision,
              idempotencyKey: crypto.randomUUID(),
            },
            leaseToken,
          );
          await recoveryApi.discard(
            item.id,
            {
              expectedRevision: editable.revision,
              idempotencyKey: crypto.randomUUID(),
            },
            leaseToken,
          );
          void queryClient.invalidateQueries({
            queryKey: scope.key("lease-late-fee-recovery", leaseId),
          });
          setMessage("The previous submission did not save. You can submit again.");
          return;
        } catch {
          // Fall through to generic error.
        }
      }
      setMessage("Unable to verify operation outcome right now. Try again.");
    } finally {
      setChecking(false);
    }
  }

  return (
    <div className="record-detail-panel" role="alert" aria-label="Pending operation recovery">
      <h4>Pending late-fee operation recovery</h4>
      {message && <p role="status">{message}</p>}
      {pendingOps.map((item) => (
        <div key={item.id} className="child-record-card">
          <p>
            <strong>{lateFeeSubmissionTitles[item.formKey]}</strong>. Check whether it saved before
            submitting again.
          </p>
          {scope.canWrite && (
            <div className="form-actions">
              <button type="button" disabled={checking} onClick={() => void verifyOp(item)}>
                {checking ? "Checking…" : "Check committed outcome"}
              </button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}

function useLeaseLateFeePolicies(leaseId: string, enabled = true) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("lease-late-fee-policies", leaseId),
    enabled,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-policies", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });
}

function LeaseLateFeeTerms({
  leaseId,
  localDate,
  policies,
  action,
  children,
}: {
  leaseId: string;
  localDate?: string;
  policies: ReturnType<typeof useLeaseLateFeePolicies>;
  action: ReactNode;
  children: ReactNode;
}) {
  const versions = policies.data?.items ?? [];
  const current = localDate
    ? versions.find(
        (policy) =>
          policy.status !== "voided" &&
          policy.effectiveOn <= localDate &&
          (policy.endsOn === null || localDate < policy.endsOn),
      )
    : versions.find((policy) => policy.status === "active");
  const otherVersions = versions.filter((policy) => policy.id !== current?.id);

  return (
    <section
      id="late-fee-policy"
      className="child-record-card lease-late-fee-terms"
      aria-label="Late-fee terms"
    >
      <div className="child-record-heading">
        <h4>Late fees</h4>
        <div className="lease-late-fee-actions">
          <Link to={`/money?tab=late_fees&leaseId=${leaseId}`}>View late-fee activity</Link>
          {action}
        </div>
      </div>
      {policies.isPending && <p role="status">Loading late-fee policy…</p>}
      {policies.error && (
        <div role="alert">
          <p>Late-fee policy is unavailable.</p>
          <button type="button" onClick={() => void policies.refetch()}>
            Retry
          </button>
        </div>
      )}
      {policies.isSuccess && !current && (
        <p>
          {versions.length
            ? "No late-fee policy is in effect today. Older arrears can still use the rule in effect on their rent due date."
            : "No late-fee policy recorded. Late fees will not be assessed until a policy is set up."}
        </p>
      )}
      {current && <LateFeePolicyTerms policy={current} localDate={localDate} />}
      {otherVersions.length > 0 && (
        <details>
          <summary>Other policy versions ({otherVersions.length})</summary>
          {otherVersions.map((policy) => (
            <div key={policy.id}>
              <LateFeePolicyTerms policy={policy} localDate={localDate} />
              {policy.voidReason && <p>Void reason · {policy.voidReason}</p>}
            </div>
          ))}
        </details>
      )}
      {children}
    </section>
  );
}

function policyTimingLabel(policy: Policy, localDate?: string) {
  if (policy.status === "voided") return "Voided";
  if (localDate && policy.effectiveOn > localDate) return "Scheduled";
  if (localDate && policy.endsOn && policy.endsOn <= localDate)
    return policy.status === "superseded" ? "Superseded" : "Expired";
  return localDate ? "Current" : policy.status === "superseded" ? "Superseded" : "Active version";
}

function LateFeePolicyTerms({ policy, localDate }: { policy: Policy; localDate?: string }) {
  return (
    <>
      <p className="lease-detail-note">
        <strong>Version {policy.versionNumber}</strong> · Effective {formatDate(policy.effectiveOn)}
        {policy.endsOn && ` · Ends before ${formatDate(policy.endsOn)}`}
        {` · ${policyTimingLabel(policy, localDate)}`}
      </p>
      <dl className="lease-detail-facts">
        <div>
          <dt>Grace period</dt>
          <dd>
            {policy.gracePeriodDays
              ? `${policy.gracePeriodDays} calendar ${policy.gracePeriodDays === 1 ? "day" : "days"}`
              : "No grace period"}
          </dd>
        </div>
        <div>
          <dt>Fee</dt>
          <dd>{formulaSummary(policy)}</dd>
        </div>
        {policy.perPeriodCapMinor !== null && (
          <div>
            <dt>Maximum per rent period</dt>
            <dd>{usd(policy.perPeriodCapMinor)}</dd>
          </div>
        )}
        {policy.maxAccrualDays !== null && (
          <div>
            <dt>Maximum accrual</dt>
            <dd>
              {policy.maxAccrualDays} {policy.maxAccrualDays === 1 ? "day" : "days"}
            </dd>
          </div>
        )}
      </dl>
      <p className="lease-detail-note">{policy.ruleBasis}</p>
    </>
  );
}

export function LeaseLateFeesSection({
  leaseId,
  leaseStatus,
  localDate,
  defaultEffectiveOn,
  defaultEndsOn,
  children,
}: {
  leaseId: string;
  leaseStatus: string;
  localDate?: string;
  defaultEffectiveOn?: string;
  defaultEndsOn?: string;
  children: (policyCard: ReactNode) => ReactNode;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [showPolicyForm, setShowPolicyForm] = useState(false);
  const [supersedePolicyId, setSupersedePolicyId] = useState<string | null>(null);
  const [selectedPolicyId, setSelectedPolicyId] = useState<string>();
  const policyButton = useRef<HTMLButtonElement>(null);
  const scrolledToPolicy = useRef(false);
  const policyFormId = useId();

  const policiesQuery = useLeaseLateFeePolicies(leaseId);

  const invalidateAll = () => {
    void queryClient.invalidateQueries({ queryKey: scope.key("lease-late-fee-policies", leaseId) });
    void queryClient.invalidateQueries({
      queryKey: scope.key("lease-late-fee-assessments", leaseId),
    });
    void queryClient.invalidateQueries({ queryKey: scope.key("late-fee-assessment-detail") });
    void queryClient.invalidateQueries({ queryKey: scope.key("portfolio-late-fee-assessments") });
    void queryClient.invalidateQueries({ queryKey: scope.key("lease-late-fee-waiver", leaseId) });
    void queryClient.invalidateQueries({ queryKey: scope.key("expectation-late-fee-assessments") });
  };

  const policies = policiesQuery.data?.items ?? [];
  const manageablePolicies = policies.filter((item) => item.status !== "voided");
  const activePolicy = manageablePolicies.find((item) => item.status === "active") ?? null;
  const selectedPolicy =
    manageablePolicies.find((item) => item.id === selectedPolicyId) ?? activePolicy;
  const changeTarget = selectedPolicy?.status === "active" ? selectedPolicy : null;
  const waiverQuery = useQuery({
    queryKey: scope.key("lease-late-fee-waiver", leaseId),
    enabled: leaseStatus !== "void",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-waiver", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const syncStatus = useAutoLateFeeSync({
    leaseId,
    enabled: Boolean(activePolicy) && leaseStatus !== "void" && leaseStatus !== "draft",
    triggerKey: activePolicy?.id ?? "",
    onCreated: invalidateAll,
  });
  const revision = policiesQuery.data?.rentLedgerRevision ?? 0;
  const autoOpenPolicyForm =
    params.get("setupLateFees") === "1" &&
    leaseStatus !== "void" &&
    policiesQuery.isSuccess &&
    manageablePolicies.length === 0 &&
    scope.canWrite;
  const policyFormOpen = scope.canWrite && (showPolicyForm || autoOpenPolicyForm);
  const wantsLateFeeAnchor =
    location.hash === "#late-fee-policy" || params.get("setupLateFees") === "1";

  useEffect(() => {
    if (!wantsLateFeeAnchor) {
      scrolledToPolicy.current = false;
      return;
    }
    if (scrolledToPolicy.current || !policiesQuery.isFetched) return;
    const frame = requestAnimationFrame(() => {
      const target = document.getElementById("late-fee-policy");
      if (!target) return;
      scrolledToPolicy.current = true;
      target.scrollIntoView({ behavior: "smooth", block: "start" });
    });
    return () => cancelAnimationFrame(frame);
  }, [wantsLateFeeAnchor, policiesQuery.isFetched, policyFormOpen]);

  const closePolicyForm = () => {
    setShowPolicyForm(false);
    if (params.has("setupLateFees")) {
      const next = new URLSearchParams(params);
      next.delete("setupLateFees");
      setParams(next, { replace: true, preventScrollReset: true });
    }
    policyButton.current?.focus();
  };
  const supersedingPolicy = supersedePolicyId
    ? (manageablePolicies.find((item) => item.id === supersedePolicyId) ?? null)
    : null;

  return (
    <>
      {children(
        <LeaseLateFeeTerms
          leaseId={leaseId}
          localDate={localDate}
          policies={policiesQuery}
          action={
            scope.canWrite &&
            leaseStatus !== "void" &&
            policiesQuery.isSuccess && (
              <>
                {!policyFormOpen && manageablePolicies.length > 1 && (
                  <label>
                    Policy version to manage
                    <select
                      value={selectedPolicy?.id ?? ""}
                      onChange={(event) => setSelectedPolicyId(event.target.value)}
                    >
                      {manageablePolicies.map((policy) => (
                        <option key={policy.id} value={policy.id}>
                          Version {policy.versionNumber} · {policyTimingLabel(policy, localDate)} ·{" "}
                          {formatDate(policy.effectiveOn)}
                        </option>
                      ))}
                    </select>
                  </label>
                )}
                <button
                  ref={policyButton}
                  type="button"
                  aria-expanded={policyFormOpen}
                  aria-controls={policyFormOpen ? policyFormId : undefined}
                  onClick={() => {
                    if (policyFormOpen) {
                      closePolicyForm();
                    } else {
                      setSupersedePolicyId(changeTarget?.id ?? null);
                      setShowPolicyForm(true);
                    }
                  }}
                >
                  {changeTarget ? "Change policy" : "Set up policy"}
                </button>
              </>
            )
          }
        >
          {policyFormOpen ? (
            <div id={policyFormId}>
              <ConfigurePolicyForm
                key={supersedePolicyId ?? "new"}
                leaseId={leaseId}
                expectedRevision={revision}
                supersedesPolicyVersionId={supersedePolicyId}
                supersedingPolicy={supersedingPolicy}
                otherPolicies={manageablePolicies.filter((item) => item.id !== supersedePolicyId)}
                localDate={localDate}
                defaultEffectiveOn={defaultEffectiveOn}
                defaultEndsOn={defaultEndsOn}
                onCancel={closePolicyForm}
                onCommitted={() => {
                  closePolicyForm();
                  invalidateAll();
                }}
              />
            </div>
          ) : (
            scope.canWrite &&
            leaseStatus !== "void" &&
            selectedPolicy && (
              <details key={selectedPolicy.id}>
                <summary>
                  Policy actions · Version {selectedPolicy.versionNumber}, effective{" "}
                  {formatDate(selectedPolicy.effectiveOn)}
                </summary>
                <VoidPolicyControl
                  leaseId={leaseId}
                  policy={selectedPolicy}
                  expectedRevision={revision}
                  onCommitted={invalidateAll}
                />
              </details>
            )
          )}
        </LeaseLateFeeTerms>,
      )}
      <LeasePendingRecoveryBanner leaseId={leaseId} onRecovered={invalidateAll} />
      {leaseStatus !== "void" && (activePolicy || waiverQuery.data?.activeWaiver) && (
        <section className="lease-detail-section" aria-label="Manage late fees">
          <h3>Manage late fees</h3>
          {syncStatus}
          <LeaseLevelWaiverPanel leaseId={leaseId} onMutated={invalidateAll} />
        </section>
      )}
    </>
  );
}

function nextIsoDate(isoDate: string): string {
  const parts = /^(\d{4})-(\d{2})-(\d{2})$/.exec(isoDate);
  if (!parts) return isoDate;
  const date = new Date(Date.UTC(Number(parts[1]), Number(parts[2]) - 1, Number(parts[3]) + 1));
  return date.toISOString().slice(0, 10);
}

function minorToDollars(minor: number | null | undefined, fallback: string): string {
  return typeof minor === "number" ? (minor / 100).toFixed(2) : fallback;
}

function bpsToPercent(bps: number | null | undefined, fallback: string): string {
  return typeof bps === "number" ? (bps / 100).toFixed(2) : fallback;
}

function windowsOverlap(
  aStart: string,
  aEnd: string | null | undefined,
  bStart: string,
  bEnd: string | null | undefined,
): boolean {
  if (!aStart || !bStart) return false;
  const aBeforeBEnds = !bEnd || aStart < bEnd;
  const bBeforeAEnds = !aEnd || bStart < aEnd;
  return aBeforeBEnds && bBeforeAEnds;
}

function ConfigurePolicyForm({
  leaseId,
  expectedRevision,
  supersedesPolicyVersionId,
  supersedingPolicy = null,
  otherPolicies = [],
  localDate,
  defaultEffectiveOn = "",
  defaultEndsOn = "",
  onCancel,
  onCommitted,
}: {
  leaseId: string;
  expectedRevision: number;
  supersedesPolicyVersionId: string | null;
  supersedingPolicy?: Policy | null;
  otherPolicies?: Policy[];
  localDate?: string;
  defaultEffectiveOn?: string;
  defaultEndsOn?: string;
  onCancel: () => void;
  onCommitted: () => void;
}) {
  const formId = useId();
  const recovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_policy.create",
    "Configure late-fee policy",
    onCommitted,
  );
  const canReplaceEarlier = Boolean(supersedingPolicy && !supersedingPolicy.hasActiveAssessments);
  const minEffectiveOn =
    supersedingPolicy && !canReplaceEarlier
      ? nextIsoDate(supersedingPolicy.effectiveOn)
      : undefined;
  const initialEndsOn = supersedingPolicy ? (supersedingPolicy.endsOn ?? "") : defaultEndsOn;
  const initialEffectiveOn = supersedingPolicy
    ? localDate &&
      (canReplaceEarlier || localDate > supersedingPolicy.effectiveOn) &&
      (!initialEndsOn || localDate < initialEndsOn)
      ? localDate
      : canReplaceEarlier
        ? supersedingPolicy.effectiveOn
        : (minEffectiveOn ?? defaultEffectiveOn)
    : defaultEffectiveOn;
  const [effectiveOn, setEffectiveOn] = useState(initialEffectiveOn);
  const [endsOn, setEndsOn] = useState(
    initialEndsOn && initialEffectiveOn && initialEndsOn <= initialEffectiveOn ? "" : initialEndsOn,
  );
  const [ruleBasis, setRuleBasis] = useState(supersedingPolicy?.ruleBasis ?? "");
  const ruleBasisSuggestion =
    effectiveOn || defaultEffectiveOn
      ? `Lease late-fee clause, effective ${effectiveOn || defaultEffectiveOn}`
      : "Lease Section 5(b)";
  const [gracePeriodDays, setGracePeriodDays] = useState(
    supersedingPolicy ? String(supersedingPolicy.gracePeriodDays) : "5",
  );
  const [calculationBasis, setCalculationBasis] = useState<CalculationBasis>(
    supersedingPolicy?.calculationBasis ?? "unpaid_rent_at_grace_end",
  );
  const [formulaKind, setFormulaKind] = useState<FormulaKind>(
    supersedingPolicy?.formulaKind ?? "fixed_flat",
  );
  const [flatDollars, setFlatDollars] = useState(
    minorToDollars(supersedingPolicy?.flatAmountMinor, "50.00"),
  );
  const [percentageText, setPercentageText] = useState(
    bpsToPercent(supersedingPolicy?.percentageBps, "5.00"),
  );
  const [dailyDollars, setDailyDollars] = useState(
    minorToDollars(supersedingPolicy?.dailyAmountMinor, "10.00"),
  );
  const [maxAccrualDays, setMaxAccrualDays] = useState(
    supersedingPolicy?.maxAccrualDays != null ? String(supersedingPolicy.maxAccrualDays) : "10",
  );
  const [capDollars, setCapDollars] = useState(
    minorToDollars(supersedingPolicy?.perPeriodCapMinor, ""),
  );
  const [minDollars, setMinDollars] = useState(
    minorToDollars(supersedingPolicy?.perPeriodMinMinor, ""),
  );
  const [thresholdDollars, setThresholdDollars] = useState(
    minorToDollars(supersedingPolicy?.minimumUnpaidThresholdMinor, "0.00"),
  );
  const [roundingMode, setRoundingMode] = useState<RoundingMode>(
    supersedingPolicy?.roundingMode ?? "half_up",
  );
  const [appliesToProrated, setAppliesToProrated] = useState(
    supersedingPolicy?.appliesToProratedPeriods ?? false,
  );
  const [notes, setNotes] = useState(supersedingPolicy?.notes ?? "");
  const [confirmed, setConfirmed] = useState(false);
  const [confirmError, setConfirmError] = useState(false);
  const confirmRef = useRef<HTMLInputElement>(null);

  const overlappingPolicy = effectiveOn
    ? (otherPolicies.find((item) =>
        windowsOverlap(effectiveOn, endsOn || null, item.effectiveOn, item.endsOn),
      ) ?? null)
    : null;
  const overlapHint = overlappingPolicy
    ? (() => {
        const range = overlappingPolicy.endsOn
          ? `${formatDate(overlappingPolicy.effectiveOn)} – ${formatDate(overlappingPolicy.endsOn)}`
          : `${formatDate(overlappingPolicy.effectiveOn)} onward`;
        if (overlappingPolicy.hasActiveAssessments) {
          return `These dates overlap Version ${overlappingPolicy.versionNumber} (${range}), which has active assessments and cannot be voided. Choose a non-overlapping date range.`;
        }
        const nonOverlapTip = overlappingPolicy.endsOn
          ? `Choose an effective date on or after ${formatDate(overlappingPolicy.endsOn)}, or`
          : "Choose a non-overlapping date range, or";
        return `These dates overlap Version ${overlappingPolicy.versionNumber} (${range}). ${nonOverlapTip} select Version ${overlappingPolicy.versionNumber} in “Policy version to manage” and void it under Policy actions first.`;
      })()
    : null;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    setConfirmError(false);
    if (!effectiveOn || !ruleBasis.trim()) {
      recovery.setErrorMessage("Effective date and contractual rule basis are required.");
      return;
    }
    if (supersedingPolicy && !canReplaceEarlier && effectiveOn <= supersedingPolicy.effectiveOn) {
      recovery.setErrorMessage(
        `New policy effective date must be after the current policy’s effective date (${formatDate(supersedingPolicy.effectiveOn)}) because Version ${supersedingPolicy.versionNumber} already has active assessments.`,
      );
      return;
    }
    if (endsOn && endsOn <= effectiveOn) {
      recovery.setErrorMessage("Policy end date must be after its effective date.");
      return;
    }
    if (overlapHint) {
      recovery.setErrorMessage(overlapHint);
      return;
    }
    if (!confirmed) {
      setConfirmError(true);
      recovery.setErrorMessage("Check the confirmation box below before saving.");
      confirmRef.current?.focus();
      return;
    }
    const flatMinor =
      formulaKind === "fixed_flat" || formulaKind === "fixed_plus_daily_flat"
        ? dollarCents(flatDollars)
        : null;
    const pctBps = formulaKind === "percentage_once" ? percentToBps(percentageText) : null;
    const dailyMinor =
      formulaKind === "daily_flat" || formulaKind === "fixed_plus_daily_flat"
        ? dollarCents(dailyDollars)
        : null;
    const maxDays =
      (formulaKind === "daily_flat" || formulaKind === "fixed_plus_daily_flat") &&
      maxAccrualDays.trim()
        ? Number(maxAccrualDays)
        : null;
    const capMinor = capDollars.trim() ? dollarCents(capDollars) : null;
    const minMinor = minDollars.trim() ? dollarCents(minDollars) : null;
    const thresholdMinor = thresholdDollars.trim() ? dollarCents(thresholdDollars) : 0;

    if (
      flatMinor === undefined ||
      pctBps === undefined ||
      dailyMinor === undefined ||
      capMinor === undefined ||
      minMinor === undefined ||
      thresholdMinor === undefined
    ) {
      recovery.setErrorMessage("Check numeric fee amounts and percentage (max 2 decimal places).");
      return;
    }
    if (
      (flatMinor !== null && flatMinor < 1) ||
      (dailyMinor !== null && dailyMinor < 1) ||
      (capMinor !== null && capMinor < 1) ||
      (minMinor !== null && minMinor < 1)
    ) {
      recovery.setErrorMessage("Fee amounts, caps, and minimums must be at least USD 0.01.");
      return;
    }
    if (pctBps !== null && (pctBps < 1 || pctBps > 10_000)) {
      recovery.setErrorMessage("Percentage rate must be between 0.01% and 100.00%.");
      return;
    }
    if (
      (formulaKind === "daily_flat" || formulaKind === "fixed_plus_daily_flat") &&
      maxDays === null &&
      capMinor === null
    ) {
      recovery.setErrorMessage(
        "Daily late-fee formulas require either a per-period cap or maximum accrual days.",
      );
      return;
    }
    if (maxDays !== null && (!Number.isInteger(maxDays) || maxDays < 1 || maxDays > 365)) {
      recovery.setErrorMessage("Max accrual days must be a whole number between 1 and 365.");
      return;
    }
    if (minMinor !== null && capMinor !== null && minMinor > capMinor) {
      recovery.setErrorMessage("Per-period minimum cannot exceed per-period cap.");
      return;
    }

    const payloadBody = {
      expectedRevision,
      effectiveOn,
      endsOn: endsOn || null,
      leaseTermId: null,
      ruleBasis: ruleBasis.trim(),
      gracePeriodDays: Number(gracePeriodDays),
      calculationBasis,
      formulaKind,
      flatAmountMinor: flatMinor,
      percentageBps: pctBps,
      dailyAmountMinor: dailyMinor,
      maxAccrualDays: maxDays,
      perPeriodCapMinor: capMinor,
      perPeriodMinMinor: minMinor,
      minimumUnpaidThresholdMinor: thresholdMinor,
      roundingMode,
      appliesToProratedPeriods: appliesToProrated,
      supersedesPolicyVersionId,
      notes: notes.trim() || null,
      operatorConfirmed: true,
    };
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/late-fee-policies", {
          params: { path: { lease_id: leaseId } },
          body: { ...payloadBody, idempotencyKey },
          headers,
        }),
    });
    if (result.ok) onCommitted();
  }

  return (
    <form
      id={formId}
      className="late-fee-policy-form"
      aria-labelledby={`${formId}-title`}
      onSubmit={(event) => void submit(event)}
    >
      <h5 id={`${formId}-title`}>
        {supersedesPolicyVersionId ? "New late-fee policy version" : "Set up late-fee policy"}
      </h5>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <fieldset>
        <legend>Dates and lease clause</legend>
        <div className="late-fee-policy-fields">
          <label>
            Effective date (required)
            <input
              type="date"
              required
              min={minEffectiveOn}
              value={effectiveOn}
              onChange={(e) => setEffectiveOn(e.target.value)}
            />
          </label>
          <label>
            End date (optional, exclusive)
            <input type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} />
          </label>
          {supersedingPolicy && !canReplaceEarlier && (
            <p className="record-detail-note late-fee-policy-wide" role="note">
              Version {supersedingPolicy.versionNumber} already has active assessments, so the new
              version must start after {formatDate(supersedingPolicy.effectiveOn)}.
            </p>
          )}
          {overlapHint && (
            <p className="record-detail-note late-fee-policy-wide" role="alert">
              {overlapHint}
            </p>
          )}
          {supersedingPolicy &&
            canReplaceEarlier &&
            !overlapHint &&
            effectiveOn &&
            effectiveOn <= supersedingPolicy.effectiveOn && (
              <p className="record-detail-note late-fee-policy-wide" role="note">
                This effective date is on or before Version {supersedingPolicy.versionNumber}’s
                effective date ({formatDate(supersedingPolicy.effectiveOn)}). Saving will void and
                replace Version {supersedingPolicy.versionNumber} (it has no active assessments).
              </p>
            )}
          {localDate && effectiveOn && effectiveOn < localDate && (
            <p className="record-detail-note late-fee-policy-wide" role="note">
              This effective date is in the past. Any unassessed overdue rent periods due on or
              after {formatDate(effectiveOn)} will be evaluated under this policy; previously
              assessed fees will not change.
            </p>
          )}
          <label className="late-fee-policy-wide">
            Contractual rule basis (required)
            <input
              type="text"
              required
              maxLength={500}
              placeholder={`${ruleBasisSuggestion} (Tab to fill)`}
              value={ruleBasis}
              onChange={(e) => setRuleBasis(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === "Tab" &&
                  !e.shiftKey &&
                  !e.altKey &&
                  !e.ctrlKey &&
                  !e.metaKey &&
                  !ruleBasis.trim()
                ) {
                  setRuleBasis(ruleBasisSuggestion);
                }
              }}
            />
          </label>
        </div>
      </fieldset>
      <fieldset>
        <legend>Fee calculation</legend>
        <div className="late-fee-policy-fields">
          <label>
            Grace period days (0–60, required)
            <input
              type="number"
              min={0}
              max={60}
              required
              value={gracePeriodDays}
              onChange={(e) => setGracePeriodDays(e.target.value)}
            />
          </label>
          <label>
            Calculation basis (required)
            <select
              value={calculationBasis}
              onChange={(e) => setCalculationBasis(e.target.value as CalculationBasis)}
            >
              {Object.entries(BASIS_LABELS).map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          <label>
            Formula kind (required)
            <select
              value={formulaKind}
              onChange={(e) => setFormulaKind(e.target.value as FormulaKind)}
            >
              {Object.entries(FORMULA_LABELS).map(([val, label]) => (
                <option key={val} value={val}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {(formulaKind === "fixed_flat" || formulaKind === "fixed_plus_daily_flat") && (
            <label>
              Flat amount USD (required)
              <input
                type="text"
                inputMode="decimal"
                required
                value={flatDollars}
                onChange={(e) => setFlatDollars(e.target.value)}
              />
            </label>
          )}
          {formulaKind === "percentage_once" && (
            <label>
              Percentage rate % (required, e.g. 5.00)
              <input
                type="text"
                inputMode="decimal"
                required
                value={percentageText}
                onChange={(e) => setPercentageText(e.target.value)}
              />
            </label>
          )}
          {(formulaKind === "daily_flat" || formulaKind === "fixed_plus_daily_flat") && (
            <>
              <label>
                Daily amount USD (required)
                <input
                  type="text"
                  inputMode="decimal"
                  required
                  value={dailyDollars}
                  onChange={(e) => setDailyDollars(e.target.value)}
                />
              </label>
              <label>
                Max accrual days (1–365; required if no cap)
                <input
                  type="number"
                  min={1}
                  max={365}
                  value={maxAccrualDays}
                  onChange={(e) => setMaxAccrualDays(e.target.value)}
                />
              </label>
            </>
          )}
          <label>
            Per-period cap USD (optional; required for daily formulas without max days)
            <input
              type="text"
              inputMode="decimal"
              value={capDollars}
              onChange={(e) => setCapDollars(e.target.value)}
            />
          </label>
        </div>
      </fieldset>
      <details className="late-fee-policy-settings">
        <summary>Additional settings</summary>
        <div className="late-fee-policy-fields">
          <label>
            Per-period minimum USD (optional)
            <input
              type="text"
              inputMode="decimal"
              value={minDollars}
              onChange={(e) => setMinDollars(e.target.value)}
            />
          </label>
          <label>
            Minimum unpaid threshold USD (optional, default 0.00)
            <input
              type="text"
              inputMode="decimal"
              value={thresholdDollars}
              onChange={(e) => setThresholdDollars(e.target.value)}
            />
          </label>
          <label>
            Rounding mode (required)
            <select
              value={roundingMode}
              onChange={(e) => setRoundingMode(e.target.value as RoundingMode)}
            >
              <option value="half_up">Half-up</option>
              <option value="floor">Floor (round down)</option>
            </select>
          </label>
          <label className="late-fee-policy-check late-fee-policy-wide">
            <input
              type="checkbox"
              checked={appliesToProrated}
              onChange={(e) => setAppliesToProrated(e.target.checked)}
            />{" "}
            Applies to prorated rent periods
          </label>
          <label className="late-fee-policy-wide">
            Internal notes (optional, operator-only)
            <textarea
              rows={2}
              maxLength={1000}
              value={notes}
              onChange={(e) => setNotes(e.target.value)}
            />
          </label>
        </div>
      </details>
      <label
        className={`late-fee-policy-check${confirmError && !confirmed ? " late-fee-policy-check-error" : ""}`}
      >
        <input
          ref={confirmRef}
          type="checkbox"
          checked={confirmed}
          aria-invalid={confirmError && !confirmed ? true : undefined}
          onChange={(e) => {
            setConfirmed(e.target.checked);
            if (e.target.checked) setConfirmError(false);
          }}
        />{" "}
        I confirm this policy matches the signed lease terms (required)
      </label>
      {confirmError && !confirmed && (
        <p role="alert" className="late-fee-confirm-callout">
          Check this box to confirm the policy matches the signed lease terms before saving.
        </p>
      )}
      <div className="form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
          {recovery.status === "submitting" ? "Saving policy…" : "Save late-fee policy"}
        </button>
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function VoidPolicyControl({
  leaseId,
  policy,
  expectedRevision,
  onCommitted,
}: {
  leaseId: string;
  policy: Policy;
  expectedRevision: number;
  onCommitted: () => void;
}) {
  const [open, setOpen] = useState(false);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const unavailableReasonId = useId();
  const { activeAssessmentCount } = policy;
  const recovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_policy.void",
    `Void policy effective ${formatDate(policy.effectiveOn)}`,
    () => {
      setOpen(false);
      onCommitted();
    },
  );

  if (!open || policy.hasActiveAssessments) {
    return (
      <>
        <button
          type="button"
          aria-disabled={policy.hasActiveAssessments || undefined}
          aria-describedby={policy.hasActiveAssessments ? unavailableReasonId : undefined}
          onClick={() => {
            if (!policy.hasActiveAssessments) setOpen(true);
          }}
        >
          Void policy · Version {policy.versionNumber}, effective {formatDate(policy.effectiveOn)}
        </button>
        {policy.hasActiveAssessments && (
          <p id={unavailableReasonId} className="lease-detail-note">
            This policy can’t be voided because active late-fee assessments reference it.
          </p>
        )}
        {activeAssessmentCount > 0 ? (
          <Link to={`/money?tab=late_fees&leaseId=${leaseId}&policyVersionId=${policy.id}`}>
            View {activeAssessmentCount} active{" "}
            {activeAssessmentCount === 1 ? "assessment" : "assessments"} in Money
          </Link>
        ) : (
          <p className="lease-detail-note">No active assessments reference this policy.</p>
        )}
      </>
    );
  }
  async function handleVoid(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!confirmed || !reason.trim()) {
      recovery.setErrorMessage("Provide a reason and confirm before voiding.");
      return;
    }
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: {
        expectedRevision,
        policyVersionId: policy.id,
        confirmed: true,
        reason: reason.trim(),
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/late-fee-policies/{policy_version_id}/void", {
          params: { path: { lease_id: leaseId, policy_version_id: policy.id } },
          body: { expectedRevision, idempotencyKey, confirmed: true, reason: reason.trim() },
          headers,
        }),
    });
    if (result.ok) {
      setOpen(false);
      onCommitted();
    }
  }
  return (
    <form
      className="late-fee-action-form"
      aria-label="Void late-fee policy"
      onSubmit={(e) => void handleVoid(e)}
    >
      <p>
        Use this to correct a policy entered by mistake. You can void it only when no active
        late-fee assessments reference it.
      </p>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <label className="late-fee-action-wide">
        Void reason (required)
        <input
          type="text"
          required
          maxLength={1000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <label className="late-fee-action-check">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />{" "}
        Confirm voiding the policy effective {formatDate(policy.effectiveOn)}
      </label>
      <div className="form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
          {recovery.status === "submitting" ? "Voiding…" : "Confirm void policy"}
        </button>
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={() => setOpen(false)}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function lateFeeDetailOptions(scope: ReturnType<typeof useWorkspace>["scope"], id: string) {
  return {
    queryKey: scope.key("late-fee-assessment-detail", id),
    retry: false,
    queryFn: async ({ signal }: { signal: AbortSignal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments/{assessment_id}", {
          signal,
          params: { path: { assessment_id: id } },
        }),
      ),
  } as const;
}

export function LateFeeAssessmentRecord({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const detail = useQuery(lateFeeDetailOptions(scope, id));
  return (
    <section aria-label="Money record" className="rent-detail">
      <ParentBackLink to="/money?tab=late_fees">← Back to Late fees</ParentBackLink>
      <h2>Late-fee assessment</h2>
      {detail.isPending && <p role="status">Loading assessment…</p>}
      {detail.isError && (
        <p role="alert">
          {detail.error.message}{" "}
          <button type="button" onClick={() => void detail.refetch()}>
            Retry
          </button>
        </p>
      )}
      {!detail.isError && detail.data && (
        <>
          <AssessedLateFeeRow
            key={id}
            item={detail.data}
            expectedRevision={detail.data.rentLedgerRevision}
            defaultExpanded
            showLeaseLink
            onMutated={() => {
              for (const view of [
                "portfolio-late-fee-assessments",
                "lease-late-fee-assessments",
                "lease-late-fee-policies",
                "expectation-late-fee-assessments",
              ]) {
                void queryClient.invalidateQueries({ queryKey: scope.key(view) });
              }
            }}
          />
          <MoneyFacts
            value={detail.data}
            fields={[
              "timeZone",
              "accrualEndsOn",
              "accrualDays",
              "internalNotes",
              "assessedAt",
              "voidedAt",
              "voidReason",
            ]}
          />
        </>
      )}
    </section>
  );
}

function AssessedLateFeeRow<T extends AssessmentSummary & Partial<AssessmentListItem>>({
  item,
  showLeaseLink = false,
  expectedRevision,
  onMutated,
  defaultExpanded = false,
  resumeFrom,
}: {
  item: T;
  showLeaseLink?: boolean;
  expectedRevision: number;
  onMutated: (updatedItem?: T) => void;
  defaultExpanded?: boolean;
  resumeFrom?: string;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [expanded, setExpanded] = useState(defaultExpanded);
  const cardRef = useRef<HTMLDetailsElement>(null);
  const summaryRef = useRef<HTMLElement>(null);
  const saveResultRef = useRef<HTMLDivElement>(null);
  const balanceRef = useRef<HTMLDivElement>(null);
  const [confirmation, setConfirmation] = useState<{
    message: string;
    refreshed: boolean;
    previousItem: T;
    target: "balance" | "status";
  } | null>(null);
  const [activeAction, setActiveAction] = useState<{
    kind: "pay" | "waive" | "void";
    trigger: HTMLButtonElement;
  } | null>(null);
  const actionKind = activeAction?.kind;

  useEffect(() => {
    if (!activeAction) return;
    const form = cardRef.current?.querySelector(".late-fee-action-form");
    form?.scrollIntoView({ block: "start", inline: "nearest" });
    form?.querySelector<HTMLElement>("input, select, textarea")?.focus({ preventScroll: true });
  }, [activeAction]);

  useEffect(() => {
    if (!confirmation) return;
    if (confirmation.target === "status") {
      summaryRef.current?.scrollIntoView({ block: "start", inline: "nearest" });
      summaryRef.current?.focus({ preventScroll: true });
      return;
    }
    saveResultRef.current?.scrollIntoView({ block: "start", inline: "nearest" });
    balanceRef.current?.focus({ preventScroll: true });
  }, [confirmation]);

  function cancelAction() {
    activeAction?.trigger.focus();
    setActiveAction(null);
  }

  const detailOptions = lateFeeDetailOptions(scope, item.id);
  const detailKey = detailOptions.queryKey;
  const detailQuery = useQuery({
    ...detailOptions,
    enabled: expanded,
  });

  const detail: AssessmentDetail | undefined = detailQuery.data;
  const rev = detail?.rentLedgerRevision ?? expectedRevision;
  const waitingForRevision = !detailQuery.isSuccess;
  const assessment =
    confirmation?.refreshed && item === confirmation.previousItem && detail ? detail : item;
  const balanceHighlight =
    assessment.remainingBalanceMinor > 0 ? "late-fee-total-remaining" : undefined;

  async function confirmSaved(message: string, target: "balance" | "status" = "balance") {
    setExpanded(true);
    setActiveAction(null);
    await queryClient.cancelQueries({ queryKey: detailKey, exact: true });
    onMutated(item);
    const [, refreshed] = await Promise.all([
      queryClient.invalidateQueries({
        queryKey: scope.key("late-fee-assessment-detail"),
        predicate: (query) => query.queryKey[query.queryKey.length - 1] !== item.id,
      }),
      detailQuery.refetch({ cancelRefetch: false }),
    ]);
    setConfirmation({ message, refreshed: refreshed.isSuccess, previousItem: item, target });
  }

  return (
    <details
      ref={cardRef}
      className="child-record-card late-fee-assessment-card"
      open={expanded}
      onToggle={(event) => setExpanded(event.currentTarget.open)}
    >
      <summary ref={summaryRef}>
        <span className="late-fee-assessment-summary">
          <span>
            <span className="late-fee-assessment-heading">
              <strong>
                {item.periodStartsOn && item.periodEndsOn
                  ? `Rent period ${rentPeriodLabel({ periodStartsOn: item.periodStartsOn, periodEndsOn: item.periodEndsOn })}`
                  : `Assessment for ${formatDate(item.asOfDate)}`}
              </strong>
              <span className="record-pill">
                {PAYMENT_STATUS_LABELS[assessment.settlementStatus]}
              </span>
            </span>
            {item.sourceDriftWarning && <span className="record-pill">Source drift warning</span>}
            <span className="late-fee-assessment-accrual">
              As of {formatDate(item.asOfDate)} · Accrual started {formatDate(item.accrualStartsOn)}
            </span>
          </span>
          <span className="late-fee-assessment-balances">
            <span>
              Assessed <strong>{usd(item.assessedAmountMinor)}</strong>
            </span>
            <span className={balanceHighlight}>
              Remaining <strong>{usd(assessment.remainingBalanceMinor)}</strong>
            </span>
          </span>
        </span>
      </summary>
      <p role="status" className="late-fee-save-status late-fee-void-status">
        {confirmation?.target === "status" &&
          (confirmation.refreshed
            ? confirmation.message
            : `${confirmation.message} The assessment details could not be refreshed.`)}
      </p>
      <nav className="late-fee-assessment-links" aria-label="Related records">
        {showLeaseLink && (
          <Link
            to={`/leases/${item.leaseId}`}
            resumeFrom={resumeFrom}
            id={`fee-lease-${item.id}`}
            data-restore-record-focus
          >
            View lease
          </Link>
        )}
        <Link
          to={`/money?record=expectation&id=${item.rentExpectationId}`}
          resumeFrom={resumeFrom}
          id={`fee-rent-${item.id}`}
          data-restore-record-focus
        >
          View rent due
        </Link>
      </nav>
      {item.sourceDriftWarning && (
        <p role="alert">
          Rent receipts for this period changed after this fee was assessed. Review whether to keep,
          waive, or void this assessment.
        </p>
      )}
      <dl className="lease-detail-facts">
        <div>
          <dt>Lease clause</dt>
          <dd>{item.ruleBasisSnapshot}</dd>
        </div>
        {item.replacesAssessmentId && (
          <div>
            <dt>Replaces voided assessment</dt>
            <dd>
              <Link to={`/money?record=late_fee_assessment&id=${item.replacesAssessmentId}`}>
                Previous assessment
              </Link>
            </dd>
          </div>
        )}
        {item.replacedByAssessmentId && (
          <div>
            <dt>Replaced by assessment</dt>
            <dd>
              <Link to={`/money?record=late_fee_assessment&id=${item.replacedByAssessmentId}`}>
                Replacement assessment
              </Link>
            </dd>
          </div>
        )}
      </dl>
      {detailQuery.error && (
        <p role="alert">
          Detail unavailable: {detailQuery.error.message}{" "}
          <button type="button" onClick={() => void detailQuery.refetch()}>
            Retry loading assessment
          </button>
        </p>
      )}
      <div ref={saveResultRef} className="late-fee-save-result">
        <p role="status" className="late-fee-save-status">
          {confirmation?.target === "balance" &&
            (confirmation.refreshed
              ? confirmation.message
              : `${confirmation.message} The balance could not be refreshed.`)}
        </p>
        <dl className="late-fee-totals" aria-label="Late fee totals">
          <div>
            <dt>Assessed fee</dt>
            <dd>{usd(item.assessedAmountMinor)}</dd>
          </div>
          <div>
            <dt>Total waived</dt>
            <dd>{usd(assessment.waivedAmountMinor)}</dd>
          </div>
          <div>
            <dt>Total applied</dt>
            <dd>{usd(assessment.paidAmountMinor)}</dd>
          </div>
          <div ref={balanceRef} tabIndex={-1} className={balanceHighlight}>
            <dt>Remaining balance</dt>
            <dd>{usd(assessment.remainingBalanceMinor)}</dd>
          </div>
        </dl>
      </div>
      <details className="late-fee-calculation">
        <summary>Calculation breakdown</summary>
        {detailQuery.isPending && <p role="status">Loading calculation breakdown…</p>}
        {detail && (
          <ol aria-label="Frozen calculation steps">
            {detail.calculationSteps.map((step, idx) => {
              const description = describeCalculationStep(step);
              return (
                <li key={`${step.stepCode}-${idx}`}>
                  <strong>{ASSESSMENT_STEP_HEADINGS[step.stepCode] ?? step.label}</strong>
                  {typeof description === "string" ? (
                    <p>{description}</p>
                  ) : (
                    <dl className="late-fee-step-facts">
                      {description.facts.map(([label, value]) => (
                        <div key={label}>
                          <dt>{label}</dt>
                          <dd>{value}</dd>
                        </div>
                      ))}
                    </dl>
                  )}
                </li>
              );
            })}
          </ol>
        )}
      </details>
      {detail && (
        <>
          {detail.waivers.length > 0 && (
            <div>
              <h5>Waivers</h5>
              <ul className="late-fee-activity-list" aria-label="Waivers">
                {detail.waivers.map((waiver) => (
                  <li key={waiver.id}>
                    <div className="late-fee-activity-summary">
                      <strong>{usd(waiver.waivedAmountMinor)} waived</strong>
                      <time dateTime={waiver.waivedOn}>{formatDate(waiver.waivedOn)}</time>
                    </div>
                    <p>{waiver.reason}</p>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {detail.allocations.length > 0 && (
            <div>
              <h5>Fee payments</h5>
              <ul className="late-fee-activity-list" aria-label="Fee payments">
                {detail.allocations.map((payment) => (
                  <li key={payment.allocationId}>
                    <div className="late-fee-activity-summary">
                      <strong>{usd(payment.amountMinor)}</strong>
                      <time dateTime={payment.receivedOn}>{formatDate(payment.receivedOn)}</time>
                    </div>
                    <div className="late-fee-payment-meta">
                      <span className="record-pill">
                        {payment.receiptLifecycleStatus === "voided" ? "Voided" : "Applied"}
                      </span>
                      <Link
                        to={`/money?record=late_fee_receipt&id=${payment.receiptId}`}
                        resumeFrom={resumeFrom}
                        id={`fee-payment-${payment.allocationId}`}
                        data-restore-record-focus
                      >
                        View receipt
                      </Link>
                    </div>
                  </li>
                ))}
              </ul>
            </div>
          )}
        </>
      )}
      {scope.canWrite &&
        assessment.settlementStatus !== "voided" &&
        (assessment.remainingBalanceMinor > 0 || assessment.paidAmountMinor === 0) && (
          <footer className="command-form-actions">
            {assessment.remainingBalanceMinor > 0 && (
              <>
                <button
                  type="button"
                  className="command-primary-action"
                  disabled={waitingForRevision}
                  onClick={(event) =>
                    setActiveAction({ kind: "pay", trigger: event.currentTarget })
                  }
                >
                  Record late-fee payment
                </button>
                <button
                  type="button"
                  disabled={waitingForRevision}
                  onClick={(event) =>
                    setActiveAction({ kind: "waive", trigger: event.currentTarget })
                  }
                >
                  Waive
                </button>
              </>
            )}
            {assessment.paidAmountMinor === 0 && (
              <button
                type="button"
                disabled={waitingForRevision}
                onClick={(event) => setActiveAction({ kind: "void", trigger: event.currentTarget })}
              >
                Void assessment
              </button>
            )}
          </footer>
        )}
      {actionKind === "pay" && (
        <RecordStandaloneFeePaymentForm
          assessment={assessment}
          expectedRevision={rev}
          unavailable={waitingForRevision}
          onCancel={cancelAction}
          onCommitted={() => void confirmSaved("Late-fee payment recorded.")}
        />
      )}
      {actionKind === "waive" && (
        <WaiveAssessmentForm
          assessment={assessment}
          expectedRevision={rev}
          onCancel={cancelAction}
          onCommitted={() => void confirmSaved("Late-fee waiver recorded.")}
        />
      )}
      {actionKind === "void" && (
        <VoidAssessmentForm
          assessment={assessment}
          expectedRevision={rev}
          onCancel={cancelAction}
          onCommitted={() =>
            void confirmSaved("Late-fee assessment voided. This action is final.", "status")
          }
        />
      )}
    </details>
  );
}

function RecordStandaloneFeePaymentForm({
  assessment,
  expectedRevision,
  replacesReceiptId = null,
  previousReceivedOn,
  originalAllocations = [],
  unavailable = false,
  onCancel,
  onCommitted,
}: {
  assessment: AssessmentSummary;
  expectedRevision: number;
  replacesReceiptId?: string | null;
  previousReceivedOn?: string;
  originalAllocations?: FeeAllocation[];
  unavailable?: boolean;
  onCancel: () => void;
  onCommitted: (receiptId?: string) => void;
}) {
  const [receivedOn, setReceivedOn] = useState("");
  const [dollars, setDollars] = useState<string>();
  const [additional, setAdditional] = useState<FeeAllocation[]>();
  const [includeMore, setIncludeMore] = useState(false);
  const openFees = useOpenFeeTargets(assessment.leaseId, includeMore || Boolean(replacesReceiptId));
  const items = (openFees.data?.pages ?? []).flatMap((page) => page.items);
  const original = originalAllocations.find((line) => line.assessmentId === assessment.id);
  const amount =
    dollars ??
    cents(
      Math.min(
        original?.amountMinor ?? assessment.remainingBalanceMinor,
        assessment.remainingBalanceMinor,
      ),
    );
  const extras = (
    additional ?? originalAllocations.filter((line) => line.assessmentId !== assessment.id)
  ).filter((line) => line.assessmentId !== assessment.id);
  const total =
    (dollarCents(amount) ?? 0) + extras.reduce((sum, line) => sum + line.amountMinor, 0);
  const [method, setMethod] = useState<PaymentMethodKind>("check");
  const [maskedReference, setMaskedReference] = useState("");
  const [otherNote, setOtherNote] = useState("");
  const recovery = useOpsRecoveryCommand(
    assessment.leaseId,
    "finance.late_fee_receipt.create",
    "Record late-fee payment",
    () => onCommitted(),
  );
  const locked = recovery.status === "submitting" || recovery.status === "outcome_unknown";
  const canSave =
    !unavailable && (!extras.length || (openFees.isSuccess && validFeeAllocations(extras, items)));

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!canSave || locked) return;
    const minor = dollarCents(amount);
    if (!minor || minor <= 0 || minor > assessment.remainingBalanceMinor || !receivedOn) {
      recovery.setErrorMessage(
        "Enter the received date and an amount within the remaining balance.",
      );
      return;
    }
    if (method === "other" && !otherNote.trim()) {
      recovery.setErrorMessage("Other payment method note is required.");
      return;
    }
    const trimmedReference = maskedReference.trim();
    if (trimmedReference && !SAFE_MASKED_REFERENCE_PATTERN.test(trimmedReference)) {
      recovery.setErrorMessage(MASKED_REFERENCE_ERROR);
      return;
    }
    const payloadBody = {
      expectedRevision,
      receivedOn,
      amountMinor: total,
      currencyCode: "USD" as const,
      allocations: [{ assessmentId: assessment.id, amountMinor: minor }, ...extras],
      paymentMethodKind: method,
      paymentMethodLabel: null,
      maskedReference: trimmedReference || null,
      otherPaymentMethodNote: method === "other" ? otherNote.trim() : null,
      receivedByPartyId: null,
      replacesReceiptId,
      notes: null,
    };
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/late-fee-receipts", {
          params: { path: { lease_id: assessment.leaseId } },
          body: { ...payloadBody, idempotencyKey },
          headers,
        }),
    });
    if (result.ok) onCommitted(result.data?.id);
  }

  return (
    <form
      className="late-fee-action-form"
      onSubmit={(e) => void submit(e)}
      aria-label="Record late-fee payment"
    >
      <h5>
        {replacesReceiptId ? "Record replacement late-fee payment" : "Record late-fee payment"}
      </h5>
      {previousReceivedOn && (
        <p>
          Previous receipt date {formatDate(previousReceivedOn)}. Enter the actual date for this
          payment.
        </p>
      )}
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <label>
        Received date (required)
        <input
          type="date"
          required
          value={receivedOn}
          onChange={(e) => setReceivedOn(e.target.value)}
        />
      </label>
      <label>
        Amount USD (required)
        <input
          type="text"
          inputMode="decimal"
          required
          value={amount}
          onChange={(e) => setDollars(e.target.value)}
        />
      </label>
      <label>
        Payment method (required)
        <select value={method} onChange={(e) => setMethod(e.target.value as PaymentMethodKind)}>
          {PAYMENT_METHODS.map((item) => (
            <option key={item.value} value={item.value}>
              {item.label}
            </option>
          ))}
        </select>
      </label>
      <label>
        Masked reference (optional)
        <input
          type="text"
          maxLength={80}
          placeholder="Check **** 9182"
          aria-describedby={`late-fee-ref-hint-${assessment.id}`}
          value={maskedReference}
          onChange={(e) => setMaskedReference(e.target.value)}
        />
      </label>
      <p id={`late-fee-ref-hint-${assessment.id}`} className="field-hint">
        Optional masked reference: use * or • masking with up to 4 trailing digits (e.g. Check ****
        9182).
      </p>
      {method === "other" && (
        <label className="late-fee-action-wide">
          Other payment method note (required)
          <input
            type="text"
            required
            maxLength={200}
            value={otherNote}
            onChange={(e) => setOtherNote(e.target.value)}
          />
        </label>
      )}
      {includeMore || replacesReceiptId ? (
        <>
          <FeeTargetReadStatus query={openFees} />
          <ExtraFeeAllocations
            items={items}
            allocations={extras}
            primaryId={assessment.id}
            onChange={setAdditional}
            disabled={locked}
          />
          {openFees.hasNextPage && (
            <button
              type="button"
              onClick={() => void openFees.fetchNextPage()}
              disabled={locked || openFees.isFetching}
            >
              Load more allocation targets
            </button>
          )}
          <p>Total received {usd(total)}</p>
        </>
      ) : (
        <button type="button" onClick={() => setIncludeMore(true)}>
          Allocate to more fees
        </button>
      )}
      <div className="command-form-actions">
        <button type="submit" disabled={!canSave || locked}>
          {recovery.status === "submitting" ? "Recording…" : "Save late-fee payment"}
        </button>
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function WaiveAssessmentForm({
  assessment,
  expectedRevision,
  onCancel,
  onCommitted,
}: {
  assessment: AssessmentSummary;
  expectedRevision: number;
  onCancel: () => void;
  onCommitted: () => void;
}) {
  const [dollars, setDollars] = useState(cents(assessment.remainingBalanceMinor));
  const [waivedOn, setWaivedOn] = useState(assessment.asOfDate);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const recovery = useOpsRecoveryCommand(
    assessment.leaseId,
    "finance.late_fee_assessment.waive",
    "Waive late fee",
    onCommitted,
  );

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    const minor = dollarCents(dollars);
    if (!minor || minor <= 0 || !confirmed || !reason.trim()) {
      recovery.setErrorMessage("Enter a valid amount, reason, and confirmation.");
      return;
    }
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: {
        expectedRevision,
        assessmentId: assessment.id,
        waivedAmountMinor: minor,
        waivedOn,
        reason: reason.trim(),
        confirmed: true,
        internalNotes: null,
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/late-fee-assessments/{assessment_id}/waive", {
          params: { path: { assessment_id: assessment.id } },
          body: {
            expectedRevision,
            idempotencyKey,
            waivedAmountMinor: minor,
            waivedOn,
            reason: reason.trim(),
            confirmed: true,
            internalNotes: null,
          },
          headers,
        }),
    });
    if (result.ok) onCommitted();
  }

  return (
    <form
      className="late-fee-action-form"
      onSubmit={(e) => void submit(e)}
      aria-label="Waive late fee"
    >
      <h5>Waive late fee (partial or full)</h5>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <label>
        Waive amount USD (required)
        <input
          type="text"
          inputMode="decimal"
          required
          value={dollars}
          onChange={(e) => setDollars(e.target.value)}
        />
      </label>
      <label>
        Waived date (required)
        <input
          type="date"
          required
          value={waivedOn}
          onChange={(e) => setWaivedOn(e.target.value)}
        />
      </label>
      <label className="late-fee-action-wide">
        Reason (required; visible to tenant and owner)
        <textarea
          rows={3}
          required
          maxLength={1000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <label className="late-fee-action-check">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />{" "}
        Confirm waiver
      </label>
      <div className="command-form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
          {recovery.status === "submitting" ? "Waiving…" : "Confirm waive"}
        </button>
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function VoidAssessmentForm({
  assessment,
  expectedRevision,
  onCancel,
  onCommitted,
}: {
  assessment: AssessmentSummary;
  expectedRevision: number;
  onCancel: () => void;
  onCommitted: () => void;
}) {
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const consequenceId = useId();
  const recovery = useOpsRecoveryCommand(
    assessment.leaseId,
    "finance.late_fee_assessment.void",
    "Void late-fee assessment",
    onCommitted,
  );

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!confirmed || !reason.trim()) {
      recovery.setErrorMessage("Provide a reason and confirm before voiding.");
      return;
    }
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: {
        expectedRevision,
        assessmentId: assessment.id,
        confirmed: true,
        reason: reason.trim(),
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/late-fee-assessments/{assessment_id}/void", {
          params: { path: { assessment_id: assessment.id } },
          body: { expectedRevision, idempotencyKey, confirmed: true, reason: reason.trim() },
          headers,
        }),
    });
    if (result.ok) onCommitted();
  }

  return (
    <form
      className="late-fee-action-form late-fee-void-form"
      onSubmit={(e) => void submit(e)}
      aria-label="Void late-fee assessment"
    >
      <h5>Void late-fee assessment</h5>
      <p id={consequenceId}>
        Voiding is final. It removes this fee from the amount due and keeps it in history. Automatic
        assessment will skip this rent period.
      </p>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <label className="late-fee-action-wide">
        Void reason (required)
        <textarea
          rows={3}
          required
          maxLength={1000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <label className="late-fee-action-check">
        <input
          type="checkbox"
          aria-describedby={consequenceId}
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />{" "}
        Confirm voiding {usd(assessment.assessedAmountMinor)} assessment
      </label>
      <div className="command-form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
          {recovery.status === "submitting" ? "Voiding…" : "Confirm void"}
        </button>
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </div>
    </form>
  );
}

type CombinedReceipt = components["schemas"]["CombinedReceiptMutationResponse"];
export type CombinedPaymentResult = { receipt: CombinedReceipt } | { attemptKey: string };

export function SavedCombinedPayment({ result }: { result: CombinedPaymentResult }) {
  const { scope } = useWorkspace();
  const attemptKey = "attemptKey" in result ? result.attemptKey : undefined;
  const recovered = useQuery({
    queryKey: scope.key("saved-combined-payment", attemptKey),
    enabled: !!attemptKey,
    retry: false,
    staleTime: Infinity,
    queryFn: async ({ signal }) => {
      const { result } = readResult(
        await api.GET("/api/finance/command-operations/{idempotency_key}", {
          signal,
          params: { path: { idempotency_key: attemptKey! } },
        }),
      );
      if (!("rentReceipt" in result && "lateFeeReceipt" in result))
        throw new Error("The saved payment details are unavailable.");
      return result;
    },
  });
  const receipt = "receipt" in result ? result.receipt : recovered.data;
  return (
    <SavedItem title="Combined payment saved">
      {receipt ? (
        <>
          <MoneyFacts
            value={receipt}
            fields={["rentAmountMinor", "lateFeeAmountMinor", "totalAmountMinor"]}
            labels={{
              rentAmountMinor: "Applied to rent",
              lateFeeAmountMinor: "Applied to late fees",
              totalAmountMinor: "Total received",
            }}
          />
          <nav className="record-title-line" aria-label="Payment receipts">
            <Link to={`/money?record=receipt&id=${receipt.rentReceipt.id}`}>View rent receipt</Link>
            <Link to={`/money?record=late_fee_receipt&id=${receipt.lateFeeReceipt.id}`}>
              View late-fee receipt
            </Link>
          </nav>
        </>
      ) : recovered.isError ? (
        <div role="alert">
          <p>The payment is saved. Receipt details could not be loaded.</p>
          <button type="button" onClick={() => void recovered.refetch()}>
            Retry receipt details
          </button>
        </div>
      ) : (
        <p role="status">Loading receipt details…</p>
      )}
    </SavedItem>
  );
}

export function CombinedReceiptForm({
  leaseId,
  initialReceivedOn = "",
  initialExpectationId = "",
  initialMethod = "check",
  initialMaskedReference = "",
  initialOtherNote = "",
  onCancel,
  onCommitted,
}: {
  leaseId: string;
  initialReceivedOn?: string;
  initialExpectationId?: string;
  initialMethod?: PaymentMethodKind;
  initialMaskedReference?: string;
  initialOtherNote?: string;
  onCancel: () => void;
  onCommitted: (result: CombinedPaymentResult) => void;
}) {
  const { scope } = useWorkspace();
  const ledger = useLeaseLateFeePolicies(leaseId);
  const expectedRevision = ledger.data?.rentLedgerRevision ?? 0;
  const [receivedOn, setReceivedOn] = useState(initialReceivedOn);
  const [selectedExpId, setSelectedExpId] = useState(initialExpectationId);
  const [rentDollars, setRentDollars] = useState("");
  const [selectedFeeId, setSelectedFeeId] = useState("");
  const [feeDollars, setFeeDollars] = useState("");
  const [additionalFees, setAdditionalFees] = useState<FeeAllocation[]>([]);
  const [method, setMethod] = useState<PaymentMethodKind>(initialMethod);
  const [maskedReference, setMaskedReference] = useState(initialMaskedReference);
  const [otherNote, setOtherNote] = useState(initialOtherNote);
  const [reviewedSplit, setReviewedSplit] = useState<string>();
  const splitHintId = useId();
  const [duplicateMatchSig, setDuplicateMatchSig] = useState<string | null>(null);
  const [duplicateConfirmed, setDuplicateConfirmed] = useState(false);
  const [duplicateReason, setDuplicateReason] = useState("");
  const recovery = useOpsRecoveryCommand(
    leaseId,
    "finance.combined_receipt.create",
    "Record combined rent + late-fee payment",
    (reconciled) => {
      if (reconciled.attemptKey) onCommitted({ attemptKey: reconciled.attemptKey });
    },
  );

  function clearDuplicateState() {
    if (duplicateMatchSig !== null) {
      setDuplicateMatchSig(null);
      setDuplicateConfirmed(false);
      setDuplicateReason("");
    }
  }

  const expPages = useInfiniteQuery({
    queryKey: scope.key("combined-receipt-open-rent", leaseId),
    initialPageParam: null as string | null,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId, pageSize: 50, cursor: pageParam ?? undefined } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const feePages = useOpenFeeTargets(leaseId);

  const openRent = (expPages.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((e) => !e.voidedAt && e.outstandingAmountMinor > 0);
  const unpaidAssessments = (feePages.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => item.remainingBalanceMinor > 0 && item.settlementStatus !== "voided");

  const matchingPeriodFees = selectedExpId
    ? unpaidAssessments.filter((fee) => fee.rentExpectationId === selectedExpId)
    : [];
  const defaultFee =
    matchingPeriodFees.length === 1
      ? matchingPeriodFees[0]
      : !feePages.hasNextPage && unpaidAssessments.length === 1
        ? unpaidAssessments[0]
        : undefined;
  const effectiveFeeId = selectedFeeId || defaultFee?.id || "";
  const effectiveFee = unpaidAssessments.find((x) => x.id === effectiveFeeId);
  const effectiveFeeDollars =
    feeDollars !== "" ? feeDollars : effectiveFee ? cents(effectiveFee.remainingBalanceMinor) : "";
  const effectiveExp = openRent.find((x) => x.id === selectedExpId);
  const effectiveRentDollars =
    rentDollars !== ""
      ? rentDollars
      : effectiveExp
        ? cents(effectiveExp.outstandingAmountMinor)
        : "";

  const rentMinor = dollarCents(effectiveRentDollars) ?? 0;
  const feeMinor = dollarCents(effectiveFeeDollars) ?? 0;
  const feeAllocations = [
    { assessmentId: effectiveFeeId, amountMinor: feeMinor },
    ...additionalFees,
  ];
  const feeTotal = feeAllocations.reduce((sum, line) => sum + line.amountMinor, 0);
  const canVerifyTargets =
    ledger.isSuccess &&
    expPages.isSuccess &&
    feePages.isSuccess &&
    Boolean(effectiveExp && effectiveFee);
  const validAmounts =
    Boolean(effectiveExp && rentMinor > 0 && rentMinor <= effectiveExp.outstandingAmountMinor) &&
    validFeeAllocations(feeAllocations, unpaidAssessments);

  const splitKey = JSON.stringify([
    expectedRevision,
    selectedExpId,
    rentMinor,
    effectiveFeeId,
    feeAllocations,
  ]);
  const splitConfirmed = reviewedSplit === splitKey;
  const duplicateSignature = `${receivedOn}|${selectedExpId}|${rentMinor}`;
  const needsDuplicateConfirm =
    duplicateMatchSig !== null && duplicateMatchSig === duplicateSignature;
  const inputsLocked = recovery.status === "submitting" || recovery.status === "outcome_unknown";
  const showSplitHint = !splitConfirmed && !inputsLocked && !recovery.recoveryCheckFailed;

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!receivedOn || !canVerifyTargets || !validAmounts) {
      recovery.setErrorMessage(
        "Enter the received date and allocate amounts within the open rent and late-fee balances.",
      );
      return;
    }
    if (!splitConfirmed) {
      recovery.setErrorMessage("Confirm how the payment is split between rent and late fees.");
      return;
    }
    if (method === "other" && !otherNote.trim()) {
      recovery.setErrorMessage("Other payment method note is required.");
      return;
    }
    const trimmedReference = maskedReference.trim();
    if (trimmedReference && !SAFE_MASKED_REFERENCE_PATTERN.test(trimmedReference)) {
      recovery.setErrorMessage(MASKED_REFERENCE_ERROR);
      return;
    }
    if (needsDuplicateConfirm && (!duplicateConfirmed || !duplicateReason.trim())) {
      recovery.setErrorMessage(
        "Confirm recording a separate rent payment and provide a duplicate confirmation reason.",
      );
      return;
    }
    const submittedSig = duplicateSignature;
    const payloadBody = {
      expectedRevision,
      receivedOn: receivedOn,
      currencyCode: "USD" as const,
      rentAllocations: [{ expectationId: selectedExpId, amountMinor: rentMinor }],
      lateFeeAllocations: feeAllocations,
      paymentMethodKind: method,
      paymentMethodLabel: null,
      maskedReference: trimmedReference || null,
      otherPaymentMethodNote: method === "other" ? otherNote.trim() : null,
      receivedByPartyId: null,
      notes: null,
      duplicateConfirmed: needsDuplicateConfirm && duplicateConfirmed,
      duplicateReason: needsDuplicateConfirm && duplicateConfirmed ? duplicateReason.trim() : null,
    };
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/combined-receipts", {
          params: { path: { lease_id: leaseId } },
          body: { ...payloadBody, idempotencyKey },
          headers,
        }),
    });
    if (!result.ok) {
      if (isDuplicateReceiptError(result.error)) {
        setDuplicateMatchSig(submittedSig);
      }
      return;
    }
    onCommitted(result.data ? { receipt: result.data } : { attemptKey: result.attemptKey });
  }

  return (
    <form
      className="child-record-card combined-receipt-form"
      aria-label="Record combined rent and late-fee payment"
      onSubmit={(e) => void submit(e)}
    >
      <h5>Rent and late-fee payment</h5>
      <dl className="combined-receipt-totals">
        <div>
          <dt>Rent subtotal</dt>
          <dd>{usd(rentMinor)}</dd>
        </div>
        <div>
          <dt>Late fee subtotal</dt>
          <dd>{usd(feeTotal)}</dd>
        </div>
        <div>
          <dt>Total received</dt>
          <dd>{usd(rentMinor + feeTotal)}</dd>
        </div>
      </dl>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      {ledger.isError && (
        <p role="alert">
          Couldn’t verify the current lease ledger.{" "}
          <button type="button" onClick={() => void ledger.refetch()}>
            Retry loading the ledger
          </button>
        </p>
      )}
      {expPages.isPending && <p role="status">Loading open rent periods…</p>}
      {expPages.isError && (
        <p role="alert">
          Couldn’t load open rent periods.{" "}
          <button type="button" onClick={() => void expPages.refetch()}>
            Retry loading rent periods
          </button>
        </p>
      )}
      {expPages.isSuccess && !expPages.hasNextPage && !openRent.length && (
        <p>No open rent periods on this lease.</p>
      )}
      <FeeTargetReadStatus query={feePages} />
      {feePages.isSuccess && !feePages.hasNextPage && !unpaidAssessments.length && (
        <p>No unpaid late fees on this lease.</p>
      )}
      <div className="combined-receipt-grid">
        <label>
          Received date (required)
          <input
            type="date"
            required
            disabled={inputsLocked}
            value={receivedOn}
            onChange={(e) => {
              setReceivedOn(e.target.value);
              clearDuplicateState();
            }}
          />
        </label>
        <label>
          Payment method (required)
          <select value={method} onChange={(e) => setMethod(e.target.value as PaymentMethodKind)}>
            {PAYMENT_METHODS.map((item) => (
              <option key={item.value} value={item.value}>
                {item.label}
              </option>
            ))}
          </select>
        </label>
        {method === "other" && (
          <label className="combined-receipt-wide">
            Other payment method note (required)
            <input
              type="text"
              required
              maxLength={200}
              value={otherNote}
              onChange={(e) => setOtherNote(e.target.value)}
            />
          </label>
        )}
        <div className="combined-receipt-field">
          <label>
            Rent period (required)
            <select
              required
              disabled={inputsLocked}
              value={selectedExpId}
              onChange={(e) => {
                const nextExpId = e.target.value;
                setSelectedExpId(nextExpId);
                setReviewedSplit(undefined);
                const found = openRent.find((x) => x.id === nextExpId);
                if (found) setRentDollars(cents(found.outstandingAmountMinor));
                const nextPeriodFees = nextExpId
                  ? unpaidAssessments.filter((fee) => fee.rentExpectationId === nextExpId)
                  : [];
                if (nextPeriodFees.length === 1 && !additionalFees.length) {
                  setSelectedFeeId(nextPeriodFees[0].id);
                  setFeeDollars(cents(nextPeriodFees[0].remainingBalanceMinor));
                }
                clearDuplicateState();
              }}
            >
              <option value="">Select open rent period…</option>
              {openRent.map((exp) => (
                <option key={exp.id} value={exp.id}>
                  {[
                    exp.rentalName,
                    rentPeriodLabel(exp),
                    `due ${formatDate(exp.dueOn)}`,
                    `${usd(exp.outstandingAmountMinor)} open`,
                  ]
                    .filter(Boolean)
                    .join(" · ")}
                </option>
              ))}
            </select>
          </label>
          {expPages.hasNextPage && (
            <button
              type="button"
              disabled={inputsLocked || expPages.isFetchingNextPage}
              onClick={() => void expPages.fetchNextPage()}
            >
              {expPages.isFetchingNextPage ? "Loading rent periods…" : "Load more rent periods"}
            </button>
          )}
        </div>
        <label>
          Rent subtotal USD (required)
          <input
            type="text"
            inputMode="decimal"
            required
            disabled={inputsLocked}
            value={effectiveRentDollars}
            onChange={(e) => {
              setRentDollars(e.target.value);
              setReviewedSplit(undefined);
              clearDuplicateState();
            }}
          />
        </label>
        <div className="combined-receipt-field">
          <label>
            Assessed late fee (required)
            <select
              required
              disabled={inputsLocked}
              value={effectiveFeeId}
              onChange={(e) => {
                setSelectedFeeId(e.target.value);
                setReviewedSplit(undefined);
                const found = unpaidAssessments.find((x) => x.id === e.target.value);
                if (found) setFeeDollars(cents(found.remainingBalanceMinor));
              }}
            >
              <option value="">Select unpaid late fee…</option>
              {unpaidAssessments
                .filter((fee) => !additionalFees.some((line) => line.assessmentId === fee.id))
                .map((fee) => (
                  <option key={fee.id} value={fee.id}>
                    {assessmentOption(fee)}
                  </option>
                ))}
            </select>
          </label>
          {feePages.hasNextPage && (
            <button
              type="button"
              disabled={inputsLocked || feePages.isFetchingNextPage}
              onClick={() => void feePages.fetchNextPage()}
            >
              {feePages.isFetchingNextPage ? "Loading late fees…" : "Load more late fees"}
            </button>
          )}
        </div>
        <label>
          Late fee subtotal USD (required)
          <input
            type="text"
            inputMode="decimal"
            required
            disabled={inputsLocked}
            value={effectiveFeeDollars}
            onChange={(e) => {
              setFeeDollars(e.target.value);
              setReviewedSplit(undefined);
            }}
          />
        </label>
        {(additionalFees.length > 0 ||
          unpaidAssessments.some((fee) => fee.id !== effectiveFeeId)) && (
          <ExtraFeeAllocations
            items={unpaidAssessments}
            allocations={additionalFees}
            primaryId={effectiveFeeId}
            onChange={setAdditionalFees}
            disabled={inputsLocked}
          />
        )}
        <label className="combined-receipt-wide">
          Masked reference (optional, e.g. Check •••• 8888)
          <input
            type="text"
            maxLength={80}
            placeholder="Check **** 8888"
            value={maskedReference}
            onChange={(e) => setMaskedReference(e.target.value)}
          />
          <small className="field-hint">
            Use * or • masking with up to 4 trailing digits (e.g. Check **** 8888); leave blank if
            none.
          </small>
        </label>
      </div>
      {needsDuplicateConfirm && (
        <div className="record-detail-panel" role="region" aria-label="Duplicate payment review">
          <p>
            A matching active rent receipt already exists for this date and amount. Confirm only if
            this is a separate payment.
          </p>
          <label>
            <input
              type="checkbox"
              checked={duplicateConfirmed}
              onChange={(e) => setDuplicateConfirmed(e.target.checked)}
            />{" "}
            Confirm recording a separate rent payment
          </label>
          <label>
            Duplicate confirmation reason (required)
            <input
              type="text"
              required
              maxLength={500}
              value={duplicateReason}
              onChange={(e) => setDuplicateReason(e.target.value)}
            />
          </label>
        </div>
      )}
      <label className="combined-receipt-confirmation">
        <input
          type="checkbox"
          required
          disabled={inputsLocked}
          checked={splitConfirmed}
          onChange={(e) => setReviewedSplit(e.target.checked ? splitKey : undefined)}
        />
        I confirm the split between rent and late fees (required)
      </label>
      <StickyActionBar
        scope="page"
        disabled={
          inputsLocked ||
          recovery.status === "outcome_unknown" ||
          recovery.recoveryCheckFailed ||
          needsDuplicateConfirm
        }
        ariaLabel="Combined payment actions"
        className="form-actions"
      >
        <button
          type="submit"
          aria-describedby={showSplitHint ? splitHintId : undefined}
          disabled={
            inputsLocked ||
            recovery.recoveryCheckFailed ||
            !splitConfirmed ||
            !canVerifyTargets ||
            !validAmounts
          }
        >
          {recovery.status === "submitting"
            ? "Recording combined payment…"
            : "Save combined payment"}
        </button>
        {showSplitHint && (
          <span id={splitHintId} className="command-submit-hint">
            Confirm the split before saving.
          </span>
        )}
        {recovery.recoveryCheckFailed && (
          <button type="button" onClick={recovery.retryRecoveryCheck}>
            Retry recovery check
          </button>
        )}
        {recovery.status === "outcome_unknown" && (
          <button type="button" onClick={() => void recovery.checkOutcome()}>
            Check committed outcome
          </button>
        )}
        <button type="button" onClick={onCancel}>
          Cancel
        </button>
      </StickyActionBar>
    </form>
  );
}

export function LateFeeReceiptActions({
  receipt,
  canVerify,
  onMutated,
}: {
  receipt: Record<string, unknown>;
  canVerify: boolean;
  onMutated: () => void;
}) {
  const { scope } = useWorkspace();
  const navigate = useNavigate();
  const receiptId = scalar(receipt.id, "");
  const leaseId = scalar(receipt.leaseId, "");
  const voidedAt = receipt.voidedAt ? scalar(receipt.voidedAt, "") : null;
  const replacesReceiptId = receipt.replacesReceiptId
    ? scalar(receipt.replacesReceiptId, "")
    : null;
  const replacedByReceiptId = receipt.replacedByReceiptId
    ? scalar(receipt.replacedByReceiptId, "")
    : null;
  const revision = typeof receipt.rentLedgerRevision === "number" ? receipt.rentLedgerRevision : 0;

  const [mode, setMode] = useState<"void" | "replace" | null>(null);
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const [selectedAssessmentId, setSelectedAssessmentId] = useState<string>();
  const originalAllocations = Array.isArray(receipt.allocations)
    ? (receipt.allocations as FeeAllocation[])
    : [];
  const originalReceiptDate =
    typeof receipt.receivedOn === "string" ? receipt.receivedOn : undefined;

  const voidRecovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_receipt.void",
    "Void late-fee payment",
    () => {
      setMode(null);
      onMutated();
    },
  );

  const openAssessments = useOpenFeeTargets(leaseId, mode === "replace");

  const unpaid = (openAssessments.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => item.remainingBalanceMinor > 0 && item.settlementStatus !== "voided");

  const defaultAssessmentId = originalAllocations[0]?.assessmentId ?? "";
  const chosenAssessment = unpaid.find(
    (item) => item.id === (selectedAssessmentId ?? defaultAssessmentId),
  );
  const pairedRentActive = Boolean(receipt.pairedRentReceiptId && !receipt.pairedRentVoided);

  async function submitVoid(event: React.FormEvent) {
    event.preventDefault();
    voidRecovery.setErrorMessage(null);
    if (!canVerify) return;
    if (!confirmed || !reason.trim()) {
      voidRecovery.setErrorMessage("Provide a reason and confirm before voiding this receipt.");
      return;
    }
    const result = await voidRecovery.execute({
      expectedRevision: revision,
      recoveryPayload: {
        expectedRevision: revision,
        receiptId,
        confirmed: true,
        reason: reason.trim(),
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/late-fee-receipts/{receipt_id}/void", {
          params: { path: { receipt_id: receiptId } },
          body: {
            expectedRevision: revision,
            idempotencyKey,
            confirmed: true,
            reason: reason.trim(),
          },
          headers,
        }),
    });
    if (result.ok) {
      setMode(null);
      onMutated();
    }
  }

  return (
    <section aria-label="Late-fee payment actions" className="record-detail-panel">
      {(replacesReceiptId || replacedByReceiptId) && (
        <nav aria-label="Correction history">
          {replacesReceiptId && (
            <Link to={`/money?record=late_fee_receipt&id=${replacesReceiptId}`}>
              Previous late-fee payment
            </Link>
          )}
          {replacedByReceiptId && (
            <Link to={`/money?record=late_fee_receipt&id=${replacedByReceiptId}`}>
              Replacement late-fee payment
            </Link>
          )}
        </nav>
      )}
      {scope.canWrite && !voidedAt && mode !== "void" && (
        <button type="button" disabled={!canVerify} onClick={() => setMode("void")}>
          Void late-fee payment
        </button>
      )}
      {scope.canWrite && voidedAt && !replacedByReceiptId && mode !== "replace" && (
        <button type="button" disabled={!canVerify} onClick={() => setMode("replace")}>
          Record replacement late-fee payment
        </button>
      )}
      {mode === "void" && (
        <form
          className="late-fee-action-form"
          onSubmit={(e) => void submitVoid(e)}
          aria-label="Void late-fee payment"
        >
          <h4>Void late-fee payment</h4>
          {pairedRentActive && (
            <p>
              The linked rent receipt stays recorded. Review it separately if its amount also needs
              correction.
            </p>
          )}
          {voidRecovery.errorMessage && <p role="alert">{voidRecovery.errorMessage}</p>}
          <label className="late-fee-action-wide">
            Void reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label className="late-fee-action-check">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm voiding this late-fee payment
          </label>
          <div className="form-actions">
            <button type="submit" disabled={!canVerify || voidRecovery.status === "submitting"}>
              {voidRecovery.status === "submitting" ? "Voiding…" : "Confirm void payment"}
            </button>
            {voidRecovery.status === "outcome_unknown" && (
              <button type="button" onClick={() => void voidRecovery.checkOutcome()}>
                Check committed outcome
              </button>
            )}
            <button type="button" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {mode === "replace" && (
        <div className="child-record-card">
          <FeeTargetReadStatus query={openAssessments} />
          {openAssessments.isSuccess && !openAssessments.hasNextPage && unpaid.length === 0 && (
            <p>No unpaid late-fee assessments remain on this lease.</p>
          )}
          {openAssessments.hasNextPage && (
            <button
              type="button"
              disabled={openAssessments.isFetching}
              onClick={() => void openAssessments.fetchNextPage()}
            >
              {openAssessments.isFetchingNextPage ? "Loading late fees…" : "Load more late fees"}
            </button>
          )}
          {openAssessments.isSuccess && defaultAssessmentId && !chosenAssessment && (
            <p>
              The original assessment is outside the loaded results or has no unpaid balance. Load
              more results if available or select an eligible assessment.
            </p>
          )}
          {unpaid.length > 0 && (
            <>
              <label>
                Target late-fee assessment
                <select
                  value={chosenAssessment?.id ?? ""}
                  onChange={(e) => setSelectedAssessmentId(e.target.value)}
                >
                  <option value="">Choose an assessment</option>
                  {unpaid.map((fee) => (
                    <option key={fee.id} value={fee.id}>
                      {assessmentOption(fee)}
                    </option>
                  ))}
                </select>
              </label>
              {chosenAssessment && (
                <RecordStandaloneFeePaymentForm
                  assessment={chosenAssessment}
                  expectedRevision={revision}
                  replacesReceiptId={receiptId}
                  previousReceivedOn={originalReceiptDate}
                  originalAllocations={originalAllocations}
                  unavailable={!canVerify || !openAssessments.isSuccess}
                  onCancel={() => setMode(null)}
                  onCommitted={(newId) => {
                    setMode(null);
                    onMutated();
                    if (newId) void navigate(`/money?record=late_fee_receipt&id=${newId}`);
                  }}
                />
              )}
            </>
          )}
        </div>
      )}
    </section>
  );
}

const NIGHTLY_ASSESSMENT_MESSAGES = {
  completed: "Completed.",
  failed: "The last assessment failed. Some eligible fees may still need to be assessed.",
  timed_out: "The last assessment timed out. Some eligible fees may still need to be assessed.",
  unavailable: "Assessment could not run. Some eligible fees may still need to be assessed.",
} satisfies Record<components["schemas"]["NightlyLateFeeAttemptResponse"]["outcome"], string>;

function NightlyLateFeeStatus() {
  const { scope } = useWorkspace();
  const status = useQuery({
    queryKey: scope.key("nightly-late-fee-status"),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(await api.GET("/api/late-fees/nightly-status", { signal })),
  });
  const attempt = status.isError ? null : status.data?.attempt;
  return (
    <div className="record-detail-note">
      <strong>Nightly late-fee assessment</strong>
      <div role="status">
        {!status.isPending &&
          (attempt ? (
            <>
              {NIGHTLY_ASSESSMENT_MESSAGES[attempt.outcome]} Last attempt ended{" "}
              <time dateTime={attempt.completedAt}>{formatHomeTime(attempt.completedAt)}</time>.
            </>
          ) : (
            "Nightly assessment status is unavailable."
          ))}
      </div>
    </div>
  );
}

function lateFeeActionGroup(status: AssessmentListItem["settlementStatus"]) {
  if (status === "unpaid" || status === "partially_paid") return 0;
  if (status === "paid" || status === "waived") return 1;
  return 2;
}

function sortLateFeeAssessments(items: AssessmentListItem[]) {
  return [...items].sort((left, right) => {
    const leftGroup = lateFeeActionGroup(left.settlementStatus);
    const rightGroup = lateFeeActionGroup(right.settlementStatus);
    if (leftGroup !== rightGroup) return leftGroup - rightGroup;

    const leftPeriod = left.periodStartsOn ?? "";
    const rightPeriod = right.periodStartsOn ?? "";
    if (leftPeriod !== rightPeriod) {
      // Open fees: oldest overdue first; settled/voided: newest first.
      return leftGroup === 0
        ? leftPeriod.localeCompare(rightPeriod)
        : rightPeriod.localeCompare(leftPeriod);
    }

    const byAsOf = right.asOfDate.localeCompare(left.asOfDate);
    if (byAsOf !== 0) return byAsOf;

    return left.id.localeCompare(right.id);
  });
}

export function MoneyLateFeesQueue() {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const cursor = params.get("cursor") ?? undefined;
  const propertyId = params.get("propertyId") ?? undefined;
  const leaseId = params.get("leaseId") ?? undefined;
  const ownerScope = params.has("ownerId");
  const needsScope = ownerScope && !propertyId && !leaseId;
  const leases = useInfiniteQuery({
    queryKey: scope.key("late-fee-scope-leases", propertyId),
    initialPageParam: undefined as string | undefined,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/leases/directory", {
          signal,
          params: { query: { propertyId, limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const leaseChoices = (leases.data?.pages ?? []).flatMap((page) => page.items);
  const policyVersionId = params.get("policyVersionId") ?? undefined;
  const policies = useLeaseLateFeePolicies(leaseId ?? "", Boolean(leaseId && policyVersionId));
  const selectedPolicy = policies.data?.items.find((policy) => policy.id === policyVersionId);
  const settlementStatus = (params.get("settlementStatus") ?? undefined) as
    AssessmentSummary["settlementStatus"] | undefined;
  const filterKey = params.toString();
  const restoredAssessment = params.get("feeReview");
  const [savedAssessment, setSavedAssessment] = useState<{
    filterKey: string;
    item: AssessmentListItem;
    index: number;
  } | null>(null);

  const syncStatus = useAutoLateFeeSync({
    leaseId,
    propertyId,
    enabled: !needsScope && cursor === undefined,
    onCreated: () => {
      void queryClient.invalidateQueries({
        queryKey: scope.key("portfolio-late-fee-assessments"),
      });
    },
  });

  const queue = useQuery({
    queryKey: scope.key(
      "portfolio-late-fee-assessments",
      propertyId,
      leaseId,
      policyVersionId,
      settlementStatus,
      cursor,
    ),
    enabled: !needsScope,
    retry: false,
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/late-fee-assessments", {
        signal,
        params: {
          query: {
            propertyId,
            leaseId,
            policyVersionId,
            settlementStatus,
            cursor,
            pageSize: MONEY_DIRECTORY_PAGE_SIZE,
          },
        },
      });
      if (!result.data)
        throw new MutationFailure(
          normalizeApiError(result.response.status, result.error),
          false,
          result.response.status,
        );
      return result.data;
    },
  });
  const expiredCursor = Boolean(
    cursor &&
    queue.error instanceof MutationFailure &&
    ["cursor_expired", "cursor_filter_mismatch", "cursor_invalid"].includes(
      queue.error.problem.code,
    ),
  );

  const assessmentsInView = [...(queue.data?.items ?? [])];
  if (
    savedAssessment?.filterKey === filterKey &&
    !assessmentsInView.some((item) => item.id === savedAssessment.item.id)
  ) {
    assessmentsInView.splice(savedAssessment.index, 0, savedAssessment.item);
  }
  const assessmentLeaseIds = [...new Set(assessmentsInView.map((item) => item.leaseId))].sort();
  const contexts = useQuery({
    queryKey: scope.key("money-property-contexts", [], assessmentLeaseIds),
    enabled: assessmentLeaseIds.length > 0,
    queryFn: ({ signal }) => readMoneyPropertyContexts([], assessmentLeaseIds, signal),
  });

  const groups = new Map<string | undefined, AssessmentListItem[]>();
  for (const item of assessmentsInView) {
    const groupId = contexts.data?.leaseProperties[item.leaseId] ?? propertyId;
    const group = groups.get(groupId);
    if (group) group.push(item);
    else groups.set(groupId, [item]);
  }

  const propertyName = (id: string | undefined) =>
    id ? contexts.data?.propertyNames[id] : undefined;
  const orderedGroups = [...groups]
    .sort(([left], [right]) => comparePropertyNames(propertyName(left), propertyName(right)))
    .map(([groupId, items]) => [groupId, sortLateFeeAssessments(items)] as const);

  function updateFilter(key: string, value: string | null) {
    setSavedAssessment(null);
    const next = new URLSearchParams(params);
    next.delete("cursor");
    next.delete("feeReview");
    if (key === "propertyId" || key === "leaseId") {
      next.delete("ownerId");
      next.delete("policyVersionId");
      if (key === "propertyId") next.delete("leaseId");
    }
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true, preventScrollReset: true });
  }

  return (
    <section aria-label="Late fees queue" className="money-directory">
      <h3>Assessed late fees</h3>
      {managedHostedMode() && <NightlyLateFeeStatus />}
      {ownerScope && (
        <p>
          Late fees use property and lease scope. Choose a property or lease, or{" "}
          <button type="button" onClick={() => updateFilter("ownerId", null)}>
            Open workspace late fees
          </button>
          .
        </p>
      )}
      {syncStatus}
      {policyVersionId && (
        <div className="child-record-heading">
          <p>
            {selectedPolicy ? (
              <>
                <strong>Policy version {selectedPolicy.versionNumber}</strong>
                {" · Effective "}
                {formatDate(selectedPolicy.effectiveOn)}
              </>
            ) : leaseId && policies.isPending ? (
              "Loading policy details…"
            ) : (
              "Showing assessments for the selected late-fee policy."
            )}
          </p>
          <button type="button" onClick={() => updateFilter("policyVersionId", null)}>
            Clear policy filter
          </button>
        </div>
      )}
      {(() => {
        const feeChips: { key: string; label: string }[] = [];
        if (leaseId) {
          const matchedLease = leaseChoices.find((lease) => lease.id === leaseId);
          feeChips.push({
            key: "leaseId",
            label: matchedLease?.rentalName ? `Lease: ${matchedLease.rentalName}` : "Lease filter",
          });
        }
        if (settlementStatus)
          feeChips.push({
            key: "settlementStatus",
            label: `Status: ${PAYMENT_STATUS_LABELS[settlementStatus] ?? settlementStatus}`,
          });
        const hasAnyFeeFilter = Boolean(propertyId || leaseId || settlementStatus);
        const clearFeeFilters = () => {
          setSavedAssessment(null);
          const next = new URLSearchParams(params);
          for (const key of [
            "propertyId",
            "leaseId",
            "settlementStatus",
            "policyVersionId",
            "cursor",
            "feeReview",
          ])
            next.delete(key);
          setParams(next, { replace: true, preventScrollReset: true });
        };
        return (
          <div className="money-directory-filters">
            <FilterBarSheet
              title="Late fee filters"
              activeCount={feeChips.length}
              onClear={clearFeeFilters}
              showClear={hasAnyFeeFilter}
              primarySlot={
                <MoneyPropertySelect
                  value={propertyId ?? ""}
                  onSelect={(id) => updateFilter("propertyId", id || null)}
                />
              }
              activeChips={
                feeChips.length > 0 ? (
                  <>
                    {feeChips.map((chip) => (
                      <FilterChip
                        key={chip.key}
                        label={chip.label}
                        onRemove={() => updateFilter(chip.key, null)}
                      />
                    ))}
                  </>
                ) : undefined
              }
            >
              <div>
                <label>
                  Lease
                  <select
                    value={leaseId ?? ""}
                    onChange={(event) => updateFilter("leaseId", event.target.value || null)}
                  >
                    <option value="">All leases</option>
                    {leaseId && !leaseChoices.some((lease) => lease.id === leaseId) && (
                      <option value={leaseId}>Selected lease</option>
                    )}
                    {leaseChoices.map((lease) => (
                      <option key={lease.id} value={lease.id}>
                        {[
                          lease.propertyName,
                          lease.rentalName,
                          `from ${formatDate(lease.contractStartsOn)}`,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </option>
                    ))}
                  </select>
                </label>
                {leases.isError && (
                  <p role="alert">
                    Lease choices are unavailable.{" "}
                    <button type="button" onClick={() => void leases.refetch()}>
                      Retry loading leases
                    </button>
                  </p>
                )}
                {leases.hasNextPage && (
                  <button
                    type="button"
                    disabled={leases.isFetching}
                    onClick={() => void leases.fetchNextPage()}
                  >
                    Load more leases
                  </button>
                )}
              </div>
              <label>
                Payment status
                <select
                  value={settlementStatus ?? ""}
                  onChange={(e) => updateFilter("settlementStatus", e.target.value || null)}
                >
                  <option value="">Any</option>
                  {Object.entries(PAYMENT_STATUS_LABELS).map(([status, label]) => (
                    <option key={status} value={status}>
                      {label}
                    </option>
                  ))}
                </select>
              </label>
            </FilterBarSheet>
          </div>
        );
      })()}
      {!needsScope && queue.isPending && <p role="status">Loading assessed late fees…</p>}
      {!needsScope && queue.error && (
        <div role="alert">
          <p>Assessed late fees are unavailable: {queue.error.message}</p>
          <button
            type="button"
            onClick={() => (expiredCursor ? updateFilter("cursor", null) : void queue.refetch())}
          >
            {expiredCursor ? "Back to first page" : "Retry"}
          </button>
        </div>
      )}
      {!needsScope && queue.isSuccess && assessmentsInView.length === 0 && (
        <p>No assessed late fees match these filters.</p>
      )}
      {!needsScope && assessmentsInView.length > 0 && (
        <>
          {contexts.isError && (
            <p role="status">
              Property names could not be loaded.{" "}
              <button type="button" onClick={() => void contexts.refetch()}>
                Retry property names
              </button>
            </p>
          )}
          {orderedGroups.map(([groupId, assessments]) => {
            const name =
              propertyName(groupId) ||
              (contexts.isFetching ? "Loading property…" : "Property unavailable");
            return (
              <section
                key={groupId ?? "unassigned"}
                className="money-property-group"
                aria-label={name}
              >
                <header className="money-property-group-heading">
                  <h3>
                    {groupId ? <Link to={`/properties/${groupId}/overview`}>{name}</Link> : name}
                  </h3>
                  <span>
                    {assessments.length} {assessments.length === 1 ? "assessment" : "assessments"}{" "}
                    {(cursor || queue.data?.nextCursor) && "on this results page"}
                  </span>
                </header>
                <MoneyPropertyPages
                  key={`${filterKey}:${assessments.some((item) => item.id === restoredAssessment)}`}
                  items={assessments}
                  name={name}
                  initialPage={Math.max(
                    0,
                    Math.floor(
                      assessments.findIndex((item) => item.id === restoredAssessment) /
                        MONEY_PAGE_SIZE,
                    ),
                  )}
                >
                  {(visibleAssessments) => (
                    <div className="money-record-list">
                      {visibleAssessments.map((item) => {
                        const returnParams = new URLSearchParams(params);
                        returnParams.set("feeReview", item.id);
                        return (
                          <AssessedLateFeeRow
                            key={item.id}
                            item={item}
                            showLeaseLink={!leaseId}
                            expectedRevision={0}
                            defaultExpanded={item.id === restoredAssessment}
                            resumeFrom={`/money?${returnParams.toString()}`}
                            onMutated={(updatedItem) => {
                              if (updatedItem) {
                                setSavedAssessment({
                                  filterKey,
                                  item: updatedItem,
                                  index: assessmentsInView.findIndex(
                                    (assessment) => assessment.id === updatedItem.id,
                                  ),
                                });
                              } else {
                                setSavedAssessment((current) =>
                                  current?.item.id === item.id ? null : current,
                                );
                              }
                              void queryClient.invalidateQueries({
                                queryKey: scope.key("portfolio-late-fee-assessments"),
                              });
                              void queryClient.invalidateQueries({
                                queryKey: scope.key("lease-late-fee-assessments", item.leaseId),
                              });
                              void queryClient.invalidateQueries({
                                queryKey: scope.key("lease-late-fee-policies", item.leaseId),
                              });
                              void queryClient.invalidateQueries({
                                queryKey: scope.key("expectation-late-fee-assessments"),
                              });
                            }}
                          />
                        );
                      })}
                    </div>
                  )}
                </MoneyPropertyPages>
              </section>
            );
          })}
        </>
      )}
      {!needsScope && (
        <MoneyResultsPager
          cursor={expiredCursor ? undefined : cursor}
          nextCursor={queue.data?.nextCursor}
          onPage={(value) => {
            setSavedAssessment(null);
            const next = new URLSearchParams(params);
            next.delete("feeReview");
            if (value) next.set("cursor", value);
            else next.delete("cursor");
            setParams(next);
          }}
        />
      )}
    </section>
  );
}

function LeaseLevelWaiverPanel({ leaseId, onMutated }: { leaseId: string; onMutated: () => void }) {
  const { scope } = useWorkspace();
  const [mode, setMode] = useState<"waive" | "revoke" | null>(null);
  const [reason, setReason] = useState("");
  const [waiveOpen, setWaiveOpen] = useState(true);
  const [confirmed, setConfirmed] = useState(false);

  const waiverQuery = useQuery({
    queryKey: scope.key("lease-late-fee-waiver", leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-waiver", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const createRecovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_lease_waiver.create",
    "Waive late fees at lease level",
    () => {
      setMode(null);
      setReason("");
      setConfirmed(false);
      onMutated();
    },
  );

  const revokeRecovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_lease_waiver.revoke",
    "Resume automatic late fees",
    () => {
      setMode(null);
      setReason("");
      setConfirmed(false);
      onMutated();
    },
  );

  const activeWaiver = waiverQuery.data?.activeWaiver ?? null;
  const revision = waiverQuery.data?.rentLedgerRevision ?? 0;

  async function submitCreate(event: React.FormEvent) {
    event.preventDefault();
    createRecovery.setErrorMessage(null);
    if (!waiverQuery.isSuccess) return;
    if (!reason.trim() || !confirmed) {
      createRecovery.setErrorMessage("Provide a reason and confirm the lease-level waiver.");
      return;
    }
    const result = await createRecovery.execute({
      expectedRevision: revision,
      recoveryPayload: {
        expectedRevision: revision,
        reason: reason.trim(),
        waiveOpenAssessments: waiveOpen,
        confirmed: true,
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/late-fee-waiver", {
          params: { path: { lease_id: leaseId } },
          body: {
            expectedRevision: revision,
            idempotencyKey,
            reason: reason.trim(),
            waiveOpenAssessments: waiveOpen,
            internalNotes: null,
            confirmed: true,
          },
          headers,
        }),
    });
    if (result.ok) {
      setMode(null);
      setReason("");
      setConfirmed(false);
      onMutated();
    }
  }

  async function submitRevoke(event: React.FormEvent) {
    event.preventDefault();
    revokeRecovery.setErrorMessage(null);
    if (!waiverQuery.isSuccess) return;
    if (!reason.trim() || !confirmed) {
      revokeRecovery.setErrorMessage("Provide a reason and confirm resuming auto-assessment.");
      return;
    }
    const result = await revokeRecovery.execute({
      expectedRevision: revision,
      recoveryPayload: {
        expectedRevision: revision,
        reason: reason.trim(),
        confirmed: true,
      },
      dispatch: (idempotencyKey, headers) =>
        api.POST("/api/leases/{lease_id}/late-fee-waiver/revoke", {
          params: { path: { lease_id: leaseId } },
          body: {
            expectedRevision: revision,
            idempotencyKey,
            reason: reason.trim(),
            confirmed: true,
          },
          headers,
        }),
    });
    if (result.ok) {
      setMode(null);
      setReason("");
      setConfirmed(false);
      onMutated();
    }
  }

  return (
    <div className="record-detail-panel" aria-label="Automatic late-fee assessment">
      <div className="child-record-heading">
        <h4>Automatic assessment &amp; lease-level waiver</h4>
        {scope.canWrite && waiverQuery.isSuccess && !activeWaiver && mode !== "waive" && (
          <button
            type="button"
            onClick={() => {
              setReason("");
              setWaiveOpen(true);
              setConfirmed(false);
              setMode("waive");
            }}
          >
            Waive late fees at lease level
          </button>
        )}
        {scope.canWrite && waiverQuery.isSuccess && activeWaiver && mode !== "revoke" && (
          <button
            type="button"
            onClick={() => {
              setReason("");
              setConfirmed(false);
              setMode("revoke");
            }}
          >
            Resume auto-assessment
          </button>
        )}
      </div>
      {waiverQuery.isPending && <p role="status">Loading lease waiver status…</p>}
      {waiverQuery.error && (
        <p role="alert">
          Lease waiver status unavailable: {waiverQuery.error.message}{" "}
          <button type="button" onClick={() => void waiverQuery.refetch()}>
            Retry loading lease waiver
          </button>
        </p>
      )}
      {waiverQuery.data && !activeWaiver && (
        <p>
          <strong>Auto-assessment active.</strong> Overdue rent periods past the grace period are
          automatically assessed under the active lease policy. You can waive individual late fees
          from Money or waive all late fees at the lease level here.
        </p>
      )}
      {activeWaiver && (
        <p role="status">
          <strong>Late fees waived at lease level.</strong> Automatic assessment is paused —{" "}
          {activeWaiver.reason}
          {activeWaiver.waivedOpenAssessmentsCount > 0
            ? ` (${activeWaiver.waivedOpenAssessmentsCount} open fee(s) also waived)`
            : ""}
          . Periods becoming eligible or delinquent days falling while this waiver is active are
          permanently excluded from automatic assessment and will not be back-charged when resumed.
        </p>
      )}
      {scope.canWrite && mode === "waive" && (
        <form
          onSubmit={(e) => void submitCreate(e)}
          aria-label="Waive late fees at lease level"
          className="child-record-card late-fee-action-form"
        >
          <h5>Waive late fees for this lease</h5>
          {createRecovery.errorMessage && <p role="alert">{createRecovery.errorMessage}</p>}
          <label className="late-fee-action-wide">
            Reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label className="late-fee-action-check">
            <input
              type="checkbox"
              checked={waiveOpen}
              onChange={(e) => setWaiveOpen(e.target.checked)}
            />{" "}
            Also waive all currently unpaid late fees on this lease (fails if any open fee has a
            processing payment reservation)
          </label>
          <label className="late-fee-action-check">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm pausing automatic late-fee assessment for this lease (required)
          </label>
          <div className="form-actions">
            <button
              type="submit"
              disabled={!waiverQuery.isSuccess || createRecovery.status === "submitting"}
            >
              {createRecovery.status === "submitting" ? "Saving…" : "Confirm lease-level waiver"}
            </button>
            {createRecovery.status === "outcome_unknown" && (
              <button type="button" onClick={() => void createRecovery.checkOutcome()}>
                Check committed outcome
              </button>
            )}
            <button type="button" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
      {scope.canWrite && mode === "revoke" && (
        <form
          onSubmit={(e) => void submitRevoke(e)}
          aria-label="Resume automatic late-fee assessment"
          className="child-record-card late-fee-action-form"
        >
          <h5>Resume automatic late-fee assessment</h5>
          <p className="record-detail-note">
            Only future delinquent periods or days after resumption will be automatically assessed;
            the waived interval remains permanently excluded.
          </p>
          {revokeRecovery.errorMessage && <p role="alert">{revokeRecovery.errorMessage}</p>}
          <label className="late-fee-action-wide">
            Reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label className="late-fee-action-check">
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm resuming automatic late-fee assessment (required)
          </label>
          <div className="form-actions">
            <button
              type="submit"
              disabled={!waiverQuery.isSuccess || revokeRecovery.status === "submitting"}
            >
              {revokeRecovery.status === "submitting" ? "Resuming…" : "Confirm resume"}
            </button>
            {revokeRecovery.status === "outcome_unknown" && (
              <button type="button" onClick={() => void revokeRecovery.checkOutcome()}>
                Check committed outcome
              </button>
            )}
            <button type="button" onClick={() => setMode(null)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </div>
  );
}

export function ExpectationLateFeesPanel({
  expectationId,
  leaseId,
}: {
  expectationId: string;
  leaseId: string;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const { hash } = useLocation();
  const sectionRef = useRef<HTMLElement>(null);
  useEffect(() => {
    if (hash !== "#rent-period-late-fees") return;
    sectionRef.current?.scrollIntoView();
    sectionRef.current?.focus({ preventScroll: true });
  }, [hash, expectationId]);

  const syncStatus = useAutoLateFeeSync({
    leaseId,
    rentExpectationId: expectationId,
    enabled: Boolean(expectationId && leaseId),
    onCreated: () => {
      void queryClient.invalidateQueries({
        queryKey: scope.key("expectation-late-fee-assessments", expectationId),
      });
      void queryClient.invalidateQueries({
        queryKey: scope.key("lease-late-fee-assessments", leaseId),
      });
      void queryClient.invalidateQueries({
        queryKey: scope.key("portfolio-late-fee-assessments"),
      });
    },
  });

  const assessmentsQuery = useInfiniteQuery({
    queryKey: scope.key("expectation-late-fee-assessments", expectationId),
    enabled: Boolean(expectationId),
    initialPageParam: null as string | null,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments", {
          signal,
          params: {
            query: {
              leaseId: leaseId || undefined,
              rentExpectationId: expectationId,
              includeVoided: true,
              cursor: pageParam ?? undefined,
              pageSize: 50,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const waiverQuery = useQuery({
    queryKey: scope.key("lease-late-fee-waiver", leaseId),
    enabled: Boolean(leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-waiver", {
          signal,
          params: { path: { lease_id: leaseId } },
        }),
      ),
  });

  const items = (assessmentsQuery.data?.pages ?? []).flatMap((page) => page.items);
  const activeWaiver = waiverQuery.data?.activeWaiver ?? null;

  return (
    <section
      id="rent-period-late-fees"
      ref={sectionRef}
      tabIndex={-1}
      className="record-detail-panel"
      aria-label="Late fees for this rent period"
    >
      <div className="child-record-heading">
        <h4>Late fees</h4>
        <Link to={`/leases/${leaseId}`}>Manage late fees on lease →</Link>
      </div>
      {syncStatus}
      {activeWaiver && (
        <p role="status">
          <strong>Late fees waived at lease level:</strong> {activeWaiver.reason}
        </p>
      )}
      {assessmentsQuery.isPending && <p role="status">Loading assessed late fees…</p>}
      {assessmentsQuery.error && (
        <p role="alert">
          Late fees unavailable: {assessmentsQuery.error.message}{" "}
          <button type="button" onClick={() => void assessmentsQuery.refetch()}>
            Retry loading assessed fees
          </button>
        </p>
      )}
      {assessmentsQuery.data && items.length === 0 && (
        <p className="record-detail-note">No late fees are assessed for this rent period.</p>
      )}
      {items.map((item) => (
        <AssessedLateFeeRow
          key={item.id}
          item={item}
          expectedRevision={0}
          defaultExpanded
          onMutated={() => {
            void queryClient.invalidateQueries({
              queryKey: scope.key("expectation-late-fee-assessments", expectationId),
            });
            void queryClient.invalidateQueries({
              queryKey: scope.key("lease-late-fee-assessments", leaseId),
            });
            void queryClient.invalidateQueries({
              queryKey: scope.key("lease-late-fee-policies", leaseId),
            });
            void queryClient.invalidateQueries({
              queryKey: scope.key("portfolio-late-fee-assessments"),
            });
          }}
        />
      ))}
      {assessmentsQuery.hasNextPage && (
        <button
          type="button"
          disabled={assessmentsQuery.isFetchingNextPage}
          onClick={() => void assessmentsQuery.fetchNextPage()}
        >
          {assessmentsQuery.isFetchingNextPage ? "Loading more late fees…" : "Load more late fees"}
        </button>
      )}
    </section>
  );
}
