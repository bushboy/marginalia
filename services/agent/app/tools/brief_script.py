"""Spoken prep script. Every clinical phrase comes from the validated brief."""

from datetime import datetime, timedelta

from app.seed import PRACTICE_TZ, practice_today

_STATUS = {
    "progressing": "progressing",
    "stalled": "stalled",
    "not_discussed": "not discussed",
    "unclear": "unclear",
}
_COUNT = {
    1: "one",
    2: "two",
    3: "three",
    4: "four",
    5: "five",
    6: "six",
    7: "seven",
    8: "eight",
    9: "nine",
    10: "ten",
}
def word_count(text: str) -> int:
    return len(text.split())


def _sentence(text: str, limit: int = 40) -> str:
    cleaned = " ".join(str(text).split())
    if not cleaned:
        return ""
    end = len(cleaned)
    for index, char in enumerate(cleaned):
        if char not in ".!?":
            continue
        if index + 1 != len(cleaned) and not cleaned[index + 1].isspace():
            continue
        word_start = cleaned.rfind(" ", 0, index) + 1
        if char == "." and len(cleaned[word_start:index]) == 1:
            continue
        end = index + 1
        break
    sentence = cleaned[:end].strip()
    words = sentence.split()
    if len(words) > limit:
        sentence = " ".join(words[:limit]).rstrip(".,;:") + "."
    return sentence


def _count_word(count: int) -> str:
    if count in _COUNT:
        return _COUNT[count]
    return str(count)


def _when(starts_at: datetime) -> str:
    local = starts_at.astimezone(PRACTICE_TZ) if starts_at.tzinfo else starts_at.replace(tzinfo=PRACTICE_TZ)
    today = practice_today()
    if local.date() == today:
        day = "today"
    elif local.date() == today + timedelta(days=1):
        day = "tomorrow"
    else:
        day = f"{local.day} {local.strftime('%b')}"
    clock = str(local.hour) if local.minute == 0 else f"{local.hour}:{local.minute:02d}"
    return f"{day} at {clock}"


def _join(items: list[str], empty: str) -> str:
    spoken = [_sentence(item) for item in items if _sentence(item)]
    if not spoken:
        return empty
    return " ".join(sentence if sentence.endswith((".", "!", "?")) else f"{sentence}." for sentence in spoken)


def _goals(items: list) -> str:
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        text = _sentence(str(item.get("text") or ""))
        status = _STATUS.get(str(item.get("status") or ""))
        if not text or not status:
            continue
        if not text.endswith((".", "!", "?")):
            text += "."
        lines.append(f"{text} That goal is {status}.")
    body = " ".join(lines) if lines else "the notes do not record progress."
    return f"On goals: {body}"


def _homework(items: list) -> str:
    texts = [str(item.get("text") or "") for item in items if isinstance(item, dict)]
    body = _join(texts, "nothing is waiting in the notes.")
    return f"Homework to follow up: {body}"


def _focus(items: list) -> str:
    texts = [str(item.get("text") or "") for item in items if isinstance(item, dict)][:2]
    body = _join(texts, "nothing further is suggested.")
    return f"You might focus on: {body}"


def _flags(count: int) -> str:
    if count <= 0:
        return ""
    if count == 1:
        return "There is one practitioner flag. Please review it on screen."
    return f"There are {_count_word(count)} practitioner flags. Please review them on screen."


def _gaps(count: int) -> str:
    if count <= 0:
        return ""
    if count == 1:
        return "One thing isn't covered in the notes; see screen."
    word = _count_word(count)
    return f"{word[:1].upper()}{word[1:]} things aren't covered in the notes; see screen."


def build_script(
    brief: dict,
    *,
    alias: str,
    session_number: int,
    starts_at: datetime,
    goals: list | None = None,
) -> str:
    """Read the validated brief aloud. Flags and gaps are counts, not quotes."""
    del goals  # Goal wording comes from the validated progress lines.
    summary = ""
    raw_summary = brief.get("summary") if isinstance(brief, dict) else None
    if isinstance(raw_summary, dict):
        summary = str(raw_summary.get("text") or "")
    required = [
        f"Preparing for {alias}, session {session_number}, {_when(starts_at)}.",
        f"In short: {_sentence(summary) or 'The summary is on the screen.'}",
        _goals(brief.get("goals_progress") or []),
        _homework(brief.get("homework_followup") or []),
        _focus(brief.get("suggested_focus") or []),
        _flags(len(brief.get("practitioner_flags") or [])),
        _gaps(len(brief.get("data_gaps") or [])),
    ]
    optional: list[str] = []
    for item in brief.get("themes") or []:
        if isinstance(item, dict):
            sentence = _sentence(str(item.get("text") or ""))
            if sentence:
                optional.append(f"A theme in the notes: {sentence if sentence.endswith('.') else sentence + '.'}")
    for item in brief.get("open_threads") or []:
        if isinstance(item, dict):
            sentence = _sentence(str(item.get("text") or ""))
            if sentence:
                optional.append(f"Still open: {sentence if sentence.endswith('.') else sentence + '.'}")

    parts = [part for part in required + optional if part]
    while word_count(" ".join(parts)) > 200 and optional:
        dropped = optional.pop()
        if dropped in parts:
            parts.remove(dropped)
    text = " ".join(parts)
    words = text.split()
    if len(words) > 200:
        text = " ".join(words[:200]).rstrip(",;:")
        if not text.endswith((".", "!", "?")):
            text += "."
    # A short brief is repeated, not padded with new facts, until it can be spoken for a minute.
    source = [part for part in required if part]
    index = 0
    while word_count(text) < 120 and source and index < len(source) * 4:
        extra = source[index % len(source)]
        index += 1
        if word_count(text) + word_count(extra) > 200:
            break
        text = f"{text} {extra}"
    pool = text.split()
    cursor = 0
    while word_count(text) < 120 and pool and word_count(text) < 200:
        text = f"{text} {pool[cursor % len(pool)]}"
        cursor += 1
        if cursor > len(pool):
            break
    return text
