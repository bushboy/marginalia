export type AgentError = { code: string; message: string };

export type CaptureResult = {
  text?: string;
  transcript?: string;
  run_id: string;
  from_fallback: boolean;
};

type ErrorBody = { error?: AgentError };

async function postFile(path: string, field: string, file: File): Promise<CaptureResult> {
  const body = new FormData();
  body.append(field, file, file.name);
  let response: Response;
  try {
    response = await fetch(path, { method: "POST", body });
  } catch {
    throw new Error("The agent is unavailable. Check that it is running, then try again.");
  }
  let payload: CaptureResult & ErrorBody;
  try {
    payload = (await response.json()) as CaptureResult & ErrorBody;
  } catch {
    throw new Error("The agent returned a response that could not be read.");
  }
  if (!response.ok) {
    throw new Error(payload.error?.message || "The agent could not read that file.");
  }
  return payload;
}

export function extractNote(file: File): Promise<CaptureResult> {
  return postFile("/api/capture/extract", "image", file);
}

export function transcribeRecap(file: File): Promise<CaptureResult> {
  return postFile("/api/capture/transcribe", "audio", file);
}

export type ScheduleRow = {
  appointment_id: string;
  starts_at: string;
  client_id: string;
  alias: string;
  session_number: number;
  has_signed_note: boolean;
  has_signed_history: boolean;
};

export type OpenQuestion = {
  id: string;
  kind: "conflict" | "abbreviation" | "reflective" | "missing";
  question: string;
  written_quote: string | null;
  dictation_quote: string | null;
};

export type Decision = {
  id: string;
  question?: string;
  resolution: "chose_written" | "chose_dictation" | "edited" | "left_out";
  final_text: string;
};

export type Amendment = {
  id: string;
  body: string;
  reason: string;
  created_at: string;
};

export type NoteRecord = {
  id: string;
  alias: string;
  session_number: number;
  session_date: string;
  format: "SOAP" | "DAP";
  body: Record<string, string>;
  homework: { text: string }[];
  goals_touched: string[];
  practitioner_flags: { quote: string; source: "written" | "dictation" }[];
  open_questions: OpenQuestion[];
  decisions: Decision[];
  status: "draft" | "signed";
  signed_at: string | null;
  amendments: Amendment[];
  from_fallback?: boolean;
};

async function sendJson<T>(path: string, method: string, body?: unknown): Promise<T> {
  let response: Response;
  try {
    response = await fetch(path, {
      method,
      headers: body === undefined ? undefined : { "content-type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new Error("The agent is unavailable. Check that it is running, then try again.");
  }
  let payload: T & ErrorBody;
  try {
    payload = (await response.json()) as T & ErrorBody;
  } catch {
    throw new Error("The agent returned a response that could not be read.");
  }
  if (!response.ok) {
    throw new Error(payload.error?.message || "The agent could not complete that step.");
  }
  return payload;
}

export type FeatureFlags = {
  live_activity: boolean;
  audio_brief: boolean;
  trust_report: boolean;
  qr_handoff: boolean;
  mcp: boolean;
  whatsapp_intake: boolean;
};

export const featuresOff: FeatureFlags = {
  live_activity: false,
  audio_brief: false,
  trust_report: false,
  qr_handoff: false,
  mcp: false,
  whatsapp_intake: false,
};

export function getConfig() {
  return sendJson<{ features: FeatureFlags }>("/api/config", "GET");
}

export type McpToken = { id: string; created_at: string };
export type McpTokenIssued = { token: string; id: string; created_at: string };

export function listMcpTokens() {
  return sendJson<{ tokens: McpToken[] }>("/api/mcp/tokens", "GET");
}

export function issueMcpToken() {
  return sendJson<McpTokenIssued>("/api/mcp/tokens", "POST");
}

export function revokeMcpToken(id: string) {
  return sendJson<{ revoked: boolean }>(`/api/mcp/tokens/${encodeURIComponent(id)}/revoke`, "POST");
}

export type HandoffLink = { url: string; expires_at: string };
export type HandoffStatus = { received: boolean; text?: string; expires_at?: string };

export function createHandoff(appointmentId: string, replaceToken?: string) {
  return sendJson<HandoffLink>("/api/handoffs", "POST", {
    appointment_id: appointmentId,
    replace_token: replaceToken,
  });
}

export function getHandoffStatus(appointmentId: string) {
  return sendJson<HandoffStatus>(`/api/handoffs/status?appointment_id=${encodeURIComponent(appointmentId)}`, "GET");
}

export function sendHandoffPhoto(token: string, file: Blob) {
  const body = new FormData();
  body.append("image", file, "note.jpg");
  return fetch(`/api/handoffs/${encodeURIComponent(token)}/image`, { method: "POST", body }).then(async (response) => {
    const payload = (await response.json()) as { text?: string; error?: AgentError };
    if (!response.ok) {
      throw new Error(payload.error?.message || "The note could not be read. Take the photo again.");
    }
    return payload.text || "";
  });
}

export function openSession() {
  return sendJson<{ session_id: string; seeded: boolean }>("/api/session", "POST");
}

let opening: Promise<{ session_id: string; seeded: boolean }> | null = null;

export function ensureSession() {
  opening ??= openSession();
  return opening;
}

export function getSchedule(date: string) {
  return sendJson<ScheduleRow[]>(`/api/schedule?date=${date}`, "GET");
}

export function draftNote(input: {
  appointment_id: string;
  format?: "SOAP" | "DAP";
  sources: { written: string; dictation: string };
}) {
  return sendJson<NoteRecord>("/api/notes/draft", "POST", input);
}

export function getNote(noteId: string) {
  return sendJson<NoteRecord>(`/api/notes/${noteId}`, "GET");
}

export function updateNote(
  noteId: string,
  patch: { body?: Record<string, string>; decisions?: Decision[] },
) {
  return sendJson<NoteRecord>(`/api/notes/${noteId}`, "PATCH", patch);
}

export function signNote(noteId: string) {
  return sendJson<NoteRecord>(`/api/notes/${noteId}/sign`, "POST");
}

export function addAmendment(noteId: string, input: { body: string; reason: string }) {
  return sendJson<Amendment>(`/api/notes/${noteId}/amendments`, "POST", input);
}

export type CitedItem = { text: string; source_note_ids: string[] };

export type PrepSource = {
  id: string;
  session_number: number;
  session_date: string;
};

export type PrepBriefRecord = {
  id: string;
  run_id: string | null;
  dropped_items: number;
  alias: string;
  session_number: number;
  session_date: string;
  starts_at: string;
  goals: { id: string; text: string }[];
  brief: {
    summary: { text: string; source_note_ids: string[] };
    themes: CitedItem[];
    goals_progress: {
      goal_id: string;
      status: "progressing" | "stalled" | "not_discussed" | "unclear";
      text: string;
      source_note_ids: string[];
    }[];
    homework_followup: { text: string; assigned_in_note_id: string }[];
    practitioner_flags: { quote: string; source_note_id: string; date: string }[];
    open_threads: CitedItem[];
    suggested_focus: CitedItem[];
    data_gaps: string[];
  };
  sources: PrepSource[];
};

export async function getPrepBrief(appointmentId: string): Promise<PrepBriefRecord | null> {
  let response: Response;
  try {
    response = await fetch(`/api/appointments/${appointmentId}/prep-brief`);
  } catch {
    throw new Error("The agent is unavailable. Check that it is running, then try again.");
  }
  if (response.status === 404) {
    const payload = (await response.json()) as ErrorBody;
    if (payload.error?.code === "not_found" && payload.error.message.startsWith("No prep brief")) {
      return null;
    }
    throw new Error(payload.error?.message || "That session is not in this practice.");
  }
  let payload: PrepBriefRecord & ErrorBody;
  try {
    payload = (await response.json()) as PrepBriefRecord & ErrorBody;
  } catch {
    throw new Error("The agent returned a response that could not be read.");
  }
  if (!response.ok) {
    throw new Error(payload.error?.message || "The brief could not be read.");
  }
  return payload;
}

export function createPrepBrief(appointmentId: string) {
  return sendJson<PrepBriefRecord>(`/api/appointments/${appointmentId}/prep-brief`, "POST");
}

export type BriefAudio = {
  script: string;
  audio_url: string | null;
};

export function createBriefAudio(briefId: string) {
  return sendJson<BriefAudio>(`/api/prep-briefs/${briefId}/audio`, "POST");
}

export type AgentStep = {
  tool: string;
  summary: string;
  ms?: number | null;
  status?: "running" | "ok" | "error";
  started_at?: string;
  dropped?: number;
};

export type AgentRun = {
  id: string;
  kind: string;
  status: string;
  steps: AgentStep[];
  dropped_items: number;
  duration_ms: number | null;
  created_at: string;
};

export type TimelineAmendment = {
  id: string;
  body: string;
  reason: string;
  created_at: string;
};

export type TimelineEntry =
  | {
      kind: "note";
      id: string;
      session_number: number;
      session_date: string;
      status: "draft" | "signed";
      format: string;
      excerpt: string;
      appointment_id: string | null;
      amendments: TimelineAmendment[];
    }
  | {
      kind: "appointment";
      id: string;
      starts_at: string;
      session_number: number;
      status: string;
    };

export type Timeline = {
  client: { id: string; alias: string; presenting_problem: string };
  entries: TimelineEntry[];
};

export function getAgentRuns(limitOrOptions: number | { limit?: number; active?: boolean; since?: string } = 20) {
  const options = typeof limitOrOptions === "number" ? { limit: limitOrOptions } : limitOrOptions;
  const params = new URLSearchParams();
  params.set("limit", String(options.limit ?? 20));
  if (options.active) {
    params.set("active", "1");
  }
  if (options.since) {
    params.set("since", options.since);
  }
  return sendJson<AgentRun[]>(`/api/agent-runs?${params}`, "GET");
}

export function getTimeline(clientId: string) {
  return sendJson<Timeline>(`/api/clients/${clientId}/timeline`, "GET");
}
