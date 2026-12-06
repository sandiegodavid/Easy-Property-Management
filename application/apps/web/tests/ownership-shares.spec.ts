import { expect, test, type APIRequestContext } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";
import { record } from "@epm/contracts/workflows";

type Schema = components["schemas"];
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });
async function fixture(request: APIRequestContext) {
  const response = await request.post("/api/properties", {
    data: {
      displayName: `Ownership portions ${crypto.randomUUID()}`,
      addressLine1: "10 Maple Street",
      city: "Portland",
      region: "OR",
      countryCode: "US",
      propertyType: "single_family_home",
      expectedPropertyRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      ownerships: [
        { ownerKind: "local_operator", sharePercent: "60.00" },
        {
          ownerKind: "client_owner",
          sharePercent: "40.00",
          inlineParty: { partyKind: "individual", displayName: "Morgan Share Owner" },
        },
      ],
    },
  });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as Schema["PropertyMutationResponse"];
}

test("property creation records an explicit sole-owner share", async ({ page }) => {
  await page.goto("/properties?workflow=portfolio.property.create");
  await page
    .getByLabel("Display name (required)", { exact: true })
    .fill(`Whole ownership ${crypto.randomUUID()}`);
  await page.getByLabel("Address line1 (required)").fill("20 Maple Street");
  await page.getByLabel("City (required)").fill("Portland");
  await page.getByLabel("State", { exact: true }).selectOption("OR");
  const share = page.getByRole("spinbutton", { name: "Ownership share for You (%)", exact: true });
  await expect(share).toHaveValue("");
  await share.fill("100");
  await page.getByRole("button", { name: "Create property", exact: true }).click();
  await page.getByRole("link", { name: "Back to property", exact: true }).click();
  await expect(page).toHaveURL(/\/properties\/[^/]+\/overview$/);
  await expect(
    page
      .locator(".context-row-facts > div")
      .filter({ has: page.getByText("Ownership share", { exact: true }) })
      .locator("dd"),
  ).toHaveText(["100%"]);
});

test("share edits validate totals, survive draft recovery and reconcile one committed write", async ({
  page,
  request,
}, testInfo) => {
  const property = await fixture(request);
  const url = `/properties?workflow=portfolio.ownerships.replace&target=${property.id}`;
  await page.goto(url);
  const you = page.getByRole("spinbutton", { name: "Ownership share for You (%)", exact: true });
  const owner = page.getByRole("spinbutton", {
    name: "Ownership share for Morgan Share Owner (%)",
    exact: true,
  });
  await expect(you).toHaveValue("60.00");
  await expect(owner).toHaveValue("40.00");
  let writes = 0;
  await page.route(`**/api/properties/${property.id}/ownerships`, async (route) => {
    if (route.request().method() !== "PUT") return route.continue();
    writes++;
    const response = await route.fetch();
    expect(response.ok(), await response.text()).toBe(true);
    await route.abort("failed");
  });
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" && response.url().includes("/api/operator/recovery/"),
  );
  await you.fill("55");
  await page.getByRole("button", { name: "Save ownership change", exact: true }).click();
  await expect(
    page
      .getByText("Ownership shares must total 100% when every share is recorded.", { exact: true })
      .first(),
  ).toBeVisible();
  expect(writes).toBe(0);
  await you.fill("50");
  await owner.fill("50");
  await expect(
    page.getByText("Ownership shares must total 100% when every share is recorded.", {
      exact: true,
    }),
  ).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await page
        .locator(".ownership-command")
        .screenshot({ path: testInfo.outputPath(`shares-${theme}-${width}.png`) });
    }
    await page.evaluate(axe.source);
    expect(
      await page.evaluate(async () =>
        (
          await window.axe.run(".ownership-command", {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
          })
        ).violations.map((item) => item.id),
      ),
    ).toEqual([]);
  }
  await expect(page.getByText(/Unfinished form saved/)).toBeVisible();
  const draft = (await (await saved).json()) as Schema["RecoveryResponse"];
  await expect
    .poll(async () => {
      const response = await request.get(`/api/operator/recovery/${draft.id}`);
      const current = (await response.json()) as Schema["RecoveryResponse"];
      const ownerships = record(current.payload).ownerships;
      return Array.isArray(ownerships)
        ? ownerships.map(record).map((item) => item.sharePercent)
        : [];
    })
    .toEqual(["50", "50"]);
  await page.goto(`${url}&resume=${draft.id}`);
  await expect(you).toHaveValue("50");
  await expect(owner).toHaveValue("50");
  await expect(page.getByRole("button", { name: "Save ownership change" })).toBeDisabled();
  await page.getByRole("button", { name: "Keep my edits", exact: true }).click();
  await page.getByRole("button", { name: "Save ownership change", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.getByRole("region", { name: "Ownership updated", exact: true })).toContainText(
    "50%",
  );
  expect(writes).toBe(1);
  const current = await request.get(`/api/properties/${property.id}`);
  const result =
    (await current.json()) as Schema["app__modules__portfolio__api__router__PropertyResponse"];
  expect(result.propertyRevision).toBe(property.propertyRevision + 1);
  expect(result.ownerships.map((item) => item.sharePercent)).toEqual(["50.00", "50.00"]);
  const ownerId = property.ownerships.find((item) => item.partyId)!.partyId!;
  for (const path of [`/properties/${property.id}/overview`, `/owners/${ownerId}/properties`]) {
    await page.goto(path);
    await expect(
      page
        .locator(".context-row-facts > div")
        .filter({ has: page.getByText("Ownership share", { exact: true }) })
        .locator("dd"),
    ).toHaveText(path.startsWith("/properties/") ? ["50%", "50%"] : ["50%"]);
  }
  await page.goto(`/properties?q=${encodeURIComponent(property.displayName)}`);
  await expect(page.getByRole("region", { name: "Owners", exact: true })).toContainText("50%");
});

test("unknown ownership shares stay explicit rather than inferred", async ({ page, request }) => {
  const property = await fixture(request);
  await page.goto(`/properties?workflow=portfolio.ownerships.replace&target=${property.id}`);
  await page.getByRole("spinbutton", { name: "Ownership share for You (%)", exact: true }).fill("");
  await page
    .getByRole("spinbutton", { name: "Ownership share for Morgan Share Owner (%)", exact: true })
    .fill("");
  await page.getByRole("button", { name: "Save ownership change", exact: true }).click();
  const confirmation = page.getByRole("region", { name: "Ownership updated", exact: true });
  await expect(confirmation.getByText("Not recorded", { exact: true })).toHaveCount(2);
  const current = await request.get(`/api/properties/${property.id}`);
  const result =
    (await current.json()) as Schema["app__modules__portfolio__api__router__PropertyResponse"];
  expect(result.ownerships.every((item) => item.sharePercent === null)).toBe(true);
});

test("ownership uses the chosen date and lets operators reschedule or cancel a transfer", async ({
  page,
  request,
}) => {
  const property = await fixture(request);
  const ownerId = property.ownerships.find((owner) => owner.ownerKind === "client_owner")?.partyId;
  expect(ownerId).toBeTruthy();
  const scheduled = await request.put(`/api/properties/${property.id}/ownerships`, {
    data: {
      expectedPropertyRevision: property.propertyRevision,
      effectiveOn: "2030-02-01",
      ownerships: [{ ownerKind: "client_owner", partyId: ownerId, sharePercent: 100 }],
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(scheduled.ok(), await scheduled.text()).toBe(true);

  const editor = `/properties?workflow=portfolio.ownerships.replace&target=${property.id}`;
  await page.goto(editor);
  const date = page.getByLabel("Effective date", { exact: true });
  const you = page.getByRole("spinbutton", { name: "Ownership share for You (%)" });
  const owner = page.getByRole("spinbutton", {
    name: "Ownership share for Morgan Share Owner (%)",
  });
  await expect(you).toHaveValue("60.00");
  await date.fill("2030-03-01");
  await expect(you).toHaveCount(0);
  await expect(owner).toHaveValue("100.00");
  await owner.fill("90");
  await date.fill(property.effectiveLocalDate);
  const save = page.getByRole("button", { name: "Save ownership change" });
  await expect(owner).toHaveValue("90");
  await expect(save).toBeDisabled();
  await page.getByRole("button", { name: "Use owners recorded for this date" }).click();
  await expect(you).toHaveValue("60.00");

  await page.goto(`/owners/${ownerId}/properties?relationshipScope=scheduled`);
  await page.getByText("Scheduled ownership changes", { exact: true }).click();
  await page.getByRole("link", { name: "Reschedule ownership", exact: true }).click();
  await page.getByLabel("New effective date").fill("2030-02-10");
  await page.getByLabel("I confirm this scheduled ownership change").check();
  const updated = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" &&
      response.url().endsWith(`/api/properties/${property.id}/ownerships`),
  );
  await page.getByRole("button", { name: "Reschedule ownership", exact: true }).click();
  expect((await updated).ok()).toBe(true);
  await expect(page.locator(".saved-item, [aria-label='Committed result']")).toBeVisible();

  await page.goto(`${editor}&scheduledFrom=2030-02-10&scheduleAction=cancel`);
  await page.getByLabel("I confirm this scheduled ownership change").check();
  await page.getByRole("button", { name: "Cancel scheduled ownership", exact: true }).click();
  await expect(page.locator(".saved-item, [aria-label='Committed result']")).toBeVisible();
  const read = await request.get(`/api/properties/${property.id}?includeOwnershipTimeline=true`);
  const current =
    (await read.json()) as Schema["app__modules__portfolio__api__router__PropertyResponse"];
  expect(current.ownershipTimeline?.map((item) => item.endsOn)).toEqual([null, null]);
});
