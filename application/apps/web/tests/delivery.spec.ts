import { expect, test } from "@playwright/test";

test("an external link opens the public SPA and its same-origin bootstrap", async ({ page }) => {
  await page.route("http://external.example/", (route) =>
    route.fulfill({
      contentType: "text/html",
      body: '<a href="http://127.0.0.1:18744/properties">Open local app</a>',
    }),
  );
  await page.goto("http://external.example/");
  const navigation = page.waitForResponse(
    (response) => response.url() === "http://127.0.0.1:18744/properties",
  );
  await page.getByRole("link", { name: "Open local app" }).click();
  expect((await navigation).status()).toBe(200);
  await expect(page.getByRole("heading", { level: 1 })).toHaveText("Stedana");
  await expect(
    page.getByRole("status").filter({ hasText: "Local workspace connected." }),
  ).toBeVisible();
});

test("wheel assets mount React on direct and deep links using the generated client", async ({
  page,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  for (const path of ["/home", "/tasks", "/tenants", "/parties", "/settings/recovery"]) {
    const response = await page.goto(path);
    expect(response?.status()).toBe(200);
    expect(response?.headers()["x-content-type-options"]).toBe("nosniff");
    expect(response?.headers()["content-security-policy"]).toContain("script-src 'self'");
    expect(response?.headers()["cache-control"]).toBe("no-store");
    if (path === "/tenants" || path === "/parties") {
      await expect(page).toHaveURL(/\/tenants$/);
      await expect(page.getByRole("heading", { name: "Tenants", exact: true })).toBeVisible();
    }
    await expect(page.getByRole("heading", { level: 1 })).toHaveText("Stedana");
    await expect(
      page.getByRole("status").filter({ hasText: "Local workspace connected." }),
    ).toBeVisible();
    await expect(page.getByRole("main")).toBeVisible();
  }
  expect(errors).toEqual([]);
});

test("unavailable workspace still loads real compiled assets and reports readiness", async ({
  page,
}) => {
  await page.goto("http://127.0.0.1:18745/home");
  await expect(page.getByRole("status")).toContainText("Workspace not found.");
  await expect(page.getByRole("button")).toHaveCount(0);
});

test("API and asset failures never become HTML; compiled assets have immutable caching", async ({
  page,
  request,
}) => {
  await page.goto("/home");
  const script = await page.locator("script[src]").getAttribute("src");
  expect(script).toMatch(/^\/assets\/index-[0-9a-f]{8,64}\.js$/);
  const asset = await request.get(script ?? "");
  expect(asset.status()).toBe(200);
  expect(asset.headers()["cache-control"]).toContain("immutable");
  const head = await request.head("/properties", { headers: { Accept: "text/html" } });
  expect(head.status()).toBe(200);
  expect(await head.body()).toHaveLength(0);
  for (const path of ["/assets/missing.js", "/assets/index.js.map", "/api/missing"]) {
    const response = await request.get(path, { headers: { Accept: "text/html" } });
    expect(response.status()).toBe(404);
    expect(response.headers()["content-type"]).not.toContain("text/html");
  }
  const missingPage = await page.goto("/intake/review");
  expect(missingPage?.status()).toBe(404);
  await expect(page.getByRole("heading", { name: "Page unavailable" })).toBeVisible();
  await expect(page.getByRole("link", { name: "Return Home" })).toHaveAttribute("href", "/home");
  await expect(page.locator("script[src]")).toHaveCount(0);
  for (const path of ["/openapi.json", "/docs", "/redoc", "/health"]) {
    expect((await request.get(path)).status()).toBe(200);
  }
});
