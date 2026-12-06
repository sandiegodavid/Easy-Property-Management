import type { components } from "@epm/contracts/generated";
import { formatDate } from "../shared/presentation";
import { useEffect, useId, useRef, useState } from "react";
import { useInfiniteQuery, useQueries, useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { DisclosureHelp } from "../shared/home-disclosure-help";
import { type Choice, type Choices } from "./fields";
import { readResult } from "./reads";
import { OwnerContactFields } from "./owner-contact-fields";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { useLocation } from "react-router-dom";
import { ownershipShareProblem } from "../shared/ownership-shares";

type OwnershipPeriod = components["schemas"]["OwnershipResponse"];

function ownershipAt(timeline: OwnershipPeriod[], date: string) {
  const effective = timeline.filter(
    (period) => period.startsOn <= date && (!period.endsOn || period.endsOn > date),
  );
  if (effective.length) return effective;
  // The service allows the original ownership to be extended earlier.
  const firstDate = timeline.reduce(
    (first, period) => (!first || period.startsOn < first ? period.startsOn : first),
    "",
  );
  return timeline.filter((period) => period.startsOn === firstDate);
}

function ownerInput(period: OwnershipPeriod) {
  return {
    ownerKind: period.ownerKind,
    ...(period.partyId ? { partyId: period.partyId } : {}),
    sharePercent: period.sharePercent,
  };
}

function ownershipKey(owner: Record<string, unknown>) {
  return scalar(owner.partyId) || scalar(owner.ownerKind);
}

function sameOwnership(before: ReturnType<typeof ownerInput>[], after: Record<string, unknown>[]) {
  return (
    before.length === after.length &&
    before.every((period) =>
      after.some(
        (owner) =>
          !owner.inlineParty &&
          ownershipKey(owner) === ownershipKey(period) &&
          Number(owner.sharePercent ?? 0) === Number(period.sharePercent ?? 0),
      ),
    )
  );
}

export function ownershipProposalDiffers(
  timeline: OwnershipPeriod[],
  values: Record<string, unknown>,
) {
  const date = scalar(values.effectiveOn);
  const owners = Array.isArray(values.ownerships) ? values.ownerships.map(record) : [];
  return !!date && !sameOwnership(ownershipAt(timeline, date).map(ownerInput), owners);
}

export function OwnershipFields({
  timeZone,
  timeline,
  reviewRequired = false,
  onReviewRequired,
  value,
  onChange,
  choices,
  disabled,
  onAddingChange,
  mode = "change",
}: {
  timeZone?: string;
  timeline?: OwnershipPeriod[];
  reviewRequired?: boolean;
  onReviewRequired?: (required: boolean) => void;
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  choices: Choices;
  disabled: boolean;
  onAddingChange: (pending: boolean) => void;
  mode?: "change" | "create";
}) {
  const { scope } = useWorkspace();
  const location = useLocation();
  const id = useId();
  const [adding, setAdding] = useState(false);
  const [creating, setCreating] = useState(false);
  const [input, setInput] = useState("");
  const [search, setSearch] = useState<string>();
  const searchTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  useEffect(() => () => clearTimeout(searchTimer.current), []);
  const [cursors, setCursors] = useState<(string | undefined)[]>([undefined]);
  const cursor = cursors[cursors.length - 1];
  const resultsRef = useRef<HTMLDivElement>(null);
  const [name, setName] = useState("");
  const [kind, setKind] = useState("individual");
  const [contacts, setContacts] = useState<Record<string, unknown>[]>([]);
  const [selectedChoices, setSelectedChoices] = useState<Choice[]>([]);
  const searchPending = input.trim() !== (search ?? "");
  const showingResults = !!input.trim() || search !== undefined;
  const searchByName = (next: string) => {
    clearTimeout(searchTimer.current);
    setInput(next);
    setCursors([undefined]);
    if (!next.trim()) setSearch(undefined);
    else searchTimer.current = setTimeout(() => setSearch(next.trim()), 300);
  };
  const owners = Array.isArray(value.ownerships) ? value.ownerships.map(record) : [];
  const effectiveOn = scalar(value.effectiveOn);
  const baseline = timeline && effectiveOn ? ownershipAt(timeline, effectiveOn) : [];
  const proposal = baseline.map(ownerInput);
  const names = new Map(
    timeline?.flatMap((period) =>
      period.partyId && period.party ? [[period.partyId, period.party.displayName] as const] : [],
    ),
  );
  const nameFor = (owner: Record<string, unknown>) =>
    owner.ownerKind === "local_operator"
      ? "You"
      : owner.inlineParty
        ? scalar(record(owner.inlineParty).displayName, "New owner")
        : (names.get(scalar(owner.partyId)) ?? "Selected owner");
  function changeDate(date: string) {
    if (!timeline || !date) {
      onChange({ ...value, effectiveOn: date });
      return;
    }
    const next = ownershipAt(timeline, date).map(ownerInput);
    const edited = !sameOwnership(proposal, owners);
    const changed = !sameOwnership(proposal, next);
    onReviewRequired?.(edited && (changed || reviewRequired));
    onChange({ ...value, effectiveOn: date, ownerships: edited ? owners : next });
  }
  const known = [...(choices.partyId ?? []), ...selectedChoices];
  const unknownIds = [
    ...new Set(owners.flatMap((owner) => (owner.partyId ? [scalar(owner.partyId)] : []))),
  ];
  const recoveredNames = useQueries({
    queries: unknownIds.map((partyId) => ({
      queryKey: scope.key("ownership-owner", partyId),
      queryFn: async ({ signal }: { signal: AbortSignal }) =>
        readResult(
          await api.GET("/api/parties/{party_id}", {
            signal,
            params: { path: { party_id: partyId } },
          }),
        ),
    })),
  });
  const existingOwners = useInfiniteQuery({
    queryKey: scope.key("ownership-existing-owners"),
    enabled: adding && !creating && !input.trim() && search === undefined,
    staleTime: 30_000,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/owners", {
          signal,
          params: {
            query: {
              archiveState: "active",
              relationshipScope: "all",
              limit: 25,
              cursor: pageParam,
            },
          },
        }),
      ),
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const existingOwnerItems = [
    ...new Map(
      (existingOwners.data?.pages ?? [])
        .flatMap((page) => page.items)
        .map((item) => [item.partyId, item] as const),
    ).values(),
  ];
  const parties = useQuery({
    queryKey: scope.key("ownership-owner-search", search, cursor),
    enabled: adding && !creating && search !== undefined && !searchPending,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { search: search || undefined, cursor, limit: 10 } },
        }),
      ),
  });
  const matches = searchPending ? undefined : parties.data;
  const searching = searchPending || parties.isFetching;
  const add = (owner: Record<string, unknown>, choice?: Choice) => {
    clearTimeout(searchTimer.current);
    if (choice)
      setSelectedChoices((current) => [...current.filter((item) => item.id !== choice.id), choice]);
    onChange({ ...value, ownerships: [...owners, owner] });
    setAdding(false);
    onAddingChange(false);
    setCreating(false);
    setInput("");
    setSearch(undefined);
    setCursors([undefined]);
    setName("");
    setContacts([]);
  };
  const changeOwner = (index: number, next: Record<string, unknown>) =>
    onChange({
      ...value,
      ownerships: owners.map((owner, position) => (position === index ? next : owner)),
    });
  return (
    <>
      {mode === "change" && (
        <div className="ownership-effective-date">
          <div className="ownership-date-heading">
            <label htmlFor={`${id}-date`}>Effective date</label>
            <DisclosureHelp
              label="How the ownership effective date works"
              text={`The owners below take effect on this date in ${timeZone ?? "the property’s time zone"}. Choose a future date to schedule the change.`}
            />
          </div>
          <input
            id={`${id}-date`}
            type="date"
            required
            disabled={disabled}
            value={scalar(value.effectiveOn, "")}
            onChange={(event) => changeDate(event.target.value)}
          />
        </div>
      )}
      {mode === "change" && !!baseline.length && (
        <section aria-label="Review ownership change" className="ownership-date-review">
          <h3>Review ownership change</h3>
          <p>Ownership already recorded for {formatDate(effectiveOn)}</p>
          <ul>
            {baseline.map((period) => {
              const after = owners.find(
                (owner) => !owner.inlineParty && ownershipKey(owner) === ownershipKey(period),
              );
              const share =
                period.sharePercent == null ? "Not recorded" : `${Number(period.sharePercent)}%`;
              const nextShare =
                after?.sharePercent == null ? "Not recorded" : `${Number(after.sharePercent)}%`;
              return (
                <li key={period.id}>
                  {nameFor(period)} ·{" "}
                  {after
                    ? share === nextShare
                      ? `Retained · ${share}`
                      : `${share} → ${nextShare}`
                    : `Removed · ${share}`}
                </li>
              );
            })}
            {owners
              .filter(
                (owner) =>
                  owner.inlineParty ||
                  !proposal.some((period) => ownershipKey(period) === ownershipKey(owner)),
              )
              .map((owner, index) => (
                <li key={`${ownershipKey(owner)}-${index}`}>{nameFor(owner)} · Added</li>
              ))}
          </ul>
          {reviewRequired && (
            <>
              <p role="status">
                Review your proposed owners against the owners recorded for this date before saving.
              </p>
              <button type="button" disabled={disabled} onClick={() => onReviewRequired?.(false)}>
                Keep my edits
              </button>{" "}
              <button
                type="button"
                disabled={disabled}
                onClick={() => {
                  onChange({ ...value, ownerships: proposal });
                  onReviewRequired?.(false);
                }}
              >
                Use owners recorded for this date
              </button>
            </>
          )}
        </section>
      )}
      <fieldset className="ownership-owners">
        <legend>{mode === "change" ? "Owners from this date" : "Owners"}</legend>
        <p className="property-edit-hint">
          {mode === "create"
            ? "Keep You if you own a share. For a property you only manage, add its owners and remove You."
            : "List everyone who will own the property from this date. Earlier ownership stays in history."}
        </p>
        <details className="ownership-share-help">
          <summary>How ownership percentages work</summary>
          <p className="property-edit-hint">
            Leave unknown shares blank. Known shares can add up to 100%. If you enter every share,
            they must total 100%.
          </p>
        </details>
        {ownershipShareProblem(owners) && <p role="alert">{ownershipShareProblem(owners)}</p>}
        <ul className="ownership-selected">
          {owners.map((owner, index) => {
            const lookup = recoveredNames.find((result) => result.data?.id === owner.partyId);
            const ownerName =
              owner.ownerKind === "local_operator"
                ? "You"
                : owner.inlineParty
                  ? scalar(record(owner.inlineParty).displayName, "New owner")
                  : (known.find((item) => item.id === owner.partyId)?.label ??
                    lookup?.data?.displayName ??
                    "Loading owner…");
            return (
              <li key={index}>
                <header className="ownership-owner-heading">
                  <div className="ownership-selected-name">
                    <strong>{ownerName}</strong>
                    {owner.inlineParty !== undefined && (
                      <span>New owner · created when you save</span>
                    )}
                  </div>
                  {
                    <button
                      type="button"
                      disabled={disabled || owners.length === 1}
                      aria-label={`Remove ${ownerName}`}
                      onClick={() =>
                        onChange({
                          ...value,
                          ownerships: owners.filter((_, position) => position !== index),
                        })
                      }
                    >
                      Remove
                    </button>
                  }
                </header>
                <div className="workflow-field ownership-owner-share">
                  <label htmlFor={`${id}-share-${index}`}>
                    Ownership share for {ownerName} (%)
                  </label>
                  <input
                    id={`${id}-share-${index}`}
                    type="number"
                    min="0.01"
                    max="100"
                    step="0.01"
                    inputMode="decimal"
                    placeholder="Not recorded"
                    disabled={disabled}
                    value={scalar(owner.sharePercent, "")}
                    onChange={(event) =>
                      changeOwner(index, { ...owner, sharePercent: event.target.value || null })
                    }
                  />
                </div>
                {!!owner.partyId && (
                  <div className="owner-contact-details">
                    <div className="owner-contact-details-header">
                      <span>Contact details</span>
                      <Link
                        to={`/owners/${scalar(owner.partyId)}/overview`}
                        state={{ returnTo: location.pathname + location.search }}
                      >
                        Manage contact details
                      </Link>
                    </div>
                    {lookup?.data ? (
                      <>
                        {lookup.data.contactMethods?.some(
                          (method) => method.status === "active",
                        ) ? (
                          <dl>
                            {lookup.data.contactMethods
                              .filter((method) => method.status === "active")
                              .map((method) => (
                                <div key={method.id}>
                                  <dt>
                                    {method.label ||
                                      (method.methodKind === "mailing_address"
                                        ? "Mailing address"
                                        : method.methodKind === "email"
                                          ? "Email"
                                          : "Phone")}
                                  </dt>
                                  <dd>
                                    {method.displayValue}
                                    {method.extension && ` ext. ${method.extension}`}
                                  </dd>
                                </div>
                              ))}
                          </dl>
                        ) : (
                          <p className="owner-contact-empty">No contact details recorded.</p>
                        )}
                      </>
                    ) : (
                      <p role="status">Loading contact details…</p>
                    )}
                  </div>
                )}
                {owner.inlineParty !== undefined && (
                  <div className="ownership-new-fields">
                    <label>
                      New owner name
                      <input
                        required
                        maxLength={240}
                        disabled={disabled}
                        value={scalar(record(owner.inlineParty).displayName, "")}
                        onChange={(event) =>
                          changeOwner(index, {
                            ...owner,
                            inlineParty: {
                              ...record(owner.inlineParty),
                              displayName: event.target.value,
                            },
                          })
                        }
                      />
                    </label>
                    <label>
                      Person or organization
                      <select
                        disabled={disabled}
                        value={scalar(record(owner.inlineParty).partyKind, "individual")}
                        onChange={(event) =>
                          changeOwner(index, {
                            ...owner,
                            inlineParty: {
                              ...record(owner.inlineParty),
                              partyKind: event.target.value,
                            },
                          })
                        }
                      >
                        <option value="individual">Person</option>
                        <option value="organization">Organization</option>
                      </select>
                    </label>
                  </div>
                )}
                {owner.inlineParty !== undefined && (
                  <OwnerContactFields
                    value={record(owner.inlineParty).contacts}
                    disabled={disabled}
                    onChange={(next) =>
                      changeOwner(index, {
                        ...owner,
                        inlineParty: { ...record(owner.inlineParty), contacts: next },
                      })
                    }
                  />
                )}
              </li>
            );
          })}
        </ul>
        {recoveredNames.some((result) => result.error) && (
          <p role="alert">
            Some owner contact details could not be loaded. Reopen the form to try again.
          </p>
        )}
        {!adding ? (
          <button
            type="button"
            disabled={disabled || owners.length >= 100}
            onClick={() => {
              setAdding(true);
              onAddingChange(true);
            }}
          >
            Add owner
          </button>
        ) : (
          <section className="ownership-add" aria-label="Add an owner">
            <div className="ownership-add-heading">
              <h3>Add an owner</h3>
              <button
                type="button"
                disabled={disabled}
                onClick={() => {
                  clearTimeout(searchTimer.current);
                  setAdding(false);
                  onAddingChange(false);
                  setCreating(false);
                  setSearch(undefined);
                  setCursors([undefined]);
                  setInput("");
                  setName("");
                  setContacts([]);
                }}
              >
                Cancel
              </button>
            </div>
            <p className="property-edit-hint">
              Reuse a saved person or organization, or create a new owner. They will be saved with
              the property’s ownership, not as a separate step.
            </p>
            <div className="ownership-add-options" aria-label="Choose how to add an owner">
              <button
                type="button"
                disabled={disabled}
                aria-pressed={!creating}
                onClick={() => {
                  if (creating) {
                    setCreating(false);
                    searchByName(input);
                  }
                }}
              >
                Find an existing owner
              </button>
              <button
                type="button"
                disabled={disabled}
                aria-pressed={creating}
                onClick={() => {
                  if (!creating) {
                    clearTimeout(searchTimer.current);
                    setName((current) => current || input.trim());
                    setCreating(true);
                  }
                }}
              >
                Create a new owner
              </button>
            </div>
            {!creating ? (
              <>
                {!owners.some((owner) => owner.ownerKind === "local_operator") && (
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => add({ ownerKind: "local_operator" })}
                  >
                    Add yourself
                  </button>
                )}
                <div className="ownership-search">
                  <label>
                    Find an owner by name
                    <input
                      type="search"
                      value={input}
                      placeholder="Search people or organizations"
                      maxLength={200}
                      disabled={disabled}
                      onChange={(event) => searchByName(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") {
                          event.preventDefault();
                        }
                      }}
                    />
                  </label>
                  <button
                    type="button"
                    disabled={disabled}
                    onClick={() => {
                      clearTimeout(searchTimer.current);
                      setInput("");
                      setSearch("");
                      setCursors([undefined]);
                    }}
                  >
                    Browse owners
                  </button>
                </div>
                {!showingResults && (
                  <div
                    className="ownership-results-viewport"
                    role="region"
                    aria-label="Existing owners"
                  >
                    {existingOwners.isPending && <p role="status">Loading owners…</p>}
                    {existingOwnerItems.length > 0 ? (
                      <>
                        <ul className="ownership-search-results">
                          {existingOwnerItems.map((item) => {
                            const selected = owners.some((owner) => owner.partyId === item.partyId);
                            return (
                              <li key={item.partyId}>
                                <div>
                                  <strong>{item.displayName}</strong>
                                  <span>
                                    {item.partyKind === "organization" ? "Organization" : "Person"}
                                  </span>
                                </div>
                                <button
                                  type="button"
                                  disabled={disabled || selected}
                                  aria-label={
                                    selected
                                      ? `${item.displayName} already added`
                                      : `Add ${item.displayName}`
                                  }
                                  onClick={() =>
                                    add(
                                      { ownerKind: "client_owner", partyId: item.partyId },
                                      { id: item.partyId, label: item.displayName },
                                    )
                                  }
                                >
                                  {selected ? "Added" : "Add"}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                        {existingOwners.hasNextPage && (
                          <button
                            type="button"
                            className="secondary-button"
                            disabled={disabled || existingOwners.isFetchingNextPage}
                            onClick={() => void existingOwners.fetchNextPage()}
                          >
                            {existingOwners.isFetchingNextPage
                              ? "Loading more owners…"
                              : "Load more owners"}
                          </button>
                        )}
                      </>
                    ) : (
                      !existingOwners.isPending && (
                        <p className="property-edit-hint">
                          Start typing to find a saved contact, or switch to Create a new owner.
                        </p>
                      )
                    )}
                  </div>
                )}
                {showingResults && (
                  <div
                    className="ownership-results-viewport"
                    ref={resultsRef}
                    role="region"
                    aria-label="Matching owners"
                    aria-busy={searching}
                  >
                    {searching && <p role="status">Searching owners…</p>}
                    {!searchPending && parties.error && <p role="alert">{parties.error.message}</p>}
                    {matches && (
                      <>
                        <ul className="ownership-search-results">
                          {matches.items.map((party) => {
                            const selected = owners.some((owner) => owner.partyId === party.id);
                            return (
                              <li key={party.id}>
                                <div>
                                  <strong>{party.displayName}</strong>
                                  <span>
                                    {party.partyKind === "organization" ? "Organization" : "Person"}
                                  </span>
                                </div>
                                <button
                                  type="button"
                                  disabled={disabled || selected || searching}
                                  aria-label={
                                    selected
                                      ? `${party.displayName} already added`
                                      : `Add ${party.displayName}`
                                  }
                                  onClick={() =>
                                    add(
                                      { ownerKind: "client_owner", partyId: party.id },
                                      { id: party.id, label: party.displayName },
                                    )
                                  }
                                >
                                  {selected ? "Added" : "Add"}
                                </button>
                              </li>
                            );
                          })}
                        </ul>
                        {!matches.items.length && (
                          <p>No matching names. Try another name or choose Create a new owner.</p>
                        )}
                      </>
                    )}
                  </div>
                )}
                {showingResults && (
                  <nav aria-label="Owner search pages" className="ownership-pagination">
                    <button
                      type="button"
                      disabled={disabled || cursors.length === 1 || searching}
                      onClick={() => {
                        if (resultsRef.current) resultsRef.current.scrollTop = 0;
                        setCursors((current) => current.slice(0, -1));
                      }}
                    >
                      Previous
                    </button>
                    <span aria-live="polite">
                      {searching
                        ? "Loading…"
                        : matches?.items.length
                          ? `${(cursors.length - 1) * 10 + 1}–${(cursors.length - 1) * 10 + matches.items.length}`
                          : parties.error
                            ? "Unavailable"
                            : "0 results"}
                    </span>
                    <button
                      type="button"
                      disabled={disabled || !matches?.nextCursor || searching}
                      onClick={() => {
                        const next = matches?.nextCursor;
                        if (next) {
                          if (resultsRef.current) resultsRef.current.scrollTop = 0;
                          setCursors((current) => [...current, next]);
                        }
                      }}
                    >
                      Next
                    </button>
                  </nav>
                )}
              </>
            ) : (
              <>
                <p className="property-edit-hint">
                  Enter their name below. Contact details are optional. Nothing is saved until you
                  save the property form.
                </p>
                <div className="ownership-new-fields">
                  <label>
                    New owner name
                    <input
                      maxLength={240}
                      disabled={disabled}
                      value={name}
                      onChange={(event) => setName(event.target.value)}
                      onKeyDown={(event) => {
                        if (event.key === "Enter") event.preventDefault();
                      }}
                    />
                  </label>
                  <label>
                    Person or organization
                    <select
                      disabled={disabled}
                      value={kind}
                      onChange={(event) => setKind(event.target.value)}
                    >
                      <option value="individual">Person</option>
                      <option value="organization">Organization</option>
                    </select>
                  </label>
                </div>
                <OwnerContactFields value={contacts} onChange={setContacts} disabled={disabled} />
                <div className="ownership-add-actions">
                  <button
                    type="button"
                    disabled={
                      disabled ||
                      !name.trim() ||
                      contacts.some((contact) => !scalar(contact.value).trim())
                    }
                    onClick={() =>
                      add({
                        ownerKind: "client_owner",
                        inlineParty: { partyKind: kind, displayName: name.trim(), contacts },
                      })
                    }
                  >
                    Add to owners
                  </button>
                </div>
              </>
            )}
          </section>
        )}
      </fieldset>
    </>
  );
}
