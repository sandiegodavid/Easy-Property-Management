export const destinations = [
  { id: "home", label: "Home", route: "/home", icon: "home", capability: null, fixed: true },
  {
    id: "properties",
    label: "Properties",
    route: "/properties",
    icon: "building",
    capability: "operator.property-directory",
    fixed: false,
  },
  {
    id: "owners",
    label: "Owners",
    route: "/owners",
    icon: "people",
    capability: "operator.owner-directory",
    fixed: false,
  },
  {
    id: "renters",
    label: "Tenants",
    route: "/tenants",
    icon: "people",
    capability: "operator.context-overviews",
    fixed: false,
  },
  {
    id: "leasing",
    label: "Leasing",
    route: "/leasing",
    icon: "key",
    capability: "operator.context-overviews",
    fixed: false,
  },
  {
    id: "money",
    label: "Money",
    route: "/money",
    icon: "wallet",
    capability: "operator.context-overviews",
    fixed: false,
  },
  {
    id: "maintenance",
    label: "Maintenance",
    route: "/maintenance",
    icon: "tools",
    capability: "operator.context-overviews",
    fixed: false,
  },
  {
    id: "providers",
    label: "Providers",
    route: "/providers",
    icon: "people",
    capability: "operator.context-overviews",
    fixed: false,
  },
  {
    id: "settings",
    label: "Settings",
    route: "/settings",
    icon: "settings",
    capability: null,
    fixed: true,
  },
] as const;

export const defaultOrder = destinations.map((destination) => destination.id);
export const MOBILE_DEFAULT_PINNED_IDS = ["properties", "money", "maintenance"] as const;

export function destination(id: string) {
  return destinations.find((item) => item.id === id);
}

export function orderedNavigationDestinations(
  destinationOrder: readonly string[],
  capabilities: readonly string[],
) {
  return destinationOrder.flatMap((id) => {
    const item = destination(id);
    return item &&
      item.id !== "settings" &&
      (!item.capability || capabilities.includes(item.capability))
      ? [item]
      : [];
  });
}

export function selectMobileNavigationDestinations(
  ordered: readonly (typeof destinations)[number][],
  hiddenIds: readonly string[],
  destinationOrder: readonly string[],
) {
  const home = ordered.find((item) => item.id === "home") ?? destination("home")!;
  const visible = ordered.filter(
    (item) => item.id !== "home" && item.id !== "settings" && !hiddenIds.includes(item.id),
  );
  const hidden = ordered.filter(
    (item) => item.id !== "home" && item.id !== "settings" && hiddenIds.includes(item.id),
  );

  const isDefaultOrder =
    destinationOrder.length === defaultOrder.length &&
    destinationOrder.every((id, index) => id === defaultOrder[index]);

  const pinnedSecondary: (typeof destinations)[number][] = [];
  if (isDefaultOrder) {
    for (const preferredId of MOBILE_DEFAULT_PINNED_IDS) {
      const match = visible.find((item) => item.id === preferredId);
      if (match && pinnedSecondary.length < 3) pinnedSecondary.push(match);
    }
    for (const item of visible) {
      if (pinnedSecondary.length >= 3) break;
      if (!pinnedSecondary.some((entry) => entry.id === item.id)) pinnedSecondary.push(item);
    }
  } else {
    pinnedSecondary.push(...visible.slice(0, 3));
  }

  const pinnedIds = new Set([home.id, ...pinnedSecondary.map((item) => item.id)]);
  const overflowVisible = visible.filter((item) => !pinnedIds.has(item.id));
  return {
    pinned: [home, ...pinnedSecondary],
    overflowVisible,
    hidden,
  };
}

export const propertySections = [
  "overview",
  "units",
  "leases",
  "money",
  "maintenance",
  "conversations",
] as const;
export const ownerSections = [
  "overview",
  "properties",
  "leases",
  "money",
  "maintenance",
  "conversations",
  "details",
] as const;
export const contextSectionLabels = {
  overview: "Overview",
  details: "Details",
  units: "Occupancy & availability",
  properties: "Properties",
  leases: "Leases",
  money: "Money",
  maintenance: "Maintenance",
  conversations: "Conversations",
} satisfies Record<(typeof propertySections)[number] | (typeof ownerSections)[number], string>;
type ContextTarget =
  | { kind: "property"; id: string; section?: (typeof propertySections)[number] }
  | { kind: "owner"; id: string; section?: (typeof ownerSections)[number] };

export function contextPath(target: ContextTarget) {
  if (!/^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/.test(target.id))
    return "/home";
  return `/${target.kind === "property" ? "properties" : "owners"}/${target.id}/${target.section ?? "overview"}`;
}
