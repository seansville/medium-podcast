"""Small JSON state file so each run can resume where the last one stopped."""
from __future__ import annotations

import json
import os
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

# Per-article steps, in order. A failed run resumes at the first missing step.
STEPS = ("notebook", "audio", "video", "youtube")


class State:
    def __init__(self, path: Path):
        self.path = path
        self.data: dict[str, Any] = {"initialized": False, "articles": {}}
        if path.exists():
            self.data = json.loads(path.read_text("utf-8"))

    @property
    def initialized(self) -> bool:
        return bool(self.data.get("initialized"))

    def mark_initialized(self) -> None:
        self.data["initialized"] = True
        self.save()

    def get(self, guid: str) -> dict[str, Any] | None:
        return self.data["articles"].get(guid)

    def ensure(self, guid: str, **fields: Any) -> dict[str, Any]:
        rec = self.data["articles"].setdefault(
            guid, {"status": "pending", "created_at": _now(), "attempts": 0}
        )
        rec.update(fields)
        return rec

    def update(self, guid: str, **fields: Any) -> None:
        rec = self.ensure(guid)
        rec.update(fields)
        rec["updated_at"] = _now()
        self.save()

    def is_finished(self, guid: str) -> bool:
        rec = self.get(guid)
        return bool(rec) and rec.get("status") in {"done", "skipped"}

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".state-")
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, self.path)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")
