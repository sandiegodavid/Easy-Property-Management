import { useEffect, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { partyNames } from "../shared/party-names";
import { readResult } from "./reads";

export function reporterChanged(values: Record<string, unknown>, original: unknown) {
  const current = record(values.reporter),
    prior = record(original);
  return ["role", "subjectKind", "partyId"].some(
    (key) => scalar(current[key], "") !== scalar(prior[key], ""),
  );
}

export function reporterProblem(values: Record<string, unknown>) {
  const reporter = record(values.reporter);
  const historicalFields =
    reporter.historicalSelectionConfirmed != null || reporter.historicalSelectionReason != null;
  if (!["owner", "tenant", "manager", "staff"].includes(scalar(reporter.role)))
    return "Select a reporter role.";
  if (!["party", "local_operator"].includes(scalar(reporter.subjectKind)))
    return "Select a reporter subject.";
  if (
    (reporter.role === "manager" || reporter.role === "staff") &&
    reporter.subjectKind !== "local_operator"
  )
    return "Select You when you are reporting as a manager or staff member.";
  if (reporter.role === "tenant" && reporter.subjectKind !== "party")
    return "Choose the tenant reporting this issue.";
  if (reporter.subjectKind === "party" && !reporter.partyId)
    return "Select the person reporting this issue.";
  if (reporter.subjectKind === "local_operator" && (reporter.partyId || historicalFields))
    return "When you are the reporter, do not select another person.";
  if (
    historicalFields &&
    !(
      reporter.historicalSelectionConfirmed === true &&
      scalar(reporter.historicalSelectionReason, "").trim()
    )
  )
    return "Historical selection requires explicit confirmation and a reason.";
  return undefined;
}

export function ReporterContext({
  values,
  source,
  locked,
  onChange,
}: {
  values: Record<string, unknown>;
  source: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const [historical, setHistorical] = useState(false);
  const reporter = record(values.reporter),
    partyId = scalar(reporter.partyId, "");
  const parties = useQuery({
    queryKey: scope.key("reporter-parties", search, historical),
    enabled: reporter.subjectKind === "party",
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: {
            query: { search: search || undefined, includeArchived: historical, limit: 25 },
          },
        }),
      ),
  });
  const party = useQuery({
    queryKey: scope.key("reporter-current-party", partyId),
    enabled: reporter.subjectKind === "party" && !!partyId,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: partyId } },
        }),
      ),
  });
  const problem = reporterProblem(values);
  return (
    <section aria-label="Reporter attribution review" className="maintenance-create-section">
      <h3>Reporter details</h3>
      {Object.keys(record(source.reporter)).length > 0 && (
        <p>
          Currently recorded: {scalar(record(source.reporter).displayName, "Local operator")} ·{" "}
          {scalar(record(source.reporter).role)}
        </p>
      )}
      <p>
        For a manager or staff report, choose Local operator. For an owner or tenant, select the
        person who reported the issue. Their relationship to the property is checked on the date
        recorded for the issue. New issues use the time you save; editing keeps the original time.
      </p>
      {reporter.subjectKind === "party" && (
        <>
          <label>
            Find reporter by name
            <input
              maxLength={200}
              disabled={locked}
              value={input}
              onChange={(event) => setInput(event.target.value)}
            />
          </label>
          <button type="button" disabled={locked} onClick={() => setSearch(input.trim())}>
            Search reporter identities
          </button>
          <label>
            <input
              type="checkbox"
              disabled={locked}
              checked={historical}
              onChange={(event) => setHistorical(event.target.checked)}
            />
            Show archived identities
          </label>
          <p>
            At most 25 identities are shown. A name/role match is not proof of ownership or tenancy;
            relationship validation remains server-owned.
          </p>
          {parties.error && (
            <p role="alert">Reporter selection unavailable: {parties.error.message}</p>
          )}
          {parties.data?.items.map((item) => (
            <button
              type="button"
              key={item.id}
              disabled={locked}
              onClick={() =>
                onChange({
                  ...values,
                  reporter: {
                    role: reporter.role,
                    subjectKind: "party",
                    partyId: item.id,
                    ...(item.archivedAt ? { historicalSelectionConfirmed: false } : {}),
                  },
                })
              }
            >
              Use {item.displayName} as reporter{item.archivedAt ? " (archived)" : ""}
            </button>
          ))}
          {party.error && <p role="alert">Reporter identity unavailable: {party.error.message}</p>}
          {party.data && (
            <p>
              Selected identity: {party.data.displayName} ·{" "}
              {party.data.archivedAt
                ? "Archived — must have a valid relationship on the issue’s recorded date; historical confirmation and a reason are required"
                : "Active"}
              . The server retains its name snapshot.
            </p>
          )}
        </>
      )}
      {problem && <p role="alert">{problem}</p>}
    </section>
  );
}

const LOCAL_OPERATOR_CHOICE = "__local_operator__";

const REPORTER_OPTIONS = [
  { role: "manager", label: "You (Manager)", subjectKind: "local_operator" },
  { role: "staff", label: "You (Staff)", subjectKind: "local_operator" },
  { role: "tenant", label: "Tenant", subjectKind: "party" },
  { role: "owner", label: "Owner", subjectKind: "party" },
] as const;

type PropertyPerson = {
  id: string;
  label: string;
  archived: boolean;
  isLocalOperator?: boolean;
};

export function ReporterFields({
  value,
  onChange,
  disabled,
  propertyId,
  spaceId,
}: {
  value: Record<string, unknown>;
  onChange: (next: Record<string, unknown>) => void;
  disabled: boolean;
  propertyId?: string;
  spaceId?: string;
}) {
  const { scope } = useWorkspace();
  const reporter = record(value.reporter);
  const role = scalar(reporter.role, "manager");
  const subjectKind = scalar(reporter.subjectKind, "local_operator");
  const partyId = scalar(reporter.partyId, "");
  const needsPerson = role === "owner" || role === "tenant";
  const currentChoiceId =
    role === "owner" && subjectKind === "local_operator" ? LOCAL_OPERATOR_CHOICE : partyId;

  const propertyPeople = useQuery({
    queryKey: scope.key("reporter-property-people", propertyId, spaceId, role),
    enabled: needsPerson && !!propertyId,
    queryFn: async ({ signal }): Promise<PropertyPerson[]> => {
      if (role === "owner") {
        const property = readResult(
          await api.GET("/api/properties/{property_id}", {
            signal,
            params: { path: { property_id: propertyId! } },
          }),
        );
        const seen = new Map<string, PropertyPerson>();
        let hasLocalOperator = false;
        for (const ownership of property.ownerships ?? []) {
          if (ownership.ownerKind === "local_operator") {
            hasLocalOperator = true;
          } else if (ownership.partyId && ownership.party && !seen.has(ownership.partyId)) {
            const archived = Boolean(ownership.party.archivedAt);
            seen.set(ownership.partyId, {
              id: ownership.partyId,
              label: `${ownership.party.displayName}${archived ? " (archived)" : ""}`,
              archived,
            });
          }
        }
        const clients = [...seen.values()].sort((a, b) => a.label.localeCompare(b.label));
        return hasLocalOperator
          ? [
              { id: LOCAL_OPERATOR_CHOICE, label: "You", archived: false, isLocalOperator: true },
              ...clients,
            ]
          : clients;
      }
      const leases = readResult(
        await api.GET("/api/leases", {
          signal,
          params: {
            query: {
              propertyId: propertyId!,
              spaceId: spaceId || undefined,
            },
          },
        }),
      );
      const activeIds = new Set<string>();
      const pastIds = new Set<string>();
      for (const lease of leases) {
        const isActive = lease.status === "executed";
        for (const participant of lease.participants) {
          if (isActive) activeIds.add(participant.tenantPartyId);
          else if (lease.status === "ended" || lease.status === "terminated")
            pastIds.add(participant.tenantPartyId);
        }
      }
      for (const id of activeIds) pastIds.delete(id);
      const allIds = [...activeIds, ...pastIds];
      if (!allIds.length) return [];
      const names = await partyNames(allIds, signal);
      const activeList = [...activeIds]
        .map((id) => ({ id, label: names.get(id) ?? "Tenant", archived: false }))
        .sort((a, b) => a.label.localeCompare(b.label));
      const pastList = [...pastIds]
        .map((id) => ({ id, label: `${names.get(id) ?? "Tenant"} (past)`, archived: false }))
        .sort((a, b) => a.label.localeCompare(b.label));
      return [...activeList, ...pastList];
    },
  });

  useEffect(() => {
    if (!needsPerson || !propertyPeople.data) return;
    if (currentChoiceId && propertyPeople.data.some((person) => person.id === currentChoiceId))
      return;
    if (propertyPeople.data.length === 1) {
      const only = propertyPeople.data[0];
      onChange({
        ...value,
        reporter: only.isLocalOperator
          ? { role: "owner", subjectKind: "local_operator" }
          : {
              role,
              subjectKind: "party",
              partyId: only.id,
              ...(only.archived ? { historicalSelectionConfirmed: false } : {}),
            },
      });
    } else if (currentChoiceId) {
      onChange({
        ...value,
        reporter: { role, subjectKind: "party" },
      });
    }
  }, [propertyPeople.data, currentChoiceId, role, needsPerson, value, onChange]);

  const selectedPerson = propertyPeople.data?.find((person) => person.id === currentChoiceId);
  const isArchived =
    !selectedPerson?.isLocalOperator &&
    (Boolean(selectedPerson?.archived) ||
      reporter.historicalSelectionConfirmed != null ||
      reporter.historicalSelectionReason != null);

  return (
    <div className="tidy-form-grid">
      <label>
        Reported by (required)
        <select
          required
          disabled={disabled}
          value={REPORTER_OPTIONS.some((o) => o.role === role) ? role : "manager"}
          onChange={(event) => {
            const option = REPORTER_OPTIONS.find((o) => o.role === event.target.value);
            if (!option) return;
            onChange({
              ...value,
              reporter: {
                role: option.role,
                subjectKind: option.subjectKind,
              },
            });
          }}
        >
          {REPORTER_OPTIONS.map((option) => (
            <option key={option.role} value={option.role}>
              {option.label}
            </option>
          ))}
        </select>
      </label>

      {needsPerson && (
        <>
          {!propertyId ? (
            <p className="field-hint">
              Select a property above to choose {role === "owner" ? "an owner" : "a tenant"}.
            </p>
          ) : propertyPeople.isPending ? (
            <p className="field-hint" role="status">
              Loading {role === "owner" ? "owners" : "tenants"}…
            </p>
          ) : propertyPeople.error ? (
            <p role="alert">
              Could not load {role === "owner" ? "owners" : "tenants"}:{" "}
              {propertyPeople.error.message}
            </p>
          ) : propertyPeople.data && propertyPeople.data.length > 0 ? (
            <label>
              {role === "owner" ? "Owner (required)" : "Tenant (required)"}
              <select
                required
                disabled={disabled}
                value={currentChoiceId}
                onChange={(event) => {
                  const chosen = propertyPeople.data?.find((p) => p.id === event.target.value);
                  if (!chosen) {
                    onChange({ ...value, reporter: { role, subjectKind: "party" } });
                    return;
                  }
                  onChange({
                    ...value,
                    reporter: chosen.isLocalOperator
                      ? { role: "owner", subjectKind: "local_operator" }
                      : {
                          role,
                          subjectKind: "party",
                          partyId: chosen.id,
                          ...(chosen.archived
                            ? {
                                historicalSelectionConfirmed: Boolean(
                                  reporter.historicalSelectionConfirmed,
                                ),
                                ...(reporter.historicalSelectionReason
                                  ? {
                                      historicalSelectionReason: reporter.historicalSelectionReason,
                                    }
                                  : {}),
                              }
                            : {}),
                        },
                  });
                }}
              >
                <option value="">Select {role === "owner" ? "an owner" : "a tenant"}…</option>
                {propertyPeople.data.map((person) => (
                  <option key={person.id} value={person.id}>
                    {person.label}
                  </option>
                ))}
              </select>
            </label>
          ) : (
            <p className="field-hint">
              No {role === "owner" ? "owners" : "tenants"} found for this property.
            </p>
          )}

          {isArchived && (
            <div className="tidy-form-grid tidy-form-full">
              <label>
                <input
                  type="checkbox"
                  disabled={disabled}
                  checked={reporter.historicalSelectionConfirmed === true}
                  onChange={(event) =>
                    onChange({
                      ...value,
                      reporter: {
                        ...reporter,
                        historicalSelectionConfirmed: event.target.checked,
                      },
                    })
                  }
                />
                Confirm archived reporter
              </label>
              <label>
                Reason for archived reporter (required)
                <input
                  disabled={disabled}
                  value={scalar(reporter.historicalSelectionReason, "")}
                  onChange={(event) =>
                    onChange({
                      ...value,
                      reporter: {
                        ...reporter,
                        historicalSelectionReason: event.target.value,
                      },
                    })
                  }
                />
              </label>
            </div>
          )}
        </>
      )}
    </div>
  );
}
