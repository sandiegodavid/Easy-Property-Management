import { test, expect } from "@playwright/test";
import { requireProtection, ownedDraft, requireCleanup } from "../tests-hosted/smoke-checks";
test("ready but overdue protection stops the canary", () => {
  const now = Date.now();
  const proof = {
    status: "protected",
    state: "healthy",
    last_verified_at: now,
    point_age_ms: 0,
    proof_ref: "point:1",
  };
  requireProtection({ state: "ready", data: proof }, now);
  expect(() =>
    requireProtection(
      { state: "ready", data: { ...proof, status: "degraded", state: "overdue" } },
      now,
    ),
  ).toThrow(/verified backup/);
  expect(() => requireProtection({ state: "ready", data: proof }, now + 86400000)).toThrow(
    /verified backup/,
  );
});
test("cleanup rejects conflict and excludes an older tagged draft", async ({ page }) => {
  expect(() => requireCleanup({ ok: () => false, status: () => 409 })).toThrow(/409/);
  await page.setContent(
    '<ul><li>[SMOKE-other] Jordan<a href="?resume=old">Continue</a></li><li>[SMOKE-this] Jordan<a href="?resume=new">Continue</a></li></ul>',
  );
  await expect(ownedDraft(page, "[SMOKE-this] Jordan", "new")).toHaveCount(1);
  await expect(ownedDraft(page, "[SMOKE-this] Jordan", "old")).toHaveCount(0);
  await expect(page.getByText(/SMOKE-other/)).toBeVisible();
});
