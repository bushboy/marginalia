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
