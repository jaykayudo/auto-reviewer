"use client";

import { useEffect, useState } from "react";

import { api } from "@/lib/api";
import { RUN_EVENT_TYPES, TERMINAL_EVENTS, type RunEvent, type RunEventType } from "@/lib/types";

export type StreamState = "idle" | "connecting" | "open" | "done" | "error";

/**
 * Subscribe to a run's Server-Sent Events.
 *
 * Events are *named* (`event: step.started`), so `onmessage` never fires; we add a
 * listener per type. The server replays the whole log on connect, and the browser
 * resumes with `Last-Event-ID` after a dropped connection. Once a terminal event
 * arrives we close, because EventSource would otherwise reconnect when the
 * server ends the stream.
 */
export function useRunEvents(runId: string | null) {
  const [state, setState] = useState<{ runId: string | null; events: RunEvent[]; status: StreamState }>({
    runId: null,
    events: [],
    status: "idle",
  });

  useEffect(() => {
    if (!runId) return;
    const source = new EventSource(api.runs.eventsUrl(runId));
    const seen = new Set<number>();
    let finished = false;

    const handler = (type: RunEventType) => (msg: MessageEvent<string>) => {
      const id = Number(msg.lastEventId);
      if (seen.has(id)) return; // a reconnect may replay what we already have
      seen.add(id);
      const parsed = JSON.parse(msg.data) as Omit<RunEvent, "id">;
      const event: RunEvent = { ...parsed, id, type };
      if (TERMINAL_EVENTS.includes(type)) {
        finished = true;
        source.close();
      }
      setState((s) => ({
        runId,
        events: [...(s.runId === runId ? s.events : []), event],
        status: finished ? "done" : "open",
      }));
    };

    const listeners = RUN_EVENT_TYPES.map((t) => [t, handler(t)] as const);
    listeners.forEach(([t, fn]) => source.addEventListener(t, fn as EventListener));
    source.onopen = () =>
      setState((s) => (s.runId === runId ? s : { runId, events: [], status: "open" }));
    source.onerror = () => {
      // EventSource retries on its own while the run is live; only flag a real failure.
      if (finished || source.readyState !== EventSource.CLOSED) return;
      setState((s) => ({ runId, events: s.runId === runId ? s.events : [], status: "error" }));
    };

    return () => {
      listeners.forEach(([t, fn]) => source.removeEventListener(t, fn as EventListener));
      source.close();
    };
  }, [runId]);

  // A new run id starts from an empty log until its first event arrives.
  const current =
    state.runId === runId
      ? state
      : { runId, events: [] as RunEvent[], status: (runId ? "connecting" : "idle") as StreamState };
  const last = current.events.at(-1);
  return {
    events: current.events,
    status: current.status,
    outcome: last && TERMINAL_EVENTS.includes(last.type) ? last : null,
  };
}
