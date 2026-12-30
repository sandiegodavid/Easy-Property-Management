import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type MouseEvent as ReactMouseEvent,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import { Link, NavLink, useLocation } from "react-router-dom";
import { BottomSheet, trapSheetTabKey, useMobileFormChrome } from "@epm/ui";
import { destinations, selectMobileNavigationDestinations } from "./destinations";
import { useHostedSessionActions } from "./hosted-session-actions";
import { hostedMode } from "./hosted-session-state";
import { StedanaBrand } from "./stedana-brand";

export type NavIconKind =
  | (typeof destinations)[number]["icon"]
  | "feedback"
  | "invite"
  | "search"
  | "tasks"
  | "more"
  | "forms"
  | "menu"
  | "collapse";

export function NavigationIcon({ kind }: { kind: NavIconKind }) {
  const paths: Record<NavIconKind, string> = {
    home: "m3 10 9-7 9 7v10H3Zm6 10v-8h6v8",
    building: "M4 21V3h12v18M16 9h4v12M8 7h4M8 11h4M8 15h4M8 21v-3h4v3",
    people:
      "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M22 21v-2a4 4 0 0 0-3-3.87M16 3a4 4 0 0 1 0 8M13 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
    key: "M15 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M11 11v10M11 17h4M11 21h3",
    wallet: "M20 8V4H4v16h16v-5M4 8h18v8h-7V8",
    tools: "m14 6 4 4M4 20l8-8M14 3l-3 3 7 7 3-3M3 15l6 6",
    settings:
      "M9 3h6l1 3 3 1 2 5-2 5-3 1-1 3H9l-1-3-3-1-2-5 2-5 3-1ZM16 12a4 4 0 1 1-8 0 4 4 0 0 1 8 0",
    feedback: "M21 15a2 2 0 0 1-2 2H7l-4 4V5a2 2 0 0 1 2-2h14a2 2 0 0 1 2 2zM8 9h8M8 13h5",
    invite:
      "M16 21v-2a4 4 0 0 0-4-4H5a4 4 0 0 0-4 4v2M12.5 7a4 4 0 1 1-8 0 4 4 0 0 1 8 0M20 8v6M17 11h6",
    search: "M11 19a8 8 0 1 0 0-16 8 8 0 0 0 0 16ZM21 21l-4.35-4.35",
    tasks: "M9 11l3 3L22 4M21 12v7a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2h11",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    forms: "M14 2H6a2 2 0 0 0-2 2v16a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2V8ZM14 2v6h6M8 13h8M8 17h5",
    menu: "M4 6h16M4 12h16M4 18h16",
    collapse: "M15 18l-6-6 6-6",
  };
  return (
    <svg
      className="navigation-icon"
      viewBox="0 0 24 24"
      width="17"
      height="17"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.6"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d={paths[kind]} />
    </svg>
  );
}

export interface BackupSummaryState {
  isError: boolean;
  data?: { lastSuccessAt?: string | null; needsAttention?: boolean } | null;
}

export interface FeedbackLinks {
  feedbackFormUrl?: string | null;
  inviteRequestUrl?: string | null;
}

export function WorkspaceStatusBlock({ backup }: { backup: BackupSummaryState }) {
  return (
    <div className="sidebar-status" aria-label="Workspace and backup status">
      <p role="status">
        {hostedMode() ? "Demo workspace connected." : "Local workspace connected."}
      </p>
      {hostedMode() ? (
        <p>Backups are managed by the administrator.</p>
      ) : (
        <p role="status">
          {backup.isError
            ? "Backup status unavailable"
            : !backup.data
              ? "Checking backup status…"
              : backup.data.needsAttention
                ? "Backup needs attention"
                : !backup.data.lastSuccessAt
                  ? "No successful backup yet"
                  : "Last backup"}
          {backup.data?.lastSuccessAt && !backup.isError && (
            <>
              {" · "}
              <time dateTime={backup.data.lastSuccessAt}>
                {new Date(backup.data.lastSuccessAt).toLocaleString(undefined, {
                  dateStyle: "short",
                  timeStyle: "short",
                })}
              </time>
            </>
          )}
        </p>
      )}
    </div>
  );
}

export function MobileTopBar({
  unfinishedCount,
  showUnfinishedForms = true,
  isReader = false,
}: {
  unfinishedCount: number;
  showUnfinishedForms?: boolean;
  isReader?: boolean;
}) {
  return (
    <header className="mobile-top-bar" aria-label="Workspace bar">
      <h1 className="mobile-top-bar-brand">
        <Link to="/home" aria-label="Stedana home">
          <StedanaBrand variant="operator" />
        </Link>
      </h1>
      <div className="mobile-top-bar-actions">
        {isReader && (
          <span
            className="record-pill role-reader-badge"
            data-testid="reader-role-badge"
            aria-label="Workspace role: Read-only (Reader)"
          >
            Read-only (Reader)
          </span>
        )}
        <Link id="search-entry" to="/search" className="mobile-top-bar-action" aria-label="Search">
          <NavigationIcon kind="search" />
        </Link>
        {showUnfinishedForms && unfinishedCount > 0 && (
          <Link
            to="/settings/recovery"
            className="mobile-top-bar-action mobile-top-bar-action--badge"
            aria-label={`Unfinished forms (${unfinishedCount})`}
          >
            <NavigationIcon kind="forms" />
            <span className="record-pill" aria-hidden="true">
              {unfinishedCount}
            </span>
          </Link>
        )}
        <Link to="/tasks" className="mobile-top-bar-action" aria-label="Tasks">
          <NavigationIcon kind="tasks" />
        </Link>
      </div>
    </header>
  );
}

export function MobileBottomBar({
  ordered,
  hiddenIds,
  destinationOrder,
  unfinishedCount,
  showUnfinishedForms = true,
  feedback,
  backup,
}: {
  ordered: readonly (typeof destinations)[number][];
  hiddenIds: readonly string[];
  destinationOrder: readonly string[];
  unfinishedCount: number;
  showUnfinishedForms?: boolean;
  feedback?: FeedbackLinks | null;
  backup: BackupSummaryState;
}) {
  const { hasFullPageForm } = useMobileFormChrome();
  const sessionActions = useHostedSessionActions();
  const location = useLocation();
  const [moreOpen, setMoreOpen] = useState(false);
  const [lastPath, setLastPath] = useState(location.pathname);
  const moreTriggerRef = useRef<HTMLButtonElement>(null);

  if (lastPath !== location.pathname) {
    setLastPath(location.pathname);
    if (moreOpen) setMoreOpen(false);
  }

  const backupAttention = !hostedMode() && (backup.isError || Boolean(backup.data?.needsAttention));
  const { pinned, overflowVisible, hidden } = selectMobileNavigationDestinations(
    ordered,
    hiddenIds,
    destinationOrder,
  );

  if (hasFullPageForm) return null;

  return (
    <>
      <nav className="mobile-bottom-bar" aria-label="Primary navigation">
        {pinned.map((item) => (
          <NavLink key={item.id} to={item.route} className="mobile-bottom-tab">
            <NavigationIcon kind={item.icon} />
            <span>{item.label}</span>
          </NavLink>
        ))}
        <button
          ref={moreTriggerRef}
          type="button"
          className="mobile-bottom-tab mobile-bottom-more"
          aria-expanded={moreOpen}
          aria-haspopup="dialog"
          aria-label={backupAttention ? "More (backup needs attention)" : "More"}
          onClick={() => setMoreOpen(true)}
        >
          <NavigationIcon kind="more" />
          <span>More</span>
          {backupAttention && <span className="mobile-attention-dot" aria-hidden="true" />}
        </button>
      </nav>

      <BottomSheet
        open={moreOpen}
        onClose={() => setMoreOpen(false)}
        title="More"
        triggerRef={moreTriggerRef}
        className="mobile-more-sheet"
      >
        {overflowVisible.length > 0 && (
          <nav className="mobile-more-nav" aria-label="More destinations">
            {overflowVisible.map((item) => (
              <NavLink key={item.id} to={item.route} onClick={() => setMoreOpen(false)}>
                <NavigationIcon kind={item.icon} />
                <span>{item.label}</span>
              </NavLink>
            ))}
          </nav>
        )}

        <nav className="mobile-more-nav mobile-more-utility" aria-label="Workspace tools">
          <NavLink to="/settings" onClick={() => setMoreOpen(false)}>
            <NavigationIcon kind="settings" />
            <span>Settings</span>
          </NavLink>
          {showUnfinishedForms && (
            <NavLink to="/settings/recovery" onClick={() => setMoreOpen(false)}>
              <NavigationIcon kind="forms" />
              <span>Unfinished forms</span>
              {unfinishedCount > 0 && (
                <span
                  className="record-pill"
                  aria-label={`${unfinishedCount} unfinished ${unfinishedCount === 1 ? "form" : "forms"}`}
                >
                  {unfinishedCount}
                </span>
              )}
            </NavLink>
          )}
          {feedback?.feedbackFormUrl && (
            <a
              href={feedback.feedbackFormUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => setMoreOpen(false)}
            >
              <NavigationIcon kind="feedback" />
              <span>Send feedback</span>
            </a>
          )}
          {feedback?.inviteRequestUrl && (
            <a
              href={feedback.inviteRequestUrl}
              target="_blank"
              rel="noopener noreferrer"
              onClick={() => setMoreOpen(false)}
            >
              <NavigationIcon kind="invite" />
              <span>Request invite</span>
            </a>
          )}
        </nav>

        {hidden.length > 0 && (
          <details className="mobile-more-hidden">
            <summary>Hidden destinations</summary>
            <nav className="mobile-more-nav" aria-label="Hidden destinations">
              {hidden.map((item) => (
                <NavLink key={item.id} to={item.route} onClick={() => setMoreOpen(false)}>
                  <NavigationIcon kind={item.icon} />
                  <span>{item.label}</span>
                </NavLink>
              ))}
            </nav>
          </details>
        )}

        <div className="mobile-more-status">
          <WorkspaceStatusBlock backup={backup} />
        </div>

        {sessionActions && (
          <section className="mobile-more-session" aria-label="Hosted session">
            <p className="ui-muted">
              Workspace: {sessionActions.workspaceHost}
              {sessionActions.readOnly ? " (read-only)" : ""}
            </p>
            {sessionActions.expiresAtIso && (
              <p className="ui-muted">
                {sessionActions.mode === "demo" ? "Demo expires" : "Session expires"}{" "}
                <time dateTime={sessionActions.expiresAtIso}>
                  {new Date(sessionActions.expiresAtIso).toLocaleString()}
                </time>
                .
              </p>
            )}
            <div className="mobile-more-session-actions">
              {sessionActions.openSecurityPanel && (
                <button
                  type="button"
                  onClick={() => {
                    setMoreOpen(false);
                    sessionActions.openSecurityPanel?.();
                  }}
                >
                  Security &amp; devices
                </button>
              )}
              {sessionActions.renewSignIn && (
                <button
                  type="button"
                  disabled={sessionActions.renewalActive}
                  onClick={() => {
                    setMoreOpen(false);
                    sessionActions.renewSignIn?.();
                  }}
                >
                  Renew sign-in
                </button>
              )}
              <button
                type="button"
                disabled={sessionActions.busy || sessionActions.pendingSignOut}
                onClick={() => {
                  setMoreOpen(false);
                  sessionActions.requestSignOut("current");
                }}
              >
                Sign out this device
              </button>
              <button
                type="button"
                disabled={sessionActions.busy || sessionActions.pendingSignOut}
                onClick={() => {
                  setMoreOpen(false);
                  sessionActions.requestSignOut("all");
                }}
              >
                Sign out all devices
              </button>
            </div>
            {sessionActions.supportContact && (
              <p className="ui-muted">
                Support:{" "}
                <a href={`mailto:${sessionActions.supportContact}`}>
                  {sessionActions.supportContact}
                </a>
              </p>
            )}
          </section>
        )}
      </BottomSheet>
    </>
  );
}

export function TabletTopBar({
  unfinishedCount,
  showUnfinishedForms = true,
  isReader = false,
  homeReturn,
}: {
  unfinishedCount: number;
  showUnfinishedForms?: boolean;
  isReader?: boolean;
  homeReturn: ReactNode;
}) {
  return (
    <header className="tablet-top-bar" aria-label="Workspace bar">
      <h1 className="tablet-top-bar-brand">
        <Link to="/home" aria-label="Stedana home">
          <StedanaBrand variant="operator" />
        </Link>
      </h1>
      <div className="workspace-toolbar">
        <Link id="search-entry" to="/search">
          Search (Ctrl/⌘ K)
        </Link>
        {isReader && (
          <span
            className="record-pill role-reader-badge"
            data-testid="reader-role-badge"
            aria-label="Workspace role: Read-only (Reader)"
          >
            Read-only (Reader)
          </span>
        )}
        <Link to="/tasks">Tasks</Link>
        {showUnfinishedForms && (
          <Link to="/settings/recovery">
            Unfinished forms
            {unfinishedCount > 0 && (
              <span
                className="record-pill"
                aria-label={`${unfinishedCount} unfinished ${unfinishedCount === 1 ? "form" : "forms"}`}
              >
                {unfinishedCount}
              </span>
            )}
          </Link>
        )}
        {homeReturn}
      </div>
    </header>
  );
}

const TABLET_RAIL_KEY = "epm.tablet.rail.expanded";
const TABLET_RAIL_SWIPE_ENGAGE_PX = 12;
const TABLET_RAIL_SWIPE_DISMISS_PX = 56;

function readTabletRailExpanded(): boolean {
  try {
    return window.localStorage.getItem(TABLET_RAIL_KEY) === "true";
  } catch {
    return false;
  }
}

function writeTabletRailExpanded(expanded: boolean) {
  try {
    window.localStorage.setItem(TABLET_RAIL_KEY, expanded ? "true" : "false");
  } catch {
    // Ignore storage write failures in restricted browser modes.
  }
}

export function TabletRail({
  ordered,
  hiddenIds,
  docked,
  feedback,
  backup,
}: {
  ordered: readonly (typeof destinations)[number][];
  hiddenIds: readonly string[];
  docked: boolean;
  feedback?: FeedbackLinks | null;
  backup: BackupSummaryState;
}) {
  const [expanded, setExpanded] = useState(readTabletRailExpanded);
  const location = useLocation();
  const [lastPath, setLastPath] = useState(location.pathname);
  const railRef = useRef<HTMLElement>(null);
  const toggleRef = useRef<HTMLButtonElement>(null);
  const moreSummaryRef = useRef<HTMLElement>(null);
  const pendingFocusRef = useRef<"more" | "toggle" | null>(null);
  const swipeRef = useRef<{
    pointerId: number;
    startX: number;
    startY: number;
    deltaX: number;
    engaged: boolean;
    aborted: boolean;
  } | null>(null);
  const suppressNextClickRef = useRef(false);

  if (lastPath !== location.pathname) {
    setLastPath(location.pathname);
    if (!docked && expanded) {
      setExpanded(false);
    }
  }

  const isOverlayOpen = !docked && expanded;
  const backupAttention = !hostedMode() && (backup.isError || Boolean(backup.data?.needsAttention));

  useEffect(() => {
    if (expanded && pendingFocusRef.current === "more") {
      pendingFocusRef.current = null;
      moreSummaryRef.current?.focus();
    } else if (!expanded && pendingFocusRef.current === "toggle") {
      pendingFocusRef.current = null;
      toggleRef.current?.focus();
    }
  }, [expanded]);

  useLayoutEffect(() => {
    if (!isOverlayOpen) return undefined;
    const shell = railRef.current?.parentElement;
    const targets = new Set<HTMLElement>();
    if (shell) {
      for (const selector of [".skip-link", ".tablet-top-bar", ".workspace-body"]) {
        const element = shell.querySelector<HTMLElement>(selector);
        if (element) targets.add(element);
      }
    }
    for (const banner of document.querySelectorAll<HTMLElement>(".hosted-session-banner")) {
      targets.add(banner);
    }
    const previousInert = new Map<HTMLElement, boolean>();
    for (const target of targets) {
      previousInert.set(target, target.inert);
      target.inert = true;
    }
    const previousOverflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    return () => {
      for (const [target, wasInert] of previousInert) {
        target.inert = wasInert;
      }
      document.body.style.overflow = previousOverflow;
    };
  }, [isOverlayOpen]);

  useEffect(() => {
    const panel = railRef.current;
    if (!isOverlayOpen) {
      swipeRef.current = null;
      suppressNextClickRef.current = false;
      if (panel) {
        panel.style.transform = "";
        panel.style.transition = "";
      }
    }
    return () => {
      swipeRef.current = null;
      suppressNextClickRef.current = false;
      if (panel) {
        panel.style.transform = "";
        panel.style.transition = "";
      }
    };
  }, [isOverlayOpen]);

  useEffect(() => {
    if (!isOverlayOpen) return undefined;
    function onKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        event.preventDefault();
        pendingFocusRef.current = "toggle";
        setExpanded(false);
        writeTabletRailExpanded(false);
        return;
      }
      trapSheetTabKey(event, railRef.current);
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isOverlayOpen]);

  function resetSwipeVisual() {
    const panel = railRef.current;
    if (!panel) return;
    panel.style.transform = "";
    panel.style.transition = "";
  }

  function handleSwipePointerDown(event: ReactPointerEvent<HTMLElement>) {
    if (!isOverlayOpen || swipeRef.current?.engaged || !event.isPrimary) return;
    if (event.pointerType === "mouse" && event.button !== 0) return;
    swipeRef.current = {
      pointerId: event.pointerId,
      startX: event.clientX,
      startY: event.clientY,
      deltaX: 0,
      engaged: false,
      aborted: false,
    };
  }

  function handleSwipePointerMove(event: ReactPointerEvent<HTMLElement>) {
    const active = swipeRef.current;
    if (!active || active.pointerId !== event.pointerId || active.aborted) return;
    const dx = event.clientX - active.startX;
    const dy = event.clientY - active.startY;
    if (!active.engaged) {
      if (Math.abs(dy) >= TABLET_RAIL_SWIPE_ENGAGE_PX && Math.abs(dy) >= Math.abs(dx)) {
        active.aborted = true;
        return;
      }
      if (dx <= -TABLET_RAIL_SWIPE_ENGAGE_PX && Math.abs(dx) > Math.abs(dy)) {
        active.engaged = true;
        try {
          event.currentTarget.setPointerCapture(event.pointerId);
        } catch {
          // Synthetic pointer events in tests may not have an active browser pointer ID.
        }
      } else {
        return;
      }
    }
    const clampedDx = Math.min(0, dx);
    active.deltaX = clampedDx;
    const panel = railRef.current;
    if (panel) {
      panel.style.transition = "none";
      panel.style.transform = clampedDx < 0 ? `translateX(${clampedDx}px)` : "";
    }
  }

  function finishSwipe(event: ReactPointerEvent<HTMLElement>, cancelled: boolean) {
    const active = swipeRef.current;
    if (!active || active.pointerId !== event.pointerId) return;
    swipeRef.current = null;
    if (!active.engaged) return;
    try {
      if (event.currentTarget.hasPointerCapture(event.pointerId)) {
        event.currentTarget.releasePointerCapture(event.pointerId);
      }
    } catch {
      // Ignore synthetic pointer capture errors.
    }
    const finalDx = cancelled
      ? 0
      : event.clientX === 0 && active.deltaX < 0
        ? active.deltaX
        : Math.min(0, event.clientX - active.startX);
    resetSwipeVisual();
    suppressNextClickRef.current = true;
    window.setTimeout(() => {
      suppressNextClickRef.current = false;
    }, 0);
    if (!cancelled && finalDx <= -TABLET_RAIL_SWIPE_DISMISS_PX) {
      pendingFocusRef.current = "toggle";
      setExpanded(false);
      writeTabletRailExpanded(false);
    }
  }

  function handleSwipeClickCapture(event: ReactMouseEvent<HTMLElement>) {
    if (!suppressNextClickRef.current) return;
    suppressNextClickRef.current = false;
    event.preventDefault();
    event.stopPropagation();
  }

  function toggleExpanded() {
    setExpanded((current) => {
      const next = !current;
      writeTabletRailExpanded(next);
      return next;
    });
  }

  function expandForMore() {
    pendingFocusRef.current = "more";
    setExpanded(true);
    writeTabletRailExpanded(true);
  }

  function handleNavClick() {
    if (!docked && expanded) {
      setExpanded(false);
    }
  }

  const visible = ordered.filter((item) => !hiddenIds.includes(item.id));
  const hidden = ordered.filter((item) => hiddenIds.includes(item.id));

  return (
    <>
      {isOverlayOpen && (
        <button
          type="button"
          className="tablet-rail-scrim"
          aria-hidden="true"
          tabIndex={-1}
          onClick={() => {
            pendingFocusRef.current = "toggle";
            setExpanded(false);
            writeTabletRailExpanded(false);
          }}
        />
      )}
      <aside
        ref={railRef}
        className="tablet-rail"
        data-expanded={expanded ? "true" : "false"}
        data-overlay={!docked ? "true" : undefined}
        role={isOverlayOpen ? "none" : undefined}
        aria-label={isOverlayOpen ? undefined : "Workspace navigation"}
        onPointerDown={handleSwipePointerDown}
        onPointerMove={handleSwipePointerMove}
        onPointerUp={(event) => finishSwipe(event, false)}
        onPointerCancel={(event) => finishSwipe(event, true)}
        onLostPointerCapture={(event) => finishSwipe(event, true)}
        onClickCapture={handleSwipeClickCapture}
      >
        <div
          className="tablet-rail-inner"
          role={isOverlayOpen ? "dialog" : undefined}
          aria-modal={isOverlayOpen ? true : undefined}
          aria-label={isOverlayOpen ? "Workspace navigation" : undefined}
        >
          <button
            ref={toggleRef}
            type="button"
            className="tablet-rail-toggle"
            aria-expanded={expanded}
            aria-label={
              expanded
                ? "Collapse navigation"
                : backupAttention
                  ? "Expand navigation (backup needs attention)"
                  : "Expand navigation"
            }
            title={expanded ? "Collapse navigation" : "Expand navigation"}
            onClick={toggleExpanded}
          >
            <NavigationIcon kind={expanded ? "collapse" : "menu"} />
            <span className="tablet-rail-label">{expanded ? "Collapse" : "Menu"}</span>
            {!expanded && backupAttention && (
              <span className="mobile-attention-dot" aria-hidden="true" />
            )}
          </button>

          <nav className="tablet-rail-nav" aria-label="Primary navigation">
            {visible.map((item) => (
              <NavLink
                key={item.id}
                to={item.route}
                title={expanded ? undefined : item.label}
                aria-label={item.label}
                onClick={handleNavClick}
              >
                <NavigationIcon kind={item.icon} />
                <span className="tablet-rail-label">{item.label}</span>
              </NavLink>
            ))}
          </nav>

          {hidden.length > 0 &&
            (expanded ? (
              <details className="more-destinations" open>
                <summary ref={moreSummaryRef}>More</summary>
                <nav aria-label="Hidden destinations">
                  {hidden.map((item) => (
                    <NavLink key={item.id} to={item.route} onClick={handleNavClick}>
                      <NavigationIcon kind={item.icon} />
                      <span>{item.label}</span>
                    </NavLink>
                  ))}
                </nav>
              </details>
            ) : (
              <button
                type="button"
                className="tablet-rail-more-trigger"
                title="More destinations"
                aria-label="More destinations"
                onClick={expandForMore}
              >
                <NavigationIcon kind="more" />
                <span className="tablet-rail-label">More</span>
              </button>
            ))}

          <div className="sidebar-footer">
            <NavLink
              to="/settings"
              title={expanded ? undefined : "Settings"}
              aria-label="Settings"
              onClick={handleNavClick}
            >
              <NavigationIcon kind="settings" />
              <span className="tablet-rail-label">Settings</span>
            </NavLink>
            {feedback?.feedbackFormUrl && (
              <a
                href={feedback.feedbackFormUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={expanded ? undefined : "Send feedback"}
                aria-label="Send feedback"
              >
                <NavigationIcon kind="feedback" />
                <span className="tablet-rail-label">Send feedback</span>
              </a>
            )}
            {feedback?.inviteRequestUrl && (
              <a
                href={feedback.inviteRequestUrl}
                target="_blank"
                rel="noopener noreferrer"
                title={expanded ? undefined : "Request invite"}
                aria-label="Request invite"
              >
                <NavigationIcon kind="invite" />
                <span className="tablet-rail-label">Request invite</span>
              </a>
            )}
            {expanded && <WorkspaceStatusBlock backup={backup} />}
          </div>
        </div>
      </aside>
    </>
  );
}
