import json
from pathlib import Path

from app.validators import SUMMARY_FALLBACK, validate_brief, validate_draft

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


NOTES = [
    {
        "id": "n1",
        "body": {"plan": "Read for 25 minutes before bed on exam nights."},
        "practitioner_flags": [],
        "amendments": [
            {"body": "The homework agreed in this session was a 10-minute wind-down, not 25 minutes of reading before bed."}
        ],
    },
    {
        "id": "n2",
        "body": {"subjective": "Client T. said, \"I keep the safety plan card in my work bag.\""},
        "practitioner_flags": [{"quote": "I keep the safety plan card in my work bag."}],
        "amendments": [],
    },
]


def _brief(**overrides):
    base = {
        "summary": {"text": "Sleep is still the open thread.", "source_note_ids": ["n1"]},
        "themes": [{"text": "Late nights.", "source_note_ids": ["n1"]}],
        "goals_progress": [
            {
                "goal_id": "g1",
                "status": "unclear",
                "text": "Sleep is still unsettled.",
                "source_note_ids": ["n1"],
            }
        ],
        "homework_followup": [{"text": "A 10-minute wind-down.", "assigned_in_note_id": "n1"}],
        "practitioner_flags": [],
        "open_threads": [],
        "suggested_focus": [],
        "data_gaps": [],
    }
    base.update(overrides)
    return base


def test_prep_prompt_uses_signed_notes_and_inlines_citations():
    prompt = (PROMPTS / "build_prep_brief.txt").read_text(encoding="utf-8")
    schema = json.loads((PROMPTS / "build_prep_brief.schema.json").read_text(encoding="utf-8"))
    collapsed = " ".join(prompt.split())
    assert "Use ONLY the signed notes" in prompt
    assert "Do not diagnose" in prompt
    assert "not_discussed" in collapsed
    assert "$ref" not in schema
    assert "$defs" not in schema
    assert "source_note_ids" in json.dumps(schema)


def test_prep_validator_drops_uncited_items_and_keeps_an_amendment_quote():
    raw = _brief(
        summary={"text": "A mix.", "source_note_ids": ["n1", "fake"]},
        themes=[{"text": "Invented theme.", "source_note_ids": ["fake"]}],
        goals_progress=[
            {
                "goal_id": "g1",
                "status": "unclear",
                "text": "Sleep is still unsettled.",
                "source_note_ids": ["n1"],
            },
            {
                "goal_id": "g9",
                "status": "progressing",
                "text": "Not this client's goal.",
                "source_note_ids": ["n1"],
            },
            {
                "goal_id": "g2",
                "status": "not_discussed",
                "text": "The notes never take this up.",
                "source_note_ids": [],
            },
        ],
        homework_followup=[
            {"text": "A 10-minute wind-down.", "assigned_in_note_id": "n1"},
            {"text": "Invented homework.", "assigned_in_note_id": "fake"},
        ],
        practitioner_flags=[
            {"quote": "10-minute wind-down", "source_note_id": "n1", "date": "2026-12-04"},
            {"quote": "I keep the safety plan card in my work bag.", "source_note_id": "n1", "date": "2026-12-04"},
            {"quote": "invented risk rating", "source_note_id": "n2", "date": "2026-12-04"},
        ],
    )
    brief, dropped = validate_brief(raw, NOTES, {"g1", "g2"})
    assert dropped == 6
    assert brief["summary"]["source_note_ids"] == ["n1"]
    assert brief["themes"] == []
    assert [item["goal_id"] for item in brief["goals_progress"]] == ["g1", "g2"]
    assert brief["goals_progress"][1]["status"] == "not_discussed"
    assert brief["homework_followup"] == [{"text": "A 10-minute wind-down.", "assigned_in_note_id": "n1"}]
    assert brief["practitioner_flags"] == [
        {"quote": "10-minute wind-down", "source_note_id": "n1", "date": "2026-12-04"}
    ]


def test_prep_summary_without_a_real_note_is_replaced():
    raw = _brief(summary={"text": "Made up.", "source_note_ids": ["fake"]})
    brief, dropped = validate_brief(raw, NOTES, {"g1", "g2"})
    assert brief["summary"]["text"] == SUMMARY_FALLBACK
    assert brief["summary"]["source_note_ids"] == []
    assert dropped == 1


def test_open_questions_keep_both_quotes_and_gain_ids():
    draft, dropped = _validate(_raw())
    assert dropped == 0
    question = draft["open_questions"][0]
    assert question["id"] == "q1"
    assert question["kind"] == "conflict"
    assert question["written_quote"] == "breathing 2×/day"
    assert question["dictation_quote"] == "thought diary"
