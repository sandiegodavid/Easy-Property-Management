# UI Interaction Test Defects, Deviations & Reproduction Summary — 2026-12-13

Extracted from [interaction-test-results-2026-12-13.md](./interaction-test-results-2026-12-13.md) (Target: `http://localhost:18802/`).

---

## 1. Confirmed Defects & Errors (with Reproduction Steps)

### 1.1 `G-05` — Maintenance status filters overflow 320 px viewport
- **Source:** [L1196](./interaction-test-results-2026-12-13.md#L1196), [L1334–L1340](./interaction-test-results-2026-12-13.md#L1334-L1340)
- **Steps to reproduce:**
  1. Set the browser viewport to `320 × 800 px`.
  2. Open `http://localhost:18802/maintenance` with the Issues tab selected.
  3. Observe the four status checkboxes (`Open`, `In progress`, `Resolved`, `Cancelled`).
- **Expected:** All controls fit within 320 px with no horizontal scrolling.
- **Actual:** `document.documentElement.scrollWidth` is `349 px`. The `Cancelled` label occupies `x=266–349 px` and is clipped by 29 px (fits at 390 px).

### 1.2 `H-03` — Generic linked Open task omitted from Home owner-concern row
- **Source:** [L100–L108](./interaction-test-results-2026-12-13.md#L100-L108), [L1205](./interaction-test-results-2026-12-13.md#L1205) (Slice 3.7)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/maintenance?record=concern&id=7d5bbd8d-8d27-4773-8af7-9bec6fa1c21c`.
  2. Use the standard task-create form; set Related record to Owner concern and select `[UI-TEST] Conversation owner check-in`; create `[UI-TEST] Home concern follow-up` as an Open task.
  3. Verify the concern detail lists the task in **Follow-up tasks**.
  4. Open `http://localhost:18802/home/collections/needs_action?horizonDays=7&fromOn=2026-12-01&throughOn=2026-12-13&limit=50` and inspect the concern row.
- **Expected:** The concern row exposes `View follow-up task` for its open child task.
- **Actual:** Concern detail lists the Open task, but the Home row has no `View follow-up task` link (only tasks created via `owner_concern.follow_up` appear there).

### 1.3 `P-03` — Property-scoped issue create does not preselect property
- **Source:** [L173–L175](./interaction-test-results-2026-12-13.md#L173-L175), [L1212](./interaction-test-results-2026-12-13.md#L1212)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/properties/c8f5b8d3-ccfa-455a-8ea4-f1702084e8ad/maintenance` for `[UI-TEST] Property Creation`.
  2. Click `Record new issue` (navigates to `http://localhost:18802/maintenance?workflow=maintenance.issue.create&propertyId=c8f5b8d3-ccfa-455a-8ea4-f1702084e8ad`).
  3. Inspect `Property (required)`.
- **Expected:** `[UI-TEST] Property Creation` is preselected.
- **Actual:** `Choose…` is selected.

### 1.4 `P-08` — `+6 months` coverage review date preset returns wrong calendar date
- **Source:** [L249](./interaction-test-results-2026-12-13.md#L249), [L1217](./interaction-test-results-2026-12-13.md#L1217)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/coverage/property/c8f5b8d3-ccfa-455a-8ea4-f1702084e8ad/maintenance` with app date Dec 13, 2026.
  2. Click `+6 months`.
- **Expected:** `Jun 13, 2027` (six calendar months after Dec 13).
- **Actual:** `Jun 11, 2027`.

### 1.5 `T-02` — Duplicate tenant name saves without confirmation
- **Source:** [L301–L309](./interaction-test-results-2026-12-13.md#L301-L309), [L1222](./interaction-test-results-2026-12-13.md#L1222)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/tenants?workflow=tenant.create`.
  2. Enter existing seeded tenant name `Maya Chen`, select `Person`, and enter email `ui-test-tenant@example.invalid`, State ID ending `T001`, country `US`, state `OR`.
  3. Submit `Create tenant`.
- **Expected:** A `Possible duplicate` alert and explicit `confirmedNewParty` confirmation before saving.
- **Actual:** Saves a second tenant identity with the same display name and no duplicate alert or confirmation checkbox.

### 1.6 `T-03` — Resolving a preferred-contact reference breaks autosave and blocks contact removal
- **Source:** [L347–L355](./interaction-test-results-2026-12-13.md#L347-L355), [L1223](./interaction-test-results-2026-12-13.md#L1223)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/tenants?identity=1bf5c916-a2dd-4fc6-b370-8337c766f700` and confirm Preferred contact is `ui-test-tenant@example.invalid`.
  2. Open Remove at `http://localhost:18802/parties?workflow=party.contact.archive&target=1bf5c916-a2dd-4fc6-b370-8337c766f700&child=6fff6ac1-53f3-4fe3-a527-bc9c8c9c8571`.
  3. Click **Add resolve contact references entry**. Choose `ui-test-tenant-secondary@example.invalid` as Replacement contact method id; set Role to `tenant` and Role record id to `1bf5c916-a2dd-4fc6-b370-8337c766f700`.
  4. Observe autosave state: `Please review your form` and `Recovery payload does not match the registered form.`
  5. Check **I confirm this action** and click **Remove contact details**.
- **Expected:** Accepts reference replacement, removes the contact, and updates Preferred contact.
- **Actual:** Recovery-payload error remains; removal does not complete and preferred contact is unchanged (reproduced twice).

### 1.7 `L-08` — Printable inspection renders a trailing blank second page
- **Source:** [L427](./interaction-test-results-2026-12-13.md#L427), [L433](./interaction-test-results-2026-12-13.md#L433), [L1233](./interaction-test-results-2026-12-13.md#L1233) (Slice 3.10)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/inspections/20ab917b-4116-4726-b290-57ae4f7ecec0`.
  2. Expand **Printable inspection**.
  3. Leave **Include photo previews** and **Include report and observation notes** unchecked.
  4. Click **Print inspection**.
- **Expected:** One-room, one-observation report fits on 1 page with no trailing blank page.
- **Actual:** Chrome Print Preview reports 2 pages; page 2 is blank except for header/footer.

### 1.8 `M-04` — Blank expense submission omits required `Merchant / payee name` from validation summary
- **Source:** [L637](./interaction-test-results-2026-12-13.md#L637), [L1238](./interaction-test-results-2026-12-13.md#L1238)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/money?workflow=finance.expense.create`.
  2. Leave all fields blank.
  3. Click `Record paid expense`.
- **Expected:** Validation summary identifies every required field, including `Merchant / payee name`.
- **Actual:** Summary lists amount, category, description, paid on, and property, but omits `Merchant / payee name`.

### 1.9 `M-06` — Completed deposit settlement result reports gross refund as still due
- **Source:** [L701](./interaction-test-results-2026-12-13.md#L701), [L1240](./interaction-test-results-2026-12-13.md#L1240)
- **Steps to reproduce:**
  1. On `http://localhost:18802/money?record=deposit&id=be2d90a0-8f6f-4dd5-bbe3-7f104523cc78`, prepare a settlement for a USD 500 held receipt and approve the USD 500 refund.
  2. Record refunds totaling USD 500 (e.g., USD 200 and USD 300).
  3. Open settlement detail and verify **Refund still due** is `USD 0.00`.
  4. Complete the settlement at `http://localhost:18802/money?workflow=finance.deposit_settlement.complete&target=be2d90a0-8f6f-4dd5-bbe3-7f104523cc78&child=bd341f22-7863-485c-8d79-10a50b1e81c3`.
- **Expected:** Success result reports no refund due (`USD 0.00`).
- **Actual:** Completed result says **Refund due USD 500.00** (while also showing USD 500.00 already refunded); same gross-vs-remaining mismatch appeared in replacement approval/completion.

### 1.10 `M-06` — Interest calculator omits lease term start/end dates on initial form
- **Source:** [L691](./interaction-test-results-2026-12-13.md#L691), [L703](./interaction-test-results-2026-12-13.md#L703), [L1240](./interaction-test-results-2026-12-13.md#L1240)
- **Steps to reproduce:**
  1. Open the synthetic lease's settlement and choose **Add settlement credit** → `Interest`.
  2. Inspect the Simple interest calculator before editing.
- **Expected:** Lease interest principal, rate, and applicable start/end dates are prefilled per M-06.
- **Actual:** Principal (`USD 500`) and rate (`3%`) are populated, but **Starts on** and **Ends on** are blank.

### 1.11 `M-06` — Printable deposit statement renders trailing blank pages (pages 3–4 of 4)
- **Source:** [L695](./interaction-test-results-2026-12-13.md#L695), [L1240](./interaction-test-results-2026-12-13.md#L1240) (Slice 3.15)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/money?record=settlement&id=9aff8d20-8e02-47d5-877e-45c6d41172d0`.
  2. Expand **Preview deposit statement**.
  3. Click **Print deposit statement**.
- **Expected:** Concise print preview containing only pages with statement content.
- **Actual:** Chrome reports 4 pages; pages 3 and 4 are blank except print headers/footers.

### 1.12 `M-07` — Scheduled-check inline warning contradicts receipt submission validation
- **Source:** [L839–L854](./interaction-test-results-2026-12-13.md#L839-L854), [L1241](./interaction-test-results-2026-12-13.md#L1241)
- **Steps to reproduce:**
  1. With check `265e97bc-1c8a-4d06-b50f-34903f7c1e1d` Scheduled on unpaid Dec expectation `f2053c8a-79ec-4121-980b-a8258b38076b`, open the expectation and choose **Record payment**.
  2. Leave USD 1,950 allocated, choose Bank transfer, enter masked reference `Transfer •••• 1204` and note.
  3. Submit at `http://localhost:18802/money?workflow=finance.rent_receipt.create&target=e6f8a1be-eb34-47ba-952b-5d81eb69ae30&child=f2053c8a-79ec-4121-980b-a8258b38076b`.
- **Expected (per inline message):** *"If rent was paid another way, you can continue here"* — payment from another source can be recorded.
- **Actual:** Fails with *"This rent period has a scheduled prepaid check. Deposit, return, or void the prepaid check before recording another rent payment."* (Also blocks constructing the `Link existing receipt` test.)

### 1.13 `M-08` — Explicit owner-report receipt adoption picker has no candidates and rejects mode
- **Source:** [L931](./interaction-test-results-2026-12-13.md#L931), [L1242](./interaction-test-results-2026-12-13.md#L1242) (Slice 3.14)
- **Steps to reproduce:**
  1. Create active manual receipt `f187d1bf-60de-4098-91b2-61687d76a0b3` (USD 50, Check •••• 1210, Dec 13, 2026, Morgan Chen) allocated to Dec expectation `f2053c8a-79ec-4121-980b-a8258b38076b`.
  2. Create Pending owner report `74f95ddf-a801-4955-95db-f585a9e9bac7` for the same owner, lease, amount, method/reference, and date; upload supporting evidence.
  3. Open Verify owner rent report, choose **Create a new receipt**, enter matching allocation, confirm, and submit → duplicate detection shows **Start explicit adoption review**.
  4. Open `/money?workflow=owner_rent_report.verify&target=74f95ddf-a801-4955-95db-f585a9e9bac7&resume=793e0978-6133-4be0-856a-149b325d0189`, choose **Link an existing receipt**, enter review note and confirmation, and submit.
- **Expected:** Matching receipt appears in selector and can be explicitly adopted.
- **Actual:** Selector contains only `Choose…`; submission fails with `Choose exactly one receipt verification mode`.

### 1.14 `MT-05` / `P2-TK-04` / `P2-TK-05` — Required `Message / notes` validation omits field name (`Choose or enter .`)
- **Source:** [L1090](./interaction-test-results-2026-12-13.md#L1090), [L1250](./interaction-test-results-2026-12-13.md#L1250), [L1385–L1391](./interaction-test-results-2026-12-13.md#L1385-L1391), [L1404](./interaction-test-results-2026-12-13.md#L1404) (Slice 3.3)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/conversations` and click **Record conversation** (or open `http://localhost:18802/conversations?workflow=communication.create&entityType=owner_concern&entityId=1d476c9c-788a-4205-88fe-90d6e4400377`, or **Admit message** on `/conversations?intake=true`).
  2. Leave Subject and Message / notes blank (and Participants empty on standalone).
  3. Submit.
- **Expected:** Required-field feedback names `Subject`, `Message / notes` (and `Participant`).
- **Actual:** Validation summary displays `Choose or enter subject.` and `Choose or enter .` (missing field label).

### 1.15 `P2-TK-05` — File import succeeds with no file selected
- **Source:** [L1265](./interaction-test-results-2026-12-13.md#L1265), [L1453–L1460](./interaction-test-results-2026-12-13.md#L1453-L1460) (Slice 3.6)
- **Steps to reproduce:**
  1. Open `http://localhost:18802/conversations?intake=true` and click **Import file**.
  2. Leave the attachment selector empty.
  3. Enter subject `[UI-TEST] File import without attachment`, message `[UI-TEST] Synthetic test content; attachment intentionally absent.`, and origin system `ui_test`.
  4. Click **Import source evidence**.
- **Expected:** Import requires at least one selected file or routes to Admit message.
- **Actual:** Succeeds with `Retained source saved`, Evidence status `Ready`, Attachment count `0`.

### 1.16 `P2-TK-05` / `G-08` — Wrong-order file manifest on resume enters `outcome_unknown` instead of preflight rejection
- **Source:** [L45](./interaction-test-results-2026-12-13.md#L45), [L1265](./interaction-test-results-2026-12-13.md#L1265), [L1462](./interaction-test-results-2026-12-13.md#L1462) (Slice 3.9)
- **Steps to reproduce:**
  1. Open `/conversations?intake=true`, click **Import file**, select `small-01.txt` then `one.txt` (roles: Source attachment, Raw source), enter `[UI-TEST] Ordered manifest replay` + content, and click **Save and close**.
  2. Resume the saved form from `/settings/recovery`.
  3. Reselect the same two files in reverse order (`one.txt` then `small-01.txt`) and click **Import source evidence**.
- **Expected:** Reject the mismatched ordered SHA-256 manifest inline before submission.
- **Actual:** Enters `Submission needs checking` ("The response was interrupted. Reconcile the original attempt before continuing."); Check/Retry stay unknown until Fix and continue or Discard.

---

## 2. Service Availability Issues & Unresolved Behaviors

| Area | Issue / Observation | Reproduction / Notes | Source |
| --- | --- | --- | --- |
| **Settings (`S-05/S-06`)** | **Backup & recovery details unavailable** | Open `http://localhost:18802/settings` → under **Data and backup**, "Backup and recovery details are currently unavailable." persists after clicking **Refresh recovery status** with no inline error detail. | [L51–L61](./interaction-test-results-2026-12-13.md#L51-L61), [L1363–L1365](./interaction-test-results-2026-12-13.md#L1363-L1365) |
| **Late fees (`M-03`)** | **Nightly assessment status unavailable** | Open `http://localhost:18802/money?tab=late_fees` → status panel shows `Nightly assessment status is unavailable.` with no retry action or error details. | [L541](./interaction-test-results-2026-12-13.md#L541), [L631](./interaction-test-results-2026-12-13.md#L631) |
| **Providers (`PR-02`)** | **`Save and leave` prompt stuck on `Unsaved changes`** | Edit Notes on provider `659b572c-db3f-4471-ab36-0c91990f77bb` before autosave settles → **Save and close** → **Save and leave** keeps prompt open with `Unsaved changes` (needs controlled re-test). Also, no-change **Save and close** creates an unfinished Recovery draft. | [L1120](./interaction-test-results-2026-12-13.md#L1120), [L1153–L1160](./interaction-test-results-2026-12-13.md#L1153-L1160), [L1174](./interaction-test-results-2026-12-13.md#L1174) |
| **Providers (`PR-03`)** | **Internal terms in validation & autosave timing** | Category assignment empty submit shows `Choose or enter category id.` / `displayed category revision` instead of visible labels. Child creation required a second click when submitted before autosave settled. | [L1122](./interaction-test-results-2026-12-13.md#L1122) |
| **Money (`M-01`)** | **Lease summary vs. sync preview wording mismatch** | Lease `d8cf3863-f893-427d-aa56-ec739e3cde0d` says `No active rent periods recorded. First missing date Dec 22, 2026.`, while **Review missing periods** says `No new rent charges through this date` and lists 4 active future periods (Slice 3.12). | [L477–L481](./interaction-test-results-2026-12-13.md#L477-L481), [L491](./interaction-test-results-2026-12-13.md#L491) |
| **Concerns (`MT-05`)** | **Blank summary patch is a silent no-op** | `owner_concern.patch` with blank Summary returns `Owner concern updated` with no validation error while retaining prior values. | [L1058](./interaction-test-results-2026-12-13.md#L1058) |
| **Concerns (`MT-05`)** | **Double-submit needed after validation error** | On `owner_concern.in_progress` and `owner_concern.open` (reopen), first post-edit submit still showed the prior confirmation error; second submit succeeded. | [L1060](./interaction-test-results-2026-12-13.md#L1060), [L1072](./interaction-test-results-2026-12-13.md#L1072) |
| **Search (`G-02`)** | **Transient input/URL mismatch during debounce** | Replacing `A` with `Alder` briefly shows `Alder` in input while URL has `?q=A` until debounce completes (observation only). | [L22–L29](./interaction-test-results-2026-12-13.md#L22-L29) |

---

## 3. Plan-to-UI Deviations & Missing Controls

- **`P-03` Global Leasing route:** Plan used `/leases` (which returns `Page unavailable`); the actual directory route is `/leasing` (detail routes remain `/leases/:id`). ([L183](./interaction-test-results-2026-12-13.md#L183))
- **`P-03` / `P2-TK-04` Property Conversations filters:** `/properties/:id/conversations` renders no filter or search controls (only available on `/conversations`). ([L187](./interaction-test-results-2026-12-13.md#L187))
- **`P-08` Coverage review history:** Already implemented — `Earlier reviews (N)` renders in `coverage.tsx` once ≥2 reviews exist; the `P-08` fixture only had 1 review (`previousReviews.length === 0`). ([L247](./interaction-test-results-2026-12-13.md#L247))
- **`M-01` Payment lookup by reference:** `Find a payment` only exposes Amount, Received from/to, and Record status — no reference field (Slice 3.13). ([L487](./interaction-test-results-2026-12-13.md#L487))
- **`M-04` Expenses filters:** `spaceId` and lease-scope filters are not rendered. ([L645](./interaction-test-results-2026-12-13.md#L645))
- **`M-05` Deposits queue:** `spaceId` picker is not rendered. ([L673](./interaction-test-results-2026-12-13.md#L673))
- **`M-08` Owner-reported rent filters:** `ownerId` and `propertyId` selectors are absent. ([L868](./interaction-test-results-2026-12-13.md#L868), [L921](./interaction-test-results-2026-12-13.md#L921))
- **`M-10` Reports:** Owner filter is not rendered. ([L465](./interaction-test-results-2026-12-13.md#L465))
- **`MT-01` Maintenance directory defaults & filters:** Clean `/maintenance` and `Clear filters` check all 4 statuses (`open,in_progress,resolved,cancelled`) instead of `open,in_progress`; `Reported by` has no `reporterPartyId` selector (only Any / Named contact / You). ([L957–L961](./interaction-test-results-2026-12-13.md#L957-L961))
- **`PR-01` Provider directory:** `propertyId` filter is absent from More filters. ([L1110](./interaction-test-results-2026-12-13.md#L1110))
- **`P2-FL-01` Evidence archive controls:** Lease and Expense metadata views expose no archive-association action (unlike inspection, deposit deduction, and maintenance). ([L1470](./interaction-test-results-2026-12-13.md#L1470), [L1472](./interaction-test-results-2026-12-13.md#L1472), [L1486](./interaction-test-results-2026-12-13.md#L1486))
- **`L-09` Inspection template catalog:** Catalog cards expose no History control. ([L447](./interaction-test-results-2026-12-13.md#L447))
- **`G-04` / `S-01` Theme baseline:** Actual default is `Use system appearance` rather than `Light`. ([L35](./interaction-test-results-2026-12-13.md#L35), [L1344](./interaction-test-results-2026-12-13.md#L1344))

---

## 4. Environment, Fixture & Tooling Blockers (Not Product Defects)

- **HTTP status / `5xx` observability:** The browser surface did not expose endpoint HTTP statuses/network responses; `curl` to `localhost:18802` could not connect from the sandbox (`ERR_BLOCKED_BY_CLIENT` on direct file URL). ([L1188](./interaction-test-results-2026-12-13.md#L1188), [L1484](./interaction-test-results-2026-12-13.md#L1484))
- **`M-11` Restart/backup validation (`BLOCKED`):** `local-test/compose.yaml` has no `/opt/epm/pilot0/operator_backup_runner.py` off-host backup proxy, so container restart was blocked by project rules. ([L943](./interaction-test-results-2026-12-13.md#L943))
- **`G-07` / `G-10` / `G-11` (`BLOCKED`), `S-05/S-06` `503` recovery mode, `S-01` unknown-outcome retry:** Require controlled backend state/fault injection not available in this environment. ([L1198](./interaction-test-results-2026-12-13.md#L1198), [L1355](./interaction-test-results-2026-12-13.md#L1355), [L1363](./interaction-test-results-2026-12-13.md#L1363))
- **`L-06` / `L-08` Future-occupancy fixture:** App date (Dec 13, 2026) precedes synthetic lease occupancy start (Dec 22, 2026), blocking termination completion, early move-out, ordinary lease end, and finalized post-move-out inspection. ([L407](./interaction-test-results-2026-12-13.md#L407), [L437](./interaction-test-results-2026-12-13.md#L437))
- **`P2-TK-02` Follow-up `Due` filter:** Server classifies `due` only at exact equality `follow_up_at_utc == now`, which cannot be held in live UI. ([L273](./interaction-test-results-2026-12-13.md#L273))
- **Data-limited / unexposed branches:** Pagination/Load-more controls absent due to low record counts (`H-07`, `P-01`, `O-01`, `T-01`, `L-01`, `L-04` older notes, `MT-01`, `PR-01`); `Needs review` empty (`H-03`); no multi-fee rent period (`H-06`); no archived reporter (`MT-02`); null-URL footer (`G-01`); blocker-free disposable property for archive/restore (`P-07`).
- **Automation-only interruptions (resolved or tooling-specific):** `L-04` print-dialog `Input.dispatchMouseEvent` timeout ([L393](./interaction-test-results-2026-12-13.md#L393)); earlier file-chooser permission/timing blocks resolved via `waitForEvent('filechooser')` ([L1480](./interaction-test-results-2026-12-13.md#L1480)); native confirm timeouts in `G-03`/`L-09` ([L73–L80](./interaction-test-results-2026-12-13.md#L73-L80), [L449](./interaction-test-results-2026-12-13.md#L449)); positional `select` locator timeout in `L-08` ([L429](./interaction-test-results-2026-12-13.md#L429)).
