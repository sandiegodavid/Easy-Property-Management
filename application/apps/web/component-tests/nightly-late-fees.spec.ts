import { expect, test } from "@playwright/test";

test("hosted fee queue shows the last nightly outcome independently of its ledger reads", async ({
  page,
}) => {
  const workspaceId = "00000000-0000-4000-8000-000000000002";
  const instant = "2026-11-29T01:30:00Z";
  let outcome: string | null = "timed_out";
  let statusReads = 0;
  const ledgerReads: (string | null)[] = [];
  await page.route("**/api/operator/bootstrap", (route) =>
    route.fulfill({
      json: {
        contractVersion: 1,
        state: "ready",
        serverTimeUtc: instant,
        workspaceId,
        runtimeEpoch: "current-runtime",
        canWrite: false,
        capabilities: ["records.read"],
        recoveryActions: [],
      },
    }),
  );
  await page.route("**/api/operator/changes", (route) =>
    route.fulfill({ json: { workspaceId, runtimeEpoch: "current-runtime", sourceRevision: "1" } }),
  );
  await page.route("**/api/operator/properties?*", (route) =>
    route.fulfill({ json: { items: [], nextCursor: null } }),
  );
  await page.route("**/api/leases/directory?*", (route) =>
    route.fulfill({ json: { items: [], nextCursor: null } }),
  );
  await page.route("**/api/late-fee-assessments?*", (route) => {
    const params = new URL(route.request().url()).searchParams;
    const cursor = params.get("cursor");
    ledgerReads.push(cursor);
    expect(params.get("pageSize")).toBe("24");
    return route.fulfill({ json: { items: [], nextCursor: cursor ? null : "next-fees" } });
  });
  await page.route("**/api/late-fees/nightly-status", (route) => {
    statusReads++;
    expect(route.request().method()).toBe("GET");
    return route.fulfill({
      json: { attempt: outcome ? { outcome, cutoff: instant, completedAt: instant } : null },
    });
  });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/component-tests/nightly-late-fees.html");
  const queue = page.getByRole("region", { name: "Late fees queue" });
  await expect(queue.getByText("Nightly late-fee assessment", { exact: true })).toBeVisible();
  await expect(queue.getByText("The last assessment timed out.", { exact: false })).toBeVisible();
  await expect(queue.locator("time")).toHaveAttribute("datetime", instant);
  await expect(queue.getByText("No assessed late fees match these filters.")).toBeVisible();
  await expect(queue.getByText(/backup failed|backup unavailable/i)).toHaveCount(0);
  expect(ledgerReads).toEqual([null]);
  await queue.getByRole("button", { name: "Next results" }).click();
  await expect(queue.getByRole("button", { name: "Next results" })).toHaveCount(0);
  expect(ledgerReads).toEqual([null, "next-fees"]);

  outcome = "completed";
  await page.reload();
  await expect(queue.getByText(/Completed\. Last attempt ended/)).toBeVisible();
  outcome = null;
  await page.reload();
  await expect(queue.getByText("Nightly assessment status is unavailable.")).toBeVisible();

  const hostedReads = statusReads;
  await page.goto("/component-tests/nightly-late-fees.html?mode=local");
  await expect(queue.getByText("No assessed late fees match these filters.")).toBeVisible();
  await expect(queue.getByText("Nightly late-fee assessment", { exact: true })).toHaveCount(0);
  expect(statusReads).toBe(hostedReads);
});
