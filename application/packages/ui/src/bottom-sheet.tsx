import {
  useEffect,
  useId,
  useRef,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
  type RefObject,
} from "react";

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

const DRAG_DISMISS_THRESHOLD_PX = 72;
const INTERACTIVE_DESCENDANT_SELECTOR = "button, a, input, select, textarea, summary, label";

/**
 * Shared header-bar drag-down-to-dismiss hook for BottomSheet and FilterBarSheet.
 * - Ignores interactive descendants (so Close button clicks are never swallowed) and non-primary mouse buttons.
 * - Handles pointercancel and unconditionally resets inline transform/transition whenever closed
 *   or resized off mobile (preventing mounted FilterBarSheet panels from staying visually shifted).
 */
export function useSheetDragDismiss({
  open,
  onDismiss,
  panelRef,
}: {
  open: boolean;
  onDismiss: () => void;
  panelRef: RefObject<HTMLElement | null>;
}) {
  const dragRef = useRef<{ pointerId: number; startY: number; deltaY: number } | null>(null);
  const onDismissRef = useRef(onDismiss);

  useEffect(() => {
    onDismissRef.current = onDismiss;
  }, [onDismiss]);

  useEffect(() => {
    const panel = panelRef.current;
    if (!open) {
      dragRef.current = null;
      if (panel) {
        panel.style.transform = "";
        panel.style.transition = "";
      }
    }
    return () => {
      dragRef.current = null;
      if (panel) {
        panel.style.transform = "";
        panel.style.transition = "";
      }
    };
  }, [open, panelRef]);

  function resetVisual() {
    const panel = panelRef.current;
    if (!panel) return;
    panel.style.transform = "";
    panel.style.transition = "";
  }

  function onPointerDown(event: ReactPointerEvent<HTMLElement>) {
    if (!open || dragRef.current !== null || !event.isPrimary) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const target = event.target instanceof Element ? event.target : null;
    if (target?.closest(INTERACTIVE_DESCENDANT_SELECTOR)) return;
    dragRef.current = { pointerId: event.pointerId, startY: event.clientY, deltaY: 0 };
    try {
      event.currentTarget.setPointerCapture(event.pointerId);
    } catch {
      // Synthetic pointer events in tests may not have an active browser pointer ID.
    }
  }

  function onPointerMove(event: ReactPointerEvent<HTMLElement>) {
    const active = dragRef.current;
    if (!active || active.pointerId !== event.pointerId) return;
    const delta = Math.max(0, event.clientY - active.startY);
    active.deltaY = delta;
    const panel = panelRef.current;
    if (panel) {
      panel.style.transition = "none";
      panel.style.transform = delta > 0 ? `translateY(${delta}px)` : "";
    }
  }

  function finishDrag(event: ReactPointerEvent<HTMLElement>, cancelled: boolean) {
    const active = dragRef.current;
    if (!active || active.pointerId !== event.pointerId) return;
    dragRef.current = null;
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      // Ignore synthetic pointer capture errors.
    }
    const finalDelta = cancelled
      ? 0
      : event.clientY === 0 && active.deltaY > 0
        ? active.deltaY
        : Math.max(0, event.clientY - active.startY);
    resetVisual();
    if (!cancelled && finalDelta >= DRAG_DISMISS_THRESHOLD_PX) {
      onDismissRef.current();
    }
  }

  return {
    onPointerDown,
    onPointerMove,
    onPointerUp: (event: ReactPointerEvent<HTMLElement>) => finishDrag(event, false),
    onPointerCancel: (event: ReactPointerEvent<HTMLElement>) => finishDrag(event, true),
    onLostPointerCapture: (event: ReactPointerEvent<HTMLElement>) => finishDrag(event, true),
  };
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
  const dragHandlers = useSheetDragDismiss({ open, onDismiss: onClose, panelRef });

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
        <div className="ui-bottom-sheet-drag-zone" {...dragHandlers}>
          <div className="ui-bottom-sheet-handle" aria-hidden="true" />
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
