import { expect, test, type APIRequestContext, type Page } from "@playwright/test";
import type { components } from "@epm/contracts/generated";

type Schemas = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });

async function createExecutedLease(
  request: APIRequestContext,
  fixedTerm = true,
  termClauses: Record<string, unknown> = {},
) {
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
      ...(fixedTerm ? { contractEndsOn: endsOn } : {}),
      occupancyStartsOn: startsOn,
      initialTerm: {
        baseRentMinor: 200000,
        currencyCode: "USD",
        paymentFrequency: "monthly",
        paymentDueDay: 1,
        agreedSecurityDepositMinor: 200000,
        ...termClauses,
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

test("records early move-out through the UI without changing rent or ending the lease", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  const earlyDate = new Date(Date.parse(`${f.startsOn}T12:00:00Z`) + 30 * 86400000)
    .toISOString()
    .slice(0, 10);
  const trackingStart = new Date(`${f.startsOn}T12:00:00Z`);
  trackingStart.setUTCDate(1);
  trackingStart.setUTCMonth(trackingStart.getUTCMonth() + 1);
  const preview = async () => {
    const response = await request.post(`/api/leases/${f.lease.id}/rent-expectations/preview`, {
      data: {
        leaseTermId: f.lease.terms[0].id,
        trackingStartsOn: trackingStart.toISOString().slice(0, 10),
        scheduleAnchorOn: trackingStart.toISOString().slice(0, 10),
        throughOn: f.endsOn,
      },
    });
    expect(response.status(), await response.text()).toBe(200);
    return (await response.json()) as Schemas["SchedulePreviewResponse"];
  };
  const originalRent = await preview();

  await page.goto(`/leases/${f.lease.id}`);
  const ending = page.getByRole("region", { name: "Move-out and lease ending", exact: true });
  await ending.getByRole("link", { name: "Record early move-out", exact: true }).click();
  await page.getByLabel("First vacant day (required)").fill(earlyDate);
  await page.getByLabel("I confirm the tenant has moved out and the rental was vacant").check();
  await submitForm(page);
  await expect(page.getByText("Early move-out recorded", { exact: true })).toBeVisible();
  await page.goto(`/leases/${f.lease.id}`);
  await expect(ending).toContainText("The lease is still signed");
  await expect(ending.getByRole("link", { name: "Review termination", exact: true })).toBeVisible();
  await expect(
    ending.getByRole("link", { name: "Record early move-out", exact: true }),
  ).toHaveCount(0);

  const lease = (await (
    await request.get(`/api/leases/${f.lease.id}`)
  ).json()) as Schemas["LeaseResponse"];
  const readiness = (await (
    await request.get(`/api/leases/${f.lease.id}/action-readiness`)
  ).json()) as Schemas["LeaseActionReadiness"];
  expect(lease.status).toBe("executed");
  expect(lease.contractEndsOn).toBe(f.endsOn);
  expect(readiness.earlyMoveOutOn).toBe(earlyDate);
  expect(await preview()).toEqual(originalRent);
});

test("accepts a replacement agreement and records rescission in the operator workflow", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  let revision = f.lease.leaseRevision;
  async function saveCase(path: string, payload: Record<string, unknown>) {
    const response = await request.post(path, {
      data: { ...payload, expectedLeaseRevision: revision, idempotencyKey: crypto.randomUUID() },
    });
    expect(response.ok(), await response.text()).toBeTruthy();
    const result = (await response.json()) as Schemas["TerminationCaseMutationResponse"];
    revision = result.leaseRevision;
    return result;
  }
  const termCase = await saveCase(`/api/leases/${f.lease.id}/termination-cases`, {
    reason: "mutual",
    noticeReceivedOn: f.startsOn,
    requestedTerminationOn: f.moveOutOn,
    expectedMoveOutOn: f.moveOutOn,
  });
  const endpoint = `/api/termination-cases/${termCase.id}`;
  const proposed = await saveCase(`${endpoint}/proposals`, {
    proposedTerminationOn: f.moveOutOn,
    expectedMoveOutOn: f.moveOutOn,
  });
  await saveCase(`${endpoint}/accept`, {
    proposalId: proposed.proposals[0].id,
    acceptedOn: f.moveOutOn,
    confirmed: true,
  });
  await page.goto(`/leases/${f.lease.id}`);
  const nextAction = page.getByRole("region", { name: "Next action", exact: true });
  await expect(nextAction).toContainText("Review scheduled move-out");
  await expect(nextAction.getByRole("link", { name: "Go to termination" })).toHaveAttribute(
    "href",
    `/leases/${f.lease.id}#lease-termination-${termCase.id}`,
  );
  const replacement = await saveCase(`${endpoint}/proposals`, {
    proposedTerminationOn: f.moveOutOn,
    expectedMoveOutOn: f.moveOutOn,
    rentResponsibilityEndsOn: f.moveOutOn,
    responseDueOn: new Date(Date.parse(f.moveOutOn) - 86400000).toISOString().slice(0, 10),
  });
  const replacementId = replacement.proposals.find((item) => item.status === "open")!.id;
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Accept replacement agreement", exact: true }).click();
  await page.getByLabel("Accepted on (required)").fill(f.moveOutOn);
  await expect(page.getByText(/The response deadline was/)).toBeVisible();
  await page.getByLabel("I confirm the agreement was accepted after the response deadline").check();
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const casesResponse = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  expect(casesResponse.ok(), await casesResponse.text()).toBeTruthy();
  const cases = (await casesResponse.json()) as Schemas["TerminationCaseResponse"][];
  expect(
    cases
      .find((item) => item.id === termCase.id)
      ?.proposals.find((proposal) => proposal.status === "accepted")?.id,
  ).toBe(replacementId);

  revision = cases.find((item) => item.id === termCase.id)!.leaseRevision;
  await saveCase(`${endpoint}/proposals`, {
    proposedTerminationOn: f.moveOutOn,
    expectedMoveOutOn: f.moveOutOn,
  });
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Withdraw replacement proposal", exact: true }).click();
  await page
    .getByLabel("Reason the replacement was withdrawn")
    .fill("Keep the accepted agreement.");
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Replacement proposal withdrawn" })).toBeVisible();
  const afterWithdrawal = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  const current = ((await afterWithdrawal.json()) as Schemas["TerminationCaseResponse"][]).find(
    (item) => item.id === termCase.id,
  );
  expect(current?.proposals.find((proposal) => proposal.status === "accepted")?.id).toBe(
    replacementId,
  );
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Record rescission", exact: true }).click();
  await page
    .getByLabel("Reason the agreement was rescinded")
    .fill("The parties agreed to keep the lease.");
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Rescission recorded", exact: true }),
  ).toBeVisible();
  await page.goto(`/leases/${f.lease.id}`);
  await expect(page.getByRole("link", { name: "Record lease end", exact: true })).toBeVisible();
});

test("blocks an invalid termination fee and offers only valid review choices on a narrow screen", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  await page.setViewportSize({ width: 390, height: 844 });
  const early = new Date(Date.parse(f.moveOutOn) - 30 * 86400000).toISOString().slice(0, 10);
  const response = await request.post(`/api/leases/${f.lease.id}/termination-cases`, {
    data: {
      reason: "mutual",
      noticeReceivedOn: f.startsOn,
      requestedTerminationOn: early,
      expectedMoveOutOn: early,
      expectedLeaseRevision: f.lease.leaseRevision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(response.status(), await response.text()).toBe(201);
  const item = (await response.json()) as Schemas["TerminationCaseMutationResponse"];
  await page.goto(`/leases/${f.lease.id}`);
  const add = page.getByRole("button", { name: "Add termination proposal", exact: true });
  await add.focus();
  await page.keyboard.press("Enter");
  const fee = page.getByLabel("Termination fee (USD)", { exact: true });
  await fee.fill("250.00");
  await fee.fill("oops");
  await fee.press("Tab");
  await expect(fee).toHaveAttribute("aria-invalid", "true");
  await submitForm(page);
  await expect(
    page.getByText("Enter a valid termination fee in USD or leave it blank."),
  ).toBeVisible();
  const before = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  expect(((await before.json()) as Schemas["TerminationCaseResponse"][])[0].proposals).toHaveLength(
    0,
  );
  await fee.fill("100.25");
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Termination proposal recorded" })).toBeVisible();
  const after = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  expect(
    ((await after.json()) as Schemas["TerminationCaseResponse"][])[0].proposals[0]
      .terminationFeeMinor,
  ).toBe(10025);
  await page.getByRole("link", { name: "Back to termination requests" }).click();
  await expect(page.getByRole("link", { name: "Mark under review", exact: true })).toHaveCount(0);
  await page.getByRole("link", { name: "Decline request", exact: true }).click();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Termination request declined" })).toBeVisible();
  const closed = await request.get(`/api/leases/${f.lease.id}/termination-cases`);
  expect(
    ((await closed.json()) as Schemas["TerminationCaseResponse"][]).find(
      (entry) => entry.id === item.id,
    )?.proposals[0].status,
  ).toBe("rejected");
});

test("corrects and removes early vacancy while the lease is still signed", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  const early = new Date(Date.parse(f.moveOutOn) - 34 * 86400000).toISOString().slice(0, 10);
  const corrected = new Date(Date.parse(f.moveOutOn) - 32 * 86400000).toISOString().slice(0, 10);
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Record early move-out", exact: true }).click();
  await page.getByLabel("First vacant day (required)").fill(early);
  await page.getByLabel("I confirm the tenant has moved out and the rental was vacant").check();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Early move-out recorded" })).toBeVisible();
  await page.getByRole("link", { name: "View lease", exact: true }).click();
  await page.getByRole("button", { name: "Correct move-out date", exact: true }).click();
  await page.getByLabel("Corrected first vacant day (required)").fill(corrected);
  await page.getByLabel("Reason (required)").fill("Correct the date in the file.");
  await page.getByLabel("I confirm the corrected vacancy date").check();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Move-out date corrected" })).toBeVisible();
  await page.getByRole("link", { name: "Review move-out", exact: true }).click();
  await page.getByRole("button", { name: "Correct move-out date", exact: true }).click();
  await expect(page.getByLabel("Corrected first vacant day (required)")).toHaveValue(corrected);
  await page.getByLabel("The rental never became vacant").check();
  await page.getByLabel("Reason (required)").fill("The tenant did not leave.");
  await page.getByLabel("I confirm the rental stayed occupied").check();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Early vacancy removed" })).toBeVisible();
  const readiness = await request.get(`/api/leases/${f.lease.id}/action-readiness`);
  expect(await readiness.json()).toMatchObject({ earlyMoveOutOn: null });
});

test("completes open-ended termination using the recorded first vacant day", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request, false);
  const daysBeforeToday = (days: number) =>
    new Date(Date.parse(f.moveOutOn) - days * 86400000).toISOString().slice(0, 10);
  const vacantOn = daysBeforeToday(90);
  const agreedOn = daysBeforeToday(30);
  const leaseUrl = `/api/leases/${f.lease.id}`;
  let revision = f.lease.leaseRevision;
  async function write(path: string, data: Record<string, unknown>, expectedStatus: number) {
    const response = await request.post(path, {
      data: { ...data, expectedLeaseRevision: revision, idempotencyKey: crypto.randomUUID() },
    });
    expect(response.status(), await response.text()).toBe(expectedStatus);
    return response;
  }
  const space = await request.get(`/api/spaces/${f.spaceId}/status`);
  const expectedRevision = ((await space.json()) as Schemas["SpaceStatusResponse"]).revision;
  await write(
    `${leaseUrl}/early-move-out`,
    { actualMoveOutOn: f.startsOn, expectedRevision, confirmed: true },
    400,
  );
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("link", { name: "Record early move-out", exact: true }).click();
  await page.getByLabel("First vacant day (required)").fill(vacantOn);
  await page.getByLabel("I confirm the tenant has moved out and the rental was vacant").check();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Early move-out recorded" })).toBeVisible();
  const current = await request.get(leaseUrl);
  revision = ((await current.json()) as Schemas["LeaseResponse"]).leaseRevision;
  const requestResult = await write(
    `${leaseUrl}/termination-cases`,
    {
      reason: "mutual",
      noticeReceivedOn: f.startsOn,
      requestedTerminationOn: agreedOn,
      expectedMoveOutOn: vacantOn,
    },
    201,
  );
  const item = (await requestResult.json()) as Schemas["TerminationCaseMutationResponse"];
  revision = item.leaseRevision;
  const caseUrl = `/api/termination-cases/${item.id}`;
  const proposalResult = await write(
    `${caseUrl}/proposals`,
    {
      proposedTerminationOn: agreedOn,
      expectedMoveOutOn: vacantOn,
    },
    201,
  );
  const proposal = (await proposalResult.json()) as Schemas["TerminationCaseMutationResponse"];
  revision = proposal.leaseRevision;
  await write(
    `${caseUrl}/accept`,
    {
      proposalId: proposal.proposals[0].id,
      acceptedOn: agreedOn,
      confirmed: true,
    },
    200,
  );
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Complete termination", exact: true }).click();
  await expect(page.getByLabel("Move-out / first vacant date (required)")).toHaveCount(0);
  await expect(page.getByText(/Use the recorded first vacant day/)).toBeVisible();
  await page
    .getByLabel("I confirm the tenant has moved out and the termination is complete")
    .check();
  await submitForm(page);
  await expect(page.getByRole("heading", { name: "Early termination completed" })).toBeVisible();
  const closed = await request.get(leaseUrl);
  expect(await closed.json()).toMatchObject({ status: "terminated", actualMoveOutOn: vacantOn });
  await page.getByRole("link", { name: "Review move-out", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Move-out recorded" })).toBeVisible();
  const handoff = page.getByRole("region", { name: "Move-out and lease ending" });
  await expect(
    handoff.getByRole("link", { name: "Review final rent", exact: true }),
  ).toHaveAttribute("href", `/money?tab=rent&leaseId=${f.lease.id}`);
  await handoff.getByRole("link", { name: "View inspections", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Start move-out inspection", exact: true }),
  ).toBeVisible();
  await expect(
    handoff.getByRole("link", { name: "Record deposit payment", exact: true }),
  ).toBeVisible();
});

test("corrects a recorded move-out date through the operator workflow", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  const ended = await request.post(`/api/leases/${f.lease.id}/end`, {
    data: {
      actualMoveOutOn: f.moveOutOn,
      expectedLeaseRevision: f.lease.leaseRevision,
      expectedRevision: f.lease.revision,
      confirmed: true,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(ended.ok(), await ended.text()).toBeTruthy();
  const clock = await request.post("/__test__/lease-clock", { data: { days: 366 } });
  const correctedDate = ((await clock.json()) as { effectiveOn: string }).effectiveOn;
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByRole("button", { name: "Correct move-out date", exact: true }).click();
  await page.getByLabel("Corrected first vacant day (required)").fill(correctedDate);
  await page.getByLabel("Reason (required)").fill("Verified the key return and vacancy date.");
  await page.getByLabel("I confirm the corrected vacancy date").check();
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const corrected = (await (
    await request.get(`/api/leases/${f.lease.id}`)
  ).json()) as Schemas["LeaseResponse"];
  expect(corrected.actualMoveOutOn).toBe(correctedDate);
  expect(corrected.contractEndsOn).toBe(f.endsOn);
  expect(corrected.status).toBe("ended");
});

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
  await page.getByLabel("Move-out / first vacant date (required)").fill(moveOutOn);
  await submitForm(page);
  await expect(page.getByRole("alert")).toBeVisible();

  // Confirm and submit lease ending.
  await page
    .getByLabel("I confirm the tenant has moved out and the lease has ended", { exact: true })
    .check();
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();

  // Verify updated Lease page state.
  await page.goto(`/leases/${f.lease.id}`);
  await expect(workspace).toContainText("Ended");
  await expect(endingSection.getByRole("heading", { name: "Move-out recorded" })).toBeVisible();
  await expect(endingSection.getByText("No security deposit payment recorded yet.")).toBeVisible();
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
  await endingSection.getByRole("link", { name: "View security deposit", exact: true }).click();
  await expect(page).toHaveURL(`/money?record=deposit&id=${account.id}`);
  await expect(
    page.getByRole("button", { name: "Prepare deposit settlement", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: /Back to .*lease/i }).click();
  await expect(
    endingSection.getByRole("link", { name: "View security deposit", exact: true }),
  ).toBeFocused();
  const accountRoute = `**/api/leases/${f.lease.id}/exit-review?*`;
  await page.route(accountRoute, (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  );
  await page.reload();
  await expect(endingSection.getByRole("alert")).toContainText(
    "The move-out Finance review is unavailable.",
  );
  await page.unroute(accountRoute);
  await endingSection.getByRole("button", { name: "Retry Finance review" }).click();
  await expect(
    endingSection.getByRole("link", { name: "View security deposit", exact: true }),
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

test("an early deposit settlement draft stays editable and approvable after lease ending", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request);
  async function write<T>(path: string, input: Record<string, unknown>) {
    const response = await request.post(path, {
      data: { ...input, idempotencyKey: crypto.randomUUID() },
    });
    expect(response.ok(), await response.text()).toBe(true);
    return (await response.json()) as T;
  }
  const account = await write<Schemas["DepositMutationResponse"]>(
    `/api/leases/${f.lease.id}/security-deposit`,
    {
      leaseTermId: f.lease.terms[0].id,
      expectedRevision: 0,
    },
  );
  const receipt = await write<
    Schemas["app__modules__finance__api__deposit_router__ReceiptMutationResponse"]
  >(`/api/security-deposits/${account.id}/receipts`, {
    expectedRevision: account.depositAccountRevision,
    receivedOn: f.startsOn,
    amount: "400.00",
    currencyCode: "USD",
    receivedByKind: "local_operator",
  });
  const draft = await write<Schemas["SettlementMutationResponse"]>(
    `/api/security-deposits/${account.id}/settlements`,
    {
      expectedRevision: receipt.depositAccountRevision,
      settlementDueOn: f.moveOutOn,
      eligibilityOverrideConfirmed: true,
      eligibilityOverrideReason: "Prepared ahead of move-out",
    },
  );
  await write(`/api/leases/${f.lease.id}/end`, {
    actualMoveOutOn: f.moveOutOn,
    expectedLeaseRevision: f.lease.leaseRevision,
    expectedRevision: f.lease.revision,
    confirmed: true,
  });
  await page.goto(`/leases/${f.lease.id}`);
  await expect(
    page.getByRole("link", { name: "Recorded deposit receipts", exact: true }),
  ).toHaveAttribute("href", `/money?record=deposit&id=${account.id}`);
  await expect(page.getByRole("link", { name: "Deposit settlement", exact: true })).toHaveAttribute(
    "href",
    `/money?record=settlement&id=${draft.id}`,
  );
  await expect(
    page.getByRole("button", { name: "Correct move-out date", exact: true }),
  ).toHaveCount(0);
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await page.getByRole("button", { name: "Edit deposit settlement", exact: true }).click();
  await page.getByLabel("Review notes", { exact: true }).fill("Reviewed after move-out");
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await page.getByRole("button", { name: "Approve deposit settlement", exact: true }).click();
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await submitForm(page);
  await expect(
    page.getByRole("heading", { name: "Settlement approved", exact: true }),
  ).toBeVisible();
  const result = await request.get(`/api/security-deposit-settlements/${draft.id}`);
  expect(await result.json()).toMatchObject({
    status: "approved",
    reviewNotes: "Reviewed after move-out",
    eligibilityOverrideReason: "Prepared ahead of move-out",
  });
  await page.goto(`/money?record=settlement&id=${draft.id}`);
  await page.getByText("Preview deposit statement", { exact: true }).click();
  const statement = page.getByRole("region", { name: "Deposit statement preview" });
  await expect(statement).toContainText(f.tenant.displayName);
  await expect(statement).toContainText("No refunds recorded.");
  await expect(statement).toContainText(
    `DS-${draft.id.replaceAll("-", "").slice(0, 12).toUpperCase()}`,
  );
});

test("signed lease clauses drive deposit suggestions while operating notes stay separate", async ({
  page,
  request,
}) => {
  const f = await createExecutedLease(request, true, {
    prorationMethod: "none",
    noticeClause: "Tenant gives 30 days’ notice",
    endOfTermBehavior: "month_to_month",
    depositReturnWindowDays: 21,
    depositInterestRateBasisPoints: 250,
    depositRuleReference: "Lease section 5",
  });
  await page.goto(`/leases/${f.lease.id}`);
  const lease = page.getByRole("region", { name: "Lease workspace" });
  await expect(
    lease.getByRole("heading", {
      name: /^(Dates and occupancy|Lease terms|Proration, notice and deposit rules|Rent and deposit)$/,
    }),
  ).toHaveText([
    "Dates and occupancy",
    "Lease terms",
    "Proration, notice and deposit rules",
    "Rent and deposit",
  ]);
  await expect(page.getByRole("region", { name: "Lease terms", exact: true })).toContainText(
    "No proration",
  );
  await expect(page.getByText("Tenant gives 30 days’ notice", { exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Record operating note", exact: true }).click();
  await page.getByLabel("Category (required)").selectOption("insurance");
  await page.getByLabel("Note (required)").fill("Operator reviewed the insurance certificate.");
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByText("Operating note history", { exact: true }).click();
  await expect(
    page.getByText("Operator reviewed the insurance certificate.", { exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Correct operating note", exact: true }).click();
  await expect(page.getByRole("region", { name: "Original operating note" })).toContainText(
    "Operator reviewed the insurance certificate.",
  );
  await expect(page.getByLabel("Category (required)")).toHaveValue("insurance");
  await expect(page.getByLabel("Note (required)")).toHaveValue(
    "Operator reviewed the insurance certificate.",
  );
  await page.getByLabel("Category (required)").selectOption("insurance");
  await page
    .getByLabel("Note (required)")
    .fill("Operator recorded the corrected insurance review.");
  await page
    .getByLabel("Correction reason")
    .fill("The original note described the wrong document.");
  await submitForm(page);
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await page.goto(`/leases/${f.lease.id}`);
  await page.getByText("Operating note history", { exact: true }).click();
  await expect(page.getByText("Superseded", { exact: true })).toBeVisible();
  await expect(
    page.getByText("Operator recorded the corrected insurance review.", { exact: true }),
  ).toBeVisible();
  const accountResponse = await request.post(`/api/leases/${f.lease.id}/security-deposit`, {
    data: {
      expectedRevision: 0,
      leaseTermId: f.lease.terms[0].id,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(accountResponse.ok(), await accountResponse.text()).toBeTruthy();
  const account = (await accountResponse.json()) as Schemas["DepositMutationResponse"];
  const leaseResponse = await request.get(`/api/leases/${f.lease.id}`);
  const signedLease = (await leaseResponse.json()) as Schemas["LeaseResponse"];
  const end = await request.post(`/api/leases/${signedLease.id}/end`, {
    data: {
      actualMoveOutOn: f.moveOutOn,
      expectedLeaseRevision: signedLease.leaseRevision,
      expectedRevision: f.lease.revision,
      confirmed: true,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(end.ok(), await end.text()).toBeTruthy();
  await page.goto(`/money?workflow=finance.deposit_settlement.create&target=${account.id}`);
  const expectedDeadline = new Date(Date.parse(`${f.moveOutOn}T12:00:00Z`) + 21 * 86_400_000)
    .toISOString()
    .slice(0, 10);
  await expect(page.getByLabel("Settlement deadline (required)")).toHaveValue(expectedDeadline);
  await expect(page.getByLabel("Legal rule reference")).toHaveValue("Lease section 5");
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
  await page.getByLabel("Move-out / first vacant date (required)").fill(beforeStart);
  await page
    .getByLabel("I confirm the tenant has moved out and the lease has ended", { exact: true })
    .check();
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
