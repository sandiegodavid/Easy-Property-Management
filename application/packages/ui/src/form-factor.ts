import { useSyncExternalStore } from "react";

export const MOBILE_MAX_WIDTH = 767;
export const TABLET_MIN_WIDTH = 768;
export const TABLET_DOCKED_MIN_WIDTH = 1024;
export const TABLET_MAX_WIDTH = 1199;
export const DESKTOP_MIN_WIDTH = 1200;
export const SHORT_VIEWPORT_MAX_HEIGHT = 520;

/** Canonical px-based viewport media queries aligned with CSS @media rules. */
export const FORM_FACTOR_QUERIES = {
  mobile: `(max-width: ${MOBILE_MAX_WIDTH}px)`,
  tablet: `(min-width: ${TABLET_MIN_WIDTH}px) and (max-width: ${TABLET_MAX_WIDTH}px)`,
  tabletDocked: `(min-width: ${TABLET_DOCKED_MIN_WIDTH}px) and (max-width: ${TABLET_MAX_WIDTH}px)`,
  desktop: `(min-width: ${DESKTOP_MIN_WIDTH}px)`,
  shortViewport: `(max-height: ${SHORT_VIEWPORT_MAX_HEIGHT}px)`,
  coarsePointer: "(pointer: coarse)",
} as const;

export type FormFactor = "mobile" | "tablet" | "desktop";

function matchQuery(query: string): boolean {
  if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
    return false;
  }
  return window.matchMedia(query).matches;
}

export function useMediaQuery(query: string): boolean {
  return useSyncExternalStore(
    (onStoreChange) => {
      if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
        return () => {};
      }
      const list = window.matchMedia(query);
      list.addEventListener("change", onStoreChange);
      return () => list.removeEventListener("change", onStoreChange);
    },
    () => matchQuery(query),
    () => false,
  );
}

function currentFormFactor(): FormFactor {
  if (matchQuery(FORM_FACTOR_QUERIES.mobile)) return "mobile";
  if (matchQuery(FORM_FACTOR_QUERIES.tablet)) return "tablet";
  return "desktop";
}

/**
 * Centralized form-factor hook for structural chrome only (mobile top/bottom nav,
 * tablet collapsible rail, mobile filter sheet dialog semantics).
 * Layout grids, spacing, typography, and card stacking remain CSS-first.
 */
export function useFormFactor(): FormFactor {
  return useSyncExternalStore(
    (onStoreChange) => {
      if (typeof window === "undefined" || typeof window.matchMedia !== "function") {
        return () => {};
      }
      const mobile = window.matchMedia(FORM_FACTOR_QUERIES.mobile);
      const tablet = window.matchMedia(FORM_FACTOR_QUERIES.tablet);
      mobile.addEventListener("change", onStoreChange);
      tablet.addEventListener("change", onStoreChange);
      return () => {
        mobile.removeEventListener("change", onStoreChange);
        tablet.removeEventListener("change", onStoreChange);
      };
    },
    currentFormFactor,
    (): FormFactor => "desktop",
  );
}
