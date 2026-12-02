import { useEffect, useRef, useState } from "react";
import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { fieldSchema, record, scalar, type RequestSchema } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import {
  addLeaseMonthsExclusive,
  leaseExclusiveEnd,
  leaseLastCoveredOn,
} from "../shared/lease-dates";
import { usePropertyRecord } from "../shared/use-property-record";
import { Fields } from "./fields";
import { readResult } from "./reads";
import { Dollars } from "./receipt-fields";

export function LeaseNamePicker({
  group,
  id,
  name,
  disabled,
  onSelect,
  includeArchived = false,
}: {
  group: "properties" | "tenants";
  id: string;
  name?: string;
  disabled: boolean;
  onSelect: (id: string) => void;
  includeArchived?: boolean;
}) {
  const { scope } = useWorkspace();
  const label = group === "properties" ? "property" : "tenant";
  const [input, setInput] = useState("");
  const [query, setQuery] = useState("");
  useEffect(() => {
    const timer = setTimeout(() => setQuery(input.trim()), 250);
    return () => clearTimeout(timer);
  }, [input]);
  const selected = useQuery({
    queryKey: scope.key("lease-picker-tenant", id),
    enabled: group === "tenants" && !!id && !name,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/names", { signal, params: { query: { ids: [id] } } }),
      ).find((item) => item.id === id)?.displayName ?? null,
  });
  const searching = !disabled && input.trim().length >= 2 && query === input.trim();
  const results = useInfiniteQuery({
    queryKey: scope.key("lease-picker-search", group, query, includeArchived),
    enabled: searching,
    initialPageParam: undefined as string | undefined,
    queryFn: async ({ signal, pageParam }) =>
      readResult(
        await api.GET("/api/operator/search", {
          signal,
          params: { query: { q: query, group, limit: 10, includeArchived, cursor: pageParam } },
        }),
      ).groups[group],
    getNextPageParam: (page) => page?.nextCursor ?? undefined,
  });
  const pages = searching ? results.data?.pages : undefined;
  const matches = pages?.flatMap((result) => result?.items ?? []);
  const unavailable =
    searching &&
    (results.isError || pages?.some((result) => result?.availability === "unavailable"));
  return (
    <div>
      {id && (
        <p>
          Selected {label}{" "}
          {name || selected.data || (selected.isFetching ? "loading…" : "name unavailable")}
        </p>
      )}
      <label>
        Find {label} by name
        <input
          type="search"
          value={input}
          maxLength={240}
          autoComplete="off"
          disabled={disabled}
          onChange={(event) => setInput(event.target.value)}
          onKeyDown={(event) => {
            if (event.key === "Enter") event.preventDefault();
          }}
        />
      </label>
      {input.trim().length === 1 && <small>Enter at least two characters.</small>}
      {searching && results.isFetching && <small role="status">Searching…</small>}
      {unavailable && (
        <div role="alert">
          Search is unavailable.{" "}
          <button type="button" onClick={() => void results.refetch()}>
            Retry search
          </button>
        </div>
      )}
      {!unavailable && matches?.length === 0 && <small role="status">No matches.</small>}
      {!!matches?.length && (
        <div className="comm-search-hits">
          {matches.map((item) => (
            <button
              type="button"
              key={item.sourceId}
              onClick={() => {
                onSelect(item.sourceId);
                setInput("");
              }}
            >
              {item.label}
              {item.archived && " · Archived"}
              {item.context ? ` · ${item.context}` : ""}
            </button>
          ))}
        </div>
      )}
      {searching && results.hasNextPage && (
        <button
          type="button"
          disabled={results.isFetching}
          onClick={() => void results.fetchNextPage()}
        >
          Load more {group}
        </button>
      )}
    </div>
  );
}

function LeaseTenantPicker({
  id,
  disabled,
  onSelect,
}: {
  id: string;
  disabled: boolean;
  onSelect: (id: string) => void;
}) {
  return (
    <div className="lease-name-picker">
      <LeaseNamePicker group="tenants" id={id} onSelect={onSelect} disabled={disabled} />
      <Link to="/tenants?workflow=tenant.create">+ New tenant</Link>
    </div>
  );
}

type Rental = components["schemas"]["SpaceStatusResponse"];

function LeaseRentalPicker({
  id,
  needsLeaseKind,
  disabled,
  onChange,
}: {
  id: string;
  needsLeaseKind: boolean;
  disabled: boolean;
  onChange: (rental: Rental | undefined) => void;
}) {
  const { scope } = useWorkspace();
  const [propertyChoice, setPropertyChoice] = useState("");
  const properties = useQuery({
    queryKey: scope.key("lease-draft-properties"),
    staleTime: 30_000,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/properties", {
          signal,
          params: { query: { status: "active", limit: 100 } },
        }),
      ),
  });
  const space = useQuery({
    queryKey: scope.key("lease-space", id),
    enabled: !!id && !propertyChoice,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/spaces/{space_id}/status", {
          signal,
          params: { path: { space_id: id } },
        }),
      ),
  });
  const propertyId = propertyChoice || space.data?.propertyId || "";
  const property = usePropertyRecord(propertyId);
  const activeRentals = property.data?.spaces.filter((rental) => rental.status === "active") ?? [];
  const soleRental =
    activeRentals.length === 1 && !property.data?.archivedAt ? activeRentals[0] : undefined;
  const defaultRental = propertyChoice
    ? !id && !property.isFetching && !property.isError
      ? soleRental
      : undefined
    : needsLeaseKind && space.data?.id === id
      ? space.data
      : undefined;
  useEffect(() => {
    if (!disabled && defaultRental) onChange(defaultRental);
  }, [disabled, defaultRental, onChange]);
  const initialRental = id && !activeRentals.some((rental) => rental.id === id);
  const propertyOptions = [...(properties.data?.items ?? [])].sort((left, right) =>
    left.displayName.localeCompare(right.displayName, undefined, { sensitivity: "base" }),
  );
  const hasSelectedOption = propertyOptions.some((item) => item.id === propertyId);
  const useSearchFallback = Boolean(properties.data?.nextCursor);
  return (
    <div className="lease-rental-picker">
      {useSearchFallback ? (
        <LeaseNamePicker
          group="properties"
          id={propertyId}
          name={property.data?.displayName ?? (property.isFetching ? "loading…" : undefined)}
          disabled={disabled}
          onSelect={(next) => {
            if (next !== propertyId) onChange(undefined);
            setPropertyChoice(next);
          }}
        />
      ) : (
        <label>
          Property (required)
          <select
            disabled={disabled || properties.isPending}
            required
            value={propertyId}
            onChange={(event) => {
              const next = event.target.value;
              if (next !== propertyId) onChange(undefined);
              setPropertyChoice(next);
            }}
          >
            <option value="">
              {properties.isPending ? "Loading properties…" : "Choose a property"}
            </option>
            {propertyId && !hasSelectedOption && (
              <option value={propertyId}>
                {property.data?.displayName ?? "Selected property"}
                {property.data?.archivedAt ? " · Archived" : ""}
              </option>
            )}
            {propertyOptions.map((item) => (
              <option value={item.id} key={item.id}>
                {item.displayName}
              </option>
            ))}
          </select>
        </label>
      )}
      <label>
        Rental (required)
        <select
          disabled={disabled || !property.data || !!property.data.archivedAt}
          required
          value={id}
          onChange={(event) =>
            onChange(activeRentals.find((rental) => rental.id === event.target.value))
          }
        >
          <option value="" disabled={!!soleRental}>
            {propertyId ? "Choose a rental" : "Choose a property first"}
          </option>
          {initialRental && (
            <option value={id}>{space.data?.displayName ?? "Selected rental"}</option>
          )}
          {activeRentals.map((rental) => (
            <option value={rental.id} key={rental.id}>
              {rental.displayName}
            </option>
          ))}
        </select>
      </label>
      {(space.isError || property.isError) && (
        <p role="alert">Rental options are unavailable. Search for the property again.</p>
      )}
    </div>
  );
}

function orderFields(schema: RequestSchema, order: string[]): RequestSchema {
  const shape = fieldSchema(schema);
  const properties = shape.properties ?? {};
  return {
    ...shape,
    properties: Object.fromEntries<RequestSchema>([
      ...order.flatMap((key): [string, RequestSchema][] => {
        const field = properties[key];
        return field ? [[key, field]] : [];
      }),
      ...Object.entries(properties).filter(([key]) => !order.includes(key)),
    ]),
  };
}

export function LeaseFields({
  schema,
  values,
  disabled,
  onChange,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const currency = scalar(record(values.initialTerm).currencyCode ?? values.currencyCode) || "USD";
  const shape = fieldSchema(schema);
  const properties = shape.properties ?? {};
  const creatingDraft = "spaceId" in properties;
  const term = record(values.initialTerm);
  const needsUsd = values.initialTerm != null && term.currencyCode !== "USD";
  const hasOtherCurrency = needsUsd && !!term.currencyCode;
  const [previousCurrency] = useState(creatingDraft && hasOtherCurrency ? currency : "");
  const weeklyWithDueDay = term.paymentFrequency === "weekly" && term.paymentDueDay !== undefined;
  useEffect(() => {
    if (!creatingDraft || disabled || (!needsUsd && !weeklyWithDueDay)) return;
    onChange({
      ...values,
      initialTerm: {
        ...term,
        currencyCode: "USD",
        ...(hasOtherCurrency
          ? { baseRentMinor: undefined, agreedSecurityDepositMinor: undefined }
          : {}),
        ...(weeklyWithDueDay ? { paymentDueDay: undefined } : {}),
      },
    });
  }, [
    creatingDraft,
    disabled,
    needsUsd,
    hasOtherCurrency,
    weeklyWithDueDay,
    term,
    values,
    onChange,
  ]);
  const participants: unknown[] = Array.isArray(values.participants) ? values.participants : [];
  const currentFirst = record(participants[0]);
  const roleWasChosen = useRef(!!currentFirst.participantRole);
  const participantStartWasChosen = useRef(!!currentFirst.startsOn);
  const participantEndWasChosen = useRef(currentFirst.endsOn !== undefined);
  const occupancyWasChosen = useRef(!!values.occupancyStartsOn);
  function change(next: Record<string, unknown>) {
    if (creatingDraft) {
      const nextTerm = record(next.initialTerm);
      if (nextTerm.paymentFrequency !== term.paymentFrequency) {
        next = {
          ...next,
          initialTerm: {
            ...nextTerm,
            paymentDueDay: nextTerm.paymentFrequency === "monthly" ? 1 : undefined,
          },
        };
      }
      if (next.occupancyStartsOn !== values.occupancyStartsOn) {
        occupancyWasChosen.current = true;
      } else if (!occupancyWasChosen.current && next.contractStartsOn !== values.contractStartsOn) {
        next = { ...next, occupancyStartsOn: next.contractStartsOn };
      }
    }
    const rows: unknown[] = Array.isArray(next.participants) ? next.participants : [];
    if (!creatingDraft || !rows.length) {
      if (creatingDraft) {
        roleWasChosen.current = false;
        participantStartWasChosen.current = false;
        participantEndWasChosen.current = false;
      }
      onChange(next);
      return;
    }
    const first = record(rows[0]);
    let updatedFirst = first;
    if (first.startsOn !== currentFirst.startsOn) {
      participantStartWasChosen.current = true;
    } else if (
      !participantStartWasChosen.current &&
      (next.contractStartsOn !== values.contractStartsOn || !participants.length)
    ) {
      updatedFirst = { ...updatedFirst, startsOn: next.contractStartsOn };
    }
    if (first.endsOn !== currentFirst.endsOn) {
      participantEndWasChosen.current = true;
    } else if (
      !participantEndWasChosen.current &&
      (next.contractEndsOn !== values.contractEndsOn || !participants.length)
    ) {
      updatedFirst = { ...updatedFirst, endsOn: next.contractEndsOn ?? undefined };
    }
    if (first.participantRole !== currentFirst.participantRole)
      roleWasChosen.current = !!first.participantRole;
    if (!roleWasChosen.current && (next.leaseKind !== values.leaseKind || !participants.length)) {
      const participantRole =
        next.leaseKind === "residential"
          ? "primary_tenant"
          : next.leaseKind === "commercial"
            ? "business_signatory"
            : undefined;
      updatedFirst = { ...updatedFirst, participantRole };
    }
    onChange(
      updatedFirst === first ? next : { ...next, participants: [updatedFirst, ...rows.slice(1)] },
    );
  }
  const orderedDraftSchema = creatingDraft
    ? orderFields(shape, [
        "spaceId",
        "leaseKind",
        "contractStartsOn",
        "contractEndsOn",
        "occupancyStartsOn",
        "initialTerm",
        "participants",
      ])
    : schema;
  const participantList = fieldSchema(properties.participants ?? {});
  const orderedSchema =
    creatingDraft && orderedDraftSchema.properties && participantList.items
      ? {
          ...orderedDraftSchema,
          properties: {
            ...orderedDraftSchema.properties,
            participants: {
              ...participantList,
              items: orderFields(participantList.items, [
                "tenantPartyId",
                "participantRole",
                "startsOn",
                "endsOn",
              ]),
            },
          },
        }
      : orderedDraftSchema;
  return (
    <Fields
      schema={orderedSchema}
      value={values}
      onChange={(next) => change(record(next))}
      disabled={disabled}
      showChangeControls={!creatingDraft}
      arrayLabels={
        creatingDraft
          ? {
              participants: {
                item: "Participant",
                add: "Add participant",
                remove: "Remove participant",
                addInHeading: true,
                removeInHeading: true,
                itemClassName: "lease-draft-participant",
              },
            }
          : undefined
      }
      fieldLabels={{
        leaseKind: "Lease type",
        contractStartsOn: "Lease starts on",
        occupancyStartsOn: "Occupancy starts on",
        paymentDueDay: "Payment due day",
      }}
      renderField={({ key, value, onChange: update, required }) => {
        if (creatingDraft && key === "currencyCode") return null;
        if (key === "spaceId")
          return (
            <LeaseRentalPicker
              id={scalar(value)}
              needsLeaseKind={!values.leaseKind}
              disabled={disabled}
              onChange={(rental) =>
                change({
                  ...values,
                  spaceId: rental?.id,
                  leaseKind: !rental
                    ? undefined
                    : rental.spaceKind === "whole_home"
                      ? "residential"
                      : "commercial",
                })
              }
            />
          );
        if (key === "tenantPartyId")
          return <LeaseTenantPicker id={scalar(value)} onSelect={update} disabled={disabled} />;
        if (
          (creatingDraft || currency === "USD") &&
          (key === "baseRentMinor" || key === "agreedSecurityDepositMinor")
        )
          return (
            <>
              <Dollars
                name={
                  key === "baseRentMinor"
                    ? "Rent (USD, required)"
                    : "Security deposit (USD, required)"
                }
                value={creatingDraft && hasOtherCurrency ? undefined : value}
                onChange={update}
                disabled={disabled}
                retainInvalid={false}
              />
              {previousCurrency && key === "baseRentMinor" && (
                <p>
                  Enter rent and deposit amounts in USD. The previous amounts were recorded in{" "}
                  {previousCurrency}.
                </p>
              )}
            </>
          );
        if (key === "paymentDueDay" && creatingDraft && term.paymentFrequency === "weekly")
          return null;
        if (
          key === "paymentDueDay" &&
          record(values.initialTerm ?? values).paymentFrequency === "monthly"
        )
          return (
            <>
              <label>
                Payment due day
                <input
                  type="number"
                  min={1}
                  max={31}
                  required
                  disabled={disabled}
                  value={typeof value === "number" ? value : ""}
                  onChange={(event) =>
                    update(event.target.value ? Number(event.target.value) : undefined)
                  }
                />
              </label>
              <small>Day of the month, from 1 to 31.</small>
            </>
          );
        if (
          key === "contractEndsOn" ||
          key === "proposedEndsOn" ||
          (creatingDraft && key === "endsOn")
        ) {
          const startsOn =
            key === "contractEndsOn"
              ? typeof values.contractStartsOn === "string"
                ? values.contractStartsOn
                : ""
              : "";
          return (
            <>
              <label>
                {key === "endsOn"
                  ? "Ends on"
                  : key === "proposedEndsOn"
                    ? "Proposed lease end date"
                    : "Lease end date"}
                {required && " (required)"}
                <input
                  type="date"
                  disabled={disabled}
                  value={
                    typeof value === "string" && value ? (leaseLastCoveredOn(value) ?? "") : ""
                  }
                  onChange={(event) =>
                    update(event.target.value ? leaseExclusiveEnd(event.target.value) : null)
                  }
                />
              </label>
              {key === "contractEndsOn" && (
                <>
                  <div className="appointment-duration-presets" aria-label="Lease term presets">
                    <span className="field-hint">Set end date:</span>
                    {[6, 12, 24].map((months) => (
                      <button
                        key={months}
                        type="button"
                        disabled={disabled || !startsOn}
                        onClick={() => {
                          const nextEnd = addLeaseMonthsExclusive(startsOn, months);
                          if (nextEnd) update(nextEnd);
                        }}
                      >
                        +{months} months
                      </button>
                    ))}
                    {typeof value === "string" && value && (
                      <button type="button" disabled={disabled} onClick={() => update(null)}>
                        Clear
                      </button>
                    )}
                  </div>
                  <small>Last day of the lease (inclusive). Leave blank for month-to-month.</small>
                </>
              )}
            </>
          );
        }
      }}
    />
  );
}

const PARTICIPANT_ROLES = [
  { value: "primary_tenant", label: "Primary tenant" },
  { value: "co_tenant", label: "Co-tenant" },
  { value: "guarantor", label: "Guarantor" },
  { value: "business_signatory", label: "Business signatory" },
] as const;

export function LeaseParticipantFields({
  schema,
  values,
  disabled,
  onChange,
  editing = false,
}: {
  schema: RequestSchema;
  values: Record<string, unknown>;
  disabled: boolean;
  onChange: (next: Record<string, unknown>) => void;
  editing?: boolean;
}) {
  const properties = schema.properties ?? {};
  const required = new Set(schema.required ?? []);
  const hasTenant = "tenantPartyId" in properties;
  const roleRequired = required.has("participantRole");
  const maxNotes = fieldSchema(properties.notes ?? {}).maxLength;

  function updateOptional(key: "startsOn" | "endsOn" | "notes", next: string) {
    onChange({
      ...values,
      [key]: next === "" ? (editing ? null : undefined) : next,
    });
  }

  return (
    <div className="tidy-form-sections">
      <section className="tidy-form-section" aria-label="Participant">
        <h3>Participant</h3>
        {hasTenant && (
          <div className="workflow-field">
            <LeaseTenantPicker
              id={scalar(values.tenantPartyId)}
              onSelect={(nextId) => onChange({ ...values, tenantPartyId: nextId || undefined })}
              disabled={disabled}
            />
          </div>
        )}
        <div className="workflow-field">
          <label>
            Participant role{roleRequired ? " (required)" : ""}
            <select
              disabled={disabled}
              required={roleRequired}
              value={scalar(values.participantRole, "")}
              onChange={(event) =>
                onChange({ ...values, participantRole: event.target.value || undefined })
              }
            >
              <option value="">Choose a role…</option>
              {PARTICIPANT_ROLES.map((role) => (
                <option key={role.value} value={role.value}>
                  {role.label}
                </option>
              ))}
            </select>
          </label>
        </div>
      </section>
      <section className="tidy-form-section" aria-label="Participation dates">
        <h3>Participation dates</h3>
        <div className="tidy-form-grid">
          <div className="workflow-field">
            <label>
              Starts on
              <input
                type="date"
                disabled={disabled}
                value={scalar(values.startsOn)}
                onChange={(event) => updateOptional("startsOn", event.target.value)}
              />
            </label>
          </div>
          <div className="workflow-field">
            <label>
              Ends on
              <input
                type="date"
                disabled={disabled}
                value={scalar(values.endsOn)}
                onChange={(event) => updateOptional("endsOn", event.target.value)}
              />
            </label>
          </div>
        </div>
        <p className="field-hint">
          Leave blank to match the lease dates. If entering an end date, use the first day they are
          no longer a participant.
        </p>
      </section>
      <section className="tidy-form-section" aria-label="Notes">
        <div className="workflow-field">
          <label>
            Notes
            <textarea
              rows={3}
              disabled={disabled}
              maxLength={maxNotes}
              placeholder="Optional notes about this participant…"
              value={scalar(values.notes)}
              onChange={(event) => updateOptional("notes", event.target.value)}
            />
          </label>
        </div>
      </section>
    </div>
  );
}
