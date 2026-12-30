import { defineConfig } from "@playwright/test";

export default defineConfig({
  testDir: "./apps/web/tests-hosted",
  testMatch: "multi-user.spec.ts",
  outputDir: "test-results/multi-user",
  timeout: 60_000,
  use: {
    baseURL: "https://synthetic-team.example.invalid",
    ignoreHTTPSErrors: true,
    launchOptions: {
      args: ["--host-resolver-rules=MAP synthetic-team.example.invalid:443 127.0.0.1:18751"],
    },
  },
  webServer: {
    command:
      "EPM_ENABLE_MULTI_USER_FIXTURE_HARNESS=1 node scripts/python.mjs -m pytest --import-mode=prepend -s scripts/multi_user_harness_server.py",
    url: "https://127.0.0.1:18751/__test__/ready",
    ignoreHTTPSErrors: true,
    stdout: "pipe",
    timeout: 90_000,
  },
});
