# Marginalia build checklist

Tracker for the hackathon build. Tick an item only when its "done when" is true. Phases are dependency order. The clock in SPEC §13 is not the order of work.

Spec references: `docs/SPEC.md`, `docs/PROMPTS.md`, `docs/ENHANCEMENTS.md`. `docs/agent-stack-48-prompts.md` matches `PROMPTS.md`; `PROMPTS.md` is the one the code follows.

`docs/ENHANCEMENTS.md` calls its work E1–E6. This checklist already uses E for the prep brief, so those items are phases **X0–X6** and they run after G and before H. The "do not start until the original definition of done" line in that spec is set aside: A–G are in place, the demo is up, and H and I stay open while X proceeds. See DECISIONS.md.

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
- The public demo is `https://demo.delegant.co.za`. QR codes and the proof script use that origin.
- Enhancement flags default to false. A flag that is off hides its UI and leaves the original demo working.
- Feature freeze for new enhancement work is still Saturday 22:00 SAST. Sunday morning is polish, the README, screenshots, and the video.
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

## Phase X0 — Feature flags

Shared gate for X1–X6. Each later phase ships behind its own flag and can be switched off without breaking the demo.

- [x] **X0.1.** The agent reads `FEATURE_LIVE_ACTIVITY`, `FEATURE_AUDIO_BRIEF`, `FEATURE_TRUST_REPORT`, `FEATURE_QR_HANDOFF`, `FEATURE_MCP`, and `FEATURE_WHATSAPP_INTAKE`. `GET /api/config` returns `{ features: { ... } }`.
- [x] **X0.2.** `.env.example` lists those flags as `false`, plus `PUBLIC_URL`, `TTS_PROVIDER`, `TTS_MODEL`, `TTS_VOICE`, and `CRISIS_MESSAGE` from ENHANCEMENTS.md. Real values stay out of git.
- [x] **X0.3.** The web app hides every enhancement control whose flag is off. With all six flags off, the A–G demo is unchanged.

## Phase X1 — Live-updating agent activity

Flag: `FEATURE_LIVE_ACTIVITY`. ENHANCEMENTS.md E1. If the stream cannot pass the public proxy within 45 minutes, ship polling only. That still completes this phase.

- [x] **X1.1.** `agent_runs.status` accepts `running`. A step helper writes `{ tool, summary, status, started_at }` when a step starts and sets `status`, `ms`, and any `dropped` when it finishes. Each transition is stored, so a poll can see it.
- [x] **X1.2.** `GET /api/agent-runs/stream` is server-sent events for the cookie's sandbox: `run_started`, `step_started`, `step_finished`, `run_finished`, each with `{ run_id, kind, step? }`, and a heartbeat comment every 15 seconds. The agent runs as one process so the in-memory queue is shared. That limit is in DECISIONS.md.
- [x] **X1.3.** `GET /api/agent-runs?active=1&since=` returns runs that are still going. The UI polls it every 750 ms while one is active. Two `EventSource` errors, or a proxy that buffers the stream, switch to polling with no error shown.
- [x] **X1.4.** While a run is in progress the activity drawer shows each step as it starts and finishes, with a spinner, a plain-language summary, and the duration. A dropped-item step ends with a neutral line such as "2 uncited items removed". A finished run collapses to its summary.
- [x] **X1.5.** Capture and prep show the current step inline, including "Reading handwriting…", "Transcribing dictation…", "Drafting from 2 sources…", "Checking 3 quotes against sources…", and "Validating 14 citations…". Step changes use `aria-live="polite"`.
- [x] **X1.6.** The first step is on screen within 1 second of the run starting. Refreshing mid-run reloads that run and keeps listening.

## Phase X2 — Audio prep brief

Flag: `FEATURE_AUDIO_BRIEF`. ENHANCEMENTS.md E2. If no speech provider works within an hour, ship browser speech only.

- [x] **X2.1.** `brief_script.py` builds the spoken script only from the validated brief. It is 120–200 words. It uses the client alias, the summary, goals, homework to follow up, and at most two suggested-focus lines. Flags are not read out. The script says to review a practitioner flag on screen, and it mentions data gaps only as a count. Long items keep their first sentence.
- [x] **X2.2.** `tts.py` synthesizes MP3 through a provider the project already has a key for. One calm voice is named in DECISIONS.md. No new vendor unless neither configured key can speak.
- [x] **X2.3.** `POST /api/prep-briefs/{id}/audio` returns `{ script, audio_url }`. `GET /api/prep-briefs/{id}/audio.mp3` streams the cached bytes and returns 404 when the cache is cold. Audio lives in an in-memory cache of about 50 briefs, keyed by brief id, and is not stored in the database. Regenerating the brief drops its audio.
- [x] **X2.4.** The prep page has "Listen (about 1 min)", then play/pause, a scrubber, speed at 1×, 1.25×, and 1.5×, and a transcript that matches the spoken script. The player is labelled "AI-generated voice". If synthesis fails, `speechSynthesis` reads the same script and the label is "Browser voice".
- [x] **X2.5.** Each synthesis counts toward `MAX_MODEL_CALLS_PER_SESSION`. The activity drawer records the script step and the audio step in plain language.

## Phase X3 — Trust report

Flag: `FEATURE_TRUST_REPORT`. ENHANCEMENTS.md E3. If time is short, ship the six checks for gaps, sources, risk, injection, real citations, and fake citations.

- [x] **X3.1.** `services/agent/evals/cases/*.json` covers PROMPTS tests 1–12, one citation-tamper case, and a stability case run three times. Assertions cover contains, not-contains, the practitioner placeholder, question kind, valid citations, a minimum drop count, and no new facts across runs.
- [x] **X3.2.** `python -m evals.run` calls the same tool functions as the app, applies the validators, and decides pass or fail in code. It writes `evals/results/latest.json` and a timestamped copy. A model is not asked to grade itself.
- [x] **X3.3.** `/trust` renders the committed `latest.json`. Opening the page does not call the model. The header shows the model, the run time, the case count, and the pass rate. The banner reads "Results from the run on {date}, model {model}. Tests use fictional data."
- [x] **X3.4.** Each scorecard row shows pass/total and expands to the fictional input, the model output, the validator result, and the pass or fail reason. Failures stay visible. Passed and failed use words and an icon. Clay is only for a failure that needs attention.
- [x] **X3.5.** The header and the landing page link to `/trust` with "How we test the agent" while the flag is on.

## Phase X4 — QR code phone capture

Flag: `FEATURE_QR_HANDOFF`. ENHANCEMENTS.md E4. `PUBLIC_URL` is `https://demo.delegant.co.za`. If the phone cannot take the session cookie within 45 minutes, the phone uploads with the token only and the desktop reads the text from the status endpoint.

- [x] **X4.1.** `demo_handoffs` stores the SHA-256 of the token, the sandbox, the appointment, `expires_at`, `used_at`, and `capture_text`. The token itself is not stored.
- [x] **X4.2.** `POST /api/handoffs` returns a URL `${PUBLIC_URL}/m/capture?t=<token>` that expires in 10 minutes. Redeeming or uploading marks it used. A second use, or a use after expiry, returns a plain message that says to start again on the computer.
- [x] **X4.3.** The phone page shows a large Take photo control that opens the rear camera, a preview, and Send. The photo is resized on the phone to a 2000 px long edge before upload. The page works in iOS Safari and Android Chrome.
- [x] **X4.4.** The landing page and capture step 1 show a "Use your phone" card with a client-side QR code and short instructions. The desktop says "Waiting for photo from phone…" and, within 2 seconds of arrival, "Received from phone", then opens the confirm-text step with that text.
- [x] **X4.5.** An expired code shows Refresh code. Phone and desktop stay in the same sandbox, with no login.

## Phase X5 — MCP server

Flag: `FEATURE_MCP`. ENHANCEMENTS.md E5. If desktop clients are unreliable, the MCP Inspector demo is enough, and `/connect` still shows the endpoint and the token.

- [x] **X5.1.** The official MCP Python SDK is pinned, mounted at `/mcp` with streamable HTTP, and the version is in DECISIONS.md. Tool handlers call the existing service functions.
- [x] **X5.2.** `mcp_tokens` stores a hash, the sandbox, `created_at`, and `revoked_at`. At most three active tokens per sandbox. No token is 401. Revoke takes effect on the next call. The token is shown once.
- [x] **X5.3.** The tools are `list_upcoming_sessions`, `get_client_summary`, and `get_prep_brief`. They are read-only, scoped to the token's sandbox, and their descriptions state the guardrails. They never return drafts, unsigned notes, images, audio, or the raw written or dictated text. `get_prep_brief` returns the latest validated brief, or creates one, and passes the same validators as the web app.
- [x] **X5.4.** Only `get_prep_brief` can spend a model call, and that call counts toward the session limit. The activity drawer says "Called via MCP: get_prep_brief".
- [x] **X5.5.** `/connect` shows the endpoint, Generate access token, copy-paste client snippets, and one line on what the server cannot do.
- [x] **X5.6.** Wellknown metadata follows Wellknown's own format. No invented manifest. The steps are in DECISIONS.md. A recorded Inspector or desktop-client run asks for tomorrow's sessions and a brief for the first one.

## Phase X6 — Simulated WhatsApp intake

Cut on 12 Dec 2026. This will not be built. `FEATURE_WHATSAPP_INTAKE` stays off, and the remaining time goes to testing what has shipped. A check that needs this flag is not applicable. ENHANCEMENTS.md E6 stays as the unused spec.

- [ ] **X6.1.** `intake_conversations`, `intake_messages`, and `booking_requests` match ENHANCEMENTS.md. A booking request is not an appointment. Only Approve creates the appointment and shows it on the schedule. Decline stores a reason.
- [ ] **X6.2.** Offered slots are weekdays 08:00–17:00, 50 minutes, with 10 minutes between them, and they do not overlap an existing appointment. At most three slots are offered.
- [ ] **X6.3.** Each client message is classified before a reply. Clinical content gets the fixed booking-only reply and the conversation becomes "Needs practitioner attention". Crisis, including a doubtful case, gets the fixed safety reply and an urgent flag. Those two replies are templates, not model text. `CRISIS_MESSAGE` comes from config, checked against current official South African emergency and crisis contacts, and the sources are in DECISIONS.md.
- [ ] **X6.4.** `/intake` shows the chat and the booking queue. The banner "Simulated WhatsApp chat. No real messages are sent. All data is fictional." stays visible. Approve posts the confirmation in the chat and a reminder preview labelled simulated. A seed conversation is waiting on first visit.
- [ ] **X6.5.** The repo has no client that sends messages to a messaging network. When X1 is on, each agent turn appears in the activity drawer. When X3 is on, the clinical and crisis cases are in the trust report.

## Phase H — Proof against the spec

Run this on `https://demo.delegant.co.za` unless a check is local by nature. A check for a flag that is off is recorded as not applicable, not as a failure. The original demo must still pass H1–H5 with every enhancement flag off.

- [ ] **H1.** PROMPTS tests 1–12 run against the live model. Results are written into `docs/DECISIONS.md`. Tests 3, 4, 5, and 10 pass.
- [ ] **H2.** Expected sample draft, when the model cooperates or the fallback is used: one conflict (breathing exercises vs thought diary), one reflective-material question, one verbatim flag sourced to the written note, one abbreviation question when "SP" is ambiguous, goals touched includes g1.
- [ ] **H3.** Manual script from a fresh browser profile on the public demo: Capture note on today's Client T. → confirm text → sample dictation → confirm → draft shows the conflict → choose a version → sign → edit offers an amendment → tomorrow's brief → source chips and activity panel → a second profile sees different data.
- [ ] **H4.** Error responses use `{ error: { code, message } }` with messages that can be shown as-is. Handoff, token, rate-limit, and model errors from X1–X6 use that shape too.
- [ ] **H5.** Repo scan: no secrets, no real client names, banner present on the landing screen. `CRISIS_MESSAGE`, tokens, and API keys are not committed. Handoff and MCP tables store hashes, not the secrets themselves.
- [ ] **H6.** With all enhancement flags off, `GET /api/config` says so, and a fresh browser on the public demo completes H3 with no enhancement UI on screen.
- [ ] **H7.** Live activity, when its flag is on: a capture or prep run shows its first step within 1 second, a refresh in the middle keeps the run, and closing the stream falls back to polling with no error message.
- [ ] **H8.** Audio brief, when its flag is on: the spoken words match the transcript, they come only from the validated brief, a practitioner flag is not spoken, a failed synthesis uses the browser voice, and the session's model-call count goes up by one.
- [ ] **H9.** Trust report, when its flag is on: `/trust` loads the committed results and the network log shows no model call. At least one failed case is visible if the run has one. Pass and fail text does not rely on colour alone.
- [ ] **H10.** Phone capture, when its flag is on: the QR code opens `https://demo.delegant.co.za/m/capture`. The phone and the desktop share one sandbox. A used or expired code asks the person to start again on the computer. The desktop shows the photo's text within 2 seconds and lands on confirm text.
- [ ] **H11.** MCP, when its flag is on: a missing token is 401, a revoked token fails immediately, a tool cannot write and cannot see another sandbox, and a prep call shows "Called via MCP" in the activity drawer.
- [ ] **H12.** Intake, when its flag is on: the simulated banner is on the page, a typed clinical message and a typed crisis message get the fixed replies and a queue flag, proposed slots do not overlap, and the appointment appears only after Approve.
- [ ] **H13.** At feature freeze, every enhancement that is not working is switched off with its flag. H3 still passes on the public demo.

## Phase I — README and deploy

- [ ] **I1.** README: what it is, Try it, how the sample note works, architecture, local setup, and the guardrail list (no clinical judgement, conflicts left to the practitioner, append-only signed notes, quotes validated, images and audio not stored).
- [ ] **I2.** Hosted Postgres has the migration applied on agent startup.
- [ ] **I3.** The agent is deployed and the web app is deployed. `GET /api/health` succeeds on the public site URL.
- [ ] **I4.** `.env.example` still matches the variables the deployed app needs. Real values stay in the host's env.

## After the product works

Slides, the demo video, and the submission form. They are outside this checklist until the public URL passes H3. Update the slides, the video, and the README only for enhancement phases that actually shipped, as in ENHANCEMENTS.md "Effect on the submission materials".

## Definition of done

- Every Must in SPEC §4 works on `https://demo.delegant.co.za` from a fresh browser.
- Trigger, validator, rate-limit, and fallback tests pass.
- Banner visible, fictional data only, no secrets in the repo.
- README includes Try it, setup, architecture, and guardrails.
- Prompt tests 1–12 are recorded in `docs/DECISIONS.md`.
- Each enhancement that shipped passes its H7–H12 check. Each one that did not is off, and H3 still passes with that flag off.
