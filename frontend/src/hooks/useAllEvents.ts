import { useEffect, useState } from "react";
import type { components } from "../api/schema";
import { apiJson } from "../lib/api";

type RecentEventDto = components["schemas"]["RecentEventDto"];

const EVERY_ROW = 1_000_000;

/**
 * All ledger events of a scope. The Holdings page loads with the newest ones only, so this gets
 * the rest when `wanted`, which is when the person opens the list.
 */
export function useAllEvents({
  events,
  total,
  wanted,
  panId,
  bucket,
}: {
  /** The newest events. A refresh gives a new list. */
  events: RecentEventDto[];
  total: number;
  wanted: boolean;
  panId: string;
  bucket: string;
}): { events: RecentEventDto[]; error: string | null; retry: () => void } {
  const scope = `${panId}|${bucket}`;
  const [all, setAll] = useState<{ scope: string; from: unknown; rows: RecentEventDto[] } | null>(
    null
  );
  const [error, setError] = useState<string | null>(null);
  const [attempt, setAttempt] = useState(0);
  const more = total > events.length;
  const current = all !== null && all.scope === scope && all.from === events;

  useEffect(() => {
    if (!wanted || !more || current) return;
    const controller = new AbortController();
    setError(null);
    const qs = new URLSearchParams({ bucket, limit: String(EVERY_ROW) });
    if (panId) qs.set("pan_id", panId);
    apiJson<RecentEventDto[]>(`/api/events?${qs}`, { signal: controller.signal })
      .then((rows) => setAll({ scope, from: events, rows }))
      .catch((err) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : "The server did not answer.");
      });
    return () => controller.abort();
  }, [wanted, more, current, events, scope, panId, bucket, attempt]);

  // After an edit the earlier full list stays until the new one is here, so the table doesn't
  // jump back to the newest rows.
  const showAll = more && all !== null && all.scope === scope;
  return {
    events: showAll ? all.rows : events,
    error: more && !current ? error : null,
    retry: () => setAttempt((n) => n + 1),
  };
}
