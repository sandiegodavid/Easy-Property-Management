import { DynamicFilterForm, filterError } from "../shared/dynamic-filter-form";
import { filterFormData, InstantFilter } from "../shared/instant-filter";
import { FilterBarSheet, FilterChip, ScrollStrip } from "@epm/ui";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ParentBackLink, SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { workflows, record } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { CommandLinks, CommandLoader } from "./command";
import { IntakeSourceFields } from "./intake-fields";
import { readResult } from "./reads";
import { label } from "./fields";
import { ReadableFacts } from "./readable-facts";
import { formatHomeTime } from "../shared/home-time";
import { ImportedEvidence } from "./imported-evidence";

type Source = components["schemas"]["SourceDetailResponse"];

function formatAttentionStatus(value: string) {
  if (value === "resolved") return "Processed";
  return value.replaceAll("_", " ").replace(/^./, (letter) => letter.toUpperCase());
}

async function detail(id: string, signal?: AbortSignal): Promise<Source> {
  // This source-owned endpoint commits its sensitive-read audit before disclosure.
  return readResult(
    await api.GET("/api/intake/sources/{source_id}", {
      signal,
      params: { path: { source_id: id } },
    }),
  );
}

export function IntakeWorkspace() {
  const [params] = useSearchParams();
  const back = new URLSearchParams(params);
  back.delete("source");
  const isDetail = params.has("source") && !params.has("workflow");
  const isDirectory = !params.has("source") && !params.has("workflow");
  return (
    <section aria-label="Retained sources" className="maintenance-directory">
      {isDetail && (
        <ParentBackLink to={`/conversations?${back}`}>← Back to Retained sources</ParentBackLink>
      )}
      {!params.has("workflow") && (
        <>
          <header className="maintenance-directory-heading">
            <h2>{isDetail ? "Retained source" : "Conversations"}</h2>
            {isDirectory && (
              <CommandLinks
                keys={["intake.source.admit", "intake.source.import"]}
                title="Retain evidence"
                labels={{
                  "intake.source.admit": "Admit message",
                  "intake.source.import": "Import file",
                }}
                asButtons
                collapsible={false}
              />
            )}
          </header>
          {isDirectory && (
            <ScrollStrip className="page-tabs" aria-label="Conversation views" activeKey="intake">
              <Link to="/conversations">Conversations</Link>
              <Link to="/conversations?intake=true" aria-current="page">
                Retained sources
              </Link>
            </ScrollStrip>
          )}
        </>
      )}
      {params.has("workflow") ? (
        <IntakeCommand key={params.toString()} />
      ) : params.has("source") ? (
        <SourceDetail key={params.get("source")} id={params.get("source")!} />
      ) : (
        <SourceDirectory />
      )}
    </section>
  );
}

function SourceDirectory() {
  const { scope } = useWorkspace();
  const [params, setParams] = useSearchParams();
  const [filterReset, setFilterReset] = useState(0);
  const loaded = useQuery({
    queryKey: scope.key("intake-directory", params.toString()),
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/intake/sources", {
          signal,
          params: {
            query: {
              limit: 25,
              cursor: params.get("cursor") ?? undefined,
              sourceKind: params.get("sourceKind") ?? undefined,
              channel: params.get("channel") ?? undefined,
              technicalStatus: params.get("technicalStatus") ?? undefined,
              attentionStatus: params.get("attentionStatus") ?? undefined,
              originSystem: params.get("originSystem") ?? undefined,
              accountIdentityState: params.get("accountIdentityState") ?? undefined,
              receivedFrom: params.get("receivedFrom") ?? undefined,
              receivedTo: params.get("receivedTo") ?? undefined,
              hasDuplicate:
                params.get("hasDuplicate") === "true"
                  ? true
                  : params.get("hasDuplicate") === "false"
                    ? false
                    : undefined,
            },
          },
        }),
      ),
  });
  const primaryChoices: { key: string; title: string; values: string[] }[] = [
    {
      key: "sourceKind",
      title: "Source kind",
      values: ["email_message", "sms_message", "chat_message", "operator_note", "voice_transcript"],
    },
    {
      key: "channel",
      title: "Channel",
      values: ["email", "sms", "chat", "internal", "voice"],
    },
    {
      key: "attentionStatus",
      title: "Review status",
      values: ["unprocessed", "in_review", "resolved", "dismissed"],
    },
    {
      key: "technicalStatus",
      title: "Technical status",
      values: ["ready", "failed", "superseded"],
    },
  ];
  const extraFilterCount =
    (params.get("accountIdentityState") ? 1 : 0) +
    (params.get("hasDuplicate") ? 1 : 0) +
    (params.get("originSystem") ? 1 : 0) +
    (params.get("receivedFrom") ? 1 : 0) +
    (params.get("receivedTo") ? 1 : 0);
  const hasFilters = Boolean(
    params.get("sourceKind") ||
    params.get("channel") ||
    params.get("attentionStatus") ||
    params.get("technicalStatus") ||
    extraFilterCount > 0,
  );
  const formatOption = (value: string) => label(value.replaceAll("_", " "));

  const clearIntakeFilters = () => {
    setParams({ intake: "true" }, { replace: true, preventScrollReset: true, flushSync: true });
    setFilterReset((value) => value + 1);
  };
  const removeIntakeFilter = (key: string) => {
    const next = new URLSearchParams(params);
    next.delete(key);
    next.delete("cursor");
    setParams(next, { replace: true, preventScrollReset: true, flushSync: true });
    setFilterReset((value) => value + 1);
  };
  const intakeChips: { key: string; label: string }[] = [];
  for (const { key, title } of primaryChoices.slice(1)) {
    const value = params.get(key);
    if (value)
      intakeChips.push({
        key,
        label: `${title}: ${key === "attentionStatus" ? formatAttentionStatus(value) : formatOption(value)}`,
      });
  }
  const identityState = params.get("accountIdentityState");
  if (identityState)
    intakeChips.push({
      key: "accountIdentityState",
      label: `Identity: ${formatOption(identityState)}`,
    });
  const dup = params.get("hasDuplicate");
  if (dup)
    intakeChips.push({
      key: "hasDuplicate",
      label: dup === "true" ? "Has duplicate" : "No duplicate",
    });
  const originSys = params.get("originSystem");
  if (originSys) intakeChips.push({ key: "originSystem", label: `Origin: ${originSys}` });
  if (params.get("receivedFrom")) intakeChips.push({ key: "receivedFrom", label: "Received from" });
  if (params.get("receivedTo")) intakeChips.push({ key: "receivedTo", label: "Received to" });

  return (
    <>
      <DynamicFilterForm
        className="maintenance-directory-filters"
        aria-label="Retained source filters"
        onReset={(event) => {
          event.preventDefault();
          clearIntakeFilters();
        }}
        onSubmit={(event) => {
          event.preventDefault();
          const data = filterFormData(event.currentTarget);
          const next = new URLSearchParams({ intake: "true" });
          for (const [key, value] of data)
            if (typeof value === "string" && value) next.set(key, value);
          setParams(next, { replace: true, preventScrollReset: true });
        }}
      >
        <FilterBarSheet
          title="Source filters"
          activeCount={intakeChips.length}
          onBeforeClose={filterError}
          onClear={clearIntakeFilters}
          showClear={hasFilters}
          primarySlot={
            <div className="ui-filter-reset-group" key={`intake-primary:${filterReset}`}>
              <label>
                {primaryChoices[0].title}
                <select
                  name={primaryChoices[0].key}
                  defaultValue={params.get(primaryChoices[0].key) ?? ""}
                >
                  <option value="">All</option>
                  {primaryChoices[0].values.map((value) => (
                    <option key={value} value={value}>
                      {formatOption(value)}
                    </option>
                  ))}
                </select>
              </label>
            </div>
          }
          activeChips={
            intakeChips.length > 0 ? (
              <>
                {intakeChips.map((chip) => (
                  <FilterChip
                    key={chip.key}
                    label={chip.label}
                    onRemove={() => removeIntakeFilter(chip.key)}
                  />
                ))}
              </>
            ) : undefined
          }
        >
          <div className="ui-filter-reset-group" key={`intake-secondary:${filterReset}`}>
            {primaryChoices.slice(1).map(({ key, title, values }) => (
              <label key={key}>
                {title}
                <select name={key} defaultValue={params.get(key) ?? ""}>
                  <option value="">All</option>
                  {values.map((value) => (
                    <option key={value} value={value}>
                      {key === "attentionStatus"
                        ? formatAttentionStatus(value)
                        : formatOption(value)}
                    </option>
                  ))}
                </select>
              </label>
            ))}
            <details className="maintenance-more-filters" open={extraFilterCount > 0}>
              <summary>
                {extraFilterCount > 0 ? `More filters (${extraFilterCount})` : "More filters"}
              </summary>
              <div className="conversation-more-filters-grid">
                <label>
                  Identity verification
                  <select
                    name="accountIdentityState"
                    defaultValue={params.get("accountIdentityState") ?? ""}
                  >
                    <option value="">Any</option>
                    {[
                      "transport_verified",
                      "operator_confirmed",
                      "unverified_claim",
                      "not_applicable",
                    ].map((value) => (
                      <option key={value} value={value}>
                        {formatOption(value)}
                      </option>
                    ))}
                  </select>
                </label>
                <label>
                  Duplicate status
                  <select name="hasDuplicate" defaultValue={params.get("hasDuplicate") ?? ""}>
                    <option value="">Any</option>
                    <option value="true">Has duplicate</option>
                    <option value="false">No duplicate</option>
                  </select>
                </label>
                <label>
                  Origin system
                  <input name="originSystem" defaultValue={params.get("originSystem") ?? ""} />
                </label>
                {["receivedFrom", "receivedTo"].map((key) => (
                  <InstantFilter
                    key={key}
                    name={key}
                    label={label(key)}
                    value={params.get(key) ?? ""}
                  />
                ))}
              </div>
            </details>
          </div>
        </FilterBarSheet>
        {hasFilters && (
          <button type="reset" className="maintenance-clear-filters ui-filter-inline-clear">
            Clear filters
          </button>
        )}
      </DynamicFilterForm>
      {loaded.isPending && <p role="status">Loading retained sources…</p>}
      {loaded.error && (
        <>
          <p role="alert">Sources unavailable: {loaded.error.message}</p>
          <button onClick={() => void loaded.refetch()}>Retry sources</button>
        </>
      )}
      {!loaded.error && loaded.data && (
        <>
          <p className="field-hint">
            {loaded.data.items.length} retained{" "}
            {loaded.data.items.length === 1 ? "source" : "sources"} on this page.
          </p>
          {!loaded.data.items.length && <p>No sources match these filters.</p>}
          <ul className="maintenance-issue-grid">
            {loaded.data.items.map((item) => (
              <li key={item.sourceId}>
                <Link
                  className="maintenance-issue-card conversation-card"
                  to={`/conversations?${params.toString()}&source=${item.sourceId}`}
                >
                  <div className="maintenance-issue-card-heading">
                    <h3>{label(item.sourceKind.replaceAll("_", " "))}</h3>
                    <span className="maintenance-issue-status">
                      {formatAttentionStatus(item.attentionStatus)}
                    </span>
                  </div>
                  <div className="maintenance-issue-tags">
                    <span>{formatOption(item.channel)}</span>
                    {item.technicalStatus !== "ready" && (
                      <span>{formatOption(item.technicalStatus)}</span>
                    )}
                    {item.attachmentCount > 0 && (
                      <span>
                        {item.attachmentCount}{" "}
                        {item.attachmentCount === 1 ? "attachment" : "attachments"}
                      </span>
                    )}
                    {item.provenance?.originSystem && (
                      <span>
                        {item.provenance.originSystem === "local_operator"
                          ? "You"
                          : item.provenance.originSystem}
                      </span>
                    )}
                  </div>
                  <p className="maintenance-issue-reported">
                    Occurred {formatHomeTime(item.occurredAtUtc)}
                    {item.receivedAtUtc ? ` · Received ${formatHomeTime(item.receivedAtUtc)}` : ""}
                  </p>
                </Link>
              </li>
            ))}
          </ul>
          {loaded.data.nextCursor && (
            <button
              onClick={() => {
                const next = new URLSearchParams(params);
                next.set("cursor", loaded.data.nextCursor ?? "");
                setParams(next);
              }}
            >
              Next sources
            </button>
          )}
        </>
      )}
      {params.has("cursor") && (
        <button
          onClick={() => {
            const next = new URLSearchParams(params);
            next.delete("cursor");
            setParams(next);
          }}
        >
          First source page
        </button>
      )}
    </>
  );
}

function SourceDetail({ id }: { id: string }) {
  const { scope } = useWorkspace();
  const queryClient = useQueryClient();
  const [revisionId, setRevisionId] = useState<string | null>(null);
  const loaded = useQuery({
    queryKey: scope.key("intake-sensitive-detail", id),
    queryFn: ({ signal }) => detail(id, signal),
    retry: false,
    gcTime: 0,
  });
  const linkedConversations = useQuery({
    queryKey: scope.key("intake-linked-conversations", id),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/communications", {
          signal,
          params: {
            query: { entityType: "intake_source", entityId: id, status: "recorded", pageSize: 25 },
          },
        }),
      ),
    retry: false,
  });
  const markProcessed = useMutation({
    mutationFn: async (current: Source) =>
      readResult(
        await api.POST("/api/intake/sources/{source_id}/resolve", {
          params: { path: { source_id: current.sourceId } },
          body: {
            reason: "Marked processed by operator",
            idempotencyKey: crypto.randomUUID(),
            expectedRevision: current.evidenceRevisionId,
            expectedSourceRevision: current.sourceRevision,
            expectedStatus: current.attentionStatus,
          },
        }),
      ),
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: scope.key("intake-sensitive-detail", id) });
      void queryClient.invalidateQueries({ queryKey: scope.key("intake-directory") });
    },
  });
  if (loaded.isPending) return <p role="status">Authorizing audited evidence read…</p>;
  if (loaded.error)
    return (
      <>
        <p role="alert">
          Retained source unavailable: {loaded.error.message}. Evidence is withheld when its
          required audit cannot commit.
        </p>
        <button onClick={() => void loaded.refetch()}>Retry audited evidence read</button>
      </>
    );
  const item = loaded.data;
  const linkedItems = linkedConversations.data?.items ?? [];
  const hasLinkedConversation = linkedItems.length > 0;
  return (
    <section className="imported-record-detail" aria-label="Retained source detail">
      <ReadableFacts
        value={{ ...item, attentionStatus: formatAttentionStatus(item.attentionStatus) }}
        fields={["technicalStatus", "failureCode", "attentionStatus"]}
      />
      {markProcessed.error && <p role="alert">{markProcessed.error.message}</p>}
      <div className="conversation-record-actions">
        {item.technicalStatus === "ready" &&
          scope.canWrite &&
          ["unprocessed", "in_review"].includes(item.attentionStatus) && (
            <button
              type="button"
              disabled={markProcessed.isPending}
              onClick={() => markProcessed.mutate(item)}
            >
              {markProcessed.isPending ? "Saving…" : "Mark processed"}
            </button>
          )}
        <CommandLinks
          asButtons
          collapsible={false}
          target={id}
          keys={
            item.technicalStatus === "ready"
              ? [
                  "intake.source.correct",
                  "intake.source.supersede",
                  ...(item.attentionStatus === "dismissed"
                    ? ["intake.source.reopen"]
                    : ["unprocessed", "in_review"].includes(item.attentionStatus)
                      ? ["intake.source.dismiss"]
                      : []),
                ]
              : []
          }
        />
        {item.technicalStatus === "ready" &&
          scope.canWrite &&
          !linkedConversations.isPending &&
          !hasLinkedConversation && (
            <Link
              className="button-link"
              to={`/conversations?workflow=communication.create&entityType=intake_source&entityId=${id}`}
            >
              Record conversation from this source
            </Link>
          )}
      </div>
      {hasLinkedConversation && (
        <section className="record-detail-block" aria-label="Linked conversations">
          <h3>Linked conversations</h3>
          <ul>
            {linkedItems.map((comm) => (
              <li key={comm.id}>
                <Link to={`/conversations?record=communication&id=${comm.id}`}>{comm.subject}</Link>{" "}
                · {comm.status.replaceAll("_", " ").replace(/^./, (c) => c.toUpperCase())} ·{" "}
                {formatHomeTime(comm.occurredAtUtc)}
              </li>
            ))}
          </ul>
          {item.technicalStatus === "ready" && scope.canWrite && (
            <p className="field-hint">
              <Link
                to={`/conversations?workflow=communication.create&entityType=intake_source&entityId=${id}`}
              >
                Record another conversation from this source
              </Link>
            </p>
          )}
        </section>
      )}
      {item.supersededBySourceId && (
        <Link to={`/conversations?intake=true&source=${item.supersededBySourceId}`}>
          Open replacement source
        </Link>
      )}
      {item.supersedesSourceId && (
        <p>
          <Link to={`/conversations?intake=true&source=${item.supersedesSourceId}`}>
            View the imported record this replaces
          </Link>
        </p>
      )}
      <ImportedEvidence
        evidence={item.evidence}
        attachments={item.attachments}
        downloadsAllowed={item.technicalStatus !== "failed"}
      />
      <section className="record-detail-block" aria-label="Evidence revision history">
        <h3>Retained revision history</h3>
        {item.revisions.map((revision) => (
          <div className="record-detail-row" key={revision.id}>
            <ReadableFacts
              value={revision}
              fields={["number", "kind", "createdAt", "correctionReason"]}
            />
            <button onClick={() => setRevisionId(revision.id)}>
              Read retained revision {revision.number}
            </button>
          </div>
        ))}
        {revisionId && (
          <RetainedRevision key={`${id}:${revisionId}`} sourceId={id} revisionId={revisionId} />
        )}
      </section>
      <details className="record-detail-block">
        <summary>Operation history ({item.operations.length})</summary>
        {item.operations.map((operation, index) => (
          <div className="record-detail-row" key={index}>
            <ReadableFacts value={operation} fields={["type", "outcome", "createdAt"]} />
          </div>
        ))}
      </details>
      <section className="record-detail-block" aria-label="Possible duplicate records">
        <h3>Duplicate candidates</h3>
        {!item.duplicateCandidates.length && <p>No possible duplicates recorded.</p>}
        {item.duplicateCandidates.map((candidate) => (
          <p key={candidate.candidateSourceId}>
            <Link to={`/conversations?intake=true&source=${candidate.candidateSourceId}`}>
              Review candidate source
            </Link>{" "}
            · {label(candidate.reason.replaceAll("_", " "))} ·{" "}
            {label(candidate.disposition.replaceAll("_", " "))}
          </p>
        ))}
      </section>
    </section>
  );
}

function RetainedRevision({ sourceId, revisionId }: { sourceId: string; revisionId: string }) {
  const { scope } = useWorkspace();
  const loaded = useQuery({
    queryKey: scope.key("intake-sensitive-revision", sourceId, revisionId),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/intake/sources/{source_id}/revisions/{revision_id}", {
          signal,
          params: { path: { source_id: sourceId, revision_id: revisionId } },
        }),
      ),
    retry: false,
    gcTime: 0,
  });
  return (
    <section aria-label="Selected retained evidence revision">
      <h4>Exact retained evidence — not the current representation</h4>
      {loaded.isPending && <p role="status">Authorizing audited revision read…</p>}
      {loaded.error ? (
        <>
          <p role="alert">Revision evidence is withheld: {loaded.error.message}</p>
          <button onClick={() => void loaded.refetch()}>Retry audited revision read</button>
        </>
      ) : (
        loaded.data && (
          <>
            <ReadableFacts
              value={loaded.data}
              fields={["revisionNumber", "revisionKind", "revisionCreatedAt", "correctionReason"]}
            />
            <ImportedEvidence
              evidence={loaded.data.evidence}
              attachments={loaded.data.attachments}
              historical
            />
            {(loaded.data.historyTruncated || loaded.data.attachmentsTruncated) && (
              <p>
                This bounded read is incomplete; additional retained history or attachments are not
                shown.
              </p>
            )}
          </>
        )
      )}
    </section>
  );
}

function IntakeCommand() {
  const { scope } = useWorkspace();
  const [params] = useSearchParams();
  const definition = workflows.find((item) => item.formKey === params.get("workflow"));
  const target = params.get("target") ?? undefined;
  const loaded = useQuery({
    queryKey: scope.key("intake-command-source", target),
    enabled: !!target,
    queryFn: ({ signal }) => detail(target!, signal),
    retry: false,
    gcTime: 0,
  });
  const saved = useQuery({
    queryKey: scope.key("workflow-recovery", params.get("resume")),
    enabled: params.has("resume"),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/operator/recovery/{record_id}", {
          signal,
          params: { path: { record_id: params.get("resume")! } },
        }),
      ),
    retry: false,
  });
  if (!definition?.formKey.startsWith("intake."))
    return <p role="alert">Unknown source command.</p>;
  if (definition.sourceKind && !target)
    return <p role="alert">Select the owning source before this command.</p>;
  if (target && loaded.isPending) return <p role="status">Loading audited source context…</p>;
  const originalOnly =
    saved.data?.formKey === definition.formKey &&
    saved.data.sourceId === (target ?? null) &&
    ["outcome_unknown", "reconciled"].includes(saved.data.status);
  if (loaded.error && params.has("resume") && saved.isPending)
    return <p role="status">Loading original source attempt…</p>;
  if (loaded.error && !originalOnly)
    return <p role="alert">Retained source unavailable: {loaded.error.message}</p>;
  const current = loaded.data;
  if (current && current.technicalStatus !== "ready" && !originalOnly)
    return (
      <p role="alert">
        This source cannot accept new operator changes. Its original attempt can still be recovered.
      </p>
    );
  const initial = current
    ? {
        ...current.evidence,
        occurredAtUtc: current.evidence.occurredAtContext,
        originSystem: current.provenance.originSystem,
        expectedEvidenceRevisionId: current.evidenceRevisionId,
        expectedStatus: current.attentionStatus,
      }
    : {
        sourceKind: "email_message",
        channel: "email",
        occurredAtUtc: new Date().toISOString(),
        originSystem: "local_operator",
        participants: [],
        attachments: [],
      };
  const useStructuredFields = [
    "intake.source.import",
    "intake.source.admit",
    "intake.source.correct",
    "intake.source.supersede",
  ].includes(definition.formKey);
  return (
    <CommandLoader
      definition={definition}
      sourceId={target}
      revision={current?.sourceRevision ?? 0}
      initial={initial}
      renderFields={
        useStructuredFields
          ? (values, locked, onChange) => (
              <IntakeSourceFields
                formKey={definition.formKey}
                values={values}
                disabled={locked}
                onChange={(next) => onChange(record(next))}
              />
            )
          : undefined
      }
      returnTo={
        target ? `/conversations?intake=true&source=${target}` : "/conversations?intake=true"
      }
      reviewSource={async () => {
        const value = await detail(target!);
        return { revision: value.sourceRevision, value };
      }}
    />
  );
}
