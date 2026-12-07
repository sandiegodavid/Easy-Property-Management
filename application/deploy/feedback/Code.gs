// Product-owned Google Apps Script builder for the Pilot 0 Operator Feedback Form.
// Run createFeedbackForm() once under the product support Google account.

const FORM_TITLE =
  "Stedana — property management for small portfolios and their owners — Send Feedback";
const FORM_DESCRIPTION = [
  "Share an issue, improvement idea, or feature request for Stedana — property management for small portfolios and their owners with product support.",
  "",
  "Leave out passwords, payment details, and private tenant information.",
].join("\n");

const SHEET_TITLE =
  "Stedana — property management for small portfolios and their owners — Pilot 0 Feedback";

function createFeedbackForm() {
  const settings = PropertiesService.getScriptProperties();
  const alertEmail = settings.getProperty("EPM_FEEDBACK_ALERT_EMAIL");

  const form = FormApp.create(FORM_TITLE);
  form.setDescription(FORM_DESCRIPTION);
  form.setCollectEmail(false);
  form.setAllowResponseEdits(false);
  form.setConfirmationMessage(
    "Thank you for your feedback! Your submission has been received and our team will review it shortly.",
  );

  form
    .addMultipleChoiceItem()
    .setTitle("Feedback type")
    .setChoiceValues([
      "Report an issue",
      "Suggest an improvement",
      "Feature request",
      "Other feedback",
    ])
    .setRequired(true);

  const urlValidation = FormApp.createTextValidation()
    .requireTextIsUrl()
    .setHelpText("Enter a valid URL starting with https:// or http:// (optional).")
    .build();
  form
    .addTextItem()
    .setTitle("URL (optional)")
    .setHelpText("Paste the page URL where you encountered the issue or idea.")
    .setValidation(urlValidation)
    .setRequired(false);

  form
    .addParagraphTextItem()
    .setTitle("Issue description")
    .setHelpText("Describe what happened, what you expected, or the feature you would like.")
    .setRequired(true);

  const emailValidation = FormApp.createTextValidation()
    .requireTextIsEmail()
    .setHelpText("Enter a valid email address if you would like a reply.")
    .build();
  form
    .addTextItem()
    .setTitle("Reply email (optional)")
    .setHelpText("Optional — only if you would like product support to follow up.")
    .setValidation(emailValidation)
    .setRequired(false);

  const spreadsheet = SpreadsheetApp.create(SHEET_TITLE);
  form.setDestination(FormApp.DestinationType.SPREADSHEET, spreadsheet.getId());

  settings.setProperties({
    EPM_FEEDBACK_FORM_ID: form.getId(),
    EPM_FEEDBACK_SHEET_ID: spreadsheet.getId(),
  });

  if (alertEmail) {
    ScriptApp.newTrigger("onFeedbackFormSubmit").forForm(form).onFormSubmit().create();
  }

  Logger.log(
    "Published form URL (set as feedbackFormUrl in operator config): %s",
    form.getPublishedUrl(),
  );
  Logger.log("Form edit URL: %s", form.getEditUrl());
  Logger.log("Linked response Sheet URL: %s", spreadsheet.getUrl());
  Logger.log(
    "Optional screenshots: Open the Form edit URL -> click '+' (Add question) -> choose 'File upload' -> title 'Screenshots (optional, up to 3)' -> Allow only specific file types: Image -> Maximum number of files: 3 -> Maximum file size: 10 MB.",
  );
  if (!alertEmail) {
    Logger.log(
      "Note: Set Script Property EPM_FEEDBACK_ALERT_EMAIL and add an onFormSubmit trigger for onFeedbackFormSubmit to receive email alerts.",
    );
  }
}

function onFeedbackFormSubmit() {
  const settings = PropertiesService.getScriptProperties();
  const to = settings.getProperty("EPM_FEEDBACK_ALERT_EMAIL");
  const sheetId = settings.getProperty("EPM_FEEDBACK_SHEET_ID");
  if (!to || !sheetId) return;

  MailApp.sendEmail({
    to,
    subject:
      "New Stedana — property management for small portfolios and their owners Pilot 0 operator feedback",
    body: `New operator feedback was submitted for Stedana — property management for small portfolios and their owners.\n\nReview it in the private response Sheet:\nhttps://docs.google.com/spreadsheets/d/${sheetId}/edit`,
  });
}
