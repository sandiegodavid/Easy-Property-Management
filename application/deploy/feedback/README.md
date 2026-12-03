# Hosted operator feedback delivery

The hosted Operator submits to `/api/operator/feedback` through the existing session and CSRF boundary. The forwarding server sends a signed request to the product-owned Apps Script. The Sheet is the intake and alert queue. The Operator's workspace database holds neither feedback text nor delivery credentials.

## Interactive setup & verification wizard

Run from the repository root to step through Steps 1–6 interactively (persists non-secret/secret values with `0600` permissions under `~/Library/Application Support/EPM/feedback-setup/feedback.env`):

```bash
# Guided 7-stage setup (Sheet, Apps Script, Script Properties, trigger, synthetic verification, host check)
bash application/scripts/epm-feedback-setup.sh setup

# Re-run synthetic Apps Script verification against saved config
bash application/scripts/epm-feedback-setup.sh verify
```

## Configure a disposable integration first

1. Use a private Google Sheet owned by the product support account. The worksheet must be named `Feedback`. Put these exact headers on row 1 in columns A through M.

   ```text
   Feedback ID | Received (UTC) | Category | Issue description | URL | Screenshots | Reply email | App section | Alert status | Alert sent (UTC) | Recipient | Submission digest | Rate key
   ```

   Keep this tab append-only for human readers. Use a filter view for triage and don't insert, sort, or reuse physical rows. Keep access restricted to the support staff who need to read feedback.

2. Place [Code.gs](Code.gs) and the [manifest](appsscript.json) in an Apps Script project owned by the product support account. Grant the Sheet write, Drive file (`drive.file` for optional screenshot attachments), and MailApp scopes to that account. Enable the Advanced Sheets service, including the Sheets API if the project is linked to a standard Google Cloud project. [Advanced Sheets service](https://developers.google.com/apps-script/advanced/sheets)
3. Set Script Properties `EPM_FEEDBACK_SHEET_ID`, `EPM_FEEDBACK_SIGNING_KEY`, and `EPM_FEEDBACK_ALERT_EMAIL`. The alert address must match the configured support contact of the target Operator deployment. Generate a dedicated signing key with at least 32 characters and store it in protected deployment configuration.
4. Deploy the Apps Script web app as its owner. The `/exec` endpoint must be reachable by the Operator server without interactive Google login. Authentication of the submission itself is the signed body plus a two-minute timestamp window. Configure a time-driven trigger for `sendFeedbackAlerts` on the product-owned Apps Script account. Sheet API updates do not run edit triggers. [Web apps](https://developers.google.com/apps-script/guides/web) · [Installable triggers](https://developers.google.com/apps-script/guides/triggers/installable)
5. Deliver `EPM_FEEDBACK_SCRIPT_URL` and `EPM_FEEDBACK_SIGNING_KEY` to the hosted Operator process. Use a canonical `https://script.google.com/macros/s/.../exec` endpoint. Qualify outbound HTTPS to `script.google.com` and `script.googleusercontent.com` through the approved egress policy. One configured Google content redirect is followed as a fresh GET without the signed request body. Local workspaces and unconfigured deployments hide **Send feedback**.
6. Submit synthetic feedback in the disposable integration. Verify one row with literal message text and one alert to the configured test support address. Verify repeat requests with the same submission ID, missing CSRF, wrong origin, provider timeouts, and a blocked mail send. Follow the hosted backup and canary procedures for a separate deployment.

## Recover a delivery

The Sheet stores a pending alert only after its row is committed. The trigger picks up pending rows within available quota. A row left in `sending` or `review` requires support to check sent mail for the feedback ID before deciding whether to mark it `sent` or return it to `pending`. This prevents blind duplicate mail after an ambiguous response. Reconcile overdue `pending` rows, quotas and trigger errors in the product-owned account. Do not expose the Sheet ID, credentials or reply email in application logs. Keep the signing key stable while handling outstanding feedback retries.
