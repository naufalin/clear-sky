import { useEffect, useState } from "react";
import { apiFetch } from "./auth";

interface Usage {
  used: number;
  limit: number;
  resets_at: string;
}

const count = new Intl.NumberFormat();
const resetTime = new Intl.DateTimeFormat(undefined, { hour: "numeric", minute: "2-digit", timeZoneName: "short" });

export function DailyRequestUsage({ refresh, waitingForRun }: { refresh: number; waitingForRun: boolean }) {
  const [usage, setUsage] = useState<Usage | null>();

  useEffect(() => {
    let request: AbortController | undefined;
    let timer: number;

    async function load() {
      request?.abort();
      const current = new AbortController();
      request = current;
      window.clearTimeout(timer);
      try {
        const response = await apiFetch("/api/usage", { signal: current.signal });
        if (!response.ok) throw new Error("Could not load usage.");
        const result = await response.json() as Usage;
        if (current.signal.aborted) return;
        setUsage(result);
        const delay = Date.parse(result.resets_at) - Date.now();
        // Allow time for the server to cross midnight UTC.
        if (delay > 0) timer = window.setTimeout(() => void load(), delay + 1000);
      } catch {
        if (!current.signal.aborted) setUsage(null);
      }
    }

    const reload = () => void load();
    reload();
    window.addEventListener("focus", reload);
    return () => {
      request?.abort();
      window.clearTimeout(timer);
      window.removeEventListener("focus", reload);
    };
  }, [refresh, waitingForRun]);

  return (
    <section className="daily-usage" aria-label="Daily request usage" data-exhausted={usage ? usage.used >= usage.limit : false}>
      <div className="daily-usage-heading">
        <span>Daily requests</span>
        <strong role="status">{usage ? `${count.format(usage.used)} / ${count.format(usage.limit)}`
          : usage === null ? "Unavailable" : "Loading…"}</strong>
      </div>
      {usage && <>
        {usage.limit > 0 && <progress aria-label="Daily requests used" max={usage.limit} value={Math.min(usage.used, usage.limit)} />}
        <small>{usage.limit === 0 ? "Remote requests paused" : <>
          Resets at <time dateTime={usage.resets_at}>{resetTime.format(new Date(usage.resets_at))}</time>
        </>}</small>
      </>}
    </section>
  );
}
