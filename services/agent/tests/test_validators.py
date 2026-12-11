import json
from pathlib import Path

from app.validators import validate_draft

PROMPTS = Path(__file__).resolve().parents[1] / "app" / "prompts"
WRITTEN = "hw: breathing 2×/day\nsafety plan reviewed, no change"
DICTATION = "Homework for this week is a thought diary."
GOALS = {"g1", "g2"}


def _raw(**overrides):
    base = {
        "format": "SOAP",
        "sections": {
            "subjective": "Client T. reported panic when the agenda shifts.",
            "objective": "Spike count was discussed.",
            "assessment": "Work continues on noticing the spike.",
            "plan": "Homework was left for the practitioner to choose.",
        },
        "homework": [{"text": "Choose one homework task."}],
        "goals_touched": ["g1"],
        "practitioner_flags": [
            {"quote": "safety plan reviewed, no change", "source": "written"}
        ],
        "open_questions": [
            {
                "kind": "conflict",
                "question": "Which homework goes in the record?",
                "written_quote": "breathing 2×/day",
                "dictation_quote": "thought diary",
            }
        ],
    }
    base.update(overrides)
    return base


def _validate(raw, note_format="SOAP"):
    return validate_draft(
        raw,
        note_format=note_format,
        written=WRITTEN,
        dictation=DICTATION,
        goal_ids=GOALS,
    )


def test_prompt_and_schema_are_inlined():
    prompt = (PROMPTS / "draft_note.txt").read_text(encoding="utf-8")
    schema = json.loads((PROMPTS / "draft_note.schema.json").read_text(encoding="utf-8"))
    assert "WRITTEN" in prompt and "DICTATION" in prompt
    assert "do not choose" in " ".join(prompt.lower().split())
    assert "reflective" in prompt
    assert "abbreviation" in prompt.lower()
    blob = json.dumps(schema)
    assert "$ref" not in blob
    assert "$defs" not in blob
    kinds = schema["properties"]["open_questions"]["items"]["properties"]["kind"]["enum"]
    assert kinds == ["conflict", "abbreviation", "reflective", "missing"]
    source = schema["properties"]["practitioner_flags"]["items"]["properties"]["source"]["enum"]
    assert source == ["written", "dictation"]


def test_valid_flag_is_kept_and_a_fake_quote_is_dropped():
    raw = _raw(
        practitioner_flags=[
            {"quote": "safety plan reviewed, no change", "source": "written"},
            {"quote": "this quote was invented", "source": "dictation"},
        ]
    )
    draft, dropped = _validate(raw)
    assert dropped == 1
    assert draft["practitioner_flags"] == [
        {"quote": "safety plan reviewed, no change", "source": "written"}
    ]


def test_quote_is_checked_against_the_named_source():
    raw = _raw(
        practitioner_flags=[
            {"quote": "thought diary", "source": "written"},
            {"quote": "safety  plan   reviewed, no change", "source": "written"},
        ]
    )
    draft, dropped = _validate(raw)
    assert dropped == 1
    assert draft["practitioner_flags"][0]["source"] == "written"
    assert "safety" in draft["practitioner_flags"][0]["quote"]


def test_unknown_goal_is_dropped_and_sections_are_normalised():
    raw = _raw(
        sections={"subjective": "Client T. reported a spike.", "extra": "nope"},
        goals_touched=["g1", "g9", "g1"],
    )
    draft, dropped = _validate(raw)
    assert dropped == 2
    assert draft["goals_touched"] == ["g1"]
    assert draft["body"]["objective"] == "[Practitioner to complete]"
    assert draft["body"]["assessment"] == "[Practitioner to complete]"
    assert draft["body"]["plan"] == "[Practitioner to complete]"
    assert "extra" not in draft["body"]
    assert set(draft["body"]) == {"subjective", "objective", "assessment", "plan"}


def test_dap_drops_soap_only_keys_and_fills_data():
    raw = _raw(sections={"subjective": "Kept by mistake.", "plan": "One plan line."})
    draft, dropped = _validate(raw, note_format="DAP")
    assert dropped == 1
    assert set(draft["body"]) == {"data", "assessment", "plan"}
    assert draft["body"]["data"] == "[Practitioner to complete]"
    assert draft["body"]["plan"] == "One plan line."


def test_open_questions_keep_both_quotes_and_gain_ids():
    draft, dropped = _validate(_raw())
    assert dropped == 0
    question = draft["open_questions"][0]
    assert question["id"] == "q1"
    assert question["kind"] == "conflict"
    assert question["written_quote"] == "breathing 2×/day"
    assert question["dictation_quote"] == "thought diary"
