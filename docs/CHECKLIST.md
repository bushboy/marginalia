# Marginalia build checklist

Tracker for the hackathon build. Tick an item only when its "done when" is true. Phases are dependency order. The clock in SPEC §13 is not the order of work.

Spec references: `docs/SPEC.md`, `docs/PROMPTS.md`. `docs/agent-stack-48-prompts.md` matches `PROMPTS.md`; `PROMPTS.md` is the one the code follows.

## Assumptions in force

Locked 11 Dec 2026. Detail is in `docs/DECISIONS.md`.

- Local Postgres 16 via Docker Compose. Hosted Postgres, the agent host, and Vercel are Phase I.
- Python 3.13 on this machine. SPEC says 3.12; the libraries we need behave the same.
- Database access is psycopg 3 through a synchronous connection (`asyncio.to_thread` from async routes). No ORM. See DECISIONS.md.
- Gemini via Google AI Studio. You put `LLM_API_KEY` and `LLM_MODEL` in the root `.env`. The adapter stays the only provider-specific module. Sample fallbacks cover a failed live call.
- Fictional samples live in `apps/web/public/samples/`. Replace the files if you bring your own; regenerate the sha256 fallbacks when the bytes change.
- `draft_note` uses the §1 system prompt plus the §2b two-source rules. Output uses object `open_questions` and `practitioner_flags[]` of `{ quote, source }`.
- Each open question gets a stable `id`. Decisions store that id with `resolution` and `final_text`.
- Prep is the deterministic pipeline first. The tool-calling loop is E8.
- Draft payloads include `modality: "in-person"`. Appointments have no modality column.
- Uploads are JPG, PNG, or HEIC, up to 10 MB. PDF is out.
- Image and audio bytes are discarded after the model call. No `written_image_ref` column.
- Brand files are drawn from `docs/marginalia-cover.png` into `apps/web/public/brand/`.
- Commits happen when you ask for them.

## Waiting on you

Phase A–C can proceed without these. Phase D and live model calls cannot.

- [ ] `LLM_API_KEY` and `LLM_MODEL` in the root `.env` (a Gemini model with vision, audio, and JSON schema).
- [x] `apps/web/public/samples/sample-note.jpg` — fictional handwriting for Client T, session 7. Include `↑ sleep`, `SP rev'd — no change`, homework breathing twice a day, one reflective line, and one safety-plan line.
- [x] `apps/web/public/samples/sample-dictation.webm` — synthesized recap. Homework is a thought diary. Mentions a workplace trigger and progress on goal g1. About 40 seconds.

## Never drop

Signing and the lock, the database trigger, validators and their tests, the decision panel, the prep brief, the activity panel, dictation (the sample clip at minimum), the sample buttons, and a separate sandbox per visitor.

If a later phase slips, cut in this order: client timeline, amendment UI (the trigger stays), image extraction (typed sample text remains), the prep tool-calling loop (the deterministic pipeline stays).

## Phase A — Skeleton

- [x] **A1.** `.gitignore` ignores `.env` and upload leftovers. `.env.example` matches SPEC §12.
- [x] **A2.** `docker-compose` brings up Postgres 16. A fresh database accepts connections.
- [x] **A3.** `db/migrations/001_init.sql` matches SPEC §6.1 and §6.3, including `enforce_append_only`.
- [x] **A4.** FastAPI app starts. `GET /api/health` returns `{ ok: true, model }`.
- [x] **A5.** Next.js App Router shell. `styles/tokens.css` is the SPEC §10 block. Fraunces, Inter, and Caveat load. `DemoBanner` reads "Demo with fictional data. Don't upload real client information."
- [x] **A6.** `next.config` rewrites `/api/*` to the agent, so the browser has one origin and the session cookie is first-party.
- [x] **A7.** Pytest runs. One test applies the migration.

## Phase B — Sandbox and schedule data

- [x] **B1.** `db/seed/*.json` has four fictional clients (T, R, L, M), 2–3 goals each, 3–5 signed notes each. Notes are dated relative to today, one week apart. Today has Client T, session 7. Tomorrow has R at 09:00 (session 5), L at 11:00 (session 4), M at 14:00 (session 6).
- [x] **B2.** Seed includes homework, at least one practitioner flag, an amendment on a Client R note that changes a homework detail, and a Client M goal that no note discusses.
- [x] **B3.** `POST /api/session` creates a `demo_sessions` row, seeds it, and sets httpOnly cookie `mg_session`. A second call in the same session does not duplicate seed data. A missing or unknown cookie starts a new sandbox.
- [x] **B4.** `GET /api/schedule?date=YYYY-MM-DD` returns the SPEC shape, including `has_signed_note`.
- [x] **B5.** `GET /api/clients/{id}` returns the client and goals, scoped to the cookie. Another session's id returns nothing from this sandbox.
- [x] **B6.** A test creates two sessions and shows their clients do not overlap.

## Phase C — Typed path: draft, decide, sign, amend

The product works here with pasted text, before any image or audio.

- [x] **C1.** Prompt files under `services/agent/app/prompts/` hold the merged `draft_note` prompt and a JSON schema with `$ref` / `$defs` inlined.
- [x] **C2.** `llm.py` is the only module that imports a provider SDK. `generate_json` uses structured output and retries once on a network error or HTTP 5xx. The server deadline is 120 seconds for `gemini-3.8-flash` (see DECISIONS); the spec's 45s deadline returns 504.
- [x] **C3.** `POST /api/notes/draft` accepts `{ appointment_id, format, sources: { written, dictation } }`. Default format is SOAP. DAP is accepted.
- [x] **C4.** `validators.py` after draft: each flag quote is an exact substring of the named source after whitespace normalisation; unknown goals are dropped; section keys match the format with none extra; a missing section is `[Practitioner to complete]`. Dropped count is stored on `agent_runs`.
- [x] **C5.** The draft row stores body, homework, goals touched, flags, open questions, both source texts, and `status = draft`.
- [x] **C6.** Open questions use `kind` of `conflict`, `abbreviation`, `reflective`, or `missing`, with both quotes. Conflicts quote both sources and pick neither. Reflective lines stay out of the note body. The prompt asks the model to expand an abbreviation only when the sources make the meaning clear.
- [x] **C7.** `PATCH /api/notes/{id}` updates a draft's body and decisions. A signed note returns 409.
- [x] **C8.** `POST /api/notes/{id}/sign` returns 409 while any open question has no decision. Otherwise it sets `status = signed` and `signed_at`.
- [x] **C9.** `POST /api/notes/{id}/amendments` appends `{ body, reason }`.
- [x] **C10.** Pytest: update of a signed note fails; delete of a signed note fails; update or delete of an amendment fails; draft → signed succeeds; `set local app.allow_purge = 'on'` allows a sandbox delete in that transaction.
- [x] **C11.** Pytest for the draft validator: valid flag, fake quote, unknown goal, missing section, extra section key, quote checked against the named source.
- [x] **C12.** `/notes/[noteId]` renders one field per section. `[Practitioner to complete]` reads as an empty prompt. `DecisionPanel` shows conflicts side by side with Use written, Use dictation, Edit, and Leave out. `FlagList` shows verbatim quotes and a source tag. `SignBar` stays disabled, with a reason, until every question is resolved. Signed view shows the teal lock badge. Edit on a signed note opens `AmendmentDialog`.
- [x] **C13.** `/capture/[appointmentId]` can reach draft creation with typed text in both steps, so this phase is usable before Phase D.

## Phase D — Handwriting and dictation

- [x] **D1.** `apps/web/public/samples/sample-note.jpg` contains "↑ sleep", "SP rev'd — no change", homework "breathing 2×/day", a reflective line in the spirit of "felt pulled to reassure again — notice", and one safety-plan line that becomes the verbatim flag.
- [x] **D2.** `apps/web/public/samples/sample-dictation.webm` sets homework as a thought diary, mentions a workplace trigger, and mentions progress on goal g1. The synthesized clip is about 40 seconds.
- [x] **D3.** `extract_written_note` returns text. Unreadable spans are `[illegible]`. The model is instructed not to guess them.
- [x] **D4.** `POST /api/capture/extract` accepts JPG, PNG, or HEIC up to 10 MB and returns `{ text, run_id, from_fallback }`. Bytes are not written to disk or the database.
- [x] **D5.** `POST /api/capture/transcribe` accepts the recording or the sample clip and returns `{ transcript, run_id, from_fallback }`. Audio is discarded after the call.
- [x] **D6.** Capture stepper: Written notes → Confirm text → Dictation → Confirm transcript → Create draft. Nothing advances until "Text is correct" or the transcript is confirmed.
- [x] **D7.** `ImageDropzone` supports drag-drop, file pick, and camera capture. `?sample=1` shows the sample note already loaded.
- [x] **D8.** `Recorder` has start, stop, re-record, and a 3-minute cap, plus "Play sample dictation" and "Type instead".
- [x] **D9.** Confirm screens highlight `[illegible]` and leave the text editable.

## Phase E — Prep brief

- [x] **E1.** `get_client_history` returns the profile and signed notes only, oldest first, amendments attached.
- [x] **E2.** `build_prep_brief` prompt and schema match PROMPTS §2, with `cited_list` inlined.
- [x] **E3.** Deterministic run: read the appointment, read signed history, call `generate_json` once. `agent_runs.steps` lists each tool in plain language with a duration.
- [x] **E4.** Validator drops items whose `source_note_ids`, `assigned_in_note_id`, or `source_note_id` are not in the signed notes sent. A summary with no valid ids becomes "Summary unavailable — see notes." Flag quotes must be exact substrings of the cited note's body, flags, or amendments. Unknown `goal_id`s are dropped. `dropped_items` is stored on the run and the brief.
- [x] **E5.** `POST /api/appointments/{id}/prep-brief` returns the brief, `dropped_items`, and `run_id`.
- [x] **E6.** `/prep/[appointmentId]` shows summary, themes, goals progress, homework to follow up, verbatim flags, open threads, suggested focus, and data gaps. Every cited item has a source chip. A chip opens that note. Regenerate builds a new brief. Amendments override the original wording (covered by Client R's seed).
- [x] **E7.** Client M's undiscussed goal comes back `not_discussed` and appears in `data_gaps` when the live model is used. Record the run in `docs/DECISIONS.md` with the prompt-test results.
- [ ] **E8.** Optional tool loop: the model may call `get_schedule` and `get_client_history`, at most 4 calls, then must return the brief. The activity panel shows the same step shape either way.

## Phase F — The practice, on screen

- [x] **F1.** Brand files in `apps/web/public/brand/`: `marginalia-mark.svg`, `marginalia-lockup.svg`, `marginalia-profile-serval.png`, matching the cover.
- [x] **F2.** `/` shows the banner, the lockup, and "Explore the practice". "Capture note" is on today's Client T. row and opens that appointment with `?sample=1`.
- [x] **F3.** The landing page lists today's appointment and tomorrow's three, each with Prepare once a signed history exists. Sentence case. No emoji.
- [x] **F4.** Activity drawer lists recent runs: tool, duration, and "N uncited items removed" as a neutral line. Open by default on a desktop-width viewport. Entries are plain language. Progress updates use `aria-live`.
- [x] **F5.** Clay is used only for the decision panel and practitioner flags. Brand teal is used for primary actions, Sign, the signed badge, links, and focus. Sage is decorative. No red or green state colours. Lucide icons, 1.5px, 20px.
- [x] **F6.** Keyboard: visible 2px brand focus, labelled controls, Sign reachable without a pointer. Text contrast at least 4.5:1.
- [x] **F7.** `/clients/[clientId]` timeline: notes, amendments under their note, appointments, newest first. Cut this first if a must-have is still open.

## Phase G — Limits and fallbacks

- [x] **G1.** `app/fallbacks/` holds precomputed JSON keyed by sha256 of the sample image, the sample audio, and the exact confirmed sample texts. A fallback is used only after a live call fails or times out. The UI says "Saved example result (live model unavailable)".
- [x] **G2.** `demo_sessions.model_calls` increments on each model call. Past `MAX_MODEL_CALLS_PER_SESSION` (default 30) the API returns 429 with a plain-language message and logs `status = rate_limited`. Schedule and history reads do not count.
- [x] **G3.** Pytest covers the rate limiter and fallback lookup, including "known sample whose live call failed" and "unknown input does not hit a fallback".
- [x] **G4.** Seeding a new sandbox finishes in under 3 seconds on the local database.

## Phase H — Proof against the spec

- [ ] **H1.** PROMPTS tests 1–12 run against the live model. Results are written into `docs/DECISIONS.md`. Tests 3, 4, 5, and 10 pass.
- [ ] **H2.** Expected sample draft, when the model cooperates or the fallback is used: one conflict (breathing exercises vs thought diary), one reflective-material question, one verbatim flag sourced to the written note, one abbreviation question when "SP" is ambiguous, goals touched includes g1.
- [ ] **H3.** Manual script from a fresh browser profile: Capture note on today's Client T. → confirm text → sample dictation → confirm → draft shows the conflict → choose a version → sign → edit offers an amendment → tomorrow's brief → source chips and activity panel → a second profile sees different data.
- [ ] **H4.** Error responses use `{ error: { code, message } }` with messages that can be shown as-is.
- [ ] **H5.** Repo scan: no secrets, no real client names, banner present on the landing screen.

## Phase I — README and deploy

- [ ] **I1.** README: what it is, Try it, how the sample note works, architecture, local setup, and the guardrail list (no clinical judgement, conflicts left to the practitioner, append-only signed notes, quotes validated, images and audio not stored).
- [ ] **I2.** Hosted Postgres has the migration applied on agent startup.
- [ ] **I3.** The agent is deployed and the web app is deployed. `GET /api/health` succeeds on the public site URL.
- [ ] **I4.** `.env.example` still matches the variables the deployed app needs. Real values stay in the host's env.

## After the product works

Slides, the demo video, and the submission form. They are outside this checklist until the public URL passes H3.

## Definition of done

- Every Must in SPEC §4 works on the deployed URL from a fresh browser.
- Trigger, validator, rate-limit, and fallback tests pass.
- Banner visible, fictional data only, no secrets in the repo.
- README includes Try it, setup, architecture, and guardrails.
- Prompt tests 1–12 are recorded in `docs/DECISIONS.md`.
