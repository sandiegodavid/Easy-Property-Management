import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { FilterBarSheet, FilterChip } from "@epm/ui";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { useRef, useState } from "react";
import { useLocation, useNavigationType, useParams, useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { workflows, record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { useCapability } from "../app/capabilities";
import { CommandLinks, CommandLoader } from "./command";
import { Facts, History, readResult } from "./reads";
import { WorkJournal } from "./work-journal";
import { Fields, type Choices } from "./fields";
import {
  providerIdentityFingerprint,
  ProviderCreateFields,
  ProviderProfileFields,
} from "./provider-fields";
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
  const canWriteCategories = useCapability("settings.provider_categories.write");
  const canManageCategories = scope.workspaceCanWrite && canWriteCategories;
  const [session] = useState(() => crypto.randomUUID());
  const [duplicateReview, setDuplicateReview] = useState<{
    fingerprint: string;
    ids: string[];
    message: string;
    contactMatch?: boolean;
  }>();
  const [confirmedDuplicate, setConfirmedDuplicate] = useState<string>();
  const reviewKey = (ids: string[], fingerprint: string) =>
    JSON.stringify([fingerprint, [...ids].sort()]);
  const archived = params.get("history") === "true" || !!definition;
  const workHistoryForm = !!definition?.formKey.match(/^provider\.work_history\.(add|update)$/);
  const catalogRequired =
    !!definition &&
    (definition.formKey === "provider.create" ||
      definition.formKey.startsWith("provider.category.") ||
      definition.formKey === "provider.category_assignment.assign" ||
      definition.formKey === "provider.category_assignment.restore");
  const categories = useQuery({
    queryKey: definition
      ? scope.key("category-command-source", session)
      : scope.key("provider-categories", "all"),
    enabled: !definition ? !target : catalogRequired,
    retry: false,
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
    retry: false,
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
        ?.filter(
          (item) =>
            !item.archivedAt &&
            !provider.data?.categories.some(
              (assignment) => assignment.id === item.id && !assignment.assignmentArchivedAt,
            ),
        )
        .map((item) => ({ id: item.id, label: item.displayName, revision: item.revision })) ?? [],
    categoryIds:
      categories.data
        ?.filter((item) => !item.archivedAt)
        .map((item) => ({ id: item.id, label: item.displayName, revision: item.revision })) ?? [],
  };
  if (definition) {
    if (!definition.formKey.startsWith("provider."))
      return <p role="alert">Unsupported Provider workflow.</p>;
    if (definition.sourceKind && !target)
      return <p role="alert">Select the owning Provider or category first.</p>;
    if (
      (catalogRequired && categories.isPending && !categories.isFetched) ||
      (target &&
        definition.sourceKind === "provider" &&
        definition.formKey !== "provider.designate" &&
        provider.isPending &&
        !provider.isFetched)
    )
      return <p role="status">Loading displayed record…</p>;
    const sourceError =
      (catalogRequired && definition.formKey !== "provider.create" ? categories.error : null) ??
      provider.error;
    const retrySource = sourceError && (
      <p role="alert">
        Could not load the provider form details.{" "}
        <button
          type="button"
          onClick={() => {
            if (categories.error) void categories.refetch();
            if (provider.error) void provider.refetch();
          }}
        >
          Retry form details
        </button>
      </p>
    );
    if (sourceError && !params.has("resume")) return retrySource;
    if (definition.sourceKind === "provider_category" && !category && !params.has("resume"))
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
    if (child && !selected && !params.has("resume"))
      return (
        <p role="alert">
          This child record is not visible in the selected Provider. Open history to select an
          archived record.
        </p>
      );
    const assignmentRestoreBlocked =
      definition.formKey === "provider.category_assignment.restore" &&
      !!record(selected).archivedAt;
    const initial: Record<string, unknown> =
      definition.formKey === "provider.create"
        ? {
            party: { partyKind: "organization" },
            selectionStatus: "neutral",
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
        {retrySource}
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
              ? (category?.revision ?? 0)
              : definition.formKey === "provider.designate"
                ? 0
                : (provider.data?.profile.revision ?? 0)
          }
          initial={initial}
          onDuplicateParty={
            definition.formKey === "provider.create"
              ? (payload, ids) => {
                  setDuplicateReview({
                    fingerprint: providerIdentityFingerprint(payload),
                    ids,
                    contactMatch: true,
                    message:
                      "These contact details match a saved person or business. Review the match before adding a separate contact.",
                  });
                  setConfirmedDuplicate(undefined);
                }
              : undefined
          }
          returnTo={
            definition.formKey.startsWith("provider.category.")
              ? "/settings/provider-categories"
              : target
                ? `/providers/${target}/details`
                : "/providers"
          }
          choices={choices}
          submitBlockedReason={(values) => {
            if (
              sourceError ||
              (provider.isEnabled && !provider.data) ||
              (catalogRequired && definition.formKey !== "provider.create" && !categories.data)
            )
              return "Reload the form details before saving a new change.";
            if (
              definition.formKey === "provider.create" &&
              categories.error &&
              Array.isArray(values.categoryIds) &&
              values.categoryIds.length
            )
              return "Retry the category list before saving the selected categories.";
            if (assignmentRestoreBlocked)
              return "Restore the catalog category before restoring this assignment.";
            if (definition.formKey === "provider.restore" && provider.data?.party.archivedAt)
              return "Restore this contact first.";
            if (
              definition.formKey === "provider.category_assignment.assign" &&
              values.categoryId &&
              !choices.categoryId?.some((item) => item.id === values.categoryId)
            )
              return "Choose an active category that is not already assigned.";
            return undefined;
          }}
          submitLabel={definition.formKey === "provider.create" ? "Add provider" : undefined}
          renderFields={
            definition.formKey === "provider.create"
              ? (values, locked, onChange, _expenseSetup, openIdentity) => (
                  <>
                    {categories.error && (
                      <p role="alert">
                        Categories are unavailable.{" "}
                        <button type="button" onClick={() => void categories.refetch()}>
                          Retry categories
                        </button>
                      </p>
                    )}
                    <ProviderCreateFields
                      schema={definition.schema}
                      values={values}
                      choices={choices}
                      disabled={locked}
                      onChange={onChange}
                      openIdentity={openIdentity}
                      duplicateReview={
                        duplicateReview?.fingerprint === providerIdentityFingerprint(values)
                          ? {
                              ...duplicateReview,
                              confirmed:
                                confirmedDuplicate ===
                                reviewKey(duplicateReview.ids, duplicateReview.fingerprint),
                              onConfirm: (confirmed) => {
                                setConfirmedDuplicate(
                                  confirmed
                                    ? reviewKey(duplicateReview.ids, duplicateReview.fingerprint)
                                    : undefined,
                                );
                                onChange({ ...values, confirmedNewParty: confirmed });
                              },
                            }
                          : undefined
                      }
                    />
                  </>
                )
              : ["provider.profile.patch", "provider.designate"].includes(definition.formKey)
                ? (values, locked, onChange) => (
                    <>
                      {definition.formKey === "provider.designate" && target && (
                        <ProviderIdentityContext partyId={target} />
                      )}
                      <ProviderProfileFields
                        schema={definition.schema}
                        values={values}
                        disabled={locked}
                        onChange={onChange}
                      />
                    </>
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
                          {definition.formKey === "provider.archive" && target && (
                            <ProviderEngagements partyId={target} />
                          )}
                          {["provider.restore", "provider.designate"].includes(
                            definition.formKey,
                          ) &&
                            target && <ProviderIdentityContext partyId={target} />}
                          {assignmentRestoreBlocked && (
                            <Link to="/settings/provider-categories">
                              Restore the catalog category in Settings
                            </Link>
                          )}
                          {workHistoryForm && (
                            <ProviderPropertyPicker
                              id={scalar(values.propertyId)}
                              disabled={locked}
                              onChange={(propertyId) => onChange({ ...values, propertyId })}
                            />
                          )}
                          {notice && (
                            <div className="space-archive-notice">
                              <p>{notice}</p>
                            </div>
                          )}
                          <Fields
                            schema={
                              workHistoryForm ||
                              definition.formKey === "provider.area.add" ||
                              definition.formKey === "provider.area.update"
                                ? {
                                    ...definition.schema,
                                    properties: Object.fromEntries(
                                      Object.entries(definition.schema.properties ?? {}).filter(
                                        ([key]) =>
                                          workHistoryForm
                                            ? key !== "propertyId"
                                            : key !== "countryCode",
                                      ),
                                    ),
                                  }
                                : definition.schema
                            }
                            fieldLabels={{ categoryId: "Category" }}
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
          reviewSource={
            definition.formKey.startsWith("provider.category_assignment.") && target
              ? async (values) => {
                  const latest = readResult(
                    await api.GET("/api/providers/{party_id}", {
                      params: { path: { party_id: target }, query: { includeArchived: true } },
                    }),
                  );
                  if (definition.formKey.endsWith(".archive"))
                    return { revision: latest.profile.revision, value: latest.profile };
                  const entries = (await categories.refetch()).data;
                  const selectedId = scalar(
                    values?.categoryId ??
                      latest.categories.find((item) => item.assignmentId === child)?.id,
                  );
                  const entry = entries?.find((item) => item.id === selectedId);
                  if (!entry || entry.archivedAt)
                    throw new Error(
                      "The selected category is unavailable. Choose an active category or restore it in Settings.",
                    );
                  return {
                    revision: latest.profile.revision,
                    value: { category: entry.displayName },
                    relatedRevisions: {
                      expectedCategoryRevision: entry.revision,
                    },
                  };
                }
              : undefined
          }
          checkSource={
            definition.formKey === "provider.create"
              ? async (values) => {
                  const idProblem = officialIdProblem(values.officialIds, false);
                  if (idProblem) throw new Error(idProblem);
                  const name = scalar(record(values.party).displayName).trim();
                  if (!name) return;
                  const folded = name.normalize("NFKC").toLowerCase();
                  const fingerprint = providerIdentityFingerprint(values);
                  const candidates: string[] =
                    duplicateReview?.contactMatch && duplicateReview.fingerprint === fingerprint
                      ? [...duplicateReview.ids]
                      : [];
                  let cursor: string | undefined;
                  do {
                    const existing = readResult(
                      await api.GET("/api/parties/selection", {
                        params: {
                          query: { search: name, includeArchived: true, cursor, limit: 50 },
                        },
                      }),
                    );
                    for (const item of existing.items)
                      if (item.displayName.trim().normalize("NFKC").toLowerCase() === folded)
                        candidates.push(item.id);
                    cursor = existing.nextCursor ?? undefined;
                  } while (cursor && candidates.length < 10);
                  if (!candidates.length) return;
                  const ids = [...new Set(candidates)].slice(0, 10);
                  if (
                    confirmedDuplicate === reviewKey(ids, fingerprint) &&
                    values.confirmedNewParty === true
                  )
                    return;
                  const message = duplicateReview?.contactMatch
                    ? duplicateReview.message
                    : `A contact named “${name}” is already recorded. Use an existing person or business, or confirm this is a separate contact.`;
                  setDuplicateReview({
                    fingerprint,
                    ids,
                    message,
                    contactMatch:
                      duplicateReview?.contactMatch && duplicateReview.fingerprint === fingerprint,
                  });
                  setConfirmedDuplicate(undefined);
                  throw new Error(message);
                }
              : definition.formKey === "provider.profile.patch"
                ? (values) => {
                    const idProblem = officialIdProblem(values.officialIds, false);
                    return idProblem ? Promise.reject(new Error(idProblem)) : Promise.resolve();
                  }
                : undefined
          }
        />
      </>
    );
  }
  if (target) {
    if (!provider.data || provider.error)
      return (
        <>
          <ParentBackLink to="/providers">← Back to Providers</ParentBackLink>
          {provider.error ? (
            <p role="alert">
              Provider details are unavailable.{" "}
              <button onClick={() => void provider.refetch()}>Retry provider</button>
            </p>
          ) : (
            <p role="status">Loading Provider…</p>
          )}
        </>
      );
    const item = provider.data;
    const active = !item.profile.archivedAt;
    const canEdit = active && scope.canWrite;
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
            {scope.canWrite && (
              <CommandLinks
                target={target}
                keys={
                  active ? ["provider.profile.patch", "provider.archive"] : ["provider.restore"]
                }
                labels={{
                  "provider.profile.patch": "Edit provider",
                  "provider.archive": "Archive provider",
                }}
                title="Provider actions"
                asButtons
                collapsible={false}
              />
            )}
            {canEdit && (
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
        {!scope.canWrite && <p role="status">This provider is read-only.</p>}
        <ProviderContacts partyId={item.party.id} />
        <History
          kind="provider_profile"
          id={item.party.id}
          snapshotFields={["selectionStatus", "selectionReason", "notes", "archivedAt"]}
        />
        <section className="context-section" aria-label="Provider follow-ups">
          <h3>Follow-ups</h3>
          <Link to={`/tasks?entityType=party&entityId=${item.party.id}`}>View provider tasks</Link>
          {" · "}
          <Link to={`/conversations?entityType=party&entityId=${item.party.id}`}>
            View provider conversations
          </Link>
        </section>
        <section
          id="provider-official-ids"
          className="context-section"
          aria-label="Official identification"
        >
          <header className="person-detail-section-heading">
            <h3>Official identification</h3>
            {canEdit && (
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
              setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
            }}
          />
          Show archived records
        </label>
        <section className="context-section">
          <header className="person-detail-section-heading">
            <h3>Categories</h3>
            {canEdit && (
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
              <History
                kind="provider_category_assignment"
                id={category.assignmentId}
                snapshotFields={["archivedAt", "archiveReason"]}
              />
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
              {category.archivedAt && (
                <p>
                  The catalog category is archived.{" "}
                  {scope.canWrite && (
                    <Link
                      id={`restore-catalog-${category.assignmentId}`}
                      data-restore-record-focus
                      to={`/providers?workflow=provider.category.restore&target=${category.id}`}
                    >
                      Restore catalog category
                    </Link>
                  )}
                </p>
              )}
              {canEdit && (
                <CommandLinks
                  asButtons
                  collapsible={false}
                  target={target}
                  child={category.assignmentId}
                  labels={{
                    "provider.category_assignment.restore": "Restore assignment",
                    "provider.category_assignment.archive": "Remove",
                  }}
                  keys={
                    category.assignmentArchivedAt
                      ? category.archivedAt
                        ? []
                        : ["provider.category_assignment.restore"]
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
            active={canEdit}
          />
          <ProviderChildren
            kind="area"
            title="Service areas"
            rows={item.serviceAreas}
            fields={["displayName", "countryCode"]}
            target={target}
            active={canEdit}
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
            active={canEdit}
          />
          <ProviderChildren
            kind="reputation_link"
            title="Reputation links"
            rows={item.reputationLinks}
            fields={["sourceKind", "sourceName", "url", "lastCheckedOn", "notes"]}
            target={target}
            active={canEdit}
          />
        </div>
        <section className="context-section" aria-label="Work history">
          <h3>Work history</h3>
          <ProviderEngagements partyId={item.party.id} />
          <WorkJournal id={target} provider />
          <ProviderChildren
            kind="work_history"
            title="Other work"
            rows={item.workHistory}
            fields={["performedOn", "summary", "propertyId", "outcomeNotes"]}
            target={target}
            active={canEdit}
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
          {scope.canWrite && (
            <CommandLinks
              keys={["provider.create"]}
              labels={{ "provider.create": "Add provider" }}
              title="Provider actions"
              asButtons
              collapsible={false}
            />
          )}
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
                    <ProviderCategoryCard category={category} canWrite={canManageCategories} />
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
              id={`provider-category-${action}-${category.id}`}
              data-restore-record-focus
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
      <History
        kind="provider_category"
        id={category.id}
        snapshotFields={[
          "displayName",
          "description",
          "displayOrder",
          "archivedAt",
          "archiveReason",
        ]}
      />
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
          id={`provider-contact-${partyId}`}
          data-restore-record-focus
          to={`/parties?identity=${partyId}`}
          state={{ returnTo: pathname + search }}
        >
          {scope.canWrite && !party.data?.archivedAt
            ? "Manage contact details"
            : "View shared contact"}
        </Link>
      </header>
      {party.isPending ? (
        <p role="status">Loading contact details…</p>
      ) : party.isError ? (
        <p role="alert">
          Contact details are unavailable.{" "}
          <button type="button" onClick={() => void party.refetch()}>
            Retry contact details
          </button>
        </p>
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
  target,
  active,
}: {
  kind: string;
  title: string;
  rows: { id: string; archivedAt: string | null }[];
  fields: string[];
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
            {propertyId && <ProviderPropertyName id={propertyId} />}
            {kind === "reference" && (
              <p>
                {scalar(record(row).email) && (
                  <a
                    href={`mailto:${encodeURIComponent(scalar(record(row).email)).replace("%40", "@")}`}
                  >
                    {scalar(record(row).email)}
                  </a>
                )}{" "}
                {scalar(record(row).phone) && (
                  <a href={`tel:${scalar(record(row).phone).replace(/[^+0-9]/g, "")}`}>
                    {scalar(record(row).phone)}
                  </a>
                )}
              </p>
            )}
            <ReadableFacts
              value={row}
              fields={[...fields, "archivedAt"].filter(
                (key) =>
                  !key.endsWith("Id") &&
                  ![
                    "displayName",
                    "summary",
                    "referenceName",
                    "sourceName",
                    "email",
                    "phone",
                  ].includes(key) &&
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
            <History
              kind={kind === "area" ? "provider_service_area" : `provider_${kind}`}
              id={row.id}
              snapshotFields={fields.filter((field) => !field.endsWith("Id")).concat("archivedAt")}
            />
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
  const location = useLocation();
  const navigationType = useNavigationType();
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [reset, setReset] = useState(0);
  const [lastPop, setLastPop] = useState(location.key);
  if (String(navigationType) === "POP" && lastPop !== location.key) setLastPop(location.key);
  const previous = params.getAll("previousCursor");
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
  const [moreOpened, setMoreOpened] = useState(false);
  const selectedPropertyId = params.get("propertyId") ?? "";
  const properties = useInfiniteQuery({
    queryKey: scope.key("provider-filter-properties"),
    enabled: moreOpened || Boolean(selectedPropertyId),
    retry: false,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ pageParam, signal }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "all", limit: 100, cursor: pageParam } },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const propertyOptions = properties.data?.pages.flatMap((page) => page.items) ?? [];
  const searchInputRef = useRef<HTMLInputElement>(null);
  const advancedCount =
    Number(!!archive && archive !== "active") +
    ["categoryState", "service", "serviceArea", "hasReference", "propertyId"].filter(
      (key) => !!params.get(key),
    ).length;
  const clearProviderFilters = () => {
    if (searchInputRef.current) searchInputRef.current.value = "";
    setParams({}, { replace: true, preventScrollReset: true, flushSync: true });
    setReset((value) => value + 1);
  };
  const removeProviderFilter = (key: string) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    next.delete("cursor");
    next.delete("previousCursor");
    setParams(next, { replace: true, preventScrollReset: true });
    setReset((value) => value + 1);
  };
  const providerChips: { key: string; label: string }[] = [];
  if (selection) {
    providerChips.push({
      key: "selectionStatus",
      label: `Preference: ${selection === "neutral" ? "No preference" : selection[0].toUpperCase() + selection.slice(1)}`,
    });
  }
  const categoryId = params.get("categoryId");
  if (categoryId) {
    const catName =
      categories.find((item) => item.id === categoryId)?.displayName ?? "Selected category";
    providerChips.push({ key: "categoryId", label: `Category: ${catName}` });
  }
  if (archive && archive !== "active") {
    providerChips.push({
      key: "archiveState",
      label: `Show: ${archive === "all" ? "Active and archived" : "Archived"}`,
    });
  }
  if (categoryState) {
    providerChips.push({
      key: "categoryState",
      label: categoryState === "categorized" ? "Has categories" : "No categories",
    });
  }
  if (params.get("service")) {
    providerChips.push({ key: "service", label: `Service: ${params.get("service")}` });
  }
  if (params.get("serviceArea")) {
    providerChips.push({ key: "serviceArea", label: `Area: ${params.get("serviceArea")}` });
  }
  if (params.get("hasReference")) {
    providerChips.push({ key: "hasReference", label: "Has references" });
  }
  if (selectedPropertyId) {
    const propName =
      propertyOptions.find((item) => item.id === selectedPropertyId)?.displayName ??
      "Selected property";
    providerChips.push({ key: "propertyId", label: `Property: ${propName}` });
  }
  return (
    <section aria-label="Provider directory">
      <DynamicFilterForm
        key={lastPop}
        className="provider-directory-filters"
        aria-label="Provider filters"
        onReset={(event) => {
          event.preventDefault();
          clearProviderFilters();
        }}
        onSubmit={(event) => {
          event.preventDefault();
          const data = new FormData(event.currentTarget);
          const next = new URLSearchParams();
          for (const [key, value] of data)
            if (typeof value === "string" && value) next.set(key, value);
          setParams(next, { replace: true, preventScrollReset: true });
        }}
      >
        <FilterBarSheet
          title="Filters"
          activeCount={(selection ? 1 : 0) + (params.get("categoryId") ? 1 : 0) + advancedCount}
          onBeforeClose={filterError}
          showClear={hasActiveFilters}
          onClear={clearProviderFilters}
          activeChips={
            providerChips.length > 0 ? (
              <>
                {providerChips.map((chip) => (
                  <FilterChip
                    key={chip.key}
                    label={chip.label}
                    onRemove={() => removeProviderFilter(chip.key)}
                  />
                ))}
              </>
            ) : undefined
          }
          primarySlot={
            <label>
              Search providers
              <input
                ref={searchInputRef}
                type="search"
                enterKeyHint="search"
                name="q"
                placeholder="Search by name"
                defaultValue={params.get("q") ?? ""}
                maxLength={240}
              />
            </label>
          }
        >
          <div className="ui-filter-reset-group" key={reset}>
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
                {params.get("categoryId") &&
                  !categories.some(
                    (item) => item.id === params.get("categoryId") && !item.archivedAt,
                  ) && (
                    <option value={params.get("categoryId")!}>
                      {categories.find((item) => item.id === params.get("categoryId"))
                        ?.displayName ?? "Unavailable category"}{" "}
                      (inactive)
                    </option>
                  )}
                {categories
                  .filter((category) => !category.archivedAt)
                  .map((category) => (
                    <option key={category.id} value={category.id}>
                      {category.displayName}
                    </option>
                  ))}
              </select>
            </label>
            <details
              className="provider-more-filters"
              onToggle={(event) => {
                if (event.currentTarget.open) setMoreOpened(true);
              }}
            >
              <summary>More filters{advancedCount ? ` (${advancedCount})` : ""}</summary>
              <div className="provider-filter-details">
                <div>
                  <label>
                    Property
                    <select
                      key={`${selectedPropertyId}:${propertyOptions.length}`}
                      name="propertyId"
                      aria-busy={properties.isFetching}
                      defaultValue={selectedPropertyId}
                    >
                      <option value="">All properties</option>
                      {selectedPropertyId &&
                        !propertyOptions.some((item) => item.id === selectedPropertyId) && (
                          <option value={selectedPropertyId}>Selected property</option>
                        )}
                      {propertyOptions.map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.displayName}
                          {item.status === "archived" ? " · Archived" : ""}
                        </option>
                      ))}
                    </select>
                  </label>
                  {properties.hasNextPage && (
                    <button
                      type="button"
                      disabled={properties.isFetchingNextPage}
                      onClick={() => void properties.fetchNextPage()}
                    >
                      Load more properties
                    </button>
                  )}
                  {properties.isError && (
                    <p role="alert">
                      {properties.isFetchNextPageError
                        ? "Some property choices could not be loaded."
                        : "Property choices are unavailable."}{" "}
                      <button
                        type="button"
                        onClick={() =>
                          void (properties.isFetchNextPageError
                            ? properties.fetchNextPage()
                            : properties.refetch())
                        }
                      >
                        Retry loading properties
                      </button>
                    </p>
                  )}
                </div>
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
                  <input
                    name="service"
                    defaultValue={params.get("service") ?? ""}
                    maxLength={160}
                  />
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
            {hasActiveFilters && (
              <button type="reset" className="provider-clear-filters ui-filter-inline-clear">
                Clear filters
              </button>
            )}
          </div>
        </FilterBarSheet>
        {params.has("propertyId") && (
          <p className="provider-filter-hint">
            Limited to providers with manually recorded other work for the selected property. Clear
            filters to see other providers.
          </p>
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
              next.delete("previousCursor");
              setParams(next, { replace: true, preventScrollReset: true });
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
              {result.data.items.length} {result.data.items.length === 1 ? "provider" : "providers"}{" "}
              on this page
            </p>
          )}
          {result.data.items.length === 0 && (
            <div className="provider-directory-empty">
              {!hasActiveFilters ? (
                <>
                  <h3>No providers yet</h3>
                  {scope.canWrite && (
                    <p>
                      <Link to="/providers?workflow=provider.create">Add a provider</Link> to get
                      started.
                    </p>
                  )}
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
                  id={`provider-card-${item.party.id}`}
                  data-restore-record-focus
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
                  const prior = previous.at(-1);
                  if (prior) next.set("cursor", prior);
                  else next.delete("cursor");
                  next.delete("previousCursor");
                  for (const page of previous.slice(0, -1)) next.append("previousCursor", page);
                  setParams(next, { preventScrollReset: true });
                }}
              >
                Previous providers
              </button>
            )}
            {result.data.nextCursor && (
              <button
                onClick={() => {
                  const next = new URLSearchParams(params);
                  next.append("previousCursor", params.get("cursor") ?? "");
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

function useProviderProperty(id: string) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("provider-work-property", id),
    enabled: !!id,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: id } },
        }),
      ),
  });
}

function ProviderPropertyName({ id }: { id: string }) {
  const result = useProviderProperty(id);
  return (
    <p className="record-detail-note">
      {result.data ? (
        <Link to={`/properties/${id}/overview`}>{result.data.displayName}</Link>
      ) : result.error ? (
        <>
          Property unavailable.{" "}
          <button type="button" onClick={() => void result.refetch()}>
            Retry property
          </button>
        </>
      ) : (
        "Loading property…"
      )}
    </p>
  );
}

function ProviderPropertyPicker({
  id,
  disabled,
  onChange,
}: {
  id: string;
  disabled: boolean;
  onChange: (id: string | null) => void;
}) {
  const { scope } = useWorkspace();
  const selected = useProviderProperty(id);
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState<string>();
  const results = useQuery({
    queryKey: scope.key("provider-work-property-search", search, cursor),
    enabled: !!search.trim(),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { q: search.trim(), status: "all", cursor, limit: 15 } },
        }),
      ),
  });
  return (
    <div>
      {id && (
        <p>
          Property: {selected.data?.displayName ?? (selected.error ? "Unavailable" : "Loading…")}{" "}
          <button type="button" disabled={disabled} onClick={() => onChange(null)}>
            Remove property
          </button>
          {selected.error && (
            <button type="button" onClick={() => void selected.refetch()}>
              Retry selected property
            </button>
          )}
        </p>
      )}
      <label>
        Find a property by name (optional)
        <input
          type="search"
          enterKeyHint="search"
          value={search}
          disabled={disabled}
          onChange={(event) => {
            setSearch(event.target.value);
            setCursor(undefined);
          }}
        />
      </label>
      {search.trim() && results.isPending && <p role="status">Finding properties…</p>}
      {results.error && (
        <p role="alert">
          Properties are unavailable.{" "}
          <button type="button" onClick={() => void results.refetch()}>
            Retry properties
          </button>
        </p>
      )}
      {results.data?.items.length === 0 && <p>No matching properties.</p>}
      {results.data?.items.map((property) => (
        <button
          type="button"
          key={property.id}
          disabled={disabled}
          onClick={() => {
            onChange(property.id);
            setSearch("");
            setCursor(undefined);
          }}
        >
          {property.displayName}
          {property.status === "archived" ? " · Archived" : ""}
        </button>
      ))}
      {cursor && (
        <button type="button" onClick={() => setCursor(undefined)}>
          First properties
        </button>
      )}
      {results.data?.nextCursor && (
        <button type="button" onClick={() => setCursor(results.data?.nextCursor ?? undefined)}>
          Next properties
        </button>
      )}
    </div>
  );
}

function ProviderEngagements({ partyId }: { partyId: string }) {
  const { scope } = useWorkspace();
  const [cursor, setCursor] = useState<string>();
  const result = useQuery({
    queryKey: scope.key("provider-current-engagements", partyId, cursor),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues", {
          signal,
          params: {
            query: { providerPartyId: partyId, hasCurrentAssignment: true, pageSize: 10, cursor },
          },
        }),
      ),
  });
  return (
    <section aria-label="Current Maintenance assignments">
      <h4>Current Maintenance assignments</h4>
      {result.isPending && <p role="status">Loading assignments…</p>}
      {result.error && (
        <p role="alert">
          Current assignments are unavailable.{" "}
          <button type="button" onClick={() => void result.refetch()}>
            Retry assignments
          </button>
        </p>
      )}
      {result.data?.items.length === 0 && <p>No current assignments.</p>}
      {!!result.data?.items.length && (
        <>
          <p>
            Existing assignments stay in place if you archive this provider. Open the issue to end
            or reassign the work.
          </p>
          <ul>
            {result.data.items.map((item) => (
              <li key={item.id}>
                <Link
                  id={`provider-engagement-${partyId}-${item.id}`}
                  data-restore-record-focus
                  to={`/maintenance?record=issue&id=${item.id}`}
                >
                  {item.summary}
                </Link>
              </li>
            ))}
          </ul>
        </>
      )}
      {cursor && (
        <button type="button" onClick={() => setCursor(undefined)}>
          First assignments
        </button>
      )}
      {result.data?.nextCursor && (
        <button type="button" onClick={() => setCursor(result.data?.nextCursor ?? undefined)}>
          Next assignments
        </button>
      )}
    </section>
  );
}

function ProviderIdentityContext({ partyId }: { partyId: string }) {
  const { scope } = useWorkspace();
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
  if (!party.data) return null;
  return (
    <p>
      <strong>{party.data.displayName}</strong>
      {party.data.archivedAt && (
        <>
          {" "}
          Restore this contact before restoring its provider role.{" "}
          <Link to={`/parties?identity=${partyId}`}>View archived contact</Link>
        </>
      )}
    </p>
  );
}
