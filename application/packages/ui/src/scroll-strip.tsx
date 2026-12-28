import { useEffect, useRef, useState, type ComponentPropsWithoutRef, type ReactNode } from "react";

type SharedStripProps = {
  /** Optional dependency key (e.g. active route or tab id) that re-centers the active item when changed. */
  activeKey?: string | number;
  className?: string;
  children: ReactNode;
};

export type ScrollStripProps =
  | (SharedStripProps & { as?: "nav" } & Omit<
        ComponentPropsWithoutRef<"nav">,
        "className" | "children"
      >)
  | (SharedStripProps & { as: "div" } & Omit<
        ComponentPropsWithoutRef<"div">,
        "className" | "children"
      >);

/**
 * Direct-element horizontal scroll strip (renders `<nav>` or `<div>` directly as the
 * single scroll container — no extra wrapper) with pinned `box-shadow: inset` edge cues
 * (`data-scroll-left` / `data-scroll-right`) and automatic active-tab scrolling into view.
 */
export function ScrollStrip(props: ScrollStripProps) {
  const { activeKey, className } = props;
  const navRef = useRef<HTMLElement>(null);
  const divRef = useRef<HTMLDivElement>(null);
  const isDiv = props.as === "div";
  const [edges, setEdges] = useState({ left: false, right: false });

  useEffect(() => {
    const element: HTMLElement | null = isDiv ? divRef.current : navRef.current;
    if (!element) return undefined;

    function updateEdges() {
      if (!element) return;
      const maxScroll = element.scrollWidth - element.clientWidth;
      const scrollable = maxScroll > 1;
      const nextLeft = element.scrollLeft > 1;
      const nextRight = scrollable && element.scrollLeft < maxScroll - 1;
      setEdges((current) =>
        current.left === nextLeft && current.right === nextRight
          ? current
          : { left: nextLeft, right: nextRight },
      );
    }

    updateEdges();
    const resizeObserver =
      typeof ResizeObserver === "function" ? new ResizeObserver(updateEdges) : null;
    resizeObserver?.observe(element);

    const mutationObserver =
      typeof MutationObserver === "function" ? new MutationObserver(updateEdges) : null;
    mutationObserver?.observe(element, { childList: true, subtree: true });

    element.addEventListener("scroll", updateEdges, { passive: true });
    window.addEventListener("resize", updateEdges);
    return () => {
      element.removeEventListener("scroll", updateEdges);
      window.removeEventListener("resize", updateEdges);
      resizeObserver?.disconnect();
      mutationObserver?.disconnect();
    };
  }, [isDiv]);

  useEffect(() => {
    const element: HTMLElement | null = isDiv ? divRef.current : navRef.current;
    if (!element || element.scrollWidth <= element.clientWidth + 1) return;
    const active = element.querySelector<HTMLElement>(
      '[aria-current="page"], [aria-selected="true"], [aria-pressed="true"]',
    );
    if (!active) return;
    const containerRect = element.getBoundingClientRect();
    const activeRect = active.getBoundingClientRect();
    let targetLeft: number | null = null;
    if (activeRect.left < containerRect.left) {
      targetLeft = element.scrollLeft + (activeRect.left - containerRect.left);
    } else if (activeRect.right > containerRect.right) {
      targetLeft = element.scrollLeft + (activeRect.right - containerRect.right);
    }
    if (targetLeft === null) return;
    const reduced =
      typeof window.matchMedia === "function" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (typeof element.scrollTo === "function") {
      element.scrollTo({
        left: Math.max(0, targetLeft),
        behavior: reduced ? "auto" : "smooth",
      });
    } else {
      element.scrollLeft = Math.max(0, targetLeft);
    }
  }, [activeKey, isDiv]);

  const classes = ["ui-scroll-strip", className].filter(Boolean).join(" ");
  const sharedProps = {
    className: classes,
    "data-scroll-left": edges.left ? "true" : undefined,
    "data-scroll-right": edges.right ? "true" : undefined,
  };

  if (props.as === "div") {
    const { as, activeKey: key, className: cls, children: ch, ...rest } = props;
    void as;
    void key;
    void cls;
    return (
      <div ref={divRef} {...rest} {...sharedProps}>
        {ch}
      </div>
    );
  }

  const { as, activeKey: key, className: cls, children: ch, ...rest } = props;
  void as;
  void key;
  void cls;
  return (
    <nav ref={navRef} {...rest} {...sharedProps}>
      {ch}
    </nav>
  );
}
