import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";

/**
 * Ensures explicit ARIA table roles remain present when CSS switches table elements to
 * `display: block` / `display: grid` on narrow viewports (Chromium & WebKit strip implicit
 * table roles when `display` changes).
 */
export function syncStackedTableRoles(container: HTMLElement) {
  const tables = container.querySelectorAll<HTMLTableElement>("table");
  for (const table of tables) {
    if (!table.hasAttribute("role")) table.setAttribute("role", "table");
    for (const group of table.querySelectorAll<HTMLElement>(
      ":scope > thead, :scope > tbody, :scope > tfoot",
    )) {
      if (!group.hasAttribute("role")) group.setAttribute("role", "rowgroup");
    }
    for (const row of table.querySelectorAll<HTMLTableRowElement>(
      ":scope > thead > tr, :scope > tbody > tr, :scope > tfoot > tr, :scope > tr",
    )) {
      if (!row.hasAttribute("role")) row.setAttribute("role", "row");
      const inHeader = row.parentElement?.tagName === "THEAD";
      for (const cell of row.children) {
        if (cell.hasAttribute("role")) continue;
        if (cell.tagName === "TH") {
          const scope = cell.getAttribute("scope");
          cell.setAttribute(
            "role",
            scope === "row"
              ? "rowheader"
              : inHeader || scope === "col"
                ? "columnheader"
                : "rowheader",
          );
        } else if (cell.tagName === "TD") {
          cell.setAttribute("role", "cell");
        }
      }
    }
  }
}

/**
 * Accessible horizontal scroll wrapper for semantic <table> surfaces.
 * Supports sticky first column, edge scroll shadow indicators, column priority utility
 * classes (.ui-col-primary, .ui-col-secondary, .ui-col-desktop), optional mobile scroll hint,
 * and optional stacked rows on mobile (< 768px) with preserved ARIA table semantics.
 */
export function ResponsiveTable({
  label,
  stickyFirstColumn = false,
  stackOnMobile = false,
  scrollHint,
  className,
  children,
}: {
  label: string;
  stickyFirstColumn?: boolean;
  stackOnMobile?: boolean;
  scrollHint?: string;
  className?: string;
  children: ReactNode;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({
    left: false,
    right: false,
    scrollable: false,
    stacked: false,
  });

  useLayoutEffect(() => {
    const element = scrollRef.current;
    if (!element || !stackOnMobile) return;
    syncStackedTableRoles(element);
  }, [stackOnMobile, children]);

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return undefined;

    function updateEdges() {
      if (!element) return;
      const table = element.querySelector<HTMLTableElement>("table");
      const stacked = Boolean(
        stackOnMobile && table && getComputedStyle(table).display === "block",
      );
      if (stacked) {
        syncStackedTableRoles(element);
      }
      const maxScroll = element.scrollWidth - element.clientWidth;
      const scrollable = !stacked && maxScroll > 1;
      if (scrollable) {
        element.setAttribute("tabindex", "0");
      } else {
        element.removeAttribute("tabindex");
      }
      const nextLeft = scrollable && element.scrollLeft > 1;
      const nextRight = scrollable && element.scrollLeft < maxScroll - 1;
      setEdges((current) =>
        current.left === nextLeft &&
        current.right === nextRight &&
        current.scrollable === scrollable &&
        current.stacked === stacked
          ? current
          : { left: nextLeft, right: nextRight, scrollable, stacked },
      );
    }

    let observedChild: Element | null = null;
    const resizeObserver =
      typeof ResizeObserver === "function" ? new ResizeObserver(updateEdges) : null;

    function syncChildObservation() {
      if (!element) return;
      if (stackOnMobile) {
        syncStackedTableRoles(element);
      }
      if (resizeObserver) {
        const nextChild = element.firstElementChild;
        if (observedChild !== nextChild) {
          if (observedChild) resizeObserver.unobserve(observedChild);
          if (nextChild) resizeObserver.observe(nextChild);
          observedChild = nextChild;
        }
      }
      updateEdges();
    }

    resizeObserver?.observe(element);
    syncChildObservation();

    const mutationObserver =
      typeof MutationObserver === "function" ? new MutationObserver(syncChildObservation) : null;
    mutationObserver?.observe(element, { childList: true, subtree: stackOnMobile });

    element.addEventListener("scroll", updateEdges, { passive: true });
    window.addEventListener("resize", updateEdges);
    return () => {
      element.removeEventListener("scroll", updateEdges);
      resizeObserver?.disconnect();
      mutationObserver?.disconnect();
      window.removeEventListener("resize", updateEdges);
    };
  }, [stackOnMobile]);

  const classes = ["ui-table-scroll", className].filter(Boolean).join(" ");
  const showHint = Boolean(scrollHint && edges.scrollable && !edges.stacked);

  return (
    <>
      {showHint && (
        <p className="ui-table-scroll-hint ui-muted" aria-hidden="true">
          {scrollHint}
        </p>
      )}
      <div
        ref={scrollRef}
        className={classes}
        role="region"
        aria-label={label}
        data-sticky-col={stickyFirstColumn ? "true" : undefined}
        data-stack-mobile={stackOnMobile ? "true" : undefined}
        data-scrollable={edges.scrollable ? "true" : undefined}
        data-scroll-left={edges.left ? "true" : undefined}
        data-scroll-right={edges.right ? "true" : undefined}
      >
        {children}
      </div>
    </>
  );
}
