"use client";

import { useEffect, useState } from "react";

export function AgentStatus() {
  const [message, setMessage] = useState("Checking the agent");

  useEffect(() => {
    let cancelled = false;
    fetch("/api/health")
      .then(async (response) => {
        if (!response.ok) {
          throw new Error("unavailable");
        }
        return response.json() as Promise<{ ok?: boolean; model?: string }>;
      })
      .then((body) => {
        if (cancelled) {
          return;
        }
        const model = body.model?.trim();
        const configured =
          Boolean(model) && model !== "replace-me" && model !== "unset";
        setMessage(
          configured
            ? `Agent connected. Model ${model}.`
            : "Agent connected. Model not configured yet.",
        );
      })
      .catch(() => {
        if (!cancelled) {
          setMessage("Agent unavailable");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <p className="agent-status" aria-live="polite">
      {message}
    </p>
  );
}
