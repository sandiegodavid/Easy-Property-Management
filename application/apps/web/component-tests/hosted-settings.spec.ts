import { expect, test } from "@playwright/test";

const fixture = "/component-tests/hosted-settings.html";

const READY_SETTINGS = {
  surface: "operator_settings",
  subscription: {
    plan: "pilot",
    lifecycle: "active",
    access_allowed: true,
    policy_revision: 1,
    policy_version: 1,
    max_units: null,
    active_units: 3,
    available_units: null,
    overage: 0,
    measurement_state: "known",
    measured_at: 1700000000000,
  },
  delivery_owner: "H04",
  scope: {
    kind: "workspace",
    operator_id: "11111111-1111-4111-8111-111111111111",
    workspace_id: "22222222-2222-4222-8222-222222222222",
  },
  usage: {
    state: "ready",
    data: {
      quota_mode: "unmetered_fair_use",
      usable_bytes: null,
      used_bytes: 12_500_000,
    },
    freshness: {
      state: "known",
      as_of: 1795377600000,
      source_revision: "usage:1",
    },
  },
  protection: {
    state: "unavailable",
    data: null,
    freshness: {
      state: "unavailable",
      error_code: "backup_protection_unavailable",
    },
  },
  support_contact: "pilot-support@example.com",
  maintenance: {
    state: "unavailable",
    data: null,
    freshness: {
      state: "unavailable",
      error_code: "no_announced_maintenance",
    },
  },
  actions: [{ action: "operator_read_settings", enabled: true }],
  usageBreakdown: {
    committedDbBytes: 2_500_000,
    retainedFileBytes: 10_000_000,
    reservedBytes: 0,
    remainingBytes: null,
    measurementVersion: "logical-v1",
  },
};

test.beforeEach(async ({ page }) => {
  await page.route("**/api/hosted/recovery/status", (route) =>
    route.fulfill({ status: 503, json: { detail: { code: "recovery_unavailable" } } }),
  );
});

test("hosted mode displays Pilot fair-use summary without 50 MB quota bar, unavailable protection, support contact, and zero upgrade controls", async ({
  page,
}) => {
  await page.route("**/api/hosted/settings", (route) => route.fulfill({ json: READY_SETTINGS }));

  await page.goto(`${fixture}?mode=hosted`);

  await expect(page.getByRole("heading", { name: "Workspace plan and protection" })).toBeVisible();
  await expect(page.getByTestId("hosted-plan-summary")).toContainText("Pilot · Active");
  await expect(page.getByTestId("hosted-fair-use-summary")).toContainText(
    "Unlimited storage included, subject to fair use.",
  );
  // STORAGE-001.5: 50 MB storage quota bar is retired.
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByText("50.00 MB logical storage")).toHaveCount(0);
  await expect(page.getByText("Unlimited units")).toBeVisible();
  await expect(page.getByRole("link", { name: "3 · View unit breakdown" })).toHaveAttribute(
    "href",
    "/properties?units=all",
  );
  await page.getByText("Fair use and upload limits").press("Enter");
  await expect(page.getByText(/Each email can be/)).toBeVisible();
  await expect(page.getByText("Protection unavailable. Refresh to check again.")).toBeVisible();
  await expect(page.getByText("pilot-support@example.com")).toBeVisible();

  // Explicit exclusions: zero paid-upgrade, billing, plan-change, or idle-wake controls.
  const bodyText = (await page.locator("body").textContent()) ?? "";
  expect(bodyText).not.toMatch(/upgrade|billing|paid plan|change plan|schedule maintenance|wake/i);
  await expect(page.getByText("Maintenance notice")).toHaveCount(0);
});

test("hosted mode surfaces restored evidence verification_pending, missing, and quarantined states alongside degraded protection", async ({
  page,
}) => {
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        ...READY_SETTINGS,
        subscription: {
          ...READY_SETTINGS.subscription,
          plan: "starter",
          max_units: 5,
          available_units: 2,
        },
        usage: {
          state: "unavailable",
          data: null,
          freshness: { state: "unavailable", error_code: "usage_state_unreadable" },
        },
        protection: {
          state: "ready",
          data: { status: "degraded", last_verified_at: 1795377600000 },
        },
        usageBreakdown: null,
        evidenceIntegrity: {
          verificationPendingCount: 3,
          missingCount: 1,
          quarantinedCount: 2,
        },
        maintenance: {
          state: "ready",
          data: { message: "Planned maintenance Sunday 02:00 UTC." },
        },
      },
    }),
  );

  await page.goto(`${fixture}?mode=hosted`);

  await expect(page.getByTestId("hosted-plan-summary")).toContainText("Starter");
  await expect(page.getByTestId("pilot0-disclosure")).toHaveCount(0);
  await expect(page.getByTestId("hosted-evidence-integrity-summary")).toContainText(
    "3 file(s) pending full integrity verification after restore.",
  );
  await expect(page.getByTestId("hosted-evidence-integrity-summary")).toContainText(
    "1 restored file(s) are missing from evidence storage.",
  );
  await expect(page.getByTestId("hosted-evidence-integrity-summary")).toContainText(
    "2 file(s) failed integrity verification and are quarantined.",
  );
  await expect(
    page.getByText("Degraded — latest verified point: 2026-11-22T20:00:00.000Z"),
  ).toBeVisible();
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByTestId("hosted-maintenance-announced")).toContainText(
    "Planned maintenance Sunday 02:00 UTC.",
  );
});

test("local mode does not render HostedSettings or call /api/hosted/settings", async ({ page }) => {
  let settingsCalls = 0;
  await page.route("**/api/hosted/settings", async (route) => {
    settingsCalls += 1;
    await route.fulfill({ json: READY_SETTINGS });
  });

  await page.goto(`${fixture}?mode=local`);

  await expect(page.getByRole("heading", { name: "Settings" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Workspace plan and protection" })).toHaveCount(0);
  expect(settingsCalls).toBe(0);
});

test("507 hosted_storage_quota_exceeded preserves form input as a definite rejection", async ({
  page,
}) => {
  await page.route("**/api/hosted/settings", (route) => route.fulfill({ json: READY_SETTINGS }));
  await page.route("**/api/properties", (route) =>
    route.fulfill({
      status: 507,
      json: {
        detail: {
          code: "hosted_storage_quota_exceeded",
          message:
            "Workspace storage limit (50 MB Free pilot) reached. Remove files or contact pilot-support@example.com.",
        },
      },
    }),
  );

  await page.goto(`${fixture}?mode=hosted`);
  const input = page.getByLabel("Property name");
  await input.fill("123 Oak Street");
  await page.getByRole("button", { name: "Save property" }).click();

  await expect(page.getByRole("alert")).toContainText("50 MB Free pilot");
  await expect(page.getByTestId("outcome-flag")).toHaveText("definite");
  await expect(input).toHaveValue("123 Oak Street");
});

test("H06.5 Pilot 0 maintenance updating notice and disclosure render cleanly at 390px, 900px, and 1440px in Light and Dark themes", async ({
  page,
}) => {
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        ...READY_SETTINGS,
        maintenance: {
          state: "ready",
          data: {
            message: "Applying Pilot 0 runtime update.",
            starts_at: 1795377600000,
            ends_at: 1795379400000,
          },
          freshness: {
            state: "known",
            as_of: 1795377600000,
            source_revision: "maintenance:in_progress:1795377600000",
          },
        },
      },
    }),
  );

  for (const colorScheme of ["light", "dark"] as const) {
    await page.emulateMedia({ colorScheme });
    for (const width of [390, 900, 1440]) {
      await page.setViewportSize({ width, height: 844 });
      await page.goto(`${fixture}?mode=hosted`);
      await expect(page.getByTestId("hosted-maintenance-in-progress")).toContainText(
        "Updating your workspace:",
      );
      await expect(page.getByTestId("pilot0-disclosure")).toContainText("No contractual SLA");
      const overflow = await page.evaluate(
        () => document.documentElement.scrollWidth > document.documentElement.clientWidth,
      );
      expect(overflow).toBe(false);
    }
  }
});

test("unknown subscription does not invent a Pilot plan", async ({ page }) => {
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({ json: { ...READY_SETTINGS, subscription: null } }),
  );
  await page.goto(`${fixture}?mode=hosted`);
  await expect(page.getByTestId("hosted-plan-summary")).toHaveText("Plan unavailable");
  await expect(page.getByTestId("pilot0-disclosure")).toHaveCount(0);
  await expect(page.getByTestId("hosted-fair-use-summary")).toBeVisible();
});

for (const [used, limit, highlight] of [
  [0, 5, false],
  [3, 5, false],
  [4, 5, true],
  [1, 2, true],
  [8, 10, true],
  [5, 5, true],
  [6, 5, true],
  [null, 5, false],
] as const) {
  test(`Plan capacity · ${used} of ${limit}`, async ({ page }) => {
    await page.route("**/api/hosted/settings", (route) =>
      route.fulfill({
        json: {
          ...READY_SETTINGS,
          subscription: {
            ...READY_SETTINGS.subscription,
            plan: "starter",
            active_units: used,
            max_units: limit,
            available_units: used === null ? null : Math.max(0, limit - used),
            overage: used === null ? null : Math.max(0, used - limit),
            measurement_state: used === null ? "unavailable" : "known",
            measured_at: used === null ? null : 1700000000000,
          },
        },
      }),
    );
    await page.goto(fixture + "?mode=hosted");
    await expect(
      page
        .getByText(used === null ? "Count unavailable" : `${used} of ${limit}`, { exact: false })
        .first(),
    ).toBeVisible();
    await expect(page.locator(".unit-capacity-alert")).toHaveCount(highlight ? 1 : 0);
    if (used !== null && used > limit)
      await expect(page.getByText("1 over the limit")).toBeVisible();
  });
}

for (const [status, code, outcome, expected] of [
  [409, "unit_limit_exceeded", "rejected", "definite"],
  [503, "hosted_entitlement_unavailable", "rejected", "definite"],
  [503, "hosted_entitlement_unavailable", undefined, "unknown"],
  [503, "unit_limit_exceeded", undefined, "unknown"],
  [0, "interrupted", undefined, "unknown"],
] as const) {
  test(`Inventory submission ${status} ${code} stays ${expected}`, async ({ page }) => {
    await page.route("**/api/hosted/settings", (route) => route.fulfill({ json: READY_SETTINGS }));
    await page.route("**/api/properties", (route) =>
      status === 0
        ? route.abort()
        : route.fulfill({
            status,
            json: { detail: { code, message: "Review your workspace plan.", outcome } },
          }),
    );
    await page.goto(fixture + "?mode=hosted");
    const field = page.getByLabel("Property name");
    await field.fill("Maple");
    await page.getByRole("button", { name: "Save property" }).click();
    await expect(page.getByTestId("outcome-flag")).toHaveText(expected);
    await expect(field).toHaveValue("Maple");
  });
}

test("overage reminders return at seven and thirty days without blocking existing work", async ({
  page,
}) => {
  let days = 0;
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        ...READY_SETTINGS,
        subscription: {
          ...READY_SETTINGS.subscription,
          plan: "starter",
          max_units: 10,
          active_units: 11,
          available_units: 0,
          overage: 1,
          overage_since: 1700000000000,
          measured_at: 1700000000000 + days * 86400000,
        },
      },
    }),
  );
  const home = fixture + "?mode=hosted&home=1";
  await page.goto(home);
  const banner = page.locator("aside.hosted-maintenance-banner");
  await expect(banner).toContainText("Over plan limit");
  await banner.getByRole("button", { name: "Dismiss" }).click();
  await expect(banner).toHaveCount(0);
  await expect(page.getByText("1 over the limit")).toBeVisible();
  days = 6;
  await page.goto(home);
  await expect(page.getByText("1 over the limit")).toBeVisible();
  await expect(banner).toHaveCount(0);
  days = 7;
  await page.goto(home);
  await expect(banner).toContainText("Reminder");
  days = 30;
  await page.goto(home);
  await expect(banner).toContainText("Admin review required");
});

for (const method of ["getItem", "setItem"] as const) {
  test("Home can dismiss an overage when storage denies " + method, async ({ page }) => {
    await page.addInitScript((method) => {
      const original = Object.getOwnPropertyDescriptor(Storage.prototype, method)?.value as (
        this: Storage,
        ...args: string[]
      ) => unknown;
      Object.defineProperty(Storage.prototype, method, {
        value: function (this: Storage, ...args: string[]) {
          if (this === sessionStorage && args[0]?.startsWith("unit-notice:"))
            throw new DOMException("Denied", "SecurityError");
          return original.apply(this, args);
        },
      });
    }, method);
    const errors: string[] = [];
    page.on("pageerror", (err) => errors.push(err.message));
    await page.route("**/api/hosted/settings", (route) =>
      route.fulfill({
        json: {
          ...READY_SETTINGS,
          subscription: {
            ...READY_SETTINGS.subscription,
            plan: "starter",
            max_units: 10,
            active_units: 11,
            available_units: 0,
            overage: 1,
          },
        },
      }),
    );
    await page.goto(fixture + "?mode=hosted&home=1");
    const banner = page.locator("aside.hosted-maintenance-banner");
    await banner.getByRole("button", { name: "Dismiss" }).click();
    await expect(banner).toHaveCount(0);
    await expect(page.getByText("1 over the limit")).toBeVisible();
    expect(errors).toEqual([]);
  });
}

test("out-of-window trial shows usage without overage guidance", async ({ page }) => {
  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        ...READY_SETTINGS,
        subscription: {
          ...READY_SETTINGS.subscription,
          lifecycle: "trial",
          access_allowed: false,
          plan: "starter",
          max_units: 10,
          active_units: 11,
          available_units: 0,
          overage: 1,
        },
      },
    }),
  );
  await page.goto(fixture + "?mode=hosted&home=1");
  await expect(page.getByText("1 over the limit")).toBeVisible();
  await expect(page.locator("aside.hosted-maintenance-banner")).toHaveCount(0);
  await expect(page.getByText(/Keep working with existing rentals/)).toHaveCount(0);
});
