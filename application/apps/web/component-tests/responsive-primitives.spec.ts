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

  // Focus starts inside dialog; Tab cycles through summary & buttons (skipping disabled fieldset) without escaping.
  const insideInitially = await dialog.evaluate((el) => el.contains(document.activeElement));
  expect(insideInitially).toBe(true);

  const visitedTags: string[] = [];
  for (let i = 0; i < 6; i += 1) {
    await page.keyboard.press("Tab");
    const info = await dialog.evaluate((el) => ({
      inside: el.contains(document.activeElement),
      tag: document.activeElement?.tagName.toLowerCase() ?? "",
      text: document.activeElement?.textContent?.trim() ?? "",
    }));
    expect(info.inside).toBe(true);
    expect(info.text).not.toBe("Disabled inside fieldset");
    visitedTags.push(info.tag);
  }
  expect(visitedTags).toContain("summary");
  await page.keyboard.press("Shift+Tab");
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // Hovering backdrop scrim keeps transparent background (not opaque --accent-soft).
  const scrim = page.locator(".ui-bottom-sheet-scrim");
  await scrim.hover({ position: { x: 10, y: 10 } });
  await expect(scrim).toHaveCSS("background-color", "rgba(0, 0, 0, 0)");

  // Escape closes and restores focus to trigger.
  await page.keyboard.press("Escape");
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // Backdrop click also dismisses and restores focus.
  await trigger.click();
  await expect(dialog).toBeVisible();
  await scrim.click({ position: { x: 10, y: 10 } });
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
});

test("FilterBarSheet preserves primarySlot input across rotation, clears stale error on valid Done, and does not reopen after rotation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const submitted = page.getByTestId("submitted-filter");
  const primaryInput = page.getByTestId("primary-search-input");

  // Type into uncontrolled primarySlot input and rotate mobile <-> tablet <-> mobile.
  await primaryInput.fill("maple-custom");
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(primaryInput).toHaveValue("maple-custom");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(primaryInput).toHaveValue("maple-custom");

  // Submitting while sheet is closed still includes secondary filters inside the same <form>.
  await page.getByTestId("submit-filter-form").click();
  await expect(submitted).toHaveText(
    "fromOn=2026-01-01&q=maple-custom&status=open&throughOn=2026-01-31",
  );

  // Open filter sheet and enter invalid date range (also sets stale error prop).
  const trigger = page.getByRole("button", { name: "Filters (1)" });
  await trigger.click();
  const dialog = page.getByRole("dialog", { name: "Filters" });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => el.contains(document.activeElement))).toBe(true);

  // Verify Done button hover preserves high-contrast --accent-hover background (not --accent-soft).
  const doneButton = dialog.getByRole("button", { name: "Done" });
  await doneButton.hover();
  const doneBg = await doneButton.evaluate((el) => getComputedStyle(el).backgroundColor);
  const accentHover = await page.evaluate(() => {
    const probe = document.createElement("div");
    probe.style.backgroundColor = "var(--accent-hover)";
    document.body.appendChild(probe);
    const color = getComputedStyle(probe).backgroundColor;
    probe.remove();
    return color;
  });
  expect(doneBg).toBe(accentHover);

  await dialog.getByLabel("From date").fill("2026-03-10");
  await dialog.getByLabel("Through date").fill("2026-02-01");
  await doneButton.click();

  // Sheet stays open and focuses role="alert" on validation failure.
  await expect(dialog).toBeVisible();
  const alert = dialog.getByRole("alert");
  await expect(alert).toHaveText("The start date must be on or before the end date.");
  await expect(alert).toBeFocused();

  // Fix dates while stale error prop is still populated; synchronous onBeforeClose succeeds and closes cleanly.
  await dialog.getByLabel("Through date").fill("2026-03-31");
  await dialog.getByLabel("Status").selectOption("closed");
  await doneButton.click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();
  await expect(submitted).toHaveText(
    "fromOn=2026-03-10&q=maple-custom&status=closed&throughOn=2026-03-31",
  );

  // Opening sheet in portrait, rotating to landscape (tablet), then back to portrait does NOT reopen sheet.
  await trigger.click();
  await expect(dialog).toBeVisible();
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(dialog).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(dialog).toHaveCount(0);

  // Clear filters resets state and closes sheet.
  await trigger.click();
  await page.getByRole("button", { name: "Clear filters" }).click();
  await expect(submitted).toHaveText("cleared");
  await expect(page.getByRole("button", { name: "Filters", exact: true })).toBeVisible();
});

test("StickyActionBar ref-counts full-page forms and degrades cleanly without deadband oscillation", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const status = page.getByTestId("chrome-status");
  const pageBar = page.getByRole("group", { name: "Page form actions" });

  // Active page-scoped bar registers full-page form ownership (inline bar does not) and publishes live height for SC 2.4.11 scroll-padding-bottom.
  await expect(status).toHaveText("full-page-active:1");
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect
    .poll(() =>
      page.evaluate(() =>
        getComputedStyle(document.documentElement)
          .getPropertyValue("--active-sticky-bar-height")
          .trim(),
      ),
    )
    .toMatch(/^\d+px$/);

  // Short viewport (<= 520px height) degrades sticky bar to static flow and clears --active-sticky-bar-height.
  await page.setViewportSize({ width: 844, height: 390 });
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await expect(pageBar).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toBe("");

  // Deadband test on 320x568 (25% = 142px; deadband bar ~155px > 142px): settles stably to static with 0px overflow.
  await page.setViewportSize({ width: 320, height: 568 });
  await page.getByTestId("toggle-deadband").click();
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  const mutations = await pageBar.evaluate(
    (el) =>
      new Promise<number>((resolve) => {
        let count = 0;
        const obs = new MutationObserver(() => {
          count += 1;
        });
        obs.observe(el, { attributes: true, attributeFilter: ["data-sticky-static"] });
        setTimeout(() => {
          obs.disconnect();
          resolve(count);
        }, 250);
      }),
  );
  expect(mutations).toBe(0);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
  await page.getByTestId("toggle-deadband").click();

  // Restoring tall viewport re-enables sticky.
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Tall bar exceeding 25% of viewport height degrades to static.
  await page.getByTestId("toggle-tall").click();
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await page.getByTestId("toggle-tall").click();
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Disabled state (locked/outcome_unknown/conflict) unregisters full-page form, degrades to static, and drops page bar height cleanly.
  const activeBarHeightBeforeDisable = await page.evaluate(() =>
    Number.parseInt(
      document.documentElement.style.getPropertyValue("--active-sticky-bar-height"),
      10,
    ),
  );
  expect(activeBarHeightBeforeDisable).toBeGreaterThan(0);
  await page.getByTestId("toggle-disabled").click();
  await expect(status).toHaveText("bottom-bar-visible");
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  // Remaining inline bar stays active on mobile, or height clears when no active sticky bar remains.
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toMatch(/^\d+px$/);
  await page.getByTestId("toggle-disabled").click();
  await expect(status).toHaveText("full-page-active:1");

  // Unmounting page form releases full-page count while inline bar stays mounted; resizing to desktop clears --active-sticky-bar-height.
  await page.getByTestId("toggle-page-form").click();
  await expect(status).toHaveText("bottom-bar-visible");
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toBe("");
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

test("ResponsiveTable keeps 0px page horizontal overflow at 320px and observes delayed table children", async ({
  page,
}) => {
  await page.setViewportSize({ width: 320, height: 568 });
  const region = page.getByRole("region", { name: "Monthly rent breakdown" });
  await expect(region).toBeVisible();
  await expect(region).toHaveAttribute("tabindex", "0");
  await expect(region).toHaveAttribute("data-sticky-col", "true");

  const delayed = page.getByRole("region", { name: "Delayed wide table" });
  await expect(delayed).not.toHaveAttribute("tabindex", "0");
  await page.getByTestId("mount-delayed-table").click();
  await expect(delayed).toHaveAttribute("tabindex", "0");
  await expect(delayed).toHaveAttribute("data-scroll-right", "true");

  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );
});

test("BottomSheet and FilterBarSheet enforce overscroll-behavior: contain, guarded drag-dismiss, pointercancel snap-back, and resize transform reset", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const trigger = page.getByTestId("open-sheet");
  await trigger.click();

  const dialog = page.getByRole("dialog", { name: "More navigation" });
  await expect(dialog).toBeVisible();
  await expect(page.locator(".ui-bottom-sheet-backdrop")).toHaveCSS(
    "overscroll-behavior",
    "contain",
  );
  await expect(dialog.locator(".ui-bottom-sheet-body")).toHaveCSS("overscroll-behavior", "contain");
  await expect(dialog.locator(".ui-bottom-sheet-handle")).toBeVisible();

  // Clicking the Close button inside the drag zone still closes cleanly (not swallowed by drag handlers).
  await dialog.getByRole("button", { name: "Close More navigation" }).click();
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // Short drag (< 72px) or pointercancel snaps back with cleared transform and stays open.
  await trigger.click();
  await expect(dialog).toBeVisible();
  const dragZone = dialog.locator(".ui-bottom-sheet-drag-zone");
  await dragZone.dispatchEvent("pointerdown", {
    pointerId: 1,
    pointerType: "touch",
    clientY: 100,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointermove", {
    pointerId: 1,
    pointerType: "touch",
    clientY: 140,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointercancel", {
    pointerId: 1,
    pointerType: "touch",
    clientY: 140,
    isPrimary: true,
    bubbles: true,
  });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => el.style.transform)).toBe("");

  // Drag down > 72px, then pull back up above threshold before release -> snaps back without dismissing.
  await dragZone.dispatchEvent("pointerdown", {
    pointerId: 10,
    pointerType: "touch",
    clientY: 100,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointermove", {
    pointerId: 10,
    pointerType: "touch",
    clientY: 190,
    isPrimary: true,
    bubbles: true,
  });
  // Secondary non-primary finger touch must be ignored and not overwrite the active drag.
  await dragZone.dispatchEvent("pointerdown", {
    pointerId: 11,
    pointerType: "touch",
    clientY: 100,
    isPrimary: false,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointerup", {
    pointerId: 10,
    pointerType: "touch",
    clientY: 130,
    isPrimary: true,
    bubbles: true,
  });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => el.style.transform)).toBe("");

  // Lost pointer capture clears inline transform cleanly and keeps sheet open.
  await dragZone.dispatchEvent("pointerdown", {
    pointerId: 12,
    pointerType: "touch",
    clientY: 100,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointermove", {
    pointerId: 12,
    pointerType: "touch",
    clientY: 145,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("lostpointercapture", {
    pointerId: 12,
    pointerType: "touch",
    isPrimary: true,
    bubbles: true,
  });
  await expect(dialog).toBeVisible();
  expect(await dialog.evaluate((el) => el.style.transform)).toBe("");

  // Dragging downward >= 72px dismisses the sheet and restores focus.
  await dragZone.dispatchEvent("pointerdown", {
    pointerId: 2,
    pointerType: "touch",
    clientY: 100,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointermove", {
    pointerId: 2,
    pointerType: "touch",
    clientY: 195,
    isPrimary: true,
    bubbles: true,
  });
  await dragZone.dispatchEvent("pointerup", {
    pointerId: 2,
    pointerType: "touch",
    clientY: 195,
    isPrimary: true,
    bubbles: true,
  });
  await expect(dialog).toHaveCount(0);
  await expect(trigger).toBeFocused();

  // FilterBarSheet clears inline transform if resized to tablet mid-drag (panel stays mounted inline).
  const filterTrigger = page.getByRole("button", { name: "Filters (1)" });
  await filterTrigger.click();
  const filterDialog = page.getByRole("dialog", { name: "Filters" });
  await expect(filterDialog).toBeVisible();
  const filterDragZone = filterDialog.locator(".ui-bottom-sheet-drag-zone");
  await filterDragZone.dispatchEvent("pointerdown", {
    pointerId: 3,
    pointerType: "touch",
    clientY: 100,
    isPrimary: true,
    bubbles: true,
  });
  await filterDragZone.dispatchEvent("pointermove", {
    pointerId: 3,
    pointerType: "touch",
    clientY: 145,
    isPrimary: true,
    bubbles: true,
  });
  expect(await filterDialog.evaluate((el) => el.style.transform)).toBe("translateY(45px)");

  await page.setViewportSize({ width: 844, height: 600 });
  await expect(filterDialog).toHaveCount(0);
  expect(
    await page
      .locator(".ui-filter-sheet-inline")
      .evaluate((el) => (el as HTMLElement).style.transform),
  ).toBe("");
});

test("ScrollStrip renders direct <nav> container, displays edge cues, and auto-scrolls active tab into view", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const nav = page.getByRole("navigation", { name: "Workspace sections", exact: true });
  await expect(nav).toBeVisible();
  await expect(nav).toHaveClass(/page-tabs/);
  await expect(nav).toHaveAttribute("data-scroll-right", "true");

  const activateBtn = page.getByTestId("activate-reports-tab");
  await activateBtn.scrollIntoViewIfNeeded();
  const scrollYBefore = await page.evaluate(() => window.scrollY);
  await activateBtn.click();
  await expect
    .poll(() =>
      nav.evaluate((el) => {
        const active = el.querySelector<HTMLElement>('[aria-current="page"]');
        if (!active) return false;
        const container = el.getBoundingClientRect();
        const item = active.getBoundingClientRect();
        return item.left >= container.left - 1 && item.right <= container.right + 1;
      }),
    )
    .toBe(true);
  await expect(nav).toHaveAttribute("data-scroll-left", "true");
  expect(await page.evaluate(() => window.scrollY)).toBe(scrollYBefore);
});

test("ResponsiveTable stacked cards preserve ARIA table roles at 390px, print as tables, and cap sticky first column width", async ({
  page,
}) => {
  await page.setViewportSize({ width: 360, height: 800 });

  // Non-stacked matrix caps sticky first column to <= 42% of viewport width and shows scroll hint.
  const matrix = page.getByRole("region", { name: "Monthly rent breakdown" });
  await expect(matrix).toHaveAttribute("data-scrollable", "true");
  await expect(page.locator(".ui-table-scroll-hint")).toBeVisible();
  const stickyHeaderBox = await matrix.locator("tbody th").first().boundingBox();
  expect(stickyHeaderBox?.width ?? 999).toBeLessThanOrEqual(360 * 0.42 + 2);

  // Stacked table preserves ARIA table/row/rowheader/cell roles at 390px and wraps long last-child cells.
  await page.setViewportSize({ width: 390, height: 844 });
  const stackedTable = page.getByRole("table", { name: "Stacked allocations demo", exact: true });
  await expect(stackedTable).toBeVisible();
  await expect(stackedTable.getByRole("row")).toHaveCount(3);
  await expect(stackedTable.getByRole("rowheader")).toHaveCount(2);
  await expect(stackedTable.getByRole("cell")).toHaveCount(4);
  const longNotesCell = stackedTable.locator("tbody tr").nth(1).locator("td").last();
  await expect(longNotesCell).toHaveCSS("white-space", "normal");

  // All-<td> stacked table preserves ARIA roles, separates stacked cells with borders, and wraps long last-child text.
  const allTdTable = page.getByRole("table", {
    name: "Stacked all-td comparison demo",
    exact: true,
  });
  await expect(allTdTable).toBeVisible();
  await expect(allTdTable.getByRole("row")).toHaveCount(2);
  await expect(allTdTable.getByRole("cell")).toHaveCount(4);
  await expect(allTdTable.locator("tbody td").nth(1)).toHaveCSS("border-top-width", "1px");
  await expect(allTdTable.locator("tbody td").last()).toHaveCSS("white-space", "normal");

  await page.setViewportSize({ width: 320, height: 568 });
  const stackedRegion = page.getByRole("region", { name: "Stacked allocations demo" });
  const allTdRegion = page.getByRole("region", { name: "Stacked all-td comparison demo" });
  expect(await stackedRegion.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  expect(await allTdRegion.evaluate((el) => el.scrollWidth <= el.clientWidth + 1)).toBe(true);
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth)).toBe(
    true,
  );

  // Print media restores native table layout even at a narrow 390px viewport.
  await page.setViewportSize({ width: 390, height: 844 });
  await page.emulateMedia({ media: "print" });
  await expect(stackedTable).toHaveCSS("display", "table");
  await expect(stackedTable.locator("tbody tr").first()).toHaveCSS("display", "table-row");
  await page.emulateMedia({ media: "screen" });
});

test("UI-TABLET-001 Slice 2: tablet ResponsiveTable displays scroll hint and caps sticky first column <= 34% on horizontal and stackOnMobile tables", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 });

  // Horizontal-only matrix table shows scroll hint on tablet when overflowing and caps sticky first col <= 34% of container width.
  const matrix = page.getByRole("region", { name: "Monthly rent breakdown" });
  await expect(matrix).toHaveAttribute("data-scrollable", "true");
  await expect(page.locator(".ui-table-scroll-hint")).toBeVisible();
  const matrixMetrics = await matrix.evaluate((el) => {
    const th = el.querySelector("tbody th");
    return {
      containerWidth: el.clientWidth,
      colWidth: th?.getBoundingClientRect().width ?? 999,
    };
  });
  expect(matrixMetrics.colWidth).toBeLessThanOrEqual(matrixMetrics.containerWidth * 0.34 + 2);

  // stackOnMobile + stickyFirstColumn table stays horizontal at 768px and also receives the tablet sticky-column cap.
  const stackedRegion = page.getByRole("region", { name: "Stacked allocations demo" });
  await expect(stackedRegion.locator("table")).toHaveCSS("display", "table");
  const stackedMetrics = await stackedRegion.evaluate((el) => {
    const th = el.querySelector("tbody th");
    return {
      containerWidth: el.clientWidth,
      colWidth: th?.getBoundingClientRect().width ?? 999,
    };
  });
  expect(stackedMetrics.colWidth).toBeLessThanOrEqual(stackedMetrics.containerWidth * 0.34 + 2);

  // Desktop >= 1200px hides .ui-table-scroll-hint cleanly.
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(page.locator(".ui-table-scroll-hint")).toBeHidden();
});

test("UI-TABLET-001 Slice 3: StickyActionBar sticks scope=page only on tablet, publishes height var, and degrades cleanly on short/disabled/desktop", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 1024 });
  const pageBar = page.getByRole("group", { name: "Page form actions" });
  const inlineBar = page.getByRole("group", { name: "Inline actions" });

  // scope="page" sticks on tablet; scope="inline" stays static and never registers.
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");
  await expect(pageBar).toHaveCSS("position", "sticky");
  await expect(inlineBar).toHaveAttribute("data-sticky-static", "true");
  await expect(inlineBar).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toMatch(/^\d+px$/);

  // Disabled full-page form degrades to static and clears --active-sticky-bar-height (inline bar does not keep it set).
  await page.getByTestId("toggle-disabled").click();
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await expect(pageBar).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toBe("");
  await page.getByTestId("toggle-disabled").click();
  await expect(pageBar).not.toHaveAttribute("data-sticky-static", "true");

  // Short tablet landscape (<= 520px height) degrades to static and clears --active-sticky-bar-height.
  await page.setViewportSize({ width: 1024, height: 500 });
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await expect(pageBar).toHaveCSS("position", "static");
  await expect
    .poll(() =>
      page.evaluate(() =>
        document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
      ),
    )
    .toBe("");

  // Desktop >= 1200px degrades cleanly to static and keeps --active-sticky-bar-height cleared.
  await page.setViewportSize({ width: 1280, height: 800 });
  await expect(pageBar).toHaveAttribute("data-sticky-static", "true");
  await expect(pageBar).toHaveCSS("position", "static");
  expect(
    await page.evaluate(() =>
      document.documentElement.style.getPropertyValue("--active-sticky-bar-height").trim(),
    ),
  ).toBe("");
});
