"use client";

import { LoaderCircle, PanelRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { useAgentActivity } from "@/components/AgentActivity";
import { ConnectLink } from "@/components/ConnectDesk";
import { TrustLink } from "@/components/TrustBoard";
import type { AgentRun } from "@/lib/api";

function duration(ms: number | null | undefined) {
  if (ms === null || ms === undefined) {
    return "";
  }
  if (ms < 1000) {
    return `${ms} ms`;
  }
  return `${(ms / 1000).toFixed(1)} s`;
}

function droppedLine(count: number) {
  const noun = count === 1 ? "item" : "items";
  return `${count} uncited ${noun} removed`;
}

function headline(run: AgentRun) {
  if (run.status === "running") {
    return run.steps.find((step) => step.status === "running")?.summary || run.steps[0]?.summary || run.kind;
  }
  return run.steps[0]?.summary || run.kind;
}

function runHasStepDrops(run: AgentRun) {
  return run.steps.some((step) => (step.dropped ?? 0) > 0);
}

export function PracticeFrame({ children }: { children: ReactNode }) {
  const [override, setOverride] = useState<"open" | "closed" | null>(null);
  const [wide, setWide] = useState(true);
  const { runs, live } = useAgentActivity();

  useEffect(() => {
    const query = window.matchMedia("(min-width: 960px)");
    const apply = () => setWide(query.matches);
    apply();
    query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, []);

  const open = override === "open" || (override !== "closed" && wide);

  function toggle() {
    setOverride(open ? "closed" : "open");
  }

  return (
    <div className={override === "closed" ? "practice-frame is-closed" : override === "open" ? "practice-frame is-open" : "practice-frame"}>
      <header className="site-header">
        <a className="lockup" href="/" aria-label="Marginalia">
          <img src="/brand/marginalia-lockup.svg" alt="Marginalia" height={36} />
        </a>
        <div className="header-actions">
          <ConnectLink />
          <TrustLink />
          <button
            type="button"
            className="activity-toggle"
            aria-expanded={open}
            aria-controls="activity-drawer"
            onClick={toggle}
          >
          <PanelRight size={20} strokeWidth={1.5} aria-hidden="true" />
          Activity
        </button>
        </div>
      </header>
      <div className="practice-body">
        <div className="practice-main">{children}</div>
        <aside id="activity-drawer" className="activity-drawer" aria-label="Activity">
          <h2>Activity</h2>
          <div aria-live="polite">
            {runs.length ? (
              <ul className="run-list">
                {runs.map((run) => (
                  <li key={run.id}>
                    <details
                      key={`${run.id}-${run.status === "running" ? "live" : "done"}`}
                      {...(run.status === "running" ? { open: true } : {})}
                    >
                      <summary>
                        {headline(run)}
                        {run.status !== "running" && run.duration_ms !== null ? ` · ${duration(run.duration_ms)}` : ""}
                      </summary>
                      <ul>
                        {run.steps.map((step, index) => (
                          <li key={`${run.id}-${index}`}>
                            <span className="run-tool">
                              {live && step.status === "running" ? (
                                <LoaderCircle className="spin" size={16} strokeWidth={1.5} aria-hidden="true" />
                              ) : null}
                              {step.tool}
                            </span>
                            <span>{step.status === "running" ? "" : duration(step.ms)}</span>
                            <p>{step.summary}</p>
                            {step.dropped ? <p className="dropped-line">{droppedLine(step.dropped)}</p> : null}
                          </li>
                        ))}
                      </ul>
                    </details>
                    {run.dropped_items > 0 && !runHasStepDrops(run) ? (
                      <p className="dropped-line">{droppedLine(run.dropped_items)}</p>
                    ) : null}
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty-source">No agent activity yet.</p>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}
