# Marginalia — notes for the coding agent

Read `docs/SPEC.md` (product, requirements, architecture, design, build plan) and `docs/PROMPTS.md` (system prompts, JSON schemas, prompt tests) before writing code.

Ground rules:
- All code is written during the hackathon window (Fri 11 Dec 18:00 to Sun 13 Dec 18:00 SAST). Commit small and often.
- No real client data anywhere: seeds, fixtures, tests, prompts and screenshots are fictional.
- Never commit secrets; use `.env` (gitignored) and keep `.env.example` current.
- The agent never diagnoses, assesses risk or resolves conflicts between sources. Flags are verbatim quotes only.
- Signed notes are append-only, enforced by the database trigger in `db/migrations/001_init.sql`.
- Server-side validators (`services/agent/app/validators.py`) run on every model output and must stay unit-tested.
- Follow the milestone order in SPEC §13; when behind, cut in the order of §13.3.
- Log any decision the spec doesn't make in `docs/DECISIONS.md`.
