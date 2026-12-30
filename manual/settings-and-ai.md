# Settings and AI

[Manual contents](README.md)

## Appearance and navigation

Open **Settings → Appearance and navigation**. Use system appearance follows your device by default. Choose Light or Dark to override it. Appearance changes are saved automatically for this browser. Choose which destinations appear and use Up/Down to reorder; Home/Settings stay fixed. On phones, the bottom navigation bar shows **Home**, **Properties**, **Money**, **Maintenance**, and **More** by default (if you hide one of those three without reordering, the next visible destination backfills its slot). Once you reorder destinations and save, the first three visible destinations after **Home** fill those three bottom-bar slots and the rest remain under **More**; the live **Phone bottom bar preview** in the Navigation card shows your resulting 5-slot phone bar before you save. **Restore defaults** resets the editable choices. Choose **Save preferences** to persist navigation changes.

Hidden destinations remain under More and contextual links. Hiding Owners can simplify a self-owned portfolio without deleting owners/relationships or suppressing obligations. If preferences changed in another window, **Load current preferences**, review your retained choices and save deliberately.

**Provider categories** manages the provider catalog, not Maintenance or expense categories. **Unfinished forms** in the header opens saved-input/recovery; see [daily operation](daily-operation.md#save-resume-and-correct).

In **hosted workspaces**, **Settings** also includes workspace plan and unit capacity (**View unit breakdown**, **Refresh workspace status**), **Team** (**Settings → Team** for multi-user roles, invitations, and Primary ownership custody), **Files and storage → Fair use and upload limits**, **Protection and recovery** (**Backup protection** and **Restored evidence status → Verify pending evidence**), **Portable workspace export** (`Primary` only), **Data & Backup → Export CSV** (`Primary` only; see [Export CSV](data-and-recovery.md#export-csv-spreadsheet-copy)), and **Data and backup** self-service restore (`Primary` only; see [daily operation](daily-operation.md#check-workspace-capacity)).

## Team and roles (hosted workspaces)

Open **Settings → Team** to view workspace members and manage multi-user access on plans with more than one seat (`max_members > 1`; Pilot workspaces remain single-operator).

| Role | What they can do | What stays restricted |
| --- | --- | --- |
| **Primary** | Full portfolio access, team administration (including **Administrator** members), two-step Primary ownership transfer, break-glass transfer veto, hosted self-service restore, **Export CSV**, and **Portable workspace export**. | Cannot remove themselves or leave without transferring Primary ownership first. |
| **Administrator** | Full portfolio writes, provider category management, AI/operational settings, orphaned pending submission reconciliation, and inviting/updating/removing **Editor** and **Reader** members. | Cannot manage other **Administrator** members or **Primary**, and cannot run hosted restore, full workspace export, billing, or Primary transfer. |
| **Editor** | Full portfolio reads and writes (properties, leases, money, maintenance, inspections, tasks, files, and personal unfinished forms). | Cannot manage team members, provider categories, or workspace custody/protection settings. |
| **Reader** | Read-only browsing across the workspace, reports, record history, attachment downloads, and personal navigation/appearance preferences. | Cannot create, edit, upload, verify evidence, or save unfinished forms. A **Read-only (Reader)** indicator stays visible in the header. |

- **Inviting members:** **Primary** and **Administrator** members create copy-once invitation links valid for **7 days**. Share the link directly with the teammate; they must sign in with the exact invited email address. Pending invites count against the workspace seat limit (`max_members`). Reissuing an invite revokes the prior link and generates a new 7-day link. If a plan downgrade lowers `max_members` below active members, existing members stay active while new invites are blocked until seats are freed or the plan is upgraded.
- **Role changes, device sign-out, and removal:** Changing a member's role takes effect immediately — if an active editor is downgraded to **Reader** while editing a form, their next submit is rejected cleanly while preserving their unsaved text so nothing is lost. **Sign out all devices** (in the security menu or a member's row in **Settings → Team**) revokes only that member's sessions without signing out teammates. Removing a member or choosing **Leave workspace** immediately revokes all of their sessions and discards their active drafts; any interrupted submissions whose outcome was not confirmed move to **Orphaned pending reconciliations** for **Primary** or **Administrator** review. Historical audit entries continue to show the member's name as `(former member)`.
- **Primary ownership transfer & break-glass veto:** Under **Primary custody → Transfer Primary ownership**, the **Primary** owner can offer ownership to an active **Administrator** (or another active member if no Administrator exists). Both the outgoing **Primary** and the recipient must complete fresh Google verification (`<= 5 minutes`). Upon acceptance, the recipient becomes **Primary** and the outgoing owner becomes **Administrator**. If a platform administrator stages an emergency break-glass Primary transfer during a 7-day cooldown, the **Primary** owner sees a top-of-screen alert and can cancel (**veto**) the transfer immediately from **Settings → Team** with fresh Google verification.

## Product feedback

In a configured hosted workspace, choose **Send feedback** near Settings. Select **Report an issue**, **Suggest an improvement**, or **Other feedback**. Enter a message and optionally include a reply email or the app section. The form confirms receipt with a feedback reference. If delivery could not be confirmed, choose **Retry sending** to retry the same submission.

## Built-in AI availability

Open **Settings → AI assistance**. Settings supports Off, On this device and Cloud service configuration. Choices come from qualified registrations. The current production installation has no registered production adapters/actions/approval handlers; no model is downloaded by entering a label or key. Manual workflows remain available without AI.

When a release supplies a registered capability:

1. Choose a qualified adapter/model and the appropriate device/cloud connection.
2. For cloud use, review and explicitly save the required data-class disclosure for that named destination.
3. Enter secrets only in the write-only credential field. They go to the device credential store and are excluded from workspace backups.
4. Run the supported synthetic connection probe; inspect its result. A successful test is not proof every future source/action is permitted.
5. Enable/configure only permitted actions and limits; review redaction-profile summaries.
6. Use global pause to stop governed assistance when needed. Disable or change a connection through its specific controls.

A model key is not permission for an external personal assistant. Connected-assistant setup/transport is separately deferred. No fallback to a different cloud/device provider is implied.

## Review supported AI drafts

If a registered action and owning approval handler are available, open the draft review from the supported source/AI interface. Inspect frozen provenance, governed input and original-source comparison. Edit proposed output, save the edits and review the acknowledged saved version; editing clears prior confirmation. Approve only with current available source and an enabled owning handler. Dismiss/rework only through decisions actually offered by that action.

AI output is proposed/advisory. It does not send messages, sign agreements, contact providers or commit money without the supported explicit review action. Missing/stale/disabled capability explains why approval is unavailable; do not bypass it by making a second connection.

## Uncertain credential/probe outcomes

External-effect operations can have uncertain results. Follow original-key lookup and explicit acknowledgment before attempting another change. Never put credentials into notes, general unfinished forms, source content, screenshots shared for support or application configuration. After restore, credentials/connections may require fresh device authorization.

## Dashboard scheduling

Under **Settings → Home**, choose **Automatic refresh**: every 1, 5, 10, 15 or 30 minutes. The default is **5 minutes**. This browser preference saves automatically and survives reloads; it is not included in workspace backups. Home refreshes its cards while visible, and Needs action may update sooner when a deadline or follow-up becomes due.

Home uses live reads, not a snapshot cache or a Dashboard cron job. Background scheduling independent of an open browser remains deferred.
