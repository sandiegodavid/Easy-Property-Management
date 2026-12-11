import { useEffect, useState } from "react";
export function useAppointmentClock(starts: number[]) {
  const [now, setNow] = useState(() => Date.now());
  const next = Math.min(...starts.filter((ms) => ms > now));
  useEffect(() => {
    const refresh = () => setNow(Date.now());
    const timer = Number.isFinite(next)
      ? window.setTimeout(refresh, Math.min(2147483647, Math.max(0, next - Date.now())))
      : undefined;
    window.addEventListener("focus", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      clearTimeout(timer);
      window.removeEventListener("focus", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [next, now]);
  return now;
}
