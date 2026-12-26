import { MoneyMoreFilters } from "./money-more-filters";
import { MoneyPartyFilter, MoneyPropertySelect, MoneySpaceFilter } from "./money-named-filters";
import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { workflows } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useSearchParams } from "react-router-dom";
import { CommandLoader } from "./command";
import { readResult } from "./reads";
import { ParentBackLink } from "../shared/home-navigation";

export function ExpenseEvidenceArchive() {
  const [params] = useSearchParams();
  const target = params.get("target");
  const report = params.get("reportEvidence") === "true";
  const leaseId = params.get("leaseId");
  const { scope } = useWorkspace();
  const [completed, setCompleted] = useState(false);
  const result = useQuery({
    queryKey: scope.key("expense-evidence-archive-source", target, report, leaseId),
    enabled: !!target,
    queryFn: async ({ signal }) => {
      if (leaseId && report) throw new Error("Select evidence from a single owning record.");
      const link = readResult(
        await api.GET("/api/file-links/{link_id}", {
          signal,
          params: { path: { link_id: target! } },
        }),
      );
      let reportBlocked = false;
      if (leaseId) {
        if (link.entityType !== "lease" && link.entityType !== "lease_termination_case")
          throw new Error("Select evidence from its owning lease.");
        readResult(
          await api.GET("/api/leases/{lease_id}", {
            signal,
            params: { path: { lease_id: leaseId } },
          }),
        );
        if (link.entityType === "lease") {
          if (link.entityId !== leaseId)
            throw new Error("This evidence association does not belong to the displayed lease.");
        } else {
          const cases = readResult(
            await api.GET("/api/leases/{lease_id}/termination-cases", {
              signal,
              params: { path: { lease_id: leaseId } },
            }),
          );
          if (!cases.some((item) => item.id === link.entityId))
            throw new Error(
              "This termination evidence association does not belong to the displayed lease.",
            );
        }
      } else if (report) {
        if (link.entityType !== "owner_rent_report")
          throw new Error("Select evidence from its owning record.");
        const ownerReport = readResult(
          await api.GET("/api/owner-rent-reports/{report_id}", {
            signal,
            params: { path: { report_id: link.entityId } },
          }),
        );
        reportBlocked =
          ownerReport.status === "verified" &&
          !ownerReport.files?.some(
            (file) => file.id !== target && !file.archived_at && file.storage_state === "available",
          );
      } else {
        if (link.entityType !== "expense")
          throw new Error("Select evidence from its owning record.");
        readResult(
          await api.GET("/api/expenses/{expense_id}", {
            signal,
            params: { path: { expense_id: link.entityId } },
          }),
        );
      }
      return { link, reportBlocked };
    },
  });
  if (!target)
    return <p role="alert">Select an evidence association from its owning money record first.</p>;
  if (result.isPending) return <p role="status">Loading evidence association…</p>;
  if (result.error) return <p role="alert">{result.error.message}</p>;
  const { link, reportBlocked } = result.data;
  const backUrl = leaseId
    ? `/leases/${leaseId}/documents`
    : `/money?record=${report ? "report" : "expense"}&id=${link.entityId}`;
  if (!completed && !params.has("resume") && reportBlocked)
    return (
      <>
        <ParentBackLink to={backUrl} />
        <p role="alert">Keep at least one available attachment on a verified owner report.</p>
      </>
    );
  return (
    <>
      {!completed && (
        <>
          <ParentBackLink to={backUrl} />
          {link.archivedAt && (
            <p>
              This association is already archived. Its history remains retained; reconcile the
              original attempt rather than archiving again.
            </p>
          )}
          <p>The file stays in history after you remove this link.</p>
          {report && <p>Keep at least one available attachment on a verified owner report.</p>}
        </>
      )}
      <CommandLoader
        onSaved={() => setCompleted(true)}
        showParentLink={false}
        definition={workflows.find((item) => item.formKey === "file.link.archive")!}
        sourceId={target}
        revision={link.revision}
        canSubmit={() => !link.archivedAt}
        returnTo={backUrl}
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
  const [resetCount, setResetCount] = useState(0);
  const searchInputRef = useRef<HTMLInputElement>(null);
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
  const allFilterKeys = [
    "search",
    "propertyId",
    "categoryId",
    "status",
    "paidByKind",
    "paidFrom",
    "paidTo",
    ...moreKeys,
  ];
  const hasActiveFilters = allFilterKeys.some((key) => Boolean(params.get(key)));
  const clearFilters = () => {
    const next = new URLSearchParams(params);
    for (const key of [...allFilterKeys, "cursor"]) next.delete(key);
    setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
    if (searchInputRef.current) searchInputRef.current.value = "";
    setResetCount((count) => count + 1);
  };
  const removeFilter = (key: string) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    if (key === "propertyId") {
      next.delete("spaceId");
      next.delete("leaseId");
    }
    if (key === "paidByKind") next.delete("paidByPartyId");
    next.delete("cursor");
    setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
    setResetCount((count) => count + 1);
  };
  const chips: { key: string; label: string }[] = [];
  if (propertyId) chips.push({ key: "propertyId", label: "Property filter" });
  if (selectedCategory) {
    const matched = categoryOptions.find((c) => c.id === selectedCategory);
    chips.push({ key: "categoryId", label: `Category: ${matched?.name ?? "Selected"}` });
  }
  if (params.get("status") === "voided") chips.push({ key: "status", label: "Status: Voided" });
  const paidByKind = params.get("paidByKind");
  if (paidByKind)
    chips.push({
      key: "paidByKind",
      label: `Paid by: ${paidByKind === "local_operator" ? "You" : "Person or business"}`,
    });
  const paidFrom = params.get("paidFrom");
  if (paidFrom) chips.push({ key: "paidFrom", label: `Paid from: ${paidFrom}` });
  const paidTo = params.get("paidTo");
  if (paidTo) chips.push({ key: "paidTo", label: `Paid to: ${paidTo}` });
  if (selectedProvider) {
    const matched = providerOptions.find((p) => p.id === selectedProvider);
    chips.push({ key: "providerPartyId", label: `Provider: ${matched?.name ?? "Selected"}` });
  }
  if (params.get("spaceId")) chips.push({ key: "spaceId", label: "Unit filter" });
  if (params.get("paidByPartyId")) chips.push({ key: "paidByPartyId", label: "Payer filter" });
  const hasEvidence = params.get("hasEvidence");
  if (hasEvidence)
    chips.push({
      key: "hasEvidence",
      label: hasEvidence === "true" ? "Has evidence" : "No evidence",
    });
  return (
    <DynamicFilterForm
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
        for (const key of allFilterKeys) {
          if (key === "spaceId" && nextPropertyId !== propertyId) continue;
          const value = data.get(key);
          const trimmed = typeof value === "string" ? value.trim() : "";
          if (trimmed) next.set(key, trimmed);
          else next.delete(key);
        }
        if (data.get("paidByKind") === "local_operator") next.delete("paidByPartyId");
        next.delete("cursor");
        setParams(next, { replace: true, preventScrollReset: true });
      }}
    >
      <FilterBarSheet
        title="Expense filters"
        activeCount={chips.length}
        onBeforeClose={filterError}
        onClear={clearFilters}
        showClear={hasActiveFilters}
        primarySlot={
          <label>
            Search
            <input
              ref={searchInputRef}
              type="search"
              name="search"
              placeholder="Merchant, description, invoice #…"
              defaultValue={params.get("search") ?? ""}
            />
          </label>
        }
        activeChips={
          chips.length > 0 ? (
            <>
              {chips.map((chip) => (
                <FilterChip
                  key={chip.key}
                  label={chip.label}
                  onRemove={() => removeFilter(chip.key)}
                />
              ))}
            </>
          ) : undefined
        }
      >
        <div className="ui-filter-reset-group" key={`expense-filters:${propertyId}:${resetCount}`}>
          <MoneyPropertySelect
            value={propertyId}
            loadAll
            onSelect={(value) => {
              const next = new URLSearchParams(params);
              for (const key of ["propertyId", "spaceId", "leaseId", "cursor"]) next.delete(key);
              if (value) next.set("propertyId", value);
              setParams(next, { replace: true, preventScrollReset: true });
            }}
          />
          <label>
            Category
            <select
              name="categoryId"
              defaultValue={selectedCategory}
              aria-busy={categories.isFetching}
            >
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
          {categories.isError && (
            <p role="alert">
              Category choices are unavailable.{" "}
              <button type="button" onClick={() => void categories.refetch()}>
                Retry loading categories
              </button>
            </p>
          )}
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
            <MoneySpaceFilter enabled={moreOpened} includeSingle />
            <MoneyPartyFilter
              name="paidByPartyId"
              enabled={moreOpened}
              disabled={localOperatorOnly}
            />
            <label>
              Evidence
              <select name="hasEvidence" defaultValue={params.get("hasEvidence") ?? ""}>
                <option value="">Any</option>
                <option value="true">Has active evidence</option>
                <option value="false">No active evidence</option>
              </select>
            </label>
          </MoneyMoreFilters>
        </div>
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
    </DynamicFilterForm>
  );
}
