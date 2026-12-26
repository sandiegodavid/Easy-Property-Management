import { useEffect, useId, useRef, type ReactNode, type RefObject } from "react";

const FOCUSABLE_SELECTOR = [
  'a[href]:not([tabindex="-1"])',
  'button:not(:disabled):not([tabindex="-1"])',
  'input:not(:disabled):not([type="hidden"]):not([tabindex="-1"])',
  'select:not(:disabled):not([tabindex="-1"])',
  'textarea:not(:disabled):not([tabindex="-1"])',
  'summary:not([tabindex="-1"])',
  '[tabindex]:not([tabindex="-1"])',
].join(", ");

export function getFocusableElements(container: HTMLElement): HTMLElement[] {
  return Array.from(container.querySelectorAll<HTMLElement>(FOCUSABLE_SELECTOR)).filter(
    (element) =>
      !element.hasAttribute("inert") &&
      !element.closest("[hidden], [inert]") &&
      element.getClientRects().length > 0,
  );
}

export function trapSheetTabKey(event: KeyboardEvent, container: HTMLElement | null) {
  if (event.key !== "Tab" || !container) return;
  const focusable = getFocusableElements(container);
  if (focusable.length === 0) {
    event.preventDefault();
    container.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  const active = document.activeElement as HTMLElement | null;
  if (event.shiftKey) {
    if (!active || active === first || !container.contains(active)) {
      event.preventDefault();
      last.focus();
    }
  } else if (!active || active === last || !container.contains(active)) {
    event.preventDefault();
    first.focus();
  }
}

/**
 * Shared accessible modal sheet lifecycle hook used by BottomSheet and FilterBarSheet:
 * locks body scroll, moves initial focus into the dialog, traps Tab/Shift+Tab,
 * handles Escape dismissal, and restores focus to triggerRef or previous activeElement.
 */
export function useSheetDialog({
  open,
  onClose,
  panelRef,
  triggerRef,
}: {
  open: boolean;
  onClose: () => void;
  panelRef: RefObject<HTMLElement | null>;
  triggerRef?: RefObject<HTMLElement | null>;
}) {
  const previousFocusRef = useRef<HTMLElement | null>(null);
  const wasOpenRef = useRef(false);
  const onCloseRef = useRef(onClose);

  useEffect(() => {
    onCloseRef.current = onClose;
  }, [onClose]);

  useEffect(() => {
    if (open) {
      wasOpenRef.current = true;
      previousFocusRef.current =
        document.activeElement instanceof HTMLElement ? document.activeElement : null;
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
          onCloseRef.current();
          return;
        }
        trapSheetTabKey(event, panelRef.current);
      }
      document.addEventListener("keydown", handleKeyDown);
      return () => {
        document.removeEventListener("keydown", handleKeyDown);
        document.body.style.overflow = previousOverflow;
      };
    }
    if (wasOpenRef.current) {
      wasOpenRef.current = false;
      const restoreTarget = triggerRef?.current ?? previousFocusRef.current;
      if (restoreTarget && restoreTarget.isConnected) {
        restoreTarget.focus();
      }
      previousFocusRef.current = null;
    }
    return undefined;
  }, [open, panelRef, triggerRef]);
}

type BottomSheetLabelProps =
  { title: string; ariaLabel?: string } | { title?: undefined; ariaLabel: string };

export type BottomSheetProps = BottomSheetLabelProps & {
  open: boolean;
  onClose: () => void;
  description?: string;
  children: ReactNode;
  footer?: ReactNode;
  triggerRef?: RefObject<HTMLElement | null>;
  className?: string;
  id?: string;
};

export function BottomSheet({
  open,
  onClose,
  title,
  ariaLabel,
  description,
  children,
  footer,
  triggerRef,
  className,
  id,
}: BottomSheetProps) {
  const generatedId = useId();
  const titleId = `${generatedId}-title`;
  const descriptionId = `${generatedId}-description`;
  const panelRef = useRef<HTMLDivElement>(null);

  useSheetDialog({ open, onClose, panelRef, triggerRef });

  if (!open) return null;

  return (
    <div className="ui-bottom-sheet-backdrop">
      <button
        type="button"
        className="ui-bottom-sheet-scrim"
        aria-hidden="true"
        tabIndex={-1}
        onClick={onClose}
      />
      <div
        ref={panelRef}
        id={id}
        className={className ? `ui-bottom-sheet ${className}` : "ui-bottom-sheet"}
        role="dialog"
        aria-modal="true"
        aria-labelledby={title ? titleId : undefined}
        aria-label={title ? undefined : ariaLabel}
        aria-describedby={description ? descriptionId : undefined}
        tabIndex={-1}
      >
        <div className="ui-bottom-sheet-header">
          {title ? (
            <h2 id={titleId} className="ui-bottom-sheet-title">
              {title}
            </h2>
          ) : (
            <span />
          )}
          <button
            type="button"
            className="ui-bottom-sheet-close"
            onClick={onClose}
            aria-label={title ? `Close ${title}` : `Close ${ariaLabel}`}
          >
            Close
          </button>
        </div>
        {description && (
          <p id={descriptionId} className="ui-bottom-sheet-description">
            {description}
          </p>
        )}
        <div className="ui-bottom-sheet-body">{children}</div>
        {footer && <div className="ui-bottom-sheet-footer">{footer}</div>}
      </div>
    </div>
  );
}
