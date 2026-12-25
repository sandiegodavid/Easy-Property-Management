import { expect, test } from "@playwright/test";

const OPERATOR_FIXTURE = "/component-tests/hosted-recovery.html";
const POINT_ID = "01960000-0000-7000-8000-000000000801";
const PREVIEW_ID = "01960000-0000-7000-8000-000000000802";
const OP_ID = "01960000-0000-7000-8000-000000000803";
const ADMIN_OPERATOR_ID = "00000000-0000-4000-8000-000000000701";
const ADMIN_WORKSPACE_ID = "00000000-0000-4000-8000-000000000702";
const ADMIN_RELEASE_ID = "00000000-0000-4000-8000-000000000703";

const BASE_RECOVERY_STATUS = {
  mode: "recovery",
  state: "choose_point",
  availability_reason: null,
  selected_point_id: POINT_ID,
  catalog: {
    state: "ready",
    data: {
      items: [
        {
          resource_id: POINT_ID,
          captured_at: 1_795_377_600_000,
          verified_at: 1_795_377_660_000,
          schema_compatible: true,
        },
      ],
      freshness: { state: "known", as_of: 1_795_377_660_000 },
    },
  },
  protection: {
    state: "unchanged",
    lastPointId: POINT_ID,
    lastCapturedAt: 1_795_377_600_000,
    lastVerifiedAt: 1_795_377_660_000,
    lastCheckedAt: 1_795_381_200_000,
    dirtySince: null,
    lastErrorCode: null,
  },
  startup: {
    mode: "recovery",
    reason: "business_db_corrupt",
    interruptedRestoreId: null,
    pendingAcceptanceId: null,
  },
};

test("Operator minimal recovery mode shows unchanged honesty, preview -> step-up -> confirm -> check -> accept without business API calls", async ({
  page,
}) => {
  let businessCalls = 0;
  await page.route("**/api/properties*", async (route) => {
    businessCalls += 1;
    await route.fulfill({ status: 503, json: { error: { code: "recovery_mode_active" } } });
  });
  await page.route("**/api/hosted/recovery/status", (route) =>
    route.fulfill({ json: BASE_RECOVERY_STATUS }),
  );
  await page.route("**/api/hosted/recovery/preview", async (route) => {
    expect(route.request().headers()["x-epm-csrf"]).toBe("operator-csrf-token");
    await route.fulfill({
      json: {
        previewId: PREVIEW_ID,
        pointId: POINT_ID,
        workspaceId: ADMIN_WORKSPACE_ID,
        sourceEpoch: 2,
        sourceGeneration: 1,
        currentBusinessRevision: "20260401_0001",
        selectedCapturedAt: 1_795_377_600_000,
        selectedVerifiedAt: 1_795_377_660_000,
        exactRequestHash: "a".repeat(64),
        expiresAt: 1_795_385_000_000,
        recoveryMode: true,
        stepUpChallengeId: "chal-001",
        stepUpExpiresAt: 1_795_385_000_000,
      },
    });
  });
  await page.route("**/api/hosted/recovery/confirm", async (route) => {
    expect(route.request().headers()["x-epm-csrf"]).toBe("operator-csrf-token");
    const body = route.request().postDataJSON() as Record<string, unknown>;
    expect(body.point_id).toBe(POINT_ID);
    expect(body.preview_id).toBe(PREVIEW_ID);
    await route.fulfill({
      json: {
        operation: { operation_id: OP_ID, kind: "restore_workspace", idempotency_key: "k1" },
        state: "succeeded",
        revision: 2,
        observed_at: 1_795_381_300_000,
      },
    });
  });
  let published = false;
  await page.route(`**/api/hosted/recovery/operations/${OP_ID}`, (route) =>
    route.fulfill({
      json: {
        operationId: OP_ID,
        pointId: POINT_ID,
        previewId: PREVIEW_ID,
        phase: "switched",
        state: published ? "succeeded" : "needs_attention",
        newAccessEpoch: published ? 2 : null,
        acceptedAt: null,
      },
    }),
  );
  await page.route("**/api/hosted/recovery/accept", (route) =>
    route.fulfill({
      json: { operationId: OP_ID, phase: "accepted", acceptedAt: 1_795_381_400_000 },
    }),
  );

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(OPERATOR_FIXTURE);

  await expect(page.getByRole("heading", { name: "Workspace recovery mode" })).toBeVisible();
  await expect(page.getByText("Protected — unchanged since verified point")).toBeVisible();
  await expect(page.getByText("2026-11-22T20:00:00.000Z").first()).toBeVisible();

  await page.getByRole("button", { name: "Preview restore" }).click();
  await expect(page.getByRole("heading", { name: "Confirm workspace restore" })).toBeFocused();

  await page
    .getByLabel("Fresh authentication verification token")
    .fill("step-up-grant-token-123456");
  await page.getByRole("checkbox").check();
  await page.getByRole("button", { name: "Confirm restore" }).click();

  await expect(page.getByText(/Workspace restore switched/)).toBeVisible();
  await page.getByRole("button", { name: "Check restore status" }).click();
  await expect(page.getByText(/Workspace reconciliation is pending/)).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept restored workspace" })).toHaveCount(0);
  published = true;
  await page.getByRole("button", { name: "Check restore status" }).click();
  await expect(page.getByText(/Workspace reconciliation is pending/)).toHaveCount(0);
  await page.getByRole("button", { name: "Accept restored workspace" }).click();
  await expect(page.getByText("Restored workspace accepted.")).toBeVisible();
  expect(businessCalls).toBe(0);
});

for (const mode of ["popup", "blocked", "direct"]) {
  test(`Operator recovery step-up via ${mode} preserves the preview`, async ({
    page,
    context,
    baseURL,
  }) => {
    const origin = new URL(baseURL ?? "http://127.0.0.1:18746").origin;
    const crossOrigin = origin.replace("127.0.0.1", "localhost");
    const expectedGrant = "step-up-coop-grant-1234567890";
    let confirmedGrant = "";

    await page.addInitScript(() => {
      const open = window.open.bind(window);
      window.open = (...args) => {
        const child = open(...args);
        (window as Window & { __lastStepUpPopup?: Window | null }).__lastStepUpPopup = child;
        return child;
      };
    });

    await context.route("**/api/hosted/recovery/status", (route) =>
      route.fulfill({ json: BASE_RECOVERY_STATUS }),
    );
    await context.route(/\/api\/hosted\/recovery\/(preview|resume)$/, (route) =>
      route.fulfill({
        json: {
          previewId: PREVIEW_ID,
          pointId: POINT_ID,
          workspaceId: ADMIN_WORKSPACE_ID,
          sourceEpoch: 2,
          sourceGeneration: 1,
          currentBusinessRevision: "20260401_0001",
          selectedCapturedAt: 1_795_377_600_000,
          selectedVerifiedAt: 1_795_377_660_000,
          exactRequestHash: "a".repeat(64),
          expiresAt: 1_795_385_000_000,
          recoveryMode: true,
          stepUpChallengeId: "chal-coop-001",
          stepUpExpiresAt: 1_795_385_000_000,
        },
      }),
    );
    await context.route("**/api/hosted/recovery/confirm", async (route) => {
      const body = route.request().postDataJSON() as Record<string, unknown>;
      confirmedGrant = typeof body.recent_auth_grant === "string" ? body.recent_auth_grant : "";
      await route.fulfill({
        json: {
          operation: { operation_id: OP_ID, kind: "restore_workspace", idempotency_key: "k2" },
          state: "succeeded",
          revision: 2,
          observed_at: 1_795_381_300_000,
        },
      });
    });
    await context.route(`${origin}/auth/start?*`, (route) => {
      const url = new URL(route.request().url());
      expect(url.searchParams.get("recent_challenge")).toBe("chal-coop-001");
      expect(url.searchParams.get("return_to")).toBe(OPERATOR_FIXTURE);
      return route.fulfill({
        contentType: "text/html",
        body: `<script>window.location.replace(${JSON.stringify(`${crossOrigin}/central-step-up`)})</script>`,
      });
    });
    await context.route(`${crossOrigin}/central-step-up`, (route) =>
      route.fulfill({
        contentType: "text/html",
        headers: { "Cross-Origin-Opener-Policy": "same-origin-allow-popups" },
        body: `<h1>Confirm your identity</h1><a id="finish-step-up" href="${origin}${OPERATOR_FIXTURE}#recent_auth_grant=${expectedGrant}&challenge_id=chal-coop-001">Finish verification</a>`,
      }),
    );

    await page.goto(OPERATOR_FIXTURE);
    await page.getByRole("button", { name: "Preview restore" }).click();
    await expect(page.getByRole("heading", { name: "Confirm workspace restore" })).toBeVisible();

    if (mode === "popup") {
      const popupEvent = context.waitForEvent("page");
      await page.getByRole("button", { name: "Start fresh verification" }).click();
      const verification = await popupEvent;
      await expect(
        verification.getByRole("heading", { name: "Confirm your identity" }),
      ).toBeVisible();
      await expect
        .poll(() =>
          page.evaluate(
            () =>
              (window as Window & { __lastStepUpPopup?: Window | null }).__lastStepUpPopup?.closed,
          ),
        )
        .toBe(true);

      const closed = verification.waitForEvent("close");
      await verification.locator("#finish-step-up").click();
      await closed;

      expect(verification.isClosed()).toBe(true);
      expect(context.pages()).toHaveLength(1);
    } else {
      if (mode === "direct") await page.getByText("Open verification page directly").click();
      else {
        await page.evaluate(() => {
          window.open = () => null;
        });
        await page.getByRole("button", { name: "Start fresh verification" }).click();
      }
      await page.locator("#finish-step-up").click();
      await expect(page.getByLabel("Fresh authentication verification token")).toHaveValue(
        expectedGrant,
      );
      expect(new URL(page.url()).hash).toBe("");
    }
    await expect(page.getByLabel("Fresh authentication verification token")).toHaveValue(
      expectedGrant,
    );
    if (mode === "popup")
      await expect(page.getByText(/Fresh authentication verified/)).toBeVisible();
    const leakedStorage = await page.evaluate(() => ({
      pending: localStorage.getItem("epm-recent-auth-pending"),
      serialized: JSON.stringify(localStorage),
    }));
    expect(leakedStorage.pending).toBeNull();
    expect(leakedStorage.serialized).not.toContain(expectedGrant);

    await page.getByRole("checkbox").check();
    await page.getByRole("button", { name: "Confirm restore" }).click();
    await expect(page.getByText(/Workspace restore switched/)).toBeVisible();
    expect(confirmedGrant).toBe(expectedGrant);
  });
}
test("Operator recovery shows degraded overdue state honestly and allows catalog reconstruction when empty", async ({
  page,
}) => {
  await page.route("**/api/hosted/recovery/status", (route) =>
    route.fulfill({
      json: {
        ...BASE_RECOVERY_STATUS,
        mode: "normal",
        state: "unavailable",
        availability_reason: "no_verified_points",
        selected_point_id: null,
        catalog: { state: "ready", data: { items: [], freshness: { state: "known" } } },
        protection: {
          ...BASE_RECOVERY_STATUS.protection,
          state: "overdue",
          lastErrorCode: "backup_stale",
        },
        startup: {
          mode: "normal",
          reason: null,
          interruptedRestoreId: null,
          pendingAcceptanceId: null,
        },
      },
    }),
  );
  await page.route("**/api/hosted/recovery/reconstruct", (route) =>
    route.fulfill({ json: { scannedManifests: 2, importedPoints: 2, skippedPoints: 0 } }),
  );

  await page.setViewportSize({ width: 900, height: 800 });
  await page.goto(OPERATOR_FIXTURE);

  await expect(page.getByText("Degraded")).toBeVisible();
  await expect(page.getByText(/backup_stale/)).toBeVisible();
  await page.getByRole("button", { name: "Reconstruct catalog from off-host backup" }).click();
  await expect(page.getByText(/2 verified point\(s\) imported/)).toBeVisible();
});

test("Admin-lite shows protection status, repair runtime confirmation + status lookup, and independent Control Recovery without customer restore controls", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({ json: { expiresAt: Date.now() + 3_600_000, csrfToken: "admin-csrf" } }),
  );
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false } }),
  );
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      json: {
        deploymentId: "00000000-0000-4000-8000-000000000700",
        publicBaseDomain: "epmdemo.xyz",
        loginOrigin: "https://login.epmdemo.xyz",
        registryGeneration: 1,
        freePolicy: {
          policy_id: "00000000-0000-4000-8000-000000000704",
          plan_code: "free",
          policy_version: 1,
          usable_bytes: 50_000_000,
        },
        qualifiedOperatorReleases: [],
        admissionCommitment: null,
        capacity: { available: false },
      },
    }),
  );
  const operatorSummary = {
    operator_id: ADMIN_OPERATOR_ID,
    workspace_id: ADMIN_WORKSPACE_ID,
    display_name: "Oak Ridge",
    slug: "oak-ridge",
    setup_state: "active",
    desired_enabled: true,
    access: { state: "ready", data: { effective_enabled: true }, freshness: { state: "known" } },
    usage: {
      state: "ready",
      data: { usable_bytes: 50_000_000, used_bytes: 5_000_000 },
      freshness: { state: "known" },
    },
    protection: {
      state: "ready",
      data: { status: "protected", state: "unchanged", last_verified_at: 1_795_377_660_000 },
      freshness: { state: "known", as_of: 1_795_377_660_000 },
    },
    release_id: ADMIN_RELEASE_ID,
    binding_id: "00000000-0000-4000-8000-000000000711",
    resource_generation: 1,
    operation: null,
    actions: [],
  };
  const second = {
    ...operatorSummary,
    operator_id: "00000000-0000-4000-8000-000000000718",
    display_name: "Birch",
    slug: "birch",
  };
  await page.route(`**/api/admin/operators/${second.operator_id}`, (route) =>
    route.fulfill({
      json: {
        operator: second,
        actions: [],
        readiness: { state: "ready", data: { state: "ready", checks: [] } },
      },
    }),
  );
  let finish = () => {};
  const hold = new Promise<void>((resolve) => {
    finish = resolve;
  });
  await page.route(`**/api/admin/operators/${ADMIN_OPERATOR_ID}/invitations`, async (route) => {
    await hold;
    await route.fulfill({ json: { invitationId: "first", token: "private-invite" } });
  });
  await page.route(`**/api/admin/operators/${ADMIN_OPERATOR_ID}/integrity*`, (route) =>
    route.fulfill({
      json: {
        status: "degraded",
        backup_ready: true,
        degraded_modules: [
          {
            module: "finance",
            label: "Finance",
            safeSummary: "First operator finding",
            suggestedActions: ["one", "two"].map((targetId) => ({
              actionId: "remedy",
              targetId,
              findingDigest: "digest",
              expectedTargetRevision: 1,
              summary: targetId,
            })),
          },
        ],
      },
    }),
  );
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        directory: {
          state: "ready",
          data: {
            items: [operatorSummary, second],
            matching_total: 2,
            freshness: { state: "known" },
          },
        },
        nextCursor: null,
        actions: [],
      },
    }),
  );
  await page.route(`**/api/admin/operators/${ADMIN_OPERATOR_ID}`, (route) =>
    route.fulfill({
      json: {
        operator: operatorSummary,
        operatorRevision: 2,
        readiness: { state: "ready", data: { state: "ready", checks: [] } },
        actions: [{ action: "admin_reissue_invitation", enabled: true }],
      },
    }),
  );
  await page.route(`**/api/admin/operators/${ADMIN_OPERATOR_ID}/repair-runtime`, (route) =>
    route.fulfill({
      json: {
        operation: { operation_id: OP_ID, kind: "repair_runtime", idempotency_key: "r1" },
        state: "succeeded",
        revision: 3,
        observed_at: 1_795_381_500_000,
      },
    }),
  );
  await page.route(`**/api/admin/operations/${OP_ID}`, (route) =>
    route.fulfill({
      json: {
        operation: { operation_id: OP_ID, kind: "repair_runtime", idempotency_key: "r1" },
        state: "succeeded",
        revision: 3,
        observed_at: 1_795_381_500_000,
      },
    }),
  );
  let switched = false;
  await page.route("**/api/admin/recovery/accept", (route) => {
    expect((route.request().postDataJSON() as { operation_id: string }).operation_id).toBe(OP_ID);
    switched = false;
    return route.fulfill({ json: { phase: "accepted" } });
  });
  await page.route("**/api/admin/recovery/status", (route) =>
    route.fulfill({
      json: {
        pendingAcceptance: switched ? { operationId: OP_ID, phase: "switched" } : null,
        mode: "recovery",
        reason: "admin_db_corrupt",
        activeAdminResourceRef: "admin-incarnation-1",
        catalog: {
          items: [
            {
              resource_id: POINT_ID,
              captured_at: 1_795_377_600_000,
              verified_at: 1_795_377_660_000,
            },
          ],
        },
      },
    }),
  );
  await page.route("**/api/admin/recovery/preview", (route) =>
    route.fulfill({
      json: {
        previewId: PREVIEW_ID,
        pointId: POINT_ID,
        deploymentId: "00000000-0000-4000-8000-000000000700",
        sourceGeneration: 1,
        selectedCapturedAt: 1_795_377_600_000,
        selectedVerifiedAt: 1_795_377_660_000,
        exactRequestHash: "b".repeat(64),
        expiresAt: 1_795_385_000_000,
      },
    }),
  );
  await page.route("**/api/admin/recovery/confirm", (route) =>
    route.fulfill({
      json: {
        operation: { operation_id: OP_ID, kind: "restore_control", idempotency_key: "c1" },
        state: "succeeded",
        revision: 2,
        observed_at: 1_795_381_600_000,
      },
    }),
  );

  await page.setViewportSize({ width: 1440, height: 900 });
  await page.goto("/admin/index.html");

  await expect(page.getByText("Protected — unchanged").first()).toBeVisible();
  await page.getByRole("button", { name: "Inspect" }).first().click();

  await expect(page.getByRole("heading", { name: "Runtime repair" })).toBeVisible();
  // Zero customer-workspace restore or plaintext export buttons in Admin detail.
  await expect(
    page.getByRole("button", { name: /restore workspace|export plaintext/i }),
  ).toHaveCount(0);

  await page.getByLabel(/replaces the Operator runtime container only/).check();
  await page.getByRole("button", { name: "Repair runtime" }).click();
  await expect(page.getByText(/Runtime repair operation/)).toBeVisible();
  await page.getByRole("button", { name: "Check operation status" }).click();
  await expect(page.getByText(/repair_runtime\): succeeded/)).toBeVisible();

  await page.getByText("Inspect integrity").click();
  await page.getByText("Review repair").first().click();
  await page.getByLabel(/Written operator consent/).fill("consent");
  await page.getByLabel(/Confirm deterministic/).check();
  await page.getByText("Review repair").click();
  await expect(page.getByLabel(/Written operator consent/)).toHaveValue("");
  await expect(page.getByLabel(/Confirm deterministic/)).not.toBeChecked();
  const invitation = page.waitForResponse((r) => r.url().endsWith("/invitations"));
  await page.getByText("Issue / reissue invitation").click();
  await page.getByText("← Back to operators").click();
  await page.getByRole("button", { name: "Inspect", exact: true }).last().click();
  await expect(page.getByRole("heading", { name: "Birch" })).toBeVisible();
  finish();
  await invitation;
  await expect(page.getByText("First operator finding")).toHaveCount(0);
  await expect(page.getByText(/Invitation issued/)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Birch" })).toBeVisible();
  // Switch to independent Admin Control-Plane Recovery surface.
  await page.getByRole("button", { name: "← Back to operators" }).click();
  await page.getByRole("button", { name: "Control recovery" }).click();
  await expect(page.getByRole("heading", { name: "Admin control-plane recovery" })).toBeVisible();
  await expect(page.getByText("Admin recovery mode")).toBeVisible();
  await page.getByRole("button", { name: "Preview control restore" }).click();
  await expect(page.getByRole("heading", { name: "Confirm control-plane restore" })).toBeFocused();
  await page.getByLabel(/Bootstrap Google \+ TOTP MFA/).check();
  await page.getByLabel(/restores the Admin control-plane database/).check();
  switched = true;
  await page.getByRole("button", { name: "Confirm control restore" }).click();
  await expect(page.getByText(/Control-plane restore switched/)).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Control recovery" }).click();
  await page.getByRole("button", { name: "Accept control restore" }).click();
  await expect(page.getByText("Control-plane restore accepted.")).toBeVisible();
  await expect(page.getByRole("button", { name: "Accept control restore" })).toHaveCount(0);
});
