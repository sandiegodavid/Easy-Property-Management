// Product-owned Google Apps Script builder for the Pilot 0 Invite Request Form.
// Run createInviteRequestForm() once under the product support Google account.

const FORM_TITLE =
  "Stedana — property management for small portfolios and their owners — Request a Pilot 0 Invite";
const FORM_DESCRIPTION = [
  "Request an invitation to Stedana — property management for small portfolios and their owners (Pilot 0).",
  "",
  "Pilot 0 disclosure: Free, invitation-only, best-effort service with a 24-hour",
  "nightly backup objective, platform-managed encryption keys, and no SLA.",
  "Spaces are admitted as host capacity allows.",
].join("\n");

const SHEET_TITLE =
  "Stedana — property management for small portfolios and their owners — Pilot 0 Invite Requests";

function createInviteRequestForm() {
  const settings = PropertiesService.getScriptProperties();
  const alertEmail = settings.getProperty("EPM_INVITE_ALERT_EMAIL");

  const form = FormApp.create(FORM_TITLE);
  form.setDescription(FORM_DESCRIPTION);
  form.setCollectEmail(false);
  form.setAllowResponseEdits(false);
  form.setConfirmationMessage(
    "Thanks — your invite request has been received. We review Pilot 0 requests in order and will email you when your workspace is ready.",
  );

  form.addTextItem().setTitle("Full name").setRequired(true);

  const emailValidation = FormApp.createTextValidation()
    .requireTextIsEmail()
    .setHelpText("Enter the exact Google account email you will use to sign in.")
    .build();
  form
    .addTextItem()
    .setTitle("Google account email")
    .setHelpText("Used for Google sign-in and OAuth allowlist admission.")
    .setValidation(emailValidation)
    .setRequired(true);

  const slugValidation = FormApp.createTextValidation()
    .requireTextMatchesPattern("^[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?$")
    .setHelpText("Lowercase letters, numbers, and hyphens only (e.g. maple-pm).")
    .build();
  form
    .addTextItem()
    .setTitle("Preferred workspace slug (optional)")
    .setHelpText("Becomes https://<slug>.epmdemo.xyz if available.")
    .setValidation(slugValidation)
    .setRequired(false);

  form
    .addMultipleChoiceItem()
    .setTitle("How many rental units do you manage?")
    .setChoiceValues(["1–5 units", "6–20 units", "21–50 units", "50+ units"])
    .setRequired(true);

  form
    .addMultipleChoiceItem()
    .setTitle("Starting workspace data")
    .setChoiceValues([
      "Empty workspace (recommended for real properties)",
      "Synthetic sample portfolio (for exploring)",
    ])
    .setRequired(true);

  form
    .addParagraphTextItem()
    .setTitle("Notes or questions (optional)")
    .setHelpText("Leave out passwords, payment details, and private tenant information.")
    .setRequired(false);

  form
    .addCheckboxItem()
    .setTitle("Pilot 0 acknowledgment")
    .setChoiceValues([
      "I understand Pilot 0 is free, invitation-only, best-effort with a 24-hour nightly backup objective, platform-managed keys, and no SLA.",
    ])
    .setRequired(true);

  const spreadsheet = SpreadsheetApp.create(SHEET_TITLE);
  form.setDestination(FormApp.DestinationType.SPREADSHEET, spreadsheet.getId());

  settings.setProperties({
    EPM_INVITE_FORM_ID: form.getId(),
    EPM_INVITE_SHEET_ID: spreadsheet.getId(),
  });

  if (alertEmail) {
    ScriptApp.newTrigger("onInviteRequestSubmit").forForm(form).onFormSubmit().create();
  }

  Logger.log(
    "Published form URL (set as inviteRequestUrl in operator config): %s",
    form.getPublishedUrl(),
  );
  Logger.log("Form edit URL: %s", form.getEditUrl());
  Logger.log("Linked response Sheet URL: %s", spreadsheet.getUrl());
  if (!alertEmail) {
    Logger.log(
      "Note: Set Script Property EPM_INVITE_ALERT_EMAIL and add an onFormSubmit trigger for onInviteRequestSubmit to receive email alerts.",
    );
  }
}

function onInviteRequestSubmit() {
  const settings = PropertiesService.getScriptProperties();
  const to = settings.getProperty("EPM_INVITE_ALERT_EMAIL");
  const sheetId = settings.getProperty("EPM_INVITE_SHEET_ID");
  if (!to || !sheetId) return;

  MailApp.sendEmail({
    to,
    subject:
      "New Stedana — property management for small portfolios and their owners Pilot 0 invite request",
    body: `A new Pilot 0 invite request was submitted for Stedana — property management for small portfolios and their owners.\n\nReview it in the private response Sheet:\nhttps://docs.google.com/spreadsheets/d/${sheetId}/edit`,
  });
}
