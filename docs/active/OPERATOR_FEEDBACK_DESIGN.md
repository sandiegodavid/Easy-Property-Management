# Operator product feedback

Hosted-only scope confirmed. Implementation is in the workspace and awaits live Google provisioning. [Delivery checkpoint](#delivery-checkpoint) · [Operator experience](../ui/operator-experience.md) · [Architecture](../ARCHITECTURE.md) · [Hosted operations](../hosting/ARCHITECTURE.md)

## Operator workflow

- Put **Send feedback** in the Operator shell near Settings and support, including its narrow-screen menu. Use the same entry point from every operator section.
- Require a category (**Report an issue**, **Suggest an improvement**, or **Other feedback**) and a message. Offer an optional reply email. Start with text only. Show what will be shared before submission.
- Offer the current section name as optional context. Exclude record IDs, query strings, workspace records, screenshots, files and logs. Keep entered text available after a failed submission. On acceptance, show a feedback reference and confirm receipt.

## Delivery and ownership

Recommend starting in the hosted Operator app. Accept feedback through the existing hosted operator identity boundary and route it to one product-owned intake. This workflow reports product issues and suggestions. It does not create Maintenance issues, Tasks, or other workspace records. A local version would require a public-service abuse and availability design because it has no hosted operator identity. Local use must remain independent of a Google account.

The intake assigns a stable feedback ID and stores delivery state separately from customer workspaces. One private, product-owned Google Sheet receives one row per ID with submission time, category, message, user-supplied reply email and approved diagnostic context. Write strings with `RAW` cell handling and use a controlled ingestion tab. Reconcile ambiguous writes using the stable ID before attempting a second write. The server holds the integration credentials, and operators do not need access to the Sheet. [Google Sheets write behavior](https://developers.google.com/workspace/sheets/api/guides/values)

After the row is confirmed, send an alert to a fixed support recipient. Put the category, feedback ID and a link to the private Sheet in the email. Keep the message body and optional reply email in the Sheet. Track the alert separately from the Sheet write so a mail retry cannot create a second row. Use a product-owned sender with bounded retries and an explicit resolution path for uncertain send outcomes. Google documents that Sheet API writes do not invoke regular Apps Script edit triggers, so the intake must explicitly enqueue delivery. [Apps Script trigger restrictions](https://developers.google.com/apps-script/guides/triggers/installable)

## Confirmed delivery choices

1. Use the managed hosted Operator app.
2. Create a new private Google Sheet and send new-feedback alerts to the configured hosted support contact. Keep integration credentials out of source control and chat.

## Validation

| Area | Acceptance |
| --- | --- |
| Operator UI | Each category can be submitted on desktop and narrow screens. Keyboard navigation, required fields, optional reply email, failure recovery and success reference work. Context sent matches the preview. |
| Authorization and scope | Hosted identity is required. The form cannot set recipients or destinations. Integration settings and customer records stay outside the browser payload. Unconfigured features fail clearly. |
| Retry and rollback | Duplicate clicks, lost responses and worker restart preserve a single Sheet row. Failed Sheet writes do not send an alert. Alert retry keeps the existing row. Validate ambiguous responses in a disposable integration. |
| Integration and access | A synthetic submission writes literal values into a private test Sheet and sends one alert to an approved test recipient. No outbound provider call is needed to load the form. Validate bounded submission size and rate limits. |

## Delivery checkpoint

December 5, 2026. The hosted sidebar links to the form when delivery is configured. The form validates category, message and an optional reply email. It retries an uncertain result with the same submission ID. The hosted API sends only explicit feedback and optional section context to the Google intake. The Sheet adapter reserves a stable row for a feedback ID and the Apps Script trigger records alert delivery state after that row exists.

The [integration runbook](../hosting/operations/google-forms-setup.md#operator-send-feedback-google-form) records the sheet layout, credentials, trigger and egress setup. Create the native production Sheet and verify a disposable live delivery before enabling this feature on a hosted deployment.

Local verification passed seven backend cases, a packaged Chromium flow with a simulated managed session and retry, and an Apps Script probe for signature checks, recovery after an unconfirmed Sheet write, literal text and alert handling. The spreadsheet template was rendered and reopened to verify all eleven ingestion headers. Live Sheet creation, Google credentials, alert delivery and hosted deployment remain pending.
