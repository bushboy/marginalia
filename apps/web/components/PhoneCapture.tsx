"use client";

import { useSearchParams } from "next/navigation";
import { useState } from "react";
import { sendHandoffPhoto } from "@/lib/api";

const LONG_EDGE = 2000;

async function resized(file: File): Promise<Blob> {
  const bitmap = await createImageBitmap(file);
  const long = Math.max(bitmap.width, bitmap.height);
  const scale = long > LONG_EDGE ? LONG_EDGE / long : 1;
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  const context = canvas.getContext("2d");
  if (!context) {
    throw new Error("That photo could not be prepared. Take it again.");
  }
  context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  bitmap.close();
  const blob = await new Promise<Blob | null>((resolve) => canvas.toBlob(resolve, "image/jpeg", 0.92));
  if (!blob) {
    throw new Error("That photo could not be prepared. Take it again.");
  }
  return blob;
}

export function PhoneCaptureGate() {
  const params = useSearchParams();
  return <PhoneCapture token={params.get("t") || ""} />;
}

function PhoneCapture({ token }: { token: string }) {
  const [preview, setPreview] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [sent, setSent] = useState(false);
  const [error, setError] = useState("");

  function choose(next: File | undefined) {
    if (!next) {
      return;
    }
    setError("");
    setSent(false);
    if (preview) {
      URL.revokeObjectURL(preview);
    }
    setFile(next);
    setPreview(URL.createObjectURL(next));
  }

  async function send() {
    if (!file || !token) {
      return;
    }
    setBusy(true);
    setError("");
    try {
      const photo = await resized(file);
      await sendHandoffPhoto(token, photo);
      setSent(true);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "The note could not be read. Take the photo again.");
    } finally {
      setBusy(false);
    }
  }

  if (!token) {
    return (
      <main className="phone-capture">
        <h1>Use your phone</h1>
        <p>Start again on your computer.</p>
      </main>
    );
  }

  return (
    <main className="phone-capture">
      <h1>Use your phone</h1>
      <p className="lede">Photograph the handwritten note. It is sent to the computer that showed the code.</p>
      <label className="button primary phone-take">
        Take photo
        <input
          className="file-input"
          type="file"
          accept="image/*"
          capture="environment"
          onChange={(event) => {
            const next = event.target.files?.[0];
            event.target.value = "";
            choose(next);
          }}
        />
      </label>
      {preview ? <img className="note-preview" src={preview} alt="Photo to send" /> : null}
      {preview && !sent ? (
        <button type="button" className="button primary" onClick={() => void send()} disabled={busy}>
          {busy ? "Sending" : "Send"}
        </button>
      ) : null}
      <p className="confirm-state" aria-live="polite">
        {sent ? "Sent. Look at the computer." : ""}
      </p>
      {error ? <p className="form-error">{error}</p> : null}
    </main>
  );
}
