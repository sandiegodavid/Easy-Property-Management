import { useEffect, useRef, useState, type ReactNode } from "react";

/**
 * Accessible horizontal scroll wrapper for semantic <table> surfaces.
 * Supports sticky first column, edge scroll shadow indicators, column priority utility
 * classes (.ui-col-primary, .ui-col-secondary, .ui-col-desktop), and optional stacked
 * rows on mobile (< 768px) for simple comparison tables.
 */
export function ResponsiveTable({
  label,
  stickyFirstColumn = false,
  stackOnMobile = false,
  className,
  children,
}: {
  label: string;
  stickyFirstColumn?: boolean;
  stackOnMobile?: boolean;
  className?: string;
  children: ReactNode;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  const [edges, setEdges] = useState({ left: false, right: false });

  useEffect(() => {
    const element = scrollRef.current;
    if (!element) return undefined;

    function updateEdges() {
      if (!element) return;
      const maxScroll = element.scrollWidth - element.clientWidth;
      const scrollable = maxScroll > 1;
      if (scrollable) {
        element.setAttribute("tabindex", "0");
      } else {
        element.removeAttribute("tabindex");
      }
      const nextLeft = element.scrollLeft > 1;
      const nextRight = scrollable && element.scrollLeft < maxScroll - 1;
      setEdges((current) =>
        current.left === nextLeft && current.right === nextRight
          ? current
          : { left: nextLeft, right: nextRight },
      );
    }

    updateEdges();
    element.addEventListener("scroll", updateEdges, { passive: true });
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(updateEdges) : null;
    observer?.observe(element);
    if (element.firstElementChild) observer?.observe(element.firstElementChild);
    window.addEventListener("resize", updateEdges);
    return () => {
      element.removeEventListener("scroll", updateEdges);
      observer?.disconnect();
      window.removeEventListener("resize", updateEdges);
    };
  }, []);

  const classes = ["ui-table-scroll", className].filter(Boolean).join(" ");

  return (
    <div
      ref={scrollRef}
      className={classes}
      role="region"
      aria-label={label}
      data-sticky-col={stickyFirstColumn ? "true" : undefined}
      data-stack-mobile={stackOnMobile ? "true" : undefined}
      data-scroll-left={edges.left ? "true" : undefined}
      data-scroll-right={edges.right ? "true" : undefined}
    >
      {children}
    </div>
  );
}
