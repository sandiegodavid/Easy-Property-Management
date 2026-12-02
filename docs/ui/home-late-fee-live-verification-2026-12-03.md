# Home late-fee live verification

December 3, 2026. Chromium on the running local synthetic demo at
[127.0.0.1:8001](http://127.0.0.1:8001/). This pass covers the requested
Home action, assessment link, payment, and cleanup.

## Results

| Step | Interaction | Expected | Actual | Result |
| --- | --- | --- | --- | --- |
| 1 | Open [Spruce House on Home](http://127.0.0.1:8001/home?propertyId=1389d23b-a48e-49bc-99b4-74e47b64aca2). Inspect the fee under Needs action. | The row shows the assessment less applied payments and waivers. | One matching row showed USD 35.00 remaining. The fee record showed USD 60.00 assessed, USD 25.00 applied, and USD 0.00 waived. | Pass |
| 2 | Press Enter on the fee row. | Open the matching assessment and offer payment entry. | The [fee record](http://127.0.0.1:8001/money?record=late_fee_assessment&id=0d530389-17b3-4800-985d-7aa4d530f0cb) opened and the payment form defaulted to USD 35.00. | Pass |
| 3 | Save a USD 1.00 synthetic payment. | Confirm the receipt and show USD 34.00 remaining in the assessment. | The save returned HTTP 201. The page confirmed the payment and displayed USD 34.00. | Pass |
| 4 | Use Back to Home inside the fee record. | Return to Spruce House and see the updated action without a manual refresh. | The scoped Home row showed USD 34.00 remaining. | Pass |
| 5 | Void the synthetic receipt and reopen Home. | Restore the original effective balance and preserve audit history. | Void returned HTTP 200. The assessment and Home showed USD 35.00 again. The voided test receipt remains in history. | Pass |

## Requests and findings

Home, `/api/operator/home`, `/api/operator/home/attention`,
`/api/operator/home/items`, and `/api/late-fee-assessments/{assessment_id}`
returned HTTP 200. `POST /api/leases/{lease_id}/late-fee-receipts` returned
201. Cleanup through `POST /api/late-fee-receipts/{receipt_id}/void` returned
200. The test receipt ID was `a12c7b2e-8987-4855-9bfe-2722558c7b0e`.

Chromium reported no console errors or uncaught exceptions. No defects were
confirmed in the tested workflow. The running server was left in place.
