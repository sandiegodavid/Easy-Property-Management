import { defineConfig } from "@playwright/test";
export default defineConfig({
  testDir: "./apps/web/tests-hosted",
  testMatch: "managed-form.spec.ts",
  outputDir: "test-results/managed-form",
  use: {
    baseURL: "https://synthetic-operator.example.invalid",
    ignoreHTTPSErrors: true,
    launchOptions: {
      args: ["--host-resolver-rules=MAP synthetic-operator.example.invalid:443 127.0.0.1:18750"],
    },
  },
  webServer: {
    command:
      "node scripts/python.mjs -m pytest --import-mode=prepend -s scripts/managed_form_server.py",
    url: "https://127.0.0.1:18750/__test__/ready",
    ignoreHTTPSErrors: true,
    stdout: "pipe",
  },
});
