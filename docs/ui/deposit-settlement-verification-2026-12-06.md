# Deposit settlement verification

Reviewed December 6, 2026 on `2dc61cfd`. The review follows the operator from lease exit and account collection through preparation, evidence, approval, payments, completion, corrections, recovery, and statement output. It builds on the [December 5 verification](deposit-workflow-verification-2026-12-05.md) and [delivered audit follow-up](../active/deposit-workflow-audit-follow-up.md). The [remediation plan](../active/deposit-settlement-workflow-follow-up.md) orders the remaining work.

## Branch matrix

| Branch | Result | Evidence |
| --- | --- | --- |
| Lease ending, completed termination, early move-out, and missing or existing deposit account | Pass for the tested handoffs. Early move-out leaves the lease signed. | [Lease ending tests](../../application/apps/web/tests/lease-ending.spec.ts#L107), including open-ended termination and the account-to-settlement handoff after lease end. |
| Move-out date correction | Pass with no dependent records. Guidance gap when records block a correction. | [Lease ending correction test](../../application/apps/web/tests/lease-ending.spec.ts#L422), plus probe DS-04. |
| Deposit setup, partial or full receipt, overage, duplicate, and receipt correction | Pass in the tested cases. The account gives the next collection action and preserves void and replacement history. | [Money tests](../../application/apps/web/tests/money.spec.ts#L3513), including the full-receipt and overage branches in the settlement evidence test. |
| Prepare an eligible draft or prepare early with a reason | Pass at creation. Fail when an early draft becomes eligible after lease ending. | [Lease ending tests](../../application/apps/web/tests/lease-ending.spec.ts#L454), [zero-dollar settlement test](../../application/apps/web/tests/money.spec.ts#L3960), and probe DS-01. |
| Deadline validation | Property-local date test passed, and an early deadline has a separate override. | [Finance date test](../../application/apps/server/app/modules/finance/tests/test_money_summary.py#L730), [timing validation](../../application/apps/server/app/modules/finance/application/deposit_service.py#L2061). |
| Deductions, credits, interest, and evidence | Pass for the tested paths. Includes named evidence choices and source review, archived evidence, invalidated evidence, exact cents, and lost child-deletion recovery. | [Money interest test](../../application/apps/web/tests/money.spec.ts#L3418), [settlement evidence test](../../application/apps/web/tests/money.spec.ts#L4049), [Finance source tests](../../application/apps/server/app/modules/finance/tests/test_finance.py#L1016), and [inspection handoff tests](../../application/apps/web/tests/leasing-inspections.spec.ts#L1890). |
| Approval, concurrent changes, and zero receipts | Pass for approval and renewed confirmation after source changes. Fail for zero-receipt form readiness. The server rejected the invalid write. | [Money approval tests](../../application/apps/web/tests/money.spec.ts#L3874) and probe DS-02. |
| Partial, exact, duplicate, and corrected refunds | Pass for the tested paths. Follow-up installment shows the remaining approved amount. Duplication and replacement keep their recorded history. | [Money duplicate refund test](../../application/apps/web/tests/money.spec.ts#L3589), [Money partial refunds](../../application/apps/web/tests/money.spec.ts#L4300), and [completed-settlement refund protection](../../application/apps/server/app/modules/finance/tests/test_finance.py#L1082). |
| Complete with no refund or after exact payment | Pass through the offered next action. Fail for direct form readiness with an outstanding refund. The server rejected the invalid write. | [Zero-dollar completion test](../../application/apps/web/tests/money.spec.ts#L3960), [partial-to-exact completion test](../../application/apps/web/tests/money.spec.ts#L4300), and probe DS-03. |
| New receipt after approval, fully refunded account awaiting correction, void, and replacement | Pass for the tested cases. New receipts route the queue to Needs review and prevent completion. Replacement retains prior refunds and identifies the original settlement. | [Settlement corrections test](../../application/apps/web/tests/money.spec.ts#L4351). Partial refunds against a still-valid approval with additional receipts remain an explicit product behavior. |
| Money queue, reporting, and Home deadline | Pass for the tested scope, stage, and deadline branches. Includes replacement availability retry, money activity drill-down, Home Needs action and Upcoming. | [Queue scope and filters](../../application/apps/web/tests/money.spec.ts#L3392), [correction queue and reporting](../../application/apps/web/tests/money.spec.ts#L4351), and [Home deadline test](../../application/apps/web/tests/money.spec.ts#L4603). |
| Statement preview, print styles, and current account activity | Pass for the tested print rendering and separation of approved amounts from newer activity. Identification improvement remains. | [Statement assertions](../../application/apps/web/tests/money.spec.ts#L4460) and probe observation below. |
| Persistence, request replay, rollback, and validation | Focused backend tests passed. The selection includes settlement child recovery, stale parent revision, protected voids, and rejection of corrupted persisted receipt captures and evidence. | [Operator batch tests](../../application/apps/server/app/modules/operator/tests/test_financial_batches.py#L513) and [Finance restore validation tests](../../application/apps/server/app/modules/finance/tests/test_finance.py#L1451). Physical encrypted export and restore was verified by the preceding audit and was not rerun here. |

## Confirmed findings

The URLs identify disposable fixtures from the final run on `http://127.0.0.1:18746`. The IDs are useful for matching requests within the evidence. Recreate the fixture to repeat the steps.

### DS-01 · P1 · Early settlement draft gets stuck after lease ending

1. Create an executed lease, record a deposit receipt, then prepare a settlement while the lease is still signed. Confirm early preparation, enter a reason, and use a deadline on or after the planned move-out.
2. End the lease and record actual move-out. Open its draft settlement and choose **Edit deposit settlement**.
3. Change the review notes and save. Read the draft again and submit approval with its current account revision and approval fingerprint.

**Expected.** The original draft and its lines remain usable. If the current timing needs review, the form explains the change and provides a way to proceed.

**Actual.** Before approval says “This settlement timing requires explicit eligibility confirmation and reason.” The edit form has no eligibility control. The UI hides approval, and both edit and approval fail with the same message. The backend compares the stored presence of the early reason with current eligibility, while the patch contract has no way to resolve the difference.

**Evidence.** `/money?record=settlement&id=3e0f1d9e-2c5f-41cb-b051-9aec72eda9fa`. The edit URL is `/money?workflow=finance.deposit_settlement.patch&target=7710925c-1592-41dc-a345-023d0d4d53b6&child=3e0f1d9e-2c5f-41cb-b051-9aec72eda9fa`. Lease end and settlement detail returned 200. `PATCH /api/security-deposit-settlements/{id}` and `POST /api/security-deposit-settlements/{id}/approve` returned 409 `finance_conflict`. The rejected writes used the API probe, so Chromium logged no corresponding resource error. [Timing predicate](../../application/apps/server/app/modules/finance/application/deposit_service.py#L2061), [patch contract](../../application/apps/server/app/modules/finance/api/deposit_router.py#L80), [form fields](../../application/apps/web/src/workflows/deposit-context.tsx#L117).

### DS-02 · P2 · Zero-receipt approval enables Save before the required confirmation

1. Create a deposit account and prepare a settlement with no recorded receipts.
2. In **Approve deposit settlement**, check only **I confirm this action** and leave **Zero dollar closure confirmed** unchecked.
3. Select **Approve deposit settlement**.

**Expected.** Save stays disabled with a hint explaining the second confirmation. The form distinguishes an account with no receipts from an account where deductions leave no refund.

**Actual.** Save is enabled. The server rejects it with “Zero-dollar closure requires explicit confirmation.”

**Evidence.** `/money?workflow=finance.deposit_settlement.approve&target=2d2f7d58-5990-4790-beae-a17be19ed2a0&child=6afd19c3-6f38-414a-b845-41c879c905dc`. The form returned 200. `POST /api/security-deposit-settlements/{id}/approve` returned 409 `finance_conflict`, with one matching Chromium resource error. [Form readiness](../../application/apps/web/src/workflows/money-command.tsx#L1730), [backend rule](../../application/apps/server/app/modules/finance/application/deposit_service.py#L1259).

### DS-03 · P2 · A direct completion link can submit while a refund is due

1. Approve a settlement with a USD 400 refund due. Leave the refund unrecorded.
2. Open the completion form URL directly, as with a saved link after an earlier state change.
3. Check **I confirm this action** and select **Complete deposit settlement**.

**Expected.** The form shows the balance, explains why completion is unavailable, and points to the refund step. The same readiness logic applies to the link, direct route, and resumed form.

**Actual.** The action is absent from the settlement detail but available on the direct form after checking the box. The server rejects it with “Active refunds must equal the approved refund due.”

**Evidence.** `/money?workflow=finance.deposit_settlement.complete&target=4902242b-9380-4076-81e6-c7ec117ab89f&child=b7c3ddf7-e246-4173-8abc-f1694f84b406`. The form returned 200. `POST /api/security-deposit-settlements/{id}/complete` returned 409 `finance_conflict`, with one matching Chromium resource error. [Detail readiness](../../application/apps/web/src/workflows/deposit-settlement-state.ts#L23), [completion form](../../application/apps/web/src/workflows/money-command.tsx#L1273), [backend rule](../../application/apps/server/app/modules/finance/application/deposit_service.py#L1466).

### DS-04 · P2 · Blocked move-out correction gives no specific deposit reconciliation step

1. End a lease with a recorded deposit receipt and approve its settlement. Leave the lease without synced rent expectations, scheduled checks, or a finalized move-out inspection.
2. Open the lease and look for **Correct move-out date**. Attempt the date correction through the command endpoint with the current revisions.

**Expected.** The guard preserves the financial records. The page identifies the actual blocking deposit records, links to them, and explains when correcting the date requires reconciliation that the app cannot perform.

**Actual.** The button is absent and the page says “Review recorded rent, scheduled checks, and deposit activity before correcting move-out.” The existing settlement link elsewhere in the exit section opens the record, but the generic blocker gives no reconciliation instructions and lists rent and checks even though neither exists. Voiding the settlement alone cannot clear an accurate, active deposit receipt as a dependency.

**Evidence.** `/leases/a27fbf7a-7d57-438e-a0b2-9a75f67d7cc9`. The lease and `GET /api/leases/{id}/action-readiness` returned 200 with the same blocker. `POST /api/leases/{id}/correct-move-out` returned 409 `lease_conflict`. No browser console error for the API-probe rejection. [Lease page](../../application/apps/web/src/workflows/leasing.tsx#L1427), [correction guard](../../application/apps/server/app/modules/leases/application/service.py#L2264), [Finance dependency reads](../../application/apps/server/app/modules/finance/infrastructure/lease_activity_reader.py#L33).

## Additional improvements

- Show receipt, credit, deduction, recorded refund, and remaining refund as a compact calculation with one next step. Give timing blocks their own guidance. The early edit probe showed “Deadline state: due,” “Unresolved balance: Yes,” and internal inspection warning keys beside the edit form. The replacement path already distinguishes new receipts and preserved payments. [Form context](../../application/apps/web/src/workflows/deposit-context.tsx#L648), [next-step guidance](../../application/apps/web/src/workflows/money-records.tsx#L834).
- Make changed evidence amounts actionable. Approval already detects changes during confirmation and shows a warning when a linked rent balance reaches zero. Show the affected deduction, amount entered, current applicable amount, and source link when still-due rent or the relevant paid expense amount changes. Let the operator review the deduction without silently changing it. [Existing rent warning](../../application/apps/web/src/workflows/deposit-context.tsx#L1955), [source eligibility](../../application/apps/server/app/modules/finance/application/deposit_service.py#L1999).
- Offer selective carry-forward of deductions, credits, and eligible evidence when preparing a replacement. Today the form directs the operator to re-enter each retained line. Preserve the existing refund history, review each copied line against current sources, and require a fresh approval. [Replacement form](../../application/apps/web/src/workflows/deposit-context.tsx#L684).
- Make statements independently identifiable. The narrow Chromium preview identified the property, rental, lease dates, move-out, and approval date. The tenant appeared incidentally as the receipt payer. Add named lease parties independently of payer and refund recipient, a readable settlement reference, and an explicit no-refunds line when the activity section is empty. Keep draft, approved, completed, and voided state visible in print. [Statement heading](../../application/apps/web/src/workflows/deposit-statement.tsx#L75), [refund activity](../../application/apps/web/src/workflows/deposit-statement.tsx#L200).

## Execution and cleanup

- Packaged the current web UI and ran 10 focused Money tests, three Lease ending handoff and correction tests, and three early move-out or inspection tests in Chromium. All 16 passed.
- Ran 62 focused backend cases across Finance and Operator using the deposit, settlement, deduction, and refund selector. Three additional source and zero-closure cases passed. The backend command included some neighboring refund cases matched by the selector.
- Ran the additional API and Chromium probes at 390 × 844 on a disposable local workspace. Two Chromium console errors matched the intentionally rejected UI submissions. No uncaught browser errors were recorded in the final probe. The fixtures and test database were removed by the smoke server. All test listeners on ports 18744–18746 were stopped.
- This review covered the known lifecycle branches with representative fixtures. Every cross-product of role, locale, deadline, and dependency was outside its test scope, as were live hosted operation and external refund transfers. No application files, checked-in tests, or user workspace data changed.
