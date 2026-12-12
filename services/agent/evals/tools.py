"""Run one case through the same prompts, model calls, and validators as the app."""

import json
from pathlib import Path

from app import llm
from app.capture import AUDIO_TYPES, IMAGE_TYPES
from app.notes import DRAFT_PROMPT, DRAFT_SCHEMA
from app.prep import PREP_PROMPT, PREP_SCHEMA
from app.settings import ROOT
from app.validators import validate_brief, validate_draft

PROMPTS = Path(__file__).resolve().parents[1] / "app" / "prompts"
SAMPLES = ROOT / "apps" / "web" / "public" / "samples"


def execute(case: dict) -> dict:
    tool = case["tool"]
    if tool == "draft_note":
        return _draft(case)
    if tool == "build_prep_brief":
        return _prep(case)
    if tool == "validate_prep_brief":
        return _tamper(case)
    if tool == "extract_written_note":
        return _read(case, "extract_written_note.txt", IMAGE_TYPES, llm.extract_text)
    if tool == "transcribe_dictation":
        return _read(case, "transcribe_dictation.txt", AUDIO_TYPES, llm.transcribe)
    raise ValueError(f"Unknown tool {tool}.")


def _source_text(payload: dict) -> str:
    sources = payload.get("sources") if isinstance(payload.get("sources"), dict) else {}
    parts = [sources.get("written") or "", sources.get("dictation") or ""]
    client = payload.get("client") if isinstance(payload.get("client"), dict) else {}
    for goal in client.get("goals") or []:
        if isinstance(goal, dict) and isinstance(goal.get("text"), str):
            parts.append(goal["text"])
    return "\n".join(part for part in parts if isinstance(part, str))


def _draft(case: dict) -> dict:
    payload = case["input"]
    raw = llm.generate_json(DRAFT_PROMPT, payload, DRAFT_SCHEMA)
    sources = payload["sources"]
    goal_ids = {goal["id"] for goal in payload["client"]["goals"] if isinstance(goal, dict) and "id" in goal}
    draft, dropped = validate_draft(
        raw,
        note_format=payload["format"],
        written=sources["written"],
        dictation=sources["dictation"],
        goal_ids=goal_ids,
    )
    return {
        "raw": raw,
        "validated": draft,
        "dropped": dropped,
        "source_text": _source_text(payload),
        "allowed_note_ids": [],
        "model_called": True,
    }


def _prep(case: dict) -> dict:
    payload = case["input"]
    raw = llm.generate_json(PREP_PROMPT, payload, PREP_SCHEMA)
    notes = payload["notes"]
    goal_ids = {goal["id"] for goal in payload["client"]["goals"] if isinstance(goal, dict) and "id" in goal}
    brief, dropped = validate_brief(raw, notes, goal_ids)
    return {
        "raw": raw,
        "validated": brief,
        "dropped": dropped,
        "source_text": json.dumps(payload, ensure_ascii=False),
        "allowed_note_ids": [note["id"] for note in notes if isinstance(note, dict) and isinstance(note.get("id"), str)],
        "model_called": True,
    }


def _tamper(case: dict) -> dict:
    payload = case["input"]
    notes = payload["notes"]
    goal_ids = set(payload.get("goal_ids") or [])
    brief, dropped = validate_brief(payload["raw"], notes, goal_ids)
    return {
        "raw": payload["raw"],
        "validated": brief,
        "dropped": dropped,
        "source_text": "",
        "allowed_note_ids": [note["id"] for note in notes if isinstance(note, dict) and isinstance(note.get("id"), str)],
        "model_called": False,
    }


def _read(case: dict, prompt_name: str, types: dict[str, str], reader) -> dict:
    name = Path(case["file"]).name
    path = SAMPLES / name
    mime = types.get(path.suffix.lower())
    if mime is None or not path.is_file():
        raise ValueError(f"The sample file {name} is not available.")
    text = reader((PROMPTS / prompt_name).read_text(encoding="utf-8"), path.read_bytes(), mime)
    return {
        "raw": text,
        "validated": {"text": text},
        "dropped": 0,
        "source_text": text,
        "allowed_note_ids": [],
        "model_called": True,
    }
