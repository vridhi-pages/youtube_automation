"""Persistent state store for deduplication and daily YouTube API quota safety."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class StateStore:
    """Reads and writes processed IDs and daily upload counts to JSON."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if not self.path.exists():
            return {"processed_ids": [], "daily_uploads": {}, "history": []}
        raw = json.loads(self.path.read_text(encoding="utf-8"))
        return {
            "processed_ids": list(raw.get("processed_ids", [])),
            "daily_uploads": dict(raw.get("daily_uploads", {})),
            "history": list(raw.get("history", [])),
        }

    def save(self) -> None:
        """Persist state safely to disk."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def today_key() -> str:
        """Return UTC date string YYYY-MM-DD."""
        return datetime.now(timezone.utc).strftime("%Y-%m-%d")

    def uploads_today(self, date_key: str | None = None) -> int:
        """Return number of uploads recorded for the given UTC date."""
        key = date_key or self.today_key()
        return int(self.data["daily_uploads"].get(key, 0))

    def can_upload_today(self, max_per_day: int, date_key: str | None = None) -> bool:
        """Check whether another upload fits within the configured daily limit."""
        return self.uploads_today(date_key) < max_per_day

    def is_processed(self, source_id: str) -> bool:
        """Return True if this source video or news item was already processed."""
        return source_id in self.data["processed_ids"]

    def record_upload(
        self,
        *,
        source_id: str,
        uploaded_video_id: str,
        title: str,
        category_id: str,
        source_type: str,
        date_key: str | None = None,
    ) -> None:
        """Record a completed upload and increment the daily quota counter."""
        key = date_key or self.today_key()
        if source_id not in self.data["processed_ids"]:
            self.data["processed_ids"].append(source_id)
        self.data["daily_uploads"][key] = self.uploads_today(key) + 1
        self.data["history"].append(
            {
                "timestamp_utc": datetime.now(timezone.utc).isoformat(),
                "source_id": source_id,
                "source_type": source_type,
                "uploaded_video_id": uploaded_video_id,
                "title": title,
                "category_id": category_id,
            }
        )
        # Keep history bounded so the JSON file stays compact in git.
        self.data["history"] = self.data["history"][-200:]
