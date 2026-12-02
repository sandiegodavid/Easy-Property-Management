import { expect, test, type APIRequestContext } from "@playwright/test";
import type { components } from "@epm/contracts/generated";

async function createAttentionTasks(request: APIRequestContext, count: number) {
  for (let index = 0; index < count; index += 1) {
    const response = await request.post("/api/tasks", {
      headers: { Origin: "http://127.0.0.1:18744" },
      data: {
        title: `Scrollable task ${index}`,
        dueAtUtc: new Date(Date.now() - 86400000).toISOString(),
        dueTimezone: "UTC",
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(response.ok(), await response.text()).toBe(true);
  }
}

test("Home tabs retain captured rows, filters are optional, and desktop cards scroll", async ({
  page,
  request,
}) => {
  await createAttentionTasks(request, 12);
  const pages: URL[] = [];
  page.on("request", (request) => {
    const url = new URL(request.url());
    if (url.pathname === "/api/operator/home/items") pages.push(url);
  });
  await page.setViewportSize({ width: 1440, height: 1000 });
  await page.goto("/home");
  const grid = page.locator(".home-grid");
  await expect(grid).toHaveCount(1);
  await expect(page.locator(".home-supporting")).toHaveCount(0);
  await expect(grid.locator(":scope > *")).toHaveCount(4);
  expect(
    await grid.evaluate((element) => getComputedStyle(element).gridTemplateRows.split(" ").length),
  ).toBe(2);
  await expect(grid.locator(":scope > .home-section")).toHaveCount(2);
  const headingBar = page.locator(".home-heading-bar");
  await expect(headingBar.getByRole("heading", { name: "Your day, in view" })).toBeVisible();
  const heading = await headingBar
    .getByRole("heading", { name: "Your day, in view" })
    .boundingBox();
  const filter = await headingBar
    .getByRole("button", { name: "Filters", exact: true })
    .boundingBox();
  expect(filter!.x).toBeGreaterThan(heading!.x + heading!.width);
  const action = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(action.locator(".ui-region-footer .home-capture time")).toBeVisible();
  const information = page.getByRole("region", { name: "Information review", exact: true });
  const actionBox = await action.boundingBox();
  const informationBox = await information.boundingBox();
  const moneyBox = await page
    .getByRole("region", { name: "Money snapshot", exact: true })
    .boundingBox();
  const inventoryBox = await page
    .getByRole("region", { name: "Inventory", exact: true })
    .boundingBox();
  expect(moneyBox!.y).toBeCloseTo(inventoryBox!.y, 0);
  expect(moneyBox!.y).toBeGreaterThanOrEqual(
    Math.max(actionBox!.y + actionBox!.height, informationBox!.y + informationBox!.height),
  );
  await expect(action.locator(":scope > :last-child")).toHaveClass("ui-region-footer");
  await expect(action).not.toContainText("Checked at");
  await expect(page.getByRole("region", { name: "Home", exact: true })).not.toContainText(
    "Checked at",
  );
  await expect(action.getByRole("link", { name: /Scrollable task/ })).toHaveCount(12);
  expect(pages.length).toBeGreaterThan(0);
  expect(
    pages.every((url) => url.searchParams.get("limit") === "100" && url.searchParams.has("cursor")),
  ).toBe(true);
  const scroller = action.locator("div[aria-busy]");
  expect(await scroller.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(
    true,
  );
  const row = action.getByRole("link", { name: /Scrollable task 0/ });
  await expect(row).toHaveAttribute("href", /^\/tasks/);
  await page.getByRole("tab", { name: "Waiting", exact: true }).focus();
  await page.keyboard.press("ArrowRight");
  await expect(page.getByRole("tab", { name: "Upcoming", exact: true })).toBeFocused();
  await expect(action).toBeHidden();
  await expect(page.getByRole("region", { name: "Upcoming", exact: true })).toBeVisible();
  await page.keyboard.press("Home");
  await expect(row).toBeVisible();
  const filters = page.getByRole("button", { name: "Filters", exact: true });
  await expect(page.getByRole("link", { name: "Tasks", exact: true })).toBeVisible();
  await expect(page.getByRole("form", { name: "Home filters", exact: true })).toBeHidden();
  await filters.click();
  await expect(page.locator("#home-money-filter-hint")).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Property", exact: true }).locator("option:checked"),
  ).toHaveText("All properties");
  await expect(page.getByLabel("Money period from", { exact: true })).toHaveAccessibleDescription(
    "Money dates filter operating receipts and net expenses. Deposit obligations and work queues use current records.",
  );
  await page.getByLabel("Money period from", { exact: true }).fill("2026-09-01");
  await filters.click();
  await filters.click();
  await expect(page.getByLabel("Money period from", { exact: true })).toHaveValue("2026-09-01");
  const money = page.getByRole("region", { name: "Money snapshot", exact: true });
  await expect(money.locator(".home-capture time")).toBeVisible();
  await expect(headingBar.getByText(/^Period:/)).toHaveCount(0);
  const moneyBody = money.locator("div[aria-busy]");
  await expect(moneyBody.locator(":scope > :first-child")).toHaveJSProperty("tagName", "DL");
  await expect(moneyBody.locator(".home-money-note")).toHaveText(
    /^Period: [A-Z][a-z]+ \d{1,2}, \d{4} – [A-Z][a-z]+ \d{1,2}, \d{4}$/,
  );
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await scroller.evaluate((element) => getComputedStyle(element).overflowY)).not.toBe(
    "auto",
  );
});

test("stale inline continuation preserves the captured preview until refreshed", async ({
  page,
  request,
}) => {
  await createAttentionTasks(request, 6);
  let reads = 0;
  await page.route("**/api/operator/home/items?*", async (route) => {
    const params = new URL(route.request().url()).searchParams;
    if (params.get("collection") !== "needs_action") return route.continue();
    expect(params.get("reportStale")).toBe("true");
    reads += 1;
    if (reads > 1) return route.continue();
    const response = await route.fetch();
    const data = (await response.json()) as components["schemas"]["CollectionResponse"];
    return route.fulfill({
      json: {
        ...data,
        result: {
          status: "unavailable",
          collection: "needs_action",
          reasonCode: "continuation_stale",
        },
      },
    });
  });
  await page.goto("/home");
  const action = page.getByRole("region", { name: "Needs action", exact: true });
  const stale = action.getByText(/Recorded information changed/);
  await expect(stale).toBeVisible();
  await expect(action.getByRole("listitem")).toHaveCount(5);
  expect(reads).toBe(1);
  await page.getByRole("tab", { name: "Waiting", exact: true }).click();
  await page.getByRole("tab", { name: "Needs action", exact: true }).click();
  await expect(stale).toBeVisible();
  expect(reads).toBe(1);
  await action.getByRole("button", { name: "Refresh Needs action" }).click();
  await expect.poll(() => reads).toBe(2);
  await expect(stale).toHaveCount(0);
});

test("Home waits for a current attention capture before loading more action items", async ({
  page,
}) => {
  let releaseAttention = () => {};
  const attention = new Promise<void>((resolve) => {
    releaseAttention = resolve;
  });
  let continued = 0;
  await page.route("**/api/operator/home/attention?*", async (route) => {
    await attention;
    await route.continue();
  });
  await page.route("**/api/operator/home/items?*", async (route) => {
    const collection = new URL(route.request().url()).searchParams.get("collection");
    if (collection === "needs_action") continued++;
    await route.continue();
  });
  try {
    await page.goto("/home");
    const action = page.getByRole("region", { name: "Needs action", exact: true });
    await expect(action.getByText("Showing 5 of", { exact: false })).toBeVisible();
    await expect(action.getByText("Loading remaining Needs action items")).toHaveCount(0);
    expect(continued).toBe(0);
  } finally {
    releaseAttention();
  }
  await expect.poll(() => continued).toBeGreaterThan(0);
});
