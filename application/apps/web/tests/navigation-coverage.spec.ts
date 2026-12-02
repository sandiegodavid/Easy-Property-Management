// Navigation coverage for shell and workspace paths the topical suites reach
// only by deep link, or not at all: the sidebar tour, the search entry and
// its shortcut, the skip link, owner workspace tabs, the property documents
// tab, Money tab clicks, owners directory search, and the settings index.
import { expect, test, type APIRequestContext } from "@playwright/test";
import type { components } from "@epm/contracts/generated";

type Schema = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}

async function propertyWithOwner(
  request: APIRequestContext,
  propertyName: string,
  ownerName: string,
) {
  const property = await post<Schema["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: propertyName,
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
        inlineParty: { partyKind: "individual", displayName: ownerName },
      },
    ],
  });
  return { property, ownerId: property.ownerships[0].partyId!, ownerName };
}

test("sidebar tour opens every primary destination and Settings", async ({ page }) => {
  await page.goto("/home");
  const nav = page.getByRole("navigation", { name: "Primary navigation", exact: true });
  for (const [label, url, heading] of [
    ["Properties", "/properties", "Properties"],
    ["Owners", "/owners", "Owners"],
    ["Tenants", "/tenants", "Tenants"],
    ["Leasing", "/leasing", "Leasing"],
    ["Money", "/money", "Money"],
    ["Maintenance", "/maintenance", "Maintenance"],
    ["Providers", "/providers", "Providers"],
    ["Home", "/home", "Your day, in view"],
  ] as const) {
    await nav.getByRole("link", { name: label, exact: true }).click();
    await expect(page).toHaveURL(url);
    await expect(page.locator("#workspace-content h2").first()).toHaveText(heading);
  }
  await page.getByRole("link", { name: "Settings", exact: true }).click();
  await expect(page).toHaveURL("/settings");
  await expect(page.locator("#workspace-content h2").first()).toHaveText(
    "Appearance and navigation",
  );
});

test("Search link and both shortcuts focus the query without clearing it", async ({ page }) => {
  const search = page.getByRole("textbox", { name: "Search records", exact: true });
  await page.goto("/properties");
  await page.getByRole("link", { name: "Search (Ctrl/⌘ K)", exact: true }).click();
  await expect(page).toHaveURL("/search");
  await expect(search).toBeFocused();
  for (const shortcut of ["Control+k", "Meta+k"]) {
    await page.goto("/properties");
    await page
      .getByRole("link", { name: "Skip to content", exact: true })
      .waitFor({ state: "attached" });
    await page.keyboard.press(shortcut);
    await expect(page).toHaveURL("/search");
    await expect(search).toBeFocused();
    await page.keyboard.type("Alder");
    await expect(page).toHaveURL(/q=Alder/);
    await page.getByRole("checkbox", { name: "Include archived records" }).focus();
    await page.keyboard.press(shortcut);
    await expect(search).toBeFocused();
    await expect(search).toHaveValue("Alder");
  }
});

test("skip link moves focus to the workspace content", async ({ page }) => {
  await page.goto("/home");
  await page.getByRole("link", { name: "Skip to content", exact: true }).focus();
  await page.keyboard.press("Enter");
  await expect(page.locator("#workspace-content")).toBeFocused();
});

test("owner workspace tabs open every section and View transactions keeps the owner and period", async ({
  page,
  request,
}) => {
  const token = crypto.randomUUID().slice(0, 8);
  const ownerName = `Cedar Grove owner tabs ${token}`;
  const { ownerId } = await propertyWithOwner(request, `Owner tabs ${token}`, ownerName);
  await page.goto(`/owners/${ownerId}/overview`);
  const title = page.locator(".directory-heading .record-title-line");
  const name = title.getByRole("heading", { name: ownerName, exact: true });
  const badges = title.locator(".record-badges");
  await expect(badges.locator(".record-pill")).toHaveText(["Person", "Active"]);
  await page.setViewportSize({ width: 1280, height: 900 });
  const wideName = (await name.boundingBox())!;
  expect((await badges.boundingBox())!.x).toBeGreaterThanOrEqual(wideName.x + wideName.width);
  await page.setViewportSize({ width: 320, height: 900 });
  const narrowName = (await name.boundingBox())!;
  expect((await badges.boundingBox())!.y).toBeGreaterThanOrEqual(narrowName.y + narrowName.height);
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.locator("#workspace-content")).not.toContainText("Source:");
  await expect(page.locator(".directory-heading")).not.toContainText("View in Money");
  const tabs = page.getByRole("navigation", { name: "owner sections", exact: true });
  await expect(tabs.getByRole("link")).toHaveText([
    "Overview",
    "Properties",
    "Leases",
    "Money",
    "Maintenance",
    "Conversations",
    "Details",
  ]);
  for (const name of ["Tasks section", "Owner concerns section", "Information review section"]) {
    await expect(page.getByRole("region", { name, exact: true })).toBeVisible();
  }
  await expect(page.locator(".context-section")).toHaveCount(3);
  for (const [section, label] of [
    ["properties", "Properties"],
    ["leases", "Leases"],
    ["money", "Money"],
    ["maintenance", "Maintenance"],
    ["conversations", "Conversations"],
    ["details", "Details"],
    ["overview", "Overview"],
  ]) {
    await tabs.getByRole("link", { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`/owners/${ownerId}/${section}([?#]|$)`));
    await expect(tabs.getByRole("link", { name: label, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
    await expect(page.locator("#workspace-content")).toBeVisible();
    await expect(page.locator("#workspace-content").getByRole("heading", { level: 2 })).toHaveText([
      ownerName,
    ]);
    await expect(badges.locator(".record-pill")).toHaveText(["Person", "Active"]);
    await expect(page.getByText("Person", { exact: true })).toHaveCount(1);
    const ownershipStatus = page.getByRole("combobox", { name: "Ownership status", exact: true });
    if (section === "properties") {
      await expect(ownershipStatus.getByRole("option")).toHaveText(["Current", "Former", "All"]);
    } else {
      await expect(ownershipStatus).toHaveCount(0);
    }
  }
  await expect(page.locator(".context-section")).toHaveCount(3);
  await page.goto(`/owners/${ownerId}/money`);
  const period = page.getByRole("form", { name: "Money period", exact: true });
  await period.getByLabel("Money from").fill("2026-02-01");
  await period.getByLabel("Money through").fill("2026-02-28");
  const transactions = page.getByRole("link", { name: "View transactions", exact: true });
  await expect(transactions).toBeVisible();
  await Promise.all([
    page.waitForRequest((request) => {
      const url = new URL(request.url());
      return (
        url.pathname === "/api/owner-rent-reports" &&
        url.searchParams.get("ownerPartyId") === ownerId &&
        url.searchParams.get("receivedFrom") === "2026-02-01" &&
        url.searchParams.get("receivedTo") === "2026-02-28"
      );
    }),
    transactions.click(),
  ]);
  await expect(page).toHaveURL(
    `/money?tab=reports&ownerId=${ownerId}&receivedFrom=2026-02-01&receivedTo=2026-02-28`,
  );
  await expect(page.getByText(`Showing ${ownerName}’s records.`)).toBeVisible();
});

test("Owner Overview opens full work records and restores the list position and focus", async ({
  page,
  request,
}) => {
  const { property, ownerId, ownerName } = await propertyWithOwner(
    request,
    "Owner work navigation property",
    "Owner work navigation fixture",
  );
  for (let index = 1; index <= 11; index++) {
    await post(request, "/api/tasks", {
      title: `Owner work task ${index}`,
      relatedEntityType: "property",
      relatedEntityId: property.id,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
  }
  await post(request, "/api/owner-concerns", {
    ownerPartyId: ownerId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Owner work concern",
    description: "Discuss the property",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.setViewportSize({ width: 390, height: 560 });
  await page.goto(`/owners/${ownerId}/overview?relationshipScope=current`);
  const tasks = page.getByRole("region", { name: "Tasks", exact: true });
  const task = tasks.getByRole("link", { name: /^View task for Owner work task / });
  await expect(task).toHaveCount(10);
  await page.getByRole("button", { name: "Next tasks", exact: true }).click();
  await expect(task).toHaveCount(1);
  const overview = page.url();
  const concern = page.getByRole("link", { name: "View owner concern for Owner work concern" });
  const work = page.getByRole("region", { name: "Work record", exact: true });
  const back = work.getByRole("link", { name: `← Back to ${ownerName}`, exact: true });
  const scroll = () => page.evaluate(() => window.scrollY);
  for (const [trigger, url, heading] of [
    [task, /\/tasks\?record=task&id=/, /^Owner work task /],
    [concern, /\/maintenance\?record=concern&id=/, "Owner work concern"],
  ] as const) {
    await trigger.scrollIntoViewIfNeeded();
    const previousScroll = await scroll();
    expect(previousScroll).toBeGreaterThan(0);
    await trigger.press("Enter");
    await expect(page).toHaveURL(url);
    await expect(work.getByRole("heading", { name: heading })).toBeInViewport();
    await back.click();
    await expect(page).toHaveURL(overview);
    await expect(trigger).toBeFocused();
    await expect.poll(scroll).toBe(previousScroll);
  }
});

test("owner contact actions return to Details with the saved changes", async ({
  page,
  request,
}) => {
  const ownerName = `Contact owner ${crypto.randomUUID().slice(0, 8)}`;
  const { ownerId } = await propertyWithOwner(request, "Owner contact property", ownerName);
  const details = `/owners/${ownerId}/details?relationshipScope=current`;
  await page.goto(`/owners/${ownerId}/overview?relationshipScope=current`);
  await expect(page.getByRole("link", { name: "Manage contact details" })).toHaveCount(0);
  const contacts = page.getByRole("region", { name: "Contact details", exact: true });
  await expect(contacts).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "owner sections" })
    .getByRole("link", { name: "Details", exact: true })
    .click();
  await expect(page).toHaveURL(details);
  await expect(page.getByRole("region", { name: "Relationships", exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Ownership status")).toHaveCount(0);
  await expect(contacts.getByRole("button", { name: "Edit name and identity" })).toBeVisible();
  await expect(contacts.getByText("No active contact details recorded.")).toBeVisible();
  await contacts.getByRole("button", { name: "Add contact details" }).click();
  await expect(page.getByRole("link", { name: `← Back to ${ownerName}` })).toHaveAttribute(
    "href",
    details,
  );
  await page.getByLabel("Email (required)", { exact: true }).fill("contact@example.com");
  await page.getByRole("button", { name: "Add contact details", exact: true }).click();
  await page.getByRole("link", { name: "Back to owner details", exact: true }).click();
  await expect(page).toHaveURL(details);
  const email = contacts.getByRole("listitem").filter({ hasText: "contact@example.com" });
  await expect(email.getByText("Primary", { exact: true })).toBeVisible();
  await expect(email.getByRole("button", { name: "Remove", exact: true })).toBeVisible();
  await email.getByRole("button", { name: "Edit", exact: true }).click();
  await page.getByLabel("Email (required)", { exact: true }).fill("updated@example.com");
  await page.getByRole("button", { name: "Save contact details", exact: true }).click();
  await page.getByRole("link", { name: "Back to owner details", exact: true }).click();
  await expect(page).toHaveURL(details);
  await expect(
    contacts.getByRole("link", { name: "updated@example.com", exact: true }),
  ).toHaveAttribute("href", "mailto:updated@example.com");
  await contacts.getByRole("button", { name: "Add contact details" }).click();
  await page.getByLabel("Contact type (required)").selectOption("phone");
  await page.getByLabel("Phone number (required)").fill("+1 (503) 555-0101 x42");
  await page.getByRole("button", { name: "Add contact details", exact: true }).click();
  await page.getByRole("link", { name: "Back to owner details", exact: true }).click();
  await expect(
    contacts.getByRole("link", { name: "+1 (503) 555-0101 ext. 42", exact: true }),
  ).toHaveAttribute("href", "tel:+15035550101;ext=42");
  await contacts.getByRole("button", { name: "Add contact details" }).click();
  await page.getByLabel("Contact type (required)").selectOption("mailing_address");
  await page.getByLabel("Mailing address (required)").fill("10 Maple Street\nPortland, OR 97201");
  await page.getByRole("button", { name: "Add contact details", exact: true }).click();
  await page.getByRole("link", { name: "Back to owner details", exact: true }).click();
  await expect(
    contacts.getByRole("link", { name: /10 Maple Street.*opens Google Maps/ }),
  ).toHaveAttribute(
    "href",
    "https://www.google.com/maps/search/?api=1&query=10+Maple+Street%2C+Portland%2C+OR+97201",
  );
});

test("property documents tab opens the documents section", async ({ page, request }) => {
  const property = await post<Schema["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Documents tab ${crypto.randomUUID().slice(0, 8)}`,
    addressLine1: "10 Maple Street",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    propertyType: "single_family_home",
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerships: [{ ownerKind: "local_operator" }],
  });
  await page.goto(`/properties/${property.id}/overview`);
  const tabs = page.getByRole("navigation", { name: "property sections", exact: true });
  await expect(tabs.getByRole("link")).toHaveText([
    "Overview",
    "Occupancy & availability",
    "Leases",
    "Money",
    "Maintenance",
    "Conversations",
    "Documents",
    "Property setup",
  ]);
  for (const [section, label] of [
    ["overview", "Overview"],
    ["units", "Occupancy & availability"],
    ["leases", "Leases"],
    ["money", "Money"],
    ["maintenance", "Maintenance"],
    ["conversations", "Conversations"],
    ["documents", "Documents"],
    ["setup", "Property setup"],
  ])
    await expect(tabs.getByRole("link", { name: label, exact: true })).toHaveAttribute(
      "href",
      new RegExp(`^/properties/${property.id}/${section}(\\?|$)`),
    );
  await tabs.getByRole("link", { name: "Documents", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/properties/${property.id}/documents([?#]|$)`));
  await expect(tabs.getByRole("link", { name: "Documents", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  const documents = page.getByRole("region", { name: "documents availability", exact: true });
  await expect(documents.getByRole("status")).toHaveText(
    "This workflow is scheduled for a later UI slice. No records have been loaded.",
  );
});

test("Money views tabs switch sections by click and mark the active tab", async ({ page }) => {
  await page.goto("/money");
  const views = page.getByRole("navigation", { name: "Money views", exact: true });
  for (const [label, tab] of [
    ["Expenses", "expenses"],
    ["Deposits", "deposits"],
    ["Scheduled checks", "checks"],
    ["Owner reports", "reports"],
    ["Expense categories", "categories"],
    ["Received rent", "receipts"],
    ["Rent", "rent"],
  ] as const) {
    await views.getByRole("link", { name: label, exact: true }).click();
    await expect(page).toHaveURL(new RegExp(`[?&]tab=${tab}(&|$)`));
    await expect(page.getByRole("region", { name: `${label} records`, exact: true })).toBeVisible();
    await expect(views.getByRole("link", { name: label, exact: true })).toHaveAttribute(
      "aria-current",
      "page",
    );
  }
  await views.getByRole("link", { name: "Reporting", exact: true }).click();
  await expect(page).toHaveURL(/[?&]tab=reporting(&|$)/);
  await expect(views.getByRole("link", { name: "Reporting", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
});

test("owners directory search narrows to the matching owner and opens its overview", async ({
  page,
  request,
}) => {
  const token = crypto.randomUUID().slice(0, 8);
  const alpha = await propertyWithOwner(
    request,
    `Owner search ${token} Alpha`,
    `Owner Search ${token} Alpha`,
  );
  const beta = await propertyWithOwner(
    request,
    `Owner search ${token} Beta`,
    `Owner Search ${token} Beta`,
  );
  await page.goto("/owners");
  const search = page.getByRole("textbox", { name: "Search owners", exact: true });
  const alphaLink = page.getByRole("link", { name: alpha.ownerName, exact: true });
  const betaLink = page.getByRole("link", { name: beta.ownerName, exact: true });
  await search.fill(token);
  await expect(alphaLink).toBeVisible();
  await expect(betaLink).toBeVisible();
  await expect(page.getByText("2 matching owners", { exact: true })).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Status", exact: true })).toHaveValue("active");
  await expect(page.getByRole("combobox", { name: "Ownership status" })).toHaveValue("current");
  await expect(alphaLink).toHaveAttribute(
    "href",
    `/owners/${alpha.ownerId}/overview?relationshipScope=current`,
  );
  await search.fill(alpha.ownerName);
  await expect(alphaLink).toBeVisible();
  await expect(betaLink).toHaveCount(0);
  await page.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(page).toHaveURL("/owners");
  await expect(search).toHaveValue("");
  await expect(betaLink).toBeVisible();
  await alphaLink.click();
  await expect(page).toHaveURL(new RegExp(`/owners/${alpha.ownerId}/overview([?#]|$)`));
});

test("settings index links to implemented sections and removed placeholders stay unavailable", async ({
  page,
}) => {
  await page.goto("/settings");
  await expect(page.locator("#workspace-content h2").first()).toHaveText(
    "Appearance and navigation",
  );
  await page.getByRole("link", { name: "Provider categories", exact: true }).click();
  await expect(page).toHaveURL("/settings/provider-categories");
  await expect(page.locator("#workspace-content h2").first()).toHaveText("Provider categories");
  await page.getByRole("link", { name: "← Back to Settings", exact: true }).click();
  await expect(page).toHaveURL("/settings");
  const settings = page.getByRole("navigation", { name: "Settings sections", exact: true });
  await expect(settings.getByRole("link")).toHaveText(["Provider categories", "AI assistance"]);
  await settings.getByRole("link", { name: "AI assistance", exact: true }).click();
  await expect(page).toHaveURL("/settings/ai");
  await expect(
    page.getByRole("heading", { name: "Built-in AI assistance", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "← Back to Settings", exact: true }).click();
  await expect(page).toHaveURL("/settings");
  const removed = await page.goto("/settings/workspace");
  expect(removed?.status()).toBe(404);
  for (const section of ["navigation", "appearance"]) {
    await page.goto(`/settings/${section}`);
    await expect(page.locator("#workspace-content h2").first()).toHaveText(
      "Appearance and navigation",
    );
    await expect(page.getByRole("link", { name: "← Back to Settings", exact: true })).toHaveCount(
      1,
    );
  }
});
