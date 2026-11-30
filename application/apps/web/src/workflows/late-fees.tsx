import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { useInfiniteQuery, useQuery, useQueryClient } from "@tanstack/react-query";
import { useNavigate, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { scalar } from "@epm/contracts/workflows";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { managedHostedMode } from "../app/hosted-session-state";
import { useWorkspace } from "../app/workspace-gate";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";
import { MutationFailure } from "../shared/mutations";
import { recoveryApi } from "../shared/recovery";
import { cents, comparePropertyNames, rentPeriodLabel } from "./money-presentation";
import {
  MONEY_DIRECTORY_PAGE_SIZE,
  MoneyPropertyPages,
  readMoneyPropertyContexts,
  MoneyResultsPager,
} from "./money-property-pages";

import { dollarCents } from "./receipt-fields";
import { readResult } from "./reads";

type Policy = components["schemas"]["LateFeePolicyListItemResponse"];
type PreviewResponse = components["schemas"]["LateFeePreviewResponse"];
type PreviewItem = components["schemas"]["LateFeePreviewItemResponse"];
type AssessmentListItem = components["schemas"]["LateFeeAssessmentListItemResponse"];
type AssessmentSummary = Omit<AssessmentListItem, "periodStartsOn" | "periodEndsOn">;
type AssessmentDetail = components["schemas"]["LateFeeAssessmentDetailResponse"];
type FormulaKind = Policy["formulaKind"];
type CalculationBasis = Policy["calculationBasis"];
type RoundingMode = Policy["roundingMode"];
type PaymentMethodKind = components["schemas"]["RecordLateFeeReceiptInput"]["paymentMethodKind"];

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

const ELIGIBILITY_LABELS: Record<PreviewItem["eligibilityStatus"], string> = {
  eligible: "Eligible",
  no_applicable_policy: "No applicable policy",
  excluded_prorated_period: "Prorated period excluded",
  within_grace_period: "Within grace period",
  paid_in_full: "Paid in full",
  below_minimum_threshold: "Below minimum threshold",
  already_assessed: "Already assessed",
  already_assessed_through_date: "Already assessed through date",
  max_accrual_days_reached: "Max accrual days reached",
  period_cap_reached: "Period cap reached",
  calculated_zero: "Calculated $0.00",
};

const PAYMENT_METHODS: { value: PaymentMethodKind; label: string }[] = [
  { value: "check", label: "Check" },
  { value: "bank_transfer", label: "Bank transfer" },
  { value: "automatic_bank_payment", label: "Automatic bank payment (external)" },
  { value: "online_payment", label: "Online payment" },
  { value: "cash", label: "Cash" },
  { value: "other", label: "Other" },
];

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

function useOpsRecoveryCommand(
  leaseId: string,
  formKey: components["schemas"]["RecoveryInput"]["formKey"],
  label: string,
  onRecovered: () => void,
) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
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
    (recoveryQuery.data ?? []).find(
      (item) =>
        item.sourceKind === "lease" &&
        item.sourceId === leaseId &&
        item.formKey === formKey &&
        item.status === "outcome_unknown",
    ) ?? null;

  const isOutcomeUnknown = status === "outcome_unknown" || unresolvedAttempt !== null;
  const recoveryCheckFailed = Boolean(recoveryQuery.error);

  async function execute<T>({
    expectedRevision,
    recoveryPayload,
    dispatch,
  }: {
    expectedRevision: number;
    recoveryPayload: Record<string, unknown>;
    dispatch: (idempotencyKey: string) => Promise<{ data?: T; error?: unknown }>;
  }): Promise<{ ok: true; data?: T } | { ok: false; error?: unknown }> {
    if (status === "outcome_unknown" || activeAttemptRef.current !== null || unresolvedAttempt) {
      setErrorMessage(
        `A previous "${label}" submission has an unknown outcome. Check the committed outcome before submitting again.`,
      );
      return { ok: false };
    }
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
    setStatus("submitting");
    setErrorMessage(null);
    const recordId = crypto.randomUUID();
    const attemptKey = crypto.randomUUID();
    let prepared: components["schemas"]["RecoveryResponse"];
    try {
      const saved = await recoveryApi.save(recordId, {
        formKey,
        schemaVersion: 1,
        sourceKind: "lease",
        sourceId: leaseId,
        baseSourceRevision: String(expectedRevision),
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
        payload: recoveryPayload,
      });
      prepared = await recoveryApi.prepare(recordId, {
        expectedRevision: saved.revision,
        idempotencyKey: crypto.randomUUID(),
        attemptKey,
      });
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
    void queryClient.invalidateQueries({ queryKey: scope.key("lease-late-fee-recovery", leaseId) });

    try {
      const response = await dispatch(dispatchedKey);
      if (response.error) {
        try {
          const editable = await recoveryApi.returnToEditing(prepared.id, {
            expectedRevision: prepared.revision,
            idempotencyKey: crypto.randomUUID(),
          });
          await recoveryApi.discard(prepared.id, {
            expectedRevision: editable.revision,
            idempotencyKey: crypto.randomUUID(),
          });
        } catch {
          // Non-fatal cleanup; server remains authoritative.
        }
        activeAttemptRef.current = null;
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setStatus("rejected");
        setErrorMessage(extractApiError(response.error));
        return { ok: false, error: response.error };
      }
      try {
        await recoveryApi.reconcile(prepared.id, {
          expectedRevision: prepared.revision,
          idempotencyKey: crypto.randomUUID(),
        });
      } catch {
        // Finance already committed; OPS record will reconcile cleanly if checked later.
      }
      activeAttemptRef.current = null;
      void queryClient.invalidateQueries({
        queryKey: scope.key("lease-late-fee-recovery", leaseId),
      });
      setStatus("editing");
      setErrorMessage(null);
      return { ok: true, data: response.data };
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
    try {
      const reconciled = await recoveryApi.reconcile(active.recordId, {
        expectedRevision: active.revision,
        idempotencyKey: crypto.randomUUID(),
      });
      if (reconciled.status === "reconciled") {
        activeAttemptRef.current = null;
        setStatus("editing");
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        onRecovered();
        return;
      }
      if (reconciled.status === "active" || reconciled.status === "outcome_unknown") {
        const editable =
          reconciled.status === "outcome_unknown"
            ? await recoveryApi.returnToEditing(active.recordId, {
                expectedRevision: reconciled.revision,
                idempotencyKey: crypto.randomUUID(),
              })
            : reconciled;
        await recoveryApi.discard(active.recordId, {
          expectedRevision: editable.revision,
          idempotencyKey: crypto.randomUUID(),
        });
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
          const editable = await recoveryApi.returnToEditing(active.recordId, {
            expectedRevision: active.revision,
            idempotencyKey: crypto.randomUUID(),
          });
          await recoveryApi.discard(active.recordId, {
            expectedRevision: editable.revision,
            idempotencyKey: crypto.randomUUID(),
          });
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
  const onCreatedRef = useRef(onCreated);
  const lastKeyRef = useRef<string | null>(null);

  useEffect(() => {
    onCreatedRef.current = onCreated;
  }, [onCreated]);

  useEffect(() => {
    if (!enabled || !scope.canWrite) return;
    const syncKey = `${leaseId ?? ""}|${propertyId ?? ""}|${rentExpectationId ?? ""}|${triggerKey}`;
    if (lastKeyRef.current === syncKey) return;
    lastKeyRef.current = syncKey;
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
      .then((res) => {
        if (res.data && res.data.createdCount > 0) {
          onCreatedRef.current();
        }
      })
      .catch(() => {
        // Non-fatal catch-up; explicit reads and retries remain available.
      });
    return () => controller.abort();
  }, [enabled, scope.canWrite, leaseId, propertyId, rentExpectationId, triggerKey]);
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
  onRecovered: () => void;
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
    try {
      const reconciled = await recoveryApi.reconcile(item.id, {
        expectedRevision: item.revision,
        idempotencyKey: crypto.randomUUID(),
      });
      if (reconciled.status === "reconciled") {
        void queryClient.invalidateQueries({
          queryKey: scope.key("lease-late-fee-recovery", leaseId),
        });
        setMessage("The previous submission saved successfully.");
        onRecovered();
      } else if (reconciled.status === "active" || reconciled.status === "outcome_unknown") {
        const editable =
          reconciled.status === "outcome_unknown"
            ? await recoveryApi.returnToEditing(item.id, {
                expectedRevision: reconciled.revision,
                idempotencyKey: crypto.randomUUID(),
              })
            : reconciled;
        await recoveryApi.discard(item.id, {
          expectedRevision: editable.revision,
          idempotencyKey: crypto.randomUUID(),
        });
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
          const editable = await recoveryApi.returnToEditing(item.id, {
            expectedRevision: item.revision,
            idempotencyKey: crypto.randomUUID(),
          });
          await recoveryApi.discard(item.id, {
            expectedRevision: editable.revision,
            idempotencyKey: crypto.randomUUID(),
          });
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
          <div className="form-actions">
            <button type="button" disabled={checking} onClick={() => void verifyOp(item)}>
              {checking ? "Checking…" : "Check committed outcome"}
            </button>
          </div>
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
    <section className="child-record-card lease-late-fee-terms" aria-label="Late-fee terms">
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
          {versions.length ? "No late-fee policy in effect today." : "No late-fee policy recorded."}
        </p>
      )}
      {current && <LateFeePolicyTerms policy={current} />}
      {otherVersions.length > 0 && (
        <details>
          <summary>Other policy versions ({otherVersions.length})</summary>
          {otherVersions.map((policy) => (
            <div key={policy.id}>
              <LateFeePolicyTerms policy={policy} />
              {policy.voidReason && <p>Void reason · {policy.voidReason}</p>}
            </div>
          ))}
        </details>
      )}
      {children}
    </section>
  );
}

function LateFeePolicyTerms({ policy }: { policy: Policy }) {
  return (
    <>
      <p className="lease-detail-note">
        <strong>Version {policy.versionNumber}</strong> · Effective {formatDate(policy.effectiveOn)}
        {policy.endsOn && ` until ${formatDate(policy.endsOn)}`}
        {policy.status === "voided" && " · Voided"}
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
  children,
}: {
  leaseId: string;
  leaseStatus: string;
  localDate?: string;
  children: (policyCard: ReactNode) => ReactNode;
}) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [showPolicyForm, setShowPolicyForm] = useState(false);
  const [supersedePolicyId, setSupersedePolicyId] = useState<string | null>(null);
  const policyButton = useRef<HTMLButtonElement>(null);
  const policyFormId = useId();
  const [asOfDate, setAsOfDate] = useState("");
  const [selectedExpectationId, setSelectedExpectationId] = useState("");
  const [preview, setPreview] = useState<PreviewResponse | null>(null);
  const [previewItems, setPreviewItems] = useState<PreviewItem[]>([]);
  const [previewError, setPreviewError] = useState<string | null>(null);
  const [previewPending, setPreviewPending] = useState(false);
  const [showCombinedForm, setShowCombinedForm] = useState(false);
  const [replacingAssessment, setReplacingAssessment] = useState<{
    id: string;
    rentExpectationId: string;
    asOfDate: string;
  } | null>(null);

  const previewSeqRef = useRef(0);
  const previewAbortRef = useRef<AbortController | null>(null);

  const policiesQuery = useLeaseLateFeePolicies(leaseId);

  const assessmentsQuery = useQuery({
    queryKey: scope.key("lease-late-fee-assessments", leaseId),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-assessments", {
          signal,
          params: { path: { lease_id: leaseId }, query: { includeVoided: true, pageSize: 50 } },
        }),
      ),
  });

  const expectationsQuery = useInfiniteQuery({
    queryKey: scope.key("lease-late-fee-preview-periods", leaseId),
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

  const invalidatePreview = () => {
    previewSeqRef.current += 1;
    previewAbortRef.current?.abort();
    previewAbortRef.current = null;
    setPreview(null);
    setPreviewItems([]);
    setPreviewPending(false);
  };

  const invalidateAll = () => {
    invalidatePreview();
    setReplacingAssessment(null);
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
  const activePolicy = policies.find((item) => item.status === "active") ?? null;

  useAutoLateFeeSync({
    leaseId,
    enabled: Boolean(activePolicy) && leaseStatus !== "void",
    triggerKey: activePolicy?.id ?? "",
    onCreated: invalidateAll,
  });
  const revision = policiesQuery.data?.rentLedgerRevision ?? 0;
  const assessments = assessmentsQuery.data?.items ?? [];
  const unpaidAssessments = assessments.filter(
    (item) => item.remainingBalanceMinor > 0 && item.settlementStatus !== "voided",
  );
  const allPeriods = (expectationsQuery.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((period) => !period.voidedAt);

  async function runPreview(options?: {
    cursor?: string | null;
    overrideAsOfDate?: string;
    overrideExpectationId?: string;
    append?: boolean;
  }) {
    previewAbortRef.current?.abort();
    const controller = new AbortController();
    previewAbortRef.current = controller;
    const seq = ++previewSeqRef.current;

    const targetDate = options?.overrideAsOfDate ?? asOfDate;
    const targetExp = options?.overrideExpectationId ?? selectedExpectationId;
    setPreviewPending(true);
    setPreviewError(null);
    try {
      const response = await api.POST("/api/leases/{lease_id}/late-fees/preview", {
        signal: controller.signal,
        params: { path: { lease_id: leaseId } },
        body: {
          asOfDate: targetDate || null,
          rentExpectationId: targetExp || null,
          cursor: options?.cursor ?? null,
        },
      });
      if (seq !== previewSeqRef.current) return;
      if (response.error || !response.data) {
        if (!options?.append) {
          setPreview(null);
          setPreviewItems([]);
        }
        setPreviewError(extractApiError(response.error));
      } else {
        if (
          options?.append &&
          preview &&
          response.data.rentLedgerRevision !== preview.rentLedgerRevision
        ) {
          setPreview(null);
          setPreviewItems([]);
          setPreviewError(
            "The rent ledger changed while loading more preview periods. Run Preview eligible late fees again to refresh all periods.",
          );
          return;
        }
        setPreview(response.data);
        setPreviewItems((prev) =>
          options?.append ? [...prev, ...response.data.items] : response.data.items,
        );
        if (!targetDate) setAsOfDate(response.data.asOfDate);
      }
    } catch (error) {
      if (seq !== previewSeqRef.current) return;
      if (!options?.append) {
        setPreview(null);
        setPreviewItems([]);
      }
      setPreviewError(extractApiError(error));
    } finally {
      if (seq === previewSeqRef.current) {
        setPreviewPending(false);
      }
    }
  }

  function startReplacementPreview(target: {
    id: string;
    rentExpectationId: string;
    asOfDate: string;
  }) {
    setReplacingAssessment(target);
    setAsOfDate(target.asOfDate);
    setSelectedExpectationId(target.rentExpectationId);
    void runPreview({
      overrideAsOfDate: target.asOfDate,
      overrideExpectationId: target.rentExpectationId,
    });
  }

  const closePolicyForm = () => {
    setShowPolicyForm(false);
    policyButton.current?.focus();
  };

  return (
    <>
      {children(
        <LeaseLateFeeTerms
          leaseId={leaseId}
          localDate={localDate}
          policies={policiesQuery}
          action={
            leaseStatus !== "void" &&
            policiesQuery.isSuccess && (
              <button
                ref={policyButton}
                type="button"
                aria-expanded={showPolicyForm}
                aria-controls={showPolicyForm ? policyFormId : undefined}
                onClick={() => {
                  if (showPolicyForm) {
                    closePolicyForm();
                  } else {
                    setSupersedePolicyId(activePolicy?.id ?? null);
                    setShowPolicyForm(true);
                  }
                }}
              >
                {activePolicy ? "Change policy" : "Set up policy"}
              </button>
            )
          }
        >
          {showPolicyForm ? (
            <div id={policyFormId}>
              <ConfigurePolicyForm
                leaseId={leaseId}
                expectedRevision={revision}
                supersedesPolicyVersionId={supersedePolicyId}
                onCancel={closePolicyForm}
                onCommitted={() => {
                  closePolicyForm();
                  invalidateAll();
                }}
              />
            </div>
          ) : (
            leaseStatus !== "void" &&
            activePolicy && (
              <details>
                <summary>
                  Policy actions · Version {activePolicy.versionNumber}, effective{" "}
                  {formatDate(activePolicy.effectiveOn)}
                </summary>
                <VoidPolicyControl
                  leaseId={leaseId}
                  policy={activePolicy}
                  expectedRevision={revision}
                  onCommitted={invalidateAll}
                />
              </details>
            )
          )}
        </LeaseLateFeeTerms>,
      )}
      <section className="lease-detail-section" aria-label="Manage late fees">
        <h3>Manage late fees</h3>
        <LeasePendingRecoveryBanner leaseId={leaseId} onRecovered={invalidateAll} />

        {/* Lease-level auto-assessment & waiver panel */}
        {leaseStatus !== "void" && (
          <LeaseLevelWaiverPanel leaseId={leaseId} onMutated={invalidateAll} />
        )}

        {/* Calculation preview & review panel */}
        <div className="record-detail-panel" aria-label="Late-fee preview">
          <h4>Calculation preview &amp; review</h4>
          <p>Preview the fee before assessing it. Refresh the preview after changing the date.</p>
          {replacingAssessment && (
            <div className="child-record-card" role="status">
              <p>
                <strong>Replacing voided assessment</strong> for rent period{" "}
                <code>{replacingAssessment.rentExpectationId.slice(0, 8)}</code>. Review the fresh
                preview and confirm assessment below to link the replacement.
              </p>
              <button type="button" onClick={() => setReplacingAssessment(null)}>
                Cancel replacement link
              </button>
            </div>
          )}
          <div className="late-fee-preview-controls">
            <label>
              Review as-of date (property-local, optional)
              <input
                type="date"
                value={asOfDate}
                onChange={(event) => {
                  setAsOfDate(event.target.value);
                  invalidatePreview();
                }}
              />
            </label>
            <label>
              Specific rent period (optional)
              <select
                value={selectedExpectationId}
                onChange={(event) => {
                  setSelectedExpectationId(event.target.value);
                  invalidatePreview();
                }}
              >
                <option value="">All open or late-paid candidate periods</option>
                {allPeriods.map((period) => (
                  <option key={period.id} value={period.id}>
                    Due {formatDate(period.dueOn)} ({formatDate(period.periodStartsOn)} –{" "}
                    {formatDate(period.periodEndsOn)})
                  </option>
                ))}
              </select>
            </label>
            {expectationsQuery.hasNextPage && (
              <button
                type="button"
                disabled={expectationsQuery.isFetchingNextPage}
                onClick={() => void expectationsQuery.fetchNextPage()}
              >
                {expectationsQuery.isFetchingNextPage
                  ? "Loading periods…"
                  : "Load more rent periods"}
              </button>
            )}
            <button type="button" disabled={previewPending} onClick={() => void runPreview()}>
              {previewPending ? "Calculating preview…" : "Preview eligible late fees"}
            </button>
          </div>
          {previewError && <p role="alert">Preview unavailable: {previewError}</p>}
          {preview && (
            <div className="late-fee-preview-results">
              <p>
                Property time zone: <strong>{preview.timeZone}</strong> · As-of date:{" "}
                <strong>{formatDate(preview.asOfDate)}</strong>
                {preview.futureProjection ? " · Future projection (preview only)" : ""}
              </p>
              {preview.rentLedgerRevision !== revision && (
                <p role="alert">
                  The rent ledger changed after this preview was captured. Refresh the preview
                  before assessing.
                </p>
              )}
              {previewItems.length === 0 && (
                <p>No open or late-paid candidate rent periods found for this lease.</p>
              )}
              {previewItems.map((item) => (
                <PreviewPeriodRow
                  key={item.rentExpectationId}
                  leaseId={leaseId}
                  preview={preview}
                  currentRevision={revision}
                  item={item}
                  replacesAssessmentId={
                    replacingAssessment &&
                    replacingAssessment.rentExpectationId === item.rentExpectationId
                      ? replacingAssessment.id
                      : null
                  }
                  onAssessed={invalidateAll}
                />
              ))}
              {preview.nextCursor && (
                <button
                  type="button"
                  disabled={previewPending}
                  onClick={() => void runPreview({ cursor: preview.nextCursor, append: true })}
                >
                  {previewPending ? "Loading more…" : "Load next preview periods"}
                </button>
              )}
            </div>
          )}
        </div>

        {/* Assessed late fees list */}
        <div className="record-detail-panel" aria-label="Assessed late fees">
          <div className="child-record-heading">
            <h4>Assessed late fees</h4>
            {unpaidAssessments.length > 0 && !showCombinedForm && (
              <button type="button" onClick={() => setShowCombinedForm(true)}>
                Record combined rent + late-fee payment
              </button>
            )}
          </div>
          {showCombinedForm && (
            <CombinedReceiptForm
              leaseId={leaseId}
              expectedRevision={revision}
              onCancel={() => setShowCombinedForm(false)}
              onCommitted={() => {
                setShowCombinedForm(false);
                invalidateAll();
              }}
            />
          )}
          {assessmentsQuery.isPending && <p role="status">Loading assessed late fees…</p>}
          {assessmentsQuery.error && (
            <div role="alert">
              <p>Assessed late fees are unavailable: {assessmentsQuery.error.message}</p>
              <button type="button" onClick={() => void assessmentsQuery.refetch()}>
                Retry
              </button>
            </div>
          )}
          {assessmentsQuery.data && assessments.length === 0 && (
            <p>No late fees have been assessed for this lease.</p>
          )}
          {assessments.length > 0 && (
            <p className="record-detail-note">
              Click anywhere on an item’s summary bar to expand or collapse its details.
            </p>
          )}
          {assessments.map((item) => (
            <AssessedLateFeeRow
              key={item.id}
              item={item}
              expectedRevision={revision}
              onMutated={invalidateAll}
              onStartReplacement={startReplacementPreview}
            />
          ))}
        </div>
      </section>
    </>
  );
}

function ConfigurePolicyForm({
  leaseId,
  expectedRevision,
  supersedesPolicyVersionId,
  onCancel,
  onCommitted,
}: {
  leaseId: string;
  expectedRevision: number;
  supersedesPolicyVersionId: string | null;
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
  const [effectiveOn, setEffectiveOn] = useState("");
  const [endsOn, setEndsOn] = useState("");
  const [ruleBasis, setRuleBasis] = useState("");
  const [gracePeriodDays, setGracePeriodDays] = useState("5");
  const [calculationBasis, setCalculationBasis] = useState<CalculationBasis>(
    "unpaid_rent_at_grace_end",
  );
  const [formulaKind, setFormulaKind] = useState<FormulaKind>("fixed_flat");
  const [flatDollars, setFlatDollars] = useState("50.00");
  const [percentageText, setPercentageText] = useState("5.00");
  const [dailyDollars, setDailyDollars] = useState("10.00");
  const [maxAccrualDays, setMaxAccrualDays] = useState("10");
  const [capDollars, setCapDollars] = useState("");
  const [minDollars, setMinDollars] = useState("");
  const [thresholdDollars, setThresholdDollars] = useState("0.00");
  const [roundingMode, setRoundingMode] = useState<RoundingMode>("half_up");
  const [appliesToProrated, setAppliesToProrated] = useState(false);
  const [notes, setNotes] = useState("");
  const [confirmed, setConfirmed] = useState(false);

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!effectiveOn || !ruleBasis.trim()) {
      recovery.setErrorMessage("Effective date and contractual rule basis are required.");
      return;
    }
    if (endsOn && endsOn <= effectiveOn) {
      recovery.setErrorMessage("Policy end date must be after its effective date.");
      return;
    }
    if (!confirmed) {
      recovery.setErrorMessage("Explicit operator confirmation is required before saving.");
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
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/late-fee-policies", {
          params: { path: { lease_id: leaseId } },
          body: { ...payloadBody, idempotencyKey },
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
              value={effectiveOn}
              onChange={(e) => setEffectiveOn(e.target.value)}
            />
          </label>
          <label>
            End date (optional, exclusive)
            <input type="date" value={endsOn} onChange={(e) => setEndsOn(e.target.value)} />
          </label>
          <label className="late-fee-policy-wide">
            Contractual rule basis (required)
            <input
              type="text"
              required
              maxLength={500}
              placeholder="e.g. Lease Section 5(b), signed 2026-01-15"
              value={ruleBasis}
              onChange={(e) => setRuleBasis(e.target.value)}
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
      <label className="late-fee-policy-check">
        <input
          type="checkbox"
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />{" "}
        I confirm this policy matches the signed lease terms (required)
      </label>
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
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/late-fee-policies/{policy_version_id}/void", {
          params: { path: { lease_id: leaseId, policy_version_id: policy.id } },
          body: { expectedRevision, idempotencyKey, confirmed: true, reason: reason.trim() },
        }),
    });
    if (result.ok) {
      setOpen(false);
      onCommitted();
    }
  }
  return (
    <form aria-label="Void late-fee policy" onSubmit={(e) => void handleVoid(e)}>
      <p>
        Use this to correct a policy entered by mistake. You can void it only when no active
        late-fee assessments reference it.
      </p>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <label>
        Void reason (required)
        <input
          type="text"
          required
          maxLength={1000}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
        />
      </label>
      <label>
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

function PreviewPeriodRow({
  leaseId,
  preview,
  currentRevision,
  item,
  replacesAssessmentId,
  onAssessed,
}: {
  leaseId: string;
  preview: PreviewResponse;
  currentRevision: number;
  item: PreviewItem;
  replacesAssessmentId: string | null;
  onAssessed: () => void;
}) {
  const [assessing, setAssessing] = useState(Boolean(replacesAssessmentId));
  const [confirmed, setConfirmed] = useState(false);
  const [ackProcessing, setAckProcessing] = useState(false);
  const [ackReason, setAckReason] = useState("");
  const [notes, setNotes] = useState("");
  const recovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_assessment.create",
    `Assess late fee for due ${item.dueOn}`,
    () => {
      setAssessing(false);
      onAssessed();
    },
  );

  const revisionStale = preview.rentLedgerRevision !== currentRevision;
  const canAssess =
    item.eligibilityStatus === "eligible" &&
    !!item.previewFingerprint &&
    !preview.futureProjection &&
    !revisionStale;

  async function submitAssess(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (revisionStale) {
      recovery.setErrorMessage(
        "The rent ledger changed after this preview. Refresh the preview before assessing.",
      );
      return;
    }
    if (!confirmed) {
      recovery.setErrorMessage("Explicit confirmation is required to assess a late fee.");
      return;
    }
    if (item.requiresProcessingAcknowledgment && (!ackProcessing || !ackReason.trim())) {
      recovery.setErrorMessage("Acknowledge processing payments with a reason before assessing.");
      return;
    }
    const payloadBody = {
      expectedRevision: preview.rentLedgerRevision,
      rentExpectationId: item.rentExpectationId,
      asOfDate: preview.asOfDate,
      previewFingerprint: item.previewFingerprint!,
      operatorConfirmed: true,
      acknowledgeProcessingPayments: ackProcessing,
      processingAcknowledgmentReason: ackProcessing ? ackReason.trim() : null,
      internalNotes: notes.trim() || null,
      replacesAssessmentId,
    };
    const result = await recovery.execute({
      expectedRevision: preview.rentLedgerRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/late-fee-assessments", {
          params: { path: { lease_id: leaseId } },
          body: { ...payloadBody, idempotencyKey },
        }),
    });
    if (result.ok) {
      setAssessing(false);
      onAssessed();
    }
  }

  return (
    <details className="child-record-card" open={Boolean(replacesAssessmentId) || undefined}>
      <summary>
        Due {formatDate(item.dueOn)} ({formatDate(item.periodStartsOn)} –{" "}
        {formatDate(item.periodEndsOn)}) ·{" "}
        <strong>{ELIGIBILITY_LABELS[item.eligibilityStatus]}</strong> ·{" "}
        {usd(item.calculatedAmountMinor)}
      </summary>
      <p>
        Expected rent: {usd(item.expectedAmountMinor)} · Paid through grace:{" "}
        {usd(item.paidThroughGraceMinor)} · Paid after grace:{" "}
        {usd(item.paidAfterGraceThroughAsOfMinor)}
      </p>
      {item.scheduledPrepaidChecks.count > 0 && (
        <p role="note">
          Warning: {item.scheduledPrepaidChecks.count} scheduled prepaid check(s) totaling{" "}
          {usd(item.scheduledPrepaidChecks.totalMinor)} (not counted as received rent).
        </p>
      )}
      {item.processingPayments.count > 0 && (
        <p role="note">
          Warning: {item.processingPayments.count} processing payment(s) totaling{" "}
          {usd(item.processingPayments.totalMinor)}. Explicit acknowledgment required to assess.
        </p>
      )}
      <ol aria-label="Calculation steps">
        {item.calculationSteps.map((step, idx) => {
          const description = describeCalculationStep(step);
          return (
            <li key={`${step.stepCode}-${idx}`}>
              {step.label} —{" "}
              <strong>{typeof description === "string" ? description : description.text}</strong>
            </li>
          );
        })}
      </ol>
      {canAssess && !assessing && (
        <button type="button" onClick={() => setAssessing(true)}>
          {replacesAssessmentId
            ? `Assess replacement late fee (${usd(item.calculatedAmountMinor)})`
            : `Assess late fee (${usd(item.calculatedAmountMinor)})`}
        </button>
      )}
      {assessing && (
        <form onSubmit={(e) => void submitAssess(e)} aria-label="Confirm late-fee assessment">
          <p>
            Confirm assessing <strong>{usd(item.calculatedAmountMinor)}</strong> for rent due{" "}
            {formatDate(item.dueOn)} under policy version {item.policyVersionNumber} (
            {item.ruleBasis})
            {replacesAssessmentId
              ? ` as a replacement for voided assessment ${replacesAssessmentId.slice(0, 8)}`
              : ""}
            .
          </p>
          {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
          {item.requiresProcessingAcknowledgment && (
            <>
              <label>
                <input
                  type="checkbox"
                  checked={ackProcessing}
                  onChange={(e) => setAckProcessing(e.target.checked)}
                />{" "}
                Acknowledge processing payments exist for this period
              </label>
              <label>
                Acknowledgment reason (required)
                <input
                  type="text"
                  required
                  value={ackReason}
                  onChange={(e) => setAckReason(e.target.value)}
                />
              </label>
            </>
          )}
          <label>
            Internal notes (optional, operator-only)
            <input type="text" value={notes} onChange={(e) => setNotes(e.target.value)} />
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm assessing this late fee (required)
          </label>
          <div className="form-actions">
            <button type="submit" disabled={recovery.status === "submitting" || revisionStale}>
              {recovery.status === "submitting" ? "Assessing…" : "Confirm assess late fee"}
            </button>
            {recovery.status === "outcome_unknown" && (
              <button type="button" onClick={() => void recovery.checkOutcome()}>
                Check committed outcome
              </button>
            )}
            <button type="button" onClick={() => setAssessing(false)}>
              Cancel
            </button>
          </div>
        </form>
      )}
    </details>
  );
}

function AssessedLateFeeRow({
  item,
  showLeaseLink = false,
  expectedRevision,
  onMutated,
  onStartReplacement,
  defaultExpanded = false,
}: {
  item: AssessmentListItem;
  showLeaseLink?: boolean;
  expectedRevision: number;
  onMutated: (updatedItem?: AssessmentListItem) => void;
  onStartReplacement?: (target: {
    id: string;
    rentExpectationId: string;
    asOfDate: string;
  }) => void;
  defaultExpanded?: boolean;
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
    previousItem: AssessmentListItem;
    target: "balance" | "status";
  } | null>(null);
  const [activeAction, setActiveAction] = useState<{
    kind: "pay" | "waive" | "void" | "void_and_replace";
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

  const detailKey = scope.key("late-fee-assessment-detail", item.id);
  const detailQuery = useQuery({
    queryKey: detailKey,
    enabled: expanded,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments/{assessment_id}", {
          signal,
          params: { path: { assessment_id: item.id } },
        }),
      ),
  });

  const detail: AssessmentDetail | undefined = detailQuery.data;
  const rev = detail?.rentLedgerRevision ?? expectedRevision;
  const waitingForRevision = expectedRevision === 0 && !detail && detailQuery.isFetching;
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
              <strong>Rent period {rentPeriodLabel(item)}</strong>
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
        {showLeaseLink && <Link to={`/leases/${item.leaseId}`}>View lease</Link>}
        <Link to={`/money?record=expectation&id=${item.rentExpectationId}`}>View rent due</Link>
      </nav>
      {item.sourceDriftWarning && (
        <p role="alert">
          Rent receipts for this period changed after this fee was assessed. Review whether to keep,
          waive, or void and replace this assessment.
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
      {detailQuery.error && <p role="alert">Detail unavailable: {detailQuery.error.message}</p>}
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
                      <Link to={`/money?record=late_fee_receipt&id=${payment.receiptId}`}>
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
      {assessment.settlementStatus !== "voided"
        ? (assessment.remainingBalanceMinor > 0 || assessment.paidAmountMinor === 0) && (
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
                <>
                  <button
                    type="button"
                    disabled={waitingForRevision}
                    onClick={(event) =>
                      setActiveAction({ kind: "void", trigger: event.currentTarget })
                    }
                  >
                    Void assessment
                  </button>
                  {onStartReplacement && (
                    <button
                      type="button"
                      disabled={waitingForRevision}
                      onClick={(event) =>
                        setActiveAction({ kind: "void_and_replace", trigger: event.currentTarget })
                      }
                    >
                      Void and replace
                    </button>
                  )}
                </>
              )}
            </footer>
          )
        : !item.replacedByAssessmentId &&
          onStartReplacement && (
            <footer className="command-form-actions">
              <button
                type="button"
                onClick={() =>
                  onStartReplacement({
                    id: item.id,
                    rentExpectationId: item.rentExpectationId,
                    asOfDate: item.asOfDate,
                  })
                }
              >
                Replace voided assessment
              </button>
            </footer>
          )}
      {actionKind === "pay" && (
        <RecordStandaloneFeePaymentForm
          assessment={assessment}
          expectedRevision={rev}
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
      {(actionKind === "void" || actionKind === "void_and_replace") && (
        <VoidAssessmentForm
          assessment={assessment}
          expectedRevision={rev}
          replaceAfterVoid={actionKind === "void_and_replace"}
          onCancel={cancelAction}
          onCommitted={() =>
            void confirmSaved("Late-fee assessment voided.", "status").then(() => {
              if (actionKind === "void_and_replace" && onStartReplacement) {
                onStartReplacement({
                  id: item.id,
                  rentExpectationId: item.rentExpectationId,
                  asOfDate: item.asOfDate,
                });
              }
            })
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
  onCancel,
  onCommitted,
}: {
  assessment: AssessmentSummary;
  expectedRevision: number;
  replacesReceiptId?: string | null;
  onCancel: () => void;
  onCommitted: (receiptId?: string) => void;
}) {
  const [receivedOn, setReceivedOn] = useState(assessment.asOfDate);
  const [dollars, setDollars] = useState(cents(assessment.remainingBalanceMinor));
  const [method, setMethod] = useState<PaymentMethodKind>("check");
  const [maskedReference, setMaskedReference] = useState("");
  const [otherNote, setOtherNote] = useState("");
  const recovery = useOpsRecoveryCommand(
    assessment.leaseId,
    "finance.late_fee_receipt.create",
    "Record late-fee payment",
    () => onCommitted(),
  );

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    const minor = dollarCents(dollars);
    if (!minor || minor <= 0) {
      recovery.setErrorMessage("Enter a positive USD amount.");
      return;
    }
    if (method === "other" && !otherNote.trim()) {
      recovery.setErrorMessage("Other payment method note is required.");
      return;
    }
    const payloadBody = {
      expectedRevision,
      receivedOn,
      amountMinor: minor,
      currencyCode: "USD" as const,
      allocations: [{ assessmentId: assessment.id, amountMinor: minor }],
      paymentMethodKind: method,
      paymentMethodLabel: null,
      maskedReference: maskedReference.trim() || null,
      otherPaymentMethodNote: method === "other" ? otherNote.trim() : null,
      receivedByPartyId: null,
      replacesReceiptId,
      notes: null,
    };
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/late-fee-receipts", {
          params: { path: { lease_id: assessment.leaseId } },
          body: { ...payloadBody, idempotencyKey },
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
          value={dollars}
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
          placeholder="Check •••• 9182"
          value={maskedReference}
          onChange={(e) => setMaskedReference(e.target.value)}
        />
      </label>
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
      <div className="command-form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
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
      dispatch: (idempotencyKey) =>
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
  replaceAfterVoid = false,
  onCancel,
  onCommitted,
}: {
  assessment: AssessmentSummary;
  expectedRevision: number;
  replaceAfterVoid?: boolean;
  onCancel: () => void;
  onCommitted: () => void;
}) {
  const [reason, setReason] = useState("");
  const [confirmed, setConfirmed] = useState(false);
  const recovery = useOpsRecoveryCommand(
    assessment.leaseId,
    "finance.late_fee_assessment.void",
    replaceAfterVoid ? "Void and replace late-fee assessment" : "Void late-fee assessment",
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
      dispatch: (idempotencyKey) =>
        api.POST("/api/late-fee-assessments/{assessment_id}/void", {
          params: { path: { assessment_id: assessment.id } },
          body: { expectedRevision, idempotencyKey, confirmed: true, reason: reason.trim() },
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
      <h5>
        {replaceAfterVoid ? "Void and replace late-fee assessment" : "Void late-fee assessment"}
      </h5>
      {replaceAfterVoid && (
        <p>
          Voiding this assessment will immediately open a fresh preview linked as its replacement.
        </p>
      )}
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
          checked={confirmed}
          onChange={(e) => setConfirmed(e.target.checked)}
        />{" "}
        Confirm voiding {usd(assessment.assessedAmountMinor)} assessment
      </label>
      <div className="command-form-actions">
        <button type="submit" disabled={recovery.status === "submitting"}>
          {recovery.status === "submitting"
            ? "Voiding…"
            : replaceAfterVoid
              ? "Confirm void and preview replacement"
              : "Confirm void"}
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

export function CombinedReceiptForm({
  leaseId,
  expectedRevision,
  initialReceivedOn = "",
  initialExpectationId = "",
  initialMethod = "check",
  initialMaskedReference = "",
  initialOtherNote = "",
  onCancel,
  onCommitted,
}: {
  leaseId: string;
  expectedRevision: number;
  initialReceivedOn?: string;
  initialExpectationId?: string;
  initialMethod?: PaymentMethodKind;
  initialMaskedReference?: string;
  initialOtherNote?: string;
  onCancel: () => void;
  onCommitted: () => void;
}) {
  const { scope } = useWorkspace();
  const [receivedOn, setReceivedOn] = useState(initialReceivedOn);
  const [selectedExpId, setSelectedExpId] = useState(initialExpectationId);
  const [rentDollars, setRentDollars] = useState("");
  const [selectedFeeId, setSelectedFeeId] = useState("");
  const [feeDollars, setFeeDollars] = useState("");
  const [method, setMethod] = useState<PaymentMethodKind>(initialMethod);
  const [maskedReference, setMaskedReference] = useState(initialMaskedReference);
  const [otherNote, setOtherNote] = useState(initialOtherNote);
  const [duplicateMatchSig, setDuplicateMatchSig] = useState<string | null>(null);
  const [duplicateConfirmed, setDuplicateConfirmed] = useState(false);
  const [duplicateReason, setDuplicateReason] = useState("");
  const recovery = useOpsRecoveryCommand(
    leaseId,
    "finance.combined_receipt.create",
    "Record combined rent + late-fee payment",
    onCommitted,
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

  const feePages = useInfiniteQuery({
    queryKey: scope.key("combined-receipt-open-fees", leaseId),
    initialPageParam: null as string | null,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-assessments", {
          signal,
          params: {
            path: { lease_id: leaseId },
            query: { includeVoided: false, pageSize: 50, cursor: pageParam ?? undefined },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const openRent = (expPages.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((e) => !e.voidedAt && e.outstandingAmountMinor > 0);
  const unpaidAssessments = (feePages.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => item.remainingBalanceMinor > 0 && item.settlementStatus !== "voided");

  const effectiveFeeId = selectedFeeId || (unpaidAssessments[0]?.id ?? "");
  const effectiveFee = unpaidAssessments.find((x) => x.id === effectiveFeeId);
  const effectiveReceivedOn = receivedOn || (effectiveFee?.asOfDate ?? "");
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
  const duplicateSignature = `${effectiveReceivedOn}|${selectedExpId}|${rentMinor}`;
  const needsDuplicateConfirm =
    duplicateMatchSig !== null && duplicateMatchSig === duplicateSignature;
  const inputsLocked = recovery.status === "submitting" || recovery.status === "outcome_unknown";

  async function submit(event: React.FormEvent) {
    event.preventDefault();
    recovery.setErrorMessage(null);
    if (!selectedExpId || !effectiveFeeId || rentMinor <= 0 || feeMinor <= 0) {
      recovery.setErrorMessage(
        "Select an open rent period, an unpaid late fee, and positive USD amounts.",
      );
      return;
    }
    if (method === "other" && !otherNote.trim()) {
      recovery.setErrorMessage("Other payment method note is required.");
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
      receivedOn: effectiveReceivedOn,
      currencyCode: "USD" as const,
      rentAllocations: [{ expectationId: selectedExpId, amountMinor: rentMinor }],
      lateFeeAllocations: [{ assessmentId: effectiveFeeId, amountMinor: feeMinor }],
      paymentMethodKind: method,
      paymentMethodLabel: null,
      maskedReference: maskedReference.trim() || null,
      otherPaymentMethodNote: method === "other" ? otherNote.trim() : null,
      receivedByPartyId: null,
      notes: null,
      duplicateConfirmed: needsDuplicateConfirm && duplicateConfirmed,
      duplicateReason: needsDuplicateConfirm && duplicateConfirmed ? duplicateReason.trim() : null,
    };
    const result = await recovery.execute({
      expectedRevision,
      recoveryPayload: payloadBody,
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/combined-receipts", {
          params: { path: { lease_id: leaseId } },
          body: { ...payloadBody, idempotencyKey },
        }),
    });
    if (!result.ok) {
      if (isDuplicateReceiptError(result.error)) {
        setDuplicateMatchSig(submittedSig);
      }
      return;
    }
    onCommitted();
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
          <dd>{usd(feeMinor)}</dd>
        </div>
        <div>
          <dt>Total received</dt>
          <dd>{usd(rentMinor + feeMinor)}</dd>
        </div>
      </dl>
      {recovery.errorMessage && <p role="alert">{recovery.errorMessage}</p>}
      <div className="combined-receipt-grid">
        <label>
          Received date (required)
          <input
            type="date"
            required
            disabled={inputsLocked}
            value={effectiveReceivedOn}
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
                setSelectedExpId(e.target.value);
                const found = openRent.find((x) => x.id === e.target.value);
                if (found) setRentDollars(cents(found.outstandingAmountMinor));
                clearDuplicateState();
              }}
            >
              <option value="">Select open rent period…</option>
              {openRent.map((exp) => (
                <option key={exp.id} value={exp.id}>
                  Due {formatDate(exp.dueOn)} — {usd(exp.outstandingAmountMinor)} open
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
              clearDuplicateState();
            }}
          />
        </label>
        <div className="combined-receipt-field">
          <label>
            Assessed late fee (required)
            <select
              required
              value={effectiveFeeId}
              onChange={(e) => {
                setSelectedFeeId(e.target.value);
                const found = unpaidAssessments.find((x) => x.id === e.target.value);
                if (found) setFeeDollars(cents(found.remainingBalanceMinor));
              }}
            >
              <option value="">Select unpaid late fee…</option>
              {unpaidAssessments.map((fee) => (
                <option key={fee.id} value={fee.id}>
                  As of {formatDate(fee.asOfDate)} — {usd(fee.remainingBalanceMinor)} open
                </option>
              ))}
            </select>
          </label>
          {feePages.hasNextPage && (
            <button
              type="button"
              disabled={feePages.isFetchingNextPage}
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
            value={effectiveFeeDollars}
            onChange={(e) => setFeeDollars(e.target.value)}
          />
        </label>
        <label className="combined-receipt-wide">
          Masked reference (optional, e.g. Check •••• 8888)
          <input
            type="text"
            maxLength={80}
            value={maskedReference}
            onChange={(e) => setMaskedReference(e.target.value)}
          />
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
      <div className="form-actions">
        <button
          type="submit"
          disabled={
            recovery.status === "submitting" ||
            recovery.status === "outcome_unknown" ||
            recovery.recoveryCheckFailed
          }
        >
          {recovery.status === "submitting"
            ? "Recording combined payment…"
            : "Save combined payment"}
        </button>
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
      </div>
    </form>
  );
}

export function IncludeAssessedLateFeesSection({
  leaseId,
  expectedRevision,
  initialReceivedOn,
  initialExpectationId,
  onCommitted,
}: {
  leaseId: string;
  expectedRevision: number;
  initialReceivedOn?: string;
  initialExpectationId?: string;
  onCommitted: () => void;
}) {
  const [includeFees, setIncludeFees] = useState(false);

  return (
    <section className="record-detail-panel" aria-label="Include assessed late fees">
      <label>
        <input
          type="checkbox"
          checked={includeFees}
          onChange={(e) => setIncludeFees(e.target.checked)}
        />{" "}
        Include assessed late fees with this payment
      </label>
      {includeFees && (
        <CombinedReceiptForm
          leaseId={leaseId}
          expectedRevision={expectedRevision}
          initialReceivedOn={initialReceivedOn}
          initialExpectationId={initialExpectationId}
          onCancel={() => setIncludeFees(false)}
          onCommitted={onCommitted}
        />
      )}
    </section>
  );
}

export function LateFeeReceiptActions({
  receipt,
  onMutated,
}: {
  receipt: Record<string, unknown>;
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
  const [selectedAssessmentId, setSelectedAssessmentId] = useState("");

  const voidRecovery = useOpsRecoveryCommand(
    leaseId,
    "finance.late_fee_receipt.void",
    "Void late-fee payment",
    () => {
      setMode(null);
      onMutated();
    },
  );

  const openAssessments = useInfiniteQuery({
    queryKey: scope.key("replace-fee-receipt-targets", leaseId),
    enabled: mode === "replace",
    initialPageParam: null as string | null,
    retry: false,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/leases/{lease_id}/late-fee-assessments", {
          signal,
          params: {
            path: { lease_id: leaseId },
            query: { includeVoided: false, pageSize: 50, cursor: pageParam ?? undefined },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });

  const unpaid = (openAssessments.data?.pages ?? [])
    .flatMap((page) => page.items)
    .filter((item) => item.remainingBalanceMinor > 0 && item.settlementStatus !== "voided");

  const chosenAssessment =
    unpaid.find((item) => item.id === selectedAssessmentId) ?? unpaid[0] ?? null;

  async function submitVoid(event: React.FormEvent) {
    event.preventDefault();
    voidRecovery.setErrorMessage(null);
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
      dispatch: (idempotencyKey) =>
        api.POST("/api/late-fee-receipts/{receipt_id}/void", {
          params: { path: { receipt_id: receiptId } },
          body: {
            expectedRevision: revision,
            idempotencyKey,
            confirmed: true,
            reason: reason.trim(),
          },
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
      {!voidedAt && mode !== "void" && (
        <button type="button" onClick={() => setMode("void")}>
          Void late-fee payment
        </button>
      )}
      {voidedAt && !replacedByReceiptId && mode !== "replace" && (
        <button type="button" onClick={() => setMode("replace")}>
          Record replacement late-fee payment
        </button>
      )}
      {mode === "void" && (
        <form onSubmit={(e) => void submitVoid(e)} aria-label="Void late-fee payment">
          <h4>Void late-fee payment</h4>
          {voidRecovery.errorMessage && <p role="alert">{voidRecovery.errorMessage}</p>}
          <label>
            Void reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm voiding this late-fee payment
          </label>
          <div className="form-actions">
            <button type="submit" disabled={voidRecovery.status === "submitting"}>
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
          {openAssessments.isPending && <p role="status">Loading unpaid late fees…</p>}
          {openAssessments.data && unpaid.length === 0 && (
            <p>No unpaid late-fee assessments remain on this lease.</p>
          )}
          {unpaid.length > 0 && (
            <>
              <label>
                Target late-fee assessment
                <select
                  value={chosenAssessment?.id ?? ""}
                  onChange={(e) => setSelectedAssessmentId(e.target.value)}
                >
                  {unpaid.map((fee) => (
                    <option key={fee.id} value={fee.id}>
                      As of {formatDate(fee.asOfDate)} — {usd(fee.remainingBalanceMinor)} open
                    </option>
                  ))}
                </select>
              </label>
              {openAssessments.hasNextPage && (
                <button
                  type="button"
                  disabled={openAssessments.isFetchingNextPage}
                  onClick={() => void openAssessments.fetchNextPage()}
                >
                  {openAssessments.isFetchingNextPage ? "Loading…" : "Load more late fees"}
                </button>
              )}
              {chosenAssessment && (
                <RecordStandaloneFeePaymentForm
                  assessment={chosenAssessment}
                  expectedRevision={revision}
                  replacesReceiptId={receiptId}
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

export function MoneyLateFeesQueue() {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [params, setParams] = useSearchParams();
  const cursor = params.get("cursor") ?? undefined;
  const propertyId = params.get("propertyId") ?? undefined;
  const leaseId = params.get("leaseId") ?? undefined;
  const policyVersionId = params.get("policyVersionId") ?? undefined;
  const policies = useLeaseLateFeePolicies(leaseId ?? "", Boolean(leaseId && policyVersionId));
  const selectedPolicy = policies.data?.items.find((policy) => policy.id === policyVersionId);
  const settlementStatus = (params.get("settlementStatus") ?? undefined) as
    AssessmentSummary["settlementStatus"] | undefined;
  const filterKey = params.toString();
  const [savedAssessment, setSavedAssessment] = useState<{
    filterKey: string;
    item: AssessmentListItem;
    index: number;
  } | null>(null);

  useAutoLateFeeSync({
    leaseId,
    propertyId,
    enabled: cursor === undefined,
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
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/late-fee-assessments", {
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
        }),
      ),
  });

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
  const orderedGroups = [...groups].sort(([left], [right]) =>
    comparePropertyNames(propertyName(left), propertyName(right)),
  );

  function updateFilter(key: string, value: string | null) {
    setSavedAssessment(null);
    const next = new URLSearchParams(params);
    next.delete("cursor");
    if (value) next.set(key, value);
    else next.delete(key);
    setParams(next, { replace: true, preventScrollReset: true });
  }

  return (
    <section aria-label="Late fees queue" className="money-directory">
      {leaseId && (
        <Link className="parent-back-link" to={`/leases/${leaseId}`}>
          ← Back to lease
        </Link>
      )}
      <h3>Assessed late fees</h3>
      {managedHostedMode() && <NightlyLateFeeStatus />}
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
      <div className="money-directory-filters">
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
      </div>
      {queue.isPending && <p role="status">Loading assessed late fees…</p>}
      {queue.error && (
        <div role="alert">
          <p>Assessed late fees are unavailable: {queue.error.message}</p>
          <button type="button" onClick={() => void queue.refetch()}>
            Retry
          </button>
        </div>
      )}
      {queue.data && assessmentsInView.length === 0 && (
        <p>No assessed late fees match these filters.</p>
      )}
      {assessmentsInView.length > 0 && (
        <>
          <p className="record-detail-note">
            Click anywhere on an item’s summary bar to expand or collapse its details.
          </p>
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
                    {assessments.length}{" "}
                    {assessments.length === 1 ? "assessment" : "assessments"}{" "}
                  </span>
                </header>
                <MoneyPropertyPages key={filterKey} items={assessments} name={name}>
                  {(visibleAssessments) => (
                    <div className="money-record-list">
                      {visibleAssessments.map((item) => (
                        <AssessedLateFeeRow
                          key={item.id}
                          item={item}
                          showLeaseLink={!leaseId}
                          expectedRevision={0}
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
                              queryKey: scope.key("expectation-late-fee-assessments"),
                            });
                          }}
                        />
                      ))}
                    </div>
                  )}
                </MoneyPropertyPages>
              </section>
            );
          })}
        </>
      )}
      <MoneyResultsPager
        cursor={cursor}
        nextCursor={queue.data?.nextCursor}
        onPage={(value) => {
          setSavedAssessment(null);
          const next = new URLSearchParams(params);
          if (value) next.set("cursor", value);
          else next.delete("cursor");
          setParams(next);
        }}
      />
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
      dispatch: (idempotencyKey) =>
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
      dispatch: (idempotencyKey) =>
        api.POST("/api/leases/{lease_id}/late-fee-waiver/revoke", {
          params: { path: { lease_id: leaseId } },
          body: {
            expectedRevision: revision,
            idempotencyKey,
            reason: reason.trim(),
            confirmed: true,
          },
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
        {!activeWaiver && mode !== "waive" && (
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
        {activeWaiver && mode !== "revoke" && (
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
        <p role="alert">Lease waiver status unavailable: {waiverQuery.error.message}</p>
      )}
      {waiverQuery.data && !activeWaiver && (
        <p>
          <strong>Auto-assessment active.</strong> Overdue rent periods past the grace period are
          automatically assessed under the active lease policy. You can waive late fees per
          occurrence below or at the lease level here.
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
      {mode === "waive" && (
        <form
          onSubmit={(e) => void submitCreate(e)}
          aria-label="Waive late fees at lease level"
          className="child-record-card"
        >
          <h5>Waive late fees for this lease</h5>
          {createRecovery.errorMessage && <p role="alert">{createRecovery.errorMessage}</p>}
          <label>
            Reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={waiveOpen}
              onChange={(e) => setWaiveOpen(e.target.checked)}
            />{" "}
            Also waive all currently unpaid late fees on this lease (fails if any open fee has a
            processing payment reservation)
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm pausing automatic late-fee assessment for this lease (required)
          </label>
          <div className="form-actions">
            <button type="submit" disabled={createRecovery.status === "submitting"}>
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
      {mode === "revoke" && (
        <form
          onSubmit={(e) => void submitRevoke(e)}
          aria-label="Resume automatic late-fee assessment"
          className="child-record-card"
        >
          <h5>Resume automatic late-fee assessment</h5>
          <p className="record-detail-note">
            Only future delinquent periods or days after resumption will be automatically assessed;
            the waived interval remains permanently excluded.
          </p>
          {revokeRecovery.errorMessage && <p role="alert">{revokeRecovery.errorMessage}</p>}
          <label>
            Reason (required)
            <input
              type="text"
              required
              maxLength={1000}
              value={reason}
              onChange={(e) => setReason(e.target.value)}
            />
          </label>
          <label>
            <input
              type="checkbox"
              checked={confirmed}
              onChange={(e) => setConfirmed(e.target.checked)}
            />{" "}
            Confirm resuming automatic late-fee assessment (required)
          </label>
          <div className="form-actions">
            <button type="submit" disabled={revokeRecovery.status === "submitting"}>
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

  useAutoLateFeeSync({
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
    <section className="record-detail-panel" aria-label="Late fees for this rent period">
      <div className="child-record-heading">
        <h4>Late fees</h4>
        <Link to={`/leases/${leaseId}`}>Manage late fees on lease →</Link>
      </div>
      {activeWaiver && (
        <p role="status">
          <strong>Late fees waived at lease level:</strong> {activeWaiver.reason}
        </p>
      )}
      {assessmentsQuery.isPending && <p role="status">Checking late fees for this rent period…</p>}
      {assessmentsQuery.error && (
        <p role="alert">Late fees unavailable: {assessmentsQuery.error.message}</p>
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
