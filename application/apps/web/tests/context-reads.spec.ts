import { expect, test, type APIRequestContext } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";

type Schema = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

test("property leases group drafts by rental with bounded pages and contextual creation", async ({
  page,
  request,
}, testInfo) => {
  const created = await request.post("/api/properties", {
    data: {
      displayName: "Lease groups office",
      addressLine1: "10 Maple Street",
      city: "Portland",
      region: "OR",
      postalCode: "97201",
      countryCode: "US",
      propertyType: "office",
      inventoryLayout: "office_suites",
      spaces: [{ displayName: "Suite A" }, { displayName: "Suite B" }],
      ownerships: [{ ownerKind: "local_operator" }],
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const property = (await created.json()) as Schema["PropertyMutationResponse"];
  const tenantResponse = await request.post("/api/tenants", {
    data: {
      partyKind: "individual",
      displayName: "Lease group tenant",
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(tenantResponse.ok(), await tenantResponse.text()).toBeTruthy();
  const tenant = (await tenantResponse.json()) as Schema["TenantMutationResponse"];
  const leaseIds = new Set<string>();
  const latestDrafts = new Map<string, string>();
  for (let index = 0; index < 12; index++) {
    const response = await request.post("/api/leases", {
      data: {
        spaceId: property.spaces[index % 2].id,
        leaseKind: "commercial",
        contractStartsOn: property.effectiveLocalDate,
        occupancyStartsOn: property.effectiveLocalDate,
        initialTerm: {
          baseRentMinor: 100000,
          currencyCode: "USD",
          paymentFrequency: "monthly",
          paymentDueDay: 1,
          agreedSecurityDepositMinor: 0,
        },
        participants: [{ tenantPartyId: tenant.id, participantRole: "business_signatory" }],
        expectedLeaseRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    const lease = (await response.json()) as Schema["LeaseMutationResponse"];
    leaseIds.add(lease.id);
    latestDrafts.set(lease.spaceId, lease.id);
  }
  await page.goto(`/properties/${property.id}/leases`);
  const section = page.getByRole("region", { name: "Leases section", exact: true });
  await expect(section).toContainText("12 matching leases");
  await expect(section).toContainText(
    "More leases may appear under the same rental unit on the next page.",
  );
  await expect(section).not.toContainText("agreements");
  await expect(section.getByRole("checkbox", { name: "Current leases only" })).not.toBeChecked();
  const links = section.getByRole("link", { name: "View lease", exact: true });
  await expect(links).toHaveCount(10);
  const firstPage = await links.evaluateAll((items) =>
    items.map((item) => item.getAttribute("href")),
  );
  for (const unit of property.spaces) {
    const group = section.getByRole("region", {
      name: `Leases for ${unit.displayName}`,
      exact: true,
    });
    await expect(group.getByRole("link", { name: "Continue draft", exact: true })).toHaveAttribute(
      "href",
      `/leases/${latestDrafts.get(unit.id)}`,
    );
    await expect(group).toContainText("Lease group tenant");
    await expect(group).not.toContainText(unit.id);
  }
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await section.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      );
      await page.screenshot({
        path: testInfo.outputPath(`property-leases-${theme}-${width}.png`),
        fullPage: true,
      });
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
  }
  await section.getByRole("button", { name: "Next leases", exact: true }).click();
  await expect(links).toHaveCount(2);
  const secondPage = await links.evaluateAll((items) =>
    items.map((item) => item.getAttribute("href")),
  );
  expect(new Set([...firstPage, ...secondPage])).toEqual(
    new Set([...leaseIds].map((id) => `/leases/${id}`)),
  );
  const scopeHistoryLength = await page.evaluate(() => history.length);
  await section.getByRole("checkbox", { name: "Current leases only" }).click();
  expect(await page.evaluate(() => history.length)).toBe(scopeHistoryLength);
  await expect(section.getByRole("checkbox", { name: "Current leases only" })).toBeChecked();
  await expect(section).toContainText("0 matching leases");
  await expect(links).toHaveCount(0);
  const firstGroup = section.getByRole("region", {
    name: `Leases for ${property.spaces[0].displayName}`,
    exact: true,
  });
  await firstGroup.getByText("Other drafts", { exact: true }).click();
  await expect(firstGroup.getByRole("link", { name: "View all 6 drafts" })).toBeVisible();
  await firstGroup.getByRole("button", { name: "Start another draft" }).click();
  await expect(page).toHaveURL(`/leasing?workflow=lease.create&spaceId=${property.spaces[0].id}`);
});

test("property overview shares review cards, puts them first and identifies suites", async ({
  page,
  request,
}) => {
  const created = await request.post("/api/properties", {
    data: {
      displayName: "Review cards office",
      addressLine1: "10 Maple Street",
      city: "Portland",
      region: "OR",
      postalCode: "97201",
      countryCode: "US",
      propertyType: "office",
      inventoryLayout: "office_suites",
      spaces: [{ displayName: "Suite 201" }, { displayName: "Suite 202" }],
      ownerships: [{ ownerKind: "local_operator" }],
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(created.ok(), await created.text()).toBeTruthy();
  const item = (await created.json()) as Schema["PropertyMutationResponse"];
  await page.goto(`/properties/${item.id}/overview`);
  const section = page.getByRole("region", { name: "Information review section", exact: true });
  await expect(
    section.getByRole("heading", { name: "Information review", exact: true }),
  ).toHaveCount(0);
  const overviewSections = page.locator(".property-workspace-content > .context-section");
  await expect
    .poll(() => overviewSections.evaluateAll((sections) => sections.map((item) => item.id)))
    .toEqual(["coverage", "relationships", "tasks", "maintenance", "concerns"]);
  await expect(
    page.getByRole("region", { name: "Maintenance section", exact: true }).getByRole("link", {
      name: "Record maintenance review",
    }),
  ).toHaveAttribute("href", `/coverage/property/${item.id}/maintenance`);
  const cards = section.getByRole("listitem");
  await expect(cards).toHaveCount(3);
  await expect(cards.first()).toContainText("Missing required information");
  await expect(section).toContainText("3 items need review");
  for (const suite of ["Suite 201", "Suite 202"]) {
    await expect(cards.filter({ hasText: suite })).toHaveCount(1);
  }
  await expect(cards.filter({ hasText: "Not applicable" })).toHaveCount(0);
  await expect(section).not.toContainText(/coverage/i);
  for (const hidden of ["Suites", "Leases", "Money", "Communications"]) {
    await expect(page.getByRole("region", { name: hidden, exact: true })).toHaveCount(0);
  }
  await expect(page.getByRole("region", { name: "Owners section", exact: true })).toBeVisible();
  const ownerDates = page
    .getByRole("region", { name: "Owners section", exact: true })
    .locator(".context-row-facts")
    .first();
  await expect(ownerDates.getByText("From", { exact: true })).toBeVisible();
  await expect(ownerDates).not.toContainText(/\d{4}-\d{2}-\d{2}/);
  const status = page.getByRole("region", { name: "Property status summary", exact: true });
  await expect(status).toContainText("2 active suites");
  const statusGroups = status.locator("dl > div");
  await expect(statusGroups.nth(0)).toContainText("Occupancy");
  await expect(statusGroups.nth(0)).toContainText("2 need classification");
  await expect(statusGroups.nth(1)).toContainText("Availability");
  await expect(statusGroups.nth(1)).toContainText("0 available later");
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    const groupTops = await statusGroups.evaluateAll((groups) =>
      groups.map((group) => group.getBoundingClientRect().top),
    );
    expect(groupTops[0]).toBe(groupTops[1]);
    expect(await status.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
    expect(await section.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
    const rowGaps = await section.locator(".directory-coverage-card").evaluateAll((elements) => {
      const rows = new Map<number, number>();
      for (const element of elements) {
        const { top, bottom } = element.getBoundingClientRect();
        rows.set(top, Math.max(rows.get(top) ?? bottom, bottom));
      }
      const ordered = [...rows].sort(([a], [b]) => a - b);
      return ordered.slice(1).map(([top], index) => top - ordered[index][1]);
    });
    if (width === 390) expect(rowGaps.length).toBeGreaterThan(0);
    for (const gap of rowGaps) expect(gap).toBeGreaterThanOrEqual(15);
  }
  for (const unit of item.spaces) {
    const current = await request.get(`/api/spaces/${unit.id}/status`);
    expect(current.ok(), await current.text()).toBeTruthy();
    const status = (await current.json()) as Schema["SpaceStatusResponse"];
    const classified = await request.put(`/api/spaces/${unit.id}/classification`, {
      data: {
        expectedRevision: status.revision,
        idempotencyKey: crypto.randomUUID(),
        occupancy: { occupancyStatus: "vacant", effectiveOn: status.effectiveLocalDate },
        availability: { availabilityStatus: "not_available" },
      },
    });
    expect(classified.ok(), await classified.text()).toBeTruthy();
  }
  await page.reload();
  await expect(section).toContainText("1 item needs review");
  await expect(cards).toHaveCount(1);
  await expect(cards.filter({ hasText: "Recorded" })).toHaveCount(0);
  await cards.first().getByRole("link").click();
  await expect(page).toHaveURL(`/coverage/property/${item.id}/maintenance`);
});

test("relationship cards link to the other record by name without self-links or IDs", async ({
  page,
  request,
}) => {
  const client = await property(request, "Relationship client");
  const ownerId = client.ownerships[0].partyId!;
  const mixed = await property(request, "Relationship mixed property", [null, ownerId]);
  for (const suffix of ["", "?relationshipScope=all"]) {
    await page.goto(`/properties/${mixed.id}/overview${suffix}`);
    const relationships = page.getByRole("region", { name: "Owners", exact: true });
    await expect(
      relationships.getByRole("link", { name: "Relationship client owner", exact: true }),
    ).toHaveAttribute("href", `/owners/${ownerId}/overview`);
    await expect(relationships.getByText("You", { exact: true })).toBeVisible();
    await expect(relationships.getByRole("link", { name: "You", exact: true })).toHaveCount(0);
    await expect(relationships.locator(`a[href="/properties/${mixed.id}/overview"]`)).toHaveCount(
      0,
    );
    await expect(relationships).not.toContainText(mixed.id);
    await expect(relationships).not.toContainText("View source property");
  }
  await page
    .getByRole("region", { name: "Owners", exact: true })
    .getByRole("link", { name: "Relationship client owner", exact: true })
    .click();
  await expect(page).toHaveURL(`/owners/${ownerId}/overview`);
  await page
    .getByRole("navigation", { name: "owner sections" })
    .getByRole("link", { name: "Properties", exact: true })
    .click();
  const properties = page.getByRole("region", { name: "Properties", exact: true });
  await expect(
    properties.getByRole("link", { name: mixed.displayName, exact: true }),
  ).toHaveAttribute("href", `/properties/${mixed.id}/overview`);
  await expect(properties).not.toContainText("View source property");
  await properties.getByRole("link", { name: mixed.displayName, exact: true }).click();
  await expect(page).toHaveURL(`/properties/${mixed.id}/overview`);
});

test("owner property cards show the current share and disclose earlier periods", async ({
  page,
  request,
}) => {
  const created = await request.post("/__test__/historical-owner");
  expect(created.ok(), await created.text()).toBeTruthy();
  const item = (await created.json()) as Schema["PropertyMutationResponse"];
  const ownerId = item.ownerships[0].partyId!;
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const changed = await request.put(`/api/properties/${item.id}/ownerships`, {
    data: {
      expectedPropertyRevision: item.propertyRevision,
      effectiveOn: today,
      ownerships: [{ ownerKind: "client_owner", partyId: ownerId, sharePercent: 100 }],
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(changed.ok(), await changed.text()).toBeTruthy();
  let historyReads = 0;
  await page.route("**/api/operator/owners/*/overview?*", async (route) => {
    if (new URL(route.request().url()).searchParams.get("relationshipPropertyId") === item.id)
      historyReads++;
    await route.continue();
  });
  await page.goto(`/owners/${ownerId}/properties`);
  const properties = page.getByRole("region", { name: "Properties", exact: true });
  const card = properties.getByRole("listitem").filter({ hasText: item.displayName }).first();
  await expect(card.getByText("Current", { exact: true })).toBeVisible();
  await expect(card.getByText("100%", { exact: true })).toBeVisible();
  await expect(card.getByText("Ongoing", { exact: true })).toBeVisible();
  await expect(card.getByText("Not recorded", { exact: true })).toHaveCount(0);
  expect(historyReads).toBe(0);
  await card.getByText("Ownership history", { exact: true }).press("Enter");
  await expect(card.getByText("Not recorded", { exact: true })).toBeVisible();
  expect(historyReads).toBe(1);
  await card.getByText("Ownership history", { exact: true }).click();
  await expect(card.getByText("Not recorded", { exact: true })).toHaveCount(0);

  const scope = page.getByRole("combobox", { name: "Ownership status", exact: true });
  await expect(scope.getByRole("option")).toHaveText(["Current", "Former", "Scheduled", "All"]);
  await scope.selectOption("all");
  await expect(page).toHaveURL(/relationshipScope=all/);
  await expect(card.getByText("Current", { exact: true })).toBeVisible();
  await scope.selectOption("former");
  await expect(card.getByText("Former", { exact: true })).toBeVisible();
  await expect(card.getByText("Not recorded", { exact: true })).toBeVisible();

  const tabs = page.getByRole("navigation", { name: "owner sections", exact: true });
  const [overviewRequest] = await Promise.all([
    page.waitForRequest((request) => {
      const url = new URL(request.url());
      return (
        url.pathname === `/api/operator/owners/${ownerId}/overview` &&
        !url.searchParams.has("section")
      );
    }),
    tabs.getByRole("link", { name: "Overview", exact: true }).click(),
  ]);
  expect(new URL(overviewRequest.url()).searchParams.get("relationshipScope")).toBe("current");
  await expect(page.getByRole("region", { name: "Tasks section", exact: true })).toBeVisible();
  await expect(scope).toHaveCount(0);
  await tabs.getByRole("link", { name: "Properties", exact: true }).click();
  await expect(scope).toHaveValue("former");
});

test("owner activity stays with current properties while former property cards lead to history", async ({
  page,
  request,
}) => {
  const created = await request.post("/__test__/historical-owner");
  expect(created.ok(), await created.text()).toBeTruthy();
  const former = (await created.json()) as Schema["PropertyMutationResponse"];
  const ownerId = former.ownerships[0].partyId!;
  const current = await property(request, "Current owner activity property", [ownerId]);
  const verifyWorkReturn = async (label: string, title: string, route: RegExp) => {
    const parentName = await page.locator(".directory-heading h2").innerText();
    const parentUrl = page.url();
    const trigger =
      parentUrl.includes("/properties/") && label === "View maintenance issue"
        ? page.getByRole("link", { name: new RegExp(title) })
        : page.getByRole("link", { name: `${label} for ${title}`, exact: true });
    await trigger.scrollIntoViewIfNeeded();
    const scroll = () => page.evaluate(() => window.scrollY);
    const before = await scroll();
    await trigger.press("Enter");
    await expect(page).toHaveURL(route);
    const work = page.getByRole("region", { name: "Work record", exact: true });
    await expect(
      work.getByRole("heading", { name: title, exact: true, level: 2 }),
    ).toBeInViewport();
    await work.getByRole("link", { name: `← Back to ${parentName}`, exact: true }).click();
    await expect(page).toHaveURL(parentUrl);
    await expect(trigger).toBeFocused();
    await expect.poll(scroll).toBe(before);
  };
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const transfer = await request.put(`/api/properties/${former.id}/ownerships`, {
    data: {
      expectedPropertyRevision: former.propertyRevision,
      effectiveOn: today,
      ownerships: [{ ownerKind: "local_operator" }],
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(transfer.ok(), await transfer.text()).toBeTruthy();

  for (const [item, subject] of [
    [former, "Former property call"],
    [current, "Current property call"],
  ] as const) {
    const conversation = await request.post("/api/communications", {
      data: {
        subject,
        body: "Owner called about their property.",
        channel: "phone",
        direction: "inbound",
        occurredTimezone: "America/Los_Angeles",
        record: true,
        participants: [{ partyId: ownerId, role: "sender" }],
        links: [{ entityType: "property", entityId: item.id }],
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(conversation.ok(), await conversation.text()).toBeTruthy();
    const issueResponse = await request.post("/api/maintenance-issues", {
      data: {
        propertyId: item.id,
        summary: `${item.displayName} cancelled issue`,
        description: "Reported issue was withdrawn.",
        category: "plumbing",
        reporter: { role: "manager", subjectKind: "local_operator" },
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(issueResponse.ok(), await issueResponse.text()).toBeTruthy();
    const issue = (await issueResponse.json()) as Schema["IssueCommandResponse"];
    const cancelled = await request.post(`/api/maintenance-issues/${issue.id}/cancel`, {
      data: {
        reason: "Report withdrawn",
        confirmed: true,
        expectedRevision: issue.revision,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(cancelled.ok(), await cancelled.text()).toBeTruthy();
  }

  const direct = await request.post("/api/communications", {
    data: {
      subject: "Owner-only audit call",
      body: "General owner conversation.",
      channel: "phone",
      direction: "inbound",
      record: true,
      participants: [{ partyId: ownerId, role: "sender" }],
      links: [{ entityType: "party", entityId: ownerId }],
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(direct.ok(), await direct.text()).toBeTruthy();
  await page.setViewportSize({ width: 390, height: 560 });
  await page.goto(`/owners/${ownerId}/properties?relationshipScope=former`);
  const tabs = page.getByRole("navigation", { name: "owner sections", exact: true });
  const status = page.getByRole("combobox", { name: "Ownership status", exact: true });
  await expect(status).toHaveValue("former");
  for (const [label, section] of [
    ["Leases", "leases"],
    ["Money", "money"],
    ["Maintenance", "maintenance"],
    ["Conversations", "communications"],
  ]) {
    const [activityRequest] = await Promise.all([
      page.waitForRequest((request) => {
        const url = new URL(request.url());
        return (
          url.pathname === `/api/operator/owners/${ownerId}/overview` &&
          url.searchParams.get("section") === section
        );
      }),
      tabs.getByRole("link", { name: label, exact: true }).click(),
    ]);
    const scope = new URL(activityRequest.url()).searchParams;
    expect(scope.get("relationshipScope")).toBe("current");
    expect(scope.get("currentPropertyActivity")).toBe("true");
    await expect(status).toHaveCount(0);
    if (section === "maintenance") {
      await expect(
        page.getByRole("heading", { name: `${current.displayName} cancelled issue`, exact: true }),
      ).toBeVisible();
      await expect(
        page.getByRole("heading", { name: `${former.displayName} cancelled issue`, exact: true }),
      ).toHaveCount(0);
      await verifyWorkReturn(
        "View maintenance issue",
        `${current.displayName} cancelled issue`,
        /\/maintenance\?record=issue&id=/,
      );
    }
  }
  await expect(
    page.getByRole("heading", { name: "Current property call", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Former property call", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("heading", { name: "Owner-only conversations", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Owner-only audit call", exact: true }),
  ).toBeVisible();
  await verifyWorkReturn(
    "View conversation",
    "Current property call",
    /\/conversations\?record=communication&id=/,
  );

  await tabs.getByRole("link", { name: "Properties", exact: true }).click();
  await expect(status).toHaveValue("former");
  await page.getByRole("link", { name: former.displayName, exact: true }).click();
  await expect(page).toHaveURL(`/properties/${former.id}/overview?relationshipScope=all`);
  const propertyTabs = page.getByRole("navigation", { name: "property sections", exact: true });
  await propertyTabs.getByRole("link", { name: "Maintenance", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: `${former.displayName} cancelled issue`, exact: true }),
  ).toBeVisible();
  await verifyWorkReturn(
    "View maintenance issue",
    `${former.displayName} cancelled issue`,
    /\/maintenance\?record=issue&id=/,
  );
  await propertyTabs.getByRole("link", { name: "Conversations", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Former property call", exact: true }),
  ).toBeVisible();
  await verifyWorkReturn(
    "View conversation",
    "Former property call",
    /\/conversations\?record=communication&id=/,
  );
});

test("property content scrolls without moving the top area", async ({ page, request }) => {
  const item = await property(request, "Fixed property header");
  await page.setViewportSize({ width: 1280, height: 720 });
  await page.goto(`/properties/${item.id}/overview`);
  const content = page.getByRole("region", { name: "Property content", exact: true });
  await expect(content.getByRole("group", { name: "Include owners" })).toBeVisible();
  const header = page.locator(".property-workspace-header");
  const brand = page.locator(".ui-brand");
  const toolbar = page.locator(".workspace-toolbar");
  const before = await Promise.all([
    header.boundingBox(),
    brand.boundingBox(),
    toolbar.boundingBox(),
  ]);
  await content.hover();
  await page.mouse.wheel(0, 600);
  await expect.poll(() => content.evaluate((element) => element.scrollTop)).toBeGreaterThan(0);
  const after = await Promise.all([
    header.boundingBox(),
    brand.boundingBox(),
    toolbar.boundingBox(),
  ]);
  expect(after).toEqual(before);
  expect(await page.evaluate(() => window.scrollY)).toBe(0);
});

test("applying a money period preserves the property scroll position while loading", async ({
  page,
  request,
}) => {
  const item = await property(request, "Money scroll position");
  await page.setViewportSize({ width: 1280, height: 500 });
  await page.goto(`/properties/${item.id}/money?fromOn=2026-01-01&throughOn=2026-01-31`);
  const money = page.getByRole("region", { name: "Money", exact: true });
  await expect(money).toContainText("Jan 1, 2026 through Jan 31, 2026");
  let release!: () => void;
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(`**/api/operator/properties/${item.id}/overview?*`, async (route) => {
    await pending;
    await route.continue();
  });
  const period = page.getByRole("form", { name: "Money period", exact: true });
  await page.evaluate(() => window.scrollTo(0, 200));
  const before = await page.evaluate(() => window.scrollY);
  expect(before).toBeGreaterThan(0);
  await period.getByLabel("Money from").fill("2026-02-01");
  await period.getByLabel("Money through").fill("2026-02-28");
  await expect(page).toHaveURL(/fromOn=2026-02-01&throughOn=2026-02-28/);
  await expect(money).toContainText("Jan 1, 2026 through Jan 31, 2026");
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - before)).toBeLessThanOrEqual(2);
  release();
  await expect(money).toContainText("Feb 1, 2026 through Feb 28, 2026");
  expect(Math.abs((await page.evaluate(() => window.scrollY)) - before)).toBeLessThanOrEqual(2);
  await expect(period.getByLabel("Money through")).toBeInViewport();
  await expect(page.getByRole("button", { name: "View in Money", exact: true })).toHaveCount(0);
  await money.getByRole("link", { name: "View transactions", exact: true }).click();
  await expect(page).toHaveURL(
    `/money?tab=reporting&propertyId=${item.id}&fromOn=2026-02-01&throughOn=2026-02-28&propertyState=all`,
  );
  await expect(page.getByLabel("Reporting from (required)")).toHaveValue("2026-02-01");
  await expect(page.getByLabel("Reporting through (required)")).toHaveValue("2026-02-28");
});

test.describe("page capture time", () => {
  test.use({ timezoneId: "America/Los_Angeles" });

  test("directories and overviews omit the page capture after loading", async ({
    page,
    request,
  }) => {
    const item = await property(request, "Local capture property");
    const owner = item.ownerships[0].partyId;
    for (const [path, loaded] of [
      ["/properties", page.getByText(/^\d+ matching propert/)],
      ["/owners", page.getByText(/^\d+ matching owner/)],
      ["/leasing", page.getByText(/^\d+ matching lease/)],
      [`/properties/${item.id}/overview`, page.locator("#relationships")],
      [`/owners/${owner}/overview`, page.locator("#tasks")],
    ] as const) {
      await page.goto(path);
      await expect(loaded, path).toBeVisible();
      await expect(page.locator("#workspace-content .page-as-of"), path).toHaveCount(0);
    }
  });

  test("unfinished forms and information review show one local capture in the top right", async ({
    page,
    request,
  }) => {
    const item = await property(request, "Review capture property");
    for (const path of ["/settings/recovery", `/coverage/property/${item.id}/maintenance`]) {
      await page.goto(path);
      const capture = page.locator("#workspace-content .page-as-of");
      await expect(capture).toHaveCount(1);
      await expect(capture).toContainText("America/Los_Angeles");
      const time = capture.locator("time");
      const instant = await time.getAttribute("datetime");
      expect(instant).toBeTruthy();
      const expected = await page.evaluate((value) => {
        return new Intl.DateTimeFormat(undefined, {
          dateStyle: "medium",
          timeStyle: "short",
        }).format(new Date(value!));
      }, instant);
      await expect(time).toContainText(expected);
      await expect(page.locator("#workspace-content p").filter({ hasText: /^As of / })).toHaveCount(
        1,
      );
      const position = await capture.boundingBox();
      const content = await page.locator("#workspace-content").boundingBox();
      expect(position!.y - content!.y).toBeLessThan(30);
      expect(Math.abs(position!.x + position!.width - content!.x - content!.width)).toBeLessThan(2);
    }
  });
});
async function property(request: APIRequestContext, name: string, owners?: (string | null)[]) {
  const response = await request.post("/api/properties", {
    data: {
      displayName: name,
      addressLine1: "10 Maple Street",
      city: "Portland",
      region: "OR",
      postalCode: "97201",
      countryCode: "US",
      propertyType: "single_family_home",
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      ownerships: owners
        ? owners.map((partyId) =>
            partyId === null
              ? { ownerKind: "local_operator" }
              : { ownerKind: "client_owner", partyId },
          )
        : [
            {
              ownerKind: "client_owner",
              inlineParty: { partyKind: "individual", displayName: `${name} owner` },
            },
          ],
    },
  });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as Schema["PropertyMutationResponse"];
}

test("property conversations use local timestamps without displaying communication IDs", async ({
  page,
  request,
}, testInfo) => {
  const item = await property(request, "Conversation timestamps");
  const instant = "2026-10-01T18:30:00Z";
  const response = await request.post("/api/communications", {
    data: {
      direction: "inbound",
      channel: "phone",
      subject: "Property update call",
      body: "Recorded property discussion\nPlease confirm the next visit.",
      occurredAtUtc: instant,
      occurredTimezone: "America/Los_Angeles",
      record: true,
      participants: [{ partyId: item.ownerships[0].partyId, role: "sender" }],
      links: [{ entityType: "property", entityId: item.id }],
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
  const communication = (await response.json()) as Schema["CommunicationReceiptResponse"];
  await page.goto(`/properties/${item.id}/conversations?fromOn=2026-09-30&throughOn=2026-12-31`);
  const localTime = await page.evaluate((at) => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
    const zone = formatter.resolvedOptions().timeZone;
    return `${formatter.format(new Date(at))} · ${zone}${zone === "America/Los_Angeles" ? "" : " · Source time zone: America/Los_Angeles"}`;
  }, instant);
  const row = page.locator(".context-item-cards > li").filter({ hasText: "Property update call" });
  await expect(row.locator("time")).toHaveText(localTime);
  await expect(row.locator(".context-row-heading h4")).toHaveText("Property update call");
  await expect(row.locator(".context-row-heading .record-pill")).toHaveText("Recorded");
  await expect(row.locator("dt")).toContainText(["Channel", "Direction", "Occurred"]);
  await expect(row).not.toContainText(communication.id);
  for (const theme of ["light", "dark"])
    for (const width of [1280, 390]) {
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await row.screenshot({ path: testInfo.outputPath(`context-row-${theme}-${width}.png`) });
    }
  await page.goto(
    `/properties/${item.id}/conversations?fromOn=2026-09-30&throughOn=2026-12-31&sourceType=communication&sourceId=${communication.id}#source-detail`,
  );
  const detail = page.getByRole("region", { name: "Record details", exact: true });
  await expect(
    detail.getByRole("heading", { name: "Property update call", exact: true }),
  ).toBeVisible();
  await expect(detail).toContainText(localTime);
  await expect(detail).not.toContainText(communication.id);
  await expect(detail.getByRole("list", { name: "Conversation participants" })).toContainText(
    `${item.displayName} owner`,
  );
  await expect(detail.getByRole("region", { name: "Message", exact: true })).toContainText(
    "Please confirm the next visit.",
  );
  await expect(
    detail.getByRole("link", { name: "View full conversation", exact: true }),
  ).toHaveAttribute("href", `/conversations?record=communication&id=${communication.id}`);
  expect(await detail.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
    "rgba(0, 0, 0, 0)",
  );
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await detail.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
  }
  await detail.getByRole("link", { name: "Close conversation", exact: true }).click();
  await expect(detail).toHaveCount(0);
  await expect(page).toHaveURL(
    `/properties/${item.id}/conversations?fromOn=2026-09-30&throughOn=2026-12-31`,
  );
});

test("property cards show the scheduled leasing date and label only archived properties", async ({
  page,
  request,
}) => {
  const item = await property(request, "Scheduled leasing date");
  const directory = await request.get("/api/operator/properties?q=Scheduled%20leasing%20date");
  expect(directory.ok()).toBeTruthy();
  const result = (await directory.json()) as Schema["PropertyDirectoryPage"];
  const space = result.items.find((entry) => entry.id === item.id)!.spaces[0];
  const changed = await request.put(`/api/spaces/${space.id}/availability`, {
    data: {
      availabilityStatus: "available_on",
      availableOn: "2099-05-01",
      expectedRevision: space.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(changed.ok(), await changed.text()).toBeTruthy();
  await page.goto("/properties?state=active&availability=available_on");
  const card = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Scheduled leasing date", exact: true }),
  });
  await expect(card).toContainText("Available later · May 1, 2099");
  for (const badge of ["Single-family home", "Whole home", "Managed for owner"]) {
    await expect(card.locator(".record-pill", { hasText: badge })).toBeVisible();
  }
  await expect(card.locator(".record-pill", { hasText: /^Active$/ })).toHaveCount(0);
  await expect(card).not.toContainText("single_family_home");
  await expect(card).not.toContainText("available_on");

  const archivedItem = await property(request, "Archived property badge fixture");
  const archived = await request.post(`/api/properties/${archivedItem.id}/archive`, {
    data: {
      confirmed: true,
      expectedPropertyRevision: archivedItem.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(archived.ok(), await archived.text()).toBeTruthy();
  await page.goto("/properties?state=archived&q=Archived%20property%20badge%20fixture");
  const archivedCard = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: archivedItem.displayName, exact: true }),
  });
  await expect(archivedCard.locator(".record-pill", { hasText: /^Archived$/ })).toBeVisible();
});

test.describe("context list presentation", () => {
  test.use({ timezoneId: "America/Los_Angeles", locale: "en-US" });

  for (const [instant, local] of [
    ["2026-01-02T07:30:00Z", "Jan 1, 2026, 11:30 PM"],
    ["2026-07-02T07:30:00Z", "Jul 2, 2026, 12:30 AM"],
  ] as const) {
    test(`context tasks show readable states and local instants for ${instant}`, async ({
      page,
      request,
    }) => {
      const item = await property(request, `Local context ${instant}`);
      const created = await request.post("/api/tasks", {
        data: {
          title: "Context deadline",
          relatedEntityType: "property",
          relatedEntityId: item.id,
          status: "in_progress",
          priority: "high",
          isAllDay: false,
          dueAtUtc: instant,
          dueTimezone: "America/Los_Angeles",
          expectedRevision: 0,
          idempotencyKey: crypto.randomUUID(),
        },
      });
      expect(created.ok(), await created.text()).toBeTruthy();
      await page.route(`**/api/operator/properties/${item.id}/overview?*`, async (route) => {
        const response = await route.fetch();
        const data = (await response.json()) as Schema["OverviewResponse"];
        const tasks = data.sections.tasks;
        if (tasks?.kind === "tasks" && tasks.items?.[0]) tasks.items[0].followUpAtUtc = instant;
        await route.fulfill({ json: data });
      });
      await page.goto(`/properties/${item.id}/overview`);
      const tasks = page.getByRole("region", { name: "Tasks", exact: true });
      await expect(tasks.locator(".context-row-heading .record-pill")).toHaveText("In progress");
      await expect(tasks).toContainText("High");
      const times = tasks.locator("time");
      await expect(times).toHaveCount(2);
      await expect(times).toHaveText([
        `${local} · America/Los_Angeles`,
        `${local} · America/Los_Angeles`,
      ]);
      for (const time of await times.all())
        expect(Date.parse((await time.getAttribute("datetime"))!)).toBe(Date.parse(instant));
      await expect(tasks).not.toContainText(instant);
      await expect(tasks).not.toContainText("in_progress");
    });
  }
});

test("property Overview groups information and actions under the shared address", async ({
  page,
  request,
}) => {
  const item = await property(request, "Details panels home", [null]);
  await page.goto(`/properties/${item.id}/overview`);
  const details = page.getByRole("region", { name: "Property information", exact: true });
  const setupTab = page
    .getByRole("navigation", { name: "property sections", exact: true })
    .getByRole("link", { name: "Overview", exact: true });
  await expect(setupTab).toHaveAttribute("aria-current", "page");
  await expect(setupTab).toHaveAttribute("href", /\/overview\??$/);
  const mapsLink = page.getByRole("link", { name: /10 Maple Street.*opens Google Maps/ });
  await expect(mapsLink).toHaveAttribute(
    "href",
    "https://www.google.com/maps/search/?api=1&query=10+Maple+Street%2C+Portland%2C+OR%2C+97201",
  );
  await expect(mapsLink).toHaveAttribute("target", "_blank");
  await expect(mapsLink).toHaveAttribute("rel", "noopener noreferrer");
  await expect(page.getByText(/^10 Maple Street, Portland, US ·/)).toHaveCount(0);
  await expect(details).toContainText(/single.family home/i);
  await expect(details.getByText("10 Maple Street", { exact: true })).toHaveCount(0);
  await expect(details.getByRole("region", { name: "Ownership history", exact: true })).toHaveCount(
    0,
  );
  await expect(details.locator("summary").filter({ hasText: "Property actions" })).toHaveCount(0);
  const edit = details.getByRole("button", { name: "Edit property", exact: true });
  await expect(edit).toBeVisible();
  await expect(
    details
      .locator(".property-setup-actions")
      .getByRole("button", { name: "Edit property", exact: true }),
  ).toBeVisible();
  await expect(details.getByRole("heading", { name: "Property setup", exact: true })).toHaveCount(
    0,
  );
  await expect(details.getByRole("button", { name: "Change ownership", exact: true })).toHaveCount(
    0,
  );
  await expect(
    details.getByRole("button", { name: "Archive property", exact: true }),
  ).toBeVisible();
  await expect(
    details.getByRole("navigation", { name: "Property actions", exact: true }),
  ).toBeVisible();
  await expect(
    details.getByRole("region", { name: "Property space details", exact: true }),
  ).toHaveCount(0);
  await expect(details.getByText("History", { exact: true }).last()).toBeVisible();
  await details.getByText("History", { exact: true }).last().click();
  const history = details.locator(".property-history");
  const created = history
    .locator(":scope > article")
    .filter({ has: page.getByText("Created", { exact: true }) });
  await expect(created).toHaveCount(1);
  const occurredAt = await created.locator("time").getAttribute("datetime");
  expect(occurredAt).toBeTruthy();
  const localTime = await page.evaluate((value) => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
    return `${formatter.format(new Date(value!))} · ${formatter.resolvedOptions().timeZone}`;
  }, occurredAt);
  await expect(created.locator("time")).toHaveText(localTime);
  await expect(created.getByText("You", { exact: true })).toBeVisible();
  await created.getByText("After change", { exact: true }).click();
  await expect(created.getByText("Details panels home", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await edit.click();
  await expect(page).toHaveURL(new RegExp(`workflow=portfolio.property.patch&target=${item.id}`));
  await page.goto(`/properties/${item.id}/overview`);
  const owners = page.getByRole("region", { name: "Owners section", exact: true });
  const ownershipAction = owners.getByRole("button", { name: "Change ownership", exact: true });
  await expect(owners.getByRole("heading", { name: "Owners", exact: true })).toBeVisible();
  await expect(ownershipAction).toBeVisible();
  await ownershipAction.click();
  await expect(page).toHaveURL(
    new RegExp(`workflow=portfolio.ownerships.replace&target=${item.id}`),
  );
});

test("Properties and Owners show only actionable reviews and leave complete reviews in Overview", async ({
  page,
  request,
}) => {
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const response = await request.post("/api/properties", {
    data: {
      displayName: "Complete review fixture",
      addressLine1: "10 Maple Street",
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
          inlineParty: { displayName: "Complete review fixture owner", partyKind: "individual" },
        },
      ],
      spaces: [
        {
          displayName: "Whole home",
          occupancy: { occupancyStatus: "vacant", effectiveOn: today },
          availability: { availabilityStatus: "available_now" },
        },
      ],
    },
  });
  expect(response.ok(), await response.text()).toBeTruthy();
  await page.goto("/properties?q=Complete%20review%20fixture");
  const propertyLink = page.getByRole("link", { name: "Complete review fixture", exact: true });
  await expect(propertyLink).toBeVisible();
  await expect(page.locator(".directory-coverage")).toHaveCount(0);
  await propertyLink.click();
  const reviews = page.getByRole("region", { name: "Information review section", exact: true });
  await expect(reviews.getByRole("link", { name: /Review Occupancy.*Recorded/ })).toHaveCount(0);

  const actionable = await property(request, "Actionable review fixture");
  await page.goto("/owners?q=review%20fixture");
  const complete = page.getByRole("link", { name: "Complete review fixture owner", exact: true });
  const completeCard = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Complete review fixture owner", exact: true }),
  });
  const actionableCard = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Actionable review fixture owner", exact: true }),
  });
  await expect(complete).toBeVisible();
  await expect(completeCard.locator(".directory-coverage")).toHaveCount(0);
  const shortcuts = actionableCard.getByRole("list", { name: "Information review areas" });
  await expect(shortcuts.getByRole("link")).toHaveCount(1);
  await expect(
    shortcuts.getByRole("link", {
      name: /^Review occupancy and availability Actionable review fixture/,
    }),
  ).toHaveAttribute("href", `/properties/${actionable.id}/units`);
  await complete.click();
  await reviews.getByText("Show completed reviews", { exact: true }).click();
  await expect(reviews.getByRole("link", { name: /Review Occupancy.*Recorded/ })).toBeVisible();
  await expect(reviews).toContainText("Complete review fixture");
});

test("owner property previews link only to remaining properties with the exact count", async ({
  page,
  request,
}) => {
  const first = await property(request, "Overflow fixture A");
  const ownerId = first.ownerships[0].partyId!;
  for (const suffix of ["B", "C", "D"]) {
    await property(request, `Overflow fixture ${suffix}`, [ownerId]);
  }
  await property(request, "Overflow fixture single");
  await page.goto("/owners?q=Overflow%20fixture&state=all&relationshipScope=all");
  const single = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Overflow fixture single owner", exact: true }),
  });
  const singleProperty = single.getByRole("link", { name: "Overflow fixture single", exact: true });
  await expect(singleProperty).toBeVisible();
  const propertyRow = singleProperty.locator("..");
  await expect(propertyRow).not.toContainText("Active");
  await expect(single.getByRole("link", { name: /^\+\d+ more propert/ })).toHaveCount(0);
  await expect(single.locator(".record-badges .record-pill")).toHaveText(["1 property"]);
  await expect(page.getByRole("link", { name: "+1 more property", exact: true })).toBeVisible();

  const fifth = await property(request, "Overflow fixture E", [ownerId]);
  await page.route("**/api/operator/owners?*", async (route) => {
    const response = await request.get(route.request().url());
    const data = (await response.json()) as Schema["OwnerDirectoryPage"];
    await route.fulfill({
      response,
      json: {
        ...data,
        items: data.items.map((owner) =>
          owner.displayName === "Overflow fixture single owner"
            ? {
                ...owner,
                archived: true,
                properties: owner.properties.map((item) => ({ ...item, status: "archived" })),
              }
            : { ...owner, partyKind: "organization" },
        ),
      },
    });
  });
  await page.reload();
  const organization = page.getByRole("listitem").filter({
    has: page.getByRole("heading", { name: "Overflow fixture A owner", exact: true }),
  });
  await expect(organization.locator(".record-badges .record-pill")).toHaveText([
    "Organization",
    "5 properties",
  ]);
  await expect(single.locator(".record-badges .record-pill")).toHaveText([
    "Archived",
    "1 property",
  ]);
  await expect(propertyRow).toContainText("· Archived");
  const more = page.getByRole("link", { name: "+2 more properties", exact: true });
  const directoryUrl = page.url();
  const propertiesUrl = `/owners/${ownerId}/properties?relationshipScope=all`;
  await more.press("Enter");
  await expect(page).toHaveURL(propertiesUrl);
  await expect(page.getByRole("link", { name: fifth.displayName, exact: true })).toBeVisible();
  await page.goBack();
  await expect(page).toHaveURL(directoryUrl);
  await expect(more).toBeVisible();
  await page.goForward();
  await expect(page).toHaveURL(propertiesUrl);
  await page.getByRole("link", { name: "← Back to Owners", exact: true }).click();
  await expect(page).toHaveURL(directoryUrl);
  await expect(more).toBeFocused();
  await page.unrouteAll({ behavior: "wait" });
});

test("property owner counts include You and co-owners", async ({ page, request }) => {
  const clients = [];
  for (let index = 0; index < 10; index += 1) {
    const item = await property(request, `Owner identity ${index}`);
    clients.push(item.ownerships[0].partyId!);
  }
  const sole = await property(request, "Ownership counts Sole", [null]);
  await property(request, "Ownership counts Mixed", [null, ...clients.slice(0, 2)]);
  await property(request, "Ownership counts Four", clients.slice(0, 4));
  const ten = await property(request, "Ownership counts Ten", clients);
  await page.goto("/properties?q=Ownership%20counts");
  await expect(page.getByRole("heading", { name: "4 Owners", exact: true })).toBeVisible();
  const soleCard = page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Ownership counts Sole", exact: true }) });
  await expect(soleCard.getByRole("heading", { name: "1 Owner", exact: true })).toBeVisible();
  await expect(
    soleCard
      .getByRole("region", { name: "Owners", exact: true })
      .getByRole("listitem")
      .filter({ hasText: /^You\s*·\s*Share not recorded$/ }),
  ).toBeVisible();
  const mixedCard = page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Ownership counts Mixed", exact: true }) });
  await expect(mixedCard.getByRole("heading", { name: "3 Owners", exact: true })).toBeVisible();
  await expect(mixedCard).not.toContainText(/3 owners · 1 rental unit/i);
  await expect(
    mixedCard
      .getByRole("region", { name: "Owners", exact: true })
      .getByRole("listitem")
      .filter({ hasText: /^You\s*·\s*Share not recorded$/ }),
  ).toBeVisible();
  const remaining = page.getByRole("link", { name: "+5 more owners", exact: true });
  await expect(remaining).toHaveAttribute("href", `/properties/${ten.id}/overview#relationships`);
  const tenCard = page
    .getByRole("listitem")
    .filter({ has: page.getByRole("heading", { name: "Ownership counts Ten", exact: true }) });
  await expect(tenCard.getByRole("link", { name: /Owner identity \d owner/ })).toHaveCount(5);
  await expect(tenCard.locator(".property-card-recognition > section")).toHaveCount(2);
  const ownerSection = tenCard.getByRole("region", { name: "Owners", exact: true });
  const spaceSection = tenCard.getByRole("region", { name: "Rental units", exact: true });
  await expect(ownerSection.getByRole("heading", { name: "10 Owners", exact: true })).toBeVisible();
  await expect(
    spaceSection.getByRole("heading", { name: "1 Rental Unit", exact: true }),
  ).toBeVisible();
  await expect(spaceSection.getByText(/Whole home/)).toBeVisible();
  await expect(ownerSection.getByText(/Whole home/)).toHaveCount(0);
  const coverage = tenCard.getByRole("list", { name: "Information review areas" });
  await expect(
    tenCard.getByRole("heading", { name: "Information review", exact: true }),
  ).toHaveCount(0);
  await expect(tenCard).not.toContainText("Local date:");
  await expect(tenCard).not.toContainText("No status attention");
  await expect(
    tenCard.getByText("Occupancy or leasing status needs review", { exact: true }),
  ).toHaveCount(0);
  const occupancyCard = coverage.getByRole("listitem").filter({ hasText: "Occupancy" });
  await expect(occupancyCard.getByRole("link")).toHaveAttribute(
    "href",
    `/properties/${ten.id}/units`,
  );
  await expect(
    tenCard.getByRole("link", { name: "View information review", exact: true }),
  ).toHaveCount(0);
  await expect(page.getByRole("link", { name: /^Review Maintenance/ })).toHaveCount(0);
  const notApplicable = coverage.getByRole("listitem").filter({
    has: page.getByText("Not applicable", { exact: true }),
  });
  await expect(notApplicable).toHaveCount(0);
  await remaining.click();
  const allOwners = page.getByRole("region", { name: "Owners section", exact: true });
  await expect(allOwners.getByText("10 owners", { exact: true })).toBeVisible();
  for (let index = 0; index < 10; index += 1) {
    await expect(allOwners.getByText(new RegExp(`Owner identity ${index} owner`))).toBeVisible();
  }
  const maintenance = page
    .getByRole("region", { name: "Information review section", exact: true })
    .getByRole("link", { name: /^Review Maintenance\b/ });
  await expect(maintenance).toHaveAttribute("href", `/coverage/property/${ten.id}/maintenance`);
  await maintenance.click();
  await expect(page).toHaveURL(`/coverage/property/${ten.id}/maintenance`);
  await expect(
    page.getByRole("heading", { name: "Maintenance information review", exact: true }),
  ).toBeVisible();
  await page.goto(`/properties/${sole.id}/overview`);
  const relationships = page.getByRole("region", { name: "Owners section", exact: true });
  await expect(relationships.getByText("1 owner · You", { exact: true })).toBeVisible();
  await expect(relationships.getByText("You", { exact: true })).toBeVisible();
});

test("real directories recognize properties and owners, preserve filters and switch records", async ({
  page,
  request,
}) => {
  const first = await property(request, "Éclair Slice49 A");
  const owner = first.ownerships[0]?.partyId;
  expect(owner).toBeTruthy();
  await property(request, "Éclair Slice49 B", [owner!]);
  await property(request, "Second owner Slice49");
  const reads: URLSearchParams[] = [];
  page.on("request", (item) => {
    const url = new URL(item.url());
    if (url.pathname === "/api/operator/properties") reads.push(url.searchParams);
  });
  await page.goto("/properties?q=Éclair%20Slice49&ownershipContext=managed_for_owner");
  await expect(page.getByText("2 matching properties", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Éclair Slice49 A", exact: true })).toBeVisible();
  // The property picker and filtered directory each load one page, in either order.
  await expect(page.getByRole("combobox", { name: "Property", exact: true })).toHaveAttribute(
    "aria-busy",
    "false",
  );
  expect(reads.map((query) => Object.fromEntries(query))).toEqual(
    expect.arrayContaining([
      { q: "", status: "active", limit: "20" },
      { q: "Éclair Slice49", status: "active", limit: "50", ownershipContext: "managed_for_owner" },
    ]),
  );
  expect(reads).toHaveLength(2);
  await page.getByRole("link", { name: "Éclair Slice49 A", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Éclair Slice49 A", exact: true })).toBeVisible();
  const relationships = page.getByRole("group", { name: "Include owners", exact: true });
  const current = relationships.getByRole("checkbox", { name: "Current", exact: true });
  const former = relationships.getByRole("checkbox", { name: "Former", exact: true });
  await expect(current).toBeChecked();
  await expect(current).toBeDisabled();
  const filterHistoryLength = await page.evaluate(() => history.length);
  await former.click();
  await expect(page).toHaveURL(/relationshipScope=all/);
  await expect(former).toBeChecked();
  await current.click();
  await expect(page).toHaveURL(/relationshipScope=former/);
  await expect(current).not.toBeChecked();
  await expect(former).toBeDisabled();
  await current.click();
  await former.click();
  await expect(page).toHaveURL(/relationshipScope=current/);
  expect(await page.evaluate(() => history.length)).toBe(filterHistoryLength);
  await expect(page.getByText("Switch property", { exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "← Back to Properties", exact: true }).click();
  await expect(page).toHaveURL(/q=.*Slice49.*ownershipContext=managed_for_owner/);
  await page.goto(`/owners/${owner}/overview`);
  await expect(
    page.getByRole("heading", { level: 2, name: "Éclair Slice49 A owner", exact: true }),
  ).toBeVisible();
  await expect(page.getByText(owner!, { exact: true })).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Owner workspace", exact: true })).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "owner sections" })
    .getByRole("link", { name: "Properties", exact: true })
    .click();
  await expect(page.getByRole("region", { name: "Properties", exact: true })).toContainText(
    "2 properties",
  );
  await expect(page.getByText("Switch owner", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "All owners", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "← Back to Owners", exact: true }).click();
  await expect(page).toHaveURL(/\/owners$/);
  await page.goto("/owners?q=Slice49");
  await expect(page.getByText("2 matching owners", { exact: true })).toBeVisible();
  await page.goto("/owners?q=Éclair%20Slice49&relationshipScope=former");
  await expect(page.getByText("0 matching owners", { exact: true })).toBeVisible();
  const ownershipStatus = page.getByRole("combobox", { name: "Ownership status", exact: true });
  await expect(ownershipStatus.getByRole("option")).toHaveText([
    "Current",
    "Former",
    "Scheduled",
    "All",
  ]);
  await ownershipStatus.selectOption("all");
  await expect(page.getByText("1 matching owner", { exact: true })).toBeVisible();
});

test("independent task continuations and explicit whole-property money use composed reads", async ({
  page,
  request,
}) => {
  const item = await property(request, "Section Slice49");
  const concern = await request.post("/api/owner-concerns", {
    data: {
      ownerPartyId: item.ownerships[0].partyId,
      propertyId: item.id,
      concernType: "general_rental",
      summary: "Property overview concern preview",
      description: "Review the linked property record",
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(concern.ok(), await concern.text()).toBeTruthy();
  for (let index = 0; index < 11; index++) {
    const created = await request.post("/api/tasks", {
      data: {
        title: `Section task ${index}`,
        relatedEntityType: "property",
        relatedEntityId: item.id,
        status: "open",
        priority: "normal",
        isAllDay: false,
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(created.ok(), await created.text()).toBeTruthy();
  }
  const reads: string[] = [];
  page.on("request", (entry) => {
    if (entry.url().includes(`/api/operator/properties/${item.id}/overview`))
      reads.push(entry.url());
  });
  await page.setViewportSize({ width: 1280, height: 650 });
  await page.goto(`/properties/${item.id}/overview`);
  const tasks = page.getByRole("region", { name: "Tasks", exact: true });
  await expect(tasks).toContainText("11 matching records");
  await expect(tasks.getByRole("link", { name: /^View task for Section task / })).toHaveCount(10);
  await expect(tasks).not.toContainText("View source");
  for (const link of await tasks.getByRole("link", { name: /^View task for / }).all()) {
    await expect(link).not.toContainText(
      /[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/i,
    );
    await expect(link).toHaveAttribute("href", /^\/tasks\?record=task&id=/);
  }
  const scroller = page.getByRole("region", { name: "Property content", exact: true });
  const taskLink = tasks.getByRole("link", { name: /^View task for Section task / }).last();
  const taskHref = (await taskLink.getAttribute("href"))!;
  const taskId = new URL(taskHref, "http://localhost").searchParams.get("id");
  const overview = `/properties/${item.id}/overview`;
  const previewHref = `${overview}?sourceType=task&sourceId=${taskId}#source-detail`;
  const workRecord = page.getByRole("region", { name: "Work record", exact: true });
  const back = page.getByRole("link", { name: `← Back to ${item.displayName}`, exact: true });
  await taskLink.scrollIntoViewIfNeeded();
  const taskScroll = await scroller.evaluate((element) => element.scrollTop);
  expect(taskScroll).toBeGreaterThan(0);
  await taskLink.press("Enter");
  await expect(page).toHaveURL(taskHref);
  await expect(page.locator("#workspace-content")).toBeFocused();
  await expect(workRecord.getByRole("heading", { name: /^Section task / })).toBeInViewport();
  await expect(page.locator("#source-detail")).toHaveCount(0);
  await back.click();
  await expect(page).toHaveURL(overview);
  await expect(taskLink).toBeFocused();
  await expect.poll(() => scroller.evaluate((element) => element.scrollTop)).toBe(taskScroll);
  const concernLink = page.getByRole("link", {
    name: "View owner concern for Property overview concern preview",
  });
  await concernLink.scrollIntoViewIfNeeded();
  const concernScroll = await scroller.evaluate((element) => element.scrollTop);
  await concernLink.click();
  await expect(page).toHaveURL(/\/maintenance\?record=concern&id=/);
  await expect(
    workRecord.getByRole("heading", { name: "Property overview concern preview" }),
  ).toBeInViewport();
  await back.click();
  await expect(concernLink).toBeFocused();
  await expect.poll(() => scroller.evaluate((element) => element.scrollTop)).toBe(concernScroll);
  const readCount = reads.length;
  await page.getByRole("button", { name: "Next tasks", exact: true }).click();
  await expect(tasks.getByRole("link", { name: /^View task for Section task / })).toHaveCount(1);
  expect(reads).toHaveLength(readCount + 1);
  expect(reads.at(-1)).toContain("section=tasks");
  expect(reads.at(-1)).toContain("cursor=");
  const taskPage = page.url();
  await taskLink.click();
  await expect(workRecord.getByRole("heading", { name: /^Section task / })).toBeVisible();
  await back.click();
  await expect(page).toHaveURL(taskPage);
  await expect(taskLink).toBeFocused();
  await page.getByRole("button", { name: "First tasks", exact: true }).click();
  await expect(tasks.getByRole("link", { name: /^View task for Section task / })).toHaveCount(10);
  await page
    .getByRole("navigation", { name: "property sections", exact: true })
    .getByRole("link", { name: "Money", exact: true })
    .click();
  await expect(page.getByText("Choose an explicit period to read money activity.")).toBeVisible();
  const money = page.getByRole("region", { name: "Money", exact: true });
  await expect(money.getByRole("button", { name: "Retry section", exact: true })).toHaveCount(0);
  const period = page.getByRole("form", { name: "Money period", exact: true });
  await period.getByLabel("Money from").fill("2026-01-01");
  await period.getByLabel("Money through").fill("2026-01-31");
  await expect(page.getByText(/Whole-property activity, not owner entitlement/)).toBeVisible();
  await expect(page.getByRole("region", { name: "Money", exact: true })).toContainText(
    "Jan 1, 2026 through Jan 31, 2026",
  );
  await expect(page.getByRole("region", { name: "Money", exact: true })).toContainText("USD");
  await expect(page).toHaveURL(/fromOn=2026-01-01&throughOn=2026-01-31/);
  const record = page.getByRole("region", { name: "Record details", exact: true });
  for (const viewport of [
    { width: 1280, height: 480 },
    { width: 390, height: 560 },
  ]) {
    await page.setViewportSize(viewport);
    await page.goto(previewHref);
    await expect(
      record.getByRole("heading", { name: "Task details", exact: true }),
    ).toBeInViewport();
    const closingLink = record.getByRole("link", { name: "Close details", exact: true });
    await expect(closingLink).toBeInViewport();
    const lastFact = record.locator("dd").last();
    await lastFact.scrollIntoViewIfNeeded();
    await expect(lastFact).toBeInViewport();
    await page.evaluate(() => window.scrollTo(0, 0));
    await expect(page.locator("img.workspace-brand:visible")).toBeInViewport();

    await closingLink.click();
    await taskLink.scrollIntoViewIfNeeded();
    const scrollY = await page.evaluate(() => window.scrollY);
    await taskLink.click();
    await expect(workRecord.getByRole("heading", { name: /^Section task / })).toBeInViewport();
    await back.click();
    await expect(taskLink).toBeFocused();
    await expect.poll(() => page.evaluate(() => window.scrollY)).toBe(scrollY);
  }
});

test("expired cursor retains filters; sparse pages keep totals and continuation", async ({
  page,
  request,
}) => {
  await property(request, "Sparse Slice49");
  let calls = 0;
  await page.route("**/api/operator/properties?*", async (route) => {
    calls++;
    const url = new URL(route.request().url());
    if (url.searchParams.get("cursor") === "expired") {
      await route.fulfill({
        status: 409,
        json: { detail: { code: "operator_view_changed", message: "Expired view" } },
      });
      return;
    }
    const response = await route.fetch();
    const data = (await response.json()) as Schema["PropertyDirectoryPage"];
    await route.fulfill({ json: { ...data, items: [], nextCursor: "expired" } });
  });
  await page.goto("/properties?q=Sparse%20Slice49");
  await expect(page.getByText("1 matching property", { exact: true })).toBeVisible();
  await expect(page.getByText("No matching records on this page.")).toBeVisible();
  await page.getByRole("button", { name: "Next page", exact: true }).click();
  await expect(page.getByText(/This view changed or its continuation expired/)).toBeVisible();
  await page.getByRole("button", { name: "Refresh results" }).click();
  await expect(page).toHaveURL(/q=Sparse\+Slice49/);
  await expect(page).not.toHaveURL(/cursor=/);
  await expect(page.getByText("1 matching property", { exact: true })).toBeVisible();
  expect(calls).toBeLessThanOrEqual(4);
});

test("section failure never becomes an empty result and date errors retain input", async ({
  page,
  request,
}) => {
  const item = await property(request, "Partial Slice49");
  await page.route(`**/api/operator/properties/${item.id}/overview*`, async (route) => {
    const response = await route.fetch();
    if (!response.ok()) {
      await route.fulfill({ response });
      return;
    }
    const data = (await response.json()) as Schema["OverviewResponse"];
    const section = data.sections.maintenance;
    if (section && section.kind === "maintenance")
      data.sections.maintenance = {
        ...section,
        availability: "unavailable",
        reasonCode: "source_read_unavailable",
        sourceRevision: null,
        items: null,
        matchingTotal: null,
        nextCursor: null,
      };
    await route.fulfill({ json: data });
  });
  await page.goto(`/properties/${item.id}/overview`);
  await expect(page.getByRole("region", { name: "Maintenance", exact: true })).toHaveCount(0);
  await expect(page.getByRole("region", { name: "Owners", exact: true })).toContainText("1 owner");
  await page
    .getByRole("navigation", { name: "property sections", exact: true })
    .getByRole("link", { name: "Maintenance", exact: true })
    .click();
  const maintenance = page.getByRole("region", { name: "Maintenance", exact: true });
  await expect(maintenance).toContainText("This source is unavailable");
  await expect(
    maintenance.getByRole("button", { name: "Retry section", exact: true }),
  ).toBeVisible();
  await expect(maintenance).not.toContainText("0 matching records");
  await page
    .getByRole("navigation", { name: "property sections", exact: true })
    .getByRole("link", { name: "Money", exact: true })
    .click();
  await page.getByLabel("Money from").fill("2026-02-01");
  await page.getByLabel("Money through").fill("2026-01-01");
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Money from")).toHaveValue("2026-02-01");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

test("Owner reporting keeps the selected period and limits contributions to current properties", async ({
  page,
  request,
}) => {
  const current = await property(request, "Current owner reporting home");
  const ownerId = current.ownerships[0].partyId!;
  await property(request, "Unrelated owner reporting home");
  await page.goto(`/owners/${ownerId}/money?fromOn=2026-01-01&throughOn=2026-12-31`);
  const link = page.getByRole("link", { name: "View transactions", exact: true });
  await expect(link).toHaveAttribute(
    "href",
    `/money?tab=reporting&ownerId=${ownerId}&fromOn=2026-01-01&throughOn=2026-12-31`,
  );
  const read = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/money/properties",
  );
  await link.click();
  const response = await read;
  expect(response.ok(), await response.text()).toBeTruthy();
  const report =
    (await response.json()) as Schema["app__modules__finance__api__money_router__PropertyPageResponse"];
  expect(report.items.map((item) => item.propertyId)).toEqual([current.id]);
  await expect(
    page.getByRole("link", { name: "Back to owner money", exact: true }),
  ).toHaveAttribute("href", `/owners/${ownerId}/money?fromOn=2026-01-01&throughOn=2026-12-31`);
});

test("Owner archive explains active ownership and the Archived filter finds a former owner", async ({
  page,
  request,
}) => {
  const response = await request.post("/__test__/historical-owner");
  expect(response.ok(), await response.text()).toBeTruthy();
  const property = (await response.json()) as Schema["PropertyMutationResponse"];
  const ownerId = property.ownerships[0].partyId!;
  const ownerName = property.ownerships[0].party!.displayName;
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const ownerUrl = `/owners/${ownerId}/details`;
  await page.goto(`/owners/${ownerId}/overview`);
  await expect(page.getByRole("heading", { name: "Archiving unavailable" })).toHaveCount(0);
  await page.getByRole("link", { name: "Details", exact: true }).click();
  await expect(page).toHaveURL(ownerUrl);
  const archive = page.getByRole("region", { name: "Owner archive status" });
  await expect(archive.getByRole("heading", { name: "Archiving unavailable" })).toBeVisible();
  await expect(archive).toContainText(
    `This owner has current ownership at ${property.displayName}.`,
  );
  await expect(
    archive.getByRole("link", { name: `Review ownership at ${property.displayName}` }),
  ).toHaveAttribute("href", `/properties/${property.id}/overview`);
  const transfer = await request.put(`/api/properties/${property.id}/ownerships`, {
    data: {
      effectiveOn: today,
      ownerships: [{ ownerKind: "local_operator" }],
      expectedPropertyRevision: property.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(transfer.ok(), await transfer.text()).toBeTruthy();
  await page.goto(ownerUrl);
  await page.getByRole("link", { name: "Archive owner", exact: true }).click();
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await page.getByRole("button", { name: "Archive owner", exact: true }).click();
  await expect(page.locator(".saved-item, [aria-label='Committed result']")).toBeVisible();
  await page.goto(`/owners?q=${encodeURIComponent(ownerName)}`);
  await page.getByRole("combobox", { name: "Status", exact: true }).selectOption("archived");
  await expect(page.getByRole("combobox", { name: "Ownership status", exact: true })).toHaveValue(
    "all",
  );
  await page.getByRole("link", { name: ownerName, exact: true }).click();
  await page.getByRole("link", { name: "Details", exact: true }).click();
  await page.getByRole("link", { name: "Restore owner", exact: true }).click();
  await page.getByRole("button", { name: "Restore owner", exact: true }).click();
  await expect(page.locator(".saved-item, [aria-label='Committed result']")).toBeVisible();
  await page.goto(ownerUrl);
  await expect(page.getByRole("link", { name: "Archive owner", exact: true })).toBeVisible();
});

test("Owner Overview offers contextual actions only when the workspace can write", async ({
  page,
  request,
}) => {
  const item = await property(request, "Owner action availability fixture");
  const ownerId = item.ownerships[0].partyId!;
  const path = `/owners/${ownerId}/overview`;
  await page.goto(path);
  await expect(page.getByRole("link", { name: "Add task", exact: true })).toHaveAttribute(
    "href",
    `/tasks?workflow=task.create&relatedEntityType=party&relatedEntityId=${ownerId}`,
  );
  await expect(page.getByRole("link", { name: "Record concern", exact: true })).toHaveAttribute(
    "href",
    `/maintenance?workflow=owner_concern.create&ownerId=${ownerId}`,
  );
  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    const bootstrap = (await response.json()) as Schema["BootstrapResponse"];
    await route.fulfill({ response, json: { ...bootstrap, canWrite: false } });
  });
  await page.goto(path);
  await expect(page.getByRole("link", { name: "View owner concerns", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Record concern", exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: "Add task", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Add contact details", exact: true })).toHaveCount(
    0,
  );
});

test("property concern actions follow current ownership, archive status and workspace access", async ({
  page,
  request,
}) => {
  const item = await property(request, "Managed concern source");
  const path = `/properties/${item.id}/overview`;
  const concern = page.getByRole("link", { name: "Record concern", exact: true });
  await page.goto(path);
  await expect(concern).toHaveAttribute(
    "href",
    `/maintenance?workflow=owner_concern.create&propertyId=${item.id}`,
  );

  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    const bootstrap = (await response.json()) as Schema["BootstrapResponse"];
    await route.fulfill({ response, json: { ...bootstrap, canWrite: false } });
  });
  await page.reload();
  await expect(page.getByRole("link", { name: "View property concerns" })).toBeVisible();
  await expect(concern).toHaveCount(0);
  await page.getByRole("link", { name: "Maintenance", exact: true }).last().click();
  await expect(page.getByRole("region", { name: "Maintenance section" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Record new issue" })).toHaveCount(0);
  await page.unroute("**/api/operator/bootstrap");

  const archived = await request.post(`/api/properties/${item.id}/archive`, {
    data: {
      confirmed: true,
      expectedPropertyRevision: item.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(archived.ok(), await archived.text()).toBeTruthy();
  await page.goto(path);
  await expect(page.getByRole("button", { name: "Restore property", exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "View property concerns" })).toBeVisible();
  await expect(concern).toHaveCount(0);
});
