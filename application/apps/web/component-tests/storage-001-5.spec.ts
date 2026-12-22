import { expect, test } from "@playwright/test";

const fixture = "/component-tests/storage-001-5.html";

test("STORAGE-001.5 evidence states, 503 retry, 409 quarantine, upload validation, and preview cache lifecycle", async ({
  page,
}) => {
  let downloadAttempts = 0;
  await page.route("**/api/files/file-503/content", (route) => {
    downloadAttempts += 1;
    if (downloadAttempts === 1) {
      return route.fulfill({ status: 503, json: { code: "file_provider_unavailable" } });
    }
    return route.fulfill({
      status: 200,
      contentType: "image/jpeg",
      headers: { "Cache-Control": "no-store", "X-Content-Type-Options": "nosniff" },
      body: Buffer.from("jpeg-bytes"),
    });
  });
  await page.route("**/api/files/file-409/content", (route) =>
    route.fulfill({ status: 409, json: { code: "file_integrity_failed" } }),
  );

  await page.goto(fixture);

  // Distinct accessible states for verification_pending, missing, quarantined.
  await expect(page.getByText("Verification pending")).toBeVisible();
  await expect(page.getByText("Evidence missing")).toBeVisible();
  await expect(page.getByText("Integrity check failed — quarantined")).toBeVisible();

  // 503 file_provider_unavailable shows inline retryable notice, then succeeds on Retry.
  await page.getByRole("link", { name: "Download pending photo" }).click();
  await expect(page.getByTestId("file-download-error")).toContainText(
    "Evidence temporarily unavailable — retry later.",
  );
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByTestId("file-download-error")).toHaveCount(0);
  expect(downloadAttempts).toBe(2);

  // 409 file_integrity_failed shows distinct quarantined error without retry button.
  await page.getByRole("link", { name: "Download quarantined video" }).click();
  await expect(page.getByTestId("file-download-error")).toContainText(
    "Integrity check failed — this file is quarantined.",
  );

  // Upload category validation & 429 rate-limit error formatting.
  await page.getByRole("button", { name: "Check zip" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText('File type ".zip" is not allowed.');
  await page.getByRole("button", { name: "Check 100MB video" }).click();
  await expect(page.getByTestId("upload-msg")).toHaveText("ok");
  await page.getByRole("button", { name: "Check 100MB+1 video" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText("100 MB limit for video");
  await page.getByRole("button", { name: "Check 429" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText("Retry after 45 seconds.");

  // Tab-scoped in-memory preview cache reuses BlobURL and clears on session pause/logout.
  await page.getByRole("button", { name: "Populate preview cache" }).click();
  await expect(page.getByTestId("cache-info")).toHaveText("same=true size=1 bytes=3");
  await page.getByRole("button", { name: "Pause session" }).click();
  await expect(page.getByTestId("cache-info")).toHaveText("afterPauseSize=0 bytes=0");
});
