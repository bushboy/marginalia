"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getTimeline, type TimelineEntry } from "@/lib/api";

function dayLabel(value: string) {
  return new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    year: "numeric",
    timeZone: "Africa/Johannesburg",
  }).format(new Date(value.includes("T") ? value : `${value}T12:00:00+02:00`));
}

function clock(value: string) {
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "Africa/Johannesburg",
  }).format(new Date(value));
}

function statusWord(status: string) {
  if (status === "signed") {
    return "Signed";
  }
  if (status === "draft") {
    return "Draft";
  }
  if (status === "completed") {
    return "Completed";
  }
  if (status === "scheduled") {
    return "Scheduled";
  }
  return status;
}

function Entry({ entry, canPrepare }: { entry: TimelineEntry; canPrepare: boolean }) {
  if (entry.kind === "note") {
    return (
      <li className="timeline-note">
        <p className="note-status">{statusWord(entry.status)}</p>
        <h2>
          <Link href={`/notes/${entry.id}`}>
            Session {entry.session_number} · {dayLabel(entry.session_date)}
          </Link>
        </h2>
        {entry.excerpt ? <p>{entry.excerpt}</p> : null}
        {entry.amendments.length ? (
          <ul className="timeline-amendments">
            {entry.amendments.map((item) => (
              <li key={item.id}>
                <p className="note-status">Amendment</p>
                <p>{item.body}</p>
                <p className="confirm-state">{item.reason}</p>
              </li>
            ))}
          </ul>
        ) : null}
      </li>
    );
  }
  return (
    <li className="timeline-appointment">
      <p className="note-status">{statusWord(entry.status)}</p>
      <h2>
        Session {entry.session_number} · {dayLabel(entry.starts_at)} {clock(entry.starts_at)}
      </h2>
      {canPrepare ? <Link href={`/prep/${entry.id}`}>Prepare</Link> : null}
    </li>
  );
}

export function ClientTimeline({ clientId }: { clientId: string }) {
  const [alias, setAlias] = useState("");
  const [problem, setProblem] = useState("");
  const [entries, setEntries] = useState<TimelineEntry[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    getTimeline(clientId)
      .then((timeline) => {
        if (!cancelled) {
          setAlias(timeline.client.alias);
          setProblem(timeline.client.presenting_problem);
          setEntries(timeline.entries);
        }
      })
      .catch((caught) => {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : "That client is not in this practice.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [clientId]);

  return (
    <div className="timeline">
      {error ? <p className="form-error">{error}</p> : null}
      {entries ? (
        <>
          <p className="note-status">{alias}</p>
          <p className="lede">{problem}</p>
          <ol>
            {entries.map((entry) => (
              <Entry
                key={`${entry.kind}-${entry.id}`}
                entry={entry}
                canPrepare={entries.some((item) => item.kind === "note" && item.status === "signed")}
              />
            ))}
          </ol>
        </>
      ) : error ? null : (
        <p className="confirm-state" aria-live="polite">
          Loading the timeline.
        </p>
      )}
    </div>
  );
}
