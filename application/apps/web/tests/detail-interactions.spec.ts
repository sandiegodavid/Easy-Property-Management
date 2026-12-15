import { expect, test, type Locator, type Page } from "@playwright/test";
import { issue, lease, rent, post, property, type Schema } from "./helpers/workflow-contracts";

test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

async function independentlyToggle(page: Page, left: Locator, right: Locator) {
  for (const toggle of [left, right]) {
    await expect(toggle).toBeVisible();
    if (
      await toggle.evaluate((node) =>
        node.matches('[aria-expanded="true"], details[open] > summary'),
      )
    )
      await toggle.click();
  }
  const check = async (toggle: Locator, open: boolean) => {
    if ((await toggle.getAttribute("aria-expanded")) !== null)
      await expect(toggle).toHaveAttribute("aria-expanded", String(open));
    else await expect(toggle.locator("..")).toHaveJSProperty("open", open);
  };
  await left.focus();
  await page.keyboard.press("Enter");
  await check(left, true);
  await page.keyboard.press("Space");
  await check(left, false);
  const box = await left.boundingBox();
  await left.click({ position: { x: box!.width - 8, y: box!.height / 2 } });
  await check(left, true);
  await right.focus();
  await page.keyboard.press("Enter");
  await check(right, true);
  await check(left, true);
  await left.focus();
  await page.keyboard.press("Space");
  await check(left, false);
  await check(right, true);
  await expect(left).toBeFocused();
}

test("issue disclosure buttons support edge clicks and independent keyboard disclosure", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const before: string[] = [];
  page.on("request", (entry) => {
    if (entry.method() !== "GET") before.push(entry.method());
  });
  await independentlyToggle(
    page,
    page
      .getByRole("region", { name: "Provider assignments", exact: true })
      .getByRole("button", { name: "None recorded" }),
    page
      .getByRole("region", { name: "Budget & cost notes", exact: true })
      .getByRole("button", { name: "None recorded" }),
  );
  expect(before).toEqual([]);
});

test("lease section bars independently disclose renewals and termination requests", async ({
  page,
  request,
}) => {
  const f = await rent(request);
  await page.goto(`/leases/${f.lease.id}`);
  await independentlyToggle(
    page,
    page.locator("summary").filter({ hasText: /^Renewal options/ }),
    page
      .getByRole("region", { name: "Termination requests", exact: true })
      .locator("summary")
      .filter({ hasText: /^Early termination requests/ }),
  );
});

test("Money receipt details and print preview disclose independently without submitting commands", async ({
  page,
  request,
}) => {
  const f = await rent(request);
  const receipt = await post<Schema["app__modules__finance__api__router__ReceiptMutationResponse"]>(
    request,
    "/api/rent-receipts",
    {
      leaseId: f.lease.id,
      expectedRevision: f.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      receivedOn: f.today,
      amountMinor: 10000,
      currencyCode: "USD",
      paymentMethodKind: "bank_transfer",
      allocations: [{ expectationId: f.expectation.id, amountMinor: 10000 }],
    },
  );
  const writes: string[] = [];
  await page.goto(`/money?record=receipt&id=${receipt.id}`);
  page.on("request", (entry) => {
    if (entry.method() !== "GET") writes.push(entry.method());
  });
  await independentlyToggle(
    page,
    page.locator("summary").filter({ hasText: /^Record details$/ }),
    page.locator("summary").filter({ hasText: /^Printable receipt$/ }),
  );
  expect(writes).toEqual([]);
});

test("Task details show the completed outcome and note", async ({ page, request }) => {
  const task = await post<Schema["TaskResponse"]>(request, "/api/tasks", {
    title: "Task outcome",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, `/api/tasks/${task.id}/complete`, {
    expectedRevision: task.revision,
    confirmed: true,
    outcomeNote: "Repair confirmed",
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/tasks?record=task&id=${task.id}`);
  const outcome = page.getByRole("region", { name: "Task outcome history" });
  await expect(outcome).toContainText("Completed at");
  await expect(outcome).toContainText("Repair confirmed");
});

test("Owner concern history rows keep independent disclosure states and keyboard focus", async ({
  page,
  request,
}) => {
  const home = await property(request);
  const concern = await post<Schema["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    ownerPartyId: home.ownerships[0].partyId,
    propertyId: home.id,
    concernType: "general_rental",
    summary: "Review repairs",
    description: "Check the repair timeline",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, `/api/owner-concerns/${concern.id}/start`, {
    expectedRevision: concern.revision,
    confirmed: true,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  const bar = page.locator("summary").filter({ hasText: /^History$/ });
  await bar.focus();
  await page.keyboard.press("Enter");
  const history = bar.locator("..");
  await expect(history.locator("article")).toHaveCount(2);
  const rows = history.locator("article");
  await independentlyToggle(
    page,
    rows
      .nth(0)
      .locator("summary")
      .filter({ hasText: /^After change$/ }),
    rows
      .nth(1)
      .locator("summary")
      .filter({ hasText: /^After change$/ }),
  );
  await bar.focus();
  await page.keyboard.press("Space");
  await expect(history).toHaveJSProperty("open", false);
  await page.keyboard.press("Enter");
  await expect(
    rows
      .nth(1)
      .locator("summary")
      .filter({ hasText: /^After change$/ })
      .locator(".."),
  ).toHaveJSProperty("open", true);
});

test("money, work, leasing, category and Intake forms share contextual action-row order", async ({
  page,
  request,
}) => {
  const f = await rent(request);
  const draft = await lease(request);
  const repair = await issue(request);
  for (const [url, label] of [
    [
      `/money?workflow=finance.rent_receipt.create&target=${f.lease.id}&child=${f.expectation.id}`,
      "Record rent receipt",
    ],
    ["/maintenance?workflow=maintenance.issue.create", "Report maintenance issue"],
    [
      `/maintenance?workflow=maintenance.issue.patch&target=${repair.issue.id}`,
      "Save issue changes",
    ],
    [`/leasing?workflow=lease.create&spaceId=${draft.property.spaces[0].id}`, "Create lease draft"],
    [`/leasing?workflow=lease.patch&target=${draft.lease.id}`, "Save lease draft changes"],
    ["/money?workflow=finance.expense_category.create", "Create expense category"],
    [
      "/money?workflow=finance.expense_category.patch&target=00000000-0000-4000-8000-000000000201",
      "Save expense category changes",
    ],
    ["/providers?workflow=provider.category.create", "Create provider category"],
    ["/conversations?workflow=intake.source.admit", "Retain source"],
  ]) {
    await test.step(label, async () => {
      await page.goto(url);
      const actions = page.getByRole("group", { name: "Form actions", exact: true });
      const buttons = actions.getByRole("button");
      await expect(buttons).toHaveCount(3);
      await expect(buttons.nth(0)).toHaveText(label);
      await expect(buttons.nth(0)).toHaveAttribute("type", "submit");
      await expect(buttons.nth(1)).toHaveText("Save and close");
      await expect(buttons.nth(1)).toHaveAttribute("type", "button");
      await expect(buttons.nth(2)).toHaveText("Discard changes");
      for (const width of [1280, 390]) {
        await page.setViewportSize({ width, height: 900 });
        const primary = (await buttons.nth(0).boundingBox())!;
        const secondary = (await buttons.nth(1).boundingBox())!;
        if (Math.abs(primary.y - secondary.y) < 2) expect(primary.x).toBeLessThan(secondary.x);
        else expect(primary.y).toBeLessThan(secondary.y);
      }
    });
  }
});
