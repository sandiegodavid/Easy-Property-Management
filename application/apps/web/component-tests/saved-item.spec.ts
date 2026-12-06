import { expect, test } from "@playwright/test";

const UUID_PATTERN = /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i;

test("SavedItem renders friendly labels, formatted values, and resolved party names across domains", async ({
  page,
}) => {
  await page.goto("/component-tests/saved-item.html");

  const bodyText = await page.locator("main").innerText();
  expect(bodyText).not.toMatch(UUID_PATTERN);
  expect(bodyText).not.toContain("Basis points");
  expect(bodyText).not.toContain("basis points");
  expect(bodyText).not.toContain("Window days");
  expect(bodyText).not.toContain("window days");
  expect(bodyText).not.toContain("Period days");
  expect(bodyText).not.toContain("Display name snapshot");
  expect(bodyText).not.toContain("Percentage bps");
  expect(bodyText).not.toContain("deadbeef1234");
  expect(bodyText).not.toContain("month_to_month");
  expect(bodyText).not.toContain("actual_days");
  expect(bodyText).not.toContain("primary_tenant");
  expect(bodyText).not.toContain("co_tenant");
  expect(bodyText).not.toContain("flat_plus_daily");
  expect(bodyText).not.toContain("hoa_dues");
  expect(bodyText).not.toContain("Hoa dues");

  const lease = page.getByRole("region", { name: "Lease saved", exact: true });
  await expect(
    lease.getByRole("region", { name: "Participants", exact: true }).locator("strong"),
  ).toHaveText(["Alice Rivera", "Aaron Kim", "Bob Chen", "Carol Patel"]);
  await expect(lease).toContainText("Primary tenant");
  await expect(lease).toContainText("Co-tenant");
  await expect(lease).toContainText("Guarantor");
  await expect(lease).toContainText("Deposit interest rate");
  await expect(lease).toContainText("1.5% (starting rate; subject to change at settlement)");
  await expect(lease).toContainText("Deposit return window");
  await expect(lease).toContainText("30 days");
  await expect(lease).toContainText("At term end");
  await expect(lease).toContainText("Converts to month-to-month");
  await expect(lease).toContainText("Actual days in the billing period");
  await expect(lease).toContainText("HOA dues");
  await expect(lease).toContainText("Included in rent");
  await expect(lease).toContainText("Tenant-paid");
  await expect(lease).toContainText("Shared or other");
  await expect(lease).toContainText("Not allowed");
  await expect(lease).toContainText("Outdoor only");
  await expect(lease).toContainText("With written consent");

  const emptyUtilities = page.getByRole("region", {
    name: "Empty utilities lease saved",
    exact: true,
  });
  await expect(emptyUtilities.locator("section")).toHaveCount(0);

  const lateFee = page.getByRole("region", { name: "Late fee policy saved", exact: true });
  await expect(lateFee).toContainText("Flat fee + daily accrual");
  await expect(lateFee).toContainText("Unpaid rent");
  await expect(lateFee).toContainText("Round half up");
  await expect(lateFee).toContainText("Grace period");
  await expect(lateFee).toContainText("5 days");
  await expect(lateFee).toContainText("Maximum accrual");
  await expect(lateFee).toContainText("10 days");
  await expect(lateFee).toContainText("Percentage rate");
  await expect(lateFee).toContainText("5%");

  const credit = page.getByRole("region", { name: "Settlement credit saved", exact: true });
  await expect(credit).toContainText("Annual interest rate");
  await expect(credit).toContainText("2.25%");
  await expect(credit).toContainText("365 days");

  const check = page.getByRole("region", { name: "Prepaid check saved", exact: true });
  await expect(check).toContainText("Payer");
  await expect(check).toContainText("Alice Rivera");
  await expect(check.locator("dt", { hasText: /^Payment method$/ })).toHaveCount(1);

  const expense = page.getByRole("region", { name: "Expense saved", exact: true });
  await expect(expense).toContainText("Paid by");
  await expect(expense).toContainText("Dave Brooks");
  await expect(expense).not.toContainText("Paid by kind");

  const concern = page.getByRole("region", { name: "Owner concern saved", exact: true });
  await expect(concern).toContainText("Owner");
  await expect(concern).toContainText("Dave Brooks");
  await expect(concern).toContainText("Tenant");
  await expect(concern).toContainText("Alice Rivera");
  await expect(concern).toContainText("Property");
  await expect(concern).toContainText("Oak House");
  await expect(concern).toContainText("Rental unit");
  await expect(concern).toContainText("Unit 2A");
  await expect(concern).toContainText("Under review");
});
