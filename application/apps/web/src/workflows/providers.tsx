import { DynamicFilterForm } from "../shared/dynamic-filter-form";
import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { workflows, record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader } from "./command";
import { Facts, readResult } from "./reads";
import { WorkJournal } from "./work-journal";
import { Fields, type Choices } from "./fields";
import { ProviderCreateFields, ProviderProfileFields } from "./provider-fields";
import { officialIdProblem } from "./official-id-fields";
import { OfficialIdList } from "../shared/official-identification";
import { formatHomeTime } from "../shared/home-time";
import { ReadableFacts } from "./readable-facts";
import { ContactValue } from "./identity-detail";

type Category = components["schemas"]["app__modules__vendors__api__router__CategoryResponse"];

export function ProviderWorkspace({ catalogOnly = false }: { catalogOnly?: boolean }) {
  const route = useParams();
  const [params, setParams] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? route.id,
    child = params.get("child") ?? undefined;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const [duplicateWarning, setDuplicateWarning] = useState<string>();
  const archived = params.get("history") === "true" || !!definition;
  const needsProperties =
    Boolean(target) ||
    definition?.formKey === "provider.work_history.add" ||
    definition?.formKey === "provider.work_history.update";
  const properties = useQuery({
    queryKey: scope.key("provider-property-choices"),
    enabled: needsProperties,
    staleTime: 30_000,
    queryFn: async ({ signal }) => {
      const items: components["schemas"]["app__modules__portfolio__api__router__PropertyResponse"][] =
        [];
      let cursor: string | undefined;
      for (let pageCount = 0; pageCount < 20; pageCount += 1) {
        const page = readResult(
          await api.GET("/api/properties", {
            signal,
            params: { query: { pageSize: 100, cursor } },
          }),
        );
        items.push(...page.items);
        if (!page.nextCursor) break;
        cursor = page.nextCursor;
      }
      return { items };
    },
  });
  const propertyNames = Object.fromEntries(
    (properties.data?.items ?? []).map((item) => [item.id, item.displayName]),
  );
  const categories = useQuery({
    queryKey: definition
      ? scope.key("category-command-source", session)
      : scope.key("provider-categories", "all"),
    staleTime: definition ? Infinity : 0,
    refetchOnWindowFocus: !definition,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/provider-categories", {
          signal,
          params: { query: { archiveState: "all" } },
        }),
      ),
  });
  const provider = useQuery<components["schemas"]["ProviderResponse"]>({
    queryKey: definition
      ? scope.key("provider-command-source", session, target)
      : scope.key("provider-record", target, archived),
    staleTime: definition ? Infinity : 0,
    refetchOnWindowFocus: !definition,
    placeholderData: (previous) => (previous?.party.id === target ? previous : undefined),
    enabled:
      !!target &&
      definition?.sourceKind !== "provider_category" &&
      definition?.formKey !== "provider.designate",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers/{party_id}", {
          signal,
          params: { path: { party_id: target! }, query: { includeArchived: archived } },
        }),
      ),
  });
  const category = categories.data?.find((item) => item.id === target);
  const choices: Choices = {
    categoryId:
      categories.data
        ?.filter((item) => !item.archivedAt)
        .map((item) => ({ id: item.id, label: item.displayName, revision: item.revision })) ?? [],
    categoryIds:
      categories.data
        ?.filter((item) => !item.archivedAt)
        .map((item) => ({ id: item.id, label: item.displayName, revision: item.revision })) ?? [],
    propertyId:
      properties.data?.items.map((item) => ({
        id: item.id,
        label: `${item.displayName}${item.status === "archived" ? " · Archived" : ""}`,
      })) ?? [],
  };
  if (definition) {
    if (!definition.formKey.startsWith("provider."))
      return <p role="alert">Unsupported Provider workflow.</p>;
    if (definition.sourceKind && !target)
      return <p role="alert">Select the owning Provider or category first.</p>;
    if (
      categories.isPending ||
      (target &&
        definition.sourceKind === "provider" &&
        definition.formKey !== "provider.designate" &&
        provider.isPending)
    )
      return <p role="status">Loading displayed record…</p>;
    if (categories.error || provider.error)
      return <p role="alert">{categories.error?.message ?? provider.error?.message}</p>;
    if (definition.sourceKind === "provider_category" && !category)
      return <p role="alert">Category not found.</p>;
    const lists = provider.data
      ? [
          provider.data.services,
          provider.data.serviceAreas,
          provider.data.workHistory,
          provider.data.references,
          provider.data.reputationLinks,
          provider.data.categories,
        ]
      : [];
    const selected = lists
      .flat()
      .find((item) => item.id === child || record(item).assignmentId === child);
    if (child && !selected)
      return (
        <p role="alert">
          This child record is not visible in the selected Provider. Open history to select an
          archived record.
        </p>
      );
    const initial: Record<string, unknown> =
      definition.formKey === "provider.create"
        ? {
            party: { partyKind: "organization" },
            selectionStatus: "neutral",
            officialIds: [{ issuingCountry: "US" }],
          }
        : definition.formKey === "provider.profile.patch"
          ? {
              selectionStatus: provider.data?.profile.selectionStatus,
              selectionReason: provider.data?.profile.selectionReason,
              notes: provider.data?.profile.notes,
              officialIds: provider.data?.profile.officialIds,
            }
          : definition.formKey === "provider.category.create"
            ? { displayOrder: 0 }
            : definition.formKey === "provider.category.patch"
              ? {
                  displayName: category?.displayName,
                  description: category?.description,
                  displayOrder: category?.displayOrder,
                }
              : {};
    if (selected && definition.formKey.endsWith(".update"))
      for (const key of Object.keys(definition.schema.properties ?? {}))
        if (key in selected) initial[key] = record(selected)[key];
    if (definition.formKey === "provider.category_assignment.restore")
      initial.expectedCategoryRevision = categories.data?.find(
        (item) => item.id === selected?.id,
      )?.revision;
    return (
      <>
        {provider.data && definition.sourceKind === "provider" && (
          <div className="selected-command-context">
            <strong>{provider.data.party.displayName}</strong>
            <span>{provider.data.profile.archivedAt ? "Archived" : "Active"}</span>
          </div>
        )}
        <CommandLoader
          definition={definition}
          sourceId={target}
          childId={child}
          revision={
            definition.sourceKind === "provider_category"
              ? category!.revision
              : definition.formKey === "provider.designate"
                ? 0
                : (provider.data?.profile.revision ?? 0)
          }
          initial={initial}
          returnTo={
            definition.formKey.startsWith("provider.category.")
              ? "/settings/provider-categories"
              : target
                ? `/providers/${target}/details`
                : "/providers"
          }
          choices={choices}
          renderFields={
            definition.formKey === "provider.create"
              ? (values, locked, onChange) => (
                  <ProviderCreateFields
                    schema={definition.schema}
                    values={values}
                    choices={choices}
                    disabled={locked}
                    onChange={onChange}
                    duplicateWarning={duplicateWarning}
                  />
                )
              : definition.formKey === "provider.profile.patch"
                ? (values, locked, onChange) => (
                    <ProviderProfileFields
                      schema={definition.schema}
                      values={values}
                      disabled={locked}
                      onChange={onChange}
                    />
                  )
                : (values, locked, onChange) => {
                    const notices: Record<string, string> = {
                      "provider.archive":
                        "Archiving hides this provider from active directories and maintenance pickers while preserving all work history, quotes, and expenses.",
                      "provider.restore":
                        "Restoring returns this provider to active directories and maintenance pickers with their existing history intact.",
                    };
                    const notice = notices[definition.formKey];
                    return (
                      <div className="tidy-form-sections">
                        <section className="tidy-form-section" aria-label="Provider action details">
                          {notice && (
                            <div className="space-archive-notice">
                              <p>{notice}</p>
                            </div>
                          )}
                          <Fields
                            schema={definition.schema}
                            value={values}
                            disabled={locked}
                            onChange={(next) => onChange(record(next))}
                            choices={choices}
                            showChangeControls={false}
                          />
                        </section>
                      </div>
                    );
                  }
          }
          checkSource={
            definition.formKey === "provider.create"
              ? async (values) => {
                  const idProblem = officialIdProblem(values.officialIds);
                  if (idProblem) throw new Error(idProblem);
                  const name = scalar(record(values.party).displayName, "").trim();
                  if (!name || values.confirmedNewParty === true) {
                    setDuplicateWarning(undefined);
                    return;
                  }
                  const existing = readResult(
                    await api.GET("/api/providers", {
                      params: { query: { search: name, archiveState: "all", limit: 5 } },
                    }),
                  );
                  const match = existing.items.find(
                    (item) => item.party.displayName.toLowerCase() === name.toLowerCase(),
                  );
                  if (match) {
                    const message = `A provider named “${match.party.displayName}” already exists. Check the box below if you still want to create a separate provider.`;
                    setDuplicateWarning(message);
                    throw new Error(message);
                  }
                  setDuplicateWarning(undefined);
                }
              : definition.formKey === "provider.profile.patch"
                ? (values) => {
                    const idProblem = officialIdProblem(values.officialIds);
                    return idProblem ? Promise.reject(new Error(idProblem)) : Promise.resolve();
                  }
                : undefined
          }
        />
      </>
    );
  }
  if (target) {
    if (provider.isPending || provider.error)
      return (
        <>
          <ParentBackLink to="/providers">← Back to Providers</ParentBackLink>
          {provider.error ? (
            <p role="alert">{provider.error.message}</p>
          ) : (
            <p role="status">Loading Provider…</p>
          )}
        </>
      );
    const item = provider.data;
    const active = !item.profile.archivedAt;
    return (
      <section aria-label="Provider record" className="provider-detail">
        <ParentBackLink to="/providers">← Back to Providers</ParentBackLink>
        <header className="record-detail-heading">
          <div className="record-title-line">
            <h2>{item.party.displayName}</h2>
            <div className="record-badges">
              <span className="record-pill">
                {item.party.partyKind === "organization" ? "Business" : "Individual"}
              </span>
              <span className="record-pill">{active ? "Active" : "Archived"}</span>
            </div>
          </div>
          <div className="lease-detail-actions">
            <CommandLinks
              target={target}
              keys={active ? ["provider.profile.patch", "provider.archive"] : ["provider.restore"]}
              labels={{
                "provider.profile.patch": "Edit provider",
                "provider.archive": "Archive provider",
              }}
              title="Provider actions"
              asButtons
              collapsible={false}
            />
            {active && scope.canWrite && (
              <>
                <Link
                  className="button-link"
                  to={`/conversations?workflow=communication.create&entityType=party&entityId=${item.party.id}&participantId=${item.party.id}`}
                >
                  Record conversation
                </Link>
                <Link
                  className="button-link"
                  to={`/tasks?workflow=task.create&relatedEntityType=party&relatedEntityId=${item.party.id}`}
                >
                  Add task
                </Link>
              </>
            )}
          </div>
        </header>
        <section className="record-detail-panel" aria-label="Provider summary">
          <Facts
            value={{
              selectionStatus:
                item.profile.selectionStatus === "preferred"
                  ? "Preferred"
                  : item.profile.selectionStatus === "avoid"
                    ? "Avoid"
                    : "No preference",
              selectionReason: item.profile.selectionReason,
              notes: item.profile.notes,
            }}
            fields={[
              "selectionStatus",
              ...(item.profile.selectionReason ? ["selectionReason"] : []),
              ...(item.profile.notes ? ["notes"] : []),
            ]}
          />
        </section>
        <ProviderContacts partyId={item.party.id} />
        <section className="context-section" aria-label="Official identification">
          <header className="person-detail-section-heading">
            <h3>Official identification</h3>
            {active && (
              <CommandLinks
                target={target}
                keys={["provider.profile.patch"]}
                labels={{
                  "provider.profile.patch": item.profile.officialIds.length
                    ? "Edit official IDs"
                    : "Add official ID",
                }}
                title={item.profile.officialIds.length ? "Edit official IDs" : "Add official ID"}
                asButtons
                collapsible={false}
              />
            )}
          </header>
          {item.profile.officialIds.length ? (
            <OfficialIdList items={item.profile.officialIds} />
          ) : (
            <p>
              No official ID recorded. You can save this profile, but cannot assign maintenance work
              yet.
            </p>
          )}
        </section>
        <label>
          <input
            type="checkbox"
            checked={archived}
            onChange={(event) => {
              const next = new URLSearchParams(params);
              next.set("history", String(event.target.checked));
              setParams(next, { flushSync: true });
            }}
          />
          Show archived records
        </label>
        <section className="context-section">
          <header className="person-detail-section-heading">
            <h3>Categories</h3>
            {active && (
              <CommandLinks
                target={target}
                keys={["provider.category_assignment.assign"]}
                title="Category actions"
                labels={{ "provider.category_assignment.assign": "Add category" }}
                asButtons
                collapsible={false}
              />
            )}
          </header>
          {!item.categories.length && <p className="record-detail-note">None recorded.</p>}
          {item.categories.map((category) => (
            <article className="child-record-card" key={category.assignmentId}>
              <header className="child-record-heading">
                <h4>{category.displayName}</h4>
                <span className="record-pill">
                  {category.assignmentArchivedAt
                    ? "Assignment archived"
                    : category.archivedAt
                      ? "Category archived"
                      : "Active"}
                </span>
              </header>
              <ReadableFacts
                value={category}
                fields={[
                  "description",
                  ...(category.assignmentArchivedAt
                    ? ["assignmentArchivedAt", "assignmentArchiveReason"]
                    : []),
                  ...(category.archivedAt ? ["archivedAt", "archiveReason"] : []),
                ].filter((key) => record(category)[key] != null)}
              />
              {active && (
                <CommandLinks
                  asButtons
                  collapsible={false}
                  target={target}
                  child={category.assignmentId}
                  labels={{
                    "provider.category_assignment.restore": "Restore",
                    "provider.category_assignment.archive": "Remove",
                  }}
                  keys={
                    category.assignmentArchivedAt
                      ? ["provider.category_assignment.restore"]
                      : ["provider.category_assignment.archive"]
                  }
                  title={`Assignment ${category.displayName}`}
                />
              )}
            </article>
          ))}
        </section>
        <div className="provider-detail-sections">
          <ProviderChildren
            kind="service"
            title="Services"
            rows={item.services}
            fields={["displayName"]}
            target={target}
            active={active}
          />
          <ProviderChildren
            kind="area"
            title="Service areas"
            rows={item.serviceAreas}
            fields={["displayName", "countryCode"]}
            target={target}
            active={active}
          />
          <ProviderChildren
            kind="reference"
            title="References"
            rows={item.references}
            fields={[
              "referenceName",
              "organizationName",
              "relationship",
              "email",
              "phone",
              "notes",
            ]}
            target={target}
            active={active}
          />
          <ProviderChildren
            kind="reputation_link"
            title="Reputation links"
            rows={item.reputationLinks}
            fields={["sourceKind", "sourceName", "url", "lastCheckedOn", "notes"]}
            target={target}
            active={active}
          />
        </div>
        <section className="context-section" aria-label="Work history">
          <h3>Work history</h3>
          <WorkJournal id={target} provider />
          <ProviderChildren
            kind="work_history"
            title="Other work"
            rows={item.workHistory}
            fields={["performedOn", "summary", "propertyId", "outcomeNotes"]}
            propertyNames={propertyNames}
            target={target}
            active={active}
          />
        </section>
      </section>
    );
  }
  if (!catalogOnly)
    return (
      <section className="provider-directory-page" aria-label="Providers">
        <header className="provider-directory-heading">
          <h2>Providers</h2>
          <CommandLinks
            keys={["provider.create"]}
            labels={{ "provider.create": "Add provider" }}
            title="Provider actions"
            asButtons
            collapsible={false}
          />
        </header>
        {categories.error && (
          <p role="alert">
            Provider categories are unavailable.{" "}
            <button type="button" onClick={() => void categories.refetch()}>
              Retry categories
            </button>
          </p>
        )}
        <ProviderDirectory categories={categories.data ?? []} />
        <footer className="provider-directory-footer">
          <Link to="/settings/provider-categories">Manage provider categories</Link>
        </footer>
      </section>
    );
  return (
    <div className="provider-category-page">
      <header className="provider-category-heading">
        <div>
          <h2>Provider categories</h2>
          <p className="ui-muted">Organize providers by the kind of work they do.</p>
        </div>
        <CommandLinks
          keys={["provider.category.create"]}
          title="Add category"
          labels={{ "provider.category.create": "Add category" }}
          collapsible={false}
          asButtons
        />
      </header>
      <p className="provider-category-guidance">
        Categories group providers, such as Plumbing or Legal / Attorney. Services describe specific
        offerings or practice areas within a provider’s profile.
      </p>
      {categories.isPending && <p role="status">Loading categories…</p>}
      {categories.error && (
        <p role="alert">
          Categories are unavailable.{" "}
          <button type="button" onClick={() => void categories.refetch()}>
            Retry categories
          </button>
        </p>
      )}
      {(["active", "archived"] as const).map((state) => {
        const items = categories.data?.filter((category) =>
          state === "active" ? !category.archivedAt : !!category.archivedAt,
        );
        return (
          <section
            key={state}
            className="provider-category-section"
            aria-label={`${state === "active" ? "Active" : "Archived"} Provider categories`}
          >
            <header className="provider-category-section-heading">
              <h3>{state === "active" ? "Active categories" : "Archived categories"}</h3>
              {items && (
                <span className="provider-category-count">
                  {items.length} {items.length === 1 ? "category" : "categories"}
                </span>
              )}
            </header>
            {state === "archived" && (
              <p className="ui-muted">
                Archived categories are kept for history and can be restored. They are not used to
                group active providers.
              </p>
            )}
            {items?.length === 0 && (
              <p className="provider-category-empty">
                {state === "active"
                  ? "No active categories. Add a category to start organizing providers."
                  : "No archived categories."}
              </p>
            )}
            {!!items?.length && (
              <ul className="provider-category-grid">
                {items.map((category) => (
                  <li key={category.id}>
                    <ProviderCategoryCard category={category} canWrite={scope.canWrite} />
                  </li>
                ))}
              </ul>
            )}
          </section>
        );
      })}
    </div>
  );
}

function ProviderCategoryCard({ category, canWrite }: { category: Category; canWrite: boolean }) {
  const archived = !!category.archivedAt;
  return (
    <article className="provider-category-card" aria-labelledby={`category-${category.id}`}>
      <header>
        <h4 id={`category-${category.id}`}>{category.displayName}</h4>
        <span className="provider-category-state">{archived ? "Archived" : "Active"}</span>
      </header>
      {category.description && (
        <p className="provider-category-description">{category.description}</p>
      )}
      {!archived && (
        <p className="provider-category-providers">
          {category.effectiveProviderCount > 0 ? (
            <Link to={`/providers?categoryId=${category.id}`}>
              {category.effectiveProviderCount}{" "}
              {category.effectiveProviderCount === 1 ? "provider" : "providers"}
              <span className="ui-sr-only"> in {category.displayName}</span>
            </Link>
          ) : (
            "No active providers"
          )}
        </p>
      )}
      {category.archivedAt && (
        <div className="provider-category-archive">
          <p>
            Archived{" "}
            <time dateTime={category.archivedAt}>{formatHomeTime(category.archivedAt)}</time>
          </p>
          {category.archiveReason && <p>{category.archiveReason}</p>}
        </div>
      )}
      {canWrite && (
        <nav className="provider-category-actions" aria-label={`${category.displayName} actions`}>
          {(archived ? ["restore"] : ["patch", "archive"]).map((action) => (
            <Link
              key={action}
              className={
                action === "archive"
                  ? "provider-category-action provider-category-action-subtle"
                  : "provider-category-action"
              }
              to={`/providers?workflow=provider.category.${action}&target=${category.id}`}
              state={{ returnTo: "/settings/provider-categories" }}
            >
              {action === "patch"
                ? "Edit category"
                : action === "archive"
                  ? "Archive category"
                  : "Restore category"}
              <span className="ui-sr-only"> {category.displayName}</span>
            </Link>
          ))}
        </nav>
      )}
      <footer className="provider-category-footer">
        <span className="ui-muted">Display order: {category.displayOrder}</span>
      </footer>
    </article>
  );
}

function ProviderContacts({ partyId }: { partyId: string }) {
  const { scope } = useWorkspace();
  const { pathname, search } = useLocation();
  const party = useQuery({
    queryKey: scope.key("identity-record", partyId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: partyId } },
        }),
      ),
  });
  const contacts = (party.data?.contactMethods ?? [])
    .filter((contact) => contact.status === "active")
    .sort((left, right) => Number(right.isPrimary) - Number(left.isPrimary));
  return (
    <section className="context-section" aria-label="Contact details">
      <header className="person-detail-section-heading">
        <h3>Contact details</h3>
        <Link
          className="button-link"
          to={`/parties?identity=${partyId}`}
          state={{ returnTo: pathname + search }}
        >
          Manage contact details
        </Link>
      </header>
      {party.isPending ? (
        <p role="status">Loading contact details…</p>
      ) : party.isError ? (
        <p role="alert">Contact details are unavailable.</p>
      ) : contacts.length ? (
        <ul className="person-contact-list">
          {contacts.map((contact) => (
            <li key={contact.id} className="person-contact-row">
              <ContactValue contact={contact} linkContact />
            </li>
          ))}
        </ul>
      ) : (
        <p className="person-detail-empty">No active contact details recorded.</p>
      )}
    </section>
  );
}

function ProviderChildren({
  kind,
  title,
  rows,
  fields,
  propertyNames,
  target,
  active,
}: {
  kind: string;
  title: string;
  rows: { id: string; archivedAt: string | null }[];
  fields: string[];
  propertyNames?: Record<string, string>;
  target: string;
  active: boolean;
}) {
  const isOtherWork = kind === "work_history";
  const Heading = isOtherWork ? "h4" : "h3";
  const EntryHeading = isOtherWork ? "h5" : "h4";
  return (
    <section className={isOtherWork ? undefined : "context-section"} aria-label={title}>
      <header className="person-detail-section-heading">
        <Heading>{title}</Heading>
        {active && (
          <CommandLinks
            target={target}
            keys={[`provider.${kind}.add`]}
            title={isOtherWork ? "Add work history" : `Add ${title.toLowerCase()}`}
            asButtons
            collapsible={false}
          />
        )}
      </header>
      {rows.length === 0 && <p className="record-detail-note">None recorded.</p>}
      {rows.map((row) => {
        const propertyId = scalar(record(row).propertyId);
        return (
          <article className="child-record-card" key={row.id}>
            <header className="child-record-heading">
              <EntryHeading>
                {scalar(
                  record(row).displayName ??
                    record(row).summary ??
                    record(row).referenceName ??
                    record(row).sourceName,
                  title.replace(/s$/, ""),
                )}
              </EntryHeading>
              <span className="record-pill">{row.archivedAt ? "Archived" : "Active"}</span>
            </header>
            {propertyId && propertyNames?.[propertyId] && (
              <p className="record-detail-note">
                Property:{" "}
                <Link to={`/properties/${propertyId}/overview`}>{propertyNames[propertyId]}</Link>
              </p>
            )}
            <ReadableFacts
              value={row}
              fields={[...fields, "archivedAt"].filter(
                (key) =>
                  !key.endsWith("Id") &&
                  !["displayName", "summary", "referenceName", "sourceName"].includes(key) &&
                  record(row)[key] != null &&
                  record(row)[key] !== "",
              )}
            />
            {kind === "reputation_link" && !row.archivedAt && reputationUrl(row) && (
              <p>
                <a
                  href={reputationUrl(row)}
                  target="_blank"
                  rel="noopener noreferrer"
                  referrerPolicy="no-referrer"
                >
                  Open {scalar(record(row).sourceName ?? record(row).sourceKind)} (new tab)
                </a>
              </p>
            )}
            {active && (
              <CommandLinks
                asButtons
                collapsible={false}
                target={target}
                child={row.id}
                labels={{
                  [`provider.${kind}.update`]: "Edit",
                  [`provider.${kind}.archive`]: "Archive",
                  [`provider.${kind}.restore`]: "Restore",
                }}
                keys={
                  row.archivedAt
                    ? [`provider.${kind}.restore`]
                    : [`provider.${kind}.update`, `provider.${kind}.archive`]
                }
                title={`Actions for ${scalar(record(row).displayName ?? record(row).summary ?? record(row).referenceName ?? record(row).sourceKind, title)}`}
              />
            )}
          </article>
        );
      })}
    </section>
  );
}

function reputationUrl(row: unknown): string | undefined {
  try {
    const url = new URL(scalar(record(row).url));
    return url.protocol === "https:" && !url.username && !url.password && !url.hash
      ? url.href
      : undefined;
  } catch {
    return undefined;
  }
}

function ProviderDirectory({ categories }: { categories: Category[] }) {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [reset, setReset] = useState(0);
  const archive = params.get("archiveState"),
    selection = params.get("selectionStatus"),
    categoryState = params.get("categoryState");
  const hasActiveFilters =
    Boolean(params.get("q")) ||
    Boolean(selection) ||
    Boolean(params.get("categoryId")) ||
    (Boolean(archive) && archive !== "active") ||
    Boolean(categoryState) ||
    Boolean(params.get("service")) ||
    Boolean(params.get("serviceArea")) ||
    params.get("hasReference") === "true" ||
    Boolean(params.get("propertyId"));
  const result = useQuery({
    queryKey: scope.key("provider-directory", params.toString()),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: {
            query: {
              limit: 50,
              cursor: params.get("cursor") ?? undefined,
              search: params.get("q") ?? undefined,
              archiveState: archive === "archived" || archive === "all" ? archive : "active",
              selectionStatus:
                selection === "preferred" || selection === "avoid" || selection === "neutral"
                  ? selection
                  : undefined,
              categoryState:
                categoryState === "categorized" || categoryState === "uncategorized"
                  ? categoryState
                  : undefined,
              service: params.get("service") ?? undefined,
              serviceArea: params.get("serviceArea") ?? undefined,
              hasReference: params.get("hasReference") === "true" ? true : undefined,
              propertyId: params.get("propertyId") ?? undefined,
              categoryId: params.get("categoryId") ?? undefined,
            },
          },
        }),
      ),
  });
  return (
    <section aria-label="Provider directory">
      <DynamicFilterForm
        key={reset}
        className="provider-directory-filters"
        aria-label="Provider filters"
        onReset={(event) => {
          event.preventDefault();
          setParams({}, { replace: true, preventScrollReset: true, flushSync: true });
          setReset((value) => value + 1);
        }}
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const next = new URLSearchParams();
          if (params.has("propertyId")) next.set("propertyId", params.get("propertyId")!);
          for (const [key, value] of data)
            if (typeof value === "string" && value) next.set(key, value);
          setParams(next, { replace: true, preventScrollReset: true });
        }}
      >
        <label>
          Search providers
          <input
            type="search"
            name="q"
            placeholder="Search by name"
            defaultValue={params.get("q") ?? ""}
            maxLength={240}
          />
        </label>
        <label>
          Preference
          <select name="selectionStatus" defaultValue={selection ?? ""}>
            <option value="">Any</option>
            <option value="preferred">Preferred</option>
            <option value="neutral">No preference</option>
            <option value="avoid">Avoid</option>
          </select>
        </label>
        <label>
          Category
          <select
            key={categories.length}
            name="categoryId"
            defaultValue={params.get("categoryId") ?? ""}
          >
            <option value="">Any category</option>
            {categories
              .filter((category) => !category.archivedAt)
              .map((category) => (
                <option key={category.id} value={category.id}>
                  {category.displayName}
                </option>
              ))}
          </select>
        </label>
        <details className="provider-more-filters">
          <summary>More filters</summary>
          <div className="provider-filter-details">
            <label>
              Show providers
              <select name="archiveState" defaultValue={archive ?? "active"}>
                <option value="active">Active</option>
                <option value="archived">Archived</option>
                <option value="all">Active and archived</option>
              </select>
            </label>
            <label>
              Category assignment
              <select name="categoryState" defaultValue={categoryState ?? ""}>
                <option value="">Any</option>
                <option value="categorized">Has categories</option>
                <option value="uncategorized">No categories</option>
              </select>
            </label>
            <label>
              Service
              <input name="service" defaultValue={params.get("service") ?? ""} maxLength={160} />
            </label>
            <label>
              Service area
              <input
                name="serviceArea"
                defaultValue={params.get("serviceArea") ?? ""}
                maxLength={160}
              />
            </label>
            <label>
              <input
                type="checkbox"
                name="hasReference"
                value="true"
                defaultChecked={params.get("hasReference") === "true"}
              />
              Has references
            </label>
            <p className="provider-filter-hint">
              Service and service area must match a complete recorded label.
            </p>
          </div>
        </details>
        {params.has("propertyId") && (
          <p className="provider-filter-hint">
            Limited to providers with recorded work for the selected property. Clear filters to see
            other providers.
          </p>
        )}
        {hasActiveFilters && (
          <button type="reset" className="provider-clear-filters">
            Clear filters
          </button>
        )}
      </DynamicFilterForm>
      {result.isPending && <p role="status">Loading providers…</p>}
      {result.error && (
        <p role="alert">
          {result.error.message}
          <button
            onClick={() => {
              const next = new URLSearchParams(params);
              next.delete("cursor");
              setParams(next, { preventScrollReset: true });
              if (!params.has("cursor")) void result.refetch();
            }}
          >
            Retry loading providers
          </button>
        </p>
      )}
      {result.data && (
        <>
          {result.data.items.length > 0 && (
            <p className="provider-directory-count">
              {result.data.items.length} {result.data.items.length === 1 ? "provider" : "providers"}
            </p>
          )}
          {result.data.items.length === 0 && (
            <div className="provider-directory-empty">
              {!hasActiveFilters ? (
                <>
                  <h3>No providers yet</h3>
                  <p>
                    <Link to="/providers?workflow=provider.create">Add a provider</Link> to get
                    started.
                  </p>
                </>
              ) : (
                <>
                  <h3>No providers found</h3>
                  <p>Try another search or clear the filters.</p>
                </>
              )}
            </div>
          )}
          <ul className="provider-directory-grid">
            {result.data.items.map((item) => (
              <li key={item.party.id}>
                <Link
                  className="provider-directory-card"
                  aria-label={item.party.displayName}
                  state={{ returnTo: `/providers?${params}` }}
                  to={`/providers/${item.party.id}/details`}
                >
                  <div className="provider-card-heading">
                    <h3>{item.party.displayName}</h3>
                    <div className="provider-card-badges">
                      {item.profile.archivedAt && (
                        <span className="provider-card-badge">Archived</span>
                      )}
                      {item.profile.selectionStatus !== "neutral" && (
                        <span
                          className={`provider-card-badge provider-preference-${item.profile.selectionStatus}`}
                        >
                          {item.profile.selectionStatus === "preferred" ? "Preferred" : "Avoid"}
                        </span>
                      )}
                    </div>
                  </div>
                  <p className="provider-card-categories">
                    {item.categories.map((category) => category.displayName).join(" · ") ||
                      "No categories assigned"}
                  </p>
                  {(item.services.length > 0 || item.serviceAreas.length > 0) && (
                    <dl>
                      {item.services.length > 0 && (
                        <div>
                          <dt>Services</dt>
                          <dd>{item.services.map((service) => service.displayName).join(", ")}</dd>
                        </div>
                      )}
                      {item.serviceAreas.length > 0 && (
                        <div>
                          <dt>Service areas</dt>
                          <dd>{item.serviceAreas.map((area) => area.displayName).join(", ")}</dd>
                        </div>
                      )}
                    </dl>
                  )}
                  {item.profile.selectionStatus === "avoid" && item.profile.selectionReason && (
                    <p className="provider-card-caution">{item.profile.selectionReason}</p>
                  )}
                </Link>
              </li>
            ))}
          </ul>
          <nav className="provider-directory-pagination" aria-label="Provider pages">
            {params.has("cursor") && (
              <button
                type="button"
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.delete("cursor");
                  setParams(next, { preventScrollReset: true });
                }}
              >
                Back to first page
              </button>
            )}
            {result.data.nextCursor && (
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.set("cursor", result.data?.nextCursor ?? "");
                  setParams(next, { preventScrollReset: true });
                }}
              >
                Next providers
              </button>
            )}
          </nav>
        </>
      )}
    </section>
  );
}
