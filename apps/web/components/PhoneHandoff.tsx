"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import QRCode from "qrcode";
import { useFeatures, useFeaturesReady } from "@/components/FeatureFlags";
import { createHandoff, ensureSession, getHandoffStatus, getSchedule, type ScheduleRow } from "@/lib/api";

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
  return new Date(Date.UTC(year, month - 1, day + offset)).toISOString().slice(0, 10);
}

function tokenFrom(url: string) {
  try {
    return new URL(url).searchParams.get("t") || "";
  } catch {
    return "";
  }
}

export function PhoneHandoff({
  appointmentId,
  caption,
  onReceived,
}: {
  appointmentId?: string;
  caption?: string;
  onReceived?: (text: string) => void;
}) {
  const router = useRouter();
  const ready = useFeaturesReady();
  const { qr_handoff: enabled } = useFeatures();
  const [row, setRow] = useState<ScheduleRow | null>(null);
  const [url, setUrl] = useState("");
  const [code, setCode] = useState("");
  const [expiresAt, setExpiresAt] = useState("");
  const [notice, setNotice] = useState("");
  const [error, setError] = useState("");
  const onReceivedRef = useRef(onReceived);
  onReceivedRef.current = onReceived;
  const delivered = useRef(false);

  const targetId = appointmentId || row?.appointment_id || "";

  useEffect(() => {
    if (!ready || !enabled || appointmentId) {
      return;
    }
    let cancelled = false;
    ensureSession()
      .then(() => Promise.all([getSchedule(practiceDay(0)), getSchedule(practiceDay(1))]))
      .then(([today, tomorrow]) => {
        if (!cancelled) {
          setRow(today[0] || tomorrow[0] || null);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setRow(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [ready, enabled, appointmentId]);

  useEffect(() => {
    if (!ready || !enabled || !targetId) {
      return;
    }
    let cancelled = false;
    let timer = 0;

    function deliver(text: string) {
      if (delivered.current) {
        return;
      }
      delivered.current = true;
      setNotice("Received from phone");
      if (onReceivedRef.current) {
        onReceivedRef.current(text);
      } else {
        router.push(`/capture/${targetId}`);
      }
    }

    async function watch() {
      const status = await getHandoffStatus(targetId);
      if (cancelled) {
        return;
      }
      if (status.received && status.text) {
        deliver(status.text);
        return;
      }
      const created = await createHandoff(targetId);
      if (cancelled) {
        return;
      }
      setUrl(created.url);
      setExpiresAt(created.expires_at);
      setCode(await QRCode.toDataURL(created.url, { margin: 1, width: 196, color: { dark: "#1E2A2E", light: "#FFFFFF" } }));
      setNotice("Waiting for photo from phone…");
      timer = window.setInterval(async () => {
        try {
          const next = await getHandoffStatus(targetId);
          if (cancelled) {
            return;
          }
          if (next.received && next.text) {
            window.clearInterval(timer);
            deliver(next.text);
          }
        } catch {
          // The next poll tries again. The card stays on the waiting line.
        }
      }, 1000);
    }

    watch().catch((reason: unknown) => {
      if (!cancelled) {
        setError(reason instanceof Error ? reason.message : "The phone link could not be created.");
      }
    });
    return () => {
      cancelled = true;
      window.clearInterval(timer);
    };
  }, [ready, enabled, targetId]);

  useEffect(() => {
    if (!expiresAt || notice === "Received from phone" || notice === "This code has expired.") {
      return;
    }
    const delay = new Date(expiresAt).getTime() - Date.now();
    const timer = window.setTimeout(() => setNotice("This code has expired."), Math.max(delay, 0));
    return () => window.clearTimeout(timer);
  }, [expiresAt, notice]);

  async function refresh() {
    if (!targetId || !url) {
      return;
    }
    setError("");
    try {
      const created = await createHandoff(targetId, tokenFrom(url));
      setUrl(created.url);
      setExpiresAt(created.expires_at);
      setCode(await QRCode.toDataURL(created.url, { margin: 1, width: 196, color: { dark: "#1E2A2E", light: "#FFFFFF" } }));
      setNotice("Waiting for photo from phone…");
      delivered.current = false;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The phone link could not be created.");
    }
  }

  if (!ready || !enabled || (!appointmentId && !row)) {
    return null;
  }

  const expired = notice === "This code has expired.";
  const who = caption || (row ? `Photograph the note for ${row.alias}, session ${row.session_number}.` : "Photograph the handwritten note.");

  return (
    <section className="phone-card" aria-labelledby="phone-heading">
      <h2 id="phone-heading">Use your phone</h2>
      <p>{who} Open the camera, photograph the note, and send it. It appears on this computer.</p>
      {code ? (
        <a href={url}>
          <img src={code} alt="" width={196} height={196} />
        </a>
      ) : (
        <p className="empty-source">Preparing the code.</p>
      )}
      <p className="confirm-state" aria-live="polite">
        {expired ? "This code has expired." : notice}
      </p>
      {expired ? (
        <button type="button" className="button secondary" onClick={() => void refresh()}>
          Refresh code
        </button>
      ) : null}
      {error ? <p className="form-error">{error}</p> : null}
    </section>
  );
}
