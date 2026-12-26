import { expect, test, type APIRequestContext, type Locator, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";
import { leaseExclusiveEnd } from "../src/shared/lease-dates";
import { formatDate } from "../src/shared/presentation";

type Schemas = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });
async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function get<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(path);
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function fixture(
  request: APIRequestContext,
  rentMonthsBack = 0,
  office = false,
  fixedTerm = false,
  termClauses: Record<string, unknown> = {},
  propertyName = "Slice52 home",
) {
  await post(request, "/__test__/lease-clock", { days: 0 });
  const property = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `${propertyName} ${crypto.randomUUID()}`,
    addressLine1: "10 Maple Street",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    ...(office
      ? {
          propertyType: "office",
          inventoryLayout: "office_suites",
          spaces: [{ displayName: "Suite 101" }, { displayName: "Suite 102" }],
        }
      : { propertyType: "single_family_home" }),
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerships: [
      {
        ownerKind: "client_owner",
        inlineParty: {
          partyKind: "individual",
          displayName: `Slice52 owner ${crypto.randomUUID()}`,
        },
      },
    ],
  });
  const today = property.effectiveLocalDate;
  const start = new Date(
    Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) - 1 - rentMonthsBack, 1),
  )
    .toISOString()
    .slice(0, 10);
  const through = new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) + 1, 0))
    .toISOString()
    .slice(0, 10);
  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    partyKind: "individual",
    displayName: `Slice52 tenant ${crypto.randomUUID()}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: property.spaces[0].id,
    leaseKind: office ? "commercial" : "residential",
    contractStartsOn: start,
    ...(fixedTerm && { contractEndsOn: leaseExclusiveEnd(through) }),
    occupancyStartsOn: today,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 100000,
      ...termClauses,
    },
    participants: [
      {
        tenantPartyId: tenant.id,
        participantRole: office ? "business_signatory" : "primary_tenant",
      },
    ],
  });
  await post(request, `/api/leases/${lease.id}/execute`, {
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: property.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: today,
  });
  return { property, tenant, lease, today, start, through, owner: property.ownerships[0].partyId! };
}
async function schedule(request: APIRequestContext, f: Awaited<ReturnType<typeof fixture>>) {
  return post<Schemas["SynchronizeResponse"]>(
    request,
    `/api/leases/${f.lease.id}/rent-expectations/synchronize`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: f.lease.terms[0].id,
      throughOn: f.through,
      scheduleAnchorOn: f.start,
    },
  );
}

test("failed Money directory read remains unavailable until an explicit successful retry", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await schedule(request, f);
  let unavailable = true;
  await page.route("**/api/rent-expectations?*", (route) =>
    unavailable
      ? route.fulfill({
          status: 503,
          json: { detail: { code: "finance_unavailable", message: "Temporarily unavailable" } },
        })
      : route.continue(),
  );
  await page.goto(`/money?leaseId=${f.lease.id}`);
  await expect(page.getByRole("alert")).toContainText("Money information is unavailable");
  await expect(page.getByText("No records match these filters.", { exact: true })).toHaveCount(0);
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(
    records.getByRole("link", {
      name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/,
    }),
  ).toHaveCount(0);
  await expect(records.getByText("USD 0.00", { exact: true })).toHaveCount(0);
  unavailable = false;
  await page.getByRole("button", { name: "Restart with these filters", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveCount(0);
  await expect(
    records
      .getByRole("link", { name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/ })
      .first(),
  ).toBeVisible();
  await expect(page.getByText("USD 1,000.00", { exact: true }).first()).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`leaseId=${f.lease.id}`));
});

test("money editing, category details, expenses and reporting use readable responsive sections", async ({
  page,
  request,
}, testInfo) => {
  test.slow();
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const paid = await expense(request, f);
  const cases = [
    {
      key: "category-create",
      url: "/money?workflow=finance.expense_category.create",
      region: "Create expense category",
    },
    {
      key: "category-edit",
      url: `/money?workflow=finance.expense_category.patch&target=${paid.categoryId}`,
      region: "Edit expense category",
    },
    {
      key: "category-detail",
      url: `/money?record=category&id=${paid.categoryId}`,
      region: "Money record",
    },
    { key: "expense-detail", url: `/money?record=expense&id=${paid.id}`, region: "Money record" },
    {
      key: "payment-create",
      url: `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${synced.items[0].id}`,
      region: "Record rent receipt",
    },
    {
      key: "reporting",
      url: `/money?tab=reporting&fromOn=${f.today}&throughOn=${f.today}&propertyState=all&propertyId=${f.property.id}`,
      region: "Money reporting",
    },
  ];
  for (const item of cases) {
    await page.goto(item.url);
    const region = page.getByRole("region", { name: item.region, exact: true });
    await expect(region).toBeVisible();
    await expect(
      region.getByText(/Review the displayed record and make an explicit change/),
    ).toHaveCount(0);
    if (item.key === "reporting")
      await expect(
        region.getByRole("region", { name: "Income & expenses totals", exact: true }),
      ).toBeVisible();
    if (item.key.startsWith("category-") && item.key !== "category-detail") {
      await expect(
        region.getByRole("region", { name: "Category details", exact: true }),
      ).toBeVisible();
      await expect(
        region.getByText("Displayed source revision:", { exact: false }),
      ).not.toBeVisible();
    }
    if (item.key === "payment-create") {
      for (const title of [
        "Payment received",
        "Apply payment to rent",
        "Receipt allocation totals",
      ])
        await expect(region.getByRole("region", { name: title, exact: true })).toBeVisible();
      await expect(region.getByLabel("Lease id (required)")).toHaveCount(0);
      await expect(
        region.getByText("Displayed source revision:", { exact: false }),
      ).not.toBeVisible();
    }
    if (item.key === "expense-detail") {
      await expect(
        region.getByRole("region", { name: "Expense summary", exact: true }),
      ).toContainText("Actual paid repair");
      await expect(
        region.getByRole("button", { name: "Record refund", exact: true }),
      ).toBeVisible();
      await expect(region.getByText(paid.id, { exact: true })).not.toBeVisible();
    }
    if (item.key === "category-detail")
      await expect(
        region.getByRole("button", { name: "Edit expense category", exact: true }),
      ).toBeVisible();
    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => {
        document.documentElement.dataset.theme = value;
      }, theme);
      for (const width of [1280, 390]) {
        await page.setViewportSize({ width, height: 900 });
        expect(await region.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
          true,
        );
        await region.screenshot({ path: testInfo.outputPath(`${item.key}-${theme}-${width}.png`) });
      }
    }
    await page.evaluate(axe.source);
    expect(
      await page.evaluate(
        async (name) =>
          (
            await window.axe.run(`section[aria-label="${name}"]`, {
              runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
            })
          ).violations.map((item) => item.id),
        item.region,
      ),
    ).toEqual([]);
  }
});
test("property-scoped Money shows a named link back to property details", async ({
  page,
  request,
}) => {
  const { property } = await fixture(request);
  await page.goto(`/money?propertyId=${property.id}`);
  const context = page.getByRole("region", { name: "Property context", exact: true });
  await expect(context).toContainText(property.addressLine1);
  const link = context.getByRole("link", {
    name: property.displayName,
    exact: true,
  });
  await expect(link).toHaveAttribute("href", `/properties/${property.id}/overview`);
  await link.click();
  await expect(
    page.getByRole("heading", { name: property.displayName, exact: true }),
  ).toBeVisible();
  for (const tab of ["rent", "expenses"]) {
    await page.goto(`/money?tab=${tab}&propertyId=${property.id}`);
    const clearFilters = page.getByRole("button", { name: "Clear filters", exact: true });
    await expect(clearFilters).toBeVisible();
    await expect(page.getByText("Showing this property’s records.", { exact: false })).toHaveCount(
      0,
    );
    await expect(page.getByRole("button", { name: "Remove property filter" })).toHaveCount(0);
    await clearFilters.click();
    await expect(page).toHaveURL(`/money?tab=${tab}`);
    await expect(context).toHaveCount(0);
  }
});

test("lease-filtered Money shows its property even without money records", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/money?leaseId=${f.lease.id}`);
  const context = page.getByRole("region", { name: "Property context", exact: true });
  await expect(
    context.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toHaveAttribute("href", `/properties/${f.property.id}/overview`);
  await expect(context).toContainText(f.property.addressLine1);
  await expect(page.getByText("Showing this lease’s records.", { exact: false })).toBeVisible();
  await expect(page.getByText(`leaseId: ${f.lease.id}`, { exact: false })).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "Rent views" })
    .getByRole("link", { name: "Scheduled checks", exact: true })
    .click();
  await expect(
    context.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Remove lease filter", exact: true }).click();
  await expect(context).toHaveCount(0);
});

test("lease-filtered Money can retry unavailable property context without clearing its lease", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  let unavailable = true;
  await page.route("**/api/money/property-contexts?*", (route) =>
    unavailable
      ? route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "Unavailable" }),
        })
      : route.continue(),
  );
  await page.goto(`/money?leaseId=${f.lease.id}`);
  const context = page.getByRole("region", { name: "Property context", exact: true });
  await expect(context.getByRole("alert")).toContainText("could not be loaded");
  unavailable = false;
  await context.getByRole("button", { name: "Retry", exact: true }).click();
  await expect(
    context.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toBeVisible();
  await expect(page).toHaveURL(new RegExp(`leaseId=${f.lease.id}`));
});

async function save(page: Page, title: string) {
  await test.step(title, async () => {
    await page
      .getByRole("group", { name: "Form actions", exact: true })
      .locator('button[type="submit"]')
      .click();
  });
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  if (await page.locator(".saved-item").count()) return;
  await expect(
    page.getByText("This is the original committed response.", { exact: true }),
  ).toBeVisible();
}
async function expense(
  request: APIRequestContext,
  f: Awaited<ReturnType<typeof fixture>>,
  payeeName = "Plumber",
) {
  const categories = await get<
    Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
  >(request, "/api/expense-categories");
  return post<Schemas["ExpenseMutationResponse"]>(request, "/api/expenses", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: f.property.id,
    categoryId: categories[0].id,
    payeeName,
    paidByKind: "local_operator",
    paidOn: f.today,
    amount: "120.01",
    currencyCode: "USD",
    description: "Actual paid repair",
  });
}
test("Money actions are visible buttons and open the selected workflow", async ({ page }) => {
  for (const [tab, label, formKey] of [
    ["expenses", "Record paid expense", "finance.expense.create"],
    ["categories", "Create expense category", "finance.expense_category.create"],
  ]) {
    await page.goto(`/money?tab=${tab}`);
    const actions = page.getByRole("navigation", { name: "Money actions", exact: true });
    await expect(actions).toBeVisible();
    await expect(actions.locator("xpath=ancestor::details")).toHaveCount(0);
    const button = actions.getByRole("button", { name: label, exact: true });
    await expect(button).toBeVisible();
    await button.click();
    await expect(page).toHaveURL(new RegExp(`workflow=${formKey.replaceAll(".", "\\.")}`));
  }
});

test("rent payment detail shows named context, exact allocations and retained void history", async ({
  page,
  request,
}, testInfo) => {
  const f = await fixture(request, 1);
  const synced = await schedule(request, f);
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    leaseId: f.lease.id,
    expectedRevision: synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amountMinor: 65000,
    currencyCode: "USD",
    paymentMethodKind: "bank_transfer",
    maskedReference: "Transfer **** 9876",
    notes: "Payment covers two rent periods",
    allocations: synced.items
      .slice(0, 2)
      .map((item, index) => ({ expectationId: item.id, amountMinor: index ? 30000 : 35000 })),
  });
  await page.goto(`/money?tab=rent&propertyId=${f.property.id}`);
  await page.getByText("Find a payment", { exact: true }).click();
  await page.getByLabel("Received from", { exact: true }).fill(f.today);
  await page.getByLabel("Received to", { exact: true }).fill(f.today);
  await page.getByLabel("Amount (USD)", { exact: true }).fill("650");
  await page.getByRole("button", { name: "Find payments", exact: true }).click();
  const match = page.locator(`a[href="/money?record=receipt&id=${receipt.id}"]`);
  await expect(match).toHaveCount(1);
  await match.click();
  const detail = page.getByRole("region", { name: "Money record", exact: true });
  await expect(detail.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();
  await expect(
    detail.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toBeVisible();
  const summary = detail.getByRole("region", { name: "Payment summary", exact: true });
  await expect(summary).toContainText("USD 650.00");
  await expect(summary).toContainText("Transfer **** 9876");
  await expect(summary).toContainText("Payment covers two rent periods");
  const table = detail.getByRole("table", { name: "Rent allocations", exact: true });
  await expect(table.getByRole("row")).toHaveCount(3);
  await expect(table).toContainText("USD 350.00");
  await expect(table).toContainText("USD 300.00");
  await expect(
    detail.getByRole("button", { name: "Void & replace payment", exact: true }),
  ).toBeVisible();
  await expect(detail.getByText(f.lease.id, { exact: true })).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true);
      await page.screenshot({
        path: testInfo.outputPath(`rent-payment-${theme}-${width}.png`),
        fullPage: true,
      });
      await page.evaluate(axe.source);
      expect(
        await page.evaluate(
          async () =>
            (
              await window.axe.run(".rent-detail", {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
              })
            ).violations,
        ),
      ).toEqual([]);
    }
  }
  await page.getByText("Printable receipt", { exact: true }).click();
  const printable = page.getByRole("region", { name: "Rent payment receipt" });
  await expect(printable).toContainText("USD 650.00");
  await expect(printable).not.toContainText("Payment covers two rent periods");
  await page.emulateMedia({ media: "print" });
  await expect(printable).toBeVisible();
  await expect(summary).toBeHidden();
  await page.emulateMedia({ media: "screen" });
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByText("Rent statement", { exact: true }).click();
  await page.getByLabel("Rent due from", { exact: true }).fill(f.start);
  await page.getByLabel("Rent due through", { exact: true }).fill(f.through);
  await page.getByRole("button", { name: "Prepare statement" }).click();
  const statement = page.getByRole("region", { name: "Rent statement" });
  await expect(statement).toContainText("USD 350.00");
  await expect(statement).toContainText("USD 300.00");
  await page.goto(`/money?record=receipt&id=${receipt.id}`);
  await post(request, `/api/rent-receipts/${receipt.id}/void`, {
    expectedRevision: receipt.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    voidReason: "Duplicate transfer entry",
  });
  await page.reload();
  await expect(summary).toContainText("This payment was voided.");
  await expect(summary).toContainText("Duplicate transfer entry");
  await expect(
    detail.getByRole("table", { name: "Original rent allocations", exact: true }),
  ).toBeVisible();
  await expect(
    detail.getByRole("button", { name: "Void & replace payment", exact: true }),
  ).toHaveCount(0);
  await expect(detail.getByRole("link", { name: "Record replacement rent receipt" })).toBeVisible();
  await detail
    .getByRole("link", {
      name: `${formatDate(synced.items[0].periodStartsOn)} – ${formatDate(synced.items[0].periodEndsOn)}`,
      exact: true,
    })
    .click();
  await expect(page).toHaveURL(new RegExp(`record=expectation&id=${synced.items[0].id}`));
});

test("Money lists present rent and expenses as readable cards", async ({ page, request }) => {
  const f = await fixture(request);
  await schedule(request, f);
  const paidExpense = await expense(request, f);
  await page.goto(`/money?tab=rent&leaseId=${f.lease.id}`);
  await expect(
    page
      .getByRole("navigation", { name: "Money views" })
      .getByRole("link", { name: "Rent", exact: true }),
  ).toHaveAttribute("aria-current", "page");
  const rent = page
    .getByRole("region", { name: "Rent records", exact: true })
    .getByRole("article")
    .first();
  await expect(
    rent.getByRole("heading", {
      name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/,
    }),
  ).toBeVisible();
  await expect(rent.getByText("Expected", { exact: true })).toBeVisible();
  await expect(rent.getByText("Payment timing", { exact: true })).toBeVisible();
  await expect(rent.getByText("USD 1,000.00", { exact: true }).first()).toBeVisible();
  await expect(rent.getByRole("link")).toHaveCount(1);
  await expect(rent.locator("time")).toBeVisible();
  await page.goto(`/money?tab=expenses&propertyId=${f.property.id}`);
  const propertyGroup = page
    .getByRole("region", { name: "Expenses records", exact: true })
    .getByRole("region", { name: f.property.displayName, exact: true });
  await expect(propertyGroup.getByRole("heading", { name: f.property.displayName })).toBeVisible();
  const card = propertyGroup.getByRole("article");
  const expenseTitle = card.getByRole("heading").getByRole("link", {
    name: `Plumber · ${formatDate(paidExpense.paidOn)}`,
    exact: true,
  });
  await expect(card.getByText("Property", { exact: true })).toHaveCount(0);
  await expect(card.getByText("USD 120.01", { exact: true }).first()).toBeVisible();
  await expect(expenseTitle).toHaveAttribute("href", `/money?record=expense&id=${paidExpense.id}`);
  await expect(expenseTitle.locator("time")).toHaveAttribute("datetime", paidExpense.paidOn);
  await expect(card.getByText("Paid to", { exact: true })).toHaveCount(0);
  await expect(card.getByText(formatDate(paidExpense.paidOn), { exact: true })).toHaveCount(1);
  const expenseBadge = card.locator("header .money-record-status");
  await expect(expenseBadge).toHaveText("Active");
  await expect(card.getByText("Lifecycle status", { exact: true })).toHaveCount(0);
  await post(request, `/api/expenses/${paidExpense.id}/void`, {
    expectedRevision: paidExpense.expenseRevision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    reason: "Incorrect expense entry",
  });
  await expense(request, f, "Electrician");
  await page.reload();
  const recordStatus = page.getByRole("combobox", { name: "Record status", exact: true });
  await expect(recordStatus.locator("option")).toHaveText(["Active", "Voided"]);
  await expect(page.getByRole("checkbox", { name: "Include voided history" })).toHaveCount(0);
  await expect(card.getByRole("heading")).toContainText("Electrician");
  await expect(expenseBadge).toHaveText("Active");
  await recordStatus.selectOption({ label: "Voided" });
  await expect(card).toHaveCount(1);
  await expect(expenseTitle).toHaveAttribute("href", `/money?record=expense&id=${paidExpense.id}`);
  await expect(expenseBadge).toHaveText("Voided");
  await expect(card.getByText("Lifecycle status", { exact: true })).toHaveCount(0);
  await recordStatus.selectOption({ label: "Active" });
  await expect(card.getByRole("heading")).toContainText("Electrician");
  await expect(expenseBadge).toHaveText("Active");
});

test("rent periods page independently by status and restore the focused suite card", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 2, true);
  const through = new Date(
    Date.UTC(Number(f.start.slice(0, 4)), Number(f.start.slice(5, 7)) + 5, 0),
  )
    .toISOString()
    .slice(0, 10);
  await schedule(request, { ...f, through });
  const secondSuite = f.property.spaces.find((space) => space.displayName === "Suite 102")!;
  const secondLease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: secondSuite.id,
    leaseKind: "commercial",
    contractStartsOn: f.start,
    occupancyStartsOn: f.today,
    initialTerm: {
      baseRentMinor: 105000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 105000,
    },
    participants: [{ tenantPartyId: f.tenant.id, participantRole: "business_signatory" }],
  });
  await post(request, `/api/leases/${secondLease.id}/execute`, {
    expectedLeaseRevision: secondLease.leaseRevision,
    expectedRevision: secondSuite.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: f.today,
  });
  await schedule(request, { ...f, lease: secondLease, through });
  await page.setViewportSize({ width: 390, height: 700 });
  await page.goto(`/money?tab=rent&propertyId=${f.property.id}&rentPage=${f.property.id}%3D1`);
  const group = page.getByRole("region", { name: f.property.displayName, exact: true });
  const overdue = group.getByRole("region", { name: "Overdue", exact: true });
  const upcoming = group.getByRole("region", { name: "Upcoming", exact: true });
  const overdueCards = overdue.getByRole("article");
  const upcomingCards = upcoming.getByRole("article");
  await expect(overdueCards).toHaveCount(3);
  await expect(upcomingCards).toHaveCount(3);
  await expect(overdue.getByRole("status")).toHaveText(/^Page 1 of /);
  await expect(upcoming.getByRole("status")).toHaveText(/^Page 1 of /);
  await expect(upcoming.getByRole("link", { name: /, Suite 101$/ }).first()).toBeVisible();
  await expect(upcoming.getByRole("link", { name: /, Suite 102$/ }).first()).toBeVisible();
  const firstOverdue = await overdueCards.allTextContents();
  const firstUpcoming = await upcomingCards.allTextContents();
  await upcoming.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(upcoming.getByRole("status")).toHaveText(/^Page 2 of /);
  expect(await overdueCards.allTextContents()).toEqual(firstOverdue);
  const secondUpcoming = await upcomingCards.allTextContents();
  expect(secondUpcoming).not.toEqual(firstUpcoming);
  await overdue.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(overdue.getByRole("status")).toHaveText(/^Page 2 of /);
  expect(await overdueCards.allTextContents()).not.toEqual(firstOverdue);
  expect(await upcomingCards.allTextContents()).toEqual(secondUpcoming);
  const card = upcomingCards.filter({ hasText: "Suite 101" }).first();
  await expect(card.getByText("Suite 101", { exact: true })).toBeVisible();
  await expect(card.locator(".rent-card-amount")).toContainText("Still due USD 1,000.00");
  const trigger = card.getByRole("link");
  const period = await trigger.innerText();
  const returnUrl = page.url();
  await trigger.scrollIntoViewIfNeeded();
  await trigger.click();
  const detail = page.getByRole("region", { name: "Money record", exact: true });
  await expect(detail.getByRole("heading", { name: period, exact: true })).toBeVisible();
  await expect(detail.getByText("Suite 101", { exact: true })).toBeVisible();
  const balance = page.getByRole("region", { name: "Rent balance", exact: true });
  await expect(balance.getByRole("button", { name: "Record payment", exact: true })).toBeEnabled();
  await expect(balance.getByRole("link", { name: "Void rent expectation" })).toBeHidden();
  await balance.getByText("More actions", { exact: true }).click();
  await expect(balance.getByRole("link", { name: "Void rent expectation" })).toBeVisible();
  await page.getByRole("link", { name: "Back to rent" }).click();
  await expect(page).toHaveURL(returnUrl);
  await expect(upcoming.getByRole("status")).toHaveText(/^Page 2 of /);
  await expect(overdue.getByRole("status")).toHaveText(/^Page 2 of /);
  const restored = upcoming.getByRole("link", { name: `${period}, Suite 101`, exact: true });
  await expect(restored).toBeFocused();
  await expect(restored).toBeInViewport();
});

test("overdue rent shows property-local timing and keeps a linked follow-up", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 1);
  const { items } = await schedule(request, f);
  const overdue = items[0];
  await page.goto(`/money?tab=rent&propertyId=${f.property.id}`);
  await page.getByRole("combobox", { name: "Due status", exact: true }).selectOption("overdue");
  await expect(page).toHaveURL(/dueBand=overdue/);
  const bucket = page.getByRole("region", { name: "Overdue", exact: true });
  const link = bucket.locator(`a[href="/money?record=expectation&id=${overdue.id}"]`);
  await expect(link).toBeVisible();
  await expect(bucket.getByText(/days? overdue/).first()).toBeVisible();
  await link.click();
  const follow = page.getByRole("region", { name: "Rent follow-up" });
  await expect(follow.getByRole("link", { name: "Log a conversation" })).toHaveAttribute(
    "href",
    new RegExp(`entityType=rent_expectation&entityId=${overdue.id}`),
  );
  await follow.getByRole("link", { name: "Add follow-up task" }).click();
  await page.getByRole("textbox", { name: "Title", exact: true }).fill("Check in on overdue rent");
  await save(page, "Create task");
  await page.goto(`/money?record=expectation&id=${overdue.id}`);
  await expect(follow.getByRole("link", { name: "Check in on overdue rent" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Rent balance" })).toContainText("USD 1,000.00");
  await follow.getByRole("link", { name: "Log a conversation" }).click();
  await page.getByLabel("Subject (required)").fill("Spoke about overdue rent");
  await page
    .getByRole("textbox", { name: "Message / notes (required)", exact: true })
    .fill("Tenant will call back with an update.");
  await page
    .getByRole("searchbox", { name: "Add existing participant" })
    .fill(f.tenant.displayName);
  await page.getByRole("button", { name: `+ ${f.tenant.displayName}`, exact: true }).click();
  await save(page, "Create conversation");
  await page.goto(`/money?record=expectation&id=${overdue.id}`);
  await expect(follow.getByRole("link", { name: "Spoke about overdue rent" })).toBeVisible();
});

test("rent duplicate review opens the matching receipt without losing payment input", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const period = synced.items[0];
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    receivedOn: f.today,
    amountMinor: 10000,
    currencyCode: "USD",
    paymentMethodKind: "cash",
    leaseId: f.lease.id,
    allocations: [{ expectationId: period.id, amountMinor: 10000 }],
    expectedRevision: synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${period.id}`,
  );
  const amount = page.getByLabel("Amount (USD)", { exact: true });
  await amount.fill("100");
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page.getByRole("button", { name: "Record rent receipt", exact: true }).click();
  const review = page.getByRole("region", { name: "Duplicate payment review" });
  await expect(
    review.getByRole("link", { name: "View receipt (opens in a new tab)" }),
  ).toHaveAttribute("href", `/money?record=receipt&id=${receipt.id}`);
  await review.getByRole("checkbox").check();
  await amount.fill("125");
  await expect(review).toHaveCount(0);
  await expect(amount).toHaveValue("125");
});

test("former receipt list opens Rent periods without carrying its filters", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto("/money?tab=receipts&status=voided&cursor=old-receipt-page");
  await expect(page).toHaveURL(/\/money\?tab=rent$/);
  const tabs = page.getByRole("navigation", { name: "Rent views" });
  await expect(tabs.getByRole("link", { name: "Rent periods", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await expect(tabs.getByRole("link", { name: "Received rent", exact: true })).toHaveCount(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

test("Money groups the current page by named properties with one batch lookup", async ({
  page,
  request,
}) => {
  // Keep the two grouping fixtures on the first alphabetically paged Rent
  // results even when prior tests have left other properties in the workspace.
  const first = await fixture(request, 0, false, false, {}, "A grouping property"),
    second = await fixture(request, 0, false, false, {}, "B grouping property");
  for (const f of [first, second]) {
    const synced = await schedule(request, f);
    await expense(request, f);
    await post(request, "/api/rent-receipts", {
      expectedRevision: synced.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      leaseId: f.lease.id,
      receivedOn: f.today,
      amountMinor: 100,
      currencyCode: "USD",
      paymentMethodKind: "cash",
      allocations: [{ expectationId: synced.items[0].id, amountMinor: 100 }],
    });
  }
  const lookups: string[] = [],
    individualReads: string[] = [];
  page.on("request", (entry) => {
    const path = new URL(entry.url()).pathname;
    if (path === "/api/money/property-contexts") lookups.push(entry.url());
    if (/^\/api\/(properties|leases)\/[^/]+$/.test(path)) individualReads.push(entry.url());
  });
  for (const tab of ["rent", "expenses"]) {
    await page.goto(`/money?tab=${tab}`);
    for (const f of [first, second]) {
      const group = page.getByRole("region", { name: f.property.displayName, exact: true });
      await expect(
        group.getByRole("heading", { name: f.property.displayName, exact: true }),
      ).toBeVisible();
      await expect(group.getByRole("article").first()).toBeVisible();
      await expect(
        group.getByRole("link", { name: f.property.displayName, exact: true }),
      ).toHaveAttribute("href", `/properties/${f.property.id}/overview`);
    }
    const names = await page.locator(".money-property-group-heading h3").allTextContents();
    expect(names).toEqual([...names].sort((left, right) => left.localeCompare(right)));
    expect(lookups).toHaveLength(tab === "rent" ? 0 : 1);
    expect(individualReads).toHaveLength(0);
  }
  await page.goto("/money?tab=categories");
  await expect(
    page.getByRole("heading", { name: "Shared expense categories", exact: true }),
  ).toBeVisible();
  expect(lookups).toHaveLength(1);
});

test("Money follows a ledger cursor only when the operator requests the next results", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const first = await expense(request, f, "First page");
  const second = await expense(request, f, "Next page");
  const reads: (string | null)[] = [];
  await page.route("**/api/expenses?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const cursor = params.get("cursor");
    expect(params.get("pageSize")).toBe("24");
    reads.push(cursor);
    return route.fulfill({
      json: cursor
        ? { items: [second], nextCursor: null }
        : { items: [first], nextCursor: "next-expenses" },
    });
  });
  await page.goto(`/money?tab=expenses&propertyId=${f.property.id}`);
  await expect(page.getByRole("link", { name: /^First page/ })).toBeVisible();
  expect(reads).toEqual([null]);
  await page.getByRole("button", { name: "Next results" }).click();
  await expect(page.getByRole("link", { name: /^Next page/ })).toBeVisible();
  expect(reads).toEqual([null, "next-expenses"]);
});

test("Money pages expenses independently by property, three at a time", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const second = await fixture(request);
  for (const property of [f, second]) {
    for (const name of ["Zulu", "Bravo", "Charlie", "Alpha"]) {
      await expense(request, property, name);
    }
  }
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/money?tab=expenses");
  const group = page.getByRole("region", { name: f.property.displayName });
  const cards = group.locator("article h4");
  const grid = group.locator(".money-record-list");
  const otherCards = page
    .getByRole("region", { name: second.property.displayName })
    .locator("article h4");
  const firstPagePayees = ["Alpha", "Bravo", "Charlie"];
  const firstPageTitles = firstPagePayees.map((payee) => `${payee} · ${formatDate(f.today)}`);
  const otherPageTitles = firstPagePayees.map((payee) => `${payee} · ${formatDate(second.today)}`);
  await expect(cards).toHaveText(firstPageTitles);
  await expect(otherCards).toHaveText(otherPageTitles);
  const columnCount = () =>
    grid.evaluate((element) => getComputedStyle(element).gridTemplateColumns.split(" ").length);
  expect(await columnCount()).toBe(3);
  const cardWidth = (await grid.locator("article").first().boundingBox())?.width;
  await group.getByRole("button", { name: "Next page" }).click();
  await expect(cards).toHaveText([`Zulu · ${formatDate(f.today)}`]);
  expect((await grid.locator("article").first().boundingBox())?.width).toBe(cardWidth);
  await expect(otherCards).toHaveText(otherPageTitles);
  await expect(group.getByRole("button", { name: "Next page" })).toBeDisabled();
  await group.getByRole("button", { name: "Previous page" }).click();
  await expect(cards).toHaveText(firstPageTitles);
  await page.setViewportSize({ width: 1024, height: 900 });
  expect(await columnCount()).toBe(2);
  await page.setViewportSize({ width: 390, height: 900 });
  expect(await columnCount()).toBe(1);
});

async function ownerReport(
  request: APIRequestContext,
  f: Awaited<ReturnType<typeof fixture>>,
  amount = 40000,
) {
  return post<Schemas["OwnerRentReportMutationResponse"]>(request, "/api/owner-rent-reports", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    ownerPartyId: f.owner,
    receivedOn: f.today,
    amountMinor: amount,
    paymentMethodKind: "bank_transfer",
    reportedAtUtc: new Date().toISOString(),
  });
}
async function upload(request: APIRequestContext, entityType: string, id: string) {
  const response = await request.post("/api/files", {
    multipart: {
      entity_type: entityType,
      entity_id: id,
      purpose: "supporting_document",
      idempotency_key: crypto.randomUUID(),
      file: {
        name: "payment.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Retained payment evidence"),
      },
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
}

test("paid Expense creation selects Property Space Provider and a Party payer without duplicating spending", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const second = await fixture(request);
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: { partyKind: "organization", displayName: `Expense Provider ${f.property.id}` },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const categories = await get<
    Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
  >(request, "/api/expense-categories");
  await page.goto("/money?workflow=finance.expense.create");
  await page
    .getByRole("combobox", { name: "Property (required)", exact: true })
    .selectOption(f.property.id);
  await page
    .getByRole("combobox", { name: "Space (optional)", exact: true })
    .selectOption(f.property.spaces[0].id);
  await page
    .getByLabel("Saved provider (optional)", { exact: true })
    .fill(provider.party.displayName);
  await page
    .getByRole("button", { name: `Use ${provider.party.displayName}`, exact: true })
    .click();
  await page.getByLabel("Category (required)").selectOption(categories[0].id);
  await expect(page.getByLabel("Paid on (required)")).toHaveValue(f.today);
  await page.getByLabel("Amount (USD) (required)").fill("101.03");
  await page.getByLabel("Description (required)").fill("Already paid provider repair");
  await page.getByLabel("Paid by", { exact: true }).selectOption(f.owner);
  await save(page, "Record paid expense");
  await expect(page.getByRole("link", { name: "Add expense evidence", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to expense", exact: true }).click();
  const items = (
    await get<Schemas["ExpensePageResponse"]>(request, `/api/expenses?propertyId=${f.property.id}`)
  ).items;
  expect(items).toHaveLength(1);
  expect(items[0].providerPartyId).toBe(provider.party.id);
  expect(items[0].paidByPartyId).toBe(f.owner);
  expect(items[0].spaceId).toBe(f.property.spaces[0].id);
  await expense(request, f, "Unlinked merchant");
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(`/money?tab=expenses&propertyId=${f.property.id}`);
  const expenseFiltersButton = page.getByRole("button", { name: /^Expense filters/ });
  await expect(expenseFiltersButton).toHaveText("Expense filters (1)");
  await expect(page.getByRole("button", { name: "Remove Property filter" })).toBeVisible();
  await expenseFiltersButton.click();
  const expenseDialog = page.getByRole("dialog", { name: "Expense filters" });
  const moreFilters = expenseDialog.getByText(/^More filters/, { exact: false });
  const providerFilter = expenseDialog.getByRole("combobox", { name: "Provider", exact: true });
  const categoryFilter = expenseDialog.getByRole("combobox", { name: "Category", exact: true });
  const spaceFilter = expenseDialog.getByRole("combobox", {
    name: "Home, unit or suite",
    exact: true,
  });
  const payerFilter = expenseDialog.getByRole("combobox", { name: "Payer", exact: true });
  const paidBy = expenseDialog.getByRole("combobox", { name: "Paid by", exact: true });
  const directory = page.getByRole("region", { name: "Expenses records", exact: true });
  await expect(providerFilter).toBeHidden();
  await moreFilters.focus();
  await moreFilters.press("Enter");
  await expect(providerFilter).toBeVisible();
  await expect(directory.getByRole("article")).toHaveCount(2);
  await spaceFilter.selectOption({ label: f.property.spaces[0].displayName });
  await expect(directory.getByRole("article")).toHaveCount(1);
  await expect(directory).toContainText("USD 101.03");
  const owner = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${f.owner}`,
  );
  await payerFilter.selectOption({ label: owner.displayName });
  await expect(page).toHaveURL(new RegExp(`paidByPartyId=${f.owner}`));
  await paidBy.selectOption("local_operator");
  await expect(page).not.toHaveURL(/paidByPartyId=/);
  await expect(payerFilter).toBeDisabled();
  await paidBy.selectOption("party");
  await payerFilter.selectOption({ label: owner.displayName });
  await providerFilter.selectOption({ label: provider.party.displayName });
  await expect(directory.getByRole("article")).toHaveCount(1);
  await expect(directory).toContainText("USD 101.03");
  await categoryFilter.selectOption({ label: categories[1].displayName });
  await expect(directory.getByText("No records match these filters.")).toBeVisible();
  await categoryFilter.selectOption({ label: categories[0].displayName });
  await expect(directory).toContainText("USD 101.03");
  await expenseDialog.getByLabel("Date paid from", { exact: true }).fill(f.today);
  await expenseDialog.getByLabel("Date paid to", { exact: true }).fill(f.today);
  await expenseDialog
    .getByRole("combobox", { name: "Evidence", exact: true })
    .selectOption("false");
  await expect(moreFilters).toHaveText("More filters · 4 active");
  await moreFilters.click();
  await expect(providerFilter).toBeHidden();
  await expenseDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(expenseDialog).toBeHidden();
  await expect(page).toHaveURL(/hasEvidence=false/);
  await expect(page).toHaveURL(new RegExp(`providerPartyId=${provider.party.id}`));
  await expect(page).toHaveURL(new RegExp(`categoryId=${categories[0].id}`));
  await expect(page).toHaveURL(new RegExp(`spaceId=${f.property.spaces[0].id}`));
  await expect(directory).toContainText("USD 101.03");
  await expect(directory).toContainText(f.property.displayName);
  await page.reload();
  await page.getByRole("button", { name: /^Expense filters/ }).click();
  await expect(moreFilters).toHaveText("More filters · 4 active");
  if (!(await spaceFilter.isVisible())) await moreFilters.click();
  await expect(spaceFilter.locator("option:checked")).toHaveText(f.property.spaces[0].displayName);
  await expect(payerFilter.locator("option:checked")).toHaveText(owner.displayName);
  await expenseDialog
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption(second.property.id);
  await expect(page).not.toHaveURL(/spaceId=/);
  await expect(page).toHaveURL(new RegExp(`categoryId=${categories[0].id}`));
  await expenseDialog.getByRole("button", { name: "Done", exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

test("Expense property dropdown includes properties beyond the first page", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const firstPage = Array.from({ length: 100 }, (_, index) => ({
    id: crypto.randomUUID(),
    displayName: `First page property ${index + 1}`,
    status: "active",
  }));
  const omitted = { id: f.property.id, displayName: f.property.displayName, status: "active" };
  await page.route("**/api/operator/properties?*", (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    return route.fulfill({
      json: {
        items: cursor ? [omitted] : firstPage,
        nextCursor: cursor ? null : "more-properties",
      },
    });
  });
  const selected = page.getByRole("combobox", { name: "Property", exact: true });
  await page.goto(`/money?tab=expenses&propertyId=${omitted.id}`);
  await expect(selected.locator("option:checked")).toHaveText(omitted.displayName);
  await selected.selectOption("");
  await expect(page.getByRole("searchbox", { name: "Find a property", exact: true })).toHaveCount(
    0,
  );
  await expect(selected.getByRole("option", { name: omitted.displayName })).toBeAttached();
  await selected.selectOption(omitted.id);
  await expect(page).toHaveURL(new RegExp(`propertyId=${omitted.id}`));
});

test("likely duplicate Expenses require explicit separate-payment review", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const item = await expense(request, f, "First merchant");
  const other = await expense(request, f, "Second merchant");
  let creates = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && new URL(request.url()).pathname === "/api/expenses")
      creates++;
  });
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${f.property.id}`);
  await page.getByLabel("Category (required)").selectOption(item.categoryId);
  await page.getByLabel("Paid on (required)").fill(item.paidOn);
  await page.getByLabel("Amount (USD) (required)").fill(item.amount);
  await page.getByLabel("Merchant / payee name (required)", { exact: true }).fill(item.payeeName);
  await page.getByLabel("Description (required)").fill(item.description);
  await page.getByRole("button", { name: "Record paid expense", exact: true }).click();
  const candidates = page.getByRole("region", { name: "Possible duplicate expenses", exact: true });
  await expect(
    candidates.getByRole("link", { name: "Open existing expense", exact: true }),
  ).toHaveAttribute("href", `/money?record=expense&id=${item.id}`);
  expect(
    (
      await get<Schemas["ExpensePageResponse"]>(
        request,
        `/api/expenses?propertyId=${f.property.id}`,
      )
    ).items,
  ).toHaveLength(2);
  expect(creates).toBe(0);
  await candidates.getByRole("button", { name: "Record separately", exact: true }).click();
  await page.getByLabel("Merchant / payee name (required)", { exact: true }).fill(other.payeeName);
  await expect(candidates).toHaveCount(0);
  await page.getByRole("button", { name: "Record paid expense", exact: true }).click();
  await expect(candidates.getByRole("link", { name: "Open existing expense" })).toHaveAttribute(
    "href",
    `/money?record=expense&id=${other.id}`,
  );
  expect(creates).toBe(0);
  await candidates.getByRole("button", { name: "Record separately", exact: true }).click();
  // Another writer commits a new match after this form's preflight.
  await page.route(
    "**/api/expenses",
    async (route) => {
      if (route.request().method() === "POST") {
        const input = route.request().postDataJSON() as Schemas["ExpenseInput"];
        await post(request, "/api/expenses", {
          ...input,
          idempotencyKey: crypto.randomUUID(),
          description: "Separate payment recorded in another tab",
        });
      }
      await route.continue();
    },
    { times: 1 },
  );
  const rejected = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/expenses" &&
      response.request().method() === "POST" &&
      response.status() === 409,
  );
  await page.getByRole("button", { name: "Record paid expense", exact: true }).click();
  await rejected;
  await expect(candidates.getByRole("link", { name: "Open existing expense" })).toHaveCount(2);
  await candidates.getByRole("button", { name: "Record separately", exact: true }).click();
  await save(page, "Record paid expense");
  expect(
    (
      await get<Schemas["ExpensePageResponse"]>(
        request,
        `/api/expenses?propertyId=${f.property.id}`,
      )
    ).items,
  ).toHaveLength(4);
  expect(creates).toBe(2);
});

test("Maintenance expense duplicate review resets when the merchant changes", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const first = await expense(request, f, "First repair merchant");
  const second = await expense(request, f, "Second repair merchant");
  const issue = await post<Schemas["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
    propertyId: f.property.id,
    summary: "Completed repair",
    description: "Payment for completed repair",
    category: "plumbing",
    priority: "normal",
    reporter: { role: "manager", subjectKind: "local_operator" },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/maintenance?workflow=maintenance.expense.link&target=${issue.id}`);
  await page.getByLabel("Category (required)", { exact: true }).selectOption(first.categoryId);
  await page.getByLabel("Paid on (required)", { exact: true }).fill(first.paidOn);
  await page.getByLabel("Amount (USD) (required)", { exact: true }).fill(first.amount);
  const merchant = page.getByLabel("Merchant / payee name (required)", { exact: true });
  await merchant.fill(first.payeeName);
  const savePayment = page.getByRole("button", { name: "Record & link expense", exact: true });
  const candidates = page.getByRole("region", { name: "Possible duplicate expenses", exact: true });
  await savePayment.click();
  await expect(candidates.getByRole("link", { name: "Open existing expense" })).toHaveAttribute(
    "href",
    `/money?record=expense&id=${first.id}`,
  );
  await candidates.getByRole("button", { name: "Record separately", exact: true }).click();
  await merchant.fill(second.payeeName);
  await expect(candidates).toHaveCount(0);
  await savePayment.click();
  await expect(candidates.getByRole("link", { name: "Open existing expense" })).toHaveAttribute(
    "href",
    `/money?record=expense&id=${second.id}`,
  );
  await candidates.getByRole("button", { name: "Record separately", exact: true }).click();
  await savePayment.click();
  await expect(page).toHaveURL(`/maintenance?record=issue&id=${issue.id}`);
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${issue.id}`,
  );
  const expenses = await get<Schemas["ExpensePageResponse"]>(
    request,
    `/api/expenses?propertyId=${f.property.id}`,
  );
  expect(expenses.items).toHaveLength(3);
  expect(current.expenseLinks).toHaveLength(1);
  expect(current.expenseLinks[0].expenseId).not.toBe(second.id);
});

for (const interrupted of [
  "payment never sent",
  "terminal rejection",
  "link rejected",
  "link response lost",
  "payment response lost",
  "issue revision changed",
] as const) {
  test(`Maintenance expense resumes after reload when ${interrupted}`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request);
    const categories = await get<
      Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
    >(request, "/api/expense-categories");
    const issue = await post<Schemas["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
      propertyId: f.property.id,
      summary: "Repair payment to recover",
      description: "Payment for completed repair",
      category: "plumbing",
      priority: "normal",
      reporter: { role: "manager", subjectKind: "local_operator" },
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
    const workflow = `/maintenance?workflow=maintenance.expense.link&target=${issue.id}`;
    const linksPath = `/api/maintenance-issues/${issue.id}/expense-links`;
    let paymentRequests = 0;
    let linkRequests = 0;
    await page.route("**/api/expenses", async (route) => {
      if (route.request().method() !== "POST") return route.continue();
      paymentRequests += 1;
      if (interrupted === "payment never sent" && paymentRequests === 1)
        return route.abort("failed");
      if (interrupted === "payment response lost" && paymentRequests === 1) {
        expect((await route.fetch()).status()).toBe(201);
        return route.abort("failed");
      }
      await route.continue();
    });
    await page.route(`**${linksPath}`, async (route) => {
      linkRequests += 1;
      if (interrupted === "terminal rejection")
        return route.fulfill({ status: 400, json: { detail: "Expense no longer eligible." } });
      if (linkRequests === 1 && ["link rejected", "issue revision changed"].includes(interrupted))
        return route.fulfill({ status: 503, json: { detail: "Link temporarily unavailable." } });
      if (linkRequests === 1 && interrupted === "link response lost") {
        expect((await route.fetch()).ok()).toBe(true);
        return route.abort("failed");
      }
      await route.continue();
    });

    await page.goto(workflow);
    await page.getByLabel("Category (required)", { exact: true }).selectOption(categories[0].id);
    await page.getByLabel("Paid on (required)", { exact: true }).fill(f.today);
    await page.getByLabel("Amount (USD) (required)", { exact: true }).fill("120.01");
    await page
      .getByLabel("Merchant / payee name (required)", { exact: true })
      .fill("Repair merchant");
    await page.getByRole("button", { name: "Record & link expense", exact: true }).click();
    const recovery = page.getByRole("region", { name: "Resume linking a payment" });
    await expect(recovery.getByRole("alert")).toBeVisible();

    const expensesPath = `/api/expenses?propertyId=${f.property.id}`;
    if (interrupted === "payment never sent") {
      await page.reload();
      await recovery.getByText("Check recorded payment").click();
      await recovery.getByText("Retry original payment").click();
      await expect(page).toHaveURL(`/maintenance?record=issue&id=${issue.id}`);
      expect((await get<Schemas["ExpensePageResponse"]>(request, expensesPath)).items).toHaveLength(
        1,
      );
      expect(paymentRequests).toBe(2);
      return;
    }
    if (interrupted === "terminal rejection") {
      await page.reload();
      await recovery.getByText("Close without linking").click();
      await page.goto(workflow);
      await expect(recovery).toHaveCount(0);
      expect((await get<Schemas["ExpensePageResponse"]>(request, expensesPath)).items).toHaveLength(
        1,
      );
      return;
    }
    const saved = (await get<Schemas["ExpensePageResponse"]>(request, expensesPath)).items;
    expect(saved).toHaveLength(1);
    if (interrupted === "issue revision changed")
      await post(request, `/api/maintenance-issues/${issue.id}/start`, {
        expectedRevision: issue.revision,
        idempotencyKey: crypto.randomUUID(),
      });
    await page.reload();
    await expect(recovery).toBeVisible();
    await expect(page.getByLabel("Amount (USD) (required)", { exact: true })).toHaveCount(0);
    if (interrupted !== "payment response lost")
      await expect(recovery.getByRole("link", { name: "View recorded expense" })).toHaveAttribute(
        "href",
        `/money?record=expense&id=${saved[0].id}`,
      );
    await recovery
      .getByRole("button", {
        name:
          interrupted === "payment response lost"
            ? "Check recorded payment"
            : "Retry linking recorded payment",
        exact: true,
      })
      .click();
    if (interrupted === "issue revision changed") {
      await expect(recovery.getByRole("alert")).toHaveText(
        "The issue changed. Try linking the recorded payment again.",
      );
      await recovery.getByRole("button", { name: "Retry linking recorded payment" }).click();
    }
    await expect(page).toHaveURL(`/maintenance?record=issue&id=${issue.id}`);
    const current = await get<Schemas["IssueResponse"]>(
      request,
      `/api/maintenance-issues/${issue.id}`,
    );
    expect(current.expenseLinks.map((link) => link.expenseId)).toEqual([saved[0].id]);
    expect((await get<Schemas["ExpensePageResponse"]>(request, expensesPath)).items).toHaveLength(
      1,
    );
    expect(paymentRequests).toBe(1);
    expect(linkRequests).toBe(
      interrupted === "issue revision changed"
        ? 3
        : interrupted === "payment response lost"
          ? 1
          : 2,
    );
    await page.goto(workflow);
    await expect(recovery).toHaveCount(0);
  });
}

test("Expense duplicate refunds require acknowledgment and show the new balance", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const item = await expense(request, f);
  const first = await post<
    Schemas["app__modules__finance__api__expense_router__RefundMutationResponse"]
  >(request, `/api/expenses/${item.id}/refunds`, {
    expectedRevision: item.expenseRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amount: "20.00",
    currencyCode: "USD",
  });
  await page.goto(`/money?workflow=finance.expense_refund.create&target=${item.id}`);
  await expect(page.getByLabel("Received on (required)")).toHaveValue(f.today);
  const amount = page.getByLabel("Refund amount (USD) (required)");
  const saveRefund = page.getByRole("button", { name: "Record expense refund", exact: true });
  await amount.fill("20");
  await expect(
    page.getByRole("region", { name: "Matching refunds" }).getByRole("link"),
  ).toHaveAttribute("href", new RegExp(first.id));
  await expect(page.getByRole("region", { name: "Refund impact" })).toContainText("USD 80.01");
  await expect(saveRefund).toBeDisabled();
  const confirmed = page.getByLabel("I confirm this is a separate refund");
  await confirmed.check();
  await amount.fill("21");
  await amount.fill("20");
  await expect(confirmed).not.toBeChecked();
  await confirmed.check();
  await save(page, "Record expense refund");
  await expect(page.getByRole("link", { name: "View recorded refund" })).toBeVisible();
  const saved = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(saved.activeRefundedAmount).toBe("40.00");
  expect(saved.refunds).toHaveLength(2);
});

test("Expense refund review refreshes after a concurrent matching refund", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const item = await expense(request, f);
  const path = `/api/expenses/${item.id}/refunds`;
  await page.goto(`/money?workflow=finance.expense_refund.create&target=${item.id}`);
  await page.getByLabel("Refund amount (USD) (required)").fill("20");
  await post(request, path, {
    expectedRevision: item.expenseRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amount: "20.00",
    currencyCode: "USD",
  });
  const saveRefund = page.getByRole("button", { name: "Record expense refund", exact: true });
  await saveRefund.click();
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await page
    .getByRole("button", { name: "Keep my edits with this reviewed revision", exact: true })
    .click();
  await expect(page.getByRole("region", { name: "Matching refunds" })).toBeVisible();
  await expect(saveRefund).toBeDisabled();
  await page.getByLabel("I confirm this is a separate refund").check();
  await save(page, "Record the separate refund");
  const saved = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(saved.activeRefundedAmount).toBe("40.00");
});

test("Expense paid date follows the property calendar until edited", async ({ page, request }) => {
  const first = await fixture(request);
  const second = await fixture(request);
  const otherDate = new Date(`${first.today}T12:00:00Z`);
  otherDate.setUTCDate(otherDate.getUTCDate() + 1);
  const dateInOtherZone = otherDate.toISOString().slice(0, 10);
  await page.route(`**/api/properties/${second.property.id}`, async (route) => {
    const response = await route.fetch();
    const property =
      (await response.json()) as Schemas["app__modules__portfolio__api__router__PropertyResponse"];
    await route.fulfill({
      response,
      json: { ...property, effectiveLocalDate: dateInOtherZone, timeZone: "America/New_York" },
    });
  });
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${first.property.id}`);
  const paidOn = page.getByLabel("Paid on (required)", { exact: true });
  const property = page.getByLabel("Property (required)", { exact: true });
  await expect(paidOn).toHaveValue(first.today);
  await property.selectOption(second.property.id);
  await expect(paidOn).toHaveValue(dateInOtherZone);
  await page.getByLabel("Paid by", { exact: true }).selectOption(second.owner);
  await paidOn.fill("2025-01-01");
  await expect(page.getByLabel("Paid by", { exact: true })).toHaveValue("");
  await property.selectOption(first.property.id);
  await expect(paidOn).toHaveValue("2025-01-01");
});

test("Expense category setup restores the draft and selects the new category", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${f.property.id}`);
  await page.getByLabel("Description (required)").fill("Retained description");
  await page.getByRole("button", { name: "Add a category", exact: true }).click();
  const category = `Repair materials ${crypto.randomUUID().slice(0, 8)}`;
  await page.getByLabel("Display name (required)").fill(category);
  await save(page, "Create expense category");
  await page.getByRole("link", { name: "Return to expense draft", exact: true }).click();
  await expect(page.getByLabel("Description (required)")).toHaveValue("Retained description");
  await expect(page.getByLabel("Category (required)").locator("option:checked")).toHaveText(
    category,
  );
});

test("Expense replacement can retain a file and atomically take over the issue link", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const original = await expense(request, f);
  const issue = await post<Schemas["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
    propertyId: f.property.id,
    summary: "Repair with a corrected payment",
    description: "Repair",
    category: "plumbing",
    priority: "normal",
    reporter: { role: "manager", subjectKind: "local_operator" },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, `/api/maintenance-issues/${issue.id}/expense-links`, {
    expenseId: original.id,
    expectedRevision: issue.revision,
    idempotencyKey: crypto.randomUUID(),
  });
  await upload(request, "expense", original.id);
  await post(request, `/api/expenses/${original.id}/void`, {
    expectedRevision: original.expenseRevision,
    confirmed: true,
    reason: "Incorrect amount",
    idempotencyKey: crypto.randomUUID(),
  });
  const replacement = await post<Schemas["ExpenseMutationResponse"]>(request, "/api/expenses", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: f.property.id,
    categoryId: original.categoryId,
    payeeName: original.payeeName,
    paidByKind: "local_operator",
    paidOn: original.paidOn,
    amount: "130.01",
    currencyCode: "USD",
    description: "Corrected amount",
    replacesExpenseId: original.id,
  });
  await page.goto(`/money?record=expense&id=${replacement.id}`);
  await page.getByText("Link evidence from the original expense", { exact: true }).click();
  await page
    .getByRole("combobox", { name: "Supporting file", exact: true })
    .selectOption({ label: "payment.txt" });
  await page.getByLabel("I confirm this file supports the replacement expense").check();
  await page.getByRole("button", { name: "Link supporting file", exact: true }).click();
  await expect(page.getByText("File linked to the replacement expense.")).toBeVisible();
  const originalFiles = (
    await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${original.id}`)
  ).activeEvidence;
  const replacementFiles = (
    await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${replacement.id}`)
  ).activeEvidence;
  expect(replacementFiles.map((file) => file.fileId)).toEqual(
    originalFiles.map((file) => file.fileId),
  );

  const beforeTransfer = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${issue.id}`,
  );
  const linkPath = `/api/maintenance-issues/${issue.id}/expense-links`;
  const rejected = await request.post(linkPath, {
    data: {
      expenseId: replacement.id,
      expectedRevision: beforeTransfer.revision,
      idempotencyKey: crypto.randomUUID(),
      replacesLinkId: beforeTransfer.expenseLinks[0].id,
    },
  });
  expect(rejected.status()).toBe(400);
  const afterRejection = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${issue.id}`,
  );
  expect(afterRejection.expenseLinks).toEqual(beforeTransfer.expenseLinks);

  await page.goto(`/maintenance?record=issue&id=${issue.id}`);
  await page.getByText("Payment details", { exact: true }).click();
  await page.getByRole("link", { name: "Review replacement link" }).click();
  await expect(page.getByLabel("Expense (required)")).toHaveValue(replacement.id);
  await page.getByLabel("Transfer the link to this replacement expense").check();
  await save(page, "Transfer expense link");
  const links = (
    await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${issue.id}`)
  ).expenseLinks;
  expect(links.filter((link) => !link.archivedAt).map((link) => link.expenseId)).toEqual([
    replacement.id,
  ]);
});

test("Expense category correction evidence archival and refund replacement preserve contextual history", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    item = await expense(request, f);
  const categories = await get<
    Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
  >(request, "/api/expense-categories");
  const category = categories.find(
    (category) => category.id !== item.categoryId && !category.archivedAt,
  )!;
  await page.goto(`/money?workflow=finance.expense.patch&target=${item.id}`);
  await page
    .getByRole("combobox", { name: "Expense category", exact: true })
    .selectOption(category.id);
  await page.getByRole("button", { name: /Save.*expense/i }).click();
  await expect(page.getByRole("alert")).toContainText("Enter a reason for the category change.");
  expect(
    (await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`)).categoryId,
  ).toBe(item.categoryId);
  await page
    .getByRole("textbox", { name: "Category change reason", exact: true })
    .fill("Correct recorded classification");
  await save(page, "Edit expense context");
  await upload(request, "expense", item.id);
  await page.goto(`/money?record=expense&id=${item.id}`);
  await page.getByRole("link", { name: "Archive evidence association", exact: true }).click();
  await page.getByLabel("Reason (required)").fill("Incorrect expense association");
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await page.getByRole("button", { name: "Archive evidence link", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const current = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(current.categoryId).toBe(category.id);
  expect(current.activeEvidence).toHaveLength(0);
  expect(current.archivedEvidence[0].archiveReason).toBe("Incorrect expense association");
  await page.goto(`/money?record=expense&id=${item.id}`);
  await page.getByText("Archived evidence history", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
    "Incorrect expense association",
  );
  const refund = await post<
    Schemas["app__modules__finance__api__expense_router__RefundMutationResponse"]
  >(request, `/api/expenses/${item.id}/refunds`, {
    expectedRevision: current.expenseRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amount: "20.00",
    currencyCode: "USD",
  });
  await page.goto(
    `/money?workflow=finance.expense_refund.void&target=${item.id}&child=${refund.id}`,
  );
  await page.getByLabel("Reason (required)").fill("Correct refund amount");
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await save(page, "Void expense refund");
  await page.goto(`/money?record=expense&id=${item.id}`);
  await page.getByRole("link", { name: "Record replacement refund", exact: true }).click();
  const amount = page.getByLabel("Refund amount (USD) (required)", { exact: true });
  await expect(amount).toHaveValue("20.00");
  await amount.fill("21.00");
  await save(page, "Record expense refund");
  const final = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(final.refunds.find((row) => !row.voidedAt)?.replacesRefundId).toBe(refund.id);
  expect(final.activeRefundedAmount).toBe("21.00");
});

test("archived Expense categories require a visible historical entry confirmation and reason", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const category = await post<
    Schemas["app__modules__finance__api__expense_router__CategoryMutationResponse"]
  >(request, "/api/expense-categories", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    displayName: `Historical ${f.property.id}`,
  });
  await post(request, `/api/expense-categories/${category.id}/archive`, {
    expectedRevision: category.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    reason: "Retired classification",
  });
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${f.property.id}`);
  await expect(
    page.getByLabel("Category (required)").locator(`option[value="${category.id}"]`),
  ).toHaveCount(0);
  await page.getByLabel("Paid on (required)").fill(f.today);
  await page.getByLabel("Amount (USD) (required)").fill("12.34");
  await page
    .getByLabel("Merchant / payee name (required)", { exact: true })
    .fill("Historical merchant");
  await page.getByLabel("Description (required)").fill("Entered from retained receipt");
  await page.getByText("Historical / archived entry (optional)", { exact: true }).click();
  await page.getByLabel("Show archived properties, rentals, categories and providers").check();
  await page.getByLabel("Category (required)").selectOption(category.id);
  await page.getByLabel("Record against an archived property, category, or provider").check();
  await page
    .getByLabel("Historical entry reason (required)", { exact: true })
    .fill("Retained receipt used an archived category");
  await page.getByLabel("Category (required)").selectOption(category.id);
  await expect(page.getByLabel("Category (required)")).toHaveValue(category.id);
  await expect(
    page.getByRole("textbox", { name: "Historical entry reason (required)", exact: true }),
  ).toHaveValue("Retained receipt used an archived category");
  await save(page, "Record paid expense");
  expect(
    (
      await get<Schemas["ExpensePageResponse"]>(
        request,
        `/api/expenses?propertyId=${f.property.id}`,
      )
    ).items[0].categoryId,
  ).toBe(category.id);
});

test("rent synchronization and a partial receipt keep allocations and remaining balance visible", async ({
  page,
  request,
}, testInfo) => {
  const f = await fixture(request);
  await page.goto(`/money?workflow=finance.rent_expectation.synchronize&target=${f.lease.id}`);
  await expect(page.getByLabel("Rent terms (required)")).toHaveValue(f.lease.terms[0].id);
  await page.getByLabel("Preview through (required)").fill(f.through);
  await expect(page.getByLabel("Billing cycle start date", { exact: true })).toHaveValue(f.start);
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Rent schedule preview", exact: true }),
  ).toContainText("America/Los_Angeles");
  await expect(page.getByRole("table", { name: "New rent charges" })).toBeVisible();
  await page
    .getByLabel("I confirm this anchor and every previewed period", { exact: true })
    .check();
  await save(page, "Synchronize rent schedule");
  const expectations = await get<Schemas["ExpectationPageResponse"]>(
    request,
    `/api/rent-expectations?leaseId=${f.lease.id}`,
  );
  const expectation = expectations.items.find((item) => item.periodStartsOn === f.start)!;
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByRole("link", { name: "View rent", exact: true })).toHaveAttribute(
    "href",
    `/money?tab=rent&leaseId=${f.lease.id}`,
  );
  await expect(page.getByRole("link", { name: "Set up rent schedule", exact: true })).toHaveCount(
    0,
  );
  await expect(page.getByRole("link", { name: "Extend rent schedule", exact: true })).toBeVisible();
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  await expect(page.getByText("USD 1,000.00", { exact: true }).first()).toBeVisible();
  await expect(
    page.getByRole("heading", {
      name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/,
    }),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: "Rent balance", exact: true })).toContainText(
    "Still due",
  );
  await expect(page.getByRole("region", { name: "Money record", exact: true })).not.toContainText(
    expectation.id,
  );
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await page
        .locator(".rent-detail")
        .screenshot({ path: testInfo.outputPath(`rent-${theme}-${width}.png`) });
    }
  }
  await page.evaluate(axe.source);
  expect(
    await page.evaluate(async () =>
      (
        await window.axe.run(".rent-detail", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
        })
      ).violations.map((item) => item.id),
    ),
  ).toEqual([]);
  await page.getByRole("button", { name: "Record payment", exact: true }).click();
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page.getByLabel("Amount (USD)", { exact: true }).fill("400");
  await expect(page.getByLabel(/^Allocation \(USD\) for/)).toHaveValue("400.00");
  await expect(page.getByText("USD 600.00 still due after this payment")).toBeVisible();
  await save(page, "Record rent receipt");
  await expect(page.getByRole("link", { name: "View receipt", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "View rent due", exact: true })).toHaveAttribute(
    "href",
    `/money?record=expectation&id=${expectation.id}`,
  );
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  await expect(page.getByText("USD 600.00", { exact: true })).toBeVisible();
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(1);
  expect(receipts.items[0].allocations[0].amountMinor).toBe(40000);
  const allocations = page.getByRole("region", { name: "Applied payments", exact: true });
  await expect(allocations.getByText("USD 400.00", { exact: true })).toBeVisible();
  await expect(allocations.getByText("Cash", { exact: true })).toBeVisible();
  await expect(allocations).not.toContainText("Amount minor");
  await expect(allocations).not.toContainText(receipts.items[0].id);
  await expect(
    allocations.getByRole("link", { name: "View receipt", exact: true }),
  ).toHaveAttribute("href", `/money?record=receipt&id=${receipts.items[0].id}`);
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${expectation.id}`,
  );
  await expect(
    page.getByRole("combobox", { name: "Payment method kind (required)", exact: true }),
  ).toHaveValue("cash");
});

test("rent preview requires a separately confirmed responsibility override and renewed approval after input changes", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/money?workflow=finance.rent_expectation.synchronize&target=${f.lease.id}`);
  await page.getByLabel("Rent terms (required)").selectOption(f.lease.terms[0].id);
  await page.getByLabel("Preview through (required)").fill(f.through);
  await expect(page.getByLabel("Billing cycle start date", { exact: true })).toHaveValue(f.start);
  await page.getByLabel("Custom rent end date", { exact: true }).fill(`${f.start.slice(0, 8)}15`);
  await page
    .getByLabel("Override reason", { exact: true })
    .fill("Explicit responsibility agreement");
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Explicit override confirmation is required");
  await page.getByLabel("Override confirmed", { exact: true }).check();
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  const preview = page.getByRole("table", { name: "New rent charges", exact: true });
  await preview.getByText("Prorated", { exact: true }).click();
  await expect(preview).toContainText(/15 of \d+ days/);
  await page
    .getByLabel("I confirm this anchor and every previewed period", { exact: true })
    .check();
  await page.getByLabel("Preview through (required)").fill(f.today);
  await expect(
    page.getByRole("button", { name: "Synchronize rent schedule", exact: true }),
  ).toBeDisabled();
  await page.getByLabel("Preview through (required)").fill(f.through);
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  await page
    .getByLabel("I confirm this anchor and every previewed period", { exact: true })
    .check();
  await save(page, "Synchronize rent schedule");
  const result = await get<Schemas["ExpectationPageResponse"]>(
    request,
    `/api/rent-expectations?leaseId=${f.lease.id}`,
  );
  expect(result.items).toHaveLength(1);
  expect(result.items[0].isProrated).toBe(true);
  expect(result.items[0].prorationNumeratorDays).toBe(15);
  await page.goto(`/money?record=expectation&id=${result.items[0].id}`);
  const rentActions = page.getByRole("navigation", { name: "Rent ledger actions" });
  await expect(
    rentActions.getByRole("button", { name: "Record payment", exact: true }),
  ).toBeEnabled();
  await expect(
    rentActions.getByRole("button", { name: "Record prepaid check", exact: true }),
  ).toHaveCount(0);
});

test("full-price partial rent extends coverage without another charge", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 0, false, false, { prorationMethod: "none" });
  const route = `/money?workflow=finance.rent_expectation.synchronize&target=${f.lease.id}`;
  for (const [day, message] of [
    ["15", "Partial period charged in full"],
    ["16", "Coverage only, no new charge"],
  ]) {
    await page.goto(route);
    await page.getByLabel("Preview through (required)").fill(f.through);
    await page
      .getByLabel("Custom rent end date", { exact: true })
      .fill(`${f.start.slice(0, 8)}${day}`);
    await page.getByLabel("Override reason", { exact: true }).fill("Verified responsibility date");
    await page.getByLabel("Override confirmed", { exact: true }).check();
    await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
    await expect(page.getByRole("region", { name: "Rent schedule preview" })).toContainText(
      message,
    );
    await page
      .getByLabel("I confirm this anchor and every previewed period", { exact: true })
      .check();
    await save(page, "Synchronize rent schedule");
  }
  const result = await get<Schemas["ExpectationPageResponse"]>(
    request,
    `/api/rent-expectations?leaseId=${f.lease.id}`,
  );
  expect(result.items).toHaveLength(1);
  expect(result.items[0]).toMatchObject({
    expectedAmountMinor: 100000,
    isPartialPeriod: true,
    isProrated: false,
  });
  await page.goto(route);
  await page.getByLabel("Preview through (required)").fill(f.through);
  await page.getByLabel("Custom rent end date", { exact: true }).fill(`${f.start.slice(0, 8)}14`);
  await page.getByLabel("Override reason", { exact: true }).fill("Review a shorter boundary");
  await page.getByLabel("Override confirmed", { exact: true }).check();
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  const affected = page.getByRole("region", { name: "Affected rent records" });
  await expect(affected.getByRole("link", { name: /^Rent charge/ })).toHaveAttribute(
    "href",
    `/money?record=expectation&id=${result.items[0].id}`,
  );
  await expect(page.getByLabel("I confirm this anchor and every previewed period")).toHaveCount(0);
  await page.goto(`/money?record=expectation&id=${result.items[0].id}`);
  await expect(page.getByRole("button", { name: "Record prepaid check", exact: true })).toHaveCount(
    0,
  );
});

for (const method of [
  "automatic_bank_payment",
  "bank_transfer",
  "check",
  "cash",
  "online_payment",
  "other",
] as const) {
  test(`actual rent method ${method} is retained without payment initiation`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request),
      synced = await schedule(request, f);
    await page.goto(
      `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${synced.items[0].id}`,
    );
    await expect(page.getByLabel("Payment method kind (required)")).toHaveValue("");
    const guidance = page.getByText(/Use .* masking with up to 4 trailing digits/);
    await expect(guidance).not.toBeVisible();
    await page.getByLabel("Received on (required)").fill(f.today);
    await page.getByLabel("Payment method kind (required)").selectOption(method);
    await page.getByText("Additional details", { exact: true }).press("Enter");
    await expect(guidance).toBeVisible();
    await page.getByLabel("Payment method label", { exact: true }).fill(`Actual ${method}`);
    if (method !== "cash")
      await page.getByLabel("Masked reference", { exact: true }).fill("Check •••• 4321");
    if (method === "other") {
      await expect(
        page.getByRole("button", { name: "Record rent receipt", exact: true }),
      ).toBeEnabled();
      await page
        .getByLabel("Other payment method note", { exact: true })
        .fill("Confirmed money order received");
    }
    await save(page, "Record rent receipt");
    const receipts = await get<Schemas["ReceiptPageResponse"]>(
      request,
      `/api/rent-receipts?leaseId=${f.lease.id}`,
    );
    expect(receipts.items).toHaveLength(1);
    expect(receipts.items[0]).toMatchObject({
      paymentMethodKind: method,
      paymentMethodLabel: `Actual ${method}`,
      maskedReference: method === "cash" ? null : "Check •••• 4321",
      otherPaymentMethodNote: method === "other" ? "Confirmed money order received" : null,
    });
    await page.goto(`/money?record=receipt&id=${receipts.items[0].id}`);
    await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
      `Actual ${method}`,
    );
    if (method === "other")
      await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
        "Confirmed money order received",
      );
  });
}

test("prior actual method remains editable and replacement keeps its own original snapshot", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    expectation = synced.items[0];
  const prior = await post<Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]>(
    request,
    "/api/rent-receipts",
    {
      expectedRevision: synced.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      leaseId: f.lease.id,
      receivedOn: f.today,
      amountMinor: 40000,
      currencyCode: "USD",
      allocations: [{ expectationId: expectation.id, amountMinor: 40000 }],
      paymentMethodKind: "other",
      paymentMethodLabel: "Original money order",
      maskedReference: "Order ** 1234",
      otherPaymentMethodNote: "Confirmed original money order",
    },
  );
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${expectation.id}`,
  );
  await expect(page.getByLabel("Payment method kind (required)")).toHaveValue("other");
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Payment method kind (required)").selectOption("bank_transfer");
  await page.getByText("Additional details", { exact: true }).click();
  await expect(page.getByLabel("Other payment method note", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Masked reference", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Payment method label", { exact: true })).toHaveValue("");
  await page.getByLabel("Masked reference", { exact: true }).fill("4111111111111111");
  await expect(
    page.getByRole("button", { name: "Record rent receipt", exact: true }),
  ).toBeEnabled();
  await page.getByLabel("Masked reference", { exact: true }).fill("Transfer **** 9876");
  await page.getByLabel("Payment method label", { exact: true }).fill("Current transfer");
  await save(page, "Record rent receipt");
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  const changed = receipts.items.find((item) => item.id !== prior.id)!;
  expect(changed).toMatchObject({
    paymentMethodKind: "bank_transfer",
    maskedReference: "Transfer **** 9876",
    otherPaymentMethodNote: null,
  });
  await page.goto(
    `/money?workflow=finance.rent_receipt.void&target=${f.lease.id}&child=${changed.id}`,
  );
  await page.getByLabel("Void reason (required)").fill("Corrected actual method snapshot");
  await page.getByLabel("I confirm I want to void this payment", { exact: true }).check();
  await save(page, "Void rent receipt");
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${expectation.id}&replacesReceiptId=${changed.id}`,
  );
  await expect(page.getByLabel("Payment method kind (required)")).toHaveValue("bank_transfer");
  await page.getByText("Additional details", { exact: true }).click();
  await expect(page.getByLabel("Masked reference", { exact: true })).toHaveValue(
    "Transfer **** 9876",
  );
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await expect(page.getByLabel("Masked reference", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Payment method label", { exact: true })).toHaveValue("");
  await save(page, "Record rent receipt");
  const original = await get<Schemas["app__modules__finance__api__router__ReceiptResponse"]>(
    request,
    `/api/rent-receipts/${changed.id}`,
  );
  expect(original.paymentMethodKind).toBe("bank_transfer");
  expect(original.paymentMethodLabel).toBe("Current transfer");
  expect(original.maskedReference).toBe("Transfer **** 9876");
  const current = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(current.items.find((item) => item.replacesReceiptId === changed.id)).toMatchObject({
    paymentMethodKind: "cash",
    paymentMethodLabel: null,
    maskedReference: null,
  });
});

test("a lost rent adjustment response reconciles the original save once", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const {
    items: [period],
  } = await schedule(request, f);
  await page.goto(`/money?record=expectation&id=${period.id}`);
  await page.getByRole("button", { name: "Record rent adjustment", exact: true }).click();
  await page.getByLabel("Amount (USD)", { exact: true }).fill("25.00");
  await page.getByLabel(/Category/).selectOption("concession");
  await page.getByLabel(/Reason/).fill("One-time concession");
  await expect(page.getByText(/After adjustment:/)).toContainText("USD 975.00");
  let calls = 0;
  await page.route(`**/api/rent-expectations/${period.id}/adjustments`, async (route) => {
    calls++;
    const response = await route.fetch();
    expect(response.ok(), await response.text()).toBe(true);
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Record rent adjustment", exact: true }).click();
  await page
    .getByRole("region", { name: "Submission needs checking", exact: true })
    .getByRole("button", { name: "Check submission", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Rent adjustment recorded" })).toBeFocused();
  expect(calls).toBe(1);
  const current = await get<Schemas["ExpectationResponse"]>(
    request,
    `/api/rent-expectations/${period.id}`,
  );
  expect(current.adjustments).toHaveLength(1);
  expect(current.outstandingAmountMinor).toBe(period.outstandingAmountMinor - 2500);
});

test("credit-only receipt is saved and available when the lease rent list is filtered", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const {
    items: [period],
  } = await schedule(request, f);
  await page.goto(`/money?workflow=finance.rent_receipt.create&target=${f.lease.id}`);
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page
    .getByRole("region", { name: "Payment received", exact: true })
    .getByLabel("Amount (USD)", { exact: true })
    .fill("125");
  await page.getByRole("checkbox", { name: /tenant credit/i }).check();
  await save(page, "Record rent receipt");
  await expect(page.getByText(/USD 125.00 kept as tenant credit/)).toBeVisible();
  await page.goto(`/money?tab=rent&leaseId=${f.lease.id}&settlement=paid`);
  const credit = page.getByRole("region", { name: "Tenant unapplied credit" });
  await expect(credit).toContainText("USD 125.00");
  await credit.getByRole("link", { name: "Apply tenant credit" }).click();
  await expect(page.getByRole("region", { name: "Tenant credit review" })).toContainText(
    "USD 125.00",
  );
  await page.getByRole("button", { name: "Add rent period", exact: true }).click();
  await page.getByRole("combobox", { name: "Rent period 1", exact: true }).selectOption(period.id);
  await page.getByLabel("Credit amount 1 (USD)", { exact: true }).fill("50");
  await expect(page.getByRole("region", { name: "Tenant credit review" })).toContainText(
    "Credit left: USD 75.00",
  );
  await save(page, "Apply tenant credit");
  await expect(page.getByRole("heading", { name: "Tenant credit applied" })).toBeVisible();
  const current = await get<Schemas["ExpectationResponse"]>(
    request,
    `/api/rent-expectations/${period.id}`,
  );
  expect(current.outstandingAmountMinor).toBe(period.outstandingAmountMinor - 5000);
  expect(current.allocationSummaries[0]).toMatchObject({ receivedOn: f.today, appliedOn: f.today });
});

test("schedule update is deliberate and retries the original committed result", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  let firstKey = "";
  const keys: string[] = [];
  await page.route(`**/api/leases/${f.lease.id}/rent-expectations/ensure`, async (route) => {
    const body = route.request().postDataJSON() as Schemas["EnsureScheduleInput"];
    keys.push(body.idempotencyKey);
    if (keys.length === 1) {
      firstKey = keys[0];
      expect((await route.fetch()).ok()).toBe(true);
      await route.abort("failed");
    } else await route.continue();
  });
  await page.goto(`/money?tab=rent&leaseId=${f.lease.id}`);
  await expect(page.getByRole("button", { name: "Update rent schedule" })).toBeVisible();
  expect(keys).toEqual([]);
  await page.getByRole("button", { name: "Update rent schedule" }).click();
  await expect(page.getByRole("alert")).toContainText("could not be confirmed");
  await page.getByRole("button", { name: "Retry rent schedule update" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Rent schedule updated" })).toBeVisible();
  expect(keys).toEqual([firstKey, firstKey]);
});

test("a bank return reopens rent and appears in the allocation history", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const period = synced.items[0];
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    leaseId: f.lease.id,
    expectedRevision: synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amountMinor: 25000,
    currencyCode: "USD",
    paymentMethodKind: "bank_transfer",
    allocations: [{ expectationId: period.id, amountMinor: 25000 }],
  });
  await page.goto(`/money?record=receipt&id=${receipt.id}`);
  let reads = 0;
  page.on("request", (r) => {
    if (new URL(r.url()).pathname.startsWith("/api/rent-expectations/")) reads++;
  });
  await page.getByRole("button", { name: "Record bank return", exact: true }).click();
  await expect(page.getByText(/Still due afterward/)).toBeVisible();
  expect(reads).toBe(0);
  await expect(page.getByLabel(/Bank return date/)).toHaveValue(f.today);
  await page.getByLabel(/Reason/).fill("Bank returned this transfer");
  await page
    .getByRole("checkbox", { name: "I confirm the bank returned this payment unpaid" })
    .check();
  await save(page, "Record bank return");
  await expect(page.getByRole("heading", { name: "Bank return recorded" })).toBeVisible();
  await page.goto(`/money?record=expectation&id=${period.id}`);
  await page.getByText("Payment and timing history", { exact: true }).click();
  await expect(page.getByText(/Returned \(NSF\)/)).toBeVisible();
  const current = await get<Schemas["ExpectationResponse"]>(
    request,
    `/api/rent-expectations/${period.id}`,
  );
  expect(current.outstandingAmountMinor).toBe(period.outstandingAmountMinor);
});

test("receipt totals prevent unmatched money and allocate one payment across two rent periods", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 1),
    synced = await schedule(request, f);
  const [first, second, third] = synced.items;
  const rentDirectory = `/money?tab=rent&leaseId=${f.lease.id}`;
  const rentRecords = page.getByRole("region", { name: "Rent records", exact: true });
  const badges = rentRecords.locator(".money-record-status");
  await page.goto(rentDirectory);
  await expect(badges.filter({ hasText: /^Unpaid$/ })).toHaveCount(synced.items.length);
  await post(request, `/api/rent-expectations/${third.id}/void`, {
    expectedRevision: synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    voidReason: "Remove the extra rent charge",
  });
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${first.id}`,
  );
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page
    .getByRole("region", { name: "Payment received", exact: true })
    .getByLabel("Amount (USD)", { exact: true })
    .fill("1,500");
  await page
    .getByRole("region", { name: "Apply payment to rent", exact: true })
    .getByLabel(/^Allocation \(USD\) for/)
    .fill("1000");
  const totals = page.getByRole("region", { name: "Receipt allocation totals", exact: true });
  await expect(totals).toContainText("USD 500.00 not yet allocated");
  await expect(
    page.getByRole("button", { name: "Record rent receipt", exact: true }),
  ).toBeEnabled();
  await page.getByRole("button", { name: "Record rent receipt", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("allocate the full payment");
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
  await page.getByRole("button", { name: /^Allocate remaining USD 500.00/ }).click();
  await expect(page.getByLabel(/^Allocation \(USD\) for/).nth(1)).toHaveValue("500.00");
  await expect(totals).toContainText("Fully allocated");
  await save(page, "Record rent receipt");
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(1);
  expect(receipts.items[0].allocations).toHaveLength(2);
  expect(receipts.items[0].allocations.some((row) => row.expectationId === second.id)).toBe(true);
  await page.goto(rentDirectory);
  await expect(rentRecords.getByRole("checkbox", { name: "Include voided history" })).toHaveCount(
    0,
  );
  await expect(badges.filter({ hasText: /^Partially paid$/ })).toHaveCount(1);
  await expect(badges.filter({ hasText: /^Paid$/ })).toHaveCount(1);
  await expect(badges.filter({ hasText: /^Voided$/ })).toHaveCount(0);
  await expect(
    rentRecords.getByRole("article").getByText("Settlement", { exact: true }),
  ).toHaveCount(0);
  await rentRecords.getByText("More filters", { exact: true }).click();
  const paymentTiming = rentRecords.getByRole("combobox", { name: "Payment timing", exact: true });
  await expect(paymentTiming.locator("option")).toHaveText([
    "Any",
    "Upcoming",
    "Due",
    "Late",
    "Missed",
    "Paid on time",
    "Paid late",
  ]);
  await paymentTiming.selectOption({ label: "Paid late" });
  await expect(page).toHaveURL(/timeliness=paid_late/);
  await expect(badges).toHaveText(["Paid"]);
  await expect(
    rentRecords.getByRole("article").getByText("Paid late", { exact: true }),
  ).toBeVisible();
  const paymentStatus = rentRecords.getByRole("combobox", {
    name: "Payment status",
    exact: true,
  });
  await expect(paymentStatus.locator("option")).toHaveText([
    "Any",
    "Unpaid",
    "Partially paid",
    "Paid",
    "Voided",
  ]);
  await paymentStatus.selectOption({ label: "Voided" });
  await expect(page).toHaveURL(/status=voided/);
  await expect(page).not.toHaveURL(/timeliness=/);
  await expect(paymentTiming).toBeDisabled();
  await expect(badges).toHaveText(["Voided"]);
  await expect(
    rentRecords.getByRole("link", {
      name: `${formatDate(third.periodStartsOn)} – ${formatDate(third.periodEndsOn)}`,
      exact: true,
    }),
  ).toHaveAttribute("href", `/money?record=expectation&id=${third.id}`);
  await paymentStatus.selectOption({ label: "Any" });
  await expect(paymentTiming).toBeEnabled();
  await expect(badges).toHaveText(["Partially paid", "Paid"]);
  await paymentStatus.selectOption({ label: "Partially paid" });
  await expect(page).toHaveURL(/status=partial/);
  await expect(badges).toHaveText(["Partially paid"]);
  await expect(
    page
      .getByRole("region", { name: "Rent records", exact: true })
      .getByText("Still due", { exact: true }),
  ).toHaveCount(1);
  await rentRecords
    .getByRole("link", {
      name: `${formatDate(second.periodStartsOn)} – ${formatDate(second.periodEndsOn)}`,
      exact: true,
    })
    .click();
  const rentActions = page.getByRole("navigation", { name: "Rent ledger actions" });
  await expect(
    rentActions.getByRole("button", { name: "Record payment", exact: true }),
  ).toBeEnabled();
  await expect(
    rentActions.getByRole("button", { name: "Record prepaid check", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "View receipt", exact: true }).click();
  await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
    "USD 1,500.00",
  );
  await page.goto(`/money?record=expectation&id=${first.id}`);
  await expect(rentActions).toHaveCount(0);
  await expect(page.getByText("More actions", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 900 });
  for (const theme of ["light", "dark"]) {
    await page.goto("/settings");
    await page
      .getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true })
      .check();
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();
    await page.goto(`/money?record=receipt&id=${receipts.items[0].id}`);
    await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
      "USD 1,500.00",
    );
    await page.evaluate(axe.source);
    expect(
      await page.evaluate(async () =>
        (
          await window.axe.run(document, {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
          })
        ).violations.map((item) => item.id),
      ),
    ).toEqual([]);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
});

test("receipt dollar edits remain saveable and recoverable before allocation completeness", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const expectation = synced.items[0];
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${expectation.id}`,
  );
  const amount = page.getByLabel("Amount (USD)", { exact: true });
  const allocation = page.getByLabel(/^Allocation \(USD\) for/);
  const totals = page.getByRole("region", { name: "Receipt allocation totals", exact: true });
  await expect(amount).toHaveValue("1,000.00");
  await expect(page.getByLabel("Received on (required)")).toHaveValue(
    f.property.effectiveLocalDate,
  );
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await allocation.fill("975");
  const draftResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" &&
      response.url().includes("/api/operator/recovery/") &&
      response.ok(),
  );
  await amount.fill(".");
  const draft = (await (await draftResponse).json()) as Schemas["RecoveryResponse"];
  expect(draft.payload.amountMinor).toBe(".");
  await expect(allocation).toHaveValue("975.00");
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "Continue editing: Record rent receipt", exact: true })
    .and(page.locator(`[href*="resume=${draft.id}"]`))
    .click();
  await expect(amount).toHaveValue(".");
  await expect(allocation).toHaveValue("975.00");
  await amount.fill("1,000.50");
  await amount.blur();
  await expect(amount).toHaveValue("1,000.50");
  await expect(totals).toContainText("USD 25.50 not yet allocated");
  await expect(page.getByRole("alert")).toHaveCount(0);
  await page.getByRole("button", { name: "Record rent receipt", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("allocate the full payment");
  await expect(allocation).toHaveValue("975.00");
  await amount.fill("400.50");
  await allocation.fill("400.50");
  const posted = page.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      new URL(response.url()).pathname === "/api/rent-receipts",
  );
  await save(page, "Record rent receipt");
  const response = await posted;
  const body = response.request().postDataJSON() as {
    amountMinor: number;
    allocations: { amountMinor: number }[];
  };
  expect(body.amountMinor).toBe(40050);
  expect(body.allocations[0].amountMinor).toBe(40050);
  await expect(
    page.getByRole("region", { name: "Rent after this payment", exact: true }),
  ).toContainText("Still due USD 599.50");
  await expect(page.locator(".saved-item")).not.toContainText(/Revision|Operation|Amount minor/);
});

test("receipt conflicts keep entered money visible and another payment starts a fresh ledger form", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  await page.goto(
    `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${synced.items[0].id}`,
  );
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page.getByLabel("Amount (USD)", { exact: true }).fill("200");
  await page.getByLabel(/^Allocation \(USD\) for/).fill("200");
  await save(page, "Record rent receipt");
  await page.getByRole("link", { name: "Record another payment", exact: true }).click();
  await expect(page.getByLabel("Amount (USD)", { exact: true })).toHaveValue("");
  await page.getByRole("checkbox", { name: /USD 800.00 due/ }).check();
  await page.getByLabel("Amount (USD)", { exact: true }).fill("300");
  await page.getByLabel(/^Allocation \(USD\) for/).fill("300");
  await save(page, "Record rent receipt");
  await page.getByRole("link", { name: "Record another payment", exact: true }).click();
  await expect(page.getByLabel("Amount (USD)", { exact: true })).toHaveValue("");
  await page.getByRole("checkbox", { name: /USD 500.00 due/ }).check();
  await page.route("**/api/operator/recovery/*", (route) =>
    route.request().method() === "PUT"
      ? route.fulfill({
          status: 409,
          json: {
            detail: {
              code: "operator_revision_conflict",
              message: "This form changed elsewhere. Review the latest saved copy.",
            },
          },
        })
      : route.continue(),
  );
  await page.getByLabel("Amount (USD)", { exact: true }).fill("100");
  await expect(
    page.getByText("This form changed elsewhere. Review the latest saved copy.", { exact: true }),
  ).toBeVisible();
  await expect(page.getByLabel(/^Allocation \(USD\) for/)).toHaveValue("500.00");
  await expect(page.getByLabel("Amount (USD)", { exact: true })).toHaveValue(/^100(?:\.00)?$/);
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(2);
});

test("rent timeliness requires an explicit missed decision and retains its cleared history", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 1),
    synced = await schedule(request, f);
  const expectation = synced.items.find((item) => item.periodEndsOn < f.today)!;
  await page.goto(
    `/money?workflow=finance.rent_expectation.timeliness_review&target=${f.lease.id}&child=${expectation.id}`,
  );
  await page.getByLabel("Decision (required)").selectOption("mark_missed");
  await page.getByLabel("Reason (required)").fill("Reviewed ended unpaid period");
  await page.getByLabel("I confirm this payment timing review", { exact: true }).check();
  await save(page, "Review rent timeliness");
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  await page.getByText("Payment and timing history", { exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Payment timing reviews", exact: true }),
  ).toContainText("Reviewed ended unpaid period");
  await page.goto(
    `/money?workflow=finance.rent_expectation.timeliness_review&target=${f.lease.id}&child=${expectation.id}`,
  );
  await page.getByLabel("Decision (required)").selectOption("clear_missed");
  await page.getByLabel("Reason (required)").fill("Reopened operational review");
  await page.getByLabel("I confirm this payment timing review", { exact: true }).check();
  await save(page, "Review rent timeliness");
  const current = await get<Schemas["ExpectationResponse"]>(
    request,
    `/api/rent-expectations/${expectation.id}`,
  );
  expect(current.timelinessStatus).toBe("late");
  expect(current.timelinessReviews.map((item) => item.decision)).toEqual([
    "mark_missed",
    "clear_missed",
  ]);
});

test("stale rent-ledger input is retained for explicit current-source review", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 1),
    synced = await schedule(request, f),
    expectation = synced.items.find((item) => item.periodEndsOn < f.today)!;
  await page.goto(
    `/money?workflow=finance.rent_expectation.timeliness_review&target=${f.lease.id}&child=${expectation.id}`,
  );
  await page.getByLabel("Decision (required)").selectOption("mark_missed");
  await page.getByLabel("Reason (required)").fill("Operator reviewed missed payment");
  await page.getByLabel("I confirm this payment timing review", { exact: true }).check();
  await post(request, `/api/leases/${f.lease.id}/rent-expectations/synchronize`, {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    leaseTermId: f.lease.terms[0].id,
    throughOn: f.through,
  });
  // A new receipt changes the ledger even when the schedule synchronization is a no-op.
  await post(request, "/api/rent-receipts", {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    receivedOn: f.today,
    amountMinor: 100,
    currencyCode: "USD",
    paymentMethodKind: "cash",
    allocations: [
      {
        expectationId: synced.items.find((item) => item.id !== expectation.id)!.id,
        amountMinor: 100,
      },
    ],
  });
  await page.getByRole("button", { name: "Review rent timeliness", exact: true }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.getByLabel("Reason (required)")).toHaveValue(
    "Operator reviewed missed payment",
  );
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await page.getByRole("button", { name: "Keep my edits with this reviewed revision" }).click();
  await save(page, "Review rent timeliness");
});

test("lost expense response reconciles once and evidence failure leaves spending committed", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    categories = await get<
      Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
    >(request, "/api/expense-categories");
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${f.property.id}`);
  await page.getByLabel("Category (required)").selectOption(categories[0].id);
  await page
    .getByLabel("Merchant / payee name (required)", { exact: true })
    .fill("Receipt plumber");
  await page.getByLabel("Paid on (required)").fill(f.today);
  await page.getByLabel("Amount (USD) (required)").fill("120.01");
  await page.getByLabel("Description (required)").fill("Paid repair");
  let calls = 0;
  let recoveryId: string | undefined;
  page.on("request", (request) => {
    if (request.method() === "PUT" && request.url().includes("/api/operator/recovery/")) {
      const body = request.postDataJSON() as { payload?: { propertyId?: string } };
      if (body.payload?.propertyId === f.property.id) recoveryId = request.url().split("/").at(-1);
    }
  });
  await page.route("**/api/expenses", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Record paid expense", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission" })).toBeVisible();
  await page.goto("/settings/recovery");
  expect(recoveryId).toBeTruthy();
  await page
    .getByRole("link", { name: "View submission: Record paid expense", exact: true })
    .and(page.locator(`a[href*="resume=${recoveryId}"]`))
    .click();
  await page
    .getByRole("region", { name: "Submission needs checking", exact: true })
    .getByRole("button", { name: "Check submission", exact: true })
    .click();
  const savedExpense = page.getByRole("region", { name: "Expense saved", exact: true });
  await expect(
    savedExpense.getByRole("heading", { name: "Expense saved", exact: true }),
  ).toBeVisible();
  await expect(savedExpense).toContainText("Receipt plumber");
  await expect(savedExpense).toContainText("Paid repair");
  await expect(savedExpense).toContainText("120.01");
  expect(calls).toBe(1);
  const expenses = await get<Schemas["ExpensePageResponse"]>(
    request,
    `/api/expenses?propertyId=${f.property.id}`,
  );
  expect(expenses.items).toHaveLength(1);
  await expect(
    savedExpense.getByRole("link", { name: "Back to expense", exact: true }),
  ).toHaveAttribute("href", `/money?record=expense&id=${expenses.items[0].id}`);
  await page.goto(
    `/money?workflow=file.upload&entityType=expense&entityId=${expenses.items[0].id}`,
  );
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "proof.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Paid proof"),
  });
  await page.route("**/api/files", (route) =>
    route.fulfill({
      status: 503,
      json: {
        detail: {
          code: "file_provider_unavailable",
          message: "Storage unavailable; expense is still recorded",
        },
      },
    }),
  );
  await page.getByRole("button", { name: "Attach supporting evidence", exact: true }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  expect(
    (
      await get<Schemas["ExpensePageResponse"]>(
        request,
        `/api/expenses?propertyId=${f.property.id}`,
      )
    ).items,
  ).toHaveLength(1);
});

test("expense no-op, refunds and explicit void/replacement retain original history", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    item = await expense(request, f);
  const edit = await request.patch(`/api/expenses/${item.id}`, {
    data: {
      notes: null,
      expectedRevision: item.expenseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(edit.ok(), await edit.text()).toBe(true);
  const noop = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(noop.expenseRevision).toBe(item.expenseRevision);
  expect(noop.updatedAt).toBe(item.updatedAt);
  await page.goto(`/money?workflow=finance.expense_refund.create&target=${item.id}`);
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Refund amount (USD) (required)").fill("20.01");
  await save(page, "Record expense refund");
  const updated = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${item.id}`);
  expect(updated.netAmount).toBe("100.00");
  await page.goto(
    `/money?workflow=finance.expense_refund.void&target=${item.id}&child=${updated.refunds[0].id}`,
  );
  await page.getByLabel("Reason (required)").fill("Refund correction");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Void expense refund");
  await page.goto(`/money?workflow=finance.expense.void&target=${item.id}`);
  await page.getByLabel("Reason (required)").fill("Spending correction");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Void expense");
  await page.goto(`/money?record=expense&id=${item.id}`);
  await expect(page.getByRole("link", { name: "Record replacement expense" })).toBeVisible();
  await expect(page.getByRole("region", { name: "Refunds", exact: true })).toContainText(
    "Refund correction",
  );
});

test("Expense category create, edit, archive and restore use the catalog receipts", async ({
  page,
}) => {
  const name = `Slice52 category ${crypto.randomUUID()}`;
  await page.goto("/money?workflow=finance.expense_category.create");
  await page.getByLabel("Display name (required)").fill(name);
  await save(page, "Create expense category");
  await page
    .getByRole("link", {
      name: /^(Open current money record|Back to (expense|deposit account|rent receipt|prepaid check|owner rent report|expense category))$/,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Edit expense category", exact: true }).click();
  await page
    .getByLabel("Description (optional)", { exact: true })
    .fill("Current category description");
  await save(page, "Edit expense category");
  await page
    .getByRole("link", {
      name: /^(Open current money record|Back to (expense|deposit account|rent receipt|prepaid check|owner rent report|expense category))$/,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Edit expense category", exact: true }).click();
  await page.getByLabel("Description (optional)", { exact: true }).fill("");
  await save(page, "Clear expense category description");
  await page.getByRole("link", { name: "Back to expense category", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Expense category details", exact: true }),
  ).toContainText("No description recorded.");
  await page.getByRole("button", { name: "Archive expense category", exact: true }).click();
  await page.getByLabel("Reason (required)").fill("Unused category");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Archive expense category");
  await page
    .getByRole("link", {
      name: /^(Open current money record|Back to (expense|deposit account|rent receipt|prepaid check|owner rent report|expense category))$/,
      exact: true,
    })
    .click();
  await page.getByRole("button", { name: "Restore expense category", exact: true }).click();
  await page.getByLabel("Reason (required)").fill("Category needed again");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Restore expense category");
});

for (const mode of ["existing", "create"] as const)
  test(`owner report ${mode} verification uses one Finance receipt and explicit allocations`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request),
      synced = await schedule(request, f),
      report = await ownerReport(request, f);
    await upload(request, "owner_rent_report", report.id);
    let receipt: Schemas["app__modules__finance__api__router__ReceiptMutationResponse"] | undefined;
    if (mode === "existing")
      receipt = await post(request, "/api/rent-receipts", {
        expectedRevision: 1,
        idempotencyKey: crypto.randomUUID(),
        leaseId: f.lease.id,
        receivedOn: f.today,
        amountMinor: 40000,
        currencyCode: "USD",
        receivedByPartyId: f.owner,
        paymentMethodKind: "bank_transfer",
        allocations: [{ expectationId: synced.items[0].id, amountMinor: 40000 }],
      });
    await page.goto(`/money?record=report&id=${report.id}`);
    await expect(
      page.getByRole("button", { name: "Edit owner rent report", exact: true }),
    ).toBeVisible();
    await expect(
      page.getByRole("button", { name: "Reject owner rent report", exact: true }),
    ).toBeVisible();
    if (mode === "existing") {
      await page.route("**/api/rent-receipts?*", async (route) => {
        const url = new URL(route.request().url());
        if (url.searchParams.get("cursor") === "later")
          return route.fulfill({ json: { items: [receipt], nextCursor: null } });
        return route.fulfill({
          json: {
            items: Array.from({ length: 100 }, () => ({
              ...receipt,
              voidedAt: "2026-01-01T00:00:00Z",
            })),
            nextCursor: "later",
          },
        });
      });
    }
    await page.getByRole("button", { name: "Verify owner rent report", exact: true }).click();
    await page
      .getByLabel(mode === "existing" ? "Link an existing receipt" : "Create a new receipt")
      .check();
    if (receipt)
      await page
        .getByRole("combobox", { name: "Existing receipt (required)", exact: true })
        .selectOption(receipt.id);
    else {
      await page.getByLabel("Rent period (required)").selectOption(synced.items[0].id);
      await page.getByLabel("Amount (USD) (required)").fill("400.00");
    }
    await page.getByLabel("Review note (required)").fill("Verified exact payment evidence");
    await page.getByRole("checkbox", { name: /I confirm/i }).check();
    await save(page, "Verify owner rent report");
    const final = await get<Schemas["OwnerRentReportResponse"]>(
      request,
      `/api/owner-rent-reports/${report.id}`,
    );
    expect(final.status).toBe("verified");
    expect(final.financiallyEffective).toBe(true);
    const receipts = await get<Schemas["ReceiptPageResponse"]>(
      request,
      `/api/rent-receipts?leaseId=${f.lease.id}`,
    );
    expect(receipts.items).toHaveLength(1);
    expect(receipts.items[0].id).toBe(final.verifiedReceiptId);
  });

test("owner report creation, correction and rejection remain claims rather than income", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/money?workflow=owner_rent_report.create&leaseId=${f.lease.id}`);
  await page.getByLabel("Owner (required)").selectOption(f.owner);
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Amount (USD) (required)").fill("123.45");
  await page.getByLabel("Payment method (required)").selectOption("cash");
  await page.getByLabel("Masked reference").fill("Receipt **** 0001");
  await expect(page.getByLabel("Reported at utc (required)", { exact: true })).toHaveCount(0);
  await save(page, "Record owner rent report");
  const items = await get<Schemas["OwnerRentReportPageResponse"]>(
    request,
    `/api/owner-rent-reports?leaseId=${f.lease.id}`,
  );
  expect(items.items).toHaveLength(1);
  expect(items.items[0].reportedAtUtc).toBe(items.items[0].createdAt);
  expect(items.items[0].maskedReference).toBe("Receipt **** 0001");
  expect(items.items[0].receivedOn).toBe(f.today);
  await page.route(`**/api/owner-rent-reports/${items.items[0].id}`, async (route) => {
    const response = await route.fetch();
    const report = (await response.json()) as Schemas["OwnerRentReportResponse"];
    await route.fulfill({ response, json: { ...report, amount: "123.45" } });
  });
  await page.goto(`/money?record=report&id=${items.items[0].id}`);
  await expect(page.getByRole("heading", { name: "Owner report", exact: true })).toBeVisible();
  const facts = page
    .locator(".workflow-facts")
    .filter({ has: page.locator("dt", { hasText: /^Received on$/ }) })
    .first();
  await expect(facts.locator("dt", { hasText: /^Amount$/ })).toHaveCount(1);
  await expect(facts.locator("dt", { hasText: /^Recorded$/ })).toHaveCount(1);
  const labels = await facts.locator("dt").allTextContents();
  expect(labels.indexOf("Received on")).toBeLessThan(labels.indexOf("Recorded"));
  await page.goto(`/money?workflow=owner_rent_report.patch&target=${items.items[0].id}`);
  await expect(page.getByLabel("Reported at utc", { exact: true })).toHaveCount(0);
  await page.getByLabel("Masked reference", { exact: true }).fill("");
  await page.getByLabel("Source note", { exact: true }).fill("Corrected source note");
  await save(page, "Edit owner rent report");
  const edited = await get<Schemas["OwnerRentReportResponse"]>(
    request,
    `/api/owner-rent-reports/${items.items[0].id}`,
  );
  expect(edited.reportedAtUtc).toBe(items.items[0].reportedAtUtc);
  expect(edited.maskedReference).toBeNull();
  await page.goto(`/money?workflow=owner_rent_report.reject&target=${items.items[0].id}`);
  await page.getByLabel("Reason (required)").fill("Owner withdrew the claim");
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await save(page, "Reject owner rent report");
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
  await page.goto(`/money?record=report&id=${items.items[0].id}`);
  await page.getByRole("link", { name: "Record correction report", exact: true }).click();
  await expect(page.getByLabel("Owner (required)")).toHaveValue(f.owner);
  await expect(page.getByLabel("Received on (required)")).toHaveValue(f.today);
  await page.getByLabel("Amount (USD) (required)").fill("123.00");
  await expect(page.getByLabel("Reported at utc (required)", { exact: true })).toHaveCount(0);
  await save(page, "Record owner rent report");
  const replacement = (
    await get<Schemas["OwnerRentReportPageResponse"]>(
      request,
      `/api/owner-rent-reports?leaseId=${f.lease.id}`,
    )
  ).items.find((item) => item.replacesReportId === items.items[0].id)!;
  expect(replacement.status).toBe("pending");
  expect(replacement.reportedAtUtc).toBe(replacement.createdAt);
  await page.goto(`/money?record=report&id=${replacement.id}`);
  await expect(
    page.getByRole("link", { name: "Review report history", exact: true }),
  ).toBeVisible();
});

test("Owner duplicate creation cannot add income; explicit adoption recovers its original response", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    report = await ownerReport(request, f);
  await upload(request, "owner_rent_report", report.id);
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    receivedOn: f.today,
    amountMinor: 40000,
    currencyCode: "USD",
    receivedByPartyId: f.owner,
    paymentMethodKind: "bank_transfer",
    allocations: [{ expectationId: synced.items[0].id, amountMinor: 40000 }],
  });
  await page.goto(`/money?workflow=owner_rent_report.verify&target=${report.id}`);
  await expect(
    page.getByRole("heading", { name: "Verify owner rent report", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText(/operation's receipt key|server checks date-effective ownership/),
  ).toHaveCount(0);
  await page.getByLabel("Create a new receipt").check();
  await page.getByLabel("Rent period (required)").selectOption(synced.items[0].id);
  await page.getByLabel("Amount (USD) (required)").fill("399.99");
  await expect(
    page.getByRole("button", { name: "Verify owner rent report", exact: true }),
  ).toBeDisabled();
  await page.getByLabel("Amount (USD) (required)").fill("400.00");
  await page.getByLabel("Review note (required)").fill("Reviewed duplicate evidence");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByRole("button", { name: "Verify owner rent report", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Possible duplicate rent receipts", exact: true }),
  ).toBeVisible();
  expect(
    (await get<Schemas["OwnerRentReportResponse"]>(request, `/api/owner-rent-reports/${report.id}`))
      .status,
  ).toBe("pending");
  await page.getByRole("link", { name: "Start explicit adoption review", exact: true }).click();
  const discard = page.getByRole("button", { name: "Discard changes", exact: true });
  if (await discard.isVisible()) await discard.click();
  await page
    .getByRole("combobox", { name: "Existing receipt (required)", exact: true })
    .selectOption(receipt.id);
  await page.getByLabel("Review note (required)").fill("Explicit adoption of matching receipt");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  let calls = 0;
  await page.route(`**/api/owner-rent-reports/${report.id}/verify`, async (route) => {
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Verify owner rent report", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(calls).toBe(1);
  const final = await get<Schemas["OwnerRentReportResponse"]>(
    request,
    `/api/owner-rent-reports/${report.id}`,
  );
  expect(final.verifiedReceiptId).toBe(receipt.id);
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(1);
});

test("Owner report evidence archival retains history but cannot remove the last verified evidence", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    report = await ownerReport(request, f);
  await upload(request, "owner_rent_report", report.id);
  await upload(request, "owner_rent_report", report.id);
  await post(request, `/api/owner-rent-reports/${report.id}/verify`, {
    confirmed: true,
    reviewNote: "Available evidence reviewed",
    expectedRevision: 1,
    expectedRentLedgerRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    receiptIdempotencyKey: crypto.randomUUID(),
    allocations: [{ expectationId: synced.items[0].id, amountMinor: 40000 }],
  });
  await page.goto(`/money?record=report&id=${report.id}`);
  await page
    .getByRole("link", { name: "Archive evidence association", exact: true })
    .first()
    .click();
  await page.getByLabel("Reason (required)").fill("Keep one document in historical context");
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await page.getByRole("button", { name: "Archive evidence link", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await page.goto(`/money?record=report&id=${report.id}`);
  await page.getByText("Archived evidence history", { exact: true }).click();
  await expect(
    page.getByText("Keep one document in historical context", { exact: false }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Archive evidence association", exact: true }).click();
  await expect(page.getByRole("alert")).toHaveText(
    "Keep at least one available attachment on a verified owner report.",
  );
  await expect(page.getByRole("button", { name: "Archive evidence link" })).toHaveCount(0);
  const after = await get<Schemas["OwnerRentReportResponse"]>(
    request,
    `/api/owner-rent-reports/${report.id}`,
  );
  expect(after.evidenceCount).toBe(1);
  expect(after.financiallyEffective).toBe(true);
  await page.goto(`/money?tab=reports&leaseId=${f.lease.id}`);
  await page.getByText("More filters", { exact: true }).click();
  await page.getByRole("combobox", { name: "Supporting evidence" }).selectOption("true");
  await expect(page).toHaveURL(/hasEvidence=true/);
  await page.getByRole("combobox", { name: "Linked receipt" }).selectOption("active");
  await expect(page).toHaveURL(/receiptLifecycle=active/);
  await page.getByRole("combobox", { name: "Report status", exact: true }).selectOption("rejected");
  await expect(page.getByText("No records match these filters.", { exact: true })).toBeVisible();
  await page.getByRole("combobox", { name: "Report status", exact: true }).selectOption("verified");
  await expect(
    page.getByText("No records match these filters.", { exact: true }),
  ).not.toBeVisible();
  const reportCard = page
    .getByRole("region", { name: "Owner reports records", exact: true })
    .getByRole("article");
  const reportTitle = reportCard.getByRole("heading").getByRole("link", {
    name: `${after.ownerDisplayNameSnapshot} · ${formatDate(after.receivedOn)}`,
    exact: true,
  });
  await expect(reportTitle).toHaveAttribute("href", `/money?record=report&id=${report.id}`);
  await expect(reportTitle.locator("time")).toHaveAttribute("datetime", after.receivedOn);
  await expect(reportCard.locator("time")).toHaveCount(1);
});

test("Archived historical client owner can report a past payment without creating income", async ({
  page,
  request,
}) => {
  const property = await post<Schemas["PropertyMutationResponse"]>(
    request,
    "/__test__/historical-owner",
    {},
  );
  const ownerId = property.ownerships[0].partyId!;
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    partyKind: "individual",
    displayName: `Historical report tenant ${crypto.randomUUID()}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    spaceId: property.spaces[0].id,
    leaseKind: "residential",
    contractStartsOn: property.effectiveLocalDate,
    occupancyStartsOn: today,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 0,
    },
    participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, `/api/leases/${lease.id}/execute`, {
    confirmed: true,
    executedOn: today,
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: property.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
  });
  const ended = await request.put(`/api/properties/${property.id}/ownerships`, {
    data: {
      ownerships: [{ ownerKind: "local_operator" }],
      effectiveOn: today,
      expectedPropertyRevision: property.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(ended.ok(), await ended.text()).toBe(true);
  const party = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  await post(request, `/api/parties/${ownerId}/archive`, {
    confirmed: true,
    expectedRevision: party.revision,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/money?workflow=owner_rent_report.create&leaseId=${lease.id}`);
  await page.getByLabel("Received on (required)").fill(property.effectiveLocalDate);
  await page.getByLabel("Owner (required)").selectOption(ownerId);
  await expect(
    page.getByRole("region", { name: "Owner report review", exact: true }),
  ).toContainText("· Archived");
  await page.getByLabel("Amount (USD) (required)").fill("123.00");
  await page.getByLabel("Payment method (required)").selectOption("cash");
  await expect(page.getByLabel("Reported at utc (required)", { exact: true })).toHaveCount(0);
  await save(page, "Record owner rent report");
  const reports = await get<Schemas["OwnerRentReportPageResponse"]>(
    request,
    `/api/owner-rent-reports?leaseId=${lease.id}`,
  );
  expect(reports.items[0].currentOwnerState).toBe("archived");
  expect(reports.items[0].financiallyEffective).toBe(false);
});

async function expectRentCardPrepaidCheck(
  page: Page,
  leaseId: string,
  expectationId: string,
  status: string,
  displayedDate: string,
) {
  const filter = status === "Deposited" ? "&status=paid" : "";
  await page.goto(`/money?tab=rent&leaseId=${leaseId}${filter}`);
  const card = page.getByRole("article", { includeHidden: true }).filter({
    has: page.locator(`a[href="/money?record=expectation&id=${expectationId}"]`),
  });
  await expect(card).toBeAttached();
  const closedGroup = page.locator("details:not([open])").filter({ has: card });
  if (await closedGroup.count()) await closedGroup.locator("summary").click();
  await expect(card).toBeVisible();
  const checkSummary = card.locator(".record-title-line").filter({ hasText: "Prepaid check" });
  await expect(checkSummary.locator(".money-record-status")).toHaveText(status);
  await expect(checkSummary.locator("time")).toHaveText(displayedDate);
}

test("paid rent prompts review of its scheduled prepaid check on the card and detail", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const expectation = synced.items[0];
  const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
    request,
    "/api/prepaid-checks",
    {
      expectedRevision: synced.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      expectationId: expectation.id,
      payerPartyId: f.tenant.id,
      receivedOn: f.today,
      checkDatedOn: f.through,
    },
  );
  const message = "Rent is paid. Review the scheduled check before depositing.";
  const rentUrl = `/money?record=expectation&id=${expectation.id}`;
  await expectRentCardPrepaidCheck(
    page,
    f.lease.id,
    expectation.id,
    "Scheduled",
    formatDate(f.through),
  );
  await expect(page.getByText(message, { exact: true })).toHaveCount(0);

  await page.goto(rentUrl);
  await page.getByRole("button", { name: "Record payment", exact: true }).click();
  const allocations = page.getByRole("region", { name: "Apply payment to rent" });
  const period = allocations.getByRole("checkbox", {
    name: new RegExp(formatDate(expectation.periodStartsOn)),
  });
  const warning = allocations.getByText("A prepaid check is already scheduled for this period.", {
    exact: false,
  });
  await expect(warning).toBeVisible();
  await period.uncheck();
  await expect(warning).toHaveCount(0);
  await period.check();
  await expect(warning).toBeVisible();
  await page.getByLabel("Payment method kind (required)").selectOption("check");
  const viewCheck = allocations.getByRole("link", {
    name: "View prepaid check (opens in a new tab)",
  });
  await expect(viewCheck).toHaveAttribute("href", `/money?record=check&id=${check.id}`);
  const [checkPage] = await Promise.all([page.waitForEvent("popup"), viewCheck.click()]);
  await expect(
    checkPage.getByRole("heading", { name: "Scheduled check", exact: true }),
  ).toBeVisible();
  await checkPage.close();
  await expect(page.getByLabel("Payment method kind (required)")).toHaveValue("check");
  await save(page, "Record rent receipt");
  await expectRentCardPrepaidCheck(
    page,
    f.lease.id,
    expectation.id,
    "Scheduled",
    formatDate(f.through),
  );
  const card = page.getByRole("article").filter({ has: page.locator(`a[href="${rentUrl}"]`) });
  await expect(card.getByText("Paid", { exact: true })).toBeVisible();
  await expect(card.getByText(message, { exact: true })).toBeVisible();
  await card.getByRole("link").click();

  const detail = page.getByRole("region", { name: "Money record", exact: true });
  await expect(detail.getByText("Paid", { exact: true })).toBeVisible();
  await expect(detail.getByText("Scheduled", { exact: true })).toBeVisible();
  await expect(detail.getByText(message, { exact: true })).toBeVisible();
});

test("deposit action on paid rent reflects that the check receipt can be linked", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const synced = await schedule(request, f);
  const expectation = synced.items[0];
  const today = Date.parse(`${f.today}T12:00:00Z`);
  const receiptDate = new Date(today - 86400000).toISOString().slice(0, 10);
  const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
    request,
    "/api/prepaid-checks",
    {
      expectedRevision: synced.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      expectationId: expectation.id,
      payerPartyId: f.tenant.id,
      receivedOn: new Date(today - 2 * 86400000).toISOString().slice(0, 10),
      checkDatedOn: receiptDate,
    },
  );
  const receipt = await post<Schemas["app__modules__finance__api__router__ReceiptResponse"]>(
    request,
    "/api/rent-receipts",
    {
      expectedRevision: check.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      leaseId: f.lease.id,
      receivedOn: receiptDate,
      amountMinor: expectation.expectedAmountMinor,
      currencyCode: "USD",
      paymentMethodKind: "check",
      allocations: [
        { expectationId: expectation.id, amountMinor: expectation.expectedAmountMinor },
      ],
    },
  );
  await page.goto(`/money?record=check&id=${check.id}`);
  await expect(page.getByRole("button", { name: "Void prepaid check", exact: true })).toBeEnabled();
  const deposit = page.getByRole("button", { name: "Deposit prepaid check", exact: true });
  const linkReceipt = page.getByRole("button", { name: "Link existing receipt", exact: true });
  const depositExplanation = page.getByText(
    "Rent is already paid, and there’s no receipt to link to this check. If the check was never deposited, choose Void prepaid check.",
    { exact: true },
  );
  await expect(deposit).toHaveCount(0);
  await expect(depositExplanation).toHaveCount(0);
  await linkReceipt.click();
  await expect(
    page.getByRole("heading", { name: "Link existing receipt", exact: true }),
  ).toBeVisible();
  const requestedChange = page.getByRole("group", { name: "Requested change" });
  await expect(requestedChange.getByText("Receipt", { exact: true })).toBeVisible();
  await expect(requestedChange.getByRole("definition")).toContainText(
    `${formatDate(receiptDate)} · USD 1,000.00`,
  );
  await expect(
    requestedChange.getByRole("link", { name: /View recorded receipt/ }),
  ).toHaveAttribute("href", `/money?record=receipt&id=${receipt.id}`);
  await expect(requestedChange.getByRole("combobox")).toHaveCount(0);
  const depositDate = page.getByLabel("Deposit date (required)", { exact: true });
  await expect(depositDate).toHaveValue(receiptDate);
  const confirmation = page.getByRole("checkbox", {
    name: "I confirm this receipt is for this prepaid check",
    exact: true,
  });
  const submit = page.getByRole("button", { name: "Link existing receipt", exact: true });
  const linkHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  const [receiptBox, dateBox, confirmationBox, submitBox] = await Promise.all([
    requestedChange.getByRole("definition").boundingBox(),
    depositDate.boundingBox(),
    confirmation.boundingBox(),
    submit.boundingBox(),
  ]);
  expect(receiptBox!.y).toBeLessThan(dateBox!.y);
  expect(dateBox!.y).toBeLessThan(confirmationBox!.y);
  expect(confirmationBox!.y).toBeLessThan(submitBox!.y);
  await expect(submit).toBeDisabled();
  await expect(linkHint).toHaveText("Confirm the receipt is for this check.");
  await expect(submit).toHaveAccessibleDescription("Confirm the receipt is for this check.");
  await confirmation.check();
  await expect(submit).toBeEnabled();
  await expect(linkHint).toHaveCount(0);
  await depositDate.clear();
  await expect(submit).toBeDisabled();
  await expect(linkHint).toHaveText("Enter the deposit date.");
  await depositDate.fill(f.today);
  await expect(submit).toBeDisabled();
  await expect(linkHint).toContainText("Use the receipt date to link it.");
  await depositDate.fill(receiptDate);
  await expect(submit).toBeEnabled();
  await confirmation.uncheck();
  await expect(submit).toBeDisabled();
  await confirmation.check();
  await confirmation.press("Tab");
  await expect(submit).toBeFocused();
  await submit.press("Enter");
  await expect(page.getByRole("heading", { name: "Receipt linked", exact: true })).toBeVisible();
  const viewReceipt = page.getByRole("link", { name: "View receipt", exact: true });
  await expect(viewReceipt).toHaveAttribute("href", `/money?record=receipt&id=${receipt.id}`);
  await viewReceipt.click();
  await expect(page.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();
  const current = await get<Schemas["PrepaidCheckDetailResponse"]>(
    request,
    `/api/prepaid-checks/${check.id}`,
  );
  expect(current.receiptId).toBe(receipt.id);
  expect(current.depositedOn).toBe(receiptDate);
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(1);
});

test("scheduling lists only unpaid full periods without prepaid check history", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const lastMonth = new Date(Date.parse(`${f.start}T12:00:00Z`));
  lastMonth.setUTCMonth(lastMonth.getUTCMonth() + 5);
  const boundary = `${lastMonth.toISOString().slice(0, 7)}-15`;
  const synced = await post<Schemas["SynchronizeResponse"]>(
    request,
    `/api/leases/${f.lease.id}/rent-expectations/synchronize`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: f.lease.terms[0].id,
      scheduleAnchorOn: f.start,
      throughOn: boundary,
      responsibilityEndsOnOverride: boundary,
      overrideReason: "Partial final month in the rental agreement",
      overrideConfirmed: true,
    },
  );
  const [paid, partial, scheduled, voided, eligible] = synced.items.filter(
    (item) => !item.isProrated,
  );
  expect(synced.items.some((item) => item.isProrated)).toBe(true);
  const partialAmount = 10000;
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    expectedRevision: synced.rentLedgerRevision,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    receivedOn: f.today,
    amountMinor: paid.expectedAmountMinor + partialAmount,
    currencyCode: "USD",
    paymentMethodKind: "cash",
    allocations: [
      { expectationId: paid.id, amountMinor: paid.expectedAmountMinor },
      { expectationId: partial.id, amountMinor: partialAmount },
    ],
  });
  let revision = receipt.rentLedgerRevision;
  for (const period of [scheduled, voided]) {
    const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
      request,
      "/api/prepaid-checks",
      {
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
        expectationId: period.id,
        payerPartyId: f.tenant.id,
        receivedOn: f.today,
        checkDatedOn: period.periodEndsOn,
      },
    );
    revision = check.rentLedgerRevision;
    if (period === voided) {
      await post(request, `/api/prepaid-checks/${check.id}/void`, {
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
        confirmed: true,
        reason: "Check was never deposited",
      });
    }
  }
  await page.clock.setFixedTime(new Date(Date.parse(`${f.start}T12:00:00Z`) - 86400000));
  await page.goto(
    `/money?workflow=finance.prepaid_check.create&target=${f.lease.id}&child=${voided.id}`,
  );
  const picker = page.getByRole("combobox", { name: "Rent period (required)" });
  await expect(picker).toHaveValue("");
  await expect(picker.locator("option")).toHaveCount(2);
  await expect(picker.locator("option").last()).toHaveAttribute("value", eligible.id);
  const saveButton = page.getByRole("button", { name: "Schedule prepaid check", exact: true });
  await page.getByLabel("Check date (required)").fill(eligible.periodEndsOn);
  await expect(saveButton).toBeDisabled();
  await expect(saveButton).toHaveAccessibleDescription("Select a rent period.");
  await picker.selectOption(eligible.id);
  await expect(saveButton).toBeEnabled();

  await page.route("**/api/rent-expectations?*", async (route) => {
    const url = new URL(route.request().url());
    if (url.searchParams.get("leaseId") !== f.lease.id || url.searchParams.has("cursor")) {
      await route.continue();
      return;
    }
    url.searchParams.set("pageSize", "1");
    await route.fulfill({ response: await route.fetch({ url: url.toString() }) });
  });
  const scheduleUrl = `/money?workflow=finance.prepaid_check.create&target=${f.lease.id}`;
  await page.goto(`${scheduleUrl}&child=${eligible.id}`);
  await expect(picker).toHaveValue(eligible.id);
  await page.goto(scheduleUrl);
  await expect(picker.locator(`option[value="${eligible.id}"]`)).toHaveCount(0);
  await page.getByRole("button", { name: "Load more rent periods", exact: true }).click();
  await expect(picker.locator(`option[value="${eligible.id}"]`)).toHaveCount(1);
});

test("prepaid check scheduling, deposit and return distinguish scheduled money from received income", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    expectation = synced.items.find((item) => item.periodStartsOn === f.start)!;
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  await page.getByRole("button", { name: "Record prepaid check", exact: true }).click();
  const summary = page.getByRole("region", { name: "Check summary", exact: true });
  await expect(summary.getByText(f.property.displayName, { exact: true })).toBeVisible();
  await expect(summary.getByText("Full check amount", { exact: true })).toBeVisible();
  await expect(summary.getByText("USD 1,000.00", { exact: true })).toBeVisible();
  const rentPeriod = page.getByRole("combobox", { name: "Rent period (required)", exact: true });
  const alternative = synced.items.find((item) => item.id !== expectation.id && !item.isProrated)!;
  await rentPeriod.selectOption(alternative.id);
  await expect(summary).toContainText(
    `${formatDate(alternative.periodStartsOn)} – ${formatDate(alternative.periodEndsOn)}`,
  );
  await rentPeriod.selectOption(expectation.id);
  await expect(summary).toContainText(
    `${formatDate(expectation.periodStartsOn)} – ${formatDate(expectation.periodEndsOn)}`,
  );
  const payer = page.getByLabel("Payer (required)");
  await payer.selectOption(f.tenant.id);
  const receivedOn = page.getByLabel("Received on (required)");
  await expect(receivedOn).toHaveValue(f.property.effectiveLocalDate);
  const received = new Date(Date.parse(`${f.today}T12:00:00Z`) - 86400000)
    .toISOString()
    .slice(0, 10);
  const checkDate = page.getByLabel("Check date (required)");
  const scheduleButton = page.getByRole("button", { name: "Schedule prepaid check", exact: true });
  const saveHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  await expect(scheduleButton).toBeDisabled();
  await expect(saveHint).toHaveText("Enter the check date.");
  await expect(scheduleButton).toHaveAccessibleDescription("Enter the check date.");
  const dateProblem = page
    .getByRole("alert")
    .filter({ hasText: "Check date must be after Received on." });
  for (const invalidDate of [f.today, received]) {
    await checkDate.fill(invalidDate);
    await expect(dateProblem).toBeVisible();
    await expect(scheduleButton).toBeDisabled();
    await expect(saveHint).toHaveText("Check date must be after Received on.");
  }
  await receivedOn.fill(received);
  await checkDate.fill(f.today);
  await expect(dateProblem).toHaveCount(0);
  await expect(scheduleButton).toBeEnabled();
  await expect(saveHint).toHaveCount(0);
  await payer.selectOption("");
  await expect(scheduleButton).toBeDisabled();
  await expect(saveHint).toHaveText("Select a payer.");
  await payer.selectOption(f.tenant.id);
  await expect(scheduleButton).toBeEnabled();
  await receivedOn.clear();
  await expect(scheduleButton).toBeDisabled();
  await expect(saveHint).toHaveText("Enter the date you received the check.");
  await receivedOn.fill(received);
  await expect(scheduleButton).toBeEnabled();
  await expect(saveHint).toHaveCount(0);
  await save(page, "Schedule prepaid check");
  await expect(page.getByRole("heading", { name: "Check scheduled", exact: true })).toBeVisible();
  const checks = await get<Schemas["PrepaidCheckPageResponse"]>(
    request,
    `/api/prepaid-checks?leaseId=${f.lease.id}`,
  );
  expect(checks.items).toHaveLength(1);
  expect(checks.items[0].receivedOn).toBe(received);
  const viewCheck = page.getByRole("link", { name: "View prepaid check", exact: true });
  await expect(viewCheck).toHaveAttribute("href", `/money?record=check&id=${checks.items[0].id}`);
  await viewCheck.click();
  await expect(page.getByRole("heading", { name: "Scheduled check", exact: true })).toBeVisible();
  await expectRentCardPrepaidCheck(
    page,
    f.lease.id,
    expectation.id,
    "Scheduled",
    formatDate(f.today),
  );
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  const scheduledCheckLink = page.getByRole("link", { name: "View prepaid check", exact: true });
  const scheduledCheck = page.locator(".record-title-line").filter({ has: scheduledCheckLink });
  await expect(scheduledCheckLink).toHaveAttribute(
    "href",
    `/money?record=check&id=${checks.items[0].id}`,
  );
  await expect(scheduledCheck.locator(".money-record-status")).toHaveText("Scheduled");
  await expect(scheduledCheck.locator("time")).toHaveText(formatDate(f.today));
  await expect(scheduledCheck.locator("time")).toHaveAttribute("datetime", f.today);
  await expect(page.getByRole("button", { name: "Record prepaid check", exact: true })).toHaveCount(
    0,
  );
  await expect(page.getByRole("button", { name: "Record payment", exact: true })).toBeEnabled();
  await scheduledCheckLink.click();
  await expect(page.getByRole("heading", { name: "Scheduled check", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Deposit prepaid check", exact: true }).click();
  const depositDate = page.getByLabel("Deposit date (required)", { exact: true });
  const requestedChange = page.getByRole("group", { name: "Requested change" });
  await expect(requestedChange.locator("input, select").first()).toHaveAccessibleName(
    "Deposit date (required)",
  );
  await expect(requestedChange.getByRole("combobox")).toHaveCount(0);
  const depositSave = page.getByRole("button", { name: "Deposit prepaid check", exact: true });
  const depositHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  await expect(depositSave).toBeDisabled();
  await expect(depositHint).toHaveText("Enter the deposit date.");
  const depositConfirmation = page.getByRole("checkbox", {
    name: "I confirm I deposited this prepaid check",
    exact: true,
  });
  await depositConfirmation.check();
  await expect(depositSave).toBeDisabled();
  await expect(depositHint).toHaveText("Enter the deposit date.");
  await depositDate.fill(f.today);
  await expect(depositSave).toBeEnabled();
  await depositConfirmation.uncheck();
  await expect(depositSave).toBeDisabled();
  await expect(depositHint).toHaveText("Confirm you deposited the check.");
  await expect(depositSave).toHaveAccessibleDescription("Confirm you deposited the check.");
  await depositConfirmation.check();
  await expect(depositSave).toBeEnabled();
  await expect(depositHint).toHaveCount(0);
  const [confirmationBox, saveBox] = await Promise.all([
    depositConfirmation.boundingBox(),
    depositSave.boundingBox(),
  ]);
  expect(confirmationBox!.y).toBeLessThan(saveBox!.y);
  await depositConfirmation.press("Tab");
  await expect(depositSave).toBeFocused();
  await save(page, "Deposit prepaid check");
  await expect(page.getByRole("heading", { name: "Check deposited", exact: true })).toBeVisible();
  const depositedReceipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(depositedReceipts.items).toHaveLength(1);
  const viewReceipt = page.getByRole("link", { name: "View receipt", exact: true });
  await expect(viewReceipt).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${depositedReceipts.items[0].id}`,
  );
  await viewReceipt.click();
  await expect(page.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();
  await expectRentCardPrepaidCheck(
    page,
    f.lease.id,
    expectation.id,
    "Deposited",
    formatDate(f.today),
  );
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  await expect(
    page.getByRole("region", { name: "Rent balance" }).getByText("Paid", { exact: true }),
  ).toBeVisible();
  const depositedCheckLink = page.getByRole("link", { name: "View prepaid check", exact: true });
  await expect(depositedCheckLink).toHaveAttribute(
    "href",
    `/money?record=check&id=${checks.items[0].id}`,
  );
  const depositedCheck = page.locator(".record-title-line").filter({ has: depositedCheckLink });
  await expect(depositedCheck.locator(".money-record-status")).toHaveText("Deposited");
  await expect(depositedCheck.locator("time")).toHaveText(formatDate(f.today));
  await expect(depositedCheck.locator("time")).toHaveAttribute("datetime", f.today);
  await expect(
    page.getByRole("button", { name: /^(Record payment|Record prepaid check)$/ }),
  ).toHaveCount(0);
  await depositedCheckLink.click();
  const correlatedReceipt = page.getByRole("link", {
    name: "Correlated rent receipt",
    exact: true,
  });
  await expect(correlatedReceipt).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${depositedReceipts.items[0].id}`,
  );
  await correlatedReceipt.click();
  await expect(page.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();
  await page.goBack();
  await page.getByRole("button", { name: "Return prepaid check", exact: true }).click();
  const returnFields = requestedChange.locator("input, textarea");
  await expect(returnFields).toHaveCount(2);
  await expect(returnFields.nth(0)).toHaveAccessibleName("Returned on (required)");
  await expect(returnFields.nth(1)).toHaveAccessibleName("Reason (required)");
  const returnDate = returnFields.nth(0);
  const returnReason = returnFields.nth(1);
  const returnConfirmation = page.getByRole("checkbox", {
    name: "I confirm the bank returned this prepaid check",
    exact: true,
  });
  const returnSave = page.getByRole("button", { name: "Return prepaid check", exact: true });
  const returnHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  await expect(returnSave).toBeDisabled();
  await expect(returnHint).toHaveText("Enter the return date.");
  await returnDate.fill(f.today);
  await returnReason.fill("Check returned unpaid");
  await expect(returnSave).toBeDisabled();
  await expect(returnSave).toHaveAccessibleDescription("Confirm the bank returned the check.");
  await returnConfirmation.check();
  await expect(returnSave).toBeEnabled();
  await returnDate.clear();
  await expect(returnSave).toBeDisabled();
  await expect(returnHint).toHaveText("Enter the return date.");
  await returnDate.fill(f.today);
  await returnReason.fill("   ");
  await expect(returnSave).toBeDisabled();
  await expect(returnHint).toHaveText("Enter a reason for the return.");
  await returnReason.fill("Check returned unpaid");
  await expect(returnSave).toBeEnabled();
  await expect(returnHint).toHaveCount(0);
  await returnConfirmation.press("Tab");
  await expect(returnSave).toBeFocused();
  await save(page, "Return prepaid check");
  await expect(page.getByRole("heading", { name: "Check returned", exact: true })).toBeVisible();
  const viewRentDue = page.getByRole("link", { name: "View rent due", exact: true });
  await expect(viewRentDue).toHaveAttribute(
    "href",
    `/money?record=expectation&id=${expectation.id}`,
  );
  await viewRentDue.click();
  const rentBalance = page.getByRole("region", { name: "Rent balance", exact: true });
  await expect(rentBalance.getByText("Unpaid", { exact: true })).toBeVisible();
  await expect(
    rentBalance.getByText("Still due", { exact: true }).locator("..").getByRole("definition"),
  ).toHaveText("USD 1,000.00");
  const returned = await get<Schemas["PrepaidCheckResponse"]>(
    request,
    `/api/prepaid-checks/${checks.items[0].id}`,
  );
  expect(returned.status).toBe("returned");
  expect(returned.receipt?.voidedAt).toBeTruthy();
  await expectRentCardPrepaidCheck(
    page,
    f.lease.id,
    expectation.id,
    "Returned",
    formatDate(f.today),
  );
  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  const returnedCheckLink = page.getByRole("link", { name: "View prepaid check", exact: true });
  await expect(returnedCheckLink).toHaveAttribute("href", `/money?record=check&id=${returned.id}`);
  const returnedCheck = page.locator(".record-title-line").filter({ has: returnedCheckLink });
  await expect(returnedCheck.locator(".money-record-status")).toHaveText("Returned");
  await expect(returnedCheck.locator("time")).toHaveText(formatDate(f.today));
  await expect(returnedCheck.locator("time")).toHaveAttribute("datetime", f.today);
  await expect(page.getByRole("button", { name: "Record prepaid check", exact: true })).toHaveCount(
    0,
  );
  await expect(page.getByRole("button", { name: "Record payment", exact: true })).toBeEnabled();
  await returnedCheckLink.click();
  await expect(
    page.getByRole("button", { name: "Replace prepaid check", exact: true }),
  ).toBeEnabled();
});

async function depositFixture(request: APIRequestContext, f: Awaited<ReturnType<typeof fixture>>) {
  const account = await post<Schemas["DepositMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/security-deposit`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: f.lease.terms[0].id,
    },
  );
  const receipt = await post<
    Schemas["app__modules__finance__api__deposit_router__ReceiptMutationResponse"]
  >(request, `/api/security-deposits/${account.id}/receipts`, {
    expectedRevision: account.depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    amount: "400.00",
    currencyCode: "USD",
    receivedByKind: "local_operator",
    receivedFromPartyId: f.tenant.id,
  });
  return { account, receipt };
}

test("renewal deposit carryover can be voided from the renewal account", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 0, false, true);
  const original = await get<Schemas["LeaseResponse"]>(request, `/api/leases/${f.lease.id}`);
  const startsOn = original.contractEndsOn!;
  const option = await post<Schemas["LeaseMutationResponse"]>(
    request,
    `/api/leases/${original.id}/renewal-options`,
    {
      proposedStartsOn: startsOn,
      expectedLeaseRevision: original.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const optionId = option.renewalOptions[0].id;
  const decision = await request.patch(`/api/leases/${original.id}/renewal-options/${optionId}`, {
    data: {
      status: "exercised",
      decidedOn: f.today,
      expectedLeaseRevision: option.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(decision.ok(), await decision.text()).toBe(true);

  const renewal = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: f.property.spaces[0].id,
    leaseKind: "residential",
    contractStartsOn: startsOn,
    occupancyStartsOn: startsOn,
    predecessorLeaseId: original.id,
    renewalOptionId: optionId,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 100000,
    },
    participants: [{ tenantPartyId: f.tenant.id, participantRole: "primary_tenant" }],
  });
  const property = await get<Schemas["app__modules__portfolio__api__router__PropertyResponse"]>(
    request,
    `/api/properties/${f.property.id}`,
  );
  await post(request, `/api/leases/${renewal.id}/execute`, {
    expectedLeaseRevision: renewal.leaseRevision,
    expectedRevision: property.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: f.today,
  });

  const receipt = await post<
    Schemas["app__modules__finance__api__deposit_router__ReceiptMutationResponse"]
  >(request, `/api/leases/${original.id}/security-deposit/receipts`, {
    amount: "1000.00",
    receivedOn: f.today,
    receivedByKind: "local_operator",
    currencyCode: "USD",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const transfer = await post<Schemas["TransferMutationResponse"]>(
    request,
    `/api/leases/${renewal.id}/security-deposit/carry-over`,
    {
      fromLeaseId: original.id,
      fromExpectedRevision: receipt.depositAccountRevision,
      amount: "1000.00",
      transferredOn: startsOn,
      confirmed: true,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  );

  await page.goto(`/money?record=deposit&id=${transfer.toAccountId}`);
  const carryovers = page.getByRole("region", { name: "Deposit carryovers" });
  await expect(carryovers).toContainText("USD 1,000.00");
  await carryovers.getByRole("button", { name: "Void carryover", exact: true }).click();
  const submit = carryovers.getByRole("button", { name: "Void deposit carryover", exact: true });
  await expect(submit).toBeDisabled();
  await carryovers.getByLabel("Reason").fill("The renewed lease has a separately paid deposit");
  await carryovers.getByRole("checkbox", { name: /confirm this carryover/ }).check();
  await submit.click();
  await expect(carryovers.getByRole("status")).toHaveText("Deposit carryover voided.");
  await expect(carryovers).toContainText(
    "Voided · The renewed lease has a separately paid deposit",
  );
  const prior = await get<Schemas["DepositResponse"]>(
    request,
    `/api/security-deposits/${transfer.fromAccountId}`,
  );
  expect(prior.transferredOutAmount).toBe("0.00");
  expect(prior.depositAccountRevision).toBe(receipt.depositAccountRevision + 2);
});

test("deposit queue identifies whole-property scope and clears visible filters", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(
    `/money?tab=deposits&propertyId=${f.property.id}&ownerId=${f.owner}&queueStage=needs_review&deadlineState=overdue`,
  );
  await expect(
    page.getByText(`Whole-property deposit queue for ${f.property.displayName}.`, { exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Open workspace deposits" })).toHaveAttribute(
    "href",
    "/money?tab=deposits",
  );
  const stage = page.getByRole("combobox", { name: "Next step", exact: true });
  const deadline = page.getByRole("combobox", { name: "Settlement deadline", exact: true });
  await expect(stage).toHaveValue("needs_review");
  await expect(deadline).toHaveValue("overdue");
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(stage).toHaveValue("");
  await expect(deadline).toHaveValue("");
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(page).not.toHaveURL(/queueStage=|deadlineState=/);
});

test("deposit interest review uses exact cents and requires renewed approval for an override", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    { account, receipt } = await depositFixture(request, f);
  const settlement = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.through,
      legalRuleReference: "Operator-entered test rule, not legal advice",
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Operator requested early review",
    },
  );
  await page.goto(
    `/money?workflow=finance.deposit_credit.create&target=${account.id}&child=${settlement.id}`,
  );
  await page.getByLabel("Kind (required)").selectOption("interest");
  await page.getByLabel("Amount (required)").fill("1.00");
  await page.getByLabel("Description (required)").fill("Reviewed simple interest");
  await page.getByLabel("Calculator principal", { exact: true }).fill("1000.00");
  await page.getByLabel("Annual interest rate (%)", { exact: true }).fill("5");
  await page.getByLabel("Starts on", { exact: true }).fill("2025-01-01");
  await page.getByLabel("Ends on", { exact: true }).fill("2025-01-31");
  const review = page.getByRole("region", { name: "Simple interest review", exact: true });
  await expect(review).toContainText("30 days · Calculated interest: USD 4.11");
  await expect(
    page.getByRole("button", { name: "Add settlement credit", exact: true }),
  ).toBeDisabled();
  await review.getByRole("button", { name: "Use calculated interest", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Add settlement credit", exact: true }),
  ).toBeEnabled();
  await page.getByLabel("Annual interest rate (%)", { exact: true }).fill("6");
  await expect(
    page.getByRole("button", { name: "Add settlement credit", exact: true }),
  ).toBeDisabled();
  await expect(review).toContainText("USD 4.93");
  await page.getByLabel("Amount (required)").fill("5.00");
  await page.getByLabel("Override reason", { exact: true }).fill("Documented applied adjustment");
  await save(page, "Add settlement credit");
  const current = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${settlement.id}`,
  );
  expect(current.credits[0]).toMatchObject({
    amount: "5.00",
    calculatedAmount: "4.93",
    dayCount: 30,
    calculatorPrincipal: "1000.00",
    annualRateBasisPoints: 600,
    overrideReason: "Documented applied adjustment",
  });
  await page.goto(`/money?record=settlement&id=${settlement.id}`);
  await page.getByText("Interest calculation", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Credits", exact: true })).toContainText(
    "Annual interest rate",
  );
  await expect(page.getByRole("region", { name: "Credits", exact: true })).toContainText("6%");
  await expect(page.getByRole("region", { name: "Credits", exact: true })).toContainText(
    "USD 4.93",
  );
  await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
    "Operator-entered test rule",
  );
  await page.setViewportSize({ width: 390, height: 900 });
  for (const theme of ["light", "dark"]) {
    await page.goto("/settings");
    await page
      .getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true })
      .check();
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();
    await page.goto(`/money?record=settlement&id=${settlement.id}`);
    await page.getByText("Interest calculation", { exact: true }).click();
    await expect(page.getByRole("region", { name: "Credits", exact: true })).toContainText(
      "USD 4.93",
    );
    await page.evaluate(axe.source);
    expect(
      await page.evaluate(async () =>
        (
          await window.axe.run(document, {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
          })
        ).violations.map((item) => item.id),
      ),
    ).toEqual([]);
  }
});

test("deposit Party selection reviews duplicate receipts and retains void replacement history", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    { account, receipt } = await depositFixture(request, f);
  await page.goto(`/money?workflow=finance.deposit_receipt.create&target=${account.id}`);
  const people = page.getByRole("region", { name: "Payer and recipient" });
  const details = page.getByRole("region", { name: "Payment details" });
  await expect(
    people.getByRole("button", { name: `Use ${f.tenant.displayName} (primary tenant)` }),
  ).toBeVisible();
  await expect(people.getByRole("combobox", { name: "Recipient type" })).toHaveValue(
    "local_operator",
  );
  expect(
    await people.evaluate((element) =>
      Boolean(
        element.compareDocumentPosition(document.querySelector('[aria-label="Payment details"]')!) &
        Node.DOCUMENT_POSITION_FOLLOWING,
      ),
    ),
  ).toBe(true);
  await page.getByLabel("Find a person or business", { exact: true }).fill(f.tenant.displayName);
  await page.getByRole("button", { name: `Select ${f.tenant.displayName}`, exact: true }).click();
  await page.getByLabel("Received on (required)").fill(f.today);
  const amount = details.getByLabel("Amount (required)");
  await expect(amount).toHaveValue("600.00");
  await expect(amount).toHaveAccessibleDescription(
    "Still to collect after this payment · USD 0.00",
  );
  await amount.clear();
  await expect(amount).toHaveAccessibleDescription("Still to collect now · USD 600.00");
  await amount.fill("1,000.00");
  await expect(amount).toHaveAccessibleDescription(
    "Collected overage after this payment · USD 400.00",
  );
  await expect(page.getByRole("region", { name: "Deposit overage confirmation" })).toBeVisible();
  await amount.fill("400");
  await expect(amount).toHaveAccessibleDescription(
    "Still to collect after this payment · USD 200.00",
  );
  await expect(page.getByRole("region", { name: "Deposit overage confirmation" })).toHaveCount(0);
  const duplicate = page.getByRole("region", {
    name: "Possible duplicate deposit payments",
    exact: true,
  });
  await expect(duplicate).toContainText("USD 400.00");
  await expect(
    page.getByRole("button", { name: "Record deposit payment", exact: true }),
  ).toBeDisabled();
  await duplicate
    .getByRole("button", { name: "Record separate deposit payment", exact: true })
    .click();
  await save(page, "Record deposit payment");
  await page.goto(
    `/money?workflow=finance.deposit_receipt.void&target=${account.id}&child=${receipt.id}`,
  );
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Receipt correction preserves history");
  await save(page, "Void deposit receipt");
  const balance = page.getByRole("region", { name: "Current deposit balance" });
  await expect(balance).toContainText("USD 600.00");
  await balance
    .getByRole("link", { name: "Record replacement deposit payment", exact: true })
    .click();
  await expect(page.getByLabel("Amount (required)")).toHaveValue("400.00");
  await page.getByRole("button", { name: "Record separate deposit payment", exact: true }).click();
  await save(page, "Record deposit payment");
  await expect(page.getByRole("heading", { name: "Replacement deposit recorded" })).toBeVisible();
  await expect(balance).toContainText("USD 200.00");
  await expect(page.getByRole("link", { name: "View replacement payment" })).toBeVisible();
  const receipts = await get<
    Schemas["app__modules__finance__api__deposit_router__ReceiptResponse"][]
  >(request, `/api/security-deposits/${account.id}/receipts`);
  expect(receipts).toHaveLength(3);
  expect(receipts.find((item) => item.replacesReceiptId === receipt.id)?.lifecycleStatus).toBe(
    "active",
  );
});

test("deposit duplicate refunds require separate-payment review and preserve replacement lineage", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 0, true, true),
    { account, receipt } = await depositFixture(request, f);
  const draft = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.through,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Early settlement requested by operator",
    },
  );
  const approved = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}/approve`,
    {
      expectedRevision: draft.depositAccountRevision,
      approvalFingerprint: draft.approvalFingerprint,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  );
  const first = await post<
    Schemas["app__modules__finance__api__deposit_router__RefundMutationResponse"]
  >(request, `/api/security-deposit-settlements/${draft.id}/refunds`, {
    expectedRevision: approved.depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    paidOn: f.today,
    amount: "100.00",
    currencyCode: "USD",
    recipientPartyId: f.tenant.id,
  });
  await page.goto(
    `/money?tab=reporting&report=deposits&metric=recordedDepositObligation&accountView=refund_due&propertyId=${f.property.id}`,
  );
  const obligation = page.locator(".deposit-obligation-card");
  await expect(obligation).toContainText("Approved refund still due: USD 300.00");
  await obligation.getByRole("link", { name: "View settlement", exact: true }).click();
  await expect(page.getByRole("region", { name: "Settlement calculation" })).toContainText(
    "USD 300.00",
  );
  await page.goto(
    `/money?workflow=finance.deposit_refund.create&target=${account.id}&child=${draft.id}`,
  );
  const recipient = page.getByRole("group", { name: "Refund recipient" });
  await recipient
    .getByRole("button", { name: `Use deposit payer ${f.tenant.displayName}` })
    .click();
  await expect(recipient.getByText(`Selected recipient · ${f.tenant.displayName}`)).toBeVisible();
  expect(
    await recipient.evaluate((element) =>
      Boolean(
        element.compareDocumentPosition(document.querySelector('[aria-label="Refund details"]')!) &
        Node.DOCUMENT_POSITION_FOLLOWING,
      ),
    ),
  ).toBe(true);
  await page.getByLabel("Paid on (required)").fill(f.today);
  const refundAmount = page.getByLabel("Amount (required)");
  await expect(refundAmount).toHaveAccessibleDescription("Refund still due now · USD 300.00");
  await refundAmount.fill("325");
  await expect(refundAmount).toHaveAccessibleDescription(
    "Amount over the approved refund after this payment · USD 25.00",
  );
  await refundAmount.fill("100");
  await expect(refundAmount).toHaveAccessibleDescription(
    "Refund still due after this refund · USD 200.00",
  );
  const duplicate = page.getByRole("region", {
    name: "Possible duplicate deposit payments",
    exact: true,
  });
  await expect(
    page.getByRole("button", { name: "Record deposit refund", exact: true }),
  ).toBeDisabled();
  await duplicate
    .getByRole("button", { name: "Record separate deposit payment", exact: true })
    .click();
  await save(page, "Record deposit refund");
  await page.goto(
    `/money?workflow=finance.deposit_refund.void&target=${account.id}&child=${first.id}`,
  );
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Correct recipient payment evidence");
  await save(page, "Void deposit refund");
  const balance = page.getByRole("region", { name: "Current deposit balance" });
  await expect(balance).toContainText("USD 300.00");
  await balance.getByRole("link", { name: "Record replacement refund", exact: true }).click();
  await expect(page.getByLabel("Amount (required)")).toHaveValue("100.00");
  // Another identical active refund still requires explicit separate-payment confirmation.
  await page.getByRole("button", { name: "Record separate deposit payment", exact: true }).click();
  await save(page, "Record deposit refund");
  await expect(page.getByRole("heading", { name: "Replacement refund recorded" })).toBeVisible();
  await expect(balance).toContainText("USD 200.00");
  await expect(page.getByRole("link", { name: "View replacement payment" })).toBeVisible();
  const current = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}`,
  );
  expect(current.refunds).toHaveLength(3);
  expect(current.refunds.find((item) => item.replacesRefundId === first.id)?.voidedAt).toBeNull();
  await page.goto(`/money?tab=deposits&propertyId=${f.property.id}`);
  await page.getByText("More filters", { exact: true }).press("Enter");
  await page
    .getByRole("combobox", { name: "Settlement status", exact: true })
    .selectOption("approved");
  await page
    .getByRole("combobox", { name: "Unresolved deposit balance", exact: true })
    .selectOption("true");
  const depositRecords = page.getByRole("region", { name: "Deposits records", exact: true });
  const card = depositRecords.getByRole("article").filter({
    has: page.getByRole("link", { name: "Suite 101", exact: true }),
  });
  await expect(card).toContainText(`Lease ${formatDate(f.start)} – ${formatDate(f.through)}`);
  await expect(card).toContainText("Agreed deposit");
  await expect(card).toContainText("USD 1,000.00");
  await expect(
    depositRecords.getByRole("region", { name: "Refund due", exact: true }),
  ).toContainText("1 deposit");
  await expect(card).toContainText("Refund still due");
  await expect(card).toContainText("USD 200.00");
  await expect(card).toContainText(formatDate(f.through));
  await expect(
    card.getByRole("link", { name: "Record deposit refund", exact: true }),
  ).toHaveAttribute(
    "href",
    `/money?workflow=finance.deposit_refund.create&target=${account.id}&child=${draft.id}`,
  );
  await expect(
    depositRecords.getByRole("link", { name: "Suite 101", exact: true }),
  ).toHaveAttribute("href", `/money?record=deposit&id=${account.id}`);
  const rental = depositRecords.getByRole("combobox", { name: "Home, unit or suite", exact: true });
  await rental.selectOption({ label: f.property.spaces[0].displayName });
  await expect(page).toHaveURL(new RegExp(`spaceId=${f.property.spaces[0].id}`));
  await expect(depositRecords.getByText("More filters · 3 active", { exact: true })).toBeVisible();
  await expect(
    depositRecords.getByRole("link", { name: "Suite 101", exact: true }),
  ).toHaveAttribute("href", `/money?record=deposit&id=${account.id}`);
  const depositLink = depositRecords.getByRole("link", {
    name: "Suite 101",
    exact: true,
  });
  await depositLink.click();
  await page.getByRole("link", { name: /Back to Money|Back to deposits/i }).click();
  await expect(page).toHaveURL(new RegExp(`spaceId=${f.property.spaces[0].id}`));
  await expect(depositLink).toBeFocused();
  await expect(rental).toHaveValue(f.property.spaces[0].id);
  await rental.selectOption({ label: "Any" });
  await expect(page).not.toHaveURL(/spaceId=/);
});

test("draft deposit evidence can be archived without losing its file or deduction history", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    { account, receipt } = await depositFixture(request, f);
  const draft = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.through,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Review retained evidence",
    },
  );
  const deduction = await post<Schemas["DeductionLineMutationResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}/deductions`,
    {
      expectedRevision: draft.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      category: "damage",
      amount: "3.00",
      description: "Explicit operator deduction",
      rationale: "Review attachment before approval",
    },
  );
  await page.goto(`/money?tab=deposits&propertyId=${f.property.id}`);
  const work = page.getByRole("region", { name: "Needs review", exact: true });
  await work.getByRole("link", { name: "Review deduction evidence", exact: true }).click();
  const beforeApproval = page.getByRole("region", { name: "Before approval", exact: true });
  await expect(
    beforeApproval.getByRole("link", { name: "Explicit operator deduction" }),
  ).toHaveAttribute("href", `#deduction-${deduction.id}`);
  await expect(
    page.getByRole("button", { name: "Approve deposit settlement", exact: true }),
  ).toHaveCount(0);
  await page.goto(
    `/money?workflow=file.upload&entityType=security_deposit_deduction&entityId=${deduction.id}&accountId=${account.id}`,
  );
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "deduction-proof.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Operator-reviewed evidence"),
  });
  await save(page, "Attach supporting evidence");
  const settlementRoute = `**/api/security-deposit-settlements/${draft.id}`;
  await page.goto(
    `/money?workflow=finance.deposit_settlement.approve&target=${account.id}&child=${draft.id}`,
  );
  const approval = page.getByLabel("I confirm this action", { exact: true });
  await approval.check();
  await page.route(settlementRoute, async (route) => {
    const response = await route.fetch();
    const data = (await response.json()) as Schemas["SettlementResponse"];
    data.deductions[0].evidenceIssues = [
      {
        code: "file_unavailable",
        label: "deduction-proof.txt",
        message: "The attached file is unavailable.",
        blocking: true,
      },
    ];
    data.approvalBlockers = [
      {
        deductionId: deduction.id,
        description: "Explicit operator deduction",
        message: "Review supporting evidence for this deduction.",
      },
    ];
    await route.fulfill({ response, json: data });
  });
  await page
    .getByRole("group", { name: "Form actions", exact: true })
    .locator('button[type="submit"]')
    .click();
  const comparison = page.getByRole("region", { name: "Current source review" });
  await expect(
    comparison.getByRole("row", { name: /Evidence review for Explicit operator deduction/ }),
  ).toContainText("The attached file is unavailable.");
  await comparison.getByRole("button", { name: "Use latest proposal" }).click();
  await expect(approval).not.toBeChecked();
  await expect(page.getByRole("region", { name: "Before approval" })).toBeVisible();
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await expect(page.getByRole("region", { name: "Deductions" })).toContainText(
    "Unavailable evidence · deduction-proof.txt",
  );
  await expect(
    page.getByRole("button", { name: "Approve deposit settlement", exact: true }),
  ).toHaveCount(0);
  await page.unroute(settlementRoute);
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await page.getByText("Preview deposit statement", { exact: true }).click();
  const statement = page.getByRole("region", { name: "Deposit statement preview" });
  await expect(statement).not.toContainText("deduction-proof.txt");
  await page
    .getByRole("checkbox", { name: "deduction-proof.txt · Explicit operator deduction" })
    .check();
  await expect(statement).toContainText("Evidence references for Explicit operator deduction");
  await expect(statement).toContainText("deduction-proof.txt");
  await page
    .getByRole("link", { name: "Archive deposit evidence association", exact: true })
    .click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Wrong association, keep the retained file");
  await save(page, "Archive deposit evidence association");
  const current = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}`,
  );
  const evidence = current.deductions[0].evidence[0];
  expect(evidence).toMatchObject({
    originalName: "deduction-proof.txt",
    available: true,
    archiveReason: "Wrong association, keep the retained file",
  });
  expect(evidence.archivedAt).not.toBeNull();
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await expect(
    page.getByRole("link", { name: "Archive deposit evidence association", exact: true }),
  ).toHaveCount(0);
  await page.getByText("Archived deduction evidence history", { exact: true }).click();
  await expect(
    page.locator("details").filter({ hasText: "Archived deduction evidence history" }),
  ).toContainText("deduction-proof.txt");
});

test("deposit replacement copies only selected deductions, credits and evidence", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const { account, receipt } = await depositFixture(request, f);
  const timing = {
    settlementDueOn: f.through,
    eligibilityOverrideConfirmed: true,
    eligibilityOverrideReason: "Reviewed settlement before move-out",
  };
  const draft = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      ...timing,
      idempotencyKey: crypto.randomUUID(),
      expectedRevision: receipt.depositAccountRevision,
    },
  );
  const deduction = await post<Schemas["DeductionLineMutationResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}/deductions`,
    {
      expectedRevision: draft.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      category: "damage",
      amount: "10.00",
      description: "Repair wall",
      rationale: "Verified repair",
    },
  );
  await post(request, `/api/security-deposit-settlements/${draft.id}/credits`, {
    expectedRevision: deduction.depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    kind: "other",
    amount: "5.00",
    description: "Credit to omit",
  });
  await page.goto(
    `/money?workflow=file.upload&entityType=security_deposit_deduction&entityId=${deduction.id}&accountId=${account.id}`,
  );
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "repair-proof.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Replacement test proof"),
  });
  await save(page, "Attach supporting evidence");
  const original = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}`,
  );
  const current = await get<Schemas["DepositResponse"]>(
    request,
    `/api/security-deposits/${account.id}`,
  );
  await post(request, `/api/security-deposit-settlements/${draft.id}/void`, {
    expectedRevision: current.depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    reason: "Revisit the retained items",
  });
  await page.goto(
    `/money?workflow=finance.deposit_settlement.create&target=${account.id}&replacesSettlementId=${draft.id}`,
  );
  const copy = page.getByRole("group", {
    name: "Copy items from the original settlement (optional)",
  });
  await copy.getByRole("checkbox", { name: /Repair wall/ }).check();
  await copy.getByRole("checkbox", { name: "repair-proof.txt" }).check();
  await expect(copy.getByRole("checkbox", { name: /Credit to omit/ })).not.toBeChecked();
  await expect(page.getByRole("region", { name: "Replacement draft preview" })).toContainText(
    "USD 390.00",
  );
  await page.getByLabel("Settlement deadline (required)").fill(f.through);
  await page.getByLabel("Eligibility override confirmed", { exact: true }).check();
  await page
    .getByLabel("Eligibility override reason", { exact: true })
    .fill(timing.eligibilityOverrideReason);
  await save(page, "Prepare replacement settlement");
  const replacementAccount = await get<Schemas["DepositResponse"]>(
    request,
    `/api/security-deposits/${account.id}`,
  );
  const replacement = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${replacementAccount.settlementId}`,
  );
  expect(replacement.status).toBe("draft");
  expect(replacement.credits).toHaveLength(0);
  expect(replacement.deductions).toHaveLength(1);
  expect(replacement.deductions[0].evidence[0].fileId).toBe(
    original.deductions[0].evidence[0].fileId,
  );
  expect(replacement.deductions[0].evidence[0].linkId).not.toBe(
    original.deductions[0].evidence[0].linkId,
  );
});

test("deposit approval compares concurrent changes and requires a fresh confirmation", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const { account, receipt } = await depositFixture(request, f);
  const settlement = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.today,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Reviewed early settlement",
    },
  );
  const path = `/api/security-deposit-settlements/${settlement.id}`;
  await page.goto(
    `/money?workflow=finance.deposit_settlement.approve&target=${account.id}&child=${settlement.id}`,
  );
  const confirmed = page.getByLabel("I confirm this action", { exact: true });
  await confirmed.check();
  const adjusted = await request.patch(path, {
    data: {
      expectedRevision: settlement.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.through,
      legalRuleReference: "Updated settlement schedule",
    },
  });
  expect(adjusted.ok(), await adjusted.text()).toBe(true);
  const { depositAccountRevision } =
    (await adjusted.json()) as Schemas["SettlementMutationResponse"];
  const extra = await post<
    Schemas["app__modules__finance__api__deposit_router__ReceiptMutationResponse"]
  >(request, `/api/security-deposits/${account.id}/receipts`, {
    expectedRevision: depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    receivedOn: f.today,
    receivedByKind: "local_operator",
    receivedFromPartyId: f.tenant.id,
    currencyCode: "USD",
    amount: "50.00",
  });
  await post(request, `${path}/credits`, {
    expectedRevision: extra.depositAccountRevision,
    idempotencyKey: crypto.randomUUID(),
    kind: "other",
    description: "Recorded credit",
    amount: "5.00",
  });
  let approvals = 0;
  page.on("request", (entry) => {
    if (entry.method() === "POST" && entry.url().endsWith(`${path}/approve`)) approvals++;
  });
  const submit = page
    .getByRole("group", { name: "Form actions", exact: true })
    .locator('button[type="submit"]');
  await submit.click();
  const comparison = page.getByRole("region", { name: "Current source review" });
  await expect(comparison.getByRole("heading")).toBeFocused();
  const deadline = comparison.getByRole("row", { name: /Settlement deadline/ });
  await expect(deadline).toContainText(formatDate(f.today));
  await expect(deadline).toContainText(formatDate(f.through));
  await expect(comparison.getByRole("row", { name: /Included receipt.*USD 50.00/ })).toBeVisible();
  await expect(comparison.getByRole("row", { name: /Credit.*Recorded credit/ })).toBeVisible();
  await expect(comparison.getByRole("row", { name: /Proposed refund/ })).toContainText(
    "USD 455.00",
  );
  expect(approvals).toBe(0);
  await comparison.getByRole("button", { name: "Use latest proposal" }).click();
  await expect(confirmed).not.toBeChecked();
  await expect(submit).toBeDisabled();
  await expect(page.getByRole("region", { name: "Settlement calculation" })).toContainText(
    "USD 455.00",
  );
  await confirmed.check();
  await save(page, "Approve updated settlement");
  expect(approvals).toBe(1);
  expect(await get<Schemas["SettlementResponse"]>(request, path)).toMatchObject({
    status: "approved",
    refundDue: "455.00",
  });
});

test("deposit account receipt and zero-dollar settlement approval/completion are separate actions", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/money?workflow=finance.deposit_account.create&leaseId=${f.lease.id}`);
  await expect(page.getByRole("region", { name: "Security deposit summary" })).toContainText(
    "USD 1,000.00",
  );
  await save(page, "Create deposit account");
  const account = await get<Schemas["DepositResponse"]>(
    request,
    `/api/leases/${f.lease.id}/security-deposit`,
  );
  await page.goto(`/money?workflow=finance.deposit_account.create&leaseId=${f.lease.id}`);
  await expect(
    page.getByRole("link", { name: "View security deposit", exact: true }),
  ).toHaveAttribute("href", `/money?record=deposit&id=${account.id}`);
  await page.goto(`/money?tab=deposits&propertyId=${f.property.id}`);
  const depositLink = page.getByRole("link", {
    name: f.property.spaces[0].displayName,
    exact: true,
  });
  await expect(depositLink).toHaveAccessibleDescription(
    `Lease ${formatDate(f.start)} · Month-to-month`,
  );
  await page.goto(`/money?record=deposit&id=${account.id}`);
  await expect(
    page.getByRole("button", { name: "Record deposit payment", exact: true }),
  ).toBeVisible();
  const depositBalance = page.getByRole("region", { name: "Deposit balance and next step" });
  await expect(depositBalance.getByText("Still to collect")).toBeVisible();
  await page.getByText("More deposit actions", { exact: true }).click();
  await page.getByRole("button", { name: "Prepare deposit settlement", exact: true }).click();
  const deadline = page.getByLabel("Settlement deadline (required)");
  await expect(deadline).toHaveAccessibleDescription(
    "Use the deadline you have determined for this deposit return.",
  );
  await deadline.fill(f.through);
  await page.getByLabel("Eligibility override confirmed", { exact: true }).check();
  await page
    .getByLabel("Eligibility override reason", { exact: true })
    .fill("Explicit test settlement before move-out");
  await save(page, "Prepare deposit settlement");
  await expect(page.getByRole("heading", { name: "Settlement draft prepared" })).toBeVisible();
  await expect(page.getByText(/Open the settlement to add any deductions/)).toBeVisible();
  const updated = await get<Schemas["DepositResponse"]>(
    request,
    `/api/security-deposits/${account.id}`,
  );
  expect(updated.settlementId).toBeTruthy();
  await page.goto(`/money?record=deposit&id=${account.id}`);
  await page.getByRole("link", { name: "Continue settlement", exact: true }).click();
  await expect(page).toHaveURL(`/money?record=settlement&id=${updated.settlementId}`);
  await page.getByRole("button", { name: "Approve deposit settlement", exact: true }).click();
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  const approvalAction = page.getByRole("button", {
    name: "Approve deposit settlement",
    exact: true,
  });
  await expect(approvalAction).toBeDisabled();
  await expect(
    page.getByText("Confirm that no deposit receipts are recorded.", { exact: true }),
  ).toBeVisible();
  await page.getByLabel("I confirm no deposit receipts are recorded", { exact: true }).check();
  await save(page, "Approve deposit settlement");
  await expect(page.getByRole("heading", { name: "Settlement approved" })).toBeVisible();
  await page.goto(`/money?record=deposit&id=${account.id}`);
  await expect(depositBalance.getByText("Refund still due")).toBeVisible();
  await expect(
    depositBalance.getByRole("button", { name: "Record deposit refund", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Complete deposit settlement", exact: true }).click();
  await expect(
    page.getByText(
      "Confirm that no refund is due. Completing the settlement closes it without recording a payment.",
    ),
  ).toBeVisible();
  await page.getByRole("checkbox", { name: "I confirm no refund is due", exact: true }).check();
  await save(page, "Complete deposit settlement");
  await expect(page.getByText(/Open the completed settlement to review or print/)).toBeVisible();
  expect(
    (
      await get<Schemas["SettlementResponse"]>(
        request,
        `/api/security-deposit-settlements/${updated.settlementId}`,
      )
    ).status,
  ).toBe("completed");
});

test("settlement evidence, child deletion recovery and partial refunds preserve held-money arithmetic", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    paid = await expense(request, f),
    replacementExpense = await expense(request, f, "Second repair"),
    periods = await schedule(request, f);
  const inspection = await post<Schemas["ReportResponse"]>(
    request,
    `/api/leases/${f.lease.id}/condition-reports`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      reportKind: "pre_move_in",
      walkthroughOn: f.today,
      conductedBy: "Operator",
      areas: [
        {
          displayName: "Kitchen",
          observations: [{ itemName: "Counter", conditionState: "good", isCompleted: true }],
        },
      ],
    },
  );
  const account = await post<Schemas["DepositMutationResponse"]>(
    request,
    `/api/leases/${f.lease.id}/security-deposit`,
    { expectedRevision: 0, idempotencyKey: crypto.randomUUID(), leaseTermId: f.lease.terms[0].id },
  );
  const depositUrl = `/money?record=deposit&id=${account.id}`;
  await page.goto(depositUrl);
  const collection = page.getByRole("region", { name: "Deposit balance and next step" });
  await expect(collection.getByText("Deposit fully received", { exact: true })).toHaveCount(0);
  await collection.getByRole("button", { name: "Record deposit payment", exact: true }).click();
  await expect(page.getByLabel("Amount (required)")).toHaveValue("1000.00");
  await expect(page.getByLabel("Received on (required)")).toHaveValue(f.today);
  await page.getByLabel("Find a person or business", { exact: true }).fill(f.tenant.displayName);
  await page.getByRole("button", { name: `Select ${f.tenant.displayName}`, exact: true }).click();
  await save(page, "Record deposit payment");
  await page.goto(depositUrl);
  await expect(collection.getByText("Deposit fully received", { exact: true })).toBeVisible();
  await expect(
    collection.getByRole("button", { name: "Record deposit payment", exact: true }),
  ).toHaveCount(0);
  await expect(
    collection.getByRole("button", { name: "Record extra deposit payment", exact: true }),
  ).not.toBeVisible();
  await collection.getByText("More deposit actions", { exact: true }).click();
  await collection
    .getByRole("navigation", { name: "More deposit actions" })
    .getByRole("button", { name: "Record extra deposit payment", exact: true })
    .click();
  await expect(page).toHaveURL(
    `/money?workflow=finance.deposit_receipt.create&target=${account.id}`,
  );
  await page.getByLabel("Amount (required)").fill("25.00");
  await expect(page.getByRole("region", { name: "Deposit overage confirmation" })).toBeVisible();
  await page.goto(`/money?workflow=finance.deposit_settlement.create&target=${account.id}`);
  await page.getByLabel("Settlement deadline (required)").fill(f.through);
  await page.getByLabel("Eligibility override confirmed", { exact: true }).check();
  await page
    .getByLabel("Eligibility override reason", { exact: true })
    .fill("Operator requested early settlement review");
  await save(page, "Prepare deposit settlement");
  const updated = await get<Schemas["DepositResponse"]>(
      request,
      `/api/security-deposits/${account.id}`,
    ),
    settlementId = updated.settlementId!;
  await page.goto(
    `/money?workflow=finance.deposit_deduction.create&target=${account.id}&child=${settlementId}`,
  );
  await page.getByLabel("Category (required)").selectOption("damage");
  await page.getByLabel("Amount (required)").fill("10.00");
  await page.getByLabel("Description (required)").fill("Repair deduction");
  await page
    .getByLabel("Rationale (required)")
    .fill("Operator-selected liability supported by paid repair");
  await expect(page.getByLabel("Rationale (required)")).toHaveAccessibleDescription(
    /After saving, attach a file or link a supporting record/,
  );
  await save(page, "Add settlement deduction");
  await expect(page.getByRole("link", { name: "Back to settlement", exact: true })).toHaveAttribute(
    "href",
    new RegExp(`id=${settlementId}#deduction-`),
  );
  let settlement = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${settlementId}`,
  );
  await page.goto(`/money?record=settlement&id=${settlementId}`);
  await expect(page.getByRole("region", { name: "Settlement calculation" })).toContainText(
    "USD 990.00",
  );
  await expect(page.getByRole("region", { name: "Deductions" })).toContainText(
    "Add supporting evidence before approval",
  );
  await page.goto(
    `/money?workflow=finance.deposit_deduction_source.add&target=${account.id}&child=${settlement.deductions[0].id}`,
  );
  const type = page.getByLabel("Evidence type (required)");
  await type.selectOption("rent_expectation");
  const rentPeriod = page.getByLabel("Rent period (required)");
  await expect(rentPeriod.getByRole("option", { name: /Still due/ }).first()).toBeAttached();
  expect(periods.items.length).toBeGreaterThan(0);
  await type.selectOption("inspection_observation");
  const observationChoice = page.getByLabel("Inspection observation (required)");
  await expect(observationChoice).toBeVisible();
  await expect(observationChoice.getByRole("option", { name: /Kitchen · Counter/ })).toHaveCount(0);
  const acknowledged = await request.put(
    `/api/condition-reports/${inspection.id}/acknowledgments`,
    {
      data: {
        expectedRevision: inspection.revision,
        idempotencyKey: crypto.randomUUID(),
        acknowledgments: Object.fromEntries(
          inspection.acknowledgments.map((item) => [
            item.leaseParticipantId,
            { status: "not_requested" },
          ]),
        ),
      },
    },
  );
  expect(acknowledged.ok(), await acknowledged.text()).toBe(true);
  const ready = (await acknowledged.json()) as Schemas["ReportResponse"];
  await post(request, `/api/condition-reports/${inspection.id}/finalize`, {
    expectedRevision: ready.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
  });
  await page.goto(`/inspections/${inspection.id}`);
  await page.getByRole("link", { name: "Review as deposit evidence", exact: true }).click();
  await page
    .getByRole("link", { name: "Review selected inspection evidence", exact: true })
    .click();
  await expect(observationChoice).toHaveValue(inspection.areas[0].observations[0].id);
  await type.selectOption("expense");
  const expenseChoice = page.getByLabel("Paid expense (required)");
  const paidLabel = `${paid.payeeName} · ${paid.description} · ${formatDate(paid.paidOn)} · USD ${paid.amount}`;
  await expenseChoice.selectOption({ label: paidLabel });
  await expect(page.getByLabel("Source id (required)")).toHaveCount(0);
  await page.getByRole("button", { name: "Preview deduction source", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Deduction source review", exact: true }),
  ).toContainText("Active source");
  await page
    .getByRole("button", { name: "Confirm reviewed deduction source", exact: true })
    .click();
  await save(page, "Add deduction source");
  await post(request, `/api/expenses/${paid.id}/void`, {
    expectedRevision: paid.expenseRevision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    reason: "Expense recorded on the wrong payment",
  });
  const deductionId = settlement.deductions[0].id;
  await page.goto(`/money?record=settlement&id=${settlementId}`);
  const affected = page
    .getByRole("region", { name: "Deductions", exact: true })
    .getByRole("article")
    .filter({ hasText: "Repair deduction" })
    .first();
  await expect(affected.getByText("Ineligible evidence", { exact: true })).toBeVisible();
  await expect(affected).toContainText(`reviewed net amount USD ${paid.amount}`);
  await expect(affected).toContainText("Current net expense USD 0.00");
  await expect(affected.getByRole("link", { name: /reviewed net amount/ }).first()).toHaveAttribute(
    "href",
    `/money?record=expense&id=${paid.id}`,
  );
  await expect(
    page.getByRole("button", { name: "Approve deposit settlement", exact: true }),
  ).toHaveCount(0);
  await page.goto(
    `/money?workflow=finance.deposit_settlement.approve&target=${account.id}&child=${settlementId}`,
  );
  await expect(page.getByRole("region", { name: "Repair deduction", exact: true })).toContainText(
    "Ineligible evidence",
  );
  await expect(
    page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]'),
  ).toBeDisabled();
  const flagged = await get<Schemas["SettlementResponse"]>(
    request,
    `/api/security-deposit-settlements/${settlementId}`,
  );
  const revision = (
    await get<Schemas["DepositResponse"]>(request, `/api/security-deposits/${account.id}`)
  ).depositAccountRevision;
  const removed = await request.delete(
    `/api/security-deposit-deduction-sources/${flagged.deductions[0].sources[0].id}`,
    {
      data: { expectedRevision: revision, idempotencyKey: crypto.randomUUID() },
    },
  );
  expect(removed.ok(), await removed.text()).toBeTruthy();
  await page.goto(
    `/money?workflow=finance.deposit_deduction_source.add&target=${account.id}&child=${deductionId}`,
  );
  await type.selectOption("expense");
  await expenseChoice.selectOption({
    label: `${replacementExpense.payeeName} · ${replacementExpense.description} · ${formatDate(replacementExpense.paidOn)} · USD ${replacementExpense.amount}`,
  });
  await page.getByRole("button", { name: "Preview deduction source", exact: true }).click();
  await page
    .getByRole("button", { name: "Confirm reviewed deduction source", exact: true })
    .click();
  await save(page, "Add replacement deduction source");

  await page.goto(
    `/money?workflow=finance.deposit_credit.create&target=${account.id}&child=${settlementId}`,
  );
  await page.getByLabel("Kind (required)").selectOption("other");
  await page.getByLabel("Amount (required)").fill("5.00");
  await page.getByLabel("Description (required)").fill("Draft adjustment");
  await save(page, "Add settlement credit");
  settlement = await get(request, `/api/security-deposit-settlements/${settlementId}`);
  const creditId = settlement.credits[0].id;
  await page.goto(
    `/money?workflow=finance.deposit_credit.update&target=${account.id}&child=${creditId}`,
  );
  await page.getByLabel("Amount (required)").fill("6.00");
  await save(page, "Edit settlement credit");
  await page.goto(
    `/money?workflow=finance.deposit_credit.delete&target=${account.id}&child=${creditId}`,
  );
  await page.getByLabel("I confirm deletion of this draft settlement child").check();
  let calls = 0;
  await page.route(`**/api/security-deposit-credits/${creditId}`, async (route) => {
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Delete settlement credit", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission" })).toBeVisible();
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "View submission: Delete settlement credit", exact: true })
    .click();
  await page
    .getByRole("region", { name: "Submission needs checking", exact: true })
    .getByRole("button", { name: "Check submission", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Delete settlement credit — complete", exact: true }),
  ).toBeVisible();
  expect(calls).toBe(1);
  expect(
    (
      await get<Schemas["SettlementResponse"]>(
        request,
        `/api/security-deposit-settlements/${settlementId}`,
      )
    ).credits.some((credit) => credit.id === creditId),
  ).toBe(false);
  await page.goto(
    `/money?workflow=finance.deposit_settlement.approve&target=${account.id}&child=${settlementId}`,
  );
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await save(page, "Approve deposit settlement");
  settlement = await get(request, `/api/security-deposit-settlements/${settlementId}`);
  expect(settlement.refundDue).toBe("990.00");
  await page.goto(
    `/money?workflow=finance.deposit_settlement.complete&target=${account.id}&child=${settlementId}`,
  );
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await expect(
    page.getByRole("button", { name: "Complete deposit settlement", exact: true }),
  ).toBeDisabled();
  await expect(page.getByText("USD 990.00 still to refund.", { exact: false })).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Record deposit refund", exact: true }),
  ).toBeVisible();
  for (const [amount, remaining] of [
    ["400.00", "590.00"],
    ["590.00", "0.00"],
  ]) {
    await page.goto(`/money?record=settlement&id=${settlementId}`);
    await expect(
      page.getByRole("button", { name: "Complete deposit settlement", exact: true }),
    ).toHaveCount(0);
    await page.getByRole("button", { name: "Record deposit refund", exact: true }).click();
    await page.getByRole("button", { name: `Use deposit payer ${f.tenant.displayName}` }).click();
    await expect(page.getByLabel("Paid on (required)")).toHaveValue(f.today);
    if (amount === "590.00") {
      await page
        .getByRole("button", { name: "Use remaining refund (USD 590.00)", exact: true })
        .click();
      await expect(page.getByLabel("Amount (required)")).toHaveValue("590.00");
    } else {
      await page.getByLabel("Amount (required)").fill(amount);
    }
    await save(page, "Record deposit refund");
    await expect(page.getByRole("region", { name: "Current deposit balance" })).toContainText(
      `USD ${remaining}`,
    );
  }
  await page.getByRole("link", { name: "Complete deposit settlement", exact: true }).click();
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await save(page, "Complete deposit settlement");
  settlement = await get(request, `/api/security-deposit-settlements/${settlementId}`);
  expect(settlement.status).toBe("completed");
  expect(settlement.refunds.map((item) => item.amount).sort()).toEqual(["400.00", "590.00"]);
  await page.goto(`/money?tab=deposits&propertyId=${f.property.id}`);
  const completed = page.getByRole("region", { name: "Completed", exact: true });
  await expect(completed.getByRole("link", { name: "View completed settlement" })).toBeVisible();
  await expect(completed).toContainText("USD 990.00");
  await page.goto(`/money?record=settlement&id=${settlementId}`);
  await expect(page.getByRole("button", { name: "Void deposit refund", exact: true })).toHaveCount(
    0,
  );
  await expect(
    page
      .getByRole("region", { name: "Refunds", exact: true })
      .getByText(/start by voiding its completed settlement/),
  ).toHaveCount(2);
});

test("deposit settlement corrections explain captured receipts and retain refunds through replacement", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const { account, receipt } = await depositFixture(request, f);
  const directory = `/money?tab=deposits&propertyId=${f.property.id}`;
  await page.goto(directory);
  const collect = page
    .getByRole("region", { name: "To collect", exact: true })
    .getByRole("article");
  await expect(collect).toContainText("USD 600.00");
  await expect(collect).toContainText("Not recorded");
  const recordPayment = collect.getByRole("link", { name: "Record deposit payment", exact: true });
  await recordPayment.press("Enter");
  await expect(page).toHaveURL(
    new RegExp(`workflow=finance.deposit_receipt.create&target=${account.id}`),
  );
  await page.getByRole("link", { name: /Back to Money|Back to Deposits/i }).click();
  await expect(recordPayment).toBeFocused();
  const draft = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: f.today,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Operator reviewed early timing",
    },
  );
  await page.reload();
  const settlementQueue = page.getByRole("region", { name: "Ready for settlement", exact: true });
  await expect(settlementQueue.getByRole("link", { name: "Continue settlement" })).toBeVisible();
  await expect(settlementQueue).toContainText(formatDate(f.today));
  await expect(settlementQueue.getByText("Due today", { exact: true })).toBeVisible();
  for (const task of [
    {
      title: "Home deposit fixture due task",
      dueAtUtc: new Date(Date.now() - 86_400_000).toISOString(),
      dueTimezone: "UTC",
    },
    { title: "Home deposit fixture undated task" },
  ]) {
    await post(request, "/api/tasks", {
      ...task,
      relatedEntityType: "property",
      relatedEntityId: f.property.id,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
  }
  await page.goto(
    `/home?propertyId=${f.property.id}&horizonDays=7&fromOn=${f.start}&throughOn=${f.through}`,
  );
  const homeWork = page.getByRole("region", { name: "Needs action", exact: true });
  const depositRow = homeWork
    .getByRole("listitem")
    .filter({ hasText: "Continue deposit settlement" });
  const review = homeWork.getByRole("list", { name: "Undated tasks needing review" });
  await expect(depositRow).toContainText(formatDate(f.today));
  await expect(review).toContainText("Home deposit fixture undated task");
  await expect(review).not.toContainText("Home deposit fixture due task");
  await expect(homeWork.getByText("Home deposit fixture due task", { exact: true })).toBeVisible();
  await expect(homeWork.getByRole("link", { name: /^View all Needs action/ })).toHaveCount(1);
  await homeWork
    .getByRole("link", { name: "View all Needs action (4 items)", exact: true })
    .click();
  await expect(page).toHaveURL(
    new RegExp(`/home/collections/needs_action.*propertyId=${f.property.id}`),
  );
  await expect(depositRow).toBeVisible();
  await expect(review).toContainText("Home deposit fixture undated task");
  await depositRow.getByRole("link", { name: /Continue deposit settlement/ }).click();
  await expect(page).toHaveURL(`/money?record=settlement&id=${draft.id}`);
  const approved = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposit-settlements/${draft.id}/approve`,
    {
      expectedRevision: draft.depositAccountRevision,
      approvalFingerprint: draft.approvalFingerprint,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  );
  const paid = await post<{ depositAccountRevision: number }>(
    request,
    `/api/security-deposit-settlements/${draft.id}/refunds`,
    {
      expectedRevision: approved.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      paidOn: f.today,
      amount: "400.00",
      currencyCode: "USD",
      recipientPartyId: f.tenant.id,
    },
  );
  await page.goto(directory);
  const readyToComplete = page.getByRole("region", { name: "Ready to complete", exact: true });
  await expect(
    readyToComplete.getByRole("link", { name: "Complete deposit settlement" }),
  ).toBeVisible();
  await expect(readyToComplete).toContainText("USD 400.00");
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await expect(
    page.getByRole("button", { name: "Complete deposit settlement", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Record deposit refund", exact: true }),
  ).toHaveCount(0);
  await page.getByText("Preview deposit statement", { exact: true }).click();
  const statement = page.getByRole("region", { name: "Deposit statement preview" });
  await expect(statement).toContainText("Approved settlement");
  await expect(statement).toContainText("Version approved");
  await expect(statement).toContainText("Settlement reference");
  await expect(statement.getByText(f.tenant.displayName, { exact: true }).first()).toBeVisible();
  await expect(statement).toContainText("Lease parties");
  await expect(statement).toContainText("Lease dates");
  await expect(statement).toContainText(formatDate(f.start));
  await expect(statement).toContainText("Move-out date");
  await expect(statement).toContainText("USD 400.00");
  await expect(statement).toContainText("Calculation recorded at approval");
  const accountActivity = statement.getByRole("region", { name: "Security deposit activity" });
  await expect(accountActivity.getByText(/^As of /)).toBeVisible();
  await expect(accountActivity).toContainText("Authorized by this settlement");
  await expect(accountActivity).toContainText(f.tenant.displayName);
  await page.emulateMedia({ media: "print" });
  await expect(statement).toBeVisible();
  await expect(page.getByRole("navigation", { name: "Primary navigation" })).toBeHidden();
  await page.emulateMedia({ media: "screen" });
  await page.goto(
    `/money?tab=reporting&report=deposits&fromOn=${f.start}&throughOn=${f.through}&propertyId=${f.property.id}`,
  );
  await page.getByRole("link", { name: "View security deposits", exact: true }).click();
  const obligation = page.locator(".deposit-obligation-card");
  await expect(obligation).toContainText(f.property.displayName);
  await expect(obligation).toContainText(f.property.spaces[0].displayName);
  await expect(obligation).toContainText(formatDate(f.start));
  const extra = await post<{ depositAccountRevision: number }>(
    request,
    `/api/security-deposits/${account.id}/receipts`,
    {
      expectedRevision: paid.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      receivedOn: f.today,
      amount: "100.00",
      currencyCode: "USD",
      receivedByKind: "local_operator",
      receivedFromPartyId: f.tenant.id,
    },
  );
  const allDeposits = await get<Schemas["DepositPageResponse"]>(
    request,
    "/api/security-deposits?pageSize=1",
  );
  expect(allDeposits.items).toHaveLength(1);
  expect(allDeposits.items[0].queueStage).toBe("needs_review");
  if (allDeposits.nextCursor) {
    const following = await get<Schemas["DepositPageResponse"]>(
      request,
      `/api/security-deposits?pageSize=1&cursor=${encodeURIComponent(allDeposits.nextCursor)}`,
    );
    expect(following.items[0].id).not.toBe(allDeposits.items[0].id);
    expect(following.queueCounts).toEqual(allDeposits.queueCounts);
  }
  await page.goto(directory);
  const needsReview = page.getByRole("region", { name: "Needs review", exact: true });
  await expect(needsReview).toContainText("New receipts");
  await expect(needsReview).toContainText("USD 100.00");
  await page.getByRole("combobox", { name: "Next step" }).selectOption("ready_to_complete");
  await expect(page.getByText("No security deposits match these filters.")).toBeVisible();
  await page.getByRole("combobox", { name: "Next step" }).selectOption("needs_review");
  await needsReview.getByRole("link", { name: "Review settlement correction" }).click();
  await expect(
    page.getByText(/USD 100.00 in new deposit receipts needs a replacement settlement/),
  ).toBeVisible();
  await page.getByText("Preview deposit statement", { exact: true }).click();
  const outside = statement.getByRole("region", { name: "Receipts outside this approval" });
  await expect(outside).toContainText("USD 100.00");
  await expect(statement.getByText("Deposit receipts captured at approval")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Complete deposit settlement", exact: true }),
  ).toHaveCount(0);
  await page.goto(`/money?record=deposit&id=${account.id}`);
  const receipts = page.getByRole("region", { name: "Deposit activity" });
  await expect(
    receipts.getByRole("button", { name: "Void deposit receipt", exact: true }),
  ).toHaveCount(1);
  await receipts.getByRole("link", { name: "Review settlement correction", exact: true }).click();
  await expect(page).toHaveURL(`/money?record=settlement&id=${draft.id}`);
  await page.getByText("Settlement corrections", { exact: true }).click();
  await page.getByRole("button", { name: "Void deposit settlement", exact: true }).click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Include the additional receipt");
  await save(page, "Void deposit settlement");
  await expect(
    page
      .getByRole("region", { name: "Current deposit balance" })
      .getByRole("link", { name: "Prepare replacement settlement", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Review voided settlement", exact: true }),
  ).toHaveAttribute("href", `/money?record=settlement&id=${draft.id}`);
  await page.goto(`/money?record=deposit&id=${account.id}`);
  const reviewVoided = page.getByRole("link", { name: "Review voided settlement", exact: true });
  await expect(reviewVoided).toBeVisible();
  const accountRoute = `**/api/security-deposits/${account.id}`;
  await page.route(accountRoute, (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  );
  await reviewVoided.click();
  await expect(page.getByRole("alert")).toContainText(
    "Replacement availability could not be checked.",
  );
  await expect(
    page.getByRole("link", { name: "Prepare replacement settlement", exact: true }),
  ).toHaveCount(0);
  await page.unroute(accountRoute);
  await page.getByRole("button", { name: "Retry security deposit", exact: true }).click();
  await expect(
    page.getByText("Recorded refunds still count after voiding the settlement."),
  ).toBeVisible();
  await page.getByRole("link", { name: "Prepare replacement settlement", exact: true }).click();
  await expect(page.getByRole("region", { name: "Original settlement" })).toContainText(
    "Include the additional receipt",
  );
  await page.getByLabel("Settlement deadline (required)").fill(f.through);
  await page.getByLabel("Eligibility override confirmed", { exact: true }).check();
  await page
    .getByLabel("Eligibility override reason", { exact: true })
    .fill("Operator reviewed replacement timing");
  await save(page, "Prepare replacement settlement");
  await expect(page.getByRole("region", { name: "Current deposit balance" })).toContainText(
    "USD 500.00",
  );
  await page.getByRole("link", { name: "View replacement settlement", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Previous settlement", exact: true }),
  ).toHaveAttribute("href", `/money?record=settlement&id=${draft.id}`);
  await expect(page.getByRole("region", { name: "Settlement calculation" })).toContainText(
    "USD 500.00",
  );
  const updated = await get<Schemas["DepositResponse"]>(
    request,
    `/api/security-deposits/${account.id}`,
  );
  expect(updated.activeRefundedAmount).toBe("400.00");
  expect(updated.depositAccountRevision).toBe(extra.depositAccountRevision + 2);
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await expect(
    page.getByRole("link", { name: "Replacement settlement", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Prepare replacement settlement", exact: true }),
  ).toHaveCount(0);
});

test("Home places future deposit deadlines in Upcoming until a refund becomes actionable", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const { account, receipt } = await depositFixture(request, f);
  const tomorrow = new Date(Date.parse(`${f.today}T12:00:00Z`) + 86_400_000)
    .toISOString()
    .slice(0, 10);
  const draft = await post<Schemas["SettlementMutationResponse"]>(
    request,
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: tomorrow,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Reviewed before move-out",
    },
  );
  await page.goto(`/home?propertyId=${f.property.id}&horizonDays=7`);
  const needsAction = page.getByRole("tabpanel", { name: "Needs action" });
  await expect(
    needsAction.getByRole("link", { name: "View all Needs action (1 item)" }),
  ).toBeVisible();
  await page.getByRole("tab", { name: "Upcoming", exact: true }).click();
  const upcoming = page.getByRole("tabpanel", { name: "Upcoming" });
  await expect(upcoming.getByText("Continue deposit settlement", { exact: true })).toBeVisible();
  await post(request, `/api/security-deposit-settlements/${draft.id}/approve`, {
    expectedRevision: draft.depositAccountRevision,
    approvalFingerprint: draft.approvalFingerprint,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
  });
  await page.reload();
  await expect(needsAction.getByText("Record deposit refund", { exact: true })).toBeVisible();
  await expect(
    needsAction.getByRole("link", { name: "View all Needs action (2 items)" }),
  ).toBeVisible();
  const refund = needsAction.getByRole("link", { name: /Record deposit refund/ });
  await expect(refund).toContainText("USD 400.00");
});

test("scheduled check replacement and void preserve lineage without creating income", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    checkOn = new Date(Date.parse(`${f.today}T12:00:00Z`) + 86400000).toISOString().slice(0, 10);
  const dayBefore = new Date(Date.parse(`${f.today}T12:00:00Z`) - 86400000)
    .toISOString()
    .slice(0, 10);
  const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
    request,
    "/api/prepaid-checks",
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      expectationId: synced.items[0].id,
      payerPartyId: f.tenant.id,
      receivedOn: dayBefore,
      checkDatedOn: checkOn,
      maskedReference: "****9182",
    },
  );
  await page.goto(
    `/money?workflow=finance.prepaid_check.void&target=${f.lease.id}&child=${check.id}`,
  );
  const voidFields = page
    .getByRole("group", { name: "Requested change" })
    .locator("input, textarea");
  await expect(voidFields).toHaveCount(1);
  await expect(voidFields).toHaveAccessibleName("Reason (required)");
  const voidConfirmation = page.getByRole("checkbox", {
    name: "I confirm this prepaid check was never deposited",
    exact: true,
  });
  const voidSave = page.getByRole("button", { name: "Void prepaid check", exact: true });
  const voidHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  await expect(voidSave).toBeDisabled();
  await expect(voidHint).toHaveText("Enter a reason for voiding the check.");
  await voidConfirmation.check();
  await expect(voidSave).toBeDisabled();
  await voidFields.fill("   ");
  await expect(voidSave).toBeDisabled();
  await expect(voidHint).toHaveText("Enter a reason for voiding the check.");
  await voidFields.fill("Original paper check withdrawn");
  await expect(voidSave).toBeEnabled();
  await voidConfirmation.uncheck();
  await expect(voidSave).toBeDisabled();
  await expect(voidHint).toHaveText("Confirm the check was never deposited.");
  await expect(voidSave).toHaveAccessibleDescription("Confirm the check was never deposited.");
  await voidConfirmation.check();
  await expect(voidSave).toBeEnabled();
  await expect(voidHint).toHaveCount(0);
  await voidConfirmation.press("Tab");
  await expect(voidSave).toBeFocused();
  await save(page, "Void prepaid check");
  const rentRecord = `/money?record=expectation&id=${check.expectationId}`;
  await expect(page.getByRole("heading", { name: "Check voided", exact: true })).toBeVisible();
  const viewRentDue = page.getByRole("link", { name: "View rent due", exact: true });
  await expect(viewRentDue).toHaveAttribute("href", rentRecord);
  await viewRentDue.click();
  await expect(
    page.getByRole("heading", {
      name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/,
    }),
  ).toBeVisible();
  const voidedCheckLink = page.getByRole("link", { name: "View prepaid check", exact: true });
  await expect(voidedCheckLink).toHaveAttribute("href", `/money?record=check&id=${check.id}`);
  const voidedCheck = page.locator(".record-title-line").filter({ has: voidedCheckLink });
  await expect(voidedCheck.locator(".money-record-status")).toHaveText("Voided");
  const voided = await get<Schemas["PrepaidCheckResponse"]>(
    request,
    `/api/prepaid-checks/${check.id}`,
  );
  expect(voided.voidedAt).toBeTruthy();
  const voidedDate = await page.evaluate(
    (value) => new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(value!)),
    voided.voidedAt,
  );
  await expect(voidedCheck.locator("time")).toHaveText(voidedDate);
  const displayedVoidInstant = await voidedCheck
    .locator("time")
    .evaluate((element: HTMLTimeElement) => Date.parse(element.dateTime));
  expect(displayedVoidInstant).toBe(Date.parse(voided.voidedAt!));
  await expectRentCardPrepaidCheck(page, f.lease.id, check.expectationId, "Voided", voidedDate);
  await page.goto(rentRecord);
  await expect(page.getByRole("button", { name: "Record prepaid check", exact: true })).toHaveCount(
    0,
  );
  await voidedCheckLink.click();
  await page.getByRole("button", { name: "Replace prepaid check", exact: true }).click();
  const replacementDetails = page.getByRole("region", { name: "Prepaid check details" });
  await expect(replacementDetails.getByText(f.tenant.displayName, { exact: true })).toBeVisible();
  await expect(replacementDetails).toContainText(
    `${formatDate(check.expectation.periodStartsOn)} – ${formatDate(check.expectation.periodEndsOn)}`,
  );
  await expect(replacementDetails.getByRole("combobox")).toHaveCount(0);
  const replacementReceivedOn = page.getByLabel("Received on (required)");
  await expect(replacementReceivedOn).toHaveValue(f.property.effectiveLocalDate);
  const replacementDate = page.getByLabel("Check date (required)");
  await expect(replacementDate).toHaveValue("");
  const replacementReference = page.getByLabel("Check reference (masked)", { exact: true });
  await expect(replacementReference).toHaveValue("");
  const replacementReason = page.getByLabel("Replacement reason (required)");
  const confirmation = page.getByRole("checkbox", {
    name: "I confirm this check replaces the original prepaid check",
    exact: true,
  });
  const replaceSave = page.getByRole("button", { name: "Replace prepaid check", exact: true });
  const replacementHint = page
    .getByRole("group", { name: "Form actions" })
    .locator(".command-submit-hint");
  await replacementReason.fill("Replacement paper check");
  await confirmation.check();
  await expect(replaceSave).toBeDisabled();
  await expect(replacementHint).toHaveText("Enter the check date.");
  const dateProblem = page
    .getByRole("alert")
    .filter({ hasText: "Check date must be after Received on." });
  for (const invalidDate of [f.today, dayBefore]) {
    await replacementDate.fill(invalidDate);
    await expect(dateProblem).toBeVisible();
    await expect(replaceSave).toBeDisabled();
    await expect(replacementHint).toHaveText("Check date must be after Received on.");
  }
  const nextCheckDate = new Date(Date.parse(`${checkOn}T12:00:00Z`) + 86400000)
    .toISOString()
    .slice(0, 10);
  await replacementReceivedOn.fill(dayBefore);
  await replacementDate.fill(nextCheckDate);
  await expect(dateProblem).toHaveCount(0);
  await expect(replaceSave).toBeEnabled();
  await replacementReceivedOn.clear();
  await expect(replaceSave).toBeDisabled();
  await expect(replacementHint).toHaveText("Enter the date you received the check.");
  await replacementReceivedOn.fill(dayBefore);
  await replacementReason.fill("   ");
  await expect(replaceSave).toBeDisabled();
  await expect(replacementHint).toHaveText("Enter the replacement reason.");
  await replacementReason.fill("Replacement paper check");
  await confirmation.uncheck();
  await expect(replaceSave).toBeDisabled();
  await expect(replaceSave).toHaveAccessibleDescription(
    "Confirm this check replaces the original.",
  );
  await confirmation.check();
  await expect(replaceSave).toBeEnabled();
  await expect(replacementHint).toHaveCount(0);
  await replacementReference.fill("****1234");
  const [reasonBox, confirmationBox, saveBox] = await Promise.all([
    replacementReason.boundingBox(),
    confirmation.boundingBox(),
    replaceSave.boundingBox(),
  ]);
  expect(reasonBox!.y + reasonBox!.height).toBeLessThanOrEqual(confirmationBox!.y);
  expect(confirmationBox!.y + confirmationBox!.height).toBeLessThanOrEqual(saveBox!.y);
  await confirmation.press("Tab");
  await expect(replaceSave).toBeFocused();
  await save(page, "Replace prepaid check");
  const original = await get<Schemas["PrepaidCheckResponse"]>(
    request,
    `/api/prepaid-checks/${check.id}`,
  );
  expect(original.status).toBe("replaced");
  expect(original.replacementReason).toBe("Replacement paper check");
  const replacement = await get<Schemas["PrepaidCheckResponse"]>(
    request,
    `/api/prepaid-checks/${original.replacedByPrepaidCheckId}`,
  );
  expect(replacement).toMatchObject({
    expectationId: check.expectationId,
    payerPartyId: check.payerPartyId,
    receivedOn: dayBefore,
    checkDatedOn: nextCheckDate,
    maskedReference: "****1234",
  });
  await expect(page.getByRole("heading", { name: "Check replaced", exact: true })).toBeVisible();
  const viewReplacement = page.getByRole("link", { name: "View replacement check", exact: true });
  await expect(viewReplacement).toHaveAttribute(
    "href",
    `/money?record=check&id=${original.replacedByPrepaidCheckId}`,
  );
  await viewReplacement.click();
  await expect(page.getByRole("heading", { name: "Scheduled check", exact: true })).toBeVisible();
  await page.goto(rentRecord);
  const replacementLink = page.getByRole("link", { name: "View prepaid check", exact: true });
  await expect(replacementLink).toHaveAttribute(
    "href",
    `/money?record=check&id=${original.replacedByPrepaidCheckId}`,
  );
  await expect(
    page.locator(".record-title-line").filter({ has: replacementLink }).locator("time"),
  ).toHaveText(formatDate(nextCheckDate));
  await page.goto(
    `/money?workflow=finance.prepaid_check.void&target=${f.lease.id}&child=${original.replacedByPrepaidCheckId}`,
  );
  await page.getByLabel("Reason (required)").fill("Never deposited");
  await page
    .getByRole("checkbox", {
      name: "I confirm this prepaid check was never deposited",
      exact: true,
    })
    .check();
  await save(page, "Void prepaid check");
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
});

test("scheduled checks group ready, upcoming, and review work and link to rent due", async ({
  page,
  request,
}) => {
  const cases = [
    { group: "Ready to deposit", next: "After depositing the check at your bank" },
    { group: "Upcoming", next: "Can deposit on" },
    {
      group: "Needs review",
      next: "Choose Link existing receipt if the receipt is for this check.",
    },
  ];
  const fixtures = [];
  for (const entry of cases) {
    const f = await fixture(request);
    const synced = await schedule(request, f);
    const expectation = synced.items[0];
    const today = Date.parse(`${f.today}T12:00:00Z`);
    const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
      request,
      "/api/prepaid-checks",
      {
        expectedRevision: synced.rentLedgerRevision,
        idempotencyKey: crypto.randomUUID(),
        expectationId: expectation.id,
        payerPartyId: f.tenant.id,
        receivedOn: new Date(today - 86400000).toISOString().slice(0, 10),
        checkDatedOn: new Date(today + (entry.group === "Upcoming" ? 86400000 : 0))
          .toISOString()
          .slice(0, 10),
      },
    );
    if (entry.group === "Needs review") {
      await post(request, "/api/rent-receipts", {
        expectedRevision: check.rentLedgerRevision,
        idempotencyKey: crypto.randomUUID(),
        leaseId: f.lease.id,
        receivedOn: f.today,
        amountMinor: expectation.expectedAmountMinor,
        currencyCode: "USD",
        paymentMethodKind: "check",
        allocations: [
          { expectationId: expectation.id, amountMinor: expectation.expectedAmountMinor },
        ],
      });
    }
    fixtures.push({ ...entry, f, check });
  }
  await page.goto("/money?tab=checks");
  for (const { group, next, f, check } of fixtures) {
    const section = page.getByRole("region", { name: group, exact: true });
    const property = section.getByRole("region", { name: f.property.displayName, exact: true });
    await expect(property.getByText(f.tenant.displayName, { exact: true })).toBeVisible();
    await expect(property.getByText(next, { exact: false })).toBeVisible();
    await expect(
      property.getByRole("article").getByRole("heading").getByRole("link"),
    ).toHaveAttribute("href", `/money?record=check&id=${check.id}`);
  }
  const { f, check } = fixtures[2];
  await page
    .getByRole("region", { name: "Needs review", exact: true })
    .getByRole("region", { name: f.property.displayName, exact: true })
    .getByRole("article")
    .getByRole("heading")
    .getByRole("link")
    .click();
  await expect(page.getByRole("button", { name: "Void prepaid check", exact: true })).toBeEnabled();
  const viewRentDue = page.getByRole("link", { name: "View rent due", exact: true });
  await expect(viewRentDue).toHaveAttribute(
    "href",
    `/money?record=expectation&id=${check.expectationId}`,
  );
  await viewRentDue.click();
  await expect(
    page.getByRole("region", { name: "Rent balance" }).getByText("Paid", { exact: true }),
  ).toBeVisible();
  const reminderTitle = "Review prepaid check · receipt available to link";
  await page.goto(`/home?propertyId=${f.property.id}`);
  await expect(page.getByRole("region", { name: "Needs action", exact: true })).toContainText(
    reminderTitle,
  );
  await page.goto(`/tasks/${check.reminderTaskId}`);
  await expect(page.getByRole("heading", { name: reminderTitle, exact: true })).toBeVisible();
  await expect(
    page.getByText(/Choose Link existing receipt if the receipt is for this check/),
  ).toBeVisible();
});

async function selectPaginatedOption(
  page: Page,
  select: Locator,
  optionValue: string,
  loadMoreLabel: string,
) {
  const loadMore = page.getByRole("button", { name: loadMoreLabel, exact: true });
  while ((await select.locator(`option[value="${optionValue}"]`).count()) === 0) {
    if (!(await loadMore.isVisible())) break;
    const before = await select.locator("option").count();
    await loadMore.click();
    await expect(select.locator("option")).not.toHaveCount(before);
  }
  await select.selectOption(optionValue);
}

test("future check queue filters preserve eligibility and reminder context without income", async ({
  page,
  request,
}) => {
  const f = await fixture(request, 0, true),
    synced = await schedule(request, f);
  const checkOn = new Date(Date.parse(`${f.today}T12:00:00Z`) + 86400000)
    .toISOString()
    .slice(0, 10);
  const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
    request,
    "/api/prepaid-checks",
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      expectationId: synced.items[0].id,
      payerPartyId: f.tenant.id,
      receivedOn: f.today,
      checkDatedOn: checkOn,
      maskedReference: "Check •••• 9182",
    },
  );
  expect(check.depositEligibility).toBe("not_yet_eligible");
  await page.goto(`/money?record=check&id=${check.id}`);
  const review = page.getByRole("region", { name: "Prepaid check review" });
  await expect(review.getByText(/Wait until the date printed on the check/)).toBeVisible();
  await expect(review.getByText("America/Los_Angeles", { exact: true })).toBeVisible();
  await expect(review.getByRole("link", { name: "Deposit reminder Task" })).toHaveAttribute(
    "href",
    `/tasks/${check.reminderTaskId}`,
  );
  await expect(page.getByRole("link", { name: "Deposit prepaid check", exact: true })).toHaveCount(
    0,
  );
  await page.goto(`/money?tab=checks&leaseId=${f.lease.id}&propertyId=${f.property.id}`);
  await page
    .getByRole("combobox", { name: "Check lifecycle", exact: true })
    .selectOption("scheduled");
  await page
    .getByRole("combobox", { name: "Deposit eligibility", exact: true })
    .selectOption("not_yet_eligible");
  const card = page
    .getByRole("region", { name: "Scheduled checks records", exact: true })
    .getByRole("article");
  const dateTitle = card.getByRole("heading").getByRole("link", {
    name: formatDate(checkOn),
    exact: true,
  });
  await expect(dateTitle).toHaveAttribute("href", `/money?record=check&id=${check.id}`);
  await expect(dateTitle.locator("time")).toHaveAttribute("datetime", checkOn);
  await expect(card.getByText(formatDate(checkOn), { exact: true })).toHaveCount(1);
  await page
    .locator("summary")
    .filter({ hasText: /^More filters$/ })
    .press("Enter");
  const rental = page.getByRole("combobox", { name: "Home, unit or suite", exact: true });
  const payer = page.getByRole("combobox", { name: "Payer", exact: true });
  await rental.selectOption({ label: f.property.spaces[0].displayName });
  await selectPaginatedOption(page, payer, f.tenant.id, "Load more payers");
  await expect(page).toHaveURL(new RegExp(`spaceId=${f.property.spaces[0].id}`));
  await expect(page).toHaveURL(new RegExp(`payerPartyId=${f.tenant.id}`));
  await expect(page.getByText("More filters · 2 active", { exact: true })).toBeVisible();
  await expect(dateTitle).toBeVisible();
  await selectPaginatedOption(page, payer, f.owner, "Load more payers");
  await expect(card).toHaveCount(0);
  await selectPaginatedOption(page, payer, f.tenant.id, "Load more payers");
  await expect(dateTitle).toBeVisible();
  const period = page.getByRole("combobox", { name: "Rent period", exact: true });
  await period.selectOption({
    label: `${formatDate(check.expectation.periodStartsOn)} – ${formatDate(check.expectation.periodEndsOn)}`,
  });
  await expect(page).toHaveURL(new RegExp(`expectationId=${check.expectationId}`));
  await expect(page.getByText("More filters · 3 active", { exact: true })).toBeVisible();
  await expect(dateTitle).toBeVisible();
  await page
    .getByRole("combobox", { name: "Deposit eligibility", exact: true })
    .selectOption("eligible");
  await expect(page.locator(`a[href*="id=${check.id}"]`)).toHaveCount(0);
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(page).toHaveURL(
    `/money?tab=checks&leaseId=${f.lease.id}&propertyId=${f.property.id}`,
  );
  await expect(dateTitle).toBeVisible();
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
});

test("Scheduled check rent period choices follow the selected rental", async ({
  page,
  request,
}) => {
  const first = await fixture(request);
  const second = await fixture(request, 0, true);
  const expectationIds = [];
  for (const f of [first, second]) {
    const synced = await schedule(request, f);
    const expectationId = synced.items[0].id;
    expectationIds.push(expectationId);
    const checkDatedOn = new Date(Date.parse(`${f.today}T12:00:00Z`) + 86_400_000)
      .toISOString()
      .slice(0, 10);
    await post(request, "/api/prepaid-checks", {
      expectedRevision: synced.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      expectationId,
      payerPartyId: f.tenant.id,
      receivedOn: f.today,
      checkDatedOn,
    });
  }
  const [firstPeriod, secondPeriod] = expectationIds;
  await page.goto(`/money?tab=checks&expectationId=${firstPeriod}`);
  await expect(
    page.locator("details[open] > summary").filter({ hasText: "More filters · 1 active" }),
  ).toBeVisible();
  const periods = page.getByRole("combobox", { name: "Rent period", exact: true });
  const rentals = page.getByRole("combobox", { name: "Home, unit or suite", exact: true });
  await expect(periods).toHaveValue(firstPeriod);
  await expect(periods.locator(`option[value="${firstPeriod}"]`)).toContainText(
    first.property.displayName,
  );
  await expect(periods.locator(`option[value="${secondPeriod}"]`)).toContainText(
    second.property.displayName,
  );
  await page
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption(second.property.id);
  await expect(page).not.toHaveURL(/expectationId=/);
  await periods.selectOption(secondPeriod);
  await rentals.selectOption(second.property.spaces[1].id);
  await expect(page).not.toHaveURL(/expectationId=/);
  await expect(periods).toHaveValue("");
  await expect(periods.locator("option")).toHaveCount(1);
  await rentals.selectOption(second.property.spaces[0].id);
  await expect(periods.locator("option")).toHaveCount(2);
  await expect(periods.locator(`option[value="${firstPeriod}"]`)).toHaveCount(0);
  await periods.selectOption(secondPeriod);
  await expect(page).toHaveURL(new RegExp(`expectationId=${secondPeriod}`));
  await expect(page.getByText("More filters · 2 active", { exact: true })).toBeVisible();
});

test("lost check deposit response recovers the original correlated receipt without another dispatch", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f);
  const receivedOn = new Date(Date.parse(`${f.today}T12:00:00Z`) - 86400000)
    .toISOString()
    .slice(0, 10);
  const check = await post<Schemas["PrepaidCheckMutationResponse"]>(
    request,
    "/api/prepaid-checks",
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      expectationId: synced.items[0].id,
      payerPartyId: f.tenant.id,
      receivedOn,
      checkDatedOn: f.today,
    },
  );
  await page.goto(
    `/money?workflow=finance.prepaid_check.deposit&target=${f.lease.id}&child=${check.id}`,
  );
  await page.getByLabel("Deposit date (required)", { exact: true }).fill(f.today);
  await page
    .getByRole("checkbox", { name: "I confirm I deposited this prepaid check", exact: true })
    .check();
  let calls = 0;
  let original: Schemas["PrepaidCheckMutationResponse"] | undefined;
  await page.route(`**/api/prepaid-checks/${check.id}/deposit`, async (route) => {
    calls++;
    original = (await (await route.fetch()).json()) as Schemas["PrepaidCheckMutationResponse"];
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Deposit prepaid check", exact: true }).click();
  await page
    .getByRole("region", { name: "Submission needs checking", exact: true })
    .getByRole("button", { name: "Check submission", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Check deposited", exact: true })).toBeVisible();
  expect(calls).toBe(1);
  const receipts = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(1);
  expect(receipts.items[0].id).toBe(original?.receiptId);
  expect(receipts.items[0].allocations).toHaveLength(1);
  expect(receipts.items[0].paymentMethodKind).toBe("check");
  expect(
    (await get<Schemas["PrepaidCheckResponse"]>(request, `/api/prepaid-checks/${check.id}`))
      .reminderStatus,
  ).toBe("dismissed");
});

test("rent receipt correction voids the predecessor and preserves one current received payment", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    expectation = synced.items[0];
  const receipt = await post<
    Schemas["app__modules__finance__api__router__ReceiptMutationResponse"]
  >(request, "/api/rent-receipts", {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    receivedOn: f.today,
    amountMinor: 10000,
    receivedByPartyId: f.tenant.id,
    currencyCode: "USD",
    paymentMethodKind: "cash",
    allocations: [{ expectationId: expectation.id, amountMinor: 10000 }],
  });
  await page.goto(`/money?record=receipt&id=${receipt.id}`);
  await page.getByRole("button", { name: "Void & replace payment", exact: true }).click();
  await expect(page.getByRole("region", { name: "Effect of voiding this payment" })).toContainText(
    "USD 100.00 removed",
  );
  await page.getByLabel("Void reason (required)").fill("Incorrect recorded amount");
  await page.getByLabel("I confirm I want to void this payment", { exact: true }).check();
  await save(page, "Void rent receipt");
  await page.getByRole("link", { name: "Record replacement", exact: true }).click();
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  await page.getByLabel("Amount (USD)", { exact: true }).fill("200");
  await page.getByLabel(/^Allocation \(USD\) for/).fill("200");
  await save(page, "Record rent receipt");
  const current = await get<Schemas["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(current.items).toHaveLength(1);
  expect(current.items[0].replacesReceiptId).toBe(receipt.id);
  const prior = await get<Schemas["app__modules__finance__api__router__ReceiptResponse"]>(
    request,
    `/api/rent-receipts/${receipt.id}`,
  );
  expect(prior.voidedAt).toBeTruthy();

  await page.goto(`/money?record=expectation&id=${expectation.id}`);
  const currentReceipt = page
    .getByRole("region", { name: "Applied payments", exact: true })
    .getByRole("link", { name: "View receipt", exact: true });
  await expect(currentReceipt).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${current.items[0].id}`,
  );
  const history = page.locator("details").filter({ hasText: "Payment and timing history" });
  await history.locator("summary").click();
  await expect(history.getByText("Voided", { exact: true })).toBeVisible();
  await expect(history.getByRole("link", { name: "View receipt", exact: true })).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${receipt.id}`,
  );
  await currentReceipt.click();
  await expect(
    page.getByRole("link", { name: "View the original voided payment" }),
  ).toHaveAttribute("href", `/money?record=receipt&id=${receipt.id}`);
  await page.getByRole("link", { name: "View the original voided payment" }).click();
  await expect(page.getByRole("link", { name: "View replacement payment" })).toHaveAttribute(
    "href",
    `/money?record=receipt&id=${current.items[0].id}`,
  );
  await expect(page.getByRole("link", { name: "Record replacement rent receipt" })).toHaveCount(0);
});

test("owner verification refreshes both revisions after a stale ledger without losing the review note", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    synced = await schedule(request, f),
    report = await ownerReport(request, f);
  await upload(request, "owner_rent_report", report.id);
  await page.goto(`/money?workflow=owner_rent_report.verify&target=${report.id}`);
  await page.getByLabel("Create a new receipt").check();
  await page.getByLabel("Rent period (required)").selectOption(synced.items[0].id);
  await page.getByLabel("Amount (USD) (required)").fill("400.00");
  await page.getByLabel("Review note (required)").fill("Reviewed original report");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await post(request, "/api/rent-receipts", {
    expectedRevision: 1,
    idempotencyKey: crypto.randomUUID(),
    leaseId: f.lease.id,
    receivedOn: f.today,
    amountMinor: 100,
    currencyCode: "USD",
    paymentMethodKind: "cash",
    allocations: [{ expectationId: synced.items[0].id, amountMinor: 100 }],
  });
  await page.getByRole("button", { name: "Verify owner rent report", exact: true }).click();
  await expect(page.getByRole("alert").first()).toBeVisible();
  await expect(page.getByLabel("Review note (required)")).toHaveValue("Reviewed original report");
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await page.getByRole("button", { name: "Keep my edits with this reviewed revision" }).click();
  await save(page, "Verify owner rent report");
  const final = await get<Schemas["OwnerRentReportResponse"]>(
    request,
    `/api/owner-rent-reports/${report.id}`,
  );
  expect(final.status).toBe("verified");
  expect(
    (await get<Schemas["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(2);
});

test("supporting evidence can be reselected after restart and metadata retains verified history", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    item = await expense(request, f);
  await page.goto(`/money?workflow=file.upload&entityType=expense&entityId=${item.id}`);
  const bytes = {
    name: "expense-proof.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Paid expense proof"),
  };
  const savedResponse = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" &&
      response.url().includes("/api/operator/recovery/") &&
      response.ok(),
  );
  await page.getByLabel("Evidence file (required)").setInputFiles(bytes);
  await expect(page.getByText(/^Unfinished form saved/)).toBeVisible();
  const saved = (await (await savedResponse).json()) as Schemas["RecoveryResponse"];
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "Continue editing: Attach supporting evidence", exact: true })
    .and(page.locator(`[href*="resume=${saved.id}"]`))
    .click();
  await page.getByLabel("Evidence file (required)").setInputFiles(bytes);
  await save(page, "Attach supporting evidence");
  await page.getByRole("link", { name: "Back to evidence", exact: true }).click();
  await expect(page.getByRole("region", { name: "Evidence metadata", exact: true })).toContainText(
    "Verified at",
  );
  await expect(
    page.getByRole("link", { name: "Download expense-proof.txt", exact: true }),
  ).toBeVisible();
  const fileId = new URL(page.url()).searchParams.get("file")!;
  const metadata = await get<Schemas["FileMetadataResponse"]>(request, `/api/files/${fileId}`);
  await page.goto(`/money?record=expense&id=${item.id}`);
  await expect(page.getByRole("link", { name: "Download evidence", exact: true })).toBeVisible();
  await post(request, `/api/file-links/${metadata.links[0].id}/archive`, {
    expectedRevision: metadata.links[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    reason: "Duplicate supporting evidence",
  });
  await page.goto(`/money?record=expense&id=${item.id}`);
  await expect(page.getByRole("link", { name: "Download evidence", exact: true })).toHaveCount(0);
  await page.getByText("Archived evidence history", { exact: true }).click();
  await expect(page.getByText(/Archived association: Duplicate supporting evidence/)).toBeVisible();
});

test("explicit-period reporting uses backend totals and source drill-down without row fan-out", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    item = await expense(request, f);
  let summaries = 0,
    details = 0;
  page.on("request", (request) => {
    if (request.url().includes("/api/money/properties")) summaries++;
    if (request.url().includes(`/api/expenses/${item.id}`)) details++;
  });
  await page.goto(`/money?tab=reporting&propertyId=${f.property.id}`);
  await expect(page.getByRole("combobox", { name: "Period", exact: true })).toHaveValue("month");
  await expect(
    page.getByRole("region", { name: "Income & expenses totals", exact: true }),
  ).toContainText("USD 120.01");
  expect(summaries).toBe(1);
  await expect(
    page.getByRole("region", { name: "Income & expenses totals", exact: true }),
  ).toContainText("Operating receipts less net expenses");
  expect(details).toBe(0);
  await page
    .getByRole("region", { name: "Income & expenses totals" })
    .getByRole("link", { name: "View expenses paid records, USD 120.01", exact: true })
    .click();
  await expect(page.getByText("Total USD 120.01", { exact: false })).toBeVisible();
  await expect(page.locator(".reporting-source-row .reporting-contribution")).toContainText(
    "USD 120.01",
  );
  await page.getByRole("link", { name: "View source record", exact: true }).click();
  await expect(page.getByRole("region", { name: "Money record", exact: true })).toContainText(
    "Actual paid repair",
  );
  expect(details).toBe(1);
});

test("Reports opens current outstanding balances without using the income period", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(
    `/money?tab=reporting&propertyId=${f.property.id}&fromOn=2020-01-01&throughOn=2020-01-31`,
  );
  const rent = page.waitForResponse((response) =>
    response.url().includes("/api/rent-expectations?"),
  );
  const fees = page.waitForResponse((response) =>
    response.url().includes("/api/late-fee-assessments?"),
  );
  await page.getByRole("combobox", { name: "Report", exact: true }).selectOption("outstanding");
  for (const [response, key] of [
    [await rent, "status"],
    [await fees, "settlementStatus"],
  ] as const) {
    expect(response.ok(), await response.text()).toBe(true);
    const query = new URL(response.url()).searchParams;
    expect(query.get(key)).toBe("open");
    expect(query.get("propertyId")).toBe(f.property.id);
    expect(query.has("fromOn")).toBe(false);
  }
  await expect(page.getByRole("heading", { name: "Rent due", exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Unpaid late fees", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Outstanding balance totals" })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Period", exact: true })).toHaveCount(0);
});

test("reporting drill-down retains its period and scope without reusing another collection cursor", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await expense(request, f);
  const filters = new URLSearchParams({
    fromOn: f.today,
    throughOn: f.today,
    propertyState: "all",
    propertyIds: f.property.id,
  });
  const response = await request.get(`/api/money/properties?${filters}`);
  expect(response.ok(), await response.text()).toBe(true);
  const summary =
    (await response.json()) as Schemas["app__modules__finance__api__money_router__PropertyPageResponse"];
  await page.route("**/api/money/properties?**", (route) => route.fulfill({ json: summary }));
  await page.goto(
    `/money?tab=reporting&propertyId=${f.property.id}&fromOn=${f.today}&throughOn=${f.today}&propertyState=all&cursor=property-page-cursor`,
  );
  const reporting = page.getByRole("region", { name: "Money reporting", exact: true });
  const propertyLink = reporting.getByRole("link", {
    name: f.property.displayName,
    exact: true,
  });
  await expect(propertyLink).toBeVisible();
  const propertyHref = new URL((await propertyLink.getAttribute("href"))!, page.url());
  expect(propertyHref.searchParams.get("propertyId")).toBe(f.property.id);
  expect(propertyHref.searchParams.get("fromOn")).toBe(f.today);
  expect(propertyHref.searchParams.get("throughOn")).toBe(f.today);
  expect(propertyHref.searchParams.has("cursor")).toBe(false);
  await reporting.getByRole("combobox", { name: "Report", exact: true }).selectOption("deposits");
  const obligation = reporting.getByRole("link", { name: "View security deposits", exact: true });
  await expect(obligation).toBeVisible();
  const href = new URL((await obligation.getAttribute("href"))!, page.url());
  expect(href.searchParams.has("cursor")).toBe(false);
  expect(href.searchParams.get("sourceRevision")).toBe(summary.summary.sourceRevision);
  const accountsRequest = page.waitForRequest((item) =>
    item.url().includes("/api/money/deposit-accounts?"),
  );
  await obligation.click();
  const url = new URL((await accountsRequest).url());
  expect(url.searchParams.has("cursor")).toBe(false);
  expect(url.searchParams.get("fromOn")).toBe(f.today);
  expect(url.searchParams.get("propertyIds")).toBe(f.property.id);
  await expect(reporting.getByText(/^\d+ security deposits ·/)).toBeVisible();
});

test("independent money read failure is explicit and reporting restart retains period and Property", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.route("**/api/money/properties?**", (route) =>
    route.fulfill({
      status: 409,
      json: { detail: { code: "money_view_changed", message: "Money view changed" } },
    }),
  );
  await page.goto(
    `/money?tab=reporting&propertyId=${f.property.id}&fromOn=${f.today}&throughOn=${f.today}&cursor=obsolete`,
  );
  await expect(page.getByRole("alert")).toContainText("amounts have not been replaced with zero");
  await page.unroute("**/api/money/properties?**");
  await page.getByRole("button", { name: "Restart reporting with these filters" }).click();
  await expect(page).not.toHaveURL(/cursor=/);
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(page).toHaveURL(new RegExp(`fromOn=${f.today}`));
  await expect(
    page.getByRole("region", { name: "Income & expenses totals", exact: true }),
  ).toBeVisible();
});

test("ordinary report metrics retain their selection on filter changes and retry", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await expense(request, f);
  await page.goto(`/money?tab=reporting&propertyId=${f.property.id}&metric=expensesPaid`);
  const reporting = page.getByRole("region", { name: "Money reporting", exact: true });
  await expect(reporting.getByText("1 source record · Total USD 120.01")).toBeVisible();
  await page.route("**/api/money/sources?**", (route) => route.fulfill({ status: 503, json: {} }));
  await reporting.getByRole("combobox", { name: "Period", exact: true }).selectOption("last");
  await expect(page).toHaveURL(/metric=expensesPaid/);
  await expect(reporting.getByRole("alert")).toContainText("Reporting is unavailable.");
  await page.unroute("**/api/money/sources?**");
  await reporting.getByRole("button", { name: "Retry this report", exact: true }).click();
  await expect(
    reporting.getByText("No source records contribute to this metric", { exact: false }),
  ).toBeVisible();
  await expect(page).toHaveURL(/metric=expensesPaid/);
});

test("Reports makes whole-property scope explicit for lease and owner entry points", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await expense(request, f);
  const report = page.getByRole("region", { name: "Money reporting", exact: true });
  await page.goto(`/money?tab=reporting&leaseId=${f.lease.id}`);
  await expect(report.getByRole("region", { name: "Income & expenses totals" })).toHaveCount(0);
  await report.getByRole("link", { name: "View property reporting" }).click();
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(report.getByRole("region", { name: "Income & expenses totals" })).toContainText(
    "USD 120.01",
  );
  await page.goBack();
  await expect(report.getByRole("link", { name: "View property reporting" })).toBeVisible();
  await expect(report.getByRole("region", { name: "Income & expenses totals" })).toHaveCount(0);
  await page.goto(`/money?tab=reporting&propertyId=${f.property.id}&ownerId=${f.owner}`);
  await expect(
    report.getByText("This whole-property report includes activity for all owners.", {
      exact: false,
    }),
  ).toBeVisible();
  await expect(report.getByRole("region", { name: "Income & expenses totals" })).toContainText(
    "USD 120.01",
  );
});

test("Deposit choices require all pages before assuming a single lease", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  let fail = true;
  await page.route("**/api/leases/directory?*", (route) => {
    const cursor = new URL(route.request().url()).searchParams.get("cursor");
    if (cursor && fail) {
      fail = false;
      return route.fulfill({ status: 503, json: { detail: "Unavailable" } });
    }
    return route.fulfill({
      json: {
        items: [{ ...f.lease, status: "executed", id: cursor ? crypto.randomUUID() : f.lease.id }],
        nextCursor: cursor ? null : "more",
      },
    });
  });
  await page.goto(
    `/money?workflow=finance.deposit_receipt.create_for_lease&propertyId=${f.property.id}`,
  );
  await page.getByRole("alert").getByText("Retry").click();
  await expect(
    page.getByRole("combobox", { name: "Select a lease", exact: true }).locator("option"),
  ).toHaveCount(3);
  await page.goto(`/money?tab=reporting&ownerId=${f.owner}&report=outstanding`);
  await expect(page.getByRole("link", { name: "Choose an owner property" })).toHaveAttribute(
    "href",
    `/owners/${f.owner}/properties`,
  );
});

test("Money queues, reports, tables, and full-page forms adapt cleanly on mobile and tablet", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await schedule(request, f);
  await expense(request, f);

  await page.setViewportSize({ width: 390, height: 844 });

  // 1. Rent queue filter sheet: open-sheet focus retention, Clear filters focus restoration, removable chip & decimal lookup input
  await page.goto("/money?tab=rent");
  const rentTrigger = page.getByRole("button", { name: "Rent filters", exact: true });
  await expect(rentTrigger).toBeVisible();
  await rentTrigger.click();
  const rentDialog = page.getByRole("dialog", { name: "Rent filters" });
  const dueStatusSelect = rentDialog.getByRole("combobox", { name: "Due status", exact: true });
  await dueStatusSelect.focus();
  await dueStatusSelect.selectOption("overdue");
  await expect(page).toHaveURL(/dueBand=overdue/);
  await expect(dueStatusSelect).toBeFocused();
  await rentDialog.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(rentDialog).toBeHidden();
  await expect(page).not.toHaveURL(/dueBand=/);
  await expect(rentTrigger).toBeFocused();

  await rentTrigger.click();
  await rentDialog
    .getByRole("combobox", { name: "Payment status", exact: true })
    .selectOption("unpaid");
  await rentDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(rentDialog).toBeHidden();
  await expect(page).toHaveURL(/status=unpaid/);
  const statusChip = page.getByRole("button", { name: "Remove Status: Unpaid filter" });
  await expect(statusChip).toBeVisible();
  await statusChip.click();
  await expect(page).not.toHaveURL(/status=unpaid/);

  // 1b. Expenses open-sheet focus retention & More filters stability when switching Property
  await page.goto("/money?tab=expenses");
  await page.getByRole("button", { name: "Expense filters", exact: true }).click();
  const expDialog = page.getByRole("dialog", { name: "Expense filters" });
  await expDialog.getByText(/^More filters/).click();
  const expProvider = expDialog.getByRole("combobox", { name: "Provider", exact: true });
  await expect(expProvider).toBeVisible();
  const expProperty = expDialog.getByRole("combobox", { name: "Property", exact: true });
  await expProperty.focus();
  await expProperty.selectOption(f.property.id);
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(expProperty).toBeFocused();
  await expect(expProvider).toBeVisible();
  await expDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(page.getByRole("button", { name: "Remove Property filter" })).toBeVisible();

  // 1c. Workspace-level Deposits filter sheet: Clear filters clears Property, resets count to 0, and restores focus
  await page.goto("/money?tab=deposits");
  const depTrigger = page.getByRole("button", { name: "Deposit filters", exact: true });
  await depTrigger.click();
  const depDialog = page.getByRole("dialog", { name: "Deposit filters" });
  await expect(depDialog.getByRole("button", { name: "Clear filters", exact: true })).toHaveCount(
    0,
  );
  await depDialog
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption(f.property.id);
  await depDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Deposit filters (1)", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove Property filter" })).toBeVisible();
  await page.getByRole("button", { name: "Deposit filters (1)", exact: true }).click();
  await depDialog.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(depDialog).toBeHidden();
  await expect(page).not.toHaveURL(/propertyId=/);
  await expect(depTrigger).toBeVisible();
  await expect(depTrigger).toBeFocused();

  await page.goto("/money?tab=rent");
  await page.getByText("Find a payment", { exact: true }).click();
  await expect(page.getByLabel("Amount (USD)", { exact: true })).toHaveAttribute(
    "inputmode",
    "decimal",
  );
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // 2. Reports filter sheet validation (invalid date range blocks Done) + ResponsiveTable sticky first col
  await page.goto("/money?tab=reporting");
  const byPropertyTable = page.getByRole("region", { name: "By property operating report" });
  await expect(byPropertyTable).toBeVisible();
  await expect(byPropertyTable).toHaveAttribute("data-sticky-col", "true");
  await page.getByRole("button", { name: /^Report filters/ }).click();
  const reportDialog = page.getByRole("dialog", { name: "Report filters" });
  await reportDialog.getByRole("combobox", { name: "Period", exact: true }).selectOption("custom");
  await reportDialog.getByLabel("Reporting from (required)").fill("2026-04-10");
  await reportDialog.getByLabel("Reporting through (required)").fill("2026-04-01");
  await reportDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(reportDialog).toBeVisible();
  await expect(reportDialog.getByRole("alert")).toContainText(
    "The start date must be on or before the end date.",
  );
  await reportDialog.getByLabel("Reporting through (required)").fill("2026-04-20");
  await reportDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(reportDialog).toBeHidden();
  await expect(page).toHaveURL(/fromOn=2026-04-10&throughOn=2026-04-20/);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // 3. Outstanding balances ResponsiveTable + 320px overflow check across Money tabs
  await page.setViewportSize({ width: 320, height: 568 });
  for (const tab of [
    "rent",
    "late_fees",
    "expenses",
    "deposits",
    "checks",
    "reports",
    "reporting",
  ]) {
    await page.goto(`/money?tab=${tab}`);
    await expect(page.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
  await page.goto("/money?tab=reporting&report=outstanding");
  const rentDueRegion = page.getByRole("region", { name: "Rent due" });
  await expect(rentDueRegion).toBeVisible();
  await expect(rentDueRegion).toHaveAttribute("data-sticky-col", "true");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // 4. Full-page Money command form: StickyActionBar suppresses mobile bottom tab bar and degrades on short viewport
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/money?workflow=finance.expense.create&propertyId=${f.property.id}`);
  const actionBar = page.getByRole("group", { name: "Form actions" });
  await expect(actionBar).toBeVisible();
  await expect(actionBar).toHaveAttribute("data-sticky-scope", "page");
  await expect(actionBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(page.locator("nav.mobile-bottom-bar")).toHaveCount(0);
  await expect(page.getByLabel("Amount (USD) (required)")).toHaveAttribute("inputmode", "decimal");

  await page.setViewportSize({ width: 390, height: 480 });
  await expect(actionBar).toHaveAttribute("data-sticky-static", "true");

  // 4b. CombinedReceiptForm StickyActionBar suppresses mobile bottom tab bar & degrades on short viewport
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/money?workflow=finance.rent_receipt.create&target=${f.lease.id}`);
  await page.getByRole("checkbox", { name: /Include assessed late fees/ }).check();
  const combinedBar = page.getByRole("group", { name: "Combined payment actions" });
  await expect(combinedBar).toBeVisible();
  await expect(combinedBar).toHaveAttribute("data-sticky-scope", "page");
  await expect(combinedBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(page.locator("nav.mobile-bottom-bar")).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 480 });
  await expect(combinedBar).toHaveAttribute("data-sticky-static", "true");

  // 4c. CommandEditor StickyActionBar releases bottom bar on 409 conflict & source review, then restores sticky mode after review confirmation
  await page.setViewportSize({ width: 390, height: 844 });
  const cat = await post<{ id: string; revision: number }>(request, "/api/expense-categories", {
    expectedRevision: 0,
    displayName: `Sticky Conflict ${Date.now()}`,
    description: null,
    displayOrder: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/money?workflow=finance.expense_category.patch&target=${cat.id}`);
  const catBar = page.getByRole("group", { name: "Form actions" });
  await expect(catBar).toHaveAttribute("data-sticky-scope", "page");
  await expect(catBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(page.locator("nav.mobile-bottom-bar")).toHaveCount(0);
  const bump = await request.patch(`/api/expense-categories/${cat.id}`, {
    data: {
      expectedRevision: cat.revision,
      displayName: `Updated Elsewhere ${Date.now()}`,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(bump.ok()).toBe(true);
  await page.getByLabel("Display name", { exact: true }).fill("Local mobile edit");
  await catBar.locator('button[type="submit"]').click();
  await expect(catBar).toHaveCount(0);
  await expect(page.locator("nav.mobile-bottom-bar")).toBeVisible();
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await expect(page.getByRole("region", { name: "Current source review" })).toBeVisible();
  await expect(page.locator("nav.mobile-bottom-bar")).toBeVisible();
  await page
    .getByRole("button", { name: "Keep my edits with this reviewed revision", exact: true })
    .click();
  await expect(catBar).toBeVisible();
  await expect(catBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(page.locator("nav.mobile-bottom-bar")).toHaveCount(0);

  // 5. Tablet viewport (768x1024): inline filters, zero horizontal overflow
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/money?tab=reporting");
  await expect(page.getByRole("button", { name: /^Report filters/ })).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Period", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // 6. Desktop viewport (1440x900): More filters spans full width of .money-directory-filters
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const url of ["/money?tab=rent", "/money?tab=reporting"]) {
    await page.goto(url);
    const filtersBox = (await page
      .locator(".money-directory-filters:has(.money-more-filters)")
      .boundingBox())!;
    const moreBox = (await page
      .locator(".money-directory-filters .money-more-filters")
      .boundingBox())!;
    expect(moreBox.width).toBeGreaterThan(filtersBox.width - 64);
  }
});
