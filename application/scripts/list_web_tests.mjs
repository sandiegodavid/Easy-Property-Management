import { readdirSync } from "node:fs";

const specs = readdirSync("apps/web/tests")
  .filter((name) => name.endsWith(".spec.ts"))
  .sort();

for (const name of specs) {
  console.log(`npm run test:web -- apps/web/tests/${name}`);
}
