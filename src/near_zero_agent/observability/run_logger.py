import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4


class RunLogger:
    """Append-only JSONL logger. One file is created per run."""

    def __init__(self, directory: Path, mode: str = "inspect") -> None:
        directory.mkdir(parents=True, exist_ok=True)
        self.run_id = str(uuid4())
        self.mode = mode
        self.path = directory / f"{self.run_id}.jsonl"
        self.write("run_started", {"run_id": self.run_id})

    def write(self, event: str, payload: dict[str, Any]) -> None:
        record = {
            "timestamp": datetime.now(UTC).isoformat(),
            "run_id": self.run_id,
            "event": event,
            "mode": self.mode,
            **payload,
        }
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record, ensure_ascii=False, default=str) + "\n")
