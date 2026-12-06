"""YouTube Data API v3 upload client and optional Zapier metadata webhook."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import requests
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

from youtube_remixer.config import PipelineConfig
from youtube_remixer.discovery import TopicCandidate
from youtube_remixer.metadata import GeneratedMetadata

YOUTUBE_SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
]


def build_youtube_oauth_client(config: PipelineConfig) -> Any:
    """Create an authenticated YouTube Data API v3 client using a refresh token."""
    if not (
        config.youtube_client_id
        and config.youtube_client_secret
        and config.youtube_refresh_token
    ):
        raise ValueError(
            "YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN are required."
        )

    creds = Credentials(
        token=None,
        refresh_token=config.youtube_refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=config.youtube_client_id,
        client_secret=config.youtube_client_secret,
        scopes=YOUTUBE_SCOPES,
    )
    creds.refresh(Request())
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def build_youtube_read_client(config: PipelineConfig) -> Any:
    """Create a YouTube client for search/discovery (API key or OAuth fallback)."""
    if config.youtube_api_key:
        return build(
            "youtube",
            "v3",
            developerKey=config.youtube_api_key,
            cache_discovery=False,
        )
    return build_youtube_oauth_client(config)


def upload_to_youtube(
    youtube_client: Any,
    *,
    video_path: Path,
    metadata: GeneratedMetadata,
    privacy_status: str,
) -> str:
    """Upload a rendered MP4 to YouTube and return the created video ID."""
    body = {
        "snippet": {
            "title": metadata.title,
            "description": metadata.description,
            "tags": metadata.tags,
            "categoryId": metadata.category_id,
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }
    media = MediaFileUpload(str(video_path), mimetype="video/mp4", resumable=True)
    request = youtube_client.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )
    response = None
    while response is None:
        _, response = request.next_chunk()
    video_id = response.get("id")
    if not video_id:
        raise RuntimeError(f"YouTube upload returned no video ID: {response}")
    return str(video_id)


def push_metadata_webhook(
    webhook_url: str,
    *,
    uploaded_video_id: str,
    metadata: GeneratedMetadata,
    candidate: TopicCandidate,
) -> None:
    """Optionally push generated metadata and video ID to a Zapier/Sheets webhook."""
    if not webhook_url:
        return
    payload = {
        "video_id": uploaded_video_id,
        "title": metadata.title,
        "description": metadata.description,
        "tags": ", ".join(metadata.tags),
        "category_id": metadata.category_id,
        "source_id": candidate.source_id,
        "source_url": candidate.url,
        "status": "Successfully Published!",
    }
    resp = requests.post(webhook_url, json=payload, timeout=15)
    resp.raise_for_status()
