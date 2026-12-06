import { createRoot } from "react-dom/client";
import { SavedItem } from "../src/workflows/saved-item";

const ALICE_ID = "11111111-1111-4111-8111-111111111111";
const AARON_ID = "15555555-5555-4555-8555-555555555555";
const BOB_ID = "22222222-2222-4222-8222-222222222222";
const CAROL_ID = "33333333-3333-4333-8333-333333333333";
const DAVE_ID = "44444444-4444-4444-8444-444444444444";

const partyNames = new Map<string, string>([
  [ALICE_ID, "Alice Rivera"],
  [AARON_ID, "Aaron Kim"],
  [BOB_ID, "Bob Chen"],
  [CAROL_ID, "Carol Patel"],
  [DAVE_ID, "Dave Brooks"],
]);

createRoot(document.getElementById("root")!).render(
  <main>
    <SavedItem
      title="Lease saved"
      partyNames={partyNames}
      value={{
        id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
        spaceId: "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb",
        leaseKind: "residential",
        status: "draft",
        contractStartsOn: "2026-06-01",
        contractEndsOn: "2027-06-01",
        petPolicy: "not_allowed",
        smokingPolicy: "outdoor_only",
        sublettingPolicy: "with_written_consent",
        utilities: {
          hoa_dues: "included_in_rent",
          electricity: "tenant_paid",
          water: "shared_or_other",
        },
        participants: [
          {
            id: "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee",
            tenantPartyId: CAROL_ID,
            participantRole: "guarantor",
            startsOn: "2026-06-01",
          },
          {
            id: "dddddddd-dddd-4ddd-8ddd-dddddddddddd",
            tenantPartyId: BOB_ID,
            participantRole: "co_tenant",
            startsOn: "2026-06-01",
          },
          {
            id: "dddddddd-dddd-4ddd-8ddd-ddddddddddde",
            tenantPartyId: AARON_ID,
            participantRole: "co_tenant",
            startsOn: "2026-06-01",
          },
          {
            id: "cccccccc-cccc-4ccc-8ccc-cccccccccccc",
            tenantPartyId: ALICE_ID,
            participantRole: "primary_tenant",
            startsOn: "2026-06-01",
          },
        ],
        terms: [
          {
            id: "ffffffff-ffff-4fff-8fff-ffffffffffff",
            baseRentMinor: 250000,
            agreedSecurityDepositMinor: 250000,
            depositInterestRateBasisPoints: 150,
            depositReturnWindowDays: 30,
            endOfTermBehavior: "month_to_month",
            prorationMethod: "actual_days",
          },
        ],
      }}
    />

    <SavedItem
      title="Empty utilities lease saved"
      value={{
        id: "12345678-1234-4123-8123-123456789012",
        utilities: {},
      }}
    />

    <SavedItem
      title="Late fee policy saved"
      value={{
        id: "23456789-2345-4234-8234-234567890123",
        formulaKind: "flat_plus_daily",
        calculationBasis: "unpaid_rent",
        roundingMode: "half_up",
        gracePeriodDays: 5,
        maxAccrualDays: 10,
        percentageBps: 500,
        flatAmountMinor: 5000,
        dailyAmountMinor: 1000,
        perPeriodCapMinor: 15000,
        calculationSnapshotHash: "deadbeef1234",
        calculationSteps: [{ step: "internal" }],
      }}
    />

    <SavedItem
      title="Settlement credit saved"
      value={{
        id: "34567890-3456-4345-8345-345678901234",
        annualRateBasisPoints: 225,
        dayCount: 365,
        calculatorPrincipal: "2500.00",
        calculatedAmount: "56.25",
        amount: "56.25",
      }}
    />

    <SavedItem
      title="Prepaid check saved"
      partyNames={partyNames}
      value={{
        id: "45678901-4567-4456-8456-456789012345",
        payerPartyId: ALICE_ID,
        amountMinor: 250000,
        maskedReference: "••••1234",
        paymentMethodKind: "ach",
        paymentMethodLabel: "ACH",
      }}
    />

    <SavedItem
      title="Expense saved"
      partyNames={partyNames}
      value={{
        id: "56789012-5678-4567-8567-567890123456",
        paidByKind: "party",
        paidByPartyId: DAVE_ID,
        amount: "320.00",
        lifecycleStatus: "active",
      }}
    />

    <SavedItem
      title="Owner concern saved"
      value={{
        id: "67890123-6789-4678-8678-678901234567",
        ownerPartyId: DAVE_ID,
        ownerDisplayNameSnapshot: "Dave Brooks",
        tenantPartyId: ALICE_ID,
        tenantDisplayNameSnapshot: "Alice Rivera",
        propertyDisplayNameSnapshot: "Oak House",
        spaceDisplayNameSnapshot: "Unit 2A",
        status: "under_review",
      }}
    />
  </main>,
);
