import { useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { useLocation, useSearchParams } from "react-router-dom";
import { formatDate } from "../shared/presentation";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { record, workflows, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLoader } from "./command";
import { Fields, type Choices } from "./fields";
import { officialIdProblem } from "./official-id-fields";
import { OwnerContactFields } from "./owner-contact-fields";
import { useSaveCompletion } from "./saved-command";
import { readResult } from "./reads";
import { ContactList, IdentityDetail } from "./identity-detail";
import { tenantNameWarning } from "./tenant-create";
import { TenantDirectory } from "./tenant-directory";

export function TenantCreateFields({
  schema,
  values,
  onChange,
  disabled,
  duplicateWarning,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
  duplicateWarning?: string;
}) {
  function fields(keys: string[], requiredKeys: string[] = []) {
    return (
      <Fields
        schema={{
          ...schema,
          required: [...new Set([...(schema.required ?? []), ...requiredKeys])],
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={values}
        onChange={(next) =>
          onChange(
            keys.includes("displayName")
              ? { ...record(next), confirmedNewParty: false }
              : record(next),
          )
        }
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Tenant identity">
        <h3>Identity</h3>
        <div className="tidy-form-grid">{fields(["displayName", "partyKind"])}</div>
      </section>
      <section className="tidy-form-section" aria-label="Contact details">
        <OwnerContactFields
          value={values.contacts}
          disabled={disabled}
          onChange={(contacts) => onChange({ ...values, contacts, confirmedNewParty: false })}
        />
      </section>
      <section className="tidy-form-section" aria-label="Official identification">
        {fields(["officialIds"], ["officialIds"])}
      </section>
      <section className="tidy-form-section" aria-label="Notes and preferences">
        <h3>Notes &amp; preferences</h3>
        {fields(["notes", "doNotContact"])}
      </section>
      {(duplicateWarning || values.confirmedNewParty === true) && (
        <section className="tidy-form-section" role="alert" aria-label="Possible duplicate">
          {duplicateWarning && <p>{duplicateWarning}</p>}
          {fields(["confirmedNewParty"])}
        </section>
      )}
    </div>
  );
}

function TenantProfileFields({
  schema,
  values,
  onChange,
  choices,
  disabled,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  choices: Choices;
  disabled: boolean;
}) {
  function fields(keys: string[], requiredKeys: string[] = []) {
    return (
      <Fields
        schema={{
          ...schema,
          required: [...new Set([...(schema.required ?? []), ...requiredKeys])],
          properties: Object.fromEntries(
            keys
              .filter((key) => schema.properties?.[key])
              .map((key) => [key, schema.properties![key]]),
          ),
        }}
        value={values}
        onChange={(next) => onChange(record(next))}
        choices={choices}
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }
  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Official identification">
        {fields(["officialIds"], ["officialIds"])}
      </section>
      <section className="tidy-form-section" aria-label="Tenant preferences">
        <h3>Preferences &amp; notes</h3>
        <div className="tidy-form-grid">{fields(["preferredContactMethodId", "doNotContact"])}</div>
        {fields(["notes"])}
      </section>
    </div>
  );
}

export function IdentityWorkspace() {
  const { completed, onSaved } = useSaveCompletion();
  const routeLocation = useLocation();
  const [params] = useSearchParams();
  const [duplicateWarning, setDuplicateWarning] = useState<string>();
  const id = params.get("identity"),
    definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? id ?? undefined,
    child = params.get("child") ?? undefined;
  const { scope } = useWorkspace();
  const [session] = useState(() => crypto.randomUUID());
  const sourceId = definition?.sourceKind ? target : id;
  const party = useQuery({
    queryKey: definition
      ? scope.key("identity-command-source", session, sourceId)
      : scope.key("identity-record", sourceId),
    staleTime: definition ? Infinity : 0,
    refetchOnWindowFocus: !definition,
    enabled: !!sourceId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: sourceId! } },
        }),
      ),
  });
  const contacts = useQuery({
    queryKey: scope.key("identity-record", sourceId),
    enabled: !!sourceId && definition?.formKey === "party.contact.add",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: sourceId! } },
        }),
      ),
  });
  const tenant = useQuery({
    queryKey: definition
      ? scope.key("tenant-command-source", session, sourceId)
      : scope.key("tenant-record", sourceId),
    staleTime: definition ? Infinity : 0,
    refetchOnWindowFocus: !definition,
    enabled:
      !!sourceId &&
      ((!!party.data &&
        !definition &&
        (party.data.activeRoles?.includes("tenant") || routeLocation.pathname === "/tenants")) ||
        (!!definition?.formKey.startsWith("tenant.") && definition.formKey !== "tenant.designate")),
    queryFn: async ({ signal }) => {
      const response = await api.GET("/api/tenants/{party_id}", {
        signal,
        params: { path: { party_id: sourceId! } },
      });
      if (response.response.status === 404) return null;
      return readResult(response);
    },
  });
  const archiveReadiness = useQuery({
    queryKey: scope.key("tenant-archive-readiness", sourceId),
    enabled: !!sourceId && definition?.formKey === "tenant.archive",
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/tenants/{party_id}/archive-readiness", {
          signal,
          params: { path: { party_id: sourceId! } },
        }),
      ),
  });
  const archiveBlockers = archiveReadiness.data?.leaseParticipation ?? [];
  if (definition && !/^(party|tenant)\./.test(definition.formKey))
    return <p role="alert">Unsupported identity workflow.</p>;
  if (sourceId && party.isPending) return <p role="status">Loading identity…</p>;
  if (party.error) return <p role="alert">{party.error.message}</p>;
  if (definition) {
    if (definition.sourceKind && !target) return <p role="alert">Select an identity first.</p>;
    if (definition.sourceKind === "tenant" && definition.formKey !== "tenant.designate") {
      if (tenant.isPending) return <p role="status">Loading tenant preferences…</p>;
      if (tenant.error) return <p role="alert">{tenant.error.message}</p>;
    }
    const contact = party.data?.contactMethods?.find((item) => item.id === child);
    if (child && !contact)
      return <p role="alert">This contact does not belong to the selected identity.</p>;
    const revision =
      definition.formKey === "tenant.designate"
        ? 0
        : definition.sourceKind === "tenant"
          ? (tenant.data?.profile.revision ?? 0)
          : (party.data?.revision ?? 0);
    const initial: Record<string, unknown> =
      definition.formKey === "tenant.create"
        ? { partyKind: "individual", officialIds: [{ issuingCountry: "US" }] }
        : definition.formKey.endsWith(".create")
          ? { partyKind: "individual" }
          : definition.formKey === "party.patch"
            ? { displayName: party.data?.displayName }
            : definition.formKey === "party.contact.add"
              ? { methodKind: "email" }
              : definition.formKey === "party.contact.update"
                ? {
                    methodKind: contact?.methodKind,
                    value: contact?.displayValue,
                    extension: contact?.extension ?? "",
                    label: contact?.label ?? "",
                    isPrimary: params.get("setPrimary") === "true" || contact?.isPrimary,
                  }
                : definition.formKey === "tenant.profile.patch"
                  ? {
                      notes: tenant.data?.profile.notes,
                      doNotContact: tenant.data?.profile.doNotContact,
                      preferredContactMethodId: tenant.data?.profile.preferredContactMethodId,
                      officialIds: tenant.data?.profile.officialIds ?? [],
                    }
                  : {};
    if (definition.formKey === "party.contact.archive") {
      initial.referenceResolutions =
        party.data && child && tenant.data && tenant.data.profile.preferredContactMethodId === child
          ? [
              {
                role: "tenant",
                roleRecordId: party.data.id,
                expectedTenantRevision: tenant.data.profile.revision,
                clear: false,
              },
            ]
          : [];
    }
    const editingName = definition.formKey === "party.patch";
    const addingContact = definition.formKey === "party.contact.add";
    const editingContact = definition.formKey === "party.contact.update";
    const removingContact = definition.formKey === "party.contact.archive";
    const restoringContact = definition.formKey === "party.contact.restore";
    const archivingParty = definition.formKey === "party.archive";
    const restoringParty = definition.formKey === "party.restore";
    const editingTenantProfile = definition.formKey === "tenant.profile.patch";
    const archivingTenant = definition.formKey === "tenant.archive";
    const restoringTenant = definition.formKey === "tenant.restore";
    const designatingTenant = definition.formKey === "tenant.designate";
    const personEdit =
      editingName ||
      addingContact ||
      editingContact ||
      removingContact ||
      restoringContact ||
      archivingParty ||
      restoringParty ||
      editingTenantProfile ||
      archivingTenant ||
      restoringTenant ||
      designatingTenant;
    const ownerContext = routeLocation.pathname === "/owners";
    const makingPrimary = editingContact && params.get("setPrimary") === "true";
    const commandDefinition =
      ownerContext && archivingParty
        ? { ...definition, title: "Archive owner" }
        : ownerContext && restoringParty
          ? { ...definition, title: "Restore owner" }
          : definition;
    const state = record(routeLocation.state);
    const returnToState =
      typeof state.returnTo === "string" &&
      state.returnTo.startsWith("/") &&
      !state.returnTo.startsWith("//")
        ? state.returnTo
        : undefined;
    const backPath =
      returnToState ??
      (ownerContext
        ? `/owners/${party.data?.id ?? ""}/overview`
        : routeLocation.pathname === "/tenants" || party.data?.activeRoles?.includes("tenant")
          ? `/tenants?identity=${party.data?.id ?? ""}`
          : party.data?.activeRoles?.includes("client_owner")
            ? `/owners/${party.data.id}/overview`
            : `/parties?identity=${party.data?.id ?? ""}`);
    const choices: Choices = {
      preferredContactMethodId:
        party.data?.contactMethods
          ?.filter((item) => item.status === "active")
          .map((item) => ({
            id: item.id,
            label: `${item.methodKind}: ${item.displayValue}`,
          })) ?? [],
      replacementContactMethodId:
        party.data?.contactMethods
          ?.filter((item) => item.status === "active" && item.id !== child)
          .map((item) => ({ id: item.id, label: item.displayValue })) ?? [],
    };
    return (
      <div className={personEdit ? "person-edit-command" : undefined}>
        {!completed && personEdit && party.data && (
          <>
            <ParentBackLink to={backPath}>← Back to {party.data.displayName}</ParentBackLink>
            <p className="person-edit-context">
              {addingContact
                ? "Adding contact details for "
                : editingContact
                  ? "Editing contact details for "
                  : removingContact
                    ? "Removing contact details for "
                    : restoringContact
                      ? "Restoring contact details for "
                      : archivingParty
                        ? ownerContext
                          ? "Archiving owner "
                          : "Archiving "
                        : restoringParty
                          ? ownerContext
                            ? "Restoring owner "
                            : "Restoring "
                          : editingTenantProfile
                            ? "Editing tenant profile for "
                            : archivingTenant
                              ? "Archiving tenant profile for "
                              : restoringTenant
                                ? "Restoring tenant profile for "
                                : designatingTenant
                                  ? "Adding tenant role for "
                                  : "Changing the name for "}
              <strong>{party.data.displayName}</strong>
            </p>
            {(editingContact || removingContact || restoringContact) && contact && (
              <p>{contact.displayValue}</p>
            )}
            {archivingParty && (
              <div className="space-archive-notice">
                <p>
                  {ownerContext
                    ? "Archiving hides this owner from active owner directories while retaining all ownership, report, and communication history."
                    : "Archiving hides this person or organization from active directories while retaining all ownership, lease, communication, and financial history."}
                </p>
              </div>
            )}
            {restoringParty && (
              <div className="space-archive-notice">
                <p>
                  {ownerContext
                    ? "Restoring makes this identity active. Find their prior properties under Former or All ownership."
                    : "Restoring returns this person or organization to active directories with their existing history intact."}
                </p>
              </div>
            )}
            {archivingTenant && (
              <div className="space-archive-notice">
                <p>
                  Archiving removes the tenant role from active tenant searches. The shared
                  identity, leases, payments, and communication history remain available.
                </p>
                {archiveReadiness.isPending && <p role="status">Checking lease participation…</p>}
                {archiveReadiness.isError && (
                  <p role="alert">
                    Could not check lease participation.{" "}
                    <button type="button" onClick={() => void archiveReadiness.refetch()}>
                      Retry lease check
                    </button>
                  </p>
                )}
                {archiveBlockers.length > 0 && (
                  <>
                    <p>
                      This tenant has current or scheduled lease participation. Review it before
                      archiving.
                    </p>
                    <ul>
                      {archiveBlockers.map((item) => (
                        <li key={item.participantId}>
                          {item.status === "current" ? "Current" : "Scheduled"} participation from{" "}
                          {formatDate(item.startsOn)}{" "}
                          {[item.propertyName, item.rentalName].filter(Boolean).join(" · ")}{" "}
                          <Link
                            to={`/leases/${item.leaseId}#lease-participant-${item.participantId}`}
                          >
                            View lease participation
                          </Link>
                        </li>
                      ))}
                    </ul>
                  </>
                )}
              </div>
            )}
            {restoringTenant && (
              <div className="space-archive-notice">
                <p>
                  Restoring returns this tenant to active tenant searches with their existing
                  profile and lease history intact.
                </p>
              </div>
            )}
          </>
        )}
        <CommandLoader
          onSaved={onSaved}
          definition={commandDefinition}
          showParentLink={!(personEdit && party.data)}
          submitLabel={makingPrimary ? "Make primary" : undefined}
          submitBlockedReason={
            archivingTenant
              ? () =>
                  archiveReadiness.isFetching || !archiveReadiness.isSuccess
                    ? "Check lease participation before archiving."
                    : archiveBlockers.length
                      ? "Review current or scheduled lease participation before archiving."
                      : undefined
              : archivingParty
                ? () =>
                    party.data?.activeRoles?.length
                      ? `Archive active roles (${party.data.activeRoles.map((role) => role.replaceAll("_", " ")).join(", ")}) before archiving this contact.`
                      : undefined
                : undefined
          }
          sourceId={target}
          onDuplicateParty={
            definition.formKey === "tenant.create"
              ? () =>
                  setDuplicateWarning(
                    "A name or contact matches an existing person. Confirm only if this is a separate tenant.",
                  )
              : undefined
          }
          childId={child}
          revision={revision}
          initial={initial}
          returnTo={returnToState ?? (party.data ? backPath : undefined)}
          choices={choices}
          renderFields={
            definition.formKey === "tenant.create"
              ? (values, locked, onChange) => (
                  <TenantCreateFields
                    schema={definition.schema}
                    values={values}
                    disabled={locked}
                    onChange={onChange}
                    duplicateWarning={duplicateWarning}
                  />
                )
              : definition.formKey === "tenant.profile.patch"
                ? (values, locked, onChange) => (
                    <TenantProfileFields
                      schema={definition.schema}
                      values={values}
                      choices={choices}
                      disabled={locked}
                      onChange={onChange}
                    />
                  )
                : definition.formKey === "party.contact.archive"
                  ? (values, locked, onChange) => (
                      <Fields
                        schema={definition.schema}
                        value={values}
                        choices={choices}
                        disabled={locked}
                        onChange={(next) => {
                          const updated = record(next);
                          const resolutions = Array.isArray(updated.referenceResolutions)
                            ? updated.referenceResolutions.map((entry) => {
                                const item = record(entry);
                                if (
                                  item.role === "tenant" &&
                                  item.expectedTenantRevision === undefined &&
                                  tenant.data?.profile.revision !== undefined
                                ) {
                                  return {
                                    ...item,
                                    expectedTenantRevision: tenant.data.profile.revision,
                                  };
                                }
                                return item;
                              })
                            : updated.referenceResolutions;
                          onChange({ ...updated, referenceResolutions: resolutions });
                        }}
                      />
                    )
                  : undefined
          }
          checkSource={
            definition.formKey === "tenant.create"
              ? async (values) => {
                  const idProblem = officialIdProblem(values.officialIds);
                  if (idProblem) throw new Error(idProblem);
                  const warning = await tenantNameWarning(values);
                  setDuplicateWarning(warning);
                  if (warning) throw new Error(warning);
                }
              : definition.formKey === "tenant.profile.patch"
                ? (values) => {
                    const idProblem = officialIdProblem(values.officialIds);
                    return idProblem ? Promise.reject(new Error(idProblem)) : Promise.resolve();
                  }
                : undefined
          }
        />
        {!completed && addingContact && party.data && (
          <>
            {contacts.error && <p role="alert">{contacts.error.message}</p>}
            <ContactList party={contacts.data ?? party.data} />
          </>
        )}
      </div>
    );
  }
  if (id && party.data)
    return (
      <IdentityDetail
        party={party.data}
        tenant={tenant.data}
        tenantLoading={tenant.isFetching}
        tenantError={tenant.error?.message}
      />
    );
  return <TenantDirectory />;
}
