import type { components } from "@epm/contracts/generated";

export function coverageMoneyAction(
  area: "rent" | "deposit",
  leaseId: string,
  causes: components["schemas"]["CoverageResult"]["causes"],
) {
  if (area === "rent") {
    const missing = causes.includes("rent_expectations_missing");
    if (missing || causes.includes("rent_synchronization_required")) {
      return {
        label: missing ? "Set up rent schedule" : "Update rent schedule",
        to: `/money?workflow=finance.rent_expectation.synchronize&target=${leaseId}`,
      };
    }
    return { label: "Review rent records", to: `/money?tab=rent&leaseId=${leaseId}` };
  }
  if (causes.includes("deposit_account_missing")) {
    return {
      label: "Record deposit payment",
      to: `/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${leaseId}`,
    };
  }
  return { label: "Review deposit records", to: `/money?tab=deposits&leaseId=${leaseId}` };
}
