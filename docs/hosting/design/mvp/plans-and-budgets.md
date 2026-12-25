# Plans, budgets and demand gates

[Hosted MVP design index](../HOSTED_MVP_DESIGN.md) · [Schema catalog](../../../database/overview.md)

Part of the accepted HOSTED-001 design. Requirements here do not establish implementation, deployment or qualification; Pilot 0 exceptions are in the [delivery plan](delivery-plan.md).

In this guide: [Plans and financial envelope](#plans-and-financial-envelope) · [Provisional product catalog](#provisional-product-catalog) · [Operating budgets and demand validation](#operating-budgets-and-demand-validation)

## Plans and financial envelope

<a id="2-plans-and-financial-envelope"></a>

### Provisional product catalog

Use the [workspace subscriptions](workspace-subscriptions.md) catalog for active-unit caps, provisional prices, trial terms and equal recovery targets. Physical qualification follows the [storage profile](subscriptions-storage-and-runtime.md#per-tier-physical-storage-sizing-acceptance). Count operators for infrastructure admission and active Spaces for subscription capacity.

### Operating budgets and demand validation

- Launch target: **$250/month before credits**, replacing the earlier $20 target.
- Growth target: **$300/month before credits at 100 operators**, subject to measured
  workload, plan mix and retained recovery data. These are different operating
  stages; do not interpolate a guaranteed cost per operator.
- Include compute, persistent storage, backups, authentication, transactional email,
  networking and monitoring. Track billing/payment-provider fees separately and
  disclose them in the unit-economics model; tenant payment fees are out of scope.
- Confirmed GCP credits expire **January 22, 2027** (recorded in [PILOT_0_COST_AND_OPS_WORKSHEET.md](../../qualification/reports/PILOT_0_COST_AND_OPS_WORKSHEET.md)). Credits fund validation and experiments; they do not reduce the recorded steady-state before-credit cost.
- Admin authorizes a spending envelope. Automation may place/provision capacity
  within it, using qualified profiles. Exceeding it requires explicit approval.
  Budget alerts are not enforcement. Account for delayed metering and outstanding
  allocations; never promise an exact final cloud invoice ceiling from an alert.
- If capacity does not fit, preserve safety/UX, stop new admissions or unfulfillable
  upgrades, and present measured alternatives. Do not silently exceed the envelope
  or reduce protection to claim the requested operator count fits.

Validate interest before credits expire. Agreed pilot gate: at least five genuine invited
operators, at least three doing recurring work weekly for four consecutive weeks,
at least one informed paid subscriber after paid plans launch, and no unresolved
critical data-loss or cross-operator isolation defect. Pilot 0 measures activation,
repeat use and support/cost evidence without requiring or accepting payment. Track activation, repeat use, paid conversion,
support effort and gross cost per active operator. Seeded/demo logins do not count.
Pivot or redesign if results justify it; avoid building a large platform ahead of demand.

