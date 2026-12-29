import { expect, test, type APIRequestContext, type Page, type TestInfo } from "@playwright/test";
import type { components } from "@epm/contracts/generated";
import axe from "axe-core";
import { zonedWallTime } from "../src/shared/zoned-date-time";

type Schemas = components["schemas"];
test("Task summary reminders use browser time and expanded follow-ups use their saved zone", async ({
  page,
  request,
}) => {
  const original = await task(request);
  const instant = "2026-10-21T14:30:00Z";
  await page.route("**/api/tasks/due-reminders", (route) =>
    route.fulfill({
      json: {
        asOf: instant,
        matchingTotal: 1,
        nextCursor: null,
        items: [
          {
            id: "00000000-0000-4000-8000-000000000099",
            taskId: original.id,
            taskTitle: original.title,
            remindAtUtc: instant,
            reminderTimeZone: null,
            status: "pending",
          },
        ],
      },
    }),
  );
  await page.goto("/tasks");
  const reminder = page.getByRole("region", { name: "Due reminders", exact: true });
  const local = await page.evaluate((at) => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
    return `${formatter.format(new Date(at))} · ${formatter.resolvedOptions().timeZone}`;
  }, instant);
  await expect(reminder.locator("time")).toHaveText(local);
  await expect(reminder.locator("time")).toHaveAttribute("datetime", instant);
  await expect(reminder).not.toContainText(instant);
  await expect(reminder.getByRole("link")).toHaveAttribute("href", /#task-reminder-/);
  await page.route("**/api/tasks/follow-ups?*", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            ...original,
            followUpAt: instant,
            followUpTimezone: "America/New_York",
            dueAtUtc: instant,
            dueTimezone: "America/New_York",
            followUpState: "due",
            taskDeadlineState: "overdue",
            waitingForLabel: "Contractor reply",
          },
        ],
        asOf: instant,
        matchingTotal: 1,
        nextCursor: null,
      },
    }),
  );
  await page.goto("/tasks?followUps=true");
  const directory = page.getByRole("region", { name: "Work directory", exact: true });
  await directory.getByRole("button", { name: new RegExp(original.title) }).click();
  const sourceTime = await page.evaluate((at) => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "America/New_York",
    });
    return `${formatter.format(new Date(at))} · America/New_York`;
  }, instant);
  await expect(directory.getByText(/^Follow-up:/)).toContainText(sourceTime);
  await expect(directory.getByText(/^Task deadline:/)).toContainText(sourceTime);
  await expect(directory).not.toContainText(instant);
  const overdue = page.waitForRequest(
    (r) =>
      r.url().includes("/api/tasks/follow-ups?") &&
      new URL(r.url()).searchParams.get("state") === "overdue",
  );
  await directory.getByLabel("Follow-up state").selectOption("overdue");
  await overdue;
  expect(new URL(page.url()).searchParams.get("followUps")).toBe("true");
});
test("Task summary panels distinguish undated and all-day deadlines without boolean fact dumps", async ({
  page,
  request,
}, testInfo) => {
  for (const allDay of [false, true]) {
    const created = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
      title: allDay ? "All-day property review" : "Undated property review",
      priority: "normal",
      isAllDay: allDay,
      ...(allDay ? { dueAtUtc: "2026-10-22T07:00:00Z", dueTimezone: "America/Los_Angeles" } : {}),
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
    await page.goto(`/tasks?record=task&id=${created.id}`);
    const panel = page.getByRole("region", { name: "Task details", exact: true });
    await expect(
      page
        .getByRole("region", { name: "Work record", exact: true })
        .locator(".issue-detail-heading .record-pill"),
    ).toHaveText(["Open", "Normal"]);
    await expect(panel.locator("dt")).toHaveCount(0);
    await expect(panel.getByText("Yes", { exact: true })).toHaveCount(0);
    if (allDay) {
      await expect(panel).toContainText("All-day");
      const expected = await page.evaluate(() =>
        new Intl.DateTimeFormat(undefined, {
          dateStyle: "long",
          timeZone: "America/Los_Angeles",
        }).format(new Date("2026-10-22T07:00:00Z")),
      );
      await expect(panel.locator(".task-deadline strong")).toHaveText(expected);
    } else {
      await expect(panel.locator(".task-deadline strong")).toHaveText("No due date");
      await expect(panel).not.toContainText("All-day");
    }
    for (const theme of ["light", "dark"])
      for (const width of [1280, 390]) {
        await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
        await page.setViewportSize({ width, height: 900 });
        expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
          true,
        );
        await page.screenshot({
          path: testInfo.outputPath(`task-summary-${allDay}-${theme}-${width}.png`),
          fullPage: true,
        });
      }
  }
});
const workCardTimestamp = "2026-10-21T14:30:00Z";
const workCardCases = [
  {
    directory: "Task",
    path: "/tasks",
    api: "/api/tasks",
    item: {
      title: "Arrange boiler service",
      status: "in_progress",
      priority: "high",
      dueAtUtc: workCardTimestamp,
      relatedLabel: "Alder House",
    },
    title: "Arrange boiler service",
    labels: ["In progress", "High", "Alder House"],
  },
  {
    directory: "Conversation",
    path: "/conversations",
    api: "/api/communications",
    item: {
      subject: "Service appointment confirmed",
      status: "recorded",
      channel: "in_person",
      direction: "inbound",
      occurredAtUtc: workCardTimestamp,
      occurredTimezone: "UTC",
      participants: [],
      followUpCount: 0,
    },
    title: "Service appointment confirmed",
    labels: ["Recorded", "In person", "Inbound"],
  },
  {
    directory: "Owner concern",
    path: "/maintenance?tab=concerns",
    api: "/api/owner-concerns",
    item: {
      summary: "Owner requests an update",
      status: "in_progress",
      priority: "normal",
      concernType: "general_rental",
      propertyDisplayNameSnapshot: "Alder House",
      ownerDisplayNameSnapshot: "Alex Owner",
      raisedAtUtc: workCardTimestamp,
    },
    title: "Owner requests an update",
    labels: ["In progress", "General rental", "Alder House", "Alex Owner"],
  },
];
for (const entry of workCardCases) {
  test(`${entry.directory} directory shows readable responsive cards`, async ({ page }) => {
    await page.route(`**${entry.api}?*`, (route) =>
      route.fulfill({
        json: {
          items: [{ id: "00000000-0000-4000-8000-000000000099", ...entry.item }],
          nextCursor: null,
        },
      }),
    );
    await page.goto(entry.path);
    const title = page.getByRole("link", { name: entry.title, exact: true });
    const card =
      entry.directory === "Conversation"
        ? title
        : page.locator(".work-directory-card").filter({ has: title });
    await expect(card).toBeVisible();
    for (const text of entry.labels) await expect(card).toContainText(text);
    await expect(card).not.toContainText(workCardTimestamp);
    await expect(card).not.toContainText("in_progress");
    for (const theme of ["light", "dark"]) {
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
      await page.setViewportSize({ width: 390, height: 900 });
      const overflow = await page.evaluate(() =>
        document.documentElement.scrollWidth > innerWidth
          ? Array.from(document.querySelectorAll<HTMLElement>("main *"))
              .filter((item) => item.getBoundingClientRect().right > innerWidth + 1)
              .map((item) => item.className || item.tagName)
              .slice(0, 15)
          : [],
      );
      expect(overflow, `Directory layout at ${entry.path} (${theme})`).toEqual([]);
    }
    if (entry.path === "/tasks") {
      await card.getByRole("button", { name: "Complete", exact: true }).click();
      await expect(page).toHaveURL(/workflow=task.complete/);
    }
  });
}
async function checkCreateLayout(page: Page, info: TestInfo, name: string) {
  const form = page.locator(".maintenance-create-command");
  await expect(
    form.getByRole(name === "concern-create" ? "group" : "heading", {
      name: "Property and people",
      exact: true,
    }),
  ).toBeVisible();
  await expect(form.getByText("Not recorded", { exact: true })).toHaveCount(0);
  await expect(form.getByText("Displayed source revision:", { exact: false })).not.toBeVisible();
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await form.screenshot({ path: info.outputPath(`${name}-${theme}-${width}.png`) });
    }
  }
  await page.evaluate(axe.source);
  expect(
    await page.evaluate(async () =>
      (
        await window.axe.run(".maintenance-create-command", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
        })
      ).violations.map((item) => item.id),
    ),
  ).toEqual([]);
}
test.use({ extraHTTPHeaders: { Origin: "http://127.0.0.1:18744" } });
async function post<T>(request: APIRequestContext, path: string, data: unknown): Promise<T> {
  const response = await request.post(path, { data });
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function get<T>(request: APIRequestContext, path: string): Promise<T> {
  const response = await request.get(path);
  expect(response.ok(), await response.text()).toBe(true);
  return (await response.json()) as T;
}
async function home(request: APIRequestContext) {
  return post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Slice53 home ${crypto.randomUUID()}`,
    addressLine1: "10 Maple Street",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    propertyType: "single_family_home",
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerships: [
      {
        ownerKind: "client_owner",
        inlineParty: {
          partyKind: "individual",
          displayName: `Slice53 owner ${crypto.randomUUID()}`,
        },
      },
    ],
  });
}
async function issue(request: APIRequestContext) {
  const property = await home(request);
  const value = await post<Schemas["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
    propertyId: property.id,
    summary: `Leak ${crypto.randomUUID()}`,
    description: "Water under sink",
    category: "plumbing",
    priority: "urgent",
    reportedAtUtc: new Date(Date.now() - 60000).toISOString(),
    reporter: { role: "manager", subjectKind: "local_operator" },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  return { property, issue: value };
}
async function task(request: APIRequestContext) {
  return post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
    title: `Follow up ${crypto.randomUUID()}`,
    priority: "urgent",
    dueAtUtc: new Date(Date.now() + 86400000).toISOString(),
    dueTimezone: "America/Los_Angeles",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
}
async function save(page: Page, title: string) {
  await test.step(title, async () => {
    await page
      .getByRole("group", { name: "Form actions", exact: true })
      .locator('button[type="submit"]')
      .click();
  });
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  if (await page.locator(".saved-item").count()) return;
  await expect(
    page.getByText("This is the original committed response.", { exact: true }),
  ).toBeVisible();
}
async function openAction(page: Page, key: string, id: string, child?: string) {
  const family = key.startsWith("task.")
    ? "tasks"
    : key.startsWith("communication.")
      ? "conversations"
      : "maintenance";
  await page.goto(`/${family}?workflow=${key}&target=${id}${child ? `&child=${child}` : ""}`);
  if (key === "task.start") {
    await expect(page.getByRole("button", { name: "Start task", exact: true })).toBeEnabled();
    return;
  }
  await expect(page.getByRole("group", { name: "Requested change", exact: true })).toBeVisible();
}

test("maintenance directory organizes issues, named property choices and secondary filters", async ({
  page,
  request,
}, testInfo) => {
  const f = await issue(request);
  const reads: string[] = [];
  const detailReads: string[] = [];
  page.on("request", (entry) => {
    const url = new URL(entry.url());
    if (url.pathname === "/api/maintenance-issues") reads.push(entry.url());
    else if (url.pathname.startsWith("/api/maintenance-issues/")) detailReads.push(entry.url());
  });
  await page.goto(`/maintenance?propertyId=${f.property.id}`);
  const workspace = page.getByRole("region", { name: "Work workspace", exact: true });
  await expect(workspace.getByRole("heading", { name: "Maintenance", exact: true })).toBeVisible();
  await expect(
    workspace.getByRole("button", { name: "Report maintenance issue", exact: true }),
  ).toBeVisible();
  await expect(workspace.getByRole("navigation", { name: "Work views" })).toHaveCount(0);
  await expect(workspace.getByText(/Recording a conversation|retained attribution/)).toHaveCount(0);
  const card = workspace.locator(".maintenance-issue-card");
  await expect(card).not.toContainText("View issue");
  await expect(card).toContainText(f.issue.summary);
  await expect(card).toContainText(f.property.displayName);
  await expect(card).toContainText("Urgent priority");
  await expect(workspace.getByLabel("Property ID", { exact: true })).toHaveCount(0);
  await expect(
    workspace.getByRole("combobox", { name: "Reporter role", exact: true }),
  ).toBeHidden();
  expect(reads).toHaveLength(1);
  expect(detailReads).toHaveLength(0);
  expect(new URL(reads[0]).searchParams.get("pageSize")).toBe("25");
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await workspace.screenshot({
        path: testInfo.outputPath(`maintenance-${theme}-${width}.png`),
      });
    }
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(".maintenance-directory", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa"] },
        })
      ).violations.map((item) => item.id),
    );
    expect(violations).toEqual([]);
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.locator(".shell--desktop")).toBeVisible();
  const statuses = workspace.getByRole("group", { name: "Issue status", exact: true });
  for (const label of ["Open", "In progress", "Cancelled"]) {
    const box = statuses.getByRole("checkbox", { name: label, exact: true });
    await box.click();
    await expect(box).not.toBeChecked();
  }
  await expect(
    workspace.getByText("No maintenance issues match these filters.", { exact: true }),
  ).toBeVisible();
  await workspace.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(page).toHaveURL(/\/maintenance$/);
  await expect(workspace.getByRole("combobox", { name: "Property", exact: true })).toHaveValue("");
  await expect(statuses.getByRole("checkbox", { name: "Open", exact: true })).toBeChecked();
  await workspace
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption(f.property.id);
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
  await expect(card).toHaveCount(1);
  await card.press("Enter");
  await expect(page).toHaveURL(new RegExp(`record=issue&id=${f.issue.id}`));
});

test("maintenance directory can retry a failed read without losing its property filter", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  let attempts = 0;
  await page.route("**/api/maintenance-issues?*", async (route) => {
    attempts += 1;
    if (attempts === 1)
      await route.fulfill({ status: 503, json: { detail: "Temporarily unavailable" } });
    else await route.continue();
  });
  await page.goto(`/maintenance?propertyId=${f.property.id}`);
  const directory = page.getByRole("region", { name: "Work directory", exact: true });
  await expect(directory.getByRole("alert")).toContainText("Records unavailable");
  await expect(
    directory.getByText("No maintenance issues match these filters.", { exact: true }),
  ).toHaveCount(0);
  await directory.getByRole("button", { name: "Retry loading issues", exact: true }).click();
  await expect(directory.locator(".maintenance-issue-card")).toContainText(f.issue.summary);
  expect(attempts).toBe(2);
  await expect(page).toHaveURL(new RegExp(`propertyId=${f.property.id}`));
});

test("issue detail has a top link back to Maintenance", async ({ page, request }) => {
  const f = await issue(request);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const detail = page.getByRole("region", { name: "Work record", exact: true });
  const back = detail.getByRole("link", { name: "← Back to Maintenance", exact: true });
  await expect(back).toHaveAttribute("href", "/maintenance");
  const heading = detail.getByRole("heading", { level: 2 });
  await expect(heading).toBeVisible();
  expect((await back.boundingBox())!.y).toBeLessThan((await heading.boundingBox())!.y);
  await back.click();
  await expect(page).toHaveURL(/\/maintenance$/);
});

test("issue details prioritize description, named property and grouped actions", async ({
  page,
  request,
}, testInfo) => {
  const f = await issue(request);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const detail = page.getByRole("region", { name: "Work record", exact: true });
  await expect(
    detail.getByRole("link", { name: f.property.displayName, exact: true }),
  ).toBeVisible();
  await expect(detail.locator(".issue-detail-description")).toHaveText("Water under sink");
  await expect(detail.locator(".issue-detail-facts")).toContainText("You · Manager");
  await expect(detail.locator(".issue-detail-facts")).not.toContainText("Revision");
  await expect(detail.getByRole("button", { name: "Start work", exact: true })).toBeVisible();
  await expect(detail.getByText("Not recorded", { exact: true })).toHaveCount(0);
  await expect(
    detail
      .getByRole("region", { name: "Appointments", exact: true })
      .getByText("None recorded.", { exact: true }),
  ).toBeVisible();
  await expect(
    detail
      .getByRole("region", { name: "Appointments", exact: true })
      .getByRole("button", { name: /^None recorded/ }),
  ).toHaveCount(0);
  await expect(detail.getByText(f.issue.id, { exact: true })).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await page.screenshot({
        path: testInfo.outputPath(`issue-${theme}-${width}.png`),
        fullPage: true,
      });
      await page.evaluate(axe.source);
      const violations = await page.evaluate(
        async () =>
          (
            await window.axe.run(".issue-detail", {
              runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
            })
          ).violations,
      );
      expect(violations).toEqual([]);
    }
  }
  await expect(
    detail.getByRole("link", { name: "Schedule appointment", exact: true }),
  ).toBeVisible();
  await expect(detail.getByText("Correct issue reporter", { exact: true })).toHaveCount(0);
  await detail
    .getByRole("navigation", { name: "Issue actions", exact: true })
    .getByRole("button", { name: "Edit issue", exact: true })
    .click();
  await expect(page).toHaveURL(/workflow=maintenance.issue.patch/);
});

test("issue appointments and provider quotes are readable, comparable and retain lifecycle actions", async ({
  page,
  request,
}, testInfo) => {
  const f = await issue(request);
  let revision = f.issue.revision;
  const start = new Date(Date.now() + 86400000).toISOString();
  const end = new Date(Date.now() + 90000000).toISOString();
  for (const purpose of ["Inspect the leaking sink", "Cancelled visit"]) {
    const appointment = await post<Schemas["AppointmentCommandResponse"]>(
      request,
      `/api/maintenance-issues/${f.issue.id}/appointments`,
      {
        startsAtUtc: start,
        endsAtUtc: end,
        purpose,
        instructions: "Use the side entrance",
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
      },
    );
    revision = appointment.revision;
    if (purpose === "Cancelled visit") {
      const cancelled = await post<Schemas["AppointmentCommandResponse"]>(
        request,
        `/api/maintenance-appointments/${appointment.id}/cancel`,
        {
          reason: "Provider unavailable",
          expectedRevision: revision,
          idempotencyKey: crypto.randomUUID(),
          confirmed: true,
        },
      );
      revision = cancelled.revision;
    }
  }
  for (const [index, name] of ["Coast Plumbing", "Valley Repairs"].entries()) {
    const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
      party: { partyKind: "organization", displayName: `${name} ${crypto.randomUUID()}` },
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
    const quote = await post<Schemas["QuoteCommandResponse"]>(
      request,
      `/api/maintenance-issues/${f.issue.id}/quotes`,
      {
        providerPartyId: provider.party.id,
        label: `${name} offer`,
        scopeSummary: index ? "Replace pipe and fittings" : "Repair the leaking joint",
        amount: index ? "245.50" : "125.00",
        receivedOn: f.property.effectiveLocalDate,
        termsNotes: "Parts and labor included",
        earliestWorkStartOn: f.property.effectiveLocalDate,
        estimatedWorkFinishOn: f.property.effectiveLocalDate,
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
      },
    );
    revision = quote.revision;
    if (index) {
      const withdrawn = await post<Schemas["QuoteCommandResponse"]>(
        request,
        `/api/maintenance-quotes/${quote.id}/withdraw`,
        {
          reason: "Revised offer expected",
          expectedRevision: revision,
          idempotencyKey: crypto.randomUUID(),
          confirmed: true,
        },
      );
      revision = withdrawn.revision;
    }
  }
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const appointments = page.getByRole("region", { name: "Appointments", exact: true });
  await expect(
    appointments.getByRole("heading", { name: "Inspect the leaking sink", exact: true }),
  ).toBeVisible();
  await expect(
    appointments.getByRole("heading", { name: "Cancelled visit", exact: true }),
  ).toBeVisible();
  await expect(appointments).toContainText("Use the side entrance");
  await expect(appointments.getByRole("link", { name: "Reschedule", exact: true })).toHaveCount(1);
  await expect(appointments.getByRole("link", { name: "Complete", exact: true })).toHaveCount(1);
  const comparison = page.getByRole("region", { name: "Quote comparison", exact: true });
  const table = comparison.getByRole("table");
  await expect(table.getByRole("row")).toHaveCount(3);
  await expect(table).toContainText("USD 125.00");
  await expect(table).toContainText("USD 245.50");
  await expect(table.getByRole("columnheader", { name: "Quoted total" })).toBeVisible();
  const withdrawn = table.getByRole("row").filter({ hasText: "Valley Repairs offer" });
  await expect(withdrawn).toContainText("Withdrawn");
  await expect(withdrawn.getByRole("link", { name: /Review assignment/ })).toHaveCount(0);
  await expect(withdrawn.getByRole("link", { name: "Replace withdrawn quote" })).toBeVisible();
  await withdrawn.getByText("Documents and history (0)", { exact: true }).click();
  await expect(withdrawn).toContainText("Revised offer expected");
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await expect
        .poll(() => page.evaluate(() => document.documentElement.scrollWidth <= innerWidth))
        .toBe(true);
      await page.screenshot({
        path: testInfo.outputPath(`maintenance-planning-${theme}-${width}.png`),
        fullPage: true,
      });
      await page.evaluate(axe.source);
      expect(
        await page.evaluate(
          async () =>
            (
              await window.axe.run(".issue-detail", {
                runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
              })
            ).violations,
        ),
      ).toEqual([]);
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await appointments.getByRole("link", { name: "Reschedule", exact: true }).click();
  await expect(page).toHaveURL(/workflow=maintenance.appointment.update/);
});

test("issue facts and actions stay available when the property name cannot load", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await page.route(`**/api/properties/${f.property.id}`, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: "Temporarily unavailable" }),
    }),
  );
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const detail = page.getByRole("region", { name: "Work record", exact: true });
  await expect(detail.getByText("Property name unavailable", { exact: false })).toBeVisible();
  await expect(detail.locator(".issue-detail-description")).toHaveText("Water under sink");
  await expect(detail.getByRole("button", { name: "Edit issue", exact: true })).toBeVisible();
});

test("issue editing groups only editable details and preserves its property and lifecycle", async ({
  page,
  request,
}, testInfo) => {
  const f = await issue(request);
  await page.goto(`/maintenance?workflow=maintenance.issue.patch&target=${f.issue.id}`);
  const form = page.getByRole("region", { name: "Edit maintenance issue", exact: true });
  for (const name of ["Issue details", "Category and priority"])
    await expect(form.getByRole("region", { name, exact: true })).toBeVisible();
  await expect(form.getByText("Form status and recovery details", { exact: true })).toHaveCount(0);
  await expect(form.getByText(/^Clear or keep /)).toHaveCount(0);
  await expect(form.getByRole("button", { name: /unchanged \/ omit/ })).toHaveCount(0);
  await expect(form.getByText("Displayed source revision:", { exact: false })).not.toBeVisible();
  await expect(page.getByText("Choices are bounded", { exact: false })).toHaveCount(0);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await form.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
        true,
      );
      await form.screenshot({ path: testInfo.outputPath(`issue-edit-${theme}-${width}.png`) });
    }
  }
  await form
    .getByRole("textbox", { name: "Description", exact: true })
    .fill("Updated issue description");
  await form.getByRole("combobox", { name: "Category", exact: true }).selectOption("other");
  const categoryDetail = form.getByRole("textbox", { name: "Category detail", exact: true });
  await expect(categoryDetail).toBeEnabled();
  await categoryDetail.fill("Fixture review");
  await save(page, "Edit maintenance issue");
  const updated = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(updated.description).toBe("Updated issue description");
  expect(updated.propertyId).toBe(f.property.id);
  expect(updated.status).toBe(f.issue.status);
  expect(updated.categoryDetail).toBe("Fixture review");
  await page.goto(`/maintenance?workflow=maintenance.issue.patch&target=${f.issue.id}`);
  await form.getByRole("combobox", { name: "Category", exact: true }).selectOption("plumbing");
  await expect(categoryDetail).toHaveCount(0);
  await save(page, "Edit maintenance issue");
  const recategorized = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(recategorized.categoryDetail).toBeNull();
  expect(recategorized.description).toBe(updated.description);
});

test("Edit issue saves reporter and details atomically and recovers its original result", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("button", { name: "Edit issue", exact: true }).click();
  const editor = page.getByRole("region", { name: "Edit maintenance issue", exact: true });
  const reporter = editor.getByRole("region", { name: "Reporter", exact: true });
  await reporter
    .getByRole("combobox", { name: "Reported by (required)", exact: true })
    .selectOption({ label: "You (Staff)" });
  const submit = editor.getByRole("button", { name: "Save issue changes", exact: true });
  await expect(submit).toBeDisabled();
  await editor
    .getByRole("textbox", { name: "Reporter correction reason", exact: true })
    .fill("Staff received the original report");
  await editor
    .getByRole("textbox", { name: "Description", exact: true })
    .fill("Updated repair details and attribution");
  let writes = 0;
  await page.route(`**/api/maintenance-issues/${f.issue.id}`, async (route) => {
    if (route.request().method() !== "PATCH") return route.continue();
    writes++;
    await route.fetch();
    await route.abort("failed");
  });
  await submit.click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator(".saved-item")).toBeVisible();
  expect(writes).toBe(1);
  const result = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(result.revision).toBe(f.issue.revision + 1);
  expect(result.reporter.role).toBe("staff");
  expect(result.description).toBe("Updated repair details and attribution");
});

test("issue command pages use grouped responsive forms and contextual return links", async ({
  page,
  request,
}, testInfo) => {
  const f = await issue(request);
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: { partyKind: "organization", displayName: `Layout provider ${crypto.randomUUID()}` },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const quote = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider.party.id,
      label: "Repair offer",
      scopeSummary: "Repair leak",
      amount: "100.00",
      receivedOn: f.property.effectiveLocalDate,
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const keys = [
    "issue.start",
    "issue.resolve",
    "issue.cancel",
    "appointment.create",
    "quote.create",
    "assignment.create",
    "cost.create",
    "expense.link",
    "follow_up.create",
    "journal.record",
    "quote.withdraw",
  ];
  const urls = keys.map((key) => [
    `maintenance.${key}`,
    `/maintenance?workflow=maintenance.${key}&target=${f.issue.id}${key === "quote.withdraw" ? `&child=${quote.id}` : ""}`,
  ]);
  urls.push(
    [
      "file.upload",
      `/money?workflow=file.upload&entityType=maintenance_issue&entityId=${f.issue.id}`,
    ],
    [
      "communication.create",
      `/conversations?workflow=communication.create&entityType=maintenance_issue&entityId=${f.issue.id}`,
    ],
  );
  for (const [key, url] of urls) {
    await page.goto(url);
    const editor = page.locator(".command-editor");
    await expect(editor).toBeVisible();
    if (key === "maintenance.issue.start") {
      await expect(editor.getByRole("button", { name: "Start work", exact: true })).toBeEnabled();
    } else {
      await expect(editor.locator(".tidy-form-sections"), key).toBeVisible();
    }
    await expect(page.getByText(f.issue.summary, { exact: true }).first()).toBeVisible();
    await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("link", { name: /Back to/ }).first()).toHaveAttribute(
      "href",
      `/maintenance?record=issue&id=${f.issue.id}`,
    );
    await expect(editor.getByText("Form status and recovery details", { exact: true })).toHaveCount(
      0,
    );
    await expect(editor.getByRole("group", { name: "Form actions", exact: true })).toBeVisible();
    for (const [theme, width] of [
      ["light", 1280],
      ["dark", 390],
    ] as const) {
      await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await editor.screenshot({ path: testInfo.outputPath(`${key}-${theme}.png`) });
    }
    await page.evaluate(axe.source);
    expect(
      await page.evaluate(async () =>
        (
          await window.axe.run(".command-editor", {
            runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
          })
        ).violations.map((item) => item.id),
      ),
    ).toEqual([]);
  }
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("link", { name: "Schedule appointment", exact: true }).click();
  await expect(page).toHaveURL(/workflow=maintenance.appointment.create/);
});

test("issue edit keeps stale-revision recovery available without routine recovery disclosures", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await page.goto(`/maintenance?workflow=maintenance.issue.patch&target=${f.issue.id}`);
  await page
    .getByRole("textbox", { name: "Description", exact: true })
    .fill("Retain this description");
  const changed = await request.patch(`/api/maintenance-issues/${f.issue.id}`, {
    data: {
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
      priority: "normal",
    },
  });
  expect(changed.ok(), await changed.text()).toBe(true);
  await page
    .getByRole("group", { name: "Form actions", exact: true })
    .locator('button[type="submit"]')
    .click();
  await expect(
    page.getByRole("button", { name: "Refresh latest record", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("textbox", { name: "Description", exact: true })).toHaveValue(
    "Retain this description",
  );
  await page.getByRole("button", { name: "Refresh latest record", exact: true }).click();
  await page
    .getByRole("button", { name: "Keep my edits with this reviewed revision", exact: true })
    .click();
  await save(page, "Edit maintenance issue");
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(current.description).toBe("Retain this description");
  expect(current.revision).toBe(f.issue.revision + 2);
});

test("Task creation uses original recovery identity and saved forms survive reload", async ({
  page,
  request,
}) => {
  await page.goto("/tasks?workflow=task.create");
  await expect(
    page.getByRole("group", { name: "Form actions", exact: true }).getByRole("button"),
  ).toHaveText(["Create task", "Save and close", "Discard changes"]);
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" && response.url().includes("/api/operator/recovery/"),
  );
  await page.getByLabel("Title", { exact: true }).fill(`Browser task ${crypto.randomUUID()}`);
  const recovery = (await (await saved).json()) as Schemas["RecoveryResponse"];
  await expect(
    page.getByRole("group", { name: "Form actions", exact: true }).getByRole("status"),
  ).toContainText("Unfinished form saved");
  await page.goto(`/tasks?workflow=task.create&resume=${recovery.id}`);
  await expect(page.getByLabel("Title", { exact: true })).not.toHaveValue("");
  await save(page, "Create task");
  const currentLink = page.getByRole("link", {
    name: /^(Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
  });
  const target = new URL(
    (await currentLink.getAttribute("href"))!,
    "http://local",
  ).searchParams.get("id")!;
  const created = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${target}`);
  expect(created.status).toBe("open");
  await currentLink.click();
  await expect(page.getByRole("heading", { name: created.title })).toBeVisible();
});

test("Waiting preserves deadline and urgency; clearing is not completion", async ({
  page,
  request,
}) => {
  const original = await task(request);
  await openAction(page, "task.waiting.set", original.id);
  await page.getByLabel("Waiting for type").selectOption("organization");
  await page.getByLabel(/Who or what/).fill("Plumber reply");
  await page
    .getByLabel(/^Follow-up time(?: \(optional\))?$/)
    .fill(
      zonedWallTime(new Date(Date.now() + 3600000).toISOString(), "America/Los_Angeles").slice(
        0,
        16,
      ),
    );
  await save(page, "Set waiting context");
  const waiting = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`);
  expect(waiting.isWaiting).toBe(true);
  expect(waiting.priority).toBe(original.priority);
  expect(waiting.dueAtUtc).toBe(original.dueAtUtc);
  await page.goto(`/tasks?record=task&id=${original.id}`);
  await expect(page.getByText("Plumber reply", { exact: true })).toBeVisible();
  const taskDetails = page.getByRole("region", { name: "Task details", exact: true });
  await expect(taskDetails).not.toContainText("Revision");
  await expect(
    page.locator(".issue-detail-heading .record-pill").filter({ hasText: "Urgent" }),
  ).toBeVisible();
  await expect(
    page.getByRole("region", { name: "Waiting and follow-up", exact: true }),
  ).not.toContainText(waiting.followUpAt!);
  await openAction(page, "task.waiting.clear", original.id);
  await page.getByLabel("I confirm this action").check();
  await save(page, "Clear waiting context");
  expect((await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`)).status).toBe(
    "open",
  );
});

test("Waiting replacement and date removal retain deadline, reminder and unscheduled context", async ({
  page,
  request,
}) => {
  const original = await task(request);
  const reminder = await post<Schemas["TaskMutationResponse"]>(
    request,
    `/api/tasks/${original.id}/reminders`,
    {
      expectedRevision: original.revision,
      idempotencyKey: crypto.randomUUID(),
      remindAtUtc: new Date(Date.now() + 7200000).toISOString(),
    },
  );
  await openAction(page, "task.waiting.set", original.id);
  await page.getByLabel("Waiting for type").selectOption("organization");
  await page.getByLabel(/Who or what/).fill("Contractor response");
  await page
    .getByLabel(/^Follow-up time(?: \(optional\))?$/)
    .fill(
      zonedWallTime(new Date(Date.now() + 3600000).toISOString(), "America/Los_Angeles").slice(
        0,
        16,
      ),
    );
  await save(page, "Set waiting context");
  await page.goto(`/tasks?record=task&id=${original.id}`);
  await page.getByRole("button", { name: "Update waiting", exact: true }).click();
  await page.getByLabel(/Who or what/).fill("Replacement contractor response");
  await save(page, "Set waiting context");
  await openAction(page, "task.waiting.reschedule", original.id);
  await page.getByRole("button", { name: "Remove follow-up date", exact: true }).click();
  await save(page, "Reschedule follow-up");
  const current = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`);
  expect(current.waitingForLabel).toBe("Replacement contractor response");
  expect(current.followUpAt).toBeNull();
  expect(current.followUpState).toBe("unscheduled");
  expect(current.dueAtUtc).toBe(original.dueAtUtc);
  expect(current.priority).toBe(original.priority);
  const reminders = await get<Schemas["ReminderResponse"][]>(
    request,
    `/api/tasks/${original.id}/reminders`,
  );
  await page.goto(`/tasks?record=task&id=${original.id}`);
  const reminderList = page.getByRole("region", { name: "Task reminders", exact: true });
  await expect(reminderList).toContainText("Scheduled");
  await expect(reminderList.locator(".task-reminder-card .child-record-heading h4")).toContainText(
    "Reminder",
  );
  await expect(reminderList).not.toContainText(reminders[0].remindAtUtc);
  await expect(
    reminderList.getByRole("button", { name: "Acknowledge", exact: true }),
  ).toBeVisible();
  expect(reminders.find((item) => item.id === reminder.reminder!.id)?.status).toBe("pending");
  await page.goto("/tasks?followUps=true&state=unscheduled");
  await page
    .getByRole("region", { name: "Work directory", exact: true })
    .getByText(original.title, { exact: true })
    .click();
  await expect(page.getByText("Follow-up: Not scheduled", { exact: true })).toBeVisible();
  await expect(page.getByText(/^Task deadline:/)).toContainText(original.dueTimezone!);
});

test("Waiting reschedule lost response recovers one overdue follow-up without resolving the Task", async ({
  page,
  request,
}) => {
  const original = await task(request);
  await openAction(page, "task.waiting.set", original.id);
  await page.getByLabel("Waiting for type").selectOption("organization");
  await page.getByLabel(/Who or what/).fill("Supplier reply");
  await save(page, "Set waiting context");
  await openAction(page, "task.waiting.reschedule", original.id);
  await page
    .getByLabel(/^Follow-up time(?: \(optional\))?$/)
    .fill(
      zonedWallTime(new Date(Date.now() - 3600000).toISOString(), "America/Los_Angeles").slice(
        0,
        16,
      ),
    );
  let dispatches = 0;
  await page.route(`**/api/tasks/${original.id}/waiting/follow-up`, async (route) => {
    dispatches++;
    const response = await route.fetch();
    expect(response.ok()).toBe(true);
    await route.abort();
  });
  await page.getByRole("button", { name: "Reschedule follow-up", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const current = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`);
  expect(current.followUpState).toBe("overdue");
  expect(current.followUpActionable).toBe(true);
  expect(current.status).toBe("open");
  expect(current.dueAtUtc).toBe(original.dueAtUtc);
  expect(dispatches).toBe(1);
});

test("Task priority and due filters combine with context and preserve cursor pages", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const ids = new Set<string>();
  for (let index = 0; index < 26; index++) {
    const created = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
      title: `Filtered task ${index}`,
      priority: "high",
      relatedEntityType: "maintenance_issue",
      relatedEntityId: f.issue.id,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
    ids.add(created.id);
  }
  await post(request, "/api/tasks", {
    title: "Excluded normal task",
    priority: "normal",
    relatedEntityType: "maintenance_issue",
    relatedEntityId: f.issue.id,
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, "/api/tasks", {
    title: "Excluded dated task",
    priority: "high",
    dueAtUtc: new Date(Date.now() + 86400000).toISOString(),
    dueTimezone: "America/Los_Angeles",
    relatedEntityType: "maintenance_issue",
    relatedEntityId: f.issue.id,
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/tasks?entityType=maintenance_issue&entityId=${f.issue.id}`);
  const directory = page.getByRole("region", { name: "Work directory" });
  await directory.getByRole("combobox", { name: "Priority", exact: true }).selectOption("high");
  await directory.getByRole("combobox", { name: "Due period", exact: true }).selectOption("nodate");
  await expect(directory.getByRole("link", { name: /^Filtered task / })).toHaveCount(25);
  expect(new URL(page.url()).searchParams.get("entityId")).toBe(f.issue.id);
  await expect(directory).not.toContainText("Excluded");
  const seen = new Set(
    await directory
      .getByRole("link", { name: /^Filtered task / })
      .evaluateAll((links) =>
        links.map((link) => new URL((link as HTMLAnchorElement).href).searchParams.get("id")!),
      ),
  );
  await directory.getByRole("button", { name: "Next tasks" }).click();
  await expect(directory.getByRole("link", { name: /^Filtered task / })).toHaveCount(1);
  expect(new URL(page.url()).searchParams.get("priority")).toBe("high");
  const last = new URL(
    (await directory.getByRole("link", { name: /^Filtered task / }).getAttribute("href"))!,
    "http://local",
  ).searchParams.get("id")!;
  expect(seen.has(last)).toBe(false);
  seen.add(last);
  expect(seen).toEqual(ids);
  await directory.getByRole("combobox", { name: "Priority", exact: true }).selectOption("normal");
  expect(new URL(page.url()).searchParams.has("cursor")).toBe(false);
  await expect(directory.getByRole("link", { name: "Excluded normal task" })).toBeVisible();
  for (const due of ["overdue", "today", "next7days", ""]) {
    await directory.getByRole("combobox", { name: "Due period", exact: true }).selectOption(due);
    const response = page.waitForResponse((response) => {
      const url = new URL(response.url());
      return (
        url.pathname === "/api/tasks" &&
        (url.searchParams.get("due") ?? "") === due &&
        response.request().method() === "GET"
      );
    });
    expect((await response).ok()).toBe(true);
  }
});

test("Task create preserves optional input and explicitly clears a deadline", async ({
  page,
  request,
}) => {
  await page.goto("/tasks");
  await page.getByRole("button", { name: "Create task", exact: true }).click();
  const quick = page.getByRole("region", { name: "Create task", exact: true });
  await quick.getByLabel("Title", { exact: true }).fill("Compact task");
  await quick.getByText("Exact time & time zone", { exact: true }).click();
  await quick.getByLabel("Due at", { exact: true }).fill("2027-05-01T10:00");
  await quick.getByLabel("Due time zone", { exact: true }).selectOption("America/Los_Angeles");
  await quick.getByLabel("Notes (optional)", { exact: true }).fill("Keep optional input");
  await quick.getByRole("combobox", { name: "Priority", exact: true }).selectOption("high");
  const saved = page.waitForResponse(
    (response) =>
      response.request().method() === "PUT" && response.url().includes("/api/operator/recovery/"),
  );
  await quick.getByRole("button", { name: "Clear", exact: true }).click();
  const recovery = (await (await saved).json()) as Schemas["RecoveryResponse"];
  await page.goto(`/tasks?workflow=task.create&resume=${recovery.id}`);
  await expect(page.getByLabel("Due date (optional)", { exact: true })).toHaveValue("");
  await expect(page.getByLabel("Notes (optional)", { exact: true })).toHaveValue(
    "Keep optional input",
  );
  async function saveAndReadTask() {
    const response = page.waitForResponse(
      (entry) =>
        entry.request().method() === "POST" && new URL(entry.url()).pathname === "/api/tasks",
    );
    await save(page, "Create task");
    const { id } = (await (await response).json()) as Schemas["TaskResponse"];
    await expect(
      page.getByRole("link", { name: /^(Open current work record|Back to task)$/ }),
    ).toHaveAttribute("href", `/tasks?record=task&id=${id}`);
    return get<Schemas["TaskResponse"]>(request, `/api/tasks/${id}`);
  }
  const created = await saveAndReadTask();
  expect(created.dueAtUtc).toBeNull();
  expect(created.dueTimezone).toBeNull();
  expect(created.priority).toBe("high");
  expect(created.notes).toBe("Keep optional input");
  await page.goto("/tasks?workflow=task.create");
  await page.getByLabel("Title", { exact: true }).fill("Scheduled compact task");
  const deadline = await page.evaluate(() => {
    const date = new Date();
    date.setDate(date.getDate() + 1);
    date.setHours(0, 0, 0, 0);
    return {
      date: `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`,
      instant: date.toISOString(),
      zone: Intl.DateTimeFormat().resolvedOptions().timeZone,
    };
  });
  await page.getByLabel("Due date (optional)", { exact: true }).fill(deadline.date);
  const scheduled = await saveAndReadTask();
  expect(Date.parse(scheduled.dueAtUtc!)).toBe(Date.parse(deadline.instant));
  expect(scheduled.dueTimezone).toBe(deadline.zone);
  expect(scheduled.isAllDay).toBe(true);
});

test("Task row completion requires confirmation and terminal history shows the retained outcome", async ({
  page,
  request,
}) => {
  const original = await task(request);
  await page.goto("/tasks");
  const card = page
    .getByRole("region", { name: "Work directory" })
    .getByRole("article")
    .filter({ has: page.getByRole("link", { name: original.title, exact: true }) });
  await card.getByRole("button", { name: "Complete", exact: true }).click();
  expect((await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`)).status).toBe(
    "open",
  );
  await page.getByRole("button", { name: "Complete task", exact: true }).click();
  await expect(page.getByRole("alert")).toBeVisible();
  await page.getByLabel("I confirm this action").check();
  await page.getByLabel("Outcome note", { exact: true }).fill("Confirmed response received");
  await save(page, "Complete task");
  const completed = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`);
  await page.goto("/tasks?status=completed");
  const directory = page.getByRole("region", { name: "Work directory" });
  const history = directory.getByRole("listitem").filter({ hasText: original.title });
  await expect(history).toContainText("Confirmed response received");
  await expect(history).toContainText(
    await page.evaluate((at) => {
      const formatter = new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
      return `${formatter.format(new Date(at))} · ${formatter.resolvedOptions().timeZone}`;
    }, completed.completedAtUtc!),
  );
  await expect(history.getByRole("checkbox")).toHaveCount(0);
  await history.getByRole("link", { name: original.title, exact: true }).click();
  await expect(page).toHaveURL(`/tasks?record=task&id=${original.id}`);
  await expect(
    page
      .getByRole("region", { name: "Work record", exact: true })
      .getByRole("region", { name: "Task outcome history", exact: true }),
  ).toContainText("Confirmed response received");
  const cancelled = await task(request);
  await post(request, `/api/tasks/${cancelled.id}/cancel`, {
    expectedRevision: cancelled.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    outcomeNote: "No longer required",
  });
  await page.goto("/tasks?status=cancelled");
  await expect(page.getByRole("region", { name: "Work directory" })).toContainText(
    "No longer required",
  );
  const cancelledResult = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${cancelled.id}`);
  await expect(page.getByRole("region", { name: "Work directory" })).toContainText(
    await page.evaluate((at) => {
      const formatter = new Intl.DateTimeFormat(undefined, {
        dateStyle: "medium",
        timeStyle: "short",
      });
      return `${formatter.format(new Date(at))} · ${formatter.resolvedOptions().timeZone}`;
    }, cancelledResult.cancelledAtUtc!),
  );
});

test("Reminder acknowledgement and Task completion are separate and recoverable", async ({
  page,
  request,
}) => {
  const original = await task(request);
  await openAction(page, "task.reminder.add", original.id);
  await page
    .getByLabel("Remind at (required)", { exact: true })
    .fill(new Date(Date.now() + 3600000).toISOString().slice(0, 16));
  await save(page, "Add task reminder");
  const reminders = await get<Schemas["ReminderResponse"][]>(
    request,
    `/api/tasks/${original.id}/reminders`,
  );
  await openAction(page, "task.reminder.acknowledge", original.id, reminders[0].id);
  await page.getByLabel("I confirm this action").check();
  await save(page, "Acknowledge reminder");
  expect((await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`)).status).toBe(
    "open",
  );
  await openAction(page, "task.complete", original.id);
  await page.getByLabel("I confirm this action").check();
  await page.getByLabel("Outcome note", { exact: true }).fill("Reply received");
  await save(page, "Complete task");
  expect((await get<Schemas["TaskResponse"]>(request, `/api/tasks/${original.id}`)).status).toBe(
    "completed",
  );
});

test("two task editors keep a stale tab’s edits through explicit source review", async ({
  context,
  page,
  request,
}) => {
  const original = await task(request);
  const path = `/api/tasks/${original.id}`;
  const stale = await context.newPage();
  await openAction(page, "task.edit", original.id);
  await openAction(stale, "task.edit", original.id);
  const title = stale.getByLabel("Title", { exact: true });
  const savedDraft = stale.waitForResponse(
    (response) =>
      response.request().method() === "PUT" &&
      new URL(response.url()).pathname.startsWith("/api/operator/recovery/") &&
      response.ok(),
  );
  await title.fill("Retained edit");
  await savedDraft;
  await page.getByLabel("Title", { exact: true }).fill("First tab title");
  await save(page, "Edit task");
  expect((await get<Schemas["TaskResponse"]>(request, path)).title).toBe("First tab title");

  const rejectedAttempt = stale.waitForResponse(
    (response) =>
      response.request().method() === "POST" &&
      /\/api\/operator\/recovery\/.+\/attempt$/.test(new URL(response.url()).pathname) &&
      response.status() === 409,
  );
  await stale.getByRole("button", { name: "Save task changes", exact: true }).click();
  expect(await (await rejectedAttempt).json()).toMatchObject({
    detail: { code: "recovery_source_changed" },
  });
  await expect(stale.getByRole("alert").first()).toContainText("The source record changed.");
  await expect(title).toHaveValue("Retained edit");
  await stale.getByRole("button", { name: "Review current task", exact: true }).click();
  await expect(stale.getByRole("region", { name: "Current source review" })).toContainText(
    "First tab title",
  );
  await stale.getByRole("button", { name: "Keep my edits with this reviewed revision" }).click();
  await expect(title).toHaveValue("Retained edit");
  expect((await get<Schemas["TaskResponse"]>(request, path)).title).toBe("First tab title");
  await save(stale, "Edit task");
  expect((await get<Schemas["TaskResponse"]>(request, path)).title).toBe("Retained edit");
});

test("Issue creation records attribution and related Property, not physical verification", async ({
  page,
  request,
}, testInfo) => {
  const property = await home(request);
  await page.goto("/maintenance?workflow=maintenance.issue.create");
  await page.getByLabel("Property (required)").selectOption(property.id);
  await page
    .getByRole("combobox", { name: "Home, unit or suite (optional)", exact: true })
    .selectOption(property.spaces[0].id);
  await page.getByLabel("Summary (required)").fill("Browser sink leak");
  await page.getByLabel("Description (required)").fill("Water visible");
  await page.getByLabel("Category (required)").selectOption("plumbing");
  await expect(
    page.getByLabel("Reported at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await expect(page.getByText(/checked on the reported date/)).toHaveCount(0);
  await checkCreateLayout(page, testInfo, "maintenance-create");
  await save(page, "Report maintenance issue");
  await page
    .getByRole("link", {
      name: /^(Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
    })
    .click();
  await expect(page.getByRole("heading", { name: "Browser sink leak" })).toBeVisible();
  await expect(page.getByRole("link", { name: property.displayName, exact: true })).toBeVisible();
  await expect(page.locator(".issue-detail-facts")).toContainText("You");
  await expect(page.locator(".issue-detail-facts dt", { hasText: /^Recorded$/ })).toBeVisible();
  await expect(page.locator(".issue-detail-facts dt", { hasText: /^Reported$/ })).toHaveCount(0);
  await page.goto(`/maintenance?propertyId=${property.id}`);
  await expect(
    page.locator(".maintenance-issue-card", { hasText: "Browser sink leak" }),
  ).toContainText("Recorded");
});

test("Party owner reporter correction preserves originating communication and reporter filters", async ({
  page,
  request,
}) => {
  const property = await home(request),
    ownerId = property.ownerships[0].partyId!;
  const owner = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  await page.goto("/maintenance?workflow=maintenance.issue.create");
  await page.getByLabel("Property (required)").selectOption(property.id);
  await page.getByLabel("Summary (required)").fill("Owner attribution workflow");
  await page.getByLabel("Description (required)").fill("Owner observed a leak");
  await page.getByLabel("Category (required)").selectOption("plumbing");
  await expect(
    page.getByLabel("Reported at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await page.getByRole("combobox", { name: "Reported by (required)" }).selectOption("owner");
  await page.getByRole("combobox", { name: "Owner (required)" }).selectOption(ownerId);
  await save(page, "Report maintenance issue");
  await page
    .getByRole("link", {
      name: /^(View conversation draft|View conversation|Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
    })
    .click();
  const issueId = new URL(page.url()).searchParams.get("id")!;
  await expect(page.locator(".issue-detail-facts")).toContainText(owner.displayName);
  await page.getByRole("link", { name: "Record linked conversation", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Role", exact: true })).toHaveValue("reporter");
  await page.getByLabel("Subject (required)").fill("Owner's original report");
  await page.getByLabel("Message / notes (required)").fill("Owner contacted operator about leak");
  await expect(page.getByLabel("Occurred at utc (required)", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel(/Conversation time zone/)).toHaveCount(0);
  await save(page, "Record conversation");
  await page.goto(`/maintenance?record=issue&id=${issueId}`);
  const linkedConversation = page
    .getByRole("region", { name: "Linked conversations", exact: true })
    .getByRole("link", { name: "Owner's original report", exact: true });
  await expect(linkedConversation.locator("..").locator(".record-pill")).toHaveText("Recorded");
  await openAction(page, "maintenance.issue.patch", issueId);
  const reporterType = page.getByRole("combobox", { name: "Reported by (required)" });
  await expect(reporterType).toHaveValue("owner");
  await reporterType.selectOption("staff");
  await page
    .getByRole("textbox", { name: "Reporter correction reason", exact: true })
    .fill("Operator staff observed the issue; retain owner conversation");
  await save(page, "Save issue changes");
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${issueId}`,
  );
  expect(current.reporter).toMatchObject({
    role: "staff",
    subjectKind: "local_operator",
    partyId: null,
    displayName: "Local operator",
  });
  const communications = await get<Schemas["CommunicationPage"]>(
    request,
    `/api/communications?entityType=maintenance_issue&entityId=${issueId}`,
  );
  const communication = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${communications.items[0].id}`,
  );
  expect(communication.participants[0].partyId).toBe(ownerId);
  await page.goto(`/maintenance?propertyId=${property.id}`);
  await page.getByText("More filters", { exact: true }).click();
  await page.getByRole("combobox", { name: "Reporter role", exact: true }).selectOption("staff");
  await page
    .getByRole("combobox", { name: "Reported by", exact: true })
    .selectOption("local_operator");
  await expect(page.getByRole("link", { name: /Owner attribution workflow/ })).toBeVisible();
  await page.getByRole("combobox", { name: "Reporter role", exact: true }).selectOption("owner");
  await expect(page.getByRole("link", { name: /Owner attribution workflow/ })).toHaveCount(0);
});

test("tenant reporter is unavailable for a draft lease and selectable after explicit execution", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    partyKind: "individual",
    displayName: `Reporter tenant ${crypto.randomUUID()}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
  });
  const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: property.spaces[0].id,
    leaseKind: "residential",
    contractStartsOn: property.effectiveLocalDate,
    occupancyStartsOn: property.effectiveLocalDate,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 100000,
    },
    participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
  });
  const fill = async () => {
    await page.goto("/maintenance?workflow=maintenance.issue.create");
    await page.getByLabel("Property (required)").selectOption(property.id);
    await page
      .getByRole("combobox", { name: "Home, unit or suite (optional)", exact: true })
      .selectOption(property.spaces[0].id);
    await page.getByLabel("Summary (required)").fill("Tenant leak report");
    await page.getByLabel("Description (required)").fill("Occupant reported the issue");
    await page.getByLabel("Category (required)").selectOption("plumbing");
    await expect(
      page.getByLabel("Reported at (include time-zone offset) (required)", { exact: true }),
    ).toHaveCount(0);
    await page
      .getByRole("combobox", { name: "Reported by (required)", exact: true })
      .selectOption("tenant");
  };
  await fill();
  await expect(
    page.getByText("No tenants found for this property.", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Report maintenance issue", exact: true }),
  ).toBeDisabled();
  await post(request, `/api/leases/${lease.id}/execute`, {
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: property.spaces[0].revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: property.effectiveLocalDate,
  });
  await fill();
  await expect(page.getByRole("combobox", { name: "Tenant (required)", exact: true })).toHaveValue(
    tenant.id,
  );
  await save(page, "Report maintenance issue");
  const issues = await get<Schemas["IssuePageResponse"]>(
    request,
    `/api/maintenance-issues?propertyId=${property.id}`,
  );
  expect(issues.items).toHaveLength(1);
  expect(issues.items[0].reporter.partyId).toBe(tenant.id);
});

test("archived owner selection requires historical confirmation and preserves the correction date", async ({
  page,
  request,
}) => {
  const property = await post<Schemas["PropertyMutationResponse"]>(
      request,
      "/__test__/historical-owner",
      {},
    ),
    ownerId = property.ownerships[0].partyId!;
  const owner = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const replaced = await request.put(`/api/properties/${property.id}/ownerships`, {
    data: {
      expectedPropertyRevision: property.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
      effectiveOn: today,
      ownerships: [{ ownerKind: "local_operator" }],
    },
  });
  expect(replaced.ok(), await replaced.text()).toBe(true);
  await post(request, `/api/parties/${ownerId}/archive`, {
    expectedRevision: owner.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
  });
  const reported = `${property.effectiveLocalDate}T20:00:00Z`;
  const current = await post<Schemas["IssueCommandResponse"]>(request, "/api/maintenance-issues", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: property.id,
    summary: "Historical owner correction",
    description: "Backdated attribution",
    category: "plumbing",
    priority: "normal",
    reportedAtUtc: reported,
    reporter: { role: "manager", subjectKind: "local_operator" },
  });
  await openAction(page, "maintenance.reporter.correct", current.id);
  const attribution = page.getByRole("group", { name: "Reporter", exact: true });
  await attribution
    .getByRole("combobox", { name: /^(Role|Reporter role) \(required\)$/ })
    .selectOption("owner");
  await attribution
    .getByRole("combobox", { name: /^(Subject kind|Reported by) \(required\)$/ })
    .selectOption("party");
  await page.getByLabel("Find reporter by name").fill(owner.displayName);
  await page.getByRole("button", { name: "Search reporter identities", exact: true }).click();
  await expect(
    page.getByRole("button", {
      name: `Use ${owner.displayName} as reporter (archived)`,
      exact: true,
    }),
  ).toHaveCount(0);
  await page.getByLabel("Show archived identities", { exact: true }).check();
  await page
    .getByRole("button", { name: `Use ${owner.displayName} as reporter (archived)`, exact: true })
    .click();
  await expect(page.getByText(/Archived — must have a valid relationship/)).toBeVisible();
  await attribution.getByLabel("Historical selection confirmed", { exact: true }).check();
  await expect(
    page.getByRole("button", { name: "Save issue reporter correction", exact: true }),
  ).toBeDisabled();
  await attribution
    .getByRole("textbox", { name: "Historical selection reason", exact: true })
    .fill("Former owner identified from retained history");
  await page
    .getByLabel("Reason (required)")
    .fill("Corrected attribution to the original owner report");
  await page.getByLabel("I confirm this action").check();
  await save(page, "Correct issue reporter");
  const detail = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${current.id}`,
  );
  expect(detail.reporter).toMatchObject({
    role: "owner",
    partyId: ownerId,
    displayName: owner.displayName,
    currentPartyState: "archived",
  });
  expect(Date.parse(detail.reportedAtUtc)).toBe(Date.parse(reported));
  expect(
    (
      await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
        request,
        `/api/parties/${ownerId}`,
      )
    ).archivedAt,
  ).toBeTruthy();
});

test("Appointment completion does not resolve issue or establish completed work", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await openAction(page, "maintenance.appointment.create", f.issue.id);
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/Leave the end time blank/)).toBeVisible();
  await page.getByLabel("Time zone", { exact: true }).selectOption("UTC");
  await page
    .getByLabel("Starts at (required)")
    .fill(new Date(Date.now() + 3600000).toISOString().slice(0, 16));
  await page
    .getByLabel("Ends at", { exact: true })
    .fill(new Date(Date.now() + 7200000).toISOString().slice(0, 16));
  await page.getByLabel("Purpose (required)").fill("Inspect leak");
  await save(page, "Schedule appointment");
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  await openAction(page, "maintenance.appointment.finish", f.issue.id, current.appointments[0].id);
  await page.getByLabel("I confirm this lifecycle change").check();
  await page.getByLabel("Visit outcome note").fill("Attended inspection");
  await save(page, "Finish appointment");
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.status).toBe("open");
  expect(after.appointments[0].status).toBe("completed");
  expect(after.actualWorkCompleted).toBeNull();
});

test("operational cost replacement and paid Expense association never copy or create spending", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await openAction(page, "maintenance.cost.create", f.issue.id);
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/Record actual spending separately/)).toBeVisible();
  await page.getByLabel("Context kind (required)").selectOption("operator_estimate");
  await page.getByLabel("Label (required)").fill("Rough repair estimate");
  await page.getByLabel("Amount (USD) (required)").fill("150.00");
  await page.getByLabel("Observed on (required)").fill(f.property.effectiveLocalDate);
  await save(page, "Record cost context");
  let current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  const original = current.costContexts[0];
  expect(current.expenseLinks).toHaveLength(0);
  await openAction(page, "maintenance.cost.void", f.issue.id, original.id);
  await page.getByLabel("Reason (required)").fill("Revised estimate, not a payment");
  await page.getByLabel("I confirm this action").check();
  await save(page, "Void cost context");
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("button", { name: "Replace cost note", exact: true }).click();
  await expect(page.getByLabel("Context kind (required)")).toHaveValue("operator_estimate");
  await page.getByLabel("Amount (USD) (required)").fill("175.00");
  await save(page, "Record cost context");
  const categories = await get<
    Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
  >(request, "/api/expense-categories");
  const paid = await post<Schemas["ExpenseMutationResponse"]>(request, "/api/expenses", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: f.property.id,
    categoryId: categories[0].id,
    payeeName: "Paid repair worker",
    paidByKind: "local_operator",
    paidOn: f.property.effectiveLocalDate,
    amount: "120.00",
    currencyCode: "USD",
    description: "Confirmed paid repair",
  });
  await page.goto(`/maintenance?workflow=maintenance.expense.link&target=${f.issue.id}`);
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Link existing expense", exact: true }).click();
  await expect(page.getByText(/Shows unlinked, active expenses/)).toBeVisible();
  await page
    .getByRole("searchbox", { name: "Search by payee or description" })
    .fill("Paid repair worker");
  await page.getByRole("textbox", { name: "Amount (USD)", exact: true }).fill("120.00");
  await page
    .getByRole("combobox", { name: "Expense (required)", exact: true })
    .selectOption(paid.id);
  await save(page, "Link paid expense");
  current = await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${f.issue.id}`);
  expect(current.costContexts).toHaveLength(2);
  expect(
    current.costContexts.find((item) => item.replacesCostContextId === original.id)?.amountMinor,
  ).toBe(17500);
  expect(current.expenseLinks[0].expenseId).toBe(paid.id);
  const expenseDetailReads: string[] = [];
  page.on("request", (entry) => {
    if (new URL(entry.url()).pathname === `/api/expenses/${paid.id}`)
      expenseDetailReads.push(entry.url());
  });
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const costCards = page
    .getByRole("region", { name: "Budget & cost notes", exact: true })
    .locator(".issue-child-card");
  await expect(
    costCards.getByRole("heading", { name: "Rough repair estimate", exact: true }),
  ).toHaveCount(2);
  const expenseCard = page
    .getByRole("region", { name: "Linked paid expenses", exact: true })
    .locator(".issue-child-card");
  await expect(
    expenseCard.getByRole("heading", { name: "Paid repair worker", exact: true }),
  ).toBeVisible();
  await expect(expenseCard).toContainText("USD 120.00");
  expect(expenseDetailReads).toEqual([]);
  await expenseCard.getByText("Payment details", { exact: true }).click();
  await expect(expenseCard).toContainText("Confirmed paid repair");
  expect(expenseDetailReads).toHaveLength(1);
  await openAction(page, "maintenance.expense.archive", f.issue.id, current.expenseLinks[0].id);
  await page.getByLabel("Reason (required)").fill("Wrong issue association, retain paid spending");
  await page.getByLabel("I confirm this action").check();
  await save(page, "Archive expense association");
  const unchanged = await get<Schemas["ExpenseResponse"]>(request, `/api/expenses/${paid.id}`);
  expect(unchanged.amount).toBe("120.00");
  expect(unchanged.voidedAt).toBeNull();
});

test("appointment rescheduling and follow-up filtering preserve independent issue state", async ({
  page,
  request,
}) => {
  const f = await issue(request),
    start = new Date(Date.now() + 3600000),
    end = new Date(Date.now() + 7200000);
  const appointment = await post<Schemas["AppointmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/appointments`,
    {
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
      startsAtUtc: start.toISOString(),
      endsAtUtc: end.toISOString(),
      purpose: "Review leak",
    },
  );
  await openAction(page, "maintenance.appointment.update", f.issue.id, appointment.id);
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/Enter a reschedule reason/)).toBeVisible();
  await page.getByLabel("Time zone", { exact: true }).selectOption("UTC");
  await page
    .getByLabel("Starts at (required)")
    .fill(new Date(start.getTime() + 86400000).toISOString().slice(0, 16));
  await page
    .getByLabel("Ends at", { exact: true })
    .fill(new Date(end.getTime() + 86400000).toISOString().slice(0, 16));
  await page
    .getByRole("textbox", { name: "Reschedule reason (required)", exact: true })
    .fill("Owner requested tomorrow");
  await save(page, "Reschedule appointment");
  await openAction(page, "maintenance.follow_up.create", f.issue.id);
  await page.getByLabel("Title (required)").fill("Review leak appointment");
  await save(page, "Create issue follow-up");
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(current.status).toBe("open");
  expect(current.tasks).toHaveLength(1);
  expect(current.appointments[0].scheduledTimezone).toBe("UTC");
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const followUpCard = page
    .getByRole("region", { name: "Follow-up tasks", exact: true })
    .locator(".issue-child-card");
  await expect(
    followUpCard.getByRole("heading", { name: "Review leak appointment", exact: true }),
  ).toBeVisible();
  await expect(followUpCard.locator(".record-pill")).toHaveText("Open");
  await page.goto(`/maintenance?propertyId=${f.property.id}`);
  await page
    .getByRole("combobox", { name: "Issue category", exact: true })
    .selectOption("plumbing");
  await page.getByRole("combobox", { name: "Issue priority", exact: true }).selectOption("urgent");
  await page.getByText("More filters", { exact: true }).click();
  await page.getByRole("combobox", { name: "Has active task", exact: true }).selectOption("true");
  await expect(page.getByRole("link", { name: new RegExp(f.issue.summary) }).first()).toBeVisible();
  await page.getByRole("combobox", { name: "Has active task", exact: true }).selectOption("false");
  await expect(page.getByRole("link", { name: new RegExp(f.issue.summary) })).toHaveCount(0);
  expect(
    (await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${f.issue.id}`)).status,
  ).toBe("open");
});

test("Reported partial work and operator verification remain distinct from resolution", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: {
      partyKind: "organization",
      displayName: `Reported-work provider ${crypto.randomUUID()}`,
    },
    officialIds: [{ documentType: "license", issuingCountry: "US", lastFour: "TEST" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const quote = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider.party.id,
      label: "Recorded work schedule",
      scopeSummary: "Repair leak",
      amount: "50.00",
      receivedOn: f.property.effectiveLocalDate,
      earliestWorkStartOn: f.property.effectiveLocalDate,
      estimatedWorkFinishOn: f.property.effectiveLocalDate,
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const assignment = await post<Schemas["AssignmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/assignments`,
    {
      providerPartyId: provider.party.id,
      quoteId: quote.id,
      expectedRevision: quote.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  await openAction(page, "maintenance.journal.record", f.issue.id);
  await page
    .getByRole("combobox", { name: "Provider assignment", exact: true })
    .selectOption(assignment.id);
  await page.getByLabel("Entry kind (required)").selectOption("work_completed");
  await page.getByLabel("Source kind (required)").selectOption("provider_report");
  await expect(page.getByLabel("When it happened (required)", { exact: true })).not.toHaveValue("");
  await page
    .getByLabel("Summary (required)", { exact: true })
    .fill("Seal replaced; pipe still leaks");
  await page
    .getByRole("combobox", { name: "Outcome status (required)", exact: true })
    .selectOption("partially_completed");
  await page.getByLabel("Outcome summary (required)", { exact: true }).fill("Return visit needed");
  await page.getByLabel("Follow up required", { exact: true }).check();
  await save(page, "Record work journal entry");
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.status).toBe("open");
  expect(after.workJournalPreview[0].operatorVerified).toBe(false);
  expect(after.assignments[0].endedAt).toBeNull();
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(page.getByRole("region", { name: "Work journal", exact: true })).toContainText(
    "Partially completed",
  );
  const journalTime = page.locator(".work-journal-timeline > li > article > time").first();
  await expect(journalTime).toContainText(
    await page.evaluate(() => Intl.DateTimeFormat().resolvedOptions().timeZone),
  );
  await expect(page.getByRole("region", { name: "Work journal", exact: true })).toContainText(
    "Quoted earliest work start on",
  );
  await page.goto(`/providers/${provider.party.id}/details`);
  await expect(page.getByRole("region", { name: "Maintenance jobs", exact: true })).toContainText(
    "Seal replaced; pipe still leaks",
  );
  const reviewIssue = page.getByRole("link", { name: /Review owning issue/ });
  await reviewIssue.press("Enter");
  await page.getByRole("link", { name: /Back to provider/i }).click();
  await expect(reviewIssue).toBeFocused();
  expect(
    (await get<Schemas["ProviderResponse"]>(request, `/api/providers/${provider.party.id}`))
      .workHistory,
  ).toHaveLength(0);
});

test("Journal correction retains evidence and reconciles a lost completion response", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const entry = await post<Schemas["WorkJournalEntryCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/work-journal`,
    {
      entryKind: "work_completed",
      sourceKind: "operator_observation",
      occurredAtUtc: new Date(Date.now() - 60000).toISOString(),
      summary: "Initial completion observation",
      outcomeStatus: "completed",
      outcomeSummary: "Dry at first check",
      operatorVerified: true,
      followUpRequired: false,
      expectedRevision: 1,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const uploaded = await request.post("/api/files", {
    multipart: {
      entity_type: "maintenance_work_journal_entry",
      entity_id: entry.id,
      purpose: "completion_photo",
      idempotency_key: crypto.randomUUID(),
      file: {
        name: "completion.txt",
        mimeType: "text/plain",
        buffer: Buffer.from("Initial observed condition"),
      },
    },
  });
  expect(uploaded.status(), await uploaded.text()).toBe(201);
  const journalUrl = `**/api/maintenance-issues/${f.issue.id}/work-journal?*`;
  const sourceZone = await page.evaluate(() =>
    Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Tokyo"
      ? "America/New_York"
      : "Asia/Tokyo",
  );
  await page.route(journalUrl, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Schemas["WorkJournalPageResponse"];
    body.items[0].recordedAssignmentToWorkStartSeconds = 90061;
    body.items[0].occurredTimezone = sourceZone;
    await route.fulfill({ response, json: body });
  });
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const timeline = page.locator(".work-journal-timeline");
  await expect(timeline).toContainText("1 day 1 hour 1 minute 1 second");
  await expect(timeline.locator("article > time").first()).toContainText(
    `Source time zone: ${sourceZone}`,
  );
  await expect(timeline).not.toContainText(entry.id);
  await expect(timeline.locator(".evidence-item")).toContainText("completion.txt");
  await page.unroute(journalUrl);
  await page.getByRole("link", { name: "Archive evidence association", exact: true }).click();
  await page
    .getByLabel("Reason (required)")
    .fill("Keep original evidence only in contextual history");
  await page.getByLabel("I confirm this action").check();
  await page.getByRole("button", { name: "Archive evidence link", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(
    page
      .getByRole("region", { name: "Work journal", exact: true })
      .getByRole("link", { name: "Review evidence metadata: completion.txt" }),
  ).toHaveCount(0);
  await page
    .getByRole("link", { name: "Correct work entry: Initial completion observation", exact: true })
    .click();
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await expect(page.getByText(/The original entry stays in the journal history/)).toBeVisible();
  await expect(page.getByLabel("Summary (required)", { exact: true })).toHaveValue(
    "Initial completion observation",
  );
  await expect(
    page.getByRole("button", { name: "Record work journal entry", exact: true }),
  ).toBeDisabled();
  await page
    .getByLabel("Summary (required)", { exact: true })
    .fill("Verified partial outcome on recheck");
  await page
    .getByRole("combobox", { name: "Outcome status (required)", exact: true })
    .selectOption("partially_completed");
  await page
    .getByRole("textbox", { name: "Outcome summary (required)", exact: true })
    .fill("Small leak persists");
  await page.getByRole("checkbox", { name: "Follow up required", exact: true }).check();
  await page
    .getByRole("textbox", { name: "Correction reason", exact: true })
    .fill("First check overstated the outcome");
  let calls = 0;
  await page.route(`**/api/maintenance-issues/${f.issue.id}/work-journal`, async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Record work journal entry", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(calls).toBe(1);
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.status).toBe("open");
  expect(after.workJournalEntryCount).toBe(2);
  expect(after.actualWorkCompleted).toBeNull();
  expect(after.workJournalPreview.find((item) => item.isEffective)?.summary).toBe(
    "Verified partial outcome on recheck",
  );
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(
    page.getByText("Superseded factual entry; retained for context, not current completion.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", {
      name: "Correct work entry: Initial completion observation",
      exact: true,
    }),
  ).toHaveCount(0);
});

test("Journal pages are bounded and terminal history requires explicit confirmation", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  let revision = 1;
  for (let index = 0; index < 21; index++) {
    const entry = await post<Schemas["WorkJournalEntryCommandResponse"]>(
      request,
      `/api/maintenance-issues/${f.issue.id}/work-journal`,
      {
        entryKind: ["work_started", "progress_update", "work_blocked", "general_note"][index % 4],
        sourceKind: "operator_observation",
        occurredAtUtc: new Date(Date.now() - 60000 + index).toISOString(),
        summary: `Bounded work fact ${index}`,
        expectedRevision: revision,
        idempotencyKey: crypto.randomUUID(),
      },
    );
    revision = entry.revision;
  }
  await post(request, `/api/maintenance-issues/${f.issue.id}/resolve`, {
    reason: "Verified separately",
    confirmed: true,
    expectedRevision: revision,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const journal = page.getByRole("region", { name: "Work journal", exact: true });
  await expect(journal.getByRole("article")).toHaveCount(20);
  await journal.getByRole("button", { name: "Older work entries", exact: true }).click();
  await expect(journal.getByRole("article")).toHaveCount(1);
  await expect(journal).toContainText("Bounded work fact 0");
  await journal.getByRole("button", { name: "First work page", exact: true }).click();
  await expect(journal.getByRole("article")).toHaveCount(20);
  await openAction(page, "maintenance.journal.record", f.issue.id);
  await expect(page.getByText(/Confirm that this entry records past work/)).toBeVisible();
  await expect(page.getByLabel("When it happened (required)", { exact: true })).not.toHaveValue("");
  await page
    .getByLabel("Summary (required)", { exact: true })
    .fill("Historical note after resolution");
  await expect(
    page.getByRole("button", { name: "Record work journal entry", exact: true }),
  ).toBeDisabled();
  await page.getByLabel("Historical entry confirmed", { exact: true }).check();
  await save(page, "Record work journal entry");
  expect(
    (await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${f.issue.id}`)).status,
  ).toBe("resolved");
});

test("Conversation draft, optional follow-up and correction retain separate original records", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const ownerId = f.property.ownerships[0].partyId!;
  await page.goto(
    `/conversations?workflow=communication.create&entityType=maintenance_issue&entityId=${f.issue.id}`,
  );
  await page.getByLabel("Subject (required)").fill("Owner called about leak");
  await page.getByLabel("Message / notes (required)").fill("Asked about repair timing");
  await expect(page.getByLabel("Occurred at utc (required)", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel(/Conversation time zone/)).toHaveCount(0);
  await expect(page.getByRole("heading", { name: "Time zone", exact: true })).toHaveCount(0);
  await expect(page.getByRole("group", { name: "Time zone", exact: true })).toHaveCount(0);
  const participant = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  await page.getByLabel("Add existing participant").fill(participant.displayName);
  await page.getByRole("button", { name: `+ ${participant.displayName}`, exact: true }).click();
  await page.getByRole("radio", { name: "Save as draft" }).check();
  await expect(page.getByRole("checkbox", { name: "Create a follow-up task" })).toHaveCount(0);
  await save(page, "Save as draft");
  const href = (await page
    .getByRole("link", {
      name: /^(View conversation draft|View conversation|Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
    })
    .getAttribute("href"))!;
  const id = new URL(href, "http://local").searchParams.get("id")!;
  const draft = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${id}`,
  );
  expect(draft.status).toBe("draft");
  expect(draft.occurredAtUtc).toBe(draft.createdAt);
  expect(draft.occurredTimezone).toBe(f.property.timeZone);
  expect(draft.followUpTasks).toHaveLength(0);
  await page.goto(href);
  const detail = page.getByRole("region", { name: "Work record", exact: true });
  await expect(detail.getByRole("heading", { name: draft.subject, exact: true })).toBeVisible();
  await expect(detail.getByRole("region", { name: "Message", exact: true })).toContainText(
    draft.body,
  );
  await expect(detail).not.toContainText(id);
  await expect(
    detail.getByRole("link", { name: "← Back to Conversations", exact: true }),
  ).toHaveAttribute("href", "/conversations");
  await expect(detail.getByRole("list", { name: "Conversation participants" })).toContainText(
    draft.participants[0].partyDisplayName,
  );
  expect(await detail.evaluate((element) => getComputedStyle(element).backgroundColor)).toBe(
    "rgba(0, 0, 0, 0)",
  );
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 900 });
    expect(await detail.evaluate((element) => element.scrollWidth <= element.clientWidth)).toBe(
      true,
    );
  }
  await page.getByRole("button", { name: "Edit draft", exact: true }).click();
  await expect(
    page.getByText(/Choices are bounded|Record an interaction, never send it/),
  ).toHaveCount(0);
  await expect(page.getByLabel("Existing identity ID")).toHaveCount(0);
  await expect(page.getByLabel("Add existing participant")).toBeVisible();
  await expect(page.getByLabel("Occurred at utc", { exact: true })).toHaveCount(0);
  await page
    .getByRole("textbox", { name: "Message / notes (required)", exact: true })
    .fill("Draft clarified repair timing");
  await page.getByLabel("Channel (required)").selectOption("email");
  await save(page, "Edit conversation draft");
  expect(
    (await get<Schemas["CommunicationDetailResponse"]>(request, `/api/communications/${id}`))
      .channel,
  ).toBe("email");
  await page.goto(href);
  await page.getByRole("button", { name: "Record conversation", exact: true }).click();
  await expect(page.getByText(/Choices are bounded|server validation decides/)).toHaveCount(0);
  await expect(page.getByText(/You can create a follow-up task at the same time/)).toBeVisible();
  await page.getByRole("button", { name: "Add follow up", exact: true }).click();
  await page.getByLabel("Title (required)").fill("Call plumber");
  await save(page, "Record conversation");
  const recorded = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${id}`,
  );
  expect(recorded.followUpTasks).toHaveLength(1);
  await page.goto(href);
  await expect(detail.getByRole("region", { name: "Follow-up tasks", exact: true })).toContainText(
    "Call plumber",
  );
  await page.getByRole("button", { name: "Correct record", exact: true }).click();
  await expect(page.getByLabel("Existing identity ID")).toHaveCount(0);
  await expect(page.getByText(/The original conversation and its follow-up tasks/)).toBeVisible();
  await expect(page.getByLabel("Occurred at utc (required)", { exact: true })).toHaveCount(0);
  await page.getByLabel("Subject (required)").fill("Owner asked for tomorrow");
  await page.getByLabel("Correction reason (required)").fill("Correct timing");
  await save(page, "Correct recorded conversation");
  const prior = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${id}`,
  );
  expect(prior.status).toBe("superseded");
  expect(prior.occurredAtUtc).toBe(draft.occurredAtUtc);
  const replacement = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${prior.supersededByCommunicationId}`,
  );
  expect(replacement.occurredAtUtc).toBe(draft.occurredAtUtc);
  expect(replacement.occurredTimezone).toBe(draft.occurredTimezone);
  const corrected = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${replacement.id}`,
  );
  expect(corrected.earlierFollowUpTasks.map((task) => task.originConversationId)).toEqual([id]);
  await page.goto(`/conversations?record=communication&id=${replacement.id}`);
  await expect(
    page.getByRole("region", { name: "Follow-up tasks from earlier versions" }),
  ).toContainText("Call plumber");
  expect(prior.followUpTasks).toHaveLength(1);
  expect(prior.body).toBe("Draft clarified repair timing");
  await page.goto(`/conversations?record=communication&id=${id}`);
  await expect(page.getByRole("link", { name: "View corrected conversation" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Correct record", exact: true })).toHaveCount(0);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(page.getByRole("link", { name: "All linked conversations" })).toBeVisible();
});

test("manual outbound contact selection and local-date timeline filters preserve snapshots", async ({
  page,
  request,
}) => {
  const f = await issue(request),
    ownerId = f.property.ownerships[0].partyId!;
  const owner = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  const contact = await post<Schemas["ContactMutationResponse"]>(
    request,
    `/api/parties/${ownerId}/contact-methods`,
    {
      expectedRevision: owner.revision,
      idempotencyKey: crypto.randomUUID(),
      methodKind: "email",
      value: "owner@example.test",
    },
  );
  await page.goto(
    `/conversations?workflow=communication.create&entityType=property&entityId=${f.property.id}`,
  );
  await page.getByLabel("Direction (required)").selectOption("outbound");
  await expect(page.getByLabel("Existing identity ID")).toHaveCount(0);
  await page.getByLabel("Channel (required)").selectOption("email");
  await page.getByLabel("Subject (required)").fill("Already emailed owner");
  await page
    .getByLabel("Message / notes (required)")
    .fill("Manual history only; no delivery requested");
  await expect(page.getByLabel("Occurred at utc (required)", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel(/Conversation time zone/)).toHaveCount(0);
  await page.getByLabel("Add existing participant").fill(owner.displayName);
  await page.getByRole("button", { name: `+ ${owner.displayName}`, exact: true }).click();
  await page
    .getByRole("combobox", { name: "Contact method", exact: true })
    .selectOption(contact.id);
  await save(page, "Record conversation");
  const href = (await page
    .getByRole("link", {
      name: /^(View conversation draft|View conversation|Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
    })
    .getAttribute("href"))!;
  const id = new URL(href, "http://local").searchParams.get("id")!;
  const stored = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${id}`,
  );
  expect(stored.participants[0].contactDisplayValue).toBe("owner@example.test");
  expect(stored.links[0].propertyTimezoneSnapshot).toBe("America/Los_Angeles");
  await page.goto(href);
  const detail = page.getByRole("region", { name: "Work record", exact: true });
  await expect(detail.locator(".conversation-detail-time")).toContainText("America/Los_Angeles");
  await expect(detail.locator(".conversation-detail-time")).toContainText("Recorded");
  const additionalTimes = await detail
    .locator(".conversation-record-details time")
    .evaluateAll((times) => times.map((time) => Date.parse(time.getAttribute("datetime")!)));
  expect(additionalTimes).not.toContain(Date.parse(stored.occurredAtUtc));
  expect(new Set(additionalTimes).size).toBe(additionalTimes.length);
  await expect(detail.getByRole("list", { name: "Conversation participants" })).toContainText(
    "owner@example.test",
  );
  await expect(detail.getByRole("region", { name: "Related records", exact: true })).toContainText(
    "Related property",
  );
  await page.goto(`/conversations?partyId=${ownerId}&propertyId=${f.property.id}`);
  await page.getByRole("combobox", { name: "Direction", exact: true }).selectOption("outbound");
  await page.getByRole("combobox", { name: "Channel", exact: true }).selectOption("email");
  const localDate = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(stored.occurredAtUtc));
  await page.getByText("More filters", { exact: true }).click();
  await page.getByLabel("Recorded from").fill(localDate);
  await page.getByLabel("Recorded to").fill(localDate);
  await expect(page.getByRole("link", { name: /Already emailed owner/ })).toBeVisible();
  await expect(
    page.locator(".conversation-card .maintenance-issue-reported").filter({ hasText: /America/ }),
  ).toBeVisible();
  await page.getByRole("combobox", { name: "Direction", exact: true }).selectOption("inbound");
  await expect(page.getByRole("link", { name: /Already emailed owner/ })).toHaveCount(0);
});

test("lost manual recording response recovers one communication and one follow-up", async ({
  page,
  request,
}) => {
  const f = await issue(request),
    ownerId = f.property.ownerships[0].partyId!;
  await page.goto(
    `/conversations?workflow=communication.create&entityType=maintenance_issue&entityId=${f.issue.id}`,
  );
  await page.getByLabel("Subject (required)").fill("Manual follow-up receipt");
  await page.getByLabel("Message / notes (required)").fill("Operator spoke with owner");
  await expect(page.getByLabel("Occurred at utc (required)", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel(/Conversation time zone/)).toHaveCount(0);
  const participant = await get<Schemas["app__modules__parties__api__router__PartyResponse"]>(
    request,
    `/api/parties/${ownerId}`,
  );
  await page.getByLabel("Add existing participant").fill(participant.displayName);
  await page.getByRole("button", { name: `+ ${participant.displayName}`, exact: true }).click();
  await page.getByRole("checkbox", { name: "Create a follow-up task" }).check();
  await page.getByLabel("Follow-up task title (required)").fill("Call owner tomorrow");
  let calls = 0;
  let original: Schemas["CommunicationReceiptResponse"] | undefined;
  await page.route("**/api/communications", async (route) => {
    if (route.request().method() !== "POST") return route.continue();
    calls++;
    original = (await (await route.fetch()).json()) as Schemas["CommunicationReceiptResponse"];
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Record conversation", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.getByRole("region", { name: "Conversation saved", exact: true })).toBeVisible();
  expect(calls).toBe(1);
  expect(original?.followUpTasks).toHaveLength(1);
  const rows = await get<Schemas["CommunicationPage"]>(
    request,
    `/api/communications?entityType=maintenance_issue&entityId=${f.issue.id}`,
  );
  expect(rows.items).toHaveLength(1);
  expect(rows.items[0].id).toBe(original?.id);
});

test("Owner concerns are discoverable from Owners and Maintenance with owner-prefilled creation", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const ownerId = property.ownerships[0].partyId!;
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: ownerId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Concern discoverability example",
    description: "Owner requests an update",
    raisedAtUtc: property.asOf,
    priority: "normal",
  });
  await page.goto("/owners");
  await page.getByRole("link", { name: "Owner concerns", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Owner concerns", exact: true })).toBeVisible();
  const tabs = page.getByRole("navigation", { name: "Maintenance views" });
  await expect(tabs.getByRole("link", { name: "Owner concerns", exact: true })).toHaveAttribute(
    "aria-current",
    "page",
  );
  await tabs.getByRole("link", { name: "Issues", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Maintenance", exact: true })).toBeVisible();
  await expect(
    page
      .getByRole("navigation", { name: "Maintenance views" })
      .getByRole("link", { name: "Issues", exact: true }),
  ).toHaveAttribute("aria-current", "page");
  await page.goto(`/owners/${ownerId}/overview`);
  const concerns = page.getByRole("region", { name: "Owner concerns section", exact: true });
  await expect(
    concerns.getByText("Concern discoverability example", { exact: true }),
  ).toBeVisible();
  await concerns.getByRole("link", { name: "View owner concerns", exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`tab=concerns&ownerId=${ownerId}`));
  await expect(page.getByRole("link", { name: /Concern discoverability example/ })).toHaveAttribute(
    "href",
    new RegExp(concern.id),
  );
  await page.getByRole("link", { name: "Record concern", exact: true }).click();
  await expect(page.getByLabel("Owner (required)")).toHaveValue(ownerId);
  await expect(page.getByRole("link", { name: /Back to/ }).first()).toHaveAttribute(
    "href",
    `/maintenance?tab=concerns&ownerId=${ownerId}`,
  );
  await page.goto(`/owners/${ownerId}/overview`);
  await page
    .getByRole("region", { name: "Owner concerns section", exact: true })
    .getByRole("link", { name: "Record concern", exact: true })
    .click();
  await expect(page.getByLabel("Owner (required)")).toHaveValue(ownerId);
  await expect(page.getByRole("link", { name: /Back to/ }).first()).toHaveAttribute(
    "href",
    `/owners/${ownerId}/overview`,
  );
});

test("concern filter order and conditional suite and lease controls follow the selected context", async ({
  page,
  request,
}, testInfo) => {
  const residential = await home(request);
  const office = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Concern filter office ${crypto.randomUUID()}`,
    addressLine1: "20 Demo Street",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    propertyType: "office",
    inventoryLayout: "office_suites",
    spaces: [{ displayName: "Suite A" }, { displayName: "Suite B" }],
    ownerships: [{ ownerKind: "local_operator" }],
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto("/maintenance?tab=concerns");
  const form = page.getByRole("form", { name: "Owner concern filters" });
  const suite = form.getByRole("combobox", { name: "Suite", exact: true });
  const period = form.getByRole("combobox", { name: "Lease period", exact: true });
  await expect(suite).toHaveCount(0);
  await expect(period).toHaveCount(0);
  await form
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption({ label: office.displayName });
  await expect(suite).toBeVisible();
  await expect(form.getByRole("button", { name: /^Clear (property|owner|tenant)$/ })).toHaveCount(
    0,
  );
  expect(
    await form
      .locator('input[type="search"], select')
      .evaluateAll((controls) =>
        controls
          .slice(2, 6)
          .map((control) =>
            control instanceof HTMLSelectElement
              ? control.name
              : (control as HTMLInputElement).labels?.[0]?.textContent?.trim(),
          ),
      ),
  ).toEqual(["Owner", "propertyId", "spaceId", "concernType"]);
  await suite.selectOption(office.spaces[1].id);
  await expect(page).toHaveURL(new RegExp(`spaceId=${office.spaces[1].id}`));
  const type = form.getByRole("combobox", { name: "Concern type", exact: true });
  for (const value of ["lease", "tenant"]) {
    await page.setViewportSize({ width: 1280, height: 900 });
    await expect(page.locator(".shell--desktop")).toBeVisible();
    await type.selectOption(value);
    await expect(period).toBeVisible();
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      await expect(
        page.locator(width === 1280 ? ".shell--desktop" : ".shell--mobile"),
      ).toBeVisible();
      if (width === 390) {
        await form.getByRole("button", { name: /^Concern filters/ }).click();
      }
      const propertyBox = await form.getByLabel("Property", { exact: true }).boundingBox();
      const suiteBox = await suite.boundingBox();
      const typeBox = await type.boundingBox();
      const periodBox = await period.boundingBox();
      expect(propertyBox && suiteBox && typeBox && periodBox).toBeTruthy();
      expect(Math.abs(suiteBox!.x - propertyBox!.x)).toBeLessThan(2);
      expect(suiteBox!.y).toBeGreaterThanOrEqual(propertyBox!.y + propertyBox!.height);
      expect(Math.abs(periodBox!.x - typeBox!.x)).toBeLessThan(2);
      expect(periodBox!.y).toBeGreaterThanOrEqual(typeBox!.y + typeBox!.height);
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      if (value === "lease") {
        await form.screenshot({ path: testInfo.outputPath(`conditional-filters-${width}.png`) });
      }
      if (width === 390) {
        await form.getByRole("button", { name: "Close Concern filters", exact: true }).click();
      }
    }
  }
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.locator(".shell--desktop")).toBeVisible();
  for (const value of ["vacancy", "general_rental", ""]) {
    await type.selectOption(value);
    await expect(period).toHaveCount(0);
  }
  await form
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption({ label: residential.displayName });
  await expect(suite).toHaveCount(0);
  await expect(page).not.toHaveURL(/spaceId=/);
  await form.getByRole("combobox", { name: "Property", exact: true }).selectOption("");
  await expect(page).not.toHaveURL(/propertyId=/);
  await expect(form.getByLabel("Property", { exact: true })).toHaveValue("");
});

test("concern filters use names and bounded owner-property lease periods", async ({
  page,
  request,
}, testInfo) => {
  const property = await home(request);
  const other = await home(request);
  const ownerId = property.ownerships[0].partyId!;
  const ownerName = property.ownerships[0].party!.displayName;
  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    partyKind: "individual",
    displayName: `Concern filter tenant ${crypto.randomUUID()}`,
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
  });
  const leaseIds = new Set<string>();
  for (let index = 0; index < 26; index++) {
    const start = new Date(Date.UTC(2027, index, 1)).toISOString().slice(0, 10);
    const end = new Date(Date.UTC(2027, index + 1, 1)).toISOString().slice(0, 10);
    const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
      expectedLeaseRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      spaceId: property.spaces[0].id,
      leaseKind: "residential",
      contractStartsOn: start,
      contractEndsOn: end,
      occupancyStartsOn: start,
      initialTerm: {
        baseRentMinor: 100000,
        currencyCode: "USD",
        paymentFrequency: "monthly",
        paymentDueDay: 1,
        agreedSecurityDepositMinor: 0,
      },
      participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
    });
    leaseIds.add(lease.id);
  }
  // Use the real paginated directory with eligible lease states for this picker test.
  await page.route("**/api/leases/directory?*", async (route) => {
    const response = await route.fetch();
    if (!response.ok()) return route.fulfill({ response });
    const directory = (await response.json()) as { items: { id: string; status: string }[] };
    await route.fulfill({
      response,
      json: {
        ...directory,
        items: directory.items.map((item) =>
          leaseIds.has(item.id) ? { ...item, status: "executed" } : item,
        ),
      },
    });
  });
  await page.goto("/maintenance?tab=concerns");
  const filters = page.getByRole("form", { name: "Owner concern filters" });
  await expect(
    filters.getByText(/Property ID|Owner identity ID|Concern Space ID|Concern Tenant ID/),
  ).toHaveCount(0);
  await filters
    .getByRole("combobox", { name: "Property", exact: true })
    .selectOption({ label: property.displayName });
  await expect(page).toHaveURL(new RegExp(`propertyId=${property.id}`));
  await filters.getByLabel("Owner", { exact: true }).fill(ownerName);
  await filters.getByRole("button", { name: ownerName, exact: true }).click();
  await expect(page).toHaveURL(new RegExp(`ownerId=${ownerId}`));
  await filters.getByRole("combobox", { name: "Concern type", exact: true }).selectOption("lease");
  const periods = filters.getByRole("combobox", { name: "Lease period", exact: true });
  await expect(periods.locator("option")).toHaveCount(26);
  const firstPage = await periods
    .locator("option")
    .evaluateAll((items) => items.map((item) => (item as HTMLOptionElement).value).filter(Boolean));
  expect(firstPage).toHaveLength(25);
  for (const theme of ["light", "dark"]) {
    await page.evaluate((value) => (document.documentElement.dataset.theme = value), theme);
    for (const width of [1280, 390]) {
      await page.setViewportSize({ width, height: 900 });
      expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(
        true,
      );
      await filters.screenshot({
        path: testInfo.outputPath(`concern-filters-${theme}-${width}.png`),
      });
    }
  }
  await page.evaluate(axe.source);
  expect(
    await page.evaluate(async () =>
      (
        await window.axe.run('form[aria-label="Owner concern filters"]', {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa"] },
        })
      ).violations.map((item) => item.id),
    ),
  ).toEqual([]);
  await page.setViewportSize({ width: 1280, height: 900 });
  await expect(page.locator(".shell--desktop")).toBeVisible();
  await expect(periods).not.toContainText("2027-02-01 – 2027-03-01");
  await filters.getByRole("button", { name: "More lease periods", exact: true }).click();
  await expect(periods.locator("option")).toHaveCount(2);
  const last = await periods.locator("option").last().getAttribute("value");
  expect(new Set([...firstPage, last])).toEqual(leaseIds);
  await periods.selectOption(last);
  await expect(page).toHaveURL(new RegExp(`leaseId=${last}`));
  await filters.getByText("More filters", { exact: true }).click();
  await filters.getByRole("combobox", { name: "Tenant", exact: true }).selectOption(tenant.id);
  await expect(page).toHaveURL(new RegExp(`tenantPartyId=${tenant.id}`));
  await page.reload();
  await expect(filters.getByLabel("Owner", { exact: true })).toHaveValue(ownerName);
  await expect(filters.getByRole("combobox", { name: "Tenant", exact: true })).toHaveValue(
    tenant.id,
  );
  await expect(periods).toHaveValue(last!);
  await expect(
    filters.getByRole("button", { name: /^Clear (property|owner|tenant)$/ }),
  ).toHaveCount(0);
  await filters.getByRole("combobox", { name: "Tenant", exact: true }).selectOption("");
  await expect(page).not.toHaveURL(/tenantPartyId=/);
  await expect(periods).toHaveValue(last!);
  const overviewRoute = `**/api/operator/owners/${ownerId}/overview?*`;
  await page.route(overviewRoute, (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: { code: "temporary", message: "Lease choices unavailable" } }),
    }),
  );
  await page.reload();
  await expect(
    filters.getByText("Lease periods are unavailable. Try again.", { exact: true }),
  ).toBeVisible();
  await filters.getByRole("combobox", { name: "Status", exact: true }).selectOption("open");
  await expect(page).toHaveURL(new RegExp(`leaseId=${last}`));
  await page.unroute(overviewRoute);
  await filters.getByRole("button", { name: "Retry lease periods", exact: true }).click();
  await expect(
    filters.getByText("Lease periods are unavailable. Try again.", { exact: true }),
  ).toHaveCount(0);
  await filters.getByLabel("Owner", { exact: true }).fill(other.ownerships[0].party!.displayName);
  await filters
    .getByRole("button", { name: other.ownerships[0].party!.displayName, exact: true })
    .click();
  await expect(page).not.toHaveURL(/leaseId=|tenantPartyId=/);
  await expect(filters.getByLabel("Property", { exact: true })).toHaveValue(property.id);
  await expect(periods.locator("option")).toHaveCount(1);
  await expect(
    filters.getByText("No matching lease periods on this page.", { exact: true }),
  ).toBeVisible();
  await filters.getByLabel("Owner", { exact: true }).fill("");
  await expect(page).not.toHaveURL(/ownerId=/);
  await expect(filters.getByLabel("Owner", { exact: true })).toHaveValue("");
  await expect(periods.locator("option")).toHaveCount(26);
  await filters.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(page).toHaveURL(/\/maintenance\?tab=concerns$/);
  await expect(filters.getByLabel("Property", { exact: true })).toHaveValue("");
  await expect(periods).toHaveCount(0);
});

test("Owner concern resolution preserves claim context and independent follow-up", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const value = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Owner asks about repairs",
    description: "Please explain timing",
    raisedAtUtc: property.asOf,
    priority: "high",
  });
  await openAction(page, "owner_concern.follow_up", value.id);
  await expect(page.locator(".selected-command-context")).toHaveText("Owner asks about repairs");
  await expect(page.getByText(/Choices are bounded|server validation decides/)).toHaveCount(0);
  await page.getByLabel("Title (required)").fill("Reply to Owner");
  await save(page, "Create concern follow-up");
  await page.goto(`/maintenance?record=concern&id=${value.id}`);
  await page
    .getByRole("combobox", { name: "Concern actions", exact: true })
    .selectOption("owner_concern.resolved");
  await expect(
    page.getByText("These related tasks stay open when you close the concern."),
  ).toBeVisible();
  await expect(page.getByText(/Summarize how you addressed the concern/)).toBeVisible();
  await page.getByRole("checkbox", { name: "I confirm this concern is resolved" }).check();
  await page
    .getByRole("textbox", { name: "How was this concern resolved?", exact: true })
    .fill("Explained repair timing");
  const before = await get<Schemas["ConcernResponse"]>(request, `/api/owner-concerns/${value.id}`);
  await post(request, `/api/owner-concerns/${value.id}/follow-ups`, {
    expectedRevision: before.revision,
    idempotencyKey: crypto.randomUUID(),
    title: "New follow-up opened elsewhere",
  });
  await page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]').click();
  await expect(page.getByRole("alert")).toContainText("Follow-up tasks changed.");
  await page.getByRole("button", { name: "Review latest concern", exact: true }).click();
  await page
    .getByRole("button", { name: "Keep my edits with this reviewed revision", exact: true })
    .click();
  await expect(
    page.getByRole("checkbox", { name: "I confirm this concern is resolved" }),
  ).not.toBeChecked();
  await expect(page.getByText("2 open tasks", { exact: false })).toBeVisible();
  await expect(
    page.getByRole("textbox", { name: "How was this concern resolved?", exact: true }),
  ).toHaveValue("Explained repair timing");
  await page.getByRole("checkbox", { name: "I confirm this concern is resolved" }).check();
  await save(page, "Resolve owner concern");
  const current = await get<Schemas["ConcernResponse"]>(request, `/api/owner-concerns/${value.id}`);
  expect(current.status).toBe("resolved");
  expect(current.followUpTasks[0].status).toBe("open");
  await page
    .getByRole("link", {
      name: /^(Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
    })
    .click();
  await expect(page.getByRole("link", { name: "Owner context" })).toBeVisible();
  await page
    .getByRole("combobox", { name: "Concern actions", exact: true })
    .selectOption("owner_concern.open");
  await page.getByRole("checkbox", { name: "I confirm this concern should be reopened" }).check();
  await page
    .getByRole("textbox", { name: "Reason for reopening", exact: true })
    .fill("Owner asked for a second update");
  await save(page, "Reopen owner concern");
  await expect(
    page.getByText("Reason for reopening: Owner asked for a second update"),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to owner concern", exact: true }).click();
  await page.getByText("History", { exact: true }).click();
  await expect(
    page.locator(".property-history-reason").filter({ hasText: "Owner asked for a second update" }),
  ).toBeVisible();
  await expect(
    page.locator(".property-history-reason").filter({ hasText: "Explained repair timing" }),
  ).toBeVisible();
});

test("Work directory failures remain unavailable while Task summary can succeed", async ({
  page,
  request,
}) => {
  const created = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
    title: `Due reminder summary ${crypto.randomUUID()}`,
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await post(request, `/api/tasks/${created.id}/reminders`, {
    expectedRevision: created.revision,
    idempotencyKey: crypto.randomUUID(),
    remindAtUtc: new Date(Date.now() - 60000).toISOString(),
  });
  await page.route("**/api/tasks?*", (route) =>
    route.fulfill({
      status: 503,
      contentType: "application/json",
      body: JSON.stringify({ detail: { code: "temporary", message: "Directory busy" } }),
    }),
  );
  const loadedSummary = page.waitForResponse(
    (response) => new URL(response.url()).pathname === "/api/tasks/due-reminders",
  );
  await page.goto("/tasks");
  const response = await loadedSummary;
  expect(response.ok(), await response.text()).toBe(true);
  const summary = (await response.json()) as Schemas["TaskReminderPage"];
  await expect(page.getByRole("alert")).toContainText("Directory busy");
  await expect(
    page
      .getByRole("region", { name: "Due reminders", exact: true })
      .getByRole("heading", { name: `Due reminders (${summary.matchingTotal})`, exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("No matching recorded items on this page.", { exact: false }),
  ).not.toBeVisible();
});

test("Lost lifecycle response reconciles original receipt without another transition", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  let writes = 0;
  await page.route(`**/api/maintenance-issues/${f.issue.id}/resolve`, async (route) => {
    writes++;
    await route.fetch();
    await route.abort("failed");
  });
  await openAction(page, "maintenance.issue.resolve", f.issue.id);
  await page.getByLabel("I confirm this action").check();
  await page.getByLabel("Reason (required)").fill("Repair reviewed and accepted");
  await page.getByRole("button", { name: "Resolve issue", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission" })).toBeVisible();
  await page.getByRole("button", { name: "Check submission" }).click();
  await expect(
    page.getByRole("heading", { name: "Resolve maintenance issue — complete", exact: true }),
  ).toBeVisible();
  expect(writes).toBe(1);
  expect(
    (await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${f.issue.id}`))
      .revision,
  ).toBe(f.issue.revision + 1);
});

test("Child from another issue cannot be mutated through a forged context", async ({
  page,
  request,
}) => {
  const a = await issue(request),
    b = await issue(request);
  const appointment = await post<Schemas["AppointmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${a.issue.id}/appointments`,
    {
      expectedRevision: a.issue.revision,
      idempotencyKey: crypto.randomUUID(),
      startsAtUtc: new Date(Date.now() + 3600000).toISOString(),
      endsAtUtc: new Date(Date.now() + 7200000).toISOString(),
      purpose: "Inspect",
    },
  );
  await openAction(page, "maintenance.appointment.finish", b.issue.id, appointment.id);
  await page.getByLabel("I confirm this lifecycle change").check();
  await page.getByRole("button", { name: "Finish appointment", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("does not belong");
  expect(
    (await get<Schemas["IssueResponse"]>(request, `/api/maintenance-issues/${a.issue.id}`))
      .appointments[0].status,
  ).toBe("scheduled");
});

test("Provider quotes, assignment and ending remain independent of paid expenses", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: { partyKind: "organization", displayName: `Slice53 plumber ${crypto.randomUUID()}` },
    officialIds: [{ documentType: "license", issuingCountry: "US", lastFour: "TEST" }],
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await openAction(page, "maintenance.quote.create", f.issue.id);
  await page.getByLabel("Provider (required)").selectOption(provider.party.id);
  await page.getByLabel("Label (required)").fill("Sink repair quote");
  await page.getByLabel("Scope summary (required)").fill("Repair leaking pipe");
  await page.getByLabel("Amount (USD) (required)").fill("100.00");
  await page.getByLabel("Received on (required)").fill(f.property.effectiveLocalDate);
  await page.getByText("Optional schedule and terms", { exact: true }).click();
  await page.getByLabel("Earliest work start on").first().fill(f.property.effectiveLocalDate);
  await expect(
    page.getByRole("button", { name: "Record provider quote", exact: true }),
  ).toBeDisabled();
  await page.getByLabel("Estimated work finish on").first().fill(f.property.effectiveLocalDate);
  await save(page, "Record provider quote");
  const quoted = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  const comparison = page.getByRole("region", { name: "Quote comparison", exact: true });
  await expect(comparison.getByRole("table")).toBeVisible();
  await expect(comparison).toContainText("USD 100.00");
  await comparison.getByRole("link", { name: "Assign this quote", exact: true }).click();
  await expect(page.getByLabel("Provider (required)")).toHaveValue(provider.party.id);
  await expect(page.getByRole("combobox", { name: "Quote", exact: true })).toHaveValue(
    quoted.quotes[0].id,
  );
  await expect(page.getByLabel("Assign without a quote", { exact: true })).toHaveCount(0);
  await expect(page.getByText("About this action", { exact: true })).toHaveCount(0);
  await save(page, "Assign provider");
  const assigned = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(assigned.expenseLinks).toHaveLength(0);
  expect(assigned.status).toBe("open");
  const quote = assigned.quotes[0];
  const rejectedWithdrawal = await request.post(`/api/maintenance-quotes/${quote.id}/withdraw`, {
    data: {
      reason: "Revised offer received",
      confirmed: true,
      expectedRevision: assigned.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(rejectedWithdrawal.status()).toBe(409);
  expect(await rejectedWithdrawal.json()).toMatchObject({ detail: { code: "quote_assigned" } });
  const stillAssigned = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(stillAssigned.quotes[0].withdrawnAt).toBeNull();
  expect(stillAssigned.assignments[0].endedAt).toBeNull();
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(
    page
      .getByRole("region", { name: "Provider assignments", exact: true })
      .locator(".issue-child-card")
      .getByRole("heading", { name: provider.party.displayName, exact: true }),
  ).toBeVisible();
  await openAction(page, "maintenance.assignment.end", f.issue.id, assigned.assignments[0].id);
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Engagement ended");
  await save(page, "End provider assignment");
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.assignments[0].endedAt).not.toBeNull();
  expect(after.status).toBe("open");
  await openAction(page, "maintenance.quote.withdraw", f.issue.id, quoted.quotes[0].id);
  await page.getByLabel("Reason (required)").fill("Revised offer received");
  await page.getByRole("checkbox", { name: "I confirm this action", exact: true }).check();
  await save(page, "Withdraw quote");
  const withdrawn = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(withdrawn.quotes[0].withdrawnAt).not.toBeNull();
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("link", { name: "Replace withdrawn quote", exact: true }).click();
  await expect(page.getByLabel("Provider (required)")).toHaveValue(provider.party.id);
  await page.getByText("Optional schedule and terms", { exact: true }).click();
  await expect(page.getByLabel("Earliest work start on").first()).toHaveValue(
    f.property.effectiveLocalDate,
  );
  await page.getByLabel("Amount (USD) (required)").fill("110.00");
  await save(page, "Record provider quote");
  const replaced = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(replaced.quotes).toHaveLength(2);
  expect(
    replaced.quotes.find((item) => item.replacesQuoteId === quoted.quotes[0].id)
      ?.earliestWorkStartOn,
  ).toBe(f.property.effectiveLocalDate);
});

test("avoided Provider direct assignment and lost-response reassignment preserve one current engagement", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const avoided = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    party: { partyKind: "organization", displayName: `Avoided worker ${crypto.randomUUID()}` },
    officialIds: [{ documentType: "license", issuingCountry: "US", lastFour: "TEST" }],
    selectionStatus: "avoid",
    selectionReason: "Provider-owned confidential context",
  });
  const alternate = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    party: { partyKind: "organization", displayName: `Alternate worker ${crypto.randomUUID()}` },
    officialIds: [{ documentType: "license", issuingCountry: "US", lastFour: "TEST" }],
  });
  await openAction(page, "maintenance.assignment.create", f.issue.id);
  await expect(page.getByLabel("Assign without a quote", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Previous assignment", { exact: true })).toHaveCount(0);
  await expect(page.getByLabel("Assign this provider anyway", { exact: true })).toHaveCount(0);
  await page.getByLabel("Provider (required)").selectOption(avoided.party.id);
  await expect(page.getByRole("region", { name: "Assign a provider marked Avoid" })).toBeVisible();
  await page
    .getByRole("textbox", { name: "Why did you choose this provider? (required)", exact: true })
    .fill("Emergency work with known Provider");
  await page.getByLabel("Assign this provider anyway", { exact: true }).check();
  await page
    .getByRole("textbox", { name: "Why are you making an exception?", exact: true })
    .fill("Explicit exception for this issue only");
  await save(page, "Assign provider");
  const assigned = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(assigned.assignments[0].providerSelectionStatusSnapshot).toBe("avoid");
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("button", { name: "Reassign provider", exact: true }).click();
  await page.getByLabel("Provider (required)").selectOption(alternate.party.id);
  await expect(page.getByLabel("Assign this provider anyway", { exact: true })).toHaveCount(0);
  await page
    .getByRole("textbox", { name: "Why did you choose this provider? (required)", exact: true })
    .fill("Confirmed alternate scope");
  await page.getByLabel("End the current assignment", { exact: true }).check();
  await page
    .getByRole("textbox", { name: "Why are you replacing this assignment?", exact: true })
    .fill("Engaged alternate Provider");
  let calls = 0;
  await page.route(`**/api/maintenance-issues/${f.issue.id}/assignments`, async (route) => {
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Assign provider", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Provider assignment saved", exact: true }),
  ).toBeVisible();
  const current = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(calls).toBe(1);
  expect(current.assignments).toHaveLength(2);
  expect(current.assignments.filter((item) => !item.endedAt)).toHaveLength(1);
  expect(current.assignments.find((item) => !item.endedAt)?.replacesAssignmentId).toBe(
    assigned.assignments[0].id,
  );
  expect(current.status).toBe("open");
  expect(current.expenseLinks).toHaveLength(0);
  expect(current.tasks).toHaveLength(0);
});

test("Owner concern intake from a conversation preserves the source and narrative", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const ownerId = property.ownerships[0].partyId!;
  const conversation = await post<Schemas["CommunicationReceiptResponse"]>(
    request,
    "/api/communications",
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      direction: "inbound",
      channel: "phone",
      subject: "Owner called about the rental",
      body: "Original conversation",
      record: true,
      participants: [{ partyId: ownerId, role: "sender" }],
      links: [{ entityType: "space", entityId: property.spaces[0].id }],
    },
  );
  await page.goto(`/conversations?record=communication&id=${conversation.id}`);
  await page.getByRole("link", { name: "Record owner concern", exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Property (required)", exact: true }),
  ).toHaveValue(property.id);
  await expect(page.getByRole("combobox", { name: "Owner (required)", exact: true })).toHaveValue(
    ownerId,
  );
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("lease");
  await expect(
    page.getByRole("combobox", { name: "Lease period (required)", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("textbox", { name: "Summary (required)", exact: true })
    .fill("Question from phone call");
  await page
    .getByRole("textbox", { name: "Description (required)", exact: true })
    .fill("Please review the rental.");
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("general_rental");
  await expect(
    page.getByRole("textbox", { name: "Description (required)", exact: true }),
  ).toHaveValue("Please review the rental.");
  await expect(
    page.getByRole("combobox", { name: "Lease period (required)", exact: true }),
  ).toHaveCount(0);
  await page.getByText("Follow-up and additional context", { exact: true }).click();
  await expect(
    page.getByRole("combobox", { name: "Originating conversation (optional)", exact: true }),
  ).toHaveValue(conversation.id);
  await save(page, "Record owner concern");
  await expect(page.getByRole("heading", { name: "Owner concern recorded" })).toBeVisible();
  await page.getByRole("link", { name: "Back to owner concern", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Originating conversation", exact: true }),
  ).toHaveAttribute("href", `/conversations?record=communication&id=${conversation.id}`);
});

test("Owner concerns queue combines active, waiting, search and closed views", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const create = async (summary: string) => {
    const data = {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      ownerPartyId: property.ownerships[0].partyId,
      propertyId: property.id,
      concernType: "general_rental",
      summary,
      description: "Queue test concern",
    };
    const initial = await request.post("/api/owner-concerns", { data });
    if (initial.ok()) return (await initial.json()) as Schemas["ConcernMutationResponse"];
    expect(initial.status()).toBe(409);
    const review = (await initial.json()) as { detail: { code: string; reviewToken: string } };
    expect(review.detail.code).toBe("duplicate_review_required");
    return post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
      ...data,
      duplicateConfirmed: true,
      duplicateReviewToken: review.detail.reviewToken,
      duplicateReason: "Distinct queue fixtures",
    });
  };
  const waiting = await create("Waiting for painter");
  const closed = await create("Closed lighting inquiry");
  await create("Review window quote");
  await post(request, `/api/owner-concerns/${closed.id}/dismiss`, {
    expectedRevision: closed.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    summary: "Owner withdrew the request",
  });
  const followUp = await post<Schemas["ConcernMutationResponse"]>(
    request,
    `/api/owner-concerns/${waiting.id}/follow-ups`,
    {
      expectedRevision: waiting.revision,
      idempotencyKey: crypto.randomUUID(),
      title: "Call painter",
      priority: "normal",
    },
  );
  await openAction(page, "task.waiting.set", followUp.followUpTask!.id);
  await page.getByLabel("Waiting for type").selectOption("organization");
  await page.getByLabel(/Who or what/).fill("Painter");
  await save(page, "Set waiting context");
  const taskHref = `/tasks?record=task&id=${followUp.followUpTask!.id}`;
  await page.goto(`/home/collections/waiting?propertyId=${property.id}`);
  await expect(
    page.getByRole("link", { name: "View follow-up task", exact: true }),
  ).toHaveAttribute("href", taskHref);
  await page.goto(`/maintenance?tab=concerns&propertyId=${property.id}`);
  await expect(page.getByRole("link", { name: /Waiting for painter/ })).toBeVisible();
  await expect(page.getByText(/Call painter · No due date/)).toBeVisible();
  await expect(
    page.getByRole("link", { name: "View follow-up task", exact: true }),
  ).toHaveAttribute("href", taskHref);
  await expect(page.getByRole("link", { name: /Closed lighting inquiry/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Show", exact: true }).selectOption("waiting");
  await expect(page.getByRole("link", { name: /Waiting for painter/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Review window quote/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Show", exact: true }).selectOption("needs_action");
  await expect(page.getByRole("link", { name: /Review window quote/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Waiting for painter/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Show", exact: true }).selectOption("all");
  await page.getByLabel("Search concern subjects").fill("lighting");
  await expect(page.getByRole("link", { name: /Closed lighting inquiry/ })).toBeVisible();
  await expect(page.getByRole("link", { name: /Review window quote/ })).toHaveCount(0);
});

async function chooseConcernProperty(page: Page, name: string) {
  await page
    .getByRole("combobox", { name: "Property (required)", exact: true })
    .selectOption({ label: name });
}

test("Owner concern create and edit use effective relationship validation", async ({
  page,
  request,
}, testInfo) => {
  const property = await home(request);
  await page.goto("/maintenance?workflow=owner_concern.create");
  await chooseConcernProperty(page, property.displayName);
  await page
    .getByRole("combobox", { name: "Owner (required)", exact: true })
    .selectOption(property.ownerships[0].partyId);
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("general_rental");
  await page.getByLabel("Summary (required)").fill("Owner requests an update");
  await page.getByLabel("Description (required)").fill("Manual owner request");
  await expect(
    page.getByLabel("Raised at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await expect(page.getByRole("combobox", { name: "Owner (required)", exact: true })).toHaveValue(
    property.ownerships[0].partyId!,
  );
  await expect(
    page.getByText(/record limits|server checks|up to 25 matching identities/i),
  ).toHaveCount(0);
  await checkCreateLayout(page, testInfo, "concern-create");
  await save(page, "Record owner concern");
  const id = new URL(
    (await page
      .getByRole("link", {
        name: /^(Open current work record|Back to (task|maintenance issue|conversation|owner concern))$/,
      })
      .getAttribute("href"))!,
    "http://local",
  ).searchParams.get("id")!;
  await openAction(page, "owner_concern.patch", id);
  await expect(page.locator(".selected-command-context")).toHaveText("Owner requests an update");
  await expect(page.getByRole("region", { name: "Owner concern review" })).toHaveCount(0);
  await expect(page.getByText(/Choices are bounded|server validation decides/)).toHaveCount(0);
  await page.getByRole("textbox", { name: "Summary", exact: true }).fill("Updated owner request");
  await save(page, "Edit owner concern");
  expect(
    (await get<Schemas["ConcernResponse"]>(request, `/api/owner-concerns/${id}`)).summary,
  ).toBe("Updated owner request");
  await page.route(`**/api/owner-concerns/${id}`, async (route) => {
    const response = await route.fetch();
    const body = (await response.json()) as Schemas["ConcernResponse"] & {
      currentSourceState: Schemas["CurrentSourceState"] & { internalDiagnostic?: string };
    };
    body.currentSourceState.internalDiagnostic = "do-not-show-source-internals";
    await route.fulfill({ response, json: body });
  });
  await page.goto(`/maintenance?record=concern&id=${id}`);
  await expect(page.locator(".concern-detail-panel")).toContainText("Manual owner request");
  await expect(page.locator(".concern-detail-panel")).not.toContainText("Revision");
  await expect(page.locator(".concern-detail-panel dt", { hasText: /^Recorded$/ })).toBeVisible();
  await page.getByText("Current property and lease information", { exact: true }).click();
  await expect(page.getByRole("region", { name: "Work record", exact: true })).not.toContainText(
    "do-not-show-source-internals",
  );
});

test("Owner concern duplicate review requires an independent reason and never merges", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const other = await home(request);
  await post(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: other.ownerships[0].partyId,
    propertyId: other.id,
    concernType: "general_rental",
    summary: "Other property's matching concern",
    description: "A separate recorded context",
  });
  const original = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Original rental concern",
    description: "Original claim",
    raisedAtUtc: property.asOf,
  });
  await page.goto("/maintenance?workflow=owner_concern.create");
  await chooseConcernProperty(page, property.displayName);
  await page
    .getByRole("combobox", { name: "Owner (required)", exact: true })
    .selectOption(property.ownerships[0].partyId);
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("general_rental");
  await page.getByLabel("Summary (required)").fill("Independent owner request");
  await page.getByLabel("Description (required)").fill("A distinct rental question");
  await expect(
    page.getByLabel("Raised at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Record owner concern", exact: true }).click();
  await expect(
    page.getByRole("region", { name: "Possible duplicate concerns", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Original rental concern", exact: true }),
  ).toHaveAttribute("href", `/maintenance?record=concern&id=${original.id}`);
  const duplicateLink = page.getByRole("link", { name: "Original rental concern", exact: true });
  await duplicateLink.click();
  const saveAndLeave = page.getByRole("button", { name: "Save and leave", exact: true });
  if (await saveAndLeave.isVisible()) await saveAndLeave.click();
  await expect(page).toHaveURL(new RegExp(original.id));
  await page.getByRole("link", { name: "← Back to Record owner concern", exact: true }).click();
  await expect(page).toHaveURL(/workflow=owner_concern.create&resume=/);
  await expect(page.getByRole("textbox", { name: "Summary (required)" })).toHaveValue(
    "Independent owner request",
  );
  await expect(duplicateLink).toBeFocused();
  await page.getByRole("button", { name: "Keep as a separate concern", exact: true }).click();
  await page.getByRole("checkbox", { name: "Duplicate confirmed", exact: true }).check();
  await expect(
    page.getByRole("button", { name: "Record owner concern", exact: true }),
  ).toBeDisabled();
  await page
    .getByRole("textbox", { name: "Duplicate reason", exact: true })
    .fill("Separate question, not a correction of the original");
  await chooseConcernProperty(page, other.displayName);
  await expect(page.getByRole("region", { name: "Possible duplicate concerns" })).toHaveCount(0);
  await expect(page.getByRole("checkbox", { name: "Duplicate confirmed" })).toHaveCount(0);
  await page.getByRole("button", { name: "Record owner concern", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Other property's matching concern", exact: true }),
  ).toBeVisible();
  await expect(duplicateLink).toHaveCount(0);
  await chooseConcernProperty(page, property.displayName);
  await page.getByRole("button", { name: "Record owner concern", exact: true }).click();
  await expect(duplicateLink).toBeVisible();
  await page.getByRole("button", { name: "Keep as a separate concern", exact: true }).click();
  await expect(page.getByRole("checkbox", { name: "Duplicate confirmed" })).not.toBeChecked();
  await expect(page.getByRole("textbox", { name: "Duplicate reason" })).toHaveValue("");
  await page.getByRole("checkbox", { name: "Duplicate confirmed" }).check();
  await page.getByRole("textbox", { name: "Duplicate reason" }).fill("Distinct request");
  await save(page, "Record owner concern");
  const current = await get<Schemas["ConcernPage"]>(
    request,
    `/api/owner-concerns?propertyId=${property.id}`,
  );
  expect(current.items).toHaveLength(2);
  expect(current.items.find((item) => item.id === original.id)?.summary).toBe(
    "Original rental concern",
  );
});

test("Server-timed concerns cannot claim a former owner through backdated confirmation", async ({
  page,
  request,
}) => {
  const property = await post<Schemas["PropertyMutationResponse"]>(
    request,
    "/__test__/historical-owner",
    {},
  );
  const ownerId = property.ownerships[0].partyId!;
  const today = new Intl.DateTimeFormat("en-CA", {
    timeZone: "America/Los_Angeles",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date());
  const ended = await request.put(`/api/properties/${property.id}/ownerships`, {
    data: {
      expectedPropertyRevision: property.propertyRevision,
      idempotencyKey: crypto.randomUUID(),
      effectiveOn: today,
      ownerships: [{ ownerKind: "local_operator" }],
    },
  });
  expect(ended.ok(), await ended.text()).toBe(true);
  await page.goto(
    `/maintenance?workflow=owner_concern.create&ownerId=${ownerId}&propertyId=${property.id}`,
  );
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("general_rental");
  await page.getByLabel("Summary (required)").fill("Historical Owner question");
  await page.getByLabel("Description (required)").fill("Backdated client-owner context");
  await expect(page.getByText(/This property has no current client owner/)).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Record owner concern", exact: true }),
  ).toBeDisabled();
  const concerns = await get<Schemas["ConcernPage"]>(
    request,
    `/api/owner-concerns?propertyId=${property.id}`,
  );
  expect(concerns.items).toHaveLength(0);
});

test("Vacancy concern requires a matching Space and retains observed status rather than changing it", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const before = await get<Schemas["SpaceStatusResponse"]>(
    request,
    `/api/spaces/${property.spaces[0].id}/status`,
  );
  await page.goto("/maintenance?workflow=owner_concern.create");
  await chooseConcernProperty(page, property.displayName);
  await page
    .getByRole("combobox", { name: "Owner (required)", exact: true })
    .selectOption(property.ownerships[0].partyId);
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("vacancy");
  await page.getByLabel("Summary (required)").fill("Owner asks about vacancy");
  await page.getByLabel("Description (required)").fill("Current vacancy context only");
  await expect(
    page.getByLabel("Raised at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("combobox", { name: "Home, unit or suite (required)", exact: true }),
  ).toHaveValue(property.spaces[0].id);
  await save(page, "Record owner concern");
  const after = await get<Schemas["SpaceStatusResponse"]>(
    request,
    `/api/spaces/${property.spaces[0].id}/status`,
  );
  expect(after.revision).toBe(before.revision);
  expect(after.currentOccupancy).toEqual(before.currentOccupancy);
  expect(after.availability).toEqual(before.availability);
});

test("Dismissed Owner concern target correction preserves its predecessor and original result", async ({
  page,
  request,
}) => {
  const property = await home(request),
    correctedProperty = await home(request);
  const original = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Wrong property selected",
    description: "Rental context correction",
    raisedAtUtc: property.asOf,
  });
  await openAction(page, "owner_concern.dismissed", original.id);
  await page.getByRole("checkbox", { name: "I confirm this concern should be dismissed" }).check();
  await page
    .getByRole("textbox", { name: "Reason for dismissal", exact: true })
    .fill("Incorrect target; retained rather than erased");
  await save(page, "Dismiss owner concern");
  await page.goto(`/maintenance?record=concern&id=${original.id}`);
  await page.getByRole("link", { name: "Correct dismissed concern context", exact: true }).click();
  await expect(page.getByLabel("Summary (required)")).toHaveValue("Wrong property selected");
  await expect(page.getByText(/The dismissed concern stays in history/)).toBeVisible();
  await page.getByLabel("Correction reason").fill("The owner meant the other property");
  await page.getByRole("button", { name: "Record owner concern", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("The concern context is unchanged.");
  await chooseConcernProperty(page, correctedProperty.displayName);
  await page
    .getByRole("combobox", { name: "Owner (required)", exact: true })
    .selectOption(correctedProperty.ownerships[0].partyId);
  await expect(
    page.getByLabel("Raised at (include time-zone offset) (required)", { exact: true }),
  ).toHaveCount(0);
  await page.getByLabel("Summary (required)").fill("Correct property selected");
  await expect(page.getByLabel("Correction reason")).toHaveValue(
    "The owner meant the other property",
  );
  await save(page, "Record owner concern");
  const current = await get<Schemas["ConcernResponse"]>(
    request,
    `/api/owner-concerns/${original.id}`,
  );
  expect(current.status).toBe("dismissed");
  expect(current.successor?.summary).toBe("Correct property selected");
  await page.goto(`/maintenance?record=concern&id=${original.id}`);
  await expect(
    page.getByRole("link", { name: "Correct dismissed concern context", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "View replacement concern", exact: true }),
  ).toBeVisible();
  await expect(page.getByRole("combobox", { name: "Concern actions", exact: true })).toHaveCount(0);
  const reopen = await request.post(`/api/owner-concerns/${original.id}/reopen`, {
    data: {
      expectedRevision: current.revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
      summary: "Try reopening the replaced concern",
    },
  });
  expect(reopen.status()).toBe(409);
});

test("Lost concern follow-up recovers one Task while recorded conversation history remains independent", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Owner discussion",
    description: "Follow up on context",
    raisedAtUtc: property.asOf,
  });
  await openAction(page, "owner_concern.follow_up", concern.id);
  await page.getByLabel("Title (required)").fill("Respond to concern");
  let calls = 0;
  await page.route(`**/api/owner-concerns/${concern.id}/follow-ups`, async (route) => {
    calls++;
    await route.fetch();
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Create concern follow-up", exact: true }).click();
  await page.getByRole("button", { name: "Check submission", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(calls).toBe(1);
  const conversation = await post<Schemas["CommunicationReceiptResponse"]>(
    request,
    "/api/communications",
    {
      direction: "inbound",
      channel: "phone",
      subject: "Owner context call",
      body: "Recorded rental discussion",
      occurredAtUtc: property.asOf,
      occurredTimezone: "America/Los_Angeles",
      record: true,
      participants: [{ partyId: property.ownerships[0].partyId, role: "sender" }],
      links: [{ entityType: "owner_concern", entityId: concern.id }],
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const current = await get<Schemas["ConcernResponse"]>(
    request,
    `/api/owner-concerns/${concern.id}`,
  );
  expect(current.status).toBe("open");
  expect(current.revision).toBe(2);
  expect(current.followUpTasks).toHaveLength(1);
  await expect(page.getByRole("heading", { name: "Follow-up task created" })).toBeVisible();
  await expect(page.getByRole("link", { name: "View task", exact: true })).toHaveAttribute(
    "href",
    `/tasks?record=task&id=${current.followUpTasks[0].id}`,
  );
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  const linkedConversation = page
    .getByRole("region", { name: "Linked conversations", exact: true })
    .getByRole("link", { name: "Owner context call", exact: true });
  await expect(linkedConversation.locator("..").locator(".record-pill")).toHaveText("Recorded");
  await linkedConversation.click();
  await expect(page).toHaveURL(new RegExp(conversation.id));
});

test("Task start, cancellation, reopening and deletion require explicit independent commands", async ({
  page,
  request,
}) => {
  const original = await task(request);
  for (const action of ["start", "cancel", "reopen", "delete"]) {
    await openAction(page, `task.${action}`, original.id);
    await expect(page.locator(".selected-command-context")).toHaveText(original.title);
    await expect(page.getByText(/Choices are bounded|Review the displayed record/)).toHaveCount(0);
    if (action !== "start") await page.getByRole("checkbox", { name: /confirm/i }).check();
    await save(page, `${action[0].toUpperCase()}${action.slice(1)} task`);
  }
  const deleted = await request.get(`/api/tasks/${original.id}`);
  expect(deleted.status()).toBe(404);
});

test("Evidence attachment is a separate command and unavailable data cannot be opened", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await page.goto(
    `/money?workflow=file.upload&entityType=maintenance_issue&entityId=${f.issue.id}`,
  );
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "leak.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Photographic observation described here"),
  });
  await save(page, "Attach supporting evidence");
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.files[0].available).toBe(true);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("link", { name: "Review evidence metadata: leak.txt" }).click();
  await expect(page.getByRole("link", { name: "Download leak.txt" })).toBeVisible();
  await page.route(`**/api/files/${after.files[0].fileId}`, async (route) => {
    const response = await route.fetch();
    const metadata = (await response.json()) as Schemas["FileMetadataResponse"];
    await route.fulfill({ response, json: { ...metadata, storageState: "missing" } });
  });
  await page.reload();
  await expect(page.getByText("Content unavailable; opening disabled.")).toBeVisible();
  await expect(page.getByRole("link", { name: "Download leak.txt" })).not.toBeVisible();
  await page.unroute(`**/api/files/${after.files[0].fileId}`);
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("link", { name: "Archive evidence association", exact: true }).click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Unrelated attachment; retain original history");
  await page.getByRole("button", { name: "Archive evidence link", exact: true }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  const retained = await get<Schemas["FileMetadataResponse"]>(
    request,
    `/api/files/${after.files[0].fileId}`,
  );
  expect(retained.links[0].archivedAt).toBeTruthy();
  expect(retained.links[0].archiveReason).toBe("Unrelated attachment; retain original history");
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await expect(page.getByRole("link", { name: "Review evidence metadata: leak.txt" })).toHaveCount(
    0,
  );
});

test("Work paging is bounded without per-row HTTP detail requests", async ({ page, request }) => {
  const original = await task(request);
  let details = 0;
  page.on("request", (req) => {
    if (/\/api\/tasks\/[0-9a-f-]{36}(?:\?|$)/.test(req.url())) details++;
  });
  await page.goto("/tasks");
  await expect(page.getByRole("region", { name: "Work directory" })).toContainText(original.title);
  expect(details).toBe(0);
});

test("Task pages preserve contextual membership without gaps or duplicate records", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const ids = new Set<string>();
  for (let index = 0; index < 26; index++) {
    const item = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
      title: `Context task ${index}`,
      relatedEntityType: "maintenance_issue",
      relatedEntityId: f.issue.id,
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
    });
    ids.add(item.id);
  }
  await page.goto(`/tasks?entityType=maintenance_issue&entityId=${f.issue.id}`);
  const directory = page.getByRole("region", { name: "Work directory" });
  await expect(directory.getByRole("link", { name: /^Context task / })).toHaveCount(25);
  const seen = new Set(
    await directory
      .getByRole("link", { name: /^Context task / })
      .evaluateAll((links) =>
        links.map((link) => new URL((link as HTMLAnchorElement).href).searchParams.get("id")!),
      ),
  );
  await directory.getByRole("button", { name: "Next tasks" }).click();
  await expect(directory.getByRole("link", { name: /^Context task / })).toHaveCount(1);
  const last = new URL(
    (await directory.getByRole("link", { name: /^Context task / }).getAttribute("href"))!,
    "http://local",
  ).searchParams.get("id")!;
  expect(seen.has(last)).toBe(false);
  seen.add(last);
  expect(seen).toEqual(ids);
});

test("Appointment cancellation requires a reason and does not cancel its issue", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const appointment = await post<Schemas["AppointmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/appointments`,
    {
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
      startsAtUtc: new Date(Date.now() + 3600000).toISOString(),
      endsAtUtc: new Date(Date.now() + 7200000).toISOString(),
      purpose: "Inspect",
    },
  );
  await openAction(page, "maintenance.appointment.finish", f.issue.id, appointment.id);
  await page.getByLabel("Cancelled", { exact: true }).check();
  await page.getByLabel("I confirm this lifecycle change").check();
  await page.getByRole("button", { name: "Finish appointment", exact: true }).click();
  await expect(page.getByRole("alert")).toContainText("Cancellation requires a reason");
  await page
    .getByLabel("Cancellation reason (required)", { exact: true })
    .fill("Access unavailable");
  await save(page, "Finish appointment");
  const after = await get<Schemas["IssueResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}`,
  );
  expect(after.status).toBe("open");
  expect(after.appointments[0].status).toBe("cancelled");
});

test("Narrow Task actions are keyboard accessible without hiding their deadline", async ({
  page,
  request,
}) => {
  const value = await task(request);
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/tasks?record=task&id=${value.id}`);
  const localDeadline = await page.evaluate((instant) => {
    const formatter = new Intl.DateTimeFormat(undefined, {
      dateStyle: "medium",
      timeStyle: "short",
    });
    return `${formatter.format(new Date(instant))} · ${formatter.resolvedOptions().timeZone}`;
  }, value.dueAtUtc!);
  const details = page.getByRole("region", { name: "Task details", exact: true });
  const deadline = details.locator(".task-deadline strong");
  await expect(deadline).toHaveText(localDeadline);
  await expect(deadline).toBeVisible();
  await expect(details).not.toContainText(value.dueAtUtc!);
  await page.getByRole("button", { name: "Mark as waiting", exact: true }).focus();
  await expect(deadline).toHaveText(localDeadline);
  await page.keyboard.press("Enter");
  await expect(page.getByRole("heading", { name: "Set waiting context" })).toBeVisible();
  await expect(page.getByLabel(/Who or what/)).toBeEnabled();
});

test("Task deletion evicts detail and reminder queries before refreshing the directory", async ({
  page,
  request,
}) => {
  const original = await task(request);
  await page.goto(`/tasks/${original.id}`);
  const detail = `/api/tasks/${original.id}`;
  const reminders = `${detail}/reminders`;
  await page.getByRole("button", { name: "Delete", exact: true }).click();
  const rereads: string[] = [];
  let deleted = false;
  page.on("response", (response) => {
    if (
      response.request().method() === "DELETE" &&
      new URL(response.url()).pathname === detail &&
      response.ok()
    ) {
      deleted = true;
    }
  });
  page.on("request", (request) => {
    const path = new URL(request.url()).pathname;
    if (deleted && request.method() === "GET" && (path === detail || path === reminders))
      rereads.push(path);
  });
  await page.getByRole("checkbox", { name: "I confirm this action" }).check();
  await page.getByRole("button", { name: "Delete task", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Delete task — complete" })).toBeVisible();
  await page.getByRole("link", { name: "Back to Tasks", exact: true }).click();
  await expect(page).toHaveURL(/\/tasks$/);
  await expect(page.getByText(original.title, { exact: true })).toHaveCount(0);
  expect(deleted).toBe(true);
  expect(rereads).toEqual([]);
});

test("Lost Task deletion can resume and reconcile after its source is unavailable", async ({
  page,
  request,
}) => {
  const original = await task(request);
  let writes = 0;
  await page.route(`**/api/tasks/${original.id}`, async (route) => {
    if (route.request().method() !== "DELETE") return route.continue();
    writes++;
    await route.fetch();
    await route.abort("failed");
  });
  await openAction(page, "task.delete", original.id);
  await page.getByRole("checkbox", { name: "I confirm this action" }).check();
  await page.getByRole("button", { name: "Delete task", exact: true }).click();
  await expect(page.getByRole("button", { name: "Check submission" })).toBeVisible();
  const recoveries = await get<Schemas["RecoveryPage"]>(
    request,
    "/api/operator/recovery?limit=100",
  );
  const saved = recoveries.items.find(
    (item) => item.formKey === "task.delete" && item.sourceId === original.id,
  )!;
  expect(saved).toBeDefined();
  await page.goto(`/tasks?workflow=task.delete&target=${original.id}&resume=${saved.id}`);
  await expect(page.getByRole("alert")).toContainText("Current source unavailable");
  await page.getByRole("button", { name: "Check submission" }).click();
  await expect(
    page.getByRole("heading", { name: "Delete task — complete", exact: true }),
  ).toBeVisible();
  expect(writes).toBe(1);
});

test("Saved owner concern accepts a direct file attachment and opens its download", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Owner requests copies of correspondence",
    description: "Keep a supporting note with the concern.",
  });
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  const attachments = page.getByRole("region", { name: "Concern attachments", exact: true });
  await expect(attachments.getByText("No files attached.")).toBeVisible();
  await attachments.getByRole("link", { name: "Attach file", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Attach file to owner concern" })).toBeVisible();
  await page.getByLabel("Evidence file (required)").setInputFiles({
    name: "owner-note.txt",
    mimeType: "text/plain",
    buffer: Buffer.from("Supporting note for the saved owner concern."),
  });
  await expect(page.getByText("owner-note.txt", { exact: true })).toBeVisible();
  await save(page, "Attach file to owner concern");
  await expect(page.getByRole("heading", { name: "File attached", exact: true })).toBeVisible();
  await page.getByRole("link", { name: "Back to owner concern", exact: true }).last().click();
  const downloadLink = attachments.getByRole("link", {
    name: "Download owner-note.txt",
    exact: true,
  });
  await expect(downloadLink).toBeVisible();
  const download = page.waitForEvent("download");
  await downloadLink.click();
  expect((await download).suggestedFilename()).toBe("owner-note.txt");
  await page.route(`**/api/files/owner-concerns/${concern.id}`, async (route) => {
    const response = await route.fetch();
    const files = (await response.json()) as Schemas["ConcernFile"][];
    await route.fulfill({
      response,
      json: files.map((file) => ({ ...file, storageState: "missing" })),
    });
  });
  await page.reload();
  await expect(attachments.getByText("Evidence missing", { exact: true })).toBeVisible();
  await expect(downloadLink).toHaveCount(0);
  await page.unroute(`**/api/files/owner-concerns/${concern.id}`);
  await attachments.getByRole("link", { name: "Remove attachment from concern" }).click();
  await page.getByLabel("I confirm this action", { exact: true }).check();
  await page.getByLabel("Reason (required)").fill("Attached to the wrong concern");
  await save(page, "Remove attachment");
  await expect(
    page.getByRole("heading", { name: "Attachment removed", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Back to owner concern", exact: true }).last().click();
  await expect(attachments.getByText("No files attached.")).toBeVisible();
  await attachments.getByText("Attachment history", { exact: true }).click();
  await expect(
    attachments.getByText("Attached to the wrong concern", { exact: true }),
  ).toBeVisible();
});

test("Saved owner concern links a recorded conversation and safely retries a lost reply", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const ownerId = property.ownerships[0].partyId;
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: ownerId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Concern about repair timing",
    description: "Link an earlier conversation.",
  });
  const payload = {
    expectedRevision: 0,
    direction: "outbound",
    channel: "email",
    subject: "Existing email about the repairs",
    body: "Original message",
    record: true,
    participants: [{ partyId: ownerId, role: "recipient" }],
  };
  const conversation = await post<Schemas["CommunicationReceiptResponse"]>(
    request,
    "/api/communications",
    {
      ...payload,
      idempotencyKey: crypto.randomUUID(),
      links: [{ entityType: "space", entityId: property.spaces[0].id }],
    },
  );
  await post(request, "/api/communications", {
    ...payload,
    idempotencyKey: crypto.randomUUID(),
    subject: "Existing email with no property",
    links: [],
  });
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  const section = page.getByRole("region", { name: "Linked conversations", exact: true });
  await section.getByRole("button", { name: "Link existing conversation", exact: true }).click();
  const search = section.getByRole("searchbox", { name: "Find conversation by subject" });
  await expect(search).toBeFocused();
  await search.fill("Existing email");
  const picker = section.getByRole("combobox", { name: "Conversation (required)", exact: true });
  await expect(
    picker.getByRole("option", { name: /Existing email about the repairs/ }),
  ).toHaveCount(1);
  await expect(picker.getByRole("option", { name: /no property/ })).toHaveCount(0);
  await picker.selectOption(conversation.id);
  const route = `**/api/owner-concerns/${concern.id}/conversations/${conversation.id}`;
  await page.route(
    route,
    async (requestRoute) => {
      const response = await requestRoute.fetch();
      expect(response.status()).toBe(204);
      await requestRoute.abort();
    },
    { times: 1 },
  );
  await section.getByRole("button", { name: "Link conversation", exact: true }).click();
  await expect(section.getByRole("alert")).toBeVisible();
  await section.getByRole("button", { name: "Link conversation", exact: true }).click();
  await expect(section.getByRole("status")).toContainText("Conversation linked.");
  await expect(
    section.getByRole("button", { name: "Link existing conversation", exact: true }),
  ).toBeFocused();
  await page.reload();
  const related = section.getByRole("link", { name: conversation.subject, exact: true });
  await expect(related).toHaveCount(1);
  await related.click();
  await expect(page.getByText("Original message", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: concern.summary, exact: true })).toBeVisible();
  await page.getByRole("link", { name: concern.summary, exact: true }).click();
  await section.getByText("Unlink conversation", { exact: true }).click();
  await section
    .getByRole("textbox", { name: "Reason for unlinking (required)" })
    .fill("Linked in error");
  await section.getByRole("button", { name: "Unlink from concern", exact: true }).click();
  await expect(related).toHaveCount(0);
  await page.getByText("History", { exact: true }).click();
  await expect(
    page.getByText(`Unlinked conversation: ${conversation.subject}`, { exact: true }),
  ).toBeVisible();
  await expect(page.getByText("Linked in error", { exact: true })).toBeVisible();
  const retained = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${conversation.id}`,
  );
  expect(retained.body).toBe("Original message");
});

test("Owner concern follow-up retains the original deadline zone through property changes and resume", async ({
  page,
  request,
}) => {
  const west = await home(request);
  const east = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Princeton concern home ${crypto.randomUUID()}`,
    addressLine1: "10 Nassau Street",
    city: "Princeton",
    region: "NJ",
    postalCode: "08542",
    countryCode: "US",
    propertyType: "single_family_home",
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerships: [{ ownerKind: "client_owner", partyId: west.ownerships[0].partyId }],
  });
  await page.goto(`/maintenance?workflow=owner_concern.create&propertyId=${west.id}`);
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("general_rental");
  const summary = `Two-zone concern ${crypto.randomUUID()}`;
  await page.getByRole("textbox", { name: "Summary (required)", exact: true }).fill(summary);
  await page
    .getByRole("textbox", { name: "Description (required)", exact: true })
    .fill("Follow up with the owner.");
  await page.getByText("Follow-up and additional context", { exact: true }).click();
  await page.getByRole("button", { name: "Add follow-up task", exact: true }).click();
  await page.getByRole("textbox", { name: "Title (required)", exact: true }).fill("Call the owner");
  const due = page.getByLabel("Due at", { exact: true });
  await due.fill("2027-02-05T10:00");
  await expect(page.getByText("Deadline time zone: America/Los Angeles")).toBeVisible();
  await chooseConcernProperty(page, east.displayName);
  await expect(
    page.getByRole("button", { name: "Display in the new property’s time zone" }),
  ).toBeVisible();
  await expect(due).toHaveValue("2027-02-05T10:00");
  await page.getByRole("button", { name: "Save and close", exact: true }).click();
  await page.goto("/settings/recovery");
  const draft = page.getByRole("link", { name: "Continue editing: Record owner concern" }).first();
  await draft.click();
  await expect(page.getByRole("textbox", { name: "Summary (required)", exact: true })).toHaveValue(
    summary,
  );
  await page.getByText("Follow-up and additional context", { exact: true }).click();
  await expect(due).toHaveValue("2027-02-05T10:00");
  await page.getByRole("button", { name: "Display in the new property’s time zone" }).click();
  await expect(due).toHaveValue("2027-02-05T13:00");
  const result = page.waitForResponse(
    (response) =>
      new URL(response.url()).pathname === "/api/owner-concerns" &&
      response.request().method() === "POST",
  );
  await save(page, "Record owner concern");
  const saved = (await (await result).json()) as Schemas["ConcernMutationResponse"];
  expect(saved.followUpTask?.dueTimezone).toBe("America/New_York");
  expect(new Date(saved.followUpTask!.dueAtUtc!).toISOString()).toBe("2027-02-05T18:00:00.000Z");
});

test("Owner concern closure rechecks tasks at commit and blocks direct follow-up after closing", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: property.ownerships[0].partyId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Review changes before closing",
    description: "Keep related tasks independent",
  });
  await openAction(page, "owner_concern.resolved", concern.id);
  await page.getByLabel("How was this concern resolved?").fill("Owner informed");
  await page.getByLabel("I confirm this concern is resolved").check();
  await page.route(
    `**/api/owner-concerns/${concern.id}/resolve`,
    async (route) => {
      await post(request, "/api/tasks", {
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
        title: "Added during closure",
        relatedEntityType: "owner_concern",
        relatedEntityId: concern.id,
      });
      await route.continue();
    },
    { times: 1 },
  );
  await page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]').click();
  await expect(page.getByRole("alert")).toContainText("Review the latest concern");
  await page.getByRole("button", { name: "Review latest concern", exact: true }).click();
  await page.getByRole("button", { name: "Keep my edits with this reviewed revision" }).click();
  await expect(page.getByText("Added during closure", { exact: true })).toBeVisible();
  await expect(page.getByLabel("How was this concern resolved?")).toHaveValue("Owner informed");
  await page.getByLabel("I confirm this concern is resolved").check();
  await save(page, "Resolve owner concern");
  await openAction(page, "owner_concern.follow_up", concern.id);
  await expect(
    page.getByRole("group", { name: "Form actions" }).locator('button[type="submit"]'),
  ).toBeDisabled();
  await expect(
    page.getByText("This concern is closed. Reopen it before adding a follow-up task."),
  ).toBeVisible();
  await expect(page.getByRole("link", { name: "Reopen owner concern", exact: true })).toBeVisible();
});

test("Owner concern can return to Open and unlink a conversation beyond its recent preview", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const ownerId = property.ownerships[0].partyId;
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    ownerPartyId: ownerId,
    propertyId: property.id,
    concernType: "general_rental",
    summary: "Review previous conversations",
    description: "Review an older association",
  });
  await post(request, `/api/owner-concerns/${concern.id}/start`, {
    expectedRevision: concern.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
  });
  for (let index = 0; index < 21; index++) {
    const conversation = await post<Schemas["CommunicationReceiptResponse"]>(
      request,
      "/api/communications",
      {
        expectedRevision: 0,
        idempotencyKey: crypto.randomUUID(),
        direction: "outbound",
        channel: "email",
        subject: index === 0 ? "Oldest linked conversation" : `Later conversation ${index}`,
        body: "Independently recorded conversation",
        record: true,
        participants: [{ partyId: ownerId, role: "recipient" }],
        links: [{ entityType: "property", entityId: property.id }],
      },
    );
    expect(
      (
        await request.put(`/api/owner-concerns/${concern.id}/conversations/${conversation.id}`)
      ).status(),
    ).toBe(204);
  }
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  await page
    .getByRole("combobox", { name: "Concern actions" })
    .selectOption({ label: "Return to open" });
  await page
    .getByRole("checkbox", { name: "I confirm this concern should return to Open" })
    .check();
  await save(page, "Return to open");
  await expect(page.getByRole("heading", { name: "Concern returned to Open" })).toBeVisible();
  await page.goto(`/maintenance?record=concern&id=${concern.id}`);
  const section = page.getByRole("region", { name: "Linked conversations" });
  await expect(section.getByRole("link", { name: "Oldest linked conversation" })).toHaveCount(0);
  await section.getByRole("button", { name: "Older conversations" }).click();
  const row = section
    .locator(".record-detail-row")
    .filter({ hasText: "Oldest linked conversation" });
  await row.getByText("Unlink conversation", { exact: true }).click();
  await row
    .getByRole("textbox", { name: "Reason for unlinking (required)" })
    .fill("Linked in error");
  await row.getByRole("button", { name: "Unlink from concern" }).click();
  await expect(section.getByRole("status")).toContainText("Conversation unlinked.");
  await expect(section.getByRole("heading", { name: "Conversations" })).toBeFocused();
  await expect(section.getByRole("link", { name: "Oldest linked conversation" })).toHaveCount(0);
});

test("Owner concern intake records both lease and tenant context using an executed lease", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const tenant = await post<Schemas["TenantMutationResponse"]>(request, "/api/tenants", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    partyKind: "individual",
    displayName: "Concern test lease participant",
    officialIds: [{ documentType: "passport", issuingCountry: "US", lastFour: "TEST" }],
  });
  const rental = property.spaces[0];
  const lease = await post<Schemas["LeaseMutationResponse"]>(request, "/api/leases", {
    expectedLeaseRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    spaceId: rental.id,
    leaseKind: "residential",
    contractStartsOn: property.effectiveLocalDate,
    occupancyStartsOn: property.effectiveLocalDate,
    initialTerm: {
      baseRentMinor: 100000,
      currencyCode: "USD",
      paymentFrequency: "monthly",
      paymentDueDay: 1,
      agreedSecurityDepositMinor: 0,
    },
    participants: [{ tenantPartyId: tenant.id, participantRole: "primary_tenant" }],
  });
  const intake = `/maintenance?workflow=owner_concern.create&propertyId=${property.id}`;
  await page.goto(intake);
  await page
    .getByRole("combobox", { name: "Concern type (required)", exact: true })
    .selectOption("lease");
  const period = page.getByRole("combobox", { name: "Lease period (required)", exact: true });
  await expect(
    page.getByText("No eligible lease periods on this page.", { exact: true }),
  ).toBeVisible();
  await expect(period.locator(`option[value="${lease.id}"]`)).toHaveCount(0);
  await post(request, `/api/leases/${lease.id}/execute`, {
    expectedLeaseRevision: lease.leaseRevision,
    expectedRevision: rental.revision,
    idempotencyKey: crypto.randomUUID(),
    confirmed: true,
    executedOn: property.effectiveLocalDate,
  });
  for (const type of ["lease", "tenant"]) {
    await page.goto(intake);
    await page
      .getByRole("combobox", { name: "Concern type (required)", exact: true })
      .selectOption(type);
    await period.selectOption(lease.id);
    if (type === "tenant") {
      await page
        .getByRole("combobox", { name: "Tenant (required)", exact: true })
        .selectOption(tenant.id);
    }
    await page.getByLabel("Summary (required)").fill(`Review ${type} context`);
    await page.getByLabel("Description (required)").fill("Question from the owner");
    await save(page, "Record owner concern");
  }
  const records = await get<Schemas["ConcernPage"]>(
    request,
    `/api/owner-concerns?propertyId=${property.id}`,
  );
  expect(records.items.map((item) => item.concernType).sort()).toEqual(["lease", "tenant"]);
});

test("Conversation scope, privacy, and draft discard stay consistent", async ({
  page,
  request,
}) => {
  const fixture = await home(request);
  const ownerId = fixture.ownerships[0].partyId!;
  const concern = await post<Schemas["ConcernMutationResponse"]>(request, "/api/owner-concerns", {
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
    propertyId: fixture.id,
    ownerPartyId: ownerId,
    concernType: "general_rental",
    summary: "Check this draft's source",
    description: "Confirm the source remains readable after discard",
    priority: "normal",
  });
  const draft = await post<Schemas["CommunicationReceiptResponse"]>(
    request,
    "/api/communications",
    {
      expectedRevision: 0,
      idempotencyKey: crypto.randomUUID(),
      channel: "phone",
      direction: "inbound",
      subject: "Draft callback notes",
      body: "Private content belongs in detail",
      participants: [{ partyId: ownerId, role: "sender" }],
      links: [
        { entityType: "property", entityId: fixture.id },
        { entityType: "owner_concern", entityId: concern.id },
      ],
    },
  );
  const scope = `entityType=property&entityId=${fixture.id}`;
  const result = await get<Schemas["CommunicationPage"]>(
    request,
    `/api/communications?${scope}&status=draft`,
  );
  expect(result.items[0]).not.toHaveProperty("body");
  expect(result.items[0].participants[0]).not.toHaveProperty("contactDisplayValue");
  await page.goto(`/conversations?${scope}&propertyId=${fixture.id}`);
  await expect(page.getByRole("region", { name: "Filtered record" })).toBeVisible();
  await expect(page.getByLabel("Property", { exact: true })).toHaveCount(0);
  await expect(page.getByRole("link", { name: /Draft callback notes/ })).toHaveCount(0);
  await page.getByRole("combobox", { name: "Status", exact: true }).selectOption("draft");
  await page.getByRole("link", { name: /Draft callback notes/ }).click();
  await expect(page.getByText("Private content belongs in detail", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "Add follow-up task", exact: true })).toHaveCount(0);
  await page.getByRole("button", { name: "Discard draft", exact: true }).click();
  await page.getByRole("button", { name: "Confirm discard", exact: true }).click();
  await expect(page.getByRole("button", { name: "Edit draft", exact: true })).toHaveCount(0);
  const discarded = await get<Schemas["CommunicationDetailResponse"]>(
    request,
    `/api/communications/${draft.id}`,
  );
  expect(discarded.status).toBe("discarded");
  const linked = await get<{ recentCommunications: unknown[] }>(
    request,
    `/api/owner-concerns/${concern.id}`,
  );
  expect(linked.recentCommunications).toEqual([]);

  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...((await response.json()) as Record<string, unknown>), canWrite: false },
    });
  });
  await page.goto(`/conversations?${scope}`);
  await expect(page.getByRole("region", { name: "Filtered record" })).toContainText(
    fixture.displayName,
  );
  await expect(page.getByRole("link", { name: "Record conversation" })).toHaveCount(0);
  await page.goto(`/conversations?entityType=property&entityId=${crypto.randomUUID()}`);
  await expect(page.getByText("Linked record unavailable", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Show all conversations" }).click();
  await expect(page.getByRole("region", { name: "Filtered record" })).toHaveCount(0);
});

test("Conversation links an existing Task by name and opens the exact rental", async ({
  page,
  request,
}) => {
  const property = await home(request);
  const rental = property.spaces[0];
  const linkedTask = await task(request);
  await page.goto(
    `/conversations?workflow=communication.create&entityType=space&entityId=${rental.id}&participantId=${property.ownerships[0].partyId}`,
  );
  await page.getByLabel("Subject (required)").fill("Rental callback");
  await page.getByLabel("Message / notes (required)").fill("Discussed the existing follow-up");
  await page
    .getByRole("combobox", { name: "Add related record", exact: true })
    .selectOption("tasks");
  await page.getByRole("combobox", { name: "Task", exact: true }).selectOption({
    label: linkedTask.title,
  });
  await save(page, "Record conversation");
  await page.getByRole("link", { name: "View conversation", exact: true }).click();
  const related = page.getByRole("region", { name: "Related records", exact: true });
  await expect(related.getByRole("link", { name: linkedTask.title, exact: true })).toHaveAttribute(
    "href",
    `/tasks?record=task&id=${linkedTask.id}`,
  );
  await expect(
    related.getByRole("link", { name: rental.displayName, exact: true }),
  ).toHaveAttribute("href", `/properties/${property.id}/units#rental-${rental.id}`);
});

test("Task cards reconcile a lost Start response without repeating the transition", async ({
  page,
  request,
}) => {
  const created = await task(request);
  await page.goto("/tasks");
  const card = page.locator("article").filter({
    has: page.getByRole("link", { name: created.title, exact: true }),
  });
  await card.getByRole("button", { name: "Start", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Start task", exact: true })).toBeVisible();
  let attempts = 0;
  await page.route(`**/api/tasks/${created.id}/start`, async (route) => {
    attempts += 1;
    const result = await route.fetch();
    expect(result.ok()).toBe(true);
    await route.abort("failed");
  });
  await page.getByRole("button", { name: "Start task", exact: true }).click();
  await page.getByRole("button", { name: "Check submission" }).click();
  await expect(page.locator('.saved-item, section[aria-label="Committed result"]')).toBeVisible();
  expect(attempts).toBe(1);
  const current = await get<Schemas["TaskResponse"]>(request, `/api/tasks/${created.id}`);
  expect(current).toMatchObject({ status: "in_progress", revision: created.revision + 1 });
});

test("Task due reminder pages return to the exact reminder link and failed reads protect deletion", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const created = await post<Schemas["TaskCreationResponse"]>(request, "/api/tasks", {
    title: "Review property reminders",
    relatedEntityType: "property",
    relatedEntityId: f.property.id,
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const now = Date.now();
  for (let index = 0; index < 11; index += 1) {
    await post(request, `/api/tasks/${created.id}/reminders`, {
      expectedRevision: created.revision + index,
      idempotencyKey: crypto.randomUUID(),
      remindAtUtc: new Date(now - (11 - index) * 60_000).toISOString(),
    });
  }

  await page.goto(`/tasks?entityType=property&entityId=${f.property.id}`);
  const due = page.getByRole("region", { name: "Due reminders", exact: true });
  await expect(due.getByRole("link")).toHaveCount(10);
  await due.getByRole("button", { name: "Next due reminders" }).click();
  await expect(due.getByRole("link")).toHaveCount(1);
  const trigger = due.getByRole("link");
  const href = (await trigger.getAttribute("href"))!;
  const reminder = page.locator(href.slice(href.indexOf("#")));
  await trigger.click();
  await expect(reminder).toBeFocused();
  await page.getByRole("link", { name: "← Back to Tasks", exact: true }).click();
  await expect(due.getByText("Page 2", { exact: true })).toBeVisible();
  await expect(trigger).toBeFocused();

  const endpoint = `**/api/tasks/${created.id}/reminder-page?*`;
  await page.route(endpoint, (route) => route.fulfill({ status: 503, json: {} }));
  await page.goto(href);
  await expect(
    page.getByText("Delete is unavailable until reminder status can be checked."),
  ).toBeVisible();
  await expect(page.getByRole("button", { name: "Delete", exact: true })).toHaveCount(0);
  await page.unroute(endpoint);
  await page.getByRole("button", { name: "Retry reminders" }).click();
  await expect(reminder).toBeVisible();
  await expect(page.getByText(/Pending or acknowledged reminders prevent deletion/)).toBeVisible();
});

test("Read-only Task browsing keeps schedules visible and hides write actions", async ({
  page,
  request,
}) => {
  const created = await task(request);
  await page.route("**/api/operator/bootstrap", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      json: { ...((await response.json()) as Record<string, unknown>), canWrite: false },
    });
  });
  await page.goto("/tasks");
  const card = page.getByRole("article").filter({
    has: page.getByRole("link", { name: created.title, exact: true }),
  });
  await expect(card).toBeVisible();
  await expect(card.getByRole("button", { name: /^(Start|Complete)$/ })).toHaveCount(0);
  await card.getByRole("link", { name: created.title, exact: true }).click();
  await expect(page.getByRole("region", { name: "Task reminders" })).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: /^(Complete task|Add reminder|Mark as waiting|Edit|Delete)$/,
    }),
  ).toHaveCount(0);
});

test("Provider ID gates assigning a quote, while recording a quote and payment do not require an ID", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  const provider = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: {
      partyKind: "organization",
      displayName: `Provider initially without ID ${crypto.randomUUID()}`,
    },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const quote = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider.party.id,
      label: "Work quote before ID",
      scopeSummary: "Investigate water under sink.",
      amount: "95.00",
      receivedOn: f.property.effectiveLocalDate,
      expectedRevision: f.issue.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  const attempted = await request.post(`/api/maintenance-issues/${f.issue.id}/assignments`, {
    data: {
      providerPartyId: provider.party.id,
      quoteId: quote.id,
      expectedRevision: quote.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(attempted.status()).toBe(409);
  expect(await attempted.text()).toContain("official ID");
  const categories = await get<
    Schemas["app__modules__finance__api__expense_router__CategoryResponse"][]
  >(request, "/api/expense-categories");
  const paid = await post<Schemas["ExpenseMutationResponse"]>(request, "/api/expenses", {
    propertyId: f.property.id,
    providerPartyId: provider.party.id,
    categoryId: categories[0].id,
    paidByKind: "local_operator",
    paidOn: f.property.effectiveLocalDate,
    amount: "95.00",
    currencyCode: "USD",
    description: "Paid visit before ID",
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/maintenance?workflow=maintenance.expense.link&target=${f.issue.id}`);
  await page.getByRole("button", { name: "Link existing expense", exact: true }).click();
  await page
    .getByRole("combobox", { name: "Expense (required)", exact: true })
    .selectOption(paid.id);
  await save(page, "Link paid expense");
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`);
  await page.getByRole("link", { name: "Assign this quote", exact: true }).click();
  await expect(page.getByRole("button", { name: "Assign provider", exact: true })).toBeDisabled();
  await page.getByRole("button", { name: "Add official ID", exact: true }).click();
  await expect(page).toHaveURL(/provider\.profile\.patch/);
  await page.getByRole("button", { name: "Add official ID", exact: true }).click();
  await page.getByRole("combobox", { name: /^ID type/ }).selectOption("license");
  await page.getByRole("textbox", { name: /^Last four letters/ }).fill("TEST");
  await page.getByRole("textbox", { name: /^Issuing country/ }).fill("US");
  await save(page, "Save provider");
  await page.getByRole("link", { name: "Return to maintenance form", exact: true }).click();
  await expect(page.getByRole("combobox", { name: "Quote", exact: true })).toHaveValue(quote.id);
  await save(page, "Assign provider");
  await page.goto(`/providers?workflow=provider.archive&target=${provider.party.id}`);
  const archive = page.getByRole("region", {
    name: "Current Maintenance assignments",
    exact: true,
  });
  await expect(archive.getByRole("link", { name: f.issue.summary })).toBeVisible();
  await expect(archive).toContainText("Existing assignments stay in place");
});

test("Adding a Provider from a Maintenance quote keeps the unfinished quote and selects the new Provider", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  await openAction(page, "maintenance.quote.create", f.issue.id);
  await page.getByLabel("Label (required)").fill("Retained quote");
  await page.getByLabel("Scope summary (required)").fill("New Provider will inspect the issue");
  await page.getByRole("button", { name: "New provider", exact: true }).click();
  await page
    .getByLabel("Display name (required)", { exact: true })
    .fill(`New maintenance Provider ${crypto.randomUUID()}`);
  await save(page, "Add provider");
  await page.getByRole("link", { name: "Return to maintenance form", exact: true }).click();
  await expect(page.getByLabel("Label (required)")).toHaveValue("Retained quote");
  await expect(page.getByLabel("Provider (required)")).not.toHaveValue("");
  await page.getByLabel("Amount (USD) (required)").fill("40.00");
  await page.getByLabel("Received on (required)").fill(f.property.effectiveLocalDate);
  await save(page, "Record provider quote");
});

for (const status of ["active", "outcome_unknown"]) {
  test(`Outdated ${status} list action cannot change a newer form`, async ({ page }) => {
    const id = crypto.randomUUID();
    const initial = {
      id,
      status,
      revision: 1,
      formKey: "task.create",
      savedAt: new Date().toISOString(),
      schemaVersion: 1,
    };
    let writes = 0;
    await page.route("**/api/operator/recovery**", (route) => {
      if (route.request().method() !== "GET") {
        writes++;
        return route.abort();
      }
      return route.fulfill({
        json: route.request().url().endsWith(id)
          ? { ...initial, revision: 2, payload: { title: "newer" } }
          : { items: [initial], matchingTotal: 1, asOf: initial.savedAt, nextCursor: null },
      });
    });
    await page.goto("/settings/recovery");
    page.once("dialog", (dialog) => dialog.accept());
    await page
      .getByRole("button", {
        name: status === "active" ? "Discard" : "Check submission",
        exact: true,
      })
      .click();
    await expect(page.getByText(/This form changed/)).toBeVisible();
    expect(writes).toBe(0);
  });
}

test("Maintenance, Conversations, Tasks, Concerns, and Intake adapt cleanly on mobile, tablet, and desktop", async ({
  page,
  request,
}) => {
  const f = await issue(request);

  // 1. Mobile Maintenance filter sheet + chips + Clear focus restore + 0px overflow
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/maintenance");
  const maintTrigger = page.getByRole("button", { name: "Maintenance filters", exact: true });
  await expect(maintTrigger).toBeVisible();
  await maintTrigger.click();
  const maintDialog = page.getByRole("dialog", { name: "Maintenance filters" });
  const maintProperty = maintDialog.getByRole("combobox", { name: "Property", exact: true });
  await expect(maintProperty.locator("option").nth(1)).toBeAttached();
  const selectedPropertyId = await maintProperty
    .locator("option")
    .evaluateAll((opts) => opts.map((opt) => (opt as HTMLOptionElement).value).find(Boolean) ?? "");
  expect(selectedPropertyId).toBeTruthy();
  await maintProperty.focus();
  await maintProperty.selectOption(selectedPropertyId);
  await expect(page).toHaveURL(new RegExp(`propertyId=${selectedPropertyId}`));
  await expect(maintProperty).toBeFocused();
  await maintDialog
    .getByRole("combobox", { name: "Issue priority", exact: true })
    .selectOption("high");
  await maintDialog.getByText("More filters", { exact: true }).click();
  const reporterSelect = maintDialog.getByRole("combobox", {
    name: "Reporter contact",
    exact: true,
  });
  await reporterSelect.focus();
  await expect(reporterSelect).toBeFocused();
  await maintDialog.getByRole("button", { name: "Done", exact: true }).click();
  await expect(maintDialog).toBeHidden();
  await expect(page.getByRole("button", { name: "Remove Property filter" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove Priority: High filter" })).toBeVisible();
  await page.getByRole("button", { name: "Maintenance filters (2)", exact: true }).click();
  await maintDialog.getByRole("button", { name: "Clear filters", exact: true }).click();
  await expect(maintDialog).toBeHidden();
  await expect(page).not.toHaveURL(/propertyId=|priority=/);
  await expect(maintTrigger).toBeFocused();

  // 1b. Tasks Related record filter: Clear filters removes entityType, entityId, and reminderPage
  await page.goto(`/tasks?entityType=maintenance_issue&entityId=${f.issue.id}&reminderPage=2`);
  const taskTrigger = page.getByRole("button", { name: "Task filters (1)", exact: true });
  await expect(taskTrigger).toBeVisible();
  await expect(page.getByRole("button", { name: "Remove Related record filter" })).toBeVisible();
  await taskTrigger.click();
  const taskDialog = page.getByRole("dialog", { name: "Task filters" });
  const taskClear = taskDialog.getByRole("button", { name: "Clear filters", exact: true });
  await expect(taskClear).toBeVisible();
  await taskClear.click();
  await expect(taskDialog).toBeHidden();
  await expect(page).not.toHaveURL(/entityType=|entityId=|reminderPage=/);
  await expect(page.getByRole("button", { name: "Task filters", exact: true })).toBeFocused();

  // 1c. Concerns open-sheet focus retention on Suite select
  const office = await post<Schemas["PropertyMutationResponse"]>(request, "/api/properties", {
    displayName: `Mobile Concern Office ${crypto.randomUUID()}`,
    addressLine1: "50 Suite Way",
    city: "Portland",
    region: "OR",
    postalCode: "97201",
    countryCode: "US",
    propertyType: "office",
    inventoryLayout: "office_suites",
    spaces: [{ displayName: "Suite 101" }, { displayName: "Suite 102" }],
    ownerships: [{ ownerKind: "local_operator" }],
    expectedPropertyRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  await page.goto(`/maintenance?tab=concerns&propertyId=${office.id}`);
  await page.getByRole("button", { name: /^Concern filters/ }).click();
  const concernDialog = page.getByRole("dialog", { name: "Concern filters" });
  const suiteSelect = concernDialog.getByRole("combobox", { name: "Suite", exact: true });
  await suiteSelect.focus();
  await suiteSelect.selectOption(office.spaces[1].id);
  await expect(page).toHaveURL(new RegExp(`spaceId=${office.spaces[1].id}`));
  await expect(suiteSelect).toBeFocused();
  await concernDialog.getByRole("button", { name: "Done", exact: true }).click();

  // 2. Conversations, Tasks, Concerns, and Intake at 320x568 with 0px overflow + mobile filter triggers
  await page.setViewportSize({ width: 320, height: 568 });
  for (const [url, triggerName] of [
    ["/conversations", "Conversation filters"],
    ["/tasks", "Task filters"],
    ["/maintenance?tab=concerns", "Concern filters"],
    ["/conversations?intake=true", "Source filters"],
  ] as const) {
    await page.goto(url);
    await expect(page.getByRole("button", { name: triggerName, exact: true })).toBeVisible();
    expect(
      await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
    ).toBe(true);
  }

  // 3. Shared EvidenceFilePicker on Maintenance upload and Intake import
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(
    `/money?workflow=file.upload&entityType=maintenance_issue&entityId=${f.issue.id}`,
  );
  await expect(page.getByLabel("Evidence file (required)", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Take a photo", { exact: true })).toHaveAttribute(
    "capture",
    "environment",
  );
  await page.goto("/conversations?workflow=intake.source.import");
  await expect(page.getByLabel("Source attachment files", { exact: true })).toBeVisible();
  await expect(page.getByLabel("Take a photo", { exact: true })).toHaveAttribute(
    "capture",
    "environment",
  );

  // 4. Desktop (1440x900): More filters & task-scope-filter span full width of .maintenance-directory-filters
  await page.setViewportSize({ width: 1440, height: 900 });
  for (const [url, selector] of [
    ["/maintenance", ".maintenance-more-filters"],
    ["/conversations", ".maintenance-more-filters"],
    ["/maintenance?tab=concerns", ".maintenance-more-filters"],
    ["/conversations?intake=true", ".maintenance-more-filters"],
    ["/tasks", ".task-scope-filter"],
  ] as const) {
    await page.goto(url);
    const filtersBox = (await page.locator(".maintenance-directory-filters").boundingBox())!;
    const disclosureBox = (await page
      .locator(`.maintenance-directory-filters ${selector}`)
      .boundingBox())!;
    expect(disclosureBox.width).toBeGreaterThan(filtersBox.width - 64);
  }
});

test("UI-MOBILE-002 Slice 2: mobile Issue Detail renders stacked quote cards with visible totals, quiet empty states, primary action styling, 2-col facts, and uniform section headers", async ({
  page,
  request,
}) => {
  const f = await issue(request);
  let revision = f.issue.revision;

  // Create 1 appointment so Appointments exercises RecordDisclosure(count > 0) while Assignments/Cost/Expenses stay count === 0.
  const appt = await post<Schemas["AppointmentCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/appointments`,
    {
      startsAtUtc: new Date(Date.now() + 3_600_000).toISOString(),
      endsAtUtc: new Date(Date.now() + 7_200_000).toISOString(),
      purpose: "Inspect furnace igniter",
      expectedRevision: revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  revision = appt.revision;

  // Create two providers: archive the first after quoting & replacing so mobile quote cards exercise
  // Provider archived, Replaces an earlier quote, and long unbroken token wrapping.
  const provider1 = await post<Schemas["ProviderMutationResponse"]>(request, "/api/providers", {
    party: {
      partyKind: "organization",
      displayName: `Cascade Climate ${crypto.randomUUID().slice(0, 6)}`,
    },
    expectedRevision: 0,
    idempotencyKey: crypto.randomUUID(),
  });
  const quote1 = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider1.party.id,
      label: "Option 1",
      scopeSummary: "Inspect furnace igniter and restore heat.",
      amount: "320.00",
      receivedOn: f.property.effectiveLocalDate,
      termsNotes: "Includes diagnostic fee",
      expectedRevision: revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  revision = quote1.revision;

  const withdrawn = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-quotes/${quote1.id}/withdraw`,
    {
      reason: "Updated parts pricing",
      expectedRevision: revision,
      idempotencyKey: crypto.randomUUID(),
      confirmed: true,
    },
  );
  revision = withdrawn.revision;

  const quote2 = await post<Schemas["QuoteCommandResponse"]>(
    request,
    `/api/maintenance-issues/${f.issue.id}/quotes`,
    {
      providerPartyId: provider1.party.id,
      label: "Option 2",
      scopeSummary:
        "Replace igniter reference-token-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa",
      amount: "485.00",
      receivedOn: f.property.effectiveLocalDate,
      termsNotes:
        "Warranty certificate: https://example.invalid/very-long-unbroken-warranty-reference-path-0001",
      replacesQuoteId: quote1.id,
      expectedRevision: revision,
      idempotencyKey: crypto.randomUUID(),
    },
  );
  revision = quote2.revision;

  const archivedProvider = await request.post(`/api/providers/${provider1.party.id}/archive`, {
    data: {
      confirmed: true,
      expectedRevision: provider1.profile.revision,
      idempotencyKey: crypto.randomUUID(),
    },
  });
  expect(archivedProvider.ok(), await archivedProvider.text()).toBe(true);

  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto(`/maintenance?record=issue&id=${f.issue.id}`, { waitUntil: "networkidle" });
  const detail = page.getByRole("region", { name: "Work record", exact: true });

  // 1. Quiet empty states: zero bordered "None recorded" buttons when count === 0; interactive toggle preserved when count > 0.
  await expect(detail.getByRole("button", { name: /^None recorded/ })).toHaveCount(0);
  await expect(
    detail
      .getByRole("region", { name: "Provider assignments", exact: true })
      .getByText("None recorded.", { exact: true }),
  ).toBeVisible();
  const apptToggle = detail
    .getByRole("region", { name: "Appointments", exact: true })
    .getByRole("button", { name: "1 recorded", exact: true });
  await expect(apptToggle).toHaveAttribute("aria-expanded", "true");

  // 2. Primary action styling on Start work & destructive styling on Cancel issue.
  const startWork = detail.getByRole("button", { name: "Start work", exact: true });
  await expect(startWork).toHaveClass(/issue-primary-action/);
  const cancelIssue = detail.getByRole("button", { name: "Cancel issue", exact: true });
  await expect(cancelIssue).toHaveAttribute("data-workflow", "maintenance.issue.cancel");

  // 3. Compact 2-column .issue-detail-facts (Category & Reported by on row 1, Recorded full width on row 2).
  const factBoxes = await detail
    .locator(".issue-detail-facts > div")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(factBoxes).toHaveLength(3);
  expect(Math.abs(factBoxes[0].top - factBoxes[1].top)).toBeLessThanOrEqual(2);
  expect(factBoxes[2].top).toBeGreaterThan(factBoxes[0].bottom - 1);

  // 4. Stacked mobile Provider quote comparison cards: unclipped subtitle, Quoted total visible without horizontal scroll,
  //    archived provider & replaced quote metadata visible, and long unbroken tokens never overflow.
  const comparison = detail.getByRole("region", { name: "Quote comparison", exact: true });
  const subtitle = comparison.locator(".quote-comparison-caption");
  await expect(subtitle).toBeVisible();
  const subtitleBox = (await subtitle.boundingBox())!;
  expect(subtitleBox.x + subtitleBox.width).toBeLessThanOrEqual(390);
  const totalBoxes = await comparison
    .locator("td.quote-total")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(totalBoxes).toHaveLength(2);
  for (const box of totalBoxes) {
    expect(box.x + box.width).toBeLessThanOrEqual(390);
  }
  const providerBoxes = await comparison
    .locator("th.quote-provider-cell")
    .evaluateAll((els) => els.map((el) => el.getBoundingClientRect()));
  expect(Math.abs(providerBoxes[0].top - totalBoxes[0].top)).toBeLessThanOrEqual(4);
  await expect(comparison).toContainText("Provider archived");

  const option2Details = comparison.locator("tr", { hasText: "Option 2" }).locator("details");
  await option2Details.locator("summary").click();
  await expect(option2Details).toHaveAttribute("open", "");
  await expect(option2Details).toContainText("Replaces an earlier quote");

  // 5. Uniform section headers: Photos and documents & Conversations use right-aligned .button-link with >= 44px height.
  const attachLink = detail
    .getByRole("region", { name: "Issue evidence", exact: true })
    .getByRole("link", { name: "Attach issue evidence", exact: true });
  await expect(attachLink).toHaveClass(/button-link/);
  expect((await attachLink.boundingBox())!.height).toBeGreaterThanOrEqual(44);
  const recordConvLink = detail
    .getByRole("region", { name: "Linked conversations", exact: true })
    .getByRole("link", { name: "Record linked conversation", exact: true });
  await expect(recordConvLink).toHaveClass(/button-link/);
  expect((await recordConvLink.boundingBox())!.height).toBeGreaterThanOrEqual(44);

  // 6. Rotation continuity (390x844 <-> 768x1024): open RecordDisclosure and quote <details> stay mounted and open.
  await page.setViewportSize({ width: 768, height: 1024 });
  await expect(page.locator(".shell.shell--tablet")).toBeVisible();
  await expect(apptToggle).toHaveAttribute("aria-expanded", "true");
  await expect(option2Details).toHaveAttribute("open", "");
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.locator(".shell.shell--mobile")).toBeVisible();
  await expect(apptToggle).toHaveAttribute("aria-expanded", "true");
  await expect(option2Details).toHaveAttribute("open", "");

  // 7. WCAG 2.2 AA in Light and Dark themes + 200% font-size zoom & 320px zero horizontal overflow.
  for (const theme of ["light", "dark"] as const) {
    await page.evaluate((value) => {
      document.documentElement.dataset.theme = value;
    }, theme);
    await page.evaluate(axe.source);
    const violations = await page.evaluate(async () =>
      (
        await window.axe.run(".issue-detail", {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
        })
      ).violations.map((v) => ({ id: v.id, nodes: v.nodes.map((n) => n.target) })),
    );
    expect(violations, `Issue Detail WCAG 2.2 AA (${theme})`).toEqual([]);
  }
  try {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "200%";
    });
    for (const vp of [
      { width: 390, height: 844 },
      { width: 320, height: 568 },
    ]) {
      await page.setViewportSize(vp);
      expect(
        await page.evaluate(() => document.documentElement.scrollWidth <= window.innerWidth),
        `Issue Detail 200% zoom overflow @ ${vp.width}x${vp.height}`,
      ).toBe(true);
    }
  } finally {
    await page.evaluate(() => {
      document.documentElement.style.fontSize = "";
    });
  }
});
