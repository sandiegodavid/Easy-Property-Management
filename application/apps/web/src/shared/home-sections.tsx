import { useState, type ReactNode } from "react";
import type { components } from "@epm/contracts/generated";
import { AsyncRegion, type AsyncState } from "@epm/ui";
import type { Attention, HomeRead, HomeFilters } from "./home-transport";
import { collectionUrl, HomeSourceLink } from "./home-navigation";
import { homeActionLabel, homeItemUrl } from "./home-source-actions";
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
  title,
  capture,
  unavailable,
  read,
  stale = false,
  headingAction,
  showHeading = true,
  children,
}: {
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
    <div className="home-section">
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
  const urgent = !calendar && isUrgentItem(item);
  const url = homeItemUrl(item);
  const title = item.title;
  const actionLabel = calendar ? "View" : homeActionLabel(item);
  const locationLabel =
    item.source.kind === "coverage" && item.propertyName && item.title.includes(item.propertyName)
      ? item.spaceName && !item.title.includes(item.spaceName)
        ? item.spaceName
        : null
      : `${item.propertyName ?? "Workspace-level"}${item.spaceName ? ` / ${item.spaceName}` : ""}`;
  const badges: { label: string; attention?: boolean; title?: string }[] = [
    ...(item.source.kind === "coverage"
      ? [{ label: label(item.source.area).replace(/^./, (character) => character.toUpperCase()) }]
      : []),
    ...(locationLabel ? [{ label: locationLabel }] : []),
    ...(item.propertyArchived ? [{ label: "Archived" }] : []),
    ...(when ? [{ label: formatHomeCardSchedule(when), title: temporal(when) }] : []),
    ...(item.outstandingMinor != null
      ? [{ label: `${formatUsd(cents(item.outstandingMinor))} due`, attention: true }]
      : []),
    ...(item.childCount > 0 ? [{ label: `${item.childCount} linked` }] : []),
    ...(calendar
      ? []
      : item.reasons.map((reason) => ({
          label: label(reason.code).replace(/^./, (character) => character.toUpperCase()),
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
      {url && <span className="home-item-action">{actionLabel} →</span>}
    </>
  );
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
  title,
  collection,
  read,
  assurance = false,
  urgent,
  stale = false,
  filters,
  allItems = false,
  showHeading = true,
}: {
  title: string;
  collection?: Collection;
  read: Read;
  assurance?: boolean;
  urgent?: number;
  stale?: boolean;
  filters?: HomeFilters;
  allItems?: boolean;
  showHeading?: boolean;
}) {
  const captureCurrent =
    read.kind === "available" &&
    !read.updating &&
    !read.stale &&
    !stale &&
    collection?.capture.freshness === "checked";
  const extra = useHomeCardItems(collection, allItems, captureCurrent);
  const rawItems = collection?.status === "available" ? [...collection.items, ...extra.items] : [];
  const items = [
    ...rawItems.filter(isUrgentItem),
    ...rawItems.filter((item) => !isUrgentItem(item)),
  ];
  const urgentCount = Math.max(urgent ?? 0, rawItems.filter(isUrgentItem).length);
  return (
    <HomeRegion
      title={title}
      showHeading={showHeading}
      capture={collection?.capture}
      read={read}
      stale={stale}
      unavailable={collection?.status === "unavailable" ? collection.reasonCode : undefined}
    >
      {collection?.status === "available" && (
        <>
          {filters ? (
            <HomeSourceLink
              to={collectionUrl(collection, filters)}
              collectionCursor={collection.viewAllCursor}
            >
              View all {title} ({collection.matchingTotal}{" "}
              {collection.matchingTotal === 1 ? "item" : "items"})
            </HomeSourceLink>
          ) : (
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
          {items.length === 0 ? (
            <p>
              {assurance
                ? "No immediate actions in recorded information."
                : "No matching items in this displayed response."}
            </p>
          ) : (
            <ul className="home-item-list">
              {items.map((item) => (
                <HomeRow
                  key={item.key}
                  item={item}
                  calendar={collection.collection === "appointments"}
                />
              ))}
            </ul>
          )}
          {extra.loading && <p role="status">Loading remaining {title} items…</p>}
          {extra.failed && (
            <p role="alert">
              Remaining items could not be loaded. Refresh Home to retry; the displayed items are
              from the original capture.
            </p>
          )}
          {collection.matchingTotal > items.length && (
            <p>
              Showing {items.length} of {collection.matchingTotal} items.
            </p>
          )}
        </>
      )}
    </HomeRegion>
  );
}

export function LiveAttention({
  read,
  fallback,
  filters,
  allItems = false,
}: {
  read: HomeRead<Attention>;
  fallback?: Collection;
  filters?: HomeFilters;
  allItems?: boolean;
}) {
  const [shown, setShown] = useState(read.value);
  const [pending, setPending] = useState<Attention>();
  const next = read.value;
  if (next && shown !== next) {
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
          <button
            onClick={() => {
              if (!pending) return;
              setShown(pending);
              setPending(undefined);
            }}
          >
            Show updated list
          </button>
        </div>
      )}
      <HomeCollection
        showHeading={false}
        allItems={allItems}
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

const metrics = {
  rentReceived: "Rent received",
  expensesPaid: "Expenses paid",
  expenseRefundsReceived: "Expense refunds received",
  netRecordedExpenses: "Net recorded expenses",
  operatingRemainder: "Rent less net expenses",
};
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
        title="Recorded money"
        read={read}
        capture={money?.capture}
        unavailable={money?.status === "unavailable" ? money.reasonCode : undefined}
      >
        {money?.status === "available" && (
          <dl className="home-metric-tiles">
            {money.metrics.map((metric) => (
              <div key={metric.target.metric}>
                <dt>{metrics[metric.target.metric]}</dt>
                <dd>
                  <HomeSourceLink
                    to={`/money?${new URLSearchParams({ tab: "reporting", metric: metric.target.metric, fromOn: metric.target.fromOn, throughOn: metric.target.throughOn, propertyState: metric.target.propertyState, sourceRevision: money.capture.sourceRevision, ...(metric.target.scope.propertyId ? { propertyId: metric.target.scope.propertyId } : {}) })}`}
                  >
                    <span className="home-metric-value">{formatUsd(metric.amount)}</span>
                    <span className="ui-sr-only"> — </span>
                    <span className="home-metric-action">
                      View {metrics[metric.target.metric]} sources
                    </span>
                  </HomeSourceLink>
                </dd>
              </div>
            ))}
          </dl>
        )}
        {moneyPeriod && (
          <p className="home-money-note">
            Recorded money period: {formatDate(moneyPeriod.fromOn)} through{" "}
            {formatDate(moneyPeriod.throughOn)}.
            {money?.status === "available" && (
              <>
                {" "}
                Recorded activity includes archived-property history and may include future-dated
                entries. These totals do not establish profit or owner entitlement.
              </>
            )}
          </p>
        )}
      </HomeRegion>
      <HomeRegion
        title="Inventory"
        read={read}
        capture={inventory?.capture}
        unavailable={inventory?.status === "unavailable" ? inventory.reasonCode : undefined}
      >
        {inventory?.status === "available" && (
          <>
            <p>Active properties only.</p>
            <dl className="home-metric-tiles">
              <div>
                <dt>Vacant rental units</dt>
                <dd>
                  <HomeSourceLink to={inventoryUrl(inventory.vacant)}>
                    <span className="home-metric-value">{inventory.vacant.count}</span>
                    <span className="ui-sr-only"> — </span>
                    <span className="home-metric-action">View vacant rental units</span>
                  </HomeSourceLink>
                </dd>
              </div>
              <div>
                <dt>Unknown occupancy</dt>
                <dd>
                  <HomeSourceLink to={inventoryUrl(inventory.unknown)}>
                    <span className="home-metric-value">{inventory.unknown.count}</span>
                    <span className="ui-sr-only"> — </span>
                    <span className="home-metric-action">View unknown occupancy</span>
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
