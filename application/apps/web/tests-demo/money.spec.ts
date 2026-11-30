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

test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:8001" } });

const MONEY_TABS = [
  "Rent",
  "Received rent",
  "Late fees",
  "Expenses",
  "Deposits",
  "Scheduled checks",
  "Owner reports",
  "Expense categories",
  "Reporting",
];

function moneyViews(page: Page) {
  return page.getByRole("navigation", { name: "Money views", exact: true });
}

test("money workspace shows its views and rent filters", async ({ page }) => {
  await page.goto("/money");
  const workspace = page.getByRole("region", { name: "Money workspace", exact: true });
  await expect(workspace.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
  await expect(
    workspace.getByText(
      "Recorded payments, paid expenses and held deposits are separate records. Scheduled checks and pending owner reports are not received income.",
      { exact: true },
    ),
  ).toBeVisible();
  const views = moneyViews(page);
  for (const name of MONEY_TABS) {
    await expect(views.getByRole("link", { name, exact: true })).toBeVisible();
  }
  await expect(views.getByRole("link", { name: "Rent", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(
    records.getByRole("combobox", { name: "Payment status", exact: true }),
  ).toBeVisible();
  await expect(
    records.getByRole("combobox", { name: "Payment timing", exact: true }),
  ).toBeVisible();
  await expect(records.getByLabel("Due from", { exact: true })).toBeVisible();
  await expect(records.getByLabel("Due to", { exact: true })).toBeVisible();
});

test("rent tab lists the seeded expectations", async ({ page }) => {
  await page.goto("/money");
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  await expect(records.getByRole("article")).toHaveCount(23);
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
  await expect(records.getByRole("article")).toHaveCount(10);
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
  await expect(page).toHaveURL(`/money?${new URLSearchParams({ propertyId, dueFrom, dueTo })}`);
  await expect(page.getByText(/Showing this property.s records./)).toBeVisible(); // regex, non-exact: the notice shares its paragraph with a Remove-filter button, and the source uses a curly apostrophe.
  const context = page.getByRole("region", { name: "Property context", exact: true });
  await expect(
    context.getByRole("link", { name: "Birch Townhome — Rent Follow-up", exact: true }),
  ).toBeVisible();
  const records = page.getByRole("region", { name: "Rent records", exact: true });
  const cards = records.getByRole("article");
  await expect(cards).toHaveCount(3);
  await expect(cards.getByText("Unpaid", { exact: true }).first()).toBeVisible();
  await expect(records.getByText("USD 1,950.00", { exact: true }).first()).toBeVisible();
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

  await moneyViews(page).getByRole("link", { name: "Received rent", exact: true }).click();
  await expect(page).toHaveURL(/tab=receipts/);
  const receipts = page.getByRole("region", { name: "Received rent records", exact: true });
  await expect(receipts.getByRole("article")).toHaveCount(2);
  await expect(receipts.locator("article h4 a time")).toHaveCount(2);
  await expect(receipts.locator("article time")).toHaveCount(2);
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

test("deposits tab lists the funded security deposits", async ({ page }) => {
  await page.goto("/money?tab=deposits");
  const records = page.getByRole("region", { name: "Deposits records", exact: true });
  await expect(
    records.getByRole("heading", { name: /^USD [\d,]+\.\d{2} agreed deposit$/ }),
  ).toHaveCount(9);
  await expect(records.getByText("USD 2,150.00", { exact: true }).first()).toBeVisible();
});

test("scheduled checks tab lists seeded checks across lifecycle states", async ({ page }) => {
  await page.goto("/money?tab=checks");
  const records = page.getByRole("region", { name: "Scheduled checks records", exact: true });
  await expect(records.getByRole("article")).toHaveCount(6);
});

test("owner reports tab lists pending, verified, and rejected reports", async ({ page }) => {
  await page.goto("/money?tab=reports");
  const records = page.getByRole("region", { name: "Owner reports records", exact: true });
  await expect(records.getByRole("article")).toHaveCount(3);
  const status = records.getByRole("combobox", { name: "Report status", exact: true });
  for (const option of ["pending", "verified", "rejected"]) {
    await status.selectOption(option);
    await expect(records.getByRole("article")).toHaveCount(1);
  }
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
  for (const group of [birch, office]) {
    await group.getByText(/^Rent period /).click();
    await group.getByText("Calculation breakdown", { exact: true }).click();
    await expect(group.getByRole("list", { name: "Frozen calculation steps" })).toBeVisible();
  }
  const birchSteps = birch.getByRole("list", { name: "Frozen calculation steps" });
  const officeSteps = office.getByRole("list", { name: "Frozen calculation steps" });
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
  await expect(queue).not.toContainText("Assessed USD 100.00");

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
  await reporting.getByLabel("Reporting from (required)", { exact: true }).fill(dueDates[0]);
  await reporting
    .getByLabel("Reporting through (required)", { exact: true })
    .fill(dueDates.at(-1)!);
  await expect(reporting).toContainText("Late fees received");
  await expect(reporting).toContainText("USD 105.00");
});
