import { useQuery } from "@tanstack/react-query";
import { api } from "@epm/contracts";
import { useWorkspace } from "./workspace-gate";
import { managedHostedMode } from "./hosted-session-state";
import { readResult } from "../workflows/reads";

export function useFeedbackAvailability() {
  const { scope } = useWorkspace();
  return useQuery({
    queryKey: scope.key("operator-feedback-availability"),
    enabled: managedHostedMode(),
    staleTime: 60_000,
    retry: false,
    queryFn: async ({ signal }) => readResult(await api.GET("/api/operator/feedback", { signal })),
  });
}
