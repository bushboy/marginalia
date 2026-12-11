"use client";

import { useEffect, useRef, useState } from "react";
import { extractNote, transcribeRecap } from "@/lib/api";

const MAX_BYTES = 10 * 1024 * 1024;
const MAX_RECORD_SECONDS = 180;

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

export function CaptureDesk() {
  const [note, setNote] = useState<NoteState>(emptyNote);
  const [voice, setVoice] = useState<VoiceState>(emptyVoice);
  const recorder = useRef<MediaRecorder | null>(null);
  const recordTimer = useRef<number | null>(null);
  const chunks = useRef<Blob[]>([]);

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
    try {
      const result = await extractNote(note.file);
      setNote((current) => ({
        ...current,
        busy: false,
        text: result.text || "",
        fallback: result.from_fallback,
      }));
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
    try {
      const result = await transcribeRecap(voice.file);
      setVoice((current) => ({
        ...current,
        busy: false,
        transcript: result.transcript || "",
        fallback: result.from_fallback,
      }));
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

  return (
    <div className="capture-desk">
      <div className="capture-grid">
        <section className="source-card" aria-labelledby="note-heading">
          <h2 id="note-heading">Handwritten note</h2>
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
                  if (file) {
                    takeNote(file, false);
                  }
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
                  if (file) {
                    takeNote(file, false);
                  }
                }}
              />
            </label>
          </div>
          {note.sample ? <p className="sample-label">Sample note</p> : null}
          {note.file && !note.sample ? <p className="file-name">{note.file.name}</p> : null}
          {note.previewUrl ? (
            // eslint-disable-next-line @next/next/no-img-element
            <img className="note-preview" src={note.previewUrl} alt="Handwritten note to be read" />
          ) : (
            <p className="empty-source">No note selected yet.</p>
          )}
          <button
            type="button"
            className="button primary"
            onClick={() => void readNote()}
            disabled={!note.file || note.busy}
          >
            {note.busy ? "Reading the note" : "Read this note"}
          </button>
          <label className="field-label" htmlFor="note-text">
            Text the agent read
          </label>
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
          {note.text.includes("[illegible]") ? (
            <p className="marked-preview">{markedText(note.text)}</p>
          ) : null}
          {note.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          {note.error ? <p className="form-error">{note.error}</p> : null}
          <button
            type="button"
            className="button primary"
            onClick={() => setNote((current) => ({ ...current, confirmed: true }))}
            disabled={!note.text.trim() || note.confirmed}
          >
            Text is correct
          </button>
          <p className="confirm-state" aria-live="polite">
            {note.busy
              ? "Reading the handwritten note."
              : note.confirmed
                ? "Handwritten note confirmed."
                : ""}
          </p>
        </section>

        <section className="source-card" aria-labelledby="voice-heading">
          <h2 id="voice-heading">Voice recap</h2>
          <div className="source-actions">
            <button type="button" className="button secondary" onClick={() => void useSampleVoice()}>
              Use the sample dictation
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
            {voice.recording ? (
              <button type="button" className="button secondary" onClick={stopRecording}>
                Stop {clock}
              </button>
            ) : (
              <button type="button" className="button secondary" onClick={() => void startRecording()}>
                Record
              </button>
            )}
            <button type="button" className="button secondary" onClick={startTyping}>
              Type instead
            </button>
          </div>
          {voice.sample ? <p className="sample-label">Sample dictation</p> : null}
          {voice.previewUrl && !voice.typed ? (
            <audio className="voice-player" controls src={voice.previewUrl} />
          ) : null}
          {voice.file && !voice.sample && !voice.typed ? (
            <p className="file-name">{voice.file.name}</p>
          ) : null}
          {!voice.file && !voice.typed ? <p className="empty-source">No voice file selected yet.</p> : null}
          {voice.typed ? null : (
            <button
              type="button"
              className="button primary"
              onClick={() => void readVoice()}
              disabled={!voice.file || voice.busy}
            >
              {voice.busy ? "Transcribing" : "Transcribe this recap"}
            </button>
          )}
          <label className="field-label" htmlFor="voice-text">
            {voice.typed ? "Typed recap" : "Transcript the agent heard"}
          </label>
          <textarea
            id="voice-text"
            className="source-text"
            value={voice.transcript}
            onChange={(event) =>
              setVoice((current) => ({
                ...current,
                transcript: event.target.value,
                confirmed: false,
                typed: current.typed || !current.file,
              }))
            }
            rows={8}
          />
          {voice.fallback ? (
            <p className="fallback-label">Saved example result (live model unavailable)</p>
          ) : null}
          {voice.error ? <p className="form-error">{voice.error}</p> : null}
          <button
            type="button"
            className="button primary"
            onClick={() => setVoice((current) => ({ ...current, confirmed: true }))}
            disabled={!voice.transcript.trim() || voice.confirmed}
          >
            Text is correct
          </button>
          <p className="confirm-state" aria-live="polite">
            {voice.recording
              ? `Recording ${clock}. The limit is 3 minutes.`
              : voice.busy
                ? "Transcribing the voice recap."
                : voice.confirmed
                  ? "Voice recap confirmed."
                  : ""}
          </p>
        </section>
      </div>
      <p className="ready-line" aria-live="polite">
        {ready
          ? "Both sources are confirmed."
          : "Confirm both readings when they match what you meant."}
      </p>
    </div>
  );
}
