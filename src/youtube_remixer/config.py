"""Configuration loading and validation for the YouTube auto-remixer pipeline."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PipelineConfig:
    """Runtime settings loaded from environment variables."""

    gemini_api_key: str
    gemini_model: str
    youtube_client_id: str
    youtube_client_secret: str
    youtube_refresh_token: str
    youtube_api_key: str
    discovery_mode: str
    niche_query: str
    region_code: str
    relevance_language: str
    target_duration_sec: int
    max_uploads_per_day: int
    privacy_status: str
    pexels_api_key: str
    zapier_webhook_url: str
    state_path: Path
    assets_clips_dir: Path
    assets_music_dir: Path
    output_dir: Path

    @classmethod
    def from_env(cls, root_dir: Path | None = None) -> "PipelineConfig":
        """Build a PipelineConfig from process environment variables."""
        base = root_dir or Path.cwd()
        duration = max(10, min(58, int(os.getenv("TARGET_DURATION_SEC", "45"))))
        max_uploads = max(1, min(24, int(os.getenv("MAX_UPLOADS_PER_DAY", "5"))))
        privacy = os.getenv("PRIVACY_STATUS", "private").strip().lower()
        if privacy not in {"private", "unlisted", "public"}:
            privacy = "private"

        mode = os.getenv("DISCOVERY_MODE", "hybrid").strip().lower()
        if mode not in {"youtube_cc", "news", "hybrid"}:
            mode = "hybrid"

        return cls(
            gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
            gemini_model=os.getenv("GEMINI_MODEL", "gemini-2.5-flash").strip(),
            youtube_client_id=os.getenv("YOUTUBE_CLIENT_ID", "").strip(),
            youtube_client_secret=os.getenv("YOUTUBE_CLIENT_SECRET", "").strip(),
            youtube_refresh_token=os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip(),
            youtube_api_key=os.getenv("YOUTUBE_API_KEY", "").strip(),
            discovery_mode=mode,
            niche_query=os.getenv("NICHE_QUERY", "science space AI technology").strip(),
            region_code=os.getenv("REGION_CODE", "IN").strip().upper(),
            relevance_language=os.getenv("RELEVANCE_LANGUAGE", "en").strip().lower(),
            target_duration_sec=duration,
            max_uploads_per_day=max_uploads,
            privacy_status=privacy,
            pexels_api_key=os.getenv("PEXELS_API_KEY", "").strip(),
            zapier_webhook_url=os.getenv("ZAPIER_WEBHOOK_URL", "").strip(),
            state_path=base / "data" / "state.json",
            assets_clips_dir=base / "assets" / "clips",
            assets_music_dir=base / "assets" / "music",
            output_dir=base / "output",
        )
