import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPartyFilter, MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { useState } from "react";
import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { Link, useSearchParams } from "react-router-dom";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, type Choices } from "./fields";
import { MoneyFacts, rentPeriodLabel } from "./money-presentation";
import { readMoneyPropertyContexts } from "./money-property-pages";

const prepaidCheckFieldLabels: Record<string, string> = {
  expectationId: "Rent period",
  payerPartyId: "Payer",
  receivedOn: "Received on",
  checkDatedOn: "Check date",
  maskedReference: "Check reference (masked)",
};

export function PrepaidCheckFields({
  schema,
  values,
  onChange,
  locked,
  choices,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  locked: boolean;
  choices: Choices;
}) {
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
        fieldLabels={prepaidCheckFieldLabels}
      />
    );
  }
  const extraKeys = Object.keys(schema.properties ?? {}).filter(
    (key) =>
      !["expectationId", "payerPartyId", "receivedOn", "checkDatedOn", "maskedReference"].includes(
        key,
      ),
  );
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Prepaid check details">
        <p className="field-hint">
          Tracks custody of a post-dated check. Rent income is recorded when you deposit it.
        </p>
        <div className="tidy-form-grid">{fields(["expectationId", "payerPartyId"])}</div>
        <div className="tidy-form-grid">{fields(["receivedOn", "checkDatedOn"])}</div>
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
    </div>
  );
}

export function CheckContext({
  check,
  lease,
  showDepositEligibility = true,
}: {
  check?: Record<string, unknown>;
  lease?: Record<string, unknown>;
  showDepositEligibility?: boolean;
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
              ...(showDepositEligibility ? ["depositEligibility"] : []),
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
          {showDepositEligibility && check.depositEligibility === "not_yet_eligible" && (
            <p>Wait until the date printed on the check to deposit it.</p>
          )}
          {check.reminderTaskId && (
            <Link to={`/tasks/${scalar(check.reminderTaskId)}`}>Deposit reminder Task</Link>
          )}
          {check.receiptId && (
            <Link to={`/money?record=receipt&id=${scalar(check.receiptId)}`}>
              Correlated rent receipt
            </Link>
          )}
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
  return (
    <DynamicFilterForm
      key={`check-filters:${propertyId}`}
      className="money-directory-filters"
      aria-label="Prepaid check filters"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget),
          next = new URLSearchParams(params);
        const nextProperty = data.get("propertyId");
        const nextPropertyId = typeof nextProperty === "string" ? nextProperty : "";
        if (nextPropertyId !== propertyId) {
          next.delete("leaseId");
          next.delete("spaceId");
          next.delete("expectationId");
        }
        for (const key of [
          "propertyId",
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
      <MoneyPropertySelect value={propertyId} />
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
