import { expect, test } from "@playwright/test";
import type { components } from "@epm/contracts/generated";

test("hosted sidebar shows external Google Form links for feedback and invite requests", async ({
  page,
}) => {
  await page.goto("/home");
  await expect(page.getByRole("link", { name: "Send feedback", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Request invite", exact: true })).toHaveCount(0);
  await page.route("**/money?tab=expenses", async (route) => {
    const response = await route.fetch();
    const html = (await response.text()).replace(/<meta\b[^>]*name="epm-deployment"[^>]*>/, "");
    await route.fulfill({
      response,
      body: html.replace("<head>", '<head><meta name="epm-deployment" content="hosted_managed">'),
    });
  });
  await page.route("**/api/hosted/session", (route) =>
    route.fulfill({
      json: {
        identity: "test-operator",
        sessionId: "test-feedback-session",
        expiresAt: Date.now() + 3600000,
        renewAfter: Date.now() + 1800000,
        csrfToken: "feedback-test-csrf",
        supportContact: null,
        capabilities: ["records.read", "records.write"],
      },
    }),
  );
  const feedbackFormUrl = "https://docs.google.com/forms/d/e/1FAIpQLScFeedbackFormId/viewform";
  const inviteRequestUrl = "https://docs.google.com/forms/d/e/1FAIpQLScInviteFormId/viewform";
  await page.route("**/api/operator/feedback", async (route) => {
    await route.fulfill({ json: { feedbackFormUrl, inviteRequestUrl } });
  });
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/money?tab=expenses");
  const desktopFeedback = page.getByRole("link", { name: "Send feedback", exact: true });
  const desktopInvite = page.getByRole("link", { name: "Request invite", exact: true });
  await expect(desktopFeedback).toHaveAttribute("href", feedbackFormUrl);
  await expect(desktopFeedback).toHaveAttribute("target", "_blank");
  await expect(desktopInvite).toHaveAttribute("href", inviteRequestUrl);
  await expect(desktopInvite).toHaveAttribute("target", "_blank");

  await page.setViewportSize({ width: 390, height: 844 });
  // Routine outer hosted-session-banner collapses on mobile; links & sign-out live in More sheet.
  await expect(page.locator(".hosted-session-banner")).toBeHidden();
  await page.getByRole("button", { name: "More", exact: true }).click();
  const moreDialog = page.getByRole("dialog", { name: "More" });
  await expect(moreDialog).toBeVisible();
  const feedbackLink = moreDialog.getByRole("link", { name: "Send feedback", exact: true });
  const inviteLink = moreDialog.getByRole("link", { name: "Request invite", exact: true });
  await expect(feedbackLink).toHaveAttribute("href", feedbackFormUrl);
  await expect(feedbackLink).toHaveAttribute("target", "_blank");
  await expect(inviteLink).toHaveAttribute("href", inviteRequestUrl);
  await expect(inviteLink).toHaveAttribute("target", "_blank");

  // Opening "Security & devices" focuses Close security and dismisses cleanly on mobile.
  await moreDialog.getByRole("button", { name: "Security & devices", exact: true }).click();
  const securitySection = page.getByRole("region", { name: "Security", exact: true });
  await expect(securitySection).toBeVisible();
  const closeSecurity = securitySection.getByRole("button", {
    name: "Close security",
    exact: true,
  });
  await expect(closeSecurity).toBeFocused();
  await closeSecurity.click();
  await expect(securitySection).toHaveCount(0);
  await expect(page.locator(".hosted-session-banner")).toBeHidden();

  await page.getByRole("button", { name: "More", exact: true }).click();
  await page
    .getByRole("dialog", { name: "More" })
    .getByRole("button", { name: "Sign out this device", exact: true })
    .click();
  await expect(page.getByRole("dialog", { name: "Confirm sign-out" })).toContainText(
    "This ends workspace access in this browser.",
  );
});

test("Home defers the packaged Money workspace until navigation", async ({ page }) => {
  const moneyChunk = /\/assets\/money-[0-9a-f]+\.js$/;
  const homeRequests: string[] = [];
  page.on("request", (request) => homeRequests.push(request.url()));
  await page.goto("/home");
  await expect(page.getByRole("heading", { name: "Your day, in view", exact: true })).toBeVisible();
  expect(homeRequests.some((url) => moneyChunk.test(url))).toBe(false);

  const [chunk] = await Promise.all([
    page.waitForResponse((response) => moneyChunk.test(response.url())),
    page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("link", { name: "Money", exact: true })
      .click(),
  ]);
  expect(chunk.ok()).toBe(true);
  await expect(page.getByRole("heading", { name: "Money", exact: true })).toBeVisible();
});

test("system appearance is the default and explicit settings override it", async ({ page }) => {
  await page.emulateMedia({ colorScheme: "dark" });
  // Older versions stored the rendered theme even without an explicit selection.
  await page.addInitScript(() => localStorage.setItem("epm.appearance", "light"));
  await page.goto("/settings/navigation");
  const html = page.locator("html");
  const system = page.getByRole("radio", { name: "Use system appearance" });
  await expect(system).toBeChecked();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await page.emulateMedia({ colorScheme: "light" });
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.getByRole("radio", { name: "Dark", exact: true }).check();
  await page.reload();
  await expect(html).toHaveAttribute("data-theme", "dark");
  await expect(page.getByRole("radio", { name: "Dark", exact: true })).toBeChecked();
  await system.check();
  await expect(html).toHaveAttribute("data-theme", "light");
  await page.emulateMedia({ colorScheme: "dark" });
  await page.reload();
  await expect(system).toBeChecked();
  await expect(html).toHaveAttribute("data-theme", "dark");
});

test("brand follows the selected appearance on desktop and mobile after reload", async ({
  page,
}) => {
  await page.goto("/settings/navigation");
  for (const appearance of ["Dark", "Light"] as const) {
    await page.getByRole("radio", { name: appearance, exact: true }).check();
    for (const reload of [false, true]) {
      if (reload) await page.reload();
      for (const width of [1280, 390]) {
        await page.setViewportSize({ width, height: 900 });
        const brand = page.locator("img.workspace-brand:visible");
        await expect(brand).toHaveCount(1);
        await expect(brand).toBeVisible();
        await expect
          .poll(() => brand.evaluate((image) => (image as HTMLImageElement).currentSrc))
          .toMatch(new RegExp(`stedana-logo-${appearance.toLowerCase()}[^/]*\\.png$`));
        await expect
          .poll(() => brand.evaluate((image) => (image as HTMLImageElement).naturalWidth))
          .toBeGreaterThan(0);
      }
    }
  }
});

test("sidebar navigation keeps the viewport and shell position stable", async ({ page }) => {
  await page.goto("/properties");
  await expect(page.getByRole("heading", { name: "Properties", exact: true })).toBeVisible();
  await page.evaluate(() => window.scrollTo(0, 0));
  const initial = await page.locator(".ui-brand").boundingBox();
  const nav = page.getByRole("navigation", { name: "Primary navigation" });
  const labels = await nav.getByRole("link").allTextContents();
  expect(labels.indexOf("Tenants")).toBe(labels.indexOf("Owners") + 1);
  await expect(nav.getByRole("link", { name: "Tenants", exact: true })).toHaveAttribute(
    "href",
    "/tenants",
  );
  for (const name of ["Owners", "Tenants", "Leasing", "Properties"]) {
    await nav.getByRole("link", { name, exact: true }).click();
    await expect(page.getByRole("heading", { name, level: 2, exact: true })).toBeVisible();
    await expect(page.locator("#workspace-content")).toBeFocused();
    expect(await page.evaluate(() => window.scrollY)).toBe(0);
    const current = await page.locator(".ui-brand").boundingBox();
    expect(current).toEqual(initial);
  }
});

test("Settings and live workspace/backup status sit at the sidebar bottom", async ({ page }) => {
  await page.route("**/api/workspace/backup-status", (route) =>
    route.fulfill({ json: { lastSuccessAt: "2026-10-14T15:10:00Z", needsAttention: false } }),
  );
  await page.goto("/properties");
  const footer = page.locator(".sidebar-footer");
  await expect(footer.getByRole("link", { name: "Settings", exact: true })).toBeVisible();
  await expect(footer).toContainText("Local workspace connected.");
  await expect(footer).toContainText("Last backup");
  await expect(footer.locator("time")).toHaveAttribute("datetime", "2026-10-14T15:10:00Z");
  const more = await page.locator(".wide-nav").boundingBox();
  const bottom = await footer.boundingBox();
  expect(bottom!.y).toBeGreaterThanOrEqual(more!.y + more!.height);
  expect(bottom!.y + bottom!.height).toBeLessThanOrEqual(page.viewportSize()!.height);
  await footer.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page).toHaveURL(/\/settings$/);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "More", exact: true }).click();
  const moreSheet = page.getByRole("dialog", { name: "More" });
  await expect(moreSheet.getByRole("link", { name: "Settings", exact: true })).toBeVisible();
  await expect(moreSheet).toContainText("Local workspace connected.");
  await expect(moreSheet).toContainText("Last backup");
});

test("More appears only for overflow and reveals a scrollable remaining menu", async ({ page }) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  await page.goto("/properties");
  const menu = page.locator(".wide-nav");
  const primary = menu.getByRole("navigation", { name: "Primary navigation" });
  await expect(primary.getByRole("link")).toHaveCount(8);
  await expect(menu.locator(".more-destinations")).toHaveCount(0);

  await page.setViewportSize({ width: 1280, height: 450 });
  const more = menu.locator(".more-destinations");
  await expect(more).toBeVisible();
  const count = await primary.getByRole("link").count();
  expect(count).toBeLessThan(8);
  await more.locator("summary").focus();
  await page.keyboard.press("Enter");
  const remaining = more.getByRole("navigation", { name: "Hidden destinations" });
  await expect(remaining.getByRole("link")).toHaveCount(8 - count);
  expect(await remaining.evaluate((element) => element.scrollHeight > element.clientHeight)).toBe(
    true,
  );
  const settings = await page.locator(".sidebar-footer").boundingBox();
  const remainingBox = await remaining.boundingBox();
  expect(remainingBox!.y + remainingBox!.height).toBeLessThanOrEqual(settings!.y);
  await remaining.getByRole("link", { name: "Providers", exact: true }).click();
  await expect(page).toHaveURL(/\/providers$/);

  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(primary.getByRole("link")).toHaveCount(8);
  await expect(menu.locator(".more-destinations")).toHaveCount(0);
});

test("sidebar distinguishes no backup, attention and unavailable status", async ({ page }) => {
  for (const state of ["none", "attention", "unavailable"] as const) {
    await page.route("**/api/workspace/backup-status", (route) =>
      state === "unavailable"
        ? route.fulfill({ status: 503, json: { detail: "Unavailable" } })
        : route.fulfill({ json: { lastSuccessAt: null, needsAttention: state === "attention" } }),
    );
    await page.goto("/properties");
    await expect(page.locator(".sidebar-status")).toContainText(
      state === "none"
        ? "No successful backup yet"
        : state === "attention"
          ? "Backup needs attention"
          : "Backup status unavailable",
    );
    await page.unroute("**/api/workspace/backup-status");
  }
});

test("preferences persist through reload, hiding and reordering keep contextual routes reachable", async ({
  page,
}) => {
  await page.goto("/settings/navigation");
  await page.getByRole("radio", { name: "Dark", exact: true }).check();
  await page.reload();
  await expect(page.getByRole("radio", { name: "Dark", exact: true })).toBeChecked();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("checkbox", { name: "Owners", exact: true }).uncheck();
  await page.getByRole("button", { name: "Move Providers up", exact: true }).click();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "dark");
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  await page.reload();
  await expect(page.getByRole("radio", { name: "Dark", exact: true })).toBeChecked();
  const order = await page.locator("fieldset ol li").allTextContents();
  expect(order.findIndex((text) => text.includes("Providers"))).toBe(
    order.findIndex((text) => text.includes("Maintenance")) - 1,
  );
  await expect(
    page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("link", { name: "Owners", exact: true }),
  ).toHaveCount(0);
  await page.getByText("More", { exact: true }).first().click();
  await page
    .getByRole("navigation", { name: "Hidden destinations" })
    .getByRole("link", { name: "Owners" })
    .press("Enter");
  await expect(page).toHaveURL(/\/owners$/);
  await page.goto(
    "/money?tab=reports&ownerId=00000000-0000-4000-8000-000000000001&receivedFrom=2026-02-01&receivedTo=2026-02-28",
  );
  await page.getByRole("button", { name: "Remove owner filter" }).click();
  await expect(page).toHaveURL("/money?tab=reports&receivedFrom=2026-02-01&receivedTo=2026-02-28");
  await page.goto("/settings");
  await page.getByRole("button", { name: "Restore defaults" }).click();
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  await expect(page.locator("html")).toHaveAttribute("data-theme", "light");
});

test("missing destination capability omits navigation and explains direct access", async ({
  page,
}) => {
  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    const bootstrap = (await response.json()) as components["schemas"]["BootstrapResponse"];
    await route.fulfill({ json: { ...bootstrap, capabilities: [] } });
  });
  await page.goto("/owners");
  await expect(page.getByRole("heading", { name: "Page unavailable" })).toBeVisible();
  await expect(
    page
      .getByRole("navigation", { name: "Primary navigation" })
      .getByRole("link", { name: "Owners" }),
  ).toHaveCount(0);
  await page.getByRole("link", { name: "Return Home" }).click();
  await expect(page).toHaveURL(/\/home$/);
});

test("stale preferences preserve choices and require current revision before saving", async ({
  page,
}) => {
  await page.goto("/settings");
  await page.getByRole("radio", { name: "Dark", exact: true }).check();
  const concurrentStatus = await page.evaluate(async () => {
    const current = (await (
      await fetch("/api/operator/preferences")
    ).json()) as components["schemas"]["PreferenceResponse"];
    const result = await fetch("/api/operator/preferences", {
      method: "PUT",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        appearance: current.appearance,
        destinationOrder: current.destinationOrder,
        hiddenDestinationIds: current.hiddenDestinationIds,
        expectedRevision: current.revision,
        idempotencyKey: crypto.randomUUID(),
      }),
    });
    return result.status;
  });
  expect(concurrentStatus).toBe(200);
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(
    page.getByText("Preferences changed in another window.", { exact: false }),
  ).toBeVisible();
  await expect(page.getByRole("radio", { name: "Dark", exact: true })).toBeChecked();
  await expect(page.getByRole("button", { name: "Save preferences", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Load current preferences" }).click();
  await expect(page.getByRole("button", { name: "Save preferences", exact: true })).toBeEnabled();
});

test("unknown save outcomes retry only explicitly with the original request", async ({ page }) => {
  const bodies: string[] = [];
  await page.route("**/api/operator/preferences", async (route) => {
    bodies.push(route.request().postData() ?? "");
    if (bodies.length === 1) {
      const committed = await route.fetch();
      expect(committed.status()).toBe(200);
      await route.abort();
    } else await route.continue();
  });
  await page.goto("/settings");
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(page.getByRole("button", { name: "Retry save" })).toBeVisible();
  expect(bodies).toHaveLength(1);
  await page.getByRole("button", { name: "Retry save" }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  expect(bodies).toHaveLength(2);
  expect(bodies[1]).toBe(bodies[0]);
});

test("narrow navigation, keyboard operation, nested history and unsupported sections", async ({
  page,
  request,
}) => {
  const created = await request.post("/api/properties", {
    headers: { Origin: "http://127.0.0.1:18744" },
    data: {
      displayName: "Narrow navigation home",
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
  expect(created.ok(), await created.text()).toBe(true);
  const property = (await created.json()) as components["schemas"]["PropertyMutationResponse"];
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/home");
  const bottomNav = page.getByRole("navigation", { name: "Primary navigation" });
  await expect(bottomNav.getByRole("link")).toHaveText([
    "Home",
    "Properties",
    "Money",
    "Maintenance",
  ]);
  const propertiesTab = bottomNav.getByRole("link", { name: "Properties", exact: true });
  await propertiesTab.focus();
  await page.keyboard.press("Enter");
  await expect(page).toHaveURL(/\/properties$/);

  // More sheet provides remaining destinations and closes automatically on navigation.
  const moreButton = bottomNav.getByRole("button", { name: "More", exact: true });
  await moreButton.click();
  const moreDialog = page.getByRole("dialog", { name: "More" });
  await expect(moreDialog).toBeVisible();
  await moreDialog.getByRole("link", { name: "Owners", exact: true }).click();
  await expect(page).toHaveURL(/\/owners$/);
  await expect(moreDialog).toHaveCount(0);

  await page.goto(`/properties/${property.id}/units`);
  const sections = page.getByRole("navigation", { name: "property sections", exact: true });
  await sections.getByRole("link", { name: "Overview", exact: true }).click();
  await expect(page).toHaveURL(`/properties/${property.id}/overview`);
  await page.goBack();
  await expect(page).toHaveURL(`/properties/${property.id}/units`);
  await page.reload();
  await expect(
    page.getByRole("heading", { name: property.displayName, exact: true }),
  ).toBeVisible();
  await expect(
    sections.getByRole("link", { name: "Occupancy & availability", exact: true }),
  ).toHaveAttribute("aria-current", "page");
  await expect(page.getByRole("region", { name: "Property home", exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  const unsupported = await page.goto("/settings/unsupported");
  expect(unsupported?.status()).toBe(404);
  await page.goto("/settings/ai");
  await expect(page.getByRole("heading", { name: "Built-in AI assistance" })).toBeVisible();
});

test("tablet collapsible rail opens as overlay at 768x1024 and docked at 1024x768 with reload persistence", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1024, height: 768 });
  await page.goto("/home");
  const rail = page.locator("aside.tablet-rail");
  await expect(rail).toBeVisible();
  await expect(rail).toHaveAttribute("data-expanded", "false");
  await expect(rail).not.toHaveAttribute("data-overlay", "true");

  await rail.getByRole("button", { name: "Expand navigation" }).click();
  await expect(rail).toHaveAttribute("data-expanded", "true");
  await page.reload();
  await expect(rail).toHaveAttribute("data-expanded", "true");

  // Switching to portrait tablet (768x1024) uses overlay mode without crushing workspace-body.
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(rail).toHaveAttribute("data-overlay", "true");
  await expect(rail).toHaveAttribute("data-expanded", "true");
  const bodyExpanded = await page.locator(".workspace-body").boundingBox();
  await page.keyboard.press("Escape");
  await expect(rail).toHaveAttribute("data-expanded", "false");
  await expect(rail.getByRole("button", { name: "Expand navigation" })).toBeFocused();
  const bodyCollapsed = await page.locator(".workspace-body").boundingBox();
  expect(Math.abs((bodyExpanded?.width ?? 0) - (bodyCollapsed?.width ?? 0))).toBeLessThanOrEqual(1);
  expect(bodyExpanded?.width ?? 0).toBeGreaterThan(600);
});

test("mobile bottom bar reflects saved navigation order and keeps hidden destinations in More", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/settings/navigation");
  const bottomNav = page.getByRole("navigation", { name: "Primary navigation" });
  await expect(bottomNav.getByRole("link")).toHaveText([
    "Home",
    "Properties",
    "Money",
    "Maintenance",
  ]);
  // Reordering moves Owners to top of non-fixed order -> bottom bar follows saved custom order.
  await page.getByRole("button", { name: "Move Owners up", exact: true }).click();
  await page.getByRole("checkbox", { name: "Tenants", exact: true }).uncheck();
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  await expect(bottomNav.getByRole("link")).toHaveText(["Home", "Owners", "Properties", "Leasing"]);

  // Hidden destination (Tenants) stays reachable inside More -> Hidden destinations.
  await bottomNav.getByRole("button", { name: "More", exact: true }).click();
  const moreDialog = page.getByRole("dialog", { name: "More" });
  await moreDialog.locator("summary", { hasText: "Hidden destinations" }).click();
  await expect(
    moreDialog
      .getByRole("navigation", { name: "Hidden destinations" })
      .getByRole("link", { name: "Tenants", exact: true }),
  ).toBeVisible();
  await page.keyboard.press("Escape");

  // Restore defaults so subsequent tests see clean navigation order.
  await page.getByRole("button", { name: "Restore defaults" }).click();
  await page.getByRole("button", { name: "Save preferences", exact: true }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  await expect(bottomNav.getByRole("link")).toHaveText([
    "Home",
    "Properties",
    "Money",
    "Maintenance",
  ]);

  // Under 200% root font-size zoom at 320x568, mobile top/bottom bars never overflow or overlap.
  await page.setViewportSize({ width: 320, height: 568 });
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  const tabBoxes = await bottomNav.locator(".mobile-bottom-tab").evaluateAll((elements) =>
    elements.map((el) => {
      const rect = el.getBoundingClientRect();
      return { left: rect.left, right: rect.right, width: rect.width, height: rect.height };
    }),
  );
  expect(tabBoxes).toHaveLength(5);
  for (let i = 0; i < tabBoxes.length; i += 1) {
    expect(tabBoxes[i].left).toBeGreaterThanOrEqual(0);
    expect(tabBoxes[i].right).toBeLessThanOrEqual(320.5);
    expect(tabBoxes[i].height).toBeGreaterThanOrEqual(44);
    if (i > 0) expect(tabBoxes[i].left).toBeGreaterThanOrEqual(tabBoxes[i - 1].right - 0.5);
  }
});
