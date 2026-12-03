# Portfolio, people and providers

[Manual contents](README.md)

On **Properties**, choose a property by name and address from the **Property** dropdown. Use **Status** to include archived properties, or choose **All properties** to clear only the property selection.

## Add a property and confirm its status

1. Open **Properties → Create property**.
2. Enter the display name, supported property type and US address. Choose **State** from the dropdown of all 50 states and Washington, D.C.; the form saves its abbreviation. The country is supplied automatically as US; review the derived property time zone. Existing saved state names remain readable. Some states span time zones, and the bundled lookup has limited coverage. If it cannot resolve the address, choose **Property time zone (optional override)** explicitly. This does not verify that the street address exists.
3. Review the owner cards, then save. Keep **You** for a self-owned property. Use **Add owner** to search saved people and organizations as you type, browse 10 at a time, or **Create a new owner** with optional contact details. The same picker is used by **Change ownership**. Clear the search box to clear its results; there is no separate Search or Hide results action. Add the owner to the cards before saving the property form. Creating the property saves its new owners and contact details together. Incomplete input autosaves automatically and remains accessible from **Unfinished forms** without creating the property.
4. Open the property's **Overview** for a summary. Use **Property setup** for configuration and **Home**, **Office** or **Suites** for rental status, depending on the property's layout.
5. Record occupancy and leasing status through their distinct actions. Supply effective dates, reasons and confirmation as required; do not mark a property vacant merely because no lease was entered.
6. Complete related lease, rent and deposit setup, then resolve missing information shown in Information review.

Residential homes/condos/townhomes have one rentable home per property in the current model. An office property can be rented as a whole office or as separate suites. The tab uses **Home**, **Office** or **Suites** accordingly; individual suite names remain visible. Separate managed condo units may be separate properties sharing a building address. Multi-unit apartment-building operations are outside this release.

The property address appears directly below its name in the shared header on every tab. **Overview** shows compact occupancy/leasing status, review cards and **Owners**, with Current/Former filters and **Change ownership** beside the heading. It also retains contextual Tasks, which have no dedicated property tab. Use **Home/Office/Suites**, **Leases**, **Money**, **Maintenance** and **Conversations** for their detailed records rather than looking for duplicate sections on Overview.

## Edit, classify and schedule changes

Use **Edit property** for the property record. Open the property's **Home**, **Office**, or **Suites** tab to manage rental status. Choose **Set occupancy** for a rental that has never been classified. Initial classification takes effect today in the property's time zone and can also set availability.

Occupancy records whether the rental is occupied or vacant. Availability records when you want to offer it for leasing. Choose **Available later** to set a date, using today or a future date in the property's time zone. A vacant rental can remain unavailable while you prepare it.

Use **Change opening date** to move a planned opening, choose **Available now** to open early, or choose **Not available** to pause leasing. The editor starts with the existing date and note. Change or clear the note only when you want to replace it. On the opening date, the rental becomes available in the property's time zone. Expand **Availability history** to see earlier dates, settings, and notes.

After adding a suite, use **Set availability** from the saved confirmation. A restored suite retains its previous setting and offers **Review availability**. Archived and source-managed rentals identify where to review their setting.

Use **Update occupancy** to schedule a new change. Each rental can have one transition per day. Use **Correct an error** on the current manual record when it was entered incorrectly. The correction keeps its original date and records your reason. Under **Scheduled occupancy**, use **Edit scheduled occupancy** or **Cancel scheduled occupancy** on the latest manual transition. Review any later schedule before changing an earlier entry. Expand **Occupancy history** to see past, cancelled, and corrected records.

If a lease recorded the vacancy, follow **Review recorded move-out**. A rental may be vacant while the previous lease is still signed. You can prepare a new draft, and signing can proceed once the prior lease is ended or its termination is completed.

The **Occupancy** and **Availability** filters on Properties match the same active rental. Property cards identify matching rentals. The result total counts properties, and the status summary counts active rental units across the portfolio or at the selected property. **View upcoming leasing openings** lists individual rentals in opening-date order.

Use **Leases** to start a lease draft and review agreements, tenants and contract dates. Agreements are grouped by home, office or suite; eligible rentals offer **Start lease draft** or **Continue draft**. The draft shows the selected rental’s leasing status, note, and any scheduled date so you can review availability alongside the lease start. Past, future and draft leases are included by default. Clear **Include past, future and draft leases** to see only leases with current occupancy. Paging applies to agreements, so another page may contain more agreements for the same rental. The rental-status tab keeps only the compact current-lease shortcut, rather than repeating the agreement list.

For a single home or whole office, use **Archive property** in **Property setup** rather than archiving its only rental unit. In a multi-suite property, **Archive suite** retires an individual suite while the property remains active; the archived suite offers **Restore suite** when permitted. Temporary vacancy or a pause in leasing should use occupancy or leasing status instead. Archiving retains history and can leave unresolved Home obligations. It is not deletion or proof that money is settled.

## Owners and ownership

Client owners use shared person/company identities. Create or select the identity, open the Property and choose **Change ownership**. Review the complete proposed relationship set/effective context before confirming; do not accidentally remove another retained relationship. Self-owned properties do not need a fabricated client-owner identity.

Each owner card includes an optional **Ownership share (%)** for that property. Enter the confirmed percentage with up to two decimal places, or leave it blank as **Not recorded**. When every share is known, the total must be exactly 100%; known shares must leave room for any unknown owners. Never guess an equal split. Shares appear alongside owners in the property list and the property's **Owners** section. On the owner's **Properties** tab, each property card shows the ownership share, effective dates and status. Open **Ownership history** on the card to see earlier periods. To change a share, use **Change ownership** and choose its effective date. These percentages do not calculate or split money, distributions or entitlements.

**Owners** lists client owners. **Overview** uses current ownership to show Tasks, Owner concerns, and Information review. **Leases**, **Money**, **Maintenance**, and **Conversations** show records for the owner's current properties. Use **Ownership status** in the Owners directory or on an owner’s **Properties** tab to view Current, Former, or All ownership. To review activity for a former property, choose **Former**, open the property from its card, and select the relevant tab. In **Details**, use **Contact details** to add or edit email addresses, phone numbers, and mailing addresses. **Edit name and identity** is beside the contact heading. Owner money describes related whole-property activity and does not infer shares or distributable entitlement.

In a property's **Owners** cards, select a client owner's name to open their workspace; **You** identifies local-operator ownership and has no profile link. On an owner's **Properties** tab, select the property name to open that property.

When an Owners directory card has more properties than fit in its preview, the **+N more properties** link opens that owner’s **Properties** tab.

## People, contacts and tenants

On **Overview → Owners → Change ownership**, each selected owner shows their saved contact details. Use **Manage contact details** to edit the shared record. When adding a new owner, contact details are optional and save together with the ownership change.

You can keep multiple emails, phone numbers and mailing addresses for each person or organization. Each type has one **Primary** contact; the first is selected automatically. On **Add contact details**, existing contacts appear below the form with **Edit**, **Make primary** and **Remove** actions. Select **Make primary** and save to switch the primary for that type. If you want to remove a primary with alternatives, make another contact of the same type primary first. Removing the last entry is allowed. **Remove** archives the contact rather than deleting its history; archived contacts can be restored.

These contacts and primary choices are shared across owner, tenant and provider roles. A role's explicitly preferred contact remains a separate choice; primary changes do not replace it. Removing a preferred contact may require choosing a replacement or clearing that role preference.

On a tenant's detail page, **Add contact details** is beside **Contact details**, and **Edit tenant preferences** is beside **Tenant preferences**. Preferences include the contact to use and whether contact is allowed; notes can describe preferred contact times/time zone, communication channel, language or accessibility needs. **Archive tenant** below preferences archives the tenant role, not the shared person or organization.

**Official identification:** choose **Manage official IDs** on the tenant page to record a passport, driver's license, state/national ID, or an organization's business registration. Enter the issuing country (for example, `US`), optional state/region, **only the last four letters or digits**, and optional expiration date. Never enter a full ID number or upload a document scan here. You may record multiple IDs, edit them or remove entries. A tenant profile and lease draft can be saved without one, but every participant needs at least one recorded ID before you execute the lease. Recording details does not authenticate the document; check the document and expiration yourself. Saved changes use the tenant's existing conflict/retry safeguards. General activity hides ID details; contextual tenant history and encrypted backups retain the masked records.

Open **Tenants**, or `/tenants`. Tenant profiles and tenant actions use this path. Shared names and contact details used by owners, tenants and providers open their person record under `/parties`.

1. Search tenants by name (at least two characters), or choose **Browse tenants** to list tenants alphabetically, 20 per page. Search results update automatically; **Next tenants** continues either list. Select a tenant card to open their details. **Include archived tenants** adds historical records and starts again at the first page.
2. Use **Create tenant** next to the page heading for a new tenant.
3. For a person already recorded as an owner or provider, open their shared contact record and choose **Use identity as tenant**.
4. Add/edit contact methods and tenant preferences. Archive/restore individual contacts or roles using their own actions.
5. Review linked use before changing identity or lifecycle; editing a shared identity can affect several contexts.

A tenant role alone does not add a lease participant; use the Lease participant workflow. Archived identity/contact records remain historical and may still be referenced.

## Providers and categories

1. Open **Providers**; search by name or filter by category and preference. Cards show services, service areas and any preferred/avoid or archived status. **More filters** contains archive state, service, service area and references; **Clear filters** resets the list.
2. Use **Create provider** beside the heading. For a person or organization already recorded elsewhere, open their contact record and choose **More actions → Add provider role**.
3. Edit preference/avoid context and profile information.
4. Assign one or more active categories. **Manage provider categories** below the directory opens the separate catalog; it is also available in **Settings → Provider categories**.
5. Add services, service areas, work history, references and reputation links. Retain relevant dates and source URLs.
6. Archive/restore entries or category assignments individually; restore a category before reusing it where required.

Services are descriptive; provider categories are a separate shared catalog. Maintenance issue categories and expense categories are different lists. Preferred/avoid status informs selection; an avoided provider may require explicit override/reason in assignment. Provider history and reputation are recorded context, not live external reputation verification.

To hire for a repair, use the Maintenance quote/assignment workflow. Creating a provider, assigning a category or recording a paid expense does not assign them to an issue.
