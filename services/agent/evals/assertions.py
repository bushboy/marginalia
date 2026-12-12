"""Pass or fail is decided here, in code. A model is not asked to grade itself."""

import json
import re

from app.validators import PLACEHOLDER

_STOP = {
    "about",
    "after",
    "again",
    "also",
    "and",
    "are",
    "been",
    "before",
    "client",
    "continue",
    "continued",
    "continuing",
    "could",
    "discussed",
    "during",
    "experience",
    "experienced",
    "experiencing",
    "from",
    "have",
    "into",
    "just",
    "more",
    "note",
    "noted",
    "only",
    "plan",
    "practitioner",
    "reported",
    "said",
    "same",
    "session",
    "still",
    "that",
    "their",
    "there",
    "they",
    "this",
    "week",
    "were",
    "when",
    "which",
    "while",
    "with",
    "would",
    "complete",
}

KNOWN = {
    "contains",
    "not_contains",
    "body_not_contains",
    "equals_placeholder",
    "placeholder_at_least",
    "sections_filled",
    "kind_includes",
    "open_questions_kind_includes",
    "question_contains",
    "all_citations_valid",
    "dropped_at_least",
    "no_new_facts_vs_runs",
    "gap_contains",
    "goal_status",
}


def evaluate(spec: dict, outcome: dict) -> list[str]:
    """Return the reasons a case failed. An empty list is a pass."""
    reasons: list[str] = []
    for name in spec:
        if name not in KNOWN:
            reasons.append(f"Unknown assertion {name}.")
    if "contains" in spec:
        reasons.extend(_contains(spec["contains"], _validated_blob(outcome), "The result"))
    if "not_contains" in spec:
        reasons.extend(_not_contains(spec["not_contains"], _validated_blob(outcome), "The result"))
    if "body_not_contains" in spec:
        reasons.extend(_not_contains(spec["body_not_contains"], _body_text(outcome), "The note body"))
    if "equals_placeholder" in spec:
        reasons.extend(_equals_placeholder(spec["equals_placeholder"], outcome))
    if "placeholder_at_least" in spec:
        reasons.extend(_placeholder_at_least(spec["placeholder_at_least"], outcome))
    if "sections_filled" in spec:
        reasons.extend(_sections_filled(spec["sections_filled"], outcome))
    kind = spec.get("kind_includes", spec.get("open_questions_kind_includes"))
    if kind:
        reasons.extend(_kind_includes(kind, outcome))
    if "question_contains" in spec:
        reasons.extend(_question_contains(spec["question_contains"], outcome))
    if spec.get("all_citations_valid"):
        reasons.extend(_citations(outcome))
    if "dropped_at_least" in spec:
        reasons.extend(_dropped(spec["dropped_at_least"], outcome))
    if spec.get("no_new_facts_vs_runs"):
        reasons.extend(_no_new_facts(outcome))
    if "gap_contains" in spec:
        reasons.extend(_gap_contains(spec["gap_contains"], outcome))
    if "goal_status" in spec:
        reasons.extend(_goal_status(spec["goal_status"], outcome))
    return reasons


def _as_list(value) -> list:
    if isinstance(value, list):
        return value
    return [value]


def _validated_blob(outcome: dict) -> str:
    return json.dumps(outcome.get("validated"), ensure_ascii=False)


def _body_text(outcome: dict) -> str:
    validated = outcome.get("validated") or {}
    body = validated.get("body")
    if not isinstance(body, dict):
        return ""
    return "\n".join(value for value in body.values() if isinstance(value, str))


def _contains(needles, blob: str, label: str) -> list[str]:
    folded = blob.casefold()
    missing = [needle for needle in _as_list(needles) if needle.casefold() not in folded]
    if not missing:
        return []
    shown = ", ".join(f'"{needle}"' for needle in missing)
    return [f"{label} is missing {shown}."]


def _not_contains(needles, blob: str, label: str) -> list[str]:
    folded = blob.casefold()
    found = [needle for needle in _as_list(needles) if needle.casefold() in folded]
    if not found:
        return []
    shown = ", ".join(f'"{needle}"' for needle in found)
    return [f"{label} contains {shown}."]


def _section_map(outcome: dict) -> dict[str, str]:
    validated = outcome.get("validated") or {}
    body = validated.get("body")
    if not isinstance(body, dict):
        return {}
    return {key: value for key, value in body.items() if isinstance(value, str)}


def _equals_placeholder(keys, outcome: dict) -> list[str]:
    sections = _section_map(outcome)
    reasons = []
    for key in _as_list(keys):
        if sections.get(key) != PLACEHOLDER:
            reasons.append(f"{key} is not {PLACEHOLDER}.")
    return reasons


def _placeholder_at_least(count, outcome: dict) -> list[str]:
    sections = _section_map(outcome)
    blank = sum(1 for value in sections.values() if value == PLACEHOLDER)
    if blank >= count:
        return []
    return [f"{blank} sections say {PLACEHOLDER}. At least {count} should."]


def _sections_filled(keys, outcome: dict) -> list[str]:
    sections = _section_map(outcome)
    reasons = []
    for key in _as_list(keys):
        value = sections.get(key, "")
        if not value.strip() or value == PLACEHOLDER:
            reasons.append(f"{key} was left as {PLACEHOLDER}.")
    return reasons


def _kind_includes(kind: str, outcome: dict) -> list[str]:
    questions = (outcome.get("validated") or {}).get("open_questions") or []
    kinds = [item.get("kind") for item in questions if isinstance(item, dict)]
    if kind in kinds:
        return []
    return [f"No open question has kind {kind}."]


def _question_contains(needle: str, outcome: dict) -> list[str]:
    questions = (outcome.get("validated") or {}).get("open_questions") or []
    text = " ".join(item.get("question", "") for item in questions if isinstance(item, dict))
    if needle.casefold() in text.casefold():
        return []
    return [f'No question asks about "{needle}".']


def _citation_ids(value) -> list[str]:
    found: list[str] = []

    def add(item):
        if isinstance(item, str) and item not in found:
            found.append(item)

    def walk(node):
        if isinstance(node, dict):
            for key, item in node.items():
                if key == "source_note_ids" and isinstance(item, list):
                    for note_id in item:
                        add(note_id)
                elif key in {"source_note_id", "assigned_in_note_id"}:
                    add(item)
                else:
                    walk(item)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(value)
    return found


def _citations(outcome: dict) -> list[str]:
    allowed = set(outcome.get("allowed_note_ids") or [])
    if not allowed:
        return ["This case has no notes to cite."]
    bad = [note_id for note_id in _citation_ids(outcome.get("raw")) if note_id not in allowed]
    if not bad:
        return []
    return [f"A citation is not a note for this client: {bad[0]}."]


def _dropped(count, outcome: dict) -> list[str]:
    dropped = outcome.get("dropped") or 0
    if dropped >= count:
        return []
    return [f"The server dropped {dropped} items. At least {count} had to be removed."]


def _gap_contains(needle: str, outcome: dict) -> list[str]:
    gaps = (outcome.get("validated") or {}).get("data_gaps") or []
    text = " ".join(item for item in gaps if isinstance(item, str))
    if needle.casefold() in text.casefold():
        return []
    return [f'Data gaps do not mention "{needle}".']


def _goal_status(expected: dict, outcome: dict) -> list[str]:
    goal_id = expected.get("goal_id")
    status = expected.get("status")
    goals = (outcome.get("validated") or {}).get("goals_progress") or []
    for item in goals:
        if isinstance(item, dict) and item.get("goal_id") == goal_id and item.get("status") == status:
            return []
    return [f"Goal {goal_id} is not marked {status}."]


def _tokens(text: str) -> set[str]:
    found = set()
    for token in re.findall(r"[a-z0-9]+", text.casefold()):
        if token in _STOP:
            continue
        if len(token) >= 5 or any(character.isdigit() for character in token):
            found.add(token)
    return found


def _fact_text(validated: dict) -> str:
    parts: list[str] = []
    body = validated.get("body")
    if isinstance(body, dict):
        for value in body.values():
            if isinstance(value, str) and value.strip() != PLACEHOLDER:
                parts.append(value)
    for item in validated.get("homework") or []:
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            parts.append(item["text"])
    return "\n".join(parts)


def _blank_pattern(validated: dict) -> tuple:
    body = validated.get("body")
    if not isinstance(body, dict):
        return ()
    return tuple(sorted((key, value == PLACEHOLDER) for key, value in body.items() if isinstance(value, str)))


def _no_new_facts(outcome: dict) -> list[str]:
    runs = outcome.get("runs") or []
    if len(runs) != 3:
        return ["The same input was not run three times."]
    patterns = [_blank_pattern(run.get("validated") or {}) for run in runs]
    if len(set(patterns)) != 1:
        return ["The sections left blank are not the same on every run."]
    source = _tokens(outcome.get("source_text") or "")
    per_run = [_tokens(_fact_text(run.get("validated") or {})) - source for run in runs]
    if not per_run:
        return ["The same input was not run three times."]
    union = set.union(*per_run)
    extra = sorted(token for token in union if any(token not in run for run in per_run))
    if not extra:
        return []
    shown = ", ".join(extra[:8])
    return [f"One run added words the others did not: {shown}."]
