import { expect, test, type Page } from "@playwright/test";

const WORKSPACE_ID = "00000000-0000-4000-8000-000000000501";
const OPERATOR_ID = "00000000-0000-4000-8000-000000000502";
const PRIMARY_ID = "00000000-0000-4000-8000-000000000510";
const ADMIN_ID = "00000000-0000-4000-8000-000000000511";
const EDITOR_ID = "00000000-0000-4000-8000-000000000512";
const READER_ID = "00000000-0000-4000-8000-000000000513";
const INVITE_ID = "00000000-0000-4000-8000-000000000520";
const TRANSFER_ID = "00000000-0000-4000-8000-000000000530";
const BG_ID = "00000000-0000-4000-8000-000000000540";
const PROPERTY_ID = "00000000-0000-4000-8000-000000000550";

const PRIMARY_CAPS = [
  "home.read",
  "portfolio.read",
  "portfolio.write",
  "files.read",
  "files.write",
  "audit.read",
  "search.read",
  "preferences.self.write",
  "recovery.self.write",
  "recovery.orphaned.reconcile",
  "settings.provider_categories.write",
  "team.read_summary",
  "team.read_details",
  "team.manage_standard",
  "team.manage_admin",
  "workspace.primary.transfer",
  "workspace.primary.accept",
  "workspace.export.full",
  "workspace.recovery.restore",
];

const EDITOR_CAPS = [
  "home.read",
  "portfolio.read",
  "portfolio.write",
  "files.read",
  "files.write",
  "audit.read",
  "search.read",
  "preferences.self.write",
  "recovery.self.write",
  "team.read_summary",
  "workspace.primary.accept",
];

const READER_CAPS = [
  "home.read",
  "portfolio.read",
  "files.read",
  "audit.read",
  "search.read",
  "preferences.self.write",
  "team.read_summary",
  "workspace.primary.accept",
];

const ADMIN_CAPS = [
  "home.read",
  "portfolio.read",
  "portfolio.write",
  "files.read",
  "files.write",
  "audit.read",
  "search.read",
  "preferences.self.write",
  "recovery.self.write",
  "recovery.orphaned.reconcile",
  "settings.provider_categories.write",
  "team.read_summary",
  "team.read_details",
  "team.manage_standard",
  "workspace.primary.accept",
];

function makeBootstrap(currentMember: Record<string, unknown>) {
  return {
    contractVersion: 1,
    capabilityVersion: 1,
    serverTimeUtc: "2026-12-29T12:00:00Z",
    state: "ready",
    workspaceId: WORKSPACE_ID,
    runtimeEpoch: "epoch-1",
    canWrite: true,
    capabilities: [
      "operator.property-directory",
      "operator.owner-directory",
      "operator.context-overviews",
      "operator.preferences",
      "operator.recovery",
    ],
    recoveryActions: [],
    preferencesState: "available",
    preferences: {
      appearance: "light",
      destinationOrder: [
        "home",
        "properties",
        "owners",
        "renters",
        "providers",
        "leasing",
        "money",
        "maintenance",
        "settings",
      ],
      hiddenDestinationIds: [],
      revision: 1,
      updatedAt: "2026-12-29T10:00:00Z",
    },
    degradedModules: [],
    currentMember,
  };
}

async function mountHostedShell(page: Page, initialBootstrap: () => Record<string, unknown>) {
  await page.route("**/*", async (route) => {
    const req = route.request();
    if (req.resourceType() === "document") {
      const response = await route.fetch();
      const html = await response.text();
      await route.fulfill({
        response,
        body: html.replace(
          "<head>",
          '<head><meta name="epm-deployment" content="hosted_managed" />',
        ),
      });
      return;
    }
    await route.fallback();
  });

  await page.route("**/api/hosted/session", (route) =>
    route.fulfill({
      json: {
        identity: "hosted-member-1",
        sessionId: "sess-1",
        csrfToken: "csrf-token-1",
        expiresAt: Date.now() + 3_600_000,
        renewAfter: Date.now() + 1_800_000,
        supportContact: "support@example.com",
        capabilities: ["records.read", "records.write"],
      },
    }),
  );

  await page.route("**/api/hosted/settings", (route) =>
    route.fulfill({
      json: {
        surface: "operator_settings",
        subscription: {
          plan: "pilot",
          lifecycle: "active",
          access_allowed: true,
          policy_revision: 1,
          policy_version: 1,
          max_units: 25,
          active_units: 3,
          available_units: 22,
          overage: 0,
          measurement_state: "known",
          measured_at: 1700000000000,
        },
        usage: { state: "unavailable", data: null },
        protection: { state: "unavailable", data: null },
        support_contact: "support@example.com",
        maintenance: { state: "unavailable", data: null },
        canExportWorkspace: true,
      },
    }),
  );

  await page.route("**/api/hosted/recovery/status", (route) =>
    route.fulfill({ status: 503, json: { detail: { code: "recovery_unavailable" } } }),
  );

  await page.route("**/api/operator/bootstrap", (route) =>
    route.fulfill({ json: initialBootstrap() }),
  );

  await page.route("**/api/hosted/drafts/*/lease", (route) =>
    route.fulfill({
      json: {
        leaseId: "lease-1",
        expiresAt: Date.now() + 600_000,
        revision: 1,
      },
    }),
  );

  await page.route("**/api/operator/recovery*", (route) =>
    route.fulfill({
      json: {
        asOf: "2026-12-29T12:00:00Z",
        matchingTotal: 0,
        items: [],
        nextCursor: null,
      },
    }),
  );

  let lastRecoveryPayload: Record<string, unknown> = {};
  await page.route("**/api/operator/recovery/**", async (route) => {
    const req = route.request();
    const url = req.url();
    if (req.method() === "PUT") {
      const body = req.postDataJSON() as Record<string, unknown>;
      lastRecoveryPayload = (body.payload as Record<string, unknown>) ?? {};
      const recordId = url.split("/").pop() ?? "00000000-0000-4000-8000-000000000901";
      await route.fulfill({
        json: {
          id: recordId,
          formKey: body.formKey ?? "portfolio.property.create",
          schemaVersion: body.schemaVersion ?? 1,
          sourceKind: body.sourceKind ?? null,
          sourceId: body.sourceId ?? null,
          baseSourceRevision: body.baseSourceRevision ?? null,
          label: body.label ?? null,
          status: "active",
          reuseState: "available",
          revision: 1,
          savedAt: "2026-12-29T12:00:00Z",
          payload: lastRecoveryPayload,
          attemptKey: null,
          attemptFingerprint: null,
        },
      });
      return;
    }
    if (req.method() === "POST" && url.endsWith("/attempt")) {
      const body = req.postDataJSON() as Record<string, unknown>;
      const parts = url.split("/");
      const recordId = parts[parts.length - 2] ?? "00000000-0000-4000-8000-000000000901";
      await route.fulfill({
        json: {
          id: recordId,
          formKey: "portfolio.property.create",
          schemaVersion: 1,
          sourceKind: null,
          sourceId: null,
          baseSourceRevision: null,
          label: null,
          status: "outcome_unknown",
          reuseState: "available",
          revision: 2,
          savedAt: "2026-12-29T12:00:01Z",
          payload: lastRecoveryPayload,
          attemptKey:
            body.attemptKey ?? body.idempotencyKey ?? "00000000-0000-4000-8000-000000000902",
          attemptFingerprint: body.requestFingerprint ?? "fp-1",
        },
      });
      return;
    }
    if (req.method() === "POST" && url.endsWith("/return")) {
      const parts = url.split("/");
      const recordId = parts[parts.length - 2] ?? "00000000-0000-4000-8000-000000000901";
      await route.fulfill({
        json: {
          id: recordId,
          formKey: "portfolio.property.create",
          schemaVersion: 1,
          sourceKind: null,
          sourceId: null,
          baseSourceRevision: null,
          label: null,
          status: "active",
          reuseState: "available",
          revision: 3,
          savedAt: "2026-12-29T12:00:02Z",
          payload: lastRecoveryPayload,
          attemptKey: null,
          attemptFingerprint: null,
        },
      });
      return;
    }
    await route.fulfill({
      json: {
        asOf: "2026-12-29T12:00:00Z",
        matchingTotal: 0,
        items: [],
        nextCursor: null,
      },
    });
  });

  await page.route("**/api/operator/changes*", (route) =>
    route.fulfill({
      json: { workspaceId: WORKSPACE_ID, runtimeEpoch: "epoch-1", sourceRevision: "1" },
    }),
  );
  await page.route("**/api/operator/feedback*", (route) =>
    route.fulfill({ json: { feedbackFormUrl: null, inviteRequestUrl: null } }),
  );
  await page.route("**/api/operator/home*", (route) =>
    route.fulfill({
      json: {
        asOf: "2026-12-29T12:00:00Z",
        status: {
          activePropertyCount: 1,
          activeUnitCount: 2,
          occupiedUnitCount: 1,
          vacantUnitCount: 1,
          attentionCount: 0,
        },
        attention: { items: [], total: 0 },
        collections: {},
        modules: {},
      },
    }),
  );
}

test("Primary Settings -> Team supports invite copy-once link, overage banner, member removal dialog, and break-glass veto banner", async ({
  page,
}) => {
  const bootstrap = makeBootstrap({
    memberId: PRIMARY_ID,
    displayName: "Primary Owner",
    role: "primary",
    capabilities: PRIMARY_CAPS,
    pendingPrimaryTransfer: null,
    pendingBreakGlass: {
      breakGlassId: BG_ID,
      targetKind: "promote_admin",
      cooldownEndsAt: "2027-01-05T12:00:00Z",
    },
  });

  await mountHostedShell(page, () => bootstrap);

  let removedMemberId: string | null = null;
  let teamState = {
    seats: {
      activeCount: 3,
      pendingInviteCount: 0,
      totalCount: 3,
      maxMembers: 5,
      overSeatLimit: false,
    },
    currentMember: { memberId: PRIMARY_ID, role: "primary" },
    members: [
      {
        memberId: PRIMARY_ID,
        displayName: "Primary Owner",
        role: "primary",
        isCurrentUser: true,
        canEditDisplayName: true,
        email: "primary@example.com",
        joinedAt: "2026-12-01T10:00:00Z",
        lastActiveAt: "2026-12-29T11:55:00Z",
        canChangeRole: false,
        canRemove: false,
        canSignOutDevices: false,
      },
      {
        memberId: EDITOR_ID,
        displayName: "Sam Editor",
        role: "editor",
        isCurrentUser: false,
        canEditDisplayName: true,
        email: "sam@example.com",
        joinedAt: "2026-12-10T10:00:00Z",
        lastActiveAt: "2026-12-29T11:00:00Z",
        canChangeRole: true,
        canRemove: true,
        canSignOutDevices: true,
      },
    ],
    pendingInvites: [] as Record<string, unknown>[],
    pendingPrimaryTransfer: null,
    pendingBreakGlass: {
      breakGlassId: BG_ID,
      targetKind: "promote_admin",
      cooldownEndsAt: "2027-01-05T12:00:00Z",
    },
  };

  await page.route("**/api/hosted/team", (route) => route.fulfill({ json: teamState }));
  await page.route("**/api/hosted/team/invites", async (route) => {
    const body = route.request().postDataJSON() as { email: string; role: string };
    teamState = {
      ...teamState,
      seats: { ...teamState.seats, pendingInviteCount: 1, totalCount: 4 },
      pendingInvites: [
        {
          inviteId: INVITE_ID,
          email: body.email,
          displayName: "New Teammate",
          role: body.role,
          invitedByMemberId: PRIMARY_ID,
          invitedByName: "Primary Owner",
          createdAt: "2026-12-29T12:00:00Z",
          expiresAt: "2027-01-05T12:00:00Z",
          deliveryMode: "manual_copy",
          canRevoke: true,
          canReissue: true,
        },
      ],
    };
    await route.fulfill({
      status: 201,
      json: {
        inviteId: INVITE_ID,
        email: body.email,
        role: body.role,
        expiresAt: "2027-01-05T12:00:00Z",
        inviteUrl: "https://cedar.epmdemo.xyz/auth/invite?token=one-time-secret-token",
      },
    });
  });

  await page.route(`**/api/hosted/team/members/${EDITOR_ID}`, async (route) => {
    if (route.request().method() === "DELETE") {
      removedMemberId = EDITOR_ID;
      teamState = {
        ...teamState,
        members: teamState.members.filter((m) => m.memberId !== EDITOR_ID),
      };
      await route.fulfill({ json: { memberId: EDITOR_ID, status: "removed" } });
      return;
    }
    await route.fallback();
  });

  await page.goto("/settings/team");

  await expect(page.getByTestId("break-glass-veto-banner")).toBeVisible();
  await expect(page.getByTestId("team-break-glass-veto")).toBeVisible();
  await expect(page.getByTestId("team-seat-summary")).toContainText("3 of 5 team seats used");

  // Invite team member -> copy-once link panel
  const inviteForm = page.getByTestId("team-invite-form");
  await inviteForm.getByLabel("Email").fill("new.member@example.com");
  await inviteForm.getByLabel("Display name (optional)").fill("New Teammate");
  await inviteForm.getByLabel("Role", { exact: true }).selectOption("administrator");
  await inviteForm.getByRole("button", { name: "Create invite link" }).click();

  await expect(page.getByTestId("team-invite-link-panel")).toBeVisible();
  await expect(page.getByTestId("team-invite-url")).toHaveText(
    "https://cedar.epmdemo.xyz/auth/invite?token=one-time-secret-token",
  );
  await expect(page.getByTestId("team-pending-invites")).toContainText("new.member@example.com");

  // Remove member via native <dialog> confirmation
  await page.getByTestId(`team-member-${EDITOR_ID}`).locator("summary").click();
  await page.getByRole("button", { name: "Remove member" }).click();
  const dialog = page.locator("dialog[open]");
  await expect(dialog).toBeVisible();
  await expect(dialog).not.toHaveAttribute("role", "dialog");
  await expect(dialog).not.toHaveAttribute("aria-modal");
  await dialog.getByRole("button", { name: "Remove member" }).click();
  await expect(page.getByTestId("team-action-status")).toContainText("Sam Editor was removed");
  expect(removedMemberId).toBe(EDITOR_ID);

  // Primary sees Portable workspace export in Settings
  await page.goto("/settings");
  await expect(page.getByTestId("hosted-export-section")).toBeVisible();
});

test("Reader sees Read-only badge, omits create/unfinished controls, blocks direct create route, and saves personal preferences", async ({
  page,
}) => {
  const bootstrap = makeBootstrap({
    memberId: READER_ID,
    displayName: "Pat Reader",
    role: "reader",
    capabilities: READER_CAPS,
    pendingPrimaryTransfer: null,
    pendingBreakGlass: null,
  });

  await mountHostedShell(page, () => bootstrap);

  let savedPrefs = false;
  await page.route("**/api/operator/preferences", async (route) => {
    if (route.request().method() === "PUT") {
      savedPrefs = true;
      await route.fulfill({
        json: {
          ...bootstrap.preferences,
          revision: 2,
          updatedAt: "2026-12-29T12:05:00Z",
        },
      });
      return;
    }
    await route.fulfill({ json: bootstrap.preferences });
  });

  await page.goto("/properties/new");
  await expect(page.getByTestId("reader-role-badge")).toHaveText("Read-only (Reader)");
  await expect(page.getByRole("link", { name: /Unfinished forms/i })).toHaveCount(0);
  await expect(page.getByTestId("read-only-access-notice")).toBeVisible();
  await expect(page.getByRole("link", { name: /Back/i })).toBeVisible();

  // Reader can still save their own preferences
  await page.goto("/settings");
  await expect(page.getByTestId("hosted-export-section")).toHaveCount(0);
  await page.getByRole("button", { name: "Save preferences" }).click();
  await expect(page.getByText("Preferences saved.")).toBeVisible();
  expect(savedPrefs).toBe(true);
});

test("Live Editor -> Reader downgrade on 403 insufficient_role refreshes capabilities and preserves unsaved form input", async ({
  page,
}) => {
  let downgraded = false;
  await mountHostedShell(page, () =>
    makeBootstrap(
      downgraded
        ? {
            memberId: EDITOR_ID,
            displayName: "Sam Editor",
            role: "reader",
            capabilities: READER_CAPS,
            pendingPrimaryTransfer: null,
            pendingBreakGlass: null,
          }
        : {
            memberId: EDITOR_ID,
            displayName: "Sam Editor",
            role: "editor",
            capabilities: EDITOR_CAPS,
            pendingPrimaryTransfer: null,
            pendingBreakGlass: null,
          },
    ),
  );

  await page.route("**/api/properties", async (route) => {
    if (route.request().method() === "POST") {
      downgraded = true;
      await route.fulfill({
        status: 403,
        json: {
          detail: {
            code: "insufficient_role",
            message: "Your workspace role does not permit this action.",
          },
        },
      });
      return;
    }
    await route.fulfill({ json: { items: [], nextCursor: null } });
  });
  await page.route("**/api/portfolio/unit-capacity*", (route) =>
    route.fulfill({
      json: {
        allowed: true,
        plan: "pilot",
        lifecycle: "active",
        activeUnits: 1,
        maxUnits: 25,
        availableUnits: 24,
        overage: 0,
        measurementState: "known",
      },
    }),
  );
  await page.route("**/api/operator/draft-leases*", (route) =>
    route.fulfill({ json: { leaseId: "lease-1", expiresAt: "2026-12-29T13:00:00Z" } }),
  );

  await page.goto("/properties?workflow=portfolio.property.create");
  const nameInput = page.getByLabel("Display name (required)");
  await nameInput.fill("Oakwood Manor");
  await page.getByLabel("Address line1 (required)").fill("100 Oak St");
  await page.getByLabel("City (required)").fill("Portland");
  await page.getByLabel("State").selectOption("OR");
  await page.getByLabel(/Postal code/i).fill("97201");
  await page.getByRole("button", { name: "Create property" }).click();

  await expect(page.getByTestId("role-changed-banner")).toContainText(
    "Your workspace role changed; this action is no longer permitted.",
  );
  await expect(page.getByTestId("reader-role-badge")).toHaveText("Read-only (Reader)");
  // Unsaved user input stays mounted and intact for copy-out.
  await expect(nameInput).toHaveValue("Oakwood Manor");
});

test("Administrator sees incoming Primary transfer banner, History actor display names, and 409 updater attribution", async ({
  page,
}) => {
  const bootstrap = makeBootstrap({
    memberId: ADMIN_ID,
    displayName: "Alex Admin",
    role: "administrator",
    capabilities: ADMIN_CAPS,
    pendingPrimaryTransfer: {
      transferId: TRANSFER_ID,
      direction: "incoming",
      counterpartyName: "Primary Owner",
      expiresAt: "2027-01-01T12:00:00Z",
    },
    pendingBreakGlass: null,
  });

  await mountHostedShell(page, () => bootstrap);

  await page.route(`**/api/properties/${PROPERTY_ID}`, async (route) => {
    if (route.request().method() === "PATCH") {
      await route.fulfill({
        status: 409,
        json: {
          detail: {
            code: "revision_conflict",
            message: "Revision mismatch",
            lastUpdatedByDisplayName: "Jane Doe",
            lastUpdatedAt: "2026-12-29T11:30:00Z",
          },
        },
      });
      return;
    }
    await route.fulfill({
      json: {
        id: PROPERTY_ID,
        displayName: "Maple Court",
        propertyType: "single_family",
        status: "active",
        inventoryLayout: "single_unit",
        timeZone: "America/Los_Angeles",
        revision: 2,
        addressLine1: "100 Maple St",
        city: "Portland",
        region: "OR",
        postalCode: "97201",
        countryCode: "US",
        ownerships: [],
        spaces: [],
        statusSummary: {
          activeSpaceCount: 1,
          occupiedCount: 0,
          vacantCount: 1,
          unknownOccupancyCount: 0,
          availableNowCount: 1,
          availableLaterCount: 0,
          needsAttentionCount: 0,
          archivedSpaceCount: 0,
        },
      },
    });
  });

  await page.route(`**/api/audit/events/property/${PROPERTY_ID}*`, (route) =>
    route.fulfill({
      json: {
        events: [
          {
            id: "00000000-0000-4000-8000-000000000601",
            action: "updated",
            occurredAt: "2026-12-29T11:30:00Z",
            actorKind: "hosted_operator",
            actorReference: PRIMARY_ID,
            actorDisplayName: "Jane Doe",
            actorStatus: "active",
            before: { displayName: "Old Maple" },
            after: { displayName: "Maple Court" },
          },
          {
            id: "00000000-0000-4000-8000-000000000602",
            action: "created",
            occurredAt: "2026-12-01T09:00:00Z",
            actorKind: "hosted_operator",
            actorReference: EDITOR_ID,
            actorDisplayName: "Former Teammate",
            actorStatus: "former",
            before: {},
            after: { displayName: "Old Maple" },
          },
        ],
      },
    }),
  );

  await page.route("**/api/operator/properties/*/overview*", (route) =>
    route.fulfill({
      json: {
        asOf: "2026-12-29T12:00:00Z",
        subject: {
          kind: "property",
          id: PROPERTY_ID,
          displayName: "Maple Court",
          status: "active",
          revision: 2,
          inventoryLayout: "single_unit",
        },
        sections: {
          leases: { kind: "leases", availability: "available", items: [] },
        },
      },
    }),
  );

  await page.goto(`/properties/${PROPERTY_ID}/overview`);
  await expect(page.getByTestId("incoming-primary-transfer-banner")).toContainText(
    "Primary Owner has offered to transfer Primary ownership to you",
  );

  await page.locator("details.property-history summary").first().click();
  await expect(page.getByText("By Jane Doe", { exact: true })).toBeVisible();
  await expect(page.getByText("By Former Teammate (former member)", { exact: true })).toBeVisible();

  // Trigger a 409 conflict on property edit and verify lastUpdatedByDisplayName attribution
  await page.route("**/api/operator/draft-leases*", (route) =>
    route.fulfill({ json: { leaseId: "lease-2", expiresAt: "2026-12-29T13:00:00Z" } }),
  );
  await page.goto(`/properties?workflow=portfolio.property.patch&target=${PROPERTY_ID}`);
  const editName = page.getByLabel("Display name", { exact: true });
  await editName.fill("Maple Court Updated");
  await page.locator('button[type="submit"]').click();
  await expect(page.getByRole("alert").first()).toContainText(
    /Updated by Jane Doe at .* — review latest before saving\./,
  );
});

test("Admin Portal renders Team & Routing card and Break-Glass Primary Transfer dialog", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({
      json: { expiresAt: Date.now() + 3_600_000, csrfToken: "admin-csrf-token" },
    }),
  );
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      json: {
        principalId: "admin-a",
        provisioning: { environment: "hosted", blockers: [] },
        deploymentId: "00000000-0000-4000-8000-000000000700",
        publicBaseDomain: "epmdemo.xyz",
        loginOrigin: "https://login.epmdemo.xyz",
        registryGeneration: 1,
        freePolicy: null,
        qualifiedOperatorReleases: [],
        admissionCommitment: null,
        capacity: { available: true },
      },
    }),
  );
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false, activeAlerts: [] } }),
  );
  const operatorSummary = {
    operator_id: OPERATOR_ID,
    workspace_id: WORKSPACE_ID,
    display_name: "Cedar Crest",
    slug: "cedar-crest",
    setup_state: "active",
    desired_enabled: true,
    effective_plan_code: "pilot",
    effective_lifecycle: "active",
    effective_max_units: 25,
    units: { state: "known", active_units: 3, measured_at: 1700000000000, expires_in_ms: null },
    access: { state: "ready", data: { effective_enabled: true } },
    usage: { state: "unavailable", data: null },
    protection: { state: "unavailable", data: null },
    release_id: "00000000-0000-4000-8000-000000000703",
    actions: [],
  };
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        unit_totals: null,
        directory: {
          state: "ready",
          data: { items: [operatorSummary], matching_total: 1, freshness: { state: "known" } },
        },
        nextCursor: null,
        actions: [],
      },
    }),
  );
  await page.route(`**/api/admin/operators/${OPERATOR_ID}`, (route) =>
    route.fulfill({
      json: {
        operator: operatorSummary,
        readiness: { state: "ready", data: { state: "ready", checks: [] } },
        actions: [],
      },
    }),
  );

  let teamResponse = {
    operatorId: OPERATOR_ID,
    workspaceId: WORKSPACE_ID,
    primary: {
      displayName: "Primary Owner",
      email: "primary@example.com",
      emailKey: "google:primary@example.com",
      subjectPresent: true,
      setupState: "active",
      accessEpoch: 2,
    },
    seats: { activeCount: 2, pendingInviteCount: 1, maxMembers: 5 },
    routingRoster: [
      {
        routingId: "00000000-0000-4000-8000-000000000801",
        memberId: PRIMARY_ID,
        inviteId: null,
        emailKey: "google:primary@example.com",
        role: "primary",
        status: "active",
        claimedAt: 1700000000000,
        expiresAt: null,
        updatedAt: 1700000000000,
        sourceRevision: 3,
      },
      {
        routingId: "00000000-0000-4000-8000-000000000802",
        memberId: ADMIN_ID,
        inviteId: null,
        emailKey: "google:admin@example.com",
        role: "administrator",
        status: "active",
        claimedAt: 1700000500000,
        expiresAt: null,
        updatedAt: 1700000500000,
        sourceRevision: 4,
      },
    ],
    breakGlassTransfers: [] as Record<string, unknown>[],
  };

  await page.route(`**/api/admin/operators/${OPERATOR_ID}/team`, (route) =>
    route.fulfill({ json: teamResponse }),
  );
  await page.route(`**/api/admin/operators/${OPERATOR_ID}/break-glass/stage`, async (route) => {
    const body = route.request().postDataJSON() as {
      targetKind: string;
      targetMemberId: string;
      reasonRef: string;
      emergencyOverride: boolean;
    };
    const staged = {
      breakGlassId: BG_ID,
      operatorId: OPERATOR_ID,
      operationId: "00000000-0000-4000-8000-000000000899",
      targetKind: body.targetKind,
      targetMemberId: body.targetMemberId,
      targetEmailKey: null,
      reasonRef: body.reasonRef,
      emergencyOverride: body.emergencyOverride,
      initiatedByAdminId: "admin-a",
      cooldownEndsAt: Date.now() + 7 * 86_400_000,
      state: "cooldown_pending",
      createdAt: Date.now(),
      resolvedAt: null,
      revision: 1,
    };
    teamResponse = { ...teamResponse, breakGlassTransfers: [staged] };
    await route.fulfill({ status: 201, json: staged });
  });

  await page.goto("/admin/index.html");
  await page.getByRole("button", { name: "Inspect" }).click();

  await expect(page.getByTestId("admin-team-routing-card")).toBeVisible();
  await expect(page.getByTestId("admin-team-seats")).toContainText("2 active · 1 pending · 5 max");
  await expect(page.getByText("google:admin@example.com", { exact: true })).toBeVisible();

  await page.getByRole("button", { name: "Break-Glass Primary Transfer" }).click();
  const dialog = page.getByTestId("admin-break-glass-dialog");
  await expect(dialog).toBeVisible();
  await expect(dialog).not.toHaveAttribute("role", "dialog");
  await expect(dialog).not.toHaveAttribute("aria-modal");

  await dialog.getByLabel("Written consent reference (H06 D10)").fill("ticket-991-consent");
  await dialog.getByRole("button", { name: "Stage break-glass transfer" }).click();

  await expect(page.getByTestId("admin-break-glass-status")).toContainText(BG_ID);
  await expect(page.getByTestId("admin-break-glass-history")).toContainText("cooldown_pending");
  await expect(page.getByTestId("admin-break-glass-history")).toContainText("ticket-991-consent");
});

test("S5-01 & S5-04: Break-glass veto refreshes outer bootstrap to clear shell banner, and Refresh team syncs member inputs", async ({
  page,
}) => {
  let vetoed = false;
  let serverEditorName = "Sam Editor";
  await mountHostedShell(page, () =>
    makeBootstrap({
      memberId: PRIMARY_ID,
      displayName: "Primary Owner",
      role: "primary",
      capabilities: PRIMARY_CAPS,
      pendingPrimaryTransfer: null,
      pendingBreakGlass: vetoed
        ? null
        : {
            breakGlassId: BG_ID,
            targetKind: "promote_admin",
            cooldownEndsAt: "2027-01-05T12:00:00Z",
          },
    }),
  );

  await page.route("**/api/hosted/team", (route) =>
    route.fulfill({
      json: {
        seats: {
          activeCount: 2,
          pendingInviteCount: 0,
          totalCount: 2,
          maxMembers: 5,
          overSeatLimit: false,
        },
        currentMember: { memberId: PRIMARY_ID, role: "primary" },
        members: [
          {
            memberId: PRIMARY_ID,
            displayName: "Primary Owner",
            role: "primary",
            isCurrentUser: true,
            canEditDisplayName: true,
            email: "primary@example.com",
            joinedAt: "2026-12-01T10:00:00Z",
            lastActiveAt: "2026-12-29T11:55:00Z",
          },
          {
            memberId: EDITOR_ID,
            displayName: serverEditorName,
            role: "editor",
            isCurrentUser: false,
            canEditDisplayName: true,
            email: "sam@example.com",
            joinedAt: "2026-12-10T10:00:00Z",
            lastActiveAt: "2026-12-29T11:00:00Z",
            canChangeRole: true,
            canRemove: true,
            canSignOutDevices: true,
          },
        ],
        pendingInvites: [],
        pendingPrimaryTransfer: null,
        pendingBreakGlass: vetoed
          ? null
          : {
              breakGlassId: BG_ID,
              targetKind: "promote_admin",
              cooldownEndsAt: "2027-01-05T12:00:00Z",
            },
      },
    }),
  );

  await page.route(`**/api/hosted/team/break-glass/${BG_ID}/begin-veto`, (route) =>
    route.fulfill({
      json: {
        challengeId: "00000000-0000-4000-8000-000000000599",
        expiresAt: "2026-12-29T12:05:00Z",
        stepUpUrl: "/auth/start?recent_challenge=00000000-0000-4000-8000-000000000599",
      },
    }),
  );
  await page.route(`**/api/hosted/team/break-glass/${BG_ID}/veto`, (route) => {
    vetoed = true;
    return route.fulfill({ json: { breakGlassId: BG_ID, state: "vetoed" } });
  });

  await page.addInitScript(() => {
    window.open = () => ({ opener: null, location: { replace: () => {} } }) as unknown as Window;
  });

  await page.goto("/settings/team");
  await expect(page.getByTestId("break-glass-veto-banner")).toBeVisible();

  // S5-04: Edit name locally without saving, server changes name, click Refresh team -> synced.
  const memberRow = page.getByTestId(`team-member-${EDITOR_ID}`);
  await memberRow.locator("summary").click();
  const nameInput = memberRow.getByLabel("Display name");
  await nameInput.fill("Unsaved Local Name");
  serverEditorName = "Server Updated Sam";
  await page.getByRole("button", { name: "Refresh team" }).click();
  await expect(nameInput).toHaveValue("Server Updated Sam");

  // S5-01: Complete break-glass veto -> top-of-shell banner clears without reload.
  await page.getByRole("button", { name: "Cancel transfer (I still have access)" }).click();
  await page.getByLabel("Fresh Google verification grant").fill("step-up-grant-value-123456");
  await page.getByRole("button", { name: "Confirm cancellation (veto transfer)" }).click();
  await expect(page.getByTestId("team-action-status")).toContainText("vetoed");
  await expect(page.getByTestId("break-glass-veto-banner")).toHaveCount(0);
});

test("S5-02: Admin Portal cancels pending_claim break-glass and offers #renew-mfa on 403", async ({
  page,
}) => {
  await page.route("**/api/admin/session", (route) =>
    route.fulfill({
      json: { expiresAt: Date.now() + 3_600_000, csrfToken: "refreshed-csrf-token" },
    }),
  );
  await page.route("**/api/admin/bootstrap", (route) =>
    route.fulfill({
      json: {
        principalId: "admin-a",
        provisioning: {
          environment: "local_docker",
          workspaceScheme: "http",
          workspaceHostSuffix: ".localhost:8443",
          blockers: [],
        },
        deploymentId: "00000000-0000-4000-8000-000000000700",
        publicBaseDomain: "epmdemo.xyz",
        loginOrigin: "http://login.localhost:8443",
        registryGeneration: 1,
        freePolicy: null,
        qualifiedOperatorReleases: [],
        admissionCommitment: null,
        capacity: { available: true },
      },
    }),
  );
  await page.route("**/api/admin/storage-budget", (route) =>
    route.fulfill({ json: { available: false, activeAlerts: [] } }),
  );
  const operatorSummary = {
    operator_id: OPERATOR_ID,
    workspace_id: WORKSPACE_ID,
    display_name: "Cedar Crest",
    slug: "cedar-crest",
    setup_state: "pending_claim",
    desired_enabled: false,
    effective_plan_code: "pilot",
    effective_lifecycle: "active",
    effective_max_units: 25,
    units: { state: "known", active_units: 3, measured_at: 1700000000000, expires_in_ms: null },
    access: { state: "ready", data: { effective_enabled: false } },
    usage: { state: "unavailable", data: null },
    protection: { state: "unavailable", data: null },
    release_id: "00000000-0000-4000-8000-000000000703",
    actions: [],
  };
  await page.route("**/api/admin/operators?*", (route) =>
    route.fulfill({
      json: {
        unit_totals: null,
        directory: {
          state: "ready",
          data: { items: [operatorSummary], matching_total: 1, freshness: { state: "known" } },
        },
        nextCursor: null,
        actions: [],
      },
    }),
  );
  await page.route(`**/api/admin/operators/${OPERATOR_ID}`, (route) =>
    route.fulfill({
      json: {
        operator: operatorSummary,
        readiness: { state: "ready", data: { state: "ready", checks: [] } },
        actions: [],
      },
    }),
  );

  let cancelled = false;
  let cancelAttempts = 0;
  await page.route(`**/api/admin/operators/${OPERATOR_ID}/team`, (route) =>
    route.fulfill({
      json: {
        operatorId: OPERATOR_ID,
        workspaceId: WORKSPACE_ID,
        primary: {
          displayName: "Primary Owner",
          email: "primary@example.com",
          emailKey: "google:primary@example.com",
          subjectPresent: false,
          setupState: "pending_claim",
          accessEpoch: 3,
        },
        seats: { activeCount: 1, pendingInviteCount: 0, maxMembers: 5 },
        routingRoster: [],
        breakGlassTransfers: [
          {
            breakGlassId: BG_ID,
            operatorId: OPERATOR_ID,
            operationId: "00000000-0000-4000-8000-000000000899",
            targetKind: "rebind_email",
            targetMemberId: null,
            targetEmailKey: "google:replacement@example.com",
            reasonRef: "ticket-123",
            emergencyOverride: false,
            initiatedByAdminId: "admin-a",
            cooldownEndsAt: Date.now() - 1000,
            state: cancelled ? "cancelled" : "pending_claim",
            createdAt: Date.now() - 86_400_000,
            resolvedAt: cancelled ? Date.now() : null,
            revision: cancelled ? 3 : 2,
          },
        ],
      },
    }),
  );
  await page.route(`**/api/admin/operators/${OPERATOR_ID}/break-glass/${BG_ID}/cancel`, (route) => {
    cancelAttempts += 1;
    if (cancelAttempts === 1) {
      return route.fulfill({
        status: 403,
        json: { code: "recent_mfa_required", message: "Recent MFA verification is required." },
      });
    }
    cancelled = true;
    return route.fulfill({ json: { breakGlassId: BG_ID, state: "cancelled" } });
  });

  await page.goto("/admin/index.html");
  await page.getByRole("button", { name: "Inspect" }).click();

  // pending_claim exposes Cancel transfer (and not Execute transfer)
  await expect(page.getByRole("button", { name: "Execute transfer" })).toHaveCount(0);
  await page.getByRole("button", { name: "Cancel transfer" }).click();

  // 403 prompts MFA renewal + session refresh
  await expect(page.getByTestId("admin-break-glass-renew")).toBeVisible();
  await expect(page.getByRole("link", { name: /Sign in again with MFA/i })).toHaveAttribute(
    "href",
    /#renew-mfa$/,
  );
  await page.getByRole("button", { name: "Refresh Admin session" }).click();
  await expect(page.getByTestId("admin-break-glass-renew")).toHaveCount(0);

  // Retry succeeds and cancels pending_claim
  await page.getByRole("button", { name: "Cancel transfer" }).click();
  await expect(page.getByTestId("admin-break-glass-status")).toContainText("cancelled");
});

test("S5-03: Reader omits write/upload controls on Property, Coverage resume; Editor omits Provider Category edits", async ({
  page,
}) => {
  let activeRole: "reader" | "editor" = "reader";
  await mountHostedShell(page, () =>
    makeBootstrap(
      activeRole === "reader"
        ? {
            memberId: READER_ID,
            displayName: "Pat Reader",
            role: "reader",
            capabilities: READER_CAPS,
            pendingPrimaryTransfer: null,
            pendingBreakGlass: null,
          }
        : {
            memberId: EDITOR_ID,
            displayName: "Sam Editor",
            role: "editor",
            capabilities: EDITOR_CAPS,
            pendingPrimaryTransfer: null,
            pendingBreakGlass: null,
          },
    ),
  );

  await page.route(`**/api/properties/${PROPERTY_ID}`, (route) =>
    route.fulfill({
      json: {
        id: PROPERTY_ID,
        displayName: "Maple Suites",
        propertyType: "commercial",
        status: "active",
        inventoryLayout: "office_suites",
        timeZone: "America/Los_Angeles",
        revision: 2,
        addressLine1: "100 Maple St",
        city: "Portland",
        region: "OR",
        postalCode: "97201",
        countryCode: "US",
        ownerships: [],
        spaces: [
          {
            id: "00000000-0000-4000-8000-000000000560",
            displayName: "Suite 101",
            spaceKind: "suite",
            status: "active",
            revision: 1,
            attentionReasons: [],
            currentOccupancy: {
              id: "00000000-0000-4000-8000-000000000561",
              occupancyStatus: "unknown",
              sourceKind: "manual",
              startsOn: "2026-12-01",
            },
            availability: {
              effectiveStatus: "unknown",
              sourceKind: "manual",
              availableOn: null,
            },
            occupancyHistory: [],
            scheduledOccupancyTimeline: [],
          },
        ],
        statusSummary: {
          activeSpaceCount: 1,
          occupiedCount: 0,
          vacantCount: 0,
          unknownOccupancyCount: 1,
          availableNowCount: 0,
          availableLaterCount: 0,
          needsAttentionCount: 1,
          archivedSpaceCount: 0,
        },
      },
    }),
  );

  await page.route("**/api/operator/properties/*/overview*", (route) =>
    route.fulfill({
      json: {
        asOf: "2026-12-29T12:00:00Z",
        subject: {
          kind: "property",
          id: PROPERTY_ID,
          displayName: "Maple Suites",
          status: "active",
          revision: 2,
          inventoryLayout: "office_suites",
        },
        sections: {
          leases: { kind: "leases", availability: "available", items: [] },
        },
      },
    }),
  );

  await page.route("**/api/provider-categories*", (route) =>
    route.fulfill({
      json: [
        {
          id: "00000000-0000-4000-8000-000000000570",
          displayName: "Plumbing",
          description: "Pipe and water repairs",
          archivedAt: null,
          revision: 1,
        },
      ],
    }),
  );

  await page.route("**/api/expenses/00000000-0000-4000-8000-000000000585", (route) =>
    route.fulfill({
      json: {
        id: "00000000-0000-4000-8000-000000000585",
        propertyId: PROPERTY_ID,
        payeeName: "Acme Plumbing",
        description: "Pipe fix",
        paidOn: "2026-12-15",
        amount: "125.00",
        netAmount: "125.00",
        activeRefundedAmount: "0.00",
        paymentMethod: "check",
        voidedAt: null,
        createdAt: "2026-12-15T12:00:00Z",
        updatedAt: "2026-12-15T12:00:00Z",
        revision: 1,
        category: { id: "00000000-0000-4000-8000-000000000570", displayName: "Plumbing" },
        refunds: [],
        files: [],
      },
    }),
  );

  // Reader on Property units sees Suite 101 with zero edit/classify/availability buttons
  await page.goto(`/properties/${PROPERTY_ID}/units`);
  await expect(page.getByText("Suite 101")).toBeVisible();
  await expect(page.getByRole("button", { name: "Edit suite" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Set occupancy" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Set availability" })).toHaveCount(0);

  // Reader on Money expense detail sees zero Add task / Attach supporting evidence links
  await page.goto("/money?record=expense&id=00000000-0000-4000-8000-000000000585");
  await expect(page.getByText("Acme Plumbing")).toBeVisible();
  await expect(page.getByRole("link", { name: "Add task" })).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Attach supporting evidence to this record" }),
  ).toHaveCount(0);

  // Reader on /coverage/reviews/:id sees read-only access notice
  await page.goto("/coverage/reviews/00000000-0000-4000-8000-000000000580");
  await expect(page.getByTestId("read-only-access-notice")).toBeVisible();

  // Editor on /settings/provider-categories sees Plumbing without Edit/Archive/Add category controls
  activeRole = "editor";
  await page.goto("/settings/provider-categories");
  await expect(page.getByRole("heading", { name: "Plumbing" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Add category" })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Edit category/i })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Archive category/i })).toHaveCount(0);
});
