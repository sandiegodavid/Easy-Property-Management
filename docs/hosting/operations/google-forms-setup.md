# Operator Google Forms Setup (Feedback & Invite Requests)

Product-owned Google Forms power two optional sidebar footer links when configured in an operator's workspace configuration (`application/config.local.json` for local workspaces, or `/etc/epm/pilot0-operators/<operator_id>/workspace.json` / `/etc/epm/pilot0-operators/operator-defaults.json` copied from `application/deploy/hosted-mvp/gcp/pilot0-operator-defaults.json` for hosted deployments). Unconfigured operators hide the respective links.

Both URL fields are validated fail-closed by `validated_google_form_url()` in `product_feedback.py`. Accepted formats:

- `https://docs.google.com/forms/d/e/<id>/viewform`
- `https://docs.google.com/forms/d/<id>/viewform`
- `https://forms.gle/<slug>`

---

## Operator "Send feedback" Google Form

Apps Script source: `application/deploy/feedback/` ([Code.gs](../../../application/deploy/feedback/Code.gs), [appsscript.json](../../../application/deploy/feedback/appsscript.json)).

### 1. Create the Google Form & Linked Response Sheet

1. Sign in to [Google Apps Script](https://script.google.com/home/start) as the product support account and create a new project.
2. Paste `application/deploy/feedback/Code.gs` into `Code.gs`.
3. In **Project Settings**, enable **Show "appsscript.json" manifest file in editor** and paste `application/deploy/feedback/appsscript.json`.
4. _(Optional, for email alerts)_ In **Project Settings → Script Properties**, add:
   - `EPM_FEEDBACK_ALERT_EMAIL` = your product support email (e.g. `dctech92130@gmail.com`)
5. Run `createFeedbackForm()` once from the Apps Script editor and grant the requested scopes.
6. Open the **Execution log** and copy the **Published form URL** (`https://docs.google.com/forms/d/e/.../viewform`).
7. _(Optional, for screenshot attachments)_ Open the **Form edit URL** from the log, click **+ Add question**, choose **File upload**, and set:
   - Title: `Screenshots (optional, up to 3)`
   - **Allow only specific file types:** `Image`
   - **Maximum number of files:** `3`
   - **Maximum file size:** `10 MB`
     _(Google Apps Script's `FormApp` API does not expose file-upload question creation programmatically, so this one question is added in the Form editor.)_
8. Keep the linked `Stedana — property management for small portfolios and their owners — Pilot 0 Feedback` Google Sheet and Drive upload folder restricted to support staff.

**Form fields created automatically:**

- **Feedback type** (required: `Report an issue`, `Suggest an improvement`, `Feature request`, `Other feedback`)
- **URL (optional)** (validated `http://` or `https://` URL)
- **Issue description** (required paragraph)
- **Reply email (optional)** (validated email address)
- **Confirmation message:** Thank-you confirmation shown immediately on submit

### 2. Enable in Operator Configuration

```json
{
  "feedbackFormUrl": "https://docs.google.com/forms/d/e/<FORM_ID>/viewform"
}
```

---

## Operator "Request invite" Google Form

Apps Script source: `application/deploy/invite-request/` ([Code.gs](../../../application/deploy/invite-request/Code.gs), [appsscript.json](../../../application/deploy/invite-request/appsscript.json)).

### 1. Create the Google Form & Linked Response Sheet

1. Sign in to [Google Apps Script](https://script.google.com/home/start) as the product support account and create a new project.
2. Paste `application/deploy/invite-request/Code.gs` into `Code.gs`.
3. In **Project Settings**, enable **Show "appsscript.json" manifest file in editor** and paste `application/deploy/invite-request/appsscript.json`.
4. _(Optional, for email alerts)_ In **Project Settings → Script Properties**, add:
   - `EPM_INVITE_ALERT_EMAIL` = your product support email (e.g. `dctech92130@gmail.com`)
5. Run `createInviteRequestForm()` once from the Apps Script editor and grant the requested scopes.
6. Open the **Execution log** and copy the **Published form URL** (`https://docs.google.com/forms/d/e/.../viewform`).
7. Keep the linked `Stedana — property management for small portfolios and their owners — Pilot 0 Invite Requests` Google Sheet restricted to support staff.

**Form fields created automatically:**

- **Full name** (required)
- **Google account email** (required, validated email — exact address added to the GCP OAuth Testing allowlist)
- **Preferred workspace slug** (optional, lowercase alphanumeric + hyphens, e.g. `maple-pm`)
- **How many rental units do you manage?** (required: `1–5`, `6–20`, `21–50`, `50+`)
- **Starting workspace data** (required: empty workspace or synthetic sample portfolio)
- **Notes or questions** (optional)
- **Pilot 0 acknowledgment** (required disclosure checkbox)

### 2. Enable in Operator Configuration

```json
{
  "inviteRequestUrl": "https://docs.google.com/forms/d/e/<FORM_ID>/viewform"
}
```

### 3. Admitting Approved Requests

Review incoming rows in `Stedana — property management for small portfolios and their owners — Pilot 0 Invite Requests`. For an approved request, start the current H07 Admin Add Operator flow from the repository root:

```bash
bash application/scripts/epm-hosted-add-operator.sh --target pilot0
```

Enter the approved invitee's exact Google email and workspace slug when prompted.
The wizard prompts you to confirm Google OAuth test-user eligibility (and opens
the audience settings if needed), adds the invitee to the Pilot 0 qualification
allowlist, and guides the Admin **Add operator** submission.
Choose **Empty workspace** or **Sample portfolio** with the invitee as agreed.
Live transactional email is disabled, so share the one-time claim URL printed by
the wizard with the invitee through the approved private channel. Do not use the
legacy `epm-pilot0-add-operator.sh` manual provisioning flow for new admissions.
