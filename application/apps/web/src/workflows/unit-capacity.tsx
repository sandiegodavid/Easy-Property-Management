import { api } from "@epm/contracts";
import { useQuery } from "@tanstack/react-query";
import { useWorkspace } from "../app/workspace-gate";
import { Link } from "react-router-dom";

export function useUnitCapacity(delta: number | undefined, attempt?: string) {
  const { scope } = useWorkspace();
  const query = useQuery({
    queryKey: scope.key("unit-capacity", delta, attempt),
    enabled: delta !== undefined,
    staleTime: 0,
    retry: false,
    refetchOnMount: "always",
    queryFn: async ({ signal }) => {
      const { data, error } = await api.GET("/api/portfolio/unit-capacity", {
        params: { query: { delta: delta! } },
        signal,
      });
      if (data) return data;
      const detail = error?.detail;
      if (detail && "outcome" in detail && detail.outcome === "rejected") return detail;
      throw new Error("Capacity unavailable");
    },
  });
  const decision = query.data;
  const failed = query.isPaused || !!query.error;
  const blocked = delta !== undefined && (query.isFetching || failed || !decision?.allowed);
  return {
    decision,
    blocked,
    checking: query.isFetching,
    failed,
    refresh: () => void query.refetch(),
  };
}

export function UnitCapacity({
  preview,
  manage,
  close,
  edit,
}: {
  preview: ReturnType<typeof useUnitCapacity>;
  manage?: () => void;
  close: () => void;
  edit?: () => void;
}) {
  const { decision: d, checking, failed, refresh } = preview;
  if (checking) return <p role="status">Checking unit capacity…</p>;
  if (!failed && (!d || (d.allowed && d.limit === null))) return null;
  const limited = d?.reason === "unit_limit_exceeded";
  const near =
    d && d.limit !== null && (d.resulting * 5 >= d.limit * 4 || d.limit - d.resulting <= 1);
  return (
    <section className="settings-card" aria-label="Unit capacity">
      <strong>Unit capacity</strong>
      <div role="status">
        {failed || !d ? (
          <p>Capacity couldn’t be checked. Keep editing or save your draft and retry.</p>
        ) : d.limit !== null && (limited || d.allowed) ? (
          <>
            <p>
              {d.current} active + {d.delta} added ={" "}
              <strong>
                {d.resulting} of {d.limit} units
              </strong>
            </p>
            <p className={near ? "unit-capacity-alert" : undefined}>
              {limited ? (
                <>
                  You need {d.required - (d.available ?? 0)} more{" "}
                  {d.required - (d.available ?? 0) === 1 ? "unit" : "units"}. {d.available}{" "}
                  available. Existing rentals stay available.
                </>
              ) : (
                <>{d.limit - d.resulting} remaining after saving.</>
              )}
            </p>
          </>
        ) : (
          <p>
            {d.reason === "subscription_restricted"
              ? "Your plan does not currently allow changes."
              : "Your plan couldn’t be verified."}{" "}
            Keep your draft and check Settings.
          </p>
        )}
      </div>
      {preview.blocked && (
        <div className="actions">
          {edit && (
            <button type="button" onClick={edit}>
              Edit draft
            </button>
          )}
          {manage ? (
            <button type="button" onClick={manage}>
              Save draft and manage units
            </button>
          ) : (
            <Link to="/properties?units=all">Manage units</Link>
          )}
          <button type="button" onClick={refresh}>
            Check again
          </button>
          <button type="button" onClick={close}>
            Close
          </button>
        </div>
      )}
    </section>
  );
}
