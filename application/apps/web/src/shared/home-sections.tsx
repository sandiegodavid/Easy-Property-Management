import { useState, type ReactNode } from "react";
import type { components } from "@epm/contracts/generated";
import { AsyncRegion, type AsyncState } from "@epm/ui";
import type { Attention, HomeRead, HomeFilters } from "./home-transport";
import { collectionUrl, HomeSourceLink } from "./home-navigation";
import { homeActionLabel, homeItemUrl, viewConcernFollowUpLabel } from "./home-source-actions";
import { useHomeCardItems } from "./home-card-items";
import {
  formatHomeCardSchedule,
  formatHomeSchedule as temporal,
  formatHomeTime,
} from "./home-time";
import { formatDate, formatUsd } from "./presentation";
import { cents } from "../workflows/money-presentation";

type Schema = components["schemas"];
type Collection = Schema["AvailableCollection"] | Schema["UnavailableCollection"];
type Capture = Schema["Capture"];
type Read = Pick<
  HomeRead<unknown>,
  "kind" | "message" | "updating" | "stale" | "elapsed" | "retry"
>;
const label = (value: string) => value.replaceAll("_", " ");
const isUrgentItem = (item: Schema["HomeItem"]) =>
  item.reasons.some((reason) => reason.priority === "urgent");

function HomeRegion({
  id,
  title,
  capture,
  unavailable,
  read,
  stale = false,
  headingAction,
  showHeading = true,
  children,
}: {
  id?: string;
  title: string;
  capture?: Capture;
  unavailable?: string;
  read: Read;
  stale?: boolean;
  headingAction?: ReactNode;
  showHeading?: boolean;
  children?: ReactNode;
}) {
  const retry = (
    <button disabled={read.updating} onClick={read.retry}>
      Retry {title}
    </button>
  );
  const wait =
    read.elapsed >= 2
      ? `Still loading ${title} (${read.elapsed} seconds). Other destinations remain available.`
      : `Loading ${title}…`;
  let state: AsyncState;
  if (unavailable)
    state = {
      kind: "unavailable",
      message: `${title} unavailable: ${label(unavailable)}.`,
      recovery: retry,
    };
  else if (!capture)
    state =
      read.kind === "failed"
        ? { kind: "error", message: read.message ?? `${title} unavailable.`, recovery: retry }
        : { kind: "loading", message: wait };
  else if ((read.kind === "failed" && !read.updating) || stale || capture.freshness === "stale")
    state = {
      kind: "stale",
      asOf: capture.asOf,
      message: `Stale — ${read.message ?? "An updated list is available. Showing the previous list until you choose to update it."}`,
      recovery: retry,
    };
  else if (read.updating)
    state = {
      kind: "refreshing",
      asOf: capture.asOf,
      message:
        read.elapsed >= 2
          ? `${wait} Showing information from ${formatHomeTime(capture.asOf)}.`
          : `Updating — showing information from ${formatHomeTime(capture.asOf)}.`,
    };
  else state = { kind: "success", asOf: capture.asOf };
  return (
    <div id={id} className="home-section">
      <AsyncRegion
        title={title}
        showHeading={showHeading}
        headingAction={headingAction}
        state={state}
        formatTimestamp={formatHomeTime}
        showCaptureTime={false}
        footer={
          capture && (
            <p className="ui-muted home-capture">
              {unavailable ? `Unavailable · ${capture.readMode} · ` : ""}As of{" "}
              <time dateTime={capture.asOf}>{formatHomeTime(capture.asOf)}</time>
            </p>
          )
        }
      >
        {children}
      </AsyncRegion>
      {!capture && read.kind !== "failed" && (
        <div className="home-skeleton" aria-hidden="true">
          {[1, 2, 3, 4, 5].map((id) => (
            <div key={id} />
          ))}
        </div>
      )}
    </div>
  );
}

function HomeRow({ item, calendar = false }: { item: Schema["HomeItem"]; calendar?: boolean }) {
  const when = item.followUp ?? item.taskDeadline ?? item.sourceDeadline;
  const assessedOn = item.reasons.find(({ code }) => code === "unpaid_late_fee")?.on;
  const urgent = !calendar && isUrgentItem(item);
  const url = homeItemUrl(item);
  const title = item.title;
  const overdueRent =
    item.source.kind === "rent_expectation" &&
    item.collection === "needs_action" &&
    item.reasons.some(({ code }) => code === "overdue")
      ? item.outstandingMinor
      : null;
  const feeBalance = item.lateFees?.remainingMinor ?? 0;
  const actionLabel = calendar ? "View" : homeActionLabel(item);
  const concernTask =
    item.source.kind === "owner_concern" ? item.children[0]?.target.source : undefined;
  const locationLabel =
    item.source.kind === "coverage" && item.propertyName && item.title.includes(item.propertyName)
      ? item.spaceName && !item.title.includes(item.spaceName)
        ? item.spaceName
        : null
      : `${item.propertyName ?? "Workspace-level"}${item.spaceName ? ` / ${item.spaceName}` : ""}`;
  const badges: { label: string; attention?: boolean; title?: string }[] = [
    ...(item.source.kind === "deposit_account" ? [{ label: "Deposit" }] : []),
    ...(item.source.kind === "coverage"
      ? [{ label: label(item.source.area).replace(/^./, (character) => character.toUpperCase()) }]
      : []),
    ...(locationLabel ? [{ label: locationLabel }] : []),
    ...(item.propertyArchived ? [{ label: "Archived" }] : []),
    ...(when ? [{ label: formatHomeCardSchedule(when), title: temporal(when) }] : []),
    ...(assessedOn ? [{ label: `Assessed for ${formatDate(assessedOn)}` }] : []),
    ...(item.outstandingMinor != null && overdueRent == null
      ? [
          {
            label:
              item.source.kind === "deposit_account"
                ? formatUsd(cents(item.outstandingMinor))
                : `${formatUsd(cents(item.outstandingMinor))} ${item.source.kind === "late_fee_assessment" ? "remaining" : "due"}`,
            attention: true,
          },
        ]
      : []),
    ...(item.childCount > 0 ? [{ label: `${item.childCount} linked` }] : []),
    ...(calendar
      ? []
      : item.reasons
          .filter(
            (reason) =>
              reason.code !== "unpaid_late_fee" &&
              !(urgent && reason.code === "urgent") &&
              (reason.code !== "deposit_work" ||
                reason.priority === "today" ||
                reason.priority === "overdue"),
          )
          .map((reason) => ({
            label:
              reason.code === "deposit_work"
                ? reason.priority === "today"
                  ? "Due today"
                  : "Overdue"
                : label(reason.code).replace(/^./, (character) => character.toUpperCase()),
            attention: reason.priority === "urgent" || reason.priority === "overdue",
          }))),
  ];
  const content = (
    <>
      <span className="home-item-main">
        <span className="home-item-title">
          {urgent && <span className="ui-urgent-badge">Urgent</span>}
          <strong>{title}</strong>
        </span>
        <span className="ui-summary-badges">
          {badges.map((badge, index) => (
            <span
              key={`${badge.label}:${index}`}
              className="record-pill"
              title={badge.title}
              data-attention={badge.attention ? "true" : undefined}
            >
              {badge.label}
            </span>
          ))}
        </span>
      </span>
      {url && <span className="ui-sr-only"> — {actionLabel}</span>}
    </>
  );
  if (overdueRent != null && url) {
    return (
      <li>
        <article className="home-item-card home-rent-balances">
          <HomeSourceLink className="home-rent-record" to={url}>
            {content}
          </HomeSourceLink>
          <dl>
            <div>
              <dt>Overdue rent</dt>
              <dd>{formatUsd(cents(overdueRent))}</dd>
            </div>
            <div>
              <dt>Unpaid late fees</dt>
              <dd>{formatUsd(cents(feeBalance))}</dd>
            </div>
            <div>
              <dt>Total due</dt>
              <dd>
                <strong>{formatUsd(cents(BigInt(overdueRent) + BigInt(feeBalance)))}</strong>
              </dd>
            </div>
          </dl>
          {item.lateFees && (
            <footer className="home-fee-links">
              {item.lateFees.preview.map((fee) => (
                <HomeSourceLink key={fee.id} to={`/money?record=late_fee_assessment&id=${fee.id}`}>
                  Review late fee · {formatDate(fee.assessedOn)}
                  <span className="ui-sr-only">
                    {" "}
                    · {locationLabel} · {title}
                  </span>
                </HomeSourceLink>
              ))}
              {item.lateFees.matchingTotal > item.lateFees.preview.length && (
                <HomeSourceLink to={`${url}#rent-period-late-fees`}>
                  View all {item.lateFees.matchingTotal} late fees
                </HomeSourceLink>
              )}
            </footer>
          )}
        </article>
      </li>
    );
  }
  if (url && concernTask?.kind === "task") {
    return (
      <li>
        <article className="home-item-card home-concern-actions">
          <HomeSourceLink to={url}>{content}</HomeSourceLink>
          <HomeSourceLink to={`/tasks?record=task&id=${encodeURIComponent(concernTask.id)}`}>
            {viewConcernFollowUpLabel}
          </HomeSourceLink>
        </article>
      </li>
    );
  }
  return (
    <li>
      {url ? (
        <HomeSourceLink className="home-item-card" to={url}>
          {content}
        </HomeSourceLink>
      ) : (
        <div className="home-item-card">{content}</div>
      )}
    </li>
  );
}

export function HomeCollection({
  id,
  title,
  collection,
  read,
  assurance = false,
  urgent,
  stale = false,
  filters,
  allItems = false,
  maxPreviewItems,
  showHeading = true,
  directCollection,
}: {
  id?: string;
  title: string;
  collection?: Collection;
  read: Read;
  assurance?: boolean;
  urgent?: number;
  stale?: boolean;
  filters?: HomeFilters;
  allItems?: boolean;
  maxPreviewItems?: number;
  showHeading?: boolean;
  directCollection?: Schema["Collection"];
}) {
  const captureCurrent =
    read.kind === "available" &&
    !read.updating &&
    !read.stale &&
    !stale &&
    collection?.capture.freshness === "checked";
  const extra = useHomeCardItems(collection, allItems, captureCurrent);
  const rawItems =
    collection?.status === "available"
      ? [...(allItems && extra.index ? [] : collection.items), ...extra.items]
      : [];
  const items = [
    ...rawItems.filter(isUrgentItem),
    ...rawItems.filter((item) => !isUrgentItem(item)),
  ];
  const available = collection?.status === "available" ? collection : undefined;
  const previewCapped =
    maxPreviewItems != null &&
    available != null &&
    (items.length > maxPreviewItems || available.matchingTotal > maxPreviewItems);
  const visibleItems =
    maxPreviewItems != null && items.length > maxPreviewItems
      ? items.slice(0, maxPreviewItems)
      : items;
  const undated = visibleItems.filter(isUndatedTaskForReview);
  const mainItems = undated.length
    ? visibleItems.filter((item) => !isUndatedTaskForReview(item))
    : visibleItems;
  const urgentCount = Math.max(urgent ?? 0, rawItems.filter(isUrgentItem).length);
  const link = (kind: Schema["Collection"], selected: HomeFilters, className?: string) => (
    <HomeSourceLink
      className={className}
      to={collectionUrl(kind, selected)}
      collectionCursor={
        available?.viewAllTarget.horizonDays === selected.horizonDays &&
        (available.viewAllTarget.scope.propertyId ?? undefined) === selected.propertyId
          ? available.viewAllCursor
          : undefined
      }
    >
      View all {title}
      {available &&
        ` (${available.matchingTotal} ${available.matchingTotal === 1 ? "item" : "items"})`}
    </HomeSourceLink>
  );
  return (
    <HomeRegion
      id={id}
      title={title}
      showHeading={showHeading}
      capture={collection?.capture}
      read={read}
      stale={stale}
      headingAction={
        directCollection && filters && (available || read.kind === "loading")
          ? link(directCollection, filters)
          : undefined
      }
      unavailable={collection?.status === "unavailable" ? collection.reasonCode : undefined}
    >
      {collection?.status === "available" && (
        <>
          {filters && !directCollection && !previewCapped && link(collection.collection, filters)}
          {!filters && (
            <p>
              {collection.matchingTotal} {collection.matchingTotal === 1 ? "item" : "items"}
            </p>
          )}
          {urgentCount > 0 && (
            <p className="home-urgent-callout" role="status">
              <strong>
                {urgentCount} urgent {urgentCount === 1 ? "item" : "items"}
              </strong>{" "}
              — prioritized at the top.
            </p>
          )}
          {undated.length > 0 && mainItems.length > 0 && (
            <p className="home-review-callout" role="status">
              <strong>
                {undated.length} undated {undated.length === 1 ? "task" : "tasks"}
              </strong>{" "}
              needing review — <a href="#needs-review">Jump to Needs review</a>
            </p>
          )}
          {visibleItems.length === 0 ? (
            <p>
              {assurance
                ? "No immediate actions in recorded information."
                : "No matching items in this displayed response."}
            </p>
          ) : (
            <>
              {mainItems.length > 0 && (
                <ul className="home-item-list">
                  {mainItems.map((item) => (
                    <HomeRow
                      key={item.key}
                      item={item}
                      calendar={collection.collection === "appointments"}
                    />
                  ))}
                </ul>
              )}
              {undated.length > 0 && (
                <>
                  <h3 id="needs-review" className="home-sublist-heading">
                    Needs review
                  </h3>
                  <p className="home-sublist-note">Open tasks without a due date.</p>
                  <ul aria-label="Undated tasks needing review" className="home-item-list">
                    {undated.map((item) => (
                      <HomeRow key={item.key} item={item} />
                    ))}
                  </ul>
                </>
              )}
            </>
          )}
          {!previewCapped && extra.index > 0 && (
            <button onClick={extra.previous}>Previous items</button>
          )}
          {!previewCapped && extra.more && (
            <button ref={extra.boundary} disabled={extra.loading} onClick={extra.advance}>
              More items
            </button>
          )}
          {!previewCapped && extra.loading && <p role="status">Loading remaining {title} items…</p>}
          {!previewCapped && extra.failed && (
            <div role={extra.captureChanged ? "status" : "alert"}>
              <p>
                {extra.captureChanged
                  ? "Recorded information changed. The displayed items are from the previous capture."
                  : "Remaining items could not be loaded. The displayed items are from the original capture."}
              </p>
              <button type="button" disabled={read.updating} onClick={read.retry}>
                Refresh {title}
              </button>
            </div>
          )}
          {collection.matchingTotal > visibleItems.length && (
            <p className="ui-muted home-preview-count">
              Showing {visibleItems.length} of {collection.matchingTotal} items.
            </p>
          )}
          {filters &&
            !directCollection &&
            previewCapped &&
            link(collection.collection, filters, "home-view-all-cta")}
        </>
      )}
    </HomeRegion>
  );
}

function isUndatedTaskForReview(item: Schema["HomeItem"]) {
  return (
    item.collection === "needs_action" &&
    item.source.kind === "task" &&
    item.reasons.some(({ code }) => code === "undated") &&
    item.reasons.every(({ priority }) => priority === "review")
  );
}

export type LiveAttentionHold = {
  shown: Attention | undefined;
  pending: Attention | undefined;
  accept: () => void;
};

export function useLiveAttentionHold(
  next: Attention | undefined,
  scopeKey = "",
): LiveAttentionHold {
  const [trackedScope, setTrackedScope] = useState(scopeKey);
  const [shown, setShown] = useState(next);
  const [pending, setPending] = useState<Attention>();
  if (trackedScope !== scopeKey) {
    setTrackedScope(scopeKey);
    setShown(next);
    setPending(undefined);
  } else if (next && shown !== next) {
    let hold = false;
    if (shown?.needsAction.status === "available" && next.needsAction.status === "available") {
      const previous = shown.needsAction;
      const current = next.needsAction;
      const previousKeys = new Set(previous.items.map((item) => item.key));
      const hasNewPreview = current.items.some((item) => !previousKeys.has(item.key));
      hold = hasNewPreview || current.matchingTotal > previous.matchingTotal;
    }
    if (hold) {
      if (pending !== next) setPending(next);
    } else {
      setShown(next);
      if (pending) setPending(undefined);
    }
  }
  return {
    shown,
    pending,
    accept: () => {
      if (!pending) return;
      setShown(pending);
      setPending(undefined);
    },
  };
}

export function LiveAttention({
  read,
  fallback,
  filters,
  allItems = false,
  maxPreviewItems,
  hold: externalHold,
}: {
  read: HomeRead<Attention>;
  fallback?: Collection;
  filters?: HomeFilters;
  allItems?: boolean;
  maxPreviewItems?: number;
  hold?: LiveAttentionHold;
}) {
  const internalHold = useLiveAttentionHold(externalHold ? undefined : read.value);
  const { shown, pending, accept } = externalHold ?? internalHold;
  const next = read.value;

  const staged = pending ?? (shown !== next && next ? next : undefined);
  const added = !!pending;
  const unavailable = next?.needsAction.status === "unavailable";
  const collection = unavailable ? next.needsAction : (shown?.needsAction ?? fallback);
  const checked =
    !!next &&
    shown === next &&
    read.kind === "available" &&
    !read.updating &&
    !read.stale &&
    !added;
  return (
    <>
      {added && (
        <div className="ui-notice ui-warning" role="status">
          <p>
            New items need attention ·{" "}
            {staged?.needsAction.status === "available"
              ? staged.needsAction.matchingTotal
              : "Unavailable"}{" "}
            items in the latest response.
          </p>
          <button onClick={accept}>Show updated list</button>
        </div>
      )}
      <HomeCollection
        showHeading={false}
        allItems={allItems}
        maxPreviewItems={maxPreviewItems}
        title="Needs action"
        filters={filters}
        read={read}
        collection={collection}
        stale={added}
        assurance={
          checked &&
          next.needsAction.status === "available" &&
          next.needsAction.capture.freshness === "checked" &&
          next.needsAction.matchingTotal === 0
        }
        urgent={shown?.priorityTotals?.urgent}
      />
    </>
  );
}

const snapshotLabels = {
  operatingReceipts: "Operating receipts",
  netRecordedExpenses: "Net expenses",
  recordedDepositObligation: "Security deposit obligations",
} as const;

export function HomeSummaries({
  value,
  read,
  filters,
}: {
  value?: Schema["HomeResponse"];
  read: Read;
  filters?: HomeFilters;
}) {
  const money = value?.money,
    inventory = value?.inventory;
  const moneyPeriod = money?.status === "available" ? money : filters;
  return (
    <>
      <HomeRegion
        id="home-section-money"
        title="Money snapshot"
        read={read}
        capture={money?.capture}
        unavailable={money?.status === "unavailable" ? money.reasonCode : undefined}
      >
        {money?.status === "available" &&
          (() => {
            const report = new URLSearchParams({
              tab: "reporting",
              fromOn: money.fromOn,
              throughOn: money.throughOn,
              propertyState: "all",
              sourceRevision: money.capture.sourceRevision,
            });
            if (value?.scope.propertyId) report.set("propertyId", value.scope.propertyId);
            const amounts = Object.fromEntries(
              money.metrics.map(({ target, amount }) => [target.metric, amount]),
            );
            return (
              <>
                <dl className="home-metric-tiles">
                  {Object.entries(snapshotLabels).map(([metric, label]) => {
                    const deposits = metric === "recordedDepositObligation";
                    const target = new URLSearchParams(report);
                    target.set("metric", metric);
                    if (deposits) target.set("report", "deposits");
                    return (
                      <div key={metric}>
                        <dt>{label}</dt>
                        <dd>
                          <HomeSourceLink to={`/money?${target}`}>
                            <span className="home-metric-value">{formatUsd(amounts[metric])}</span>
                            <span className="ui-sr-only"> — View {label} sources</span>
                          </HomeSourceLink>
                          {metric === "operatingReceipts" && (
                            <p>
                              {formatUsd(amounts.rentReceived)} rent ·{" "}
                              {formatUsd(amounts.lateFeesReceived)} late fees
                            </p>
                          )}
                          {deposits && (
                            <p>All recorded dates · As of {formatHomeTime(money.capture.asOf)}</p>
                          )}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
                <p>
                  {value?.scope.propertyId ? "Selected property" : "All properties"} · Includes
                  archived-property history
                </p>
                <HomeSourceLink to={`/money?${report}`}>View reports</HomeSourceLink>
              </>
            );
          })()}
        {moneyPeriod && (
          <p className="home-money-note">
            Period: {formatDate(moneyPeriod.fromOn)} – {formatDate(moneyPeriod.throughOn)}
          </p>
        )}
      </HomeRegion>
      <HomeRegion
        id="home-section-inventory"
        title="Inventory"
        read={read}
        capture={inventory?.capture}
        unavailable={inventory?.status === "unavailable" ? inventory.reasonCode : undefined}
      >
        {inventory?.status === "available" && (
          <>
            <p>Active properties only.</p>
            <HomeSourceLink
              to={`/home/inventory?${new URLSearchParams({
                occupancy: "scheduled",
                ...(inventory.vacant.target.scope.propertyId
                  ? { propertyId: inventory.vacant.target.scope.propertyId }
                  : {}),
              })}`}
            >
              View upcoming vacancies
            </HomeSourceLink>
            {" · "}
            <HomeSourceLink
              to={`/home/inventory?${new URLSearchParams({
                occupancy: "opening",
                ...(inventory.vacant.target.scope.propertyId
                  ? { propertyId: inventory.vacant.target.scope.propertyId }
                  : {}),
              })}`}
            >
              View upcoming leasing openings
            </HomeSourceLink>
            <dl className="home-metric-tiles">
              <div>
                <dt>Vacant rental units</dt>
                <dd>
                  <HomeSourceLink to={inventoryUrl(inventory.vacant)}>
                    <span className="home-metric-value">{inventory.vacant.count}</span>
                    <span className="ui-sr-only"> — View vacant rental units</span>
                  </HomeSourceLink>
                </dd>
              </div>
              <div>
                <dt>Unknown occupancy</dt>
                <dd>
                  <HomeSourceLink to={inventoryUrl(inventory.unknown)}>
                    <span className="home-metric-value">{inventory.unknown.count}</span>
                    <span className="ui-sr-only"> — View unknown occupancy</span>
                  </HomeSourceLink>
                </dd>
              </div>
            </dl>
          </>
        )}
      </HomeRegion>
    </>
  );
}

function inventoryUrl(count: Schema["InventoryCount"]) {
  return `/home/inventory?${new URLSearchParams({ occupancy: count.target.occupancy, ...(count.target.scope.propertyId ? { propertyId: count.target.scope.propertyId } : {}), ...(count.viewAllCursor ? { cursor: count.viewAllCursor } : {}) })}`;
}
