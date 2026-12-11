"use client";

import { Lock } from "lucide-react";
import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  addAmendment,
  getNote,
  signNote,
  updateNote,
  type Decision,
  type NoteRecord,
  type OpenQuestion,
} from "@/lib/api";

const PLACEHOLDER = "[Practitioner to complete]";
const SOAP = ["subjective", "objective", "assessment", "plan"] as const;
const DAP = ["data", "assessment", "plan"] as const;

function sectionLabel(key: string) {
  return key.charAt(0).toUpperCase() + key.slice(1);
}

function statusWord(note: NoteRecord, open: boolean) {
  if (note.status === "signed") {
    return note.amendments.length ? "Amended" : "Signed";
  }
  return open ? "Needs your decision" : "Draft";
}

function decisionFor(note: NoteRecord, id: string) {
  return note.decisions.find((item) => item.id === id);
}

export function NoteDesk({ noteId, savedExample = false }: { noteId: string; savedExample?: boolean }) {
  const [note, setNote] = useState<NoteRecord | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const [editingId, setEditingId] = useState("");
  const [editText, setEditText] = useState("");
  const [amendment, setAmendment] = useState({ body: "", reason: "" });
  const dialogRef = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    let cancelled = false;
    getNote(noteId)
      .then((loaded) => {
        if (!cancelled) {
          setNote(loaded);
        }
      })
      .catch((loadError: unknown) => {
        if (!cancelled) {
          setError(loadError instanceof Error ? loadError.message : "The note could not be loaded.");
        }
      });
    return () => {
      cancelled = true;
    };
  }, [noteId]);

  async function save(patch: { body?: Record<string, string>; decisions?: Decision[] }) {
    setBusy(true);
    setError("");
    try {
      const updated = await updateNote(noteId, patch);
      setNote(updated);
    } catch (saveError) {
      setError(saveError instanceof Error ? saveError.message : "The note could not be saved.");
    } finally {
      setBusy(false);
    }
  }

  function choose(question: OpenQuestion, resolution: Decision["resolution"], finalText: string) {
    if (!note) {
      return;
    }
    const decisions = [
      ...note.decisions.filter((item) => item.id !== question.id),
      { id: question.id, resolution, final_text: finalText },
    ];
    setEditingId("");
    void save({ decisions });
  }

  async function sign() {
    setBusy(true);
    setError("");
    try {
      setNote(await signNote(noteId));
    } catch (signError) {
      setError(signError instanceof Error ? signError.message : "The note could not be signed.");
    } finally {
      setBusy(false);
    }
  }

  async function submitAmendment(event: FormEvent) {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      await addAmendment(noteId, amendment);
      setNote(await getNote(noteId));
      setAmendment({ body: "", reason: "" });
      dialogRef.current?.close();
    } catch (amendError) {
      setError(amendError instanceof Error ? amendError.message : "The amendment could not be added.");
    } finally {
      setBusy(false);
    }
  }

  if (!note) {
    return <p className="confirm-state">{error || "Loading the note."}</p>;
  }

  const signed = note.status === "signed";
  const keys = note.format === "DAP" ? DAP : SOAP;
  const unresolved = note.open_questions.filter((question) => !decisionFor(note, question.id));
  const signReason = unresolved.length ? "Resolve every open question before signing." : "";

  return (
    <>
      <p className="note-status">{statusWord(note, unresolved.length > 0)}</p>
      <h1>
        {note.alias} · session {note.session_number}
      </h1>
      <p className="lede">
        {note.session_date} · {note.format}
        {signed ? <SignedBadge /> : null}
      </p>
      {savedExample ? <p className="fallback-label">Saved example result (live model unavailable)</p> : null}

      <div className="note-sections">
      {keys.map((key) => {
        const stored = note.body[key] ?? PLACEHOLDER;
        const empty = stored === PLACEHOLDER;
        return (
          <label className="field-label" key={key} htmlFor={`section-${key}`}>
            {sectionLabel(key)}
            <textarea
              id={`section-${key}`}
              className="source-text"
              rows={4}
              readOnly={signed}
              placeholder="Practitioner to complete"
              value={empty ? "" : stored}
              onChange={(event) => {
                const value = event.target.value;
                setNote((current) =>
                  current ? { ...current, body: { ...current.body, [key]: value } } : current,
                );
              }}
              onBlur={(event) => {
                if (signed) {
                  return;
                }
                const value = event.target.value.trim() || PLACEHOLDER;
                void save({ body: { ...note.body, [key]: value } });
              }}
            />
          </label>
        );
      })}
      </div>

      <div className="note-meta">
      {note.homework.length ? (
        <section className="homework" aria-label="Homework">
          <h2>Homework</h2>
          <ul>
            {note.homework.map((item) => (
              <li key={item.text}>{item.text}</li>
            ))}
          </ul>
        </section>
      ) : null}

      {note.practitioner_flags.length ? (
        <section className="flag-list" aria-label="Practitioner flags">
          <h2>Practitioner flags</h2>
          {note.practitioner_flags.map((flag) => (
            <p className="flag" key={`${flag.source}-${flag.quote}`}>
              <span className="flag-quote">“{flag.quote}”</span>{" "}
              <span className={flag.source === "written" ? "source-tag written" : "source-tag"}>
                {flag.source === "written" ? "Written" : "Dictation"}
              </span>
            </p>
          ))}
        </section>
      ) : null}
      </div>

      {note.open_questions.length ? (
        <section className="decision-panel" aria-label="Needs your decision">
          <h2>Needs your decision</h2>
          {note.open_questions.map((question) => {
            const chosen = decisionFor(note, question.id);
            return (
              <article className="decision-card" key={question.id}>
                <p>{question.question}</p>
                {question.kind === "conflict" ? (
                  <div className="quote-pair">
                    <Quote label="Written" text={question.written_quote} hand />
                    <Quote label="Dictation" text={question.dictation_quote} />
                  </div>
                ) : (
                  <div className="quote-pair">
                    {question.written_quote ? <Quote label="Written" text={question.written_quote} hand /> : null}
                    {question.dictation_quote ? <Quote label="Dictation" text={question.dictation_quote} /> : null}
                  </div>
                )}
                {signed ? null : (
                  <div className="source-actions">
                    <button
                      type="button"
                      className="button secondary"
                      disabled={!question.written_quote || busy}
                      onClick={() => choose(question, "chose_written", question.written_quote || "")}
                    >
                      Use written
                    </button>
                    <button
                      type="button"
                      className="button secondary"
                      disabled={!question.dictation_quote || busy}
                      onClick={() => choose(question, "chose_dictation", question.dictation_quote || "")}
                    >
                      Use dictation
                    </button>
                    <button
                      type="button"
                      className="button secondary"
                      disabled={busy}
                      onClick={() => {
                        setEditingId(question.id);
                        setEditText(chosen?.resolution === "edited" ? chosen.final_text : "");
                      }}
                    >
                      Edit
                    </button>
                    <button
                      type="button"
                      className="button secondary"
                      disabled={busy}
                      onClick={() => choose(question, "left_out", "")}
                    >
                      Leave out
                    </button>
                  </div>
                )}
                {editingId === question.id && !signed ? (
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      choose(question, "edited", editText.trim());
                    }}
                  >
                    <label className="field-label" htmlFor={`edit-${question.id}`}>
                      Your wording
                      <textarea
                        id={`edit-${question.id}`}
                        className="source-text"
                        rows={3}
                        value={editText}
                        onChange={(event) => setEditText(event.target.value)}
                      />
                    </label>
                    <button type="submit" className="button primary" disabled={busy || !editText.trim()}>
                      Save this wording
                    </button>
                  </form>
                ) : null}
                {chosen ? <p className="confirm-state">{choiceLabel(chosen.resolution)}</p> : null}
              </article>
            );
          })}
        </section>
      ) : null}

      {note.amendments.length ? (
        <section className="amendment-list" aria-label="Amendments">
          <h2>Amendments</h2>
          {note.amendments.map((item) => (
            <article key={item.id}>
              <p>{item.body}</p>
              <p className="confirm-state">{item.reason}</p>
            </article>
          ))}
        </section>
      ) : null}

      {error ? <p className="form-error">{error}</p> : null}

      <div className="sign-bar">
        {signed ? (
          <>
            <SignedBadge />
            <button type="button" className="button secondary" onClick={() => dialogRef.current?.showModal()}>
              Add an amendment
            </button>
          </>
        ) : (
          <>
            <p id="sign-reason" className="confirm-state">
              {signReason}
            </p>
            <button
              type="button"
              className="button primary"
              aria-disabled={busy || unresolved.length > 0}
              aria-describedby={signReason ? "sign-reason" : undefined}
              onClick={() => {
                if (busy || unresolved.length > 0) {
                  return;
                }
                void sign();
              }}
            >
              {busy ? "Saving" : "Sign note"}
            </button>
          </>
        )}
      </div>

      <dialog className="amendment-dialog" ref={dialogRef}>
        <form onSubmit={(event) => void submitAmendment(event)}>
          <h2>Add an amendment</h2>
          <label className="field-label" htmlFor="amendment-body">
            Corrected wording
            <textarea
              id="amendment-body"
              className="source-text"
              rows={4}
              value={amendment.body}
              onChange={(event) => setAmendment((current) => ({ ...current, body: event.target.value }))}
            />
          </label>
          <label className="field-label" htmlFor="amendment-reason">
            Reason
            <textarea
              id="amendment-reason"
              className="source-text"
              rows={2}
              value={amendment.reason}
              onChange={(event) => setAmendment((current) => ({ ...current, reason: event.target.value }))}
            />
          </label>
          <div className="source-actions">
            <button type="submit" className="button primary" disabled={busy || !amendment.body.trim() || !amendment.reason.trim()}>
              Add an amendment
            </button>
            <button type="button" className="button secondary" onClick={() => dialogRef.current?.close()}>
              Cancel
            </button>
          </div>
        </form>
      </dialog>
    </>
  );
}

function choiceLabel(resolution: Decision["resolution"]) {
  if (resolution === "chose_written") {
    return "Using the written note.";
  }
  if (resolution === "chose_dictation") {
    return "Using the dictation.";
  }
  if (resolution === "edited") {
    return "Using your wording.";
  }
  return "Left out of the record.";
}

function Quote({ label, text, hand }: { label: string; text: string | null; hand?: boolean }) {
  return (
    <p className="quote">
      <span className={hand ? "source-tag written" : "source-tag"}>{label}</span>
      <span>{text || "No quote."}</span>
    </p>
  );
}

function SignedBadge() {
  return (
    <span className="signed-badge">
      <Lock size={20} strokeWidth={1.5} aria-hidden="true" />
      Signed
    </span>
  );
}
