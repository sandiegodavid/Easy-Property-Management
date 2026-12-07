# Hosted Operator "Send feedback" Google Form

When `EPM_FEEDBACK_FORM_URL` is configured on a hosted Operator deployment, the sidebar footer displays a **Send feedback** link that opens the product-owned Google Form in a new tab. Local workspaces and unconfigured deployments hide **Send feedback**.

## 1. Create the Google Form & Linked Response Sheet

1. Sign in to [Google Apps Script](https://script.google.com/home/start) as the product support account and create a new project.
2. Paste [Code.gs](Code.gs) into `Code.gs`.
3. In **Project Settings**, enable **Show "appsscript.json" manifest file in editor** and paste [appsscript.json](appsscript.json).
4. _(Optional, for email alerts)_ In **Project Settings → Script Properties**, add:
   - `EPM_FEEDBACK_ALERT_EMAIL` = your product support email (e.g. `dctech92130@gmail.com`)
5. Run `createFeedbackForm()` once from the Apps Script editor and grant the requested scopes.
6. Open the **Execution log** and copy the **Published form URL** (`https://docs.google.com/forms/d/e/.../viewform`).
7. _(Optional, for screenshot attachments)_ Open the **Form edit URL** from the log, click **+ Add question**, choose **File upload**, set:
   - Title: `Screenshots (optional, up to 3)`
   - **Allow only specific file types:** `Image`
   - **Maximum number of files:** `3`
   - **Maximum file size:** `10 MB`
     _(Google Apps Script's `FormApp` API does not expose file-upload question creation programmatically, so this one question is added in the Form editor.)_
8. Keep the linked `Stedana — property management for small portfolios and their owners — Pilot 0 Feedback` Google Sheet and Drive upload folder restricted to support staff.

### Form Fields Created Automatically

- **Feedback type** (required: `Report an issue`, `Suggest an improvement`, `Feature request`, `Other feedback`)
- **URL (optional)** (validated `http://` or `https://` URL)
- **Issue description** (required paragraph)
- **Reply email (optional)** (validated email address)
- **Confirmation message:** Thank-you confirmation shown immediately on submit

## 2. Enable the Link in Hosted Operator Deployments

Set `EPM_FEEDBACK_FORM_URL` on the target Operator container environment:

```bash
EPM_FEEDBACK_FORM_URL="https://docs.google.com/forms/d/e/<FORM_ID>/viewform"
```

Accepted URL formats (validated fail-closed by `configured_feedback_form_url()` in `product_feedback.py`):

- `https://docs.google.com/forms/d/e/<id>/viewform`
- `https://docs.google.com/forms/d/<id>/viewform`
- `https://forms.gle/<slug>`
