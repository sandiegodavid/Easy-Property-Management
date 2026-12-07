import { useQuery } from "@tanstack/react-query";
import { useLocation, useSearchParams } from "react-router-dom";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { SourceWorkflowLink as Link } from "../shared/home-navigation";
import { leaseLastCoveredOn } from "../shared/lease-dates";
import { usePropertyRecord } from "../shared/use-property-record";
import { formatDate, formatUsd } from "../shared/presentation";
import { CommandLinks, workflowUrl } from "./command";
import { DepositFilters } from "./deposit-context";
import { depositQueueStages } from "./deposit-settlement-state";
import {
  MONEY_DIRECTORY_PAGE_SIZE,
  MoneyPropertyPages,
  MoneyResultsPager,
} from "./money-property-pages";
import { moneyRecordUrl } from "./money-records";
import { MONEY_PAGE_SIZE } from "./money-presentation";
import { readResult } from "./reads";

type Deposit = components["schemas"]["DepositDirectoryItem"];

const steps = {
  additional_receipts: { action: "Review settlement correction", amount: "New receipts" },
  review_evidence: { action: "Review deduction evidence", amount: "Received" },
  review_draft: { action: "Review settlement draft", amount: "Received" },
  excess_refunds: { action: "Review refunds", amount: "Refunded over approval" },
  completed_balance: { action: "Review completed settlement", amount: "Unresolved refund" },
  replace_settlement: { action: "Review voided settlement", amount: "Already refunded" },
  record_refund: { action: "Record deposit refund", amount: "Refund still due" },
  complete_settlement: { action: "Complete deposit settlement", amount: "Refunded" },
  continue_settlement: { action: "Continue settlement", amount: "Received" },
  prepare_settlement: { action: "Prepare deposit settlement", amount: "Received" },
  received_overage: { action: "Review deposit overage", amount: "Collected overage" },
  record_payment: { action: "Record deposit payment", amount: "Still to collect" },
  view_account: { action: "View security deposit", amount: "Received" },
  view_completed: { action: "View completed settlement", amount: "Refunded" },
  open_dispute: { action: "Review disputed settlement", amount: "Disputed" },
} satisfies Record<Deposit["queueReason"], { action: string; amount: string }>;

function DepositQueueCard({ item }: { item: Deposit }) {
  const { scope } = useWorkspace();
  const leaseEnd = leaseLastCoveredOn(item.leaseEndsOn);
  const account = moneyRecordUrl("deposit", item.id);
  const settlement = item.settlementId ? moneyRecordUrl("settlement", item.settlementId) : account;
  const step = steps[item.queueReason];
  const actions = {
    record_payment: workflowUrl("finance.deposit_receipt.create", item.id),
    prepare_settlement: workflowUrl("finance.deposit_settlement.create", item.id),
    record_refund: workflowUrl(
      "finance.deposit_refund.create",
      item.id,
      item.settlementId ?? undefined,
    ),
    complete_settlement: workflowUrl(
      "finance.deposit_settlement.complete",
      item.id,
      item.settlementId ?? undefined,
    ),
  };
  const command = actions[item.queueReason as keyof typeof actions];
  const actionTo = command
    ? scope.canWrite
      ? command
      : undefined
    : item.queueReason === "replace_settlement" && item.replacementSourceSettlementId
      ? moneyRecordUrl("settlement", item.replacementSourceSettlementId)
      : settlement !== account
        ? settlement
        : item.queueReason === "received_overage"
          ? account
          : undefined;
  return (
    <article className="money-record-card">
      <header className="money-record-header">
        <h4>
          <Link
            to={account}
            id={`deposit-account-${item.id}`}
            data-restore-record-focus
            aria-describedby={`deposit-lease-${item.id}`}
          >
            {item.rentalName}
          </Link>
        </h4>
      </header>
      <div>
        <p className="money-record-date">{item.propertyName}</p>
        <p className="money-record-date" id={`deposit-lease-${item.id}`}>
          Lease <time dateTime={item.leaseStartsOn}>{formatDate(item.leaseStartsOn)}</time>
          {leaseEnd ? (
            <>
              {" "}
              – <time dateTime={leaseEnd}>{formatDate(leaseEnd)}</time>
            </>
          ) : (
            " · Month-to-month"
          )}
        </p>
        <dl className="ui-facts">
          {item.queueAmount !== null && (
            <div>
              <dt>{step.amount}</dt>
              <dd>
                <strong>{formatUsd(item.queueAmount)}</strong>
              </dd>
            </div>
          )}
          <div>
            <dt>Agreed deposit</dt>
            <dd>{formatUsd(item.agreedAmount)}</dd>
          </div>
          <div>
            <dt>
              {item.queueReason === "replace_settlement"
                ? "Previous deadline"
                : "Recorded deadline"}
            </dt>
            <dd>
              {item.settlementDueOn ? (
                <time dateTime={item.settlementDueOn}>{formatDate(item.settlementDueOn)}</time>
              ) : (
                "Not recorded"
              )}
              {item.deadlineState === "overdue" && (
                <>
                  {" "}
                  <span className="record-pill">Overdue</span>
                </>
              )}
              {item.deadlineState === "due_today" && (
                <>
                  {" "}
                  <span className="record-pill">Due today</span>
                </>
              )}
            </dd>
          </div>
        </dl>
      </div>
      <footer>
        {actionTo ? (
          <Link
            className="button-link"
            to={actionTo}
            id={`deposit-action-${item.id}`}
            data-restore-record-focus
            aria-describedby={`deposit-lease-${item.id}`}
          >
            {step.action}
          </Link>
        ) : (
          <p className="money-record-date">
            {item.queueReason === "view_account" ? "No action needed" : step.action}
          </p>
        )}
      </footer>
    </article>
  );
}

export function DepositQueue() {
  const { scope } = useWorkspace();
  const location = useLocation();
  const [params, setParams] = useSearchParams();
  const readParams = new URLSearchParams(params);
  readParams.delete("depositPages");
  const pages = new URLSearchParams(params.get("depositPages") ?? "");
  const leaseId = params.get("leaseId") ?? undefined;
  const propertyId = params.get("propertyId") ?? undefined;
  const property = usePropertyRecord(propertyId ?? "");
  const ownerId = params.get("ownerId") ?? undefined;
  const cursor = params.get("cursor") ?? undefined;
  const queueStage = depositQueueStages.find(
    ({ value }) => value === params.get("queueStage"),
  )?.value;
  const settlementStatus = (["draft", "approved", "completed"] as const).find(
    (value) => value === params.get("settlementStatus"),
  );
  const deadlineState = (["due", "due_today", "overdue", "complete"] as const).find(
    (value) => value === params.get("deadlineState"),
  );
  const dueWithin = params.get("dueWithinDays") === "7" ? 7 : undefined;
  const attentionHorizon = params.has("attentionHorizonDays")
    ? Number(params.get("attentionHorizonDays"))
    : undefined;
  const unresolved = params.get("unresolvedBalance");
  const result = useQuery({
    queryKey: scope.key("money-directory", "deposits", readParams.toString()),
    enabled: !ownerId || !!propertyId,
    retry: false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/security-deposits", {
          signal,
          params: {
            query: {
              leaseId,
              propertyId,
              cursor,
              queueStage,
              settlementStatus,
              deadlineState,
              dueWithinDays: dueWithin,
              attentionHorizonDays: attentionHorizon,
              spaceId: params.get("spaceId") ?? undefined,
              unresolvedBalance:
                unresolved === "true" ? true : unresolved === "false" ? false : undefined,
              pageSize: MONEY_DIRECTORY_PAGE_SIZE,
            },
          },
        }),
      ),
  });
  const changeCursor = (value?: string) => {
    const next = new URLSearchParams(params);
    next.delete("depositPages");
    if (value) next.set("cursor", value);
    else next.delete("cursor");
    setParams(next, { state: location.state as unknown });
  };
  return (
    <>
      {propertyId && !leaseId && (
        <p>
          Whole-property deposit queue for {property.data?.displayName ?? "the selected property"}.
        </p>
      )}
      {ownerId && (
        <nav aria-label="Deposit scope links">
          <Link to={`/owners/${ownerId}/money`}>Back to owner money</Link>{" "}
          <Link to="/money?tab=deposits">Open workspace deposits</Link>
        </nav>
      )}
      <DepositFilters />
      {attentionHorizon !== undefined && (
        <p>
          Showing deposit work from Home for the next {attentionHorizon} days, including overdue
          work.
        </p>
      )}
      {ownerId && !propertyId ? (
        <p>Select a property to view its security deposits.</p>
      ) : (
        <>
          {leaseId && <Link to={`/leases/${leaseId}`}>Lease and rent terms</Link>}
          <CommandLinks
            keys={["finance.deposit_receipt.create_for_lease"]}
            query={{ leaseId, propertyId }}
            title="Money actions"
            asButtons
            collapsible={false}
          />
          {result.isFetching && <p role="status">Loading security deposits…</p>}
          {result.isError && (
            <div role="alert">
              <p>Security deposits are unavailable.</p>
              <button
                type="button"
                onClick={() => (cursor ? changeCursor() : void result.refetch())}
              >
                Restart with these filters
              </button>
            </div>
          )}
          {!result.isError && result.data?.items.length === 0 && (
            <p>No security deposits match these filters.</p>
          )}
          {!result.isError &&
            depositQueueStages.map(({ value, label }) => {
              const accounts = result.data?.items.filter((item) => item.queueStage === value) ?? [];
              if (!accounts.length) return null;
              const count = result.data?.queueCounts[value] ?? accounts.length;
              const page = Math.min(
                Math.floor((accounts.length - 1) / MONEY_PAGE_SIZE),
                Math.max(0, parseInt(pages.get(value) ?? "", 10) || 0),
              );
              const visibleCount = Math.min(
                MONEY_PAGE_SIZE,
                accounts.length - page * MONEY_PAGE_SIZE,
              );
              return (
                <section key={value} aria-label={label} className="money-property-group">
                  <header className="money-property-group-heading">
                    <h3>{label}</h3>
                    <span>
                      {visibleCount < count ? `Showing ${visibleCount} of ` : ""}
                      {count} {count === 1 ? "deposit" : "deposits"}
                    </span>
                  </header>
                  <MoneyPropertyPages
                    items={accounts}
                    name={label}
                    page={page}
                    onPage={(page) => {
                      const next = new URLSearchParams(params);
                      if (page) pages.set(value, String(page));
                      else pages.delete(value);
                      if (pages.size) next.set("depositPages", pages.toString());
                      else next.delete("depositPages");
                      setParams(next, {
                        replace: true,
                        preventScrollReset: true,
                        state: location.state as unknown,
                      });
                    }}
                  >
                    {(visible) => (
                      <div className="money-record-list">
                        {visible.map((item) => (
                          <DepositQueueCard key={item.id} item={item} />
                        ))}
                      </div>
                    )}
                  </MoneyPropertyPages>
                </section>
              );
            })}
          {!result.isError && (
            <MoneyResultsPager
              cursor={cursor}
              nextCursor={result.data?.nextCursor}
              onPage={changeCursor}
            />
          )}
        </>
      )}
    </>
  );
}
