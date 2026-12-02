# Money Reports layout verification

December 3, 2026. Chromium on the running synthetic demo at
[Money → Reports](http://127.0.0.1:8001/money?tab=reporting).

## Findings and corrections

1. **Filters were spread across three blocks.** Open Money → Reports at 1440
   pixels. Report and Period had disconnected rows above the Property and date
   form. The expected layout is one panel with Report, Period, and Property
   grouped together. The corrected view puts the date range and property status
   under More filters. Selecting Custom opens the range and focuses the start
   date.
2. **Totals obscured the relationships between amounts.** Open Income &
   expenses. The previous layout used seven similarly weighted tiles in three
   rows. The corrected view groups receipts with their breakdown, expenses with
   their breakdown, and the remainder in a third card.
3. **The property table needed horizontal scrolling on desktop.** At 1440
   pixels the table was 1,422 pixels wide in a 1,206-pixel container. The corrected
   table shows the three key figures and uses property links for the detailed
   breakdown. On small screens, overflow stays inside the table region.

## Test matrix

| Check | Observed result | Status |
| --- | --- | --- |
| Default Reports at 1440, 900, 390, and 320 px | Three summary cards, visible filters, compact property table, and no page-wide horizontal scrolling | Pass |
| Custom date range | More filters opened and focus moved to the start date. Returning to a preset refreshed the summary. | Pass |
| Net expenses and return at 390 px | Source list loaded. Back to Income & expenses restored the property table. | Pass |
| Security deposit obligations at 390 px | Current deposit account list loaded. | Pass |
| Dark theme at 390 px | All six report options opened with the matching heading and no page-wide overflow. | Pass |
| Focused packaged-app regression tests | Eight passed, covering scope and date validation, retries, all Home metric drill-downs, and current balances. | Pass |

The live checks saw HTTP 200 from `/money`, `/api/money/properties`,
`/api/money/sources`, and `/api/money/deposit-accounts`. No browser console
errors or uncaught exceptions appeared in the main live pass. The demo data
was read only. The browser and temporary theme closed after verification.
