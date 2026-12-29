import { useCallback, useEffect, useId, useLayoutEffect, useRef, useState } from "react";

export function DisclosureHelp({
  label = "How to expand items",
  text = "Click anywhere on an item’s summary bar to expand or collapse its details.",
}: {
  label?: string;
  text?: string;
}) {
  const id = useId();
  const wrapperRef = useRef<HTMLDivElement>(null);
  const buttonRef = useRef<HTMLButtonElement>(null);
  const tipRef = useRef<HTMLParagraphElement>(null);
  const [open, setOpen] = useState(false);
  const [focused, setFocused] = useState(false);
  const [hovered, setHovered] = useState(false);
  const [dismissed, setDismissed] = useState(false);

  const visible = open || (!dismissed && (focused || hovered));

  const syncPosition = useCallback(() => {
    const tip = tipRef.current;
    const button = buttonRef.current;
    if (!tip || !button) return;
    tip.style.transform = "";
    const vw = window.innerWidth;
    if (vw <= 0) return;
    const btnRect = button.getBoundingClientRect();
    const preferStart = btnRect.left < vw / 2;
    tip.style.insetInlineStart = preferStart ? "0" : "auto";
    tip.style.insetInlineEnd = preferStart ? "auto" : "0";
    const tipRect = tip.getBoundingClientRect();
    if (tipRect.width === 0) return;
    const margin = 8;
    let delta = 0;
    if (tipRect.right > vw - margin) {
      delta = vw - margin - tipRect.right;
    } else if (tipRect.left < margin) {
      delta = margin - tipRect.left;
    }
    if (delta !== 0) {
      tip.style.transform = `translateX(${Math.round(delta)}px)`;
    }
  }, []);

  useLayoutEffect(() => {
    const tip = tipRef.current;
    if (!visible) {
      if (tip) {
        tip.style.insetInlineStart = "";
        tip.style.insetInlineEnd = "";
        tip.style.transform = "";
      }
      return undefined;
    }
    syncPosition();
    window.addEventListener("resize", syncPosition);
    return () => window.removeEventListener("resize", syncPosition);
  }, [visible, syncPosition]);

  useEffect(() => {
    if (!open && !focused) return undefined;
    function handlePointerDown(event: PointerEvent) {
      const target = event.target instanceof Node ? event.target : null;
      if (target && wrapperRef.current?.contains(target)) return;
      setOpen(false);
      setDismissed(true);
    }
    document.addEventListener("pointerdown", handlePointerDown);
    return () => document.removeEventListener("pointerdown", handlePointerDown);
  }, [open, focused]);

  return (
    <div
      ref={wrapperRef}
      className="home-disclosure-help"
      data-open={open ? "true" : "false"}
      data-dismissed={dismissed ? "true" : "false"}
      onBlur={(event) => {
        const next = event.relatedTarget instanceof Node ? event.relatedTarget : null;
        if (!next || !wrapperRef.current?.contains(next)) {
          setOpen(false);
          setFocused(false);
          setHovered(false);
          setDismissed(false);
        }
      }}
      onMouseLeave={() => {
        setHovered(false);
        if (!open) setDismissed(false);
      }}
    >
      <button
        ref={buttonRef}
        type="button"
        aria-label={label}
        aria-describedby={id}
        aria-expanded={open}
        onMouseEnter={() => {
          setHovered(true);
          setDismissed(false);
        }}
        onFocus={() => {
          setFocused(true);
          setDismissed(false);
        }}
        onClick={() => {
          if (open) {
            setOpen(false);
            setDismissed(true);
          } else {
            setOpen(true);
            setDismissed(false);
          }
        }}
        onKeyDown={(event) => {
          if (event.key === "Escape") {
            event.stopPropagation();
            setOpen(false);
            setDismissed(true);
          }
        }}
      >
        <span aria-hidden="true">ⓘ</span>
      </button>
      <p ref={tipRef} id={id} role="tooltip">
        {text}
      </p>
    </div>
  );
}
