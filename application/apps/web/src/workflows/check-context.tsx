import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPartyFilter, MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { useState } from "react";
import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { Link, useSearchParams } from "react-router-dom";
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

function prepaidCheckDatesRequiredProblem(values: Record<string, unknown>) {
  if (!scalar(values.receivedOn)) return "Enter the date you received the check.";
  if (!scalar(values.checkDatedOn)) return "Enter the check date.";
  return prepaidCheckDateProblem(values);
}

export function schedulePrepaidCheckProblem(values: Record<string, unknown>, choices: Choices) {
  if (!choices.expectationId?.length) return "No rent periods are eligible.";
  if (!choices.expectationId.some((choice) => choice.id === values.expectationId))
    return "Select a rent period.";
  if (!choices.payerPartyId?.length) return "No eligible payers are available.";
  if (!choices.payerPartyId.some((choice) => choice.id === values.payerPartyId))
    return "Select a payer.";
  return prepaidCheckDatesRequiredProblem(values);
}

export function replacePrepaidCheckProblem(values: Record<string, unknown>) {
  const dateProblem = prepaidCheckDatesRequiredProblem(values);
  if (dateProblem) return dateProblem;
  if (!scalar(values.reason).trim()) return "Enter the replacement reason.";
  if (values.confirmed !== true) return "Confirm this check replaces the original.";
}

export function voidPrepaidCheckProblem(values: Record<string, unknown>) {
  if (!scalar(values.reason).trim()) return "Enter a reason for voiding the check.";
  if (values.confirmed !== true) return "Confirm the check was never deposited.";
}

export function depositPrepaidCheckProblem(values: Record<string, unknown>) {
  if (!scalar(values.occurredOn)) return "Enter the deposit date.";
  if (values.confirmed !== true) return "Confirm you deposited the check.";
}

export function linkPrepaidReceiptProblem(
  values: Record<string, unknown>,
  receiptChoices: Choices[string],
) {
  if (!receiptChoices.some((choice) => choice.id === values.existingReceiptId))
    return "Select the receipt for this check.";
  if (!scalar(values.occurredOn)) return "Enter the deposit date.";
  if (values.confirmed !== true) return "Confirm the receipt is for this check.";
}

export function returnPrepaidCheckProblem(values: Record<string, unknown>) {
  if (!scalar(values.returnedOn)) return "Enter the return date.";
  if (!scalar(values.reason).trim()) return "Enter a reason for the return.";
  if (values.confirmed !== true) return "Confirm the bank returned the check.";
}

function prepaidCheckNextStep(check: Record<string, unknown>) {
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
    case "payer_inactive":
      return "The payer is no longer an active lease participant. Review the lease before depositing this check.";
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
}: {
  checks: Record<string, unknown>[];
  propertyNames?: Record<string, string>;
  payerNames?: Map<string, string>;
}) {
  const groups = [
    { title: "Ready to deposit", checks: [] as Record<string, unknown>[] },
    { title: "Upcoming", checks: [] as Record<string, unknown>[] },
    { title: "Needs review", checks: [] as Record<string, unknown>[] },
    { title: "Check history", checks: [] as Record<string, unknown>[] },
  ];
  for (const check of checks) {
    const group =
      check.status !== "scheduled"
        ? 3
        : check.nextDepositAction === "deposit"
          ? 0
          : check.nextDepositAction === "upcoming"
            ? 1
            : 2;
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
                    {propertyNames?.[propertyId] ?? "Property name unavailable"}
                  </SourceWorkflowLink>
                </h4>
                <MoneyPropertyPages
                  items={records}
                  name={propertyNames?.[propertyId] ?? "Property records"}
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
                                <SourceWorkflowLink to={`/money?record=check&id=${id}`}>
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
                                  "Payer name unavailable",
                                amountMinor: check.amountMinor,
                              }}
                              fields={["rentPeriod", "payer", "amountMinor"]}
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
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  locked: boolean;
  choices: Choices;
  schedule?: { propertyId: string; periods: components["schemas"]["ExpectationResponse"][] };
  replacement?: { payer: string; rentPeriod: string };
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
          <p>No rent periods are eligible for a new prepaid check.</p>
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
        <p role="alert">The property’s local date is unavailable.</p>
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

function CheckRentPeriodFilter({ enabled }: { enabled: boolean }) {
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
        <select name="expectationId" defaultValue={selected} aria-busy={checks.isFetching}>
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

export function CheckFilters() {
  const [params, setParams] = useSearchParams();
  const [moreOpened, setMoreOpened] = useState(false);
  const propertyId = params.get("propertyId") ?? "";
  const leaseId = params.get("leaseId") ?? "";
  return (
    <DynamicFilterForm
      key={`check-filters:${propertyId}:${leaseId}`}
      className="money-directory-filters"
      aria-label="Prepaid check filters"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget),
          next = new URLSearchParams(params);
        if (!leaseId) {
          const nextProperty = data.get("propertyId");
          const nextPropertyId = typeof nextProperty === "string" ? nextProperty : "";
          if (nextPropertyId !== propertyId) {
            next.delete("leaseId");
            next.delete("spaceId");
            next.delete("expectationId");
          }
        }
        for (const key of [
          ...(!leaseId ? ["propertyId"] : []),
          "status",
          "eligibility",
          "spaceId",
          "payerPartyId",
          "expectationId",
        ]) {
          const entry = data.get(key);
          const value = typeof entry === "string" ? entry : "";
          if (value) next.set(key, value);
          else next.delete(key);
        }
        const nextSpace = next.get("spaceId");
        if (nextSpace && nextSpace !== params.get("spaceId")) next.delete("expectationId");
        next.delete("cursor");
        setParams(next, { replace: true, preventScrollReset: true });
      }}
    >
      {!leaseId && <MoneyPropertySelect value={propertyId} />}
      <label>
        Check lifecycle
        <select name="status" defaultValue={params.get("status") ?? ""}>
          <option value="">Any</option>
          {["scheduled", "deposited", "returned", "voided", "replaced"].map((value) => (
            <option key={value}>{value}</option>
          ))}
        </select>
      </label>
      <label>
        Deposit eligibility
        <select name="eligibility" defaultValue={params.get("eligibility") ?? ""}>
          <option value="">Any</option>
          {["eligible", "not_yet_eligible", "not_applicable"].map((value) => (
            <option key={value} value={value}>
              {value.replaceAll("_", " ")}
            </option>
          ))}
        </select>
      </label>
      <MoneyMoreFilters
        fields={["spaceId", "payerPartyId", "expectationId"]}
        onOpen={() => setMoreOpened(true)}
      >
        <MoneySpaceFilter enabled={moreOpened} />
        <MoneyPartyFilter name="payerPartyId" enabled={moreOpened} />
        <CheckRentPeriodFilter key={params.get("spaceId")} enabled={moreOpened} />
      </MoneyMoreFilters>
    </DynamicFilterForm>
  );
}
