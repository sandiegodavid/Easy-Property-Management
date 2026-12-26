import { useEffect, useId, useRef, useState, type ReactNode } from "react";
import { getFocusableElements, trapSheetTabKey } from "./bottom-sheet";
import { useFormFactor } from "./form-factor";

/**
 * Single-form responsive filter container.
 * - On tablet/desktop (>= 768px), renders primarySlot and children inline.
 * - On mobile (< 768px), renders a compact strip (primarySlot + Filters trigger + activeChips)
 *   while keeping secondary filter controls mounted inside the SAME parent <form> subtree
 *   (no portal outside <form>, no unmounting when closed) so DynamicFilterForm's FormData(form),
 *   InstantFilter selectors, and key-based resets work identically across form factors.
 */
export function FilterBarSheet({
  title = "Filters",
  activeCount = 0,
  primarySlot,
  activeChips,
  error,
  onBeforeClose,
  onClear,
  clearLabel = "Clear filters",
  doneLabel = "Done",
  className,
  children,
}: {
  title?: string;
  activeCount?: number;
  primarySlot?: ReactNode;
  activeChips?: ReactNode;
  error?: string;
  onBeforeClose?: (form: HTMLFormElement) => string | boolean | void;
  onClear?: () => void;
  clearLabel?: string;
  doneLabel?: string;
  className?: string;
  children: ReactNode;
}) {
  const formFactor = useFormFactor();
  const isMobile = formFactor === "mobile";
  const [open, setOpen] = useState(false);
  const [localError, setLocalError] = useState("");
  const headingId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const alertRef = useRef<HTMLParagraphElement>(null);
  const wasOpenRef = useRef(false);

  const sheetOpen = isMobile && open;
  const visibleError = error || localError;

  useEffect(() => {
    if (!sheetOpen) {
      if (wasOpenRef.current) {
        wasOpenRef.current = false;
        if (triggerRef.current && triggerRef.current.isConnected) {
          triggerRef.current.focus();
        }
      }
      return undefined;
    }
    wasOpenRef.current = true;
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const panel = panelRef.current;
    if (panel) {
      const focusable = getFocusableElements(panel);
      (focusable[0] ?? panel).focus();
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        event.stopPropagation();
        setLocalError("");
        setOpen(false);
        return;
      }
      trapSheetTabKey(event, panelRef.current);
    }
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("keydown", handleKeyDown);
      document.body.style.overflow = previousOverflow;
    };
  }, [sheetOpen]);

  useEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    host.inert = isMobile && !sheetOpen;
  }, [isMobile, sheetOpen]);

  useEffect(() => {
    if (sheetOpen && visibleError && alertRef.current) {
      alertRef.current.focus();
    }
  }, [sheetOpen, visibleError]);

  function handleClose() {
    setLocalError("");
    setOpen(false);
  }

  function handleDone() {
    const form = hostRef.current?.closest("form") ?? null;
    if (form && !form.checkValidity()) {
      form.reportValidity();
      setLocalError("Fix invalid filter values before closing.");
      alertRef.current?.focus();
      return;
    }
    if (form && onBeforeClose) {
      const check = onBeforeClose(form);
      if (typeof check === "string" && check.trim()) {
        setLocalError(check);
        alertRef.current?.focus();
        return;
      }
      if (check === false) {
        alertRef.current?.focus();
        return;
      }
    }
    if (error) {
      alertRef.current?.focus();
      return;
    }
    setLocalError("");
    if (form && form.isConnected) {
      form.requestSubmit();
    }
    setOpen(false);
  }

  function handleClear() {
    setLocalError("");
    if (onClear) {
      onClear();
    } else {
      const form = hostRef.current?.closest("form");
      form?.reset();
    }
    setOpen(false);
  }

  const rootClasses = [
    "ui-filter-bar",
    isMobile ? "ui-filter-bar--mobile" : "ui-filter-bar--inline",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={rootClasses}>
      {isMobile ? (
        <div className="ui-filter-strip">
          {primarySlot && <div className="ui-filter-strip-primary">{primarySlot}</div>}
          <button
            ref={triggerRef}
            type="button"
            className="ui-filter-trigger"
            aria-expanded={sheetOpen}
            aria-haspopup="dialog"
            onClick={() => {
              setLocalError("");
              setOpen(true);
            }}
          >
            {activeCount > 0 ? `${title} (${activeCount})` : title}
          </button>
          {activeChips && <div className="ui-filter-chips">{activeChips}</div>}
        </div>
      ) : (
        primarySlot
      )}

      <div
        ref={hostRef}
        className={
          isMobile
            ? sheetOpen
              ? "ui-filter-sheet-host ui-filter-sheet-host--open"
              : "ui-filter-sheet-host ui-filter-sheet-host--closed"
            : "ui-filter-inline-fields"
        }
      >
        {sheetOpen && (
          <button
            type="button"
            className="ui-bottom-sheet-scrim"
            aria-hidden="true"
            tabIndex={-1}
            onClick={handleClose}
          />
        )}
        <div
          ref={panelRef}
          className={sheetOpen ? "ui-bottom-sheet ui-filter-sheet-panel" : "ui-filter-sheet-inline"}
          role={sheetOpen ? "dialog" : undefined}
          aria-modal={sheetOpen ? "true" : undefined}
          aria-labelledby={sheetOpen ? headingId : undefined}
          tabIndex={sheetOpen ? -1 : undefined}
        >
          {sheetOpen && (
            <div className="ui-bottom-sheet-header">
              <h2 id={headingId} className="ui-bottom-sheet-title">
                {title}
              </h2>
              <button
                type="button"
                className="ui-bottom-sheet-close"
                onClick={handleClose}
                aria-label={`Close ${title}`}
              >
                Close
              </button>
            </div>
          )}

          <div className={sheetOpen ? "ui-bottom-sheet-body ui-filter-sheet-body" : undefined}>
            {children}
          </div>

          {sheetOpen && visibleError && (
            <p ref={alertRef} role="alert" tabIndex={-1} className="ui-filter-sheet-error">
              {visibleError}
            </p>
          )}

          {sheetOpen && (
            <div className="ui-bottom-sheet-footer ui-filter-sheet-footer">
              <button type="button" className="ui-filter-done" onClick={handleDone}>
                {doneLabel}
              </button>
              {onClear && (
                <button type="button" className="ui-filter-clear" onClick={handleClear}>
                  {clearLabel}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {!isMobile && activeChips && <div className="ui-filter-chips">{activeChips}</div>}
    </div>
  );
}
