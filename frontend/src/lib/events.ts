/**
 * Live progress via SSE (`GET /analyses/{aid}/events`, Abschnitt 16.1). Minimal version for the run page;
 * FE-01 builds the full stepper on top of it.
 */
import { useEffect, useState } from "react";

import { API_BASE } from "./api";

export interface ProgressEvent {
  event: string;
  data: Record<string, unknown>;
}

const EVENTS = [
  "job_started",
  "phase_started",
  "snapshot_started",
  "step_started",
  "step_finished",
  "stage_finished",
  "partial_ready",
  "llm_usage",
  "done",
  "failed",
] as const;

export function useAnalysisEvents(analysisId: string | undefined, enabled = true) {
  const [events, setEvents] = useState<ProgressEvent[]>([]);
  const [finished, setFinished] = useState<"done" | "failed" | null>(null);

  useEffect(() => {
    if (!analysisId || !enabled || typeof EventSource === "undefined") return undefined;
    setEvents([]);
    setFinished(null);
    const source = new EventSource(`${API_BASE}/analyses/${encodeURIComponent(analysisId)}/events`);
    const listener = (name: string) => (message: MessageEvent<string>) => {
      let data: Record<string, unknown> = {};
      try {
        data = JSON.parse(message.data) as Record<string, unknown>;
      } catch {
        /* keep empty */
      }
      setEvents((previous) => [...previous.slice(-999), { event: name, data }]);
      if (name === "done" || name === "failed") {
        setFinished(name);
        source.close();
      }
    };
    const handlers = EVENTS.map((name) => [name, listener(name)] as const);
    for (const [name, handler] of handlers) source.addEventListener(name, handler as EventListener);
    return () => {
      for (const [name, handler] of handlers) source.removeEventListener(name, handler as EventListener);
      source.close();
    };
  }, [analysisId, enabled]);

  return { events, finished };
}
