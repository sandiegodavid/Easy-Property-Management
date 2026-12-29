import { expect, test, type APIRequestContext } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";

type Schemas = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}

async function createOverdueLeaseFixture(request: APIRequestContext, monthsBack = 1) {
  await post(request, "/__test__/lease-clock", { days: 0 });
  const property = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `FIN009 home ${crypto.randomUUID().slice(0, 8)}`,
    addressLine1: "42 Oak Avenue",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    propertyType: "single_family_home",
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerships: [
      {
        ownerKind: "client_owner",
        inlineParty: {
          partyKind: "individual",
          displayName: `FIN009 owner ${crypto.randomUUID().slice(0, 8)}`,
        },
      },
    ],
  });
  const today = property.effectiveLocalDate;
  const start = new Date(
    Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) - 1 - monthsBack, 1),
  )
    .toISOString()
    .slice(0, 10);
  const through = new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) - 1, 0))
    .toISOString()
    .slice(0, 10);

  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    partyKind: "individual",
    displayName: `FIN009 tenant ${crypto.randomUUID().slice(0, 8)}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "9009" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });

  const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: property.spaces[0].id,
    leaseKind: "residential",
    contractStartsOn: start,
    occupancyStartsOn: today,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 100000,
    },
    participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
  });

  await post(request, `/api/leases/${lease.id}/execute`, {
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: property.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: today,
  });

  const synced = await post<Schemas["SynchronizeResponse"]>(
    request,
    `/api/leases/${lease.id}/rent-expectations/synchronize`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: lease.terms[0].id,
      throughOn: through,
      scheduleAnchorOn: start,
    },
  );

  return { property, tenant, lease, synced, today, start, through };
}

test("late-fee queue requires explicit scope and recovers from a failed sync and expired cursor", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request);
  const owner = f.property.ownerships[0].partyId!;
  const scopes: unknown[] = [];
  const reads: string[] = [];
  page.on("request", (entry) => {
    if (new URL(entry.url()).pathname === "/api/late-fee-assessments") reads.push(entry.url());
  });
  await page.route("**/api/late-fees/sync", async (route) => {
    scopes.push(route.request().postDataJSON());
    if (scopes.length === 1) await route.fulfill({ status: 503, json: { detail: "Offline" } });
    else await route.continue();
  });
  await page.route("**/api/late-fee-assessments?*", async (route) => {
    if (new URL(route.request().url()).searchParams.get("cursor") === "expired")
      await route.fulfill({
        status: 409,
        json: { detail: { code: "cursor_expired", message: "Page expired." } },
      });
    else await route.continue();
  });
  await page.goto(`/money?tab=late_fees&ownerId=${owner}`);
  const queue = page.getByRole("region", { name: "Late fees queue" });
  await expect(queue.getByRole("button", { name: "Open workspace late fees" })).toBeVisible();
  const property = queue.getByRole("combobox", { name: "Property", exact: true });
  await expect(property.getByRole("option", { name: f.property.displayName })).toBeAttached();
  expect(scopes).toHaveLength(0);
  expect(reads).toHaveLength(0);
  await property.selectOption(f.property.id);
  await expect(
    queue.getByText(/Couldn’t complete the late-fee check for this property/),
  ).toBeVisible();
  await queue.getByRole("button", { name: "Retry check" }).click();
  await expect(queue.getByText(/No new fees were assessed/)).toBeVisible();
  expect(scopes).toEqual(
    Array(2).fill({ propertyId: f.property.id, leaseId: null, rentExpectationId: null }),
  );
  expect(reads.every((url) => new URL(url).searchParams.get("propertyId") === f.property.id)).toBe(
    true,
  );
  await page.goto(
    `/money?tab=late_fees&propertyId=${f.property.id}&settlementStatus=unpaid&cursor=expired`,
  );
  await expect(queue.getByRole("button", { name: "Back to first page" })).toBeVisible();
  expect(scopes).toHaveLength(2);
  await queue.getByRole("button", { name: "Back to first page" }).click();
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}&settlementStatus=unpaid$`));
});

test("standalone and combined payments allocate one receipt across two fees", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request, 2);
  await post(request, `/api/leases/${f.lease.id}/late-fee-policies`, {
    expectedRevision: f.synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    effectiveOn: f.start,
    ruleBasis: "Signed lease late-fee clause",
    gracePeriodDays: 0,
    calculationBasis: "unpaid_rent_at_grace_end",
    formulaKind: "fixed_flat",
    flatAmountMinor: 5000,
    roundingMode: "half_up",
    appliesToProratedPeriods: false,
    operatorConfirmed: true,
  });
  await page.goto(`/money?tab=late_fees&leaseId=${f.lease.id}`);
  const queue = page.getByRole("region", { name: "Late fees queue" });
  const card = queue.locator(".late-fee-assessment-card").first();
  await card.locator(":scope > summary").click();
  await card.getByRole("button", { name: "Record late-fee payment", exact: true }).click();
  const form = card.getByRole("form", { name: "Record late-fee payment" });
  const date = form.getByLabel("Received date (required)");
  await expect(date).toHaveValue("");
  await date.fill(f.today);
  await form.getByLabel("Amount USD (required)").fill("10.00");
  await form.getByRole("button", { name: "Allocate to more fees" }).click();
  await form.getByRole("button", { name: "Add fee allocation" }).click();
  const additional = form.getByRole("combobox", { name: "Additional assessed late fee" });
  await additional.selectOption({ index: 1 });
  await form.getByRole("spinbutton", { name: /allocation USD/ }).fill("12.50");
  await expect(form.getByText("Total received USD 22.50")).toBeVisible();
  const saved = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/api/leases/${f.lease.id}/late-fee-receipts`) && response.ok(),
  );
  let prepared = 0,
    financial = 0;
  page.on("request", (r) => {
    if (r.url().endsWith("/attempt")) prepared++;
    if (r.method() === "POST" && r.url().endsWith("/late-fee-receipts")) financial++;
  });
  await page.route(
    "**/api/operator/recovery?*",
    async (route) => {
      await new Promise((resolve) => setTimeout(resolve, 150));
      await route.continue();
    },
    { times: 1 },
  );
  await form.evaluate((node) => {
    const form = node as HTMLFormElement;
    form.requestSubmit();
    form.requestSubmit();
  });
  const receipt = (await (await saved).json()) as Schemas["LateFeeReceiptMutationResponse"];
  expect(prepared).toBe(1);
  expect(financial).toBe(1);
  expect(receipt.receivedOn).toBe(f.today);
  expect(receipt.amountMinor).toBe(2250);
  expect(receipt.allocations.map((line) => line.amountMinor)).toEqual([1000, 1250]);

  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${f.synced.items[0].id}`,
  );
  await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();
  const combined = page.getByRole("form", { name: "Record combined rent and late-fee payment" });
  await expect(combined.getByLabel("Received date (required)")).toHaveValue("");
  await combined.getByLabel("Received date (required)").fill(f.today);
  await combined.getByLabel("Rent subtotal USD (required)").fill("25.00");
  await combined.getByLabel("Assessed late fee (required)").selectOption({ index: 1 });
  await combined.getByLabel("Late fee subtotal USD (required)").fill("11.00");
  await combined.getByRole("button", { name: "Add fee allocation" }).click();
  await combined
    .getByRole("combobox", { name: "Additional assessed late fee" })
    .selectOption({ index: 1 });
  await combined.getByRole("spinbutton", { name: /allocation USD/ }).fill("12.00");
  await combined.getByRole("checkbox", { name: /I confirm the split/ }).check();
  const combinedSaved = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/api/leases/${f.lease.id}/combined-receipts`) && response.ok(),
  );
  await combined.getByRole("button", { name: "Save combined payment" }).click();
  const result = (await (await combinedSaved).json()) as Schemas["CombinedReceiptMutationResponse"];
  expect(result.lateFeeReceipt.amountMinor).toBe(2300);
  expect(result.lateFeeReceipt.allocations.map((line) => line.amountMinor)).toEqual([1100, 1200]);
});

test("late fees end-to-end: policy, automatic assessment, partial waiver, combined payment, queue, and reporting", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request);
  const firstExpId = f.synced.items[0].id;
  const rentUrl = `/money?record=expectation&id=${firstExpId}`;

  await page.goto(`/leases/${f.lease.id}`);
  const lateFeesSection = page.getByRole("region", { name: "Manage late fees", exact: true });

  const terms = page.getByRole("region", { name: "Late-fee terms", exact: true });
  await expect(terms).toContainText("No late-fee policy recorded.");

  // 1. Empty policy state -> configure fixed flat policy
  await terms.getByRole("button", { name: "Set up policy" }).click();

  const policyForm = terms.getByRole("form", { name: "Set up late-fee policy" });
  await policyForm.getByLabel("Effective date (required)").fill(f.start);
  await policyForm
    .getByLabel("Contractual rule basis (required)")
    .fill("Lease Section 5(b), signed 2026-01-15");
  await policyForm.getByLabel("Grace period days (0–60, required)").fill("5");
  await policyForm.getByLabel("Flat amount USD (required)").fill("50.00");
  await policyForm
    .getByLabel("I confirm this policy matches the signed lease terms (required)")
    .check();
  await policyForm.getByRole("button", { name: "Save late-fee policy" }).click();

  const changePolicy = terms.getByRole("button", { name: "Change policy" });
  await expect(changePolicy).toBeVisible();
  await changePolicy.click();
  const changeForm = terms.getByRole("form", { name: "New late-fee policy version" });
  await expect(changeForm.getByRole("group", { name: "Fee calculation" })).toBeVisible();
  await expect(changeForm.getByLabel("Rounding mode (required)")).toBeHidden();
  await changeForm.getByText("Additional settings", { exact: true }).click();
  await expect(changeForm.getByLabel("Rounding mode (required)")).toBeVisible();
  await changeForm.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(changePolicy).toBeFocused();
  await expect(terms).toContainText("Lease Section 5(b), signed 2026-01-15");

  await expect(terms).toContainText("5 calendar days");
  await expect(terms).toContainText("USD 50.00 flat");
  await expect(terms).toContainText("Version 1 · Effective");

  // Money checks eligible periods. Open the assessed fee's rent period to review and waive it.
  const queueUrl = `/money?tab=late_fees&leaseId=${f.lease.id}`;
  await terms.getByRole("link", { name: "View late-fee activity" }).click();
  await expect(page).toHaveURL(queueUrl);
  const queueSection = page.getByRole("region", { name: "Late fees queue", exact: true });
  const queuedAssessment = queueSection
    .locator(".late-fee-assessment-card")
    .filter({ has: page.locator(`a[href="${rentUrl}"]`) });
  const assessedSummary = queuedAssessment.locator(":scope > summary");
  await expect(assessedSummary).toContainText("Unpaid");
  await expect(assessedSummary).toContainText("Assessed USD 50.00");
  const collapsedBalance = assessedSummary.getByText(/^Remaining USD/);
  await expect(collapsedBalance).toHaveText("Remaining USD 50.00");
  await expect(collapsedBalance).toHaveClass("late-fee-total-remaining");

  await assessedSummary.press("Enter");
  await queuedAssessment.getByRole("link", { name: "View rent due", exact: true }).click();
  const expLateFees = page.getByRole("region", { name: "Late fees for this rent period" });
  const assessedCard = expLateFees.locator(".late-fee-assessment-card");
  const totals = assessedCard.locator('dl[aria-label="Late fee totals"]');
  const remainingBalance = totals.locator("div").filter({ hasText: "Remaining balance" });
  await expect(remainingBalance).toHaveClass("late-fee-total-remaining");
  const leaseBreakdown = assessedCard.getByText("Calculation breakdown", { exact: true });
  const leaseSteps = assessedCard.getByRole("list", { name: "Frozen calculation steps" });
  await expect(leaseBreakdown).toBeVisible();
  await expect(leaseSteps).toBeHidden();
  await expect(totals.locator("dt")).toHaveText([
    "Assessed fee",
    "Total waived",
    "Total applied",
    "Remaining balance",
  ]);
  await expect(totals.locator("dd")).toHaveText(["USD 50.00", "USD 0.00", "USD 0.00", "USD 50.00"]);
  await expect(
    assessedCard.locator("summary").first().getByText("Assessed USD 50.00"),
  ).toBeHidden();
  await leaseBreakdown.focus();
  await page.keyboard.press("Enter");
  await expect(leaseSteps).toBeVisible();
  await page.keyboard.press("Enter");
  await expect(leaseSteps).toBeHidden();
  await expect(totals.getByText("Remaining balance")).toBeVisible();

  const waiveAction = assessedCard.getByRole("button", { name: "Waive", exact: true });
  await waiveAction.press("Enter");
  const waiveForm = assessedCard.getByRole("form", { name: "Waive late fee" });
  const waiverAmount = waiveForm.getByLabel("Waive amount USD (required)");
  await expect(waiverAmount).toBeFocused();
  await expect(waiverAmount).toBeInViewport({ ratio: 1 });
  await waiveForm.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(waiveForm).toBeHidden();
  await expect(waiveAction).toBeFocused();
  const originalViewport = page.viewportSize()!;
  await page.setViewportSize({ width: 1280, height: 900 });
  await waiveAction.click();
  const waivedDate = waiveForm.getByLabel("Waived date (required)");
  const amountBox = (await waiverAmount.boundingBox())!;
  const dateBox = (await waivedDate.boundingBox())!;
  expect(dateBox.x).toBeGreaterThan(amountBox.x);
  expect(dateBox.y).toBeCloseTo(amountBox.y);
  expect(dateBox.height).toBeCloseTo(amountBox.height);
  await page.setViewportSize({ width: 320, height: 900 });
  const narrowAmountBox = (await waiverAmount.boundingBox())!;
  const narrowDateBox = (await waivedDate.boundingBox())!;
  expect(narrowDateBox.x).toBeCloseTo(narrowAmountBox.x);
  expect(narrowDateBox.y).toBeGreaterThan(narrowAmountBox.y + narrowAmountBox.height);
  await page.setViewportSize(originalViewport);
  await waiverAmount.fill("10.00");
  await waiveForm
    .getByLabel("Reason (required; visible to tenant and owner)")
    .fill("First-time courtesy partial waiver");
  await waiveForm.getByLabel("Confirm waiver").check();
  await waiveForm.getByRole("button", { name: "Confirm waive" }).click();

  await expect(totals.locator("dd")).toHaveText([
    "USD 50.00",
    "USD 10.00",
    "USD 0.00",
    "USD 40.00",
  ]);
  const waiverConfirmation = assessedCard.getByRole("status").filter({
    hasText: "Late-fee waiver recorded.",
  });
  await expect(waiverConfirmation).toBeInViewport({ ratio: 1 });
  await expect(remainingBalance).toBeFocused();
  await expect(remainingBalance).toBeInViewport({ ratio: 1 });
  await expect(assessedCard).toHaveAttribute("open", "");
  const waiver = assessedCard.getByRole("list", { name: "Waivers" }).getByRole("listitem");
  await expect(waiver.getByText("USD 10.00 waived", { exact: true })).toBeVisible();
  await expect(waiver.locator("time")).toHaveAttribute("datetime", /^\d{4}-\d{2}-\d{2}$/);
  await expect(waiver.locator("p")).toHaveText("First-time courtesy partial waiver");

  // Home shows the corrected balance and opens the actionable assessment record.
  const homeUrl = `/home?propertyId=${f.property.id}`;
  await page.goto(homeUrl);
  const feeLink = page
    .getByRole("region", { name: "Needs action", exact: true })
    .getByRole("link", {
      name: /^Review late fee/,
    });
  await expect(feeLink).toHaveCount(1);
  const rentCard = page.locator(".home-rent-balances").filter({
    has: page.getByRole("link", { name: /^Review late fee/ }),
  });
  await expect(rentCard).toContainText("Overdue rent");
  await expect(rentCard).toContainText("Unpaid late feesUSD 40.00");
  await expect(rentCard).toContainText("Total dueUSD 1,040.00");
  const assessmentUrl = await feeLink.getAttribute("href");
  expect(assessmentUrl).toMatch(/^\/money\?record=late_fee_assessment&id=/);
  await feeLink.press("Enter");
  await expect(page.getByRole("heading", { name: "Late-fee assessment" })).toBeVisible();
  await page.getByRole("button", { name: "Record late-fee payment", exact: true }).click();
  const paymentForm = page.getByRole("form", { name: "Record late-fee payment", exact: true });
  await expect(paymentForm.getByLabel("Amount USD (required)")).toHaveValue("40.00");
  await expect(paymentForm.getByLabel("Received date (required)")).toHaveValue("");
  await paymentForm.getByLabel("Received date (required)").fill(f.today);
  await paymentForm.getByLabel("Amount USD (required)").fill("10.00");
  await paymentForm.getByRole("button", { name: "Save late-fee payment" }).click();
  await expect(paymentForm).toBeHidden();
  await expect(page.getByRole("link", { name: "← Back to Home", exact: true })).toHaveCount(1);
  await page.getByRole("link", { name: "← Back to Home", exact: true }).click();
  await expect(rentCard).toContainText("Unpaid late feesUSD 30.00");
  await expect(rentCard).toContainText("Total dueUSD 1,030.00");

  await page.goto(rentUrl);
  // Record the rent and remaining fee together from Record payment.
  await page.getByRole("button", { name: "Record payment", exact: true }).click();
  await page
    .getByRole("checkbox", { name: "Include assessed late fees with this payment" })
    .check();
  const combinedForm = page.getByRole("form", {
    name: "Record combined rent and late-fee payment",
  });
  await combinedForm.getByLabel("Received date (required)").fill(f.today);
  await expect(combinedForm.getByLabel("Rent period (required)")).toHaveValue(firstExpId);
  await combinedForm.getByLabel("Assessed late fee (required)").selectOption({
    label: await combinedForm.getByRole("option", { name: /USD 30\.00 open$/ }).innerText(),
  });
  await expect(combinedForm.getByLabel("Late fee subtotal USD (required)")).toHaveValue("30.00");
  await combinedForm
    .getByLabel("Masked reference (optional, e.g. Check •••• 8888)")
    .fill("Check •••• 4401");
  const splitConfirmation = combinedForm.getByRole("checkbox", {
    name: "I confirm the split between rent and late fees (required)",
    exact: true,
  });
  const saveCombinedPayment = combinedForm.getByRole("button", { name: "Save combined payment" });
  const splitHint = combinedForm.getByText("Confirm the split before saving.", { exact: true });
  await expect(saveCombinedPayment).toBeDisabled();
  await expect(splitHint).toBeVisible();
  await expect(saveCombinedPayment).toHaveAccessibleDescription("Confirm the split before saving.");
  await splitConfirmation.check();
  await expect(saveCombinedPayment).toBeEnabled();
  await expect(splitHint).toHaveCount(0);
  await combinedForm.getByLabel("Late fee subtotal USD (required)").fill("29.00");
  await expect(splitConfirmation).not.toBeChecked();
  await expect(saveCombinedPayment).toBeDisabled();
  await expect(splitHint).toBeVisible();
  await combinedForm.getByLabel("Late fee subtotal USD (required)").fill("30.00");
  await expect(splitConfirmation).not.toBeChecked();
  await splitConfirmation.check();
  const savedPayment = page.waitForResponse(
    (response) =>
      response.url().endsWith(`/api/leases/${f.lease.id}/combined-receipts`) &&
      response.request().method() === "POST" &&
      response.ok(),
  );
  await saveCombinedPayment.click();
  await expect(combinedForm).toBeHidden();
  const receipt = (await (await savedPayment).json()) as Schemas["CombinedReceiptMutationResponse"];
  const confirmation = page.getByRole("region", { name: "Combined payment saved", exact: true });
  await expect(confirmation.locator("dt")).toHaveText([
    "Applied to rent",
    "Applied to late fees",
    "Total received",
  ]);
  await expect(confirmation.locator("dd")).toHaveText([
    "USD 1,000.00",
    "USD 30.00",
    "USD 1,030.00",
  ]);
  await expect(confirmation.getByRole("link", { name: "View rent receipt" })).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${receipt.rentReceipt.id}`,
  );
  await expect(confirmation.getByRole("link", { name: "View late-fee receipt" })).toHaveAttribute(
    "href",
    `/money?record=late_fee_receipt&id=${receipt.lateFeeReceipt.id}`,
  );

  await page.goto(rentUrl);
  await expect(remainingBalance.getByText("USD 0.00")).toBeVisible();
  await expect(remainingBalance).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  await expect(totals.locator("dd")).toHaveText([
    "USD 50.00",
    "USD 10.00",
    "USD 40.00",
    "USD 0.00",
  ]);

  await page.goto(homeUrl);
  const needsAction = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(needsAction.getByRole("link", { name: /^View all Needs action/ })).toBeVisible();
  await expect(needsAction.locator(`a[href="${assessmentUrl}"]`)).toHaveCount(0);

  const receiptList = await request.get("/api/rent-receipts?newestFirst=true&pageSize=100");
  expect(receiptList.ok(), await receiptList.text()).toBe(true);
  const receiptPage = (await receiptList.json()) as Schemas["ReceiptPageResponse"];
  expect(receiptPage.items).toContainEqual(
    expect.objectContaining({ leaseId: f.lease.id, paymentBatchId: expect.any(String) }),
  );

  // 6. Navigate to Money -> Late fees queue and verify filtering + lease link
  await page.goto(queueUrl);
  await expect(queueSection).toBeVisible();
  await expect(assessedSummary).toContainText("Paid");
  await expect(collapsedBalance).toHaveText("Remaining USD 0.00");
  await expect(collapsedBalance).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");
  const badges = queueSection.locator(".late-fee-assessment-heading .record-pill");
  await expect(badges.filter({ hasText: /^Paid$/ })).toBeVisible();
  await expect(queueSection).toContainText("Assessed USD 50.00");

  const paymentStatus = queueSection.getByRole("combobox", { name: "Payment status", exact: true });
  await expect(paymentStatus.locator("option")).toHaveText([
    "Any",
    "Paid",
    "Partially paid",
    "Unpaid",
    "Waived",
    "Voided",
  ]);
  await paymentStatus.selectOption({ label: "Paid" });
  await expect(page).toHaveURL(/settlementStatus=paid/);
  await expect(badges).toHaveText(["Paid"]);
  await expect(queueSection).toContainText("Assessed USD 50.00");
  await expect(page.getByRole("link", { name: /Back to lease/ })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}`,
  );
  await queueSection.locator("summary").first().click();
  await expect(queueSection.getByRole("link", { name: "View lease", exact: true })).toHaveCount(0);

  await page.goto("/money?tab=late_fees");
  const group = queueSection.getByRole("region", { name: f.property.displayName });
  await expect(group.getByRole("link", { name: f.property.displayName })).toHaveAttribute(
    "href",
    `/properties/${f.property.id}/overview`,
  );
  const propertySummary = group.locator("summary").first();
  await expect(propertySummary).toContainText("Rent period");
  await expect(queueSection.getByRole("link", { name: "View lease", exact: true })).toHaveCount(0);
  await propertySummary.click();
  const related = group.getByRole("navigation", { name: "Related records" });
  await expect(related.getByRole("link", { name: "View lease", exact: true })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}`,
  );
  await expect(related.getByRole("link", { name: "View rent due" })).toHaveAttribute(
    "href",
    /\/money\?record=expectation&id=/,
  );
  await expect(group.getByText("Rent period", { exact: true })).toHaveCount(0);
  const breakdown = group.locator(".late-fee-assessment-card[open] > .late-fee-calculation");
  const steps = breakdown.getByRole("list", { name: "Frozen calculation steps" });
  await expect(steps).toBeHidden();
  await breakdown.getByText("Calculation breakdown", { exact: true }).click();
  await expect(steps.getByRole("listitem").first()).toContainText("Grace period");
  const stepFacts = (heading: string) =>
    breakdown
      .getByRole("listitem")
      .filter({ has: page.locator("strong").and(page.getByText(heading, { exact: true })) })
      .locator("dl");
  const grace = stepFacts("Grace period");
  await expect(grace.locator("dt")).toHaveText([
    "Rent due",
    "Grace period length",
    "Grace period ends",
    "First eligible for a fee",
  ]);
  const formula = stepFacts("Fee calculation");
  await expect(formula.locator("dt")).toHaveText("Fixed flat fee");
  await expect(formula.locator("dd")).toHaveText("USD 50.00");
  const balances = stepFacts("Unpaid rent");
  await expect(balances.locator("dt")).toHaveText([
    "Expected rent",
    "Paid through grace",
    "Unpaid at grace end",
    "Unpaid as of review",
  ]);
  const viewport = page.viewportSize()!;
  await page.setViewportSize({ width: 390, height: viewport.height });
  for (const facts of [grace, balances]) {
    const labels = facts.locator("dt");
    const firstLabel = (await labels.nth(0).boundingBox())!;
    const secondLabel = (await labels.nth(1).boundingBox())!;
    expect(secondLabel.x).toBe(firstLabel.x);
    expect(secondLabel.y).toBeGreaterThan(firstLabel.y + firstLabel.height);
  }
  expect(await breakdown.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
    true,
  );
  await page.setViewportSize(viewport);

  // 6b. Navigate to Rent Expectation detail page and verify Late fees panel renders assessed fee + steps + pagination continuation
  let pagedIntercepted = false;
  await page.route("**/api/late-fee-assessments*", async (route) => {
    const url = new URL(route.request().url());
    if (
      url.searchParams.get("rentExpectationId") === firstExpId &&
      !url.searchParams.get("cursor")
    ) {
      const real = await route.fetch();
      const body = (await real.json()) as { items: unknown[]; nextCursor: string | null };
      pagedIntercepted = true;
      await route.fulfill({
        response: real,
        json: { ...body, nextCursor: "mock-page-2-cursor" },
      });
      return;
    }
    if (url.searchParams.get("cursor") === "mock-page-2-cursor") {
      await route.fulfill({
        status: 200,
        contentType: "application/json",
        json: {
          items: [
            {
              id: "11111111-1111-4111-8111-111111111111",
              leaseId: f.lease.id,
              rentExpectationId: firstExpId,
              policyVersionId: "22222222-2222-4222-8222-222222222222",
              occurrenceNumber: 2,
              asOfDate: f.start,
              accrualStartsOn: f.start,
              accrualEndsOn: f.start,
              accrualDays: 1,
              assessedAmountMinor: 1500,
              waivedAmountMinor: 0,
              paidAmountMinor: 0,
              remainingBalanceMinor: 1500,
              currencyCode: "USD",
              settlementStatus: "unpaid",
              ruleBasisSnapshot: "Older historical fee page 2",
              sourceDriftWarning: false,
              replacesAssessmentId: null,
              replacedByAssessmentId: null,
              voidedAt: null,
              voidReason: null,
              assessedAt: new Date().toISOString(),
            },
          ],
          nextCursor: null,
        },
      });
      return;
    }
    await route.continue();
  });
  await page.goto(`/money?record=expectation&id=${firstExpId}`);
  await expect(expLateFees).toBeVisible();
  await expect(expLateFees).toContainText("Assessed USD 50.00");
  await expLateFees
    .locator(".late-fee-assessment-card[open] > .late-fee-calculation > summary")
    .click();
  await expect(
    expLateFees.getByRole("listitem").filter({ hasText: "Fee calculation" }),
  ).toContainText("Fixed flat feeUSD 50.00");
  expect(pagedIntercepted).toBe(true);
  await expLateFees.getByRole("button", { name: "Load more late fees" }).click();
  await expect(expLateFees).toContainText("Assessed USD 15.00");
  await page.unroute("**/api/late-fee-assessments*");

  // 6c. Lease-level waiver on Lease Details waives remaining unpaid fee and pauses auto-assessment
  await page.goto(`/leases/${f.lease.id}`);
  await lateFeesSection.getByRole("button", { name: "Waive late fees at lease level" }).click();
  const leaseWaiveForm = lateFeesSection.getByRole("form", {
    name: "Waive late fees at lease level",
  });
  await leaseWaiveForm.getByLabel("Reason (required)").fill("Hardship lease-level waiver");
  await leaseWaiveForm
    .getByLabel("Confirm pausing automatic late-fee assessment for this lease (required)")
    .check();
  await leaseWaiveForm.getByRole("button", { name: "Confirm lease-level waiver" }).click();
  await expect(lateFeesSection).toContainText("Late fees waived at lease level.");

  await page.goto(`/money?record=expectation&id=${firstExpId}`);
  await page
    .getByRole("region", { name: "Applied payments" })
    .getByRole("link", { name: "View receipt", exact: true })
    .first()
    .click();
  await page
    .getByRole("region", { name: "Combined payment", exact: true })
    .getByRole("link", { name: "View late-fee receipt", exact: true })
    .click();
  await expect(page.getByRole("region", { name: "Combined payment", exact: true })).toContainText(
    "USD 30.00",
  );
  await page.getByRole("link", { name: "View rent receipt", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();

  // 7. Navigate to Money -> Reporting and verify Late fees received metric + drill-down
  await page.goto(
    `/money?tab=reporting&fromOn=${f.start}&throughOn=${f.today}&propertyState=all&propertyId=${f.property.id}`,
  );
  const reporting = page.getByRole("region", { name: "Money reporting", exact: true });
  await expect(reporting).toBeVisible();
  await expect(
    reporting
      .getByRole("region", { name: "Income & expenses totals", exact: true })
      .getByRole("link", { name: "View late fees received records, USD 40.00", exact: true }),
  ).toHaveText("USD 40.00");
  await reporting
    .getByRole("link", { name: "View late fees received records, USD 40.00", exact: true })
    .click();
  const source = reporting.locator(
    `a[href="/money?record=late_fee_receipt&id=${receipt.lateFeeReceipt.id}"]`,
  );
  await expect(source.locator("xpath=ancestor::article")).toContainText("USD 30.00");
  await source.click();
  await expect(page.getByRole("heading", { name: "Late-fee payment", exact: true })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Recorded receipt for this allocation", exact: true }).first(),
  ).toHaveAttribute("href", `/money?record=late_fee_receipt&id=${receipt.lateFeeReceipt.id}`);
  await page.getByRole("link", { name: /Back to (Reports|Money)/ }).click();
  await expect(source).toBeFocused();
});

test("late fees void flow, responsive reflow (390/900/1440), light/dark themes, and accessibility", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request, 2);

  // Configure policy and assess via API so we can test UI void + visual/a11y checks quickly
  await post(request, `/api/leases/${f.lease.id}/late-fee-policies`, {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    effectiveOn: f.start,
    endsOn: null,
    leaseTermId: null,
    ruleBasis: "Lease Section 5(b)",
    gracePeriodDays: 5,
    calculationBasis: "unpaid_rent_at_grace_end",
    formulaKind: "daily_flat",
    flatAmountMinor: null,
    percentageBps: null,
    dailyAmountMinor: 1000,
    maxAccrualDays: 5,
    perPeriodCapMinor: 4000,
    perPeriodMinMinor: 1500,
    minimumUnpaidThresholdMinor: 0,
    roundingMode: "half_up",
    appliesToProratedPeriods: false,
    supersedesPolicyVersionId: null,
    notes: null,
    operatorConfirmed: true,
  });

  for (let assessedPeriods = 0; assessedPeriods < 2; assessedPeriods++) {
    const preview = await post<Schemas["LateFeePreviewResponse"]>(
      request,
      `/api/leases/${f.lease.id}/late-fees/preview`,
      { asOfDate: f.today, rentExpectationId: null },
    );
    const eligible = preview.items.find((item) => item.eligibilityStatus === "eligible");
    expect(eligible).toBeDefined();

    await post(request, `/api/leases/${f.lease.id}/late-fee-assessments`, {
      expectedRevision: preview.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      rentExpectationId: eligible!.rentExpectationId,
      asOfDate: preview.asOfDate,
      previewFingerprint: eligible!.previewFingerprint!,
      operatorConfirmed: true,
      acknowledgeProcessingPayments: false,
      processingAcknowledgmentReason: null,
      internalNotes: null,
      replacesAssessmentId: null,
    });
  }

  await page.goto(`/leases/${f.lease.id}`);
  const lateFeesSection = page.getByRole("region", { name: "Manage late fees", exact: true });
  await expect(lateFeesSection).toBeVisible();

  // Check responsive reflow across 1440, 900, and 390px in both light and dark themes
  const terms = page.getByRole("region", { name: "Late-fee terms", exact: true });
  await expect(page.getByRole("link", { name: "Add task", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Record conversation", exact: true })).toBeVisible();
  const readOnly = await page.context().newPage();
  await readOnly.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    const readiness = (await response.json()) as Record<string, unknown>;
    await route.fulfill({ response, json: { ...readiness, canWrite: false } });
  });
  await readOnly.goto(`/leases/${f.lease.id}`);
  await expect(readOnly.getByRole("region", { name: "Late-fee terms", exact: true })).toContainText(
    "Version 1",
  );
  await expect(readOnly.getByRole("button", { name: "Change policy" })).toHaveCount(0);
  await expect(readOnly.getByRole("link", { name: "Add task", exact: true })).toHaveCount(0);
  await expect(
    readOnly.getByRole("link", { name: "Record conversation", exact: true }),
  ).toHaveCount(0);
  await readOnly.close();
  await terms.getByRole("button", { name: "Change policy" }).click();
  const changeForm = terms.getByRole("form", { name: "New late-fee policy version" });
  await changeForm.getByText("Additional settings", { exact: true }).click();
  const milestones = page.getByRole("region", { name: "Lease milestones", exact: true });
  const leaseTerms = page.getByRole("region", { name: "Lease terms", exact: true });
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1440, 900, 390]) {
      await page.setViewportSize({ width, height: 900 });
      const milestonesBox = (await milestones.boundingBox())!;
      const leaseTermsBox = (await leaseTerms.boundingBox())!;
      expect.soft(leaseTermsBox.x).toBe(milestonesBox.x);
      expect.soft(leaseTermsBox.width).toBe(milestonesBox.width);
      expect.soft(leaseTermsBox.y).toBeGreaterThanOrEqual(milestonesBox.y + milestonesBox.height);
      expect(
        await lateFeesSection.evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBe(true);
      expect(
        await changeForm.evaluate((element) => element.scrollWidth <= element.clientWidth),
      ).toBe(true);
      if (width === 1440) {
        const gracePeriod = (await changeForm.getByLabel("Grace period days").boundingBox())!;
        const formula = (await changeForm.getByLabel("Formula kind").boundingBox())!;
        expect(formula.x).toBeGreaterThan(gracePeriod.x);
        expect(formula.y).toBe(gracePeriod.y);
      }
    }
  }

  // Accessibility check on the policy card and fee activity
  await page.evaluate(axe.source);
  const violations = await page.evaluate(async () => {
    const result = await window.axe.run(
      'section[aria-label="Late-fee terms"], section[aria-label="Manage late fees"]',
      { runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] } },
    );
    return result.violations.map((v) => v.id);
  });
  expect(violations).toEqual([]);
  await changeForm.getByRole("button", { name: "Cancel", exact: true }).click();

  const voidPolicy = terms.getByRole("button", { name: /^Void policy · Version / });
  await expect(voidPolicy).toBeHidden();
  await terms.getByText(/^Policy actions · Version /).click();
  await expect(voidPolicy).toBeDisabled();
  await expect(voidPolicy).toHaveAccessibleDescription(
    "This policy can’t be voided because active late-fee assessments reference it.",
  );
  await voidPolicy.focus();
  await page.keyboard.press("Enter");
  await expect(terms.getByRole("form", { name: "Void late-fee policy" })).toBeHidden();

  // Void assessment through UI
  await page.setViewportSize({ width: 1280, height: 900 });
  const activeCount = 2;
  const assessmentLink = terms.getByRole("link", {
    name: `View ${activeCount} active assessments in Money`,
  });
  await assessmentLink.click();
  await expect(page).toHaveURL(/tab=late_fees&leaseId=[^&]+&policyVersionId=[^&]+/);
  const queue = page.getByRole("region", { name: "Late fees queue" });
  const backToLease = page.getByRole("link", { name: /Back to lease/ });
  await expect(backToLease).toHaveCount(1);
  await expect(backToLease).toHaveAttribute("href", `/leases/${f.lease.id}`);
  await expect(queue).toContainText("Policy version 1 · Effective");
  const assessmentCards = queue.locator("details.late-fee-assessment-card");
  await expect(assessmentCards).toHaveCount(activeCount);
  const firstCard = assessmentCards.first();
  const firstSummary = firstCard.locator(":scope > summary");
  await expect(firstSummary).toContainText(
    /Rent period [A-Za-z]+ \d{1,2}, \d{4} – [A-Za-z]+ \d{1,2}, \d{4}/,
  );
  await expect(firstSummary).toContainText("As of");
  await expect(firstCard.getByRole("list", { name: "Frozen calculation steps" })).toBeHidden();
  const balances = firstSummary.locator(".late-fee-assessment-balances");
  const assessed = balances.getByText(/^Assessed USD/);
  const remaining = balances.getByText(/^Remaining USD/);
  const expandedBalance = firstCard
    .locator(".late-fee-totals > div")
    .filter({ hasText: "Remaining balance" });
  for (const width of [1600, 320]) {
    await page.setViewportSize({ width, height: 900 });
    const cardBoxes = await assessmentCards.evaluateAll((cards) =>
      cards.map((card) => card.getBoundingClientRect().height),
    );
    expect(cardBoxes).toHaveLength(2);
    expect(cardBoxes[0]).toBeCloseTo(cardBoxes[1]);
    const heading = firstSummary.locator(".late-fee-assessment-heading");
    const headingBox = (await heading.boundingBox())!;
    const periodBox = (await heading.locator("strong").boundingBox())!;
    const statusBox = (await heading.getByText("Unpaid", { exact: true }).boundingBox())!;
    expect(statusBox.y).toBe(periodBox.y);
    expect(statusBox.x).toBeGreaterThan(periodBox.x + periodBox.width);
    expect(statusBox.x + statusBox.width).toBeCloseTo(headingBox.x + headingBox.width);
    const assessedBox = (await assessed.boundingBox())!;
    const remainingBox = (await remaining.boundingBox())!;
    if (width === 320) {
      expect(periodBox.height).toBeGreaterThan(statusBox.height);
      expect(remainingBox.y).toBeGreaterThanOrEqual(assessedBox.y + assessedBox.height);
    } else {
      expect(remainingBox.x).toBeGreaterThan(assessedBox.x + assessedBox.width);
      expect(remainingBox.y).toBeLessThan(assessedBox.y + assessedBox.height);
    }
    await firstSummary.click();
    await expect(expandedBalance).toHaveCSS("text-align", "end");
    const expandedBox = (await expandedBalance.boundingBox())!;
    const labelBox = (await expandedBalance.locator("dt").boundingBox())!;
    const amountBox = (await expandedBalance.locator("dd").boundingBox())!;
    if (width === 320) {
      expect(amountBox.y).toBeGreaterThanOrEqual(labelBox.y + labelBox.height);
      expect(amountBox.x + amountBox.width).toBeCloseTo(labelBox.x + labelBox.width);
    } else {
      expect(amountBox.x).toBeGreaterThan(labelBox.x + labelBox.width);
      expect(amountBox.y).toBeLessThan(labelBox.y + labelBox.height);
    }
    const paddedTextWidth = await expandedBalance.evaluate((element) => {
      const range = document.createRange();
      const [labelWidth, amountWidth] = Array.from(element.children, (child) => {
        range.selectNodeContents(child);
        return range.getBoundingClientRect().width;
      });
      const { columnGap, flexDirection, paddingInlineStart, paddingInlineEnd } =
        getComputedStyle(element);
      const textWidth =
        flexDirection === "column"
          ? Math.max(labelWidth, amountWidth)
          : labelWidth + parseFloat(columnGap) + amountWidth;
      return textWidth + parseFloat(paddingInlineStart) + parseFloat(paddingInlineEnd);
    });
    expect(Math.abs(expandedBox.width - paddedTextWidth)).toBeLessThan(1);
    expect(
      Math.abs(expandedBox.x + expandedBox.width - remainingBox.x - remainingBox.width),
    ).toBeLessThan(1);
    await firstSummary.click();
  }
  await firstSummary.click();
  await firstCard.getByText("Calculation breakdown", { exact: true }).click();
  const breakdown = firstCard.getByRole("list", { name: "Frozen calculation steps" });
  await expect(breakdown).toBeVisible();
  await page.setViewportSize({ width: 320, height: 900 });
  const stepFacts = (heading: string) =>
    breakdown
      .getByRole("listitem")
      .filter({ has: page.locator("strong").and(page.getByText(heading, { exact: true })) })
      .locator("dl");
  await expect(stepFacts("Balance used").locator("dd")).toHaveText("USD 1,000.00");
  const days = stepFacts("Days charged");
  await expect(days.locator("dt")).toHaveText([
    "First day charged",
    "Last day charged",
    "Days in this assessment",
    "Maximum days per rent period",
  ]);
  await expect(days.locator("dd").nth(2)).toHaveText("5");
  await expect(stepFacts("Minimum fee").locator("dd")).toHaveText([
    "USD 50.00",
    "USD 15.00",
    "USD 50.00",
  ]);
  const cap = stepFacts("Fee cap");
  await expect(cap.locator("dt")).toHaveText([
    "Fee before cap",
    "Cap per rent period",
    "Fee after cap",
  ]);
  await expect(cap.locator("dd")).toHaveText(["USD 50.00", "USD 40.00", "USD 40.00"]);
  for (const facts of [days, cap]) {
    const label = (await facts.locator("dt").first().boundingBox())!;
    const value = (await facts.locator("dd").first().boundingBox())!;
    expect(value.x).toBe(label.x);
    expect(value.y).toBeGreaterThanOrEqual(label.y + label.height);
  }
  await page.setViewportSize({ width: 1600, height: 900 });
  await expect(page.locator(".shell--desktop")).toBeVisible();
  for (const facts of [days, cap]) {
    const label = (await facts.locator("dt").first().boundingBox())!;
    const value = (await facts.locator("dd").first().boundingBox())!;
    expect(value.x).toBeGreaterThan(label.x + label.width);
    expect(value.y).toBe(label.y);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(queue.getByRole("button", { name: "Clear policy filter" })).toBeVisible();
  await firstCard.getByRole("button", { name: "Void assessment", exact: true }).click();
  const queueVoidForm = firstCard.getByRole("form", { name: "Void late-fee assessment" });
  await expect(queueVoidForm.getByText(/^Voiding is final\./)).toBeVisible();
  await expect(
    queueVoidForm.getByRole("checkbox", { name: /Confirm voiding/ }),
  ).toHaveAccessibleDescription(
    /Voiding is final.*keeps it in history.*Automatic assessment will skip this rent period/,
  );
  await queueVoidForm.getByLabel("Void reason (required)").fill("Assessed in error");
  await queueVoidForm.getByLabel(/Confirm voiding/).check();
  const queueRefresh = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/late-fee-assessments" &&
      new URL(response.url()).searchParams.has("policyVersionId") &&
      response.ok(),
  );
  await queueVoidForm.getByRole("button", { name: "Confirm void" }).click();
  await queueRefresh;
  await expect(firstCard).toHaveAttribute("open", "");
  const voidedStatus = firstSummary.getByText("Voided", { exact: true });
  await expect(voidedStatus).toBeInViewport({ ratio: 1 });
  await expect(firstSummary).toBeFocused();
  await expect(
    firstCard
      .getByRole("status")
      .filter({ hasText: "Late-fee assessment voided. This action is final." }),
  ).toBeInViewport({ ratio: 1 });
  await expect(queue.getByRole("checkbox", { name: "Include voided history" })).toHaveCount(0);
  const paymentStatus = queue.getByRole("combobox", { name: "Payment status", exact: true });
  const voidedCards = assessmentCards.filter({
    has: page.locator("summary .record-pill").filter({ hasText: /^Voided$/ }),
  });
  await paymentStatus.selectOption({ label: "Voided" });
  await expect(assessmentCards).toHaveCount(1);
  await expect(voidedCards).toHaveCount(1);
  await paymentStatus.selectOption({ label: "Any" });
  await expect(assessmentCards).toHaveCount(activeCount - 1);
  await expect(voidedCards).toHaveCount(0);

  const remainingCard = assessmentCards.first();
  await remainingCard.locator(":scope > summary").click();
  await remainingCard.getByRole("button", { name: "Void assessment", exact: true }).click();
  const voidForm = remainingCard.getByRole("form", { name: "Void late-fee assessment" });
  const voidReason = voidForm.getByLabel("Void reason (required)");
  await expect(voidReason).toBeFocused();
  await expect(voidReason).toBeInViewport({ ratio: 1 });
  await voidReason.fill("Assessed in error");
  await voidForm.getByLabel(/Confirm voiding/).check();
  await voidForm.getByRole("button", { name: "Confirm void" }).click();
  await expect(
    remainingCard.getByRole("status").filter({ hasText: "Late-fee assessment voided." }),
  ).toBeVisible();

  await backToLease.click();
  await terms.getByText(/^Policy actions · Version /).click();
  await expect(voidPolicy).toBeEnabled();
  await expect(terms).toContainText("No active assessments reference this policy.");
  await voidPolicy.click();
  const policyConfirmation = terms.getByRole("form", { name: "Void late-fee policy" });
  await expect(policyConfirmation).toContainText("only when no active late-fee assessments");
  await expect(policyConfirmation.getByLabel("Void reason (required)")).toHaveAttribute(
    "required",
    "",
  );
  await policyConfirmation.getByRole("button", { name: "Cancel", exact: true }).click();
});

test("late fees review regressions: lost assessment void recovery, replacement history, receipt correction, and combined payment", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request);

  // Configure policy via API
  await post(request, `/api/leases/${f.lease.id}/late-fee-policies`, {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    effectiveOn: f.start,
    endsOn: null,
    leaseTermId: null,
    ruleBasis: "Lease Section 5(b)",
    gracePeriodDays: 5,
    calculationBasis: "unpaid_rent_at_grace_end",
    formulaKind: "fixed_flat",
    flatAmountMinor: 5000,
    percentageBps: null,
    dailyAmountMinor: null,
    maxAccrualDays: null,
    perPeriodCapMinor: null,
    perPeriodMinMinor: null,
    minimumUnpaidThresholdMinor: 0,
    roundingMode: "half_up",
    appliesToProratedPeriods: false,
    supersedesPolicyVersionId: null,
    notes: null,
    operatorConfirmed: true,
  });

  // Pause auto-assessment via lease-level waiver to isolate the assessment used by the test
  await post(request, `/api/leases/${f.lease.id}/late-fee-waiver`, {
    expectedRevision: 2,
    idempotencyKey: crypto.randomUUID(),
    reason: "Manual assessment test setup",
    waiveOpenAssessments: false,
    internalNotes: null,
    confirmed: true,
  });

  const assessmentPath = `/api/leases/${f.lease.id}/late-fee-assessments`;
  const previewPath = `/api/leases/${f.lease.id}/late-fees/preview`;
  const preview = await post<Schemas["LateFeePreviewResponse"]>(request, previewPath, {
    asOfDate: f.today,
  });
  const eligible = preview.items.find((item) => item.eligibilityStatus === "eligible")!;
  const assessmentInput = {
    rentExpectationId: eligible.rentExpectationId,
    asOfDate: preview.asOfDate,
    operatorConfirmed: true,
  };
  const original = await post<Schemas["LateFeeAssessmentMutationResponse"]>(
    request,
    assessmentPath,
    {
      ...assessmentInput,
      expectedRevision: preview.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      previewFingerprint: eligible.previewFingerprint,
    },
  );

  await page.goto(`/money?tab=late_fees&leaseId=${f.lease.id}`);
  const queue = page.getByRole("region", { name: "Late fees queue" });
  const queuedAssessment = queue
    .getByRole("region", { name: f.property.displayName, exact: true })
    .locator(".late-fee-assessment-card");
  await queuedAssessment.locator(":scope > summary").press("Enter");
  await queuedAssessment.getByRole("link", { name: "View rent due", exact: true }).click();
  const periodFees = page.getByRole("region", { name: "Late fees for this rent period" });
  const assessmentCard = periodFees.locator(".late-fee-assessment-card");
  const voidButton = assessmentCard.getByRole("button", { name: "Void assessment", exact: true });
  await expect(voidButton).toBeEnabled();
  await voidButton.press("Enter");
  const voidForm = assessmentCard.getByRole("form", { name: "Void late-fee assessment" });
  const reason = voidForm.getByLabel("Void reason (required)");
  await expect(reason).toBeFocused();
  await reason.fill("Recalculating assessment");
  await voidForm.getByLabel(/Confirm voiding/).check();

  let voidWrites = 0;
  await page.route(`**/api/late-fee-assessments/${original.id}/void`, async (route) => {
    voidWrites += 1;
    const committed = await route.fetch();
    expect(committed.ok()).toBeTruthy();
    await route.abort("failed");
  });
  await voidForm.getByRole("button", { name: "Confirm void", exact: true }).click();
  await expect(voidForm.getByRole("button", { name: "Check committed outcome" })).toBeVisible();

  // Reconcile the lost void response from the lease's recovery banner.
  await page.goto(`/leases/${f.lease.id}`);
  await page.reload();
  const recoveryBanner = page.getByRole("alert", { name: "Pending operation recovery" });
  await recoveryBanner.getByRole("button", { name: "Check committed outcome" }).click();
  await expect(recoveryBanner).toHaveCount(0);
  expect(voidWrites).toBe(1);

  // Use the Finance API to create the replacement fixture and verify its history in the rent period.
  const freshPreview = await post<Schemas["LateFeePreviewResponse"]>(request, previewPath, {
    asOfDate: f.today,
    rentExpectationId: eligible.rentExpectationId,
  });
  const replacement = await post<Schemas["LateFeeAssessmentMutationResponse"]>(
    request,
    assessmentPath,
    {
      ...assessmentInput,
      expectedRevision: freshPreview.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      previewFingerprint: freshPreview.items[0].previewFingerprint,
      replacesAssessmentId: original.id,
    },
  );
  await page.goto(`/money?record=expectation&id=${eligible.rentExpectationId}`);
  await expect(periodFees.getByRole("link", { name: "Previous assessment" })).toHaveAttribute(
    "href",
    `/money?record=late_fee_assessment&id=${original.id}`,
  );
  await expect(periodFees.getByRole("link", { name: "Replacement assessment" })).toHaveAttribute(
    "href",
    `/money?record=late_fee_assessment&id=${replacement.id}`,
  );

  const periodPaymentCard = periodFees.locator(".late-fee-assessment-card").filter({
    has: page.getByRole("link", { name: "Previous assessment" }),
  });
  await periodPaymentCard.getByRole("button", { name: "Record late-fee payment" }).click();
  const leasePayForm = periodPaymentCard.getByRole("form", { name: "Record late-fee payment" });
  const paymentFields = [
    leasePayForm.getByLabel("Received date (required)"),
    leasePayForm.getByLabel("Amount USD (required)"),
    leasePayForm.getByLabel("Payment method (required)"),
  ];
  await page.setViewportSize({ width: 320, height: 900 });
  const [narrowDate, narrowAmount, narrowMethod] = await Promise.all(
    paymentFields.map(async (field) => (await field.boundingBox())!),
  );
  expect(narrowAmount.x).toBe(narrowDate.x);
  expect(narrowMethod.x).toBe(narrowDate.x);
  expect(narrowAmount.y).toBeGreaterThanOrEqual(narrowDate.y + narrowDate.height);
  expect(narrowMethod.y).toBeGreaterThanOrEqual(narrowAmount.y + narrowAmount.height);
  await page.setViewportSize({ width: 1600, height: 900 });
  await expect(page.locator(".shell--desktop")).toBeVisible();
  const [wideDate, wideAmount, wideMethod] = await Promise.all(
    paymentFields.map(async (field) => (await field.boundingBox())!),
  );
  expect(wideAmount.x).toBeGreaterThanOrEqual(wideDate.x + wideDate.width);
  expect(wideMethod.x).toBeGreaterThanOrEqual(wideAmount.x + wideAmount.width);
  for (const field of [wideAmount, wideMethod]) {
    expect(field.y).toBeCloseTo(wideDate.y);
    expect(field.height).toBeCloseTo(wideDate.height);
  }
  await leasePayForm.getByRole("button", { name: "Cancel", exact: true }).click();

  await page.goto(`/money?tab=late_fees&leaseId=${f.lease.id}&settlementStatus=unpaid`);
  const paymentQueue = page.getByRole("region", { name: "Late fees queue" });

  // 3. Finding 8: Standalone fee payment -> open receipt detail -> Void -> Record replacement -> verify links
  const paymentCard = paymentQueue.locator(".late-fee-assessment-card").first();
  const activeSummary = paymentCard.locator(":scope > summary");
  await activeSummary.click();
  await paymentCard.getByRole("button", { name: "Record late-fee payment" }).click();
  const payForm = paymentCard.getByRole("form", { name: "Record late-fee payment" });
  const receivedDate = payForm.getByLabel("Received date (required)");
  const paymentAmount = payForm.getByLabel("Amount USD (required)");
  await expect(receivedDate).toBeFocused();
  await expect(receivedDate).toBeInViewport({ ratio: 1 });
  await receivedDate.fill(f.today);
  await paymentAmount.fill("20.00");
  const filteredRefresh = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/late-fee-assessments" &&
      new URL(response.url()).searchParams.get("settlementStatus") === "unpaid" &&
      response.ok(),
  );
  await payForm.getByRole("button", { name: "Save late-fee payment" }).click();
  await filteredRefresh;
  await expect(activeSummary).toContainText("Partially paid");
  await expect(paymentCard).toHaveAttribute("open", "");
  const paymentConfirmation = paymentCard.getByRole("status").filter({
    hasText: "Late-fee payment recorded.",
  });
  await expect(paymentConfirmation).toBeInViewport({ ratio: 1 });
  const paymentBalance = paymentCard.locator(".late-fee-totals > div").filter({
    hasText: "Remaining balance",
  });
  await expect(paymentBalance).toBeFocused();
  await expect(paymentBalance).toBeInViewport({ ratio: 1 });
  await expect(paymentBalance).toContainText("USD 30.00");
  const payment = paymentCard.getByRole("list", { name: "Fee payments" }).getByRole("listitem");
  await expect(payment.getByText("USD 20.00", { exact: true })).toBeVisible();
  await expect(payment.locator("time")).toHaveAttribute("datetime", f.today);
  await expect(payment.getByText("Applied", { exact: true })).toBeVisible();
  const receiptLink = payment.getByRole("link", { name: "View receipt" });
  await expect(receiptLink).toHaveAttribute("href", /\/money\?record=late_fee_receipt&id=/);
  await receiptLink.click();

  const receiptActions = page.getByRole("region", { name: "Late-fee payment actions" });
  await expect(receiptActions).toBeVisible();
  await receiptActions.getByRole("button", { name: "Void late-fee payment" }).click();
  const voidReceiptForm = receiptActions.getByRole("form", { name: "Void late-fee payment" });
  await voidReceiptForm.getByLabel("Void reason (required)").fill("Wrong amount recorded");
  await voidReceiptForm.getByLabel("Confirm voiding this late-fee payment").check();
  await voidReceiptForm.getByRole("button", { name: "Confirm void payment" }).click();

  let replacementTargets: Schemas["LateFeeAssessmentPageResponse"] | undefined;
  await page.route("**/api/late-fee-assessments?*", async (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("settlementStatus") !== "open") return route.continue();
    if (params.get("cursor") === "fixture-page-2") {
      return route.fulfill({ json: replacementTargets });
    }
    if (params.get("leaseId") !== f.lease.id) return route.continue();
    const response = await route.fetch();
    replacementTargets = (await response.json()) as Schemas["LateFeeAssessmentPageResponse"];
    await route.fulfill({
      json: { ...replacementTargets, items: [], nextCursor: "fixture-page-2" },
    });
  });
  await receiptActions.getByRole("button", { name: "Record replacement late-fee payment" }).click();
  const moreFees = receiptActions.getByRole("button", { name: "Load more late fees", exact: true });
  await expect(moreFees).toBeVisible();
  await expect(
    receiptActions.getByText("No unpaid late-fee assessments remain on this lease."),
  ).toHaveCount(0);
  await moreFees.click();
  const replaceReceiptForm = receiptActions.getByRole("form", { name: "Record late-fee payment" });
  await expect(
    receiptActions.getByRole("combobox", { name: "Target late-fee assessment" }),
  ).toHaveValue(replacement.id);
  await replaceReceiptForm.getByLabel("Received date (required)").fill(f.today);
  await replaceReceiptForm.getByLabel("Amount USD (required)").fill("25.00");
  await replaceReceiptForm.getByRole("button", { name: "Save late-fee payment" }).click();

  await expect(page.getByRole("link", { name: "Previous late-fee payment" })).toBeVisible();
  await page.unroute("**/api/late-fee-assessments?*");

  // 4. Findings 10 & 11: Record rent receipt workflow includes "Include assessed late fees"
  // Assert exactly 1 combined request and 0 rent-only requests!
  let combinedPosts = 0;
  let rentOnlyPosts = 0;
  await page.route(`**/api/leases/${f.lease.id}/combined-receipts`, async (route) => {
    if (route.request().method() === "POST") combinedPosts += 1;
    await route.continue();
  });
  await page.route("**/api/rent-receipts", async (route) => {
    if (route.request().method() === "POST") rentOnlyPosts += 1;
    await route.continue();
  });

  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${eligible.rentExpectationId}`,
  );
  await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();

  const combinedForm = page.getByRole("form", {
    name: "Record combined rent and late-fee payment",
  });
  await combinedForm.getByLabel("Received date (required)").fill(f.today);
  await combinedForm.getByLabel("Payment method (required)").selectOption("other");
  await combinedForm.getByLabel("Other payment method note (required)").fill("Money order #77");
  await combinedForm
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm.getByRole("button", { name: "Save combined payment" }).click();
  await expect(combinedForm).toHaveCount(0);
  expect(combinedPosts).toBe(1);
  expect(rentOnlyPosts).toBe(0);
});

test("combined payments recover duplicate confirmation after editing and a lost response", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request);

  // Configure policy & assess two fees (exp1 and exp2) via API
  const pol = await post<Schemas["LateFeePolicyMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fee-policies`,
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      effectiveOn: f.start,
      endsOn: null,
      leaseTermId: null,
      ruleBasis: "Lease Section 5(b)",
      gracePeriodDays: 5,
      calculationBasis: "unpaid_rent_at_grace_end",
      formulaKind: "fixed_flat",
      flatAmountMinor: 5000,
      percentageBps: null,
      dailyAmountMinor: null,
      maxAccrualDays: null,
      perPeriodCapMinor: null,
      perPeriodMinMinor: null,
      minimumUnpaidThresholdMinor: 0,
      roundingMode: "half_up",
      appliesToProratedPeriods: false,
      supersedesPolicyVersionId: null,
      notes: null,
      operatorConfirmed: true,
    },
  );
  const prev = await post<Schemas["LateFeePreviewResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fees/preview`,
    { asOfDate: f.today, rentExpectationId: null, cursor: null },
  );
  const elig = prev.items.find((i) => i.eligibilityStatus === "eligible")!;
  const ass = await post<Schemas["LateFeeAssessmentMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fee-assessments`,
    {
      expectedRevision: pol.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      rentExpectationId: elig.rentExpectationId,
      asOfDate: prev.asOfDate,
      previewFingerprint: elig.previewFingerprint!,
      operatorConfirmed: true,
      acknowledgeProcessingPayments: false,
      processingAcknowledgmentReason: null,
      internalNotes: null,
      replacesAssessmentId: null,
    },
  );

  // Record a $100.00 partial rent receipt on f.today so a second $100.00 combined rent payment triggers duplicate review!
  await post(request, "/api/rent-receipts", {
    leaseId: f.lease.id,
    expectedRevision: ass.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amountMinor: 10000,
    currencyCode: "USD",
    allocations: [{ expectationId: elig.rentExpectationId, amountMinor: 10000 }],
    paymentMethodKind: "check",
    paymentMethodLabel: null,
    maskedReference: null,
    otherPaymentMethodNote: null,
    receivedByPartyId: null,
    replacesReceiptId: null,
    notes: null,
    duplicateConfirmed: false,
    duplicateReason: null,
  });

  const workflowUrl = `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${elig.rentExpectationId}`;
  async function openCombinedPayment() {
    await page.goto(workflowUrl);
    await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();
    return page.getByRole("form", { name: "Record combined rent and late-fee payment" });
  }
  const combinedForm = await openCombinedPayment();
  await combinedForm.getByLabel("Received date (required)").fill(f.today);
  await combinedForm.getByLabel("Rent period (required)").selectOption(elig.rentExpectationId);
  await combinedForm.getByLabel("Rent subtotal USD (required)").fill("100.00");
  await combinedForm.getByLabel("Late fee subtotal USD (required)").fill("20.00");
  await combinedForm
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm.getByRole("button", { name: "Save combined payment" }).click();

  // Duplicate review panel appears!
  const dupPanel = combinedForm.getByRole("region", { name: "Duplicate payment review" });
  await expect(dupPanel).toBeVisible();

  // Finding 10 (edit away): changing rent subtotal to $150.00 clears duplicate review and succeeds without duplicateConfirmed!
  await combinedForm.getByLabel("Rent subtotal USD (required)").fill("150.00");
  await expect(dupPanel).toHaveCount(0);
  await combinedForm
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm.getByRole("button", { name: "Save combined payment" }).click();
  await expect(combinedForm).toHaveCount(0);

  // Finding 7 & 10 (confirm real match + dropped response + reload recovery via OPS-001):
  const combinedForm2 = await openCombinedPayment();
  await combinedForm2.getByLabel("Received date (required)").fill(f.today);
  await combinedForm2.getByLabel("Rent period (required)").selectOption(elig.rentExpectationId);
  await combinedForm2.getByLabel("Rent subtotal USD (required)").fill("100.00");
  await combinedForm2.getByLabel("Late fee subtotal USD (required)").fill("10.00");
  await combinedForm2
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm2.getByRole("button", { name: "Save combined payment" }).click();

  const dupPanel2 = combinedForm2.getByRole("region", { name: "Duplicate payment review" });
  await expect(dupPanel2).toBeVisible();
  await dupPanel2.getByLabel("Confirm recording a separate rent payment").check();
  await dupPanel2.getByLabel("Duplicate confirmation reason (required)").fill("Second check today");

  // Drop the committed duplicate-confirmed combined payment response!
  let droppedDup = false;
  await page.route(`**/api/leases/${f.lease.id}/combined-receipts`, async (route) => {
    if (route.request().method() === "POST" && !droppedDup) {
      droppedDup = true;
      await route.fetch();
      await route.abort("failed");
      return;
    }
    await route.continue();
  });
  await combinedForm2
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm2.getByRole("button", { name: "Save combined payment" }).click();
  await expect(combinedForm2).toContainText("Check committed outcome");

  // Reload page and recover the EXACT duplicate-confirmed attempt from OPS-001!
  await page.reload();
  const banner = page.getByRole("alert", { name: "Pending operation recovery" });
  await banner.getByRole("button", { name: "Check committed outcome" }).click();
  await expect(banner).toHaveCount(0);

  await page.goto(`/money?record=expectation&id=${elig.rentExpectationId}`);
  const fees = page.getByRole("region", { name: "Late fees for this rent period" });
  await expect(fees.locator(".late-fee-assessment-balances")).toContainText("Remaining USD 20.00");
});

test("re-review 716f99a regressions: Money reload blocks duplicate combined submission before reconciliation and locks inputs during in-flight duplicate check", async ({
  page,
  request,
}) => {
  const f = await createOverdueLeaseFixture(request);

  const pol = await post<Schemas["LateFeePolicyMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fee-policies`,
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      effectiveOn: f.start,
      endsOn: null,
      leaseTermId: null,
      ruleBasis: "Lease Section 5(b)",
      gracePeriodDays: 5,
      calculationBasis: "unpaid_rent_at_grace_end",
      formulaKind: "fixed_flat",
      flatAmountMinor: 5000,
      percentageBps: null,
      dailyAmountMinor: null,
      maxAccrualDays: null,
      perPeriodCapMinor: null,
      perPeriodMinMinor: null,
      minimumUnpaidThresholdMinor: 0,
      roundingMode: "half_up",
      appliesToProratedPeriods: false,
      supersedesPolicyVersionId: null,
      notes: null,
      operatorConfirmed: true,
    },
  );
  const prev = await post<Schemas["LateFeePreviewResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fees/preview`,
    { asOfDate: f.today, rentExpectationId: null, cursor: null },
  );
  const elig = prev.items.find((i) => i.eligibilityStatus === "eligible")!;
  const ass = await post<Schemas["LateFeeAssessmentMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/late-fee-assessments`,
    {
      expectedRevision: pol.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      rentExpectationId: elig.rentExpectationId,
      asOfDate: prev.asOfDate,
      previewFingerprint: elig.previewFingerprint!,
      operatorConfirmed: true,
      acknowledgeProcessingPayments: false,
      processingAcknowledgmentReason: null,
      internalNotes: null,
      replacesAssessmentId: null,
    },
  );

  // Record a $100.00 partial rent receipt on f.today so $100.00 triggers a duplicate check.
  await post(request, "/api/rent-receipts", {
    leaseId: f.lease.id,
    expectedRevision: ass.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amountMinor: 10000,
    currencyCode: "USD",
    allocations: [{ expectationId: elig.rentExpectationId, amountMinor: 10000 }],
    paymentMethodKind: "check",
    paymentMethodLabel: null,
    maskedReference: null,
    otherPaymentMethodNote: null,
    receivedByPartyId: null,
    replacesReceiptId: null,
    notes: null,
    duplicateConfirmed: false,
    duplicateReason: null,
  });

  // Open Money -> Record rent receipt workflow
  const moneyUrl = `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${elig.rentExpectationId}`;
  await page.goto(moneyUrl);
  await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();
  const combinedForm = page.getByRole("form", {
    name: "Record combined rent and late-fee payment",
  });

  // Finding 10: Hold the 409 duplicate response in flight and verify inputs are locked!
  let releaseDuplicate!: () => void;
  const dupHeld = new Promise<void>((resolve) => {
    releaseDuplicate = resolve;
  });
  let dupIntercepted = false;
  let combinedPostCount = 0;
  let dropCommitted = false;

  await page.route(`**/api/leases/${f.lease.id}/combined-receipts`, async (route) => {
    if (route.request().method() !== "POST") {
      await route.continue();
      return;
    }
    combinedPostCount += 1;
    if (!dupIntercepted) {
      dupIntercepted = true;
      await dupHeld;
      await route.continue();
      return;
    }
    if (dropCommitted) {
      dropCommitted = false;
      await route.fetch();
      await route.abort("failed");
      return;
    }
    await route.continue();
  });

  await combinedForm.getByLabel("Received date (required)").fill(f.today);
  await combinedForm.getByLabel("Rent subtotal USD (required)").fill("100.00");
  await combinedForm.getByLabel("Late fee subtotal USD (required)").fill("20.00");
  await combinedForm
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm.getByRole("button", { name: "Save combined payment" }).click();

  // While duplicate check is in flight, matching inputs MUST be disabled!
  await expect(combinedForm.getByLabel("Rent subtotal USD (required)")).toBeDisabled();
  await expect(combinedForm.getByLabel("Received date (required)")).toBeDisabled();
  await expect(combinedForm.getByLabel("Rent period (required)")).toBeDisabled();

  // Release the 409 duplicate response -> duplicate panel appears -> edit away clears it
  releaseDuplicate();
  const dupPanel = combinedForm.getByRole("region", { name: "Duplicate payment review" });
  await expect(dupPanel).toBeVisible();
  await expect(combinedForm.getByLabel("Rent subtotal USD (required)")).toBeEnabled();
  await combinedForm.getByLabel("Rent subtotal USD (required)").fill("150.00");
  await expect(dupPanel).toHaveCount(0);

  // Finding 7: Now drop the committed combined payment response from Money, push it beyond page 1
  // with 52 newer OPS-001 drafts, reload Money, and verify resubmission is STILL blocked until reconciled!
  dropCommitted = true;
  await combinedForm
    .getByRole("checkbox", {
      name: "I confirm the split between rent and late fees (required)",
      exact: true,
    })
    .check();
  await combinedForm.getByRole("button", { name: "Save combined payment" }).click();
  await expect(combinedForm).toContainText("Check committed outcome");
  expect(combinedPostCount).toBe(2);

  // Create 52 newer OPS-001 drafts so the unresolved combined payment is pushed onto page 2 (> 50 records)!
  for (let i = 0; i < 52; i += 1) {
    const resp = await request.put(`/api/operator/recovery/${crypto.randomUUID()}`, {
      data: {
        formKey: "task.create",
        schemaVersion: 1,
        sourceKind: null,
        sourceId: null,
        baseSourceRevision: null,
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
        payload: { title: `Draft ${i + 1}` },
      },
    });
    expect(resp.ok(), await resp.text()).toBe(true);
  }

  // First verify a failed OPS-001 lookup fails closed and blocks submission!
  let failRecoveryLookup = true;
  await page.route("**/api/operator/recovery*", async (route) => {
    if (route.request().method() === "GET" && failRecoveryLookup) {
      await route.fulfill({
        status: 503,
        json: { detail: { code: "operator_unavailable", message: "Recovery list unavailable" } },
      });
      return;
    }
    await route.continue();
  });

  await page.reload();
  const unavailableBanner = page.getByRole("alert", { name: "Pending operation recovery" });
  await expect(unavailableBanner).toContainText("Retry before saving another change.");
  await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();
  const blockedForm = page.getByRole("form", {
    name: "Record combined rent and late-fee payment",
  });
  await expect(blockedForm.getByRole("button", { name: "Save combined payment" })).toBeDisabled();

  // Restore OPS-001 lookup -> exhausts page 1 + page 2 -> finds the unresolved combined payment on page 2!
  failRecoveryLookup = false;
  await unavailableBanner.getByRole("button", { name: "Retry recovery check" }).click();
  await expect(unavailableBanner).toContainText("Record combined payment");
  await expect(blockedForm.getByRole("button", { name: "Save combined payment" })).toBeDisabled();
  await expect(blockedForm).toContainText("Check committed outcome");
  await expect(blockedForm.getByText("Confirm the split before saving.")).toHaveCount(0);

  // Reconcile the original page-2 attempt via OPS-001 -> no duplicate POST is dispatched!
  await blockedForm.getByRole("button", { name: "Check committed outcome" }).click();
  await expect(unavailableBanner).toHaveCount(0);
  const confirmation = page.getByRole("region", { name: "Combined payment saved", exact: true });
  await expect(confirmation.locator("dd")).toHaveText(["USD 150.00", "USD 20.00", "USD 170.00"]);
  await expect(
    confirmation.getByRole("navigation", { name: "Payment receipts" }).getByRole("link"),
  ).toHaveCount(2);
  expect(combinedPostCount).toBe(2);
});
