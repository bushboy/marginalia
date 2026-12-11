"use client";

import { PanelRight } from "lucide-react";
import { useEffect, useState, type ReactNode } from "react";
import { ensureSession, getAgentRuns, type AgentRun } from "@/lib/api";

function duration(ms: number | null) {
  if (ms === null) {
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

export function PracticeFrame({ children }: { children: ReactNode }) {
  const [override, setOverride] = useState<"open" | "closed" | null>(null);
  const [wide, setWide] = useState(true);
  const [runs, setRuns] = useState<AgentRun[]>([]);

  useEffect(() => {
    const query = window.matchMedia("(min-width: 960px)");
    const apply = () => setWide(query.matches);
    apply();
    query.addEventListener("change", apply);
    return () => query.removeEventListener("change", apply);
  }, []);

  useEffect(() => {
    let cancelled = false;
    async function load() {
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
    void load();
    const timer = window.setInterval(() => void load(), 5000);
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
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
                    <details>
                      <summary>
                        {run.steps[0]?.summary || run.kind}
                        {run.duration_ms !== null ? ` · ${duration(run.duration_ms)}` : ""}
                      </summary>
                      <ul>
                        {run.steps.map((step, index) => (
                          <li key={`${run.id}-${index}`}>
                            <span className="run-tool">{step.tool}</span>
                            <span>{duration(step.ms)}</span>
                            <p>{step.summary}</p>
                          </li>
                        ))}
                      </ul>
                    </details>
                    {run.dropped_items > 0 ? <p className="dropped-line">{droppedLine(run.dropped_items)}</p> : null}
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
