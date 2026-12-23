import { choicePages } from "./choice-pages";
import { defaultUploadPurpose, uploadPurposeChoicesFor } from "./file-upload-purposes";
import { RentScheduleCheck } from "./rent-readiness";
import { RentCreditFields, RentCreditPreview, rentChangeProblem } from "./rent-change-fields";
import {
  DeductionSourceFields,
  deductionsBlockApproval,
  sourceReviewKey,
} from "./deduction-evidence";
import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Navigate, useLocation, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { workflows, record, scalar, type Workflow } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLoader } from "./command";
import { approvalChanges } from "./deposit-approval-review";
import { useSaveCompletion } from "./saved-command";
import { fetchOptionalLeaseDeposit, readResult } from "./reads";
import {
  CombinedReceiptForm,
  LeasePendingRecoveryBanner,
  SavedCombinedPayment,
  type CombinedPaymentResult,
} from "./late-fees";
import { loadMoneyRecord, MoneyFacts, moneyRecordUrl, type MoneyKind } from "./money-records";
import {
  ExpenseCategoryFields,
  ExpenseCreateFields,
  ExpensePatchFields,
  ExpenseRefundFields,
} from "./expense-fields";
import {
  findExpenseReplacement,
  expensePayers,
  expenseRefundAmountProblem,
  expenseRefundDateProblem,
  expenseRefundMatches,
} from "./expense-form-values";
import { RentReceiptVoidImpact } from "./rent-receipt-detail";
import { OwnerRentReportFields, OwnerRentReportVerifyFields } from "./owner-report-fields";
import {
  CheckContext,
  depositPrepaidCheckProblem,
  linkPrepaidReceiptProblem,
  PrepaidCheckFields,
  replacePrepaidCheckProblem,
  returnPrepaidCheckProblem,
  schedulePrepaidCheckProblem,
  voidPrepaidCheckProblem,
} from "./check-context";
import { OwnerReportContext, ownerVerificationProblem } from "./owner-report-context";
import { Fields, label, type Choices } from "./fields";
import { partyNames } from "../shared/party-names";
import { addLeaseMonthsExclusive, leaseLastCoveredOn } from "../shared/lease-dates";
import { leaseStatusLabel } from "../shared/leasing-status";
import { formatDate, formatUsd } from "../shared/presentation";
import { depositSettlementFieldHints } from "./deposit-settlement-guidance";
import {
  collectedDepositMinor,
  depositCompletionProblem,
  depositDraftTotals,
  depositSettlementState,
  heldDepositMinor,
} from "./deposit-settlement-state";
import { cents, rentPeriodLabel } from "./money-presentation";
import {
  Dollars,
  ReceiptFields,
  receiptProblem,
  type ReceiptPeriods,
  type RentReceipt,
} from "./receipt-fields";
import {
  DepositContext,
  DepositCreditFields,
  DepositReceiptFields,
  DepositRefundFields,
  DepositSettlementFields,
  creditReady,
  depositDuplicates,
  depositPaymentProblem,
} from "./deposit-context";
import {
  RentScheduleContext,
  paymentMethodProblem,
  receiptBalance,
  ReceiptRemainingNote,
  rentScheduleSuggestedAnchor,
  scheduleKey,
} from "./rent-context";

type DepositLeaseSummary = {
  lease: components["schemas"]["LeaseResponse"];
  propertyId?: string;
  propertyName?: string;
};

type Source = {
  revision: number;
  value: Record<string, unknown>;
  children: Record<string, unknown>[];
  choices: Choices;
  ledgerRevision?: number;
  receiptSuggestion?: Record<string, unknown>;
  receiptPeriods?: ReceiptPeriods;
  rentCredit?: components["schemas"]["RentCreditSummaryResponse"];
  prepaidCheckSchedule?: {
    propertyId: string;
    periods: ReceiptPeriods["items"];
    nextCursor?: string | null;
  };
  prepaidCheckReplacement?: { payer: string; rentPeriod: string; problem?: string };
  receivedToday?: string;
  rentScheduleDefaults?: { leaseTermId?: string; scheduleAnchorOn?: string; throughOn?: string };
  depositLease?: DepositLeaseSummary;
};
function checkEligibleBalance(period: ReceiptPeriods["items"][number]) {
  return (
    !period.voidedAt &&
    !period.isPartialPeriod &&
    !period.isProrated &&
    period.receivedAmountMinor === 0 &&
    period.outstandingAmountMinor > 0 &&
    period.netExpectedAmountMinor === period.expectedAmountMinor
  );
}

function expectationChoices(periods: ReceiptPeriods["items"], prepaid: boolean): Choices[string] {
  return periods
    .filter(
      (item) =>
        !item.voidedAt &&
        item.outstandingAmountMinor > 0 &&
        (!prepaid || (!item.prepaidCheck && checkEligibleBalance(item))),
    )
    .map((item) => ({
      id: item.id,
      label: `${formatDate(item.periodStartsOn)} – ${formatDate(item.periodEndsOn)} · ${formatUsd(cents(item.outstandingAmountMinor))} outstanding`,
    }));
}

async function commandSource(
  definition: Workflow,
  target: string | undefined,
  child: string | undefined,
  leaseId: string | undefined,
  signal?: AbortSignal,
  storedCreditPeriods: string[] = [],
): Promise<Source> {
  const source: Source = { revision: 0, value: {}, children: [], choices: {} };
  if (definition.sourceKind === "lease" && target) {
    const [ledger, lease, expectations] = await Promise.all([
      api
        .GET("/api/leases/{lease_id}/rent-ledger", {
          signal,
          params: { path: { lease_id: target } },
        })
        .then(readResult),
      api
        .GET("/api/leases/{lease_id}", { signal, params: { path: { lease_id: target } } })
        .then(readResult),
      api
        .GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId: target, pageSize: 100 } },
        })
        .then(readResult),
    ]);
    source.revision = ledger.rentLedgerRevision;
    source.value = record(lease);
    const exactCheckPeriod =
      definition.formKey === "finance.prepaid_check.create" && child
        ? (expectations.items.find((item) => item.id === child) ??
          readResult(
            await api.GET("/api/rent-expectations/{expectation_id}", {
              signal,
              params: { path: { expectation_id: child } },
            }),
          ))
        : undefined;
    if (exactCheckPeriod && exactCheckPeriod.leaseId !== target)
      throw new Error("This rent period does not belong to the selected lease.");
    const checkPeriods =
      exactCheckPeriod && !expectations.items.some((item) => item.id === exactCheckPeriod.id)
        ? [...expectations.items, exactCheckPeriod]
        : expectations.items;
    if (definition.formKey === "finance.rent_expectation.synchronize") {
      const term = lease.terms.length === 1 ? lease.terms[0] : undefined;
      const fallbackTerm = term ?? lease.terms[0];
      const todayIso = new Date().toISOString().slice(0, 10);
      const baseStart =
        fallbackTerm && fallbackTerm.effectiveOn > todayIso ? fallbackTerm.effectiveOn : todayIso;
      const defaultThroughOn =
        leaseLastCoveredOn(fallbackTerm?.endsOn ?? lease.contractEndsOn) ??
        leaseLastCoveredOn(addLeaseMonthsExclusive(baseStart, 12) ?? null) ??
        undefined;
      source.rentScheduleDefaults = {
        ...(term
          ? {
              leaseTermId: term.id,
              scheduleAnchorOn: expectations.items.length
                ? scalar(expectations.items[0].scheduleAnchorOn)
                : rentScheduleSuggestedAnchor(term),
            }
          : {}),
        ...(defaultThroughOn ? { throughOn: defaultThroughOn } : {}),
      };
    }
    if (
      definition.formKey.startsWith("finance.prepaid_check.") ||
      definition.formKey === "finance.rent_receipt.create" ||
      definition.formKey === "finance.rent_receipt.return_nsf" ||
      definition.formKey === "finance.rent_adjustment.create" ||
      definition.formKey === "finance.rent_credit.apply"
    ) {
      const space = readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: lease.spaceId } },
        }),
      );
      source.value.propertyId = space.propertyId;
      source.receivedToday = space.effectiveLocalDate;
      if (definition.formKey === "finance.rent_receipt.create") {
        source.receiptPeriods = expectations;
      }
      if (definition.formKey === "finance.prepaid_check.create") {
        source.prepaidCheckSchedule = {
          propertyId: space.propertyId,
          periods: checkPeriods,
          nextCursor: expectations.nextCursor,
        };
      }
    }
    source.choices.leaseTermId = lease.terms.map((term) => ({
      id: term.id,
      label: `${formatDate(term.effectiveOn)} · ${label(term.paymentFrequency)}`,
    }));
    source.choices.expectationId = expectationChoices(
      checkPeriods,
      definition.formKey.startsWith("finance.prepaid_check."),
    );
    const names = await partyNames(
      lease.participants.map((item) => item.tenantPartyId),
      signal,
    );
    const prepaidCheckForm =
      definition.formKey === "finance.prepaid_check.create" ||
      definition.formKey === "finance.prepaid_check.replace";
    const todayLocal = source.receivedToday ?? "";
    const eligibleParticipants = prepaidCheckForm
      ? lease.participants.filter(
          (item) => item.startsOn <= todayLocal && (!item.endsOn || item.endsOn > todayLocal),
        )
      : lease.participants;
    source.choices.payerPartyId = eligibleParticipants.map((item) => ({
      id: item.tenantPartyId,
      label: `${names.get(item.tenantPartyId) ?? "Tenant name unavailable"} · ${formatDate(item.startsOn)} – ${item.endsOn ? formatDate(item.endsOn) : "ongoing"}`,
    }));
    if (definition.formKey === "finance.rent_receipt.create") {
      const [suggestion, propertyResult] = await Promise.all([
        api.GET("/api/leases/{lease_id}/rent-receipts/payment-method-suggestion", {
          signal,
          params: { path: { lease_id: target } },
        }),
        source.value.propertyId
          ? api.GET("/api/properties/{property_id}", {
              signal,
              params: { path: { property_id: scalar(source.value.propertyId) } },
            })
          : Promise.resolve(null),
      ]);
      source.receiptSuggestion =
        suggestion.response.status === 204 ? {} : record(readResult(suggestion));
      const ownerChoices = new Map<string, string>();
      for (const ownership of propertyResult?.data?.ownerships ?? []) {
        if (ownership.partyId && ownership.party && !ownerChoices.has(ownership.partyId)) {
          ownerChoices.set(ownership.partyId, ownership.party.displayName);
        }
      }
      source.choices.receivedByPartyId = [...ownerChoices.entries()]
        .sort((a, b) => a[1].localeCompare(b[1]))
        .map(([ownerId, displayName]) => ({ id: ownerId, label: displayName }));
    }
    if (definition.formKey === "finance.rent_credit.apply") {
      source.rentCredit = readResult(
        await api.GET("/api/leases/{lease_id}/rent-credits", {
          signal,
          params: { path: { lease_id: target } },
        }),
      );
      const loaded = new Set(expectations.items.map((period) => period.id));
      const missing = await Promise.all(
        [...new Set(storedCreditPeriods)]
          .filter((id) => !loaded.has(id))
          .map((id) =>
            api
              .GET("/api/rent-expectations/{expectation_id}", {
                signal,
                params: { path: { expectation_id: id } },
              })
              .then(readResult),
          ),
      );
      source.receiptPeriods = {
        ...expectations,
        items: [...expectations.items, ...missing.filter((period) => period.leaseId === target)],
      };
    }
    if (child) {
      const kind =
        definition.childKey === "expectationId" ||
        definition.formKey === "finance.prepaid_check.create" ||
        definition.formKey === "finance.rent_receipt.create"
          ? "expectation"
          : definition.childKey === "receiptId"
            ? "receipt"
            : "check";
      const value =
        definition.childKey === "adjustmentId"
          ? record(
              readResult(
                await api.GET("/api/rent-adjustments/{adjustment_id}", {
                  signal,
                  params: { path: { adjustment_id: child } },
                }),
              ),
            )
          : exactCheckPeriod
            ? record(exactCheckPeriod)
            : await loadMoneyRecord(kind, child, signal);
      if (value.leaseId !== target)
        throw new Error("This record does not belong to the selected rent ledger.");
      if (
        (definition.formKey === "finance.rent_receipt.void" ||
          definition.formKey === "finance.rent_receipt.return_nsf") &&
        value.impactRevision !== source.revision
      )
        throw new Error("The rent ledger changed. Reload to review the current balances.");
      source.children = [value];
      if (definition.formKey === "finance.prepaid_check.replace") {
        const payerId = scalar(value.payerPartyId);
        const [period, payer] = await Promise.all([
          api
            .GET("/api/rent-expectations/{expectation_id}", {
              signal,
              params: { path: { expectation_id: scalar(value.expectationId) } },
            })
            .then(readResult),
          names.get(payerId) ?? partyNames([payerId], signal).then((found) => found.get(payerId)),
        ]);
        source.prepaidCheckReplacement = {
          payer: payer ?? "Payer name unavailable",
          rentPeriod: rentPeriodLabel(period),
          problem: checkEligibleBalance(period)
            ? undefined
            : "Review the rent period. Replacement requires a full unpaid period with the original rent amount.",
        };
      }
      if (definition.formKey === "finance.prepaid_check.deposit") {
        const receipt = record(value.linkableReceipt);
        source.choices.existingReceiptId =
          typeof receipt.id === "string"
            ? [
                {
                  id: receipt.id,
                  label: `${formatDate(scalar(receipt.receivedOn))} · ${formatUsd(cents(scalar(value.amountMinor)))}`,
                },
              ]
            : [];
      }
    }
    if (
      definition.formKey.startsWith("finance.rent_adjustment.") ||
      definition.formKey === "finance.rent_receipt.return_nsf" ||
      definition.formKey === "finance.rent_credit.apply"
    ) {
      const latest = readResult(
        await api.GET("/api/leases/{lease_id}/rent-ledger", {
          signal,
          params: { path: { lease_id: target } },
        }),
      );
      if (latest.rentLedgerRevision !== source.revision)
        throw new Error(
          "The rent ledger changed while loading. Retry to review the current balance.",
        );
    }
  } else if (target && definition.sourceKind) {
    const kind: MoneyKind =
      definition.sourceKind === "expense"
        ? "expense"
        : definition.sourceKind === "expense_category"
          ? "category"
          : definition.sourceKind === "owner_rent_report"
            ? "report"
            : "deposit";
    source.value = await loadMoneyRecord(kind, target, signal);
    source.revision = Number(
      source.value.expenseRevision ??
        source.value.depositAccountRevision ??
        source.value.reportRevision ??
        source.value.revision,
    );
    if (kind === "expense") {
      source.children = Array.isArray(source.value.refunds) ? source.value.refunds.map(record) : [];
      if (definition.formKey === "finance.expense_refund.create") {
        const property = await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: scalar(source.value.propertyId) } },
        });
        source.receivedToday = property.data?.effectiveLocalDate;
      }
    }
    if (kind === "deposit") {
      if (
        definition.formKey === "finance.deposit_receipt.create" ||
        definition.formKey === "finance.deposit_refund.create" ||
        definition.formKey === "finance.deposit_credit.create"
      ) {
        const space = await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: scalar(source.value.spaceId) } },
        });
        // An unavailable date suggestion should still allow manual entry.
        source.receivedToday = space.data?.effectiveLocalDate;
      }
      const receipts = readResult(
        await api.GET("/api/security-deposits/{account_id}/receipts", {
          signal,
          params: { path: { account_id: target } },
        }),
      );
      const refunds = readResult(
        await api.GET("/api/security-deposits/{account_id}/refunds", {
          signal,
          params: { path: { account_id: target } },
        }),
      );
      source.children = [...receipts.map(record), ...refunds.map(record)];
      if (source.value.settlementId) {
        const settlement = await loadMoneyRecord(
          "settlement",
          scalar(source.value.settlementId),
          signal,
        );
        source.children.push(settlement);
        for (const key of ["deductions", "credits"])
          if (Array.isArray(settlement[key]))
            for (const item of settlement[key] as unknown[]) {
              source.children.push(record(item));
              if (Array.isArray(record(item).sources))
                source.children.push(...(record(item).sources as unknown[]).map(record));
            }
      }
    }
    if (kind === "report" && definition.formKey.endsWith(".verify")) {
      if (source.value.replacesReportId) {
        const prior = await loadMoneyRecord(
          "report",
          scalar(source.value.replacesReportId),
          signal,
        );
        source.value.priorVerifiedReceiptId = prior.verifiedReceiptId;
        source.value.priorReceiptLifecycleStatus = prior.receiptLifecycleStatus;
        if (prior.verifiedReceiptId)
          source.receiptSuggestion = { replacesReceiptId: prior.verifiedReceiptId };
      }
      const id = scalar(source.value.leaseId);
      source.ledgerRevision = readResult(
        await api.GET("/api/leases/{lease_id}/rent-ledger", {
          signal,
          params: { path: { lease_id: id } },
        }),
      ).rentLedgerRevision;
      const expectations = await choicePages(async (cursor) =>
        readResult(
          await api.GET("/api/rent-expectations", {
            signal,
            params: { query: { cursor, leaseId: id, pageSize: 100 } },
          }),
        ),
      );
      const receipts = await choicePages(async (cursor) =>
        readResult(
          await api.GET("/api/rent-receipts", {
            signal,
            params: { query: { cursor, leaseId: id, pageSize: 100 } },
          }),
        ),
      );
      source.choices.expectationId = expectations.items.map((item) => ({
        id: item.id,
        label: `${formatDate(item.periodStartsOn)} · ${formatUsd(cents(item.outstandingAmountMinor))} outstanding`,
      }));
      const compatibleReceipts = receipts.items.filter(
        (item) =>
          !item.voidedAt &&
          item.leaseId === id &&
          item.currencyCode === "USD" &&
          (!source.value.priorVerifiedReceiptId ||
            item.replacesReceiptId === source.value.priorVerifiedReceiptId) &&
          item.receivedOn === source.value.receivedOn &&
          item.amountMinor === source.value.amountMinor &&
          item.receivedByPartyId === source.value.ownerPartyId &&
          item.paymentMethodKind === source.value.paymentMethodKind &&
          (item.paymentMethodLabel ?? "") === scalar(source.value.paymentMethodLabel) &&
          (item.maskedReference ?? "") === scalar(source.value.maskedReference) &&
          (item.otherPaymentMethodNote ?? "") === scalar(source.value.otherPaymentMethodNote),
      );
      source.choices.existingReceiptId = compatibleReceipts.map((item) => ({
        id: item.id,
        label: `${formatDate(item.receivedOn)} · ${formatUsd(cents(item.amountMinor))} · ${label(item.paymentMethodKind.replaceAll("_", " "))}`,
      }));
      source.choices.replacesReceiptId = receipts.items
        .filter((item) => Boolean(item.voidedAt))
        .map((item) => ({
          id: item.id,
          label: `${formatDate(item.receivedOn)} · ${formatUsd(cents(item.amountMinor))} · ${label(item.paymentMethodKind.replaceAll("_", " "))} (voided)`,
        }));
    }
  }
  if (leaseId && !definition.sourceKind) {
    const lease = readResult(
      await api.GET("/api/leases/{lease_id}", { signal, params: { path: { lease_id: leaseId } } }),
    );
    let propertyId: string | undefined;
    let propertyName: string | undefined;
    try {
      const [contexts, space] = await Promise.all([
        api
          .GET("/api/money/property-contexts", {
            signal,
            params: { query: { leaseIds: [leaseId] } },
          })
          .then(readResult),
        api
          .GET("/api/spaces/{space_id}/status", {
            signal,
            params: { path: { space_id: lease.spaceId } },
          })
          .then(readResult),
      ]);
      propertyId = contexts.leaseProperties[leaseId];
      if (propertyId) propertyName = contexts.propertyNames[propertyId];
      source.receivedToday = space.effectiveLocalDate;
    } catch {
      // Fall back cleanly if property context is unavailable.
    }
    const latestTerm = lease.terms.at(-1);
    const suggestedSettlementDueOn =
      lease.actualMoveOutOn && latestTerm?.depositReturnWindowDays != null
        ? (() => {
            const due = new Date(`${lease.actualMoveOutOn}T00:00:00Z`);
            due.setUTCDate(due.getUTCDate() + latestTerm.depositReturnWindowDays);
            return due.toISOString().slice(0, 10);
          })()
        : null;
    source.depositLease = { lease, propertyId, propertyName };
    source.value = {
      leaseId: lease.id,
      leaseStatus: lease.status,
      propertyId,
      spaceId: lease.spaceId,
      agreedAmount: latestTerm ? cents(latestTerm.agreedSecurityDepositMinor) : "0.00",
      activeReceivedAmount: "0.00",
      activeRefundedAmount: "0.00",
      varianceAmount:
        latestTerm && latestTerm.agreedSecurityDepositMinor > 0
          ? `-${cents(latestTerm.agreedSecurityDepositMinor)}`
          : "0.00",
      unresolvedBalance: false,
      actualMoveOutOn: lease.actualMoveOutOn,
      depositRuleReference: latestTerm?.depositRuleReference ?? null,
      depositReturnWindowDays: latestTerm?.depositReturnWindowDays ?? null,
      suggestedSettlementDueOn,
      currencyCode: "USD",
    };
    source.choices.leaseTermId = lease.terms.map((term) => ({
      id: term.id,
      label: `${formatDate(term.effectiveOn)} · ${formatUsd(cents(term.agreedSecurityDepositMinor))} deposit · ${label(term.paymentFrequency)}`,
    }));
  }
  if (definition.formKey.startsWith("finance.expense.") && !definition.formKey.endsWith(".void")) {
    const categories = readResult(
      await api.GET("/api/expense-categories", {
        signal,
        params: { query: { includeArchived: true } },
      }),
    );
    source.choices.categoryId = categories.map((item) => ({
      id: item.id,
      label: `${item.displayName}${item.archivedAt ? " · Archived — historical confirmation required" : ""}`,
      historical: !!item.archivedAt,
    }));
  }
  return source;
}

export function MoneyCommand() {
  const { completed, onSaved } = useSaveCompletion();
  const location = useLocation();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? undefined,
    child = params.get("child") ?? undefined;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const [mode, setMode] = useState<"existing" | "create">();
  const [receiptKey] = useState(() => crypto.randomUUID());
  const [confirmedSchedule, setConfirmedSchedule] = useState<string>();
  const [confirmedSource, setConfirmedSource] = useState<string>();
  const [includeLateFees, setIncludeLateFees] = useState(false);
  const [enteredReceiptDate, setEnteredReceiptDate] = useState<{ leaseId: string; date: string }>();
  const [combinedPayment, setCombinedPayment] = useState<CombinedPaymentResult>();
  const [pickedDepositLeaseId, setPickedDepositLeaseId] = useState<string>();
  const [receiptDuplicates, setReceiptDuplicates] = useState<RentReceipt[]>([]);
  function showCombinedPayment(result: CombinedPaymentResult) {
    setCombinedPayment(result);
    onSaved();
  }
  const replacement = params.get("replacesReceiptId");
  const expenseReplacement = params.get("replacesExpenseId");
  const reportReplacement = params.get("replacesReportId");
  const priorReport = useQuery({
    queryKey: scope.key("owner-report-replacement-command-source", session, reportReplacement),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    enabled: definition?.formKey === "owner_rent_report.create" && !!reportReplacement,
    queryFn: async ({ signal }) => {
      const report = await loadMoneyRecord("report", reportReplacement!, signal);
      if (report.status === "pending" || report.replacementReportId)
        throw new Error("Select a terminal report without a replacement.");
      return report;
    },
  });
  const priorExpense = useQuery({
    queryKey: scope.key("expense-replacement-source", session, expenseReplacement),
    enabled: definition?.formKey === "finance.expense.create" && !!expenseReplacement,
    queryFn: async ({ signal }) => {
      const expense = await loadMoneyRecord("expense", expenseReplacement!, signal);
      if (!expense.voidedAt) throw new Error("Select a voided expense for replacement.");
      return expense;
    },
  });
  const priorReceipt = useQuery({
    queryKey: scope.key("rent-replacement-source", session, replacement),
    enabled: definition?.formKey === "finance.rent_receipt.create" && !!replacement,
    queryFn: async ({ signal }) => {
      const receipt = await loadMoneyRecord("receipt", replacement!, signal);
      if (receipt.leaseId !== target || !receipt.voidedAt)
        throw new Error("Select a voided receipt from this Lease for replacement.");
      return receipt;
    },
  });
  const resume = params.get("resume");
  const saved = useQuery({
    queryKey: scope.key("workflow-recovery", resume),
    enabled: !!resume,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/recovery/{record_id}", {
          signal,
          params: { path: { record_id: resume! } },
        }),
      ),
  });
  const selectedChild =
    child ??
    (definition?.childKey && saved.data
      ? scalar(saved.data.payload[definition.childKey])
      : undefined);
  const explicitLeaseId =
    (params.get("leaseId") ?? scalar(saved.data?.payload.leaseId)) || undefined;
  const depositPropertyId = params.get("propertyId") ?? undefined;
  const depositSetup = definition?.formKey === "finance.deposit_account.create";
  const leaseDepositReceipt = definition?.formKey === "finance.deposit_receipt.create_for_lease";
  const leaseDepositSettlement =
    definition?.formKey === "finance.deposit_settlement.create_for_lease";
  const leaseDepositAction = depositSetup || leaseDepositReceipt || leaseDepositSettlement;
  const propertyDepositLeases = useQuery({
    queryKey: scope.key("deposit-property-leases", depositPropertyId ?? "all", definition?.formKey),
    enabled: leaseDepositAction && !explicitLeaseId && !resume,
    retry: false,
    queryFn: async ({ signal }) => {
      const [leasesPage, depositsPage] = await Promise.all([
        choicePages((cursor) =>
          api
            .GET("/api/leases/directory", {
              signal,
              params: {
                query: {
                  ...(depositPropertyId ? { propertyId: depositPropertyId } : {}),
                  ...(leaseDepositReceipt || leaseDepositSettlement ? {} : { status: "executed" }),
                  cursor,
                  limit: 50,
                },
              },
            })
            .then(readResult),
        ),
        depositPropertyId
          ? choicePages((cursor) =>
              api
                .GET("/api/security-deposits", {
                  signal,
                  params: { query: { cursor, propertyId: depositPropertyId, pageSize: 100 } },
                })
                .then(readResult),
            )
          : Promise.resolve({ items: [] as { leaseId: string }[] }),
      ]);
      const eligibleItems = leasesPage.items.filter((item) =>
        ["executed", "ended", "terminated"].includes(item.status),
      );
      const existingLeaseIds = new Set(depositsPage.items.map((item) => item.leaseId));
      const withoutDeposit =
        depositPropertyId && !leaseDepositReceipt
          ? eligibleItems.filter((item) => !existingLeaseIds.has(item.id))
          : eligibleItems;
      const candidates = withoutDeposit.length > 0 ? withoutDeposit : eligibleItems;
      const partyIds = [
        ...new Set(candidates.map((item) => item.primaryPartyId).filter(Boolean) as string[]),
      ];
      const names = partyIds.length
        ? await partyNames(partyIds, signal)
        : new Map<string, string>();
      return candidates.map((item) => {
        const lastDay = leaseLastCoveredOn(item.contractEndsOn);
        const dates = lastDay
          ? `${formatDate(item.contractStartsOn)} – ${formatDate(lastDay)}`
          : `${formatDate(item.contractStartsOn)} · Month-to-month`;
        const tenant = item.primaryPartyId ? names.get(item.primaryPartyId) : undefined;
        const propPrefix = !depositPropertyId && item.propertyName ? `${item.propertyName} · ` : "";
        const statusSuffix =
          item.status !== "executed" ? ` · ${leaseStatusLabel(item.status)}` : "";
        return {
          id: item.id,
          label: `${propPrefix}${tenant ? `${tenant} · ` : ""}${dates}${statusSuffix}`,
        };
      });
    },
  });
  const eligiblePropertyLeases = propertyDepositLeases.data ?? [];
  const leaseId =
    explicitLeaseId ??
    pickedDepositLeaseId ??
    (depositPropertyId && eligiblePropertyLeases.length === 1
      ? eligiblePropertyLeases[0].id
      : undefined);
  const [startedWithoutDeposit, setStartedWithoutDeposit] = useState<string | null>(null);
  const existingDeposit = useQuery({
    queryKey: scope.key("lease-deposit-account", leaseId),
    enabled:
      leaseDepositAction && !!leaseId && !resume && !completed && startedWithoutDeposit !== leaseId,
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    retry: false,
    queryFn: async ({ signal }) => {
      const account = await fetchOptionalLeaseDeposit(leaseId!, signal);
      if (!account) setStartedWithoutDeposit(leaseId!);
      return account;
    },
  });
  const storedCreditPeriods =
    definition?.formKey === "finance.rent_credit.apply" &&
    Array.isArray(saved.data?.payload.allocations)
      ? saved.data.payload.allocations
          .map((row) => scalar(record(row).expectationId))
          .filter(Boolean)
      : [];
  const sourceKey = scope.key("money-command-source", session, target, selectedChild, leaseId);
  const source = useQuery({
    queryKey: sourceKey,
    enabled:
      !!definition &&
      (!resume || !!saved.data) &&
      (!propertyDepositLeases.isEnabled || !propertyDepositLeases.isPending),
    staleTime: Infinity,
    refetchOnWindowFocus: false,
    queryFn: ({ signal }) =>
      commandSource(definition!, target, selectedChild, leaseId, signal, storedCreditPeriods),
  });
  const creditPage =
    definition?.formKey === "finance.rent_credit.apply" ? source.data?.receiptPeriods : undefined;
  const moreCreditPeriods = useInfiniteQuery({
    queryKey: [...sourceKey, "credit-periods", source.data?.revision, creditPage?.nextCursor],
    enabled: false,
    initialPageParam: creditPage?.nextCursor ?? "",
    queryFn: ({ signal, pageParam }) =>
      api
        .GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId: target, pageSize: 100, cursor: pageParam } },
        })
        .then(readResult),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const creditSummary = source.data?.rentCredit;
  const creditPeriods = Array.from(
    new Map(
      [
        ...(creditPage?.items ?? []),
        ...(moreCreditPeriods.data?.pages.flatMap((page) => page.items) ?? []),
      ].map((period) => [period.id, period]),
    ).values(),
  );
  const creditHasMore = moreCreditPeriods.data
    ? moreCreditPeriods.hasNextPage
    : Boolean(creditPage?.nextCursor);
  const checkSchedule = source.data?.prepaidCheckSchedule;
  const moreCheckPeriods = useInfiniteQuery({
    queryKey: [
      ...sourceKey,
      "additional-check-periods",
      source.data?.revision,
      checkSchedule?.nextCursor,
    ],
    enabled: false,
    initialPageParam: checkSchedule?.nextCursor ?? "",
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/rent-expectations", {
          signal,
          params: { query: { leaseId: target, pageSize: 100, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const attachmentIssueId =
    definition?.formKey === "file.upload" && params.get("entityType") === "maintenance_issue"
      ? params.get("entityId")
      : null;
  const attachmentIssue = useQuery({
    queryKey: scope.key("attachment-maintenance-issue", attachmentIssueId),
    enabled: !!attachmentIssueId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues/{issue_id}", {
          signal,
          params: { path: { issue_id: attachmentIssueId! } },
        }),
      ),
  });
  const attachmentConcernId =
    definition?.formKey === "file.upload" &&
    (saved.data?.payload.entityType ?? params.get("entityType")) === "owner_concern"
      ? scalar(saved.data?.payload.entityId ?? params.get("entityId"))
      : "";
  const attachmentConcern = useQuery({
    queryKey: scope.key("attachment-owner-concern", attachmentConcernId),
    enabled: !!attachmentConcernId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/owner-concerns/{concern_id}", {
          signal,
          params: { path: { concern_id: attachmentConcernId } },
        }),
      ),
  });
  if (
    !definition ||
    !(
      definition.formKey.startsWith("finance.") ||
      definition.formKey.startsWith("owner_rent_report.") ||
      definition.formKey === "file.upload"
    )
  )
    return <p role="alert">Unsupported Money command.</p>;
  if (definition.sourceKind && !target)
    return <p role="alert">Select the owning money record first.</p>;
  if (
    source.isPending ||
    (propertyDepositLeases.isEnabled && propertyDepositLeases.isPending) ||
    (priorReport.isEnabled && priorReport.isPending) ||
    (resume && saved.isPending) ||
    (definition.formKey === "finance.rent_receipt.create" &&
      replacement &&
      priorReceipt.isPending) ||
    (definition.formKey === "finance.expense.create" &&
      expenseReplacement &&
      priorExpense.isPending)
  )
    return <p role="status">Loading displayed money source…</p>;
  if (!source.data || saved.error || priorReceipt.error || priorExpense.error)
    return (
      <p role="alert">
        {source.error?.message ??
          saved.error?.message ??
          priorReceipt.error?.message ??
          priorExpense.error?.message ??
          priorReport.error?.message}
      </p>
    );
  if (propertyDepositLeases.isEnabled && propertyDepositLeases.isError)
    return (
      <p role="alert">
        Lease choices unavailable.{" "}
        <button onClick={() => void propertyDepositLeases.refetch()}>Retry</button>
      </p>
    );
  if (leaseDepositAction && !leaseId && !resume && !completed)
    return (
      <section className="tidy-form-sections" aria-label="Select lease for security deposit">
        <ParentBackLink
          to={
            depositPropertyId
              ? `/money?propertyId=${depositPropertyId}&tab=deposits`
              : "/money?tab=deposits"
          }
        >
          ← Back to deposits
        </ParentBackLink>
        <h2>{definition.title}</h2>
        <div className="tidy-form-section">
          {eligiblePropertyLeases.length === 0 ? (
            <p>No signed leases are available for security deposit tracking yet.</p>
          ) : (
            <div className="tidy-form-grid">
              <label>
                Select a lease
                <select
                  value=""
                  onChange={(event) => {
                    if (event.target.value) setPickedDepositLeaseId(event.target.value);
                  }}
                >
                  <option value="">Choose a lease…</option>
                  {eligiblePropertyLeases.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.label}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          )}
        </div>
      </section>
    );
  if (leaseDepositAction && leaseId && !resume && existingDeposit.isError)
    return (
      <div role="alert">
        <p>The lease’s security deposit could not be checked.</p>
        <button type="button" onClick={() => void existingDeposit.refetch()}>
          Retry security deposit
        </button>
      </div>
    );
  if (leaseDepositAction && leaseId && !resume && existingDeposit.isPending)
    return <p role="status">Checking security deposit…</p>;
  if (
    leaseDepositReceipt &&
    !resume &&
    existingDeposit.data &&
    !completed &&
    startedWithoutDeposit !== leaseId
  )
    return (
      <Navigate
        replace
        to={`/money?workflow=finance.deposit_receipt.create&target=${existingDeposit.data.id}`}
      />
    );
  if (
    leaseDepositSettlement &&
    !resume &&
    existingDeposit.data &&
    !completed &&
    startedWithoutDeposit !== leaseId
  )
    return (
      <Navigate
        replace
        to={`/money?${new URLSearchParams({
          workflow: "finance.deposit_settlement.create",
          target: existingDeposit.data.id,
          ...(params.has("sourceKind") && params.has("sourceId")
            ? {
                sourceKind: params.get("sourceKind")!,
                sourceId: params.get("sourceId")!,
              }
            : {}),
        })}`}
      />
    );
  if (
    depositSetup &&
    !resume &&
    existingDeposit.data &&
    !completed &&
    startedWithoutDeposit !== leaseId
  )
    return (
      <section aria-label="Existing security deposit">
        <ParentBackLink to="/money?tab=deposits">← Back to deposits</ParentBackLink>
        <h2>Security deposit already set up</h2>
        <Link className="button-link" to={moneyRecordUrl("deposit", existingDeposit.data.id)}>
          View security deposit
        </Link>
      </section>
    );
  const state = source.data,
    selected = state.children.find((item) => item.id === selectedChild);
  const expandedCheckPeriods = checkSchedule
    ? [
        ...new Map(
          [
            ...checkSchedule.periods,
            ...(moreCheckPeriods.data?.pages.flatMap((page) => page.items) ?? []),
          ].map((period) => [period.id, period]),
        ).values(),
      ]
    : undefined;
  const uploadEntityType =
    definition?.formKey === "file.upload"
      ? scalar(saved.data?.payload.entityType ?? params.get("entityType"))
      : "";
  const uploadPurposeChoices = uploadPurposeChoicesFor(uploadEntityType);
  const choices = {
    ...state.choices,
    ...(expandedCheckPeriods
      ? { expectationId: expectationChoices(expandedCheckPeriods, true) }
      : {}),
    ...(uploadPurposeChoices ? { purpose: uploadPurposeChoices } : {}),
  };
  const hasMoreCheckPeriods = moreCheckPeriods.data
    ? moreCheckPeriods.hasNextPage
    : Boolean(checkSchedule?.nextCursor);
  const receiptChoices = state.choices.existingReceiptId ?? [];
  const schedulingPrepaidCheck = definition.formKey === "finance.prepaid_check.create";
  const replacingPrepaidCheck = definition.formKey === "finance.prepaid_check.replace";
  const depositingPrepaidCheck = definition.formKey === "finance.prepaid_check.deposit";
  const voidingPrepaidCheck = definition.formKey === "finance.prepaid_check.void";
  const returningPrepaidCheck = definition.formKey === "finance.prepaid_check.return";
  const linkingPrepaidReceipt =
    depositingPrepaidCheck && selected?.rentPaid === true && receiptChoices.length > 0;
  const linkReceiptTitle = linkingPrepaidReceipt ? "Link existing receipt" : undefined;
  const recoverMissing =
    saved.data?.formKey === definition.formKey &&
    saved.data.sourceId === target &&
    definition.childKey &&
    saved.data.payload[definition.childKey] === selectedChild &&
    (saved.data.status === "outcome_unknown" || !!saved.data.receipt);
  if (definition.childKey && !selected && !recoverMissing) {
    if (
      (definition.formKey === "finance.deposit_deduction.delete" ||
        definition.formKey === "finance.deposit_credit.delete") &&
      target
    ) {
      const isCredit = definition.formKey === "finance.deposit_credit.delete";
      const settlementId = scalar(state.value.settlementId);
      const backHref = settlementId
        ? moneyRecordUrl("settlement", settlementId)
        : moneyRecordUrl("deposit", target);
      return (
        <section
          className="workflow-receipt"
          aria-label={isCredit ? "Credit removed" : "Deduction removed"}
        >
          <h3>{isCredit ? "Credit removed" : "Deduction removed"}</h3>
          <p role="status">
            This deposit {isCredit ? "credit" : "deduction"} has been deleted from the settlement.
          </p>
          <Link className="button-link" to={backHref}>
            {settlementId ? "Back to settlement" : "Back to security deposit"}
          </Link>
        </section>
      );
    }
    return <p role="alert">This child does not belong to the selected money aggregate.</p>;
  }
  const expenseRefundCreate = definition.formKey === "finance.expense_refund.create";
  const expenseRefundVoid = definition.formKey === "finance.expense_refund.void";
  const expenseVoid = definition.formKey === "finance.expense.void";
  const priorRefundId =
    params.get("replacesRefundId") ?? scalar(saved.data?.payload.replacesRefundId);
  const replacementRefund =
    expenseRefundCreate && priorRefundId
      ? state.children.find((item) => item.replacesRefundId === priorRefundId)
      : undefined;
  const replacementExpense = priorExpense.data
    ? findExpenseReplacement(priorExpense.data)
    : undefined;
  const conflictingCategory =
    definition.formKey === "finance.expense_category.restore"
      ? scalar(state.value.restoreConflictCategoryId)
      : "";
  const expenseSourceProblem = conflictingCategory
    ? "An active category already uses this name. Rename the active category before restoring this one."
    : (expenseRefundCreate ||
          expenseRefundVoid ||
          expenseVoid ||
          definition.formKey === "finance.expense.patch") &&
        state.value.voidedAt
      ? "This expense has been voided. Review the original or record a replacement."
      : expenseVoid && Number(state.value.activeRefundedAmount) > 0
        ? "Void the active refunds before voiding this expense."
        : expenseRefundVoid && selected?.voidedAt
          ? "This refund has already been voided."
          : replacementRefund || replacementExpense
            ? "A replacement has already been recorded."
            : expenseRefundCreate && Number(state.value.netAmount) <= 0
              ? "There is no remaining refundable balance."
              : undefined;
  const settlementFieldHints = depositSettlementFieldHints(definition.formKey, state.value);
  const initial: Record<string, unknown> = {};
  const rentAdjustment = definition.formKey === "finance.rent_adjustment.create";
  const voidRentAdjustment = definition.formKey === "finance.rent_adjustment.void";
  const bankReturn = definition.formKey === "finance.rent_receipt.return_nsf";
  const applyRentCredit = definition.formKey === "finance.rent_credit.apply";
  if (rentAdjustment) {
    initial.adjustmentKind = params.get("category") === "nsf_fee" ? "charge" : "credit";
    if (params.get("category") === "nsf_fee") initial.category = "nsf_fee";
    initial.effectiveOn = state.receivedToday;
  }
  if (bankReturn) initial.returnedOn = state.receivedToday;
  if (applyRentCredit) initial.appliedOn = state.receivedToday;
  const rentChangeSource = rentAdjustment
    ? selectedChild
    : voidRentAdjustment
      ? scalar(selected?.expectationId)
      : "";
  const rentChangeBack = rentChangeSource
    ? moneyRecordUrl("expectation", rentChangeSource)
    : bankReturn && selectedChild
      ? moneyRecordUrl("receipt", selectedChild)
      : undefined;

  if (definition.formKey === "finance.deposit_settlement.approve")
    initial.approvalFingerprint = selected?.approvalFingerprint;
  if (
    definition.formKey === "finance.deposit_deduction_source.add" &&
    ["inspection_observation", "inspection_comparison"].includes(params.get("sourceKind") ?? "")
  ) {
    initial.sourceKind = params.get("sourceKind");
    initial.sourceId = params.get("sourceId") || undefined;
  }
  Object.assign(initial, state.rentScheduleDefaults);
  const requestedTerm = params.get("leaseTermId");
  if (
    definition.formKey === "finance.rent_expectation.synchronize" &&
    state.choices.leaseTermId?.some(({ id }) => id === requestedTerm)
  ) {
    initial.leaseTermId = requestedTerm;
    const matchedTerm = (Array.isArray(state.value.terms) ? state.value.terms : [])
      .map(record)
      .find((item) => item.id === requestedTerm);
    if (matchedTerm && !initial.scheduleAnchorOn) {
      initial.scheduleAnchorOn = rentScheduleSuggestedAnchor(matchedTerm);
    }
  }
  if (linkingPrepaidReceipt && receiptChoices.length === 1) {
    initial.existingReceiptId = receiptChoices[0].id;
    initial.occurredOn = scalar(record(selected?.linkableReceipt).receivedOn) || undefined;
  }
  if (priorReport.error) return <p role="alert">{priorReport.error.message}</p>;
  if (priorReport.data)
    for (const key of [
      "leaseId",
      "ownerPartyId",
      "receivedOn",
      "paymentMethodKind",
      "paymentMethodLabel",
      "maskedReference",
      "otherPaymentMethodNote",
      "sourceNote",
    ])
      initial[key] = priorReport.data[key] ?? undefined;
  if (/patch|update/.test(definition.formKey))
    for (const key of Object.keys(definition.schema.properties ?? {})) {
      if (definition.formKey === "finance.expense.patch" && key !== "notes") continue;
      const value = record(selected ?? state.value)[key];
      if (value !== undefined && value !== null && !key.startsWith("expected"))
        initial[key] = value;
    }
  for (const key of [
    "leaseId",
    "propertyId",
    "spaceId",
    "replacesExpenseId",
    "replacesReceiptId",
    "replacesReportId",
    "replacesSettlementId",
  ])
    if (params.get(key)) initial[key] = params.get(key);
  if (definition.formKey === "finance.rent_receipt.create") {
    Object.assign(initial, state.receiptSuggestion);
    initial.leaseId = target;
    initial.currencyCode = "USD";
    initial.receivedOn = state.receivedToday;
    if (priorReceipt.data) {
      for (const key of [
        "receivedOn",
        "amountMinor",
        "paymentMethodKind",
        "paymentMethodLabel",
        "maskedReference",
        "otherPaymentMethodNote",
        "receivedByPartyId",
        "notes",
        "allocations",
      ])
        initial[key] = priorReceipt.data[key];
    }
    if (selected && !priorReceipt.data) {
      initial.amountMinor = selected.outstandingAmountMinor;
      initial.allocations = [
        { expectationId: selected.id, amountMinor: selected.outstandingAmountMinor },
      ];
    }
  }
  if (schedulingPrepaidCheck) {
    initial.receivedOn = state.receivedToday;
    if (selected && state.choices.expectationId.some((choice) => choice.id === selected.id))
      initial.expectationId = selected.id;
    if (state.choices.payerPartyId?.length === 1)
      initial.payerPartyId = state.choices.payerPartyId[0].id;
  }
  if (replacingPrepaidCheck && selected) {
    initial.expectationId = selected.expectationId;
    initial.payerPartyId = selected.payerPartyId;
    initial.receivedOn = state.receivedToday;
  }
  if (definition.formKey === "finance.expense.create")
    Object.assign(initial, {
      paidByKind: "local_operator",
      currencyCode: "USD",
    });
  if (definition.formKey === "finance.expense_refund.create")
    Object.assign(initial, { currencyCode: "USD", receivedOn: state.receivedToday });
  if (priorExpense.data) {
    for (const key of [
      "propertyId",
      "spaceId",
      "categoryId",
      "providerPartyId",
      "paidByKind",
      "paidByPartyId",
      "paidOn",
      "amount",
      "description",
      "reference",
      "notes",
    ])
      initial[key] = priorExpense.data[key];
    initial.payeeName = priorExpense.data.providerPartyId ? undefined : priorExpense.data.payeeName;
  }
  if (definition.formKey === "finance.expense_refund.create" && params.has("replacesRefundId")) {
    const prior = state.children.find((item) => item.id === params.get("replacesRefundId"));
    if (!prior?.voidedAt)
      return <p role="alert">Select a voided refund from this Expense for replacement.</p>;
    for (const key of ["amount", "receivedOn", "notes"]) initial[key] = prior[key];
    initial.currencyCode = "USD";
    initial.replacesRefundId = prior.id;
  }
  if (
    definition.formKey === "finance.deposit_receipt.create" ||
    definition.formKey === "finance.deposit_receipt.create_for_lease"
  ) {
    const agreedAmount = scalar(state.value.agreedAmount);
    const agreedMinor = /^\d+\.\d{2}$/.test(agreedAmount)
      ? BigInt(agreedAmount.replace(".", ""))
      : undefined;
    const collectedMinor = collectedDepositMinor(state.value) ?? 0n;
    const remainingToCollect =
      agreedMinor !== undefined && agreedMinor > collectedMinor ? agreedMinor - collectedMinor : 0n;
    const prefillAmount =
      !resume && !params.has("replacesReceiptId") && remainingToCollect > 0n
        ? cents(remainingToCollect)
        : undefined;
    const primaryTenantId =
      !resume && !params.has("replacesReceiptId")
        ? (state.depositLease?.lease.participants.find(
            (participant) => participant.participantRole === "primary_tenant",
          )?.tenantPartyId ?? state.depositLease?.lease.participants[0]?.tenantPartyId)
        : undefined;
    Object.assign(initial, {
      currencyCode: "USD",
      receivedByKind: "local_operator",
      ...(!params.has("replacesReceiptId") ? { receivedOn: state.receivedToday } : {}),
      ...(prefillAmount ? { amount: prefillAmount } : {}),
      ...(primaryTenantId ? { receivedFromPartyId: primaryTenantId } : {}),
    });
  }
  if (definition.formKey === "finance.deposit_refund.create") {
    initial.currencyCode = "USD";
    if (!params.has("replacesRefundId")) initial.paidOn = state.receivedToday;
  }
  if (definition.formKey === "finance.deposit_credit.create") {
    initial.kind = "interest";
    initial.description = "Security deposit interest";
    if (
      !resume &&
      typeof state.value.depositInterestRateBasisPoints === "number" &&
      state.value.depositInterestRateBasisPoints > 0
    ) {
      const heldMinor = heldDepositMinor(state.value);
      const principal =
        heldMinor !== undefined ? cents(heldMinor) : scalar(state.value.activeReceivedAmount);
      const activeReceiptDates = state.children
        .filter((item) => !item.voidedAt && typeof item.receivedOn === "string" && item.receivedOn)
        .map((item) => scalar(item.receivedOn))
        .sort();
      const startsOn =
        activeReceiptDates[0] ||
        scalar(state.value.occupancyStartsOn) ||
        scalar(state.value.contractStartsOn);
      const endsOn =
        scalar(state.value.actualMoveOutOn) ||
        scalar(state.value.contractEndsOn) ||
        state.receivedToday;
      initial.annualRateBasisPoints = state.value.depositInterestRateBasisPoints;
      if (principal && Number(principal) > 0) initial.calculatorPrincipal = principal;
      if (startsOn) initial.startsOn = startsOn;
      if (endsOn && (!startsOn || endsOn >= startsOn)) initial.endsOn = endsOn;
    }
  }
  if (
    (definition.formKey === "finance.deposit_settlement.create" ||
      definition.formKey === "finance.deposit_settlement.create_for_lease") &&
    !resume
  ) {
    initial.settlementDueOn = state.value.suggestedSettlementDueOn ?? undefined;
    initial.legalRuleReference = state.value.depositRuleReference ?? undefined;
  }
  if (leaseDepositAction && leaseId) {
    initial.leaseId = leaseId;
    const defaultTermId =
      state.depositLease?.lease.terms.at(-1)?.id ?? state.choices.leaseTermId?.at(-1)?.id;
    if (defaultTermId) initial.leaseTermId = defaultTermId;
  }
  if (definition.formKey === "finance.deposit_receipt.create" && params.has("replacesReceiptId")) {
    const prior = state.children.find((item) => item.id === params.get("replacesReceiptId"));
    if (!prior?.voidedAt)
      return <p role="alert">Select a voided receipt from this security deposit.</p>;
    for (const key of [
      "receivedOn",
      "amount",
      "receivedFromPartyId",
      "receivedByKind",
      "receivedByPartyId",
      "reference",
      "notes",
    ])
      initial[key] = prior[key];
  }
  if (definition.formKey === "finance.deposit_refund.create" && params.has("replacesRefundId")) {
    const prior = state.children.find((item) => item.id === params.get("replacesRefundId"));
    if (!prior?.voidedAt)
      return <p role="alert">Select a voided refund from this security deposit.</p>;
    for (const key of ["paidOn", "amount", "recipientPartyId", "reference", "notes"])
      initial[key] = prior[key];
    initial.replacesRefundId = prior.id;
  }
  if (definition.formKey === "file.upload")
    Object.assign(initial, {
      entityType: params.get("entityType"),
      entityId: params.get("entityId"),
      purpose: attachmentConcernId
        ? "supporting_document"
        : defaultUploadPurpose(uploadEntityType, params.get("purpose")),
    });
  if (state.ledgerRevision !== undefined) initial.expectedRentLedgerRevision = state.ledgerRevision;
  const verification = definition.formKey === "owner_rent_report.verify";
  const selectedMode =
    mode ??
    (saved.data
      ? saved.data.payload.existingReceiptId
        ? "existing"
        : "create"
      : params.get("receiptMode") === "existing"
        ? "existing"
        : undefined);
  if (verification && !saved.data) {
    if (selectedMode === "create") {
      Object.assign(initial, state.receiptSuggestion);
      initial.receiptIdempotencyKey = receiptKey;
      initial.allocations = [{}];
    }
  }
  const replacesSettlementId =
    definition.formKey === "finance.deposit_settlement.create"
      ? scalar(saved.data?.payload.replacesSettlementId ?? initial.replacesSettlementId)
      : "";
  const stateReturn =
    typeof record(location.state).returnTo === "string"
      ? String(record(location.state).returnTo)
      : "";
  const uploadLeaseId =
    definition.formKey === "file.upload"
      ? (leaseId ??
        (uploadEntityType === "lease"
          ? scalar(saved.data?.payload.entityId ?? params.get("entityId")) || undefined
          : undefined))
      : undefined;
  const parentTarget =
    rentChangeBack ??
    (replacesSettlementId
      ? moneyRecordUrl("settlement", replacesSettlementId)
      : attachmentConcernId
        ? `/maintenance?record=concern&id=${attachmentConcernId}`
        : attachmentIssueId
          ? `/maintenance?record=issue&id=${attachmentIssueId}`
          : definition.formKey === "file.upload" && uploadLeaseId
            ? `/leases/${uploadLeaseId}`
            : definition.formKey === "finance.rent_expectation.synchronize" &&
                stateReturn.startsWith("/leases/")
              ? stateReturn
              : definition.sourceKind === "lease"
                ? `/money?leaseId=${target}`
                : target
                  ? moneyRecordUrl(
                      definition.sourceKind === "expense"
                        ? "expense"
                        : definition.sourceKind === "owner_rent_report"
                          ? "report"
                          : definition.sourceKind === "security_deposit_account"
                            ? "deposit"
                            : "category",
                      target,
                    )
                  : "/money");
  const editor = verification
    ? {
        ...definition,
        schema: {
          ...definition.schema,
          properties: Object.fromEntries(
            Object.entries(definition.schema.properties ?? {}).filter(([key]) =>
              selectedMode === "create"
                ? key !== "existingReceiptId"
                : !["receiptIdempotencyKey", "allocations", "replacesReceiptId"].includes(key),
            ),
          ),
        },
      }
    : linkReceiptTitle
      ? { ...definition, title: linkReceiptTitle }
      : replacesSettlementId
        ? { ...definition, title: "Prepare replacement settlement" }
        : attachmentConcernId
          ? { ...definition, title: "Attach file to owner concern" }
          : definition;
  const tidy =
    !!attachmentConcernId ||
    !!attachmentIssueId ||
    [
      "finance.expense_category.create",
      "finance.expense_category.patch",
      "finance.rent_receipt.create",
    ].includes(definition.formKey);
  return (
    <div className={tidy ? "tidy-command money-edit-command" : undefined}>
      <ParentBackLink
        to={
          definition.formKey === "finance.expense_category.create"
            ? "/money?tab=categories"
            : parentTarget
        }
      >
        {definition.formKey === "finance.expense_category.create"
          ? "← Back to Expense categories"
          : definition.formKey === "finance.expense_category.patch"
            ? `← Back to ${scalar(state.value.displayName, "expense category")}`
            : undefined}
      </ParentBackLink>
      {!completed && (
        <>
          {expenseSourceProblem && (
            <p role="status">
              {expenseSourceProblem}{" "}
              {conflictingCategory && (
                <Link to={`/money?record=category&id=${conflictingCategory}`}>
                  View the active category
                </Link>
              )}
              {replacementExpense && (
                <Link to={`/money?record=expense&id=${scalar(replacementExpense.id)}`}>
                  View replacement expense
                </Link>
              )}
              {replacementRefund && (
                <Link
                  to={`/money?record=expense&id=${target}#expense-refund-${scalar(replacementRefund.id)}`}
                >
                  View replacement refund
                </Link>
              )}
            </p>
          )}
          {!expenseSourceProblem && (expenseVoid || expenseRefundVoid || priorExpense.data) && (
            <section className="selected-command-context" aria-label="Correction impact">
              <strong>
                {expenseRefundVoid ? "Refund reporting impact" : "Expense reporting impact"}
              </strong>
              <p>
                {expenseRefundVoid
                  ? `This removes ${formatUsd(scalar(selected?.amount))} from refunds received on ${formatDate(scalar(selected?.receivedOn))}.`
                  : expenseVoid
                    ? `This removes ${formatUsd(scalar(state.value.amount))} from expenses paid on ${formatDate(scalar(state.value.paidOn))}.`
                    : `The original payment dated ${formatDate(scalar(priorExpense.data?.paidOn))} stays in history. Reports use the replacement’s paid date.`}
              </p>
              {!expenseRefundVoid && (
                <p>
                  Review linked Maintenance work and supporting files after this correction. Their
                  associations stay on the original expense.
                </p>
              )}
            </section>
          )}
          {["finance.expense_category.archive", "finance.expense_category.restore"].includes(
            definition.formKey,
          ) && (
            <section className="selected-command-context" aria-label="Category impact">
              <strong>{scalar(state.value.displayName)}</strong>
              <p>
                {Number(state.value.expenseCount ?? 0)} linked expenses keep this category.
                {definition.formKey.endsWith(".archive")
                  ? " Archiving removes this category from the usual choices for new expenses."
                  : " Restoring makes this category available for new expenses."}
              </p>
            </section>
          )}
          {attachmentConcernId ? (
            <div className="selected-command-context">
              <strong>{attachmentConcern.data?.summary ?? "Owner concern"}</strong>
              {attachmentConcern.error && <p role="alert">Concern details are unavailable.</p>}
            </div>
          ) : attachmentIssueId ? (
            <div className="selected-command-context">
              <strong>{attachmentIssue.data?.summary ?? "Maintenance issue"}</strong>
              {attachmentIssue.error && <p role="alert">Issue details are unavailable.</p>}
            </div>
          ) : definition.formKey === "finance.expense_category.create" ||
            (definition.formKey === "finance.rent_receipt.create" &&
              includeLateFees) ? null : tidy ? (
            <div className="selected-command-context">
              {definition.formKey.startsWith("finance.expense_category.") ? (
                <strong>{scalar(state.value.displayName, "New expense category")}</strong>
              ) : (
                <>
                  <strong>Payment for recorded rent</strong>
                  <MoneyFacts
                    value={selected ?? {}}
                    fields={["periodStartsOn", "periodEndsOn", "outstandingAmountMinor"]}
                    labels={{
                      periodStartsOn: "Period starts",
                      periodEndsOn: "Period ends",
                      outstandingAmountMinor: "Still due",
                    }}
                  />
                </>
              )}
            </div>
          ) : (
            <>
              <MoneyFacts
                value={selected ?? state.value}
                fields={[
                  "status",
                  "amountMinor",
                  "outstandingAmountMinor",
                  "amount",
                  "receivedOn",
                  "refundDue",
                  "settlementStatus",
                  "voidedAt",
                ]}
              />
            </>
          )}
          {verification && (
            <>
              {!selectedMode && <h2>{definition.title}</h2>}
              {Number(state.value.evidenceCount) < 1 && (
                <p role="alert">
                  Attach evidence to verify this report.{" "}
                  <Link to={`/money?record=report&id=${scalar(state.value.id)}`}>
                    Open report to attach evidence
                  </Link>
                </p>
              )}
              <fieldset>
                <legend>Rent receipt</legend>
                <label>
                  <input
                    type="radio"
                    name="verificationMode"
                    checked={selectedMode === "existing"}
                    onChange={() => setMode("existing")}
                  />
                  Link an existing receipt
                </label>
                <label>
                  <input
                    type="radio"
                    name="verificationMode"
                    checked={selectedMode === "create"}
                    onChange={() => setMode("create")}
                  />
                  Create a new receipt
                </label>
              </fieldset>
              {selectedMode === "existing" && receiptChoices.length === 0 && (
                <p role="alert">
                  No eligible existing receipt matches this report. An existing receipt must be
                  active (not voided), in USD, for the same lease, date, amount, owner, payment
                  method, label, reference, and payment note — or choose &ldquo;Create a new
                  receipt&rdquo; instead.
                </p>
              )}
            </>
          )}
        </>
      )}
      {!completed &&
        definition.formKey === "finance.rent_receipt.create" &&
        !priorReceipt.data &&
        target && (
          <>
            <LeasePendingRecoveryBanner
              leaseId={target}
              onRecovered={(reconciled) => {
                if (
                  reconciled.formKey === "finance.combined_receipt.create" &&
                  reconciled.attemptKey
                )
                  showCombinedPayment({ attemptKey: reconciled.attemptKey });
                else onSaved();
              }}
            />
            <div className="receipt-late-fee-toggle" aria-label="Include assessed late fees">
              <label>
                <input
                  type="checkbox"
                  checked={includeLateFees}
                  onChange={(e) => setIncludeLateFees(e.target.checked)}
                />{" "}
                Include assessed late fees with this payment
              </label>
            </div>
          </>
        )}
      {!completed &&
        definition.formKey === "finance.rent_receipt.create" &&
        target &&
        !state.receiptPeriods?.items.some((period) => !period.voidedAt) && (
          <RentScheduleCheck leaseId={target} onChecked={() => void source.refetch()} />
        )}
      {combinedPayment ? (
        <SavedCombinedPayment result={combinedPayment} />
      ) : !completed &&
        definition.formKey === "finance.rent_receipt.create" &&
        !priorReceipt.data &&
        target &&
        includeLateFees ? (
        <CombinedReceiptForm
          leaseId={target}
          initialReceivedOn={enteredReceiptDate?.leaseId === target ? enteredReceiptDate.date : ""}
          initialExpectationId={selectedChild ?? ""}
          onCancel={() => setIncludeLateFees(false)}
          onCommitted={showCombinedPayment}
        />
      ) : (
        (!verification || selectedMode) && (
          <CommandLoader
            onSaved={onSaved}
            showParentLink={false}
            key={`${session}:${selectedMode}`}
            definition={editor}
            submitLabel={attachmentConcernId ? "Attach file" : undefined}
            sourceId={target}
            childId={selectedChild}
            revision={state.revision}
            initial={initial}
            choices={choices}
            renderFields={
              rentAdjustment || voidRentAdjustment || bankReturn || applyRentCredit
                ? (values, locked, onChange) => {
                    const properties = { ...editor.schema.properties };
                    if (rentAdjustment) delete properties.amountMinor;
                    if (applyRentCredit) delete properties.allocations;
                    return (
                      <>
                        {rentAdjustment && (
                          <Dollars
                            name="Amount (USD)"
                            value={values.amountMinor}
                            disabled={locked}
                            onChange={(amountMinor) => onChange({ ...values, amountMinor })}
                          />
                        )}
                        <Fields
                          schema={{ ...editor.schema, properties }}
                          value={values}
                          onChange={(next) => onChange(record(next))}
                          disabled={locked}
                          choices={choices}
                          showChangeControls={false}
                          fieldLabels={{
                            adjustmentKind: "Adjustment type",
                            effectiveOn: "Effective date",
                            returnedOn: "Bank return date",
                            appliedOn: "Apply on",
                            voidReason: "Void reason",
                            confirmed: bankReturn
                              ? "I confirm the bank returned this payment unpaid"
                              : "I confirm I want to void this adjustment",
                          }}
                        />
                        {applyRentCredit && (
                          <>
                            <RentCreditFields
                              values={values}
                              periods={creditPeriods}
                              locked={locked}
                              onChange={onChange}
                            />
                            {creditHasMore && (
                              <button
                                type="button"
                                disabled={locked || moreCreditPeriods.isFetchingNextPage}
                                onClick={() => void moreCreditPeriods.fetchNextPage()}
                              >
                                {moreCreditPeriods.isFetchNextPageError
                                  ? "Retry loading rent periods"
                                  : "Load more rent periods"}
                              </button>
                            )}
                          </>
                        )}
                      </>
                    );
                  }
                : [
                      "finance.deposit_deduction_source.add",
                      "finance.deposit_refund.create",
                      "finance.deposit_settlement.complete",
                    ].includes(definition.formKey) || settlementFieldHints
                  ? (values, locked, onChange) => {
                      if (definition.formKey === "finance.deposit_deduction_source.add")
                        return (
                          <DeductionSourceFields
                            account={state.value}
                            deduction={selected}
                            schema={editor.schema}
                            values={values}
                            locked={locked}
                            onChange={onChange}
                            onConfirm={setConfirmedSource}
                            confirmed={confirmedSource}
                          />
                        );
                      if (definition.formKey === "finance.deposit_refund.create")
                        return (
                          <DepositRefundFields
                            account={state.value}
                            settlement={selected}
                            children={state.children}
                            schema={editor.schema}
                            values={values}
                            disabled={locked}
                            onChange={onChange}
                          />
                        );
                      if (
                        definition.formKey === "finance.deposit_settlement.create" ||
                        definition.formKey === "finance.deposit_settlement.patch"
                      )
                        return (
                          <DepositSettlementFields
                            formKey={definition.formKey}
                            account={state.value}
                            schema={editor.schema}
                            values={values}
                            disabled={locked}
                            onChange={onChange}
                            fieldHints={settlementFieldHints}
                          />
                        );
                      if (
                        definition.formKey === "finance.deposit_credit.create" ||
                        definition.formKey === "finance.deposit_credit.update"
                      )
                        return (
                          <DepositCreditFields
                            suggestedRate={
                              typeof state.value.depositInterestRateBasisPoints === "number"
                                ? state.value.depositInterestRateBasisPoints
                                : undefined
                            }
                            schema={editor.schema}
                            values={values}
                            disabled={locked}
                            onChange={onChange}
                            fieldHints={settlementFieldHints}
                          />
                        );
                      const properties = { ...editor.schema.properties };
                      delete properties.approvalFingerprint;
                      if (
                        definition.formKey === "finance.deposit_settlement.complete" ||
                        (definition.formKey === "finance.deposit_settlement.approve" &&
                          selected &&
                          depositDraftTotals(selected).received !== 0n)
                      ) {
                        delete properties.zeroDollarClosureConfirmed;
                      }
                      if (
                        definition.formKey === "finance.deposit_settlement.approve" &&
                        selected &&
                        (depositDraftTotals(selected).tenantOwes ?? 0n) === 0n
                      ) {
                        delete properties.deficiencyAcknowledged;
                      }
                      return (
                        <Fields
                          schema={{ ...editor.schema, properties }}
                          value={values}
                          onChange={(next) => onChange(record(next))}
                          disabled={locked}
                          choices={choices}
                          showChangeControls={false}
                          fieldHints={settlementFieldHints}
                          fieldLabels={
                            definition.formKey === "finance.deposit_settlement.complete" &&
                            selected?.refundDue === "0.00"
                              ? { confirmed: "I confirm no refund is due" }
                              : definition.formKey === "finance.deposit_settlement.approve"
                                ? {
                                    zeroDollarClosureConfirmed:
                                      "I confirm no deposit receipts are recorded",
                                    deficiencyAcknowledged:
                                      "I acknowledge deductions exceed the held deposit and the tenant owes the remaining balance",
                                  }
                                : undefined
                          }
                        />
                      );
                    }
                  : definition.formKey === "finance.rent_receipt.create"
                    ? (values, locked, onChange) => (
                        <ReceiptFields
                          schema={definition.schema}
                          values={values}
                          locked={locked}
                          onChange={(next) => {
                            if (next.receivedOn !== values.receivedOn && target)
                              setEnteredReceiptDate({
                                leaseId: target,
                                date: scalar(next.receivedOn, ""),
                              });
                            onChange(next);
                          }}
                          choices={state.choices}
                          leaseId={target!}
                          periods={state.receiptPeriods!}
                          selected={
                            selected as components["schemas"]["ExpectationResponse"] | undefined
                          }
                          revision={state.revision}
                          duplicates={receiptDuplicates}
                          startWithAutomaticAllocation={!!selected && !resume && !replacement}
                        />
                      )
                    : schedulingPrepaidCheck || replacingPrepaidCheck
                      ? (values, locked, onChange) => (
                          <PrepaidCheckFields
                            schema={editor.schema}
                            values={values}
                            locked={locked}
                            onChange={onChange}
                            choices={choices}
                            schedule={
                              checkSchedule && expandedCheckPeriods
                                ? { ...checkSchedule, periods: expandedCheckPeriods }
                                : undefined
                            }
                            replacement={state.prepaidCheckReplacement}
                            priorCheckId={
                              schedulingPrepaidCheck
                                ? scalar(record(selected?.prepaidCheck).id)
                                : undefined
                            }
                            additionalPeriods={
                              hasMoreCheckPeriods
                                ? {
                                    busy: moreCheckPeriods.isFetching,
                                    error: moreCheckPeriods.isError,
                                    load: () => void moreCheckPeriods.fetchNextPage(),
                                  }
                                : undefined
                            }
                          />
                        )
                      : definition.formKey === "finance.expense.create"
                        ? (values, locked, onChange, openExpenseSetup) => (
                            <ExpenseCreateFields
                              values={values}
                              disabled={locked}
                              onChange={onChange}
                              choices={state.choices}
                              openSetup={openExpenseSetup}
                            />
                          )
                        : definition.formKey === "finance.expense.patch"
                          ? (values, locked, onChange) => (
                              <ExpensePatchFields
                                values={values}
                                currentCategory={
                                  state.choices.categoryId?.find(
                                    (choice) => choice.id === state.value.categoryId,
                                  )?.label ?? "the current category"
                                }
                                categories={(state.choices.categoryId ?? []).filter(
                                  (choice) =>
                                    !choice.historical && choice.id !== state.value.categoryId,
                                )}
                                disabled={locked}
                                onChange={onChange}
                              />
                            )
                          : definition.formKey === "finance.expense_refund.create"
                            ? (values, locked, onChange) => (
                                <ExpenseRefundFields
                                  values={values}
                                  expense={state.value}
                                  refunds={state.children}
                                  propertyToday={state.receivedToday}
                                  replacingRefund={
                                    params.has("replacesRefundId")
                                      ? state.children.find(
                                          (item) => item.id === params.get("replacesRefundId"),
                                        )
                                      : undefined
                                  }
                                  disabled={locked}
                                  onChange={onChange}
                                />
                              )
                            : definition.formKey === "finance.expense_category.create" ||
                                definition.formKey === "finance.expense_category.patch"
                              ? (values, locked, onChange) => (
                                  <ExpenseCategoryFields
                                    values={values}
                                    creating={
                                      definition.formKey === "finance.expense_category.create"
                                    }
                                    disabled={locked}
                                    onChange={onChange}
                                  />
                                )
                              : definition.formKey === "finance.deposit_receipt.create" ||
                                  definition.formKey === "finance.deposit_receipt.create_for_lease"
                                ? (values, locked, onChange) => (
                                    <DepositReceiptFields
                                      account={state.value}
                                      children={state.children}
                                      values={values}
                                      disabled={locked}
                                      onChange={onChange}
                                    />
                                  )
                                : definition.formKey ===
                                    "finance.deposit_settlement.create_for_lease"
                                  ? (values, locked, onChange) => (
                                      <DepositSettlementFields
                                        formKey={definition.formKey}
                                        account={state.value}
                                        schema={editor.schema}
                                        values={values}
                                        disabled={locked}
                                        onChange={onChange}
                                        fieldHints={settlementFieldHints}
                                      />
                                    )
                                  : definition.formKey === "finance.deposit_account.create" &&
                                      leaseId &&
                                      state.depositLease
                                    ? (values, locked, onChange) => {
                                        const { lease, propertyId, propertyName } =
                                          state.depositLease!;
                                        const selectedTerm =
                                          lease.terms.find(
                                            (term) => term.id === values.leaseTermId,
                                          ) ?? lease.terms.at(-1);
                                        const lastDay = leaseLastCoveredOn(lease.contractEndsOn);
                                        return (
                                          <div className="tidy-form-sections">
                                            <section
                                              className="tidy-form-section"
                                              aria-label="Security deposit summary"
                                            >
                                              <dl className="ui-facts">
                                                {propertyName && (
                                                  <div>
                                                    <dt>Property</dt>
                                                    <dd>
                                                      {propertyId ? (
                                                        <Link
                                                          to={`/properties/${propertyId}/overview`}
                                                        >
                                                          {propertyName}
                                                        </Link>
                                                      ) : (
                                                        propertyName
                                                      )}
                                                    </dd>
                                                  </div>
                                                )}
                                                <div>
                                                  <dt>Lease</dt>
                                                  <dd>
                                                    <Link to={`/leases/${lease.id}`}>
                                                      {formatDate(lease.contractStartsOn)} –{" "}
                                                      {lastDay
                                                        ? formatDate(lastDay)
                                                        : "Month-to-month"}
                                                    </Link>{" "}
                                                    <span className="record-pill">
                                                      {leaseStatusLabel(lease.status)}
                                                    </span>
                                                  </dd>
                                                </div>
                                                {selectedTerm && (
                                                  <div>
                                                    <dt>Agreed security deposit</dt>
                                                    <dd>
                                                      <strong>
                                                        {formatUsd(
                                                          cents(
                                                            selectedTerm.agreedSecurityDepositMinor,
                                                          ),
                                                        )}
                                                      </strong>
                                                    </dd>
                                                  </div>
                                                )}
                                              </dl>
                                              {selectedTerm?.agreedSecurityDepositMinor === 0 && (
                                                <p>
                                                  The selected term has no agreed deposit. An
                                                  account is optional unless you need to record
                                                  deposit activity.
                                                </p>
                                              )}
                                              {lease.terms.length > 1 && (
                                                <div className="workflow-field">
                                                  <label>
                                                    Lease term (required)
                                                    <select
                                                      disabled={locked}
                                                      required
                                                      value={scalar(values.leaseTermId)}
                                                      onChange={(event) =>
                                                        onChange({
                                                          ...values,
                                                          leaseTermId: event.target.value,
                                                        })
                                                      }
                                                    >
                                                      {lease.terms.map((term) => (
                                                        <option key={term.id} value={term.id}>
                                                          {formatDate(term.effectiveOn)} ·{" "}
                                                          {formatUsd(
                                                            cents(term.agreedSecurityDepositMinor),
                                                          )}{" "}
                                                          deposit · {label(term.paymentFrequency)}
                                                        </option>
                                                      ))}
                                                    </select>
                                                  </label>
                                                </div>
                                              )}
                                            </section>
                                          </div>
                                        );
                                      }
                                    : depositingPrepaidCheck
                                      ? (values, locked, onChange) => (
                                          <Fields
                                            schema={{
                                              ...editor.schema,
                                              required: [
                                                ...(editor.schema.required ?? []),
                                                "occurredOn",
                                                ...(linkingPrepaidReceipt
                                                  ? ["existingReceiptId"]
                                                  : []),
                                              ],
                                              properties: linkingPrepaidReceipt
                                                ? {
                                                    existingReceiptId:
                                                      editor.schema.properties!.existingReceiptId,
                                                    occurredOn:
                                                      editor.schema.properties!.occurredOn,
                                                  }
                                                : {
                                                    occurredOn:
                                                      editor.schema.properties!.occurredOn,
                                                    ...(receiptChoices.length > 0 && {
                                                      existingReceiptId:
                                                        editor.schema.properties!.existingReceiptId,
                                                    }),
                                                  },
                                            }}
                                            value={values}
                                            onChange={(next) => onChange(record(next))}
                                            choices={state.choices}
                                            disabled={locked}
                                            fieldLabels={{
                                              ...(linkingPrepaidReceipt && {
                                                existingReceiptId: "Receipt",
                                              }),
                                              occurredOn: "Deposit date",
                                            }}
                                            renderField={({ key, value }) =>
                                              linkingPrepaidReceipt &&
                                              key === "existingReceiptId" &&
                                              receiptChoices.length === 1 &&
                                              value === receiptChoices[0].id ? (
                                                <dl className="ui-facts">
                                                  <div>
                                                    <dt>Receipt</dt>
                                                    <dd>
                                                      {receiptChoices[0].label}
                                                      {" · "}
                                                      {scalar(
                                                        record(selected?.linkableReceipt)
                                                          .maskedReference,
                                                        "No masked reference recorded",
                                                      )}
                                                      {" · "}
                                                      <Link
                                                        to={`/money?record=receipt&id=${receiptChoices[0].id}`}
                                                        target="_blank"
                                                        rel="noreferrer"
                                                      >
                                                        View recorded receipt (opens in a new tab)
                                                      </Link>
                                                    </dd>
                                                  </div>
                                                </dl>
                                              ) : undefined
                                            }
                                          />
                                        )
                                      : voidingPrepaidCheck || returningPrepaidCheck
                                        ? (values, locked, onChange) => (
                                            <Fields
                                              schema={{
                                                ...editor.schema,
                                                properties: {
                                                  ...(returningPrepaidCheck && {
                                                    returnedOn:
                                                      editor.schema.properties!.returnedOn,
                                                  }),
                                                  reason: editor.schema.properties!.reason,
                                                },
                                              }}
                                              value={values}
                                              onChange={(next) => onChange(record(next))}
                                              choices={state.choices}
                                              disabled={locked}
                                              showChangeControls={false}
                                            />
                                          )
                                        : definition.formKey ===
                                              "finance.rent_expectation.timeliness_review" ||
                                            definition.formKey === "finance.rent_receipt.void" ||
                                            definition.formKey === "finance.rent_expectation.void"
                                          ? (values, locked, onChange) => (
                                              <div className="tidy-form-sections">
                                                <section
                                                  className="tidy-form-section"
                                                  aria-label="Rent action details"
                                                >
                                                  {definition.formKey ===
                                                    "finance.rent_expectation.void" && (
                                                    <div className="space-archive-notice">
                                                      <p>
                                                        Voiding marks this rent charge as inactive
                                                        while keeping it in history. Any active
                                                        payments applied to it must be voided first.
                                                      </p>
                                                    </div>
                                                  )}
                                                  <Fields
                                                    schema={editor.schema}
                                                    value={values}
                                                    onChange={(next) => onChange(record(next))}
                                                    disabled={locked}
                                                    showChangeControls={false}
                                                    fieldLabels={{
                                                      confirmed:
                                                        definition.formKey ===
                                                        "finance.rent_receipt.void"
                                                          ? "I confirm I want to void this payment"
                                                          : definition.formKey ===
                                                              "finance.rent_expectation.void"
                                                            ? "I confirm I want to void this rent expectation"
                                                            : "I confirm this payment timing review",
                                                    }}
                                                  />
                                                </section>
                                              </div>
                                            )
                                          : definition.formKey ===
                                              "finance.rent_expectation.synchronize"
                                            ? (values, locked, onChange) => {
                                                const terms = (
                                                  Array.isArray(state.value.terms)
                                                    ? state.value.terms
                                                    : []
                                                ).map(record);
                                                const selectedTerm = terms.find(
                                                  (item) => item.id === values.leaseTermId,
                                                );
                                                const suggestedAnchor =
                                                  selectedTerm &&
                                                  rentScheduleSuggestedAnchor(selectedTerm);
                                                return (
                                                  <div className="tidy-form-sections">
                                                    <section
                                                      className="tidy-form-section"
                                                      aria-label="Rent schedule parameters"
                                                    >
                                                      <div className="space-archive-notice">
                                                        <p>
                                                          <strong>Preview through:</strong> How far
                                                          ahead to generate rent periods (for
                                                          example, the end of the lease term or
                                                          year).
                                                        </p>
                                                        <p>
                                                          <strong>
                                                            Start tracking on (optional):
                                                          </strong>{" "}
                                                          Leave blank to track from the start of the
                                                          lease term. For an existing lease where
                                                          earlier months were already handled
                                                          outside the app, enter the first day of
                                                          the rent period you want to start
                                                          recording.
                                                        </p>
                                                      </div>
                                                      <Fields
                                                        schema={editor.schema}
                                                        value={values}
                                                        onChange={(next) => {
                                                          const nextValues = record(next);
                                                          if (
                                                            nextValues.leaseTermId !==
                                                            values.leaseTermId
                                                          ) {
                                                            const nextTerm = terms.find(
                                                              (item) =>
                                                                item.id === nextValues.leaseTermId,
                                                            );
                                                            const nextSuggestion =
                                                              nextTerm &&
                                                              rentScheduleSuggestedAnchor(nextTerm);
                                                            if (
                                                              nextSuggestion &&
                                                              (!nextValues.scheduleAnchorOn ||
                                                                nextValues.scheduleAnchorOn ===
                                                                  suggestedAnchor)
                                                            ) {
                                                              nextValues.scheduleAnchorOn =
                                                                nextSuggestion;
                                                            }
                                                          }
                                                          setConfirmedSchedule(undefined);
                                                          onChange({
                                                            ...nextValues,
                                                            scheduleReviewFingerprint: undefined,
                                                          });
                                                        }}
                                                        choices={state.choices}
                                                        disabled={locked}
                                                        showChangeControls={false}
                                                        fieldLabels={{
                                                          leaseTermId: "Rent terms",
                                                          throughOn: "Preview through",
                                                          trackingStartsOn: "Start tracking on",
                                                        }}
                                                        renderField={({
                                                          key,
                                                          value: fieldValue,
                                                          required,
                                                          onChange: onFieldChange,
                                                        }) => {
                                                          if (key === "scheduleReviewFingerprint")
                                                            return null;
                                                          if (
                                                            key === "scheduleAnchorOn" &&
                                                            suggestedAnchor
                                                          ) {
                                                            const currentValue =
                                                              typeof fieldValue === "string"
                                                                ? fieldValue
                                                                : "";
                                                            const matchesSuggestion =
                                                              currentValue === suggestedAnchor;
                                                            return (
                                                              <div
                                                                key={key}
                                                                className="field-block"
                                                              >
                                                                <label>
                                                                  Billing cycle start date
                                                                  <input
                                                                    type="date"
                                                                    value={currentValue}
                                                                    required={required}
                                                                    disabled={locked}
                                                                    onChange={(event) =>
                                                                      onFieldChange(
                                                                        event.target.value ||
                                                                          undefined,
                                                                      )
                                                                    }
                                                                  />
                                                                </label>
                                                                {matchesSuggestion ? (
                                                                  <p className="field-hint">
                                                                    Suggested billing cycle start:{" "}
                                                                    {formatDate(suggestedAnchor)}{" "}
                                                                    (first full cycle on or after
                                                                    rent start; any earlier partial
                                                                    period is prorated
                                                                    automatically).
                                                                  </p>
                                                                ) : (
                                                                  <p className="field-hint">
                                                                    Suggested billing cycle start:{" "}
                                                                    {formatDate(suggestedAnchor)}{" "}
                                                                    <button
                                                                      type="button"
                                                                      className="button-link"
                                                                      disabled={locked}
                                                                      onClick={() =>
                                                                        onFieldChange(
                                                                          suggestedAnchor,
                                                                        )
                                                                      }
                                                                    >
                                                                      Use suggested date
                                                                    </button>
                                                                  </p>
                                                                )}
                                                              </div>
                                                            );
                                                          }
                                                          return undefined;
                                                        }}
                                                      />
                                                    </section>
                                                  </div>
                                                );
                                              }
                                            : definition.formKey === "owner_rent_report.create" ||
                                                definition.formKey === "owner_rent_report.patch"
                                              ? (values, locked, onChange) => (
                                                  <OwnerRentReportFields
                                                    values={values}
                                                    creating={
                                                      definition.formKey ===
                                                      "owner_rent_report.create"
                                                    }
                                                    disabled={locked}
                                                    onChange={onChange}
                                                  />
                                                )
                                              : definition.formKey === "owner_rent_report.verify" &&
                                                  selectedMode
                                                ? (values, locked, onChange) => (
                                                    <OwnerRentReportVerifyFields
                                                      values={values}
                                                      mode={selectedMode}
                                                      choices={state.choices}
                                                      disabled={locked}
                                                      onChange={onChange}
                                                    />
                                                  )
                                                : definition.formKey.startsWith(
                                                      "owner_rent_report.",
                                                    )
                                                  ? (values, locked, onChange) => (
                                                      <div className="tidy-form-sections">
                                                        <section
                                                          className="tidy-form-section"
                                                          aria-label="Owner rent report details"
                                                        >
                                                          <Fields
                                                            schema={editor.schema}
                                                            value={values}
                                                            onChange={(next) =>
                                                              onChange(record(next))
                                                            }
                                                            choices={state.choices}
                                                            disabled={locked}
                                                            showChangeControls={false}
                                                          />
                                                        </section>
                                                      </div>
                                                    )
                                                  : undefined
            }
            choicesForValues={(values) => ({
              ...choices,
              categoryId: (state.choices.categoryId ?? []).filter(
                (choice) =>
                  !choice.historical ||
                  (values.historicalEntryConfirmed === true &&
                    !!scalar(values.historicalEntryReason, "").trim()),
              ),
            })}
            submitBlockedReason={
              expenseSourceProblem
                ? () => expenseSourceProblem
                : expenseRefundCreate
                  ? (values) =>
                      expenseRefundDateProblem(
                        scalar(values.receivedOn),
                        scalar(state.value.paidOn),
                        state.receivedToday,
                      ) ??
                      expenseRefundAmountProblem(
                        scalar(values.amount),
                        scalar(state.value.netAmount),
                      ) ??
                      (expenseRefundMatches(values, state.children).length > 0 &&
                      values.duplicateConfirmed !== true
                        ? "Review the matching refunds and confirm this is a separate refund."
                        : undefined)
                  : schedulingPrepaidCheck
                    ? (values) => schedulePrepaidCheckProblem(values, choices, state.receivedToday)
                    : replacingPrepaidCheck
                      ? (values) =>
                          state.prepaidCheckReplacement?.problem ??
                          replacePrepaidCheckProblem(values, state.receivedToday)
                      : voidingPrepaidCheck
                        ? voidPrepaidCheckProblem
                        : returningPrepaidCheck
                          ? (values) =>
                              returnPrepaidCheckProblem(values, selected, state.receivedToday)
                          : linkingPrepaidReceipt
                            ? (values) =>
                                linkPrepaidReceiptProblem(
                                  values,
                                  receiptChoices,
                                  scalar(record(selected?.linkableReceipt).receivedOn),
                                )
                            : depositingPrepaidCheck
                              ? (values) =>
                                  depositPrepaidCheckProblem(values, selected, state.receivedToday)
                              : definition.formKey === "finance.deposit_settlement.approve"
                                ? (values) =>
                                    selected && selected.status !== "draft"
                                      ? "This settlement is no longer awaiting approval."
                                      : deductionsBlockApproval(selected)
                                        ? "Resolve the issues listed under Before approval."
                                        : values.confirmed !== true
                                          ? "Confirm that you reviewed the proposal."
                                          : selected &&
                                              depositDraftTotals(selected).received === 0n &&
                                              values.zeroDollarClosureConfirmed !== true
                                            ? "Confirm that no deposit receipts are recorded."
                                            : selected &&
                                                (depositDraftTotals(selected).tenantOwes ?? 0n) >
                                                  0n &&
                                                values.deficiencyAcknowledged !== true
                                              ? "Acknowledge the tenant deficiency balance before approving."
                                              : undefined
                                : definition.formKey === "finance.deposit_settlement.complete"
                                  ? (values) =>
                                      depositCompletionProblem(selected) ??
                                      (values.confirmed === true
                                        ? undefined
                                        : "Confirm that you are ready to close the settlement.")
                                  : (values) =>
                                      depositPaymentProblem(
                                        definition.formKey,
                                        values,
                                        state.value,
                                        selected,
                                        state.receivedToday,
                                      )
            }
            canSubmit={(values) =>
              verification
                ? !ownerVerificationProblem(
                    values,
                    state.value,
                    selectedMode,
                    receiptChoices.map((item) => item.id),
                  )
                : definition.formKey === "finance.rent_expectation.synchronize"
                  ? confirmedSchedule === scheduleKey(values)
                  : definition.formKey === "finance.rent_receipt.create"
                    ? true
                    : definition.formKey === "finance.deposit_credit.create" ||
                        definition.formKey === "finance.deposit_credit.update"
                      ? creditReady(values)
                      : definition.formKey === "finance.deposit_deduction_source.add"
                        ? confirmedSource === sourceReviewKey(values)
                        : depositDuplicates(definition.formKey, values, state.children).length > 0
                          ? values.duplicateConfirmed === true
                          : true
            }
            renderContext={(values, locked, onChange) =>
              definition.formKey.startsWith("owner_rent_report.") ? (
                <OwnerReportContext
                  values={values}
                  report={state.value}
                  locked={locked}
                  onChange={onChange}
                  mode={verification ? selectedMode : undefined}
                  editableOwner={["owner_rent_report.create", "owner_rent_report.patch"].includes(
                    definition.formKey,
                  )}
                />
              ) : definition.formKey === "finance.rent_expectation.synchronize" ? (
                <RentScheduleContext
                  key={scheduleKey(values)}
                  leaseId={target!}
                  lease={state.value}
                  values={values}
                  locked={locked}
                  onChange={(next) => {
                    setConfirmedSchedule(undefined);
                    onChange(next);
                  }}
                  onConfirm={setConfirmedSchedule}
                />
              ) : definition.formKey === "finance.rent_receipt.create" ? (
                <ReceiptRemainingNote values={values} />
              ) : applyRentCredit && creditSummary ? (
                <RentCreditPreview
                  leaseId={target!}
                  summary={creditSummary}
                  values={values}
                  periods={creditPeriods}
                  partial={creditHasMore}
                />
              ) : bankReturn ? (
                <RentReceiptVoidImpact receipt={selected} bankReturn />
              ) : rentAdjustment ? (
                <p>
                  Still due: {formatUsd(cents(Number(selected?.outstandingAmountMinor ?? 0)))}.
                  {typeof values.amountMinor === "number" && (
                    <>
                      {" "}
                      After adjustment:{" "}
                      {formatUsd(
                        cents(
                          Math.max(
                            0,
                            Number(selected?.outstandingAmountMinor ?? 0) +
                              (values.adjustmentKind === "credit" ? -1 : 1) * values.amountMinor,
                          ),
                        ),
                      )}
                      .
                    </>
                  )}
                </p>
              ) : definition.formKey === "finance.rent_receipt.void" ? (
                <RentReceiptVoidImpact receipt={selected} />
              ) : definition.formKey === "finance.rent_expectation.void" ? (
                <>
                  <p>
                    Voiding removes this charge from rent due and keeps the original in history.
                  </p>
                  {selectedChild && (
                    <p>
                      Active late fees can block a rent void.{" "}
                      <Link
                        to={`/money?record=expectation&id=${selectedChild}#rent-period-late-fees`}
                      >
                        Review late fees for this period
                      </Link>
                    </p>
                  )}
                </>
              ) : definition.formKey === "finance.rent_expectation.timeliness_review" ? (
                <p>This review records payment timing and leaves the amount due as recorded.</p>
              ) : definition.formKey.startsWith("finance.prepaid_check.") &&
                definition.formKey !== "finance.prepaid_check.create" ? (
                <>
                  <CheckContext
                    check={selected}
                    lease={state.value}
                    showDepositEligibility={depositingPrepaidCheck || returningPrepaidCheck}
                  />
                  {returningPrepaidCheck && (
                    <p>
                      Returning the check reverses its linked payment and reopens{" "}
                      {formatUsd(cents(scalar(selected?.amountMinor)))} for this rent period.
                    </p>
                  )}
                  {voidingPrepaidCheck && (
                    <p>
                      Voiding clears the scheduled check. It does not change recorded rent payments.
                    </p>
                  )}
                  {(depositingPrepaidCheck ||
                    replacingPrepaidCheck ||
                    returningPrepaidCheck ||
                    voidingPrepaidCheck) && (
                    <Fields
                      schema={{
                        ...editor.schema,
                        properties: { confirmed: editor.schema.properties!.confirmed },
                      }}
                      value={values}
                      onChange={(next) => onChange(record(next))}
                      disabled={locked}
                      fieldLabels={{
                        confirmed: replacingPrepaidCheck
                          ? "I confirm this check replaces the original prepaid check"
                          : returningPrepaidCheck
                            ? "I confirm the bank returned this prepaid check"
                            : voidingPrepaidCheck
                              ? "I confirm this prepaid check was never deposited"
                              : linkingPrepaidReceipt
                                ? "I confirm this receipt is for this prepaid check"
                                : "I confirm I deposited this prepaid check",
                      }}
                    />
                  )}
                </>
              ) : definition.formKey.startsWith("finance.deposit_") ? (
                <DepositContext
                  formKey={definition.formKey}
                  account={state.value}
                  selected={selected}
                  children={state.children}
                  values={values}
                  locked={locked}
                  onChange={onChange}
                />
              ) : null
            }
            reviewSource={
              target
                ? async (values) => {
                    const selectedCreditPeriods =
                      applyRentCredit && Array.isArray(values?.allocations)
                        ? values.allocations
                            .map((row) => scalar(record(row).expectationId))
                            .filter(Boolean)
                        : [];
                    const current = await commandSource(
                      definition,
                      target,
                      selectedChild,
                      leaseId,
                      undefined,
                      selectedCreditPeriods,
                    );
                    if (rentAdjustment || voidRentAdjustment || bankReturn || applyRentCredit) {
                      return {
                        revision: current.revision,
                        value: current.children[0] ?? {
                          availableCreditMinor: current.rentCredit?.availableMinor,
                        },
                        accept: () => scope.client.setQueryData(sourceKey, current),
                      };
                    }
                    if (definition.formKey === "finance.deposit_settlement.approve") {
                      const latest = current.children.find((item) => item.id === selectedChild);
                      return {
                        revision: current.revision,
                        value: latest,
                        approvalChanges: approvalChanges(selected, latest),
                        accept: () => scope.client.setQueryData(sourceKey, current),
                      };
                    }
                    if (
                      definition.sourceKind === "expense" ||
                      definition.sourceKind === "expense_category"
                    )
                      return {
                        revision: current.revision,
                        value: current.value,
                        accept: () => scope.client.setQueryData(sourceKey, current),
                      };
                    const settlement = current.children.find(
                      (item) => item.id === current.value.settlementId,
                    );
                    const remainingRefund = settlement
                      ? depositSettlementState(settlement).remaining
                      : undefined;
                    return {
                      revision: current.revision,
                      value: definition.formKey.startsWith("finance.deposit_")
                        ? {
                            ...current.value,
                            settlementDueOn: settlement?.settlementDueOn,
                            approvedRefund: settlement?.refundDue,
                            remainingRefund:
                              remainingRefund !== undefined ? cents(remainingRefund) : undefined,
                          }
                        : current.value,
                      relatedRevisions:
                        current.ledgerRevision === undefined
                          ? undefined
                          : { expectedRentLedgerRevision: current.ledgerRevision },
                    };
                  }
                : undefined
            }
            checkSource={async (values) => {
              if (
                definition.formKey === "finance.expense.create" &&
                values.propertyId &&
                values.paidOn
              ) {
                const property = readResult(
                  await api.GET("/api/properties/{property_id}", {
                    params: { path: { property_id: scalar(values.propertyId) } },
                  }),
                );
                const paidOn = scalar(values.paidOn);
                if (paidOn > property.effectiveLocalDate)
                  throw new Error("Paid date cannot be in the future for this property.");
                if (
                  values.paidByKind === "party" &&
                  !expensePayers(property, paidOn).some(
                    (payer) => payer.id === values.paidByPartyId,
                  )
                )
                  throw new Error("Choose an owner who was eligible on the paid date.");
              }

              if (rentAdjustment || applyRentCredit || bankReturn) {
                const problem = rentChangeProblem({
                  values,
                  today: state.receivedToday,
                  adjustment: rentAdjustment,
                  bankReturn,
                  selected,
                  credit: creditSummary,
                  periods: creditPeriods,
                });
                if (problem) throw new Error(problem);
              }
              if (verification) {
                const problem = ownerVerificationProblem(
                  values,
                  state.value,
                  selectedMode,
                  receiptChoices.map((item) => item.id),
                );
                if (problem) throw new Error(problem);
              }
              if (definition.formKey === "finance.rent_receipt.create") {
                const problem =
                  receiptProblem(values) ?? paymentMethodProblem(values, definition.schema);
                if (problem) throw new Error(problem);
              }
              if (
                definition.formKey === "finance.deposit_deduction_source.add" &&
                confirmedSource !== sourceReviewKey(values)
              )
                throw new Error(
                  "Preview and confirm the selected deduction source before attaching it.",
                );
              if (
                (definition.formKey === "finance.deposit_credit.create" ||
                  definition.formKey === "finance.deposit_credit.update") &&
                !creditReady(values)
              )
                throw new Error(
                  "Review the current interest inputs and applied credit; confirm any override reason before saving.",
                );
              if (
                depositDuplicates(definition.formKey, values, state.children).length &&
                values.duplicateConfirmed !== true
              )
                throw new Error(
                  "Review the possible duplicate deposit payment and explicitly confirm a separate payment.",
                );
              if (
                definition.formKey === "finance.rent_expectation.synchronize" &&
                confirmedSchedule !== scheduleKey(values)
              )
                throw new Error(
                  "Preview and confirm the current rent schedule before synchronizing.",
                );
              if (
                definition.formKey === "finance.rent_receipt.create" &&
                (receiptBalance(values).remaining === undefined ||
                  receiptBalance(values).remaining! < 0n ||
                  (values.allowUnappliedCredit !== true && receiptBalance(values).remaining !== 0n))
              )
                throw new Error(
                  "Receipt and allocated totals must match (or keep the remainder as tenant credit) before recording money.",
                );
              if (verification) {
                if (!selectedMode) throw new Error("Choose a receipt verification mode.");
                if (selectedMode === "existing" && !values.existingReceiptId)
                  throw new Error("Select an existing receipt to link.");
                if (selectedMode === "create" && !values.receiptIdempotencyKey)
                  throw new Error("Choose exactly one receipt verification mode.");
              }
              if (definition.formKey === "finance.rent_receipt.create" && values.leaseId !== target)
                throw new Error("The payment must use the displayed Lease ledger.");
              if (
                definition.formKey === "finance.rent_receipt.create" &&
                target &&
                values.duplicateConfirmed !== true
              ) {
                const collected: RentReceipt[] = [];
                let cursor: string | undefined;
                const receivedOn = scalar(values.receivedOn);
                const recipientId = values.receivedByPartyId
                  ? scalar(values.receivedByPartyId)
                  : null;
                do {
                  const existing = readResult(
                    await api.GET("/api/rent-receipts", {
                      params: {
                        query: {
                          leaseId: target,
                          receivedFrom: receivedOn,
                          receivedTo: receivedOn,
                          amountMinor: Number(values.amountMinor),
                          receivedByPartyId: recipientId ?? undefined,
                          cursor,
                          pageSize: 20,
                        },
                      },
                    }),
                  );
                  collected.push(
                    ...existing.items.filter(
                      (receipt) => (receipt.receivedByPartyId ?? null) === recipientId,
                    ),
                  );
                  cursor = existing.nextCursor ?? undefined;
                } while (cursor && !collected.length);
                setReceiptDuplicates(collected);
                if (collected.length) {
                  throw new Error(
                    "A rent payment for this date and amount already exists. Review and confirm below only if this is a separate payment.",
                  );
                }
              }
              if (definition.formKey === "file.upload" && (!values.entityType || !values.entityId))
                throw new Error("Select a record's evidence action first.");
              return Promise.resolve();
            }}
            returnTo={parentTarget}
          />
        )
      )}
    </div>
  );
}
