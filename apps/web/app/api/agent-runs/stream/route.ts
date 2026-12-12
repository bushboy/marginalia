import { connection } from "next/server";

export const instant = false;

export async function GET(request: Request) {
  await connection();
  const agent = process.env.AGENT_API_URL || "http://127.0.0.1:8000";
  const upstream = await fetch(`${agent}/api/agent-runs/stream`, {
    headers: {
      accept: "text/event-stream",
      cookie: request.headers.get("cookie") ?? "",
    },
    cache: "no-store",
  });
  const headers = new Headers();
  headers.set("Content-Type", upstream.headers.get("content-type") || "text/event-stream");
  headers.set("Cache-Control", "no-cache, no-transform");
  headers.set("X-Accel-Buffering", "no");
  const setCookie = upstream.headers.get("set-cookie");
  if (setCookie) {
    headers.append("set-cookie", setCookie);
  }
  return new Response(upstream.body, { status: upstream.status, headers });
}
