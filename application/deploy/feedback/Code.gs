// Product-owned Google Apps Script for hosted Operator feedback.
const TAB = "Feedback";
const HEADERS = [
  "Feedback ID",
  "Received (UTC)",
  "Category",
  "Issue description",
  "URL",
  "Screenshots",
  "Reply email",
  "App section",
  "Alert status",
  "Alert sent (UTC)",
  "Recipient",
  "Submission digest",
  "Rate key",
];
const COL_RECEIVED = HEADERS.indexOf("Received (UTC)") + 1;
const COL_ALERT_STATUS = HEADERS.indexOf("Alert status") + 1;
const COL_RECIPIENT = HEADERS.indexOf("Recipient") + 1;
const COL_DIGEST = HEADERS.indexOf("Submission digest") + 1;
const COL_RATE_KEY = HEADERS.indexOf("Rate key") + 1;
const LABELS = { issue: "Issue", improvement: "Improvement suggestion", other: "Other feedback" };
const ALLOWED_IMAGE_TYPES = { "image/png": true, "image/jpeg": true, "image/webp": true };
const MAX_SCREENSHOTS = 3;
const MAX_SCREENSHOT_BASE64_CHARS = 2800000;
const MAX_POST_BYTES = 10000000;

function validScreenshots(screenshots) {
  if (screenshots === undefined || screenshots === null) return true;
  if (!Array.isArray(screenshots) || screenshots.length > MAX_SCREENSHOTS) return false;
  return screenshots.every(
    (shot) =>
      shot &&
      typeof shot === "object" &&
      typeof shot.filename === "string" &&
      shot.filename.trim().length > 0 &&
      shot.filename.length <= 120 &&
      Object.prototype.hasOwnProperty.call(ALLOWED_IMAGE_TYPES, shot.contentType) &&
      typeof shot.data === "string" &&
      shot.data.length > 0 &&
      shot.data.length <= MAX_SCREENSHOT_BASE64_CHARS,
  );
}

function saveScreenshots(feedbackId, screenshots) {
  if (!Array.isArray(screenshots) || screenshots.length === 0) return "";
  const settings = PropertiesService.getScriptProperties();
  let folderId = settings.getProperty("EPM_FEEDBACK_DRIVE_FOLDER_ID");
  let folder;
  if (folderId) {
    try {
      folder = DriveApp.getFolderById(folderId);
    } catch (_) {
      folder = null;
    }
  }
  if (!folder) {
    folder = DriveApp.createFolder("EPM Feedback Screenshots");
    settings.setProperty("EPM_FEEDBACK_DRIVE_FOLDER_ID", folder.getId());
  }
  const links = [];
  for (let i = 0; i < screenshots.length; i++) {
    const shot = screenshots[i];
    const safeName = `${feedbackId}-${i + 1}-${shot.filename.replace(/[^\w.-]+/g, "_")}`;
    const blob = Utilities.newBlob(Utilities.base64Decode(shot.data), shot.contentType, safeName);
    const file = folder.createFile(blob);
    links.push(file.getUrl());
  }
  return links.join("\n");
}

function doPost(event) {
  let item, digest;
  try {
    if (!event.postData || event.postData.length > MAX_POST_BYTES)
      return feedbackResponse("denied");
    const { sentAt, payload, signature } = JSON.parse(event.postData.contents);
    const settings = PropertiesService.getScriptProperties();
    const secret = settings.getProperty("EPM_FEEDBACK_SIGNING_KEY");
    if (
      !secret ||
      !Number.isInteger(sentAt) ||
      Math.abs(Date.now() / 1000 - sentAt) > 120 ||
      typeof payload !== "string" ||
      !/^[0-9a-f]{64}$/.test(signature) ||
      !sameDigest(
        signature,
        hex(Utilities.computeHmacSha256Signature(`${sentAt}.${payload}`, secret)),
      )
    )
      return feedbackResponse("denied");
    item = JSON.parse(payload);
    if (
      !/^[0-9a-f]{32}$/.test(item.id) ||
      !/^[0-9a-f]{32}$/.test(item.actor) ||
      !Object.prototype.hasOwnProperty.call(LABELS, item.category) ||
      typeof item.message !== "string" ||
      !item.message.trim() ||
      item.message.length > 8000 ||
      (item.pageUrl !== undefined &&
        item.pageUrl !== null &&
        (typeof item.pageUrl !== "string" || item.pageUrl.length > 2000)) ||
      !validScreenshots(item.screenshots) ||
      item.recipient !== settings.getProperty("EPM_FEEDBACK_ALERT_EMAIL") ||
      !item.recipient
    )
      return feedbackResponse("denied");
    digest = hex(Utilities.computeDigest(Utilities.DigestAlgorithm.SHA_256, payload));
  } catch (_) {
    return feedbackResponse("denied");
  }

  const lock = LockService.getScriptLock();
  if (!lock.tryLock(3000)) return feedbackResponse("unavailable");
  try {
    const { sheet, id } = feedbackSheet();
    const settings = PropertiesService.getScriptProperties();
    const reservationKey = `feedbackRow:${item.id}`;
    const last = sheet.getLastRow();
    if (last > 1) {
      const previous = sheet
        .getRange(2, 1, last - 1, 1)
        .createTextFinder(item.id)
        .matchEntireCell(true)
        .findNext();
      if (previous) {
        settings.deleteProperty(reservationKey);
        return sheet.getRange(previous.getRow(), COL_DIGEST).getValue() === digest
          ? feedbackResponse("accepted", item.id)
          : feedbackResponse("conflict");
      }
      const start = Math.max(2, last - 499);
      const cutoff = new Date(Date.now() - 3600000).toISOString();
      const span = COL_RATE_KEY - COL_RECEIVED + 1;
      const count = sheet
        .getRange(start, COL_RECEIVED, last - start + 1, span)
        .getValues()
        .filter((row) => row[span - 1] === item.actor && row[0] >= cutoff).length;
      if (count >= 10) return feedbackResponse("rate_limited");
    }
    const reservation = settings.getProperty(reservationKey);
    if (reservation && JSON.parse(reservation).digest !== digest)
      return feedbackResponse("conflict");
    const row = reservation
      ? JSON.parse(reservation).row
      : Math.max(last + 1, Number(settings.getProperty("nextFeedbackRow")) || 2);
    if (!reservation) {
      settings.setProperties({
        [reservationKey]: JSON.stringify({ row, digest }),
        nextFeedbackRow: String(row + 1),
      });
    }
    const capacity = sheet.getMaxRows();
    if (row > capacity) sheet.insertRowsAfter(capacity, Math.max(100, row - capacity));
    const currentId = sheet.getRange(row, 1).getValue();
    if (currentId && currentId !== item.id) return feedbackResponse("unavailable");
    const screenshotLinks = saveScreenshots(item.id, item.screenshots);
    Sheets.Spreadsheets.Values.update(
      {
        values: [
          [
            item.id,
            new Date().toISOString(),
            LABELS[item.category],
            item.message,
            item.pageUrl || "",
            screenshotLinks,
            item.replyEmail || "",
            item.section || "",
            "pending",
            "",
            item.recipient,
            digest,
            item.actor,
          ],
        ],
      },
      id,
      `${TAB}!A${row}:M${row}`,
      { valueInputOption: "RAW" },
    );
    settings.deleteProperty(reservationKey);
    return feedbackResponse("accepted", item.id);
  } catch (_) {
    return feedbackResponse("unavailable");
  } finally {
    lock.releaseLock();
  }
}

function sendFeedbackAlerts() {
  const lock = LockService.getScriptLock();
  if (!lock.tryLock(3000)) return;
  try {
    const { sheet, id } = feedbackSheet();
    const rowCount = sheet.getLastRow() - 1;
    const quota = Math.min(10, MailApp.getRemainingDailyQuota());
    if (rowCount < 1 || quota < 1) return;
    const permittedRecipient = PropertiesService.getScriptProperties().getProperty(
      "EPM_FEEDBACK_ALERT_EMAIL",
    );
    const pending = sheet
      .getRange(2, COL_ALERT_STATUS, rowCount, 1)
      .createTextFinder("pending")
      .matchEntireCell(true);
    for (let sent = 0; sent < quota; sent++) {
      const cell = pending.findNext();
      if (!cell || cell.getValue() !== "pending") break;
      const values = sheet.getRange(cell.getRow(), 1, 1, COL_RECIPIENT).getValues()[0];
      const feedbackId = values[0];
      const category = values[2];
      const to = values[COL_RECIPIENT - 1];
      if (!permittedRecipient || to !== permittedRecipient) {
        cell.setValue("review");
        continue;
      }
      // An interrupted send remains visible for manual reconciliation. Never auto-resend it.
      cell.setValue("sending");
      SpreadsheetApp.flush();
      try {
        MailApp.sendEmail({
          to,
          subject: `New operator feedback · ${category} · ${feedbackId}`,
          body: `Open the private feedback Sheet and find ${feedbackId}.\n\nhttps://docs.google.com/spreadsheets/d/${id}/edit#gid=${sheet.getSheetId()}`,
        });
        sheet
          .getRange(cell.getRow(), COL_ALERT_STATUS, 1, 2)
          .setValues([["sent", new Date().toISOString()]]);
      } catch (_) {
        cell.setValue("review");
      }
    }
  } finally {
    SpreadsheetApp.flush();
    lock.releaseLock();
  }
}

function feedbackSheet() {
  const id = PropertiesService.getScriptProperties().getProperty("EPM_FEEDBACK_SHEET_ID");
  const sheet = SpreadsheetApp.openById(id).getSheetByName(TAB);
  const names = sheet?.getRange(1, 1, 1, HEADERS.length).getValues()[0];
  if (!names || HEADERS.some((title, index) => names[index] !== title)) {
    throw new Error("Feedback sheet headers do not match.");
  }
  return { sheet, id };
}

function feedbackResponse(state, id) {
  return ContentService.createTextOutput(JSON.stringify({ state, id })).setMimeType(
    ContentService.MimeType.JSON,
  );
}

function hex(bytes) {
  return bytes.map((byte) => ((byte + 256) % 256).toString(16).padStart(2, "0")).join("");
}

function sameDigest(left, right) {
  let diff = 0;
  for (let index = 0; index < 64; index++) diff |= left.charCodeAt(index) ^ right.charCodeAt(index);
  return diff === 0;
}
