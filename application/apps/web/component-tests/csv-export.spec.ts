import { expect, test, type Page } from "@playwright/test";
import axe from "axe-core";

declare global {
  interface Window {
    axe: typeof axe;
  }
}

const FIXTURE = "/component-tests/csv-export.html";

const BASE_BOOTSTRAP = {
  contractVersion: 1,
  state: "ready",
  workspaceId: "22222222-2222-4222-8222-222222222222",
  runtimeEpoch: "epoch-1",
  canWrite: true,
  serverTimeUtc: "2026-12-30T16:00:00Z",
  capabilities: ["operator.preferences"],
  preferencesState: "available",
  preferences: {
    appearance: "light",
    destinationOrder: ["home", "properties", "settings"],
    hiddenDestinationIds: [],
    revision: 1,
    updatedAt: "2026-12-30T16:00:00Z",
  },
  degradedModules: [],
  recoveryActions: [],
};

const CATALOG = {
  formatVersion: "1.0",
  coverageScope: "core_records",
  accessMode: "standalone",
  outstandingMilestoneBCategories: ["maintenance", "inspections", "tasks", "communications"],
  readBlockedModules: [],
  sourceReadOnlyWarning: false,
  reusableSelection: ["portfolio/properties"],
  categories: [
    {
      key: "portfolio",
      label: "Portfolio",
      description: "Properties and spaces.",
      milestone: "A",
      available: true,
    },
    {
      key: "people",
      label: "People",
      description: "Owners, tenants, and providers.",
      milestone: "A",
      available: true,
    },
    {
      key: "money",
      label: "Money",
      description: "Consolidated financial activity.",
      milestone: "A",
      available: true,
    },
  ],
  datasets: [
    {
      key: "portfolio/properties",
      category: "portfolio",
      label: "Properties",
      description: "Recorded properties.",
      milestone: "A",
      selectable: true,
      dependencies: [],
      requiredDisclosure: null,
      hasPrivateFields: true,
      isFinancial: false,
      available: true,
      unavailableReason: null,
    },
    {
      key: "people/providers",
      category: "people",
      label: "Providers",
      description: "Service providers.",
      milestone: "A",
      selectable: true,
      dependencies: [],
      requiredDisclosure: null,
      hasPrivateFields: true,
      isFinancial: false,
      available: true,
      unavailableReason: null,
    },
    {
      key: "people/provider_references",
      category: "people",
      label: "Provider references",
      description: "Optional provider references.",
      milestone: "A",
      selectable: true,
      dependencies: ["people/providers"],
      requiredDisclosure: "include_provider_references",
      hasPrivateFields: false,
      isFinancial: false,
      available: true,
      unavailableReason: null,
    },
    {
      key: "money/financial_activity",
      category: "money",
      label: "Financial activity",
      description: "Consolidated financial activity.",
      milestone: "A",
      selectable: true,
      dependencies: ["portfolio/properties"],
      requiredDisclosure: null,
      hasPrivateFields: false,
      isFinancial: true,
      available: true,
      unavailableReason: null,
    },
  ],
  limits: {
    maxActiveGenerations: 1,
    maxAvailableArchives: 2,
    maxConcurrentDownloads: 2,
    maxRollingHourGenerations: 5,
    maxRollingDayGenerations: 20,
    artifactLifetimeMinutes: 15,
    maxCsvRows: 1000000,
    maxUncompressedMiB: 512,
    maxZipMiB: 128,
  },
};

function makeOperation(overrides: Record<string, unknown> = {}) {
  const now = Date.now();
  return {
    operationId: "op-a12-1111-2222-333333333333",
    supportReference: "OP-A12-1111",
    acceptedVersion: "1.0",
    coverageScope: "core_records",
    selectionDigest: "a".repeat(64),
    lifecycleState: "complete",
    stage: "complete",
    artifactState: "available",
    reasonCode: null,
    disclosures: {
      includePrivateNotes: false,
      includeCommunicationContent: false,
      includeUnsentDrafts: false,
      includeProviderReferences: false,
    },
    selectedDatasetCount: 2,
    includedDatasetCount: 2,
    failedDatasetCount: 0,
    totalRowCount: 42,
    packageBytes: 12_288,
    snapshotAtUtc: "2026-12-30T16:00:00Z",
    createdAt: now - 5_000,
    startedAt: now - 4_000,
    completedAt: now - 1_000,
    expiresAt: now + 15 * 60_000,
    statusUrl: "/api/hosted/exports/op-a12-1111-2222-333333333333",
    datasets: [
      {
        datasetKey: "portfolio/properties",
        selectionOrigin: "selected",
        outcomeStatus: "included",
        rowCount: 12,
        reasonCode: null,
        dependencyReasonCode: null,
        warningCount: 0,
      },
      {
        datasetKey: "money/financial_activity",
        selectionOrigin: "selected",
        outcomeStatus: "included",
        rowCount: 30,
        reasonCode: null,
        dependencyReasonCode: null,
        warningCount: 0,
      },
    ],
    protectedSummary: {
      isPartial: false,
      snapshotAtUtc: "2026-12-30T16:00:00Z",
      completedAtUtc: "2026-12-30T16:00:03Z",
      coverageScope: "core_records",
      formatVersion: "1.0",
      warnings: [],
      financialSummary: {
        dateCoverageStart: "2026-01-01",
        dateCoverageEnd: "2026-12-30",
        asOfUtc: "2026-12-30T16:00:00Z",
        metrics: { money_in: "$12,000.00", money_out: "$2,500.00" },
        caveats: ["Internal deposit transfers cancel out of cash flow."],
      },
      extraNotes: [],
    },
    ...overrides,
  };
}

async function mockBootstrap(
  page: Page,
  member: { role: string; capabilities: string[] } | null = null,
) {
  await page.route("**/api/operator/bootstrap", (route) =>
    route.fulfill({
      json: {
        ...BASE_BOOTSTRAP,
        currentMember: member
          ? {
              memberId: "00000000-0000-4000-8000-000000000011",
              displayName: "Pat Member",
              role: member.role,
              capabilities: member.capabilities,
              pendingPrimaryTransfer: null,
              pendingBreakGlass: null,
            }
          : null,
      },
    }),
  );
}

test("polls active progress stages without invented percentages, cancels pending export, and handles delete dialog", async ({
  page,
}) => {
  await mockBootstrap(page, null);
  let pollStep = 0;
  let deleted = false;
  let cancelCalled = false;

  await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: CATALOG }));
  await page.route("**/api/hosted/exports", (route) => {
    if (route.request().method() === "GET") {
      const current = deleted
        ? makeOperation({ artifactState: "deleted", protectedSummary: null })
        : pollStep === 0
          ? makeOperation({
              lifecycleState: cancelCalled ? "canceling" : "generating",
              stage: cancelCalled ? "canceling" : "generating",
              artifactState: "none",
              protectedSummary: null,
            })
          : makeOperation();
      return route.fulfill({ json: { items: [current] } });
    }
    return route.continue();
  });
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333", (route) => {
    pollStep += 1;
    if (deleted) {
      return route.fulfill({
        json: makeOperation({ artifactState: "deleted", protectedSummary: null }),
      });
    }
    if (pollStep === 1) {
      return route.fulfill({
        json: makeOperation({
          lifecycleState: cancelCalled ? "canceling" : "generating",
          stage: cancelCalled ? "canceling" : "generating",
          artifactState: "none",
          protectedSummary: null,
        }),
      });
    }
    return route.fulfill({ json: makeOperation() });
  });
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333/cancel", (route) => {
    cancelCalled = true;
    return route.fulfill({
      json: makeOperation({
        lifecycleState: "canceling",
        stage: "canceling",
        artifactState: "none",
        protectedSummary: null,
      }),
    });
  });
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333/download", (route) =>
    route.fulfill({
      status: 200,
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="Stedana-Export-2026-12-30-160000-UTC.zip"',
      },
      body: Buffer.from("PK\x03\x04demo"),
    }),
  );
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333/artifact", (route) => {
    deleted = true;
    return route.fulfill({
      json: makeOperation({ artifactState: "deleted", protectedSummary: null }),
    });
  });

  await page.goto(FIXTURE);

  await expect(page.getByTestId("csv-export-progress-panel")).toBeVisible();
  await expect(page.getByTestId("csv-export-stage-label")).toContainText("Preparing records");
  await expect(page.getByRole("progressbar")).toHaveCount(0);

  await page.getByTestId("csv-export-cancel-btn").click();
  expect(cancelCalled).toBe(true);
  await expect(page.getByTestId("csv-export-stage-label")).toContainText("Canceling");

  // Next poll transitions to Ready with reconciled Money summary.
  await expect(page.getByTestId("csv-export-result-panel")).toBeVisible({ timeout: 5_000 });
  await expect(page.getByTestId("csv-money-summary")).toContainText("$12,000.00");

  // Explicit click download shows "Download started".
  await page.getByTestId("csv-download-btn").click();
  await expect(page.getByTestId("csv-download-started")).toContainText("Download started");

  // Delete server copy opens native <dialog>, safe action focused, Cancel returns focus to trigger,
  // Confirm deletes and moves focus to result heading.
  const deleteTrigger = page.getByTestId("csv-delete-server-copy-btn");
  await deleteTrigger.click();
  const dialog = page.getByTestId("csv-delete-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog.getByRole("button", { name: "Keep server copy" })).toBeFocused();
  await dialog.getByRole("button", { name: "Keep server copy" }).click();
  await expect(dialog).toBeHidden();
  await expect(deleteTrigger).toBeFocused();
  expect(deleted).toBe(false);

  await deleteTrigger.click();
  await dialog.getByRole("button", { name: "Delete server copy" }).click();
  await expect(page.getByTestId("csv-unavailable-artifact-notice")).toContainText(
    "server copy of this export has been deleted",
  );
  await expect(page.getByTestId("csv-export-result-heading")).toBeFocused();
  await expect(page.getByTestId("csv-money-summary")).toHaveCount(0);
});

test("partial export warning, Retry failed categories resets disclosures, and hosted download step-up works", async ({
  page,
}) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  const partialOp = makeOperation({
    lifecycleState: "partial",
    stage: "partial",
    includedDatasetCount: 1,
    failedDatasetCount: 1,
    datasets: [
      {
        datasetKey: "portfolio/properties",
        selectionOrigin: "selected",
        outcomeStatus: "included",
        rowCount: 12,
        reasonCode: null,
        dependencyReasonCode: null,
        warningCount: 0,
      },
      {
        datasetKey: "money/financial_activity",
        selectionOrigin: "selected",
        outcomeStatus: "failed",
        rowCount: null,
        reasonCode: "money_reconciliation_failed",
        dependencyReasonCode: null,
        warningCount: 0,
      },
    ],
    protectedSummary: {
      isPartial: true,
      snapshotAtUtc: "2026-12-30T16:00:00Z",
      completedAtUtc: "2026-12-30T16:00:03Z",
      coverageScope: "core_records",
      formatVersion: "1.0",
      warnings: ["Money reconciliation failed."],
      financialSummary: null,
      extraNotes: [],
    },
  });

  const previewBodies: Array<{ datasets: string[]; disclosures: Record<string, boolean> }> = [];
  let downloadAttempts = 0;

  await page.route("**/api/hosted/exports/catalog", (route) =>
    route.fulfill({ json: { ...CATALOG, accessMode: "hosted" } }),
  );
  await page.route("**/api/hosted/exports", (route) =>
    route.fulfill({ json: { items: [partialOp] } }),
  );
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333", (route) =>
    route.fulfill({ json: partialOp }),
  );
  await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333/download", (route) => {
    downloadAttempts += 1;
    if (downloadAttempts === 1) {
      return route.fulfill({
        status: 403,
        json: {
          code: "download_verification_required",
          message: "Fresh step-up verification is required to download this export.",
        },
      });
    }
    return route.fulfill({
      status: 200,
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="Stedana-Export-PARTIAL-2026-12-30.zip"',
      },
      body: Buffer.from("PK\x03\x04partial"),
    });
  });
  await page.route(
    "**/api/hosted/exports/op-a12-1111-2222-333333333333/challenges/download",
    (route) =>
      route.fulfill({
        json: {
          challengeId: "chg-dl-001",
          requestHash: "b".repeat(64),
          expiresAt: Date.now() + 300_000,
          reauthUrl:
            "/auth/start?recent_challenge=chg-dl-001&return_to=%2Fsettings%2Fdata%2Fexport",
        },
      }),
  );
  await page.route("**/api/hosted/exports/preview", async (route) => {
    const body = route.request().postDataJSON() as {
      datasets: string[];
      disclosures: Record<string, boolean>;
    };
    previewBodies.push(body);
    await route.fulfill({
      json: {
        formatVersion: "1.0",
        coverageScope: "core_records",
        selectionDigest: "c".repeat(64),
        selectedDatasets: body.datasets.map((k) => ({
          datasetKey: k,
          category: k.split("/")[0],
          label: k,
          selectionOrigin: "selected",
          estimatedRows: null,
          dependencies: [],
        })),
        requiredDependencies: [],
        blockedDatasets: [],
        estimatesAvailable: false,
        estimatedAtUtc: null,
        showPrivateNotes: false,
        showProviderReferences: false,
        showCommunicationContent: false,
        showUnsentDrafts: false,
        requiresSensitiveAcknowledgement: false,
        disclaimers: ["Current snapshot only."],
        warnings: ["Row count estimates are temporarily unavailable."],
        sourceReadOnlyWarning: false,
        verificationBinding: {
          formatVersion: "1.0",
          selectionDigest: "c".repeat(64),
          requiresSensitiveAcknowledgement: false,
        },
      },
    });
  });

  await page.goto(`${FIXTURE}?mode=hosted`);

  await expect(page.getByTestId("csv-partial-warning")).toContainText("Your export is incomplete");
  await expect(page.getByTestId("csv-partial-warning")).toContainText(
    "No financial totals are available",
  );

  // Download triggers fresh download step-up when 5-min grant elapsed.
  await page.getByTestId("csv-download-btn").click();
  await expect(page.getByTestId("csv-download-step-up-panel")).toBeVisible();
  await page
    .getByLabel("Download verification grant (manual fallback)")
    .fill("signed-dl-grant-1234567890");
  await page.getByRole("button", { name: "Verify and download" }).click();
  await expect(page.getByTestId("csv-download-started")).toContainText("Download started");

  // Retry failed categories selects only Money and clears sensitive options.
  await page.getByTestId("csv-retry-failed-btn").click();
  await expect(page.getByTestId("csv-export-review")).toBeVisible();
  expect(previewBodies[0]?.datasets).toEqual(["money/financial_activity"]);
  expect(previewBodies[0]?.disclosures.includePrivateNotes).toBe(false);
  expect(previewBodies[0]?.disclosures.includeProviderReferences).toBe(false);
});

test("quiet shell status link shows for Primary outside export route and makes zero requests for Administrator", async ({
  page,
}) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  await page.route("**/api/hosted/exports", (route) =>
    route.fulfill({
      json: {
        items: [
          makeOperation({
            lifecycleState: "generating",
            stage: "generating",
            artifactState: "none",
            protectedSummary: null,
          }),
        ],
      },
    }),
  );

  await page.goto(`${FIXTURE}?mode=hosted&route=/home`);
  await expect(page.getByTestId("csv-export-shell-status")).toContainText(
    "CSV export: Preparing records",
  );
  await expect(page.getByRole("link", { name: "View export progress" })).toHaveAttribute(
    "href",
    "/settings/data/export",
  );

  // Administrator sees no shell link and makes zero calls to /api/hosted/exports.
  let exportApiCalls = 0;
  await page.unroute("**/api/hosted/exports");
  await page.unroute("**/api/operator/bootstrap");
  await mockBootstrap(page, { role: "administrator", capabilities: ["portfolio.read"] });
  await page.route("**/api/hosted/exports**", (route) => {
    exportApiCalls += 1;
    return route.fulfill({ status: 403, json: { code: "insufficient_role" } });
  });

  await page.goto(`${FIXTURE}?mode=hosted&route=/home`);
  await expect(page.getByTestId("other-page")).toBeVisible();
  await expect(page.getByTestId("csv-export-shell-status")).toHaveCount(0);
  expect(exportApiCalls).toBe(0);
});

test("recovers uncertain submission by request key without double-admit and blocks download on expired archive", async ({
  page,
}) => {
  await mockBootstrap(page, null);
  let byKeyCalls = 0;
  let admitAttempts = 0;
  const recoveredOp = makeOperation({
    operationId: "op-a12-recov-0000-000000000001",
    supportReference: "OP-A12-RECOV",
    lifecycleState: "complete",
    stage: "complete",
    artifactState: "expired",
    expiresAt: Date.now() - 60_000,
    protectedSummary: null,
  });

  await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: CATALOG }));
  await page.route("**/api/hosted/exports/preview", (route) =>
    route.fulfill({
      json: {
        formatVersion: "1.0",
        coverageScope: "core_records",
        selectionDigest: "d".repeat(64),
        selectedDatasets: [
          {
            datasetKey: "portfolio/properties",
            category: "portfolio",
            label: "Properties",
            selectionOrigin: "selected",
            estimatedRows: 5,
            dependencies: [],
          },
        ],
        requiredDependencies: [],
        blockedDatasets: [],
        estimatesAvailable: true,
        estimatedAtUtc: "2026-12-30T16:00:00Z",
        showPrivateNotes: true,
        showProviderReferences: false,
        showCommunicationContent: false,
        showUnsentDrafts: false,
        requiresSensitiveAcknowledgement: false,
        disclaimers: ["Current snapshot only."],
        warnings: [],
        sourceReadOnlyWarning: false,
        verificationBinding: {
          formatVersion: "1.0",
          selectionDigest: "d".repeat(64),
          requiresSensitiveAcknowledgement: false,
        },
      },
    }),
  );
  await page.route("**/api/hosted/exports", (route) => {
    if (route.request().method() === "POST") {
      admitAttempts += 1;
      return route.abort("failed");
    }
    return route.fulfill({ json: { items: byKeyCalls > 0 ? [recoveredOp] : [] } });
  });
  await page.route("**/api/hosted/exports/by-key/*", (route) => {
    byKeyCalls += 1;
    return route.fulfill({ json: recoveredOp });
  });
  await page.route("**/api/hosted/exports/op-a12-recov-0000-000000000001", (route) =>
    route.fulfill({ json: recoveredOp }),
  );

  await page.goto(FIXTURE);
  await page.getByTestId("csv-review-btn").click();
  await expect(page.getByTestId("csv-export-review")).toBeVisible();
  await page.getByLabel(/Confirm preparing this unencrypted CSV export/).check();
  await page.getByTestId("csv-prepare-btn").click();

  await expect(page.getByTestId("csv-export-result-panel")).toBeVisible();
  expect(admitAttempts).toBe(1);
  expect(byKeyCalls).toBeGreaterThanOrEqual(1);
  await expect(page.getByTestId("csv-unavailable-artifact-notice")).toContainText("has expired");
  await expect(page.getByTestId("csv-download-btn")).toHaveCount(0);
});

test("A12-01, A12-02, A12-05, A12-06: same-tab download requires explicit click, history inspection survives active polling, shell stops on 401, retry refreshes catalog", async ({
  page,
}) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  let downloadCalls = 0;
  let catalogFetches = 0;

  const pendingOp = makeOperation({
    operationId: "op-a12-pend-0000-000000000001",
    supportReference: "OP-A12-PEND",
    lifecycleState: "generating",
    stage: "generating",
    artifactState: "none",
    protectedSummary: null,
  });
  const historyOp = makeOperation({
    operationId: "op-a12-hist-0000-000000000002",
    supportReference: "OP-A12-HIST",
    lifecycleState: "partial",
    stage: "partial",
    includedDatasetCount: 1,
    failedDatasetCount: 1,
    datasets: [
      {
        datasetKey: "portfolio/properties",
        selectionOrigin: "selected",
        outcomeStatus: "included",
        rowCount: 12,
        reasonCode: null,
        dependencyReasonCode: null,
        warningCount: 0,
      },
      {
        datasetKey: "money/financial_activity",
        selectionOrigin: "selected",
        outcomeStatus: "skipped",
        rowCount: null,
        reasonCode: "source_module_read_blocked",
        dependencyReasonCode: null,
        warningCount: 0,
      },
    ],
    protectedSummary: {
      isPartial: true,
      snapshotAtUtc: "2026-12-30T16:00:00Z",
      completedAtUtc: "2026-12-30T16:00:03Z",
      coverageScope: "core_records",
      formatVersion: "1.0",
      warnings: [],
      financialSummary: null,
      extraNotes: [],
    },
  });

  await page.route("**/api/hosted/exports/catalog", (route) => {
    catalogFetches += 1;
    // First catalog fetch has Money read-blocked; second fetch (on retry) restores Money!
    const datasets = CATALOG.datasets.map((ds) =>
      ds.key === "money/financial_activity" && catalogFetches === 1
        ? { ...ds, available: false, unavailableReason: "source_module_read_blocked" }
        : ds,
    );
    return route.fulfill({ json: { ...CATALOG, accessMode: "hosted", datasets } });
  });
  await page.route("**/api/hosted/exports", (route) =>
    route.fulfill({ json: { items: [pendingOp, historyOp] } }),
  );
  await page.route("**/api/hosted/exports/op-a12-pend-0000-000000000001", (route) =>
    route.fulfill({ json: pendingOp }),
  );
  await page.route("**/api/hosted/exports/op-a12-hist-0000-000000000002", (route) =>
    route.fulfill({ json: historyOp }),
  );
  await page.route("**/api/hosted/exports/op-a12-hist-0000-000000000002/download", (route) => {
    downloadCalls += 1;
    return route.fulfill({
      status: 200,
      headers: {
        "Content-Type": "application/zip",
        "Content-Disposition": 'attachment; filename="Stedana-Export-HIST.zip"',
      },
      body: Buffer.from("PK\x03\x04hist"),
    });
  });
  await page.route("**/api/hosted/exports/preview", (route) =>
    route.fulfill({
      json: {
        formatVersion: "1.0",
        coverageScope: "core_records",
        selectionDigest: "e".repeat(64),
        selectedDatasets: [
          {
            datasetKey: "money/financial_activity",
            category: "money",
            label: "Financial activity",
            selectionOrigin: "selected",
            estimatedRows: 10,
            dependencies: [],
          },
        ],
        requiredDependencies: [],
        blockedDatasets: [],
        estimatesAvailable: true,
        estimatedAtUtc: "2026-12-30T16:00:00Z",
        showPrivateNotes: false,
        showProviderReferences: false,
        showCommunicationContent: false,
        showUnsentDrafts: false,
        requiresSensitiveAcknowledgement: false,
        disclaimers: ["Current snapshot only."],
        warnings: [],
        sourceReadOnlyWarning: false,
        verificationBinding: {
          formatVersion: "1.0",
          selectionDigest: "e".repeat(64),
          requiresSensitiveAcknowledgement: false,
        },
      },
    }),
  );

  // Seed a valid in-flight download step-up draft in sessionStorage & return with #recent_auth_grant.
  await page.addInitScript(() => {
    sessionStorage.setItem(
      "epm:csv-export:download-stepup:22222222-2222-4222-8222-222222222222",
      JSON.stringify({
        operationId: "op-a12-hist-0000-000000000002",
        challenge: {
          challengeId: "chg-dl-sametab",
          requestHash: "b".repeat(64),
          expiresAt: Date.now() + 240_000,
        },
        savedAt: Date.now(),
      }),
    );
  });

  await page.goto(
    `${FIXTURE}?mode=hosted#recent_auth_grant=signed-sametab-dl-grant-123456&challenge_id=chg-dl-sametab`,
  );

  // A12-01: Must NOT auto-download on mount; must present an explicit verified download button.
  await expect(page.getByTestId("csv-verified-download-btn")).toBeVisible();
  expect(downloadCalls).toBe(0);

  // A12-02: Both active progress AND inspected historical result coexist across polling ticks.
  await expect(page.getByTestId("csv-export-progress-panel")).toBeVisible();
  await expect(page.getByTestId("csv-export-result-panel")).toContainText("OP-A12-HIST");
  await page.waitForTimeout(1_800);
  await expect(page.getByTestId("csv-export-result-panel")).toContainText("OP-A12-HIST");

  // Explicit click starts the verified download.
  await page.getByTestId("csv-verified-download-btn").click();
  expect(downloadCalls).toBe(1);
  await expect(page.getByTestId("csv-download-started")).toContainText("Download started");

  // A12-06: Retry failed categories refreshes /catalog so recovered Money becomes selectable!
  await page.getByTestId("csv-retry-failed-btn").click();
  await expect(page.getByTestId("csv-export-review")).toBeVisible();
  expect(catalogFetches).toBeGreaterThanOrEqual(2);

  // A12-05: Shell status banner clears immediately on 401.
  await page.unroute("**/api/hosted/exports");
  await page.route("**/api/hosted/exports", (route) =>
    route.fulfill({ status: 401, json: { code: "session_expired", message: "Expired" } }),
  );
  await page.goto(`${FIXTURE}?mode=hosted&route=/home`);
  await expect(page.getByTestId("other-page")).toBeVisible();
  await expect(page.getByTestId("csv-export-shell-status")).toHaveCount(0);
});

test("Release A qualification: Core coverage banner, Count unavailable, reuse resets sensitive options, 320px mobile, light/dark themes & axe-core", async ({
  page,
}) => {
  for (const appearance of ["light", "dark"] as const) {
    await page.route("**/api/operator/bootstrap", (route) =>
      route.fulfill({
        json: {
          ...BASE_BOOTSTRAP,
          preferences: {
            ...BASE_BOOTSTRAP.preferences,
            appearance,
          },
          currentMember: null,
        },
      }),
    );
    await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: CATALOG }));
    await page.route("**/api/hosted/exports", (route) =>
      route.fulfill({ json: { items: [makeOperation()] } }),
    );
    await page.route("**/api/hosted/exports/op-a12-1111-2222-333333333333", (route) =>
      route.fulfill({ json: makeOperation() }),
    );
    await page.route("**/api/hosted/exports/preview", (route) =>
      route.fulfill({
        json: {
          formatVersion: "1.0",
          coverageScope: "core_records",
          selectionDigest: "f".repeat(64),
          selectedDatasets: [
            {
              datasetKey: "portfolio/properties",
              category: "portfolio",
              label: "Properties",
              selectionOrigin: "selected",
              estimatedRows: null,
              dependencies: [],
            },
          ],
          requiredDependencies: [],
          blockedDatasets: [],
          estimatesAvailable: false,
          estimatedAtUtc: null,
          showPrivateNotes: true,
          showProviderReferences: false,
          showCommunicationContent: false,
          showUnsentDrafts: false,
          requiresSensitiveAcknowledgement: false,
          disclaimers: ["Current snapshot only."],
          warnings: [],
          sourceReadOnlyWarning: false,
          verificationBinding: {
            formatVersion: "1.0",
            selectionDigest: "f".repeat(64),
            requiresSensitiveAcknowledgement: false,
          },
        },
      }),
    );

    // 1. Desktop viewport check + Release A limited-coverage notice + axe-core audit.
    await page.setViewportSize({ width: 1280, height: 800 });
    await page.goto(FIXTURE);
    await expect(page.getByText(/Core records/i).first()).toBeVisible();
    await expect(page.getByText(/maintenance/i).first()).toBeVisible();

    // A14-01: Toggle sensitive private notes ON, then click Reuse last selection -> resets sensitive switches OFF!
    const privateNotesBox = page.getByLabel(/Include private internal notes/i);
    await expect(privateNotesBox).toBeVisible();
    await privateNotesBox.check();
    await expect(privateNotesBox).toBeChecked();
    await page.getByRole("button", { name: /Reuse last selection/i }).click();
    await expect(privateNotesBox).not.toBeChecked();

    // Open Review with estimatesAvailable=false -> shows "Count unavailable" and keeps Prepare export usable.
    await page.getByRole("button", { name: /Review export/i }).click();
    await expect(page.getByTestId("csv-export-review")).toBeVisible();
    await expect(page.getByTestId("csv-export-review")).toContainText(/Count unavailable/i);
    const localConfirmBox = page.getByLabel(/Confirm preparing this unencrypted CSV export/i);
    await expect(localConfirmBox).toBeVisible();
    await localConfirmBox.check();
    const prepareBtn = page.getByRole("button", { name: /Prepare export/i });
    await expect(prepareBtn).toBeVisible();
    await expect(prepareBtn).toBeEnabled();

    // Keyboard focus check + axe-core serious/critical accessibility gate.
    await page.keyboard.press("Tab");
    await page.addScriptTag({ content: axe.source });
    const a11yResults = await page.evaluate(() =>
      window.axe.run(document, {
        runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
      }),
    );
    const blockingViolations = a11yResults.violations.filter((v) =>
      ["critical", "serious"].includes(v.impact ?? ""),
    );
    expect(
      blockingViolations,
      `axe-core violations (${appearance}): ${JSON.stringify(blockingViolations)}`,
    ).toEqual([]);

    // 2. 320px mobile viewport check: primary actions visible without horizontal overflow clipping.
    await page.setViewportSize({ width: 320, height: 700 });
    await expect(page.getByTestId("csv-export-result-panel")).toBeVisible();
    await expect(page.getByTestId("csv-download-btn")).toBeVisible();
    const overflowPx = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflowPx).toBeLessThanOrEqual(4);
  }
});

test("Slice B1 Settings coverage: Maintenance category picker, dependencies & formatted Milestone B labels", async ({
  page,
}) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  const b1Catalog = {
    ...CATALOG,
    outstandingMilestoneBCategories: [
      "inspections",
      "tasks",
      "communications",
      "owners",
      "reviews",
      "documents",
    ],
    categories: [
      ...CATALOG.categories,
      {
        key: "maintenance",
        label: "Maintenance",
        description:
          "Issues, cost contexts, quotes, assignments, appointments, work journals and expense links.",
        milestone: "B",
        available: true,
      },
    ],
    datasets: [
      ...CATALOG.datasets,
      {
        key: "maintenance/issues",
        category: "maintenance",
        label: "Maintenance issues",
        description: "Open, resolved and cancelled maintenance issues.",
        milestone: "B",
        selectable: true,
        dependencies: [],
        requiredDisclosure: null,
        hasPrivateFields: true,
        isFinancial: false,
        available: true,
        unavailableReason: null,
      },
      {
        key: "maintenance/issue_expenses",
        category: "maintenance",
        label: "Maintenance issue expense links",
        description: "ID links associating maintenance issues with recorded expenses.",
        milestone: "B",
        selectable: true,
        dependencies: ["maintenance/issues"],
        requiredDisclosure: null,
        hasPrivateFields: false,
        isFinancial: false,
        available: true,
        unavailableReason: null,
      },
    ],
  };

  await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: b1Catalog }));
  await page.route("**/api/hosted/exports", (route) => route.fulfill({ json: { items: [] } }));

  await page.goto(FIXTURE);

  await expect(page.getByTestId("csv-export-coverage-banner")).toContainText(
    "Core records + available operational records",
  );
  const bList = page.getByTestId("csv-export-milestone-b-list");
  await expect(bList).toContainText("Owner concerns");
  await expect(bList).toContainText("Information reviews");
  await expect(bList).not.toContainText("Maintenance");

  const maintCat = page.getByTestId("csv-cat-maintenance");
  await expect(maintCat).toBeVisible();
  await expect(maintCat).toContainText("Maintenance (2 of 2 selected)");

  await maintCat.getByRole("button", { name: /Show Maintenance types/i }).click();
  await expect(maintCat).toContainText("Maintenance issue expense links");
  await expect(maintCat).toContainText("maintenance/issues");
});

test("Operational messages require separate draft and content choices", async ({ page }) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  const catalog = {
    ...CATALOG,
    outstandingMilestoneBCategories: ["documents"],
    categories: [
      ...CATALOG.categories,
      {
        key: "communications",
        label: "Communications",
        description: "Messages",
        milestone: "B",
        available: true,
      },
    ],
    datasets: [
      ...CATALOG.datasets,
      {
        ...CATALOG.datasets[0],
        key: "communications/communications",
        category: "communications",
        label: "Communications",
        milestone: "B",
        dependencies: [],
        hasPrivateFields: false,
      },
    ],
  };
  await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: catalog }));
  await page.route("**/api/hosted/exports", (route) => route.fulfill({ json: { items: [] } }));
  await page.goto(FIXTURE);
  const content = page.getByLabel("Include message subjects and bodies");
  const drafts = page.getByLabel("Include unsent message drafts");
  await expect(content).not.toBeChecked();
  await drafts.check();
  await expect(content).not.toBeChecked();
  await content.check();
  await expect(drafts).toBeChecked();
  await page.locator("#csv-cat-communications").uncheck();
  await expect(content).toHaveCount(0);
  await expect(drafts).toHaveCount(0);
});

test("Full coverage identifies original filenames as private", async ({ page }) => {
  await mockBootstrap(page, { role: "primary", capabilities: ["workspace.export.csv"] });
  const catalog = {
    ...CATALOG,
    coverageScope: "full_records",
    outstandingMilestoneBCategories: [],
    categories: [
      ...CATALOG.categories,
      {
        key: "documents",
        label: "Document metadata",
        description: "Metadata only",
        milestone: "B",
        available: true,
      },
    ],
    datasets: [
      ...CATALOG.datasets,
      {
        ...CATALOG.datasets[0],
        key: "documents/files",
        category: "documents",
        label: "Document metadata",
        milestone: "B",
        dependencies: [],
        hasPrivateFields: true,
      },
    ],
  };
  await page.route("**/api/hosted/exports/catalog", (route) => route.fulfill({ json: catalog }));
  await page.route("**/api/hosted/exports", (route) => route.fulfill({ json: { items: [] } }));
  await page.goto(FIXTURE);
  await expect(page.getByTestId("csv-export-coverage-banner")).toContainText("Full records");
  await expect(page.getByTestId("csv-export-milestone-b-list")).toHaveCount(0);
  await expect(
    page.getByLabel("Include private internal notes and original filenames"),
  ).not.toBeChecked();
  await page.locator("#csv-cat-documents").uncheck();
  await expect(page.getByText(/original filenames/)).toHaveCount(0);
});
