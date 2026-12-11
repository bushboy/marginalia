PLACEHOLDER = "[Practitioner to complete]"
SOAP_KEYS = ("subjective", "objective", "assessment", "plan")
DAP_KEYS = ("data", "assessment", "plan")
QUESTION_KINDS = {"conflict", "abbreviation", "reflective", "missing"}
RESOLUTIONS = {"chose_written", "chose_dictation", "edited", "left_out"}


def normalise_whitespace(value: str) -> str:
    return " ".join(value.split())


def section_keys(note_format: str) -> tuple[str, ...]:
    if note_format == "DAP":
        return DAP_KEYS
    return SOAP_KEYS


def _quote_in_source(quote: str, source: str) -> bool:
    cleaned = normalise_whitespace(quote)
    if not cleaned:
        return False
    return cleaned in normalise_whitespace(source)


def validate_draft(
    raw: dict,
    *,
    note_format: str,
    written: str,
    dictation: str,
    goal_ids: set[str],
) -> tuple[dict, int]:
    """Return a draft safe to store, and how many model items were dropped."""
    dropped = 0
    allowed = section_keys(note_format)
    incoming = raw.get("sections") if isinstance(raw.get("sections"), dict) else {}
    sections: dict[str, str] = {}
    for key, value in incoming.items():
        if key not in allowed:
            dropped += 1
            continue
        text = value.strip() if isinstance(value, str) else ""
        sections[key] = text or PLACEHOLDER
    for key in allowed:
        sections.setdefault(key, PLACEHOLDER)

    flags: list[dict] = []
    seen_flags: set[tuple[str, str]] = set()
    for flag in raw.get("practitioner_flags") or []:
        if not isinstance(flag, dict):
            dropped += 1
            continue
        quote = flag.get("quote")
        source = flag.get("source")
        if not isinstance(quote, str) or source not in ("written", "dictation"):
            dropped += 1
            continue
        haystack = written if source == "written" else dictation
        if not _quote_in_source(quote, haystack):
            dropped += 1
            continue
        identity = (normalise_whitespace(quote), source)
        if identity in seen_flags:
            continue
        seen_flags.add(identity)
        flags.append({"quote": quote.strip(), "source": source})

    goals: list[str] = []
    for goal_id in raw.get("goals_touched") or []:
        if not isinstance(goal_id, str) or goal_id not in goal_ids:
            dropped += 1
            continue
        if goal_id not in goals:
            goals.append(goal_id)

    homework: list[dict] = []
    for item in raw.get("homework") or []:
        text = ""
        if isinstance(item, dict) and isinstance(item.get("text"), str):
            text = item["text"].strip()
        elif isinstance(item, str):
            text = item.strip()
        if text:
            homework.append({"text": text})

    questions: list[dict] = []
    for item in raw.get("open_questions") or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        kind = item.get("kind")
        question = item.get("question")
        if kind not in QUESTION_KINDS or not isinstance(question, str) or not question.strip():
            dropped += 1
            continue
        written_quote = item.get("written_quote")
        dictation_quote = item.get("dictation_quote")
        questions.append(
            {
                "id": f"q{len(questions) + 1}",
                "kind": kind,
                "question": question.strip(),
                "written_quote": written_quote.strip() if isinstance(written_quote, str) and written_quote.strip() else None,
                "dictation_quote": dictation_quote.strip() if isinstance(dictation_quote, str) and dictation_quote.strip() else None,
            }
        )

    return {
        "format": note_format,
        "body": sections,
        "homework": homework,
        "goals_touched": goals,
        "practitioner_flags": flags,
        "open_questions": questions,
    }, dropped


def validate_sections(body: dict, note_format: str) -> dict:
    allowed = section_keys(note_format)
    if not isinstance(body, dict):
        raise ValueError("The note sections need to be text.")
    unknown = [key for key in body if key not in allowed]
    if unknown:
        raise ValueError("That section is not part of this note format.")
    sections: dict[str, str] = {}
    for key in allowed:
        value = body.get(key, PLACEHOLDER)
        if not isinstance(value, str):
            raise ValueError("Each section needs to be text.")
        sections[key] = value.strip() or PLACEHOLDER
    return sections


def validate_decisions(decisions: list, questions: list[dict]) -> list[dict]:
    if not isinstance(decisions, list):
        raise ValueError("Decisions need to be a list.")
    known = {question["id"]: question for question in questions}
    cleaned: list[dict] = []
    seen: set[str] = set()
    for item in decisions:
        if not isinstance(item, dict):
            raise ValueError("Each decision needs a question and a choice.")
        question_id = item.get("id")
        resolution = item.get("resolution")
        final_text = item.get("final_text", "")
        if question_id not in known:
            raise ValueError("That question is not on this note.")
        if resolution not in RESOLUTIONS:
            raise ValueError("Choose the written note, the dictation, an edit, or leave it out.")
        if not isinstance(final_text, str):
            raise ValueError("The chosen wording needs to be text.")
        if question_id in seen:
            continue
        seen.add(question_id)
        cleaned.append(
            {
                "id": question_id,
                "question": known[question_id]["question"],
                "resolution": resolution,
                "final_text": final_text,
            }
        )
    return cleaned


def unresolved_questions(questions: list[dict], decisions: list[dict]) -> list[str]:
    decided = {item["id"] for item in decisions if item.get("resolution") in RESOLUTIONS}
    return [question["id"] for question in questions if question["id"] not in decided]


SUMMARY_FALLBACK = "Summary unavailable — see notes."
GOAL_STATUSES = {"progressing", "stalled", "not_discussed", "unclear"}


def _note_corpus(note: dict) -> str:
    parts: list[str] = []
    body = note.get("body") or {}
    if isinstance(body, dict):
        parts.extend(value for value in body.values() if isinstance(value, str))
    for flag in note.get("practitioner_flags") or []:
        if isinstance(flag, dict) and isinstance(flag.get("quote"), str):
            parts.append(flag["quote"])
    for amendment in note.get("amendments") or []:
        if isinstance(amendment, dict) and isinstance(amendment.get("body"), str):
            parts.append(amendment["body"])
    return "\n".join(parts)


def _filter_ids(value, allowed: set[str]) -> tuple[list[str], bool]:
    """Keep ids that were sent. The flag is true when something was unusable."""
    if not isinstance(value, list):
        return [], True
    cleaned: list[str] = []
    bad = False
    for item in value:
        if isinstance(item, str) and item in allowed:
            if item not in cleaned:
                cleaned.append(item)
        else:
            bad = True
    return cleaned, bad


def _strict_ids(value, allowed: set[str]) -> list[str] | None:
    """Keep ids that were sent. Any unknown id rejects the whole list."""
    if not isinstance(value, list):
        return None
    cleaned: list[str] = []
    for item in value:
        if not isinstance(item, str) or item not in allowed:
            return None
        if item not in cleaned:
            cleaned.append(item)
    return cleaned


def _cited_items(items, allowed: set[str]) -> tuple[list[dict], int]:
    kept: list[dict] = []
    dropped = 0
    for item in items or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        text = item.get("text")
        ids = _strict_ids(item.get("source_note_ids"), allowed)
        if not isinstance(text, str) or not text.strip() or not ids:
            dropped += 1
            continue
        kept.append({"text": text.strip(), "source_note_ids": ids})
    return kept, dropped


def validate_brief(raw: dict, notes: list[dict], goal_ids: set[str]) -> tuple[dict, int]:
    """Return a brief safe to store, and how many model items were dropped.

    A summary with no id from the signed notes sent is replaced. Other items
    are dropped when a citation, goal, or flag quote does not belong to those notes.
    """
    allowed = {note["id"] for note in notes if isinstance(note, dict) and isinstance(note.get("id"), str)}
    by_id = {note["id"]: note for note in notes if isinstance(note, dict) and note.get("id") in allowed}
    dropped = 0
    if not isinstance(raw, dict):
        raw = {}
        dropped += 1

    summary = raw.get("summary") if isinstance(raw.get("summary"), dict) else {}
    summary_ids, summary_bad = _filter_ids(summary.get("source_note_ids"), allowed)
    text = summary.get("text")
    if summary_ids:
        summary_text = text.strip() if isinstance(text, str) and text.strip() else SUMMARY_FALLBACK
        if summary_bad:
            dropped += 1
    else:
        summary_text = SUMMARY_FALLBACK
        dropped += 1

    themes, theme_drops = _cited_items(raw.get("themes"), allowed)
    threads, thread_drops = _cited_items(raw.get("open_threads"), allowed)
    focus, focus_drops = _cited_items(raw.get("suggested_focus"), allowed)
    dropped += theme_drops + thread_drops + focus_drops

    goals: list[dict] = []
    seen_goals: set[str] = set()
    for item in raw.get("goals_progress") or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        goal_id = item.get("goal_id")
        status = item.get("status")
        goal_text = item.get("text")
        ids = _strict_ids(item.get("source_note_ids"), allowed)
        if (
            not isinstance(goal_id, str)
            or goal_id not in goal_ids
            or status not in GOAL_STATUSES
            or not isinstance(goal_text, str)
            or ids is None
        ):
            dropped += 1
            continue
        if goal_id in seen_goals:
            continue
        seen_goals.add(goal_id)
        goals.append(
            {
                "goal_id": goal_id,
                "status": status,
                "text": goal_text.strip(),
                "source_note_ids": ids,
            }
        )

    homework: list[dict] = []
    for item in raw.get("homework_followup") or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        homework_text = item.get("text")
        note_id = item.get("assigned_in_note_id")
        if (
            not isinstance(homework_text, str)
            or not homework_text.strip()
            or not isinstance(note_id, str)
            or note_id not in allowed
        ):
            dropped += 1
            continue
        homework.append({"text": homework_text.strip(), "assigned_in_note_id": note_id})

    flags: list[dict] = []
    seen_flags: set[tuple[str, str]] = set()
    for item in raw.get("practitioner_flags") or []:
        if not isinstance(item, dict):
            dropped += 1
            continue
        quote = item.get("quote")
        note_id = item.get("source_note_id")
        flag_date = item.get("date")
        if (
            not isinstance(quote, str)
            or not isinstance(note_id, str)
            or note_id not in allowed
            or not isinstance(flag_date, str)
            or not flag_date.strip()
            or not _quote_in_source(quote, _note_corpus(by_id[note_id]))
        ):
            dropped += 1
            continue
        identity = (normalise_whitespace(quote), note_id)
        if identity in seen_flags:
            continue
        seen_flags.add(identity)
        flags.append({"quote": quote.strip(), "source_note_id": note_id, "date": flag_date.strip()})

    gaps: list[str] = []
    for item in raw.get("data_gaps") or []:
        if not isinstance(item, str) or not item.strip():
            dropped += 1
            continue
        gaps.append(item.strip())

    return {
        "summary": {"text": summary_text, "source_note_ids": summary_ids},
        "themes": themes,
        "goals_progress": goals,
        "homework_followup": homework,
        "practitioner_flags": flags,
        "open_threads": threads,
        "suggested_focus": focus,
        "data_gaps": gaps,
    }, dropped
