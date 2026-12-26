import { expect, test } from "@playwright/test";

test.beforeEach(async ({ page }) => {
  await page.goto("/component-tests/responsive-primitives.html");
});

test("useFormFactor matches canonical px breakpoints even under 200% root font-size zoom", async ({
  page,
}) => {
  const factor = page.getByTestId("form-factor");
  for (const [width, expected] of [
    [390, "mobile"],
    [767, "mobile"],
    [768, "tablet"],
    [1024, "tablet"],
    [1199, "tablet"],
    [1200, "desktop"],
    [1440, "desktop"],
  ] as const) {
    await page.setViewportSize({ width, height: 844 });
    await expect(factor).toHaveText(expected);
  }

  // Under 200% root font-size zoom at 768px, px-based matchMedia stays tablet (no rem drift).
  await page.setViewportSize({ width: 768, height: 844 });
  await page.evaluate(() => {
    document.documentElement.style.fontSize = "200%";
  });
  await expect(factor).toHaveText("tablet");
});

test("BottomSheet traps focus, supports Escape and backdrop dismiss, and restores focus", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const trigger = page.getByTestId("open-sheet");
  await trigger.focus();
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: "More navigation" });
  await expect(dialog).toBeVisible();

  // Focus starts inside dialog; Tab cycles within dialog without escaping to background.
  const insideInitially = await dialog.evaluate((el) => el.contains(document.activeElement));
  expect(insideInitially).toBe(true);

  for (let i = 0; i < 6; i += 1) {
    await page.keyboard.press("Tab");
    const stillInside = await dialog.evaluate((el) => el.contains(document.activeElement));
    expect(stillInside).toBe(true);
  }
  await page.keyboard.press("Shift+Tab");
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // Escape closes and restores focus to trigger.
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // Backdrop click also dismisses and restores focus.
  await trigger.click();
  await expect(dialog).toBeVisible();
  await page.locator(".ui-bottom-sheet-backdrop").click({ position: { x: 10, y: 10 } });
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("FilterBarSheet preserves single-form FormData while closed, blocks Done on error, and clears cleanly", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const submitted = page.getByTestId("submitted-filter");

  // Submitting while sheet is closed still includes secondary filters inside the same <form>.
  await page.getByTestId("submit-filter-form").click();
  await expect(submitted).toHaveText("fromOn=2026-01-01&q=oak&status=open&throughOn=2026-01-31");

  // Open filter sheet and enter invalid date range.
  const trigger = page.getByRole("button", { name: "Filters (1)" });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Filters" });
  await expect(dialog).toBeVisible();

  await dialog.getByLabel("From date").fill("2026-03-10");
  await dialog.getByLabel("Through date").fill("2026-02-01");
  await dialog.getByRole("button", { name: "Done" }).click();

  // Sheet stays open and focuses role="alert" on validation failure.
  await expect(dialog).toBeVisible();
  const alert = dialog.getByRole("alert");
  await expect(alert).toHaveText("The start date must be on or before the end date.");
  await expect(alert).toBeFocused();

  // Fix dates and change status, then Done submits all fields together and restores focus.
  await dialog.getByLabel("Through date").fill("2026-03-31");
  await dialog.getByLabel("Status").selectOption("closed");
  await dialog.getByRole("button", { name: "Done" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(submitted).toHaveText("fromOn=2026-03-10&q=oak&status=closed&throughOn=2026-03-31");

  // Clear filters resets state and closes sheet.
  await trigger.click();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(submitted).toHaveText("cleared");
  await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeVisible();
});

test("StickyActionBar ref-counts full-page forms and degrades to static on short viewports, disabled, and tall bars", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const status = page.getByTestId("chrome-status");
  const pageBar = page.getByRole("group", { name: "Page form actions" });

  // Active page-scoped bar registers full-page form ownership (inline bar does not).
  await expect(status).toHaveText("full-page-active:1");
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Short viewport (<= 520px height) degrades sticky bar to static flow.
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");

  // Restoring tall viewport re-enables sticky.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Tall bar exceeding 25% of viewport height degrades to static.
  await page.getByTestId("toggle-tall").click();
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await page.getByTestId("toggle-tall").click();
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Disabled state (locked/outcome_unknown/conflict) unregisters full-page form and degrades to static.
  await page.getByTestId("toggle-disabled").click();
  await expect(status).toHaveText("bottom-bar-visible");
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await page.getByTestId("toggle-disabled").click();
  await expect(status).toHaveText("full-page-active:1");

  // Unmounting page form releases full-page count while inline bar stays mounted.
  await page.getByTestId("toggle-page-form").click();
  await expect(status).toHaveText("bottom-bar-visible");
});

test("DisclosureRow preserves form edits across form-factor resizes and meets 44px mobile tap height", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const summary = page.getByRole("button", { name: /120 Oak Street/ });
  const box = await summary.boundingBox();
  expect(box?.height ?? 0).toBeGreaterThanOrEqual(44);

  await summary.click();
  const note = page.getByTestId("draft-note");
  await note.fill("Preserved across tablet rotation");

  // Resize across mobile -> tablet portrait -> tablet landscape -> desktop -> mobile.
  for (const [width, height] of [
    [768, 1024],
    [1024, 768],
    [1440, 900],
    [390, 844],
  ] as const) {
    await page.setViewportSize({ width, height });
    await expect(note).toBeVisible();
    await expect(note).toHaveValue("Preserved across tablet rotation");
  }
});

test("ResponsiveTable keeps 0px page horizontal overflow at 320px with labeled scroll region", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 568 });
  const region = page.getByRole("region", { name: "Monthly rent breakdown" });
  await expect(region).toBeVisible();
  await expect(region).toHaveAttribute("tabindex", "0");
  await expect(region).toHaveAttribute("data-sticky-col", "true");
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});
