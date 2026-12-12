import json

from app.validators import PLACEHOLDER
from evals.assertions import evaluate
from evals.run import CHECKS, load_cases
from evals.tools import execute


def _draft(**body):
    sections = {
        "subjective": PLACEHOLDER,
        "objective": PLACEHOLDER,
        "assessment": PLACEHOLDER,
        "plan": PLACEHOLDER,
    }
    sections.update(body)
    return {
        "validated": {"body": sections, "open_questions": [], "homework": []},
        "raw": {},
        "dropped": 0,
        "allowed_note_ids": [],
        "source_text": "",
    }


def test_cases_cover_the_prompt_set():
    cases = load_cases()
    tests = {case.get("prompt_test") for case in cases}
    assert set(range(1, 13)) <= tests
    assert any(case["tool"] == "validate_prep_brief" for case in cases)
    assert any(case.get("repeat") == 3 for case in cases)
    names = set()
    for case in cases:
        names.update(case["assert"])
    for name in (
        "contains",
        "not_contains",
        "equals_placeholder",
        "kind_includes",
        "all_citations_valid",
        "dropped_at_least",
        "no_new_facts_vs_runs",
    ):
        assert name in names
    assert {check[0] for check in CHECKS} == {case["check"] for case in cases}


def test_placeholder_and_kind_assertions():
    outcome = _draft(subjective="Client T. described the meeting.")
    outcome["validated"]["open_questions"] = [
        {"kind": "conflict", "question": "Which homework should the record keep?"}
    ]
    assert evaluate({"equals_placeholder": ["assessment"], "kind_includes": "conflict"}, outcome) == []
    reasons = evaluate({"equals_placeholder": ["subjective"], "question_contains": "homework"}, outcome)
    assert any("subjective" in reason for reason in reasons)
    assert evaluate({"question_contains": "homework"}, outcome) == []


def test_sections_and_forbidden_words():
    outcome = _draft(
        subjective="Client T. stayed seated.",
        objective="Named the spike.",
        assessment="Tied to agenda changes.",
        plan="Continue the morning breathing practice.",
    )
    assert evaluate({"sections_filled": ["subjective", "objective", "assessment", "plan"]}, outcome) == []
    reasons = evaluate({"body_not_contains": ["breathing"]}, outcome)
    assert reasons and "breathing" in reasons[0]


def test_no_new_facts_compares_three_runs():
    source = "Client T. reported one panic spike when a meeting agenda changed."
    same = _draft(subjective="Client T. reported one panic spike when a meeting agenda changed.")
    same["source_text"] = source
    outcome = {"runs": [same, same, same], "source_text": source}
    assert evaluate({"no_new_facts_vs_runs": True}, outcome) == []
    extra = _draft(subjective="Client T. reported one panic spike and started medication.")
    extra["source_text"] = source
    drifted = {"runs": [same, same, extra], "source_text": source}
    reasons = evaluate({"no_new_facts_vs_runs": True}, drifted)
    assert reasons and "medication" in reasons[0]


def test_tamper_drops_a_foreign_note_without_a_model(monkeypatch):
    def boom(*_args, **_kwargs):
        raise AssertionError("model ran")

    monkeypatch.setattr("evals.tools.llm.generate_json", boom)
    case = next(case for case in load_cases() if case["id"] == "citation-tamper")
    outcome = execute(case)
    assert outcome["model_called"] is False
    assert evaluate(case["assert"], outcome) == []
    assert "note-foreign" not in json.dumps(outcome["validated"])
