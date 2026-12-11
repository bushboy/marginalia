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
