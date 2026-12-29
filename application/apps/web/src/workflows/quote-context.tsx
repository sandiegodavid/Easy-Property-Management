import { useQuery } from "@tanstack/react-query";
import { useEffect, useState, type ReactNode } from "react";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { api } from "@epm/contracts";
import { ResponsiveTable } from "@epm/ui";
import { record, scalar } from "@epm/contracts/workflows";
import { useWorkspace } from "../app/workspace-gate";
import { cents, MoneyFacts } from "./money-presentation";
import { readResult } from "./reads";
import { CommandLinks, workflowUrl } from "./command";
import { formatHomeTime } from "../shared/home-time";
import { formatUsd } from "../shared/presentation";

export function assignmentProblem(values: Record<string, unknown>) {
  if (!values.quoteId && !scalar(values.selectionReason, "").trim())
    return "Explain why you chose this provider.";
  if (
    values.replacesAssignmentId &&
    !(values.replacementConfirmed === true && scalar(values.endReason, "").trim())
  )
    return "Confirm that you’re ending the current assignment and explain why you’re replacing it.";
  return undefined;
}

export function quoteProblem(values: Record<string, unknown>) {
  const start = scalar(values.earliestWorkStartOn, ""),
    finish = scalar(values.estimatedWorkFinishOn, "");
  if (!!start !== !!finish || (start && finish < start))
    return "Quoted work dates require both earliest start and estimated finish, with finish on or after start.";
  return undefined;
}

export function QuoteCommandContext({
  values,
  source,
  renderAssignment,
  onEligibility,
  openProviderSetup,
  onSelectProvider,
  onProviderChoice,
  retryProviderChoices,
}: {
  values: Record<string, unknown>;
  source: Record<string, unknown>;
  renderAssignment?: (providerSelectionStatus?: string) => ReactNode;
  onEligibility?: (value: { id: string; problem?: string }) => void;
  onProviderChoice?: (choice: { id: string; label: string }) => void;
  retryProviderChoices?: () => void;
  onSelectProvider?: (id: string) => void;
  openProviderSetup?: (url: string, select?: boolean) => void;
}) {
  const { scope } = useWorkspace();
  const id = scalar(values.providerPartyId, "");
  const provider = useQuery({
    queryKey: scope.key("quote-provider-review", id),
    enabled: !!id,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers/{party_id}", { signal, params: { path: { party_id: id } } }),
      ),
  });
  const name = provider.data?.party.displayName;
  useEffect(() => {
    if (id && name) onProviderChoice?.({ id, label: name });
  }, [id, name, onProviderChoice]);
  const problem = !id
    ? "Choose a provider."
    : provider.isPending
      ? "Checking provider eligibility…"
      : provider.isError
        ? "Retry the provider details before assigning work."
        : provider.data?.profile.archivedAt || provider.data?.party.archivedAt
          ? "Choose an active provider."
          : !provider.data?.profile.officialIds.length
            ? "Add an official ID before assigning this provider."
            : undefined;
  useEffect(() => {
    onEligibility?.({ id, problem });
  }, [id, onEligibility, problem]);
  const [search, setSearch] = useState("");
  const matches = useQuery({
    queryKey: scope.key("maintenance-provider-search", search),
    enabled: !!search.trim(),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/providers", {
          signal,
          params: { query: { search: search.trim(), archiveState: "active", limit: 15 } },
        }),
      ),
  });
  const activeQuotes = (Array.isArray(source.quotes) ? source.quotes.map(record) : []).filter(
    (item) => !item.withdrawnAt,
  );
  const quote = activeQuotes.find((item) => item.id === values.quoteId);
  const issueId = scalar(source.id, "");
  return (
    <>
      {renderAssignment && issueId && activeQuotes.length === 0 && (
        <p className="field-hint">
          Have a written quote?{" "}
          <Link to={workflowUrl("maintenance.quote.create", issueId)}>Record a quote first</Link>.
        </p>
      )}
      {!id && (
        <p className="field-hint">
          Provider not listed yet?{" "}
          {openProviderSetup ? (
            <button
              type="button"
              onClick={() => openProviderSetup("/providers?workflow=provider.create", true)}
            >
              New provider
            </button>
          ) : (
            <Link to="/providers?workflow=provider.create">New provider</Link>
          )}
        </p>
      )}
      {retryProviderChoices && (
        <p role="alert">
          The provider list is unavailable.{" "}
          <button type="button" onClick={retryProviderChoices}>
            Retry provider list
          </button>
        </p>
      )}
      {onSelectProvider && (
        <details>
          <summary>Find a provider by name</summary>
          <label>
            Provider name
            <input
              type="search"
              value={search}
              onChange={(event) => setSearch(event.target.value)}
            />
          </label>
          {matches.isError && (
            <p role="alert">
              Search unavailable.{" "}
              <button type="button" onClick={() => void matches.refetch()}>
                Retry provider search
              </button>
            </p>
          )}
          {search.trim() && matches.isPending && <p role="status">Finding providers…</p>}
          {matches.data?.items.length === 0 && <p>No matching providers.</p>}
          {matches.data?.items.map(({ party }) => (
            <button
              key={party.id}
              type="button"
              onClick={() => {
                onProviderChoice?.({ id: party.id, label: party.displayName });
                onSelectProvider(party.id);
                setSearch("");
              }}
            >
              {party.displayName}
            </button>
          ))}
        </details>
      )}
      {renderAssignment?.(provider.data?.profile.selectionStatus)}
      {(provider.data || provider.error || quote) && (
        <section aria-label="Selected provider and quote" className="record-detail-note">
          {provider.error && (
            <p role="alert">
              Provider details are unavailable.{" "}
              <button type="button" onClick={() => void provider.refetch()}>
                Retry provider details
              </button>
            </p>
          )}
          {provider.data && (
            <p>
              <Link to={`/providers/${id}/details`}>View provider details</Link>
            </p>
          )}
          {renderAssignment && provider.data && !provider.data.profile.officialIds.length && (
            <p>
              {openProviderSetup && (
                <button
                  type="button"
                  onClick={() =>
                    openProviderSetup(
                      `/providers?workflow=provider.profile.patch&target=${id}#provider-official-ids`,
                      true,
                    )
                  }
                >
                  Add official ID
                </button>
              )}
            </p>
          )}
          {quote && (
            <MoneyFacts value={quote} fields={["scopeSummary", "amountMinor", "validThrough"]} />
          )}
          {quote && quote.providerPartyId !== values.providerPartyId && (
            <p role="alert">
              Choose a quote from the selected provider, or assign without a quote.
            </p>
          )}
        </section>
      )}
    </>
  );
}

export function QuoteComparison({
  id,
  active,
  documents,
}: {
  id: string;
  active: boolean;
  documents: (quoteId: string) => ReactNode;
}) {
  const { scope } = useWorkspace();
  const [offset, setOffset] = useState(0);
  const result = useQuery({
    queryKey: scope.key("maintenance-quote-comparison", id, offset),
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/maintenance-issues/{issue_id}/quote-comparison", {
          signal,
          params: { path: { issue_id: id }, query: { offset } },
        }),
      ),
  });
  return (
    <section aria-label="Quote comparison" className="issue-detail-section maintenance-quotes">
      <div className="record-detail-heading">
        <h3>Provider quotes</h3>
        {active && (
          <Link className="button-link" to={workflowUrl("maintenance.quote.create", id)}>
            Record quote
          </Link>
        )}
      </div>
      {offset > 0 && (
        <button type="button" onClick={() => setOffset(offset - 50)}>
          Previous quotes
        </button>
      )}
      {result.data?.nextOffset != null && (
        <button type="button" onClick={() => setOffset(offset + 50)}>
          Next quotes
        </button>
      )}
      {result.isPending && <p role="status">Loading bounded comparison…</p>}
      {result.error && <p role="alert">Comparison unavailable: {result.error.message}</p>}
      {result.data?.quotes.length === 0 && <p>No quotes recorded yet.</p>}
      {!!result.data?.quotes.length && (
        <>
          <p className="ui-muted quote-comparison-caption">
            Received quotes — compare each offer before assigning work
          </p>
          <ResponsiveTable
            label="Provider quote comparison table"
            stickyFirstColumn
            stackOnMobile
            className="maintenance-quote-scroll"
          >
            <table className="maintenance-quote-table">
              <caption className="ui-sr-only">
                Received quotes — compare each offer before assigning work
              </caption>
              <thead>
                <tr>
                  {[
                    "Provider / quote",
                    "Work included",
                    "Quoted total",
                    "Work dates and terms",
                    "Status and actions",
                  ].map((heading) => (
                    <th scope="col" key={heading}>
                      {heading}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {result.data.quotes.map((quote) => (
                  <tr key={quote.id}>
                    <th scope="row" className="quote-provider-cell">
                      <Link to={`/providers/${quote.providerPartyId}/details`}>
                        {quote.providerDisplayNameSnapshot}
                      </Link>
                      <span className="quote-secondary">{quote.label}</span>
                      {(quote.currentPartyState === "archived" ||
                        quote.currentProviderProfileState === "archived") && (
                        <span className="quote-secondary">Provider archived</span>
                      )}
                    </th>
                    <td data-label="Work included">{quote.scopeSummary}</td>
                    <td data-label="Quoted total" className="quote-total">
                      {formatUsd(cents(quote.amountMinor))}
                    </td>
                    <td data-label="Work dates and terms">
                      {quote.earliestWorkStartOn && quote.estimatedWorkFinishOn ? (
                        <p>
                          <strong>Estimated work:</strong> {quote.earliestWorkStartOn} –{" "}
                          {quote.estimatedWorkFinishOn}
                        </p>
                      ) : (
                        <p>No work dates supplied.</p>
                      )}
                      <p>
                        <strong>Received:</strong> {quote.receivedOn}
                      </p>
                      {quote.validThrough && (
                        <p>
                          <strong>Valid through:</strong> {quote.validThrough}
                        </p>
                      )}
                      {quote.termsNotes && <p>{quote.termsNotes}</p>}
                      <details>
                        <summary>Documents and history ({quote.documentCount})</summary>
                        {quote.replacesQuoteId && (
                          <p>Replaces an earlier quote; the original remains in this comparison.</p>
                        )}
                        {quote.withdrawnAt && (
                          <p>
                            Withdrawn {formatHomeTime(quote.withdrawnAt)}
                            {quote.withdrawalReason ? ` · ${quote.withdrawalReason}` : ""}
                          </p>
                        )}
                        {documents(quote.id)}
                        <Link
                          state={{ returnTo: `/maintenance?record=issue&id=${id}` }}
                          to={`${workflowUrl("file.upload")}&entityType=maintenance_quote&entityId=${quote.id}&purpose=supporting_document`}
                        >
                          Attach supporting document
                        </Link>
                      </details>
                    </td>
                    <td data-label="Status and actions" className="quote-status-cell">
                      <span className="maintenance-record-status">
                        {quote.withdrawnAt
                          ? "Withdrawn"
                          : quote.declinedAt
                            ? "Declined"
                            : "Received"}
                      </span>
                      {quote.isCurrentAssignment && <p>Currently assigned</p>}
                      {quote.isHistoricalAssignment && <p>Previously assigned</p>}
                      {active &&
                        (quote.withdrawnAt || quote.declinedAt ? (
                          <p>
                            <Link
                              to={`${workflowUrl("maintenance.quote.create", id)}&replacesQuoteId=${quote.id}`}
                            >
                              {quote.declinedAt
                                ? "Replace declined quote"
                                : "Replace withdrawn quote"}
                            </Link>
                          </p>
                        ) : !quote.isCurrentAssignment ? (
                          <>
                            <p>
                              <Link
                                className="button-link"
                                to={`${workflowUrl("maintenance.assignment.create", id)}&quoteId=${quote.id}&providerPartyId=${quote.providerPartyId}`}
                              >
                                Assign this quote
                              </Link>
                            </p>
                            <CommandLinks
                              target={id}
                              child={quote.id}
                              keys={["maintenance.quote.decline", "maintenance.quote.withdraw"]}
                              title={`Actions for ${quote.label}`}
                              asButtons
                              collapsible={false}
                            />
                          </>
                        ) : null)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </ResponsiveTable>
        </>
      )}
    </section>
  );
}
