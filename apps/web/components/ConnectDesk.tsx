"use client";

import { useEffect, useState } from "react";
import { useFeatures, useFeaturesReady } from "@/components/FeatureFlags";
import { ensureSession, issueMcpToken, listMcpTokens, revokeMcpToken, type McpToken } from "@/lib/api";

const CANNOT =
  "It cannot write notes, diagnose, assess risk, or see drafts, photos, or audio.";
const CAP = "This practice already has three assistant tokens. Revoke one to create another.";

function issuedAt(iso: string) {
  const date = new Date(iso);
  return new Intl.DateTimeFormat("en-GB", {
    timeZone: "Africa/Johannesburg",
    day: "numeric",
    month: "short",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).format(date);
}

function snippet(endpoint: string, token: string) {
  const secret = token || "<paste the token>";
  return `{
  "mcpServers": {
    "marginalia": {
      "url": "${endpoint}",
      "headers": {
        "Authorization": "Bearer ${secret}"
      }
    }
  }
}`;
}

export function ConnectLink() {
  const ready = useFeaturesReady();
  const { mcp: enabled } = useFeatures();
  if (!ready || !enabled) {
    return null;
  }
  return (
    <a className="trust-link" href="/connect">
      Connect an assistant
    </a>
  );
}

export function ConnectDesk() {
  const ready = useFeaturesReady();
  const { mcp: enabled } = useFeatures();
  const [endpoint, setEndpoint] = useState("");
  const [tokens, setTokens] = useState<McpToken[]>([]);
  const [fresh, setFresh] = useState("");
  const [freshId, setFreshId] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!ready || !enabled) {
      return;
    }
    setEndpoint(`${window.location.origin}/mcp`);
    let cancelled = false;
    ensureSession()
      .then(() => listMcpTokens())
      .then((payload) => {
        if (!cancelled) {
          setTokens(payload.tokens);
        }
      })
      .catch((error: Error) => {
        if (!cancelled) {
          setNotice(error.message);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [ready, enabled]);

  if (!ready) {
    return <p className="lede">Loading the connection.</p>;
  }
  if (!enabled) {
    return <p className="lede">This connection is switched off.</p>;
  }

  async function generate() {
    setBusy(true);
    setNotice("");
    try {
      await ensureSession();
      const issued = await issueMcpToken();
      setFresh(issued.token);
      setFreshId(issued.id);
      const listed = await listMcpTokens();
      setTokens(listed.tokens);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : CAP);
    } finally {
      setBusy(false);
    }
  }

  async function revoke(id: string) {
    setNotice("");
    try {
      await revokeMcpToken(id);
      setTokens((current) => current.filter((token) => token.id !== id));
      if (id === freshId) {
        setFresh("");
        setFreshId("");
      }
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "That token could not be revoked.");
    }
  }

  async function copy(value: string) {
    try {
      await navigator.clipboard.writeText(value);
      setNotice("Copied.");
    } catch {
      setNotice("Select the text and copy it.");
    }
  }

  const full = tokens.length >= 3;

  return (
    <>
      <h1>Connect an assistant</h1>
      <p className="lede">{CANNOT}</p>
      <section className="connect-block">
        <h2>Endpoint</h2>
        <p className="connect-url">{endpoint}</p>
        <button type="button" className="button secondary" onClick={() => copy(endpoint)} disabled={!endpoint}>
          Copy endpoint
        </button>
      </section>
      <section className="connect-block">
        <h2>Access token</h2>
        <button type="button" className="button primary" onClick={generate} disabled={busy || full}>
          Generate access token
        </button>
        {full ? <p>{CAP}</p> : null}
        {fresh ? (
          <div className="connect-secret">
            <p>This token is shown once. Copy it now. It will not be shown again after you leave this page.</p>
            <p className="connect-token">{fresh}</p>
            <button type="button" className="button secondary" onClick={() => copy(fresh)}>
              Copy token
            </button>
          </div>
        ) : null}
        {tokens.length ? (
          <ul className="connect-tokens">
            {tokens.map((token) => (
              <li key={token.id}>
                <span>Created {issuedAt(token.created_at)}</span>
                <button type="button" className="button secondary" onClick={() => revoke(token.id)}>
                  Revoke
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <p>No assistant tokens yet.</p>
        )}
      </section>
      <section className="connect-block">
        <h2>Client snippet</h2>
        <pre>{snippet(endpoint, fresh)}</pre>
        <p className="connect-inspector">
          In MCP Inspector, use the endpoint above and the header Authorization: Bearer {fresh ? "the token" : "<paste the token>"}
        </p>
        <button type="button" className="button secondary" onClick={() => copy(snippet(endpoint, fresh))}>
          Copy snippet
        </button>
      </section>
      {notice ? <p className="agent-status">{notice}</p> : null}
    </>
  );
}
