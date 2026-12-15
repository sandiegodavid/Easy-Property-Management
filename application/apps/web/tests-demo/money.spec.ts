import { expect, test, type Page } from "@playwright/test";

// End-to-end coverage for the Money workspace served from a seeded demo
// workspace (see application/demo/README.md). The suite is read-only: it never
// submits a workflow, so the seeded records stay intact for demo/verify.py.
//
// Prerequisites (from application/):
//   .venv/bin/python demo/seed.py --workspace "$HOME/Desktop/Property-Management-Data/synthetic-demo"
//   .venv/bin/python demo/serve.py
//
// Run with:
//   npx playwright test --config playwright.demo.config.ts money
// or:
//   npm run test:demo
//
// Counts below describe a freshly seeded demo; dates age normally, so reseed
// into a new directory for repeatability (see demo/README.md). The demo seeds
// two rent expectations per leased property (current and next month), 40 paid
// expenses, nine funded security deposits and no scheduled checks. Settlement
// counts are stable over time; timeliness states are not asserted.

const MONEY_TABS = ["Rent", "Expenses", "Deposits", "Reports"];
const RENT_TABS = ["Rent periods", "Late fees", "Scheduled checks", "Owner-reported rent"];

function moneyViews(page: Page) {
  return page.getByRole("navigation", { name: "Money views", exact: true });
}

function rentViews(page: Page) {
  return page.getByRole("navigation", { name: "Rent views", exact: true });
}

test("money workspace shows its views and rent filters", async ({ page }) => {
  await page.goto("/money");
  const workspace = page.getByRole("region", { name: "Money workspace", exact: true });
  await expect(workspace.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
  const views = moneyViews(page);
  for (const name of MONEY_TABS) {
    await expect(views.getByRole("link", { name, exact: true })).toBeVisible();
  }
  for (const name of RENT_TABS) {
    await expect(rentViews(page).getByRole("link", { name, exact: true })).toBeVisible();
  }
  await expect(views.getByRole("link", { name: "Rent", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(records.getByRole("combobox", { name: "Due status", exact: true })).toBeVisible();
  await expect(
    records.getByRole("combobox", { name: "Payment status", exact: true }),
  ).toBeVisible();
  await records.getByText("More filters", { exact: true }).click();
  await expect(
    records.getByRole("combobox", { name: "Payment timing", exact: true }),
  ).toBeVisible();
  await expect(records.getByLabel("Due from", { exact: true })).toBeVisible();
  await expect(records.getByLabel("Due to", { exact: true })).toBeVisible();
  await views.getByRole("link", { name: "Expenses", exact: true }).click();
  await expect(
    page.getByRole("navigation", { name: "Expense views", exact: true }).getByRole("link", {
      name: "Categories",
      exact: true,
    }),
  ).toBeVisible();
});

test("rent tab lists the seeded expectations", async ({ page }) => {
  await page.goto("/money");
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(records.getByRole("article")).toHaveCount(13);
  await expect(records.getByRole("button", { name: "Next properties", exact: true })).toBeVisible();
  const first = records.getByRole("article").first();
  await expect(
    first.getByRole("heading", {
      name: /^[A-Za-z]{3} \d{1,2}, \d{4} – [A-Za-z]{3} \d{1,2}, \d{4}$/,
    }),
  ).toBeVisible();
  await expect(first.getByText("Expected", { exact: true })).toBeVisible();
  await expect(first.getByRole("link")).toHaveCount(1);
});

test("payment status filter separates paid, partial, and unpaid rent", async ({ page }) => {
  await page.goto("/money");
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  const paymentStatus = records.getByRole("combobox", { name: "Payment status", exact: true });
  await paymentStatus.selectOption({ label: "Paid" });
  await expect(page).toHaveURL(/status=paid/);
  await expect(records.getByRole("article")).toHaveCount(12);
  await paymentStatus.selectOption({ label: "Partially paid" });
  await expect(page).toHaveURL(/status=partial/);
  await expect(records.getByRole("article")).toHaveCount(1);
  await paymentStatus.selectOption({ label: "Unpaid" });
  await expect(page).toHaveURL(/status=unpaid/);
  await expect(records.getByRole("article")).toHaveCount(9);
});

test("birch townhome shows its rent expectations including unpaid current month", async ({
  page,
  request,
}) => {
  await page.goto("/properties");
  await page.getByRole("link", { name: "Birch Townhome — Rent Follow-up", exact: true }).click();
  const propertyId = new URL(page.url()).pathname.split("/")[2];
  const response = await request.get("/api/rent-expectations", { params: { propertyId } });
  expect(response.ok(), await response.text()).toBeTruthy();
  const { items } = (await response.json()) as { items: { dueOn: string }[] };
  expect(items).toHaveLength(3);
  const dates = items.map(({ dueOn }) => dueOn).sort();
  const dueFrom = dates[0];
  const dueTo = dates[dates.length - 1];
  await page
    .getByRole("navigation", { name: "property sections" })
    .getByRole("link", { name: "Money", exact: true })
    .click();
  await page.getByLabel("Money from").fill(dueFrom);
  await page.getByLabel("Money through").fill(dueTo);
  await page.getByRole("link", { name: "View transactions", exact: true }).click();
  await expect(page).toHaveURL(
    `/money?${new URLSearchParams({
      tab: "reporting",
      propertyId,
      fromOn: dueFrom,
      throughOn: dueTo,
      propertyState: "all",
    })}`,
  );
  const context = page.getByRole("region", { name: "Property context", exact: true });
  await expect(
    context.getByRole("link", { name: "Birch Townhome — Rent Follow-up", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("region", { name: "Money reporting", exact: true })).toBeVisible();
});

test("willow house prepayment is a paid future expectation", async ({ page }) => {
  await page.goto("/leasing");
  const card = page.locator("ul.lease-directory-grid > li", {
    has: page.getByRole("heading", { name: "Willow House — Prepaid", exact: true }),
  });
  await card.getByRole("link").first().click();
  await expect(page).toHaveURL(/\/leases\/[^/]+$/);
  await page.getByRole("link", { name: "View rent", exact: true }).click();
  await expect(page).toHaveURL(/\/money\?tab=rent&leaseId=[^&]+$/);
  await expect(page.getByText(/Showing this lease.s records./)).toBeVisible();
  const rent = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(rent.getByRole("article")).toHaveCount(2);
  await rent.getByRole("combobox", { name: "Payment status", exact: true }).selectOption("paid");
  await expect(rent.getByRole("article")).toHaveCount(2);
  await expect(rent.getByText("USD 2,350.00", { exact: true }).first()).toBeVisible();

  await rent.getByRole("article").getByRole("link").first().click();
  await page
    .getByRole("region", { name: "Applied payments", exact: true })
    .getByRole("link", { name: "View receipt", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Rent payment", exact: true })).toBeVisible();
});

test("expenses tab lists the seeded paid expenses", async ({ page }) => {
  await page.goto("/money?tab=expenses");
  const records = page.getByRole("region", { name: "Expenses records", exact: true });
  const group = records.getByRole("region", {
    name: "Birch Townhome — Rent Follow-up",
    exact: true,
  });
  await expect(group.getByRole("article")).toHaveCount(3);
  await group.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(group.getByRole("status")).toContainText("Page 2 of 2");
  await expect(group.getByRole("article")).toHaveCount(1);
  await expect(records.getByRole("button", { name: "Next results", exact: true })).toBeVisible();
  await expect(records.getByRole("combobox", { name: "Paid by", exact: true })).toBeVisible();
  const first = records.getByRole("article").first();
  await expect(first.getByText("You", { exact: true })).toBeVisible();
  await expect(first.getByText(/USD [\d,]+\.\d{2}/).first()).toBeVisible();

  await records.getByRole("combobox", { name: "Paid by", exact: true }).selectOption("party");
  await expect(page).toHaveURL(/paidByKind=party/);
  await expect(records.getByRole("article")).toHaveCount(1);
});

test("deposits tab lists the nine seeded security deposits", async ({ page }) => {
  await page.goto("/money?tab=deposits");
  const records = page.getByRole("region", { name: "Deposits records", exact: true });
  const seededDeposits = [
    ["Birch Townhome — Rent Follow-up", "1,950.00"],
    ["Maple House", "2,150.00"],
    ["Operator Office", "2,800.00"],
    ["Owner 2 Office", "3,200.00"],
    ["Riverbend Condo 101", "1,800.00"],
    ["Riverbend Condo 102", "1,850.00"],
    ["Riverbend Condo 103", "1,900.00"],
    ["Spruce House", "2,600.00"],
    ["Willow House — Prepaid", "2,350.00"],
  ];
  await expect(
    records
      .getByRole("region", { name: "Ready for settlement", exact: true })
      .getByText("Overdue", { exact: true }),
  ).toBeVisible();
  await expect(
    records
      .getByRole("region", { name: "Refund due", exact: true })
      .getByRole("link", { name: "Record deposit refund" }),
  ).toBeVisible();
  await expect(
    records
      .getByRole("region", { name: "Completed", exact: true })
      .getByRole("link", { name: "View completed settlement" }),
  ).toBeVisible();
  const seen = new Set<string>();
  const groups = records.locator("section.money-property-group");
  for (const group of await groups.all()) {
    const next = group.getByRole("button", { name: "Next page", exact: true });
    const status = group.getByRole("status");
    for (let pageNumber = 1; ; pageNumber++) {
      if (await status.count()) await expect(status).toContainText(`Page ${pageNumber} of`);
      for (const card of await group.getByRole("article").all()) {
        const cardText = await card.innerText();
        const match = seededDeposits.find(
          ([property, amount]) => cardText.includes(property) && cardText.includes(`USD ${amount}`),
        );
        expect(match).toBeDefined();
        seen.add(match![0]);
        await expect(card.locator("time").first()).toBeVisible();
      }
      if (!(await next.count()) || !(await next.isEnabled())) break;
      await next.click();
    }
  }
  expect(seen.size).toBe(9);
});

test("scheduled checks tab lists seeded checks across lifecycle states", async ({ page }) => {
  await page.goto("/money?tab=checks");
  const records = page.getByRole("region", { name: "Scheduled checks records", exact: true });
  const seededChecks = [
    ["Maple House", ["Scheduled"]],
    ["Operator Office", ["Deposited"]],
    ["Owner 2 Office", ["Scheduled", "Replaced"]],
    ["Riverbend Condo 101", ["Scheduled"]],
    ["Riverbend Condo 103", ["Returned"]],
  ] as const;
  for (const [property, statuses] of seededChecks) {
    const checks = records.getByRole("region", { name: property, exact: true });
    await expect(checks.getByRole("article")).toHaveCount(statuses.length);
    for (const status of statuses) {
      await expect(checks.getByText(status, { exact: true })).toBeVisible();
    }
  }
});

test("owner reports tab lists pending, verified, and rejected reports", async ({ page }) => {
  await page.goto("/money?tab=reports");
  const records = page.getByRole("region", { name: "Owner reports records", exact: true });
  const seededReports = [
    ["pending", "Spruce House"],
    ["verified", "Riverbend Condo 101"],
    ["rejected", "Riverbend Condo 103"],
  ] as const;
  for (const [state, property] of seededReports) {
    const card = records.getByRole("region", { name: property, exact: true }).getByRole("article");
    await expect(card).toHaveCount(1);
    await expect(card.locator(".money-record-status")).toHaveAttribute("data-status", state);
  }
  const status = records.getByRole("combobox", { name: "Report status", exact: true });
  for (const [option, property] of seededReports) {
    await status.selectOption(option);
    await expect(
      records.getByRole("region", { name: property, exact: true }).getByRole("article"),
    ).toHaveCount(1);
    for (const [otherState, otherProperty] of seededReports) {
      if (otherState !== option)
        await expect(records.getByRole("region", { name: otherProperty, exact: true })).toHaveCount(
          0,
        );
    }
  }
  await status.selectOption("");
  const more = records.locator("summary").filter({ hasText: "More filters" });
  await more.focus();
  await page.keyboard.press("Enter");
  const evidence = records.getByRole("combobox", { name: "Supporting evidence", exact: true });
  const receipt = records.getByRole("combobox", { name: "Linked receipt", exact: true });
  const verified = records.getByRole("region", { name: "Riverbend Condo 101", exact: true });
  const pending = records.getByRole("region", { name: "Spruce House", exact: true });
  await evidence.selectOption("true");
  await expect(page).toHaveURL(/hasEvidence=true/);
  await expect(verified).toBeVisible();
  await expect(pending).toHaveCount(0);
  await receipt.selectOption("active");
  await expect(page).toHaveURL(/receiptLifecycle=active/);
  await expect(verified).toBeVisible();
  await receipt.selectOption("voided");
  await expect(page).toHaveURL(/receiptLifecycle=voided/);
  await expect(verified).toHaveCount(0);
  await receipt.selectOption("");
  await evidence.selectOption("false");
  await expect(page).toHaveURL(/hasEvidence=false/);
  await expect(pending).toBeVisible();
  await expect(verified).toHaveCount(0);
});

test("late fees tab lists paid and unpaid assessments and filters by payment status", async ({
  page,
}) => {
  await page.goto("/money?tab=late_fees");
  const queue = page.getByRole("region", { name: "Late fees queue", exact: true });
  await expect(queue).toBeVisible();
  await expect(queue).toContainText("Assessed USD 160.00");
  await expect(queue).toContainText("Assessed USD 100.00");
  const birch = queue.getByRole("region", { name: "Birch Townhome — Rent Follow-up", exact: true });
  const office = queue.getByRole("region", { name: "Owner 2 Office", exact: true });
  await birch
    .getByText(/^Rent period /)
    .last()
    .click();
  await birch.getByText("Calculation breakdown", { exact: true }).last().click();
  const birchSteps = birch.getByRole("list", { name: "Frozen calculation steps" });
  await expect(birchSteps).toBeVisible();
  await office
    .getByText(/^Rent period /)
    .first()
    .click();
  await office.getByText("Calculation breakdown", { exact: true }).first().click();
  const officeSteps = office.getByRole("list", { name: "Frozen calculation steps" }).first();
  await expect(officeSteps).toBeVisible();
  await expect(
    birchSteps.getByRole("listitem").filter({ hasText: "Fee calculation" }).getByRole("definition"),
  ).toHaveText(["USD 50.00", "USD 10.00 per day", "8", "USD 130.00"]);
  await expect(
    birchSteps.getByRole("listitem").filter({ hasText: "Fee after cap" }).getByRole("definition"),
  ).toHaveText(["USD 130.00", "USD 100.00", "USD 100.00"]);
  await expect(
    officeSteps
      .getByRole("listitem")
      .filter({ hasText: "Fee calculation" })
      .getByRole("definition"),
  ).toHaveText(["USD 3,200.00", "5.00%", "USD 160.00"]);

  await queue.getByLabel("Payment status").selectOption({ label: "Unpaid" });
  await expect(queue).toContainText("Assessed USD 160.00");
  await expect(birch).not.toContainText("Rent period Nov 1, 2026 – Nov 30, 2026");

  await queue.getByLabel("Payment status").selectOption({ label: "Paid" });
  await expect(queue).toContainText("Assessed USD 100.00");
  await expect(queue).not.toContainText("Assessed USD 160.00");
});

test("reporting tab shows late fees received from seeded payments", async ({ page, request }) => {
  const response = await request.get("/api/rent-expectations");
  expect(response.ok(), await response.text()).toBe(true);
  const { items } = (await response.json()) as { items: { dueOn: string }[] };
  const dueDates = items.map(({ dueOn }) => dueOn).sort();
  expect(dueDates.length).toBeGreaterThan(1);
  await page.goto("/money?tab=reporting");
  const reporting = page.getByRole("region", { name: "Money reporting", exact: true });
  await reporting.getByRole("combobox", { name: "Period", exact: true }).selectOption("custom");
  await reporting.getByLabel("Reporting from (required)", { exact: true }).fill(dueDates[0]);
  await reporting
    .getByLabel("Reporting through (required)", { exact: true })
    .fill(dueDates.at(-1)!);
  await expect(reporting).toContainText("Late fees received");
  await expect(reporting).toContainText("USD 105.00");
});
