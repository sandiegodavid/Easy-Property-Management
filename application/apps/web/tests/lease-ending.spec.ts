import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";

type Schemas = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

async function createExecutedLease(request: APIRequestContext) {
  const propertyResponse = await request.post("/api/properties", {
    data: {
      displayName: `Lease Ending Property ${crypto.randomUUID().slice(0, 8)}`,
      addressLine1: "42 Oak Avenue",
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
  expect(propertyResponse.status(), await propertyResponse.text()).toBe(201);
  const property = (await propertyResponse.json()) as Schemas["PropertyMutationResponse"];

  const tenantResponse = await request.post("/api/tenants", {
    data: {
      partyKind: "individual",
      displayName: `Lease Ending Tenant ${crypto.randomUUID().slice(0, 8)}`,
      officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "1234" }],
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(tenantResponse.status(), await tenantResponse.text()).toBe(201);
  const tenant = (await tenantResponse.json()) as Schemas["TenantMutationResponse"];

  // Start from day 0, create & execute a 12-month fixed-term lease, then advance 1 year to lease end.
  const startClock = await request.post("/__test__/lease-clock", { data: { days: 0 } });
  expect(startClock.ok(), await startClock.text()).toBe(true);
  const startsOn = ((await startClock.json()) as { effectiveOn: string }).effectiveOn;
  const endsOn = new Date(Date.parse(`${startsOn}T12:00:00Z`) + 365 * 86400000)
    .toISOString()
    .slice(0, 10);

  const created = await request.post("/api/leases", {
    data: {
      expectedLeaseRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      spaceId: property.spaces[0].id,
      leaseKind: "residential",
      contractStartsOn: startsOn,
      contractEndsOn: endsOn,
      occupancyStartsOn: startsOn,
      initialTerm: {
        baseRentMinor: 200000,
        currencyCode: "USD",
        paymentFrequency: "monthly",
        paymentDueDay: 1,
        agreedSecurityDepositMinor: 200000,
      },
      participants: [
        {
          tenantPartyId: tenant.id,
          participantRole: "primary_tenant",
        },
      ],
    },
  });
  expect(created.status(), await created.text()).toBe(201);
  const lease = (await created.json()) as Schemas["LeaseMutationResponse"];

  const executed = await request.post(`/api/leases/${lease.id}/execute`, {
    data: {
      expectedLeaseRevision: lease.leaseRevision,
      expectedRevision: property.spaces[0].revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
      executedOn: startsOn,
    },
  });
  expect(executed.status(), await executed.text()).toBe(200);
  const executedLease = (await executed.json()) as Schemas["TimelineLeaseResponse"];

  // Advance clock 1 full year so the lease start date is 12 months in the past at move-out.
  const endClock = await request.post("/__test__/lease-clock", { data: { days: 365 } });
  expect(endClock.ok(), await endClock.text()).toBe(true);
  const moveOutOn = ((await endClock.json()) as { effectiveOn: string }).effectiveOn;

  return {
    property,
    spaceId: property.spaces[0].id,
    tenant,
    lease: executedLease,
    startsOn,
    endsOn,
    moveOutOn,
  };
}

async function submitForm(page: Page) {
  await page
    .getByRole("group", { name: "Form actions", exact: true })
    .locator('button[type="submit"]')
    .click();
}

test("ends an executed lease through the UI and updates lease, occupancy, and follow-up actions", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  const moveOutOn = f.moveOutOn;

  await page.goto(`/leases/${f.lease.id}`);
  const workspace = page.getByRole("region", { name: "Lease workspace", exact: true });
  await expect(workspace).toContainText("Signed");

  const endingSection = workspace.getByRole("region", {
    name: "Move-out and lease ending",
    exact: true,
  });
  await expect(endingSection.getByRole("heading", { name: "Lease ending" })).toBeVisible();
  await endingSection.getByRole("link", { name: "Record lease end", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`workflow=lease\\.end.*target=${f.lease.id}`));

  // Unchecked confirmation must block submission.
  await page.getByLabel("Actual move out on (required)").fill(moveOutOn);
  await submitForm(page);
  await expect(page.getByRole("alert")).toBeVisible();

  // Confirm and submit lease ending.
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();

  // Verify updated Lease page state.
  await page.goto(`/leases/${f.lease.id}`);
  await expect(workspace).toContainText("Ended");
  await expect(endingSection.getByRole("heading", { name: "Move-out recorded" })).toBeVisible();
  await expect(
    endingSection.getByText("No deposit account has been set up for this lease."),
  ).toBeVisible();
  const createdAccount = await request.post(`/api/leases/${f.lease.id}/security-deposit`, {
    data: {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      leaseTermId: f.lease.terms[0].id,
    },
  });
  expect(createdAccount.ok(), await createdAccount.text()).toBeTruthy();
  const account = (await createdAccount.json()) as Schemas["DepositMutationResponse"];
  await page.reload();
  await endingSection.getByRole("link", { name: "View deposit account", exact: true }).click();
  await expect(page).toHaveURL(`/money?record=deposit&id=${account.id}`);
  await expect(
    page.getByRole("button", { name: "Prepare deposit settlement", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: /Back to .*lease/i }).click();
  await expect(
    endingSection.getByRole("link", { name: "View deposit account", exact: true }),
  ).toBeFocused();
  const accountRoute = `**/api/leases/${f.lease.id}/security-deposit`;
  await page.route(accountRoute, (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  );
  await page.reload();
  await expect(endingSection.getByRole("alert")).toContainText(
    "The deposit account is unavailable.",
  );
  await page.unroute(accountRoute);
  await endingSection.getByRole("button", { name: "Retry deposit account" }).click();
  await expect(
    endingSection.getByRole("link", { name: "View deposit account", exact: true }),
  ).toBeVisible();

  const prepared = await request.post(`/api/security-deposits/${account.id}/settlements`, {
    data: {
      expectedRevision: account.depositAccountRevision,
      idempotencyKey: crypto.randomUUID(),
      settlementDueOn: moveOutOn,
    },
  });
  expect(prepared.ok(), await prepared.text()).toBeTruthy();
  const settlement = (await prepared.json()) as Schemas["SettlementMutationResponse"];
  await page.reload();
  await endingSection.getByRole("link", { name: "Review deposit settlement", exact: true }).click();
  await expect(page).toHaveURL(`/money?record=settlement&id=${settlement.id}`);
  await expect(page.getByRole("heading", { name: "Proposed refund", exact: true })).toBeVisible();
  await page.getByRole("link", { name: /Back to .*lease/i }).click();
  await expect(
    endingSection.getByRole("link", { name: "Review deposit settlement", exact: true }),
  ).toBeFocused();
  await expect(
    endingSection.getByRole("link", { name: "Record lease end", exact: true }),
  ).toHaveCount(0);
  await expect(
    workspace.getByRole("link", { name: "Start move-out inspection", exact: true }),
  ).toBeVisible();

  // Verify persisted lease and space occupancy state via API.
  const leaseAfter = await request.get(`/api/leases/${f.lease.id}`);
  expect(leaseAfter.ok()).toBe(true);
  const leaseData = (await leaseAfter.json()) as Schemas["LeaseResponse"];
  expect(leaseData.status).toBe("ended");
  expect(leaseData.actualMoveOutOn).toBe(moveOutOn);

  const spaceAfter = await request.get(`/api/spaces/${f.spaceId}/status`);
  expect(spaceAfter.ok()).toBe(true);
  const spaceData = (await spaceAfter.json()) as Schemas["SpaceStatusResponse"];
  expect(
    spaceData.currentOccupancy.occupancyStatus === "vacant" ||
      spaceData.scheduledOccupancy?.occupancyStatus === "vacant",
  ).toBe(true);
});

test("rejects ending a lease with a move-out date before occupancy starts", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  const beforeStart = new Date(Date.parse(`${f.startsOn}T12:00:00Z`) - 86400000)
    .toISOString()
    .slice(0, 10);

  await page.goto(`/leasing?workflow=lease.end&target=${f.lease.id}`);
  await page.getByLabel("Actual move out on (required)").fill(beforeStart);
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await submitForm(page);

  await expect(page.getByRole("alert")).toBeVisible();

  const leaseAfter = await request.get(`/api/leases/${f.lease.id}`);
  expect(leaseAfter.ok()).toBe(true);
  const leaseData = (await leaseAfter.json()) as Schemas["LeaseResponse"];
  expect(leaseData.status).toBe("executed");
});

test("replaying lease.end with the same idempotency key returns the same ended lease", async ({
  request,
}) => {
  const f = await createExecutedLease(request);
  const moveOutOn = f.moveOutOn;

  const spaceBefore = (await (
    await request.get(`/api/spaces/${f.spaceId}/status`)
  ).json()) as Schemas["SpaceStatusResponse"];
  const leaseBefore = (await (
    await request.get(`/api/leases/${f.lease.id}`)
  ).json()) as Schemas["LeaseResponse"];

  const idempotencyKey = crypto.randomUUID();
  const payload = {
    expectedLeaseRevision: leaseBefore.leaseRevision,
    expectedRevision: spaceBefore.revision,
    idempotencyKey,
    confirmed: true,
    actualMoveOutOn: moveOutOn,
  };

  const first = await request.post(`/api/leases/${f.lease.id}/end`, { data: payload });
  expect(first.status(), await first.text()).toBe(200);
  const firstBody = (await first.json()) as Schemas["TimelineLeaseResponse"];
  expect(firstBody.status).toBe("ended");

  const replay = await request.post(`/api/leases/${f.lease.id}/end`, { data: payload });
  expect(replay.status(), await replay.text()).toBe(200);
  const replayBody = (await replay.json()) as Schemas["TimelineLeaseResponse"];
  expect(replayBody.id).toBe(firstBody.id);
  expect(replayBody.status).toBe("ended");
  expect(replayBody.actualMoveOutOn).toBe(moveOutOn);
});
