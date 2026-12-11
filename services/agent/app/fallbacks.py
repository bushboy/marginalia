import hashlib
import json
from pathlib import Path

FALLBACK_DIR = Path(__file__).resolve().parent / "fallbacks"


def lookup(data: bytes) -> dict | None:
    digest = hashlib.sha256(data).hexdigest()
    path = FALLBACK_DIR / f"{digest}.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def texts_bytes(written: str, dictation: str) -> bytes:
    """Canonical bytes for the two confirmed sources. The digest is the filename."""
    payload = json.dumps(
        {"dictation": dictation, "written": written},
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )
    return payload.encode("utf-8")


def lookup_texts(written: str, dictation: str) -> dict | None:
    return lookup(texts_bytes(written, dictation))
