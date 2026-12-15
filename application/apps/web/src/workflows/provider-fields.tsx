import { useEffect, useId, useRef, useState } from "react";
import { record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { Fields, label, type Choices } from "./fields";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";
import { OwnerContactFields } from "./owner-contact-fields";

const SELECTION_STATUSES = [
  ["neutral", "No preference"],
  ["preferred", "Preferred"],
  ["avoid", "Avoid"],
] as const;

export function ProviderCreateFields({
  schema,
  values,
  choices,
  onChange,
  disabled,
  duplicateReview,
  openIdentity,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  choices: Choices;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
  duplicateReview?: {
    ids: string[];
    message: string;
    confirmed: boolean;
    onConfirm: (confirmed: boolean) => void;
  };
  openIdentity: (to: string) => void;
}) {
  const id = useId();
  const party = record(values.party);
  const partyKind = scalar(party.partyKind, "organization");
  const selectionStatus = scalar(values.selectionStatus, "neutral");
  const selectedCategories = Array.isArray(values.categoryIds)
    ? values.categoryIds.map(String)
    : [];
  const categoryOptions = choices.categoryIds ?? [];
  const showReason = selectionStatus !== "neutral" || Boolean(scalar(values.selectionReason));

  function updateParty(patch: Record<string, unknown>) {
    onChange({
      ...values,
      confirmedNewParty: undefined,
      party: { ...party, ...patch },
    });
  }

  function toggleCategory(categoryId: string, checked: boolean) {
    const next = checked
      ? [...new Set([...selectedCategories, categoryId])]
      : selectedCategories.filter((item) => item !== categoryId);
    onChange({ ...values, categoryIds: next });
  }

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
        disabled={disabled}
        showChangeControls={false}
      />
    );
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Provider identity">
        <h3>Identity</h3>
        <ProviderIdentityPicker
          name={scalar(party.displayName)}
          openIdentity={openIdentity}
          disabled={disabled}
        />
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-name`}>
            Display name (required)
            <input
              id={`${id}-name`}
              name="displayName"
              required
              maxLength={240}
              disabled={disabled}
              value={scalar(party.displayName)}
              onChange={(event) => updateParty({ displayName: event.target.value })}
            />
          </label>
          <label htmlFor={`${id}-kind`}>
            Provider type
            <select
              id={`${id}-kind`}
              name="partyKind"
              disabled={disabled}
              value={partyKind}
              onChange={(event) => updateParty({ partyKind: event.target.value })}
            >
              <option value="organization">Business</option>
              <option value="individual">Individual</option>
            </select>
          </label>
        </div>
      </section>

      <section className="tidy-form-section" aria-label="Categories and preference">
        <h3>Categories &amp; preference</h3>
        {categoryOptions.length > 0 && (
          <fieldset disabled={disabled}>
            <legend>Categories (optional)</legend>
            <div className="tidy-form-grid">
              {categoryOptions.map((category) => (
                <label key={category.id}>
                  <input
                    type="checkbox"
                    checked={selectedCategories.includes(category.id)}
                    onChange={(event) => toggleCategory(category.id, event.target.checked)}
                  />{" "}
                  {category.label}
                </label>
              ))}
            </div>
          </fieldset>
        )}
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-pref`}>
            Provider preference
            <select
              id={`${id}-pref`}
              name="selectionStatus"
              disabled={disabled}
              value={selectionStatus}
              onChange={(event) => onChange({ ...values, selectionStatus: event.target.value })}
            >
              {SELECTION_STATUSES.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {showReason && (
            <label htmlFor={`${id}-reason`}>
              Preference reason
              <input
                id={`${id}-reason`}
                name="selectionReason"
                disabled={disabled}
                maxLength={1000}
                value={scalar(values.selectionReason)}
                onChange={(event) =>
                  onChange({ ...values, selectionReason: event.target.value || undefined })
                }
              />
            </label>
          )}
        </div>
        <label htmlFor={`${id}-notes`}>
          Notes (optional)
          <textarea
            id={`${id}-notes`}
            name="notes"
            rows={3}
            disabled={disabled}
            maxLength={4000}
            value={scalar(values.notes)}
            onChange={(event) => onChange({ ...values, notes: event.target.value || undefined })}
          />
        </label>
      </section>

      <section className="tidy-form-section" aria-label="Contact details">
        <OwnerContactFields
          value={values.contacts}
          disabled={disabled}
          onChange={(contacts) => onChange({ ...values, contacts })}
        />
      </section>

      <section className="tidy-form-section" aria-label="Official identification">
        <p>Add an ID when you’re ready to assign this provider maintenance work.</p>
        {fields(["officialIds"])}
      </section>

      {duplicateReview && (
        <section className="tidy-form-section" aria-label="Duplicate confirmation">
          <p>{duplicateReview.message}</p>
          <ProviderIdentityPicker
            name={scalar(party.displayName)}
            openIdentity={openIdentity}
            disabled={disabled}
            candidateIds={duplicateReview.ids}
          />
          <label>
            <input
              type="checkbox"
              disabled={disabled}
              checked={duplicateReview.confirmed}
              onChange={(event) => duplicateReview.onConfirm(event.target.checked)}
            />{" "}
            Confirm this is a new provider (not a duplicate)
          </label>
        </section>
      )}
    </div>
  );
}

export function ProviderProfileFields({
  schema,
  values,
  onChange,
  disabled,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  onChange: (value: Record<string, unknown>) => void;
  disabled: boolean;
}) {
  const id = useId();
  const officialIds = useRef<HTMLElement>(null);
  useEffect(() => {
    if (window.location.hash === "#provider-official-ids") officialIds.current?.focus();
  }, []);
  const selectionStatus = scalar(values.selectionStatus, "neutral");
  const showReason = selectionStatus !== "neutral" || Boolean(scalar(values.selectionReason));

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Preference and notes">
        <h3>Preference &amp; notes</h3>
        <div className="tidy-form-grid">
          <label htmlFor={`${id}-pref`}>
            Provider preference
            <select
              id={`${id}-pref`}
              name="selectionStatus"
              disabled={disabled}
              value={selectionStatus}
              onChange={(event) => onChange({ ...values, selectionStatus: event.target.value })}
            >
              {SELECTION_STATUSES.map(([key, label]) => (
                <option key={key} value={key}>
                  {label}
                </option>
              ))}
            </select>
          </label>
          {showReason && (
            <label htmlFor={`${id}-reason`}>
              Preference reason
              <input
                id={`${id}-reason`}
                name="selectionReason"
                disabled={disabled}
                maxLength={1000}
                value={scalar(values.selectionReason)}
                onChange={(event) =>
                  onChange({ ...values, selectionReason: event.target.value || null })
                }
              />
            </label>
          )}
        </div>
        <label htmlFor={`${id}-notes`}>
          Notes (optional)
          <textarea
            id={`${id}-notes`}
            name="notes"
            rows={3}
            disabled={disabled}
            maxLength={4000}
            value={scalar(values.notes)}
            onChange={(event) => onChange({ ...values, notes: event.target.value || null })}
          />
        </label>
      </section>

      <section
        ref={officialIds}
        tabIndex={-1}
        id="provider-official-ids"
        className="tidy-form-section"
        aria-label="Official identification"
      >
        <Fields
          schema={{
            ...schema,
            properties: schema.properties?.officialIds
              ? { officialIds: schema.properties.officialIds }
              : {},
          }}
          value={values}
          onChange={(next) => onChange(record(next))}
          disabled={disabled}
          showChangeControls={false}
        />
      </section>
    </div>
  );
}

export function providerIdentityFingerprint(values: Record<string, unknown>) {
  const party = record(values.party);
  return JSON.stringify([
    scalar(party.displayName).trim().normalize("NFKC").toLowerCase(),
    scalar(party.partyKind),
    (Array.isArray(values.contacts) ? values.contacts.map(record) : [])
      .map((contact) => [scalar(contact.methodKind), scalar(contact.value).trim()])
      .filter(([, value]) => !!value),
  ]);
}

function ProviderIdentityPicker({
  name,
  openIdentity,
  disabled,
  candidateIds,
}: {
  name: string;
  candidateIds?: string[];
  openIdentity: (to: string) => void;
  disabled: boolean;
}) {
  const { scope } = useWorkspace();
  const [open, setOpen] = useState(false);
  const [search, setSearch] = useState("");
  const [cursor, setCursor] = useState<string>();
  const query = useQuery({
    queryKey: scope.key("provider-existing-identities", search, cursor, candidateIds),
    enabled: open && (!!search.trim() || !!candidateIds?.length),
    retry: false,
    queryFn: async ({ signal }) => {
      const page =
        candidateIds?.length && !search.trim()
          ? { items: candidateIds.map((id) => ({ id })), nextCursor: null }
          : readResult(
              await api.GET("/api/parties/selection", {
                signal,
                params: {
                  query: { search: search.trim(), cursor, includeArchived: true, limit: 10 },
                },
              }),
            );
      return {
        nextCursor: page.nextCursor,
        items: await Promise.all(
          page.items.map(async (item) => {
            const identity = readResult(
              await api.GET("/api/parties/{party_id}", {
                signal,
                params: { path: { party_id: item.id } },
              }),
            );
            const hasProviderRole = identity.activeRoles?.includes("provider");
            const provider = hasProviderRole
              ? await api.GET("/api/providers/{party_id}", {
                  signal,
                  params: { path: { party_id: item.id } },
                })
              : undefined;
            return {
              identity,
              profile:
                !provider || provider.response.status === 404
                  ? undefined
                  : readResult(provider).profile,
            };
          }),
        ),
      };
    },
  });
  return (
    <details
      onToggle={(event) => {
        const next = event.currentTarget.open;
        if (next && !search && !candidateIds?.length) setSearch(name.trim());
        setOpen(next);
      }}
    >
      <summary>
        {candidateIds?.length ? "Review matching contacts" : "Use an existing person or business"}
      </summary>
      <label>
        Find a person or business by name
        <input
          type="search"
          value={search}
          disabled={disabled}
          onChange={(event) => {
            setSearch(event.target.value);
            setCursor(undefined);
          }}
        />
      </label>
      {open && (search || candidateIds?.length) && query.isPending && (
        <p role="status">Finding matching contacts…</p>
      )}
      {query.error && (
        <p role="alert">
          Contacts are unavailable.{" "}
          <button type="button" onClick={() => void query.refetch()}>
            Retry contacts
          </button>
        </p>
      )}
      {query.data?.items.length === 0 && <p>No matching contacts.</p>}
      {!!query.data?.items.length && (
        <ul>
          {query.data.items.map(({ identity, profile }) => {
            const { id, displayName, partyKind, archivedAt } = identity;
            const detail = `/providers/${id}/details`;
            const contacts =
              identity.contactMethods?.filter(
                (method) => method.isPrimary && method.status === "active",
              ) ?? [];
            const email = contacts.find((method) => method.methodKind === "email")?.displayValue;
            const phone = contacts
              .find((method) => method.methodKind === "phone")
              ?.displayValue.replace(/\D/g, "");

            const target = archivedAt
              ? `/parties?identity=${id}`
              : profile?.archivedAt
                ? `/providers?workflow=provider.restore&target=${id}`
                : profile
                  ? detail
                  : `/providers?workflow=provider.designate&target=${id}`;
            return (
              <li key={id}>
                <strong>{displayName}</strong>
                {" · "}
                {partyKind === "organization" ? "Business" : "Individual"}
                {archivedAt && " · Archived contact"}
                {(identity.activeRoles ?? []).map((role) => ` · ${label(role)}`)}
                {email && ` · ${email.slice(0, 1)}•••@${email.split("@").at(-1)}`}
                {phone && ` · Phone ending ${phone.slice(-4)}`}{" "}
                <button type="button" disabled={disabled} onClick={() => openIdentity(target)}>
                  {archivedAt
                    ? "View archived contact"
                    : profile?.archivedAt
                      ? "Restore provider"
                      : profile
                        ? "View provider"
                        : "Use this contact"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {cursor && (
        <button type="button" onClick={() => setCursor(undefined)}>
          First matches
        </button>
      )}
      {query.data?.nextCursor && (
        <button type="button" onClick={() => setCursor(query.data?.nextCursor ?? undefined)}>
          Next matches
        </button>
      )}
    </details>
  );
}
