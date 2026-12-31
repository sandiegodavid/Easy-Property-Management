# DATA-004 — CSV contract 1.0

**Onboarding coverage decision.** Export committed properties, owners, units, participants and agreements through their ordinary current rows and field selections. Exclude setup goals, specialist notes, invitations, staging, mappings, candidates, approvals, import receipts and original source bytes. These are operational or temporary. Provide a separate Primary outcome report. [Financial cutover](onboarding/ONBOARD-003_DESIGN.md) must qualify any new monetary types before release. Opening positions cannot appear as cash receipts.

**Accepted design • implementation pending.** Companion to the [workspace export design](DATA-004_DESIGN.md). The contract defines public fields and their meaning independently of storage names. The [business dictionary](../database/operator-business.md) and source modules own the underlying facts.

[Package](#1-package) · [Selection and privacy](#2-selection-and-privacy) · [Core files](#3-core-files) · [Financial activity](#4-financial-activity) · [Reconciliation](#5-financial-controls) · [Operations](#6-operations-files) · [Spreadsheet rules](#7-spreadsheet-rules)

## 1. Package

Always deliver one ordinary ZIP named `Stedana-Export-YYYY-MM-DD-HHMMSS-UTC.zip` or `Stedana-Export-PARTIAL-YYYY-MM-DD-HHMMSS-UTC.zip` using the snapshot time. Exclude workspace names and identifiers from paths and download names. Use fixed relative paths, one CSV per listed dataset under its category folder, no embedded archive, macros, binaries, hidden tabs or machine-only JSON manifest.

- `README.txt` starts with COMPLETE or PARTIAL, the workspace display name, snapshot UTC and completion times, scope, format version, selected disclosures, auto-included dependencies, omissions, failures, warnings and safe retry advice. Include the disclaimer below, human-readable file and column dictionary, joins, code and null meanings, formula escaping and import guidance. Include the reconciled financial summary only when Money succeeds.
- `export_summary.csv` has columns `dataset,category,selection,status,row_count,file,reason_code,warning_count`. One inventory row per available dataset. Selection is `selected`, `required` or `excluded`. Status is `included`, `failed`, `skipped` or `excluded`. Count data rows only. Use 0 for an included header-only file and blank count and path for absent files. Use fixed safe codes, with explanations in README. Never include monetary totals here.
- Keep coverage and status distinct. A complete A package covers selected core records only. On partial exports repeat the warning before any figures. A missing financial file means unavailable figures, never zero. Repeating an export creates a new snapshot.

**Required disclaimer in Review and README**

> This export contains the current recorded state of your selected business records at the time shown. It may include archived records, completed work and previously recorded transactions. Previous record versions, change history, audit logs, attachment contents, credentials and internal system data are excluded. Financial information is consolidated for spreadsheet analysis. This export cannot restore your workspace or reproduce every underlying business relationship. Use the encrypted workspace backup for complete recovery. The downloaded ZIP is not password-protected. Store it securely.

If Money is requested, explain that scheduled amounts and estimates are not income, corrections can restate earlier periods and the figures do not establish a bank balance, profit, tax position or an owner's entitlement. Warn that ordinary names, addresses and selected contact details are personal data even with every optional switch off.

## 2. Selection and privacy

**Snapshot rule.** Export each eligible record in its last authoritative state as of the pinned read, including archived entities, terminal work, expired leases with final terms, recorded drafts where allowed and scheduled commitments. An independent dated event such as an effective receipt or work journal entry is a record in its own right. Suppress old revisions, correction chains, superseded entries, canceled occupancy, former ownership intervals, deleted records, discarded drafts, command receipts, audit streams, waiting history and hypothetical future periods. Never reconstruct an earlier edition of the workspace.

**Relationships.** Keep original business UUIDs. Preserve typed IDs even when the target is outside the selected files, unless the relationship itself is prohibited. Use current display labels for convenience and retain recorded roles. A label is never a join key. Preserve unknowns. Never invent a Party for the operator, allocate money by ownership percentage, attribute old dealings to today's owner or infer a payer from lease participants.

- Each category selects its available non-sensitive types. Leaf selection may require a parent identity subset. Walk required parent edges only. Include just referenced rows, deduplicate by business key and merge with explicitly chosen complete types. For a required-only row, populate just the join keys, safe display, kind and lifecycle needed by the selected record. Leave unrelated columns blank and mark the file as required in the inventory. Never recursively select all siblings, contacts, linked documents, participants or notes.
- Require Spaces → Properties, ownerships → Properties and named Parties, occupancy/availability → Spaces, role profiles and contacts → Parties, all provider details → Providers, category assignments → categories, leases → Spaces, lease children → their parent and participants → their named Parties. For B require child rows' owning record, including observations → areas → reports. Participant rows require their named Party where one exists. File links require their logical file. Include minimal member profiles only for permitted attribution. Optional external context uses ID and safe display alone. Money stands alone.
- If a reference is required for meaning, validate it in the source even when the target CSV is unselected. A missing required row fails the dependent dataset. An intentionally unselected external target is legitimate. Explain unexpanded references in README. Never recover a prohibited target from a second join.

| Explicit opt-in, off by default | Effect |
| --- | --- |
| Private notes and descriptions | Includes fields marked † below, detailed narratives, internal explanations, private instructions and original filenames. |
| Communication content | Enables fields marked ‡ including subject and body. Does not by itself select drafts. |
| Unsent communication drafts | Adds retained unsent records and their eligible selected relationships. Draft content requires both draft and content switches. |
| Provider references and reputation links | Enables the two marked provider files, including third-party contact details and permitted public URLs. Their † fields still need the first option. |

Keep fixed headers and blank suppressed values. Show the provider opt-in only under Providers and enable its files individually. Clearing it clears both selections. Show draft and content options only for Communications. Show the private option only if at least one selected file has a private field. Never use an opt-in to expand otherwise unnecessary dependency rows. Short operational titles and explicitly selected contact methods are ordinary fields. Draft leases and inspections carry their actual status. Release no official identifier numbers, even masked, identity documents, credentials, bank details, raw payment references, access subjects, authentication data, provider tokens, content hashes, object locations, staging paths, machine drafts, hidden recovery data, raw Intake or AI evidence. Apply this boundary to URLs, free text, labels, joined records and error messages. Only specifically validated masked payment references qualify. Reject URLs containing secrets or private access links. Omit and count unsafe optional fields with a visible warning, fail the file for inseparable required data. Use deterministic allowlists and sensitive-pattern checks. Warn that free text can still contain personal information. No automatic anonymization guarantee.

## 3. Core files

Each name below is a relative path without `.csv`. Headers appear left to right. † and ‡ mark policy, never part of a header. A prefix such as `property_id,property_name` means two scalar columns. All dates and derived values use [section 7](#7-spreadsheet-rules). Status and lifecycle labels come from the owning module. Define every code in the generated dictionary. Never derive a stored status from a display label.

### Portfolio

| File | Ordered columns |
| --- | --- |
| portfolio/properties | `property_id,display_name,property_type,inventory_layout,address_line_1,address_line_2,city,region,postal_code,country_code,time_zone,local_date_at_export,status,archived_at_utc,notes†` |
| portfolio/spaces | `space_id,property_id,property_name,display_name,space_kind,suite_or_floor,status,archived_at_utc,occupancy_at_export,availability_at_export,notes†` |
| portfolio/property_ownerships | `ownership_id,property_id,property_name,owner_kind,party_id,owner_name,share_percent,starts_on,ends_on_exclusive,last_included_on,state_at_export` |
| portfolio/space_occupancy | `occupancy_id,space_id,space_name,occupancy_status,starts_on,ends_on_exclusive,last_included_on,state_at_export,source_kind,source_id,note†` |
| portfolio/space_availability | `space_id,space_name,availability_status,available_on,source_kind,source_id,note†` |

Use [Portfolio](../modules/portfolio.md) for current and scheduled intervals evaluated on the property's local day. Never combine vacancy and availability or equate lease end with move-out. Preserve unknown and unset states. Ownership shares use recorded basis points divided by 100. An unknown share stays blank, including for a single owner. Operator ownership uses its kind and a blank Party ID. Omit historical assignments even when the property remains.

### People

| File | Ordered columns |
| --- | --- |
| people/parties | `party_id,party_kind,display_name,status,archived_at_utc` |
| people/party_contacts | `contact_id,party_id,party_name,method_kind,label,display_value,extension,is_primary,status,archived_at_utc` |
| people/owners | `party_id,display_name,status,archived_at_utc` |
| people/tenants | `party_id,display_name,preferred_contact_id,do_not_contact,identification_recorded,status,archived_at_utc,notes†` |
| people/providers | `party_id,display_name,selection_status,selection_reason†,identification_recorded,status,archived_at_utc,notes†` |
| people/provider_categories | `category_id,display_name,description†,display_order,status,archived_at_utc` |
| people/provider_category_assignments | `assignment_id,provider_party_id,category_id,category_name,status,archived_at_utc` |
| people/provider_services | `service_id,provider_party_id,display_name,status,archived_at_utc` |
| people/provider_service_areas | `area_id,provider_party_id,display_name,country_code,status,archived_at_utc` |
| people/provider_work_history | `work_id,provider_party_id,property_id,property_name,performed_on,summary,outcome_notes†,archived_at_utc` |
| people/provider_references (opt-in) | `reference_id,provider_party_id,reference_name,organization_name,relationship,email,phone,notes†,archived_at_utc` |
| people/provider_reputation_links (opt-in) | `link_id,provider_party_id,source_kind,source_name,url,last_checked_on,notes†,archived_at_utc` |
| people/workspace_members (references only) | `member_id,display_name,status,archived_at_utc` |

A full Party selection includes roleless people and organizations. One Party may have several profiles with independent archive states. Derive client owners from named current or scheduled ownership. Preserve referenced former Parties without rebuilding prior periods. Contact rows include address methods and primary flags per kind. Export the stored display form. Identification recorded means presence only, never identity verification. Use portable profile names of referenced current or former members only. Populate `recorded_by_member_id` only where declared below and directly resolvable to a permitted business actor. Otherwise leave it blank. Never scan audit history to infer an actor or export a login roster.

### Leases

| File | Ordered columns |
| --- | --- |
| leases/leases | `lease_id,space_id,space_name,property_id,property_name,lease_kind,status,contract_starts_on,contract_ends_on_exclusive,contract_last_included_on,occupancy_starts_on,executed_on,actual_move_out_on,end_reason,utilities,max_occupants,pet_policy,smoking_policy,subletting_policy,short_stay_policy,renters_insurance_required,renters_insurance_min_liability,early_termination_terms,policy_notes†,notes†` |
| leases/lease_terms | `term_id,lease_id,effective_on,ends_on_exclusive,last_included_on,state_at_export,base_rent,currency_code,payment_frequency,payment_due_day,agreed_security_deposit,proration_method,notice_clause,end_of_term_behavior,deposit_return_window_days,deposit_interest_rate_percent,deposit_rule_reference` |
| leases/recurring_charges | `charge_id,term_id,charge_kind,label,amount,currency_code,prorate,sort_order` |
| leases/lease_participants | `participant_id,lease_id,tenant_party_id,tenant_name,participant_role,starts_on,ends_on_exclusive,last_included_on,notes†` |
| leases/lease_operating_notes | `note_id,lease_id,category,effective_on,note†,source_reference†,recorded_at_utc,recorded_by_member_id` |
| leases/renewal_options | `option_id,lease_id,status,proposed_starts_on,proposed_ends_on_exclusive,notice_due_on,response_due_on,decided_on,notes†` |
| leases/termination_cases | `case_id,lease_id,status,reason,notice_received_on,requested_termination_on,expected_move_out_on,agreed_termination_on,accepted_on,completed_on,tenant_explanation†,contract_clause_reference,operator_notes†` |
| leases/termination_proposals | `proposal_id,case_id,status,proposed_termination_on,expected_move_out_on,rent_responsibility_ends_on,termination_fee,currency_code,fee_waived,replacement_tenant_condition,access_arrangement†,other_terms,response_due_on,decided_on` |

Include current operative terms, independently scheduled terms and their recurring lines, or the final applicable terms for an ended lease. Keep the recorded participants of the retained contract. Include current renewal options, retained termination cases and latest applicable proposals including pending ones. Label unsigned proposals explicitly. Preserve signed contractual clauses by default. Keep private commentary separate. Current operating notes exclude corrected predecessors. Use the source contract for actual move-out and Finance responsibility dates without subtracting a day from an already inclusive date.

## 4. Financial activity

`money/financial_activity.csv` is the only financial dataset. No second summary CSV, posting ledger, allocation dump or synthetic balancing row. Use the [Finance](../modules/finance.md) and [late fee](../modules/late-fees.md) services' source definitions. A contract amount in Leases or a quote in Maintenance describes its source and is never counted as a financial posting.

One row per `(record_type,record_id,activity_type)`. Order by business date with undated rows last, then by that unique tuple. The following header groups concatenate in order. Use the singular business source kind for `record_type` and its stable UUID for `record_id`. Use the activity codes in the table below. Settlement credits and deductions use their own item IDs, with the settlement as their source.

| Group | Ordered columns |
| --- | --- |
| Identity and time | `record_type,record_id,activity_type,status,activity_on,due_on,period_starts_on,period_last_included_on,time_zone,local_date_at_export` |
| Business context | `property_id,property_name,space_id,space_name,lease_id,lease_label,category_id,category_name,description†` |
| Parties | `payer_kind,payer_party_id,payer_name,recipient_kind,recipient_party_id,recipient_name,provider_party_id,provider_name,reported_by_owner_party_id` |
| Provenance | `source_kind,source_id,funding_source,payment_batch_id,payment_method,masked_reference,deposit_account_id,destination_account_id,destination_lease_id,currency_code` |
| Contributions | `money_in,money_out,net_movement,recorded_receipt_amount,outstanding,unapplied_credit,noncash_amount,scheduled_amount,deposit_obligation,destination_deposit_obligation,coverage_status,notes†` |

**How to read the amounts.** Each numeric column answers a different question. Never add columns together as a transaction total. Leave inapplicable amounts blank. Report a known zero as `0.00`. Use nonnegative external inflows and outflows and signed `net_movement = money_in − money_out` for actual activity. Keep deposits separate from operations. `recorded_receipt_amount` matches Finance's recorded rent and fee receipts even for internal settlement funding. `outstanding` and `unapplied_credit` are current balances. `noncash_amount` describes internal movement. `scheduled_amount` represents an existing commitment. The two signed obligation columns identify deposit effects by account. No untyped general amount column. Use `activity_on` for the actual received, paid, transferred or effective business date, and `due_on` for the expectation due date or scheduled check date. Leave unknown dates blank. Use `source_kind,source_id` for the linked origin, including expense refunds and internal funding. Never duplicate amounts to flatten a many-to-many relationship.

| Activity type | Row and contribution rule |
| --- | --- |
| `rent_due`, `fee_assessed` | One effective expectation or assessed fee. Report remaining outstanding after valid adjustments, credits, allocations and waivers. Keep rent and fees separate. Distinguish due, settled and scheduled. Future recorded rent uses `scheduled_amount` for the remaining commitment, outside current due totals. No projected charges or unassessed fees. |
| `rent_received`, `fee_received` | Each effective receipt once on its received date, including any unapplied portion. Record full receipt and external inflow unless internally funded. Report residual credit only on its originating receipt. Never turn allocations into income. A combined payment has two independently valid legs with the same batch ID. |
| `scheduled_check` | One live undeposited check using printed date as scheduled date and actual receipt date as context. Once deposited, count only the effective receipt. Exclude returned, replaced and void entries. Do not add checks to scheduled rent as separate obligations. |
| `expense_paid`, `expense_refunded` | Actual paid expense as outflow, each active refund of an active expense as inflow on its own received date. Link the parent by source ID. Keep original paid amount intact. Preserve recorded merchant, provider and funding facts. |
| `deposit_received`, `deposit_refunded` | Active receipt as inflow and positive obligation. Actual effective refund as outflow and negative obligation, including a retained refund whose authorizing settlement was later voided. Never infer payment from lease terms or settlement approval. |
| `deposit_credit`, `deposit_deduction` | Current approved or completed settlement items only. Signed obligation increase or decrease. No external movement. An applied rent deduction reduces rent outstanding through the effective adjustment. A fee application links the deduction source to the actual fee receipt. Count the obligation decrease here and the recorded fee receipt on its own row. Put the noncash funding amount on only one row, the deduction. |
| `deposit_transfer` | One active transfer with originating account and destination account and lease. Report noncash amount once, negative source obligation and equal positive destination obligation. No new receipt or refund. |

Preserve verified owner-report context on the resulting receipt only. Exclude pending reports, unposted approvals, voids, NSF reversals, replaced predecessors, draft settlements and internal calculations. Use current validity even when a correction restates a prior period. Map actual payment method and validated masked reference only when recorded. Do not infer a third-party payer, owner distribution, receipt recipient or payment method. Keep known gaps in coverage visible in `coverage_status` and README. Do not create records to fill them. Include recurring add-ons and adjustments through Finance's authoritative balances.

### Planned owner accounting coverage

[Owner accounting A–D](owner-accounting/README.md) must qualify versioned columns, stable relationships, exclusions and controls before enabling each source. These are future additions to the allowlist. Keep one consolidated Money file. Never reinterpret tenant late-fee rows as management charges.

| Source | Current snapshot coverage |
|---|---|
| OWNER-007 | Confirmed current structured terms, owner/property account, component responsibility and coverage. Preserve IDs and dates. Omit private agreements, internal posting chains and unresolved preparation. |
| OWNER-005 | Effective fee obligations, credits, applied and remaining amounts, direct and withheld collections and refunds. Keep collection and service dates distinct. Withholding is internal. |
| OWNER-002 | Contributions, advances, restrictions, effective payments and current disbursement status. Distinguish noncash openings and internal transfers. Exclude unposted approval detail. A register is separate from workspace portability. |
| OWNER-001 | Current finalized statement metadata and owner/property references only. Exclude superseded versions, PDFs, recipient packages and draft or private narrative. |

Prevent cash duplication across headers, allocations and source receipts. Retain privacy controls and masked references. Preserve the DATA-004 partial-file policy. Historical adjustments and allocation detail remain DATA-005.

## 5. Financial controls

Independently compare exported contributions in exact cents with Finance's same-snapshot totals. Use the full retained activity range and all relevant properties including archived ones. Partition `MoneySummaryService` comparisons into disjoint inclusive local-date windows of at most 3,660 days and batches of at most 100 explicit property IDs. Use caller-owned snapshot readers. Never sum point-in-time balances across windows. Reconcile them once per relevant account or source obligation including cases with no dated activity.

- Reconcile rent and fees received separately, operating receipts, paid expenses, refunds, net expenses, rent less net expenses and operating receipts less net expenses. Use recorded receipts for those metrics. Reconcile external movement separately from internally funded fees.
- Reconcile assessed fees and due rent separately from future scheduled amounts and unapplied credits. Check for duplicated keys, missing valid sources, inconsistent deposit funding, orphan references and row multiplication from joins.
- Reconcile deposit receipts, approved credits, approved deductions, actual refunds and transfers by account. Include both sides of transfers once. Transfers cancel portfolio-wide. Preserve negative obligations and disclose positive and negative component totals. Do not imply settlement completion from zero.
- Render the validated totals on the protected result and in README only. Include date coverage, current balance timestamp and caveats. If any required comparison fails, withhold the entire Money file and its totals. Follow the [partial-result rules](DATA-004_DESIGN.md#4-service-and-snapshot).

**Acceptance examples**

| Fixture | Expected result |
| --- | --- |
| $1,000 rent receipt with $800 applied across two periods | One $1,000 inflow and receipt, $200 credit. Allocations add no rows. |
| $950 rent and $50 fee in a batch, fee subsequently voided | $950 rent remains. No fee contribution. |
| $300 January expense with $70 February refund | January outflow $300, February inflow $70, net expense $230. |
| $500 held, $100 applied to rent and $25 to assessed fees | Obligation $375 before any refund. Rent balance reduced by $100. Fee received $25. Neither application produces an external inflow. |
| $400 moved to renewal lease | One transfer, −$400 and +$400 by account, zero portfolio movement. |
| Two time windows and one $900 current deposit obligation | Current obligation $900 once. |
| Reconciliation fails alongside a valid empty Properties selection | Partial ZIP with Properties headers and an explicit Money failure. No financial CSV or totals. |

## 6. Operations files

Milestone B adds these groups to the same picker, review, delivery and retry paths. All dependent records respect the visibility of their parent.

### Maintenance

| File | Ordered columns |
| --- | --- |
| maintenance/issues | `issue_id,property_id,property_name,space_id,space_name,inspection_observation_id,summary,description†,category,category_detail†,priority,status,reported_at_utc,reported_local,reported_time_zone,reporter_role,reporter_kind,reporter_party_id,reporter_name,resolution_summary†,resolved_at_utc,cancelled_at_utc,cancellation_reason†` |
| maintenance/cost_contexts | `context_id,issue_id,context_kind,label,amount,currency_code,observed_on,source_note†` |
| maintenance/quotes | `quote_id,issue_id,provider_party_id,provider_name,label,scope_summary†,amount,currency_code,received_on,valid_through,earliest_work_start_on,estimated_work_finish_on,status,terms_notes†` |
| maintenance/assignments | `assignment_id,issue_id,provider_party_id,provider_name,quote_id,assigned_at_utc,ended_at_utc,selection_reason†,instructions†,end_reason†` |
| maintenance/appointments | `appointment_id,issue_id,assignment_id,provider_party_id,provider_name,starts_at_utc,starts_local,ends_at_utc,ends_local,time_zone,purpose,instructions†,entry_notice_sent_at_utc,entry_notice_method,status,completed_at_utc,outcome_note†,cancelled_at_utc,cancellation_reason†` |
| maintenance/work_journal | `entry_id,issue_id,assignment_id,entry_kind,source_kind,occurred_at_utc,occurred_local,time_zone,summary,detail†,outcome_status,outcome_summary†,follow_up_required,operator_verified` |
| maintenance/issue_expenses | `link_id,issue_id,expense_id,archived_at_utc` |

Keep terminal issues and appointments with current outcomes. Retain independent quotes and assignments with their final disposition, exclude replaced versions and void cost records. Resolve journal corrections to the latest effective entry for each distinct activity. Never infer an expense from a quote. Expense links carry IDs only and survive a failed Money projection if their own references validate.

### Inspections

| File | Ordered columns |
| --- | --- |
| inspections/templates | `template_id,display_name,applicability,archived_at_utc,notes†` |
| inspections/template_items | `item_id,template_id,area_name,item_name,sort_order` |
| inspections/reports | `report_id,lease_id,space_id,space_name,report_kind,status,walkthrough_on,conducted_by,tenant_presence,finalized_at_utc,general_notes†` |
| inspections/areas | `area_id,report_id,display_name,sort_order,notes†` |
| inspections/observations | `observation_id,area_id,item_name,condition_state,cleanliness_state,observed_on,is_completed,completed_at_utc,sort_order,notes†` |
| inspections/acknowledgments | `acknowledgment_id,report_id,participant_id,status,acknowledged_on,notes†` |
| inspections/comparisons | `comparison_id,lease_id,pre_report_id,post_report_id,pre_observation_id,post_observation_id,comparison_state,operator_notes†` |

Keep current drafts, finalized reports and effective comparisons. Omit abandoned drafts and superseded versions. Label incomplete observations. A comparison is a retained relationship, never a request to export prior revisions or evidence content.

### Coordination and documents

| File | Ordered columns |
| --- | --- |
| tasks/tasks | `task_id,title,status,priority,is_all_day,due_on,due_at_utc,due_local,due_time_zone,completed_at_utc,cancelled_at_utc,related_type,related_id,related_label,waiting_for_kind,waiting_for_label,follow_up_at_utc,follow_up_local,follow_up_time_zone,notes†,outcome_note†` |
| tasks/reminders | `reminder_id,task_id,remind_at_utc,remind_local,time_zone,status,acknowledged_at_utc,dismissed_at_utc` |
| communications/communications | `communication_id,direction,channel,status,occurred_at_utc,occurred_local,time_zone,recorded_at_utc,subject‡,body‡` |
| communications/participants | `participant_id,communication_id,party_id,party_name,contact_id,role` |
| communications/links | `link_id,communication_id,entity_type,entity_id,property_time_zone` |
| owners/concerns | `concern_id,owner_party_id,owner_name,property_id,property_name,space_id,space_name,lease_id,tenant_party_id,originating_communication_id,concern_type,summary,description†,priority,status,raised_at_utc,raised_local,time_zone,resolved_at_utc,resolution_summary†,dismissed_at_utc,dismissal_reason†` |
| reviews/information_reviews | `review_id,subject_kind,subject_id,area,basis,reason†,time_zone,next_review_on,recorded_by_member_id` |
| documents/files | `file_id,category,media_type,size_bytes,uploaded_at_utc,availability_at_export,original_filename†` |
| documents/file_links | `link_id,file_id,entity_type,entity_id,purpose,archived_at_utc` |

Export current waiting fields only while waiting. No `waiting_history` or `business_events`. Omit deleted tasks. Preserve the actual all-day date. Use the current recorded communication or eligible draft without earlier revisions. Do not include contact snapshots through participant edges. Withhold prohibited target IDs, labels and links together, including references to excluded drafts and raw Intake or AI. Retain effective concerns and the latest applicable review per subject and area.

Export metadata once per logical file even for shared content. Keep allowed archive states on links. Exclude files used exclusively by prohibited sources. For mixed links export only permitted associations. Derive category from the Files media classification and uploaded time from the logical record's creation. Use Files' last recorded availability or explicit unknown, never promise a fresh integrity check. Do not fetch, hash, decrypt or test evidence bytes. Original filenames can contain sensitive information and always require the private option.

## 7. Spreadsheet rules

- UTF-8 CSV with BOM, commas, one header row and CRLF record endings. Quote text, double embedded quotes and preserve multiline values inside the field. Deterministic category, file and key order. Use plain text identifiers, codes, phone numbers and postal codes. No formulas, hyperlinks generated by the app, HTML or locale-dependent delimiters.
- Before quoting, inspect every untrusted text field including labels and filenames. Detect leading formula markers `=`, `+`, `-` and `@` after whitespace, control or invisible prefixes and compatibility normalization, including full-width variants. Also protect leading tabs, CR and LF. Prefix the original risky text with an ASCII apostrophe. Never normalize the actual stored source. Reject invalid binary/control data that cannot be safely represented. Test delimiter and quote breakouts and embedded newlines. Keep typed negative financial values numeric. No unsafe raw switch.
- Use `TRUE` and `FALSE`, blank for missing or withheld values and visible zero for known numeric zero. Keep USD decimals exact to two places without currency symbols or grouping. Express `60.00` as sixty percent. No spreadsheet arithmetic is authoritative.
- Use ISO `YYYY-MM-DD` for business dates, UTC timestamps with `Z` for instants and local date-time with recorded IANA zone for scheduled events. Never convert a date-only value through UTC. For exclusive ends derive the last included calendar day in the source calendar. Open ends leave both blank. Explicitly document recorded dates versus derived fields ending `_at_export`.
- Tell users to unzip first, then use Excel **Data → From Text/CSV** with UTF-8 and comma selected. Set ID, phone, postal, code and date columns to Text before conversion. Disable automatic conversion when importing into Sheets. Explain protective apostrophes, date conversion and precision risks. Warn for oversized cells or sheet limits and retain complete safe fields for a standards-compliant reader. Never silently truncate or split records. Qualify both Excel platforms and Sheets with synthetic fixtures. Numbers and LibreOffice are best effort.
- Publish format version in README and preview. Append compatible columns at the end of the affected file. Renames, removals, reordered columns, changes to row grain, null semantics or monetary meaning require a major version. Maintain golden headers, parser round trips and representative expected rows per release. Ship only the latest greenfield format.

