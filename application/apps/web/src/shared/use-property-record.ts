import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import type { paths } from "@epm/contracts/generated";
import { useWorkspace } from "../app/workspace-gate";
import { readResult } from "../workflows/reads";

export function usePropertyRecord(id: string, enabled = true) {
  const { scope } = useWorkspace();
  return useQuery<
    paths["/api/properties/{property_id}"]["get"]["responses"][200]["content"]["application/json"]
  >({
    queryKey: scope.key("portfolio-record", id),
    enabled: enabled && !!id,
    refetchInterval: (query) =>
      query.state.data?.spaces.some(
        (rental) =>
          rental.scheduledOccupancy || rental.availability.effectiveStatus === "available_on",
      )
        ? 60_000
        : false,
    queryFn: async ({ signal }) =>
      readResult(
        await api.GET("/api/properties/{property_id}", {
          signal,
          params: { path: { property_id: id } },
        }),
      ),
  });
}
