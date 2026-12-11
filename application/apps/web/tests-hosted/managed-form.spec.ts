import { expect, test, type Page } from "@playwright/test";

const origin = "https://synthetic-operator.example.invalid";

async function signIn(page: Page) {
  const clock = await page.request.get("https://127.0.0.1:18750/__test__/ready");
  const { now } = (await clock.json()) as { now: number };
  await page.clock.install({ time: now });
  await page.goto("/__test__/admit");
  await expect(page.getByLabel("Title", { exact: true })).toBeVisible();
}

test("shared form requires explicit takeover and rejects stale saves without erasing input", async ({
  page,
  browser,
}) => {
  await signIn(page);
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" && response.url().includes("/api/operator/recovery/"),
  );
  await page.getByLabel("Title", { exact: true }).fill("First editor saved input");
  const record = (await (await saved).json()) as { id: string; revision: number };
  const second = await browser.newContext({
    baseURL: origin,
    ignoreHTTPSErrors: true,
  });
  try {
    const other = await second.newPage();
    await signIn(other);
    let claims = 0;
    other.on("request", (request) => {
      if (request.url().endsWith("/lease")) claims++;
    });
    await other.goto(`/tasks?workflow=task.create&resume=${record.id}`);
    const title = other.getByLabel("Title", { exact: true });
    await expect(title).toHaveValue("First editor saved input");
    expect(claims).toBe(0);
    await other.getByRole("button", { name: "Continue editing", exact: true }).click();
    await expect.poll(() => claims).toBe(1);
    await expect(title).toBeDisabled();
    await expect(other.getByRole("region", { name: "Saved form edit authority" })).toContainText(
      "Editing is unavailable",
    );
    other.once("dialog", (dialog) => dialog.accept());
    await other.getByRole("button", { name: "Take over editing", exact: true }).click();
    await expect(other.getByRole("region", { name: "Saved form edit authority" })).toContainText(
      "You can edit",
    );
    const listing = await page.context().newPage();
    await listing.goto("/settings/recovery");
    const card = listing
      .locator(".recovery-form-card")
      .filter({ has: listing.locator(`a[href*="${record.id}"]`) });
    await expect(card).toBeVisible();
    const updated = other.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        response.url().includes(`/api/operator/recovery/${record.id}`),
    );
    await title.fill("Second editor preserved input");
    expect((await updated).status()).toBe(200);
    let leaseRequests = 0;
    listing.on("request", (req) => {
      if (req.url().endsWith("/lease")) leaseRequests++;
    });
    listing.once("dialog", (dialog) => dialog.accept());
    await card.getByRole("button", { name: "Discard" }).click();
    await expect(listing.getByText(/This form changed/)).toBeVisible();
    expect(leaseRequests).toBe(0);
    await listing.close();
    const stale = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        response.url().includes(`/api/operator/recovery/${record.id}`),
    );
    await page.getByLabel("Title", { exact: true }).fill("Keep stale editor input");
    expect((await stale).status()).toBe(409);
    await expect(page.getByLabel("Title", { exact: true })).toHaveValue("Keep stale editor input");
    const current = await other.evaluate(
      async (id) =>
        (await (await fetch(`/api/operator/recovery/${id}`)).json()) as {
          payload: { title: string };
        },
      record.id,
    );
    expect(current.payload.title).toBe("Second editor preserved input");
    await page.getByRole("button", { name: "Review saved changes", exact: true }).click();
    await expect(page.getByLabel("Title", { exact: true })).toHaveValue("Keep stale editor input");
    page.once("dialog", (dialog) => dialog.accept());
    await page.getByRole("button", { name: "Take over editing", exact: true }).click();
    await expect(page.getByRole("region", { name: "Saved form edit authority" })).toContainText(
      "You can edit",
    );
    const reviewed = page.waitForResponse(
      (response) =>
        response.request().method() === "PUT" &&
        response.url().includes(`/api/operator/recovery/${record.id}`),
    );
    await page.getByRole("button", { name: "Save and close", exact: true }).click();
    expect((await reviewed).status()).toBe(200);
  } finally {
    await second.close();
  }
});
