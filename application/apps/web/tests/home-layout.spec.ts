import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components, paths } from "@epm/contracts/generated";
import axe from "axe-core";
type Schema = components["schemas"];
type Live =
  paths["/api/operator/home/attention"]["get"]["responses"][200]["content"]["application/json"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });
const period = "fromOn=2026-10-01&throughOn=2026-10-31";
async function fixtures(request: APIRequestContext) {
  const full = await request.get(`/api/operator/home?${period}`);
  const live = await request.get("/api/operator/home/attention");
  expect(full.ok() && live.ok()).toBe(true);
  return { full: (await full.json()) as Schema["HomeResponse"], live: (await live.json()) as Live };
}
async function createTask(request: APIRequestContext, title: string) {
  const response = await request.post("/api/tasks", {
    data: {
      title,
      dueAtUtc: new Date(Date.now() - 3 * 86400000).toISOString(),
      dueTimezone: "UTC",
      priority: "normal",
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as Schema["TaskCreationResponse"];
}
function hold() {
  let release = () => {};
  const promise = new Promise<void>((resolve) => {
    release = resolve;
  });
  return { promise, release };
}
async function ready(page: Page) {
  await page.goto(`/home?${period}`);
  await expect(page.getByRole("region", { name: "Money snapshot", exact: true })).toContainText(
    "USD",
  );
  await expect(page.getByRole("region", { name: "Home action list", exact: true })).toContainText(
    "As of",
  );
}

test("day heading uses local date and truthful complete, partial and empty action counts", async ({
  page,
  request,
}) => {
  await page.clock.setFixedTime(new Date("2026-09-23T02:00:00Z"));
  const task = await createTask(request, "Heading count fixture");
  const data = await fixtures(request);
  if (data.live.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  const item = data.live.needsAction.items.find((item) => item.source.id === task.id);
  if (!item) throw new Error("Task missing from live fixture");
  const items = [0, 1, 2].map((index) => ({
    ...item,
    key: `heading-${index}`,
    propertyId:
      index === 2 ? "00000000-0000-4000-8000-000000000002" : "00000000-0000-4000-8000-000000000001",
  }));
  for (const [total, expected] of [
    [3, "3 items need action across 2 properties."],
    [30, "30 items need action."],
    [0, "No items need action in recorded information."],
  ] as const) {
    const response = structuredClone(data.live);
    if (response.needsAction.status !== "available") throw new Error("Live fixture unavailable");
    response.needsAction.items = total ? items : [];
    response.needsAction.matchingTotal = total;
    await page.route("**/api/operator/home/attention*", (route) =>
      route.fulfill({ json: response }),
    );
    await page.goto("/home");
    await expect(
      page.getByRole("heading", { name: "Your day, in view", exact: true }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Home", exact: true })).toHaveCount(0);
    await expect(page.locator(".home-heading")).toContainText(expected);
    const localDate = await page.evaluate(() =>
      new Intl.DateTimeFormat("en-US", { weekday: "long", month: "long", day: "numeric" }).format(
        new Date(),
      ),
    );
    await expect(page.locator(".home-eyebrow")).toHaveText(localDate);
    await expect(page.locator(".home-eyebrow")).toHaveCSS("text-transform", "uppercase");
    await page.unroute("**/api/operator/home/attention*");
  }
});

test("Home renders every region, exact totals, keyboard source navigation and both themes at narrow width", async ({
  page,
  request,
}) => {
  const task = await createTask(request, `Home layout ${crypto.randomUUID()}`);
  await page.setViewportSize({ width: 390, height: 844 });
  await ready(page);
  for (const name of [
    "Needs action",
    "Waiting",
    "Upcoming",
    "Calendar and appointments",
    "Information review",
    "Money snapshot",
    "Inventory",
  ]) {
    if (name === "Waiting" || name === "Upcoming" || name === "Needs action")
      await page.getByRole("tab", { name, exact: true }).click();
    await expect(page.getByRole("region", { name, exact: true })).toBeVisible();
  }
  await page.getByRole("tab", { name: "Needs action", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Money snapshot", exact: true }).locator(".home-metric-value"),
  ).toHaveCount(3);
  await expect(
    page.getByRole("region", { name: "Inventory", exact: true }).locator(".home-metric-value"),
  ).toHaveCount(2);
  const current = await fixtures(request);
  if (current.live.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  const action = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(action.getByRole("link", { name: /^View all Needs action/ })).toHaveText(
    `View all Needs action (${current.live.needsAction.matchingTotal} ${current.live.needsAction.matchingTotal === 1 ? "item" : "items"})`,
  );
  const row = action.getByRole("link", { name: new RegExp(task.title) });
  await expect(row).toHaveAttribute("href", new RegExp(task.id));
  for (const theme of ["light", "dark"]) {
    await page.evaluate(async (value) => {
      document.documentElement.setAttribute("data-theme", value);
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      await Promise.allSettled(
        document
          .getAnimations()
          .filter((animation) => animation instanceof CSSTransition)
          .map((transition) => transition.finished),
      );
    }, theme);
    await page.evaluate(axe.source);
    const result = await page.evaluate(async () =>
      window.axe.run(document.querySelector('section[aria-label="Home"]') ?? document.body),
    );
    expect(result.violations).toEqual([]);
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
      true,
    );
  }
  await row.focus();
  await expect(row).toBeFocused();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(new RegExp(task.id));
});

test("agenda rows retain appointment time and reach the owning issue details", async ({
  page,
  request,
}) => {
  const propertyResponse = await request.post("/api/properties", {
    data: {
      displayName: `Home agenda ${crypto.randomUUID()}`,
      addressLine1: "10 Maple Street",
      city: "Portland",
      region: "OR",
      postalCode: "97201",
      countryCode: "US",
      propertyType: "single_family_home",
      ownerships: [{ ownerKind: "local_operator" }],
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(propertyResponse.ok(), await propertyResponse.text()).toBe(true);
  const property = (await propertyResponse.json()) as Schema["PropertyMutationResponse"];
  const issueResponse = await request.post("/api/maintenance-issues", {
    data: {
      propertyId: property.id,
      summary: `Agenda issue ${crypto.randomUUID()}`,
      description: "Inspect the reported plumbing problem",
      category: "plumbing",
      priority: "normal",
      reportedAtUtc: new Date(Date.now() - 60000).toISOString(),
      reporter: { role: "manager", subjectKind: "local_operator" },
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(issueResponse.ok(), await issueResponse.text()).toBe(true);
  const issue = (await issueResponse.json()) as Schema["IssueCommandResponse"];
  const start = new Date(Date.now() + 3600000).toISOString();
  const appointment = await request.post(`/api/maintenance-issues/${issue.id}/appointments`, {
    data: {
      startsAtUtc: start,
      endsAtUtc: new Date(Date.now() + 7200000).toISOString(),
      purpose: "Home appointment inspection",
      expectedRevision: issue.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(appointment.ok(), await appointment.text()).toBe(true);
  const recorded = (await appointment.json()) as Schema["AppointmentCommandResponse"];
  await page.goto(`/home?propertyId=${property.id}&${period}`);
  const agenda = page.getByRole("region", { name: "Calendar and appointments", exact: true });
  const row = agenda.getByRole("link", { name: new RegExp(issue.summary) });
  await expect(row).toHaveAttribute(
    "href",
    `/maintenance?record=issue&id=${issue.id}#appointment-${recorded.id}`,
  );
  await expect(row.locator('[title*="America/Los_Angeles"]')).toBeAttached();
  await row.click();
  await expect(page.getByRole("heading", { name: issue.summary, exact: true })).toBeVisible();
});

test("independent section failures never fabricate counts or an all-clear", async ({
  page,
  request,
}) => {
  const data = await fixtures(request);
  const capture = { ...data.full.money.capture, freshness: "unavailable" as const };
  data.full.money = { status: "unavailable", capture, reasonCode: "source_unavailable" };
  data.live.needsAction = {
    status: "unavailable",
    capture,
    collection: "needs_action",
    reasonCode: "source_unavailable",
    retryTarget: {
      kind: "home_collection",
      collection: "needs_action",
      scope: data.live.scope,
      horizonDays: 7,
    },
  };
  data.live.priorityTotals = null;
  data.live.reasonTotals = null;
  await page.route("**/api/operator/home?*", (route) => route.fulfill({ json: data.full }));
  await page.route("**/api/operator/home/attention?*", (route) =>
    route.fulfill({ json: data.live }),
  );
  await page.goto(`/home?${period}`);
  await expect(page.getByRole("region", { name: "Money snapshot", exact: true })).toContainText(
    "unavailable",
  );
  const action = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(action).toContainText("unavailable");
  await expect(action.getByRole("heading", { level: 4 })).toHaveCount(0);
  await expect(page.getByText("No immediate actions in recorded information.")).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Inventory", exact: true })).toContainText(
    "Vacant rental units",
  );
  await page.getByRole("tab", { name: "Waiting", exact: true }).click();
  await expect(page.getByRole("region", { name: "Waiting", exact: true })).toContainText(
    "View all Waiting",
  );
});

test("slow initial reads show bounded skeletons, delayed feedback and cancellable timeout with explicit retry", async ({
  page,
}) => {
  await page.clock.install();
  const pending = hold();
  let liveReads = 0,
    fullReads = 0;
  await page.route("**/api/operator/home?*", async (route) => {
    fullReads += 1;
    await pending.promise;
    await route.abort();
  });
  await page.route("**/api/operator/home/attention?*", async (route) => {
    liveReads += 1;
    await pending.promise;
    await route.abort();
  });
  try {
    await page.goto(`/home?${period}`);
    const action = page.getByRole("region", { name: "Needs action", exact: true });
    await expect(action).toContainText("Loading Needs action");
    await expect(action.getByRole("heading", { level: 4 })).toHaveCount(0);
    await expect(page.locator(".home-skeleton")).toHaveCount(7);
    await page.getByRole("button", { name: /^Filters/ }).click();
    await page.getByLabel("Money period from", { exact: true }).fill("2026-09-01");
    await page.clock.runFor(2100);
    await expect(action).toContainText("Still loading Needs action (2 seconds)");
    await expect(page.getByLabel("Money period from", { exact: true })).toHaveValue("2026-09-01");
    await page.clock.runFor(8100);
    await expect(action).toContainText("timed out");
    await expect(
      page.getByRole("button", { name: "Retry Needs action", exact: true }),
    ).toBeEnabled();
    expect(liveReads).toBe(1);
    // Changing the money period replaces the full read, not the live attention read.
    expect(fullReads).toBe(2);
    await page.unroute("**/api/operator/home/attention?*");
    await page.getByRole("button", { name: "Retry Needs action", exact: true }).click();
    await expect(action).toContainText("View all Needs action");
    await expect(page.getByRole("region", { name: "Money snapshot", exact: true })).toContainText(
      "timed out",
    );
  } finally {
    pending.release();
  }
});

test("refresh retains the original capture and form input on failure, and removes the all-clear while checking", async ({
  page,
  request,
}) => {
  const data = await fixtures(request);
  if (data.live.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  data.live.needsAction = { ...data.live.needsAction, matchingTotal: 0, items: [] };
  data.live.priorityTotals = { urgent: 0, overdue: 0, today: 0, review: 0 };
  data.live.reasonTotals = {};
  let refreshing = false;
  const pending = hold();
  await page.route("**/api/operator/home?*", async (route) => {
    if (refreshing) {
      await pending.promise;
      await route.fulfill({
        status: 503,
        json: { detail: { code: "operator_storage_failure", message: "Read unavailable" } },
      });
    } else await route.fulfill({ json: data.full });
  });
  await page.route("**/api/operator/home/attention?*", async (route) => {
    if (refreshing) {
      await pending.promise;
      await route.fulfill({
        status: 503,
        json: { detail: { code: "operator_storage_failure", message: "Read unavailable" } },
      });
    } else await route.fulfill({ json: data.live });
  });
  try {
    await ready(page);
    await expect(page.getByText("No immediate actions in recorded information.")).toBeVisible();
    await page.getByRole("button", { name: /^Filters/ }).click();
    await page.getByLabel("Money period from", { exact: true }).fill("2026-09-01");
    refreshing = true;
    await page.getByRole("button", { name: "Refresh", exact: true }).click();
    await expect(page.getByText("No immediate actions in recorded information.")).toHaveCount(0);
    const money = page.getByRole("region", { name: "Money snapshot", exact: true });
    await expect(money).toContainText("Updating");
    await expect(money.locator(".home-capture time")).toHaveAttribute(
      "datetime",
      data.full.money.capture.asOf,
    );
    pending.release();
    await expect(money).toContainText("Stale");
    await expect(money.getByRole("status")).toContainText(/^Stale — /);
    await expect(money.locator(".home-capture time")).toHaveAttribute(
      "datetime",
      data.full.money.capture.asOf,
    );
    await expect(money).toContainText("USD");
    await expect(page.getByRole("region", { name: "Needs action", exact: true })).toContainText(
      "Stale",
    );
    await expect(page.getByLabel("Money period from", { exact: true })).toHaveValue("2026-09-01");
    await expect(page.getByText("No immediate actions in recorded information.")).toHaveCount(0);
  } finally {
    pending.release();
  }
});

test("new attention remains announced with its exact total until the operator shows the updated list", async ({
  page,
  request,
}) => {
  await ready(page);
  const before = await fixtures(request);
  if (before.live.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  await createTask(request, `New Home arrival ${crypto.randomUUID()}`);
  const updated = page.waitForResponse((response) =>
    response.url().includes("/api/operator/home/attention"),
  );
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await updated;
  await expect(page.getByText("New items need attention", { exact: false })).toBeVisible();
  const action = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(action.getByRole("link", { name: /^View all Needs action/ })).toContainText(
    `(${before.live.needsAction.matchingTotal} items)`,
  );
  await page.getByRole("button", { name: /^Filters/ }).click();
  await page.getByLabel("Money period from", { exact: true }).fill("2026-08-01");
  await expect(page.getByText("New items need attention", { exact: false })).toBeVisible();
  await page.getByRole("button", { name: "Show updated list" }).click();
  await expect(action.getByRole("link", { name: /^View all Needs action/ })).toContainText(
    `(${before.live.needsAction.matchingTotal + 1} items)`,
  );
  await expect(page.getByText("New items need attention", { exact: false })).toHaveCount(0);
  await expect(page.getByLabel("Money period from", { exact: true })).toHaveValue("2026-08-01");
});

test("live attention refreshes at a declared transition, coalesces focus checks and retains the visible row", async ({
  page,
  request,
}) => {
  await page.clock.install({ time: new Date("2026-10-15T12:00:00Z") });
  const data = await fixtures(request);
  if (data.live.needsAction.status !== "available" || data.live.needsAction.items.length === 0)
    throw new Error("Live fixture needs an attention row");
  data.live.nextTransitionAt = "2026-10-15T12:00:01Z";
  let liveReads = 0;
  const pending = hold();
  await page.route("**/api/operator/home/attention?*", async (route) => {
    liveReads += 1;
    if (liveReads > 2) await pending.promise;
    await route.fulfill({ json: data.live });
  });
  try {
    await page.goto(`/home?${period}`);
    const action = page.getByRole("region", { name: "Needs action", exact: true });
    const row = action.getByRole("link", {
      name: new RegExp(data.live.needsAction.items[0].title),
    });
    await expect(row).toBeVisible();
    await page.clock.runFor(1100);
    await expect.poll(() => liveReads).toBe(2);
    // Several focus events during the same in-flight freshness check must not
    // create competing attention requests.
    await page.evaluate(() => {
      window.dispatchEvent(new Event("focus"));
      window.dispatchEvent(new Event("focus"));
      window.dispatchEvent(new Event("focus"));
    });
    await page.waitForTimeout(50);
    expect(liveReads).toBe(3);
    await expect(row).toBeVisible();
  } finally {
    pending.release();
  }
});

test("Home refresh defaults to five minutes for summary and attention", async ({
  page,
  request,
}) => {
  await page.clock.install({ time: new Date("2026-10-15T12:00:00Z") });
  const data = await fixtures(request);
  data.live.nextTransitionAt = null;
  let liveReads = 0;
  let fullReads = 0;
  await page.route("**/api/operator/home?*", async (route) => {
    fullReads += 1;
    await route.fulfill({ json: data.full });
  });
  await page.route("**/api/operator/home/attention?*", async (route) => {
    liveReads += 1;
    await route.fulfill({ json: data.live });
  });
  await page.goto(`/home?${period}`);
  await expect.poll(() => liveReads).toBe(1);
  await expect.poll(() => fullReads).toBe(1);
  await page.clock.runFor(60_100);
  expect(liveReads).toBe(1);
  expect(fullReads).toBe(1);
  await page.clock.fastForward(240_000);
  await expect.poll(() => liveReads).toBe(2);
  await expect.poll(() => fullReads).toBe(2);
});

test("Home refresh interval saves in Settings, survives reload and drives both read timers", async ({
  page,
  request,
}) => {
  await page.clock.install({ time: new Date("2026-10-15T12:00:00Z") });
  const data = await fixtures(request);
  data.live.nextTransitionAt = null;
  let liveReads = 0,
    fullReads = 0;
  await page.route("**/api/operator/home/attention?*", async (route) => {
    liveReads++;
    await route.fulfill({ json: data.live });
  });
  await page.route("**/api/operator/home?*", async (route) => {
    fullReads++;
    await route.fulfill({ json: data.full });
  });
  await page.goto("/settings");
  const setting = page.getByRole("combobox", { name: "Automatic refresh", exact: true });
  await expect(setting).toHaveAccessibleDescription(
    "This refresh interval saves automatically for this browser. Home refreshes at this interval while open. Needs action may update sooner when a deadline or follow-up becomes due.",
  );
  await expect(setting).toHaveValue("5");
  await setting.selectOption("1");
  await expect(
    page.getByText("Home refresh preference saved for this browser.", { exact: true }),
  ).toBeVisible();
  await page.reload();
  await expect(setting).toHaveValue("1");
  await page
    .getByRole("navigation", { name: "Primary navigation", exact: true })
    .getByRole("link", { name: "Home", exact: true })
    .click();
  await expect.poll(() => liveReads).toBe(1);
  await expect.poll(() => fullReads).toBe(1);
  await page.clock.fastForward(60_100);
  await expect.poll(() => liveReads).toBe(2);
  await expect.poll(() => fullReads).toBe(2);
  await page.getByRole("button", { name: "Refresh", exact: true }).click();
  await expect.poll(() => liveReads).toBe(3);
  await expect.poll(() => fullReads).toBe(3);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await setting.selectOption("15");
  const previousLive = liveReads,
    previousFull = fullReads;
  await page.goto(`/home?${period}`);
  await expect.poll(() => liveReads).toBe(previousLive + 1);
  await expect.poll(() => fullReads).toBe(previousFull + 1);
  await expect(page.getByRole("button", { name: "Refresh", exact: true })).toBeEnabled();
  const liveBefore = liveReads,
    fullBefore = fullReads;
  await page.clock.fastForward(300_100);
  expect(liveReads).toBe(liveBefore);
  expect(fullReads).toBe(fullBefore);
  await page.clock.fastForward(600_000);
  await expect.poll(() => liveReads).toBe(liveBefore + 1);
  await expect.poll(() => fullReads).toBe(fullBefore + 1);
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await page.getByRole("button", { name: "Restore defaults", exact: true }).click();
  await expect(setting).toHaveValue("5");
  await page.reload();
  await expect(setting).toHaveValue("5");
});

test("invalid stored Home refresh intervals fall back to five minutes", async ({ page }) => {
  await page.addInitScript(() => localStorage.setItem("epm.home-refresh-minutes", "-10"));
  await page.goto("/settings");
  await expect(page.getByRole("combobox", { name: "Automatic refresh", exact: true })).toHaveValue(
    "5",
  );
});

test("Home stacks cleanly on mobile, balances two columns on tablet without clipping, and directories use FilterBarSheet on mobile", async ({
  page,
  request,
}) => {
  // Create a property with a very long display name to prove 320px/390px select width never overflows.
  const longPropResp = await request.post("/api/properties", {
    headers: { Origin: "http://127.0.0.1:18744" },
    data: {
      displayName: "Grandview Metropolitan Mixed-Use Residential & Commercial Plaza Building",
      addressLine1: "4500 North Industrial Parkway Suite 200",
      city: "Portland",
      region: "OR",
      postalCode: "97201",
      countryCode: "US",
      propertyType: "single_family_home",
      ownerships: [{ ownerKind: "local_operator" }],
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(longPropResp.ok(), await longPropResp.text()).toBe(true);
  const longProp = (await longPropResp.json()) as { id: string };

  // Tablet (768x1024): Home work queue spans full width, side sections sit side-by-side in 2 columns without clipping.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "Your day, in view", exact: true })).toBeVisible();
  const homeWorkMaxHeight = await page
    .locator(".home-work")
    .evaluate((el) => getComputedStyle(el).maxHeight);
  expect(homeWorkMaxHeight).toBe("none");
  const sideBoxes = await page
    .locator(".home-side > .home-section")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(sideBoxes).toHaveLength(2);
  expect(Math.abs(sideBoxes[0].top - sideBoxes[1].top)).toBeLessThanOrEqual(4);
  expect(sideBoxes[1].left).toBeGreaterThan(sideBoxes[0].left + 100);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // Desktop (1440x900): Directory filter controls remain inline siblings (not stacked in a block wrapper).
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/properties");
  await expect(page.locator(".read-filters select").first()).toBeVisible();
  const propSelectBoxes = await page
    .locator(".read-filters select")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(propSelectBoxes.length).toBeGreaterThanOrEqual(3);
  expect(Math.abs(propSelectBoxes[0].top - propSelectBoxes[1].top)).toBeLessThanOrEqual(8);

  await page.goto("/providers");
  const providerFormWidth = (await page.locator(".provider-directory-filters").boundingBox())!
    .width;
  const moreFiltersWidth = (await page.locator(".provider-more-filters").boundingBox())!.width;
  expect(moreFiltersWidth).toBeGreaterThan(providerFormWidth * 0.8);

  // Mobile (320x568): Long property name causes 0px overflow on /properties and Property .page-tabs meet >= 44px height.
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/properties");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.goto(`/properties/${longProp.id}/overview`);
  const tabHeight = (await page.locator(".page-tabs a").first().boundingBox())!.height;
  expect(tabHeight).toBeGreaterThanOrEqual(44);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // Mobile (390x844): FilterBarSheet applies secondary filters, renders removable chips, and restores focus on Clear.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/tenants");
  // Typing 1 invalid char in Search tenants must not trap the user inside the Filters sheet.
  await page.getByLabel("Search tenants").fill("a");
  const tenantTrigger = page.getByRole("button", { name: "Filters", exact: true });
  await tenantTrigger.click();
  const tenantDialog = page.getByRole("dialog", { name: "Filters" });
  await tenantDialog.getByLabel("Include archived tenants").check();
  await tenantDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(tenantDialog).toHaveCount(0);
  await expect(tenantTrigger).toBeFocused();
  await page.getByLabel("Search tenants").fill("");

  await page.goto("/tenants?archived=true");
  await expect(page.getByRole("button", { name: "Filters (1)", exact: true })).toBeVisible();
  const archivedChip = page.getByRole("button", {
    name: "Remove Include archived tenants filter",
    exact: true,
  });
  await expect(archivedChip).toBeVisible();
  await page.getByRole("button", { name: "Filters (1)", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Filters" })
    .getByRole("button", { name: "Clear filters", exact: true })
    .click();
  await expect(page).toHaveURL(/\/tenants$/);
  await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeFocused();

  await page.goto("/providers");
  const providerTrigger = page.getByRole("button", { name: "Filters", exact: true });
  await providerTrigger.click();
  const providerDialog = page.getByRole("dialog", { name: "Filters" });
  await providerDialog.getByLabel("Preference").selectOption("preferred");
  await providerDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(page).toHaveURL(/selectionStatus=preferred/);
  await expect(
    page.getByRole("button", { name: "Remove Preference: Preferred filter", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Filters (1)", exact: true }).click();
  await page
    .getByRole("dialog", { name: "Filters" })
    .getByRole("button", { name: "Clear filters", exact: true })
    .click();
  await expect(page).toHaveURL(/\/providers$/);
  await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeFocused();
});

test("UI-MOBILE-002 Slice 1: mobile Home bounds preview to 6 items, adds quick-jump strip, deduplicates Urgent & Tasks, and uses 3-column Rent KPIs", async ({
  page,
  request,
}) => {
  const seedTask = await createTask(request, `Slice1 mobile home seed ${crypto.randomUUID()}`);
  const data = await fixtures(request);
  if (data.live.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  const baseItem = data.live.needsAction.items.find((entry) => entry.source.id === seedTask.id);
  if (!baseItem) throw new Error("Seed task missing from live fixture");

  const capture = data.live.needsAction.capture;
  const urgentSource = {
    kind: "maintenance_issue" as const,
    id: "00000000-0000-4000-8000-000000000101",
  };
  const urgentItem: Schema["HomeItem"] = {
    ...structuredClone(baseItem),
    key: "urgent-heat-1",
    collection: "needs_action",
    title: "Urgent loss of heating",
    propertyId: "00000000-0000-4000-8000-000000000001",
    propertyName: "Spruce House",
    spaceName: "Whole Home",
    propertyArchived: false,
    source: urgentSource,
    reasons: [{ code: "urgent", priority: "urgent", on: null, source: urgentSource }],
    childCount: 0,
    children: [],
  };
  const rentSource = {
    kind: "rent_expectation" as const,
    id: "00000000-0000-4000-8000-000000000102",
  };
  const rentItem: Schema["HomeItem"] = {
    ...structuredClone(baseItem),
    key: "rent-overdue-1",
    collection: "needs_action",
    title: "Rent 2026-11-01 – 2026-11-30",
    propertyId: "00000000-0000-4000-8000-000000000001",
    propertyName: "Spruce House",
    spaceName: "Whole Home",
    propertyArchived: false,
    source: rentSource,
    reasons: [{ code: "overdue", priority: "overdue", on: "2026-11-01", source: rentSource }],
    outstandingMinor: 220000,
    lateFees: {
      remainingMinor: 2500,
      matchingTotal: 1,
      preview: [
        {
          id: "00000000-0000-4000-8000-000000000103",
          assessedOn: "2026-11-10",
        },
      ],
    },
    childCount: 0,
    children: [],
  };
  const fillerItems: Schema["HomeItem"][] = Array.from({ length: 10 }, (_, idx) => {
    const taskSource = {
      kind: "task" as const,
      id: `00000000-0000-4000-8000-0000000002${String(idx).padStart(2, "0")}`,
    };
    return {
      ...structuredClone(baseItem),
      key: `filler-task-${idx + 1}`,
      collection: "needs_action",
      title: `Inspection item ${idx + 1}`,
      propertyId: "00000000-0000-4000-8000-000000000001",
      propertyName: "Spruce House",
      spaceName: "Whole Home",
      propertyArchived: false,
      source: taskSource,
      reasons: [{ code: "due_today", priority: "today", on: "2026-12-26", source: taskSource }],
      childCount: 0,
      children: [],
    };
  });

  const mockLive = structuredClone(data.live);
  if (mockLive.needsAction.status !== "available") throw new Error("Live fixture unavailable");
  mockLive.needsAction.items = [urgentItem, rentItem, ...fillerItems];
  mockLive.needsAction.matchingTotal = 14;
  mockLive.needsAction.nextCursor = "cursor-page-2";
  mockLive.needsAction.capture = capture;
  mockLive.priorityTotals = { urgent: 1, overdue: 1, today: 12, review: 0 };

  const page2Items: Schema["HomeItem"][] = [11, 12].map((num) => {
    const taskSource = {
      kind: "task" as const,
      id: `00000000-0000-4000-8000-0000000003${String(num).padStart(2, "0")}`,
    };
    return {
      ...structuredClone(baseItem),
      key: `page2-task-${num}`,
      collection: "needs_action",
      title: `Page 2 inspection item ${num}`,
      propertyId: "00000000-0000-4000-8000-000000000001",
      propertyName: "Spruce House",
      spaceName: "Whole Home",
      propertyArchived: false,
      source: taskSource,
      reasons: [{ code: "due_today", priority: "today", on: "2026-12-26", source: taskSource }],
      childCount: 0,
      children: [],
    };
  });

  let mobileWorkQueueItemFetches = 0;
  await page.route("**/api/operator/home/items*", async (route) => {
    const url = new URL(route.request().url());
    const col = url.searchParams.get("collection");
    const cursor = url.searchParams.get("cursor");
    const isContinuation = Boolean(cursor) || url.searchParams.get("reportStale") === "true";
    if (isContinuation && (col === "needs_action" || col === "waiting" || col === "upcoming")) {
      if ((page.viewportSize()?.width ?? 1280) < 768) {
        mobileWorkQueueItemFetches += 1;
      }
      if (col === "needs_action") {
        await route.fulfill({
          json: {
            workspaceId: mockLive.workspaceId,
            runtimeEpoch: mockLive.runtimeEpoch,
            scope: mockLive.scope,
            result: {
              ...mockLive.needsAction,
              items: cursor === "cursor-page-2" ? page2Items : [page2Items[1]],
              nextCursor: cursor === "cursor-page-2" ? "cursor-page-3" : null,
            },
          },
        });
        return;
      }
    }
    await route.continue();
  });
  await page.route("**/api/operator/home/attention*", (route) => route.fulfill({ json: mockLive }));

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/home?${period}`, { waitUntil: "networkidle" });

  // 1. Bounded 6-item preview + prominent View all CTA + zero eager /api/operator/home/items prefetch on mobile.
  const actionRegion = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(actionRegion.locator(".home-item-list > li")).toHaveCount(6);
  const viewAllCta = actionRegion.getByRole("link", { name: "View all Needs action (14 items)" });
  await expect(viewAllCta).toHaveCount(1);
  await expect(viewAllCta).toHaveClass(/home-view-all-cta/);
  expect(mobileWorkQueueItemFetches).toBe(0);

  // 2. Quick-jump strip is visible on mobile with >= 44px height links and clean anchor scroll.
  const jumpStrip = page.getByRole("navigation", { name: "Jump to Home section", exact: true });
  await expect(jumpStrip).toBeVisible();
  await expect(jumpStrip.getByRole("link")).toHaveText([
    "Work queue",
    "Money",
    "Calendar",
    "Review",
    "Inventory",
  ]);
  expect((await jumpStrip.getByRole("link").first().boundingBox())!.height).toBeGreaterThanOrEqual(
    44,
  );

  // 3. Duplicate Tasks shortcut inside queue header hidden on mobile; Conversations left-aligned.
  const queueLinks = page.locator(".home-queue-links");
  await expect(queueLinks.getByRole("link", { name: "Tasks", exact: true })).toBeHidden();
  const convBox = (await queueLinks
    .getByRole("link", { name: "Conversations", exact: true })
    .boundingBox())!;
  expect(convBox.x).toBeLessThan(80);

  // 4. Urgent card renders exactly ONE Urgent indicator (no duplicate badge).
  const urgentCard = actionRegion.locator(".home-item-card", { hasText: "Urgent loss of heating" });
  await expect(urgentCard.getByText("Urgent", { exact: true })).toHaveCount(1);

  // 5. Rent card renders 3 KPI columns on one horizontal row at 390px.
  const rentCard = actionRegion.locator(".home-rent-balances").first();
  const kpiBoxes = await rentCard
    .locator("dl > div")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(kpiBoxes).toHaveLength(3);
  expect(Math.abs(kpiBoxes[0].top - kpiBoxes[1].top)).toBeLessThanOrEqual(2);
  expect(Math.abs(kpiBoxes[1].top - kpiBoxes[2].top)).toBeLessThanOrEqual(2);

  // 6. Quick-jump Money anchor scrolls Money snapshot cleanly below .mobile-top-bar (SC 2.4.11).
  await jumpStrip.getByRole("link", { name: "Money", exact: true }).click();
  await expect(page).toHaveURL(/#home-section-money$/);
  const topBarBox = (await page.locator(".mobile-top-bar").boundingBox())!;
  const moneyHeadingBox = (await page
    .getByRole("region", { name: "Money snapshot", exact: true })
    .getByRole("heading", { name: "Money snapshot", exact: true })
    .boundingBox())!;
  expect(moneyHeadingBox.y).toBeGreaterThanOrEqual(topBarBox.y + topBarBox.height - 1);

  // 7. WCAG 2.2 AA contrast in both Light and Dark themes (including .home-urgent-callout).
  for (const theme of ["light", "dark"] as const) {
    await page.evaluate(async (value) => {
      document.documentElement.dataset.theme = value;
      await new Promise<void>((resolve) => requestAnimationFrame(() => resolve()));
      await Promise.allSettled(
        document
          .getAnimations()
          .filter((animation) => animation instanceof CSSTransition)
          .map((transition) => transition.finished),
      );
    }, theme);
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(
          document.querySelector('section[aria-label="Home"]') ?? document.body,
          {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
          },
        )
      ).violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })),
    );
    expect(violations, `Home WCAG 2.2 AA (${theme})`).toEqual([]);
  }

  // 8. 200% root font-size zoom reflow + zero overflow at 390x844 and 320x568.
  try {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "200%";
    });
    for (const vp of [
      { width: 390, height: 844 },
      { width: 320, height: 568 },
    ]) {
      await page.setViewportSize(vp);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
        `Home 200% zoom overflow @ ${vp.width}x${vp.height}`,
      ).toBe(true);
    }
  } finally {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "";
    });
  }

  // 9. Rotation continuity (390x844 <-> 768x1024 <-> 1024x768): portrait tablet shows uncapped items, restores Tasks,
  //    keeps quick-jump strip visible (< 50rem container) while wide landscape hides it (>= 50rem), preserves open filters,
  //    and rotating back from tablet page > 1 to mobile cleanly shows top 6 items (never 0).
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: /^Filters/ }).click();
  await expect(page.locator("#home-filters")).toBeVisible();

  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(page.locator(".shell.shell--tablet")).toBeVisible();
  await expect(jumpStrip).toBeVisible();
  await expect(queueLinks.getByRole("link", { name: "Tasks", exact: true })).toBeVisible();
  await expect(page.locator("#home-filters")).toBeVisible();
  await expect(actionRegion.locator(".home-item-list > li")).toHaveCount(12);
  const moreItemsBtn = actionRegion.getByRole("button", { name: "More items", exact: true });
  await expect(moreItemsBtn).toBeVisible();
  await moreItemsBtn.scrollIntoViewIfNeeded();
  await expect(actionRegion.locator(".home-item-list > li")).toHaveCount(14);
  await moreItemsBtn.click();
  await expect(
    actionRegion.getByRole("button", { name: "Previous items", exact: true }),
  ).toBeVisible();

  // Wide landscape tablet (1024x768 with collapsed rail, >= 50rem container) hides quick-jump strip.
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(jumpStrip).toBeHidden();
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(jumpStrip).toBeVisible();

  // Rotate from tablet page 2 back to mobile: must show 6 preview items, never 0!
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".shell.shell--mobile")).toBeVisible();
  await expect(page.locator("#home-filters")).toBeVisible();
  await expect(actionRegion.locator(".home-item-list > li")).toHaveCount(6);
  await expect(actionRegion).not.toContainText("Showing 0 of");
  expect(mobileWorkQueueItemFetches).toBe(0);

  // 10. Boundary counts on mobile (0 items and 4 items <= 6): no .home-view-all-cta truncation.
  await page.unroute("**/api/operator/home/attention*");
  for (const count of [0, 4] as const) {
    const boundaryLive = structuredClone(mockLive);
    if (boundaryLive.needsAction.status !== "available")
      throw new Error("Live fixture unavailable");
    boundaryLive.needsAction.items = fillerItems.slice(0, count);
    boundaryLive.needsAction.matchingTotal = count;
    boundaryLive.needsAction.nextCursor = null;
    boundaryLive.priorityTotals = { urgent: 0, overdue: 0, today: count, review: 0 };
    await page.route("**/api/operator/home/attention*", (route) =>
      route.fulfill({ json: boundaryLive }),
    );
    await page.goto(`/home?${period}`, { waitUntil: "networkidle" });
    await expect(actionRegion.locator(".home-item-list > li")).toHaveCount(count);
    await expect(actionRegion.locator(".home-view-all-cta")).toHaveCount(0);
    await page.unroute("**/api/operator/home/attention*");
  }
});
