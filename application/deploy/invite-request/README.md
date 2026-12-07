# Operator "Request invite" Google Form

When `inviteRequestUrl` is configured in an operator's workspace configuration (`config.local.json` for local workspaces, or `/etc/epm/pilot0-operators/<operator_id>/workspace.json` / `/etc/epm/pilot0-operators/operator-defaults.json` for hosted Operator deployments), the sidebar footer displays a **Request invite** link (next to **Send feedback**) that opens the product-owned Google Form in a new tab. Unconfigured operators hide **Request invite**.

## 1. Create the Google Form & Linked Response Sheet

1. Sign in to [Google Apps Script](https://script.google.com/home/start) as the product support account and create a new project.
2. Paste [Code.gs](Code.gs) into `Code.gs`.
3. In **Project Settings**, enable **Show "appsscript.json" manifest file in editor** and paste [appsscript.json](appsscript.json).
4. _(Optional, for email alerts)_ In **Project Settings → Script Properties**, add:
   - `EPM_INVITE_ALERT_EMAIL` = your product support email (e.g. `dctech92130@gmail.com`)
5. Run `createInviteRequestForm()` once from the Apps Script editor and grant the requested scopes.
6. Open the **Execution log** and copy the **Published form URL** (`https://docs.google.com/forms/d/e/.../viewform`).
7. Keep the linked `Stedana — property management for small portfolios and their owners — Pilot 0 Invite Requests` Google Sheet restricted to support staff.

### Form Fields Created Automatically

- **Full name** (required)
- **Google account email** (required, validated email — exact address added to the GCP OAuth Testing allowlist)
- **Preferred workspace slug** (optional, lowercase alphanumeric + hyphens, e.g. `maple-pm`)
- **How many rental units do you manage?** (required: `1–5`, `6–20`, `21–50`, `50+`)
- **Starting workspace data** (required: empty workspace or synthetic sample portfolio)
- **Notes or questions** (optional)
- **Pilot 0 acknowledgment** (required disclosure checkbox)

## 2. Enable the Link in Operator Configuration

Add `inviteRequestUrl` to the operator's workspace config JSON:

- **Local workspace** (`application/config.local.json`):
- **Hosted Operator** (`/etc/epm/pilot0-operators/<operator_id>/workspace.json`, or host-wide default in `/etc/epm/pilot0-operators/operator-defaults.json` copied from `application/deploy/hosted-mvp/gcp/pilot0-operator-defaults.json`):

```json
{
  "inviteRequestUrl": "https://docs.google.com/forms/d/e/<FORM_ID>/viewform"
}
```

Accepted URL formats (validated fail-closed by `validated_google_form_url()` in `product_feedback.py`):

- `https://docs.google.com/forms/d/e/<id>/viewform`
- `https://docs.google.com/forms/d/<id>/viewform`
- `https://forms.gle/<slug>`

## 3. Admitting Approved Requests

Review incoming rows in `Stedana — property management for small portfolios and their owners — Pilot 0 Invite Requests` and run the Pilot 0 admission wizard:

```bash
bash application/scripts/epm-pilot0-add-operator.sh
```
