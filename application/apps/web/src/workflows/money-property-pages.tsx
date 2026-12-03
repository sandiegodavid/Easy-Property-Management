import { useState, type ReactNode } from "react";
import { api } from "@epm/contracts";
import { MONEY_PAGE_SIZE } from "./money-presentation";
import { readResult } from "./reads";

export const MONEY_DIRECTORY_PAGE_SIZE = 24;

export function MoneyResultsPager({
  cursor,
  nextCursor,
  onPage,
  firstLabel = "First results",
  nextLabel = "Next results",
}: {
  cursor?: string;
  nextCursor?: string | null;
  onPage: (cursor?: string) => void;
  firstLabel?: string;
  nextLabel?: string;
}) {
  if (!cursor && !nextCursor) return null;
  return (
    <nav className="form-actions" aria-label="Ledger result pages">
      {cursor && (
        <button type="button" onClick={() => onPage()}>
          {firstLabel}
        </button>
      )}
      {nextCursor && (
        <button type="button" onClick={() => onPage(nextCursor)}>
          {nextLabel}
        </button>
      )}
    </nav>
  );
}

export async function readMoneyPropertyContexts(
  propertyIds: string[],
  leaseIds: string[],
  signal: AbortSignal,
) {
  const refs = [
    ...propertyIds.map((id) => ({ id, kind: "property" })),
    ...leaseIds.map((id) => ({ id, kind: "lease" })),
  ];
  const context = {
    propertyNames: {} as Record<string, string>,
    leaseProperties: {} as Record<string, string>,
  };
  for (let index = 0; index < refs.length; index += 25) {
    const batch = refs.slice(index, index + 25);
    const result = readResult(
      await api.GET("/api/money/property-contexts", {
        signal,
        params: {
          query: {
            propertyIds: batch.filter((ref) => ref.kind === "property").map((ref) => ref.id),
            leaseIds: batch.filter((ref) => ref.kind === "lease").map((ref) => ref.id),
          },
        },
      }),
    );
    Object.assign(context.propertyNames, result.propertyNames);
    Object.assign(context.leaseProperties, result.leaseProperties);
  }
  return context;
}

export function MoneyPropertyPages<T>({
  items,
  name,
  children,
  page: restoredPage,
  initialPage = 0,
  onPage,
}: {
  items: readonly T[];
  name: string;
  children: (page: T[]) => ReactNode;
  page?: number;
  initialPage?: number;
  onPage?: (page: number) => void;
}) {
  const [requestedPage, setPage] = useState(initialPage);
  const lastPage = Math.max(0, Math.ceil(items.length / MONEY_PAGE_SIZE) - 1);
  const page = Math.min(restoredPage ?? requestedPage, lastPage);
  const changePage = onPage ?? setPage;
  const start = page * MONEY_PAGE_SIZE;
  const visible = items.slice(start, start + MONEY_PAGE_SIZE);
  return (
    <>
      {children(visible)}
      {lastPage > 0 && (
        <nav className="form-actions" aria-label={`${name} pages`}>
          <button type="button" disabled={page === 0} onClick={() => changePage(page - 1)}>
            Previous page
          </button>
          <span role="status">
            Page {page + 1} of {lastPage + 1}
          </span>
          <button type="button" disabled={page === lastPage} onClick={() => changePage(page + 1)}>
            Next page
          </button>
        </nav>
      )}
    </>
  );
}
