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

export function openSession() {
  return sendJson<{ session_id: string; seeded: boolean }>("/api/session", "POST");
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
