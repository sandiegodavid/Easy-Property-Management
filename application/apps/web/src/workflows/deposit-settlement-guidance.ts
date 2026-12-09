import { heldDepositMinor } from "./deposit-settlement-state";

const timingHints = {
  settlementDueOn: "Use the deadline you have determined for this deposit return.",
  legalRuleReference:
    "Record the lease clause, rule, or other source you used to determine the deadline.",
  deadlineOverrideConfirmed:
    "Use this only when the deadline you entered is before the recorded move-out date.",
  deadlineOverrideReason: "Explain why you are using an earlier deadline.",
};
const deductionHints = {
  amount: "Enter the amount you are keeping from the deposit in dollars.",
  description: "Give this charge a short name that will make sense on the deposit statement.",
  rationale:
    "Explain why the charge applies. After saving, attach a file or link a supporting record.",
};
const creditHints = {
  kind: "Choose Interest for deposit interest. Other adds a separate credit to the refund.",
  amount: "Enter the amount to add to the refund in dollars.",
};

const settlementCreateHints = {
  ...timingHints,
  eligibilityOverrideConfirmed:
    "Use this only if the lease is still active or move-out has not been recorded.",
  eligibilityOverrideReason: "Explain why you are preparing the settlement now.",
};

const formHints: Partial<Record<string, Record<string, string>>> = {
  "finance.deposit_settlement.create": settlementCreateHints,
  "finance.deposit_settlement.create_for_lease": settlementCreateHints,
  "finance.deposit_settlement.patch": timingHints,
  "finance.deposit_settlement.approve": {
    confirmed: "Check the receipts, deductions, credits, and proposed refund before confirming.",
  },
  "finance.deposit_settlement.void": {
    reason: "Explain what needs correcting. Any refunds already recorded will still count.",
  },
  "finance.deposit_deduction.create": deductionHints,
  "finance.deposit_deduction.update": deductionHints,
  "finance.deposit_credit.create": creditHints,
  "finance.deposit_credit.update": creditHints,
};

export function depositSettlementFieldHints(formKey: string, account: Record<string, unknown>) {
  const hints = formHints[formKey];
  const held = heldDepositMinor(account);
  if (
    formKey === "finance.deposit_settlement.approve" &&
    (held === undefined ? account.activeReceivedAmount === "0.00" : held === 0n)
  )
    return {
      ...hints,
      zeroDollarClosureConfirmed:
        "Check this to confirm you reviewed the settlement without any recorded deposit receipts.",
    };
  return hints;
}
