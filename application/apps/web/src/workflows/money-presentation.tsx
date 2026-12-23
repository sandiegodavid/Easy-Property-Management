import { record, scalar } from "@epm/contracts/workflows";
import type { components } from "@epm/contracts/generated";
import { label } from "./fields";
import { formatHomeTime } from "../shared/home-time";
import { formatDate, formatUsd } from "../shared/presentation";

export const MONEY_PAGE_SIZE = 3;

export type RentPrepaidCheckSummary = components["schemas"]["RentPrepaidCheckSummary"];

export function PrepaidCheckStatus({
  check,
  rentPaid,
}: {
  check: RentPrepaidCheckSummary;
  rentPaid: boolean;
}) {
  const date = {
    scheduled: check.checkDatedOn,
    deposited: check.depositedOn,
    returned: check.returnedOn,
    voided: check.voidedAt,
  }[check.status];
  return (
    <>
      <span className="money-record-status" data-status={check.status}>
        {label(check.status)}
      </span>
      {date && (
        <span className="record-detail-note">
          {check.status === "scheduled" && "Check date "}
          <time dateTime={date}>
            {check.status === "voided"
              ? new Intl.DateTimeFormat(undefined, { dateStyle: "medium" }).format(new Date(date))
              : formatDate(date)}
          </time>
        </span>
      )}
      {rentPaid && check.status === "scheduled" && (
        <span className="record-detail-note">
          Rent is paid. Review the scheduled check before depositing.
        </span>
      )}
    </>
  );
}

export function rentPeriodLabel(period: { periodStartsOn: string; periodEndsOn: string }) {
  return `${formatDate(period.periodStartsOn)} – ${formatDate(period.periodEndsOn)}`;
}

const propertyNameOrder = new Intl.Collator(undefined, { sensitivity: "base" });

export function comparePropertyNames(left?: string, right?: string): number {
  if (!left) return right ? 1 : 0;
  if (!right) return -1;
  return propertyNameOrder.compare(left, right);
}

export function cents(value: number | string | bigint): string {
  const amount = BigInt(value),
    negative = amount < 0n,
    absolute = negative ? -amount : amount;
  return `${negative ? "-" : ""}${absolute / 100n}.${String(absolute % 100n).padStart(2, "0")}`;
}

type FactKind = "amount" | "status" | "plain";

function factDisplay(key: string, raw: unknown): { text: string; kind: FactKind } {
  if (raw === null || raw === undefined) return { text: "Not recorded", kind: "plain" };
  if (key.endsWith("Minor") && typeof raw === "number")
    return { text: formatUsd(cents(raw)), kind: "amount" };
  if (typeof raw === "string" && /^-?\d+\.\d{2}$/.test(raw))
    return { text: formatUsd(raw), kind: "amount" };
  if (typeof raw === "string" && /^\d{4}-\d\d-\d\d$/.test(raw))
    return { text: formatDate(raw), kind: "plain" };
  if (typeof raw === "boolean") return { text: raw ? "Yes" : "No", kind: "plain" };
  if (Array.isArray(raw))
    return {
      text: raw.filter((value): value is string => typeof value === "string").join("; ") || "None",
      kind: "plain",
    };
  if (typeof raw === "string" && /^\d{4}-\d\d-\d\dT.*(?:Z|[+-]\d\d:\d\d)$/.test(raw))
    return { text: formatHomeTime(raw), kind: "plain" };
  if (
    /(?:Status|Kind)$/.test(key) ||
    ["status", "paymentFrequency", "decision", "depositEligibility", "currentOwnerState"].includes(
      key,
    )
  ) {
    const value = scalar(raw);
    return {
      text: /^[A-Z]/.test(value) ? value : label(value.replaceAll("_", " ")),
      kind: "status",
    };
  }
  return { text: scalar(raw), kind: "plain" };
}

export function MoneyFacts({
  value,
  fields,
  labels,
}: {
  value: unknown;
  fields: string[];
  labels?: Record<string, string>;
}) {
  const item = record(value);
  return (
    <dl className="workflow-facts">
      {[...new Set(fields)]
        .filter((key) => key !== "amount" || item.amountMinor == null)
        .filter((key) => item[key] != null && !/(?:^id$|Ids?$|Revision$)/.test(key))
        .map((key) => {
          const display = factDisplay(key, item[key]);
          return (
            <div key={key}>
              <dt>{labels?.[key] ?? label(key.replace(/Minor$/, ""))}</dt>
              <dd className={display.kind === "amount" ? "workflow-fact-amount" : undefined}>
                {display.kind === "status" ? (
                  <span className="workflow-fact-status" data-status={scalar(item[key])}>
                    {display.text}
                  </span>
                ) : (
                  display.text
                )}
              </dd>
            </div>
          );
        })}
    </dl>
  );
}
