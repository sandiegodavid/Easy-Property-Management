import { useEffect } from "react";
import { useInfiniteQuery, type InfiniteData } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { components } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";

type Collection = components["schemas"]["AvailableCollection"];

class HomeCardCaptureChanged extends Error {}

// Continue the displayed capture, never substitute a fresh first page. Requests
// stay bounded to 100 rows; the server reports an expired inline capture without splicing pages.
export function useHomeCardItems(
  collection: Collection | components["schemas"]["UnavailableCollection"] | undefined,
  visible: boolean,
  captureCurrent: boolean,
) {
  const { scope } = useWorkspace();
  const section = collection?.status === "available" ? collection : undefined;
  const canLoad = visible && captureCurrent;
  const query = useInfiniteQuery<
    Collection,
    Error,
    InfiniteData<Collection, string>,
    readonly unknown[],
    string
  >({
    queryKey: scope.key(
      "home-card-items",
      section?.collection,
      section?.capture.asOf,
      section?.capture.sourceRevision,
      section?.nextCursor,
    ),
    enabled: (current) => canLoad && !!section?.nextCursor && current.state.status !== "error",
    initialPageParam: section?.nextCursor ?? "",
    retry: false,
    refetchOnWindowFocus: false,
    staleTime: Infinity,
    queryFn: async ({ pageParam, signal }) => {
      if (!section) throw new Error("Collection unavailable.");
      const response = await api.GET("/api/operator/home/items", {
        priority: "low",
        signal: AbortSignal.any([signal, AbortSignal.timeout(10_000)]),
        params: {
          query: {
            collection: section.collection,
            reportStale: true,
            propertyId: section.viewAllTarget.scope.propertyId ?? undefined,
            horizonDays: section.viewAllTarget.horizonDays,
            limit: 100,
            cursor: pageParam,
          },
        },
      });
      const data = response.data;
      if (
        data?.workspaceId === scope.workspaceId &&
        data.runtimeEpoch === scope.runtimeEpoch &&
        data.scope.kind === section.viewAllTarget.scope.kind &&
        data.scope.propertyId === section.viewAllTarget.scope.propertyId &&
        data.result.collection === section.collection &&
        data.result.status === "unavailable" &&
        data.result.reasonCode === "continuation_stale"
      ) {
        throw new HomeCardCaptureChanged("This Home list changed.");
      }
      if (
        !data ||
        data.workspaceId !== scope.workspaceId ||
        data.runtimeEpoch !== scope.runtimeEpoch ||
        data.scope.kind !== section.viewAllTarget.scope.kind ||
        data.scope.propertyId !== section.viewAllTarget.scope.propertyId ||
        data.result.status !== "available" ||
        data.result.collection !== section.collection ||
        data.result.capture.asOf !== section.capture.asOf ||
        data.result.capture.sourceRevision !== section.capture.sourceRevision ||
        data.result.matchingTotal !== section.matchingTotal ||
        data.result.nextCursor === pageParam
      )
        throw new Error("Collection changed or is unavailable.");
      return data.result;
    },
    getNextPageParam: (page) => page.nextCursor ?? undefined,
  });
  const { hasNextPage, isFetching, isError, fetchNextPage } = query;
  useEffect(() => {
    if (canLoad && hasNextPage && !isFetching && !isError) void fetchNextPage();
  }, [canLoad, hasNextPage, isFetching, isError, fetchNextPage]);
  const seen = new Set(section?.items.map((item) => item.key));
  const items = (query.data?.pages.flatMap((page) => page.items) ?? []).filter((item) => {
    if (seen.has(item.key)) return false;
    seen.add(item.key);
    return true;
  });
  return {
    items: visible ? items : [],
    loading: canLoad && query.isFetching,
    failed: canLoad && query.isError,
    captureChanged: query.error instanceof HomeCardCaptureChanged,
  };
}
