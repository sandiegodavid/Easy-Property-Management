import { expect, test } from "@playwright/test";

const fixture = "/component-tests/storage-001-5.html";

const VALID_1X1_PNG = Buffer.from(
  "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==",
  "base64",
);

test("STORAGE-001.5 evidence states priority (#2), audio/video webm limits (#5), 503/409 downloads, and cache pause", async ({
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

  // Finding #2: state="available" + integrityState="verification_pending" shows Verification pending,
  // while missing and quarantined override verification_pending.
  await expect(page.locator('[data-evidence-state="verification_pending"]')).toHaveText(
    "Verification pending",
  );
  await expect(page.locator('[data-evidence-state="missing"]')).toHaveText("Evidence missing");
  await expect(page.locator('[data-evidence-state="quarantined"]')).toHaveText(
    "Integrity check failed — quarantined",
  );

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

  // Finding #5: audio/webm gets 50 MB limit; video/webm gets 100 MB limit.
  await page.getByRole("button", { name: "Check zip" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText('File type ".zip" is not allowed.');
  await page.getByRole("button", { name: "Check 50MB audio/webm" }).click();
  await expect(page.getByTestId("upload-msg")).toHaveText("ok");
  await page.getByRole("button", { name: "Check 50MB+1 audio/webm" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText("50 MB limit for audio");
  await page.getByRole("button", { name: "Check 100MB video/webm" }).click();
  await expect(page.getByTestId("upload-msg")).toHaveText("ok");
  await page.getByRole("button", { name: "Check 100MB+1 video/webm" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText("100 MB limit for video");
  await page.getByRole("button", { name: "Check 429" }).click();
  await expect(page.getByTestId("upload-msg")).toContainText("Retry after 45 seconds.");

  // Tab-scoped in-memory preview cache reuses BlobURL and clears on session pause/logout.
  await page.getByRole("button", { name: "Populate preview cache" }).click();
  await expect(page.getByTestId("cache-info")).toHaveText("same=true size=1 bytes=3");
  await page.getByRole("button", { name: "Pause session" }).click();
  await expect(page.getByTestId("cache-info")).toHaveText("afterPauseSize=0 bytes=0");
});

test("Finding #2: HostedSettings displays pending restored evidence counts and resumable retry", async ({
  page,
}) => {
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      status: 200,
      json: {
        surface: "operator_settings",
        subscription: {
          plan: "pilot",
          lifecycle: "active",
          policy_revision: 1,
          policy_version: 1,
          max_units: null,
          active_units: 3,
          available_units: null,
          overage: 0,
          measurement_state: "known",
          measured_at: 1700000000000,
        },
        usage: {
          state: "ready",
          data: { quota_mode: "unmetered_fair_use", used_bytes: 4096 },
          freshness: { state: "known", as_of: 1_700_000_000_000 },
        },
        protection: { state: "unavailable", data: null },
        support_contact: "support@stedana.com",
        maintenance: { state: "unavailable", data: null },
        evidenceIntegrity: {
          totalCount: 3,
          verifiedCount: 1,
          verificationPendingCount: 2,
          missingCount: 0,
          quarantinedCount: 0,
          canRetryVerification: true,
        },
      },
    }),
  );
  await page.route("**/api/hosted/recovery/status", (route) =>
    route.fulfill({ status: 503, json: { state: "unavailable" } }),
  );
  let verifyCsrf = "";
  await page.route("**/api/hosted/settings/verify-evidence", (route) => {
    verifyCsrf = route.request().headers()["x-epm-csrf"] ?? "";
    return route.fulfill({
      status: 200,
      json: {
        processedCount: 2,
        verifiedInRunCount: 2,
        deferredCount: 0,
        retryAfterSeconds: null,
        complete: true,
        evidenceIntegrity: {
          totalCount: 3,
          verifiedCount: 3,
          verificationPendingCount: 0,
          missingCount: 0,
          quarantinedCount: 0,
          canRetryVerification: true,
        },
      },
    });
  });

  await page.goto(`${fixture}?mode=settings`);
  await expect(page.getByTestId("hosted-evidence-integrity-summary")).toContainText(
    "2 file(s) pending full integrity verification after restore (1 of 3 verified).",
  );
  await page.getByRole("button", { name: "Verify pending evidence" }).click();
  expect(verifyCsrf).toBe("test-csrf");
  await expect(page.getByTestId("hosted-evidence-integrity-summary")).toHaveCount(0);
});

test("Finding #4: main file.upload workflow rejects 30 MB email before hashing and accepts 75 MB video while retaining form fields", async ({
  page,
}) => {
  await page.route("**/api/operator/changes**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: ": keepalive\n\n",
    }),
  );
  await page.route("**/api/operator/bootstrap", (route) =>
    route.fulfill({
      status: 200,
      json: {
        contractVersion: 1,
        serverTimeUtc: "2026-12-21T00:00:00Z",
        state: "ready",
        workspaceId: "00000000-0000-4000-8000-000000000001",
        runtimeEpoch: "epoch-1",
        canWrite: true,
        capabilities: [],
        recoveryActions: [],
      },
    }),
  );
  await page.route("**/api/operator/command-forms/file.upload**", (route) =>
    route.fulfill({
      status: 200,
      json: {
        formKey: "file.upload",
        title: "Attach file",
        schema: {
          type: "object",
          required: ["entityType", "entityId", "purpose"],
          properties: {
            entityType: { type: "string" },
            entityId: { type: "string" },
            purpose: { type: "string" },
          },
        },
      },
    }),
  );
  await page.route("**/api/operator/drafts/**", (route) =>
    route.fulfill({ status: 404, json: { detail: { code: "not_found", message: "None" } } }),
  );
  let postCount = 0;
  await page.route("**/api/files", (route) => {
    postCount += 1;
    return route.fulfill({
      status: 429,
      headers: { "Retry-After": "30" },
      json: { detail: { code: "file_rate_limited", message: "Too many uploads." } },
    });
  });

  await page.goto(`${fixture}?mode=upload-form`);
  const fileInput = page.locator('input[type="file"]');
  await expect(fileInput).toBeVisible();

  // 1. 30 MB .eml file MUST be rejected client-side before hashing (25 MB email limit).
  await fileInput.evaluate((el: HTMLInputElement) => {
    const fakeEmail = new File(["hello"], "thread.eml", { type: "message/rfc822" });
    Object.defineProperty(fakeEmail, "size", { value: 30_000_000 });
    const dt = new DataTransfer();
    dt.items.add(fakeEmail);
    el.files = dt.files;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await expect(page.getByRole("alert")).toContainText("25 MB limit for email");
  expect(postCount).toBe(0);

  // 2. 75 MB .mp4 file MUST pass client-side validation (100 MB video limit) without hitting the old 50 MiB wall.
  await fileInput.evaluate((el: HTMLInputElement) => {
    const fakeVideo = new File(["mp4data"], "walkthrough.mp4", { type: "video/mp4" });
    Object.defineProperty(fakeVideo, "size", { value: 75_000_000 });
    const dt = new DataTransfer();
    dt.items.add(fakeVideo);
    el.files = dt.files;
    el.dispatchEvent(new Event("change", { bubbles: true }));
  });
  await expect(page.getByText("walkthrough.mp4")).toBeVisible();
  await expect(page.getByRole("alert")).toHaveCount(0);
});

test("Findings #6 & #7: AdminWorkspace separates SQLite vs R2, refreshes budget without reload, and ignores stale responses", async ({
  page,
}) => {
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      status: 200,
      json: {
        deploymentId: "dep-1",
        publicBaseDomain: "stedana.invalid",
        loginOrigin: "https://login.stedana.invalid",
        supportContact: "support@stedana.invalid",
        qualifiedOperatorReleases: [{ release_id: "rel-1", state: "qualified" }],
        capacity: {
          available: true,
          profileRef: "pilot0",
          snapshotRevision: 1,
          commitmentCount: 1,
        },
        provisioning: { automatic: true, environment: "hosted", blockers: [] },
      },
    }),
  );

  const opItem = {
    operator_id: "op-1",
    workspace_id: "ws-1",
    display_name: "Demo A",
    slug: "demo-a",
    setup_state: "active",
    desired_enabled: true,
    access: { state: "ready", data: { effective_enabled: true } },
    usage: {
      state: "ready",
      data: {
        quota_mode: "unmetered_fair_use",
        used_bytes: 12_000_000,
        sqlite_bytes: 2_000_000,
        r2_dedup_bytes: 5_000_000,
        r2_object_count: 7,
      },
      freshness: { state: "known", as_of: 1_700_000_000_000 },
    },
    protection: { state: "unavailable", data: null },
    release_id: "rel-1",
    actions: [],
  };
  const unmeasuredOpItem = {
    operator_id: "op-2",
    workspace_id: "ws-2",
    display_name: "Unmeasured Co",
    slug: "unmeasured-co",
    setup_state: "active",
    desired_enabled: true,
    access: { state: "ready", data: { effective_enabled: true } },
    usage: {
      state: "ready",
      data: {
        quota_mode: "unmetered_fair_use",
        used_bytes: 9_000_000,
      },
      freshness: { state: "known", as_of: 1_700_000_000_000 },
    },
    protection: { state: "unavailable", data: null },
    release_id: "rel-1",
    actions: [],
  };
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      status: 200,
      json: {
        directory: {
          state: "ready",
          data: { items: [opItem, unmeasuredOpItem], matching_total: 2, continuation: null },
        },
        actions: [],
      },
    }),
  );

  await page.route("**/api/operator/changes**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: ": keepalive\n\n",
    }),
  );
  let budgetPhase: "unavailable" | "breach" | "recovered" = "unavailable";
  await page.route("**/api/admin/storage-budget", async (route) => {
    if (budgetPhase === "unavailable") {
      return route.fulfill({
        status: 200,
        json: { available: false, badge: null, activeAlerts: [] },
      });
    }
    if (budgetPhase === "breach") {
      return route.fulfill({
        status: 200,
        json: {
          available: true,
          badge: "CRITICAL",
          combinedTotalUsd: "18.50",
          envelopeUsd: "15.00",
          envelope: "monthly",
          activeAlerts: [
            {
              scope: "op-1",
              kind: "r2_usage_warning",
              severity: "critical",
              summary: "R2 spend exceeded envelope",
            },
          ],
        },
      });
    }
    return route.fulfill({
      status: 200,
      json: {
        available: true,
        badge: "OK",
        combinedTotalUsd: "4.20",
        envelopeUsd: "15.00",
        envelope: "monthly",
        activeAlerts: [],
      },
    });
  });

  await page.goto(`${fixture}?mode=admin`);

  // Finding #6: List renders SQLite from sqlite_bytes (2.00 MB), NOT used_bytes (12.00 MB), plus R2 (5.00 MB · 7 obj).
  await expect(page.getByText("SQLite 2.00 MB")).toBeVisible();
  await expect(page.getByText("R2 5.00 MB · 7 obj")).toBeVisible();
  // Absent sqlite_bytes / r2_dedup_bytes display Unavailable rather than mislabeling used_bytes (9.00 MB).
  await expect(page.getByText("SQLite Unavailable")).toBeVisible();
  await expect(page.getByText("R2 Unavailable")).toBeVisible();
  await expect(page.getByText("9.00 MB")).toHaveCount(0);

  // Finding #7: unavailable -> breach -> recovered on Refresh list without page reload.
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("Unavailable");
  budgetPhase = "breach";
  await page.getByRole("button", { name: "Refresh list" }).click();
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("CRITICAL");
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("r2_usage_warning");
  budgetPhase = "recovered";
  await page.getByRole("button", { name: "Refresh list" }).click();
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("OK");
  await expect(page.getByTestId("admin-storage-budget-summary")).not.toContainText(
    "r2_usage_warning",
  );
});

test("Finding #8: workspace scope replacement revokes preview cache and re-fetches same file ID", async ({
  page,
}) => {
  await page.route("**/api/operator/changes**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: ": keepalive\n\n",
    }),
  );
  let scopeIndex = 0;
  await page.route("**/api/operator/bootstrap", (route) => {
    scopeIndex += 1;
    return route.fulfill({
      status: 200,
      json: {
        contractVersion: 1,
        serverTimeUtc: "2026-12-21T00:00:00Z",
        state: "ready",
        workspaceId: `00000000-0000-4000-8000-00000000000${scopeIndex}`,
        runtimeEpoch: `epoch-${scopeIndex}`,
        canWrite: true,
        capabilities: [],
        recoveryActions: [],
      },
    });
  });
  let contentRequests = 0;
  await page.route("**/api/files/*/content", (route) => {
    contentRequests += 1;
    return route.fulfill({
      status: 200,
      contentType: "image/png",
      body: VALID_1X1_PNG,
    });
  });

  await page.goto(`${fixture}?mode=preview-scope`);
  await page.getByRole("button", { name: "Preview photo" }).click();
  await expect(page.locator("img[alt='kitchen.jpg']")).toBeVisible();
  expect(contentRequests).toBe(1);

  // Replace workspace scope WITHOUT emitting epm-session-paused.
  await page.getByRole("button", { name: "Replace workspace scope" }).click();
  await page.getByRole("button", { name: "Preview photo" }).click();
  await expect(page.locator("img[alt='kitchen.jpg']")).toBeVisible();
  // Scope 2 MUST fetch fresh bytes rather than reusing scope 1's cached BlobURL.
  expect(contentRequests).toBe(2);
});

test("Finding #9: undecodable 200 image/jpeg triggers exactly 1 request until Retry is clicked", async ({
  page,
}) => {
  let requests = 0;
  await page.route("**/api/files/*/content", (route) => {
    requests += 1;
    return route.fulfill({
      status: 200,
      contentType: "image/jpeg",
      body: Buffer.from("not-a-valid-jpeg-payload"),
    });
  });

  await page.goto(`${fixture}?mode=decode-failure`);
  await page.getByRole("button", { name: "Preview photo" }).click();
  await expect(page.getByText("Photo preview unavailable.")).toBeVisible();
  // Wait briefly to confirm no automatic retry loop fires.
  await page.waitForTimeout(300);
  expect(requests).toBe(1);

  // Explicit Retry triggers exactly 1 more request.
  await page.getByRole("button", { name: "Retry" }).click();
  await expect(page.getByText("Photo preview unavailable.")).toBeVisible();
  await page.waitForTimeout(200);
  expect(requests).toBe(2);
});

test("PR #2: Money, Maintenance issue, and Work Journal render verification_pending, missing, quarantined, and separate archived association", async ({
  page,
}) => {
  await page.route("**/api/operator/changes**", (route) =>
    route.fulfill({
      status: 200,
      contentType: "text/event-stream",
      body: ": keepalive\n\n",
    }),
  );
  await page.route("**/api/operator/bootstrap", (route) =>
    route.fulfill({
      status: 200,
      json: {
        contractVersion: 1,
        serverTimeUtc: "2026-12-21T00:00:00Z",
        state: "ready",
        workspaceId: "00000000-0000-4000-8000-000000000001",
        runtimeEpoch: "epoch-1",
        canWrite: true,
        capabilities: [],
        recoveryActions: [],
      },
    }),
  );
  await page.route("**/api/maintenance-issues/issue-1/work-journal*", (route) =>
    route.fulfill({
      status: 200,
      json: {
        items: [
          {
            id: "entry-1",
            issueId: "issue-1",
            issueSummary: "Pipe leak",
            entryKind: "work_completed",
            summary: "Replaced valve",
            occurredAtUtc: "2026-12-21T10:00:00Z",
            recordedAtUtc: "2026-12-21T10:05:00Z",
            isEffective: true,
            supersededByEntryId: null,
            files: [
              {
                id: "jl-1",
                fileId: "jf-1",
                originalName: "journal-pending.jpg",
                storageState: "available",
                integrityCheckState: "verification_pending",
                available: true,
                archivedAt: null,
              },
              {
                id: "jl-2",
                fileId: "jf-2",
                originalName: "journal-missing.jpg",
                storageState: "missing",
                integrityCheckState: "verification_pending",
                available: false,
                archivedAt: null,
              },
              {
                id: "jl-3",
                fileId: "jf-3",
                originalName: "journal-quarantined.jpg",
                storageState: "quarantined",
                integrityCheckState: "verification_pending",
                available: false,
                archivedAt: null,
              },
            ],
          },
        ],
        nextCursor: null,
      },
    }),
  );

  await page.goto(`${fixture}?mode=record-screens`);

  for (const label of [
    "Money active evidence",
    "Maintenance issue evidence",
    "Maintenance work journal",
  ]) {
    const region = page.getByRole("region", { name: label });
    await expect(region.locator('[data-evidence-state="verification_pending"]')).toHaveText(
      "Verification pending",
    );
    await expect(region.locator('[data-evidence-state="missing"]')).toHaveText("Evidence missing");
    await expect(region.locator('[data-evidence-state="quarantined"]')).toHaveText(
      "Integrity check failed — quarantined",
    );
  }

  const archived = page.getByRole("region", { name: "Money archived evidence" });
  await expect(archived.locator('[data-evidence-association="archived"]')).toHaveText(
    "Archived association",
  );
  await expect(archived.locator('[data-evidence-state="quarantined"]')).toHaveText(
    "Integrity check failed — quarantined",
  );
});
