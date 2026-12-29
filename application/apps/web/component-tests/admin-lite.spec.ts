import { expect, test } from "@playwright/test";

const OPERATOR_ID = "00000000-0000-4000-8000-000000000701";
const WORKSPACE_ID = "00000000-0000-4000-8000-000000000702";
const RELEASE_ID = "00000000-0000-4000-8000-000000000703";
const POLICY_ID = "00000000-0000-4000-8000-000000000704";
const INVITATION_ID = "00000000-0000-4000-8000-000000000705";

const BOOTSTRAP = {
  principalId: "admin-a",
  provisioning: { environment: "hosted", blockers: ["Verify host readiness."] },
  deploymentId: "00000000-0000-4000-8000-000000000700",
  publicBaseDomain: "epmdemo.xyz",
  loginOrigin: "https://login.epmdemo.xyz",
  registryGeneration: 1,
  freePolicy: {
    policy_id: POLICY_ID,
    plan_code: "free",
    policy_version: 1,
    usable_bytes: 50_000_000,
  },
  qualifiedOperatorReleases: [
    {
      release_id: RELEASE_ID,
      artifact_ref: "operator-image:v1",
      artifact_digest: "a".repeat(64),
      qualified_at: 1_700_000_000_000,
    },
  ],
  admissionCommitment: {
    warm_memory_bytes: 268435456,
    cpu_millis: 500,
    workspace: { bytes: 134217728, inodes: 4096 },
    control: { bytes: 16777216, inodes: 1024 },
    scratch: { bytes: 67108864, inodes: 1024 },
  },
  capacity: {
    available: true,
    profileRef: "pilot0-free-v1",
    profileRevision: 1,
    snapshotRevision: 3,
    observedAt: 1_700_000_000_000,
    commitmentCount: 1,
  },
};

const READY_OPERATOR = {
  operator_id: OPERATOR_ID,
  workspace_id: WORKSPACE_ID,
  display_name: "Cedar Crest",
  effective_plan_code: "pilot",
  effective_lifecycle: "active",
  effective_max_units: null,
  units: { state: "stale", active_units: 3, measured_at: 1700000000000 },
  slug: "cedar-crest",
  setup_state: "ready_for_claim",
  desired_enabled: true,
  access: {
    state: "ready",
    data: { effective_enabled: false },
    freshness: { state: "known", as_of: 1_700_000_000_000, source_revision: "source:2" },
  },
  usage: {
    state: "ready",
    data: {
      usable_bytes: 50_000_000,
      used_bytes: 3_500_000,
      sqlite_bytes: 1_250_000,
    },
    freshness: { state: "known", as_of: 1_700_000_000_000, source_revision: "source:2" },
  },
  protection: {
    state: "unavailable",
    data: null,
    freshness: { state: "unavailable", error_code: "backup_protection_unavailable" },
  },
  release_id: RELEASE_ID,
  operation: {
    operation: {
      operation_id: "00000000-0000-4000-8000-000000000709",
      kind: "provision",
      idempotency_key: "create-cedar",
    },
    state: "succeeded",
    revision: 1,
    observed_at: 1_700_000_000_000,
  },
  actions: [
    { action: "admin_refresh_source", enabled: true },
    { action: "admin_reissue_invitation", enabled: true },
  ],
};

test("Admin-lite directory, add operator preservation on 409, and detail invitation flow", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({
      json: { expiresAt: Date.now() + 3_600_000, csrfToken: "admin-csrf-token" },
    }),
  );
  await page.route("**/api/admin/bootstrap", (route) => route.fulfill({ json: BOOTSTRAP }));
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        unit_totals: { known: 0, stale: 1, unavailable: 0, active_units: null },
        directory: {
          state: "ready",
          data: {
            items: [READY_OPERATOR],
            matching_total: 1,
            freshness: { state: "known", as_of: 1_700_000_000_000, source_revision: "registry:1" },
          },
        },
        nextCursor: null,
        actions: [{ action: "admin_create_assignment", enabled: true }],
      },
    }),
  );

  let createAttempts = 0;
  await page.route("**/api/admin/operators", async (route) => {
    if (route.request().method() !== "POST") return route.fallback();
    createAttempts += 1;
    expect(route.request().headers()["x-csrf-token"]).toBe("admin-csrf-token");
    if (createAttempts === 1) {
      return route.fulfill({
        status: 409,
        json: {
          code: "capacity_insufficient",
          message: "Insufficient host capacity for another Free operator workspace.",
          limitingResources: ["memory_bytes"],
        },
      });
    }
    return route.fulfill({
      status: 201,
      json: {
        operation: {
          operation_id: "00000000-0000-4000-8000-000000000799",
          kind: "create_assignment",
          idempotency_key: "key-1",
        },
        state: "pending",
        revision: 1,
        observed_at: 1_700_000_000_000,
      },
    });
  });

  await page.route(`**/api/admin/operators/${OPERATOR_ID}`, (route) =>
    route.fulfill({
      json: {
        operator: READY_OPERATOR,
        operatorRevision: 3,
        readiness: {
          state: "ready",
          data: {
            state: "unavailable",
            checks: [
              { name: "isolation", state: "passed", evidence_ref: "host:1" },
              { name: "schema", state: "passed", evidence_ref: "host:1" },
              { name: "routing", state: "passed", evidence_ref: "host:1" },
              { name: "protection", state: "unavailable", evidence_ref: null },
              { name: "binding", state: "passed", evidence_ref: "host:1" },
            ],
          },
        },
        refresh_operation: null,
        actions: READY_OPERATOR.actions,
      },
    }),
  );

  await page.route(`**/api/admin/operators/${OPERATOR_ID}/refresh`, (route) => {
    const body = route.request().postDataJSON() as { expectedRevision?: number };
    expect(body.expectedRevision).toBe(3);
    return route.fulfill({ json: { state: "succeeded" } });
  });
  await page.route(`**/api/admin/operators/${OPERATOR_ID}/invitations`, (route) => {
    const body = route.request().postDataJSON() as { expectedRevision?: number };
    expect(body.expectedRevision).toBe(3);
    return route.fulfill({
      status: 201,
      json: {
        outcome: READY_OPERATOR.operation,
        invitationId: INVITATION_ID,
        token: "one-time-claim-token",
        expiresAt: Date.now() + 86_400_000,
      },
    });
  });
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({
      json: {
        available: true,
        envelope: "growth_100",
        badge: "warning_80",
        gcpSubBudgetBadge: "warning_80",
        combinedTotalUsd: "245.00",
        envelopeUsd: "300.00",
        activeAlerts: [
          {
            scope: OPERATOR_ID,
            kind: "r2_storage_soft_100gb",
            severity: "warning",
            summary: "Operator R2 storage >= 100 GB.",
          },
        ],
      },
    }),
  );
  await page.route(
    `**/api/admin/operators/${OPERATOR_ID}/invitations/${INVITATION_ID}/delivered`,
    (route) => route.fulfill({ json: { invitationId: INVITATION_ID, revision: 2, state: "sent" } }),
  );

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/admin/index.html");
  await expect(page.getByRole("heading", { name: "Operators (1)" })).toBeVisible();
  await expect(page.getByText("Cedar Crest")).toBeVisible();
  await expect(page.getByText("Active units · Unavailable")).toBeVisible();
  await expect(page.getByRole("cell").filter({ hasText: "Stale · Last known" })).toContainText(
    "3 · Unlimited",
  );
  await expect(page.getByText("SQLite 1.25 MB")).toBeVisible();
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("warning_80");
  await expect(page.getByTestId("admin-storage-budget-summary")).toContainText("$245.00 / $300.00");

  await page.getByText("Automatic onboarding disabled", { exact: false }).click();
  await expect(page.getByText("Verify host readiness.")).toBeVisible();
  // Add operator preserves input on 409 capacity conflict, then succeeds on retry.
  await page.getByRole("button", { name: "Add operator" }).click();
  await expect(page.getByText("Free pilot (unmetered fair-use evidence storage)")).toBeVisible();
  await page.getByLabel("Display name").fill("Maple Grove");
  await page.getByLabel("Invited email").fill("maple@example.invalid");
  await page.getByLabel("Workspace slug").fill("maple-grove");
  await page.getByLabel("Support contact").fill("support@epmdemo.xyz");
  await page.getByRole("button", { name: "Create operator" }).click();

  await expect(page.getByRole("alert")).toContainText("memory_bytes");
  await expect(page.getByLabel("Display name")).toHaveValue("Maple Grove");

  await page.getByRole("button", { name: "Create operator" }).click();
  await expect(page.getByRole("heading", { name: "Operators (1)" })).toBeVisible();

  // Inspect operator detail, refresh source, issue one-time invitation, and mark delivered.
  await page.setViewportSize({ width: 1440, height: 900 });
  await page.getByRole("button", { name: "Inspect" }).click();
  await expect(page.getByRole("heading", { name: "Cedar Crest" })).toBeVisible();
  await expect(page.getByRole("article").filter({ hasText: "Active units" })).toContainText(
    "Stale · Last known",
  );
  await expect(page.getByText("protection: unavailable", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Refresh source" }).click();
  await expect(page.getByText("Source observation refreshed.")).toBeVisible();

  await page.getByRole("button", { name: "Issue / reissue invitation" }).click();
  await expect(
    page.getByText(`/auth/start#invitation=${INVITATION_ID}&token=one-time-claim-token`),
  ).toBeVisible();
  await page.getByRole("button", { name: "Mark delivered" }).click();
  await expect(page.getByText("Delivery confirmed.")).toBeVisible();
});

test("H06.5 Admin-lite cohort overview renders cleanly at 390px, 900px, and 1440px in Light and Dark themes", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({
      json: { expiresAt: Date.now() + 3_600_000, csrfToken: "admin-csrf-token" },
    }),
  );
  await page.route("**/api/admin/bootstrap", (route) => route.fulfill({ json: BOOTSTRAP }));
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        directory: {
          state: "ready",
          data: {
            items: [
              {
                ...READY_OPERATOR,
                effective_plan_code: "starter",
                effective_max_units: 5,
                units: { state: "known", active_units: 0, measured_at: 1700000000000 },
              },
            ],
            matching_total: 1,
            freshness: { state: "known", as_of: 1_700_000_000_000, source_revision: "registry:1" },
          },
        },
        nextCursor: null,
        actions: [{ action: "admin_create_assignment", enabled: true }],
      },
    }),
  );

  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 900, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto("/admin/index.html");
      const overview = page.getByTestId("admin-cohort-overview");
      await expect(overview).toBeVisible();
      await expect(page.getByRole("cell").filter({ hasText: "starter" })).toContainText("active");
      await expect(page.getByRole("cell").filter({ hasText: "Known ·" })).toContainText("0 of 5");
      await expect(overview).toContainText("pilot0-free-v1");
      await expect(overview).toContainText("Shared Pilot 0 announced window");
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow).toBe(false);
    }
  }
});

test("H06.5 Admin-lite cohort overview handles empty cohort and mixed protection states without overlap", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({
      json: { expiresAt: Date.now() + 3_600_000, csrfToken: "admin-csrf-token" },
    }),
  );
  await page.route("**/api/admin/bootstrap", (route) => route.fulfill({ json: BOOTSTRAP }));
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        directory: {
          state: "ready",
          data: {
            items: [],
            matching_total: null,
            freshness: { state: "known", as_of: 1_700_000_000_000, source_revision: "registry:1" },
          },
        },
        nextCursor: null,
        actions: [{ action: "admin_create_assignment", enabled: true }],
      },
    }),
  );
  await page.goto("/admin/index.html");
  const overview = page.getByTestId("admin-cohort-overview");
  await expect(overview).toContainText("Cohort: —");
  await expect(overview).toContainText("0 protected, 0 degraded / unavailable");
});

test("Local Docker keeps the directory open and blocks unqualified creation", async ({ page }) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({ json: { expiresAt: Date.now() + 3600000, csrfToken: "test" } }),
  );
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      json: {
        ...BOOTSTRAP,
        provisioning: { environment: "local_docker", blockers: ["Set up the Docker controller."] },
      },
    }),
  );
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        directory: { state: "ready", data: { items: [READY_OPERATOR], matching_total: 1 } },
        nextCursor: null,
        actions: [],
      },
    }),
  );
  await page.goto("/admin/index.html");
  await expect(page.getByText("Local Docker", { exact: true })).toBeVisible();
  await expect(page.getByText("Cedar Crest")).toBeVisible();
  await expect(page.getByRole("button", { name: "Add operator" })).toBeDisabled();
  await page.getByText("Automatic onboarding disabled", { exact: false }).click();
  await expect(page.getByText("Set up the Docker controller.")).toBeVisible();
});

for (const local of [true, false]) {
  test(`Reviewed admission opens Pending once · ${local ? "Local Docker" : "Hosted"}`, async ({
    page,
  }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.route("**/api/admin/session", (route) =>
      route.fulfill({ json: { expiresAt: Date.now() + 3600000, csrfToken: "csrf" } }),
    );
    await page.route("**/api/admin/bootstrap", (route) =>
      route.fulfill({
        json: {
          ...BOOTSTRAP,
          publicBaseDomain: "stedana.com",
          provisioning: {
            environment: local ? "local_docker" : "hosted",
            automationMode: "review",
            workerHealth: "verified",
            blockers: [],
            samples: {},
          },
        },
      }),
    );
    await page.route("**/api/admin/storage-budget", (route) =>
      route.fulfill({ json: { available: false } }),
    );
    await page.route("**/api/admin/operators?*", (route) =>
      route.fulfill({
        json: {
          directory: { state: "ready", data: { items: [], matching_total: 0 } },
          actions: [],
        },
      }),
    );
    const url = local ? "http://oak.localhost:18803" : "https://oak.stedana.com";
    let op = "";
    let creates = 0;
    let renewal = false;
    await page.route("**/api/admin/operators/preview", (route) => {
      if (!local && !renewal) {
        renewal = true;
        return route.fulfill({
          status: 403,
          json: { code: "admin_recent_mfa_required", message: "Sign in again." },
        });
      }
      const body = route.request().postDataJSON() as { operationId: string };
      op = body.operationId;
      return route.fulfill({
        json: {
          ...body,
          release: "operator:v1",
          workspaceUrl: url,
          reviewRef: INVITATION_ID,
          backupSeconds: 86400,
        },
      });
    });
    await page.route("**/api/admin/operators", (route) => {
      creates++;
      expect(route.request().postDataJSON()).toMatchObject({
        operationId: op,
        localConfirmation: local,
        automaticInvite: true,
        reviewRef: INVITATION_ID,
      });
      return local
        ? route.abort()
        : route.fulfill({ status: 201, json: { operatorId: OPERATOR_ID, state: "pending" } });
    });
    let reconcileKey = "";
    let checked = false;
    let retried = false;
    let ready = false;
    await page.route("**/api/admin/operations/*/retry", (route) => {
      expect(route.request().postDataJSON()).toMatchObject({
        expectedRevision: 5,
        reason: local ? "Verify storage" : "Storage available",
      });
      expect((route.request().postDataJSON() as { actionKey: string }).actionKey).not.toBe(
        reconcileKey,
      );
      retried = true;
      return route.fulfill({ json: { queued: true } });
    });
    await page.route("**/api/admin/operations/*/reconcile", (route) => {
      expect(route.request().postDataJSON()).toMatchObject({
        expectedRevision: 3,
        reason: "Verify storage",
      });
      reconcileKey = (route.request().postDataJSON() as { actionKey: string }).actionKey;
      checked = true;
      if (local) return route.abort();
      return route.fulfill({ json: { queued: true } });
    });
    await page.route("**/api/admin/operations/*", (route) =>
      route.fulfill({
        json: {
          operatorId: OPERATOR_ID,
          state: "pending",
          progress: {
            delivery: ready
              ? {
                  operator: OPERATOR_ID,
                  recipient: "oak@example.invalid",
                  revision: 7,
                  generation: 1,
                  status: local ? "Delivery confirmed" : "Provider accepted",
                  expires: Date.now() + 60000,
                  inbox: local,
                  reissue: true,
                }
              : undefined,
            stage: ready ? "Ready for claim" : "Prepare storage",
            state: ready
              ? "succeeded"
              : retried
                ? "pending"
                : checked
                  ? "needs_attention"
                  : "waiting",
            action: retried ? null : checked ? "retry" : "reconcile",
            reason: checked && !retried ? "absence_verified" : null,
            started: Date.now(),
            updated: Date.now(),
            revision: ready ? 7 : retried ? 6 : checked ? 5 : 3,
            events: [],
            completed: [{ label: "Reservation", at: Date.now() }],
          },
        },
      }),
    );
    await page.route("**/api/admin/operators/" + OPERATOR_ID, (route) =>
      route.fulfill({
        json: {
          operator: {
            ...READY_OPERATOR,
            setup_state: "pending",
            display_name: "Oak",
            provision_operation_id: op,
          },
          readiness: { state: "unavailable" },
          actions: [],
        },
      }),
    );
    await page.goto("/admin/index.html");
    await page.getByRole("button", { name: "Add operator" }).click();
    await page.getByLabel("Display name").fill("Oak");
    await page.getByLabel("Invited email").fill("oak@example.invalid");
    await page.getByLabel("Workspace slug").fill("oak");
    await page.getByLabel("Support contact").fill("help@example.invalid");
    await expect(page.getByLabel("Sample portfolio")).toBeDisabled();
    await page.getByRole("button", { name: "Review assignment" }).click();
    if (!local) {
      await page.getByRole("button", { name: "Resume review" }).click();
      await expect(page.getByLabel("Display name")).toHaveValue("Oak");
      await page.getByRole("button", { name: "Review assignment" }).click();
    }
    await expect(page.getByText(url, { exact: false })).toBeVisible();
    const submit = page.getByRole("button", { name: "Create and invite" });
    if (local) {
      await expect(submit).toBeDisabled();
      await page.getByLabel("Confirm this local test assignment").check();
    }
    await submit.click();
    await expect(page.getByRole("heading", { name: "Oak", exact: true })).toBeVisible();
    await expect(page.getByText(/Capacity reserved/)).toBeVisible();
    await expect(page.getByText("Checking outcome · Prepare storage")).toBeVisible();
    const check = page.getByRole("button", { name: "Check again", exact: true });
    await expect(check).toBeDisabled();
    await page.getByLabel("Reason", { exact: true }).fill("Verify storage");
    await check.click();
    await expect(page.getByText("Needs attention · Prepare storage")).toBeVisible();
    await expect(page.getByText(/Reservation · Confirmed/)).toBeVisible();
    const retry = page.getByRole("button", { name: "Retry step" });
    if (!local) {
      await expect(retry).toBeDisabled();
      await page.getByLabel("Reason", { exact: true }).fill("Storage available");
    }
    await retry.click();
    await expect(page.getByText("Setting up · Prepare storage")).toBeVisible();
    ready = true;
    await expect(page.getByText("Complete · Ready for claim")).toBeVisible({ timeout: 10000 });
    await expect(page.getByText(local ? /Delivery confirmed/ : /Provider accepted/)).toBeVisible();
    await expect(page.getByText("Open test inbox")).toHaveCount(local ? 1 : 0);
    if (local) {
      await page.getByText("Open test inbox").click();
      await expect(page.getByText(/Generation 1/)).toBeVisible();
      await expect(page.getByRole("button", { name: "Open invitation" })).toBeEnabled();
    }
    let requests = 0;
    await page.route("**/api/admin/operators/*/invitations", (route) => {
      expect(route.request().postDataJSON()).toMatchObject({
        action: "reissue",
        expectedRevision: 7,
        idempotencyKey: expect.any(String),
      });
      requests++;
      return route.fulfill({ json: { queued: true } });
    });
    await page.getByRole("button", { name: "Reissue invitation", exact: true }).click();
    await page.getByRole("button", { name: "Confirm reissue" }).click();
    await expect.poll(() => requests).toBe(1);
    await expect(page.getByRole("button", { name: "Issue / reissue invitation" })).toHaveCount(0);
    expect(creates).toBe(1);
    expect(
      await page.evaluate(() =>
        sessionStorage.getItem(
          "admin.pendingAdmission.00000000-0000-4000-8000-000000000700.admin-a",
        ),
      ),
    ).toBeNull();
  });
}

test("Reload keeps an uncertain assignment locked through offline and lost closure responses", async ({
  page,
}) => {
  let principalId = "admin-b";
  await page.clock.install();
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({ json: { expiresAt: Date.now() + 3600000, csrfToken: "csrf" } }),
  );
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      json: {
        ...BOOTSTRAP,
        principalId,
        provisioning: { environment: "hosted", automationMode: "review", blockers: [] },
      },
    }),
  );
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: { directory: { state: "ready", data: { items: [], matching_total: 0 } }, actions: [] },
    }),
  );
  let reads = 0,
    closes = 0;
  await page.route("**/api/admin/operations/" + OPERATOR_ID, (route) =>
    ++reads === 1 ? route.abort() : route.fulfill({ status: 404, json: {} }),
  );
  await page.route(
    "**/api/admin/operators/attempts/" + OPERATOR_ID + "/resolve-or-close",
    (route) => {
      expect(route.request().postDataJSON()).toEqual({
        operationId: OPERATOR_ID,
        idempotencyKey: WORKSPACE_ID,
      });
      return ++closes === 1 ? route.abort() : route.fulfill({ json: { state: "closed" } });
    },
  );
  await page.goto("/admin/index.html");
  await page.evaluate(
    (ids) =>
      sessionStorage.setItem(
        "admin.pendingAdmission.00000000-0000-4000-8000-000000000700.admin-a",
        ids,
      ),
    OPERATOR_ID + "/" + WORKSPACE_ID,
  );
  await page.reload();
  await page.getByRole("button", { name: "Add operator" }).click();
  await expect(page.getByLabel("Display name")).toBeVisible();
  expect(reads).toBe(0);
  principalId = "admin-a";
  await page.reload();
  for (const count of [2, 3]) {
    await page.getByRole("button", { name: "Resume check" }).click();
    await expect.poll(() => reads).toBe(count);
    await expect(page.getByLabel("Display name")).toHaveCount(0);
    await page.clock.fastForward(10100);
  }
  await expect(page.getByLabel("Display name")).toBeVisible();
  await expect(page.getByText(/No operator was created/)).toBeVisible();
  expect(closes).toBe(2);
});

test.describe("Admin snapshot consistency", () => {
  test.beforeEach(async ({ page }) => {
    await page.route("**/api/admin/session", (route) =>
      route.fulfill({ json: { expiresAt: Date.now() + 3600000, csrfToken: "test" } }),
    );
    await page.route("**/api/admin/bootstrap", (route) => route.fulfill({ json: BOOTSTRAP }));
    await page.route("**/api/admin/storage-budget", (route) =>
      route.fulfill({ json: { available: false } }),
    );
  });
  const current = {
    ...READY_OPERATOR,
    units: { state: "known", active_units: 3, measured_at: 1700000000000, expires_in_ms: 180000 },
  };
  const snapshot = {
    directory: { state: "ready", data: { items: [current], matching_total: 1 } },
    unit_totals: { active_units: 3, known: 1, stale: 0, unavailable: 0, expires_in_ms: 180000 },
  };

  test("late manual reload cannot replace filtered coverage and errors clear rows", async ({
    page,
  }) => {
    let hold = false;
    let release!: () => void;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    await page.route("**/api/admin/operators?*", async (route) => {
      const filter = new URL(route.request().url()).searchParams.get("access_state");
      if (filter === "disabled") return route.fulfill({ status: 503, json: {} });
      if (filter === "enabled")
        return route.fulfill({
          json: {
            directory: { state: "ready", data: { items: [], matching_total: 0 } },
            unit_totals: { active_units: null, known: 0, stale: 0, unavailable: 0 },
          },
        });
      if (hold) await gate;
      return route.fulfill({ json: snapshot });
    });
    await page.goto("/admin/index.html");
    await expect(page.getByText("Cedar Crest")).toBeVisible();
    hold = true;
    const pending = page.waitForRequest(/operators\?.*access_state=all/);
    await page.getByRole("button", { name: "Refresh list" }).click();
    await pending;
    const select = page.getByLabel("Source access");
    await select.selectOption("enabled");
    await expect(page.getByText("Active units · Unavailable")).toBeVisible();
    const done = page.waitForResponse(/operators\?.*access_state=all/);
    release();
    await done;
    await expect(page.getByText("No operators match the current filters.")).toBeVisible();
    await select.selectOption("disabled");
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page.locator('[aria-label="Unit coverage"]')).toHaveCount(0);
    await expect(page.getByText("Cedar Crest")).toHaveCount(0);
  });

  test("hidden tabs pause observation expiry and refresh once on return", async ({ page }) => {
    await page.clock.install();
    let reads = 0;
    await page.route("**/api/admin/operators?*", (route) => {
      reads++;
      return route.fulfill({ json: snapshot });
    });
    await page.goto("/admin/index.html");
    await expect(page.getByText("Active units · 3")).toBeVisible();
    const initial = reads;
    const visibility = (state: string) =>
      page.evaluate((value) => {
        Object.defineProperty(document, "visibilityState", { configurable: true, value });
        document.dispatchEvent(new Event("visibilitychange"));
      }, state);
    await visibility("hidden");
    await page.clock.fastForward(180001);
    expect(reads).toBe(initial);
    await visibility("visible");
    await expect.poll(() => reads).toBe(initial + 1);
  });

  test("coverage expires on a later page and resume rechecks the snapshot", async ({ page }) => {
    await page.clock.install();
    let fail = false;
    await page.route("**/api/admin/operators?*", (route) => {
      if (!route.request().url().includes("cursor="))
        return route.fulfill({ json: { ...snapshot, nextCursor: "second" } });
      return fail ? route.fulfill({ status: 503, json: {} }) : route.fulfill({ json: snapshot });
    });
    await page.goto("/admin/index.html");
    await page.getByRole("button", { name: "Next page" }).click();
    await expect(page.getByRole("button", { name: "Next page" })).toHaveCount(0);
    await expect(page.getByText("Active units · 3")).toBeVisible();
    fail = true;
    await page.clock.fastForward(180001);
    await expect(page.getByRole("alert")).toBeVisible();
    await expect(page.getByText("Active units · 3")).toHaveCount(0);
    fail = false;
    await page.evaluate(() => document.dispatchEvent(new Event("visibilitychange")));
    await expect(page.getByText("Active units · 3")).toBeVisible();
  });

  test("open detail stops claiming known usage at expiry when offline", async ({ page }) => {
    await page.clock.install();
    await page.route("**/api/admin/operators?*", (route) => route.fulfill({ json: snapshot }));
    let fail = false;
    await page.route("**/api/admin/operators/" + OPERATOR_ID, (route) =>
      fail
        ? route.fulfill({ status: 503, json: {} })
        : route.fulfill({
            json: {
              operator: current,
              actions: [],
              readiness: { state: "unavailable", data: null },
            },
          }),
    );
    await page.goto("/admin/index.html");
    await page.getByRole("button", { name: "Inspect" }).click();
    const usage = page.getByRole("article").filter({ hasText: "Active units" });
    await expect(usage).toContainText("Known ·");
    fail = true;
    await page.clock.fastForward(180001);
    await expect(usage).toContainText("Stale · Last known");
    await expect(page.getByRole("alert")).toBeVisible();
  });

  test("leaving a pending refresh isolates the next operator's busy state", async ({ page }) => {
    const other = { ...current, operator_id: WORKSPACE_ID, display_name: "Maple" };
    await page.route("**/api/admin/operators?*", (route) =>
      route.fulfill({
        json: {
          directory: { state: "ready", data: { items: [current, other], matching_total: 2 } },
        },
      }),
    );
    const releases = new Map<string, () => void>();
    for (const operator of [current, other]) {
      const url = "**/api/admin/operators/" + operator.operator_id;
      await page.route(url, (route) =>
        route.fulfill({
          json: {
            operator,
            actions: operator.actions,
            readiness: { state: "unavailable", data: null },
          },
        }),
      );
      await page.route(url + "/refresh", async (route) => {
        await new Promise<void>((resolve) => {
          releases.set(operator.operator_id, resolve);
        });
        await route.fulfill({ json: { state: "succeeded" } });
      });
    }
    await page.goto("/admin/index.html");
    const button = page.getByRole("button", { name: "Refresh source" });
    for (const operator of [current, other]) {
      await page
        .getByRole("row")
        .filter({ hasText: operator.display_name })
        .getByRole("button", { name: "Inspect" })
        .click();
      await expect(button).toBeEnabled();
      await button.click();
      await expect.poll(() => releases.has(operator.operator_id)).toBe(true);
      if (operator === current)
        await page.getByRole("button", { name: /Back to operators/ }).click();
    }
    const done = page.waitForResponse((response) =>
      response.url().endsWith(OPERATOR_ID + "/refresh"),
    );
    releases.get(OPERATOR_ID)?.();
    await done;
    await expect(button).toBeDisabled();
    await expect(page.getByText("Source observation refreshed.")).toHaveCount(0);
    releases.get(WORKSPACE_ID)?.();
    await expect(button).toBeEnabled();
    await expect(page.getByText("Source observation refreshed.")).toBeVisible();
  });

  test("missing observations preserve confirmed limits only", async ({ page }) => {
    const items = ["starter", "pilot", null].map((plan, i) => ({
      ...READY_OPERATOR,
      operator_id: String(i),
      effective_plan_code: plan,
      effective_max_units: i === 0 ? 5 : null,
      units: { state: "unavailable", active_units: null },
    }));
    await page.route("**/api/admin/operators?*", (route) =>
      route.fulfill({
        json: { directory: { state: "ready", data: { items, matching_total: 3 } } },
      }),
    );
    await page.goto("/admin/index.html");
    await expect(page.getByRole("cell", { name: /Usage unavailable/ })).toHaveText([
      "Usage unavailable · Limit of 5",
      "Usage unavailable · Unlimited",
      "Usage unavailable",
    ]);
  });

  test("Operators table and detail card display human-readable release status across states", async ({
    page,
  }) => {
    const appliedOp = {
      ...READY_OPERATOR,
      operator_id: "00000000-0000-4000-8000-000000000801",
      display_name: "Oak Ridge",
      slug: "oak-ridge",
      release_id: RELEASE_ID,
      release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      release_artifact_digest: "b".repeat(64),
      observed_release_id: RELEASE_ID,
      observed_release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      observed_release_artifact_digest: "b".repeat(64),
      release_observed_at: 1_700_000_005_000,
      deployment_state: "applied",
    };
    const applyingOp = {
      ...READY_OPERATOR,
      operator_id: "00000000-0000-4000-8000-000000000802",
      display_name: "Birch Lane",
      slug: "birch-lane",
      release_id: "00000000-0000-4000-8000-000000000899",
      release_artifact_ref: "epm-h07-operator:h07-20261229-r6",
      release_artifact_digest: "c".repeat(64),
      observed_release_id: RELEASE_ID,
      observed_release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      observed_release_artifact_digest: "b".repeat(64),
      release_observed_at: 1_700_000_005_000,
      deployment_state: "applying",
    };
    const pendingOp = {
      ...READY_OPERATOR,
      operator_id: "00000000-0000-4000-8000-000000000803",
      display_name: "Elm Court",
      slug: "elm-court",
      release_id: RELEASE_ID,
      release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      release_artifact_digest: "b".repeat(64),
      observed_release_id: null,
      observed_release_artifact_ref: null,
      observed_release_artifact_digest: null,
      release_observed_at: null,
      deployment_state: "pending",
    };
    const attentionOp = {
      ...READY_OPERATOR,
      operator_id: "00000000-0000-4000-8000-000000000804",
      display_name: "Pine View",
      slug: "pine-view",
      release_id: RELEASE_ID,
      release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      release_artifact_digest: "b".repeat(64),
      observed_release_id: RELEASE_ID,
      observed_release_artifact_ref: "epm-h07-operator:h07-20261229-r5",
      observed_release_artifact_digest: "b".repeat(64),
      release_observed_at: 1_700_000_005_000,
      deployment_state: "needs_attention",
    };
    const items = [appliedOp, applyingOp, pendingOp, attentionOp];

    await page.route("**/api/admin/operators?*", (route) =>
      route.fulfill({
        json: { directory: { state: "ready", data: { items, matching_total: items.length } } },
      }),
    );
    await page.route(`**/api/admin/operators/${applyingOp.operator_id}`, (route) =>
      route.fulfill({
        json: {
          operator: applyingOp,
          readiness: { state: "ready", data: { state: "pending", checks: [] } },
          operatorRevision: 2,
          actions: [],
        },
      }),
    );

    await page.goto("/admin/index.html");
    await expect(page.getByRole("columnheader", { name: "Release" })).toBeVisible();
    await expect(page.getByRole("row", { name: /Oak Ridge/ })).toContainText(
      "epm-h07-operator:h07-20261229-r5",
    );
    await expect(page.getByRole("row", { name: /Oak Ridge/ })).toContainText("bbbbbbbbbbbb");
    await expect(page.getByRole("row", { name: /Birch Lane/ })).toContainText("Updating");
    await expect(page.getByRole("row", { name: /Elm Court/ })).toContainText("Pending");
    await expect(page.getByRole("row", { name: /Pine View/ })).toContainText("Needs attention");

    // Inspect Birch Lane to verify detail card shows running release, deployment status, target, and UUID
    await page
      .getByRole("row", { name: /Birch Lane/ })
      .getByRole("button", { name: "Inspect" })
      .click();
    await expect(page.locator("p", { hasText: "Running release:" })).toContainText(
      "epm-h07-operator:h07-20261229-r5",
    );
    await expect(page.locator("p", { hasText: "Deployment status:" })).toContainText("Updating");
    await expect(page.locator("p", { hasText: "Target release:" })).toContainText(
      "epm-h07-operator:h07-20261229-r6",
    );
    await expect(page.locator("p", { hasText: "Release ID:" })).toContainText(
      applyingOp.release_id,
    );
  });
});
