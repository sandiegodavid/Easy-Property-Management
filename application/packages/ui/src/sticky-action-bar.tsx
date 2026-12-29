import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useId,
  useMemo,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { FORM_FACTOR_QUERIES, useMediaQuery } from "./form-factor";

interface MobileFormChromeValue {
  fullPageFormCount: number;
  hasFullPageForm: boolean;
  registerFullPageForm: () => () => void;
}

const defaultChromeValue: MobileFormChromeValue = {
  fullPageFormCount: 0,
  hasFullPageForm: false,
  registerFullPageForm: () => () => {},
};

export const MobileFormChromeContext = createContext<MobileFormChromeValue>(defaultChromeValue);

export function MobileFormChromeProvider({ children }: { children: ReactNode }) {
  const [fullPageFormCount, setFullPageFormCount] = useState(0);
  const registerFullPageForm = useCallback(() => {
    setFullPageFormCount((count) => count + 1);
    let released = false;
    return () => {
      if (released) return;
      released = true;
      setFullPageFormCount((count) => Math.max(0, count - 1));
    };
  }, []);
  const value = useMemo(
    () => ({
      fullPageFormCount,
      hasFullPageForm: fullPageFormCount > 0,
      registerFullPageForm,
    }),
    [fullPageFormCount, registerFullPageForm],
  );
  return (
    <MobileFormChromeContext.Provider value={value}>{children}</MobileFormChromeContext.Provider>
  );
}

export function useMobileFormChrome() {
  return useContext(MobileFormChromeContext);
}

const activeStickyBarHeights = new Map<string, number>();

function syncActiveStickyBarHeightVar() {
  if (typeof document === "undefined") return;
  let maxHeight = 0;
  for (const height of activeStickyBarHeights.values()) {
    if (height > maxHeight) maxHeight = height;
  }
  if (maxHeight > 0) {
    document.documentElement.style.setProperty("--active-sticky-bar-height", `${maxHeight}px`);
  } else {
    document.documentElement.style.removeProperty("--active-sticky-bar-height");
  }
}

/**
 * Sticky bottom form action bar for mobile (< 768px).
 * - Only scope="page" registers with MobileFormChromeContext so the mobile bottom tab bar
 *   yields on dedicated full-page forms (never on inline DisclosureRow forms).
 * - Degrades automatically to static document flow when disabled (locked/outcome_unknown/conflict),
 *   on short viewports (<= 520px height), or when zoom wraps the bar beyond 25% of viewport height.
 */
export function StickyActionBar({
  scope = "inline",
  disabled = false,
  ariaLabel = "Form actions",
  className,
  children,
}: {
  scope?: "page" | "inline";
  disabled?: boolean;
  ariaLabel?: string;
  className?: string;
  children: ReactNode;
}) {
  const { registerFullPageForm } = useMobileFormChrome();
  const isMobile = useMediaQuery(FORM_FACTOR_QUERIES.mobile);
  const shortViewport = useMediaQuery(FORM_FACTOR_QUERIES.shortViewport);
  const barRef = useRef<HTMLDivElement>(null);
  const barId = useId();
  const [tooTall, setTooTall] = useState(false);
  const [measuredHeight, setMeasuredHeight] = useState(0);

  useEffect(() => {
    if (scope !== "page" || disabled) return undefined;
    return registerFullPageForm();
  }, [scope, disabled, registerFullPageForm]);

  useEffect(() => {
    const element = barRef.current;
    if (!element || disabled || shortViewport) return undefined;

    function measure() {
      if (!element) return;
      const viewportHeight = window.innerHeight || 0;
      if (viewportHeight <= 0) return;
      const barHeight = element.getBoundingClientRect().height;
      setTooTall(barHeight > viewportHeight * 0.25);
      setMeasuredHeight(Math.ceil(barHeight));
    }

    measure();
    const observer = typeof ResizeObserver === "function" ? new ResizeObserver(measure) : null;
    observer?.observe(element);
    window.addEventListener("resize", measure);
    return () => {
      observer?.disconnect();
      window.removeEventListener("resize", measure);
    };
  }, [disabled, shortViewport]);

  const isStatic = disabled || shortViewport || tooTall;

  useEffect(() => {
    if (!isMobile || isStatic || measuredHeight <= 0) {
      activeStickyBarHeights.delete(barId);
    } else {
      activeStickyBarHeights.set(barId, measuredHeight);
    }
    syncActiveStickyBarHeightVar();
    return () => {
      activeStickyBarHeights.delete(barId);
      syncActiveStickyBarHeightVar();
    };
  }, [barId, isMobile, isStatic, measuredHeight]);

  const classes = ["ui-sticky-action-bar", className].filter(Boolean).join(" ");

  return (
    <div
      ref={barRef}
      className={classes}
      role="group"
      aria-label={ariaLabel}
      data-sticky-scope={scope}
      data-sticky-static={isStatic ? "true" : undefined}
    >
      {children}
    </div>
  );
}
