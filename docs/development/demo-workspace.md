# Synthetic application demo

This demo creates a usable workspace through the application's real HTTP contracts, including official records, related identities, command receipts and audit history. All names, addresses, contact details and transactions are fictional; email addresses use `example.invalid`. It does not send real messages, payments or appointment requests, or configure model connections and credentials.

The dataset and scripts live in [`application/demo/`](../../application/demo/). Generated records live in an **external workspace**, separate from the operator's data. The demo uses its own ignored `demo/config.local.json` and leaves `application/config.local.json` unchanged.

## First-time setup

Prepare the project Python environment and npm dependencies using the [repository setup instructions](../../README.md#prepare-a-development-checkout). Run all commands below from `application/`. They invoke `.venv/bin/python` explicitly, so activating the environment or having a system `python` command is not required.

The npm tooling uses the same `application/.venv` environment by default. If a build reports stale contracts, clear any interpreter override with `unset EPM_PYTHON` and run `.venv/bin/python -m pip install -e '.[dev]'` before rebuilding. The development dependencies pin FastAPI and Pydantic to reproduce the checked-in contracts.

### 1. Generate the workspace

Choose a new, empty directory outside the repository:

```bash
.venv/bin/python demo/seed.py --workspace "$HOME/Desktop/Property-Management-Data/synthetic-demo"
```

The generator initializes the workspace and writes `demo/config.local.json` pointing to it. It also creates a sibling directory named `<workspace-name>-demo-runtime` containing the request journal, captured scenario date, runtime configuration and record catalog.

For the example above:

```text
~/Desktop/Property-Management-Data/
├── synthetic-demo/                 Workspace database, files and manifest
└── synthetic-demo-demo-runtime/    Generator journal, catalog and verification report
```

### 2. Verify the generated scenarios

Run verification immediately after generation:

```bash
.venv/bin/python demo/verify.py
```

The verifier checks exact record counts, ownership membership and percentages (including a property assignment for every owner), tenant and provider IDs, expense-group totals, provider links, funded deposits, signed lease clauses, late-fee policy versions, and vacancy and rent scenarios. It uses read-only SQL and real API reads, checks SQLite integrity and foreign keys, and validates the current application schema. It prints the result and saves `verification.json` in the sibling runtime directory.

Verification assumes the original scenario date and records. Manual edits or date rollover can change the expected results; see [Dates and repeatability](#dates-and-repeatability).

### 3. Build and open the browser UI

```bash
npm run build
.venv/bin/python demo/serve.py
```

Open **http://127.0.0.1:8001/properties**. Explore the existing Home, Properties, Owners, Leasing, Money, Maintenance and Providers workflows, including related conversations and Tasks. Stop the server with Ctrl+C.

After updating server code, restart the launcher. If an older running server rejects a clicked link with `transport_origin_required`, paste the URL directly into the browser's address bar; the corrected transport policy permits public app-page navigation while keeping cross-site API reads and writes blocked.

The launcher reads `demo/config.local.json` and serves the compiled UI from `apps/web/dist`. It requires neither wheel packaging nor frontend staging. Rebuild with `npm run build` after frontend changes, then restart the launcher.

## Open an existing demo

Once generation and the frontend build are complete:

```bash
.venv/bin/python demo/serve.py
```

To use another port or a separate demo configuration:

```bash
.venv/bin/python demo/serve.py --config /absolute/path/to/demo-config.json --port 8002
```

Open the corresponding loopback URL, for example `http://127.0.0.1:8002/properties`.

## Included scenarios

| Group                                    | Properties                                                      | Scenario/activity                                                                                                                                                         |
| ---------------------------------------- | --------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Local operator                           | 4: vacant cottage, rented home, rented office, two-suite office | 2 maintenance issues including 1 upcoming furnace appointment, 2 communications, 12 expenses; Operator Office includes 2 recurring add-on charges (USD 150.00 flat reserved parking + USD 75.00 prorated common-area utility) and 1 `Returned (NSF)` check receipt (`Check •••• 7731`) replaced by a bank transfer |
| Morgan Chen (Owner 1)                    | 2 rented homes                                                  | 2 maintenance issues including 1 routine inspection appointment, 1 unpaid rent expectation with follow-up Task, 1 residential initial + daily late-fee scenario (USD 50.00 initial + USD 10.00/day, capped at USD 100.00; prior month accrued 9 days to USD 130.00, capped to USD 100.00, USD 20.00 courtesy partial waiver, USD 80.00 paid via combined rent + late-fee check; current month unassessed for live preview), 1 communication, 8 expenses, 1 next-month rent prepayment |
| Sam Rivera (Owner 2)                     | 5: three condo units, rented home, rented office                | 5 maintenance issues including 2 urgent issues with 3 competing quotes each, 1 commercial percentage late-fee scenario on Owner 2 Office (5% capped at USD 250.00; prior month assessed USD 160.00 and unpaid), Riverbend Condo 102 holds USD 100.00 unapplied tenant overpayment credit ready for 1-click apply, Riverbend Condo 103 has a USD 150.00 repair credit adjustment on current-month rent, 3 communications, 1 condition inspection draft, 20 expenses, 1 repair appointment |
| Local operator + Morgan + Sam            | Alder House — Co-owned                                          | Vacant home with three current owners; leasing status deliberately unclassified to demonstrate status review; no fabricated lease or expenses                             |
| Morgan + Sam + Priya Shah + Elena Torres | Magnolia House — Four Owners                                    | Vacant home with four current client owners and no local-operator ownership; open for leasing now; no fabricated lease or expenses                                        |

The generated workspace contains:

| Record type                    |   Count |
| ------------------------------ | ------: |
| Properties / rentable Spaces   | 14 / 15 |
| Client owner identities        |      11 |
| Executed leases                |       9 |
| Recurring lease add-on charges |       2 |
| Rent credit adjustments        |       1 |
| Returned (NSF) rent receipts   |       1 |
| Tenants / lease participants   | 12 / 12 |
| Fully funded security deposits |       9 |
| Security deposit settlements   |       4 |
| Prepaid checks                 |       6 |
| Late-fee policy versions       |       5 |
| Late-fee assessments           |       4 |
| Late-fee waivers               |       2 |
| Late-fee receipts              |       2 |
| Owner rent reports             |       3 |
| Owner concerns                 |       2 |
| Providers                      |      20 |
| Paid expenses                  |      40 |
| Recorded communications        |       6 |
| Maintenance issues             |       9 |
| Appointments                   |       3 |
| Quotes                         |       6 |
| Condition reports              |       1 |
| Tasks                          |       7 |

Every occupied rental, including both rented offices, has monthly USD rent and an agreed deposit equal to one month's rent, with an actual deposit receipt. The vacant cottage, three co-owned homes and Harbor Offices' two vacant suites have no fabricated leases or deposits.

Open **Leasing → Lease terms** on the following synthetic leases to compare the signed rules.

| Lease | Proration | Notice and term end | Deposit terms |
| --- | --- | --- | --- |
| Maple House | Actual days | 30-day nonrenewal notice, then month to month | 21 days and 0% annual interest |
| Operator Office | 30-day month | 90-day extension request, renewal required | 45 days, interest rate unrecorded |
| Willow House | Full rent for a partial period | 30-day move-out coordination, fixed end | 14 days, interest rate unrecorded |
| Spruce House | Actual days | 30-day notice for month-to-month move-out | Same-day return and 2.5% annual interest |

The deposit windows start on the first vacant day. Clause references and rates are fictional contract examples. Generate a fresh demo to see the new terms. Resuming a seed keeps the original signed leases.

The **Late fees** card on Lease Details shows these fictional policies and their effective dates.

| Lease | Policy example |
| --- | --- |
| Maple House | USD 50 flat fee after 5 days. A second version starts next month and charges 3% of current unpaid rent after 7 days when at least USD 100 remains unpaid. It has a USD 15 minimum, a USD 75 cap, and applies to partial periods. |
| Birch Townhome | USD 50 initial charge plus USD 10 per day after 5 days, capped at USD 100 per period. |
| Spruce House | USD 10 per day after 5 days, capped at USD 60 per period. |
| Owner 2 Office | One-time fee of 5% of unpaid rent at the end of the 5-day grace period, capped at USD 250 per period. |

Alder House has the local operator (50%), Morgan (25%) and Sam (25%) as owners. Magnolia House has Morgan, Sam, Priya and Elena with 25% each. Sequoia House — Ten Owners is a vacant home owned by ten individual client owners with 10% each, without local-operator ownership; it is open for leasing now and has no fabricated lease or expenses. Its directory card shows five owner names and a link to the remaining five. These are additional properties, not changes to the original expense groups. Every owner has at least one current property assignment; sole owners have a recorded 100% share. These percentages are explicit synthetic facts, not inferred equal shares. Use a fresh workspace after this dataset change so the request journal and catalog describe the same scenarios.

Leasing status is independent of occupancy: seven occupied properties are **Not open for leasing**; occupied Riverbend Condo 101 and Willow House — Prepaid are **Open for leasing later**. Willow House opens May 1, 2027; Riverbend Condo 101 opens at its current contract end. Vacant Cedar Cottage is **Open for leasing now**. These dates describe leasing intentions, not scheduled move-outs or lease termination.

Willow House's lease, initial rent term and participant period end at the exclusive boundary May 1, 2027, making April 30 its last covered day. This aligns with its May 1 leasing opening without declaring an actual move-out. Generate a fresh demo to apply changed contract dates: existing executed leases cannot be edited or overwritten by a seed retry.

All 20 providers have category assignments, service areas and links to property expenses. The seven categories cover plumbing, HVAC, electrical, landscaping, appliance repair, general maintenance and legal/attorney services.

Maple House has two tenants: Alex Morgan and Sam Patel. Spruce House is shared by three college students: Avery Lane, Maya Chen and Leo Bennett. Each household has one primary tenant and the remaining residents are co-tenants on the same lease. Rent and deposits are recorded per lease, not per resident. The other seven rented properties each have one tenant; office tenants are organizations.

Every demo tenant has a fictional masked official ID ending in `DEMO` (passport for people, business registration for office organizations). Alex Morgan also has an Oregon driver's license ending in `TEST`, demonstrating multiple IDs on one tenant. No real ID numbers or scans are used. This satisfies the recording prerequisite for lease execution.

Every demo provider also has a fictional license record ending in `DEMO`, satisfying the maintenance-assignment prerequisite. Provider full numbers are optional; the demo does not seed any. Generate a fresh demo workspace to apply ownership/ID changes; the seeder does not rewrite an existing journal's completed records.

Harbor Offices is one property with two independently rentable spaces: Suite 100 and Suite 200. Both are vacant and open for leasing now. The demo therefore has 14 properties and 15 spaces; occupancy and leasing-status counts describe spaces. Five spaces are open for leasing now. Vacant Alder House — Co-owned deliberately has an unclassified leasing status: its property card shows **Occupancy or leasing status needs review**, and the **Review status** filter includes it. This is a status-information gap, not a Maintenance issue. Use a fresh workspace to see this scenario; an existing demo journal retains its original records.

Harbor Property Holdings LLC (Demo) and the local operator each own a 50% share of Harbor Offices. The Owners directory shows Harbor Property Holdings LLC as an organization.

Office properties are included in the property totals. The three Riverbend condo properties share a building address but have distinct unit addresses and one rentable Space each. This follows the current model: residential properties have exactly one rentable Space; multiple office suites are supported, while a residential multi-Space building aggregate is not.

Owner 1's inspection appointment belongs to a separate low-priority plumbing issue. The unpaid-rent scenario lives in Finance and Tasks rather than Maintenance. The condition report remains a reviewable pre-move-in draft, and quotes remain available for comparison without an automatic acceptance.

**Birch Townhome — Rent Follow-up** (`Lease Section 6(b) — Late Charge Policy`, USD 50.00 initial + USD 10.00/day after a 5-day grace period, capped at USD 100.00) begins in the prior month: its prior-month late fee accrued across 9 delinquent days (`USD 50.00 + 8 × USD 10.00 = USD 130.00`, capped at `USD 100.00`), received a USD 20.00 first-time courtesy partial waiver, and had the remaining USD 80.00 paid alongside prior-month rent in a single combined check (`Check •••• 4412`) on the first of the current month so **Money → Reporting** immediately shows **Late fees received: USD 80.00**; its current-month rent remains unpaid and automatically assesses once past the grace period (visible directly on the Rent due detail page, Lease Details, and **Money → Late fees**, where you can waive it per occurrence or at the lease level). **Owner 2 Office** (`Commercial Lease Exhibit C §4 — Late Payment Charge`, 5% of unpaid rent capped at USD 250.00 after a 5-day grace period) also begins in the prior month: its prior-month rent was paid late and its USD 160.00 assessed late fee (`USD 3,200.00 × 5.00%`) remains **Unpaid** in **Money → Late fees** for payment, waiver, or void testing.

Maintenance includes 1 issue in Portland, 3 in Austin, 3 in Princeton and 2 in New York, including the original issues. Austin adds office lighting and a dripping tap at Birch Townhome; Princeton adds a kitchen outlet at Spruce House and uneven office cooling; New York adds a slow drain at Riverbend Condo 103. These additions do not create extra appointments or quotes. Generate a fresh workspace to see the complete updated dataset; verification checks the persisted issue totals by city.

## Dates and repeatability

The 14 properties use fictional street addresses in four cities. Property time zones are resolved by the application from their addresses:

| Location      | Properties                                                                                 | Time zone           |
| ------------- | ------------------------------------------------------------------------------------------ | ------------------- |
| Portland, OR  | Sequoia House, Alder House, Magnolia House, Harbor Offices, Cedar Cottage, Maple House (6) | America/Los_Angeles |
| Austin, TX    | Operator Office, Birch Townhome, Willow House (3)                                          | America/Chicago     |
| Princeton, NJ | Spruce House, Owner 2 Office (2)                                                           | America/New_York    |
| New York, NY  | Riverbend Condo 101, 102 and 103 (3)                                                       | America/New_York    |

Verification checks this distribution, persisted addresses and resolved time zones. Seeded appointments, conversations and the rent follow-up use their property's time zone. The property, tenant, ownership and financial scenarios retain their existing counts. To apply these locations, generate a fresh workspace; resuming an existing journal preserves its original addresses.

The first generation captures today's date in `America/Los_Angeles` for the scenario and its rent periods. Lease move-in and execution use the scenario date or the property's current local date, whichever is later. Rent is scheduled through the following month: one current-month expectation remains unpaid and an actual prepayment is allocated to next month. On the first day of the month, current-month rent is due rather than late.

Dates age normally. To refresh an interactive demo, generate into a new empty directory using the current date. For controlled fixtures, the generator accepts `--as-of YYYY-MM-DD`; this sets scenario dates without freezing the application clock.

## Resume or customize generation

Rerun the same seed command with the same workspace path to resume an interrupted run. Original keyed requests are journaled before submission, and completed steps reuse their recorded results without creating duplicate records.

For a fresh execution attempt, the seeder advances a stale demo draft’s move-in date to the property’s current date to keep the demo current. If the draft’s contract has already expired, use a fresh destination. A pending execution reuses its saved dates and request identity.

The generator refuses a populated destination without its own journal and does not reset or delete a workspace. Keep the sibling runtime directory with its workspace so the journal and scenario catalog remain available. After changing `dataset.json`, use a new empty destination; an existing journal retains its original records.

Use `--local-config` to keep another demo or test fixture's launcher configuration separate:

```bash
.venv/bin/python demo/seed.py \
  --workspace "$HOME/Desktop/Property-Management-Data/new-demo" \
  --local-config /absolute/path/to/demo-config.json
.venv/bin/python demo/verify.py --config /absolute/path/to/demo-config.json
.venv/bin/python demo/serve.py --config /absolute/path/to/demo-config.json
```

The seeded client-owner expense uses the property’s effective local date, so it stays within the current ownership period when Eastern properties roll over before Pacific properties. Synthetic prepaid check deposits use dates distinct from the bank-transfer fixtures. The verifier evaluates Birch’s seeded unpaid rent using the property’s effective local date. Date-sensitive rent, deposit and check filters are compared with the current ledger, so a valid empty bucket after a date change is accepted. The verifier still requires the seeded missed-rent and payment-history examples.

## Validate the tooling

From `application/`:

```bash
ruff check --config pyproject.toml demo/seed.py demo/serve.py demo/verify.py demo/test_demo.py
ruff format --check --config pyproject.toml demo/seed.py demo/serve.py demo/verify.py demo/test_demo.py
node scripts/python.mjs -m pytest demo/test_demo.py -q
```

For everyday operation and data protection, use the [operator manual](../../manual/README.md). Build and packaging details belong in the [repository README](../../README.md#production-build-and-packaging-instructions).

The CLI, hosted provisioning, and hosted local-test harness run the same ordered
seed plan. Hosted provisioning uses the production API in-process without
network access, including multipart evidence uploads. Its scratch metadata
preserves the original seed date on retry. The generated portfolio includes
deposit settlement lifecycle examples, prepaid checks, owner rent reports,
owner concerns, and linked expense and report evidence.
