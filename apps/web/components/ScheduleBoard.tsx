"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { ensureSession, getSchedule, type ScheduleRow } from "@/lib/api";

function practiceDay(offset: number) {
  const now = new Date();
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: "Africa/Johannesburg",
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).formatToParts(now);
  const year = Number(parts.find((part) => part.type === "year")?.value);
  const month = Number(parts.find((part) => part.type === "month")?.value);
  const day = Number(parts.find((part) => part.type === "day")?.value);
  const stamp = Date.UTC(year, month - 1, day + offset);
  return new Date(stamp).toISOString().slice(0, 10);
}

function clock(value: string) {
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "Africa/Johannesburg",
  }).format(new Date(value));
}

function DayList({ title, rows, offerSample = false }: { title: string; rows: ScheduleRow[]; offerSample?: boolean }) {
  return (
    <section className="day-list" aria-labelledby={`${title}-heading`}>
      <h3 id={`${title}-heading`}>{title}</h3>
      {rows.length ? (
        <ul>
          {rows.map((row) => {
            const sample = offerSample && row.alias === "Client T." && row.session_number === 7;
            return (
              <li key={row.appointment_id}>
                <time dateTime={row.starts_at}>{clock(row.starts_at)}</time>
                <Link href={`/clients/${row.client_id}`}>{row.alias}</Link>
                <span>Session {row.session_number}</span>
                {row.has_signed_history ? <Link href={`/prep/${row.appointment_id}`}>Prepare</Link> : <span />}
                {sample ? (
                  <Link className="button primary row-sample" href={`/capture/${row.appointment_id}?sample=1`}>
                    Capture note
                  </Link>
                ) : null}
              </li>
            );
          })}
        </ul>
      ) : (
        <p className="empty-source">Nothing scheduled.</p>
      )}
    </section>
  );
}

export function ScheduleBoard() {
  const [today, setToday] = useState<ScheduleRow[] | null>(null);
  const [tomorrow, setTomorrow] = useState<ScheduleRow[] | null>(null);
  const [error, setError] = useState("");

  useEffect(() => {
    let cancelled = false;
    ensureSession()
      .then(() => Promise.all([getSchedule(practiceDay(0)), getSchedule(practiceDay(1))]))
      .then(([todayRows, tomorrowRows]) => {
        if (!cancelled) {
          setToday(todayRows);
          setTomorrow(tomorrowRows);
        }
      })
      .catch((caught) => {
        if (!cancelled) {
          setError(caught instanceof Error ? caught.message : "The schedule could not be loaded.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <section className="schedule-board" id="schedule" aria-labelledby="schedule-heading">
      <h2 id="schedule-heading">The practice</h2>
      {error ? <p className="form-error">{error}</p> : null}
      {today && tomorrow ? (
        <div className="schedule-days">
          <DayList title="Today" rows={today} offerSample />
          <DayList title="Tomorrow" rows={tomorrow} />
        </div>
      ) : error ? null : (
        <p className="confirm-state" aria-live="polite">
          Loading the schedule.
        </p>
      )}
    </section>
  );
}
