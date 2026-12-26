import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";

type Schemas = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

test("leasing directory shows named rentals with clear filters and responsive lease cards", async ({
  page,
  request,
}, testInfo) => {
  const year = new Date().getUTCFullYear() + 1;
  const f = await fixture(request, false, false, `${year}-05-01`);
  const reads: string[] = [];
  page.on("request", (entry) => {
    if (entry.url().includes("/api/leases/directory")) reads.push(entry.url());
  });
  await page.goto(`/leasing?propertyId=${f.property.id}`);
  const directory = page.getByRole("region", { name: "Leasing", exact: true });
  await expect(
    directory.getByRole("button", { name: "Create lease draft", exact: true }),
  ).toBeVisible();
  await expect(directory.getByText("1 matching lease", { exact: true })).toBeVisible();
  const card = directory.getByRole("link", { name: new RegExp(f.property.displayName) });
  await expect(card).toHaveAttribute("href", `/leases/${f.lease.id}`);
  await expect(card).not.toContainText("View lease");
  await expect(card.getByRole("heading", { name: f.property.displayName })).toBeVisible();
  await expect(card).toContainText(f.property.spaces[0].displayName);
  await expect(card).toContainText(`Apr 30, ${year}`);
  await expect(card).toContainText("Draft");
  await expect(directory).not.toContainText(f.property.id);
  await expect(directory).not.toContainText(f.lease.spaceId);
  await expect(directory.getByText(/Record a draft, review and execute/)).toHaveCount(0);
  expect(reads).toHaveLength(1);
  expect(new URL(reads[0]).searchParams.get("limit")).toBe("25");
  for (const theme of ["light", "dark"]) {
    await page.evaluate((appearance) => {
      document.documentElement.dataset.theme = appearance;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await directory.screenshot({ path: testInfo.outputPath(`leasing-${theme}-${width}.png`) });
    }
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(".lease-directory", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
        })
      ).violations.map((item) => item.id),
    );
    expect(violations).toEqual([]);
  }
  await directory.getByLabel("Lease status", { exact: true }).selectOption("ended");
  await expect(
    directory.getByRole("heading", { name: "No leases match these filters" }),
  ).toBeVisible();
  await directory.getByLabel("Lease status", { exact: true }).selectOption("draft");
  await expect(directory.getByText("1 matching lease", { exact: true })).toBeVisible();
  await card.press("Enter");
  await expect(page).toHaveURL(`/leases/${f.lease.id}`);
});

test("lease end shows the last covered day while preserving the stored exclusive boundary", async ({
  page,
  request,
}) => {
  const boundary = `${new Date().getUTCFullYear() + 1}-05-01`;
  const f = await fixture(request, false, false, boundary);
  const covered = `Apr 30, ${boundary.slice(0, 4)}`;
  await page.goto(`/leases/${f.lease.id}`);
  const milestones = page.getByRole("region", { name: "Lease milestones", exact: true });
  const back = page.getByRole("link", { name: "← Back to Leasing", exact: true });
  await expect(back).toHaveAttribute("href", "/leasing");
  const heading = page
    .getByRole("region", { name: "Lease workspace", exact: true })
    .getByRole("heading", { level: 2 });
  await expect(heading).toBeVisible();
  expect((await back.boundingBox())!.y).toBeLessThan((await heading.boundingBox())!.y);
  await expect(
    milestones
      .locator(".lease-detail-facts > div")
      .filter({ has: page.getByText("Lease ends on", { exact: true }) }),
  ).toHaveText(`Lease ends onApr 30, ${boundary.slice(0, 4)}`);
  await expect(page.getByText("Lease ends on", { exact: true })).toHaveCount(1);
  await back.click();
  await expect(page).toHaveURL(/\/leasing$/);
  await execute(request, f);
  for (const tab of ["leases"]) {
    await page.goto(`/properties/${f.property.id}/${tab}`);
    const leases = page.getByRole("region", { name: "Leases", exact: true });
    await expect(leases).toContainText(`through ${covered}`);
    await expect(leases).not.toContainText(boundary);
  }
  const stored = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await stored.json()) as Schemas["LeaseResponse"]).contractEndsOn).toBe(boundary);
});

test("property archive names a signed lease and rejects the direct write", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  const propertyResponse = await request.get(`/api/properties/${f.property.id}`);
  expect(propertyResponse.ok()).toBeTruthy();
  const property = (await propertyResponse.json()) as Schemas["PropertyMutationResponse"];
  await page.goto(`/properties?workflow=portfolio.property.archive&target=${property.id}`);
  const ready = page.getByRole("region", { name: "Archive readiness" });
  await expect(
    ready.getByRole("link", { name: "Review signed lease", exact: true }),
  ).toHaveAttribute("href", `/leases/${f.lease.id}`);
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await expect(page.getByRole("button", { name: "Archive property", exact: true })).toBeDisabled();
  const archive = await request.post(`/api/properties/${property.id}/archive`, {
    data: {
      confirmed: true,
      expectedPropertyRevision: property.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(archive.status()).toBe(400);
  expect(await archive.text()).toContain("Resolve the signed lease");
  const unchanged = await request.get(`/api/properties/${property.id}`);
  expect(await unchanged.json()).toMatchObject({
    status: "active",
    propertyRevision: property.propertyRevision,
  });
});

test("property leases show tenant names with direct identity and lease links", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  await page.goto(`/properties/${f.property.id}/leases`);
  const leases = page.getByRole("region", { name: "Leases", exact: true });
  await expect(leases.getByRole("link", { name: f.tenant.displayName, exact: true })).toBeVisible();
  const tenantLine = leases
    .locator("li")
    .filter({ has: page.getByRole("link", { name: f.tenant.displayName, exact: true }) })
    .first();
  await expect(tenantLine).not.toContainText(/\d{4}-\d{2}-\d{2}/);
  await expect(leases.getByRole("link", { name: "View lease", exact: true })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}`,
  );
  await leases.getByRole("link", { name: f.tenant.displayName, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/tenants\\?identity=${f.tenant.id}`));
});

test("property pages remain usable when tenant previews are unavailable", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  await page.route(`**/api/operator/properties/${f.property.id}/overview*`, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Schemas["OverviewResponse"];
    const sections = Object.fromEntries(
      Object.entries(body.sections).map(([key, section]) => [
        key,
        section.kind === "leases"
          ? {
              ...section,
              items: section.items?.map((item) =>
                Object.fromEntries(
                  Object.entries(item).filter(
                    ([name]) => name !== "tenants" && name !== "tenantCount",
                  ),
                ),
              ),
            }
          : section,
      ]),
    );
    await route.fulfill({ json: { ...body, sections } });
  });
  await page.goto(`/properties/${f.property.id}/overview`);
  await expect(page.getByRole("region", { name: "Owners", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Leases", exact: true })).toHaveCount(0);
  await expect(page.getByText("Unexpected Application Error!", { exact: true })).toHaveCount(0);
  await page
    .getByRole("navigation", { name: "property sections", exact: true })
    .getByRole("link", { name: "Leases", exact: true })
    .click();
  await expect(page).toHaveURL(`/properties/${f.property.id}/leases`);
  const leases = page.getByRole("region", { name: "Leases", exact: true });
  await expect(leases).toContainText("Tenant details are unavailable here.");
  await expect(page.getByText("Unexpected Application Error!", { exact: true })).toHaveCount(0);
  await expect(leases.getByText("Tenants: None recorded", { exact: true })).toHaveCount(0);
  const leaseLink = leases.getByRole("link", { name: "View lease", exact: true });
  await expect(leaseLink).toHaveAttribute("href", `/leases/${f.lease.id}`);
  await leaseLink.click();
  await expect(page).toHaveURL(`/leases/${f.lease.id}`);
  await expect(page.getByRole("region", { name: "Lease workspace", exact: true })).toBeVisible();
});

test("Lease documents resume with original bytes and reconcile one committed upload", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/leases/${f.lease.id}`);
  const documents = page.getByRole("region", {
    name: "Lease documents",
    exact: true,
  });
  await documents.getByRole("link", { name: "Attach lease document", exact: true }).click();
  const attachment = {
    name: "signed-lease.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Signed lease document for retained evidence"),
  };
  const saving = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" && response.url().includes("/api/operator/recovery/"),
  );
  await page.getByLabel("Evidence file (required)", { exact: true }).setInputFiles(attachment);
  const recovery = (await (await saving).json()) as Schemas["RecoveryResponse"];
  await page.goto(
    `/money?workflow=file.upload&leaseId=${f.lease.id}&entityType=lease&entityId=${f.lease.id}&resume=${recovery.id}`,
  );
  await page.getByRole("button", { name: "Attach supporting evidence", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Select the evidence file");
  await page.getByLabel("Evidence file (required)", { exact: true }).setInputFiles(attachment);
  let writes = 0;
  await page.route("**/api/files", async (route) => {
    if (route.request().method() === "POST") {
      writes++;
      await route.fetch();
      await route.abort("failed");
    } else await route.continue();
  });
  await page.getByRole("button", { name: "Attach supporting evidence", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(writes).toBe(1);
  const response = await request.get(`/api/leases/${f.lease.id}`);
  const lease = (await response.json()) as Schemas["LeaseResponse"];
  expect(lease.files).toHaveLength(1);
  expect(lease.leaseRevision).toBe(f.lease.leaseRevision);
  let metadataReads = 0;
  page.on("request", (request) => {
    if (/\/api\/files\/[0-9a-f-]{36}$/.test(new URL(request.url()).pathname)) metadataReads++;
  });
  await page.locator(".parent-back-link").click();
  await expect(page).toHaveURL(`/leases/${f.lease.id}`);
  await expect(
    documents.getByRole("link", { name: "Download signed-lease.txt", exact: true }),
  ).toBeVisible();
  expect(metadataReads).toBe(0);
  const metadataRead = page.waitForResponse(
    (response) => new URL(response.url()).pathname === `/api/files/${lease.files[0].id}`,
  );
  await documents.getByText("Metadata and history: signed-lease.txt", { exact: true }).click();
  const metadata = (await (await metadataRead).json()) as Schemas["FileMetadataResponse"];
  expect(metadata.contentSha256).toBe(lease.files[0].contentSha256);
  const evidence = documents.locator("details[open]");
  await expect(evidence).toContainText(attachment.name);
  await expect(evidence).toContainText("Verified at");
  await expect(evidence).not.toContainText(metadata.contentSha256);
  expect(metadataReads).toBe(1);
});

test("termination documents and full proposal context preserve truthful occupancy", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const executed = await execute(request, f);
  const created = await request.post(`/api/leases/${f.lease.id}/termination-cases`, {
    data: {
      reason: "job_relocation",
      noticeReceivedOn: f.today,
      requestedTerminationOn: f.today,
      expectedMoveOutOn: f.today,
      tenantExplanation: "Moving for work",
      contractClauseReference: "Clause 12",
      expectedLeaseRevision: executed.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(created.ok(), await created.text()).toBe(true);
  const item = (await created.json()) as Schemas["TerminationCaseMutationResponse"];
  const proposed = await request.post(`/api/termination-cases/${item.id}/proposals`, {
    data: {
      proposedTerminationOn: f.today,
      expectedMoveOutOn: f.today,
      terminationFeeMinor: 20500,
      currencyCode: "USD",
      feeWaived: false,
      replacementTenantCondition: "Operator review required",
      accessArrangement: "By appointment",
      responseDueOn: f.today,
      expectedLeaseRevision: item.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(proposed.ok(), await proposed.text()).toBe(true);
  await page.goto(`/leases/${f.lease.id}`);
  const requests = page.getByRole("region", { name: "Termination requests", exact: true });
  await expect(requests.locator(".record-pill").first()).toBeVisible();
  for (const text of await requests.locator(".record-pill").allTextContents())
    expect(text).toMatch(/^[A-Z]/);
  await expect(requests).toContainText("Moving for work");
  await expect(requests).toContainText("Clause 12");
  await expect(requests).toContainText("USD 205.00");
  await expect(requests).toContainText("By appointment");
  await requests.getByRole("link", { name: "Attach termination document", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Purpose (required)", exact: true })
    .selectOption("relocation_support");
  await page.getByLabel("Evidence file (required)", { exact: true }).setInputFiles({
    name: "relocation.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Voluntarily supplied relocation evidence"),
  });
  await save(page, "Attach supporting evidence");
  await page.locator(".parent-back-link").click();
  await expect(requests).toContainText("relocation.txt");
  const leaseResponse = await request.get(`/api/leases/${f.lease.id}`);
  const lease = (await leaseResponse.json()) as Schemas["LeaseResponse"];
  expect(lease.status).toBe("executed");
  expect(lease.actualMoveOutOn).toBeNull();
  expect(lease.files).toEqual([]);
  const spaceResponse = await request.get(`/api/spaces/${lease.spaceId}/status`);
  expect(
    ((await spaceResponse.json()) as Schemas["SpaceStatusResponse"]).currentOccupancy.sourceId,
  ).toBe(lease.id);
});

test("lease details organize names, dates, rent and actions without technical clutter", async ({
  page,
  request,
}, testInfo) => {
  const f = await fixture(request);
  const other = await fixture(request);
  const added = await request.post(`/api/leases/${f.lease.id}/participants`, {
    data: {
      tenantPartyId: other.tenant.id,
      participantRole: "co_tenant",
      expectedLeaseRevision: f.lease.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(added.ok(), await added.text()).toBe(true);
  f.lease = (await added.json()) as Schemas["LeaseMutationResponse"];
  const nameReads: string[] = [];
  page.on("request", (entry) => {
    if (new URL(entry.url()).pathname === "/api/parties/names") nameReads.push(entry.url());
  });
  await page.goto(`/leases/${f.lease.id}`);
  const workspace = page.getByRole("region", { name: "Lease workspace", exact: true });
  await expect(
    workspace.getByRole("heading", { name: "Residential lease", exact: true }),
  ).toBeVisible();
  await expect(
    workspace.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toHaveAttribute("href", `/properties/${f.property.id}/overview`);
  const participants = workspace.getByRole("region", { name: "Lease participants", exact: true });
  for (const tenant of [f.tenant, other.tenant]) {
    await expect(
      participants.getByRole("link", { name: tenant.displayName, exact: true }),
    ).toHaveAttribute("href", `/tenants?identity=${tenant.id}`);
    await expect(workspace).not.toContainText(tenant.id);
  }
  expect(nameReads).toHaveLength(1);
  expect(new URL(nameReads[0]).searchParams.getAll("ids")).toHaveLength(2);
  const rentalLink = workspace.getByRole("region", { name: "Lease property" }).getByRole("link", {
    name: f.property.spaces[0].displayName,
    exact: true,
  });
  await expect(rentalLink).toHaveAttribute(
    "href",
    `/properties/${f.property.id}/units#rental-${f.lease.spaceId}`,
  );
  await expect(workspace).not.toContainText(f.lease.id);
  await expect(workspace.getByText("Lease revision", { exact: true })).toHaveCount(0);
  await expect(workspace.getByText("Not recorded", { exact: true })).toHaveCount(0);
  await expect(
    workspace.getByRole("button", { name: "Record signed lease", exact: true }),
  ).toBeVisible();
  await expect(workspace.getByText("No fixed end date", { exact: true })).toBeVisible();
  await expect(workspace.getByText("Rent schedule needs review.")).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await workspace.screenshot({
        path: testInfo.outputPath(`lease-details-${theme}-${width}.png`),
      });
    }
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(".lease-detail", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
        })
      ).violations.map((entry) => entry.id),
    );
    expect(violations).toEqual([]);
  }
  await execute(request, f);
  await page.reload();
  await expect(workspace.locator(".lease-detail-heading")).toContainText("Signed");
  await expect(
    workspace.getByRole("link", { name: "Set up rent schedule", exact: true }),
  ).toHaveAttribute(
    "href",
    `/money?workflow=finance.rent_expectation.synchronize&target=${f.lease.id}&leaseId=${f.lease.id}&leaseTermId=${f.lease.terms[0].id}`,
  );
  await expect(
    workspace.getByRole("link", { name: "Edit dates & notes", exact: true }),
  ).toHaveCount(0);
  await expect(
    workspace.getByRole("link", { name: "Record lease end", exact: true }),
  ).toBeVisible();
  await workspace.getByRole("link", { name: "Record lease end", exact: true }).click();
  await expect(page).toHaveURL(/workflow=lease.end/);
});

test("unavailable participant names do not hide lease facts or tenant links", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.route("**/api/parties/names?*", (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  );
  await page.goto(`/leases/${f.lease.id}`);
  const participants = page.getByRole("region", { name: "Lease participants", exact: true });
  await expect(participants.getByRole("alert")).toContainText("Participant names are unavailable");
  await expect(
    participants.getByRole("link", { name: "View tenant details", exact: true }),
  ).toHaveAttribute("href", `/tenants?identity=${f.tenant.id}`);
  await expect(page.getByRole("region", { name: "Lease terms", exact: true })).toContainText(
    "USD 1,000.00",
  );
});

test("commercial Lease execution and milestones support narrow keyboard review in both themes", async ({
  page,
  request,
}) => {
  const f = await fixture(request, true, true);
  await page.setViewportSize({ width: 390, height: 900 });
  await page.goto(`/leasing?workflow=lease.execute&target=${f.lease.id}`);
  await expect(page.getByText(/Occupancy follows the move-in date/)).toBeVisible();
  await expect(
    page.getByText(/Review the displayed record and make an explicit change/),
  ).toHaveCount(0);
  await page.getByLabel("Signed on (required)").fill(f.today);
  await page.getByLabel("I confirm this action", { exact: true }).check();
  const submit = page.getByRole("button", { name: "Record signed lease", exact: true });
  await submit.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  for (const theme of ["light", "dark"]) {
    await page.goto("/settings");
    await page
      .getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true })
      .check();
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();
    await page.goto(`/leases/${f.lease.id}`);
    await expect(page.getByRole("region", { name: "Lease milestones", exact: true })).toContainText(
      new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
        new Date(`${f.lease.occupancyStartsOn}T00:00:00Z`),
      ),
    );
    await expect(
      page.getByRole("region", { name: "Lease inspections", exact: true }),
    ).toContainText("Not due");
    await expect(page.getByRole("region", { name: "Lease workspace", exact: true })).toContainText(
      "USD 1,000.00",
    );
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(document, {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
        })
      ).violations.map((item) => item.id),
    );
    expect(violations).toEqual([]);
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
  await page
    .getByRole("region", { name: "Lease property", exact: true })
    .getByRole("link")
    .nth(1)
    .click();
  await expect(page).toHaveURL(new RegExp(`/properties/${f.property.id}/units`));
});

test("unavailable documents and Space context keep Lease facts visible without opening content", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const upload = await request.post("/api/files", {
    multipart: {
      entity_type: "lease",
      entity_id: f.lease.id,
      purpose: "supporting_document",
      idempotency_key: crypto.randomUUID(),
      file: {
        name: "unavailable-lease.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Retained lease document"),
      },
    },
  });
  expect(upload.ok(), await upload.text()).toBe(true);
  await page.route(`**/api/leases/${f.lease.id}`, async (route) => {
    const response = await route.fetch();
    const lease = (await response.json()) as Schemas["LeaseResponse"];
    await route.fulfill({
      response,
      json: {
        ...lease,
        files: lease.files.map((file) => ({
          ...file,
          available: false,
          storageState: "quarantined",
        })),
      },
    });
  });
  await page.route(`**/api/spaces/${f.lease.spaceId}/status`, (route) =>
    route.fulfill({
      status: 503,
      json: { detail: { code: "source_unavailable", message: "Space status unavailable" } },
    }),
  );
  await page.goto(`/leases/${f.lease.id}`);
  await expect(
    page.getByRole("region", { name: "Lease property", exact: true }).getByRole("alert"),
  ).toContainText("Lease records remain available");
  await expect(page.getByRole("region", { name: "Lease milestones", exact: true })).toContainText(
    new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
      new Date(`${f.lease.contractStartsOn}T00:00:00Z`),
    ),
  );
  const documents = page.getByRole("region", {
    name: "Lease documents",
    exact: true,
  });
  await expect(documents).toContainText("Content unavailable; opening disabled.");
  await expect(
    documents.getByRole("link", { name: "Download unavailable-lease.txt", exact: true }),
  ).toHaveCount(0);
  await expect(
    documents.getByText("Metadata and history: unavailable-lease.txt", {
      exact: true,
    }),
  ).toBeVisible();
});

async function fixture(
  request: APIRequestContext,
  futureOccupancy = false,
  commercial = false,
  contractEndsOn?: string,
  currencyCode = "USD",
  occupancyDaysAgo = 0,
  historicalProperty = false,
) {
  expect((await request.post("/__test__/lease-clock", { data: { days: 0 } })).ok()).toBe(true);
  const propertyResponse = historicalProperty
    ? await request.post("/__test__/historical-owner")
    : await request.post("/api/properties", {
        data: {
          displayName: "Slice51 home",
          addressLine1: "10 Maple Street",
          city: "Portland",
          region: "OR",
          postalCode: "97201",
          countryCode: "US",
          propertyType: commercial ? "office" : "single_family_home",
          ownerships: [{ ownerKind: "local_operator" }],
          expectedPropertyRevision: 0,
          idempotencyKey: crypto.randomUUID(),
        },
      });
  expect(propertyResponse.status(), await propertyResponse.text()).toBe(
    historicalProperty ? 200 : 201,
  );
  const property = (await propertyResponse.json()) as Schemas["PropertyMutationResponse"];
  const tenantResponse = await request.post("/api/tenants", {
    data: {
      partyKind: "individual",
      displayName: `Slice51 tenant ${crypto.randomUUID()}`,
      officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(tenantResponse.status(), await tenantResponse.text()).toBe(201);
  const tenant = (await tenantResponse.json()) as Schemas["TenantMutationResponse"];
  const today = property.effectiveLocalDate;
  const occupancyOffset = futureOccupancy ? 1 : -occupancyDaysAgo;
  const startsOn = new Date(Date.parse(`${today}T12:00:00Z`) + occupancyOffset * 86400000)
    .toISOString()
    .slice(0, 10);
  const created = await request.post("/api/leases", {
    data: {
      expectedLeaseRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      spaceId: property.spaces[0].id,
      leaseKind: commercial ? "commercial" : "residential",
      contractStartsOn: startsOn,
      ...(contractEndsOn ? { contractEndsOn } : {}),
      occupancyStartsOn: startsOn,
      initialTerm: {
        baseRentMinor: 100000,
        currencyCode,
        paymentFrequency: "monthly",
        paymentDueDay: 1,
        agreedSecurityDepositMinor: 100000,
      },
      participants: [
        {
          tenantPartyId: tenant.id,
          participantRole: commercial ? "business_signatory" : "primary_tenant",
        },
      ],
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  const lease = (await created.json()) as Schemas["LeaseMutationResponse"];
  return { property, tenant, lease, today };
}
async function save(page: Page, title: string) {
  await test.step(title, async () => {
    await page
      .getByRole("group", { name: "Form actions", exact: true })
      .locator('button[type="submit"]')
      .click();
  });
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
}
async function execute(request: APIRequestContext, f: Awaited<ReturnType<typeof fixture>>) {
  const response = await request.post(`/api/leases/${f.lease.id}/execute`, {
    data: {
      expectedLeaseRevision: f.lease.leaseRevision,
      expectedRevision: f.property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
      executedOn: f.today,
    },
  });
  expect(response.status(), await response.text()).toBe(200);
  return (await response.json()) as Schemas["TimelineLeaseResponse"];
}
async function report(
  request: APIRequestContext,
  f: Awaited<ReturnType<typeof fixture>>,
  walkthroughOn = f.today,
) {
  await execute(request, f);
  const response = await request.post(`/api/leases/${f.lease.id}/condition-reports`, {
    data: {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      reportKind: "pre_move_in",
      walkthroughOn,
      conductedBy: "Operator",
      areas: [
        {
          displayName: "Kitchen",
          observations: [{ itemName: "Counter", conditionState: "good", isCompleted: true }],
        },
      ],
    },
  });
  expect(response.status(), await response.text()).toBe(201);
  return (await response.json()) as Schemas["ReportCommandResponse"];
}

for (const resume of [false, true]) {
  test(`existing lease entry continues to occupancy review${resume ? " after draft recovery" : ""}`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request);
    const moveIn = new Date(Date.parse(`${f.today}T12:00:00Z`) - 45 * 86_400_000)
      .toISOString()
      .slice(0, 10);
    if (!resume) {
      const space = f.property.spaces[0];
      const vacant = await request.put(`/api/spaces/${space.id}/classification`, {
        data: {
          occupancy: { occupancyStatus: "vacant", effectiveOn: f.today },
          availability: { availabilityStatus: "available_now" },
          expectedRevision: space.revision,
          idempotencyKey: crypto.randomUUID(),
        },
      });
      expect(vacant.ok(), await vacant.text()).toBe(true);
      const draftLookup = page.waitForResponse(
        (response) =>
          new URL(response.url()).searchParams.get("section") === "leases" && response.ok(),
      );
      await page.goto(`/properties/${f.property.id}/units`);
      await draftLookup;
      const card = page.getByRole("article", { name: space.displayName, exact: true });
      await expect(card.getByText("Vacant", { exact: true })).toBeVisible();
      await expect(card.getByRole("link", { name: "Start lease draft" })).toHaveCount(0);
      await expect(card.getByRole("link", { name: "Record existing signed lease" })).toHaveCount(0);
    }
    await page.goto(`/properties/${f.property.id}/leases`);
    await expect(page.getByText("Record existing signed lease", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Continue draft", exact: true })).toHaveAttribute(
      "href",
      `/leases/${f.lease.id}`,
    );
    await page.getByText("Other draft actions", { exact: true }).click();
    await page.getByRole("button", { name: "Start another draft", exact: true }).click();
    await expect(page.getByRole("heading", { name: "Create lease draft" })).toBeVisible();
    await expect(page.getByLabel("Rental (required)")).toHaveValue(f.lease.spaceId);
    await page.getByLabel("Lease starts on (required)").fill(moveIn);
    await expect(page.getByLabel("Occupancy starts on (required)")).toHaveValue(moveIn);
    const lastDay = new Date(Date.parse(`${f.today}T12:00:00Z`) - 10 * 86_400_000)
      .toISOString()
      .slice(0, 10);
    const beforeMoveIn = new Date(Date.parse(`${moveIn}T12:00:00Z`) - 86_400_000)
      .toISOString()
      .slice(0, 10);
    const endDate = page.getByLabel("Lease ends on", { exact: true });
    await endDate.fill(resume ? lastDay : beforeMoveIn);
    await page.getByLabel("Rent (USD, required)").fill("1,000.00");
    if (resume) {
      await page.getByText("Proration, notice and deposit rules", { exact: true }).click();
      await page
        .getByRole("combobox", { name: "Proration method", exact: true })
        .selectOption("thirty_day_month");
      await page
        .getByRole("textbox", { name: "Notice clause", exact: true })
        .fill("Tenant gives 30 days before nonrenewal");
    }
    await page.getByLabel("Find tenant by name").fill(f.tenant.displayName);
    await page.getByRole("button", { name: new RegExp(f.tenant.displayName) }).click();
    if (!resume) {
      await page
        .getByRole("group", { name: "Form actions" })
        .locator('button[type="submit"]')
        .click();
      await expect(page.getByRole("alert")).toContainText(
        "Contract end date must follow its start date.",
      );
      await endDate.fill(lastDay);
    }
    if (resume) {
      await expect(page.getByText(/^Unfinished form saved/)).toBeVisible();
      await page.goto("/settings/recovery");
      await page
        .getByRole("link", { name: "Continue editing: Create lease draft", exact: true })
        .last()
        .click();
      await expect(page.getByLabel("Lease starts on (required)")).toHaveValue(moveIn);
      await expect(
        page.getByRole("combobox", { name: "Proration method", exact: true }),
      ).toHaveValue("thirty_day_month");
      await expect(page.getByRole("textbox", { name: "Notice clause", exact: true })).toHaveValue(
        "Tenant gives 30 days before nonrenewal",
      );
    }
    await save(page, "Save lease draft");
    await page.getByRole("link", { name: "Review signing requirements" }).click();
    await page.getByRole("button", { name: "Record signed lease", exact: true }).click();
    await expect(page).toHaveURL(/workflow=lease\.execute&target=/);
    const review = page.getByRole("heading", { name: "Review occupancy", exact: true });
    await expect(review).toBeFocused();
    await expect(page.getByLabel("Signed on (required)")).toHaveValue("");
    await expect(page.getByRole("region", { name: "Occupancy review" })).toContainText(
      "The contract end date has passed",
    );
    await expect(
      page.getByRole("button", { name: "Record signed lease", exact: true }),
    ).toBeVisible();
    if (!resume) {
      const signingUrl = page.url();
      await page.getByRole("link", { name: "Edit lease dates", exact: true }).click();
      const actualMoveIn = page.getByRole("textbox", { name: "Actual move-in date", exact: true });
      await expect(actualMoveIn).toHaveValue(moveIn);
      const correctedMoveIn = new Date(Date.parse(`${moveIn}T12:00:00Z`) + 86_400_000)
        .toISOString()
        .slice(0, 10);
      await actualMoveIn.fill(correctedMoveIn);
      await save(page, "Save reviewed lease dates");
      await page.getByRole("link", { name: "Return to lease signing", exact: true }).click();
      await expect(page).toHaveURL(signingUrl);
      await expect(review).toBeFocused();
      await expect(
        page.getByRole("region", { name: "Occupancy review" }).locator("time"),
      ).toHaveAttribute("datetime", correctedMoveIn);
    } else {
      await page.getByLabel("Signed on (required)").fill(moveIn);
      await page
        .getByLabel("I confirm this is the same tenancy and the move-in date is correct")
        .check();
      await save(page, "Record lease with an expired contract");
      await expect(page.getByRole("heading", { name: "Signed lease recorded" })).toBeVisible();
      await page.getByRole("link", { name: "View lease", exact: true }).click();
      const term = page.getByRole("region", { name: "Lease milestones", exact: true });
      await expect(term.getByText("Lease ends on", { exact: true })).toBeVisible();
      await expect(term.getByText("Moved out", { exact: true })).toHaveCount(0);
    }
  });
}

test("records an existing signed lease after move-in without creating financial records", async ({
  page,
  request,
}) => {
  const f = await fixture(request, false, false, undefined, "USD", 45);
  const moveIn = f.lease.occupancyStartsOn;
  const futureSignedDate = await request.post(`/api/leases/${f.lease.id}/execute`, {
    data: {
      expectedLeaseRevision: f.lease.leaseRevision,
      expectedRevision: f.property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
      executedOn: new Date(Date.parse(`${f.today}T12:00:00Z`) + 86_400_000)
        .toISOString()
        .slice(0, 10),
    },
  });
  expect(futureSignedDate.status()).toBe(400);
  const propertyLeases = `/properties/${f.property.id}/leases`;
  for (const leaseScope of ["all", "current"]) {
    await page.goto(`${propertyLeases}?leaseScope=${leaseScope}`);
    await expect(page.getByRole("link", { name: "Continue draft", exact: true })).toHaveAttribute(
      "href",
      `/leases/${f.lease.id}`,
    );
    await expect(page.getByRole("button", { name: "Start lease draft" })).toHaveCount(0);
    await expect(page.getByRole("link", { name: "Record existing signed lease" })).toHaveCount(0);
  }
  const space = f.property.spaces[0];
  const available = await request.put(`/api/spaces/${space.id}/availability`, {
    data: {
      availabilityStatus: "available_now",
      expectedRevision: space.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(available.ok(), await available.text()).toBe(true);
  await page.goto(`/properties/${f.property.id}/units`);
  const unit = page.getByRole("article", { name: space.displayName, exact: true });
  const continueDraft = unit.getByRole("link", { name: "Continue draft", exact: true });
  await expect(continueDraft).toHaveAttribute("href", `/leases/${f.lease.id}`);
  await expect(unit.getByRole("link", { name: "Start lease draft", exact: true })).toHaveCount(0);
  await continueDraft.click();
  await expect(page).toHaveURL(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Record signed lease", exact: true }).click();
  const review = page.getByRole("region", { name: "Occupancy review", exact: true });
  await expect(review).toContainText("Actual move-in");
  await expect(review).toContainText("unrecorded");
  await page.getByLabel("Signed on (required)").fill(moveIn);
  await page
    .getByLabel("I confirm this is the same tenancy and the move-in date is correct", {
      exact: true,
    })
    .check();
  let submissions = 0;
  await page.route(`**/api/leases/${f.lease.id}/execute`, async (route) => {
    submissions += 1;
    const response = await route.fetch();
    expect(response.ok(), await response.text()).toBe(true);
    await route.abort("failed");
  });
  await page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]').click();
  await expect(page.getByText("Submission needs checking", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  expect(submissions).toBe(1);
  await expect(
    page.getByRole("heading", { name: "Signed lease recorded", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Set up rent tracking", exact: true })).toBeVisible();
  const lease = await request.get(`/api/leases/${f.lease.id}`);
  expect(await lease.json()).toMatchObject({
    status: "executed",
    executedOn: moveIn,
    occupancyStartsOn: moveIn,
    actualMoveOutOn: null,
  });
  const rent = await request.get(`/api/rent-expectations?leaseId=${f.lease.id}`);
  expect(((await rent.json()) as Schemas["ExpectationPageResponse"]).items).toHaveLength(0);
  const deposit = await request.get(`/api/leases/${f.lease.id}/security-deposit`);
  expect(deposit.status()).toBe(404);
  const [year, month] = f.today.split("-").map(Number);
  const trackingStart = new Date(Date.UTC(year, month + 1, 1)).toISOString().slice(0, 10);
  const trackingThrough = new Date(Date.UTC(year, month + 2, 0)).toISOString().slice(0, 10);
  await page.getByRole("link", { name: "Set up rent tracking" }).click();
  await page.getByLabel("Start tracking on", { exact: true }).fill(trackingStart);
  await page.getByLabel("Preview through (required)").fill(trackingThrough);
  await page.getByRole("button", { name: "Preview rent schedule", exact: true }).click();
  await expect(page.getByRole("table", { name: "New rent charges" }).getByRole("row")).toHaveCount(
    2,
  );
  await page
    .getByLabel("I confirm this anchor and every previewed period", { exact: true })
    .check();
  await save(page, "Start tracking rent");
  const tracked = await request.get(`/api/rent-expectations?leaseId=${f.lease.id}`);
  const trackedPeriods = ((await tracked.json()) as Schemas["ExpectationPageResponse"]).items;
  expect(trackedPeriods.map(({ periodStartsOn }) => periodStartsOn)).toEqual([trackingStart]);
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByRole("term").filter({ hasText: "Entered in the app" })).toBeVisible();
  await page.goto(`/properties/${f.property.id}/units`);
  await expect(unit.getByRole("link", { name: "View lease", exact: true })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}`,
  );
  await expect(unit.getByRole("link", { name: "Continue draft" })).toHaveCount(0);
  await page.goto(propertyLeases);
  const rental = page.getByRole("region", {
    name: `Leases for ${f.property.spaces[0].displayName}`,
    exact: true,
  });
  const currentOnly = page.getByRole("checkbox", { name: "Current leases only" });
  await expect(currentOnly).not.toBeChecked();
  for (const leaseScope of ["all", "current"]) {
    if (leaseScope === "current") {
      await currentOnly.click();
      await expect(currentOnly).toBeChecked();
      await expect(page.getByText("Refreshing…", { exact: true })).toHaveCount(0);
    }
    await expect(rental.getByRole("link", { name: "View lease", exact: true })).toHaveAttribute(
      "href",
      `/leases/${f.lease.id}`,
    );
    await expect(rental.getByRole("button", { name: "Start lease draft" })).toHaveCount(0);
    await expect(rental.getByRole("link", { name: "Record existing signed lease" })).toHaveCount(0);
    await expect(rental.getByRole("link", { name: "Continue draft" })).toHaveCount(0);
  }
});

for (const moveInDaysAgo of [0, 45]) {
  test(`recording an existing lease blocks vacancy until the operator corrects it (${moveInDaysAgo ? "before rental setup" : "on rental setup"})`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request, false, false, undefined, "USD", moveInDaysAgo, true);
    const rental = f.property.spaces[0];
    const currentStatus = await request.get(`/api/spaces/${rental.id}/status`);
    expect(currentStatus.ok(), await currentStatus.text()).toBe(true);
    const { effectiveLocalDate } = (await currentStatus.json()) as Schemas["SpaceStatusResponse"];
    const vacancy = await request.put(`/api/spaces/${rental.id}/occupancy`, {
      data: {
        occupancyStatus: "vacant",
        effectiveOn: effectiveLocalDate,
        expectedRevision: rental.revision,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(vacancy.ok(), await vacancy.text()).toBe(true);
    const status = (await vacancy.json()) as Schemas["ManualStatusMutationResponse"];
    const workflow = `/leasing?workflow=lease.execute&target=${f.lease.id}`;
    await page.goto(workflow);
    await expect(page.getByRole("alert")).toContainText("needs review on the rental");
    await expect(page.getByRole("region", { name: "Occupancy review" })).toContainText(
      "Vacant since",
    );
    await expect(page.getByRole("link", { name: "Review rental occupancy" })).toBeVisible();
    const recordLease = page.getByRole("button", { name: "Record signed lease", exact: true });
    await expect(recordLease).toBeDisabled();
    await expect(recordLease).toHaveAccessibleDescription(/Resolve the issues in Review occupancy/);
    const blocked = await request.post(`/api/leases/${f.lease.id}/execute`, {
      data: {
        executedOn: f.lease.occupancyStartsOn,
        confirmed: true,
        expectedLeaseRevision: f.lease.leaseRevision,
        expectedRevision: status.revision,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(blocked.status()).toBe(409);
    const lease = await request.get(`/api/leases/${f.lease.id}`);
    expect(await lease.json()).toMatchObject({
      status: "draft",
      leaseRevision: f.lease.leaseRevision,
    });
    const current = await request.get(`/api/spaces/${rental.id}/status`);
    expect(await current.json()).toMatchObject({ revision: status.revision });
    await page.getByRole("link", { name: "Correct recorded vacancy" }).click();
    const correction = page.getByRole("region", { name: "Correct occupancy", exact: true });
    await expect(correction.locator("time")).toHaveAttribute("datetime", effectiveLocalDate);
    await expect(correction.locator('input[type="date"]')).toHaveCount(0);
    await expect(correction).toContainText("actual move-in date comes from the lease draft");
    await page
      .getByRole("combobox", { name: "Occupancy status (required)", exact: true })
      .selectOption("occupied");
    await page
      .getByLabel("Reason (required)", { exact: true })
      .fill("Tenant was already living here");
    await save(page, "Correct recorded vacancy");
    await page.getByRole("link", { name: "Return to lease signing", exact: true }).click();
    await expect(page).toHaveURL(workflow);
    await expect(page.getByRole("region", { name: "Occupancy review" })).toContainText(
      "Confirm it is the same tenancy",
    );
    await page.getByLabel("Signed on (required)").fill(f.lease.occupancyStartsOn);
    await page
      .getByLabel("I confirm this is the same tenancy and the move-in date is correct")
      .check();
    await expect(recordLease).toBeEnabled();
    await save(page, "Record signed lease after correcting vacancy");
    await expect(page.getByRole("heading", { name: "Signed lease recorded" })).toBeVisible();
    const occupied = await request.get(`/api/spaces/${rental.id}/status`);
    expect(await occupied.json()).toMatchObject({
      currentOccupancy: {
        sourceKind: "lease",
        sourceId: f.lease.id,
        occupancyStatus: "occupied",
        startsOn: f.lease.occupancyStartsOn,
      },
    });
  });
}

test("draft edits resume and execution uses independent Lease and Space revisions", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/leasing?workflow=lease.patch&target=${f.lease.id}`);
  await page.getByRole("textbox", { name: "Notes", exact: true }).fill("Saved lease draft");
  await expect(page.getByText(/^Unfinished form saved/)).toBeVisible();
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "Continue editing: Edit lease draft", exact: true })
    .last()
    .click();
  await expect(page.getByRole("textbox", { name: "Notes", exact: true })).toHaveValue(
    "Saved lease draft",
  );
  await save(page, "Edit lease draft");
  await page.goto(`/leasing?workflow=lease.execute&target=${f.lease.id}`);
  await page.getByLabel("Signed on (required)").fill(f.today);
  await page.getByLabel("I confirm this action", { exact: true }).check();
  const execution = page.waitForRequest(
    (entry) =>
      entry.method() === "POST" &&
      new URL(entry.url()).pathname === `/api/leases/${f.lease.id}/execute`,
  );
  await save(page, "Execute lease");
  expect((await execution).postDataJSON()).toMatchObject({
    expectedLeaseRevision: f.lease.leaseRevision + 1,
    expectedRevision: f.property.spaces[0].revision,
  });
  const latest = await request.get(`/api/leases/${f.lease.id}`);
  const item = (await latest.json()) as Schemas["LeaseResponse"];
  expect(item.status).toBe("executed");
  expect(item.leaseRevision).toBe(f.lease.leaseRevision + 2);
  await page.goto(`/leases/${f.lease.id}/inspections`);
  const transactions = page.getByRole("navigation", { name: "Lease transactions", exact: true });
  await expect(
    transactions.getByRole("link", { name: "Record deposit payment", exact: true }),
  ).toHaveAttribute(
    "href",
    `/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${f.lease.id}`,
  );
  for (const name of ["Scheduled checks", "Late fees", "View property reporting"]) {
    await expect(transactions.getByRole("link", { name, exact: true })).toHaveCount(0);
  }
});

test("editing draft dates can carry a participant into the same new contract", async ({
  page,
  request,
}) => {
  const addDays = (date: string, days: number) =>
    new Date(Date.parse(`${date}T12:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
  const end = addDays(new Date().toISOString().slice(0, 10), 60);
  const f = await fixture(request, false, false, end);
  const start = addDays(f.today, 7);
  const lastDay = addDays(end, 6);
  await page.goto(`/leasing?workflow=lease.patch&target=${f.lease.id}`);
  await page.getByLabel("Lease starts on", { exact: true }).fill(start);
  await page.getByLabel("Occupancy starts on", { exact: true }).fill(start);
  await page.getByLabel("Lease ends on", { exact: true }).fill(lastDay);
  const dates = page.getByRole("region", { name: "Review participant dates" });
  await expect(dates.getByText(f.tenant.displayName, { exact: true })).toBeVisible();
  await dates.getByRole("button", { name: "Move matching dates with lease" }).click();
  await expect(dates.getByLabel("Participant starts on")).toHaveValue(start);
  await expect(dates.getByLabel("Last day of participation")).toHaveValue(lastDay);
  await save(page, "Save draft dates and the participant together");
  const lease = (await (
    await request.get(`/api/leases/${f.lease.id}`)
  ).json()) as Schemas["LeaseResponse"];
  expect(lease.terms[0]).toMatchObject({ id: f.lease.terms[0].id, effectiveOn: start });
  expect(lease.participants[0]).toMatchObject({
    id: f.lease.participants[0].id,
    startsOn: start,
    endsOn: addDays(lastDay, 1),
  });
});

test("foreign lease children fail closed and incomplete drafts never dispatch", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    other = await fixture(request);
  await page.goto(
    `/leasing?workflow=lease.participant.update&target=${f.lease.id}&child=${other.lease.participants[0].id}`,
  );
  await expect(page.getByRole("alert")).toContainText("does not belong");
  await expect(page.getByRole("button", { name: /Save lease participant changes/ })).toHaveCount(0);
  let dispatched = 0;
  page.on("request", (request) => {
    if (request.method() === "POST" && request.url().endsWith("/api/leases")) dispatched++;
  });
  await page.goto("/leasing?workflow=lease.create");
  await page.getByRole("button", { name: "Create lease draft", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  expect(dispatched).toBe(0);
});

test("a complete Lease draft is created through its saved command contract", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/leasing?workflow=lease.create&spaceId=${f.property.spaces[0].id}`);
  await expect(page.getByLabel("Rental (required)")).toHaveValue(f.property.spaces[0].id);
  await expect(page.getByLabel("Lease ends on", { exact: true })).toBeVisible();
  const leaseStart = page.getByLabel("Lease starts on (required)");
  const occupancyStart = page.getByLabel("Occupancy starts on (required)");
  const participantStart = page.getByLabel("Starts on", { exact: true });
  const nextDay = new Date(`${f.today}T00:00:00Z`);
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  const laterLeaseStart = nextDay.toISOString().slice(0, 10);
  nextDay.setUTCDate(nextDay.getUTCDate() + 1);
  const manualOccupancyStart = nextDay.toISOString().slice(0, 10);
  await leaseStart.fill(f.today);
  await expect(occupancyStart).toHaveValue(f.today);
  await expect(participantStart).toHaveValue(f.today);
  await leaseStart.fill(laterLeaseStart);
  await expect(occupancyStart).toHaveValue(laterLeaseStart);
  await expect(participantStart).toHaveValue(laterLeaseStart);
  const notes = page.getByRole("textbox", { name: "Notes", exact: true });
  await expect(notes).toHaveCount(2);
  for (const field of await notes.all()) {
    await field.fill("Temporary note");
    await field.clear();
  }
  await expect(page.getByRole("checkbox", { name: /^Clear / })).toHaveCount(0);
  await expect(page.getByRole("button", { name: /unchanged \/ omit/i })).toHaveCount(0);
  await participantStart.clear();
  await expect(participantStart).toHaveValue("");
  await occupancyStart.fill(manualOccupancyStart);
  await participantStart.fill(manualOccupancyStart);
  await leaseStart.fill(f.today);
  await expect(occupancyStart).toHaveValue(manualOccupancyStart);
  await expect(participantStart).toHaveValue(manualOccupancyStart);
  await expect(page.getByLabel("Currency code", { exact: false })).toHaveCount(0);
  await page.getByLabel("Rent (USD, required)").fill("1,234.56");
  const dueDay = page.getByLabel("Payment due day", { exact: true });
  await expect(dueDay).toHaveValue("1");
  await dueDay.fill("15");
  await page.getByLabel("Find tenant by name").fill(f.tenant.displayName);
  await page.getByRole("button", { name: new RegExp(f.tenant.displayName) }).click();
  await expect(page.getByLabel("Participant role (required)")).toHaveValue("primary_tenant");
  const submitted = page.waitForRequest(
    (entry) => entry.method() === "POST" && new URL(entry.url()).pathname === "/api/leases",
  );
  await save(page, "Create lease draft");
  const payload = (await submitted).postDataJSON() as Schemas["LeaseCreateRequest"];
  expect(payload).toMatchObject({
    contractStartsOn: f.today,
    occupancyStartsOn: manualOccupancyStart,
    participants: [{ startsOn: manualOccupancyStart }],
    initialTerm: { currencyCode: "USD", paymentFrequency: "monthly", paymentDueDay: 15 },
  });
  expect(payload.notes).toBeUndefined();
  expect(payload.participants[0].notes).toBeUndefined();
  await page
    .getByRole("link", { name: /^(Open committed Lease and related setup|Back to lease)$/ })
    .click();
  await expect(page.getByRole("region", { name: "Lease workspace" })).toContainText("USD 1,234.56");
});

test("replacement lease draft requests USD amounts for a lease recorded in another currency", async ({
  page,
  request,
}) => {
  const f = await fixture(request, false, false, undefined, "CAD");
  const response = await request.post(`/api/leases/${f.lease.id}/void`, {
    data: {
      confirmed: true,
      expectedLeaseRevision: f.lease.leaseRevision,
      expectedRevision: f.property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Create replacement lease", exact: true }).click();
  await expect(page.getByText(/previous amounts were recorded in CAD/)).toBeVisible();
  await expect(page.getByLabel("Rent (USD, required)")).toHaveValue("");
  await expect(page.getByLabel("Security deposit (USD, required)")).toHaveValue("");
  await page.getByLabel("Rent (USD, required)").fill("1,234.56");
  await page.getByLabel("Security deposit (USD, required)").fill("500");
  const submitted = page.waitForRequest(
    (entry) => entry.method() === "POST" && new URL(entry.url()).pathname === "/api/leases",
  );
  await save(page, "Create replacement lease draft");
  expect((await submitted).postDataJSON()).toMatchObject({
    initialTerm: { currencyCode: "USD", baseRentMinor: 123456, agreedSecurityDepositMinor: 50000 },
  });
});

test("lease draft opened from a whole office defaults to Commercial and permits a manual choice", async ({
  page,
  request,
}) => {
  const f = await fixture(request, false, true);
  await page.goto(`/leasing?workflow=lease.create&spaceId=${f.lease.spaceId}`);
  const leaseType = page.getByLabel("Lease type (required)");
  const participantRoles = page.getByLabel("Participant role (required)");
  await expect(leaseType).toHaveValue("commercial");
  await expect(participantRoles).toHaveValue("business_signatory");
  await leaseType.selectOption("residential");
  await page.getByLabel("Lease starts on (required)").fill(f.today);
  await expect(leaseType).toHaveValue("residential");
  await expect(participantRoles).toHaveValue("primary_tenant");
  await participantRoles.selectOption("guarantor");
  await leaseType.selectOption("commercial");
  await expect(participantRoles).toHaveValue("guarantor");
  const first = page.getByRole("group", { name: "Participant 1", exact: true });
  const second = page.getByRole("group", { name: "Participant 2", exact: true });
  await expect(first).toBeVisible();
  const participants = page.getByRole("group", { name: /^Participants(?: \(required\))?$/ });
  const add = participants.getByRole("button", { name: "Add participant", exact: true });
  await add.click();
  await expect(participantRoles).toHaveCount(2);
  await expect(participantRoles.nth(0)).toHaveValue("guarantor");
  await expect(participantRoles.nth(1)).toHaveValue("");
  const remove = second.getByRole("button", { name: "Remove participant", exact: true });
  await expect(remove).toHaveAccessibleDescription("Participant 2");
  await expect(remove).toHaveCSS("border-top-color", "rgba(0, 0, 0, 0)");
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    await expect(page.locator(width === 1280 ? ".shell--desktop" : ".shell--mobile")).toBeVisible();
    const tenant = await first
      .getByRole("searchbox", { name: "Find tenant by name" })
      .boundingBox();
    const role = await first.getByLabel("Participant role (required)").boundingBox();
    const start = await first.getByLabel("Starts on", { exact: true }).boundingBox();
    const end = await first.getByLabel("Ends on", { exact: true }).boundingBox();
    expect(tenant!.y + tenant!.height).toBeLessThan(role!.y);
    expect(role!.y + role!.height).toBeLessThan(start!.y);
    if (width === 1280) {
      expect(end!.x).toBeGreaterThan(start!.x + start!.width);
      expect(end!.y).toBeCloseTo(start!.y, 0);
    } else {
      expect(end!.x).toBeCloseTo(start!.x, 0);
      expect(end!.y).toBeGreaterThan(start!.y + start!.height);
    }
    for (const [label, action] of [
      [participants.getByText(/^Participants(?: \(required\))?$/), add],
      [second.getByText("Participant 2", { exact: true }), remove],
    ]) {
      const heading = await label.boundingBox();
      const button = await action.boundingBox();
      expect(heading).not.toBeNull();
      expect(button).not.toBeNull();
      expect(button!.x).toBeGreaterThan(heading!.x + heading!.width);
      expect(
        Math.abs(button!.y + button!.height / 2 - heading!.y - heading!.height / 2),
      ).toBeLessThan(1);
    }
  }
  await remove.click();
  await expect(second).toHaveCount(0);
  await expect(first).toBeVisible();
  await expect(participantRoles).toHaveValue("guarantor");
});

test("standalone lease draft picks a named property, rental and tenant and saves exact cents and dates", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await request
    .patch(`/api/properties/${f.property.id}`, {
      data: {
        displayName: "Lease picker Portland home",
        expectedPropertyRevision: f.property.propertyRevision,
        idempotencyKey: crypto.randomUUID(),
      },
    })
    .then(async (response) => expect(response.ok(), await response.text()).toBe(true));
  const officeResponse = await request.post("/api/properties", {
    data: {
      displayName: "Lease picker Portland office",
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
  expect(officeResponse.ok(), await officeResponse.text()).toBe(true);
  const office = (await officeResponse.json()) as Schemas["PropertyMutationResponse"];
  await page.goto("/leasing?workflow=lease.create");
  const rental = page.getByLabel("Rental (required)");
  const leaseType = page.getByLabel("Lease type (required)");
  await expect(rental).toBeDisabled();
  const propertySelect = page.getByLabel("Property (required)");
  await propertySelect.selectOption(office.id);
  await expect(rental.getByRole("option", { name: "Suite 202" })).toBeAttached();
  await expect(rental).toHaveValue("");
  await rental.selectOption({ label: "Suite 202" });
  const suite201 = office.spaces.find((space) => space.displayName === "Suite 201")!;
  const suite202 = office.spaces.find((space) => space.displayName === "Suite 202")!;
  await expect(rental).toHaveValue(suite202.id);
  await expect(leaseType).toHaveValue("commercial");
  await leaseType.selectOption("residential");
  await expect(leaseType).toHaveValue("residential");

  const archived = await request.post(`/api/spaces/${suite202.id}/archive`, {
    data: {
      confirmed: true,
      expectedPropertyRevision: office.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(archived.ok(), await archived.text()).toBe(true);

  await propertySelect.selectOption(f.property.id);
  await expect(rental).toHaveValue(f.property.spaces[0].id);
  await expect(leaseType).toHaveValue("residential");
  await propertySelect.selectOption(office.id);
  await expect(rental).toHaveValue(suite201.id);
  await expect(leaseType).toHaveValue("commercial");
  await expect(rental.getByRole("option", { name: "Suite 202" })).toHaveCount(0);
  await propertySelect.selectOption(f.property.id);
  await expect(rental).toHaveValue(f.property.spaces[0].id);
  await expect(leaseType).toHaveValue("residential");
  await page.getByLabel("Lease starts on (required)").fill(f.today);
  await page.getByLabel("Occupancy starts on (required)").fill(f.today);
  const leaseEnd = page.getByLabel("Lease ends on", { exact: true });
  const participantEnd = page.getByLabel("Ends on", { exact: true });
  const followingDay = new Date(`${f.today}T00:00:00Z`);
  followingDay.setUTCDate(followingDay.getUTCDate() + 1);
  const laterLeaseEnd = followingDay.toISOString().slice(0, 10);
  await expect(participantEnd).toHaveValue("");
  await leaseEnd.fill(f.today);
  await expect(participantEnd).toHaveValue(f.today);
  await leaseEnd.fill(laterLeaseEnd);
  await expect(participantEnd).toHaveValue(laterLeaseEnd);
  await leaseEnd.fill("");
  await expect(participantEnd).toHaveValue("");
  await leaseEnd.fill(laterLeaseEnd);
  await participantEnd.fill(f.today);
  followingDay.setUTCDate(followingDay.getUTCDate() + 1);
  const finalLeaseEnd = followingDay.toISOString().slice(0, 10);
  await leaseEnd.fill(finalLeaseEnd);
  await expect(participantEnd).toHaveValue(f.today);
  followingDay.setUTCDate(followingDay.getUTCDate() + 1);
  await page.getByLabel("Find tenant by name").fill(f.tenant.displayName);
  await page.getByRole("button", { name: new RegExp(f.tenant.displayName) }).click();
  await page.getByLabel("Participant role (required)").selectOption("primary_tenant");
  const frequency = page.getByLabel("Payment frequency (required)");
  const dueDay = page.getByLabel("Payment due day", { exact: true });
  await dueDay.fill("15");
  await frequency.selectOption("weekly");
  await expect(dueDay).toHaveCount(0);
  await frequency.selectOption("monthly");
  await expect(dueDay).toHaveValue("1");
  await frequency.selectOption("weekly");
  await expect(dueDay).toHaveCount(0);
  await page.getByLabel("Security deposit (USD, required)").fill("1,000.23");
  await page.getByLabel("Rent (USD, required)").fill("2,600.501");
  await page.getByRole("button", { name: "Create lease draft", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText(/rent/i);
  await expect(page.getByLabel("Rent (USD, required)")).toHaveValue("2,600.501");
  await page.getByLabel("Rent (USD, required)").fill("2,600.50");
  const create = page.waitForRequest(
    (entry) => entry.method() === "POST" && new URL(entry.url()).pathname === "/api/leases",
  );
  await save(page, "Create lease draft");
  const submitted = (await create).postDataJSON() as Schemas["LeaseCreateRequest"];
  expect(submitted).toMatchObject({
    spaceId: f.property.spaces[0].id,
    leaseKind: "residential",
    contractEndsOn: followingDay.toISOString().slice(0, 10),
    initialTerm: {
      currencyCode: "USD",
      baseRentMinor: 260050,
      agreedSecurityDepositMinor: 100023,
      paymentFrequency: "weekly",
    },
    participants: [{ tenantPartyId: f.tenant.id, endsOn: laterLeaseEnd }],
  });
  expect(submitted.initialTerm).not.toHaveProperty("paymentDueDay");
});

test("lease-scoped reporting links to the property and keeps the selected dates", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(
    `/money?tab=reporting&leaseId=${f.lease.id}&fromOn=${f.today}&throughOn=${f.today}`,
  );
  const handoff = page.getByRole("link", { name: "View property reporting", exact: true });
  await expect(handoff).toBeVisible();
  await handoff.click();
  const params = new URL(page.url()).searchParams;
  expect(params.get("propertyId")).toBe(f.property.id);
  expect(params.has("leaseId")).toBe(false);
  expect(params.get("fromOn")).toBe(f.today);
  expect(params.get("throughOn")).toBe(f.today);
});

test("renewal editing and decisions use different request shapes", async ({ page, request }) => {
  const f = await fixture(request);
  await execute(request, f);
  const future = new Date(`${f.today}T12:00:00Z`);
  future.setUTCDate(future.getUTCDate() + 30);
  const futureDate = future.toISOString().slice(0, 10);
  await page.goto(`/leasing?workflow=lease.renewal.add&target=${f.lease.id}`);
  await page.getByLabel("Proposed starts on (required)").fill(futureDate);
  await save(page, "Add renewal option");
  const response = await request.get(`/api/leases/${f.lease.id}`);
  const lease = (await response.json()) as Schemas["LeaseResponse"];
  const option = lease.renewalOptions[0];
  await page.goto(`/leases/${f.lease.id}`);
  await expect(
    page.getByRole("link", { name: "Start move-in inspection", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Decide renewal option", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Edit renewal option", exact: true }).click();
  await expect(
    page.getByText(/Review the displayed record and make an explicit change/),
  ).toHaveCount(0);
  await expect(page.getByLabel("Status", { exact: true })).toHaveCount(0);
  await page.getByRole("textbox", { name: "Notes", exact: true }).fill("Review renewal offer");
  await save(page, "Edit renewal option");
  await page.goto(`/leasing?workflow=lease.renewal.decide&target=${f.lease.id}&child=${option.id}`);
  await page.getByLabel("Status (required)").selectOption("declined");
  await page.getByLabel("Decided on (required)").fill(f.today);
  await save(page, "Decide renewal option");
  const current = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await current.json()) as Schemas["LeaseResponse"]).renewalOptions[0].status).toBe(
    "declined",
  );
});

test("exercised renewal opens a prefilled draft for review", async ({ page, request }) => {
  const f = await fixture(request);
  await execute(request, f);
  const future = new Date(`${f.today}T12:00:00Z`);
  future.setUTCDate(future.getUTCDate() + 30);
  const startsOn = future.toISOString().slice(0, 10);
  await page.goto(`/leasing?workflow=lease.renewal.add&target=${f.lease.id}`);
  await page.getByLabel("Proposed starts on (required)").fill(startsOn);
  await save(page, "Add renewal option");
  const response = await request.get(`/api/leases/${f.lease.id}`);
  const option = ((await response.json()) as Schemas["LeaseResponse"]).renewalOptions[0];
  await page.goto(`/leasing?workflow=lease.renewal.decide&target=${f.lease.id}&child=${option.id}`);
  await page.getByLabel("Status (required)").selectOption("exercised");
  await page.getByLabel("Decided on (required)").fill(f.today);
  await save(page, "Exercise renewal");
  await page.goto(`/leases/${f.lease.id}`);
  const nextAction = page.getByRole("region", { name: "Next action", exact: true });
  await expect(nextAction.getByText("Create renewal draft", { exact: true })).toBeVisible();
  await expect(nextAction.getByRole("link", { name: "Go to renewal option" })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}#lease-renewal-${option.id}`,
  );
  await page.getByRole("link", { name: "Create renewal draft", exact: true }).click();
  await expect(page.getByLabel("Rental (required)")).toHaveValue(f.lease.spaceId);
  await expect(page.getByLabel("Lease starts on (required)")).toHaveValue(startsOn);
  await expect(page.getByLabel("Rent (USD, required)")).toHaveValue("1,000.00");
  await expect(page.getByText(f.tenant.displayName, { exact: false }).first()).toBeVisible();
});

test("links a renewal draft and executes continuous occupancy without a move-out", async ({
  page,
  request,
}) => {
  const tomorrow = new Date();
  tomorrow.setUTCDate(tomorrow.getUTCDate() + 2);
  const boundary = tomorrow.toISOString().slice(0, 10);
  const f = await fixture(request, false, false, boundary);
  await execute(request, f);
  await page.goto(`/leasing?workflow=lease.renewal.add&target=${f.lease.id}`);
  await expect(page.getByLabel("Proposed starts on (required)")).toHaveValue(boundary);
  await save(page, "Add renewal option");
  const current = await request.get(`/api/leases/${f.lease.id}`);
  const option = ((await current.json()) as Schemas["LeaseResponse"]).renewalOptions[0];
  await page.goto(`/leasing?workflow=lease.renewal.decide&target=${f.lease.id}&child=${option.id}`);
  await page.getByLabel("Status (required)").selectOption("exercised");
  await save(page, "Exercise renewal");
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Create renewal draft", exact: true }).click();
  await expect(page.getByRole("region", { name: "Renewal terms" })).toContainText(
    "Review the suggested clauses from the prior lease term",
  );
  await save(page, "Save renewal draft");
  const home = `/home/collections/needs_action?propertyId=${f.property.id}`;
  await page.goto(home);
  await expect(
    page.getByRole("link", { name: /Review renewal draft.*Review lease/ }),
  ).toBeVisible();
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByRole("link", { name: "Create renewal draft", exact: true })).toHaveCount(
    0,
  );
  await page.getByRole("link", { name: "Open successor draft", exact: true }).click();
  await expect(page.getByRole("link", { name: "View prior lease", exact: true })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}`,
  );
  await page.getByRole("button", { name: "Record signed lease", exact: true }).click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Record signed lease");
  const signed = (await (
    await request.get(`/api/leases/${f.lease.id}/action-readiness`)
  ).json()) as Schemas["LeaseActionReadiness"];
  await page.goto(`/leases/${signed.successor!.id}`);
  await expect(page.getByRole("region", { name: "Renewal money review" })).toBeVisible();
  await page.goto(home);
  await expect(page.getByRole("link", { name: /Review renewal draft|Lease ending/ })).toHaveCount(
    0,
  );
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByText(/Occupancy continues on the renewal/)).toBeVisible();
  const original = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await original.json()) as Schemas["LeaseResponse"]).actualMoveOutOn).toBeNull();
});

test("draft participants and rent terms retain child membership and explicit removal", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    other = await fixture(request);
  await page.goto(`/leasing?workflow=lease.participant.add&target=${f.lease.id}`);
  await page.getByLabel("Find tenant by name").fill(other.tenant.displayName);
  await page.getByRole("button", { name: new RegExp(other.tenant.displayName) }).click();
  await page.getByLabel("Participant role (required)").selectOption("co_tenant");
  await save(page, "Add lease participant");
  const response = await request.get(`/api/leases/${f.lease.id}`);
  const child = ((await response.json()) as Schemas["LeaseResponse"]).participants.find(
    (p) => p.tenantPartyId === other.tenant.id,
  )!;
  await page.goto(
    `/leasing?workflow=lease.participant.update&target=${f.lease.id}&child=${child.id}`,
  );
  await page
    .getByRole("textbox", { name: "Notes", exact: true })
    .fill("Reviewed participant dates");
  await save(page, "Edit lease participant");
  await page.goto(
    `/leasing?workflow=lease.participant.remove&target=${f.lease.id}&child=${child.id}`,
  );
  await page.getByLabel("I confirm removal of this Lease participant").check();
  await save(page, "Remove lease participant");
  await page.goto(`/leasing?workflow=lease.term.replace&target=${f.lease.id}`);
  await page.getByLabel("Rent (USD, required)").fill("2,345.67");
  const clauses = page
    .locator("details")
    .filter({ hasText: "Proration, notice and deposit rules" });
  await clauses.getByText("Proration, notice and deposit rules", { exact: true }).click();
  await clauses
    .getByRole("combobox", { name: "Proration method" })
    .selectOption("thirty_day_month");
  await page.getByRole("combobox", { name: /payment frequency/i }).selectOption("weekly");
  await expect(
    page.getByText("Weekly rent uses actual days instead of the 30-day month rule."),
  ).toBeVisible();
  await save(page, "Replace draft rent terms");
  const updated = await request.get(`/api/leases/${f.lease.id}`);
  const lease = (await updated.json()) as Schemas["LeaseResponse"];
  expect(lease.participants).toHaveLength(1);
  expect(lease.terms[0].baseRentMinor).toBe(234567);
  expect(lease.terms[0]).toMatchObject({
    paymentFrequency: "weekly",
    prorationMethod: "actual_days",
  });
  expect(lease.leaseRevision).toBe(5);
});

test("removed participants resume original-result recovery without another removal", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    other = await fixture(request);
  const added = await request.post(`/api/leases/${f.lease.id}/participants`, {
    data: {
      tenantPartyId: other.tenant.id,
      participantRole: "co_tenant",
      expectedLeaseRevision: 1,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(added.ok(), await added.text()).toBe(true);
  const child = ((await added.json()) as Schemas["LeaseMutationResponse"]).participants.find(
    (p) => p.tenantPartyId === other.tenant.id,
  )!;
  let calls = 0;
  let receipt: Schemas["LeaseMutationResponse"] | undefined;
  await page.route(`**/api/leases/${f.lease.id}/participants/${child.id}`, async (route) => {
    if (route.request().method() !== "DELETE") return route.continue();
    calls++;
    const response = await route.fetch();
    expect(response.ok(), await response.text()).toBe(true);
    receipt = (await response.json()) as Schemas["LeaseMutationResponse"];
    await route.abort("failed");
  });
  await page.goto(
    `/leasing?workflow=lease.participant.remove&target=${f.lease.id}&child=${child.id}`,
  );
  await page.getByLabel("I confirm removal of this Lease participant").check();
  await page.getByRole("button", { name: "Remove participant", exact: true }).click();
  await expect(page.getByText("Submission needs checking", { exact: true })).toBeVisible();
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "View submission: Remove lease participant", exact: true })
    .click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  const completion = page.locator(".saved-item");
  await expect(
    completion.getByRole("heading", { name: "Remove lease participant — complete", exact: true }),
  ).toBeVisible();
  await expect(completion).not.toContainText(receipt!.operationId);
  await expect(completion).not.toContainText(f.lease.id);
  await expect(completion).not.toContainText("Revision");
  await expect(
    page.getByRole("link", { name: /^(Open committed Lease and related setup|Back to lease)$/ }),
  ).toBeVisible();
  expect(calls).toBe(1);
  await page.reload();
  await expect(
    completion.getByRole("heading", { name: "Remove lease participant — complete", exact: true }),
  ).toBeVisible();
  await expect(completion).not.toContainText(receipt!.operationId);
  const original = await request.get(`/api/leases/operations/${receipt!.operationId}`);
  expect(original.ok()).toBe(true);
  expect(((await original.json()) as { response: unknown }).response).toEqual(receipt);
  expect(calls).toBe(1);
  await page.goto(
    `/leasing?workflow=lease.participant.remove&target=${f.lease.id}&child=${child.id}`,
  );
  await expect(page.getByRole("alert")).toContainText("does not belong");
});

test("acknowledgments require only walkthrough-active participants at exclusive boundaries", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    former = await fixture(request),
    future = await fixture(request);
  const shift = (days: number) =>
    new Date(Date.parse(`${f.today}T12:00:00Z`) + days * 86400000).toISOString().slice(0, 10);
  for (const [party, startsOn, endsOn] of [
    [former.tenant.id, f.today, shift(1)],
    [future.tenant.id, shift(2), null],
  ] as const) {
    const added = await request.post(`/api/leases/${f.lease.id}/participants`, {
      data: {
        tenantPartyId: party,
        participantRole: "co_tenant",
        startsOn,
        endsOn,
        expectedLeaseRevision: f.lease.leaseRevision,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(added.ok(), await added.text()).toBe(true);
    f.lease = (await added.json()) as Schemas["LeaseMutationResponse"];
  }
  const draft = await report(request, f, shift(1));
  await page.goto(`/leasing?workflow=inspection.report.acknowledge&target=${draft.id}`);
  await expect(page.getByLabel("Status (required)")).toHaveCount(1);
  await expect(page.getByRole("group", { name: new RegExp(f.tenant.displayName) })).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Record inspection acknowledgments", exact: true }),
  ).not.toContainText(f.tenant.id);
  await expect(page.getByText(new RegExp(former.tenant.id))).toHaveCount(0);
  await expect(page.getByText(new RegExp(future.tenant.id))).toHaveCount(0);
  await page.getByLabel("Status (required)").selectOption("not_requested");
  await save(page, "Record inspection acknowledgments");
  const current = await request.get(`/api/condition-reports/${draft.id}`);
  const acknowledgments = ((await current.json()) as Schemas["ReportResponse"]).acknowledgments;
  expect(acknowledgments.map((a) => a.leaseParticipantId)).toEqual([f.lease.participants[0].id]);
});

test("changed Lease directory continuation restarts with its filters retained", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  for (let index = 0; index < 25; index++) {
    const added = await request.post("/api/leases", {
      data: {
        spaceId: f.lease.spaceId,
        leaseKind: "residential",
        contractStartsOn: f.today,
        occupancyStartsOn: f.today,
        initialTerm: {
          baseRentMinor: 100000,
          currencyCode: "USD",
          paymentFrequency: "monthly",
          paymentDueDay: 1,
          agreedSecurityDepositMinor: 0,
        },
        participants: [{ tenantPartyId: f.tenant.id, participantRole: "primary_tenant" }],
        expectedLeaseRevision: 0,
        idempotencyKey: crypto.randomUUID(),
      },
    });
    expect(added.ok(), await added.text()).toBe(true);
  }
  await page.goto(`/leasing?status=draft&propertyId=${f.property.id}`);
  await expect(page.getByText(/26 matching leases/)).toBeVisible();
  await request.patch(`/api/leases/${f.lease.id}`, {
    data: {
      notes: "Directory changed",
      expectedLeaseRevision: 1,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  await page.getByRole("button", { name: "Next lease page", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("changed or expired");
  await page.getByRole("button", { name: "Restart Lease directory with these filters" }).click();
  await expect(page).not.toHaveURL(/cursor=/);
  await expect(page).toHaveURL(/status=draft/);
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(page.getByText(/26 matching leases/)).toBeVisible();
});

test("termination negotiation and completion preserve the Lease and Space contracts", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  const advanced = await request.post("/__test__/lease-clock", { data: { days: 1 } });
  f.today = ((await advanced.json()) as { effectiveOn: string }).effectiveOn;
  await page.goto(`/leasing?workflow=lease.termination.create&target=${f.lease.id}`);
  await page.getByLabel("Reason (required)").selectOption("mutual");
  for (const name of [
    "Notice received on (required)",
    "Requested termination on (required)",
    "Expected move out on (required)",
  ])
    await page.getByLabel(name).fill(f.today);
  await save(page, "Request termination");
  await page.goto(`/leases/${f.lease.id}`);
  await expect(
    page.getByRole("button", { name: "Accept termination proposal", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Add termination proposal", exact: true }).click();
  await page.getByLabel("Proposed termination on (required)").fill(f.today);
  await page.getByLabel("Expected move out on (required)").fill(f.today);
  await save(page, "Add termination proposal");
  const proposalResponse = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  const proposal = ((await proposalResponse.json()) as Schemas["TerminationCaseResponse"][])[0]
    .proposals[0];
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Accept termination proposal", exact: true }).click();
  await page.getByLabel("Proposal (required)").selectOption(proposal.id);
  await page.getByLabel("Accepted on (required)").fill(f.today);
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Accept termination proposal");
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Complete termination", exact: true }).click();
  await page.getByLabel("Move-out / first vacant date (required)").fill(f.today);
  await page
    .getByLabel("I confirm the tenant has moved out and the termination is complete", {
      exact: true,
    })
    .check();
  await save(page, "Complete termination");
  const leaseResponse = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await leaseResponse.json()) as Schemas["LeaseResponse"]).status).toBe("terminated");
});

for (const action of ["end", "terminate", "void"] as const) {
  test(`${action} Lease returns its original recorded lifecycle result`, async ({
    page,
    request,
  }) => {
    const f = await fixture(request, action === "void");
    await execute(request, f);
    if (action !== "void") {
      const advanced = await request.post("/__test__/lease-clock", { data: { days: 1 } });
      f.today = ((await advanced.json()) as { effectiveOn: string }).effectiveOn;
    }
    if (action === "terminate") {
      const created = await request.post(`/api/leases/${f.lease.id}/termination-cases`, {
        data: {
          reason: "mutual",
          noticeReceivedOn: f.today,
          requestedTerminationOn: f.today,
          expectedMoveOutOn: f.today,
          expectedLeaseRevision: 2,
          idempotencyKey: crypto.randomUUID(),
        },
      });
      expect(created.ok(), await created.text()).toBe(true);
      const termination = (await created.json()) as Schemas["TerminationCaseMutationResponse"];
      const proposed = await request.post(`/api/termination-cases/${termination.id}/proposals`, {
        data: {
          proposedTerminationOn: f.today,
          expectedMoveOutOn: f.today,
          expectedLeaseRevision: 3,
          idempotencyKey: crypto.randomUUID(),
        },
      });
      expect(proposed.ok(), await proposed.text()).toBe(true);
      const proposal = (await proposed.json()) as Schemas["TerminationCaseMutationResponse"];
      const accepted = await request.post(`/api/termination-cases/${termination.id}/accept`, {
        data: {
          proposalId: proposal.proposals[0].id,
          acceptedOn: f.today,
          confirmed: true,
          expectedLeaseRevision: 4,
          idempotencyKey: crypto.randomUUID(),
        },
      });
      expect(accepted.ok(), await accepted.text()).toBe(true);
    }
    await page.goto(`/leasing?workflow=lease.${action}&target=${f.lease.id}`);
    if (action === "end")
      await page.getByLabel("Move-out / first vacant date (required)").fill(f.today);
    if (action === "terminate")
      await page.getByLabel("Actual move out on (required)").fill(f.today);
    if (action === "terminate")
      await page.getByLabel("End reason (required)").selectOption("mutual_termination");
    await page
      .getByLabel(
        action === "end"
          ? "I confirm the tenant has moved out and the lease has ended"
          : "I confirm this action",
        { exact: true },
      )
      .check();
    await save(page, `${action[0].toUpperCase()}${action.slice(1)} lease`);
    const current = await request.get(`/api/leases/${f.lease.id}`);
    expect(((await current.json()) as Schemas["LeaseResponse"]).status).toBe(
      action === "end" ? "ended" : action === "terminate" ? "terminated" : "void",
    );
  });
}

test("inspection templates keep custom items and photographed observations survive checklist edits", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  const created = await request.post("/api/condition-checklist-templates", {
    data: {
      displayName: `Kitchen template ${crypto.randomUUID()}`,
      applicability: "residential",
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      areas: [
        {
          displayName: "Kitchen",
          observations: [{ itemName: "Sink", conditionState: "not_tested" }],
        },
      ],
    },
  });
  expect(created.ok(), await created.text()).toBe(true);
  const template = (await created.json()) as Schemas["TemplateResponse"];
  await page.goto(
    `/leasing?workflow=inspection.report.create&target=${f.lease.id}&reportKind=pre_move_in`,
  );
  await page.getByLabel("Conducted by (required)").fill("Property manager");
  await page.getByRole("combobox", { name: "Checklist template" }).selectOption(template.id);
  await page.getByText(`Preview ${template.displayName}`, { exact: true }).click();
  await expect(page.getByText("Kitchen · Sink", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Add areas entry" }).click();
  await page.getByLabel("Display name (required)").fill("Kitchen");
  await page.getByRole("button", { name: "Add observations entry" }).click();
  await page.getByLabel("Item name (required)").fill("Counter");
  await page.getByLabel("Condition state (required)").selectOption("not_tested");
  await save(page, "Create inspection draft");
  const listing = await request.get(`/api/leases/${f.lease.id}/condition-reports`);
  const draft = ((await listing.json()) as Schemas["ReportListResponse"]).reports[0];
  expect(draft.areas[0].observations.map((row) => row.itemName)).toEqual(["Sink", "Counter"]);
  const sink = draft.areas[0].observations[0];
  await page.goto(`/inspections/${draft.id}`);
  const observation = page.getByRole("region", { name: "Sink", exact: true });
  await observation.getByText("Add photos or documents", { exact: true }).click();
  await observation.getByLabel("Evidence files").setInputFiles({
    name: "sink-notes.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Walkthrough notes"),
  });
  await expect(observation.getByRole("link", { name: "Download sink-notes.txt" })).toBeVisible();
  const progress = page.getByRole("region", { name: "Inspection progress", exact: true });
  await expect(progress.getByRole("link", { name: "Kitchen · Sink" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Finalize report", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Edit checklist", exact: true }).click();
  const sinkEdit = page.getByRole("group", { name: "Sink", exact: true });
  await expect(sinkEdit.getByRole("button", { name: "Remove observation" })).toBeDisabled();
  await sinkEdit.getByRole("button", { name: "Move observation down" }).click();
  await sinkEdit.getByLabel("Item name (required)").fill("Kitchen sink");
  await save(page, "Edit inspection checklist");
  const detail = await request.get(`/api/condition-reports/${draft.id}`);
  const updated = (await detail.json()) as Schemas["ReportResponse"];
  expect(updated.areas[0].observations[1]).toMatchObject({
    id: sink.id,
    itemName: "Kitchen sink",
    files: [{ originalName: "sink-notes.txt" }],
  });
  await page.goto(`/leasing?inspectionWork=yes&propertyId=${f.property.id}`);
  await expect(page.getByRole("link", { name: "Continue move-in inspection" })).toHaveAttribute(
    "href",
    `/inspections/${draft.id}`,
  );
});

test("inspection template, correction and comparison forms preserve their own lifecycles", async ({
  page,
  request,
}) => {
  await page.goto("/leasing?workflow=inspection.template.create");
  await page.getByLabel("Display name (required)").fill("Slice51 walk-through checklist");
  await page
    .getByRole("combobox", { name: "Applicability", exact: true })
    .selectOption("residential");
  await save(page, "Create inspection template");
  const templates = await request.get("/api/condition-checklist-templates");
  const template = ((await templates.json()) as Schemas["TemplateResponse"][]).find(
    (t) => t.displayName === "Slice51 walk-through checklist",
  )!;
  await page.goto(`/leasing?workflow=inspection.template.patch&target=${template.id}`);
  await page.getByLabel("Display name", { exact: true }).fill("Slice51 revised checklist");
  await save(page, "Edit inspection template");
  const f = await fixture(request),
    draft = await report(request, f);
  const acknowledged = await request.put(`/api/condition-reports/${draft.id}/acknowledgments`, {
    data: {
      expectedRevision: draft.revision,
      idempotencyKey: crypto.randomUUID(),
      acknowledgments: { [f.lease.participants[0].id]: { status: "not_requested" } },
    },
  });
  expect(acknowledged.status(), await acknowledged.text()).toBe(200);
  const finalized = await request.post(`/api/condition-reports/${draft.id}/finalize`, {
    data: {
      expectedRevision: ((await acknowledged.json()) as Schemas["ReportCommandResponse"]).revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  });
  expect(finalized.status(), await finalized.text()).toBe(200);
  await page.goto(`/leasing?workflow=inspection.report.correct&target=${draft.id}`);
  await page.getByLabel("Correction reason (required)").fill("Correct the operator attribution");
  await page.getByLabel("Conducted by (required)").fill("Corrected operator");
  await save(page, "Correct finalized inspection");
  const reports = await request.get(`/api/leases/${f.lease.id}/condition-reports`);
  const items = ((await reports.json()) as Schemas["ReportListResponse"]).reports;
  expect(items.find((r) => r.id === draft.id)?.status).toBe("finalized");
  const correction = items.find((r) => r.supersedesReportId === draft.id)!;
  expect(correction.status).toBe("draft");
  expect(correction.conductedBy).toBe("Corrected operator");
  await page.goto(`/leasing?workflow=inspection.report.acknowledge&target=${correction.id}`);
  await page.getByLabel("Status (required)").selectOption("not_requested");
  await save(page, "Record inspection acknowledgments");
  await page.goto(`/leasing?workflow=inspection.report.finalize&target=${correction.id}`);
  await page
    .getByRole("checkbox", { name: "I confirm this inspection is ready to finalize", exact: true })
    .check();
  await save(page, "Finalize corrected inspection");
  const history = (await (
    await request.get(`/api/leases/${f.lease.id}/condition-reports`)
  ).json()) as Schemas["ReportListResponse"];
  expect(history.reports.find((r) => r.id === draft.id)?.status).toBe("superseded");
  expect(history.reports.find((r) => r.id === correction.id)?.status).toBe("finalized");
  await page.goto(`/leasing?workflow=inspection.comparison.review&target=${f.lease.id}`);
  await expect(
    page.getByText(
      /Pair the move-in and move-out observations|The reports changed\. Review the updated observations/,
    ),
  ).toBeVisible();
});

test("move-out inspection setup, checklist and comparison remain explicit steps", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    pre = await report(request, f);
  const acknowledged = await request.put(`/api/condition-reports/${pre.id}/acknowledgments`, {
    data: {
      expectedRevision: pre.revision,
      idempotencyKey: crypto.randomUUID(),
      acknowledgments: { [f.lease.participants[0].id]: { status: "not_requested" } },
    },
  });
  expect(acknowledged.ok()).toBe(true);
  const finalized = await request.post(`/api/condition-reports/${pre.id}/finalize`, {
    data: {
      expectedRevision: ((await acknowledged.json()) as Schemas["ReportCommandResponse"]).revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  });
  expect(finalized.ok(), await finalized.text()).toBe(true);
  const advanced = await request.post("/__test__/lease-clock", { data: { days: 1 } });
  const moveOut = ((await advanced.json()) as { effectiveOn: string }).effectiveOn;
  const ended = await request.post(`/api/leases/${f.lease.id}/end`, {
    data: {
      expectedLeaseRevision: 2,
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      actualMoveOutOn: moveOut,
      confirmed: true,
    },
  });
  expect(ended.ok(), await ended.text()).toBe(true);
  await page.goto(`/leases/${f.lease.id}`);
  await expect(
    page
      .getByRole("region", { name: "Move-out and lease ending" })
      .getByRole("link", { name: "Record deposit payment", exact: true }),
  ).toHaveAttribute(
    "href",
    `/money?workflow=finance.deposit_receipt.create_for_lease&leaseId=${f.lease.id}`,
  );
  await page.getByRole("link", { name: "Start move-out inspection", exact: true }).click();
  await expect(page.getByLabel("Report kind (required)")).toHaveValue("post_move_out");
  await page.getByLabel("Walkthrough on (required)").fill(moveOut);
  await page.getByLabel("Conducted by (required)").fill("Move-out operator");
  await save(page, "Create inspection draft");
  const reports = await request.get(`/api/leases/${f.lease.id}/condition-reports`);
  const post = ((await reports.json()) as Schemas["ReportListResponse"]).reports.find(
    (r) => r.reportKind === "post_move_out",
  )!;
  await page.goto(`/leasing?workflow=inspection.report.patch&target=${post.id}`);
  await page.getByLabel("Conducted by", { exact: true }).fill("Reviewed operator");
  await save(page, "Edit inspection draft");
  await page.goto(`/leasing?workflow=inspection.report.areas.replace&target=${post.id}`);
  await page.getByRole("button", { name: "Add area", exact: true }).click();
  await page.getByLabel("Display name (required)").fill("Kitchen");
  await page.getByRole("button", { name: "Add observation", exact: true }).click();
  await page.getByLabel("Item name (required)").fill("Counter");
  await page.getByLabel("Condition state (required)").selectOption("good");
  await page.getByLabel("Is completed", { exact: true }).check();
  await save(page, "Edit inspection checklist");
  await page.goto(`/leasing?workflow=inspection.report.acknowledge&target=${post.id}`);
  await page.getByLabel("Status (required)").selectOption("not_requested");
  await save(page, "Record inspection acknowledgments");
  await page.goto(`/leasing?workflow=inspection.report.finalize&target=${post.id}`);
  await page
    .getByRole("checkbox", { name: "I confirm this inspection is ready to finalize", exact: true })
    .check();
  await save(page, "Finalize inspection");
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Review condition comparison", exact: true }).click();
  await page.getByRole("button", { name: "Add comparisons entry", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Move-in observation", exact: true })
    .selectOption(pre.areas[0].observations[0].id);
  const postDetail = await request.get(`/api/condition-reports/${post.id}`);
  await page
    .getByRole("combobox", { name: "Move-out observation", exact: true })
    .selectOption(
      ((await postDetail.json()) as Schemas["ReportResponse"]).areas[0].observations[0].id,
    );
  await page.getByLabel("Comparison state (required)").selectOption("unchanged");
  await page.getByLabel("Operator notes").fill("Compare the original countertop finish.");
  await save(page, "Review condition comparison");
  await page.goto(`/leases/${f.lease.id}`);
  const comparison = page.getByRole("region", { name: "Condition comparison", exact: true });
  await expect(comparison.getByText("Reviewed", { exact: true })).toBeVisible();
  await comparison.getByText("Printable comparison", { exact: true }).click();
  const preview = comparison.getByRole("region", { name: "Comparison print preview" });
  await expect(preview.getByText("Kitchen · Counter", { exact: true })).toHaveCount(2);
  await expect(preview.getByText("Compare the original countertop finish.")).toHaveCount(0);
  await comparison.getByLabel("Include observation and comparison notes").check();
  await expect(preview.getByText("Compare the original countertop finish.")).toBeVisible();
  const current = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await current.json()) as Schemas["LeaseResponse"]).status).toBe("ended");
  const deposit = await request.get(`/api/leases/${f.lease.id}/security-deposit`);
  expect(deposit.status()).toBe(404);
});

test("a stale Space timeline preserves lease inputs for explicit review", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await page.goto(`/leasing?workflow=lease.execute&target=${f.lease.id}`);
  await page.getByLabel("Signed on (required)").fill(f.today);
  await page.getByLabel("I confirm this action", { exact: true }).check();
  const changed = await request.put(`/api/spaces/${f.property.spaces[0].id}/availability`, {
    data: {
      availabilityStatus: "not_available",
      expectedRevision: f.property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(changed.status(), await changed.text()).toBe(200);
  await page.getByRole("button", { name: "Record signed lease", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await expect(page.getByLabel("Signed on (required)")).toHaveValue(f.today);
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await page.getByRole("button", { name: "Keep my edits with this reviewed revision" }).click();
  await save(page, "Execute lease");
});

test("inspection evidence resumes with original bytes and reconciles a lost response", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    draft = await report(request, f);
  const observation = draft.areas[0].observations[0];
  await page.goto(`/inspections/${draft.id}`);
  await expect(
    page.getByRole("heading", { name: "Move-in inspection", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Attach evidence for Counter" }).click();
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "counter.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Condition evidence"),
  });
  await page.getByLabel("Purpose (required)").selectOption("supporting_document");
  await expect(page.getByText(/^Unfinished form saved/)).toBeVisible();
  await page.goto("/settings/recovery");
  await page
    .getByRole("link", { name: "Continue editing: Attach inspection evidence", exact: true })
    .click();
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "counter.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Changed bytes"),
  });
  await expect(page.getByRole("alert")).toContainText("does not match");
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "counter.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Condition evidence"),
  });
  let calls = 0;
  await page.route(`**/api/condition-observations/${observation.id}/evidence`, async (route) => {
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Attach inspection evidence", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission" })).toBeVisible();
  await page.getByRole("button", { name: "Check submission" }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(calls).toBe(1);
  const retained = await request.get(`/api/condition-observations/${observation.id}/report`);
  const item = (await retained.json()) as Schemas["ReportResponse"];
  expect(item.areas[0].observations[0].files).toHaveLength(1);
  expect(item.areas[0].observations[0].files[0].originalName).toBe("counter.txt");
});

test("inspection acknowledgments and finalization remain distinct from move-out", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    draft = await report(request, f);
  await page.goto(`/leases/${f.lease.id}`);
  const inspectionCard = page
    .locator(".child-record-card")
    .filter({ has: page.locator(`a[href="/inspections/${draft.id}"]`) });
  await expect(inspectionCard.locator(".record-pill")).toHaveText("Draft");
  await expect(inspectionCard.getByRole("heading")).not.toContainText(draft.walkthroughOn);
  await expect(inspectionCard.getByRole("heading")).toContainText(
    await page.evaluate(
      (date) =>
        new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
          new Date(`${date}T12:00:00Z`),
        ),
      draft.walkthroughOn,
    ),
  );
  await page.goto(`/leasing?workflow=inspection.report.acknowledge&target=${draft.id}`);
  await expect(page.getByText(/one acknowledgment for every lease participant/)).toBeVisible();
  await page.getByLabel("Status (required)").selectOption("not_requested");
  await save(page, "Record inspection acknowledgments");
  await page.goto(`/leasing?workflow=inspection.report.finalize&target=${draft.id}`);
  await page.getByLabel("I confirm this inspection is ready to finalize", { exact: true }).check();
  await save(page, "Finalize inspection");
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByRole("link", { name: "Attach evidence for Counter" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Correct report" })).toBeVisible();
  const reportDetail = page.getByRole("region", { name: "Inspection report", exact: true });
  await expect(reportDetail.locator(".inspection-report-heading .record-pill")).toHaveText(
    "Finalized",
  );
  await expect(reportDetail).not.toContainText(draft.spaceId);
  await expect(reportDetail.locator(".readable-facts").first()).not.toContainText("Revision");
  await expect(
    reportDetail.getByRole("link", { name: f.tenant.displayName, exact: true }),
  ).toHaveAttribute("href", `/tenants?identity=${f.tenant.id}`);
  const lease = await request.get(`/api/leases/${f.lease.id}`);
  expect(((await lease.json()) as Schemas["LeaseResponse"]).status).toBe("executed");
});

test("draft evidence archival preserves contextual history and unavailable files cannot open", async ({
  page,
  request,
}) => {
  const f = await fixture(request),
    draft = await report(request, f);
  const observation = draft.areas[0].observations[0];
  const uploaded = await request.post(`/api/condition-observations/${observation.id}/evidence`, {
    multipart: {
      purpose: "supporting_document",
      expected_revision: draft.revision,
      idempotency_key: crypto.randomUUID(),
      file: {
        name: "archive-evidence.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Evidence to retain"),
      },
    },
  });
  expect(uploaded.status(), await uploaded.text()).toBe(201);
  const file = (await uploaded.json()) as Schemas["EvidenceCommandResponse"];
  await page.goto(`/inspections/${draft.id}`);
  const metadataRead = page.waitForResponse(
    (response) => new URL(response.url()).pathname === `/api/files/${file.id}`,
  );
  await page
    .getByRole("link", { name: "Metadata and history: archive-evidence.txt", exact: true })
    .click();
  expect(
    ((await (await metadataRead).json()) as Schemas["FileMetadataResponse"]).contentSha256,
  ).toBe(file.contentSha256);
  const evidence = page.getByRole("region", { name: "Evidence metadata", exact: true });
  await expect(evidence).toContainText("archive-evidence.txt");
  await expect(evidence).toContainText("Verified at");
  await expect(evidence).not.toContainText(file.contentSha256);
  await page.route(`**/api/condition-reports/${draft.id}`, async (route) => {
    const response = await route.fetch();
    const data = (await response.json()) as Schemas["ReportResponse"];
    data.areas[0].observations[0].files[0].storageState = "missing";
    data.areas[0].observations[0].files[0].available = false;
    await route.fulfill({ response, json: data });
  });
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByText("Content unavailable; opening disabled.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download archive-evidence.txt" })).toHaveCount(0);
  await page.unroute(`**/api/condition-reports/${draft.id}`);
  await page
    .getByRole("link", { name: "Archive evidence association for archive-evidence.txt" })
    .click();
  await page.getByLabel("Reason (required)").fill("Duplicate context evidence");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Archive evidence link");
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByRole("link", { name: "Download archive-evidence.txt" })).toHaveCount(0);
  const retained = await request.get(`/api/files/${file.id}`);
  const metadata = (await retained.json()) as Schemas["FileMetadataResponse"];
  expect(metadata.links[0].archiveReason).toBe("Duplicate context evidence");
  expect(metadata.links[0].archivedAt).not.toBeNull();
  await page.goto(`/money?file=${file.id}`);
  await expect(page.getByRole("region", { name: "Evidence metadata", exact: true })).toContainText(
    "Duplicate context evidence",
  );
});

test("office checklist snapshots support accessible inspection review", async ({
  page,
  request,
}) => {
  const f = await fixture(request, false, true);
  await execute(request, f);
  const name = `Office checklist ${f.lease.id}`;
  await page.goto("/leasing?workflow=inspection.template.create");
  await page.getByLabel("Display name (required)").fill(name);
  await page.getByRole("combobox", { name: "Applicability", exact: true }).selectOption("office");
  await page.getByRole("button", { name: "Add areas entry", exact: true }).click();
  await page
    .getByRole("group", { name: "Areas 1", exact: true })
    .getByLabel("Display name (required)")
    .fill("Office suite");
  await page.getByRole("button", { name: "Add observations entry", exact: true }).click();
  await page.getByLabel("Item name (required)").fill("Access door");
  await page.getByLabel("Condition state (required)").selectOption("good");
  await save(page, "Create inspection template");
  const templates = (await (
    await request.get("/api/condition-checklist-templates")
  ).json()) as Schemas["TemplateResponse"][];
  const template = templates.find((item) => item.displayName === name)!;
  await page.goto(`/leasing?workflow=inspection.report.create&target=${f.lease.id}`);
  await page
    .getByRole("combobox", { name: "Checklist template", exact: true })
    .selectOption(template.id);
  await page.getByLabel("Walkthrough on (required)").fill(f.today);
  await page.getByLabel("Conducted by (required)").fill("Office operator");
  await save(page, "Create inspection draft");
  const reports = (await (
    await request.get(`/api/leases/${f.lease.id}/condition-reports`)
  ).json()) as Schemas["ReportListResponse"];
  const draft = reports.reports[0];
  const detail = (await (
    await request.get(`/api/condition-reports/${draft.id}`)
  ).json()) as Schemas["ReportResponse"];
  expect(detail.areas[0].observations[0].itemName).toBe("Access door");
  await page.setViewportSize({ width: 390, height: 900 });
  for (const theme of ["light", "dark"]) {
    await page.goto("/settings");
    await page
      .getByRole("radio", { name: theme === "dark" ? "Dark" : "Light", exact: true })
      .check();
    await page.getByRole("button", { name: "Save preferences", exact: true }).click();
    await expect(page.getByText("Preferences saved.")).toBeVisible();
    await page.goto(`/inspections/${draft.id}`);
    await expect(
      page.getByRole("region", { name: "Inspection report", exact: true }),
    ).toContainText("Access door");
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
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }
});

test("inspection section failure preserves the committed Lease and unavailable evidence cannot open", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  await execute(request, f);
  await page.route(`**/api/leases/${f.lease.id}/condition-reports`, (route) =>
    route.fulfill({ status: 503, json: { detail: { message: "Inspection read unavailable" } } }),
  );
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByRole("alert")).toContainText("Lease result remains committed");
  await expect(page.getByRole("region", { name: "Lease terms", exact: true })).toBeVisible();
});

test("tenant detail starts a draft with its tenant and returns focus to the link", async ({
  page,
  request,
}) => {
  const { tenant } = await fixture(request);
  const detail = `/tenants?identity=${tenant.id}`;
  await page.goto(detail);
  const start = page.getByRole("link", { name: "Start lease draft", exact: true });
  await start.click();
  await expect(page.getByText(tenant.displayName, { exact: true })).toBeVisible();
  await expect(
    page.getByRole("combobox", { name: "Property (required)", exact: true }),
  ).toHaveValue("");
  await expect(
    page.getByRole("combobox", { name: "Rental (required)", exact: true }),
  ).toBeDisabled();
  await page.getByRole("link", { name: "← Back to tenant", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`/tenants\\?identity=${tenant.id}$`));
  await expect(start).toBeFocused();

  await start.click();
  const draft = page.waitForResponse(
    (response) =>
      /\/api\/operator\/recovery\/[^/]+$/.test(response.url()) &&
      response.request().method() === "PUT" &&
      response.ok(),
  );
  await page.getByRole("button", { name: "Save and close", exact: true }).click();
  const saved = (await (await draft).json()) as Schemas["RecoveryResponse"];
  await expect(page).toHaveURL(/\/settings\/recovery$/);
  await page.goto(`/leasing?workflow=lease.create&resume=${saved.id}`);
  await expect(page.getByText(tenant.displayName, { exact: true })).toBeVisible();
});

for (const committedBeforeInterruption of [true, false]) {
  test(`inline tenant creation ${committedBeforeInterruption ? "reconciles a lost response" : "retries an uncommitted attempt"} inside the same lease draft`, async ({
    page,
    request,
  }) => {
    const { tenant, property, today } = await fixture(request);
    await page.goto(`/leasing?workflow=lease.create&tenantPartyId=${tenant.id}`);
    await page
      .getByRole("combobox", { name: "Property (required)", exact: true })
      .selectOption(property.id);
    await page.getByLabel("Lease starts on (required)", { exact: true }).fill(today);
    await page.getByRole("button", { name: "Add participant", exact: true }).click();
    const newTenant = page.getByRole("button", { name: "+ New tenant", exact: true }).last();
    await newTenant.click();
    const dialog = page.getByRole("dialog", { name: "New tenant" });
    await dialog.getByRole("button", { name: "Cancel", exact: true }).click();
    await expect(newTenant).toBeFocused();
    await newTenant.click();
    const displayName = `Inline recovered tenant ${crypto.randomUUID()}`;
    await dialog.getByLabel("Display name (required)", { exact: true }).fill(displayName);
    await dialog
      .getByRole("combobox", { name: "ID type (required)", exact: true })
      .selectOption("passport");
    await dialog.getByLabel("Last four letters or digits (required)", { exact: true }).fill("T123");
    const attemptKeys: string[] = [];
    await page.route("**/api/tenants", async (route) => {
      if (route.request().method() !== "POST") {
        await route.continue();
        return;
      }
      const payload = route.request().postDataJSON() as { idempotencyKey: string };
      attemptKeys.push(payload.idempotencyKey);
      if (attemptKeys.length !== 1) {
        await route.continue();
        return;
      }
      if (committedBeforeInterruption) {
        const committed = await route.fetch();
        expect(committed.status(), await committed.text()).toBe(201);
      }
      await route.abort("failed");
    });
    await dialog.getByRole("button", { name: "Create tenant", exact: true }).click();
    await expect(dialog.getByLabel("Display name (required)", { exact: true })).toBeDisabled();
    await dialog
      .getByRole("button", {
        name: committedBeforeInterruption ? "Check submission" : "Retry original attempt",
        exact: true,
      })
      .click();
    await expect(dialog).toHaveCount(0);
    await expect(page.getByText(displayName, { exact: true })).toBeVisible();
    await expect(page.getByText(tenant.displayName, { exact: true })).toBeVisible();
    await expect(page.getByLabel("Lease starts on (required)", { exact: true })).toHaveValue(today);
    expect(attemptKeys).toHaveLength(committedBeforeInterruption ? 1 : 2);
    expect(new Set(attemptKeys).size).toBe(1);
    await expect(newTenant).toBeFocused();
  });
}

test("tenant archive readiness links to current lease participation and blocks archive", async ({
  page,
  request,
}) => {
  const { tenant, property, lease, today } = await fixture(request);
  const readiness = `/api/tenants/${tenant.id}/archive-readiness`;
  const draft = await request.get(readiness);
  expect(await draft.json()).toEqual({ leaseParticipation: [] });
  const response = await request.post(`/api/leases/${lease.id}/execute`, {
    data: {
      expectedLeaseRevision: lease.leaseRevision,
      expectedRevision: property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
      executedOn: today,
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
  const executed = (await response.json()) as Schemas["LeaseMutationResponse"];
  const participant = executed.participants[0];
  await page.goto(`/tenants?workflow=tenant.archive&target=${tenant.id}`);
  const blocker = page.getByRole("link", { name: "View lease participation", exact: true });
  await expect(blocker).toHaveAttribute(
    "href",
    `/leases/${lease.id}#lease-participant-${participant.id}`,
  );
  await expect(page.getByRole("button", { name: "Archive tenant", exact: true })).toBeDisabled();
  await blocker.click();
  await expect(page.locator(`#lease-participant-${participant.id}`)).toBeFocused();
  const rejected = await request.post(`/api/tenants/${tenant.id}/archive`, {
    data: {
      confirmed: true,
      expectedRevision: tenant.profile.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(rejected.status()).toBe(409);
});

test("inspection rebase preserves a concurrent condition change and repairs a stale room URL", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const draft = await report(request, f);
  const observation = draft.areas[0].observations[0];
  await page.goto(`/inspections/${draft.id}?room=${crypto.randomUUID()}`);
  await expect(page.getByText(/Showing all rooms/)).toBeVisible();
  const card = page.getByRole("region", { name: "Counter", exact: true });
  await card.getByRole("button", { name: "Edit", exact: true }).click();
  await card.getByRole("textbox", { name: "Notes" }).fill("First edit");
  await expect(page.getByText(/Save or cancel these edits/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Finalize report" })).toHaveCount(0);
  const concurrent = await request.patch(`/api/condition-observations/${observation.id}`, {
    data: {
      expectedRevision: draft.revision,
      idempotencyKey: crypto.randomUUID(),
      conditionState: "poor",
    },
  });
  expect(concurrent.ok(), await concurrent.text()).toBe(true);
  await card.getByRole("button", { name: "Save", exact: true }).click();
  await expect(card.getByRole("alert")).toBeVisible();
  let release = () => {};
  const gate = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    `**/api/condition-reports/${draft.id}`,
    async (route) => {
      await gate;
      return route.continue();
    },
    { times: 1 },
  );
  const review = card.getByRole("button", { name: "Review latest observation" });
  await review.click();
  await card.getByRole("textbox", { name: "Notes" }).fill("Check the finish next visit.");
  release();
  await expect(review).toBeEnabled();
  await expect(card.getByRole("textbox", { name: "Notes" })).toHaveValue(
    "Check the finish next visit.",
  );
  await review.click();
  await expect(card.locator("select").first()).toHaveValue("poor");
  await card.getByRole("button", { name: "Save", exact: true }).click();
  await expect(card.getByText("Observation saved.")).toBeVisible();
  const saved = (await (
    await request.get(`/api/condition-reports/${draft.id}`)
  ).json()) as Schemas["ReportResponse"];
  expect(saved.areas[0].observations[0]).toMatchObject({
    conditionState: "poor",
    notes: "Check the finish next visit.",
  });
});

test("inspection draft for a voided lease remains readable and rejects finalization", async ({
  page,
  request,
}) => {
  const f = await fixture(request, true);
  const draft = await report(request, f);
  const voided = await request.post(`/api/leases/${f.lease.id}/void`, {
    data: {
      expectedLeaseRevision: 2,
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  });
  expect(voided.ok(), await voided.text()).toBe(true);
  const finalization = await request.post(`/api/condition-reports/${draft.id}/finalize`, {
    data: {
      expectedRevision: draft.revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  });
  expect(finalization.status()).toBe(409);
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByText("This lease was voided. The inspection is read-only.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Counter", exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Finalize report", exact: true })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Edit", exact: true })).toHaveCount(0);
});

test("inspection preserves archived templates, correction evidence, and follow-up provenance", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const draft = await report(request, f);
  const observation = draft.areas[0].observations[0];
  const template = await request.post("/api/condition-checklist-templates", {
    data: {
      displayName: "Archived inspection list check",
      applicability: "office",
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(template.ok(), await template.text()).toBe(true);
  const archivedTemplate = (await template.json()) as Schemas["TemplateCommandResponse"];
  const archived = await request.patch(
    `/api/condition-checklist-templates/${archivedTemplate.id}`,
    {
      data: {
        expectedRevision: archivedTemplate.revision,
        archived: true,
        idempotencyKey: crypto.randomUUID(),
      },
    },
  );
  expect(archived.ok(), await archived.text()).toBe(true);
  await page.goto("/leasing?templates=true");
  await page.getByLabel("Include archived").check();
  await expect(
    page.getByRole("heading", { name: archivedTemplate.displayName, exact: true }),
  ).toBeVisible();

  const ack = await request.put(`/api/condition-reports/${draft.id}/acknowledgments`, {
    data: {
      expectedRevision: draft.revision,
      idempotencyKey: crypto.randomUUID(),
      acknowledgments: { [f.lease.participants[0].id]: { status: "not_requested" } },
    },
  });
  expect(ack.ok(), await ack.text()).toBe(true);
  const acked = (await ack.json()) as Schemas["ReportCommandResponse"];
  const finalized = await request.post(`/api/condition-reports/${draft.id}/finalize`, {
    data: {
      expectedRevision: acked.revision,
      confirmed: true,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(finalized.ok(), await finalized.text()).toBe(true);
  await page.goto(`/inspections/${draft.id}`);
  await page.getByRole("link", { name: "Add follow-up task", exact: true }).click();
  await expect(page.getByRole("textbox", { name: /^Title/ })).toHaveValue(
    "Follow up on Kitchen · Counter",
  );
  await save(page, "Record follow-up task from inspection");
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByRole("link", { name: "View open follow-up task" })).toBeVisible();
  await page.getByRole("link", { name: "Report a maintenance issue" }).click();
  await expect(page.getByRole("textbox", { name: /^Summary/ })).toHaveValue(
    "Inspection: Kitchen · Counter",
  );

  const current = (await (
    await request.get(`/api/condition-reports/${draft.id}`)
  ).json()) as Schemas["ReportResponse"];
  const correction = await request.post(`/api/condition-reports/${draft.id}/corrections`, {
    data: {
      reportKind: "pre_move_in",
      conductedBy: "Operator",
      walkthroughOn: f.today,
      expectedRevision: current.revision,
      correctionReason: "Review alternate wording",
      idempotencyKey: crypto.randomUUID(),
      areas: [
        {
          displayName: "Kitchen",
          observations: [
            { itemName: "Countertop", conditionState: "good", priorObservationId: observation.id },
          ],
        },
      ],
    },
  });
  expect(correction.ok(), await correction.text()).toBe(true);
  const pending = (await correction.json()) as Schemas["ReportCommandResponse"];
  expect(pending.areas[0].observations[0].priorObservationId).toBe(observation.id);
  await page.goto(`/inspections/${pending.id}`);
  await expect(page.getByText("Prior observation and evidence", { exact: true })).toBeVisible();
  await page.getByText("Abandon correction", { exact: true }).click();
  await page.getByLabel("Reason for abandoning this correction").fill("The original is accurate");
  await page.getByRole("button", { name: "Confirm abandon correction" }).click();
  await expect(page.getByText("Correction abandoned", { exact: true })).toBeVisible();
  await page.goto(`/inspections/${draft.id}`);
  await expect(page.getByRole("button", { name: "Correct report", exact: true })).toBeVisible();
});

for (const inline of [false, true])
  test(`Tenant contact duplicate confirmation clears after editing (inline=${inline})`, async ({
    page,
    request,
  }) => {
    const { tenant, property, today } = await fixture(request);
    if (inline) {
      await page.goto(`/leasing?workflow=lease.create&tenantPartyId=${tenant.id}`);
      await page
        .getByRole("combobox", { name: "Property (required)", exact: true })
        .selectOption(property.id);
      await page.getByLabel("Lease starts on (required)", { exact: true }).fill(today);
      await page.getByRole("button", { name: "Add participant", exact: true }).click();
      await page.getByRole("button", { name: "+ New tenant", exact: true }).last().click();
    } else await page.goto("/tenants?workflow=tenant.create");
    const surface = inline
      ? page.getByRole("dialog", { name: "New tenant" })
      : page.locator("main").last();
    await surface
      .getByLabel("Display name (required)", { exact: true })
      .fill("New person " + crypto.randomUUID());
    await surface
      .getByRole("combobox", { name: "ID type (required)", exact: true })
      .selectOption("passport");
    await surface
      .getByLabel("Last four letters or digits (required)", { exact: true })
      .fill("T123");
    await surface.getByRole("button", { name: "Add email" }).click();
    const email = surface.locator('input[type="email"]').first();
    await email.fill("same@example.com");
    await page.route("**/api/tenants", (route) =>
      route.fulfill({
        status: 409,
        json: {
          detail: {
            code: "tenant_duplicate",
            message: "Existing contact",
            candidatePartyIds: [tenant.id],
          },
        },
      }),
    );
    await surface.locator('button[type="submit"]').last().click();
    const confirmation = surface
      .getByRole("alert", { name: "Possible duplicate" })
      .getByRole("checkbox");
    await confirmation.check();
    await email.fill("different@example.com");
    await expect(confirmation).not.toBeChecked();
  });

test("Leasing filters, shared camera evidence picker, HEIC fallback, and OPS-001 draft recovery adapt cleanly on mobile", async ({
  page,
  request,
}) => {
  const f = await fixture(request);
  const draft = await report(request, f);

  // 1. Mobile Leasing filter sheet + removable chips + Clear focus restore + 0px overflow
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/leasing");
  const leaseTrigger = page.getByRole("button", { name: "Lease filters", exact: true });
  await expect(leaseTrigger).toBeVisible();
  await leaseTrigger.click();
  const leaseDialog = page.getByRole("dialog", { name: "Lease filters" });
  await leaseDialog.getByLabel("Property", { exact: true }).selectOption(f.property.id);
  await leaseDialog.getByLabel("Lease reviews due", { exact: true }).check();
  await leaseDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(leaseDialog).toBeHidden();
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(page).toHaveURL(/due=yes/);
  await expect(page.getByRole("button", { name: "Remove Lease reviews due filter" })).toBeVisible();
  await page.getByRole("button", { name: "Remove Lease reviews due filter" }).click();
  await expect(page).not.toHaveURL(/due=yes/);
  await page.getByRole("button", { name: "Lease filters (1)", exact: true }).click();
  await leaseDialog.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(leaseDialog).toBeHidden();
  await expect(page).not.toHaveURL(/propertyId=/);
  await expect(leaseTrigger).toBeFocused();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // 2. Inspection HEIC photo renders labeled fallback + accessible download link + shared EvidenceFilePicker
  await page.goto(`/inspections/${draft.id}`);
  const obsUpload = page.locator(".inspection-upload").first();
  await obsUpload.locator("summary").click();
  await expect(obsUpload.getByLabel("Take a photo", { exact: true })).toHaveAttribute(
    "capture",
    "environment",
  );
  await obsUpload.getByLabel("Evidence files", { exact: true }).setInputFiles({
    name: "counter-photo.heic",
    mimeType: "image/heic",
    buffer: Buffer.from("fake-heic-bytes-for-fallback-check"),
  });
  await expect(page.getByText("HEIC photo — browser preview unavailable")).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Open or download counter-photo.heic", exact: true }),
  ).toHaveAttribute("href", /\/api\/files\/.+\/content$/);

  // 3. OPS-001 resumable draft file clear preserves other fields; sibling picker clears cleanly; outcome_unknown retains strict SHA-256
  await page.goto(
    `/money?workflow=file.upload&leaseId=${f.lease.id}&entityType=lease&entityId=${f.lease.id}`,
  );
  const purposeSelect = page.getByRole("combobox", { name: "Purpose (required)", exact: true });
  await expect(purposeSelect).toBeVisible();
  const purposeValues = await purposeSelect
    .locator("option")
    .evaluateAll((opts) => opts.map((opt) => (opt as HTMLOptionElement).value).filter(Boolean));
  const chosenPurpose = purposeValues[purposeValues.length - 1];
  await purposeSelect.selectOption(chosenPurpose);
  await expect(page.getByLabel("Take a photo", { exact: true })).toHaveAttribute(
    "capture",
    "environment",
  );
  await expect(page.getByText(/Camera photos are not saved in unfinished drafts/)).toBeVisible();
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
  )!;
  expect(savedDraft).toBeDefined();

  // Resume draft: wrong file is rejected & input cleared; clearing lets operator pick replacement via Take a photo while preserving Purpose
  await page.goto(
    `/money?workflow=file.upload&leaseId=${f.lease.id}&entityType=lease&entityId=${f.lease.id}&resume=${savedDraft.id}`,
  );
  const clearFileButton = page.getByRole("button", {
    name: "Clear saved file and choose another",
    exact: true,
  });
  await expect(clearFileButton).toBeVisible();
  await page.getByLabel("Evidence file (required)", { exact: true }).setInputFiles({
    name: "different.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("different-photo-bytes"),
  });
  await expect(page.getByText("Selected evidence does not match the saved file.")).toBeVisible();
  await expect(page.getByLabel("Evidence file (required)", { exact: true })).toHaveValue("");
  await clearFileButton.click();
  await expect(clearFileButton).toHaveCount(0);
  await expect(purposeSelect).toHaveValue(chosenPurpose);
  await page.getByLabel("Take a photo", { exact: true }).setInputFiles({
    name: "retake.jpg",
    mimeType: "image/jpeg",
    buffer: Buffer.from("retake-photo-bytes"),
  });
  await expect(page.getByText("retake.jpg", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Evidence file (required)", { exact: true })).toHaveValue("");

  // Outcome unknown: drop upload response and verify Clear saved file is NOT offered and guidance is shown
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
});
