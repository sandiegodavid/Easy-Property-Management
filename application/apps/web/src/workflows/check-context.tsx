import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPartyFilter, MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useState } from "react";
import { Link, useLocation, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink } from "../shared/home-navigation";
import { formatDate } from "../shared/presentation";
import { readResult } from "./reads";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, label, type Choices } from "./fields";
import { comparePropertyNames, MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { MoneyPropertyPages, readMoneyPropertyContexts } from "./money-property-pages";

const prepaidCheckFieldLabels: Record<string, string> = {
  expectationId: "Rent period",
  payerPartyId: "Payer",
  receivedOn: "Received on",
  checkDatedOn: "Check date",
  maskedReference: "Check reference (masked)",
};

function prepaidCheckDateProblem(values: Record<string, unknown>) {
  const receivedOn = scalar(values.receivedOn);
  const checkDate = scalar(values.checkDatedOn);
  return receivedOn && checkDate && checkDate <= receivedOn
    ? "Check date must be after Received on."
    : undefined;
}

function prepaidCheckDatesRequiredProblem(values: Record<string, unknown>, today?: string) {
  if (!scalar(values.receivedOn)) return "Enter the date you received the check.";
  if (!scalar(values.checkDatedOn)) return "Enter the check date.";
  if (today && scalar(values.receivedOn) > today)
    return "The received date cannot be in the future.";
  return prepaidCheckDateProblem(values);
}

export function schedulePrepaidCheckProblem(
  values: Record<string, unknown>,
  choices: Choices,
  today?: string,
) {
  if (!choices.expectationId?.length) return "No rent periods are eligible.";
  if (!choices.expectationId.some((choice) => choice.id === values.expectationId))
    return "Select a rent period.";
  if (!choices.payerPartyId?.length) return "No eligible payers are available.";
  if (!choices.payerPartyId.some((choice) => choice.id === values.payerPartyId))
    return "Select a payer.";
  return prepaidCheckDatesRequiredProblem(values, today);
}

export function replacePrepaidCheckProblem(values: Record<string, unknown>, today?: string) {
  const dateProblem = prepaidCheckDatesRequiredProblem(values, today);
  if (dateProblem) return dateProblem;
  if (!scalar(values.reason).trim()) return "Enter the replacement reason.";
  if (values.confirmed !== true) return "Confirm this check replaces the original.";
}

export function voidPrepaidCheckProblem(values: Record<string, unknown>) {
  if (!scalar(values.reason).trim()) return "Enter a reason for voiding the check.";
  if (values.confirmed !== true) return "Confirm the check was never deposited.";
}

export function depositPrepaidCheckProblem(
  values: Record<string, unknown>,
  check: Record<string, unknown> | undefined,
  today?: string,
) {
  if (!scalar(values.occurredOn)) return "Enter the deposit date.";
  if (check?.canDeposit === false) return "Review the current check before recording a deposit.";
  if (today && scalar(values.occurredOn) > today)
    return "The deposit date cannot be in the future.";
  if (scalar(values.occurredOn) < scalar(check?.checkDatedOn))
    return "The deposit date cannot be before the check date.";
  if (values.confirmed !== true) return "Confirm you deposited the check.";
}

export function linkPrepaidReceiptProblem(
  values: Record<string, unknown>,
  receiptChoices: Choices[string],
  receiptDate: string,
) {
  if (!receiptChoices.some((choice) => choice.id === values.existingReceiptId))
    return "Select the receipt for this check.";
  if (!scalar(values.occurredOn)) return "Enter the deposit date.";
  if (values.occurredOn !== receiptDate)
    return "Use the receipt date to link it. Correct the receipt if its date is wrong.";
  if (values.confirmed !== true) return "Confirm the receipt is for this check.";
}

export function returnPrepaidCheckProblem(
  values: Record<string, unknown>,
  check: Record<string, unknown> | undefined,
  today?: string,
) {
  if (!scalar(values.returnedOn)) return "Enter the return date.";
  if (today && scalar(values.returnedOn) > today) return "The return date cannot be in the future.";
  if (scalar(values.returnedOn) < scalar(check?.depositedOn))
    return "The return date cannot be before the deposit date.";
  if (!scalar(values.reason).trim()) return "Enter a reason for the return.";
  if (values.confirmed !== true) return "Confirm the bank returned the check.";
}

export function prepaidCheckNextStep(check: Record<string, unknown>) {
  switch (check.nextDepositAction) {
    case "deposit":
      return "After depositing the check at your bank, choose Deposit prepaid check.";
    case "link_receipt":
      return "Choose Link existing receipt if the receipt is for this check.";
    case "upcoming":
      return `Wait until the date printed on the check to deposit it. Can deposit on ${formatDate(scalar(check.checkDatedOn))}.`;
    case "rent_paid":
      return "Rent is already paid, and there’s no receipt to link to this check. If the check was never deposited, choose Void prepaid check.";
    case "rent_partially_paid":
      return "Part of the rent has already been paid. Review the recorded payments before depositing this check.";
    case "receipt_mismatch":
      return scalar(
        record(check.receiptToReview).reason,
        "The recorded receipt differs from this check. Review the receipt before linking.",
      );
    case "payer_inactive":
      return "The payer is no longer an active lease participant. Review the lease before depositing this check.";
    case "rent_amount_changed":
      return "Rent credits or charges changed the amount due. Review the rent record before depositing this check.";
    case "rent_unavailable":
      return "This rent period is no longer eligible for a prepaid check. Review the rent record.";
    default:
      return undefined;
  }
}

export function ScheduledCheckQueue({
  checks,
  propertyNames,
  payerNames,
  loadingProperty = false,
  loadingPayer = false,
}: {
  checks: Record<string, unknown>[];
  propertyNames?: Record<string, string>;
  payerNames?: Map<string, string>;
  loadingProperty?: boolean;
  loadingPayer?: boolean;
}) {
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const pages = new URLSearchParams(params.get("checkPages") ?? "");
  const groups = [
    { title: "Ready to deposit", checks: [] as Record<string, unknown>[] },
    { title: "Needs review", checks: [] as Record<string, unknown>[] },
    { title: "Upcoming", checks: [] as Record<string, unknown>[] },
    { title: "Check history", checks: [] as Record<string, unknown>[] },
  ];
  for (const check of checks) {
    const group =
      check.status !== "scheduled"
        ? 3
        : check.nextDepositAction === "deposit"
          ? 0
          : check.nextDepositAction === "upcoming"
            ? 2
            : 1;
    groups[group].checks.push(check);
  }
  return groups
    .filter((group) => group.checks.length)
    .map(({ title, checks }) => {
      const byProperty = new Map<string, Record<string, unknown>[]>();
      for (const check of checks) {
        const id = scalar(check.propertyId);
        byProperty.set(id, [...(byProperty.get(id) ?? []), check]);
      }
      return (
        <section className="money-property-group" key={title} aria-label={title}>
          <header className="money-property-group-heading">
            <h3>{title}</h3>
          </header>
          {[...byProperty]
            .sort(([left], [right]) =>
              comparePropertyNames(propertyNames?.[left], propertyNames?.[right]),
            )
            .map(([propertyId, records]) => (
              <section
                key={propertyId}
                aria-label={propertyNames?.[propertyId] ?? "Property records"}
              >
                <h4>
                  <SourceWorkflowLink to={`/properties/${propertyId}/overview`}>
                    {propertyNames?.[propertyId] ??
                      (loadingProperty ? "Loading property…" : "Property name unavailable")}
                  </SourceWorkflowLink>
                </h4>
                <MoneyPropertyPages
                  items={records}
                  name={`${title} · ${propertyNames?.[propertyId] ?? "Property records"}`}
                  page={Math.max(0, parseInt(pages.get(`${title}:${propertyId}`) ?? "", 10) || 0)}
                  onPage={(page) => {
                    const next = new URLSearchParams(params);
                    const key = `${title}:${propertyId}`;
                    if (page) pages.set(key, String(page));
                    else pages.delete(key);
                    if (pages.size) next.set("checkPages", pages.toString());
                    else next.delete("checkPages");
                    setParams(next, {
                      replace: true,
                      preventScrollReset: true,
                      state: location.state as unknown,
                    });
                  }}
                >
                  {(visible) => (
                    <div className="money-record-list">
                      {visible.map((check) => {
                        const id = scalar(check.id);
                        const date = scalar(check.checkDatedOn);
                        const period = record(check.expectation);
                        const status = scalar(check.status);
                        const nextStep = prepaidCheckNextStep(check);
                        return (
                          <article className="money-record-card" key={id}>
                            <header className="money-record-header">
                              <h4>
                                <SourceWorkflowLink
                                  to={`/money?record=check&id=${id}`}
                                  id={`scheduled-check-${id}`}
                                  data-restore-record-focus
                                >
                                  <time dateTime={date}>{formatDate(date)}</time>
                                </SourceWorkflowLink>
                              </h4>
                              <span className="money-record-status" data-status={status}>
                                {label(status)}
                              </span>
                            </header>
                            <MoneyFacts
                              value={{
                                rentPeriod: rentPeriodLabel({
                                  periodStartsOn: scalar(period.periodStartsOn),
                                  periodEndsOn: scalar(period.periodEndsOn),
                                }),
                                payer:
                                  payerNames?.get(scalar(check.payerPartyId)) ??
                                  (loadingPayer ? "Loading payer…" : "Payer name unavailable"),
                                amountMinor: check.amountMinor,
                                rental: check.rentalName,
                              }}
                              fields={["rental", "rentPeriod", "payer", "amountMinor"]}
                            />
                            {nextStep && <p className="record-detail-note">{nextStep}</p>}
                          </article>
                        );
                      })}
                    </div>
                  )}
                </MoneyPropertyPages>
              </section>
            ))}
        </section>
      );
    });
}

export function PrepaidCheckFields({
  schema,
  values,
  onChange,
  locked,
  choices,
  schedule,
  replacement,
  additionalPeriods,
  priorCheckId,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  locked: boolean;
  choices: Choices;
  schedule?: { propertyId: string; periods: components["schemas"]["ExpectationResponse"][] };
  replacement?: { payer: string; rentPeriod: string };
  additionalPeriods?: { busy: boolean; error: boolean; load: () => void };
  priorCheckId?: string;
}) {
  const { scope } = useWorkspace();
  const propertyId = schedule?.propertyId;
  const property = useQuery({
    queryKey: scope.key("money-property-contexts", propertyId ? [propertyId] : [], []),
    enabled: !!propertyId,
    queryFn: ({ signal }) => readMoneyPropertyContexts([propertyId!], [], signal),
  });
  const period = schedule?.periods.find((item) => item.id === values.expectationId);
  const dateProblem = prepaidCheckDateProblem(values);
  function fields(keys: string[]) {
    return (
      <Fields
        schema={{
          ...schema,
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={locked}
        showChangeControls={false}
        fieldLabels={
          replacement
            ? { ...prepaidCheckFieldLabels, reason: "Replacement reason" }
            : prepaidCheckFieldLabels
        }
      />
    );
  }
  const extraKeys = Object.keys(schema.properties ?? {}).filter(
    (key) =>
      ![
        "expectationId",
        "payerPartyId",
        "receivedOn",
        "checkDatedOn",
        "maskedReference",
        "confirmed",
      ].includes(key),
  );
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Prepaid check details">
        <p className="field-hint">
          Tracks custody of a post-dated check. Rent income is recorded when you deposit it.
        </p>
        {replacement ? (
          <MoneyFacts value={replacement} fields={["payer", "rentPeriod"]} />
        ) : (
          <div className="tidy-form-grid">{fields(["expectationId", "payerPartyId"])}</div>
        )}
        {schedule && !choices.expectationId?.length && (
          <p>
            {additionalPeriods
              ? "No eligible rent periods have loaded yet."
              : "No rent periods are eligible for a new prepaid check."}
          </p>
        )}
        {priorCheckId && (
          <p>
            This rent period already has check history.{" "}
            <SourceWorkflowLink to={`/money?record=check&id=${priorCheckId}`}>
              Review the previous check
            </SourceWorkflowLink>{" "}
            for available actions.
          </p>
        )}
        {additionalPeriods && (
          <button
            type="button"
            disabled={locked || additionalPeriods.busy}
            onClick={additionalPeriods.load}
          >
            {additionalPeriods.error
              ? "Retry loading more rent periods"
              : additionalPeriods.busy
                ? "Loading rent periods…"
                : "Load more rent periods"}
          </button>
        )}
        <div className="tidy-form-grid">{fields(["receivedOn", "checkDatedOn"])}</div>
        {dateProblem && <p role="alert">{dateProblem}</p>}
        {fields(["maskedReference"])}
        <p className="field-hint">
          Optional masked reference such as Check •••• 9182. Do not enter full check, account, or
          routing numbers.
        </p>
      </section>
      {extraKeys.length > 0 && (
        <section className="tidy-form-section" aria-label="Additional details">
          {fields(extraKeys)}
        </section>
      )}
      {schedule && (
        <section className="tidy-form-section" aria-label="Check summary">
          <h3>Check summary</h3>
          <MoneyFacts
            value={{
              property:
                property.data?.propertyNames[schedule.propertyId] ??
                (property.isPending ? "Loading property…" : "Property name unavailable"),
              rentPeriod: period ? rentPeriodLabel(period) : "Choose a rent period",
              checkAmountMinor: period?.expectedAmountMinor,
            }}
            fields={["property", "rentPeriod", "checkAmountMinor"]}
            labels={{ checkAmountMinor: "Full check amount" }}
          />
        </section>
      )}
    </div>
  );
}

function CheckNextStep({ check }: { check: Record<string, unknown> }) {
  const nextStep = prepaidCheckNextStep(check);
  return nextStep ? <p className="record-detail-note">{nextStep}</p> : null;
}

export function CheckContext({
  check,
  lease,
  showDepositEligibility = true,
  showNextStep = false,
}: {
  check?: Record<string, unknown>;
  lease?: Record<string, unknown>;
  showDepositEligibility?: boolean;
  showNextStep?: boolean;
}) {
  const { scope } = useWorkspace();
  const propertyId = scalar(check?.propertyId ?? lease?.propertyId, "");
  const property = useQuery({
    queryKey: scope.key("check-property-context", propertyId),
    enabled: showDepositEligibility && !!propertyId,
    refetchInterval: showDepositEligibility ? 60_000 : false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  return (
    <section aria-label="Prepaid check review">
      {showDepositEligibility && property.data && (
        <MoneyFacts value={property.data} fields={["timeZone", "effectiveLocalDate"]} />
      )}
      {showDepositEligibility && property.error && (
        <p role="alert">
          The property’s local date is unavailable.{" "}
          <button type="button" onClick={() => void property.refetch()}>
            Retry property date
          </button>
        </p>
      )}
      {check && (
        <>
          <MoneyFacts
            value={check}
            fields={[
              "status",
              ...(showDepositEligibility && !showNextStep ? ["depositEligibility"] : []),
              "amountMinor",
              "checkDatedOn",
              ...(!showNextStep ? ["maskedReference"] : []),
              "reminderStatus",
              "depositedOn",
              "returnedOn",
              "returnedReason",
              "replacementReason",
            ]}
          />
          <MoneyFacts
            value={record(check.expectation)}
            fields={["periodStartsOn", "periodEndsOn", "dueOn", "amountMinor"]}
          />
          {showNextStep && <CheckNextStep check={check} />}
          {showNextStep && typeof record(check.receiptToReview).id === "string" && (
            <p>
              <SourceWorkflowLink
                to={`/money?record=receipt&id=${scalar(record(check.receiptToReview).id)}`}
              >
                Review recorded receipt
              </SourceWorkflowLink>
            </p>
          )}
          {!showNextStep &&
            showDepositEligibility &&
            check.depositEligibility === "not_yet_eligible" && (
              <p>Wait until the date printed on the check to deposit it.</p>
            )}
          <nav className="lease-detail-actions" aria-label="Related records">
            {showNextStep && !!check.expectationId && (
              <SourceWorkflowLink
                to={`/money?record=expectation&id=${scalar(check.expectationId)}`}
              >
                View rent due
              </SourceWorkflowLink>
            )}
            {!!check.leaseId && <Link to={`/leases/${scalar(check.leaseId)}`}>View lease</Link>}
            {!!propertyId && property.data && (
              <Link to={`/properties/${propertyId}/overview`}>{property.data.displayName}</Link>
            )}
            {!!check.reminderTaskId && (
              <Link to={`/tasks/${scalar(check.reminderTaskId)}`}>Deposit reminder Task</Link>
            )}
            {!!check.receiptId && (
              <Link to={`/money?record=receipt&id=${scalar(check.receiptId)}`}>
                Correlated rent receipt
              </Link>
            )}
          </nav>
        </>
      )}
    </section>
  );
}

function CheckRentPeriodFilter({
  enabled,
  onSelect,
}: {
  enabled: boolean;
  onSelect: (value: string) => void;
}) {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const leaseId = params.get("leaseId") ?? undefined;
  const propertyId = params.get("propertyId") ?? undefined;
  const spaceId = params.get("spaceId") ?? undefined;
  const selected = params.get("expectationId") ?? "";
  const checks = useInfiniteQuery({
    queryKey: scope.key("check-filter-rent-periods", leaseId, propertyId, spaceId),
    enabled,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/prepaid-checks", {
          signal,
          params: { query: { leaseId, propertyId, spaceId, cursor: pageParam, pageSize: 50 } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const periods = new Map<
    string,
    { propertyId: string; periodStartsOn: string; periodEndsOn: string }
  >();
  for (const page of checks.data?.pages ?? []) {
    for (const check of page.items)
      periods.set(check.expectationId, {
        ...check.expectation,
        propertyId: check.propertyId,
      });
  }
  const selectedPeriod = useQuery({
    queryKey: scope.key("check-filter-selected-rent-period", selected),
    enabled: enabled && Boolean(selected) && !periods.has(selected),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/rent-expectations/{expectation_id}", {
          signal,
          params: { path: { expectation_id: selected } },
        }),
      ),
  });
  const saved = selectedPeriod.data;
  if (
    saved &&
    (!spaceId || saved.spaceId === spaceId) &&
    (!leaseId || saved.leaseId === leaseId) &&
    (!propertyId || saved.propertyId === propertyId) &&
    !periods.has(selected)
  ) {
    periods.set(selected, saved);
  }
  const propertyIds = [...new Set([...periods.values()].map((period) => period.propertyId))].sort();
  const showPropertyName = !propertyId && !spaceId && !leaseId;
  const contexts = useQuery({
    queryKey: scope.key("money-property-contexts", propertyIds, []),
    enabled: enabled && showPropertyName && propertyIds.length > 0,
    queryFn: ({ signal }) => readMoneyPropertyContexts(propertyIds, [], signal),
  });
  const options = [...periods]
    .sort(([, left], [, right]) => right.periodStartsOn.localeCompare(left.periodStartsOn))
    .map(([id, period]) => {
      const name = showPropertyName ? contexts.data?.propertyNames[period.propertyId] : undefined;
      const label = rentPeriodLabel(period);
      return { id, label: name ? `${label} · ${name}` : label };
    });
  if (selected && !periods.has(selected))
    options.unshift({ id: selected, label: "Selected rent period" });
  return (
    <div>
      <label>
        Rent period
        <select
          name="expectationId"
          value={selected}
          onChange={(event) => onSelect(event.target.value)}
          aria-busy={checks.isFetching}
        >
          <option value="">Any rent period</option>
          {options.map(({ id, label }) => (
            <option key={id} value={id}>
              {label}
            </option>
          ))}
        </select>
      </label>
      {checks.hasNextPage && (
        <button
          type="button"
          disabled={checks.isFetching}
          onClick={() => void checks.fetchNextPage()}
        >
          Load more rent periods
        </button>
      )}
      {checks.isError && !checks.data && (
        <button type="button" onClick={() => void checks.refetch()}>
          Retry loading rent periods
        </button>
      )}
    </div>
  );
}

const advancedCheckFilters = ["spaceId", "payerPartyId", "expectationId"];

export function CheckFilters() {
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const [moreOpened, setMoreOpened] = useState(() =>
    advancedCheckFilters.some((key) => params.has(key)),
  );
  const propertyId = params.get("propertyId") ?? "";
  const leaseId = params.get("leaseId") ?? "";
  const filterKeys = ["status", "eligibility", ...advancedCheckFilters];
  if (!leaseId) filterKeys.unshift("propertyId");

  function apply(next: URLSearchParams) {
    next.delete("cursor");
    next.delete("checkPages");
    setParams(next, {
      replace: true,
      preventScrollReset: true,
      flushSync: true,
      state: location.state as unknown,
    });
  }

  function update(key: string, value: string) {
    const next = new URLSearchParams(params);
    if (key === "propertyId") next.delete("spaceId");
    if (key === "propertyId" || key === "spaceId") next.delete("expectationId");
    if (value) next.set(key, value);
    else next.delete(key);
    apply(next);
  }

  const hasActiveFilters = filterKeys.some((key) => params.has(key));
  const clearFilters = () => {
    const next = new URLSearchParams(params);
    for (const key of filterKeys) next.delete(key);
    apply(next);
  };
  const eligibilityLabels: Record<string, string> = {
    eligible: "Printed date reached",
    not_yet_eligible: "Printed date in the future",
    not_applicable: "Not applicable",
  };
  const chips: { key: string; label: string }[] = [];
  if (!leaseId && propertyId) chips.push({ key: "propertyId", label: "Property filter" });
  const eligibilityParam = params.get("eligibility");
  if (eligibilityParam)
    chips.push({
      key: "eligibility",
      label: eligibilityLabels[eligibilityParam] ?? label(eligibilityParam),
    });
  if (params.get("spaceId")) chips.push({ key: "spaceId", label: "Unit filter" });
  if (params.get("payerPartyId")) chips.push({ key: "payerPartyId", label: "Payer filter" });
  if (params.get("expectationId"))
    chips.push({ key: "expectationId", label: "Rent period filter" });

  return (
    <div className="money-directory-filters" role="group" aria-label="Prepaid check filters">
      <FilterBarSheet
        title="Prepaid check filters"
        activeCount={chips.length}
        onClear={clearFilters}
        showClear={hasActiveFilters}
        primarySlot={
          <label>
            Check lifecycle
            <select
              name="status"
              value={params.get("status") ?? ""}
              onChange={(event) => update("status", event.target.value)}
            >
              <option value="">Any</option>
              {["scheduled", "deposited", "returned", "voided", "replaced"].map((value) => (
                <option key={value} value={value}>
                  {label(value)}
                </option>
              ))}
            </select>
          </label>
        }
        activeChips={
          chips.length > 0 ? (
            <>
              {chips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => update(chip.key, "")}
                />
              ))}
            </>
          ) : undefined
        }
      >
        {!leaseId && (
          <MoneyPropertySelect
            searchable
            value={propertyId}
            onSelect={(id) => update("propertyId", id)}
          />
        )}
        <label>
          Deposit eligibility
          <select
            name="eligibility"
            value={params.get("eligibility") ?? ""}
            onChange={(event) => update("eligibility", event.target.value)}
          >
            <option value="">Any check date</option>
            <option value="eligible">Printed date reached</option>
            <option value="not_yet_eligible">Printed date in the future</option>
            <option value="not_applicable">Not applicable</option>
          </select>
        </label>
        <MoneyMoreFilters fields={advancedCheckFilters} onOpen={() => setMoreOpened(true)}>
          <MoneySpaceFilter enabled={moreOpened} onSelect={(id) => update("spaceId", id)} />
          <MoneyPartyFilter
            name="payerPartyId"
            enabled={moreOpened}
            onSelect={(id) => update("payerPartyId", id)}
          />
          <CheckRentPeriodFilter
            enabled={moreOpened}
            onSelect={(id) => update("expectationId", id)}
          />
        </MoneyMoreFilters>
      </FilterBarSheet>
      {hasActiveFilters && (
        <button
          type="button"
          className="secondary-button ui-filter-inline-clear"
          onClick={clearFilters}
        >
          Clear filters
        </button>
      )}
    </div>
  );
}
