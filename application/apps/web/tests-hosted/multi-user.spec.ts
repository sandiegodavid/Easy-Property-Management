import { expect, test, type APIRequestContext, type Page } from "@playwright/test";

const HARNESS_API = "https://127.0.0.1:18751";

type HarnessReady = {
  now: number;
  operatorId: string;
  workspaceId: string;
  members: Record<"primary" | "administrator" | "editor" | "reader", string>;
};

async function switchMember(page: Page, roleOrMemberId: string, nextPath = "/home") {
  await page.goto(
    `/__test__/switch/${encodeURIComponent(roleOrMemberId)}?next=${encodeURIComponent(nextPath)}`,
  );
  await page.waitForLoadState("networkidle");
}

async function fetchStepUpGrant(request: APIRequestContext, challengeId: string): Promise<string> {
  const resp = await request.post(`${HARNESS_API}/__test__/step-up`, {
    data: { challengeId },
  });
  expect(resp.ok()).toBeTruthy();
  const payload = (await resp.json()) as { grant: string };
  expect(payload.grant.length).toBeGreaterThan(16);
  return payload.grant;
}

async function fillPropertyForm(page: Page, displayName: string, addressLine1 = "100 Main St") {
  await page.getByLabel(/Display name/i).fill(displayName);
  await page.getByLabel(/Address line1/i).fill(addressLine1);
  await page.getByRole("textbox", { name: /^City/i }).fill("Seattle");
  await page.getByLabel(/^State$/i).selectOption("WA");
  await page.getByLabel(/Postal code/i).fill("98101");
}

test.describe.serial("SEC-002 live multi-user end-to-end suite", () => {
  test("all four roles enforce boundaries, Reader UX works, and History shows member display names", async ({
    browser,
  }) => {
    // 1. Primary creates a property and verifies History displays "By Primary Owner"
    const primaryCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const primaryPage = await primaryCtx.newPage();
    await switchMember(primaryPage, "primary", "/properties?workflow=portfolio.property.create");
    await fillPropertyForm(primaryPage, "Cedar Ridge");
    await primaryPage.getByRole("button", { name: /^Create property$/i }).click();
    await expect(primaryPage.getByRole("heading", { name: "Property saved" })).toBeVisible();
    await primaryPage.getByRole("link", { name: /^Back to property$/i }).click();
    await expect(primaryPage.getByRole("heading", { name: "Cedar Ridge" })).toBeVisible();
    const cedarUrl = primaryPage.url();
    await primaryPage.locator("summary", { hasText: /^History$/i }).click();
    await expect(primaryPage.getByText(/By Primary Owner/).first()).toBeVisible();
    await primaryCtx.close();

    // 2. Reader sees Read-only badge, zero write/draft controls, clean /properties/new notice,
    // can browse Cedar Ridge, and can save personal preferences
    const readerCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const readerPage = await readerCtx.newPage();
    await switchMember(readerPage, "reader", "/home");
    await expect(readerPage.getByTestId("reader-role-badge").first()).toBeVisible();
    await expect(readerPage.getByRole("link", { name: /Unfinished forms/i })).toHaveCount(0);

    await readerPage.goto("/properties/new");
    await expect(readerPage.getByTestId("read-only-access-notice")).toBeVisible();

    await readerPage.goto(cedarUrl);
    await expect(readerPage.getByRole("heading", { name: "Cedar Ridge" })).toBeVisible();
    await expect(readerPage.getByRole("button", { name: /Add unit|Add space/i })).toHaveCount(0);

    await readerPage.goto("/settings");
    const providersCheckbox = readerPage.getByRole("checkbox", { name: /^Providers$/i });
    await expect(providersCheckbox).toBeChecked();
    await providersCheckbox.uncheck();
    const savePrefsPromise = readerPage.waitForResponse(
      (res) => res.url().endsWith("/api/operator/preferences") && res.request().method() === "PUT",
    );
    await readerPage.getByRole("button", { name: /^Save preferences$/i }).click();
    const savePrefsResp = await savePrefsPromise;
    expect(savePrefsResp.status()).toBe(200);
    await expect(readerPage.getByText("Preferences saved.")).toBeVisible();
    await readerPage.reload();
    await expect(readerPage.getByRole("checkbox", { name: /^Providers$/i })).not.toBeChecked();
    await readerCtx.close();

    // 3. Editor cannot add provider categories; Administrator sees Team invite without Primary Custody or Export
    const editorCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const editorPage = await editorCtx.newPage();
    await switchMember(editorPage, "editor", "/settings/provider-categories");
    await expect(editorPage.getByRole("button", { name: /Add category/i })).toHaveCount(0);
    await editorCtx.close();

    const adminCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const adminPage = await adminCtx.newPage();
    await switchMember(adminPage, "administrator", "/settings");
    await expect(adminPage.getByTestId("hosted-export-section")).toHaveCount(0);
    await adminPage.goto("/settings/team");
    await expect(adminPage.getByTestId("team-invite-form")).toBeVisible();
    await expect(adminPage.getByTestId("team-primary-custody")).toHaveCount(0);
    await expect(adminPage.locator("#invite-role option")).toHaveText(["Editor", "Reader"]);
    await adminCtx.close();
  });

  test("live Editor -> Reader downgrade preserves unsaved input and member-scoped sign-out isolates sessions", async ({
    browser,
    request,
  }) => {
    const ready = (await (
      await request.get(`${HARNESS_API}/__test__/ready`)
    ).json()) as HarnessReady;

    // Context A: Editor starts creating a property (unsubmitted)
    const editorCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const editorPage = await editorCtx.newPage();
    await switchMember(editorPage, "editor", "/properties?workflow=portfolio.property.create");
    const nameInput = editorPage.getByLabel(/Display name/i);
    await fillPropertyForm(editorPage, "Live Downgrade Property", "150 Oak Ave");

    // Context B: Primary downgrades Sam Editor -> Reader
    const primaryCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const primaryPage = await primaryCtx.newPage();
    await switchMember(primaryPage, "primary", "/settings/team");
    const editorRow = primaryPage.getByTestId(`team-member-${ready.members.editor}`);
    await editorRow.locator("summary").click();
    await editorRow.locator(`#member-role-${ready.members.editor}`).selectOption("reader");
    await editorRow.getByRole("button", { name: /^Update role$/i }).click();
    await expect(primaryPage.getByTestId("team-action-status")).toContainText(
      /Changed Sam Editor to Reader/i,
    );

    // Context A submits -> live 403 insufficient_role -> role-changed-banner + Read-only badge + input preserved
    await editorPage.getByRole("button", { name: /^Create property$/i }).click();
    await expect(editorPage.getByTestId("role-changed-banner")).toBeVisible();
    await expect(editorPage.getByTestId("reader-role-badge").first()).toBeVisible();
    await expect(nameInput).toHaveValue("Live Downgrade Property");
    await editorCtx.close();

    // Context C: Reader is signed in; Primary revokes ONLY Pat Reader's devices
    const readerCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const readerPage = await readerCtx.newPage();
    await switchMember(readerPage, "reader", "/home");
    const readerRow = primaryPage.getByTestId(`team-member-${ready.members.reader}`);
    await readerRow.locator("summary").click();
    await readerRow.getByRole("button", { name: /^Sign out all devices$/i }).click();
    await expect(primaryPage.getByTestId("team-action-status")).toContainText(
      /Signed out all devices for Pat Reader/i,
    );

    // Reader's session immediately returns 401 while Primary remains authenticated
    const readerBootStatus = await readerPage.evaluate(async () => {
      const resp = await fetch("/api/operator/bootstrap", { credentials: "same-origin" });
      return resp.status;
    });
    expect(readerBootStatus).toBe(401);
    const primaryBootStatus = await primaryPage.evaluate(async () => {
      const resp = await fetch("/api/operator/bootstrap", { credentials: "same-origin" });
      return resp.status;
    });
    expect(primaryBootStatus).toBe(200);

    await readerCtx.close();
    await primaryCtx.close();
  });

  test("invite link claim, member removal (former member History), Primary transfer, break-glass veto, and restore fence", async ({
    browser,
    request,
  }) => {
    const ready = (await (
      await request.get(`${HARNESS_API}/__test__/ready`)
    ).json()) as HarnessReady;

    // 1. Primary creates an Editor invite in Settings -> Team
    const primaryCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const primaryPage = await primaryCtx.newPage();
    await switchMember(primaryPage, "primary", "/settings/team");
    await primaryPage.locator("#invite-email").fill("taylor.new@example.invalid");
    await primaryPage.locator("#invite-display-name").fill("Taylor New");
    await primaryPage.locator("#invite-role").selectOption("editor");
    await primaryPage.getByRole("button", { name: /^Create invite link$/i }).click();
    await expect(primaryPage.getByTestId("team-invite-link-panel")).toBeVisible();
    const inviteUrl = (await primaryPage.getByTestId("team-invite-url").innerText()).trim();
    expect(inviteUrl).toContain("/auth/invite?token=");

    // 2. Claim via real DestinationIdentity.begin_invite + ActivateMemberRouting + redeem
    const claimResp = await request.post(`${HARNESS_API}/__test__/invite-claim`, {
      data: {
        inviteUrl,
        email: "taylor.new@example.invalid",
        displayName: "Taylor New",
      },
    });
    expect(claimResp.ok()).toBeTruthy();
    const claimed = (await claimResp.json()) as {
      memberId: string;
      displayName: string;
      cookieSetUrl: string;
    };
    expect(claimed.displayName).toBe("Taylor New");

    // 3. Invited member creates a property -> History shows "By Taylor New"
    const invitedCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const invitedPage = await invitedCtx.newPage();
    await invitedPage.goto(
      `${claimed.cookieSetUrl}?next=${encodeURIComponent("/properties?workflow=portfolio.property.create")}`,
    );
    await invitedPage.waitForLoadState("networkidle");
    await fillPropertyForm(invitedPage, "Invited Property", "200 Pine Ave");
    await invitedPage.getByRole("button", { name: /^Create property$/i }).click();
    await expect(invitedPage.getByRole("heading", { name: "Property saved" })).toBeVisible();
    await invitedPage.getByRole("link", { name: /^Back to property$/i }).click();
    await expect(invitedPage.getByRole("heading", { name: "Invited Property" })).toBeVisible();
    const invitedPropUrl = invitedPage.url();
    await invitedPage.locator("summary", { hasText: /^History$/i }).click();
    await expect(invitedPage.getByText(/By Taylor New/).first()).toBeVisible();

    // 4. Primary removes Taylor New via native <dialog> -> invited session returns 401 & History shows (former member)
    await primaryPage.getByRole("button", { name: /^Refresh team$/i }).click();
    const taylorRow = primaryPage.getByTestId(`team-member-${claimed.memberId}`);
    await expect(taylorRow).toBeVisible();
    await taylorRow.locator("summary").click();
    await taylorRow.getByRole("button", { name: /^Remove member$/i }).click();
    const dialog = primaryPage.locator("dialog[open]");
    await expect(dialog).toBeVisible();
    await dialog.getByRole("button", { name: /^Remove member$/i }).click();
    await expect(primaryPage.getByTestId("team-action-status")).toContainText(
      /Taylor New was removed/i,
    );

    const invitedStatusAfterRemove = await invitedPage.evaluate(async () => {
      const resp = await fetch("/api/operator/bootstrap", { credentials: "same-origin" });
      return resp.status;
    });
    expect(invitedStatusAfterRemove).toBe(401);
    await invitedCtx.close();

    await primaryPage.goto(invitedPropUrl);
    await primaryPage.locator("summary", { hasText: /^History$/i }).click();
    await expect(primaryPage.getByText(/By Taylor New \(former member\)/).first()).toBeVisible();

    // 5. Two-step Primary transfer from Primary Owner -> Alex Admin using real step-up grants
    await primaryPage.goto("/settings/team");
    await primaryPage.getByText(/^Transfer Primary ownership$/i).click();
    const beginInitPromise = primaryPage.waitForResponse(
      (res) =>
        res.url().endsWith("/api/hosted/team/primary-transfer/begin-initiate") &&
        res.request().method() === "POST",
    );
    await primaryPage.getByRole("button", { name: /^Start Primary transfer$/i }).click();
    const beginInitResp = await beginInitPromise;
    expect(beginInitResp.status()).toBe(200);
    const { challengeId: initChallengeId } = (await beginInitResp.json()) as {
      challengeId: string;
    };
    const initGrant = await fetchStepUpGrant(request, initChallengeId);
    await primaryPage.locator("#initiate-grant-input").fill(initGrant);
    await primaryPage.getByRole("button", { name: /^Send Primary transfer offer$/i }).click();
    await expect(primaryPage.getByTestId("team-action-status")).toContainText(/transfer/i);

    // Alex Admin sees incoming-primary-transfer-banner, accepts with real step-up grant
    const adminCtx = await browser.newContext({ ignoreHTTPSErrors: true });
    const adminPage = await adminCtx.newPage();
    await switchMember(adminPage, "administrator", "/home");
    await expect(adminPage.getByTestId("incoming-primary-transfer-banner")).toBeVisible();
    await adminPage.goto("/settings/team");
    await expect(adminPage.getByTestId("team-incoming-transfer")).toBeVisible();
    const beginAcceptPromise = adminPage.waitForResponse(
      (res) => res.url().includes("/begin-accept") && res.request().method() === "POST",
    );
    await adminPage.getByRole("button", { name: /^Review & Accept$/i }).click();
    const beginAcceptResp = await beginAcceptPromise;
    expect(beginAcceptResp.status()).toBe(200);
    const { challengeId: acceptChallengeId } = (await beginAcceptResp.json()) as {
      challengeId: string;
    };
    const acceptGrant = await fetchStepUpGrant(request, acceptChallengeId);
    await adminPage.locator("#accept-grant-input").fill(acceptGrant);
    await adminPage.getByLabel(/I understand I will become the Primary workspace owner/i).check();
    await adminPage.getByRole("button", { name: /^Accept Primary ownership$/i }).click();

    // Banner clears without reload; Alex Admin now owns Primary Custody & Portable Export
    await expect(adminPage.getByTestId("incoming-primary-transfer-banner")).toHaveCount(0);
    await expect(adminPage.getByTestId("team-primary-custody")).toBeVisible();
    await adminPage.goto("/settings");
    await expect(adminPage.getByTestId("hosted-export-section")).toBeVisible();

    // 6. Stage break-glass transfer -> new Primary (Alex Admin) sees banner & vetoes cleanly
    const stageResp = await request.post(`${HARNESS_API}/__test__/stage-break-glass`, {
      data: {
        targetMemberId: ready.members.primary,
        reasonRef: "e2e-consent-ref-01",
      },
    });
    expect(stageResp.ok()).toBeTruthy();

    await adminPage.goto("/home");
    await expect(adminPage.getByTestId("break-glass-veto-banner")).toBeVisible();
    await adminPage.goto("/settings/team");
    await expect(adminPage.getByTestId("team-break-glass-veto")).toBeVisible();
    const beginVetoPromise = adminPage.waitForResponse(
      (res) => res.url().includes("/begin-veto") && res.request().method() === "POST",
    );
    await adminPage
      .getByRole("button", { name: /^Cancel transfer \(I still have access\)$/i })
      .click();
    const beginVetoResp = await beginVetoPromise;
    expect(beginVetoResp.status()).toBe(200);
    const { challengeId: vetoChallengeId } = (await beginVetoResp.json()) as {
      challengeId: string;
    };
    const vetoGrant = await fetchStepUpGrant(request, vetoChallengeId);
    await adminPage.locator("#veto-grant-input").fill(vetoGrant);
    await adminPage
      .getByRole("button", { name: /^Confirm cancellation \(veto transfer\)$/i })
      .click();
    await expect(adminPage.getByTestId("break-glass-veto-banner")).toHaveCount(0);
    await expect(adminPage.getByTestId("team-break-glass-veto")).toHaveCount(0);

    const bgState = (await (
      await request.get(`${HARNESS_API}/__test__/break-glass-state`)
    ).json()) as {
      transfers: Array<{ state: string }>;
    };
    expect(bgState.transfers[0]?.state).toBe("vetoed");

    // 7. Simulated restore revokes all active sessions and never revives removed members
    const restoreResp = await request.post(`${HARNESS_API}/__test__/simulate-restore`);
    expect(restoreResp.ok()).toBeTruthy();
    const adminAfterRestore = await adminPage.evaluate(async () => {
      const resp = await fetch("/api/operator/bootstrap", { credentials: "same-origin" });
      return resp.status;
    });
    expect(adminAfterRestore).toBe(401);
    const removedResignIn = await request.get(
      `${HARNESS_API}/__test__/session-cookie/${claimed.memberId}`,
      {
        maxRedirects: 0,
      },
    );
    expect(removedResignIn.status()).toBe(404);

    await adminCtx.close();
    await primaryCtx.close();
  });
});
