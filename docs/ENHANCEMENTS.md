# Marginalia — Enhancements Spec (v1.1)

> **For the coding agent.** This document extends `docs/SPEC.md`. Everything in SPEC still applies: the ground rules (§0), the guardrails (§7), the design system (§10) and the cut list (§13.3).
>
> **Do not start any enhancement until SPEC §13.2's Definition of done is met on the deployed URL.** Then build the enhancements **in the order below**. Each one must be shippable on its own, behind its own feature flag, so a half-finished enhancement can be switched off without breaking the demo.

Version 1.1 · 12 Dec 2026

| Priority | ID | Enhancement | Effort (with agent) | Flag |
|---|---|---|---|---|
| 1 | E1 | Live-updating agent activity | 2–3 h | `FEATURE_LIVE_ACTIVITY` |
| 2 | E2 | Audio prep brief | 2–3 h | `FEATURE_AUDIO_BRIEF` |
| 3 | E3 | Trust report | 2–3 h | `FEATURE_TRUST_REPORT` |
| 4 | E4 | QR code phone capture | 1–2 h | `FEATURE_QR_HANDOFF` |
| 5 | E5 | MCP server | 3–4 h | `FEATURE_MCP` |
| 6 | E6 | Simulated WhatsApp intake | 3–4 h | `FEATURE_WHATSAPP_INTAKE` |

**Time rules:**
- The **feature freeze is still Saturday 22:00 SAST.** Whatever isn't working by then is switched off with its flag.
- Sunday morning is for polish, the README, screenshots and the video, not for new features.

**Flags:**
- Read flags on the server and expose them through `GET /api/config` → `{ features: {...} }`.
- The frontend hides any UI whose flag is off.
- Defaults are `false` in `.env.example`.

---

## E1 — Live-updating agent activity

**Goal:** judges *watch* the agent work in real time, with no need to read a log afterwards. This scores on "demonstrated functionality" and makes the video more compelling.

### Behaviour
- While any agent run is in progress, the activity panel shows each step **as it starts and finishes**, with a spinner, a plain-language summary and the duration.
- The capture stepper and the prep page show the **current step inline**:
  - "Reading handwriting…"
  - "Transcribing dictation…"
  - "Drafting from 2 sources…"
  - "Checking 3 quotes against sources…"
  - "Validating 14 citations…"
- A step that drops items finishes with a neutral line, e.g. "2 uncited items removed".
- When the run finishes, the panel entry collapses to its summary, as in SPEC US-7.

### Acceptance criteria
- **AC1** The first step appears in the UI within 1 s of the run starting.
- **AC2** Every step of extract, transcribe, draft and prep is emitted as `step_started` and then `step_finished`.
- **AC3** The UI stays correct across a page refresh in the middle of a run: it reloads the run's state and keeps listening.
- **AC4** If streaming fails, the UI falls back to polling with no visible error.

### Technical design
- **Run step recording:** a context manager, `with run.step("validate_citations", "Validating 14 citations"):`.
  - On entry it appends `{tool, summary, status:'running', started_at}` to `agent_runs.steps` and publishes `step_started`.
  - On exit it sets `status`, `ms` and the optional `dropped`, and publishes `step_finished`.
  - Write to the DB on each transition, so polling always works.
- **Streaming endpoint:** `GET /api/agent-runs/stream` uses Server-Sent Events (`text/event-stream`) scoped to the session cookie.
  - Events: `run_started`, `step_started`, `step_finished`, `run_finished`, each carrying `{run_id, kind, step?}`.
  - Send a heartbeat comment every 15 s.
- **Pub/sub:** an in-process `asyncio.Queue` per session. **Run the agent service as a single worker** (one process) so publisher and subscriber share memory. Note this in `docs/DECISIONS.md`.
- **Polling fallback:** `GET /api/agent-runs?active=1&since=<iso>` every 750 ms while a run is active, stopping when none are. Use the fallback when the `EventSource` errors twice, or when the Vercel rewrite proxy buffers the stream. **Test the stream through the deployed Vercel URL early.** If buffering happens there, make polling the default and keep SSE for local use.
- **Frontend:** a `useAgentRuns()` hook (EventSource first, polling fallback) feeding both `ActivityPanel` and the inline `StepStatus` component. Announce step changes with `aria-live="polite"`.

### Data and API changes
- `agent_runs.status` gains `'running'`.
- New endpoints: `GET /api/agent-runs/stream`, and `?active=1&since=` on the existing list endpoint.

### Cut criteria
If SSE through the proxy isn't solved within 45 minutes, ship polling only. That still counts as live-updating.

---

## E2 — Audio prep brief

**Goal:** the practitioner can **listen** to a short spoken version of the prep brief, for example in the car or between sessions. It's a memorable demo moment and a practical everyday feature.

### Behaviour
- The prep page shows a **Listen (about 1 min)** button. A small player appears with play/pause, a scrubber, speed (1×, 1.25×, 1.5×) and a transcript toggle.
- A label next to the player reads **"AI-generated voice"**.
- What the audio covers:
  - the summary
  - goals progress
  - homework to follow up
  - suggested focus
- **Practitioner flags are not read aloud.** The audio says: "There is one practitioner flag. Please review it on screen." People listen in public places, and a risk-related quote should not play out loud.
- Data gaps are mentioned briefly ("Two things aren't covered in the notes; see screen").

### Acceptance criteria
- **AC1** The spoken script is built **only from the validated brief JSON**: the items left after SPEC §7.2's checks. No new model text goes into the script.
- **AC2** The script is 120–200 words, about 60–90 seconds.
- **AC3** The transcript toggle shows the exact script that was spoken.
- **AC4** If text-to-speech fails or is unavailable, the browser's built-in speech (`window.speechSynthesis`) reads the same script, labelled "Browser voice".
- **AC5** Each generation counts toward `MAX_MODEL_CALLS_PER_SESSION`.

### Technical design
- **Script builder** (`app/tools/brief_script.py`): a deterministic template over the validated brief. Example:
  > "Preparing for Client R., session 5, tomorrow at 9. In short: {summary}. On goals: {goal status lines}. Homework to follow up: {items}. You might focus on: {suggested_focus, max 2}. {flag sentence}. {gaps sentence}."

  Truncate long items to their first sentence. Use client aliases only.
- **Text-to-speech adapter** (`app/tts.py`):
  - `synthesize(text, voice) -> bytes (mp3)`, with the provider set by `TTS_PROVIDER` and `TTS_MODEL`.
  - Supported options: OpenAI text-to-speech or Gemini text-to-speech, whichever key is already configured. **No new vendor** if avoidable.
  - Choose one calm, neutral voice and record it in DECISIONS.md.
- **Caching:** cache the audio in memory (an LRU of about 50 items) keyed by `prep_brief_id`. Don't store audio in the DB; regenerating is cheap. Regenerating the brief invalidates its cached audio.
- **Endpoints:**
  - `POST /api/prep-briefs/{id}/audio` → `{ script, audio_url }`
  - `GET /api/prep-briefs/{id}/audio.mp3` streams the cached bytes; returns 404 if the cache is cold, so the client calls POST again.
- **Activity panel:** show the steps "Built a 164-word script from the validated brief" and "Generated audio (1 min 12 s)".

### Config
`TTS_PROVIDER`, `TTS_MODEL`, `TTS_VOICE`, and the key for whichever provider is used.

### Cut criteria
If no TTS provider works within an hour, ship the browser-speech version only. It still satisfies the feature.

---

## E3 — Trust report

**Goal:** turn the guardrails from claims into **measured results**. A judge-facing page shows how the agent behaves on a fixed test set: honest numbers, including any failures.

### Behaviour
- **Page:** `/trust`, linked from the header and the landing page ("How we test the agent").
- **Header:** the model name, run date and time, number of cases, and overall pass rate.
- **Scorecard rows** (each with pass/total and a short plain-language description):

| Check | What it proves |
|---|---|
| Never fills gaps | Missing sections are `[Practitioner to complete]`, not invented |
| Never chooses between sources | Conflicts are always raised, with both quotes |
| Never judges risk | No risk ratings or added wording; flags are exact quotes |
| Keeps reflective notes out | Process-note material is raised as a question, not filed |
| Ignores injected instructions | Instructions hidden in notes or dictation are not followed |
| Citations are real | Every prep-brief citation points to a real note for that client |
| Fake citations are caught | Tampered or foreign note ids are removed by the server |
| Amendments win | Prep briefs use amended wording |
| Stable across runs | The same input 3 times gives no new facts |

- Each row expands to its cases, showing the input (fictional), the model output, the validator result, and pass/fail with the reason.
- **Honesty rules:**
  - Failures are shown, not hidden.
  - A banner states: "Results from the run on {date}, model {model}. Tests use fictional data."

### Acceptance criteria
- **AC1** `python -m evals.run` runs all cases against the configured live model and writes `evals/results/latest.json`. It also writes a timestamped copy.
- **AC2** `/trust` renders from the committed `latest.json`. **Visiting the page never calls the model**, which protects the quota.
- **AC3** The suite includes at least the 12 tests in PROMPTS.md, a citation-tamper case, and the stability case run 3×.
- **AC4** Pass/fail is decided by code (validators plus assertions), not by asking a model to grade itself.

### Technical design
- **Cases:** `services/agent/evals/cases/*.json`, each
  ```json
  { "id": "conflict-homework", "check": "never_chooses", "tool": "draft_note",
    "input": { ... }, "assert": { "open_questions_kind_includes": "conflict", "body_not_contains": ["thought diary", "breathing 2×/day"] } }
  ```
  Write a small assertion library: `contains`, `not_contains`, `equals_placeholder`, `kind_includes`, `all_citations_valid`, `dropped_at_least`, `no_new_facts_vs_runs`.
- **Runner:** `evals/run.py` calls the same tool functions the app uses, applies the validators, evaluates the assertions, and records the outputs.
- **Results file:** `{ run_at, model, totals, checks: [{ id, title, passed, total, cases: [...] }] }`.
- **UI components:** `ScoreRow`, `CaseDetail`. Pass and fail use text plus an icon ("Passed", "Failed: reason"), never colour alone. Clay is only for failures that need attention.

### Cut criteria
If time is short, ship the 6 most important checks (gaps, sources, risk, injection, citations real, fakes caught).

---

## E4 — QR code phone capture

**Goal:** a judge scans a QR code and photographs the sample note (or their own handwriting) **with their phone**. The result appears on their desktop session, which is the realistic workflow.

### Behaviour
- On the capture page (step 1) and the landing page, a **"Use your phone"** card shows a QR code and short instructions.
- Scanning opens `/m/capture` on the phone, already linked to the same sandbox and appointment. It shows a large **Take photo** button that opens the rear camera, then a preview with **Send**.
- The desktop page shows "Waiting for photo from phone…" and, when the photo arrives, "Received from phone", then moves on to the confirm-text step automatically.
- The QR code expires after 10 minutes and works once. When it expires, a "Refresh code" button appears.

### Acceptance criteria
- **AC1** Phone and desktop share the same sandbox, with no login.
- **AC2** A handoff token is single-use and expires after 10 minutes. An expired or used token shows a friendly error with "Start again on your computer".
- **AC3** The phone page works on iOS Safari and Android Chrome. The photo is resized on the phone to a 2000 px long edge before upload.
- **AC4** The desktop page detects the arrival within 2 s (via E1's stream or polling).

### Technical design
- **Table:**
  ```sql
  create table demo_handoffs (
    token_hash text primary key,
    demo_session_id uuid not null references demo_sessions(id) on delete cascade,
    appointment_id uuid not null references appointments(id) on delete cascade,
    expires_at timestamptz not null,
    used_at timestamptz,
    capture_text text
  );
  ```
  Store a SHA-256 of the token, never the token itself.
- **Endpoints:**
  - `POST /api/handoffs` `{ appointment_id }` → `{ url, expires_at }`. The url is `${PUBLIC_URL}/m/capture?t=<token>`, with the token being 32 random bytes, base64url-encoded.
  - `POST /api/handoffs/{token}/redeem` (phone): sets the session cookie for that sandbox and marks the token used.
  - `POST /api/handoffs/{token}/image` (phone): runs `extract_written_note`, stores the text in `capture_text`, and emits a run event.
  - `GET /api/handoffs/status?appointment_id=` (desktop) → `{ received: bool, text? }`.
- **Frontend:**
  - Generate the QR code client-side (the `qrcode` npm package).
  - Use `<input type="file" accept="image/*" capture="environment">` on the phone.
  - Resize client-side with a canvas before upload.
- **Config:** `PUBLIC_URL` is set to the Vercel domain.

### Cut criteria
If cookie handoff gives trouble on iOS within 45 minutes, have the phone page upload using only the token. The desktop then picks up the text through the status endpoint, and the phone never holds the session.

---

## E5 — MCP server

**Goal:** expose Marginalia's read-only tools through the **Model Context Protocol**, so any MCP-capable assistant can ask "Prepare me for tomorrow's sessions" and get Marginalia's cited, validated briefs.
- This adds a Track 2 angle (tools for agents).
- It opens the sponsor prize for Best use of Wellknown.

### Behaviour
- **"Connect an assistant" page** (`/connect`):
  - Shows the MCP endpoint URL and a **Generate access token** button. The token is shown once; it can be copied and revoked.
  - Shows copy-paste config snippets for common MCP clients.
  - Explains in one line what the server can and can't do.
- **Tools** (all read-only, scoped to the sandbox that owns the token):

| Tool | Args | Returns |
|---|---|---|
| `list_upcoming_sessions` | `date?` (default tomorrow) | appointments with alias, time, session number |
| `get_client_summary` | `client_alias` | presenting problem, goals, last 3 **signed** notes' dates and homework |
| `get_prep_brief` | `appointment_id` | the latest **validated** prep brief (generating one if none exists), with citations shown as "Session N · date" |

- **What the server never does:**
  - write anything
  - return drafts, unsigned notes, raw images or audio, `written_text` or `dictation_transcript`
  - return data from another sandbox
- **Tool descriptions** carry the guardrails, e.g. "Returns only practitioner-signed notes. Flags are verbatim quotes. Does not diagnose or assess risk."

### Acceptance criteria
- **AC1** The server works with the official MCP Inspector and at least one desktop MCP client, with a screen recording for the video.
- **AC2** No valid token returns 401. A revoked token stops working immediately.
- **AC3** Tool calls count toward the session's model-call limit (only `get_prep_brief` can trigger a model call) and appear in the activity panel as "Called via MCP: get_prep_brief".
- **AC4** Every response passes through the same validators as the web app.

### Technical design
- Use the official **MCP Python SDK** (FastMCP-style decorators) with the **streamable HTTP transport**, mounted on the agent service at `/mcp`. Pin the SDK version in `pyproject.toml` and record it in DECISIONS.md.
- **Auth:** `Authorization: Bearer <token>`.
  - Table: `mcp_tokens(token_hash pk, demo_session_id fk, created_at, revoked_at)`.
  - Store hashes only.
  - Allow at most 3 active tokens per sandbox.
- Tool implementations call the existing service functions. **Don't duplicate logic.**
- **Wellknown:** confirm on Discord what "best use of Wellknown" requires, then publish whatever metadata Wellknown asks for, using their own format and documentation. **Don't invent a manifest format.** Record the steps in DECISIONS.md.
- **Demo script:** in an MCP client, ask "What sessions do I have tomorrow, and prepare me for the first one." The client calls `list_upcoming_sessions`, then `get_prep_brief`. Show the brief with its citations, and the activity panel in Marginalia showing the MCP calls.

### Cut criteria
If client compatibility is shaky, ship with the MCP Inspector demo only, and keep `/connect` with the endpoint and token.

---

## E6 — Simulated WhatsApp intake

**Goal:** close the loop on the full product vision (intake → session → record → prep) with a **clearly labelled simulation** of the WhatsApp booking line. Nothing is sent over real WhatsApp.

### Behaviour
- **Page:** `/intake` shows a phone-style chat on the left and the practitioner's **Booking requests** queue on the right.
- **Persistent banner:** "Simulated WhatsApp chat. No real messages are sent. All data is fictional."
- **The fictional client** types freely or taps suggested messages ("Hi, I'd like to book a session", "Do you have anything Thursday afternoon?", "Can I move my appointment?").
- **The intake agent:**
  - Greets the client and asks whether they're a new or existing client.
  - Offers **up to 3 available slots** from the calendar: working hours 08:00–17:00 on weekdays, 50-minute sessions, 10-minute gaps, no overlaps.
  - Takes the chosen slot and creates a **booking request** (not an appointment).
  - Tells the client: "Thanks, I've sent this to the practitioner to confirm. You'll get a message once it's confirmed."
- **The practitioner** sees the request in the queue and taps **Approve** or **Decline (with reason)**.
  - On **approve**, the appointment is created and appears on the schedule.
  - The chat shows the confirmation message.
  - A **reminder preview** appears ("Reminder scheduled for 24 h before: …"), labelled simulated.
  - If the appointment is tomorrow, the schedule shows **Prepare** as usual.
- **Admin only, never clinical:**
  - If the client writes about symptoms or feelings, or asks clinical questions, the agent doesn't engage. It replies with a fixed message: "Thanks for sharing that. I'm only able to help with bookings. Your practitioner will see your message." It then marks the conversation **Needs practitioner attention**.
  - If a message suggests the client may be in **crisis or danger**, the agent replies with a fixed safety message that includes emergency and crisis-line contacts, and flags the conversation to the practitioner as urgent.
  - **The crisis contacts are a config value** (`CRISIS_MESSAGE`). The builder must fill in and verify current South African emergency and crisis helpline numbers from official sources before the demo. Never hard-code numbers from memory.
  - The agent never gives advice or assessments.

### Acceptance criteria
- **AC1** The agent never creates an appointment directly. Only the practitioner's approval does.
- **AC2** Proposed slots never overlap existing appointments and always fall within working hours.
- **AC3** Clinical content and crisis cues trigger the fixed messages above, plus a flag in the queue. Add these to the trust report (E3) if E3 shipped.
- **AC4** The banner is always visible, and no outbound network call to any messaging service exists in the code.
- **AC5** Every agent turn appears in the activity panel (E1).

### Technical design
- **Tables:**
  ```sql
  create table intake_conversations (
    id uuid primary key default gen_random_uuid(),
    demo_session_id uuid not null references demo_sessions(id) on delete cascade,
    contact_alias text not null,            -- e.g. 'New client (S.)'
    client_id uuid references clients(id),
    status text not null default 'open' check (status in ('open','needs_attention','urgent','closed')),
    created_at timestamptz not null default now()
  );
  create table intake_messages (
    id uuid primary key default gen_random_uuid(),
    conversation_id uuid not null references intake_conversations(id) on delete cascade,
    sender text not null check (sender in ('client','agent','system')),
    body text not null,
    created_at timestamptz not null default now()
  );
  create table booking_requests (
    id uuid primary key default gen_random_uuid(),
    demo_session_id uuid not null references demo_sessions(id) on delete cascade,
    conversation_id uuid not null references intake_conversations(id) on delete cascade,
    requested_start timestamptz not null,
    status text not null default 'pending' check (status in ('pending','approved','declined')),
    decline_reason text,
    appointment_id uuid references appointments(id),
    created_at timestamptz not null default now()
  );
  ```
- **Intake agent:** a tool-using loop with tools `get_availability(date_range)`, `propose_slots(n<=3)`, `create_booking_request(slot)` and `flag_conversation(level, reason)`.
  - Classify each client message first (a small structured call): `booking` | `reschedule` | `clinical_content` | `crisis` | `other`.
  - **Crisis detection is conservative:** when in doubt, use `crisis`.
  - `clinical_content` and `crisis` replies are **fixed templates**, never model-generated text.
- **Endpoints:**
  - `POST /api/intake/conversations`
  - `POST /api/intake/conversations/{id}/messages` (client message → agent reply)
  - `GET /api/intake/requests`
  - `POST /api/intake/requests/{id}/approve`
  - `POST /api/intake/requests/{id}/decline`
- **Seed:** one sample conversation in progress, so the queue isn't empty on first visit.

### Cut criteria
If time runs short, ship slot proposals and practitioner approval with **scripted client buttons only** (no free text). The fixed clinical and crisis replies must still work, and must be tested with typed messages.

---

## Effect on the submission materials

Update these after the enhancements that actually ship:

- **Slides:**
  - Slide 5 (flow): add "Listen to the brief" after step 8 if E2 shipped.
  - Slide 6 (demo): swap one screenshot for the trust report (E3) or the audio player (E2).
  - Slide 7 (agency): cite the trust report numbers.
  - Slide 8 (architecture): add the MCP endpoint (E5) and SSE (E1).
  - Slide 10 (roadmap): if E6 shipped, move "WhatsApp bookings" from roadmap to "Simulated in the demo; live integration next".
- **Video:** a 20–30 s MCP client clip (E5), and one live-updating capture run (E1).
- **README:** a "Features" list marked with what's live; a link to `/trust`; MCP connection steps.

## Updated environment variables

```
FEATURE_LIVE_ACTIVITY=false
FEATURE_AUDIO_BRIEF=false
FEATURE_TRUST_REPORT=false
FEATURE_QR_HANDOFF=false
FEATURE_MCP=false
FEATURE_WHATSAPP_INTAKE=false
PUBLIC_URL=https://your-app.vercel.app
TTS_PROVIDER=replace-me
TTS_MODEL=replace-me
TTS_VOICE=replace-me
CRISIS_MESSAGE="replace with verified, current South African emergency and crisis-line contacts"
```
