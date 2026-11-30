import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPartyFilter, MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { scalar, workflows } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { Link, useSearchParams } from "react-router-dom";
import { CommandLoader } from "./command";
import { readResult } from "./reads";
import { ParentBackLink } from "../shared/home-navigation";
import { moneyRecordUrl } from "./money-records";
import { formatDate, formatUsd } from "../shared/presentation";

export function ExpenseContext({
  values,
  locked,
  onChange,
  candidates,
}: {
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
  candidates: components["schemas"]["ExpenseDuplicateCandidate"][];
}) {
  const { scope } = useWorkspace();
  const [cursor, setCursor] = useState<string>();
  const [providerSearch, setProviderSearch] = useState("");
  const [search, setSearch] = useState<string>();
  const [providerCursor, setProviderCursor] = useState<string>();
  const historical =
    values.historicalEntryConfirmed === true && !!scalar(values.historicalEntryReason, "").trim();
  const propertyId = scalar(values.propertyId, "");
  const properties = useQuery({
    queryKey: scope.key("expense-property-choices", historical, cursor),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties", {
          signal,
          params: { query: { status: historical ? undefined : "active", pageSize: 100, cursor } },
        }),
      ),
  });
  const property = useQuery({
    queryKey: scope.key("expense-selected-property", propertyId),
    enabled: /^[0-9a-f-]{36}$/.test(propertyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: propertyId } },
        }),
      ),
  });
  const preloadedProviders = useQuery({
    queryKey: scope.key("expense-provider-preload", historical),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              archiveState: historical ? "all" : "active",
              limit: 100,
            },
          },
        }),
      ),
  });
  const useProviderSearch =
    Boolean(preloadedProviders.error) || Boolean(preloadedProviders.data?.nextCursor);
  const providers = useQuery({
    queryKey: scope.key("expense-provider-search", search, historical, providerCursor),
    enabled: useProviderSearch && search !== undefined,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              search,
              archiveState: historical ? "all" : "active",
              limit: 25,
              cursor: providerCursor,
            },
          },
        }),
      ),
  });
  return (
    <section aria-label="Expense context">
      <h3>Property and payee</h3>
      {candidates.length > 0 && (
        <section aria-label="Possible duplicate expenses">
          <h3>Review possible duplicate expenses</h3>
          {candidates.map((item) => (
            <p key={item.id}>
              {formatDate(item.paidOn)} · {formatUsd(item.amount)} · {item.payeeName} ·{" "}
              {item.description}{" "}
              <Link to={moneyRecordUrl("expense", item.id)}>Open existing expense</Link>
            </p>
          ))}
          <Link to="/money">Go back</Link>{" "}
          <button
            type="button"
            disabled={locked}
            onClick={() => onChange({ ...values, duplicateConfirmed: true })}
          >
            Record separately
          </button>
          {values.duplicateConfirmed === true && <p>Separate payment confirmed.</p>}
        </section>
      )}
      <label>
        Property
        <select
          disabled={locked}
          value={properties.data?.items.some((item) => item.id === propertyId) ? propertyId : ""}
          onChange={(event) =>
            onChange({ ...values, propertyId: event.target.value, spaceId: undefined })
          }
        >
          <option value="">Choose a property</option>
          {properties.data?.items.map((item) => (
            <option key={item.id} value={item.id}>
              {item.displayName}
              {item.status === "archived" ? " · Archived" : ""}
            </option>
          ))}
        </select>
      </label>
      {properties.error && (
        <p role="alert">Property choices unavailable: {properties.error.message}</p>
      )}
      {properties.data?.nextCursor && (
        <button
          type="button"
          disabled={locked}
          onClick={() => setCursor(properties.data?.nextCursor ?? undefined)}
        >
          Next property choices
        </button>
      )}
      {cursor && (
        <button type="button" disabled={locked} onClick={() => setCursor(undefined)}>
          First property choices
        </button>
      )}
      {property.error && <p role="alert">Property context unavailable: {property.error.message}</p>}
      {property.data && (
        <>
          {property.data.spaces.filter((space) => historical || !space.archivedAt).length > 1 && (
            <label>
              Space (optional)
              <select
                disabled={locked}
                value={scalar(values.spaceId, "")}
                onChange={(event) =>
                  onChange({ ...values, spaceId: event.target.value || undefined })
                }
              >
                <option value="">Whole property</option>
                {property.data.spaces
                  .filter((space) => historical || !space.archivedAt)
                  .map((space) => (
                    <option key={space.id} value={space.id}>
                      {space.displayName}
                      {space.archivedAt ? " · Archived" : ""}
                    </option>
                  ))}
              </select>
            </label>
          )}
          {(property.data.archivedAt ||
            property.data.spaces.some(
              (space) => space.id === values.spaceId && space.archivedAt,
            )) && (
            <p role="alert">
              Archived historical selection: confirm the historical entry and record its reason
              before saving.
            </p>
          )}
        </>
      )}
      <fieldset disabled={locked}>
        <legend>Payee (optional saved provider)</legend>
        {!useProviderSearch ? (
          <>
            <label>
              Saved provider
              <select
                value={scalar(values.providerPartyId, "")}
                onChange={(event) => {
                  const chosen = event.target.value;
                  if (chosen) {
                    onChange({ ...values, providerPartyId: chosen, payeeName: undefined });
                  } else {
                    onChange({ ...values, providerPartyId: undefined });
                  }
                }}
              >
                <option value="">None (enter a merchant name below)</option>
                {preloadedProviders.data?.items.map((item) => (
                  <option key={item.party.id} value={item.party.id}>
                    {item.party.displayName}
                    {item.profile.selectionStatus === "preferred"
                      ? " · Preferred"
                      : item.profile.selectionStatus === "avoid"
                        ? " · Avoid"
                        : ""}
                    {item.profile.archivedAt ? " · Archived" : ""}
                  </option>
                ))}
              </select>
            </label>
            <p className="field-hint">
              Need to add a new provider?{" "}
              <Link to="/providers?workflow=provider.create">+ New provider</Link>
            </p>
          </>
        ) : (
          <>
            <label>
              Provider search
              <input
                maxLength={240}
                value={providerSearch}
                onChange={(event) => setProviderSearch(event.target.value)}
              />
            </label>
            <button
              type="button"
              onClick={() => {
                setSearch(providerSearch);
                setProviderCursor(undefined);
              }}
            >
              Search saved providers
            </button>
            {providers.error && (
              <p role="alert">Provider search unavailable: {providers.error.message}</p>
            )}
            {providers.data?.items.map((item) => (
              <p key={item.party.id}>
                {item.party.displayName} · {item.profile.selectionStatus}{" "}
                {item.profile.archivedAt && "· Archived historical selection"}{" "}
                <button
                  type="button"
                  onClick={() =>
                    onChange({ ...values, providerPartyId: item.party.id, payeeName: undefined })
                  }
                >
                  Use {item.party.displayName}
                </button>
              </p>
            ))}
            {providers.data?.nextCursor && (
              <button
                type="button"
                onClick={() => setProviderCursor(providers.data?.nextCursor ?? undefined)}
              >
                Next provider choices
              </button>
            )}
            {!!values.providerPartyId && (
              <button
                type="button"
                onClick={() => onChange({ ...values, providerPartyId: undefined, payeeName: "" })}
              >
                Use a merchant label instead
              </button>
            )}
          </>
        )}
      </fieldset>
    </section>
  );
}

export function ExpenseEvidenceArchive() {
  const [params] = useSearchParams();
  const target = params.get("target");
  const report = params.get("reportEvidence") === "true";
  const { scope } = useWorkspace();
  const result = useQuery({
    queryKey: scope.key("expense-evidence-archive-source", target, report),
    enabled: !!target,
    queryFn: async ({ signal }) => {
      const link = readResult(
        await api.GET("/api/file-links/{link_id}", {
          signal,
          params: { path: { link_id: target! } },
        }),
      );
      if (link.entityType !== (report ? "owner_rent_report" : "expense"))
        throw new Error("Select evidence from its owning money record.");
      if (report)
        readResult(
          await api.GET("/api/owner-rent-reports/{report_id}", {
            signal,
            params: { path: { report_id: link.entityId } },
          }),
        );
      else
        readResult(
          await api.GET("/api/expenses/{expense_id}", {
            signal,
            params: { path: { expense_id: link.entityId } },
          }),
        );
      return link;
    },
  });
  if (!target)
    return <p role="alert">Select an evidence association from its owning money record first.</p>;
  if (result.isPending) return <p role="status">Loading evidence association…</p>;
  if (result.error) return <p role="alert">{result.error.message}</p>;
  const link = result.data;
  return (
    <>
      <ParentBackLink to={`/money?record=${report ? "report" : "expense"}&id=${link.entityId}`} />
      {link.archivedAt && (
        <p>
          This association is already archived. Its history remains retained; reconcile the original
          attempt rather than archiving again.
        </p>
      )}
      <p>The file stays in history after you remove this link.</p>
      {report && <p>Keep at least one available attachment on a verified owner report.</p>}
      <CommandLoader
        showParentLink={false}
        definition={workflows.find((item) => item.formKey === "file.link.archive")!}
        sourceId={target}
        revision={link.revision}
        canSubmit={() => !link.archivedAt}
        returnTo={`/money?record=${report ? "report" : "expense"}&id=${link.entityId}`}
        reviewSource={async () => {
          const current = readResult(
            await api.GET("/api/file-links/{link_id}", { params: { path: { link_id: target } } }),
          );
          return { revision: current.revision, value: current };
        }}
      />
    </>
  );
}

export function ExpenseFilters() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [moreOpened, setMoreOpened] = useState(false);
  const selectedCategory = params.get("categoryId") ?? "";
  const selectedProvider = params.get("providerPartyId") ?? "";
  const localOperatorOnly = params.get("paidByKind") === "local_operator";
  const categories = useQuery({
    queryKey: scope.key("expense-filter-categories"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/expense-categories", {
          signal,
          params: { query: { includeArchived: true } },
        }),
      ),
  });
  const providers = useInfiniteQuery({
    queryKey: scope.key("expense-filter-providers"),
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: { query: { archiveState: "all", limit: 50, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const providerOptions = (providers.data?.pages ?? []).flatMap((page) =>
    page.items.map(({ party, profile }) => ({
      id: party.id,
      name: party.displayName,
      archived: Boolean(profile.archivedAt),
    })),
  );
  const providerOutsideList =
    selectedProvider && !providerOptions.some(({ id }) => id === selectedProvider);
  const provider = useQuery({
    queryKey: scope.key("expense-filter-provider", selectedProvider),
    enabled: Boolean(providerOutsideList),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers/{party_id}", {
          signal,
          params: { path: { party_id: selectedProvider }, query: { includeArchived: true } },
        }),
      ),
  });
  if (providerOutsideList) {
    providerOptions.unshift({
      id: selectedProvider,
      name: provider.data?.party.displayName ?? "Selected provider",
      archived: Boolean(provider.data?.profile.archivedAt),
    });
  }
  const categoryOptions = (categories.data ?? []).map((category) => ({
    id: category.id,
    name: category.displayName,
    archived: Boolean(category.archivedAt),
  }));
  if (selectedCategory && !categoryOptions.some(({ id }) => id === selectedCategory)) {
    categoryOptions.unshift({ id: selectedCategory, name: "Selected category", archived: false });
  }
  const propertyId = params.get("propertyId") ?? "";
  const moreKeys = ["providerPartyId", "spaceId", "paidByPartyId", "hasEvidence"];
  return (
    <DynamicFilterForm
      key={`expense-filters:${propertyId}`}
      className="money-directory-filters"
      onSubmit={(event) => {
        event.preventDefault();
        const data = new FormData(event.currentTarget);
        const next = new URLSearchParams(params);
        const nextProperty = data.get("propertyId");
        const nextPropertyId = typeof nextProperty === "string" ? nextProperty : "";
        if (nextPropertyId !== propertyId) {
          next.delete("leaseId");
          next.delete("spaceId");
        }
        for (const key of [
          "propertyId",
          "categoryId",
          "status",
          "paidByKind",
          "paidFrom",
          "paidTo",
          ...moreKeys,
        ]) {
          const value = data.get(key);
          if (typeof value === "string" && value) next.set(key, value);
          else next.delete(key);
        }
        if (data.get("paidByKind") === "local_operator") next.delete("paidByPartyId");
        next.delete("cursor");
        setParams(next, { replace: true, preventScrollReset: true });
      }}
    >
      <MoneyPropertySelect value={propertyId} />
      <label>
        Category
        <select name="categoryId" defaultValue={selectedCategory} aria-busy={categories.isFetching}>
          <option value="">All categories</option>
          {categoryOptions.map(({ id, name, archived }) => (
            <option key={id} value={id}>
              {name}
              {archived ? " · Archived" : ""}
            </option>
          ))}
        </select>
      </label>
      <label>
        Record status
        <select name="status" defaultValue={params.get("status") === "voided" ? "voided" : ""}>
          <option value="">Active</option>
          <option value="voided">Voided</option>
        </select>
      </label>
      <label>
        Paid by
        <select name="paidByKind" defaultValue={params.get("paidByKind") ?? ""}>
          <option value="">Any</option>
          <option value="local_operator">You</option>
          <option value="party">Person or business</option>
        </select>
      </label>
      <label>
        Date paid from
        <input type="date" name="paidFrom" defaultValue={params.get("paidFrom") ?? ""} />
      </label>
      <label>
        Date paid to
        <input type="date" name="paidTo" defaultValue={params.get("paidTo") ?? ""} />
      </label>
      <MoneyMoreFilters fields={moreKeys} onOpen={() => setMoreOpened(true)}>
        {categories.isError && (
          <button type="button" onClick={() => void categories.refetch()}>
            Retry loading categories
          </button>
        )}
        <div>
          <label>
            Provider
            <select
              name="providerPartyId"
              defaultValue={selectedProvider}
              aria-busy={providers.isFetching}
            >
              <option value="">All providers</option>
              {providerOptions.map(({ id, name, archived }) => (
                <option key={id} value={id}>
                  {name}
                  {archived ? " · Archived" : ""}
                </option>
              ))}
            </select>
          </label>
          {providers.hasNextPage && (
            <button
              type="button"
              disabled={providers.isFetching}
              onClick={() => void providers.fetchNextPage()}
            >
              Load more providers
            </button>
          )}
          {providers.isError && !providers.data && (
            <button type="button" onClick={() => void providers.refetch()}>
              Retry loading providers
            </button>
          )}
        </div>
        <MoneySpaceFilter enabled={moreOpened} />
        <MoneyPartyFilter name="paidByPartyId" enabled={moreOpened} disabled={localOperatorOnly} />
        <label>
          Evidence
          <select name="hasEvidence" defaultValue={params.get("hasEvidence") ?? ""}>
            <option value="">Any</option>
            <option value="true">Has active evidence</option>
            <option value="false">No active evidence</option>
          </select>
        </label>
      </MoneyMoreFilters>
    </DynamicFilterForm>
  );
}
