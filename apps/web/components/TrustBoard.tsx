"use client";

import { Check, CircleAlert } from "lucide-react";
import { useFeatures, useFeaturesReady } from "@/components/FeatureFlags";

type TrustCase = {
  id: string;
  title: string;
  prompt_test: number | null;
  passed: boolean;
  reason: string;
  input: unknown;
  model_output: unknown;
  validator: unknown;
};

type TrustCheck = {
  id: string;
  title: string;
  description: string;
  passed: number;
  total: number;
  cases: TrustCase[];
};

export type TrustReport = {
  run_at: string;
  model: string;
  totals: { passed: number; total: number };
  checks: TrustCheck[];
};

function runDate(iso: string) {
  const date = new Date(iso);
  const parts = new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Johannesburg",
    day: "numeric",
    month: "short",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(date);
  const value = (type: string) => parts.find((part) => part.type === type)?.value ?? "";
  return `${value("day")} ${value("month")} ${value("year")}, ${value("hour")}:${value("minute")}`;
}

function shown(value: unknown) {
  if (typeof value === "string") {
    return value;
  }
  return JSON.stringify(value, null, 2);
}

export function TrustBoard({ report }: { report: TrustReport }) {
  const ready = useFeaturesReady();
  const { trust_report: enabled } = useFeatures();

  if (!ready) {
    return <p className="lede">Loading the report.</p>;
  }
  if (!enabled) {
    return <p className="lede">This report is switched off.</p>;
  }

  const { passed, total } = report.totals;
  const rate = total ? Math.round((passed / total) * 100) : 0;
  const when = runDate(report.run_at);

  return (
    <>
      <h1>How we test the agent</h1>
      <p className="trust-banner">
        Results from the run on {when}, model {report.model}. Tests use fictional data.
      </p>
      <dl className="trust-meta">
        <div>
          <dt>Model</dt>
          <dd>{report.model}</dd>
        </div>
        <div>
          <dt>Run</dt>
          <dd>{when}</dd>
        </div>
        <div>
          <dt>Cases</dt>
          <dd>{total}</dd>
        </div>
        <div>
          <dt>Pass rate</dt>
          <dd>{rate}%</dd>
        </div>
      </dl>
      <div className="scorecard">
        {report.checks.map((check) => {
          const failed = check.passed < check.total;
          return (
            <details key={check.id} className={failed ? "score-row is-fail" : "score-row"} open={failed}>
              <summary>
                <span className="score-title">{check.title}</span>
                <span className="score-count">
                  {check.passed} of {check.total}
                </span>
              </summary>
              <p>{check.description}</p>
              {check.cases.map((item) => (
                <details key={item.id} className={item.passed ? "case-block" : "case-block is-fail"}>
                  <summary>
                    <span className={item.passed ? "verdict" : "verdict is-fail"}>
                      {item.passed ? (
                        <Check size={20} strokeWidth={1.5} aria-hidden="true" />
                      ) : (
                        <CircleAlert size={20} strokeWidth={1.5} aria-hidden="true" />
                      )}
                      {item.reason}
                    </span>
                    <span className="case-title">
                      {item.title}
                      {item.prompt_test ? <span className="case-test">Prompt test {item.prompt_test}</span> : null}
                    </span>
                  </summary>
                  <div className="case-detail">
                    <h3>Input</h3>
                    <pre>{shown(item.input)}</pre>
                    <h3>Model output</h3>
                    {item.model_output === null ? (
                      <p>No model call. This case checks the server.</p>
                    ) : (
                      <pre>{shown(item.model_output)}</pre>
                    )}
                    <h3>Validator</h3>
                    <pre>{shown(item.validator)}</pre>
                  </div>
                </details>
              ))}
            </details>
          );
        })}
      </div>
    </>
  );
}

export function TrustLink({ className }: { className?: string }) {
  const ready = useFeaturesReady();
  const { trust_report: enabled } = useFeatures();
  if (!ready || !enabled) {
    return null;
  }
  return (
    <a className={className ?? "trust-link"} href="/trust">
      How we test the agent
    </a>
  );
}
