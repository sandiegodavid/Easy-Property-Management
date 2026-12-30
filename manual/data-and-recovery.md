# Data protection and recovery

[Manual contents](README.md)

These command-line steps are for the installer or an operator comfortable with the terminal. Run them from `application/` with `source .venv/bin/activate`; they use `config.local.json`. To select another file, put `--config /absolute/path/config.json` **before** the command.

For administrative operations, finish/reconcile open work and stop the server first, then restart after validation. Optional automatic backups run through the application's own scheduler while it is running.

## Understand the folders

The external workspace contains `workspace.json`, `database/property-management.sqlite`, managed `files/`, exports and backups. Treat it as a managed set. The checkout and machine configuration are separate; credentials live in the operating-system credential store. Never edit the SQLite database or rename retained files to correct a record.

## Audit an Operator workspace offline

Use the application version that produced the snapshot. For hosted or local Docker Operators, restore a verified backup into a private, isolated directory. For a database-only check, use a standalone snapshot made with SQLite’s backup API. Keep the input unchanged throughout the audit. Never point the tool at a running workspace, copy just its live database, or delete journal files. The CLI refuses SQLite sidecars, but their absence cannot prove the source is idle.

From `application/`, run either command with your snapshot path.

```bash
.venv/bin/python -m app.workspace_audit /absolute/path/to/restored-workspace
.venv/bin/python -m app.workspace_audit /absolute/path/to/property-management.sqlite --json
```

For Docker, use an Operator image containing the CLI and matching migrations. Set `OPERATOR_IMAGE` to that image and `SNAPSHOT` to the absolute path of the restored directory. This starts an isolated audit container. It leaves the running Operator alone.

```bash
docker run --rm --network none --read-only \
  --mount "type=bind,src=$SNAPSHOT,dst=/snapshot,readonly" \
  --entrypoint /opt/epm/venv/bin/python "$OPERATOR_IMAGE" \
  -B -m app.workspace_audit /snapshot --json
```

A workspace directory contains `workspace.json`, `files/` and either `database/property-management.sqlite` or a single top-level `property-management.sqlite`. The audit checks SQLite integrity, foreign keys, current schema, metadata and registered module rules including financial and lease consistency. With a directory it also compares the manifest and checks local managed content for missing, orphaned, unsafe or altered objects. A database-only run skips the external manifest and file bytes. For offline snapshots containing hosted Cloudflare R2 evidence records, the audit explicitly reports `r2_content` as `skipped` (`offline_r2_unverified`), because R2 bytes live off-host and must be verified live in hosted **Settings → Protection and recovery → Restored evidence status**.

| Exit | Meaning | Next step |
| --- | --- | --- |
| 0 | All checks that ran passed | Review skipped checks before relying on the result. |
| 1 | A consistency check failed | Preserve the snapshot and investigate the named check or module. |
| 2 | Input or execution error | Verify the snapshot, permissions and application version, then rerun. |

JSON reports include an overall `status` and a `checks` array with `name`, `status` and `reason`. A failed foundation check prevents dependent checks from running. Module failures are reported independently. The audit performs no repairs, migrations or uploads.

## Set a backup destination

Select a separate supported local drive/folder, ideally separate from the live workspace:

```bash
python -m app configure-backup-destination /absolute/path/to/encrypted-backups
python -m app backup-status
```

The filesystem must support the application's atomic hard-link publication check. If rejected, select a supported destination rather than bypassing validation. Only completed encrypted archive files should be cloud-synchronized; do not synchronize the live database.

## Create and validate an encrypted backup

```bash
python -m app validate-workspace
python -m app backup
```

Read and retain the reported archive path. The command prompts for a passphrase of at least 12 characters. Keep it recoverable outside the workspace; an archive without its passphrase is not a usable recovery plan.

Validate the produced archive:

```bash
python -m app validate-archive /absolute/path/to/archive.epm-backup
```

A manual alternate output is supported with `python -m app backup --output /absolute/path/to/new-archive.epm-backup`. Use a new output path. Do not copy only the database file while it is live; the application backup creates a consistent database/files package.


## Back up before a local integrity repair

For an approved local repair, provide the file name or recorded absolute path of an encrypted backup that this workspace previously created and verified. The repair checks the file against that workspace’s backup inventory and rejects missing, modified, or foreign archives. Use the most recent verified backup available.

To inspect a Tier 2 module integrity notice locally without modifying the database, run:

```bash
python -m app.platform.diagnose_workspace /absolute/path/to/property-management.sqlite
```

After capturing a verified backup, apply an allowlisted repair (`finance.void_superseded_prepaid_check` or `operator.reconcile_or_quarantine_recovery_record`) with the inspected target ID, expected revision, and finding digest:

```bash
python -m app.platform.remediate_workspace \
  --action-id operator.reconcile_or_quarantine_recovery_record \
  --target-id <record-uuid> \
  --expected-revision <revision> \
  --finding-digest <64-hex-digest> \
  --reason "<approval reason>" \
  --backup-ref /absolute/path/to/verified-archive.epm-backup
```

Quarantining a corrupt unfinished-form recovery record reconciles it to an existing committed domain receipt if one matches, or transitions the record to terminal `quarantined` status while closing any open uncommitted attempt fence and preserving audit history.

## Export

```bash
python -m app export /absolute/path/to/portable-export
```

Export is also passphrase-encrypted. It does not mean an unencrypted spreadsheet/report or automatic cloud migration. Inspect the command's reported result/path and keep the necessary passphrase.

In **hosted workspaces**, the **Primary** owner can also download a passphrase-encrypted portable export (`.epmb`) directly from **Settings → Data & Backup** (**Administrator**, **Editor**, and **Reader** members cannot run full workspace exports). Hosted portable exports include `workspace_member_profiles` (sanitized display names and active/former/legacy status labels so record **History** remains readable after offline restore) while excluding all hosted auth/control stores, emails, subjects, sessions, and invitations.

## Export CSV (spreadsheet copy)

Open **Settings → Data & Backup → Export CSV** (`/settings/data/export`) to download a spreadsheet-readable ZIP of selected current business records for portfolio review, accountant handoff, or migration.

| | Export CSV (`.zip`) | Encrypted backup / portable export (`.epmb`) |
| --- | --- | --- |
| **Purpose** | Human-readable spreadsheets for Excel or Google Sheets. | Full workspace disaster recovery and relocation. |
| **Encryption** | **Unencrypted** ZIP once downloaded to your device. | Passphrase-encrypted archive. |
| **What is included** | Selected current business records (including retained archived records and recorded future schedules) plus `README.txt` and `export_summary.csv`. | Complete SQLite business database and managed evidence files. |
| **What is omitted** | Photos/attachments/evidence bytes, edit history, audit logs, unfinished forms, and system/auth tables. | Auth/control stores and temporary export files. |

> **Important:** A CSV export cannot restore a workspace and does not satisfy a recovery backup or full-export requirement. Always keep verified encrypted backups (or hosted off-host recovery points) separately.

- **Who can export:** In **hosted workspaces**, only the **Primary** owner can preview, generate, inspect, download, or delete CSV exports (**Administrator** sees an explanation that only the Primary can export; **Editor** and **Reader** do not have access). In **local / standalone mode**, the local workspace owner uses the same workflow with local confirmation.
- **Full records** describes the available categories. You can choose Portfolio, People, Leases, Money, Maintenance, Inspections, Tasks, Communications, Owner concerns, Information reviews and Document metadata. Money exports one reconciled financial activity file. Information reviews include only the latest review when the evidence still matches and the review date has not arrived.
- **Choose records.** All ordinary types start selected. Expand a category to narrow the selection. Choosing just reminders includes the referenced tasks with basic identifying fields. Choose Tasks too for their full details. Archived records and scheduled commitments can appear. Deleted work and superseded revisions stay out.
- **Check private options.** All start off. Private notes can include original filenames when you choose document metadata. Provider references have their own switch. Choose message subjects and bodies to read recorded messages. Choose unsent drafts separately. You need both switches to see draft text. Confirm the sensitive selection before preparing. **Reuse last selection** restores non-sensitive choices for up to 30 days and resets these switches.
- **Document metadata** lists logical files, their last recorded availability and permitted links. Two files with identical content can have separate rows. A file used only by an excluded source stays out. The export does not open attachments, verify their integrity or include their contents.
- **Read the ZIP.** Start with `README.txt` and `export_summary.csv` to see what was included, required, omitted or unavailable. Import the CSV files as UTF-8 with comma separators. Set ID and postal code columns to text to preserve leading zeros. Keep formula-like values as text. Use IDs to join related sheets. Store extracted files as carefully as the ZIP.
- **Verification, progress & partial results:** In hosted workspaces, each new export requires fresh Google verification (5-minute validity) bound to your exact selection and acknowledgements. Preparation runs asynchronously — closing the tab or navigating away is safe, and a quiet status link in the navigation shell lets the initiating Primary return at any time. If Money cannot be verified while other categories succeed, you receive a **Partial** export warning with **Download partial export**, **Retry failed categories**, and **Export everything again**.
- **Downloading, expiry & deleting the server copy:** Downloads require an explicit click on **Download export ZIP** (or **Download partial export** for partial results, plus fresh verification if more than 5 minutes have passed since verification or on another device). Each prepared archive expires **15 minutes** after publication and is deleted automatically. You can also choose **Delete server copy** immediately after verifying your local copy. **Recent exports** keeps your last 10 sanitized operation records (without financial totals or CSV contents); a new Primary never inherits a previous Primary's archives.
- **Support requests:** Never email or attach your CSV export ZIP to a support request. Share only the safe **Support reference** shown in **Recent exports**.

## Optional automatic daily backups

```bash
python -m app enable-automatic-backups
python -m app backup-status
```

This explicitly opts in to storing the backup passphrase in the device credential store. A backup destination must be configured. The automatic scheduler runs while the application server runs; it does not guarantee a backup while the computer/app is off. Inspect failures and keep a manual routine as needed.

Administrative commands also include:

```bash
python -m app run-due-automatic-backup
python -m app disable-automatic-backups
```

The first performs the due check; it may report nothing is due. Disabling removes the automatic-backup credential. These commands are unrelated to the deferred Dashboard cron proposal.

## Restore a backup

1. Stop the server; preserve the existing workspace and configuration.
2. Choose a new/empty external destination, distinct from the existing workspace.
3. Validate the archive, then run:

```bash
python -m app restore /absolute/path/to/archive.epm-backup /absolute/path/to/restored-workspace
```

4. Enter the archive passphrase when prompted. Restore validates the archive and retained data; it does not switch the active workspace automatically.
5. Change `localWorkspacePath` in `config.local.json` to the restored absolute folder.
6. Run `python -m app workspace-status`, then start the server.
7. Inspect known records, files and unfinished forms. Recover original unknown results before new submissions. Reconfigure device credentials/authorization as needed and check backup settings.
8. Retain the old workspace until you have verified the restored copy and its backup path.

Restore is into a new/empty destination; never delete live records to make room for it.

In **hosted multi-user workspaces**, self-service restore (**Settings → Data and backup**, **Primary** only) restores only business data while keeping the live access control store authoritative: all active sessions across **all** team members are revoked (requiring fresh sign-in into the new access epoch), any open normal Primary transfer request is cancelled, removed members are never revived even when restoring to an earlier point in time, and `workspace_member_profiles` is reconciled automatically after restore so record **History** displays accurate active/former names.

## Move or switch a workspace

For a safe move, use the backup/restore sequence above into the new folder, validate, then switch configuration with the server stopped. Do not move the open SQLite files in a file browser. Keep the old copy until verified. Switching among already valid workspaces similarly requires stopping the server, updating the absolute config path, validating and restarting. Browser folder selection alone cannot switch the server.

## Managed files

- **Local workspaces** store managed photos, attachments, and evidence files locally under `files/managed/` in the external workspace (`fileStorageProvider: "local"`, 50 MiB upload limit).
- **Hosted workspaces** store evidence files encrypted in Cloudflare R2 (`epm-evidence-cse-v1`), use reference-only off-host R2 backups, enforce fair-use upload allowlist and category limits (**25 MB** email; **50 MB** images, documents, and audio; **100 MB** video; raw archives, executables, `.svg`, and `.html` rejected), and display **Files and storage → Fair use and upload limits** plus **Protection and recovery → Restored evidence status** (**Verify pending evidence**) in hosted **Settings**. AWS S3 file storage is not supported.

## Setup completion check

Have the installer demonstrate a backup, archive validation and restore into a separate test destination before relying on recovery. Keep an approved compatible application release with your recovery instructions. Configuration, OS credentials and unsupported legacy formats are not automatically reconstructed by restoring portable data.
