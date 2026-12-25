import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import { formatUsd } from "../src/shared/presentation";

type Schema = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });
async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function get<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(path);
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function property(request: APIRequestContext) {
  return post<Schema["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Home workflow ${crypto.randomUUID()}`,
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
        inlineParty: {
          partyKind: "individual",
          displayName: `Home Owner ${crypto.randomUUID()}`,
        },
      },
    ],
  });
}
async function issue(request: APIRequestContext) {
  const home = await property(request);
  const issue = await post<Schema["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
    propertyId: home.id,
    summary: `Home leak ${crypto.randomUUID()}`,
    description: "Inspect water leak",
    category: "plumbing",
    priority: "urgent",
    reportedAtUtc: new Date(Date.now() - 60000).toISOString(),
    reporter: { role: "manager", subjectKind: "local_operator" },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  return { home, issue };
}
async function collectionRow(
  page: Page,
  propertyId: string,
  title: string,
  collection = "needs_action",
) {
  await page.goto(`/home/collections/${collection}?propertyId=${propertyId}`);
  return page.getByRole("link", { name: new RegExp(title) });
}
async function action(page: Page, title: string) {
  await page.getByRole("button", { name: title, exact: true }).click();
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

test("Home Task actions reload current state, retain input on conflict, reconcile one lost result and keep return context", async ({
  page,
  request,
}) => {
  const home = await property(request);
  const task = await post<Schema["TaskCreationResponse"]>(request, "/api/tasks", {
    title: `Home Task ${crypto.randomUUID()}`,
    relatedEntityType: "property",
    relatedEntityId: home.id,
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/home/collections/needs_action?propertyId=${home.id}`);
  const link = page.getByRole("link", { name: new RegExp(task.title) });
  await expect(link).toBeVisible();
  await expect(page).toHaveURL((url) => url.searchParams.has("limit"));
  const homeUrl = page.url();
  await link.click();
  await action(page, "Complete task");
  await page.getByLabel("Outcome note", { exact: true }).fill("Confirmed by telephone");
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await post(request, `/api/tasks/${task.id}/start`, {
    expectedRevision: task.revision,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.getByRole("button", { name: "Complete task", exact: true }).click();
  await expect(page.getByRole("textbox", { name: "Outcome note", exact: true })).toHaveValue(
    "Confirmed by telephone",
  );
  await expect(
    page.getByRole("button", { name: "Review current task", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Review current task", exact: true }).click();
  await page
    .getByRole("button", { name: "Keep my edits with this reviewed revision", exact: true })
    .click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  let calls = 0;
  await page.route(`**/api/tasks/${task.id}/complete`, async (route) => {
    calls += 1;
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Complete task", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(calls).toBe(1);
  const current = await get<Schema["TaskResponse"]>(request, `/api/tasks/${task.id}`);
  expect(current.status).toBe("completed");
  expect(current.outcomeNote).toBe("Confirmed by telephone");
  expect(current.revision).toBe(task.revision + 2);
  await page.locator(".parent-back-link").click();
  await expect(page.getByRole("heading", { name: task.title, exact: true })).toBeVisible();
  await page
    .locator(".workspace-toolbar")
    .getByRole("link", {
      name: /^← Back to (Home|Needs action|Waiting|Upcoming|Calendar and appointments|Information review|Property status)$/,
      exact: true,
    })
    .click();
  await expect(page).toHaveURL(homeUrl);
});

test("grouped previews count linked tasks once and open the owning issue", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const tasks: Schema["TaskResponse"][] = [];
  for (let index = 0; index < 26; index += 1) {
    const linked = await post<Schema["TaskSummaryCommandResponse"]>(
      request,
      `/api/maintenance-issues/${f.issue.id}/follow-ups`,
      {
        title: `Home grouped ${String(index).padStart(2, "0")}`,
        expectedRevision: f.issue.revision + index,
        idempotencyKey: crypto.randomUUID(),
      },
    );
    tasks.push(await get<Schema["TaskResponse"]>(request, `/api/tasks/${linked.id}`));
  }
  // Every Task has a due reminder, so any bounded child preview exercises nesting.
  for (const task of tasks)
    await post(request, `/api/tasks/${task.id}/reminders`, {
      remindAtUtc: new Date(Date.now() - 60000).toISOString(),
      expectedRevision: task.revision,
      idempotencyKey: crypto.randomUUID(),
    });
  let detailReads = 0;
  page.on("request", (entry) => {
    if (new URL(entry.url()).pathname === `/api/maintenance-issues/${f.issue.id}`) detailReads += 1;
  });
  const home = await get<Schema["CollectionResponse"]>(
    request,
    `/api/operator/home/items?collection=needs_action&propertyId=${f.home.id}`,
  );
  if (home.result.status !== "available") throw new Error("Home queue unavailable");
  expect(home.result.matchingTotal).toBe(1);
  const [issueRow] = home.result.items;
  expect(issueRow.childCount).toBe(26);
  expect(issueRow.children).toHaveLength(3);
  expect(issueRow.children.every((child) => child.children.length === 1)).toBe(true);
  await page.goto(`/home/collections/needs_action?propertyId=${f.home.id}`);
  const needsAction = page.getByRole("region", { name: "Needs action", exact: true });
  await expect(needsAction.getByText("1 item", { exact: true })).toBeVisible();
  await expect(needsAction.getByRole("heading", { name: "Needs review" })).toHaveCount(0);
  const issueLink = needsAction.getByRole("link", { name: new RegExp(f.issue.summary) });
  await expect(issueLink).toContainText("26 linked");
  expect(detailReads).toBe(0);
  await issueLink.click();
  const followUps = page.getByRole("region", { name: "Follow-up tasks", exact: true });
  await followUps.getByRole("link", { name: tasks[0].title, exact: true }).click();
  await expect(page).toHaveURL(`/tasks?record=task&id=${tasks[0].id}`);
  await page.goto(`/tasks?entityType=maintenance_issue&entityId=${f.issue.id}`);
  const directory = page.getByRole("region", { name: "Work directory", exact: true });
  const taskLinks = directory.getByRole("heading", { level: 3 }).getByRole("link");
  await expect(taskLinks).toHaveCount(25);
  const first = await taskLinks.allTextContents();
  await page.getByRole("button", { name: "Next tasks", exact: true }).click();
  await expect(taskLinks).toHaveCount(1);
  const last = await taskLinks.allTextContents();
  expect(new Set([...first, ...last]).size).toBe(26);
  expect([...first, ...last].sort()).toEqual(tasks.map((task) => task.title).sort());
  await taskLinks.click();
  const reminders = page.getByRole("region", { name: "Task reminders", exact: true });
  await reminders.getByRole("button", { name: "Acknowledge", exact: true }).click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await save(page, "Acknowledge reminder");
  await page.getByRole("link", { name: "← Back to task", exact: true }).click();
  await reminders.getByLabel("Show reminders").selectOption("history");
  await expect(reminders.locator(".record-pill").filter({ hasText: "Acknowledged" })).toBeVisible();
  const current = await get<Schema["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(current.status).toBe("open");
  expect(current.actualWorkCompleted).toBeNull();
});

test("Home appointment opens its owning issue and records attendance without resolving repair work", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const appointment = await post<Schema["AppointmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/appointments`,
    {
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
      startsAtUtc: new Date(Date.now() + 3600000).toISOString(),
      endsAtUtc: new Date(Date.now() + 7200000).toISOString(),
      purpose: "Home appointment inspection",
    },
  );
  const row = await collectionRow(page, f.home.id, f.issue.summary, "appointments");
  await expect(row).toHaveAttribute("href", new RegExp(`#appointment-${appointment.id}$`));
  await row.click();
  await expect(page).toHaveURL(new RegExp(`#appointment-${appointment.id}$`));
  await page
    .getByRole("region", { name: "Appointments", exact: true })
    .getByRole("link", { name: "Complete", exact: true })
    .click();
  await page.getByLabel("I confirm this lifecycle change").check();
  await page
    .getByLabel("Visit outcome note (optional)", { exact: true })
    .fill("Attended; repair remains outstanding");
  await save(page, "Finish appointment");
  const current = await get<Schema["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(current.appointments[0].status).toBe("completed");
  expect(current.status).toBe("open");
  expect(current.actualWorkCompleted).toBeNull();
});

test("Home coverage action uses the source review receipt and preserves return context", async ({
  page,
  request,
}) => {
  const home = await property(request);
  await page.goto(`/home/collections/information_review?propertyId=${home.id}`);
  await page.getByRole("link", { name: /Maintenance.*Review information/ }).click();
  await page.getByLabel("Review reason").fill("Reviewed recorded maintenance responsibilities");
  await page.getByRole("button", { name: "Record review", exact: true }).click();
  await expect(page.getByText(/Recorded review: recorded/)).toBeVisible();
  const current = await get<Schema["CoverageResult"]>(
    request,
    `/api/operator/coverage/property/${home.id}/maintenance`,
  );
  expect(current.state).toBe("recorded");
  await page.getByRole("link", { name: "← Back to Home", exact: true }).click();
  await expect(page).toHaveURL(
    new RegExp(`/home/collections/information_review\\?propertyId=${home.id}`),
  );
});

async function leaseFixture(request: APIRequestContext, fixedTerm = false, startMonthsBack = 0) {
  const home = await property(request),
    today = home.effectiveLocalDate;
  const start = new Date(`${today.slice(0, 7)}-01T12:00:00Z`);
  start.setUTCMonth(start.getUTCMonth() - startMonthsBack);
  const startsOn = start.toISOString().slice(0, 10);
  const end = new Date(`${today}T12:00:00Z`);
  end.setUTCDate(end.getUTCDate() + 10);
  const endsOn = end.toISOString().slice(0, 10);
  const tenant = await post<Schema["TenantMutationResponse"]>(request, "/api/tenants", {
    partyKind: "individual",
    displayName: `Home tenant ${crypto.randomUUID()}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const lease = await post<Schema["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: home.spaces[0].id,
    leaseKind: "residential",
    contractStartsOn: startsOn,
    ...(fixedTerm ? { contractEndsOn: endsOn } : {}),
    occupancyStartsOn: today,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 100000,
    },
    participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
  });
  await post(request, `/api/leases/${lease.id}/execute`, {
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: home.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: today,
  });
  return { home, lease, today, startsOn, endsOn };
}

async function rentFixture(request: APIRequestContext, startMonthsBack = 0) {
  const { home, lease, today, startsOn } = await leaseFixture(request, false, startMonthsBack);
  const schedule = await post<Schema["SynchronizeResponse"]>(
    request,
    `/api/leases/${lease.id}/rent-expectations/synchronize`,
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: lease.terms[0].id,
      throughOn: new Date(Date.UTC(Number(today.slice(0, 4)), Number(today.slice(5, 7)) + 1, 0))
        .toISOString()
        .slice(0, 10),
      scheduleAnchorOn: startsOn,
    },
  );
  return { home, lease, today, expectation: schedule.items[0], schedule };
}

test("Home lease review opens the source and records a renewal without implying executed continuation", async ({
  page,
  request,
}) => {
  const f = await leaseFixture(request, true);
  await page.goto(`/home/collections/needs_action?propertyId=${f.home.id}`);
  await page
    .getByRole("link", { name: new RegExp(`Lease ending ${f.endsOn}.*Review lease`) })
    .click();
  const lastCoveredDay = new Date(`${f.endsOn}T12:00:00Z`);
  lastCoveredDay.setUTCDate(lastCoveredDay.getUTCDate() - 1);
  await expect(page.getByRole("region", { name: "Lease milestones", exact: true })).toContainText(
    new Intl.DateTimeFormat(undefined, { dateStyle: "medium", timeZone: "UTC" }).format(
      lastCoveredDay,
    ),
  );
  await page.getByText("Renewal options", { exact: true }).click();
  await page
    .getByRole("navigation", { name: "Renewal actions", exact: true })
    .getByRole("link", { name: "Add renewal option", exact: true })
    .click();
  await page.getByLabel("Proposed starts on (required)").fill(f.endsOn);
  await save(page, "Add renewal option");
  const current = await get<Schema["LeaseResponse"]>(request, `/api/leases/${f.lease.id}`);
  expect(current.status).toBe("executed");
  expect(current.renewalOptions).toHaveLength(1);
  expect(current.renewalOptions[0].status).toBe("open");
  await expect(
    page.locator(".workspace-toolbar").getByRole("link", {
      name: /^← Back to (Home|Needs action|Waiting|Upcoming|Calendar and appointments|Information review|Property status)$/,
      exact: true,
    }),
  ).toBeVisible();
});

test("a failed current-source read offers no lifecycle commands and keeps Home return navigation", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const row = await collectionRow(page, f.home.id, f.issue.summary);
  await page.route(`**/api/maintenance-issues/${f.issue.id}`, (route) =>
    route.fulfill({
      status: 503,
      json: { detail: { code: "maintenance_unavailable", message: "Current issue unavailable" } },
    }),
  );
  await row.click();
  await expect(page.getByRole("alert")).toContainText("Current issue unavailable");
  await expect(page.getByText("Actions", { exact: true })).toHaveCount(0);
  await page
    .locator(".workspace-toolbar")
    .getByRole("link", {
      name: /^← Back to (Home|Needs action|Waiting|Upcoming|Calendar and appointments|Information review|Property status)$/,
      exact: true,
    })
    .click();
  await expect(page.getByRole("link", { name: new RegExp(f.issue.summary) })).toBeVisible();
});

test("Home snapshot opens the correct adjusted rent period and matches Finance balances", async ({
  page,
  request,
}) => {
  const { home, lease, today, expectation, schedule } = await rentFixture(request, 1);
  const settled = schedule.items[1];
  const credit = await post<Schema["ExpectationMutationResponse"]>(
    request,
    `/api/rent-expectations/${expectation.id}/adjustments`,
    {
      expectedRevision: schedule.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      adjustmentKind: "credit",
      category: "concession",
      amountMinor: 15000,
      effectiveOn: today,
      reason: "Recorded rent concession",
    },
  );
  const receipt = await post<Schema["app__modules__finance__api__router__ReceiptMutationResponse"]>(
    request,
    "/api/rent-receipts",
    {
      expectedRevision: credit.rentLedgerRevision,
      idempotencyKey: crypto.randomUUID(),
      leaseId: lease.id,
      receivedOn: today,
      amountMinor: 25000 + settled.outstandingAmountMinor,
      currencyCode: "USD",
      paymentMethodKind: "cash",
      allocations: [
        { expectationId: expectation.id, amountMinor: 25000 },
        { expectationId: settled.id, amountMinor: settled.outstandingAmountMinor },
      ],
    },
  );
  const propertyQuery = `propertyId=${home.id}`;
  const snapshot = await get<Schema["HomeResponse"]>(
    request,
    `/api/operator/home?${propertyQuery}&fromOn=${today}&throughOn=${today}`,
  );
  expect(snapshot.money.status).toBe("available");
  expect(snapshot.informationReview.status).toBe("available");
  if (snapshot.needsAction.status !== "available") throw new Error("Rent fixture is unavailable");
  const rows = snapshot.needsAction.items.filter(
    ({ source }) => source.kind === "rent_expectation",
  );
  expect(rows.map(({ source, outstandingMinor }) => [source.id, outstandingMinor])).toEqual([
    [expectation.id, 60000],
  ]);
  const totals = await get<Schema["OutstandingTotalsResponse"]>(
    request,
    `/api/money/outstanding-totals?propertyIds=${home.id}`,
  );
  expect(totals.balances.overdue).toEqual({ amount: "600.00", count: 1 });

  await page.goto(`/home?${propertyQuery}&fromOn=${today}&throughOn=${today}`);
  const card = page.locator(".home-rent-balances");
  const rent = card.getByRole("link", { name: /Record payment/ });
  await expect(card).toContainText("USD 600.00");
  const loaded = page.waitForResponse(
    (response) => new URL(response.url()).pathname === `/api/rent-expectations/${expectation.id}`,
  );
  await rent.click();
  const result = await loaded;
  expect(result.ok(), await result.text()).toBe(true);
  expect(await result.json()).toMatchObject({
    id: expectation.id,
    propertyId: home.id,
    netExpectedAmountMinor: 85000,
    receivedAmountMinor: 25000,
    outstandingAmountMinor: 60000,
  });
  await expect(page.getByRole("region", { name: "Rent balance", exact: true })).toContainText(
    "USD 600.00",
  );

  await expect(page.getByRole("link", { name: "← Back to Home", exact: true })).toHaveCount(1);
  await page.locator(".workspace-toolbar").getByRole("link", { name: "← Back to Home" }).click();
  await expect(rent).toBeVisible();
  const operating = formatUsd((receipt.amountMinor / 100).toFixed(2));
  await page
    .getByRole("region", { name: "Money snapshot", exact: true })
    .getByRole("link", { name: /View Operating receipts sources/ })
    .click();
  const reporting = page.getByRole("region", { name: "Money reporting", exact: true });
  await expect(reporting.getByRole("status").filter({ hasText: /source record/ })).toHaveText(
    `1 source record · Total ${operating}`,
  );
  await reporting.locator(`a[href="/money?record=receipt&id=${receipt.id}"]`).click();
  await expect(page).toHaveURL(new RegExp(`record=receipt&id=${receipt.id}`));
  const allocations = page.getByRole("table", { name: "Rent allocations", exact: true });
  await expect(
    allocations.locator(`a[href="/money?record=expectation&id=${expectation.id}"]`),
  ).toBeVisible();
  await expect(
    allocations.locator(`a[href="/money?record=expectation&id=${settled.id}"]`),
  ).toBeVisible();
});

test("Home payment uses current allocations and an interrupted response reconciles exactly one receipt", async ({
  page,
  request,
}) => {
  const f = await rentFixture(request, 1);
  await page.goto(`/home/collections/needs_action?propertyId=${f.home.id}`);
  const response = await get<Schema["CollectionResponse"]>(
    request,
    `/api/operator/home/items?collection=needs_action&propertyId=${f.home.id}`,
  );
  if (response.result.status !== "available") throw new Error("Unavailable source fixture");
  const row = response.result.items.find((item) => item.source.id === f.expectation.id);
  expect(row?.source.kind).toBe("rent_expectation");
  await page
    .getByRole("link", { name: /Record payment/ })
    .and(page.locator(`[href="/money?record=expectation&id=${f.expectation.id}"]`))
    .click();
  await page
    .getByRole("navigation", { name: "Rent ledger actions" })
    .getByRole("button", { name: "Record payment", exact: true })
    .click();
  await page.getByLabel("Received on (required)").fill(f.today);
  await page.getByLabel("Payment method kind (required)").selectOption("cash");
  let calls = 0;
  await page.route("**/api/rent-receipts", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    calls += 1;
    const result = await route.fetch();
    expect(result.ok(), await result.text()).toBe(true);
    await route.abort();
  });
  await page.getByRole("button", { name: "Record rent receipt", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const receipts = await get<Schema["ReceiptPageResponse"]>(
    request,
    `/api/rent-receipts?leaseId=${f.lease.id}`,
  );
  expect(receipts.items).toHaveLength(1);
  expect(receipts.items[0].allocations[0].expectationId).toBe(f.expectation.id);
  expect(calls).toBe(1);
  await expect(
    page.locator(".workspace-toolbar").getByRole("link", {
      name: /^← Back to (Home|Needs action|Waiting|Upcoming|Calendar and appointments|Information review|Property status)$/,
      exact: true,
    }),
  ).toBeVisible();
});

test("Home Owner review actions persist independently of Finance and linked follow-up Tasks", async ({
  page,
  request,
}) => {
  const f = await rentFixture(request);
  const report = await post<Schema["OwnerRentReportMutationResponse"]>(
    request,
    "/api/owner-rent-reports",
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseId: f.lease.id,
      ownerPartyId: f.home.ownerships[0].partyId,
      receivedOn: f.today,
      amountMinor: 12345,
      paymentMethodKind: "cash",
      reportedAtUtc: new Date().toISOString(),
    },
  );
  const concern = await post<Schema["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: f.home.ownerships[0].partyId,
    propertyId: f.home.id,
    concernType: "general_rental",
    summary: `Home concern ${crypto.randomUUID()}`,
    description: "Review the Owner claim",
    raisedAtUtc: f.home.asOf,
  });
  await page.goto(`/home/collections/needs_action?propertyId=${f.home.id}`);
  await page.getByRole("link", { name: new RegExp(concern.summary) }).click();
  await page.getByRole("link", { name: "Add follow-up task", exact: true }).click();
  await page.getByLabel("Title (required)").fill("Review Owner request");
  await save(page, "Add follow-up task");
  const current = await get<Schema["ConcernResponse"]>(
    request,
    `/api/owner-concerns/${concern.id}`,
  );
  expect(current.status).toBe("open");
  expect(current.followUpTasks).toHaveLength(1);
  await page
    .locator(".workspace-toolbar")
    .getByRole("link", {
      name: /^← Back to (Home|Needs action|Waiting|Upcoming|Calendar and appointments|Information review|Property status)$/,
      exact: true,
    })
    .click();
  const rows = await get<Schema["CollectionResponse"]>(
    request,
    `/api/operator/home/items?collection=needs_action&propertyId=${f.home.id}`,
  );
  if (rows.result.status !== "available") throw new Error("Unavailable source fixture");
  const row = rows.result.items.find((item) => item.source.id === report.id)!;
  await page.getByRole("link", { name: new RegExp(row.title) }).click();
  await action(page, "Reject owner rent report");
  await page.getByLabel("Reason (required)").fill("Owner withdrew this claim");
  await page.getByLabel("I confirm this action").check();
  await save(page, "Reject owner rent report");
  const rejected = await get<Schema["OwnerRentReportResponse"]>(
    request,
    `/api/owner-rent-reports/${report.id}`,
  );
  expect(rejected.status).toBe("rejected");
  expect(
    (await get<Schema["ReceiptPageResponse"]>(request, `/api/rent-receipts?leaseId=${f.lease.id}`))
      .items,
  ).toHaveLength(0);
});
