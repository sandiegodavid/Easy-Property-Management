# H07.1 · Provisioning foundation

[Automated Add Operator](automated-provisioning.md) · [Delivery plan](delivery-plan.md)

Development implementation only. The authenticated Admin bootstrap reports the server-selected profile, channel, verification scope, disabled automation, unverified worker, empty seed option, capacity decision and blockers. Local Docker blocks new creation in the UI and service. Hosted Pilot 0 retains manual creation. No issuer, controller, sender, worker or hosted rollout is enabled by this slice.

## Ownership and qualification

- The composition roots pin the profile and deployment. Startup compares the registry identity and retained job scopes. Effect requests and receipts carry the same scoped intent, fingerprint, target revision, epoch and fence. Adapter groups reject mixed scopes.
- [Admin](../../../database/admin-operations.md#provisioning_jobs) retains jobs, evidence references and invitation generations. [Inventory](../../../database/host-inventory.md#provisioning_effects) owns original effect results. The business schema is unchanged. Structural validation distinguishes incompatible copies even with the same greenfield revision name.
- All six legacy operation states stay inert for automation. Missing commitments and unowned provision operations block automatic placement without changing access, sending mail or synthesizing reservations. Manual provisioning and invitation actions exclude automated assignments. Protected inventory reconciliation remains required before rollout.
- Read-only Docker inspection found both existing containers healthy on the current development tag, image `sha256:dd994886ab342f41183521465a6f3124bf923222c3d803a4f8e27bab51d480cc`. The pre-H07 Admin volume had one operator, zero commitments, two successful source refreshes and 23 tables including Alembic. No restart, migration or reset. The image predates this change. On a separate temporary store the current local bootstrap ran twice with the same missing-commitment warning and creation disabled. Do not point a new build at the original volumes.

## Focused validation

163 backend checks passed across hosted schema, Admin control, HTTP and Free policy bootstrap. Four manual provisioning tests passed in a separate pytest invocation to isolate their fixture plugin.

| Area | Result |
| --- | --- |
| Admin and inventory baselines | Fresh initialization, exact re-open, incompatible copy rejection without mutation, dictionary checks, snapshot backup, fixed validation budgets and indexed due/expired reads |
| Ownership and isolation | Legacy state coverage, mismatched profiles, immutable results, stale receipts, duplicate job and outbox rejection, forged request rejection |
| Admin UI | Four Playwright component tests passed, including local blocked creation and hosted manual flow |
| Static checks | Ruff lint and format, module complexity, frontend lint, Prettier and TypeScript passed |

Next is H07.2 review and atomic admission. Keep the automatic action disabled. The later controller, protected recovery, delivery and claim checks require real evidence before rollout. No hosted deployment or qualification was performed.
