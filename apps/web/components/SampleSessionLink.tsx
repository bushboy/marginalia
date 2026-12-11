"use client";

import Link from "next/link";
import { useEffect, useState } from "react";
import { getSchedule, openSession } from "@/lib/api";

function practiceToday() {
  return new Intl.DateTimeFormat("en-CA", { timeZone: "Africa/Johannesburg" }).format(new Date());
}

export function SampleSessionLink() {
  const [href, setHref] = useState("");

  useEffect(() => {
    let cancelled = false;
    openSession()
      .then(() => getSchedule(practiceToday()))
      .then((rows) => {
        const today = rows.find((row) => row.alias === "Client T." && row.session_number === 7) ?? rows[0];
        if (!cancelled && today) {
          setHref(`/capture/${today.appointment_id}?sample=1`);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setHref("/capture?sample=1");
        }
      });
    return () => {
      cancelled = true;
    };
  }, []);

  if (!href) {
    return (
      <span className="button primary" aria-disabled="true">
        Try the sample session
      </span>
    );
  }
  return (
    <Link className="button primary" href={href}>
      Try the sample session
    </Link>
  );
}
