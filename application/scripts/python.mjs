import { spawnSync } from "node:child_process";
import { existsSync } from "node:fs";
import { fileURLToPath } from "node:url";

const root = fileURLToPath(new URL("../", import.meta.url));
const python = process.env.EPM_PYTHON || `${root}.venv/bin/python`;
if (!process.env.EPM_PYTHON && !existsSync(python)) {
  throw new Error("Create application/.venv and install the project dependencies. See README.md.");
}
const result = spawnSync(python, process.argv.slice(2), {
  cwd: root,
  env: { ...process.env, PYTHONPATH: `${root}apps/server` },
  stdio: "inherit",
});
if (result.error) throw result.error;
process.exit(result.status ?? 1);
