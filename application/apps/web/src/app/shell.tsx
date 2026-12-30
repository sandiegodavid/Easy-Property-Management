import { lazy, Suspense, useEffect, useLayoutEffect, useRef, useState } from "react";
import { api } from "@epm/contracts";
import { useQuery } from "@tanstack/react-query";
import {
  createBrowserRouter,
  createRoutesFromElements,
  RouterProvider,
  Link,
  NavLink,
  Navigate,
  Outlet,
  Route,
  useLocation,
  useNavigate,
  useOutletContext,
  useParams,
  useSearchParams,
} from "react-router-dom";
import {
  FORM_FACTOR_QUERIES,
  MobileFormChromeProvider,
  ScrollStrip,
  useFormFactor,
  useMediaQuery,
  useMobileFormChrome,
} from "@epm/ui";
import { useWorkspace } from "./workspace-gate";
import {
  MobileBottomBar,
  MobileTopBar,
  NavigationIcon,
  TabletRail,
  TabletTopBar,
  WorkspaceStatusBlock,
} from "./mobile-navigation";
import { PageAsOfProvider } from "../shared/page-as-of";
import {
  destinations,
  destination,
  orderedNavigationDestinations,
  ownerSections,
  propertySections,
  contextSectionLabels,
  contextPath,
} from "./destinations";
import { PreferencesProvider, PreferenceSettings, usePreferences } from "./preferences";
import { fetchRecoveryPage, RecoveryPage } from "../shared/recovery-page";
import { Directory, ContextOverview, ContextNavigator } from "../shared/context-reads";
import { PortfolioCommand, PortfolioRecord, PropertyCreateButton } from "../workflows/portfolio";
import {
  UnitBreakdown,
  PortfolioOpening,
  PortfolioStatusSummary,
  usePortfolioStatusSummary,
} from "../workflows/portfolio-status";
import { MetadataSearch } from "../shared/search";
import { CoveragePage, CoverageResume } from "../shared/coverage";
import { Home } from "../shared/home";
import { HomeCollectionPage } from "../shared/home-collection-page";
import { HomeInventoryPage } from "../shared/home-inventory-page";
import { usePropertyRecord } from "../shared/use-property-record";
import { MapsAddressLink } from "../shared/maps-address-link";
import {
  DirectoryParentReturn,
  HomeReturn,
  ParentBackLink,
  useParentScroll,
} from "../shared/home-navigation";
import { readResult } from "../workflows/reads";
import { ContactList } from "../workflows/identity-detail";
import { HostedMaintenanceBanner } from "./hosted-settings";
import { HostedTeamSettings } from "./hosted-team";
import { CsvExportSettings } from "./csv-export";
import { CsvExportShellStatus } from "./csv-export-shell-link";
import { hostedMode, supportContact } from "./hosted-session-state";
import { useFeedbackAvailability } from "./product-feedback";
import { useCapability, useCurrentMember, useIsReader } from "./capabilities";
import { formatHomeTime } from "../shared/home-time";

const IdentityWorkspace = lazy(() =>
  import("../workflows/identity").then((view) => ({ default: view.IdentityWorkspace })),
);
const ProviderWorkspace = lazy(() =>
  import("../workflows/providers").then((view) => ({ default: view.ProviderWorkspace })),
);
const LeasingWorkspace = lazy(() =>
  import("../workflows/leasing").then((view) => ({ default: view.LeasingWorkspace })),
);
const InspectionWorkspace = lazy(() =>
  import("../workflows/inspections").then((view) => ({ default: view.InspectionWorkspace })),
);
const MoneyWorkspace = lazy(() =>
  import("../workflows/money").then((view) => ({ default: view.MoneyWorkspace })),
);
const WorkWorkspace = lazy(() =>
  import("../workflows/work").then((view) => ({ default: view.WorkWorkspace })),
);
const AiDraftReview = lazy(() =>
  import("../workflows/ai-governance").then((view) => ({ default: view.AiDraftReview })),
);
const AiGovernanceSettings = lazy(() =>
  import("../workflows/ai-governance").then((view) => ({ default: view.AiGovernanceSettings })),
);

function SidebarNavigation({
  items,
  hiddenIds,
  bounded = false,
}: {
  items: readonly (typeof destinations)[number][];
  hiddenIds: readonly string[];
  bounded?: boolean;
}) {
  const container = useRef<HTMLDivElement>(null);
  const measurement = useRef<HTMLDivElement>(null);
  const [layout, setLayout] = useState({ count: items.length, overflowHeight: 0 });
  const visible = items.filter((item) => !hiddenIds.includes(item.id));
  const hidden = items.filter((item) => hiddenIds.includes(item.id));
  useLayoutEffect(() => {
    if (!bounded) return;
    const root = container.current;
    const measure = measurement.current;
    if (!root || !measure) return;
    function resize() {
      if (!root || !measure || root.clientHeight === 0) return;
      const heights = Array.from(measure.children, (child) => child.getBoundingClientRect().height);
      const moreHeight = heights.pop() ?? 0;
      // The container height must reflect the space available in the sidebar,
      // not the height of the items currently rendered. A measurement taken
      // when the container has collapsed to about one row is measuring its
      // own rendered output; acting on it collapses the layout to zero and
      // it can never recover, so ignore it.
      if (moreHeight > 0 && root.clientHeight < moreHeight * 1.5) return;
      const gap = parseFloat(getComputedStyle(measure).rowGap) || 0;
      const fullHeight =
        heights.reduce((sum, height) => sum + height, 0) + Math.max(0, heights.length - 1) * gap;
      let count = heights.length;
      let overflowHeight = 0;
      if (fullHeight > root.clientHeight || hidden.length > 0) {
        // Reserve room for More and its scrollable contents, even while collapsed.
        const reserve = Math.min(root.clientHeight * 0.4, (heights[0] ?? moreHeight) * 3);
        let used = 0;
        count = 0;
        for (const height of heights) {
          const next = used + (count ? gap : 0) + height;
          if (next + moreHeight + reserve > root.clientHeight) break;
          used = next;
          count += 1;
        }
        // Never give the More menu a zero height when it holds destinations:
        // it must always show at least one row (it scrolls beyond that).
        overflowHeight = Math.max(moreHeight, root.clientHeight - used - moreHeight);
      }
      setLayout((previous) =>
        previous.count === count && previous.overflowHeight === overflowHeight
          ? previous
          : { count, overflowHeight },
      );
    }
    resize();
    const observer = new ResizeObserver(resize);
    observer.observe(root);
    observer.observe(measure);
    return () => observer.disconnect();
  }, [bounded, items, hidden.length]);
  const count = bounded ? layout.count : visible.length;
  const remaining = [...visible.slice(count), ...hidden];
  const link = (item: (typeof destinations)[number]) => (
    <NavLink key={item.id} to={item.route}>
      <NavigationIcon kind={item.icon} />
      {item.label}
    </NavLink>
  );
  return (
    <div className="sidebar-navigation" ref={container}>
      {bounded && (
        <div className="navigation-measure" ref={measurement} aria-hidden="true">
          {visible.map((item) => (
            <span className="navigation-measure-item" key={item.id}>
              <NavigationIcon kind={item.icon} />
              {item.label}
            </span>
          ))}
          <span className="navigation-measure-item">&nbsp;</span>
        </div>
      )}
      <nav aria-label="Primary navigation">{visible.slice(0, count).map(link)}</nav>
      {remaining.length > 0 && (
        <details className="more-destinations">
          <summary>More</summary>
          <nav
            aria-label="Hidden destinations"
            style={bounded ? { maxHeight: layout.overflowHeight } : undefined}
          >
            {remaining.map(link)}
          </nav>
        </details>
      )}
    </div>
  );
}

function LeasingPage() {
  const [params] = useSearchParams();
  return params.get("workflow")?.startsWith("inspection.") ||
    params.get("workflow") === "file.link.archive" ||
    params.has("templates") ? (
    <InspectionWorkspace key={params.toString()} />
  ) : (
    <LeasingWorkspace />
  );
}

function OwnersPage() {
  const [params] = useSearchParams();
  return params.has("workflow") ? <WorkflowPage kind="identity" /> : <Directory kind="owner" />;
}

function PropertiesPage() {
  const [params] = useSearchParams();
  return params.has("workflow") ? (
    <PortfolioCommand key={params.toString()} />
  ) : params.get("units") === "all" ? (
    <UnitBreakdown />
  ) : (
    <PropertiesDirectory />
  );
}

function PropertiesDirectory() {
  const summary = usePortfolioStatusSummary();
  return (
    <Directory
      kind="property"
      headingAction={<PropertyCreateButton />}
      headingAside={<PortfolioOpening {...summary} />}
      beforeFilters={
        <section aria-label="Property setup">
          <PortfolioStatusSummary {...summary} />
        </section>
      }
    />
  );
}

function PropertyDetails({ tab }: { tab: string }) {
  const { id = "" } = useParams();
  if (tab === "units") return <PortfolioRecord id={id} view="spaces" />;
  return <PortfolioRecord id={id} />;
}
function WorkflowPage({ kind }: { kind: "provider" | "identity" }) {
  const [params] = useSearchParams();
  const location = useLocation();
  const key = `${location.pathname}:${params.get("workflow")}:${params.get("target")}:${params.get("child")}:${params.get("resume")}`;
  return kind === "provider" ? <ProviderWorkspace key={key} /> : <IdentityWorkspace key={key} />;
}

function SharedIdentityPage() {
  const [params] = useSearchParams();
  const location = useLocation();
  return params.has("identity") || params.get("workflow")?.startsWith("party.") ? (
    <WorkflowPage kind="identity" />
  ) : (
    <Navigate
      to={{ pathname: "/tenants", search: location.search }}
      replace
      state={location.state as unknown}
    />
  );
}

function Unavailable() {
  return (
    <>
      <h2>Page unavailable</h2>
      <p>
        This route or capability is not available in the current interface. UI-002 proposal review
        and legal engagements are not enabled.
      </p>
      <Link to="/home">Return Home</Link>
    </>
  );
}

function ReadOnlyAccessNotice({ backTo = "/home" }: { backTo?: string }) {
  return (
    <section
      className="settings-card"
      aria-label="Read-only access"
      data-testid="read-only-access-notice"
    >
      <ParentBackLink to={backTo}>← Back</ParentBackLink>
      <h2>Read-only access</h2>
      <p>
        Your workspace role (Reader) has read-only access and does not allow creating or editing
        records.
      </p>
    </section>
  );
}

function NewPropertyRoute() {
  const canWritePortfolio = useCapability("portfolio.write");
  if (!canWritePortfolio) return <ReadOnlyAccessNotice backTo="/properties" />;
  return <Navigate to="/properties?workflow=portfolio.property.create" replace />;
}

function GuardedRecoveryPage() {
  const canWriteRecovery = useCapability("recovery.self.write");
  if (!canWriteRecovery) return <ReadOnlyAccessNotice backTo="/settings" />;
  return <RecoveryPage />;
}

function GuardedCoverageResume() {
  const canWriteCoverage = useCapability("coverage.write");
  if (!canWriteCoverage) return <ReadOnlyAccessNotice backTo="/home" />;
  return <CoverageResume />;
}
function DestinationGuard({ id }: { id: string }) {
  const { bootstrap } = useWorkspace();
  const target = destination(id);
  return target && (!target.capability || bootstrap.capabilities.includes(target.capability)) ? (
    <Outlet />
  ) : (
    <Unavailable />
  );
}
function useContextOwner(id: string, enabled: boolean) {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("owner-identity", id),
    enabled,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/parties/{party_id}", {
          signal,
          params: { path: { party_id: id } },
        }),
      ),
  });
}
function OwnerDetails() {
  const location = useLocation();
  const { scope } = useWorkspace();
  const owner = useOutletContext<ReturnType<typeof useContextOwner>>();
  const id = owner.data?.id;
  const roles = owner.data?.activeRoles ?? [];
  const hasOwnership = roles.includes("client_owner");
  const blockers = useQuery({
    queryKey: scope.key("owner-archive-properties", id),
    enabled: !!id && hasOwnership && scope.canWrite && !owner.data?.archivedAt,
    queryFn: async ({ signal }) => {
      const pages = await Promise.all(
        (["current", "scheduled"] as const).map(async (relationshipScope) =>
          readResult(
            await api.GET("/api/operator/owners/{subject_id}/overview", {
              signal,
              params: {
                path: { subject_id: id! },
                query: { relationshipScope, section: "properties", sectionLimit: 10 },
              },
            }),
          ),
        ),
      );
      return pages.flatMap((page, index) => {
        const properties = page.sections.properties;
        const relationship = index === 0 ? "current" : "scheduled";
        return properties?.kind === "properties"
          ? (properties.items ?? []).map((property) => ({ property, relationship }))
          : [];
      });
    },
  });
  if (owner.error)
    return (
      <p role="alert">
        Could not load contact details.{" "}
        <button type="button" onClick={() => void owner.refetch()}>
          Retry contact details
        </button>
      </p>
    );
  if (!owner.data) return <p role="status">Loading contact details…</p>;
  const archived = !!owner.data.archivedAt;
  return (
    <div aria-label="Owner contact details">
      <ContactList party={owner.data} allowAdd allowEditName linkContacts />
      {scope.canWrite && (
        <div className="person-tenant-lifecycle">
          {!archived && roles.length > 0 ? (
            <section aria-label="Owner archive status">
              <h3>Archiving unavailable</h3>
              <ul>
                {hasOwnership && !blockers.data?.length && (
                  <li>
                    This owner has current or scheduled ownership.{" "}
                    <Link to={`/owners/${id}/properties?relationshipScope=all`}>
                      Review related properties
                    </Link>
                  </li>
                )}
                {blockers.data?.map(({ property, relationship }) => (
                  <li key={`${property.id}-${relationship}`}>
                    This owner has {relationship} ownership at {property.displayName}.{" "}
                    <Link to={`/properties/${property.id}/overview`}>
                      {property.status === "archived"
                        ? "Review archived property"
                        : "Review ownership"}
                      {" at "}
                      {property.displayName}
                    </Link>
                  </li>
                ))}
                {roles.includes("tenant") && (
                  <li>
                    This owner also has an active tenant role.{" "}
                    <Link to={`/tenants?identity=${id}`}>Review tenant role</Link>
                  </li>
                )}
                {roles.includes("provider") && (
                  <li>
                    This owner also has an active service provider role.{" "}
                    <Link to={`/providers/${id}`}>Review service provider role</Link>
                  </li>
                )}
              </ul>
              {blockers.error && (
                <button type="button" onClick={() => void blockers.refetch()}>
                  Retry blocking properties
                </button>
              )}
              {!!blockers.data?.length && (
                <Link to={`/owners/${id}/properties?relationshipScope=all`}>
                  Review all related properties
                </Link>
              )}
            </section>
          ) : (
            <Link
              className="button-link"
              to={`/owners?workflow=${archived ? "party.restore" : "party.archive"}&target=${id}`}
              state={{ returnTo: location.pathname + location.search }}
            >
              {archived ? "Restore owner" : "Archive owner"}
            </Link>
          )}
        </div>
      )}
    </div>
  );
}

function ContextWorkspace({ kind }: { kind: "property" | "owner" }) {
  const { id = "" } = useParams();
  const property = usePropertyRecord(id, kind === "property");
  const owner = useContextOwner(id, kind === "owner");
  const [params] = useSearchParams();
  const location = useLocation();
  const sections = kind === "property" ? propertySections : ownerSections;
  const navigationState: unknown = location.state;
  const address = property.data
    ? [
        property.data.addressLine1,
        property.data.addressLine2,
        property.data.city,
        property.data.region,
        property.data.postalCode,
      ]
        .filter(Boolean)
        .join(", ")
    : "";
  if (contextPath({ kind, id }) === "/home") return <Unavailable />;
  return (
    <section className={kind === "property" ? "property-workspace" : undefined}>
      <div className={kind === "property" ? "property-workspace-header" : undefined}>
        <ContextNavigator key={`${kind}:${id}`} kind={kind} />
        <div className="directory-heading">
          <div className={kind === "property" ? "property-workspace-title" : "record-title-line"}>
            <h2>
              {kind === "property"
                ? (property.data?.displayName ?? "Property")
                : (owner.data?.displayName ?? "Owner")}
            </h2>
            {kind === "property" && property.data?.status === "archived" && (
              <div className="record-badges">
                <span className="record-pill">Archived</span>
              </div>
            )}
            {kind === "owner" && owner.data && (
              <div className="record-badges">
                <span className="record-pill">
                  {owner.data.partyKind === "individual" ? "Person" : "Organization"}
                </span>
                <span className="record-pill">{owner.data.archivedAt ? "Archived" : "Active"}</span>
              </div>
            )}
            {kind === "property" && address && (
              <p className="property-workspace-address" aria-label="Property address">
                <MapsAddressLink address={address} />
              </p>
            )}
          </div>
        </div>
        <ScrollStrip
          className="page-tabs"
          aria-label={`${kind} sections`}
          activeKey={location.pathname}
        >
          {sections.map((section) => (
            <NavLink key={section} state={navigationState} to={`${section}?${params.toString()}`}>
              {contextSectionLabels[section]}
            </NavLink>
          ))}
        </ScrollStrip>
      </div>
      {kind === "property" ? (
        <div className="property-workspace-content" role="region" aria-label="Property content">
          <Outlet />
        </div>
      ) : (
        <Outlet context={owner} />
      )}
    </section>
  );
}
const ROUTE_DEGRADED_MODULES: ReadonlyArray<{ prefix: string; modules: readonly string[] }> = [
  { prefix: "/money", modules: ["finance", "owner_accounting"] },
  { prefix: "/properties", modules: ["portfolio"] },
  { prefix: "/owners", modules: ["owner_management", "parties"] },
  { prefix: "/tenants", modules: ["tenants", "parties"] },
  { prefix: "/parties", modules: ["tenants", "parties"] },
  { prefix: "/leasing", modules: ["leases"] },
  { prefix: "/maintenance", modules: ["maintenance"] },
  { prefix: "/providers", modules: ["vendors"] },
  { prefix: "/settings/recovery", modules: ["operator_recovery"] },
  { prefix: "/coverage", modules: ["operator_coverage"] },
];

function degradedForRoute(
  pathname: string,
  degraded: ReadonlyArray<{
    module: string;
    label: string;
    accessMode: string;
    supportReference: string;
  }>,
) {
  const entry = ROUTE_DEGRADED_MODULES.find(
    (item) => pathname === item.prefix || pathname.startsWith(`${item.prefix}/`),
  );
  if (!entry) return null;
  return degraded.find((item) => entry.modules.includes(item.module)) ?? null;
}

function Layout() {
  const formFactor = useFormFactor();
  const tabletDocked = useMediaQuery(FORM_FACTOR_QUERIES.tabletDocked);
  const { hasFullPageForm } = useMobileFormChrome();
  const feedback = useFeedbackAvailability();
  useParentScroll();
  const { bootstrap, scope } = useWorkspace();
  const currentMember = useCurrentMember();
  const isReader = useIsReader();
  const canWriteRecovery = useCapability("recovery.self.write");
  const [dismissedTransferId, setDismissedTransferId] = useState<string | null>(null);
  const shellNavigate = useNavigate();
  const backup = useQuery({
    enabled: !hostedMode(),
    queryKey: scope.key("sidebar-backup-status"),
    queryFn: async ({ signal }) => {
      const result = await api.GET("/api/workspace/backup-status", { signal });
      if (!result.data || result.error) throw new Error("Backup status is unavailable.");
      return result.data;
    },
    staleTime: 60_000,
    refetchInterval: 60_000,
    retry: false,
  });
  const { draft } = usePreferences();
  const location = useLocation();
  const content = useRef<HTMLElement>(null);
  useEffect(() => {
    const searchInput =
      location.pathname === "/search"
        ? content.current?.querySelector<HTMLInputElement>("[data-workspace-search]")
        : null;
    (searchInput ?? content.current)?.focus({ preventScroll: true });
    document.title = `${
      location.pathname === "/tasks"
        ? "Tasks"
        : (destinations.find((item) => item.route === location.pathname)?.label ??
          destination(location.pathname.split("/")[1] ?? "")?.label ??
          "Workspace")
    } · Stedana`;
  }, [location.pathname]);
  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (
        !event.defaultPrevented &&
        !event.isComposing &&
        !event.altKey &&
        (event.metaKey || event.ctrlKey) &&
        event.key.toLowerCase() === "k"
      ) {
        event.preventDefault();
        if (location.pathname === "/search") {
          content.current?.querySelector<HTMLInputElement>("[data-workspace-search]")?.focus();
        } else {
          void shellNavigate("/search");
        }
      }
    }
    document.addEventListener("keydown", shortcut);
    return () => document.removeEventListener("keydown", shortcut);
  }, [location.pathname, shellNavigate]);
  const ordered = orderedNavigationDestinations(draft.destinationOrder, bootstrap.capabilities);
  const recoveryDegraded = (bootstrap.degradedModules ?? []).some(
    (item) => item.module === "operator_recovery",
  );
  const recoverySummary = useQuery({
    queryKey: scope.key("recovery-list", undefined),
    enabled: scope.canWrite && canWriteRecovery && !recoveryDegraded,
    retry: false,
    staleTime: 30_000,
    queryFn: ({ signal }) => fetchRecoveryPage(signal, undefined),
    select: (data) => data.matchingTotal,
  });
  const unfinishedCount = canWriteRecovery ? (recoverySummary.data ?? 0) : 0;
  const incomingTransfer =
    currentMember?.pendingPrimaryTransfer?.direction === "incoming" &&
    currentMember.pendingPrimaryTransfer.transferId !== dismissedTransferId
      ? currentMember.pendingPrimaryTransfer
      : null;
  const pendingBreakGlass =
    currentMember?.role === "primary" ? (currentMember.pendingBreakGlass ?? null) : null;
  const contact = hostedMode() ? supportContact() : null;
  const routeDegraded = degradedForRoute(location.pathname, bootstrap.degradedModules ?? []);
  const backupAttention = !hostedMode() && (backup.isError || Boolean(backup.data?.needsAttention));
  const showMobileBottomBar = formFactor === "mobile" && !hasFullPageForm;

  return (
    <div
      className={`shell shell--${formFactor}`}
      data-has-bottom-bar={showMobileBottomBar ? "true" : undefined}
    >
      <a className="skip-link" href="#workspace-content">
        Skip to content
      </a>

      {formFactor === "desktop" && (
        <aside>
          <div className="wide-nav">
            <SidebarNavigation items={ordered} hiddenIds={draft.hiddenDestinationIds} bounded />
          </div>
          <div className="sidebar-footer">
            <NavLink to="/settings">
              <NavigationIcon kind="settings" />
              Settings
            </NavLink>
            {feedback.data?.feedbackFormUrl && (
              <a href={feedback.data.feedbackFormUrl} target="_blank" rel="noopener noreferrer">
                <NavigationIcon kind="feedback" />
                Send feedback
              </a>
            )}
            {feedback.data?.inviteRequestUrl && (
              <a href={feedback.data.inviteRequestUrl} target="_blank" rel="noopener noreferrer">
                <NavigationIcon kind="invite" />
                Request invite
              </a>
            )}
            <WorkspaceStatusBlock backup={backup} />
          </div>
        </aside>
      )}

      {formFactor === "tablet" && (
        <>
          <TabletTopBar
            unfinishedCount={unfinishedCount}
            showUnfinishedForms={canWriteRecovery}
            isReader={isReader}
            homeReturn={<HomeReturn />}
          />
          <TabletRail
            ordered={ordered}
            hiddenIds={draft.hiddenDestinationIds}
            docked={tabletDocked}
            feedback={feedback.data}
            backup={backup}
          />
        </>
      )}

      {formFactor === "mobile" && (
        <MobileTopBar
          unfinishedCount={unfinishedCount}
          showUnfinishedForms={canWriteRecovery}
          isReader={isReader}
        />
      )}

      <section className="workspace-body">
        {formFactor === "desktop" && (
          <header className="workspace-toolbar">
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
            {canWriteRecovery && (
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
            <HomeReturn />
          </header>
        )}
        {formFactor !== "desktop" && backupAttention && (
          <p role="status" className="mobile-backup-alert">
            {backup.isError ? "Backup status unavailable." : "Backup needs attention."}{" "}
            <Link to="/settings">Open Settings</Link>
          </p>
        )}
        <HostedMaintenanceBanner />
        {pendingBreakGlass && (
          <aside
            role="alert"
            className="hosted-maintenance-banner team-veto-shell-banner"
            data-testid="break-glass-veto-banner"
          >
            <strong>Break-glass Primary transfer staged</strong> · Cooldown ends{" "}
            {formatHomeTime(pendingBreakGlass.cooldownEndsAt)}.{" "}
            <Link to="/settings/team#break-glass-veto">Cancel transfer (I still have access)</Link>
          </aside>
        )}
        {incomingTransfer && (
          <aside
            role="status"
            className="hosted-maintenance-banner"
            data-testid="incoming-primary-transfer-banner"
          >
            <strong>{incomingTransfer.counterpartyName}</strong> has offered to transfer Primary
            ownership to you (expires {formatHomeTime(incomingTransfer.expiresAt)}).{" "}
            <Link to="/settings/team#primary-custody">Review transfer</Link>{" "}
            <button
              type="button"
              onClick={() => setDismissedTransferId(incomingTransfer.transferId)}
            >
              Dismiss
            </button>
          </aside>
        )}
        <CapacityDraftReturn />
        <CsvExportShellStatus />
        {(bootstrap.degradedModules?.length ?? 0) > 0 && (
          <div role="status" className="workspace-degraded-banner">
            {(bootstrap.degradedModules ?? []).map((item) => (
              <p key={item.module}>
                <strong>{item.label}</strong>{" "}
                {item.accessMode === "blocked"
                  ? "is temporarily paused while a data consistency check is reviewed."
                  : "is temporarily in read-only mode while a data consistency check is reviewed."}{" "}
                Other workspace areas remain available.{" "}
                {hostedMode() ? (
                  <>
                    Reference: <code>{item.supportReference}</code>
                    {contact ? ` · Support: ${contact}` : ""}.
                  </>
                ) : (
                  <>
                    Reference: <code>{item.supportReference}</code> ·{" "}
                    <Link to="/settings">Open Settings</Link>.
                  </>
                )}
              </p>
            ))}
          </div>
        )}
        {!bootstrap.canWrite && <p>Workspace writes are unavailable.</p>}
        {(bootstrap.preferencesState !== "available" || !bootstrap.preferences) && (
          <p>Appearance and navigation preferences are unavailable. Using display defaults.</p>
        )}
        <section id="workspace-content" tabIndex={-1} ref={content}>
          <PageAsOfProvider key={location.pathname}>
            {formFactor === "mobile" && (
              <div className="mobile-home-return">
                <HomeReturn />
              </div>
            )}
            <DirectoryParentReturn />
            {location.pathname.startsWith("/settings/") &&
              !new URLSearchParams(location.search).has("workflow") && (
                <ParentBackLink to="/settings">← Back to Settings</ParentBackLink>
              )}
            {location.pathname === "/search" && <ParentBackLink to="/home" />}
            {routeDegraded?.accessMode === "blocked" ? (
              <section
                className="settings-card"
                aria-label={`${routeDegraded.label} temporarily unavailable`}
                data-testid="degraded-module-blocked-card"
              >
                <h2>{routeDegraded.label} is temporarily unavailable</h2>
                <p>
                  This workspace area is paused while a data consistency check is reviewed. Other
                  workspace areas remain available.
                </p>
                <p>
                  Reference: <code>{routeDegraded.supportReference}</code>
                  {contact ? ` · Support: ${contact}` : ""}
                </p>
                <p>
                  <Link to="/home">← Back to Home</Link>
                  {!hostedMode() && (
                    <>
                      {" · "}
                      <Link to="/settings">Open Settings</Link>
                    </>
                  )}
                </p>
              </section>
            ) : (
              <>
                {routeDegraded?.accessMode === "read_only" && (
                  <p role="status" data-testid="degraded-module-readonly-notice">
                    <strong>{routeDegraded.label}</strong> is read-only while consistency check is
                    under review (Reference: <code>{routeDegraded.supportReference}</code>).
                  </p>
                )}
                <Suspense fallback={<p role="status">Loading page…</p>}>
                  <Outlet />
                </Suspense>
              </>
            )}
          </PageAsOfProvider>
        </section>
      </section>

      {formFactor === "mobile" && (
        <MobileBottomBar
          ordered={ordered}
          hiddenIds={draft.hiddenDestinationIds}
          destinationOrder={draft.destinationOrder}
          unfinishedCount={unfinishedCount}
          showUnfinishedForms={canWriteRecovery}
          feedback={feedback.data}
          backup={backup}
        />
      )}
    </div>
  );
}

export function ApplicationShell() {
  const [router] = useState(() =>
    createBrowserRouter(
      createRoutesFromElements(
        <Route element={<Layout />}>
          <Route index element={<Navigate to="/home" replace />} />
          <Route element={<DestinationGuard id="home" />}>
            <Route path="/home/collections/:collection" element={<HomeCollectionPage />} />
            <Route path="/home/inventory" element={<HomeInventoryPage />} />
          </Route>
          {destinations.map((item) => (
            <Route key={item.id} element={<DestinationGuard id={item.id} />}>
              <Route
                path={item.route}
                element={
                  item.id === "home" ? (
                    <Home />
                  ) : item.id === "settings" ? (
                    <Outlet />
                  ) : item.id === "properties" ? (
                    <PropertiesPage />
                  ) : item.id === "owners" ? (
                    <OwnersPage />
                  ) : item.id === "renters" ? (
                    <WorkflowPage kind="identity" />
                  ) : item.id === "providers" ? (
                    <WorkflowPage kind="provider" />
                  ) : item.id === "leasing" ? (
                    <LeasingPage />
                  ) : item.id === "money" ? (
                    <MoneyWorkspace />
                  ) : item.id === "maintenance" ? (
                    <WorkWorkspace />
                  ) : (
                    <Unavailable />
                  )
                }
              >
                {item.id === "settings" && (
                  <>
                    <Route index element={<PreferenceSettings />} />
                    <Route path="team" element={<HostedTeamSettings />} />
                    <Route path="recovery" element={<GuardedRecoveryPage />} />
                    <Route path="data/export" element={<CsvExportSettings />} />
                    {["appearance", "navigation"].map((section) => (
                      <Route key={section} path={section} element={<PreferenceSettings />} />
                    ))}
                    <Route
                      path="ai"
                      element={
                        hostedMode() ? (
                          <p>
                            AI connections are not enabled for the Free pilot. Contact the
                            administrator.
                          </p>
                        ) : (
                          <AiGovernanceSettings />
                        )
                      }
                    />
                    <Route path="provider-categories" element={<ProviderWorkspace catalogOnly />} />
                  </>
                )}
              </Route>
            </Route>
          ))}
          <Route element={<DestinationGuard id="properties" />}>
            <Route path="/properties/new" element={<NewPropertyRoute />} />
          </Route>
          {(["property", "owner"] as const).map((kind) => (
            <Route
              key={kind}
              element={<DestinationGuard id={kind === "property" ? "properties" : "owners"} />}
            >
              <Route
                path={`${kind === "property" ? "/properties" : "/owners"}/:id`}
                element={<ContextWorkspace kind={kind} />}
              >
                <Route index element={<Navigate to="overview" replace />} />
                {kind === "property" && (
                  <Route path="setup" element={<Navigate to="../overview" replace />} />
                )}
                {(kind === "property" ? propertySections : ownerSections).map((section) => (
                  <Route
                    key={section}
                    path={section}
                    element={
                      kind === "property" && section === "units" ? (
                        <PropertyDetails tab={section} />
                      ) : kind === "owner" && section === "details" ? (
                        <OwnerDetails />
                      ) : (
                        <ContextOverview kind={kind} tab={section} />
                      )
                    }
                  />
                ))}
              </Route>
            </Route>
          ))}
          <Route element={<DestinationGuard id="providers" />}>
            <Route path="providers/:id" element={<WorkflowPage kind="provider" />} />
            <Route path="providers/:id/:section" element={<WorkflowPage kind="provider" />} />
          </Route>
          <Route element={<DestinationGuard id="renters" />}>
            <Route path="parties" element={<SharedIdentityPage />} />
          </Route>
          <Route element={<DestinationGuard id="leasing" />}>
            <Route path="leases" element={<LeasesDirectoryRedirect />} />
            <Route path="leases/:id" element={<LeasingPage />} />
            {[
              "overview",
              "participants",
              "terms",
              "renewals",
              "termination",
              "money",
              "inspections",
              "documents",
              "history",
            ].map((section) => (
              <Route key={section} path={`leases/:id/${section}`} element={<LeasingPage />} />
            ))}
            <Route path="inspections/:id" element={<InspectionWorkspace />} />
          </Route>
          <Route path="tasks" element={<WorkWorkspace kind="task" />} />
          <Route path="tasks/:id" element={<WorkWorkspace kind="task" />} />
          <Route path="conversations" element={<WorkWorkspace kind="communication" />} />
          <Route path="maintenance/issues/:id" element={<WorkWorkspace />} />
          <Route path="search" element={<MetadataSearch />} />
          <Route
            path="ai/review/:id"
            element={
              hostedMode() ? (
                <>
                  <p>
                    <ParentBackLink to="/settings">← Back to Settings</ParentBackLink>
                  </p>
                  <p>AI review is not enabled for the Free pilot.</p>
                </>
              ) : (
                <AiDraftReview />
              )
            }
          />
          <Route path="coverage/:kind/:id/:area" element={<CoveragePage />} />
          <Route path="coverage/reviews/:id" element={<GuardedCoverageResume />} />
          <Route path="*" element={<Unavailable />} />
        </Route>,
      ),
    ),
  );
  return (
    <PreferencesProvider>
      <MobileFormChromeProvider>
        <RouterProvider router={router} />
      </MobileFormChromeProvider>
    </PreferencesProvider>
  );
}

function LeasesDirectoryRedirect() {
  const location = useLocation();
  return <Navigate to={`/leasing${location.search}${location.hash}`} replace />;
}

// Remember only the route to the server-side draft while managing inventory in this tab.
function CapacityDraftReturn() {
  const { scope } = useWorkspace();
  const location = useLocation();
  const key = JSON.stringify(scope.key("capacity-return"));
  const params = new URLSearchParams(location.search);
  const breakdown = location.pathname === "/properties" && params.get("units") === "all";
  const state = location.state as { returnTo?: string } | null;
  const incoming = breakdown ? state?.returnTo : undefined;
  const resumed = params.get("resume");
  useEffect(() => {
    try {
      if (typeof incoming === "string" && incoming.startsWith("/properties?")) {
        const source = new URLSearchParams(incoming.split("?")[1]);
        if (!source.get("workflow")?.startsWith("portfolio.") || !source.get("resume")) return;
        const route = new URLSearchParams();
        for (const field of ["workflow", "target", "child", "resume"]) {
          const value = source.get(field);
          if (value) route.set(field, value);
        }
        sessionStorage.setItem(key, route.toString());
      } else if (
        resumed &&
        new URLSearchParams(sessionStorage.getItem(key) ?? "").get("resume") === resumed
      ) {
        sessionStorage.removeItem(key);
      }
    } catch {
      // Unfinished forms remains available when browser storage is disabled.
    }
  }, [incoming, key, resumed]);
  if (breakdown || !location.pathname.startsWith("/properties") || params.has("workflow"))
    return null;
  let route: string | null;
  try {
    route = sessionStorage.getItem(key);
  } catch {
    return null;
  }
  return route ? <Link to={"/properties?" + route}>← Return to saved draft</Link> : null;
}
