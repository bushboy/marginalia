# Marginalia

Your words, kept. An agent for a solo psychology practice: handwritten session notes and a dictated recap become a draft the practitioner edits and signs. Signed notes are append-only. A prep brief before the next session cites those notes.

This tree is the hackathon build. The product path is still being assembled. Local setup below is enough to run the agent and the web shell.

## Local setup

1. Copy `.env.example` to `.env`. For Gemini, set `LLM_API_KEY` and `LLM_MODEL` (one model with vision, audio, and JSON schema).
2. Start Postgres: `docker compose up -d`.
3. Agent, from `services/agent` with its virtualenv. Use the standard Python 3.13 install (`py -3.13`), not the free-threaded `py -3.13t` build. Native wheels such as psycopg do not publish free-threaded tags.

```
py -3.13 -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\uvicorn app.main:app --reload --port 8000
```

4. Web:

```
cd apps/web
npm install
npm run dev
```

Open http://localhost:3003. The dev server is pinned to 3003 because port 3000 is already in use on this machine. The page calls `/api/health`, which Next.js proxies to the agent.

The local database is published on port **5433** (this machine already has Postgres on 5432). User, password, and database name are all `marginalia`. It holds fictional demo data only.

## Guardrails

The agent does not diagnose, assess risk, or choose between conflicting sources. Flags are verbatim quotes. The practitioner confirms extracted text and the transcript before a draft is created, and signs the note. Signed notes and amendments cannot be updated or deleted; the database trigger enforces that. Images and audio are not stored after processing.
