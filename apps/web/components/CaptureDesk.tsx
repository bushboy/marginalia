"use client";

import { useRouter } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { notifyAgentStart, useAgentActivity } from "@/components/AgentActivity";
import { PhoneHandoff } from "@/components/PhoneHandoff";
import { draftNote, ensureSession, extractNote, getSchedule, transcribeRecap, type ScheduleRow } from "@/lib/api";

const MAX_BYTES = 10 * 1024 * 1024;
const MAX_RECORD_SECONDS = 180;
const STEPS = ["Written notes", "Confirm text", "Dictation", "Confirm transcript", "Create draft"];

type NoteState = {
  file: File | null;
  previewUrl: string;
  sample: boolean;
  text: string;
  confirmed: boolean;
  busy: boolean;
  error: string;
  fallback: boolean;
};

type VoiceState = {
  file: File | null;
  previewUrl: string;
  sample: boolean;
  transcript: string;
  typed: boolean;
  confirmed: boolean;
  busy: boolean;
  error: string;
  fallback: boolean;
  recording: boolean;
  seconds: number;
};

const emptyNote: NoteState = {
  file: null,
  previewUrl: "",
  sample: false,
  text: "",
  confirmed: false,
  busy: false,
  error: "",
  fallback: false,
};

const emptyVoice: VoiceState = {
  file: null,
  previewUrl: "",
  sample: false,
  transcript: "",
  typed: false,
  confirmed: false,
  busy: false,
  error: "",
  fallback: false,
  recording: false,
  seconds: 0,
};

function fileFromBlob(blob: Blob, name: string, type: string): File {
  return new File([blob], name, { type: blob.type || type });
}

async function fetchSample(path: string, name: string, type: string): Promise<File> {
  const response = await fetch(path);
  if (!response.ok) {
    throw new Error("The sample file is not available.");
  }
  return fileFromBlob(await response.blob(), name, type);
}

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

function sessionTime(value: string) {
  return new Intl.DateTimeFormat("en-GB", {
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
    timeZone: "Africa/Johannesburg",
  }).format(new Date(value));
}

function markedText(value: string) {
  const parts = value.split(/(\[illegible\])/g);
  return parts.map((part, index) =>
    part === "[illegible]" ? (
      <mark key={index} className="illegible">
        {part}
      </mark>
    ) : (
      <span key={index}>{part}</span>
    ),
  );
}

function liveLine(live: boolean, active: boolean, kind: string, running: { kind: string; summary: string } | null, idle: string, liveDefault: string) {
  if (!active) {
    return "";
  }
  if (!live) {
    return idle;
  }
  if (running?.kind === kind) {
    return running.summary;
  }
  return liveDefault;
}

export function CaptureDesk({ appointmentId }: { appointmentId?: string }) {
  const router = useRouter();
  const activity = useAgentActivity();
  const [note, setNote] = useState<NoteState>(emptyNote);
  const [voice, setVoice] = useState<VoiceState>(emptyVoice);
  const [drafting, setDrafting] = useState(false);
  const [draftError, setDraftError] = useState("");
  const [step, setStep] = useState(0);
  const [phoneNotice, setPhoneNotice] = useState("");
  const [session, setSession] = useState<ScheduleRow | null>(null);
  const [dragOver, setDragOver] = useState(false);
  const recorder = useRef<MediaRecorder | null>(null);
  const recordTimer = useRef<number | null>(null);
  const chunks = useRef<Blob[]>([]);

  useEffect(() => {
    if (!appointmentId) {
      return;
    }
    let cancelled = false;
    ensureSession()
      .then(() => Promise.all([getSchedule(practiceDay(0)), getSchedule(practiceDay(1))]))
      .then(([today, tomorrow]) => {
        const row = [...today, ...tomorrow].find((item) => item.appointment_id === appointmentId);
        if (!cancelled && row) {
          setSession(row);
        }
      })
      .catch(() => {
        if (!cancelled) {
          setSession(null);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [appointmentId]);

  useEffect(() => {
    const preload = new URLSearchParams(window.location.search).get("sample") === "1";
    if (!preload) {
      return;
    }
    void useSampleNote();
    void useSampleVoice();
    // The sample loaders are stable for this mount.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  useEffect(() => {
    return () => {
      if (note.previewUrl) {
        URL.revokeObjectURL(note.previewUrl);
      }
    };
  }, [note.previewUrl]);

  useEffect(() => {
    return () => {
      if (voice.previewUrl) {
        URL.revokeObjectURL(voice.previewUrl);
      }
    };
  }, [voice.previewUrl]);

  useEffect(() => {
    return () => {
      stopTracks();
      if (recordTimer.current) {
        window.clearInterval(recordTimer.current);
      }
    };
  }, []);

  function stopTracks() {
    const active = recorder.current;
    active?.stream.getTracks().forEach((track) => track.stop());
  }

  function abandonRecording() {
    if (recordTimer.current) {
      window.clearInterval(recordTimer.current);
      recordTimer.current = null;
    }
    const active = recorder.current;
    if (!active) {
      return;
    }
    active.onstop = null;
    if (active.state !== "inactive") {
      active.stop();
    }
    stopTracks();
    recorder.current = null;
  }

  function takeNote(file: File, sample: boolean) {
    if (file.size > MAX_BYTES) {
      setNote((current) => ({
        ...current,
        error: "That photo is over 10 MB. Use a smaller one.",
      }));
      return;
    }
    const previewUrl = URL.createObjectURL(file);
    setNote({
      ...emptyNote,
      file,
      previewUrl,
      sample,
    });
  }

  function takeVoice(file: File, sample: boolean) {
    if (file.size > MAX_BYTES) {
      setVoice((current) => ({
        ...current,
        error: "That voice file is over 10 MB. Use a shorter one.",
      }));
      return;
    }
    abandonRecording();
    setVoice({
      ...emptyVoice,
      file,
      previewUrl: URL.createObjectURL(file),
      sample,
    });
  }

  async function useSampleNote() {
    try {
      const file = await fetchSample(
        "/samples/sample-note.jpg",
        "sample-note.jpg",
        "image/jpeg",
      );
      takeNote(file, true);
    } catch (error) {
      setNote((current) => ({
        ...current,
        error: error instanceof Error ? error.message : "The sample note is missing.",
      }));
    }
  }

  async function useSampleVoice() {
    try {
      const file = await fetchSample(
        "/samples/sample-dictation.webm",
        "sample-dictation.webm",
        "audio/webm",
      );
      takeVoice(file, true);
    } catch (error) {
      setVoice((current) => ({
        ...current,
        error: error instanceof Error ? error.message : "The sample dictation is missing.",
      }));
    }
  }

  async function readNote() {
    if (!note.file) {
      return;
    }
    setNote((current) => ({ ...current, busy: true, error: "", confirmed: false, fallback: false }));
    notifyAgentStart();
    try {
      const result = await extractNote(note.file);
      setNote((current) => ({
        ...current,
        busy: false,
        text: result.text || "",
        fallback: result.from_fallback,
      }));
      setStep(1);
    } catch (error) {
      setNote((current) => ({
        ...current,
        busy: false,
        error: error instanceof Error ? error.message : "The note could not be read.",
      }));
    }
  }

  async function readVoice() {
    if (!voice.file || voice.typed) {
      return;
    }
    setVoice((current) => ({
      ...current,
      busy: true,
      error: "",
      confirmed: false,
      fallback: false,
    }));
    notifyAgentStart();
    try {
      const result = await transcribeRecap(voice.file);
      setVoice((current) => ({
        ...current,
        busy: false,
        transcript: result.transcript || "",
        fallback: result.from_fallback,
      }));
      setStep(3);
    } catch (error) {
      setVoice((current) => ({
        ...current,
        busy: false,
        error: error instanceof Error ? error.message : "The recap could not be transcribed.",
      }));
    }
  }

  function startTyping() {
    abandonRecording();
    setVoice((current) => ({
      ...current,
      typed: true,
      file: null,
      sample: false,
      transcript: current.typed ? current.transcript : "",
      confirmed: false,
      fallback: false,
      error: "",
    }));
  }

  async function playSampleDictation() {
    try {
      const file =
        voice.sample && voice.file
          ? voice.file
          : await fetchSample("/samples/sample-dictation.webm", "sample-dictation.webm", "audio/webm");
      if (!(voice.sample && voice.file)) {
        takeVoice(file, true);
      } else {
        setVoice((current) => ({ ...current, error: "" }));
      }
      const player = new Audio(URL.createObjectURL(file));
      await player.play();
    } catch (error) {
      setVoice((current) => ({
        ...current,
        error: error instanceof Error ? error.message : "The sample dictation could not be played.",
      }));
    }
  }

  async function startRecording() {
    if (!navigator.mediaDevices?.getUserMedia) {
      setVoice((current) => ({
        ...current,
        error: "This browser cannot record. Upload a voice file instead.",
      }));
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      const media = new MediaRecorder(stream);
      chunks.current = [];
      media.ondataavailable = (event) => {
        if (event.data.size > 0) {
          chunks.current.push(event.data);
        }
      };
      media.onstop = () => {
        const blob = new Blob(chunks.current, { type: media.mimeType || "audio/webm" });
        const type = blob.type || "audio/webm";
        const extension = type.includes("mp4") ? "m4a" : "webm";
        takeVoice(fileFromBlob(blob, `recording.${extension}`, type), false);
        stopTracks();
      };
      recorder.current = media;
      media.start();
      setVoice((current) => ({
        ...current,
        recording: true,
        seconds: 0,
        typed: false,
        error: "",
      }));
      recordTimer.current = window.setInterval(() => {
        setVoice((current) => {
          const next = current.seconds + 1;
          if (next >= MAX_RECORD_SECONDS) {
            stopRecording();
            return { ...current, seconds: MAX_RECORD_SECONDS };
          }
          return { ...current, seconds: next };
        });
      }, 1000);
    } catch {
      setVoice((current) => ({
        ...current,
        error: "The microphone is unavailable. Upload a voice file instead.",
      }));
    }
  }

  function stopRecording() {
    if (recordTimer.current) {
      window.clearInterval(recordTimer.current);
      recordTimer.current = null;
    }
    const active = recorder.current;
    if (active && active.state !== "inactive") {
      active.stop();
    }
    setVoice((current) => ({ ...current, recording: false }));
  }

  const clock = `${Math.floor(voice.seconds / 60)}:${String(voice.seconds % 60).padStart(2, "0")}`;
  const ready = note.confirmed && voice.confirmed;
  const recordLabel = voice.recording
    ? `Stop ${clock}`
    : voice.file && !voice.sample && !voice.typed
      ? "Re-record"
      : "Record";
  const reachable = note.confirmed ? (voice.transcript.trim() ? (voice.confirmed ? 4 : 3) : 2) : note.text.trim() ? 1 : 0;

  function acceptNoteFile(file: File | undefined) {
    if (!file) {
      return;
    }
    takeNote(file, false);
  }

  async function createDraft() {
    if (!appointmentId) {
      return;
    }
    setDrafting(true);
    setDraftError("");
    notifyAgentStart();
    try {
      const created = await draftNote({
        appointment_id: appointmentId,
        sources: { written: note.text, dictation: voice.transcript },
      });
      const saved = created.from_fallback ? "?saved=1" : "";
      router.push(`/notes/${created.id}${saved}`);
    } catch (error) {
      setDraftError(error instanceof Error ? error.message : "The draft could not be created.");
      setDrafting(false);
    }
  }

  const intro = session
    ? `For ${session.alias}, session ${session.session_number}, at ${sessionTime(session.starts_at)}. Confirm each reading, then create the draft. Photos and audio are not kept.`
    : appointmentId
      ? "Confirm each reading, then create the draft. Photos and audio are not kept."
      : "Upload a handwritten note and a voice file, or use the samples. Confirm each reading before it is used. Photos and audio are not kept.";

  return (
    <>
    <h1>{session ? `${session.alias} · session ${session.session_number}` : "Session sources"}</h1>
    <p className="lede">{intro}</p>
    <div className="capture-desk">
      <ol className="stepper" aria-label="Capture steps">
        {STEPS.map((label, index) => (
          <li key={label}>
            <button
              type="button"
              className={index === step ? "current" : index < step ? "done" : ""}
              aria-current={index === step ? "step" : undefined}
              disabled={index > reachable}
              onClick={() => setStep(index)}
            >
              {label}
            </button>
          </li>
        ))}
      </ol>

      {step === 0 ? (
        <section className="source-card" aria-labelledby="note-heading">
          <h2 id="note-heading">Written notes</h2>
          {appointmentId ? (
            <PhoneHandoff
              appointmentId={appointmentId}
              caption={
                session
                  ? `Photograph the note for ${session.alias}, session ${session.session_number}.`
                  : "Photograph the handwritten note."
              }
              onReceived={(text) => {
                setNote((current) => ({ ...current, text, confirmed: false, error: "" }));
                setPhoneNotice("Received from phone");
                setStep(1);
              }}
            />
          ) : null}
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => void useSampleNote()}>
              Use the sample note
            </button>
            <label className="button secondary">
              Upload a photo
              <input
                className="file-input"
                type="file"
                accept="image/jpeg,image/png,image/heic,image/heif,.heic,.heif"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  acceptNoteFile(file);
                }}
              />
            </label>
            <label className="button secondary">
              Take a photo
              <input
                className="file-input"
                type="file"
                accept="image/*"
                capture="environment"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  acceptNoteFile(file);
                }}
              />
            </label>
          </div>
          <div
            className={dragOver ? "dropzone drag-over" : "dropzone"}
            onDragEnter={(event) => {
              event.preventDefault();
              setDragOver(true);
            }}
            onDragOver={(event) => {
              event.preventDefault();
              setDragOver(true);
            }}
            onDragLeave={() => setDragOver(false)}
            onDrop={(event) => {
              event.preventDefault();
              setDragOver(false);
              acceptNoteFile(event.dataTransfer.files?.[0]);
            }}
          >
            {note.sample ? <p className="sample-label">Sample note</p> : null}
            {note.file && !note.sample ? <p className="file-name">{note.file.name}</p> : null}
            {note.previewUrl ? (
              // eslint-disable-next-line @next/next/no-img-element
              <img className="note-preview" src={note.previewUrl} alt="Handwritten note to be read" />
            ) : (
              <p className="empty-source">Drop a photo here, or choose a file.</p>
            )}
          </div>
          <button
            type="button"
            className="button primary"
            onClick={() => void readNote()}
            disabled={!note.file || note.busy}
          >
            {note.busy ? "Reading the note" : "Read this note"}
          </button>
          {note.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          {note.error ? <p className="form-error">{note.error}</p> : null}
          <p className="confirm-state" aria-live="polite">
            {liveLine(
              activity.live,
              note.busy,
              "extract",
              activity.running,
              "Reading the handwritten note.",
              "Reading handwriting…",
            )}
          </p>
          <button
            type="button"
            className="button secondary"
            disabled={!note.text.trim()}
            onClick={() => setStep(1)}
          >
            Continue
          </button>
        </section>
      ) : null}

      {step === 1 ? (
        <section className="source-card" aria-labelledby="confirm-note-heading">
          <h2 id="confirm-note-heading">Confirm text</h2>
          {phoneNotice ? <p className="confirm-state">{phoneNotice}</p> : null}
          {note.text.includes("[illegible]") ? (
            <p className="marked-preview">{markedText(note.text)}</p>
          ) : null}
          <label className="field-label" htmlFor="note-text">
            Text the agent read
            <textarea
              id="note-text"
              className="source-text"
              value={note.text}
              onChange={(event) =>
                setNote((current) => ({
                  ...current,
                  text: event.target.value,
                  confirmed: false,
                }))
              }
              rows={8}
            />
          </label>
          {note.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => setStep(0)}>
              Back
            </button>
            <button
              type="button"
              className="button primary"
              onClick={() => {
                setNote((current) => ({ ...current, confirmed: true }));
                setStep(2);
              }}
              disabled={!note.text.trim()}
            >
              Text is correct
            </button>
          </div>
          <p className="confirm-state" aria-live="polite">
            {note.confirmed ? "Handwritten note confirmed." : "Confirm the reading before the dictation."}
          </p>
        </section>
      ) : null}

      {step === 2 ? (
        <section className="source-card" aria-labelledby="voice-heading">
          <h2 id="voice-heading">Dictation</h2>
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => void playSampleDictation()}>
              Play sample dictation
            </button>
            <label className="button secondary">
              Upload a voice file
              <input
                className="file-input"
                type="file"
                accept="audio/webm,audio/wav,audio/mpeg,audio/mp4,audio/ogg,.webm,.wav,.mp3,.m4a,.ogg"
                onChange={(event) => {
                  const file = event.target.files?.[0];
                  event.target.value = "";
                  if (file) {
                    takeVoice(file, false);
                  }
                }}
              />
            </label>
            <button
              type="button"
              className="button secondary"
              onClick={() => (voice.recording ? stopRecording() : void startRecording())}
            >
              {recordLabel}
            </button>
            <button type="button" className="button secondary" onClick={startTyping}>
              Type instead
            </button>
          </div>
          {voice.sample ? <p className="sample-label">Sample dictation</p> : null}
          {voice.previewUrl && !voice.typed ? (
            <audio className="voice-player" controls src={voice.previewUrl} />
          ) : null}
          {voice.file && !voice.sample && !voice.typed ? <p className="file-name">{voice.file.name}</p> : null}
          {!voice.file && !voice.typed ? <p className="empty-source">No voice file selected yet.</p> : null}
          <p className="confirm-state" aria-live="polite">
            {activity.live && voice.busy
              ? liveLine(true, true, "transcribe", activity.running, "", "Transcribing dictation…")
              : voice.recording
                ? `Recording ${clock}. The limit is 3 minutes.`
                : "Recording stops at 3 minutes."}
          </p>
          {voice.typed ? (
            <label className="field-label" htmlFor="voice-type">
              Typed recap
              <textarea
                id="voice-type"
                className="source-text"
                value={voice.transcript}
                onChange={(event) =>
                  setVoice((current) => ({
                    ...current,
                    transcript: event.target.value,
                    confirmed: false,
                    typed: true,
                  }))
                }
                rows={8}
              />
            </label>
          ) : (
            <button
              type="button"
              className="button primary"
              onClick={() => void readVoice()}
              disabled={!voice.file || voice.busy}
            >
              {voice.busy ? "Transcribing" : "Transcribe this recap"}
            </button>
          )}
          {voice.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          {voice.error ? <p className="form-error">{voice.error}</p> : null}
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => setStep(1)}>
              Back
            </button>
            <button
              type="button"
              className="button secondary"
              disabled={!voice.transcript.trim()}
              onClick={() => setStep(3)}
            >
              Continue
            </button>
          </div>
        </section>
      ) : null}

      {step === 3 ? (
        <section className="source-card" aria-labelledby="confirm-voice-heading">
          <h2 id="confirm-voice-heading">Confirm transcript</h2>
          <label className="field-label" htmlFor="voice-text">
            {voice.typed ? "Typed recap" : "Transcript the agent heard"}
            <textarea
              id="voice-text"
              className="source-text"
              value={voice.transcript}
              onChange={(event) =>
                setVoice((current) => ({
                  ...current,
                  transcript: event.target.value,
                  confirmed: false,
                }))
              }
              rows={8}
            />
          </label>
          {voice.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => setStep(2)}>
              Back
            </button>
            <button
              type="button"
              className="button primary"
              disabled={!voice.transcript.trim()}
              onClick={() => {
                setVoice((current) => ({ ...current, confirmed: true }));
                setStep(4);
              }}
            >
              Text is correct
            </button>
          </div>
          <p className="confirm-state" aria-live="polite">
            {voice.confirmed ? "Voice recap confirmed." : "Confirm the transcript before the draft."}
          </p>
        </section>
      ) : null}

      {step === 4 ? (
        <section className="source-card" aria-labelledby="draft-heading">
          <h2 id="draft-heading">Create draft</h2>
          <p className="ready-line">Both sources are confirmed.</p>
          {appointmentId ? (
            <button type="button" className="button primary" onClick={() => void createDraft()} disabled={drafting || !ready}>
              {drafting ? "Drafting the note" : "Create draft"}
            </button>
          ) : (
            <p className="ready-line">Open today&apos;s session to turn these readings into a draft.</p>
          )}
          {draftError ? <p className="form-error">{draftError}</p> : null}
          <p className="confirm-state" aria-live="polite">
            {liveLine(
              activity.live,
              drafting,
              "draft",
              activity.running,
              "Drafting the note from the two confirmed readings.",
              "Drafting from 2 sources…",
            )}
          </p>
          <button type="button" className="button secondary" onClick={() => setStep(3)}>
            Back
          </button>
        </section>
      ) : null}
    </div>
    </>
  );
}
