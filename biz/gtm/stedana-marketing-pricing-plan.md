# Stedana — Marketing, Product, and Pricing Plan

Draft — 2026-12-09. Built from the tested product, not the roadmap. Status: updated 2026-12-09 — David confirmed all UX bugs reported in the interaction testing are fixed, so the marketing hold is lifted on the product side. No outreach has been sent yet; the first batch still waits for David's fresh go-ahead, and the live smoke gate SMOKE-01 to SMOKE-05 against demo-a has still not run.

## 1. Positioning: what Stedana actually is today

Do not market Stedana as "another all-in-one for landlords." DoorLoop, Buildium, and RentRedi already win that fight on payments, listings, and screening, and Stedana does not have payments yet.

The tested strength is different: **records integrity and owner trust.**

What the December 2026 interaction test verified as working: leases with renewals and terminations, inspections with condition comparison, rent receipts and allocations, expenses, security-deposit settlements, owner rent-report verification, owner concerns, maintenance with quotes, assignments, appointments, and work journals, retained evidence and files, and a full audit trail. That depth is unusual for small portfolios.

- B2B message (already settled): "Property management for small portfolios and their owners"
- Sharper pitch underneath it: "Send your owners a report they never have to question. Handle a deposit a court would accept."
- Tenant-facing message (already settled): "Everything about your home, handled."

What not to claim yet: fast payouts, listing syndication, tenant screening, or banking. Every one of those is a competitor strength and a Stedana gap today.

## 2. Who benefits most — the ideal customer

### Primary: small third-party managers, 10 to 100 units, managing for multiple owners

This is the wedge. A self-managing landlord does not need owner verification. A manager who has to prove every dollar to 5 to 20 owners does, and that is exactly what Stedana is built for, and what Avail and RentRedi do poorly.

Only about 22 percent of small properties are professionally managed. Sell to the managers winning the other 78 percent by helping them look trustworthy to owners.

### Secondary: landlords with 5 to 50 units who have outgrown spreadsheets

Especially in California, where the 21-day deposit deadline and documentation matter, and where a deposit or inspection dispute is the fear that makes them pay.

### Avoid for now

- 1 to 4 unit casual landlords: price-sensitive, and Avail's free tier wins.
- 200-plus unit firms: need enterprise general ledger, listings distribution, and full accounting.
- Anyone whose number one ask is banking, yield, or listing syndication.

## 3. How to find them — a concierge pilot cohort of 10

Do not run broad ads yet. Without payments, broad traffic will churn on that missing table stake. Run a concierge pilot instead.

### Where to find the 10

- San Diego and California landlord associations and REIA meetups
- BiggerPockets and r/Landlord
- Local property-manager Facebook groups
- Referrals from the people small managers already trust: CPAs and bookkeepers, eviction and landlord attorneys, and busy handymen and vendors who see the chaos daily

### The offer

Free for one full rent cycle. Stedana imports their portfolio, and David hand-produces their first owner statement in Stedana. No self-serve signup friction.

### What each pilot manager gets

- Free migration from Excel, Buildium, or AppFolio exports
- Locked founding price for 24 months
- Export-anytime, no lock-in guarantee, encrypted backup

### Kill criterion

If none of the 10 will pay after seeing an owner statement plus one rent cycle, the segment is wrong. Do not build payments to save it.

### After the pilot

Case studies named by outcome, not by feature: "deposit returned with zero dispute," "owner renewed the management contract after seeing the report." Then expand to lookalike managers in the same associations.

### Trust angles to sell against

The market's top complaint is payout holds: RentRedi reportedly holding funds 16-plus days, Avail 7 to 10 days on free ACH. Buildium users report total cost 30 to 50 percent above headline price once fees stack up. Stedana's counter is transparent pricing, no hidden payout margin, and records an owner can verify.

## 4. Product improvements — in this order

This is sequencing, not a wishlist. Each step unlocks the next.

### Step 0 — Fix the trust-eroding defects found in testing, before any owner sees the product — DONE 2026-12-09

Managers handing this to owners cannot have "looks buggy" moments. David confirmed on 2026-12-09 that all UX bugs reported in the interaction testing are fixed. The retest record through that afternoon shows:

- M-05/M-06: closed on every surface. Successor receipt forms and settlement math count transferred-in amounts, and the predecessor side was verified fixed in the final retest (DepositQueue To collect empty, predecessor records show Deposit Fully Received with no Still to collect, predecessor receipt form gates overages).
- MT-04: the Review replacement link after voiding a linked expense, and the future-dated appointment completion guard, both verified FIXED.
- Clear Filters: verified FIXED in MT-05, P2-TK-05, and M-04 Expenses.
- M-08 and P2-TK-03: adjudicated intended behavior by David, not defects (archive refused up front on Report 1; acknowledged reminders have no Dismiss, cancel is the terminal path).
- G-01 and G-03: test plan updated to match the app (Home redirect throughOn equals today; auto-save unfinished forms with recovery, no blocked-navigation dialog). The P2-TK-05 over-50 MiB import branch and the MT-05 archived/superseded reopen-guard branch were removed from the plan.
- The deposit carry-over restart defect found December 8 is fixed and has regression coverage (M-11 in the interaction plan plus a pytest).

Still outstanding, and not a UX bug: the live smoke gate SMOKE-01 through SMOKE-05 against demo-a has still not run, and the signed-out local Sign in control remains unverified. Run the smoke gate before the pilot starts.

### Step 1 — Owner statements plus a read-only owner view

Build this before payments. It monetizes depth Stedana already has: verification, owner concerns, and allocations. It is the reason a manager pays instead of a landlord.

### Step 2 — Payments and autopay, sold on speed and transparency

All 14 competitors in the October 25 research have payments. Stedana is the only one without it. Stedana does not win by having payments; it loses by not having them. Promise a clear payout timeline, no surprise holds, and fees shown before checkout.

### Step 3 — Dead-simple onboarding import

CSV and Excel import for properties, tenants, leases, and balances. Every hour of setup removed is worth more than a new feature right now.

### Step 4 — Tenant portal, narrow

Maintenance intake with photos, rent balance and receipt view, messages. Not a super-app. The AI-driven owner portal planned November 23 starts read-only, same as this.

### Step 5 — One governed AI wedge, as premium

The agent-triage design from October 19: maintenance email intake becomes a structured issue with urgency, a suggested provider, and a draft reply, with a human approving before anything sends. The app never does mail plumbing itself. That is defensible AI, not a chatbot bolt-on.

### Later, not now

E-sign for leases and renewals, automated rent and late reminders, year-end owner tax packet and 1099 preparation.

### Still later, or do not build

Listings, banking, a human coordination service, enterprise accounting.

## 5. Pricing

Price per unit, all-in, no fee creep — explicitly against Buildium.

| Tier | Price | Who it is for | What it adds |
|---|---|---|---|
| Landlord | USD 29 per month flat up to 10 units, then USD 2 per unit per month | Self-managing landlords | Core records, inspections, deposits, maintenance |
| Manager | USD 79 per month up to 50 units, then USD 1.50 per unit per month | Small third-party managers — the hero tier | Owner statements, owner view and portal, owner concerns, multi-owner allocations |
| Manager Pro / AI | USD 129 per month up to 100 units, then USD 1.25 per unit per month | Managers who want the AI triage | Governed AI triage, quote-comparison automation, priority migration |

Rules:

- Annual billing equals 2 months free. Monthly stays available; no lock-in fits the brand.
- Payments passed through at stated cost (for example ACH USD 1.50, card 2.9 percent paid by the tenant if they choose card). Stedana takes no hidden payout margin. Publish it on the pricing page.
- Free 30-day trial, no card required.
- Founding 10: 50 percent off year 1 in exchange for a testimonial and monthly feedback.
- No free tier. A free tier attracts the 1 to 4 unit users who will never pay for owner reporting and will consume support.

Anchor: DoorLoop is about USD 69 promo and USD 99 list for up to 10 units. Stedana is cheaper for landlords and comparable for managers, but only credible once owner statements ship. Without that, even USD 29 is a spreadsheet tax.

## 6. What to measure

- Pilot conversion: how many of the 10 pay after one rent cycle (kill criterion: zero)
- Time to first owner statement, per manager
- Owner-statement opens and owner questions per statement (the trust signal)
- Deposit disputes on pilot portfolios versus before
- Setup time from export to first statement (import quality signal)
- Churn reason, in the manager's own words, for anyone who leaves

## 7. Open decisions for David

1. Pilot cohort approach: approved by David 2026-12-09.
2. Approve the three-tier pricing above as the test structure, or adjust the Manager tier before the pilot?
3. Step 0 fixes: confirmed done by David 2026-12-09. Live smoke gate SMOKE-01 to SMOKE-05 still to run before any pilot manager is invited.
4. Decide whether the founding-10 outreach starts with associations and meetups, referral partners, or both — and give the fresh go-ahead for the first batch. Nothing has been sent yet.

## Sources

- December 8 to 9, 2026 interaction test results and retest, including the M-05/M-06 deposit finding, the carry-over restart defect and fix, and the unrun live smoke gate.
- October 25, 2026 competitor research (14 competitors, payments coverage, payout-hold and fee complaints).
- October 19, 2026 agent-triage design, version 25.
- November 23, 2026 plan notes: tenant portal and owner portal, both AI-driven.
- Brand decisions: Stedana name picked November 26, 2026; stedana.com registered December 2, 2026; landing page live at stedana.com.
