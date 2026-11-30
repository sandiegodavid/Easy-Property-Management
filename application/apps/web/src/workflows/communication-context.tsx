import { useId, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "./reads";

function ParticipantContact({
  participant,
  index,
  locked,
  onChange,
}: {
  participant: Record<string, unknown>;
  index: number;
  locked: boolean;
  onChange: (contact: string | undefined) => void;
}) {
  const { scope } = useWorkspace();
  const id = scalar(participant.partyId, "");
  const party = useQuery({
    queryKey: scope.key("communication-participant", id),
    enabled: !!id,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", { signal, params: { path: { party_id: id } } }),
      ),
  });
  if (!id) return null;
  if (party.error)
    return (
      <p role="alert">
        Participant {index + 1} identity unavailable: {party.error.message}
      </p>
    );
  return (
    <div>
      <p>
        Participant {index + 1}: {party.data?.displayName ?? "Loading identity…"}
        {party.data?.archivedAt
          ? " — archived; cannot make a new recording with this identity"
          : ""}
      </p>
      <label>
        Contact for participant {index + 1}
        <select
          disabled={locked || !party.data || !!party.data.archivedAt}
          value={scalar(participant.partyContactMethodId, "")}
          onChange={(event) => onChange(event.target.value || undefined)}
        >
          <option value="">No contact</option>
          {(party.data?.contactMethods ?? [])
            .filter((contact) => !contact.archivedAt)
            .map((contact) => (
              <option key={contact.id} value={contact.id}>
                {contact.methodKind} · {contact.displayValue}
              </option>
            ))}
        </select>
      </label>
    </div>
  );
}

export function CommunicationContext({
  values,
  locked,
  onChange,
}: {
  values: Record<string, unknown>;
  locked: boolean;
  onChange: (values: Record<string, unknown>) => void;
}) {
  const { scope } = useWorkspace();
  const searchHint = useId();
  const [input, setInput] = useState("");
  const [search, setSearch] = useState("");
  const parties = useQuery({
    enabled: Array.isArray(values.participants) && search.length >= 2,
    queryKey: scope.key("communication-party-selection", search),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/selection", {
          signal,
          params: { query: { search: search || undefined, limit: 25, includeArchived: false } },
        }),
      ),
  });
  if (!Array.isArray(values.participants)) return null;
  const participants = values.participants.map(record);
  return (
    <section aria-label="Participant search and contacts">
      <h3>Participant search and contacts</h3>
      <label>
        Find participant by name
        <input
          aria-describedby={searchHint}
          value={input}
          onChange={(event) => setInput(event.target.value)}
          maxLength={200}
          disabled={locked}
        />
      </label>
      <p id={searchHint}>Enter at least two characters.</p>
      <button
        type="button"
        disabled={locked || input.trim().length < 2}
        onClick={() => setSearch(input.trim())}
      >
        Search participants
      </button>
      {parties.error && (
        <p role="alert">Participant selection unavailable: {parties.error.message}</p>
      )}
      {parties.data?.items.length === 0 && <p role="status">No participants found.</p>}
      {parties.data?.items.map((party) => (
        <button
          type="button"
          key={party.id}
          disabled={
            locked ||
            participants.length >= 100 ||
            participants.some((item) => item.partyId === party.id)
          }
          onClick={() =>
            onChange({
              ...values,
              participants: [...participants, { partyId: party.id, role: "recipient" }],
            })
          }
        >
          Add {party.displayName} participant
        </button>
      ))}
      {participants.map((participant, index) => (
        <ParticipantContact
          key={`${index}:${scalar(participant.partyId)}`}
          participant={participant}
          index={index}
          locked={locked}
          onChange={(contact) =>
            onChange({
              ...values,
              participants: participants.map((item, position) =>
                position === index ? { ...item, partyContactMethodId: contact } : item,
              ),
            })
          }
        />
      ))}
    </section>
  );
}
