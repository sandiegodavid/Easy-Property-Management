import { expect, test } from "@playwright/test";
import axe from "axe-core";

declare global {
  interface Window {
    axe: typeof axe;
  }
}

const flow = "00000000-0000-4000-8000-000000000099";

for (const ready of [false, true, "retry", "expired"]) {
  test(
    ready === "expired"
      ? "Google claim recovery restarts at the assigned workspace"
      : ready === "retry"
        ? "Google claim check resumes the verified attempt"
        : ready
          ? "verified Google handoff uses a native POST with a public attempt ID"
          : "central Google sign-in checks the original flow and shows setup readiness",
    async ({ page }) => {
      await page.route("**/firebase_app.js*", (route) =>
        route.fulfill({
          contentType: "text/javascript",
          body: "export const initializeApp = value => value;",
        }),
      );
      await page.route("**/firebase_auth.js*", (route) =>
        route.fulfill({
          contentType: "text/javascript",
          body: `
      export const inMemoryPersistence={}, browserPopupRedirectResolver={};
      export const initializeAuth=()=>({});
      export class GoogleAuthProvider {setCustomParameters(){}}
      export const signInWithPopup=async()=>({user:{getIdToken:async()=>"synthetic-proof"}});
      export const signOut=async()=>{};
      export const getMultiFactorResolver=()=>({});
      export const TotpMultiFactorGenerator={FACTOR_ID:"totp"};
    `,
        }),
      );
      await page.route("**/auth/start?*", (route) => {
        expect(new URL(route.request().url()).searchParams.get("flow")).toBe(flow);
        return route.fulfill({
          json: {
            attemptId: flow,
            targetOrigin: "https://oak.example.invalid",
            firebase: { apiKey: "synthetic" },
          },
        });
      });
      await page.route("**/auth/complete", (route) => {
        if (route.request().isNavigationRequest()) {
          expect(ready).toBeTruthy();
          expect(route.request().method()).toBe("POST");
          expect(route.request().postData()).toBe("attemptId=" + flow);
          return route.fulfill({
            contentType: "text/html",
            body: "<h1>Workspace continuation</h1>",
          });
        }
        const request = route.request().postDataJSON() as {
          checkClaim?: string;
          attemptId: string;
          token: string;
          remembered: boolean;
        };
        if (request.checkClaim) {
          expect(request).toEqual({ checkClaim: flow });
          if (ready === "expired") return route.fulfill({ status: 401 });
          return route.fulfill({ json: { state: "verified", handoffAttempt: flow } });
        }
        expect(request.attemptId).toBe(flow);
        expect(request.token).toBe("synthetic-proof");
        expect(request.remembered).toBe(true);
        return route.fulfill({
          json:
            typeof ready === "string"
              ? { claim: { state: "claim_needs_checking" } }
              : ready
                ? { state: "verified", handoffAttempt: flow }
                : { state: "workspace_not_ready" },
        });
      });
      await page.goto("/central/index.html?flow=" + flow);
      const remember = page.getByRole("checkbox", { name: "Keep me signed in on this browser" });
      await expect(page.getByRole("button", { name: "Email me a sign-in link" })).toHaveCount(0);
      await remember.check();
      await page.getByRole("button", { name: "Continue with Google" }).click();
      if (typeof ready === "string")
        await page.getByRole("button", { name: "Check again" }).click();
      if (ready === "expired") {
        await page.route("https://oak.example.invalid/auth/start", (route) =>
          route.fulfill({ contentType: "text/html", body: "Restart" }),
        );
        await page.getByRole("button", { name: "Sign in again" }).click();
        await expect(page).toHaveURL("https://oak.example.invalid/auth/start");
        return;
      }
      if (ready) {
        await expect(page.getByRole("heading", { name: "Workspace continuation" })).toBeVisible();
        expect(new URL(page.url()).search).toBe("");
      } else {
        await expect(page.getByRole("status")).toContainText("not ready");
        await expect(page.getByRole("button", { name: "Continue to your workspace" })).toHaveCount(
          0,
        );
      }
    },
  );
}

test("enabled email sign-in gives inbox and resend instructions in the original tab", async ({
  page,
}) => {
  await page.route("**/central/index.html?*", async (route) => {
    const response = await route.fetch();
    await route.fulfill({
      response,
      body: (await response.text()).replace(
        "<head>",
        '<head><meta name="epm-operator-email-link" content="enabled">',
      ),
    });
  });
  await page.route("**/auth/email-link", (route) => {
    const value = route.request().postDataJSON() as { email: string; flowId: string };
    expect(value).toEqual({ email: "operator@example.invalid", flowId: flow });
    return route.fulfill({ json: { state: "sent", attemptId: flow } });
  });
  await page.route("**/firebase_app.js*", (r) =>
    r.fulfill({ contentType: "text/javascript", body: "export const initializeApp=value=>value;" }),
  );
  await page.route("**/firebase_auth.js*", (r) =>
    r.fulfill({
      contentType: "text/javascript",
      body: `
export const inMemoryPersistence={},browserPopupRedirectResolver={},initializeAuth=()=>({}),signOut=async()=>{};
export class GoogleAuthProvider{setCustomParameters(){}}
export const signInWithPopup=async()=>{throw {code:"auth/multi-factor-auth-required"}};
export const getMultiFactorResolver=()=>({hints:[{factorId:"phone"}]});
export const TotpMultiFactorGenerator={FACTOR_ID:"totp"};
`,
    }),
  );
  await page.route("**/auth/start?*", (r) =>
    r.fulfill({ json: { attemptId: flow, firebase: { apiKey: "synthetic" } } }),
  );
  await page.goto("/central/index.html?flow=" + flow);
  await page.getByText("Continue with Google").click();
  await expect(page.getByRole("status")).toContainText("approved authenticator");
  await page.getByLabel("Email address (required)").fill("operator@example.invalid");
  await page.getByRole("button", { name: "Email me a sign-in link" }).click();
  await expect(page.getByRole("status")).toContainText("Check your email");
  await expect(page.getByRole("button", { name: "Check sign-in status" })).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Send a new sign-in link" })).toBeVisible();
});

test("email continuation re-entry completes within the enclosing page", async ({ page }) => {
  await page.route("**/auth/start?continuation=*", (route) =>
    route.fulfill({ contentType: "text/html", body: "<h1>Device pairing</h1>" }),
  );
  await page.addInitScript(
    ({ attempt }) => {
      window.epmEmailCompletion = { attempt, code: "synthetic-code" };
      history.replaceState(null, "", location.pathname);
    },
    { attempt: flow },
  );
  await page.route("**/auth/email/continue", (route) => {
    const value = route.request().postDataJSON() as { email: string; code: string };
    expect(value.email).toBe("operator@example.invalid");
    expect(value.code).toBe("synthetic-code");
    return route.fulfill({
      json: {
        state: "workspace_not_ready",
        continueUrl: "/auth/start?continuation=" + flow,
      },
    });
  });
  await page.goto("/central/index.html?oobCode=synthetic-code");
  expect(page.url()).not.toContain("synthetic-code");
  await page.getByLabel("Email address (required)").fill("operator@example.invalid");
  await page.getByRole("button", { name: "Verify and continue" }).click();
  await expect(page.getByRole("heading", { name: "Device pairing" })).toBeVisible();
  expect(await page.evaluate(() => localStorage.length)).toBe(0);
});

test("missing source flow offers a safe sign-in instruction", async ({ page }) => {
  await page.goto("/central/index.html");
  await expect(page.getByText("Open Sign in from your workspace")).toBeVisible();
  await expect(page.getByRole("button", { name: "Continue with Google" })).toHaveCount(0);
});

for (const scheme of ["light", "dark"] as const) {
  test(`central sign-in renders framed mobile card with >=44px full-width actions and 0px overflow (${scheme})`, async ({
    page,
  }) => {
    await page.emulateMedia({ colorScheme: scheme });
    await page.route("**/central/index.html?*", async (route) => {
      const response = await route.fetch();
      await route.fulfill({
        response,
        body: (await response.text()).replace(
          "<head>",
          '<head><meta name="epm-operator-email-link" content="enabled">',
        ),
      });
    });

    for (const vp of [
      { width: 320, height: 568 },
      { width: 390, height: 844 },
    ]) {
      await page.setViewportSize(vp);
      await page.goto("/central/index.html?flow=" + flow);

      const viewportMeta = await page.locator('meta[name="viewport"]').getAttribute("content");
      expect(viewportMeta ?? "").toContain("viewport-fit=cover");

      const card = page.locator("section.operator-sign-in");
      await expect(card).toBeVisible();
      const cardBorder = await card.evaluate((el) => getComputedStyle(el).borderTopStyle);
      expect(cardBorder).toBe("solid");

      const googleBtn = page.getByRole("button", { name: "Continue with Google" });
      const btnBox = await googleBtn.boundingBox();
      const cardBox = await card.boundingBox();
      expect(btnBox?.height ?? 0).toBeGreaterThanOrEqual(44);
      expect(btnBox?.width ?? 0).toBeGreaterThan((cardBox?.width ?? 0) * 0.7);

      const emailInput = page.getByLabel("Email address (required)");
      const fontSize = await emailInput.evaluate((el) =>
        Number.parseFloat(getComputedStyle(el).fontSize),
      );
      expect(fontSize).toBeGreaterThanOrEqual(16);

      const noOverflow = await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      );
      expect(noOverflow).toBe(true);

      await page.addScriptTag({ content: axe.source });
      const audit = await page.evaluate(async () =>
        window.axe.run(document, {
          runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21aa", "wcag22aa"] },
        }),
      );
      expect(
        audit.violations,
        `WCAG 2.2 AA violations on Central sign-in (${scheme}, ${vp.width}x${vp.height})`,
      ).toEqual([]);
    }
  });
}
