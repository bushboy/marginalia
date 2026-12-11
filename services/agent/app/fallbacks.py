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
