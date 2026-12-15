import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/component-tests/index.html");
});

test("disclosure actions hide by bar width without hiding status or collapse controls", async ({
  page,
}) => {
  await page.setViewportSize({ width: 1280, height: 900 });
  const container = page.getByTestId("action-disclosure-container");
  const action = container.locator(".ui-summary-action");
  const tooltip = container.getByRole("tooltip");
  await container.evaluate((element) => {
    element.style.width = "600px";
  });
  await expect(action).toBeVisible();
  await container.locator(".ui-summary").hover();
  await expect(tooltip).toBeHidden();
  await container.evaluate((element) => {
    element.style.width = "280px";
  });
  await expect(action).toBeHidden();
  await container.locator(".ui-summary").hover();
  await expect(tooltip).toHaveText("View");
  await expect(tooltip).toBeVisible();
  await expect(page.getByText("Review needed", { exact: true })).toBeVisible();
  const summary = container.getByRole("button", { name: "Responsive action example", exact: true });
  await expect(summary.locator(".ui-chevron")).toBeVisible();
  await summary.focus();
  await page.mouse.move(0, 0);
  await expect(tooltip).toBeVisible();
  await expect(summary).toHaveAccessibleDescription("View");
  await page.keyboard.press("Escape");
  await expect(tooltip).toBeHidden();
  await page.keyboard.press("Enter");
  await expect(summary).toHaveAttribute("aria-expanded", "true");
  await expect(container.getByText("Responsive action details", { exact: true })).toBeVisible();
  await page.keyboard.press("Space");
  await expect(summary).toHaveAttribute("aria-expanded", "false");
  await container.evaluate((element) => {
    element.style.width = "600px";
  });
  await expect(action).toBeVisible();
  await expect(tooltip).toBeHidden();
});

for (const theme of ["light", "dark"]) {
  test(`${theme}: full bar disclosure retains edits, isolates actions and restores focus`, async ({
    page,
  }) => {
    if (theme === "dark") await page.getByRole("button", { name: "Switch theme" }).click();
    const summary = page.getByRole("button", { name: /Example record Display-only/ });
    await expect(page.getByLabel("Note")).toHaveCount(0);
    await summary.focus();
    await page.keyboard.press("Enter");
    await page.getByLabel("Note").fill("Keep this edit");
    await expect(summary).toHaveAttribute("aria-expanded", "true");
    await page.getByRole("button", { name: "Collapse details" }).click();
    await expect(summary).toBeFocused();
    await expect(page.getByLabel("Note")).toBeHidden();
    await page.keyboard.press("Space");
    await expect(page.getByLabel("Note")).toHaveValue("Keep this edit");
    await page.getByRole("button", { name: "Switch theme" }).click();
    await expect(page.getByLabel("Note")).toHaveValue("Keep this edit");
    const controls = await page
      .locator("button[aria-controls]")
      .evaluateAll((buttons) => buttons.map((button) => button.getAttribute("aria-controls")));
    expect(new Set(controls).size).toBe(controls.length);
    await summary.click({ position: { x: 5, y: 5 } });
    await expect(summary).toHaveAttribute("aria-expanded", "false");
  });
}

test("async sections distinguish unavailable, empty, stale and partial", async ({ page }) => {
  for (const kind of ["loading", "error", "unavailable"]) {
    await page.getByRole("button", { name: kind, exact: true }).click();
    await expect(page.getByText("Retained region data")).toHaveCount(0);
    await expect(page.getByText("Healthy section data")).toBeVisible();
    await expect(page.getByText("No matching records", { exact: true })).toHaveCount(0);
  }
  for (const kind of ["stale", "partial", "refreshing"]) {
    await page.getByRole("button", { name: kind, exact: true }).click();
    await expect(page.getByText("Retained region data")).toBeVisible();
    await expect(page.getByText("2026-10-10T12:00:00Z")).toBeVisible();
  }
  await page.getByRole("button", { name: "empty", exact: true }).click();
  await expect(page.getByText("No matching records", { exact: true })).toBeVisible();
});

test("320px and reduced motion keep controls usable", async ({ page }) => {
  await page.setViewportSize({ width: 320, height: 700 });
  await page.emulateMedia({ reducedMotion: "reduce" });
  await page.getByRole("button", { name: /Example record Display-only/ }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await expect(page.locator(".ui-chevron").first()).toHaveCSS("transition-duration", "0s");
});
