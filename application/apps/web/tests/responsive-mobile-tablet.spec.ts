import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";

declare global {
  interface Window {
    axe: typeof axe;
  }
}

type Schemas = components["schemas"];
const ORIGIN = "http://127.0.0.1:18744";

test.use({ extraHTTPHeaders: { Origin: ORIGIN } });

async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), `POST ${path} failed: ${await response.text()}`).toBe(true);
  return (await response.json()) as T;
}

async function seedPortfolioData(request: APIRequestContext, tag: string) {
  await post(request, "/__test__/lease-clock", { days: 0 });
  const suffix = `${tag}-${crypto.randomUUID().slice(0, 8)}`;
  const property = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Responsive Home ${suffix}`,
    addressLine1: "42 Harbor Way",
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
          displayName: `Responsive Owner ${suffix}`,
        },
      },
    ],
  });
  const today = property.effectiveLocalDate;
  const start = `${today.slice(0, 7)}-01`;
  const through = new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) + 1, 0))
    .toISOString()
    .slice(0, 10);

  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    partyKind: "individual",
    displayName: `Responsive Tenant ${suffix}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "4242" }],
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
      baseRentMinor: 150_000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 150_000,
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

  await post<Schemas["SynchronizeResponse"]>(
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

  const issue = await post<{ id: string; revision: number }>(request, "/api/maintenance-issues", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: property.id,
    spaceId: property.spaces[0].id,
    summary: `Responsive Valve ${suffix}`,
    description: "Responsive device-matrix verification issue.",
    category: "plumbing",
    priority: "normal",
    reportedAtUtc: new Date(Date.now() - 60_000).toISOString(),
    reporter: { role: "manager", subjectKind: "local_operator" },
  });

  const task = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
    title: `Responsive Task ${suffix}`,
    priority: "normal",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });

  await post(request, `/api/tasks/${task.id}/waiting`, {
    expectedRevision: task.revision,
    idempotencyKey: crypto.randomUUID(),
    waitingForKind: "organization",
    waitingForLabel: "Supplier reply",
  });

  const categoriesResponse = await request.get("/api/expense-categories");
  expect(categoriesResponse.ok()).toBe(true);
  const categories = (await categoriesResponse.json()) as Array<{ id: string }>;
  expect(categories.length).toBeGreaterThan(0);

  const expense = await post<{ id: string; expenseRevision: number }>(request, "/api/expenses", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: property.id,
    spaceId: property.spaces[0].id,
    categoryId: categories[0].id,
    payeeName: `Responsive Hardware ${suffix}`,
    paidByKind: "local_operator",
    paidOn: today,
    amount: "45.00",
    currencyCode: "USD",
    description: `Responsive supply ${suffix}`,
  });

  return {
    property,
    ownerId: property.ownerships[0].partyId!,
    tenant,
    lease,
    issue,
    task,
    expense,
    today,
  };
}

function expectedShellClass(width: number): string {
  if (width < 768) return "shell--mobile";
  if (width < 1200) return "shell--tablet";
  return "shell--desktop";
}

async function setViewportAndWaitForShell(page: Page, width: number, height: number) {
  await page.setViewportSize({ width, height });
  await expect(page.locator(`.shell.${expectedShellClass(width)}`)).toBeVisible();
}

async function assertNoHorizontalOverflow(page: Page, contextLabel: string) {
  const metrics = await page.evaluate(() => ({
    scrollWidth: document.documentElement.scrollWidth,
    innerWidth: window.innerWidth,
  }));
  expect(
    metrics.scrollWidth,
    `Horizontal overflow on ${contextLabel}: scrollWidth=${metrics.scrollWidth} > innerWidth=${metrics.innerWidth}`,
  ).toBeLessThanOrEqual(metrics.innerWidth);
}

async function runWcag22Audit(page: Page, contextLabel: string) {
  await page.evaluate(axe.source);
  const violations = await page.evaluate(async () =>
    (
      await window.axe.run(document, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
      })
    ).violations.map((v) => ({
      id: v.id,
      impact: v.impact,
      nodes: v.nodes.map((n) => n.target),
    })),
  );
  expect(violations, `WCAG 2.2 AA violations on ${contextLabel}`).toEqual([]);
}

async function assertFocusNotObscured(page: Page, contextLabel: string) {
  const result = await page.evaluate(() => {
    const active = document.activeElement as HTMLElement | null;
    if (!active || active === document.body) {
      return { ok: true, reason: "body" };
    }
    const rect = active.getBoundingClientRect();
    if (rect.width === 0 || rect.height === 0) {
      return { ok: true, reason: "zero-sized" };
    }
    if (active.id === "workspace-content") {
      // Route focus landmark spans the full page height; SC 2.4.11 requires its top and heading
      // not to be obscured by sticky top chrome.
      const topBar = document.querySelector<HTMLElement>(".mobile-top-bar");
      if (topBar) {
        const style = getComputedStyle(topBar);
        if (style.display !== "none" && style.visibility !== "hidden") {
          const tb = topBar.getBoundingClientRect();
          const heading = active.querySelector<HTMLElement>("h1, h2");
          const targetRect = heading ? heading.getBoundingClientRect() : rect;
          if (targetRect.top < tb.bottom - 1) {
            return {
              ok: false,
              reason: `#workspace-content heading obscured by .mobile-top-bar: top=${Math.round(targetRect.top)} < topBar.bottom=${Math.round(tb.bottom)}`,
            };
          }
        }
      }
      return { ok: true, reason: "workspace-content-clear" };
    }
    const chromeSelectors = [
      ".mobile-top-bar",
      ".mobile-bottom-bar",
      '.inspection-walkthrough-bar:not([data-sticky-static="true"])',
      '.ui-sticky-action-bar:not([data-sticky-static="true"])',
    ];
    for (const selector of chromeSelectors) {
      const chrome = document.querySelector<HTMLElement>(selector);
      if (!chrome || chrome.contains(active)) continue;
      const style = getComputedStyle(chrome);
      if (
        style.display === "none" ||
        style.visibility === "hidden" ||
        (style.position !== "fixed" && style.position !== "sticky")
      ) {
        continue;
      }
      const c = chrome.getBoundingClientRect();
      if (c.width === 0 || c.height === 0) continue;
      // Only compare intersections when the active element is inside the viewport vertically.
      const overlapY = Math.min(rect.bottom, c.bottom) - Math.max(rect.top, c.top);
      const overlapX = Math.min(rect.right, c.right) - Math.max(rect.left, c.left);
      if (overlapX > 1 && overlapY > 1) {
        // Check actual stacking order at the overlap midpoint: if the focused element
        // (e.g., Skip to content) paints ON TOP of chrome, it is NOT obscured!
        const midX = (Math.max(rect.left, c.left) + Math.min(rect.right, c.right)) / 2;
        const midY = (Math.max(rect.top, c.top) + Math.min(rect.bottom, c.bottom)) / 2;
        const stack = document.elementsFromPoint(midX, midY);
        const activeIdx = stack.findIndex((el) => el === active || active.contains(el));
        const chromeIdx = stack.findIndex((el) => el === chrome || chrome.contains(el));
        if (activeIdx !== -1 && (chromeIdx === -1 || activeIdx < chromeIdx)) {
          continue;
        }
        return {
          ok: false,
          reason: `${active.tagName.toLowerCase()}${active.id ? `#${active.id}` : ""} (${active.textContent?.trim().slice(0, 40) ?? ""}) overlaps ${selector}: active=[${Math.round(rect.top)},${Math.round(rect.bottom)}] vs chrome=[${Math.round(c.top)},${Math.round(c.bottom)}]`,
        };
      }
    }
    return { ok: true, reason: "clear" };
  });
  expect(result.ok, `SC 2.4.11 focus obscured on ${contextLabel}: ${result.reason}`).toBe(true);
}

test("zero horizontal overflow and single visible brand across the full device matrix", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000);
  const f = await seedPortfolioData(request, "matrix");
  const routes = [
    { name: "Home", path: "/home" },
    { name: "Properties", path: "/properties" },
    { name: "Property Detail", path: `/properties/${f.property.id}/overview` },
    { name: "Owners", path: "/owners" },
    { name: "Tenants", path: "/tenants" },
    { name: "Leasing", path: "/leasing" },
    { name: "Money Rent", path: "/money?tab=rent" },
    { name: "Money Late Fees", path: "/money?tab=late_fees" },
    { name: "Money Expenses", path: "/money?tab=expenses" },
    { name: "Money Deposits", path: "/money?tab=deposits" },
    { name: "Money Checks", path: "/money?tab=checks" },
    { name: "Money Owner Reports", path: "/money?tab=reports" },
    { name: "Money Reporting", path: "/money?tab=reporting" },
    { name: "Money Outstanding", path: "/money?tab=reporting&report=outstanding" },
    { name: "Maintenance", path: "/maintenance" },
    { name: "Providers", path: "/providers" },
    { name: "Tasks", path: "/tasks" },
    { name: "Settings", path: "/settings" },
  ];
  const viewports = [
    { width: 320, height: 568 },
    { width: 360, height: 800 },
    { width: 390, height: 844 },
    { width: 768, height: 1024 },
    { width: 1024, height: 768 },
    { width: 1440, height: 900 },
  ];

  for (const route of routes) {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto(route.path, { waitUntil: "networkidle" });
    await expect(page.locator("#workspace-content")).toBeVisible();
    for (const vp of viewports) {
      await setViewportAndWaitForShell(page, vp.width, vp.height);
      await assertNoHorizontalOverflow(page, `${route.name} @ ${vp.width}x${vp.height}`);
      await expect(
        page.locator("img.workspace-brand:visible"),
        `Visible brand count on ${route.name} @ ${vp.width}x${vp.height}`,
      ).toHaveCount(1);
    }
  }
});

test("WCAG 2.2 AA, SC 2.4.11 focus-not-obscured, and 200% zoom across themes and viewports", async ({
  page,
  request,
}) => {
  test.setTimeout(120_000);
  const f = await seedPortfolioData(request, "wcag");
  const viewports = [
    { width: 320, height: 568 },
    { width: 390, height: 844 },
    { width: 768, height: 1024 },
    { width: 1440, height: 900 },
  ];
  const pagesToAudit = [
    { name: "Home", path: "/home" },
    { name: "Property Detail", path: `/properties/${f.property.id}/overview` },
    { name: "Money Rent", path: "/money?tab=rent" },
    { name: "Task Create Form", path: "/tasks?workflow=task.create" },
  ];

  await page.emulateMedia({ reducedMotion: "reduce" });
  for (const theme of ["light", "dark"] as const) {
    await page.goto("/settings/navigation", { waitUntil: "networkidle" });
    await page
      .getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true })
      .check();
    await expect(page.locator("html")).toHaveAttribute("data-theme", theme);

    for (const entry of pagesToAudit) {
      await page.goto(entry.path, { waitUntil: "networkidle" });
      for (const vp of viewports) {
        await setViewportAndWaitForShell(page, vp.width, vp.height);
        await runWcag22Audit(page, `${entry.name} (${theme}) @ ${vp.width}x${vp.height}`);
      }
    }
  }

  // Verify SC 2.4.11 (Focus Not Obscured) on mobile route navigation and Tab traversal.
  await setViewportAndWaitForShell(page, 390, 844);
  await page.goto("/home", { waitUntil: "networkidle" });
  await page
    .getByRole("navigation", { name: "Primary navigation" })
    .getByRole("link", { name: "Money", exact: true })
    .click();
  await expect(page.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
  await expect(page.locator("#workspace-content")).toBeFocused();
  await assertFocusNotObscured(page, "Money route focus @ 390x844");

  for (let step = 0; step < 12; step++) {
    await page.keyboard.press("Tab");
    await assertFocusNotObscured(page, `Money Tab #${step + 1} @ 390x844`);
  }

  // Verify SC 2.4.11 on a full-page form with <StickyActionBar> + 200% text zoom at 390px & 320px.
  for (const vp of [
    { width: 390, height: 844 },
    { width: 320, height: 568 },
  ]) {
    await page.setViewportSize({ width: vp.width, height: vp.height });
    await page.goto("/tasks?workflow=task.create", { waitUntil: "networkidle" });
    await expect(page.locator(`.shell.${expectedShellClass(vp.width)}`)).toBeVisible();
    await expect(page.locator("#workspace-content")).toBeFocused();
    for (let step = 0; step < 10; step++) {
      await page.keyboard.press("Tab");
      await assertFocusNotObscured(
        page,
        `Task Create Form Tab #${step + 1} @ ${vp.width}x${vp.height}`,
      );
    }
    try {
      await page.evaluate(() => {
        document.documentElement.style.fontSize = "200%";
      });
      await assertNoHorizontalOverflow(
        page,
        `Task Create Form 200% zoom @ ${vp.width}x${vp.height}`,
      );
      await runWcag22Audit(page, `Task Create Form 200% zoom @ ${vp.width}x${vp.height}`);
      await page.locator("#workspace-content").focus();
      for (let step = 0; step < 6; step++) {
        await page.keyboard.press("Tab");
        await assertFocusNotObscured(
          page,
          `Task Create Form 200% zoom Tab #${step + 1} @ ${vp.width}x${vp.height}`,
        );
      }
    } finally {
      await page.evaluate(() => {
        document.documentElement.style.fontSize = "";
      });
    }
  }
});

test("touch target sizing (SC 2.5.8 >= 44x44px) on coarse pointers at 390x844 and 768x1024", async ({
  browser,
  request,
}) => {
  const f = await seedPortfolioData(request, "touch");

  for (const vp of [
    { width: 390, height: 844, isMobile: true },
    { width: 768, height: 1024, isMobile: false },
  ]) {
    const context = await browser.newContext({
      viewport: { width: vp.width, height: vp.height },
      hasTouch: true,
      extraHTTPHeaders: { Origin: ORIGIN },
    });
    const page = await context.newPage();
    try {
      await page.goto("/properties", { waitUntil: "networkidle" });
      await expect(page.locator(`.shell.${expectedShellClass(vp.width)}`)).toBeVisible();
      expect(await page.evaluate(() => window.matchMedia("(pointer: coarse)").matches)).toBe(true);

      const assertMinTarget = async (
        locator: ReturnType<Page["locator"]>,
        label: string,
        minPx = 44,
      ) => {
        const count = await locator.count();
        expect(count, `Expected at least one element for ${label}`).toBeGreaterThan(0);
        for (let i = 0; i < Math.min(count, 6); i++) {
          const el = locator.nth(i);
          if (!(await el.isVisible())) continue;
          const box = await el.boundingBox();
          expect(box, `Missing bounding box for ${label}[${i}]`).not.toBeNull();
          expect(
            box!.width,
            `${label}[${i}] width ${box!.width}px < ${minPx}px @ ${vp.width}x${vp.height}`,
          ).toBeGreaterThanOrEqual(minPx - 0.5);
          expect(
            box!.height,
            `${label}[${i}] height ${box!.height}px < ${minPx}px @ ${vp.width}x${vp.height}`,
          ).toBeGreaterThanOrEqual(minPx - 0.5);
        }
      };

      if (vp.isMobile) {
        await assertMinTarget(
          page.locator(".mobile-bottom-bar a, .mobile-bottom-bar button"),
          "mobile bottom nav",
        );
        await assertMinTarget(
          page.locator(".mobile-top-bar-actions a, .mobile-top-bar-actions button"),
          "mobile top bar icons",
        );
        await assertMinTarget(page.locator(".ui-filter-trigger"), "Properties filter trigger");
      }

      // Primary action button on Properties
      await assertMinTarget(
        page.getByRole("button", { name: "Create property", exact: true }),
        "Create property button",
      );

      // Property Detail .page-tabs
      await page.goto(`/properties/${f.property.id}/overview`, { waitUntil: "networkidle" });
      await assertMinTarget(page.locator(".page-tabs a"), "Property Detail .page-tabs");

      // Money .money-subtabs
      await page.goto("/money?tab=rent", { waitUntil: "networkidle" });
      await assertMinTarget(page.locator(".money-subtabs a"), "Money .money-subtabs");

      // Tasks Waiting/Follow-ups D35 disclosure summary bars (.ui-summary)
      await page.goto("/tasks?followUps=true", { waitUntil: "networkidle" });
      await assertMinTarget(page.locator(".ui-summary").first(), "Tasks D35 summary bar");

      // Settings radio wrapping <label> hit areas
      await page.goto("/settings/navigation", { waitUntil: "networkidle" });
      await assertMinTarget(
        page
          .locator("label")
          .filter({ has: page.locator('input[type="radio"], input[type="checkbox"]') }),
        "Settings radio/checkbox labels",
      );
    } finally {
      await context.close();
    }
  }
});

test("navigation preferences, single context-aware back link with draft guard, and tablet rail persistence", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "nav");

  // 1. Mobile default bottom bar order: Home, Properties, Money, Maintenance, More
  await page.goto("/home", { waitUntil: "networkidle" });
  await setViewportAndWaitForShell(page, 390, 844);
  const bottomNav = page.locator(".mobile-bottom-bar");
  await expect(bottomNav.locator("a, button")).toHaveText([
    "Home",
    "Properties",
    "Money",
    "Maintenance",
    "More",
  ]);

  // 2. Reordering in Settings updates Slots 2-4 immediately; hidden destinations stay reachable in More.
  await page.goto("/settings/navigation", { waitUntil: "networkidle" });
  try {
    // Move Leasing above Properties/Owners/Tenants so it enters Slots 2-4, and hide Owners.
    const ownersRow = page.locator("li").filter({ hasText: "Owners" }).first();
    await ownersRow.getByRole("checkbox").uncheck();
    const leasingRow = page.locator("li").filter({ hasText: "Leasing" }).first();
    for (let i = 0; i < 3; i++) {
      const moveUp = leasingRow.getByRole("button", { name: /Move .* up/i });
      if (await moveUp.isEnabled()) await moveUp.click();
    }
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();

    const updatedLabels = await bottomNav.locator("a, button").allTextContents();
    expect(updatedLabels[0]).toBe("Home");
    expect(updatedLabels[4]).toBe("More");
    expect(updatedLabels.slice(1, 4)).toContain("Leasing");

    await bottomNav.getByRole("button", { name: "More", exact: true }).click();
    const moreDialog = page.getByRole("dialog", { name: "More" });
    await moreDialog.getByText("Hidden destinations", { exact: true }).click();
    await expect(moreDialog.getByRole("link", { name: "Owners", exact: true })).toBeVisible();
    await page.keyboard.press("Escape");
  } finally {
    await page.goto("/settings/navigation", { waitUntil: "networkidle" });
    await page.getByRole("button", { name: "Restore defaults", exact: true }).click();
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();
  }

  // 3. Single context-aware ← Back to … link preserves filtered directory return & guards dirty form.
  await page.goto(`/properties?q=${encodeURIComponent(f.property.displayName)}`, {
    waitUntil: "networkidle",
  });
  await page.getByRole("link", { name: f.property.displayName }).first().click();
  await expect(page).toHaveURL(new RegExp(`/properties/${f.property.id}/overview`));
  const backLinks = page.locator("a").filter({ hasText: /^← Back to / });
  await expect(backLinks).toHaveCount(1);
  await expect(backLinks.first()).toContainText("← Back to Properties");
  await backLinks.first().click();
  await expect(page).toHaveURL(new RegExp(`q=${encodeURIComponent(f.property.displayName)}`));

  // Dirty form guard on ← Back to … (in-app Unfinished form navigation guard)
  await page.goto("/tasks?workflow=task.create", { waitUntil: "networkidle" });
  const formBackLinks = page.locator("a").filter({ hasText: /^← Back to / });
  await expect(formBackLinks).toHaveCount(1);
  await page.getByLabel("Title", { exact: true }).fill("Unsaved guard verification");
  await formBackLinks.first().click();
  const guardRegion = page.getByRole("region", { name: "Unfinished form" });
  await expect(guardRegion).toBeVisible();
  await guardRegion.getByRole("button", { name: "Keep editing", exact: true }).click();
  await expect(guardRegion).toHaveCount(0);
  await expect(page).toHaveURL(/workflow=task\.create/);
  await expect(page.getByLabel("Title", { exact: true })).toHaveValue("Unsaved guard verification");

  // 4. Tablet rail persistence: 64px collapsed by default, 220px overlay at 768x1024, 220px docked at 1024x768.
  await page.goto("/properties", { waitUntil: "networkidle" });
  await page.evaluate(() => localStorage.removeItem("epm.tablet.rail.expanded"));
  await page.reload({ waitUntil: "networkidle" });
  await setViewportAndWaitForShell(page, 768, 1024);

  const rail = page.locator(".tablet-rail");
  await expect(rail).toBeVisible();
  expect(Math.round((await rail.boundingBox())!.width)).toBe(64);
  await rail.getByRole("button", { name: "Expand navigation", exact: true }).click();
  await expect(rail).toHaveAttribute("data-expanded", "true");
  await expect(rail).toHaveAttribute("data-overlay", "true");
  expect(Math.round((await rail.boundingBox())!.width)).toBe(220);
  expect(await rail.evaluate((el) => getComputedStyle(el).position)).toBe("fixed");
  expect(await page.evaluate(() => localStorage.getItem("epm.tablet.rail.expanded"))).toBe("true");

  await page.reload({ waitUntil: "networkidle" });
  await expect(rail).toHaveAttribute("data-expanded", "true");
  expect(Math.round((await rail.boundingBox())!.width)).toBe(220);

  // Rotate to 1024x768 -> docked 220px rail (not overlay)
  await setViewportAndWaitForShell(page, 1024, 768);
  await expect(rail).toHaveAttribute("data-expanded", "true");
  await expect(rail).not.toHaveAttribute("data-overlay", "true");
  expect(Math.round((await rail.boundingBox())!.width)).toBe(220);
  expect(await rail.evaluate((el) => getComputedStyle(el).position)).not.toBe("fixed");

  // Collapse and clean up preference
  await rail.getByRole("button", { name: "Collapse navigation", exact: true }).click();
  await expect(rail).not.toHaveAttribute("data-expanded", "true");
  expect(Math.round((await rail.boundingBox())!.width)).toBe(64);
  expect(await page.evaluate(() => localStorage.getItem("epm.tablet.rail.expanded"))).toBe("false");
});

test("hosted chrome collapses routine banner on mobile and stacks urgent/maintenance/capacity/degraded banners cleanly", async ({
  page,
}) => {
  const feedbackFormUrl = "https://docs.google.com/forms/d/e/1FAIpQLScResponsiveFeedback/viewform";
  const inviteRequestUrl = "https://docs.google.com/forms/d/e/1FAIpQLScResponsiveInvite/viewform";

  await page.route("**/properties*", async (route) => {
    if (route.request().resourceType() !== "document") {
      await route.continue();
      return;
    }
    const response = await route.fetch();
    const html = (await response.text()).replace(/<meta\b[^>]*name="epm-deployment"[^>]*>/, "");
    await route.fulfill({
      response,
      body: html.replace(
        "<head>",
        '<head><meta name="epm-deployment" content="hosted_managed"><meta name="epm-administrator-contact" content="support@stedana.test">',
      ),
    });
  });

  await page.route("**/api/hosted/session", (route) =>
    route.fulfill({
      json: {
        identity: "hosted-responsive-operator",
        sessionId: "hosted-responsive-session",
        expiresAt: Date.now() + 3_600_000,
        renewAfter: Date.now() + 1_800_000,
        csrfToken: "hosted-responsive-csrf",
        supportContact: "support@stedana.test",
        capabilities: ["records.read", "records.write"],
      },
    }),
  );

  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        surface: "operator_settings",
        support_contact: "support@stedana.test",
        subscription: null,
        usage: { state: "unavailable", data: null },
        protection: { state: "unavailable", data: null },
        maintenance: {
          state: "ready",
          data: {
            message: "Planned database maintenance tonight.",
            starts_at: "2026-12-26T04:00:00Z",
            ends_at: "2026-12-26T04:30:00Z",
          },
          freshness: { source_revision: "announced-1" },
        },
      },
    }),
  );

  await page.route("**/api/operator/feedback", (route) =>
    route.fulfill({ json: { feedbackFormUrl, inviteRequestUrl } }),
  );

  let workspaceScopeKey: string | null = null;
  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    const payload = (await response.json()) as Record<string, unknown>;
    workspaceScopeKey = JSON.stringify([
      payload.workspaceId ?? "",
      payload.runtimeEpoch,
      "capacity-return",
    ]);
    await route.fulfill({
      response,
      json: {
        ...payload,
        degradedModules: [
          {
            module: "finance",
            label: "Money",
            accessMode: "read_only",
            supportReference: "REF-RESP-01",
          },
        ],
      },
    });
  });

  // First load /properties to discover the exact workspace scope key for CapacityDraftReturn,
  // then inject the sessionStorage entry and reload cleanly.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/properties", { waitUntil: "networkidle" });
  expect(workspaceScopeKey).toBeTruthy();
  await page.evaluate((key) => {
    sessionStorage.setItem(key, "workflow=portfolio.property.create&resume=draft-cap-1");
  }, workspaceScopeKey!);
  await page.reload({ waitUntil: "networkidle" });
  await expect(page.locator(".shell.shell--mobile")).toBeVisible();

  // Routine outer hosted-session-banner collapses on mobile.
  await expect(page.locator(".hosted-session-banner")).toBeHidden();

  // All 3 banners stack cleanly without overlapping the sticky mobile top bar or each other.
  const maintenanceBanner = page.getByTestId("hosted-maintenance-announced");
  const capacityLink = page.getByRole("link", { name: "← Return to saved draft", exact: true });
  const degradedBanner = page.locator(".workspace-degraded-banner");
  const mainHeading = page.getByRole("heading", { name: "Properties", exact: true });

  await expect(maintenanceBanner).toBeVisible();
  await expect(capacityLink).toBeVisible();
  await expect(degradedBanner).toBeVisible();
  await expect(mainHeading).toBeVisible();

  const assertCleanBannerStack = async (label: string, checkMobileTopBar: boolean) => {
    await assertNoHorizontalOverflow(page, label);
    const mBox = (await maintenanceBanner.boundingBox())!;
    const cBox = (await capacityLink.boundingBox())!;
    const dBox = (await degradedBanner.boundingBox())!;
    const hBox = (await mainHeading.boundingBox())!;
    if (checkMobileTopBar) {
      const topBarBox = (await page.locator(".mobile-top-bar").boundingBox())!;
      expect(
        topBarBox.y + topBarBox.height,
        `${label}: .mobile-top-bar overlaps maintenance banner`,
      ).toBeLessThanOrEqual(mBox.y + 1);
    }
    expect(mBox.y + mBox.height, `${label}: maintenance overlaps capacity`).toBeLessThanOrEqual(
      cBox.y + 1,
    );
    expect(cBox.y + cBox.height, `${label}: capacity overlaps degraded`).toBeLessThanOrEqual(
      dBox.y + 1,
    );
    expect(dBox.y + dBox.height, `${label}: degraded overlaps heading`).toBeLessThanOrEqual(
      hBox.y + 1,
    );
  };

  await assertCleanBannerStack("Hosted banners @ 390x844", true);

  // Sign out this/all devices + Send feedback + Request invite are reachable from More sheet.
  await page.getByRole("button", { name: "More", exact: true }).click();
  const moreDialog = page.getByRole("dialog", { name: "More" });
  await expect(
    moreDialog.getByRole("link", { name: "Send feedback", exact: true }),
  ).toHaveAttribute("href", feedbackFormUrl);
  await expect(
    moreDialog.getByRole("link", { name: "Request invite", exact: true }),
  ).toHaveAttribute("href", inviteRequestUrl);

  for (const signOutLabel of ["Sign out this device", "Sign out all devices"] as const) {
    if (!(await moreDialog.isVisible())) {
      await page.getByRole("button", { name: "More", exact: true }).click();
      await expect(moreDialog).toBeVisible();
    }
    await moreDialog.getByRole("button", { name: signOutLabel, exact: true }).click();
    const confirmDialog = page.getByRole("dialog", { name: "Confirm sign-out" });
    await expect(confirmDialog).toBeVisible();
    await confirmDialog.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(confirmDialog).toHaveCount(0);
  }

  // Verify tablet 768x1024 stacking as well.
  await setViewportAndWaitForShell(page, 768, 1024);
  await assertCleanBannerStack("Hosted banners @ 768x1024", false);
});

test("mobile filter sheet single-form FormData, validation, clear, focus restore, rotation persistence, sticky degradation, and EvidenceFilePicker", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "forms");

  // 1. FilterBarSheet single-form FormData + validation + Clear + Escape focus restore.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/money?tab=expenses", { waitUntil: "networkidle" });
  await expect(page.locator(".shell.shell--mobile")).toBeVisible();

  const filterTrigger = page.getByRole("button", { name: /^Expense filters/ });
  const searchInput = page.getByRole("searchbox", { name: "Search", exact: true });
  await searchInput.fill("Responsive Hardware");
  await expect(page).toHaveURL(/search=Responsive\+Hardware|search=Responsive%20Hardware/);

  await filterTrigger.click();
  const sheet = page.getByRole("dialog", { name: "Expense filters" });
  await expect(sheet).toBeVisible();
  await sheet.getByRole("combobox", { name: "Record status", exact: true }).selectOption("voided");
  await expect(page).toHaveURL(/status=voided/);
  // Sibling strip search param must be preserved!
  await expect(page).toHaveURL(/search=Responsive/);

  // Invalid date range blocks Done and focuses role="alert".
  await sheet.getByLabel("Date paid from", { exact: true }).fill("2026-12-20");
  await sheet.getByLabel("Date paid to", { exact: true }).fill("2026-12-01");
  await sheet.getByRole("button", { name: "Done", exact: true }).click();
  await expect(sheet).toBeVisible();
  const alert = sheet.getByRole("alert");
  await expect(alert).toBeVisible();
  await expect(alert).toBeFocused();

  // Clear filters resets strip, sheet, and URL (including status=), closing sheet and restoring trigger focus.
  await sheet.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(sheet).toHaveCount(0);
  await expect(filterTrigger).toBeFocused();
  await expect(page).not.toHaveURL(/search=/);
  await expect(page).not.toHaveURL(/status=/);
  await expect(page).not.toHaveURL(/paidFrom=/);
  await expect(page).not.toHaveURL(/paidTo=/);
  await expect(searchInput).toHaveValue("");

  // Reopen sheet: Escape dismisses open sheet and restores focus to filterTrigger.
  await filterTrigger.click();
  await expect(sheet).toBeVisible();
  expect(await sheet.evaluate((el) => el.contains(document.activeElement))).toBe(true);
  await page.keyboard.press("Escape");
  await expect(sheet).toHaveCount(0);
  await expect(filterTrigger).toBeFocused();

  // Reopen sheet: clicking backdrop scrim dismisses open sheet and restores focus to filterTrigger.
  await filterTrigger.click();
  await expect(sheet).toBeVisible();
  await page.locator(".ui-bottom-sheet-scrim").click({ position: { x: 10, y: 10 } });
  await expect(sheet).toHaveCount(0);
  await expect(filterTrigger).toBeFocused();

  // 2. Unsaved form state & open DisclosureRow survive rotation; StickyActionBar hides bottom nav on full-page forms
  //    and degrades on short viewports (max-height: 520px), committed (locked), conflicted, and outcome_unknown states.
  await page.goto("/tasks?workflow=task.create", { waitUntil: "networkidle" });
  await setViewportAndWaitForShell(page, 390, 844);
  const titleInput = page.getByLabel("Title", { exact: true });
  await titleInput.fill("Rotation resilient task");

  const stickyBar = page.locator(".ui-sticky-action-bar").first();
  await expect(stickyBar).toBeVisible();
  await expect(page.locator(".mobile-bottom-bar")).toHaveCount(0);
  expect(await stickyBar.evaluate((el) => getComputedStyle(el).position)).toBe("sticky");

  // Short mobile viewport (390x500 -> <= 520px height): StickyActionBar degrades to static flow!
  await setViewportAndWaitForShell(page, 390, 500);
  await expect(titleInput).toHaveValue("Rotation resilient task");
  await expect(stickyBar).toHaveAttribute("data-sticky-static", "true");
  expect(await stickyBar.evaluate((el) => getComputedStyle(el).position)).toBe("static");

  // Rotate to landscape (844x390) & across tablet portrait (768x1024) <-> tablet landscape (1024x768) <-> 320x568.
  for (const vp of [
    { width: 844, height: 390 },
    { width: 768, height: 1024 },
    { width: 1024, height: 768 },
    { width: 320, height: 568 },
  ]) {
    await setViewportAndWaitForShell(page, vp.width, vp.height);
    await expect(titleInput).toHaveValue("Rotation resilient task");
    await assertNoHorizontalOverflow(page, `Task Create rotation @ ${vp.width}x${vp.height}`);
  }

  // Submitting into committed (locked) state releases StickyActionBar and restores .mobile-bottom-bar.
  await setViewportAndWaitForShell(page, 390, 844);
  await stickyBar.getByRole("button", { name: "Create task", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await expect(page.locator(".mobile-bottom-bar")).toBeVisible();

  // Conflicted state on edit degrades StickyActionBar to static and restores .mobile-bottom-bar.
  await page.goto(`/tasks?workflow=task.edit&target=${f.task.id}`, { waitUntil: "networkidle" });
  await expect(page.locator(".mobile-bottom-bar")).toHaveCount(0);
  const editTitle = page.getByLabel("Title", { exact: true });
  await editTitle.fill("Stale mobile edit");
  const patchConflict = await request.patch(`/api/tasks/${f.task.id}`, {
    data: {
      title: "Server updated title",
      expectedRevision: f.task.revision + 1,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(patchConflict.ok(), await patchConflict.text()).toBe(true);
  await page.getByRole("button", { name: "Save task changes", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Review current task", exact: true }),
  ).toBeVisible();
  await expect(page.locator(".ui-sticky-action-bar")).toHaveCount(0);
  await expect(page.locator(".mobile-bottom-bar")).toBeVisible();

  // Inline DisclosureRow expansion stays mounted across rotation and never hides .mobile-bottom-bar.
  await page.goto("/tasks?followUps=true", { waitUntil: "networkidle" });
  await setViewportAndWaitForShell(page, 390, 844);
  const summary = page.locator(".ui-summary").filter({ hasText: "Server updated title" }).first();
  await summary.click();
  await expect(summary).toHaveAttribute("aria-expanded", "true");
  await expect(page.locator(".mobile-bottom-bar")).toBeVisible();
  await setViewportAndWaitForShell(page, 768, 1024);
  await expect(summary).toHaveAttribute("aria-expanded", "true");
  await setViewportAndWaitForShell(page, 1024, 768);
  await expect(summary).toHaveAttribute("aria-expanded", "true");
});

test("field photo capture, OPS-001 draft-clear recovery, outcome_unknown SHA-256 + sticky release, and HEIC fallback on mobile", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "evidence");

  // 1. Create draft inspection and verify shared <EvidenceFilePicker> + HEIC fallback card & download link at 390x844.
  const draftResponse = await request.post(`/api/leases/${f.lease.id}/condition-reports`, {
    data: {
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
  });
  expect(draftResponse.status(), await draftResponse.text()).toBe(201);
  const draft = (await draftResponse.json()) as Schemas["ReportCommandResponse"];

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/inspections/${draft.id}`, { waitUntil: "networkidle" });
  await expect(page.locator(".shell.shell--mobile")).toBeVisible();
  const obsUpload = page.locator(".inspection-upload").first();
  await obsUpload.locator("summary").click();
  await expect(obsUpload.getByLabel("Take a photo", { exact: true })).toHaveAttribute(
    "capture",
    "environment",
  );
  await obsUpload.getByLabel("Evidence files", { exact: true }).setInputFiles({
    name: "counter-photo.heic",
    mimeType: "image/heic",
    buffer: Buffer.from("fake-heic-bytes-for-matrix-check"),
  });
  await expect(page.getByText("HEIC photo — browser preview unavailable")).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Open or download counter-photo.heic", exact: true }),
  ).toHaveAttribute("href", /\/api\/files\/.+\/content$/);
  await assertNoHorizontalOverflow(page, "Inspection HEIC fallback @ 390x844");

  // 2. Shared <EvidenceFilePicker> on file.upload: draft-clear preserves sibling fields; outcome_unknown retains strict SHA-256 & releases sticky bar.
  await page.goto(
    `/money?workflow=file.upload&leaseId=${f.lease.id}&entityType=lease&entityId=${f.lease.id}`,
    { waitUntil: "networkidle" },
  );
  await expect(page.locator(".mobile-bottom-bar")).toHaveCount(0);
  const purposeSelect = page.getByRole("combobox", { name: "Purpose (required)", exact: true });
  await expect(purposeSelect).toBeVisible();
  const purposeValues = await purposeSelect
    .locator("option")
    .evaluateAll((opts) => opts.map((opt) => (opt as HTMLOptionElement).value).filter(Boolean));
  const chosenPurpose = purposeValues[purposeValues.length - 1];
  await purposeSelect.selectOption(chosenPurpose);

  const cameraInput = page.getByLabel("Take a photo", { exact: true });
  await expect(cameraInput).toHaveAttribute("capture", "environment");
  await expect(cameraInput).toHaveAttribute("accept", "image/*");
  await page.getByLabel("Evidence file (required)", { exact: true }).setInputFiles({
    name: "ephemeral-camera.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("original-ephemeral-camera-bytes"),
  });
  await page.getByRole("button", { name: "Save and close", exact: true }).click();
  await expect(page).toHaveURL(/\/settings\/recovery/);

  const recoveryResponse = await request.get("/api/operator/recovery?limit=50");
  expect(recoveryResponse.ok()).toBe(true);
  const recoveries = (await recoveryResponse.json()) as Schemas["RecoveryPage"];
  const savedDraft = recoveries.items.find(
    (item) => item.formKey === "file.upload" && item.status === "active",
  );
  expect(savedDraft).toBeDefined();

  // Resume draft: Clear saved file preserves Purpose and allows choosing a replacement via Take a photo.
  await page.goto(
    `/money?workflow=file.upload&leaseId=${f.lease.id}&entityType=lease&entityId=${f.lease.id}&resume=${savedDraft!.id}`,
    { waitUntil: "networkidle" },
  );
  const clearFileButton = page.getByRole("button", {
    name: "Clear saved file and choose another",
    exact: true,
  });
  await expect(clearFileButton).toBeVisible();
  await clearFileButton.click();
  await expect(clearFileButton).toHaveCount(0);
  await expect(purposeSelect).toHaveValue(chosenPurpose);
  await cameraInput.setInputFiles({
    name: "retake.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("retake-photo-bytes"),
  });
  await expect(page.getByText("retake.jpg", { exact: true })).toBeVisible();

  // Outcome unknown: drop upload response -> strict SHA-256 check retained (no Clear saved file), and StickyActionBar releases .mobile-bottom-bar.
  let dropped = false;
  await page.route("**/api/files", async (route) => {
    if (route.request().method() === "POST" && !dropped) {
      dropped = true;
      await route.abort("failed");
      return;
    }
    await route.continue();
  });
  await page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]').click();
  await expect(page.getByRole("region", { name: "Submission needs checking" })).toBeVisible();
  await expect(
    page.getByText(/If the original photo came from your camera and cannot be reselected/),
  ).toBeVisible();
  await expect(clearFileButton).toHaveCount(0);
  await expect(page.locator(".mobile-bottom-bar")).toBeVisible();
});

test("UI-MOBILE-003 Slice 1: NewTenantDialog mobile ergonomics and WCAG 2.2 AA at 360x800", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "slice1-dialog");
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto(`/leasing?workflow=lease.create&spaceId=${f.property.spaces[0].id}`, {
    waitUntil: "networkidle",
  });
  await page.getByRole("button", { name: "+ New tenant", exact: true }).first().click();
  const dialog = page.getByRole("dialog", { name: "New tenant", exact: true });
  await expect(dialog).toBeVisible();
  const closeHeaderBtn = dialog.getByRole("button", {
    name: "Close new tenant dialog",
    exact: true,
  });
  await expect(closeHeaderBtn).toBeVisible();
  const closeBox = await closeHeaderBtn.boundingBox();
  expect(closeBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await assertNoHorizontalOverflow(page, "NewTenantDialog @ 360x800");
  await runWcag22Audit(page, "NewTenantDialog @ 360x800");
  await closeHeaderBtn.click();
  await expect(dialog).toHaveCount(0);
});

test("UI-MOBILE-003 Slice 2: stacked mobile tables preserve ARIA roles, cap matrix sticky column, and fix alignment", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "slice2-tables");

  // Seed a partial rent receipt so both rent-receipt-detail allocations and outstanding balances exist.
  const expectationsResp = await request.get(`/api/rent-expectations?leaseId=${f.lease.id}`);
  expect(expectationsResp.ok()).toBe(true);
  const expectationsBody = (await expectationsResp.json()) as {
    items: Array<{ id: string; expectedAmountMinor: number }>;
  };
  const exp = expectationsBody.items[0];
  expect(exp).toBeDefined();
  const partialAmount = Math.floor(exp.expectedAmountMinor / 2);
  const receipt = await post<{ id: string }>(request, "/api/rent-receipts", {
    leaseId: f.lease.id,
    expectedRevision: 1,
    receivedOn: f.today,
    amountMinor: partialAmount,
    currencyCode: "USD",
    paymentMethodKind: "bank_transfer",
    allocations: [{ expectationId: exp.id, amountMinor: partialAmount }],
    idempotencyKey: crypto.randomUUID(),
  });

  // 1. Rent receipt allocations table stacks on 390x844 while keeping ARIA table role + >=44px back link.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/money?record=receipt&id=${receipt.id}`, { waitUntil: "networkidle" });
  const allocTable = page.getByRole("table", { name: "Rent allocations", exact: true });
  await expect(allocTable).toBeVisible();
  await expect(allocTable.getByRole("row")).toHaveCount(2);
  const backLink = page.locator(".parent-back-link").first();
  const backBox = await backLink.boundingBox();
  expect(backBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await assertNoHorizontalOverflow(page, "Rent receipt stacked allocations @ 390x844");
  await runWcag22Audit(page, "Rent receipt stacked allocations @ 390x844");

  // 2. Outstanding balances stacks into mobile cards at 320x568 with 0px overflow & preserved ARIA table role.
  await page.setViewportSize({ width: 320, height: 568 });
  await page.goto("/money?tab=reporting&report=outstanding", { waitUntil: "networkidle" });
  const balancesRegion = page.getByRole("region", { name: "Rent due", exact: true }).last();
  await expect(balancesRegion).toBeVisible();
  await expect(balancesRegion.getByRole("table")).toBeVisible();
  expect(await balancesRegion.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  await assertNoHorizontalOverflow(page, "Outstanding balances stacked cards @ 320x568");

  // 2. Money Reporting By-Property matrix caps sticky column <= 42% of 360px and left-aligns .page-as-of.
  await page.setViewportSize({ width: 360, height: 800 });
  await page.goto("/money?tab=reporting", { waitUntil: "networkidle" });
  const byPropertyRegion = page.getByRole("region", {
    name: "By property operating report",
    exact: true,
  });
  await expect(byPropertyRegion).toBeVisible();
  const firstColBox = await byPropertyRegion.locator("tbody th").first().boundingBox();
  expect(firstColBox?.width ?? 999).toBeLessThanOrEqual(360 * 0.42 + 2);
  await assertNoHorizontalOverflow(page, "Money reporting matrix @ 360x800");
  await runWcag22Audit(page, "Money reporting matrix @ 360x800");

  // 3. Property money tab .page-as-of left-aligns and .money-period-filter renders 2 columns at 390px.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/properties/${f.property.id}/money`, { waitUntil: "networkidle" });
  const asOf = page.locator(".page-as-of").first();
  if ((await asOf.count()) > 0 && (await asOf.isVisible())) {
    await expect(asOf).toHaveCSS("text-align", "left");
  }
  const periodInputs = page.locator(".money-period-filter input[type='date']");
  await expect(periodInputs).toHaveCount(2);
  const fromBox = await periodInputs.nth(0).boundingBox();
  const throughBox = await periodInputs.nth(1).boundingBox();
  expect(Math.abs((fromBox?.y ?? 0) - (throughBox?.y ?? 999))).toBeLessThan(8);
  // 4. Multi-unit .property-overview-suite-status stacks cleanly at 390x844 and collapses inner facts at 320x568.
  const multiUnit = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Suite Tower ${crypto.randomUUID().slice(0, 8)}`,
    addressLine1: "500 Plaza Ave",
    city: "Portland",
    region: "OR",
    postalCode: "97204",
    countryCode: "US",
    propertyType: "office",
    inventoryLayout: "office_suites",
    spaces: [{ displayName: "Suite 101" }, { displayName: "Suite 102" }],
    ownerships: [{ ownerKind: "local_operator" }],
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/properties/${multiUnit.id}`, { waitUntil: "networkidle" });
  const suiteStatus = page.locator(".property-overview-suite-status").first();
  await expect(suiteStatus).toBeVisible();
  const suiteCols390 = await suiteStatus.evaluate(
    (el) => getComputedStyle(el).gridTemplateColumns.split(" ").length,
  );
  expect(suiteCols390).toBe(1);
  await assertNoHorizontalOverflow(page, "Multi-unit suite status @ 390x844");

  await page.setViewportSize({ width: 320, height: 568 });
  const suiteFactsCols320 = await suiteStatus
    .locator(".property-overview-status-facts")
    .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  expect(suiteFactsCols320).toBe(1);
  await assertNoHorizontalOverflow(page, "Multi-unit suite status @ 320x568");
});

test("UI-MOBILE-003 Slice 3: field inspection walkthrough bar enforces SC 2.4.11 budget, room pills, condition chips, and mobile keyboard precision", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "slice3-walkthrough");
  const draft = await post<Schemas["ReportCommandResponse"]>(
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
          observations: [
            { itemName: "Sink faucet", conditionState: "not_tested", isCompleted: false },
          ],
        },
        {
          displayName: "Living Room",
          observations: [
            { itemName: "Window blinds", conditionState: "not_tested", isCompleted: false },
          ],
        },
        {
          displayName: "Bathroom",
          observations: [
            { itemName: "Exhaust fan", conditionState: "not_tested", isCompleted: false },
          ],
        },
      ],
    },
  );

  // 1. Mobile 390x844 walkthrough bar: live progress, sticky within 25% combined budget, room pills bound to `room` param.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/inspections/${draft.id}`, { waitUntil: "networkidle" });
  const walkthrough = page.getByRole("region", { name: "Walkthrough controls", exact: true });
  await expect(walkthrough).toBeVisible();
  await expect(walkthrough).toContainText("0 of 3 observations complete");
  await expect(walkthrough.locator("progress")).toHaveAttribute("value", "0");
  await expect(walkthrough.locator("progress")).toHaveAttribute("max", "3");

  // Combined top chrome (mobile-top-bar + walkthrough bar) stays within 25% of 844px and publishes --inspection-walkthrough-bar-height.
  await expect(walkthrough).not.toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "sticky");
  const combinedChrome = await page.evaluate(() => {
    const topBar = document.querySelector(".mobile-top-bar")?.getBoundingClientRect().height ?? 0;
    const bar =
      document.querySelector(".inspection-walkthrough-bar")?.getBoundingClientRect().height ?? 0;
    return {
      combined: topBar + bar,
      cssVar: document.documentElement.style
        .getPropertyValue("--inspection-walkthrough-bar-height")
        .trim(),
    };
  });
  expect(combinedChrome.combined).toBeLessThanOrEqual(844 * 0.25 + 1);
  expect(combinedChrome.cssVar).toMatch(/^\d+px$/);
  await assertNoHorizontalOverflow(page, "Inspection walkthrough @ 390x844");
  await runWcag22Audit(page, "Inspection walkthrough @ 390x844");

  // SC 2.4.11 focus-not-obscured: scrolling down then focusing an observation card lands at or below the sticky walkthrough bar.
  const firstObservation = page.getByRole("region", { name: "Sink faucet", exact: true });
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await firstObservation.focus();
  const [walkthroughBox, cardBox] = await Promise.all([
    walkthrough.boundingBox(),
    firstObservation.boundingBox(),
  ]);
  expect(walkthroughBox).not.toBeNull();
  expect(cardBox).not.toBeNull();
  expect(cardBox!.y).toBeGreaterThanOrEqual(walkthroughBox!.y + walkthroughBox!.height - 1);

  // One-tap room pill updates URL `?room=` and keeps `Room` <select> synchronized.
  const kitchenPill = walkthrough.getByRole("button", { name: "Kitchen (0/1)", exact: true });
  await kitchenPill.click();
  await expect(page).toHaveURL(/room=/);
  await expect(kitchenPill).toHaveAttribute("aria-pressed", "true");
  const roomSelectValue = await walkthrough
    .getByRole("combobox", { name: "Room", exact: true })
    .inputValue();
  expect(roomSelectValue).toBeTruthy();

  // Primary Mark completed button updates live progress.
  const sinkCard = page.getByRole("region", { name: "Sink faucet", exact: true });
  const markCompletedBtn = sinkCard.getByRole("button", { name: "Mark completed", exact: true });
  await expect(markCompletedBtn).toHaveClass(/button-primary/);
  const btnBox = await markCompletedBtn.boundingBox();
  expect(btnBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await markCompletedBtn.click();
  await expect(walkthrough).toContainText("1 of 3 observations complete");
  await expect(walkthrough.locator("progress")).toHaveAttribute("value", "1");

  // Opening inline Edit degrades walkthrough bar to static, clears --inspection-walkthrough-bar-height, and condition chips sync <select>.
  await sinkCard.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(walkthrough).toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style
          .getPropertyValue("--inspection-walkthrough-bar-height")
          .trim(),
      ),
    )
    .toBe("");
  await sinkCard
    .getByRole("group", { name: "Quick condition", exact: true })
    .getByRole("button", { name: "Good", exact: true })
    .click();
  await expect(sinkCard.getByRole("combobox", { name: "Condition", exact: true })).toHaveValue(
    "good",
  );
  const saveBtn = sinkCard.getByRole("button", { name: "Save", exact: true });
  const saveAndNextBtn = sinkCard.getByRole("button", { name: "Save and next", exact: true });
  await expect(saveBtn).toHaveClass(/button-secondary/);
  await expect(saveAndNextBtn).toHaveClass(/button-primary/);
  const saveBg = await saveBtn.evaluate((el) => getComputedStyle(el).backgroundColor);
  const saveNextBg = await saveAndNextBtn.evaluate((el) => getComputedStyle(el).backgroundColor);
  expect(saveBg).not.toBe(saveNextBg);
  await sinkCard.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(walkthrough).not.toHaveAttribute("data-sticky-static", "true");

  // Short viewport (844x390) and narrow short viewport (320x568) degrade cleanly to static with cleared CSS var & 0px overflow.
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(walkthrough).toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "static");

  await page.setViewportSize({ width: 320, height: 568 });
  await expect(walkthrough).toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style
          .getPropertyValue("--inspection-walkthrough-bar-height")
          .trim(),
      ),
    )
    .toBe("");
  await assertNoHorizontalOverflow(page, "Inspection walkthrough @ 320x568");

  // Resizing to desktop clears --inspection-walkthrough-bar-height.
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style
          .getPropertyValue("--inspection-walkthrough-bar-height")
          .trim(),
      ),
    )
    .toBe("");

  // 2. Mobile keyboard precision: <search> + Enter flush, enterKeyHint, tel/email contact types, numeric Page size.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/search", { waitUntil: "networkidle" });
  const searchLandmark = page.getByRole("search", {
    name: "Search workspace records",
    exact: true,
  });
  await expect(searchLandmark).toBeVisible();
  const searchInput = searchLandmark.getByLabel("Search records", { exact: true });
  await expect(searchInput).toHaveAttribute("enterkeyhint", "search");
  await searchInput.fill(f.property.displayName);
  await searchInput.press("Enter");
  await expect.poll(() => new URL(page.url()).searchParams.get("q")).toBe(f.property.displayName);

  // Home collection Page size inside mobile FilterBarSheet has inputMode="numeric".
  await page.goto("/home/collections/needs_action", { waitUntil: "networkidle" });
  await page.getByRole("button", { name: /^Collection filters/ }).click();
  await expect(page.getByLabel("Page size", { exact: true })).toHaveAttribute(
    "inputmode",
    "numeric",
  );

  // Party contact workflow exposes type="email" for email and type="tel" for phone.
  await page.goto(`/tenants?workflow=party.contact.add&target=${f.tenant.id}`, {
    waitUntil: "networkidle",
  });
  const contactType = page.getByRole("combobox", {
    name: "Contact type (required)",
    exact: true,
  });
  await expect(page.getByLabel("Email (required)", { exact: true })).toHaveAttribute(
    "type",
    "email",
  );
  await contactType.selectOption("phone");
  await expect(page.getByLabel("Phone number (required)", { exact: true })).toHaveAttribute(
    "type",
    "tel",
  );
});

test("UI-MOBILE-003 Slice 4: Home collection FilterBarSheet, Search jump strip, Recovery hierarchy, universal Tap-to-Call, and live Settings preview", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "slice4-mobile");

  // Seed 2 tasks on the property so Needs action has >= 2 items for pagination.
  for (let i = 0; i < 2; i++) {
    await post(request, "/api/tasks", {
      title: `Slice4 Collection Task ${i} ${f.property.displayName}`,
      priority: "urgent",
      relatedEntityType: "property",
      relatedEntityId: f.property.id,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
  }

  // Add phone & email contacts to the tenant party for universal Tap-to-Call check on /parties.
  const partyResp = await request.get(`/api/parties/${f.tenant.id}`);
  expect(partyResp.ok()).toBe(true);
  const partyDetail = (await partyResp.json()) as { revision: number };
  const phoneAdded = await post<{ revision: number }>(
    request,
    `/api/parties/${f.tenant.id}/contact-methods`,
    {
      expectedRevision: partyDetail.revision,
      idempotencyKey: crypto.randomUUID(),
      methodKind: "phone",
      value: "+15035550199",
    },
  );
  await post(request, `/api/parties/${f.tenant.id}/contact-methods`, {
    expectedRevision: phoneAdded.revision,
    idempotencyKey: crypto.randomUUID(),
    methodKind: "email",
    value: "slice4-contact@example.test",
  });

  // 1. Home Collection <FilterBarSheet> + removable chips + fromOn/throughOn preservation + >=44px touch pagination.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(
    `/home/collections/needs_action?propertyId=${f.property.id}&horizonDays=30&limit=1&fromOn=2026-09-01&throughOn=2026-09-30`,
    { waitUntil: "networkidle" },
  );
  const collectionPage = page.getByRole("region", { name: "Home collection page", exact: true });
  await expect(collectionPage).toBeVisible();
  await expect(collectionPage).not.toContainText(f.property.id);
  await expect(
    collectionPage.getByRole("button", { name: "Collection filters (3)", exact: true }),
  ).toBeVisible();
  await expect(
    collectionPage.getByRole("button", {
      name: `Remove Property: ${f.property.displayName} filter`,
      exact: true,
    }),
  ).toBeVisible();

  // Pagination link is a >=44px .button-link.
  const nextPageLink = collectionPage.getByRole("link", { name: "Next →", exact: true });
  await expect(nextPageLink).toHaveClass(/button-link/);
  const nextBox = await nextPageLink.boundingBox();
  expect(nextBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  await assertNoHorizontalOverflow(page, "Home collection mobile @ 390x844");
  await runWcag22Audit(page, "Home collection mobile @ 390x844");

  // Removing Horizon chip resets horizonDays=7, keeps fromOn/throughOn, and syncs the sheet DOM.
  await collectionPage
    .getByRole("button", { name: "Remove Horizon: 30 days filter", exact: true })
    .click();
  await expect
    .poll(() => {
      const u = new URL(page.url()).searchParams;
      return `${u.get("horizonDays")}|${u.get("fromOn")}|${u.get("throughOn")}`;
    })
    .toBe("7|2026-09-01|2026-09-30");

  // Clear filters resets propertyId, horizonDays=7, limit=50 while preserving fromOn & throughOn.
  await collectionPage.getByRole("button", { name: "Collection filters (2)", exact: true }).click();
  const filterDialog = page.getByRole("dialog", { name: "Collection filters", exact: true });
  await expect(
    filterDialog.getByRole("combobox", { name: "Upcoming horizon", exact: true }),
  ).toHaveValue("7");
  // Editing Page size directly retains keyboard focus across the debounced URL update.
  const pageSizeInput = filterDialog.getByLabel("Page size", { exact: true });
  await pageSizeInput.focus();
  await pageSizeInput.fill("2");
  await expect.poll(() => new URL(page.url()).searchParams.get("limit")).toBe("2");
  await expect(pageSizeInput).toBeFocused();
  await filterDialog.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect
    .poll(() => {
      const u = new URL(page.url()).searchParams;
      return `${u.get("propertyId") ?? ""}|${u.get("horizonDays")}|${u.get("limit")}|${u.get("fromOn")}|${u.get("throughOn")}`;
    })
    .toBe("|7|50|2026-09-01|2026-09-30");

  await page.setViewportSize({ width: 320, height: 568 });
  await assertNoHorizontalOverflow(page, "Home collection mobile @ 320x568");

  // 2. Global Search match-count jump strip + compact empty groups with visible <h3> headings.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/search?q=${encodeURIComponent(f.property.displayName)}`, {
    waitUntil: "networkidle",
  });
  const jumpStrip = page.getByRole("navigation", {
    name: "Jump to matching search groups",
    exact: true,
  });
  await expect(jumpStrip).toBeVisible();
  const propJump = jumpStrip.getByRole("link", { name: /Properties \(1\)/ });
  await expect(propJump).toBeVisible();
  const jumpBox = await propJump.boundingBox();
  expect(jumpBox?.height ?? 0).toBeGreaterThanOrEqual(44);
  // Empty non-paginated groups keep visible <h3> headings while gaining compact styling.
  const emptyConversations = page.getByRole("region", {
    name: "Conversations search results",
    exact: true,
  });
  await expect(emptyConversations).toHaveClass(/search-group--empty/);
  await expect(
    emptyConversations.getByRole("heading", { name: "Conversations", exact: true }),
  ).toBeVisible();
  await assertNoHorizontalOverflow(page, "Global search jump strip @ 390x844");
  await runWcag22Audit(page, "Global search jump strip @ 390x844");

  // 3. Unfinished forms primary Continue editing vs danger-outlined Discard.
  await page.goto("/properties?workflow=portfolio.property.create", { waitUntil: "networkidle" });
  await page.getByLabel("Display name (required)", { exact: true }).fill("Slice4 Draft House");
  await expect(page.getByRole("link", { name: /Unfinished forms/ })).toBeVisible();
  await page.goto("/settings/recovery", { waitUntil: "networkidle" });
  const continueLink = page.getByRole("link", { name: /Continue editing:/ }).first();
  const discardBtn = page.getByRole("button", { name: "Discard", exact: true }).first();
  await expect(continueLink).toHaveClass(/button-link/);
  await expect(continueLink).toHaveClass(/button-primary/);
  await expect(discardBtn).toHaveClass(/button-danger/);
  expect((await continueLink.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect((await discardBtn.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  await assertNoHorizontalOverflow(page, "Unfinished forms @ 390x844");
  await runWcag22Audit(page, "Unfinished forms @ 390x844");

  // 4. Universal Tap-to-Call on /parties?identity=... with >=44px coarse tap height.
  await page.goto(`/parties?identity=${f.tenant.id}`, { waitUntil: "networkidle" });
  const telLink = page.locator('a[href^="tel:"]').first();
  const mailLink = page.locator('a[href^="mailto:"]').first();
  await expect(telLink).toBeVisible();
  await expect(mailLink).toBeVisible();
  expect((await telLink.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect((await mailLink.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  await assertNoHorizontalOverflow(page, "Parties tap-to-call @ 390x844");

  // 5. Settings live capability-filtered mobile bottom-bar preview in Light & Dark themes.
  await page.goto("/settings", { waitUntil: "networkidle" });
  const preview = page.locator(".settings-mobile-preview");
  await expect(preview).toBeVisible();
  await expect(preview.locator(".settings-mobile-preview-slot")).toHaveText([
    "Home",
    "Properties",
    "Money",
    "Maintenance",
    "More",
  ]);
  // Reordering Owners up updates live preview immediately.
  const moveOwnersUp = page.getByRole("button", { name: "Move Owners up", exact: true });
  expect((await moveOwnersUp.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  await moveOwnersUp.click();
  await expect(preview.locator(".settings-mobile-preview-slot")).toHaveText([
    "Home",
    "Owners",
    "Properties",
    "Tenants",
    "More",
  ]);
  await assertNoHorizontalOverflow(page, "Settings mobile preview Light @ 390x844");
  await runWcag22Audit(page, "Settings mobile preview Light @ 390x844");

  // Dark theme audit on Settings preview + restore system appearance cleanly.
  await page.getByLabel("Dark", { exact: true }).check();
  await assertNoHorizontalOverflow(page, "Settings mobile preview Dark @ 390x844");
  await runWcag22Audit(page, "Settings mobile preview Dark @ 390x844");
  await page.getByLabel("Use system appearance", { exact: true }).check();
});

test("UI-TABLET-001 Slice 1: unified tablet top bar, overlay drawer ergonomics, and Property Workspace space recovery", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "tablet-s1");

  // 1. Unified .tablet-top-bar at 768x1024 and 1024x768: compact height <= 68px, single brand, no nested <header>, >=44px links.
  for (const vp of [
    { width: 768, height: 1024 },
    { width: 1024, height: 768 },
  ]) {
    await page.setViewportSize(vp);
    await page.goto(`/properties/${f.property.id}/overview`, { waitUntil: "networkidle" });
    await expect(page.locator(".shell.shell--tablet")).toBeVisible();
    await expect(page.locator("#main-content > .ui-brand")).toBeHidden();
    await expect(page.locator("img.workspace-brand:visible")).toHaveCount(1);

    const topBar = page.locator("header.tablet-top-bar");
    await expect(topBar).toBeVisible();
    // No nested <header> inside .tablet-top-bar.
    await expect(topBar.locator("header")).toHaveCount(0);
    await expect(topBar.locator("div.workspace-toolbar")).toBeVisible();

    const barBox = await topBar.boundingBox();
    expect(
      barBox?.height ?? 999,
      `tablet-top-bar height @ ${vp.width}x${vp.height}`,
    ).toBeLessThanOrEqual(68);

    for (const [label, matcher] of [
      ["Search (Ctrl/⌘ K)", /^Search \(Ctrl\/⌘ K\)$/],
      ["Tasks", /^Tasks$/],
      ["Unfinished forms", /^Unfinished forms/],
    ] as const) {
      const link = topBar.getByRole("link", { name: matcher });
      await expect(link).toBeVisible();
      const box = await link.boundingBox();
      expect(
        box?.height ?? 0,
        `${label} tap height @ ${vp.width}x${vp.height}`,
      ).toBeGreaterThanOrEqual(44);
    }

    // Property Workspace space recovery: visible content height is generous and has overscroll-behavior: contain.
    const propMetrics = await page.evaluate(() => {
      const content = document.querySelector<HTMLElement>(".property-workspace-content");
      const rect = content?.getBoundingClientRect();
      return {
        height: rect?.height ?? 0,
        overscroll: content ? getComputedStyle(content).overscrollBehavior : "",
      };
    });
    expect(propMetrics.overscroll).toBe("contain");
    expect(
      propMetrics.height,
      `Property Workspace visible content height @ ${vp.width}x${vp.height}`,
    ).toBeGreaterThanOrEqual(vp.height === 768 ? 460 : 715);
    await assertNoHorizontalOverflow(page, `Property Workspace @ ${vp.width}x${vp.height}`);
    await runWcag22Audit(page, `Property Workspace @ ${vp.width}x${vp.height}`);
  }

  // 2. 200% zoom reflow in .tablet-top-bar at 768x1024 and 1024x768: zero overlap and zero horizontal overflow.
  try {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "200%";
    });
    for (const vp of [
      { width: 768, height: 1024 },
      { width: 1024, height: 768 },
    ]) {
      await page.setViewportSize(vp);
      await assertNoHorizontalOverflow(page, `Tablet 200% zoom @ ${vp.width}x${vp.height}`);
      const overlap = await page.evaluate(() => {
        const brand = document.querySelector(".tablet-top-bar-brand")?.getBoundingClientRect();
        const toolbar = document
          .querySelector(".tablet-top-bar .workspace-toolbar")
          ?.getBoundingClientRect();
        if (!brand || !toolbar) return true;
        const horizOverlap = brand.right > toolbar.left + 1 && toolbar.right > brand.left + 1;
        const vertOverlap = brand.bottom > toolbar.top + 1 && toolbar.bottom > brand.top + 1;
        return horizOverlap && vertOverlap;
      });
      expect(overlap, `tablet-top-bar brand/toolbar overlap @ 200% ${vp.width}x${vp.height}`).toBe(
        false,
      );
    }
  } finally {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "";
    });
  }

  // 3. Short tablet landscape (1024x600) releases Property Workspace 100dvh lock cleanly.
  await page.setViewportSize({ width: 1024, height: 600 });
  const shortOverflow = await page.evaluate(() => {
    const main = document.getElementById("main-content");
    return main ? getComputedStyle(main).overflow : "";
  });
  expect(shortOverflow).not.toBe("hidden");

  // 4. Overlay rail ARIA, inert coverage, body scroll lock, guarded swipe-left, pointercancel snap-back, and nav tap.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/home", { waitUntil: "networkidle" });
  // Navigating from Home via a HomeSourceLink surfaces ← Back to Home inside .tablet-top-bar at >=44px height.
  await page.getByRole("link", { name: "View reports", exact: true }).click();
  const homeReturnLink = page
    .locator("header.tablet-top-bar")
    .getByRole("link", { name: "← Back to Home", exact: true });
  await expect(homeReturnLink).toBeVisible();
  expect((await homeReturnLink.boundingBox())?.height ?? 0).toBeGreaterThanOrEqual(44);
  expect(
    (await page.locator("header.tablet-top-bar").boundingBox())?.height ?? 999,
  ).toBeLessThanOrEqual(68);
  await homeReturnLink.click();
  await expect(page).toHaveURL(/\/home/);
  const rail = page.locator("aside.tablet-rail");
  await expect(rail).toHaveAttribute("data-expanded", "false");
  await rail.getByRole("button", { name: "Expand navigation" }).click();
  await expect(rail).toHaveAttribute("data-expanded", "true");
  await expect(rail).toHaveAttribute("role", "none");
  await expect(rail).not.toHaveAttribute("aria-label");
  const drawerDialog = rail.locator(".tablet-rail-inner");
  await expect(drawerDialog).toHaveAttribute("role", "dialog");
  await expect(drawerDialog).toHaveAttribute("aria-modal", "true");
  await expect(drawerDialog).toHaveAttribute("aria-label", "Workspace navigation");

  const openModalState = await page.evaluate(() => ({
    skipInert: document.querySelector<HTMLElement>(".skip-link")?.inert ?? false,
    topBarInert: document.querySelector<HTMLElement>(".tablet-top-bar")?.inert ?? false,
    bodyInert: document.querySelector<HTMLElement>(".workspace-body")?.inert ?? false,
    overflow: document.body.style.overflow,
  }));
  expect(openModalState).toEqual({
    skipInert: true,
    topBarInert: true,
    bodyInert: true,
    overflow: "hidden",
  });
  await runWcag22Audit(page, "Tablet overlay rail open @ 768x1024");

  // pointercancel mid-swipe snaps back and clears inline transform without closing.
  await rail.evaluate((el) => {
    el.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        isPrimary: true,
        pointerId: 7,
        pointerType: "touch",
        clientX: 180,
        clientY: 220,
      }),
    );
    el.dispatchEvent(
      new PointerEvent("pointermove", {
        bubbles: true,
        isPrimary: true,
        pointerId: 7,
        pointerType: "touch",
        clientX: 100,
        clientY: 222,
      }),
    );
    el.dispatchEvent(
      new PointerEvent("pointercancel", {
        bubbles: true,
        isPrimary: true,
        pointerId: 7,
        pointerType: "touch",
        clientX: 100,
        clientY: 222,
      }),
    );
  });
  await expect(rail).toHaveAttribute("data-expanded", "true");
  expect(await rail.evaluate((el) => (el as HTMLElement).style.transform)).toBe("");

  // Unengaged pointerdown (e.g. pointer released outside rail before -12px threshold) must never deadlock future swipes.
  await rail.evaluate((el) => {
    el.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        isPrimary: true,
        pointerId: 9,
        pointerType: "touch",
        clientX: 180,
        clientY: 220,
      }),
    );
    el.dispatchEvent(
      new PointerEvent("pointermove", {
        bubbles: true,
        isPrimary: true,
        pointerId: 9,
        pointerType: "touch",
        clientX: 176,
        clientY: 245,
      }),
    );
  });
  await expect(rail).toHaveAttribute("data-expanded", "true");

  // Guarded swipe-left >= 56px closes overlay rail, clears transform/inert/scroll-lock, and restores focus.
  await rail.evaluate((el) => {
    el.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        isPrimary: true,
        pointerId: 8,
        pointerType: "touch",
        clientX: 180,
        clientY: 220,
      }),
    );
    el.dispatchEvent(
      new PointerEvent("pointermove", {
        bubbles: true,
        isPrimary: true,
        pointerId: 8,
        pointerType: "touch",
        clientX: 90,
        clientY: 224,
      }),
    );
    el.dispatchEvent(
      new PointerEvent("pointerup", {
        bubbles: true,
        isPrimary: true,
        pointerId: 8,
        pointerType: "touch",
        clientX: 90,
        clientY: 224,
      }),
    );
  });
  await expect(rail).toHaveAttribute("data-expanded", "false");
  await expect(rail.getByRole("button", { name: "Expand navigation" })).toBeFocused();
  const closedModalState = await page.evaluate(() => ({
    skipInert: document.querySelector<HTMLElement>(".skip-link")?.inert ?? false,
    topBarInert: document.querySelector<HTMLElement>(".tablet-top-bar")?.inert ?? false,
    bodyInert: document.querySelector<HTMLElement>(".workspace-body")?.inert ?? false,
    overflow: document.body.style.overflow,
  }));
  expect(closedModalState).toEqual({
    skipInert: false,
    topBarInert: false,
    bodyInert: false,
    overflow: "",
  });

  // Tapping a NavLink inside the open overlay rail still navigates cleanly (pointer capture not hijacked).
  await rail.getByRole("button", { name: "Expand navigation" }).click();
  await expect(rail).toHaveAttribute("data-expanded", "true");
  await rail.getByRole("link", { name: "Properties", exact: true }).click();
  await expect(page).toHaveURL(/\/properties$/);
  await expect(page.getByRole("heading", { name: "Properties", exact: true })).toBeVisible();
  await expect(rail).toHaveAttribute("data-expanded", "false");

  // Collapsed rail focus-visible reveals tooltip, while hover tooltip CSS is strictly gated on @media (hover: hover).
  const railToggle = rail.getByRole("button", { name: "Expand navigation" });
  const lastTopBarLink = page.locator("header.tablet-top-bar a").last();
  await lastTopBarLink.focus();
  await page.keyboard.press("Tab");
  await expect(railToggle).toBeFocused();
  const focusTooltip = await railToggle.locator(".tablet-rail-label").evaluate((el) => {
    const style = getComputedStyle(el);
    return {
      clipPath: style.clipPath,
      width: el.getBoundingClientRect().width,
    };
  });
  expect(focusTooltip.clipPath).toBe("none");
  expect(focusTooltip.width).toBeGreaterThan(1);
  const hasHoverGate = await page.evaluate(() => {
    for (const sheet of Array.from(document.styleSheets)) {
      let rules: CSSRuleList;
      try {
        rules = sheet.cssRules;
      } catch {
        continue;
      }
      for (const rule of Array.from(rules)) {
        if (
          rule instanceof CSSMediaRule &&
          rule.conditionText.includes("hover: hover") &&
          rule.cssText.includes("tablet-rail-label")
        ) {
          return true;
        }
      }
    }
    return false;
  });
  expect(hasHoverGate).toBe(true);
});

test("UI-TABLET-001 Slice 2: @container workspace adaptive grids, stacked tablet quote cards, and tablet data table ergonomics", async ({
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "tablet-s2");
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: {
      partyKind: "organization",
      displayName: `Tablet Quote Plumbing ${crypto.randomUUID().slice(0, 6)}`,
    },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider.party.id,
      label: "Tablet comparison offer",
      scopeSummary: "Replace valve assembly and pressure test supply line",
      amount: "325.00",
      receivedOn: f.today,
      termsNotes: "Parts and labor included",
      earliestWorkStartOn: f.today,
      estimatedWorkFinishOn: f.today,
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );

  // 1. Mobile < 768px keeps #workspace-content container-type: normal so FilterBarSheet stays above mobile top/bottom bars.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/properties", { waitUntil: "networkidle" });
  const mobileContainerType = await page.evaluate(() => {
    const content = document.getElementById("workspace-content");
    return content ? getComputedStyle(content).containerType : "";
  });
  expect(mobileContainerType).toBe("normal");
  await page.getByRole("button", { name: /^Filters/ }).click();
  await expect(page.getByRole("dialog", { name: /filters/i })).toBeVisible();
  const topHit = await page.evaluate(() => {
    const dialog = document.querySelector<HTMLElement>(
      '.ui-filter-sheet-host--open [role="dialog"]',
    );
    if (!dialog) return false;
    const rect = dialog.getBoundingClientRect();
    const hit = document.elementFromPoint(rect.left + rect.width / 2, rect.top + 16);
    return Boolean(hit && dialog.contains(hit));
  });
  expect(topHit).toBe(true);
  await page.keyboard.press("Escape");

  // 2. Maintenance issue detail + quote comparison adapts via @container workspace across portrait, docked-expanded, and collapsed landscape.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`, { waitUntil: "networkidle" });
  const issueGrid = page.locator(".issue-detail-grid");
  await expect(issueGrid).toBeVisible();
  const cols768 = await issueGrid.evaluate(
    (el) => getComputedStyle(el).gridTemplateColumns.split(" ").length,
  );
  expect(cols768).toBe(1);

  const quoteRegion = page.locator(".maintenance-quote-scroll[data-stack-mobile='true']");
  await expect(quoteRegion).toBeVisible();
  const quoteTable = quoteRegion.getByRole("table");
  await expect(quoteTable).toBeVisible();
  await expect(quoteTable).toHaveCSS("display", "block");
  await expect(quoteTable.getByRole("row")).toHaveCount(2);
  await expect(quoteTable.getByRole("rowheader")).toHaveCount(1);
  expect(await quoteRegion.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  const quoteDetails768 = await quoteRegion.evaluate((el) => {
    const thead = el.querySelector("thead");
    const firstHeader = el.querySelector("tbody th.quote-provider-cell");
    const workIncludedCell = el.querySelector("tbody td[data-label='Work included']");
    const totalCell = el.querySelector("tbody td.quote-total");
    const statusCell = el.querySelector("tbody td.quote-status-cell");
    return {
      theadWidth: thead?.getBoundingClientRect().width ?? 999,
      firstColPos: firstHeader ? getComputedStyle(firstHeader).position : "",
      beforeContent: workIncludedCell ? getComputedStyle(workIncludedCell, "::before").content : "",
      totalBefore: totalCell ? getComputedStyle(totalCell, "::before").content : "",
      statusBefore: statusCell ? getComputedStyle(statusCell, "::before").content : "",
    };
  });
  expect(quoteDetails768.theadWidth).toBeLessThanOrEqual(2);
  expect(quoteDetails768.firstColPos).toBe("static");
  expect(quoteDetails768.beforeContent).toContain("Work included");
  expect(quoteDetails768.totalBefore).toBe("none");
  expect(quoteDetails768.statusBefore).toBe("none");
  await assertNoHorizontalOverflow(page, "Maintenance issue & quotes @ 768x1024");
  await runWcag22Audit(page, "Maintenance issue & quotes @ 768x1024");

  // Print media restores native table layout on tablet.
  await page.emulateMedia({ media: "print" });
  await expect(quoteTable).toHaveCSS("display", "table");
  await page.emulateMedia({ media: "screen" });

  // 1024x768 with docked rail expanded (< 48rem / < 52rem container) stays 1-col & stacked; collapsing rail expands to 2-col & native table!
  await page.setViewportSize({ width: 1024, height: 768 });
  const rail = page.locator("aside.tablet-rail");
  if ((await rail.getAttribute("data-expanded")) !== "true") {
    await rail.getByRole("button", { name: "Expand navigation" }).click();
  }
  await expect(rail).toHaveAttribute("data-expanded", "true");
  expect(
    await issueGrid.evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length),
  ).toBe(1);
  await expect(quoteTable).toHaveCSS("display", "block");

  await rail.getByRole("button", { name: "Collapse navigation" }).click();
  await expect(rail).toHaveAttribute("data-expanded", "false");
  expect(
    await issueGrid.evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length),
  ).toBe(2);
  await expect(quoteTable).toHaveCSS("display", "table");
  await assertNoHorizontalOverflow(page, "Maintenance issue & quotes @ 1024x768 collapsed");

  // 3. By property operating report at 768x1024 caps sticky first column <= 34% of visible container width and shows scroll hint when overflowing.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/money?tab=reporting", { waitUntil: "networkidle" });
  const byPropertyRegion = page.getByRole("region", {
    name: "By property operating report",
    exact: true,
  });
  await expect(byPropertyRegion).toBeVisible();
  const reportMetrics = await byPropertyRegion.evaluate((el) => {
    const th = el.querySelector("tbody th");
    return {
      containerWidth: el.clientWidth,
      colWidth: th?.getBoundingClientRect().width ?? 999,
      scrollable: el.getAttribute("data-scrollable") === "true",
    };
  });
  expect(reportMetrics.colWidth).toBeLessThanOrEqual(reportMetrics.containerWidth * 0.34 + 2);
  if (reportMetrics.scrollable) {
    await expect(page.locator(".ui-table-scroll-hint").first()).toBeVisible();
  }
  await assertNoHorizontalOverflow(page, "Money reporting @ 768x1024");
});

test("UI-TABLET-001 Slice 3: tablet sticky InspectionWalkthroughBar, 2-col landscape observation cards, tablet StickyActionBar, and touch DisclosureHelp", async ({
  browser,
  page,
  request,
}) => {
  const f = await seedPortfolioData(request, "tablet-s3");
  const draft = await post<Schemas["ReportCommandResponse"]>(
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
          observations: [
            { itemName: "Sink faucet", conditionState: "not_tested", isCompleted: false },
            { itemName: "Range hood", conditionState: "not_tested", isCompleted: false },
          ],
        },
        {
          displayName: "Living Room",
          observations: [
            { itemName: "Window blinds", conditionState: "not_tested", isCompleted: false },
          ],
        },
      ],
    },
  );

  // 1. Draft inspection on portrait 768x1024: sticky walkthrough bar within 25% budget (topBarHeight=0), SC 2.4.11 focus-not-obscured.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto(`/inspections/${draft.id}`, { waitUntil: "networkidle" });
  const walkthrough = page.getByRole("region", { name: "Walkthrough controls", exact: true });
  await expect(walkthrough).toBeVisible();
  await expect(walkthrough).not.toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "sticky");
  const barMetrics768 = await page.evaluate(() => {
    const bar = document.querySelector<HTMLElement>(".inspection-walkthrough-bar");
    return {
      height: bar?.getBoundingClientRect().height ?? 999,
      cssVar: document.documentElement.style
        .getPropertyValue("--inspection-walkthrough-bar-height")
        .trim(),
    };
  });
  expect(barMetrics768.height).toBeLessThanOrEqual(1024 * 0.25 + 1);
  expect(barMetrics768.cssVar).toMatch(/^\d+px$/);
  await assertNoHorizontalOverflow(page, "Tablet inspection walkthrough @ 768x1024");
  await runWcag22Audit(page, "Tablet inspection walkthrough @ 768x1024");

  const firstObservation = page.getByRole("region", { name: "Sink faucet", exact: true });
  await page.evaluate(() => window.scrollTo(0, document.body.scrollHeight));
  await firstObservation.focus();
  await assertFocusNotObscured(page, "Tablet inspection observation focus @ 768x1024");

  // 2. Landscape 1024x768 with docked rail expanded still renders 2 observation columns, and inline Edit degrades walkthrough bar to static.
  await page.setViewportSize({ width: 1024, height: 768 });
  const rail = page.locator("aside.tablet-rail");
  if ((await rail.getAttribute("data-expanded")) !== "true") {
    await rail.getByRole("button", { name: "Expand navigation" }).click();
  }
  await expect(rail).toHaveAttribute("data-expanded", "true");
  const obsGridCols = await page
    .locator(".inspection-observation-grid")
    .first()
    .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
  expect(obsGridCols).toBe(2);

  await firstObservation.getByRole("button", { name: "Edit", exact: true }).click();
  await expect(walkthrough).toHaveAttribute("data-sticky-static", "true");
  await expect(walkthrough).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style
          .getPropertyValue("--inspection-walkthrough-bar-height")
          .trim(),
      ),
    )
    .toBe("");
  await firstObservation.getByRole("button", { name: "Cancel", exact: true }).click();
  await expect(walkthrough).not.toHaveAttribute("data-sticky-static", "true");

  // Short tablet viewport (1024x500) degrades walkthrough bar cleanly to static.
  await page.setViewportSize({ width: 1024, height: 500 });
  await expect(walkthrough).toHaveAttribute("data-sticky-static", "true");

  // 3. Full-page form StickyActionBar at 768x1024: sticky, publishes --active-sticky-bar-height, SC 2.4.11 Tab check, 200% zoom 0px overflow.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.goto("/tasks?workflow=task.create", { waitUntil: "networkidle" });
  const stickyBar = page.locator('.ui-sticky-action-bar[data-sticky-scope="page"]').first();
  await expect(stickyBar).toBeVisible();
  await expect(stickyBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(stickyBar).toHaveCSS("position", "sticky");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toMatch(/^\d+px$/);
  for (let step = 0; step < 8; step += 1) {
    await page.keyboard.press("Tab");
    await assertFocusNotObscured(page, `Tablet task.create Tab #${step + 1} @ 768x1024`);
  }
  await assertNoHorizontalOverflow(page, "Tablet task.create form @ 768x1024");
  await runWcag22Audit(page, "Tablet task.create form @ 768x1024");
  try {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "200%";
    });
    await assertNoHorizontalOverflow(page, "Tablet task.create form @ 200% zoom 768x1024");
  } finally {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "";
    });
  }

  // 4. Touch-enabled tablet context (hasTouch: true): DisclosureHelp tap-to-open, tap-to-close, outside tap, Escape, >=44x44px, no left-edge clip.
  const touchContext = await browser.newContext({
    viewport: { width: 768, height: 1024 },
    hasTouch: true,
    extraHTTPHeaders: { Origin: ORIGIN },
  });
  try {
    const touchPage = await touchContext.newPage();
    await touchPage.goto(`${ORIGIN}/properties`, { waitUntil: "networkidle" });
    const helpWrapper = touchPage.locator(".filter-label > .home-disclosure-help").first();
    const helpBtn = helpWrapper.locator("button");
    const tooltip = helpWrapper.getByRole("tooltip");
    await expect(helpBtn).toBeVisible();

    const btnBox = await helpBtn.boundingBox();
    expect(btnBox?.width ?? 0).toBeGreaterThanOrEqual(44);
    expect(btnBox?.height ?? 0).toBeGreaterThanOrEqual(44);

    // Tap 1 opens tooltip without clipping off the left edge.
    await helpBtn.tap();
    await expect(helpBtn).toHaveAttribute("aria-expanded", "true");
    await expect(tooltip).toBeVisible();
    const tipBox = await tooltip.boundingBox();
    expect(tipBox?.x ?? -1).toBeGreaterThanOrEqual(0);
    expect((tipBox?.x ?? 0) + (tipBox?.width ?? 0)).toBeLessThanOrEqual(768);

    // Tap 2 closes tooltip immediately even while button stays focused.
    await helpBtn.tap();
    await expect(helpBtn).toHaveAttribute("aria-expanded", "false");
    await expect(tooltip).toBeHidden();

    // Tap 3 reopens cleanly, then outside tap dismisses.
    await helpBtn.tap();
    await expect(tooltip).toBeVisible();
    await touchPage.getByRole("heading", { name: "Properties", exact: true }).tap();
    await expect(helpBtn).toHaveAttribute("aria-expanded", "false");
    await expect(tooltip).toBeHidden();

    // Tap opens, Escape closes cleanly.
    await helpBtn.tap();
    await expect(tooltip).toBeVisible();
    await touchPage.keyboard.press("Escape");
    await expect(helpBtn).toHaveAttribute("aria-expanded", "false");
    await expect(tooltip).toBeHidden();

    // Tap opens, keyboard Tab moving focus to another control closes tooltip and resets aria-expanded.
    await helpBtn.tap();
    await expect(helpBtn).toHaveAttribute("aria-expanded", "true");
    await expect(tooltip).toBeVisible();
    await touchPage.keyboard.press("Tab");
    await expect(helpBtn).not.toBeFocused();
    await expect(helpBtn).toHaveAttribute("aria-expanded", "false");
    await expect(tooltip).toBeHidden();
  } finally {
    await touchContext.close();
  }
});

test("UI-TABLET-001 Slice 4: orientation-aware tablet Home split, balanced filter grids, and full tablet device matrix in Light & Dark themes", async ({
  page,
  request,
}) => {
  await seedPortfolioData(request, "tablet-s4");

  // 1. Portrait tablet (768x1024 and 820x1180): quick-jump strip visible (>=44px), uncapped full-width work queue, 2-col filter grid.
  for (const vp of [
    { width: 768, height: 1024 },
    { width: 820, height: 1180 },
  ]) {
    await page.setViewportSize(vp);
    await page.goto("/home", { waitUntil: "networkidle" });
    const jumpStrip = page.getByRole("navigation", { name: "Jump to Home section", exact: true });
    await expect(jumpStrip).toBeVisible();
    const firstJumpBox = await jumpStrip.getByRole("link").first().boundingBox();
    expect(firstJumpBox?.height ?? 0).toBeGreaterThanOrEqual(44);

    const workMaxH = await page
      .locator(".home-work")
      .evaluate((el) => getComputedStyle(el).maxHeight);
    expect(workMaxH).toBe("none");

    await page.getByRole("button", { name: /^Filters/ }).click();
    const filterCols = await page
      .locator(".home-filter-fields")
      .evaluate((el) => getComputedStyle(el).gridTemplateColumns.split(" ").length);
    expect(filterCols).toBe(2);
    await assertNoHorizontalOverflow(page, `Tablet portrait Home @ ${vp.width}x${vp.height}`);
    await runWcag22Audit(page, `Tablet portrait Home @ ${vp.width}x${vp.height}`);
  }

  // 2. Landscape wide tablet (1024x768 rail collapsed & 1180x820 rail expanded): asymmetric 2-col split, capped scrollable .home-work, jump strip hidden.
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/home", { waitUntil: "networkidle" });
  const rail = page.locator("aside.tablet-rail");
  if ((await rail.getAttribute("data-expanded")) === "true") {
    await rail.getByRole("button", { name: "Collapse navigation" }).click();
  }
  await expect(rail).toHaveAttribute("data-expanded", "false");
  for (const cfg of [
    { width: 1024, height: 768, expanded: false },
    { width: 1180, height: 820, expanded: true },
  ]) {
    await page.setViewportSize({ width: cfg.width, height: cfg.height });
    const curExpanded = (await rail.getAttribute("data-expanded")) === "true";
    if (curExpanded !== cfg.expanded) {
      await rail
        .getByRole("button", { name: cfg.expanded ? "Expand navigation" : "Collapse navigation" })
        .click();
    }
    await expect(rail).toHaveAttribute("data-expanded", cfg.expanded ? "true" : "false");
    await expect(
      page.getByRole("navigation", { name: "Jump to Home section", exact: true }),
    ).toBeHidden();

    const splitMetrics = await page.evaluate(() => {
      const work = document.querySelector<HTMLElement>(".home-work");
      const side = document.querySelector<HTMLElement>(".home-side");
      const scrollList = document.querySelector<HTMLElement>(
        ".home-work .ui-region > div[aria-busy]",
      );
      if (!work || !side) return null;
      const wr = work.getBoundingClientRect();
      const sr = side.getBoundingClientRect();
      return {
        workLeft: wr.left,
        sideLeft: sr.left,
        topDelta: Math.abs(wr.top - sr.top),
        workMaxHeight: getComputedStyle(work).maxHeight,
        sideDisplay: getComputedStyle(side).display,
        listOverflowY: scrollList ? getComputedStyle(scrollList).overflowY : "",
      };
    });
    expect(splitMetrics).not.toBeNull();
    expect(splitMetrics!.sideLeft).toBeGreaterThan(splitMetrics!.workLeft + 200);
    expect(splitMetrics!.topDelta).toBeLessThanOrEqual(4);
    expect(splitMetrics!.workMaxHeight).not.toBe("none");
    expect(splitMetrics!.sideDisplay).toBe("flex");
    expect(splitMetrics!.listOverflowY).toBe("auto");
    await assertNoHorizontalOverflow(page, `Tablet landscape Home @ ${cfg.width}x${cfg.height}`);
    await runWcag22Audit(page, `Tablet landscape Home @ ${cfg.width}x${cfg.height}`);
  }

  // Collapse the rail cleanly before testing portrait rotation continuity so overlay scrim is closed.
  if ((await rail.getAttribute("data-expanded")) === "true") {
    await rail.getByRole("button", { name: "Collapse navigation" }).click();
  }
  await expect(rail).toHaveAttribute("data-expanded", "false");

  // Dark theme WCAG 2.2 AA & 0px overflow check at 1024x768 and 768x1024.
  await page.evaluate(async () => {
    document.documentElement.dataset.theme = "dark";
    await Promise.all(
      document
        .getAnimations()
        .filter((animation) => animation instanceof CSSTransition)
        .map((transition) => transition.finished),
    );
  });
  for (const vp of [
    { width: 768, height: 1024 },
    { width: 1024, height: 768 },
  ]) {
    await page.setViewportSize(vp);
    await assertNoHorizontalOverflow(page, `Tablet Home Dark @ ${vp.width}x${vp.height}`);
    await runWcag22Audit(page, `Tablet Home Dark @ ${vp.width}x${vp.height}`);
  }
  await page.evaluate(() => {
    delete document.documentElement.dataset.theme;
  });

  // 3. Rotation continuity: opening Home filters and changing Upcoming horizon preserves open state across 768x1024 <-> 1024x768.
  await page.setViewportSize({ width: 768, height: 1024 });
  await page.getByRole("button", { name: /^Filters/ }).click();
  await expect(page.locator("#home-filters")).toBeVisible();
  await page.getByRole("combobox", { name: "Upcoming horizon", exact: true }).selectOption("30");
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(page.locator("#home-filters")).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Upcoming horizon", exact: true })).toHaveValue(
    "30",
  );

  // 4. Balanced tablet directory & collection filter grids on /properties, /leasing, /home/collections/waiting (preserving checkboxes & zero overflow).
  for (const route of [
    { url: "/properties", selector: ".read-filters:not(.money-period-filter)" },
    { url: "/leasing", selector: ".lease-directory-filters" },
    { url: "/home/collections/waiting", selector: ".home-collection-filters" },
  ]) {
    await page.setViewportSize({ width: 768, height: 1024 });
    await page.goto(route.url, { waitUntil: "networkidle" });
    const filterDisplay = await page
      .locator(route.selector)
      .first()
      .evaluate((el) => getComputedStyle(el).display);
    expect(filterDisplay, `${route.url} filter display @ 768x1024`).toBe("grid");
    const checkboxWidths = await page
      .locator(`${route.selector} input[type="checkbox"]`)
      .evaluateAll((els) => els.map((el) => el.getBoundingClientRect().width));
    for (const w of checkboxWidths) {
      expect(w, `${route.url} checkbox must not stretch to 100%`).toBeLessThanOrEqual(48);
    }
    await assertNoHorizontalOverflow(page, `${route.url} @ 768x1024`);
    await runWcag22Audit(page, `${route.url} @ 768x1024`);
  }
});
