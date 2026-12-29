import {
  useCallback,
  useEffect,
  useId,
  useLayoutEffect,
  useRef,
  useState,
  type ReactNode,
} from "react";
import { useSheetDialog, useSheetDragDismiss } from "./bottom-sheet";
import { useFormFactor } from "./form-factor";

export function FilterChip({ label, onRemove }: { label: string; onRemove: () => void }) {
  return (
    <button
      type="button"
      className="ui-filter-chip"
      aria-label={`Remove ${label} filter`}
      onClick={onRemove}
    >
      <span>{label}</span>
      <span aria-hidden="true">×</span>
    </button>
  );
}

/**
 * Single-form responsive filter container.
 * - Keeps primarySlot, secondary filter children, and activeChips at stable React tree
 *   positions across mobile <-> tablet <-> desktop transitions so uncontrolled inputs
 *   and focus are never reset on resize/rotation.
 * - On mobile (< 768px), renders a compact strip while keeping secondary filter controls
 *   mounted inside the SAME parent <form> subtree (no external portal, no unmounting when
 *   closed) so DynamicFilterForm's FormData(form), InstantFilter selectors, and key resets
 *   remain intact.
 */
export function FilterBarSheet({
  title = "Filters",
  activeCount = 0,
  primarySlot,
  activeChips,
  error,
  onBeforeClose,
  onClear,
  showClear,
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
  showClear?: boolean;
  clearLabel?: string;
  doneLabel?: string;
  className?: string;
  children: ReactNode;
}) {
  const formFactor = useFormFactor();
  const isMobile = formFactor === "mobile";
  const [open, setOpen] = useState(false);
  const [localError, setLocalError] = useState("");
  const [wasMobile, setWasMobile] = useState(isMobile);
  const headingId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const hostRef = useRef<HTMLDivElement>(null);
  const panelRef = useRef<HTMLDivElement>(null);
  const alertRef = useRef<HTMLParagraphElement>(null);

  if (wasMobile !== isMobile) {
    setWasMobile(isMobile);
    if (!isMobile && (open || localError)) {
      setOpen(false);
      setLocalError("");
    }
  }

  const sheetOpen = isMobile && open;
  const visibleError = localError || error;
  const clearVisible = showClear ?? Boolean(onClear);

  const handleClose = useCallback(() => {
    setLocalError("");
    setOpen(false);
  }, []);

  useLayoutEffect(() => {
    const host = hostRef.current;
    if (!host) return;
    host.inert = isMobile && !sheetOpen;
  }, [isMobile, sheetOpen]);

  useSheetDialog({ open: sheetOpen, onClose: handleClose, panelRef, triggerRef });
  const dragHandlers = useSheetDragDismiss({ open: sheetOpen, onDismiss: handleClose, panelRef });

  useEffect(() => {
    if (sheetOpen && visibleError && alertRef.current) {
      alertRef.current.focus();
    }
  }, [sheetOpen, visibleError]);

  function handleDone() {
    const form = hostRef.current?.closest("form") ?? null;
    const panelControls = panelRef.current
      ? Array.from(
          panelRef.current.querySelectorAll<
            HTMLInputElement | HTMLSelectElement | HTMLTextAreaElement
          >("input, select, textarea"),
        )
      : [];
    const invalidSheetControl = panelControls.find((control) => !control.checkValidity());
    if (invalidSheetControl) {
      invalidSheetControl.reportValidity();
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
    } else if (error) {
      // When no synchronous onBeforeClose validator is provided, fall back to the error prop.
      alertRef.current?.focus();
      return;
    }
    setLocalError("");
    setOpen(false);
    if (form && form.isConnected && form.checkValidity()) {
      form.requestSubmit();
    }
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
      {primarySlot && <div className="ui-filter-primary">{primarySlot}</div>}

      {isMobile && (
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
            <div className="ui-bottom-sheet-drag-zone" {...dragHandlers}>
              <div className="ui-bottom-sheet-handle" aria-hidden="true" />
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
            </div>
          )}

          <div
            className={
              sheetOpen
                ? "ui-bottom-sheet-body ui-filter-sheet-body"
                : "ui-filter-sheet-inline-body"
            }
          >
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
              {clearVisible && (
                <button type="button" className="ui-filter-clear" onClick={handleClear}>
                  {clearLabel}
                </button>
              )}
            </div>
          )}
        </div>
      </div>

      {isMobile && activeChips && <div className="ui-filter-chips">{activeChips}</div>}
    </div>
  );
}
