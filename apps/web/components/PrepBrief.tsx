"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { notifyAgentStart, useAgentActivity } from "@/components/AgentActivity";
import { BriefListen } from "@/components/BriefListen";
import {
  createPrepBrief,
  getPrepBrief,
  type CitedItem,
  type PrepBriefRecord,
  type PrepSource,
} from "@/lib/api";

const STATUS_LABEL = {
  progressing: "Progressing",
  stalled: "Stalled",
  not_discussed: "Not discussed",
  unclear: "Unclear",
} as const;

function chipLabel(source: PrepSource) {
  const when = new Intl.DateTimeFormat("en-GB", {
    day: "numeric",
    month: "short",
    timeZone: "Africa/Johannesburg",
  }).format(new Date(`${source.session_date}T12:00:00+02:00`));
  return `Session ${source.session_number} · ${when}`;
}

function SourceChips({ ids, sources }: { ids: string[]; sources: PrepSource[] }) {
  const chips = ids
    .map((id) => sources.find((source) => source.id === id))
    .filter((source): source is PrepSource => Boolean(source));
  if (!chips.length) {
    return null;
  }
  return (
    <ul className="source-chips">
      {chips.map((source) => (
        <li key={source.id}>
          <Link className="source-chip" href={`/notes/${source.id}`}>
            {chipLabel(source)}
          </Link>
        </li>
      ))}
    </ul>
  );
}

function CitedList({ items, sources }: { items: CitedItem[]; sources: PrepSource[] }) {
  if (!items.length) {
    return <p className="empty-source">None in the signed notes.</p>;
  }
  return (
    <ul className="prep-list">
      {items.map((item) => (
        <li key={item.text}>
          <p>{item.text}</p>
          <SourceChips ids={item.source_note_ids} sources={sources} />
        </li>
      ))}
    </ul>
  );
}

export function PrepBrief({ appointmentId }: { appointmentId: string }) {
  const activity = useAgentActivity();
  const [record, setRecord] = useState<PrepBriefRecord | null>(null);
  const [busy, setBusy] = useState(true);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    async function load() {
      setBusy(true);
      setError("");
      try {
        const existing = await getPrepBrief(appointmentId);
        if (existing) {
          if (!cancelled) {
            setRecord(existing);
          }
          return;
        }
        if (!cancelled) {
          setCreating(true);
        }
        notifyAgentStart();
        const next = await createPrepBrief(appointmentId);
        if (!cancelled) {
          setRecord(next);
        }
      } catch (caught) {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : "The brief could not be prepared.");
        }
      } finally {
        if (!cancelled) {
          setBusy(false);
          setCreating(false);
        }
      }
    }
    void load();
    return () => {
      cancelled = true;
    };
  }, [appointmentId]);

  async function regenerate() {
    setBusy(true);
    setCreating(true);
    setError("");
    notifyAgentStart();
    try {
      setRecord(await createPrepBrief(appointmentId));
    } catch (caught) {
      setError(caught instanceof Error ? caught.message : "The brief could not be prepared.");
    } finally {
      setBusy(false);
      setCreating(false);
    }
  }

  const when = record
    ? new Intl.DateTimeFormat("en-GB", {
        day: "numeric",
        month: "short",
        hour: "2-digit",
        minute: "2-digit",
        hourCycle: "h23",
        timeZone: "Africa/Johannesburg",
      }).format(new Date(record.starts_at))
    : "";
  const goalText = new Map((record?.goals ?? []).map((goal) => [goal.id, goal.text]));
  const brief = record?.brief;

  return (
    <div className="prep-brief">
      <p className="confirm-state" aria-live="polite">
        {activity.live
          ? creating
            ? activity.running?.kind === "prep"
              ? activity.running.summary
              : "Reading the session…"
            : ""
          : busy
            ? "Preparing the brief from signed notes."
            : ""}
      </p>
      {error ? <p className="form-error">{error}</p> : null}
      {record && brief ? (
        <>
          <p className="note-status">
            {record.alias} · Session {record.session_number} · {when}
          </p>
          <BriefListen briefId={record.id} />
          <section>
            <h2>Summary</h2>
            <p>{brief.summary.text}</p>
            <SourceChips ids={brief.summary.source_note_ids} sources={record.sources} />
          </section>
          <div className="prep-grid">
          <section>
            <h2>Themes</h2>
            <CitedList items={brief.themes} sources={record.sources} />
          </section>
          <section>
            <h2>Goals</h2>
            {brief.goals_progress.length ? (
              <ul className="prep-list">
                {brief.goals_progress.map((goal) => (
                  <li key={goal.goal_id}>
                    <p className="goal-status">{STATUS_LABEL[goal.status]}</p>
                    <p className="goal-name">{goalText.get(goal.goal_id) || goal.goal_id}</p>
                    {goal.text ? <p>{goal.text}</p> : null}
                    <SourceChips ids={goal.source_note_ids} sources={record.sources} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty-source">None in the signed notes.</p>
            )}
          </section>
          <section>
            <h2>Homework to follow up</h2>
            {brief.homework_followup.length ? (
              <ul className="prep-list">
                {brief.homework_followup.map((item) => (
                  <li key={`${item.assigned_in_note_id}-${item.text}`}>
                    <p>{item.text}</p>
                    <SourceChips ids={[item.assigned_in_note_id]} sources={record.sources} />
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty-source">None in the signed notes.</p>
            )}
          </section>
          <section className="flag-list">
            <h2>Practitioner flags</h2>
            {brief.practitioner_flags.length ? (
              brief.practitioner_flags.map((flag) => (
                <div className="flag" key={`${flag.source_note_id}-${flag.quote}`}>
                  <p className="flag-quote">“{flag.quote}”</p>
                  <SourceChips ids={[flag.source_note_id]} sources={record.sources} />
                </div>
              ))
            ) : (
              <p className="empty-source">None in the signed notes.</p>
            )}
          </section>
          <section>
            <h2>Open threads</h2>
            <CitedList items={brief.open_threads} sources={record.sources} />
          </section>
          <section>
            <h2>Suggested focus</h2>
            <CitedList items={brief.suggested_focus} sources={record.sources} />
          </section>
          </div>
          <section>
            <h2>Data gaps</h2>
            {brief.data_gaps.length ? (
              <ul className="prep-list">
                {brief.data_gaps.map((gap) => (
                  <li key={gap}>
                    <p>{gap}</p>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="empty-source">None recorded.</p>
            )}
          </section>
          <button type="button" className="button secondary" onClick={() => void regenerate()} disabled={busy}>
            {busy ? "Preparing the brief" : "Regenerate"}
          </button>
        </>
      ) : null}
    </div>
  );
}
