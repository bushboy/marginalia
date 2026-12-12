"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import { ensureSession, getAgentRuns, type AgentRun, type AgentStep } from "@/lib/api";
import { useFeatures } from "@/components/FeatureFlags";

type LivePayload = {
  run_id: string;
  kind: string;
  step: AgentStep | null;
  index?: number;
  status?: string;
  steps?: AgentStep[];
  dropped_items?: number;
  duration_ms?: number | null;
  created_at?: string;
};

type RunningStep = { kind: string; summary: string };

type ActivityValue = {
  runs: AgentRun[];
  live: boolean;
  running: RunningStep | null;
};

const ActivityContext = createContext<ActivityValue>({ runs: [], live: false, running: null });

function mergeRuns(current: AgentRun[], incoming: AgentRun[]) {
  const byId = new Map(current.map((run) => [run.id, run]));
  for (const run of incoming) {
    byId.set(run.id, run);
  }
  return [...byId.values()].sort((a, b) => (a.created_at < b.created_at ? 1 : -1));
}

function applyPayload(runs: AgentRun[], event: string, payload: LivePayload) {
  if (!payload.run_id) {
    return runs;
  }
  if (event === "run_started") {
    if (runs.some((run) => run.id === payload.run_id)) {
      return runs;
    }
    const created: AgentRun = {
      id: payload.run_id,
      kind: payload.kind,
      status: "running",
      steps: [],
      dropped_items: 0,
      duration_ms: null,
      created_at: payload.created_at || new Date().toISOString(),
    };
    return [created, ...runs];
  }
  return runs.map((run) => {
    if (run.id !== payload.run_id) {
      return run;
    }
    if (event === "run_finished") {
      return {
        ...run,
        status: payload.status || run.status,
        steps: payload.steps || run.steps,
        dropped_items: payload.dropped_items ?? run.dropped_items,
        duration_ms: payload.duration_ms ?? run.duration_ms,
      };
    }
    if ((event === "step_started" || event === "step_finished") && payload.step) {
      const steps = [...run.steps];
      const index =
        payload.index ??
        steps.findIndex((step) => step.started_at === payload.step?.started_at && step.tool === payload.step?.tool);
      if (index >= 0 && index < steps.length) {
        steps[index] = payload.step;
      } else {
        steps.push(payload.step);
      }
      return { ...run, status: "running", steps };
    }
    return run;
  });
}

export function notifyAgentStart() {
  if (typeof window !== "undefined") {
    window.dispatchEvent(new Event("marginalia-agent-start"));
  }
}

export function AgentActivity({ children }: { children: ReactNode }) {
  const live = useFeatures().live_activity;
  const [runs, setRuns] = useState<AgentRun[]>([]);

  useEffect(() => {
    let cancelled = false;
    let source: EventSource | null = null;
    let pollTimer = 0;
    let errors = 0;
    let ready = false;
    let mode: "stream" | "poll" | "slow" = live ? "stream" : "slow";
    let watchStart = "";

    async function loadAll() {
      try {
        await ensureSession();
        const next = await getAgentRuns();
        if (!cancelled) {
          setRuns(next);
        }
      } catch {
        if (!cancelled) {
          setRuns([]);
        }
      }
    }

    function stopPoll() {
      if (pollTimer) {
        window.clearInterval(pollTimer);
        pollTimer = 0;
      }
    }

    async function pollOnce() {
      try {
        const incoming = await getAgentRuns({ active: true, since: watchStart || undefined });
        if (cancelled) {
          return;
        }
        setRuns((current) => mergeRuns(current, incoming));
        if (!incoming.some((run) => run.status === "running")) {
          stopPoll();
          const next = await getAgentRuns();
          if (!cancelled) {
            setRuns(next);
          }
        }
      } catch {
        // A failed poll stays quiet. The next tick tries again while a run is active.
      }
    }

    function startPoll() {
      mode = "poll";
      ready = false;
      if (source) {
        source.close();
        source = null;
      }
      if (!watchStart) {
        watchStart = new Date(Date.now() - 1000).toISOString();
      }
      if (pollTimer) {
        return;
      }
      void pollOnce();
      pollTimer = window.setInterval(() => void pollOnce(), 750);
    }

    function onStart() {
      watchStart = new Date(Date.now() - 1000).toISOString();
      if (mode !== "stream" || !ready) {
        startPoll();
      }
    }

    void loadAll();
    if (!live) {
      const timer = window.setInterval(() => void loadAll(), 5000);
      return () => {
        cancelled = true;
        window.clearInterval(timer);
      };
    }

    const readyTimer = window.setTimeout(() => {
      if (!ready && mode === "stream") {
        startPoll();
      }
    }, 1000);

    source = new EventSource("/api/agent-runs/stream");
    source.addEventListener("ready", () => {
      ready = true;
      window.clearTimeout(readyTimer);
      void loadAll();
    });
    for (const name of ["run_started", "step_started", "step_finished", "run_finished"] as const) {
      source.addEventListener(name, (event) => {
        const payload = JSON.parse((event as MessageEvent).data) as LivePayload;
        setRuns((current) => applyPayload(current, name, payload));
      });
    }
    source.onerror = () => {
      errors += 1;
      if (errors >= 2) {
        window.clearTimeout(readyTimer);
        startPoll();
      }
    };
    window.addEventListener("marginalia-agent-start", onStart);

    return () => {
      cancelled = true;
      window.clearTimeout(readyTimer);
      stopPoll();
      source?.close();
      window.removeEventListener("marginalia-agent-start", onStart);
    };
  }, [live]);

  const active = runs.find((run) => run.status === "running");
  const current = active?.steps.find((step) => step.status === "running");
  const value: ActivityValue = {
    runs,
    live,
    running: current && active ? { kind: active.kind, summary: current.summary } : null,
  };

  return <ActivityContext.Provider value={value}>{children}</ActivityContext.Provider>;
}

export function useAgentActivity() {
  return useContext(ActivityContext);
}
