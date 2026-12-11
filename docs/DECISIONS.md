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
