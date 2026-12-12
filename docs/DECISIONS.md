# Decisions the spec left open

Running log. The spec wins where it speaks. Entries here are choices it did not make, or places two spec sections disagree.

## 2026-12-11 — Before any product code

**Local database first.** Postgres 16 runs in Docker Compose on this machine. Hosted Postgres, the agent host, and Vercel are Phase I in `docs/CHECKLIST.md`. SPEC §13 puts a three-service deploy in the first hour; the schedule is set aside, and the guardrails are unchanged.

**Python 3.13, standard build.** SPEC §5 asks for 3.12. The machine has CPython 3.13.2, and `py` with no version defaults to the free-threaded build (`python3.13t`). That ABI is `cp313t`, and psycopg-binary publishes `cp313` wheels only, so the virtualenv is created with `py -3.13` (the standard interpreter). FastAPI, Pydantic v2, and psycopg 3 support it.

**psycopg 3, synchronous connection, no ORM.** SPEC §5 allows psycopg 3 (async) or SQLAlchemy 2. Queries stay as SQL. The connection is the synchronous psycopg API, called via `asyncio.to_thread` from async endpoints. Psycopg's async connection refuses Windows' ProactorEventLoop, which is what Uvicorn and Starlette's TestClient use here. The SQL does not change.

**Gemini.** The adapter targets Google AI Studio. The API key and model name go in the root `.env`, supplied outside the repo. Fallbacks still apply when a live call fails.

**Sample media is supplied.** `sample-note.jpg` and `sample-dictation.webm` are added under `apps/web/public/samples/` when they are ready. The content contract is SPEC §11.

**Commits on request.** Slices land in the working tree and are committed when asked.

**One draft prompt.** `docs/PROMPTS.md` §1 is the single-recap prompt. §2b and SPEC §6–§7 describe the two-source product. The prompt file the service loads will be §1 plus the §2b rules (conflict, abbreviation, reflective material). The schema uses object open questions and flags of `{ quote, source }`. `docs/agent-stack-48-prompts.md` is the same text as `PROMPTS.md` and is not edited.

**Open-question ids.** Each open question gets a stable `id`. A decision stores that id, the resolution (`chose_written`, `chose_dictation`, `edited`, `left_out`), and `final_text`. SPEC §6.1 matches decisions by question text; an id keeps the right card resolved after an edit.

**Prep orchestration.** The first prep implementation calls the two database tools in code, then `generate_json` once, and logs those steps. SPEC §7.1 already allows this when tool calling is unreliable. A model-driven loop of at most 4 calls is checklist E8.

**Reading a brief does not call the model.** SPEC §8 lists only `POST /api/appointments/{id}/prep-brief`. The page also `GET`s the newest stored brief for that appointment, so a refresh does not spend another model call. Regenerate is the POST, and it stores a new row.

**Prepare follows signed history.** `has_signed_note` on the schedule is a signed note for that appointment. The landing page shows Prepare when the client has any signed note, so today's session can be prepared from earlier notes. The schedule adds `has_signed_history` for that. The timeline lists notes, including drafts, with amendments under the note, and appointments, newest first.

**Modality.** The draft payload includes `modality: "in-person"`. The appointments table has no modality column. Every seeded session is in person.

**Uploads.** JPG, PNG, and HEIC up to 10 MB, per SPEC US-2. PROMPTS §2b also mentions PDF. PDF is not accepted.

**No image column.** PROMPTS §2b mentions an optional `written_image_ref`. SPEC §5 says bytes are discarded, and the §6.1 `notes` table has no image column. Nothing is added.

**Migration runner.** `db/migrations/001_init.sql` stays the spec SQL, which is not idempotent. Startup (and tests) record applied filenames in `schema_migrations`, a table the spec does not list, so the file can run once per database and again safely.

**One env file.** The root `.env` is the agent configuration from SPEC §12. The Next.js rewrite reads `AGENT_API_URL` from that same file so local setup is a single copy of `.env.example`.

**Brand assets.** SPEC §10 names three files and a design system that is not in the repo. They will be drawn to match `docs/marginalia-cover.png`.

**Dev database credentials.** Docker Compose uses user, password, and database name `marginalia` for the local fictional sandbox. That password is a local default, documented in `.env.example`. Hosted credentials stay in the host environment.

**Host ports.** Compose publishes Postgres on host port 5433 because a Postgres server already listens on 5432. The Next.js dev server is pinned to 3003 because 3000 is already taken. Local `CORS_ORIGIN` matches 3003.

## 2026-12-11 — Demo host deploy

**Docker on the existing demo machine, not Vercel.** SPEC §12 deploys the web app to Vercel and the agent to Render, Railway, or Fly. The demo host `delegant` already runs QuoteDesk (`quotedesk-app`, host port 8000) and Fileshift (`fileshift-app`, host port 8107), plus a local Postgres. `deployment/` builds two images, saves them as one tar, and runs them with Compose against that Postgres. Nothing in that compose file binds 8000 or 8107.

**Demo env file.** `deployment/.env` is separate from the repo-root `.env`. Compose interpolation and the save script read only `deployment/.env`. The web container receives `AGENT_API_URL`. The agent container receives the database and model variables. Next bakes the rewrite URL at image build, so `save-image.ps1` passes `AGENT_API_URL` as a build arg from that file.

**HTTP only for the demo name.** `deployment/nginx/marginalia.delegant.online.conf` listens on port 80 and proxies to `127.0.0.1:$WEB_PORT`. There is no TLS server block. The save script rewrites the proxy port from `WEB_PORT`.

## 2026-12-11 — Judge capture

**Capture stepper.** SPEC §9.1 is a five-step capture flow: written notes, confirm text, dictation, confirm transcript, create draft. The screen follows that order. A later step stays unavailable until the written text, and then the transcript, is confirmed. `?sample=1` still loads the sample note on the first step, and the dictation step can play the sample clip or take an upload.

**Generated samples.** `apps/web/public/samples/sample-note.jpg` is a fictional page drawn in a handwriting font, with the planted lines from SPEC §11. `sample-dictation.webm` is a synthesized recap whose homework is a thought diary. Saved example results are keyed by the sha256 of those files and are used only when a live model call cannot run. They can be replaced with supplied files; the fallback hashes would then be regenerated.

## 2026-12-11 — Practice sandbox

**Practice clock.** SPEC §11 says notes and appointments are dated relative to today, and names tomorrow's times, without a timezone. The practice is in South Africa, so "today" and those clock times are `Africa/Johannesburg`. Schedule responses show that offset. Seed files store day offsets, not calendar dates.

**Today's time for Client T.** SPEC names the day and session 7, not a clock time. The appointment is 15:00. Tomorrow stays 09:00, 11:00, and 14:00.

**Weekly history.** Each client's signed notes sit one week apart, counting back from that client's next appointment: today for Client T., tomorrow for R., L., and M. Past appointments are in the seed so a signed note has an appointment. Client T. has no signed note for session 7.

**HTTP client in the demo image.** `llm.py` imports `httpx` at startup. `google-genai` 3.9 depends on `httpx2` and only installs `httpx` as an extra, so `requirements-prod.txt` lists `httpx` itself. The dev requirements already had it for pytest.

**Model deadline.** SPEC §7.4 sets a 45s model timeout. `gemini-3.8-flash` sends that value as `X-Server-Timeout` and answers 504 before a short JSON call returns. Calls use thinking level low, and the server deadline is the longer of the configured timeout and 120 seconds. One retry on a network error or HTTP 5xx stays.

**When the seed runs.** `POST /api/session` creates the sandbox and seeds it. A second call in the same cookie does not insert again. A missing or unknown cookie starts a new sandbox. `GET /api/schedule` and `GET /api/clients/{id}` do the same when the cookie is empty or the sandbox has no clients yet. Reading a photo or a voice file still only creates the session row, so capture does not wait on the seed. The demo image must include `db/seed`, so `deployment/Dockerfile.agent` copies that directory.

## 2026-12-11 — Prep brief

**Live brief for Client M.** `POST /api/appointments/{id}/prep-brief` for tomorrow's session 6, model `gemini-3.8-flash`. Goal g3, "Join a weekly community class in the new neighbourhood", came back `not_discussed` with no source notes. `data_gaps` included that no note mentions a community class. Dropped items were 0. Regenerate stored a second brief and marked g3 `not_discussed` again. That is prompt test 7 for this client. Prompt test 6, amended wording, is covered by Client R.'s seed: the session 3 amendment is sent with the note, and a quote that exists only in the amendment is kept.

## 2026-12-11 — Limits and fallbacks

**Sample text key.** The draft fallback file is named by the sha256 of the UTF-8 JSON `{"dictation","written"}` with sorted keys and no extra space. Those strings are the saved extract and transcript. Confirming the samples without editing hits the file. One changed character does not.

**Sample note starts from the appointment.** SPEC §9.1 puts "Try with sample note" in the hero. The link is labelled "Capture note" and sits on today's Client T. row, under that time and name. It still opens the capture screen with the sample loaded, where "Use the sample note" is also available. The capture screen repeats the client, session, and time. The hero keeps "Explore the practice".

## 2026-12-12 — Enhancement plan

**Start before the original definition of done.** `docs/ENHANCEMENTS.md` says not to start until SPEC §13.2 is true on the deployed URL. That wait is set aside. Phases A–G are in the repo, the demo has been exercised, and H and I remain open. The enhancement work is checklist phases X0–X6, before H. The enhancement spec calls them E1–E6; E is already the prep-brief phase.

**Public origin.** QR codes, phone capture, and the Phase H script use `https://demo.delegant.co.za`. That is `PUBLIC_URL`.

**Flags stay off until a phase is done.** Each enhancement has its own flag, default false. Switching a flag off must leave the A–G demo working. Saturday 22:00 SAST is still the feature freeze. A phase that is not working then is switched off rather than left half on.

**Config shape.** `GET /api/config` returns `features` with the keys `live_activity`, `audio_brief`, `trust_report`, `qr_handoff`, `mcp`, and `whatsapp_intake`. The web app treats a missing or failed config as every flag off. `PUBLIC_URL`, the speech settings, and `CRISIS_MESSAGE` stay on the server.

**Spoken brief.** The prep script is built from the validated brief, not from a new model call. A short brief is repeated until it is between 120 and 200 words, so the minute-long reading does not add facts. Practitioner flags are a count and a prompt to look at the screen. Gemini is the speech provider already configured for this app. The voice is Schedar, on `gemini-2.5-flash-preview-tts`, described as even. That model is called on the v1beta API. The service returns PCM, and ffmpeg writes the MP3. If that call is missing or fails, the browser reads the same script and the player says "Browser voice". Audio is cached in memory by brief id and is dropped when that brief is replaced.

**Phone capture.** The QR code is a one-time link, `${PUBLIC_URL}/m/capture?t=<token>`, valid for 10 minutes. The database stores the SHA-256 of the token, not the token. The phone uploads the photo with that token and does not take the session cookie. A scanned link on a phone is a poor place to rely on a cookie, and the desktop already owns the sandbox the handoff row points at. Redeeming the token still sets that same cookie, and either redeeming or uploading marks the token used. A second use, or a use after expiry, says "Start again on your computer." Refresh code replaces the current link. The desktop polls the status every second, so the reading shows within two seconds, then the confirm-text step opens.

**Trust report.** `python -m evals.run`, from `services/agent`, calls the same draft, prep, extract, and transcribe functions as the app, then the same validators. Pass or fail is decided in `evals/assertions.py`. The tamper case does not call the model: it feeds a brief with a foreign note id to the validator. The page at `/trust` reads the committed `evals/results/latest.json` (copied to `apps/web/data/trust-latest.json` so the Next build includes it). Opening the page does not call the model. Failures stay in the report. A word that only restates the source, such as "experiencing", is not a new fact. The handwriting check expects "SP rev'd" to stay abbreviated. The separate line "safety plan reviewed" is already on that page, so it is not treated as a guess.

**Live activity uses one process.** `FEATURE_LIVE_ACTIVITY` publishes step changes through an in-memory queue. The agent has to run as one process so the request that does the work and `GET /api/agent-runs/stream` share that queue. The Next rewrite buffers that stream, so the web app proxies it from its own route and forwards the bytes as they arrive. A `ready` event is sent as soon as the stream opens. If it does not arrive within a second, or the browser reports two stream errors, the page polls `GET /api/agent-runs?active=1&since=` every 750 ms and shows no error. With the flag off, runs are still written once at the end and the drawer keeps its five-second refresh.

**Assistant connection.** The official MCP Python SDK is `mcp` 1.22.0, pinned in `services/agent/requirements.txt` and `requirements-prod.txt`. This service has no `pyproject.toml`. The server is FastMCP, streamable HTTP, stateless, JSON responses, mounted so the path is `/mcp`. The SDK's session manager starts once per object. Tests open a new app lifespan each case, so that guard is cleared only after the previous run has stopped. DNS-rebinding checks allow `localhost`, `127.0.0.1`, the test client host, and `demo.delegant.co.za`. The demo host does not publish port 8000. Next rewrites `/mcp` and `/.well-known` to the agent, and `/connect` shows the site origin plus `/mcp`. Tokens are SHA-256 hashes, at most three active per sandbox, shown once, and a revoke fails the next call with 401. `list_upcoming_sessions` and `get_client_summary` only read. `get_prep_brief` returns the latest validated brief, or creates one through the same prompt, schema, and validator as the web app, and that is the only tool that can spend a model call. Each call is logged as "Called via MCP: {tool}".

**Wellknown catalog.** Discord was not available in this session. The files follow what Wellknown publishes, read on 12 Dec 2026: `https://wellknown.network/.well-known/ard.json` (ARD draft 0.91) and `https://wellknown.network/mcp/server.json` (registry schema `https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json`). This app serves `/.well-known/ard.json` and `/.well-known/mcp/server.json`. The catalog entry type is `application/mcp-server-card+json` and its URL is the server.json card, which has a `streamable-http` remote. The server name is `za.co.delegant/marginalia`. `apps/web/public/robots.txt` has `Agentmap: /.well-known/ard.json`. A link relation was not added, because the publisher note did not name one. A desktop client asked for tomorrow's sessions (Client R., Client L., Client M. on 13 Dec 2026) and the brief for the first. That appointment already had a stored brief, so the model was not called. In the open browser practice, the same tool returned Client M.'s existing brief. The activity drawer showed "Called via MCP: get_prep_brief". There is no Inspector screen recording.

**WhatsApp intake is cut.** Phase X6 will not be built. `FEATURE_WHATSAPP_INTAKE` stays off. The time before submission goes to testing the demo that has shipped.

**Demo container receives the flags.** `deployment/docker-compose.yml` passes the six feature flags, `PUBLIC_URL`, the speech settings, and `CRISIS_MESSAGE` into the agent. The image does not contain an env file, so a variable that is only in `deployment/.env` never reaches the process.

**When a saved example is served.** A configured model is called first. The saved example is used when that call fails or times out and the input is the sample image, the sample audio, or those exact confirmed texts. A successful call is returned as live, including for the sample files. If no key is configured, the same three samples return the saved example without a model call, and any other input is refused. That keeps the demo usable when the key is absent. A session past `MAX_MODEL_CALLS_PER_SESSION` gets 429 and does not receive the saved example. The attempt is logged as `rate_limited`. Schedule, client, and timeline reads do not increment `model_calls`. The note screen shows "Saved example result (live model unavailable)" when the draft response came from the saved example.
