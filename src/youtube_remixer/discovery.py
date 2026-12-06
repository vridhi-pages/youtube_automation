"""Topic discovery and authorized/public-domain clip fetching."""

from __future__ import annotations

import hashlib
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

NASA_SEARCH_URL = "https://images-api.nasa.gov/search"
PEXELS_SEARCH_URL = "https://api.pexels.com/videos/search"
GOOGLE_NEWS_RSS_URL = "https://news.google.com/rss/search"


@dataclass(frozen=True)
class TopicCandidate:
    """Represents a high-view Creative Commons video or trending news topic."""

    source_id: str
    source_type: str  # "youtube_cc" or "news"
    title: str
    summary: str
    publisher: str
    url: str
    view_count: int
    license_label: str


def find_high_view_cc_videos(
    youtube_client: Any,
    *,
    query: str,
    region_code: str,
    relevance_language: str,
    processed_ids: set[str],
    lookback_days: int = 14,
) -> list[TopicCandidate]:
    """Query YouTube Data API v3 for top-viewed Creative Commons videos."""
    published_after = (
        datetime.now(timezone.utc) - timedelta(days=lookback_days)
    ).strftime("%Y-%m-%dT%H:%M:%SZ")

    search_resp = (
        youtube_client.search()
        .list(
            part="id,snippet",
            q=query,
            type="video",
            order="viewCount",
            videoLicense="creativeCommon",
            publishedAfter=published_after,
            regionCode=region_code,
            relevanceLanguage=relevance_language,
            maxResults=15,
        )
        .execute()
    )

    candidate_ids = [
        item["id"]["videoId"]
        for item in search_resp.get("items", [])
        if item.get("id", {}).get("videoId")
        and item["id"]["videoId"] not in processed_ids
    ]
    if not candidate_ids:
        return []

    details_resp = (
        youtube_client.videos()
        .list(part="snippet,statistics,status", id=",".join(candidate_ids))
        .execute()
    )

    candidates: list[TopicCandidate] = []
    for item in details_resp.get("items", []):
        vid = item.get("id", "")
        status = item.get("status", {})
        if status.get("license") != "creativeCommon":
            continue
        snippet = item.get("snippet", {})
        stats = item.get("statistics", {})
        views = int(stats.get("viewCount", 0) or 0)
        candidates.append(
            TopicCandidate(
                source_id=f"yt:{vid}",
                source_type="youtube_cc",
                title=snippet.get("title", "").strip(),
                summary=snippet.get("description", "").strip()[:1200],
                publisher=snippet.get("channelTitle", "Unknown Creator").strip(),
                url=f"https://www.youtube.com/watch?v={vid}",
                view_count=views,
                license_label="Creative Commons (CC BY)",
            )
        )

    candidates.sort(key=lambda c: c.view_count, reverse=True)
    return candidates


def parse_google_news_rss(
    xml_text: str, processed_ids: set[str]
) -> list[TopicCandidate]:
    """Parse Google News RSS XML into deduplicated TopicCandidate items."""
    root = ET.fromstring(xml_text)
    candidates: list[TopicCandidate] = []
    for item in root.findall("./channel/item"):
        title = (item.findtext("title") or "").strip()
        link = (item.findtext("link") or "").strip()
        source_el = item.find("source")
        publisher = (source_el.text if source_el is not None and source_el.text else "News").strip()
        if not title or not link:
            continue
        digest = hashlib.sha256(link.encode("utf-8")).hexdigest()[:16]
        source_id = f"news:{digest}"
        if source_id in processed_ids:
            continue
        candidates.append(
            TopicCandidate(
                source_id=source_id,
                source_type="news",
                title=title,
                summary=f"Trending headline from {publisher}: {title}",
                publisher=publisher,
                url=link,
                view_count=0,
                license_label="News Commentary / Fair Reporting",
            )
        )
    return candidates


def find_news_topics(
    *,
    query: str,
    region_code: str,
    relevance_language: str,
    processed_ids: set[str],
    timeout: int = 15,
) -> list[TopicCandidate]:
    """Fetch trending news headlines matching the channel niche."""
    ceid = f"{region_code}:{relevance_language}"
    resp = requests.get(
        GOOGLE_NEWS_RSS_URL,
        params={"q": query, "hl": relevance_language, "gl": region_code, "ceid": ceid},
        timeout=timeout,
    )
    resp.raise_for_status()
    return parse_google_news_rss(resp.text, processed_ids)


def _download_file(url: str, dest_path: Path, headers: dict[str, str] | None = None) -> Path:
    dest_path.parent.mkdir(parents=True, exist_ok=True)
    with requests.get(url, headers=headers or {}, stream=True, timeout=60) as resp:
        resp.raise_for_status()
        with dest_path.open("wb") as handle:
            for chunk in resp.iter_content(chunk_size=1024 * 64):
                if chunk:
                    handle.write(chunk)
    return dest_path


def _fetch_pexels_clip(query: str, api_key: str, dest_path: Path) -> Path | None:
    resp = requests.get(
        PEXELS_SEARCH_URL,
        headers={"Authorization": api_key},
        params={"query": query, "orientation": "portrait", "per_page": 5},
        timeout=20,
    )
    resp.raise_for_status()
    for video in resp.json().get("videos", []):
        files = sorted(
            video.get("video_files", []),
            key=lambda f: abs((f.get("height") or 0) - 1920),
        )
        for item in files:
            link = item.get("link")
            if link and item.get("file_type") == "video/mp4":
                return _download_file(link, dest_path)
    return None


def _fetch_nasa_clip(query: str, dest_path: Path) -> Path | None:
    resp = requests.get(
        NASA_SEARCH_URL,
        params={"q": query, "media_type": "video"},
        timeout=20,
    )
    resp.raise_for_status()
    items = resp.json().get("collection", {}).get("items", [])
    for item in items[:5]:
        asset_href = item.get("href")
        if not asset_href:
            continue
        assets_resp = requests.get(asset_href, timeout=20)
        assets_resp.raise_for_status()
        mp4_urls = [
            u
            for u in assets_resp.json()
            if isinstance(u, str) and u.lower().endswith(".mp4")
        ]
        # Prefer medium-sized MP4s first to keep GitHub Actions fast.
        mp4_urls.sort(key=lambda u: ("~medium" not in u, "~mobile" not in u, len(u)))
        if mp4_urls:
            return _download_file(mp4_urls[0], dest_path)
    return None


def fetch_authorized_clip(
    *,
    search_terms: str,
    dest_path: Path,
    pexels_api_key: str = "",
    local_clips_dir: Path | None = None,
) -> tuple[Path, str]:
    """Obtain an authorized or public-domain MP4 clip for remixing.

    Resolution order:
    1. Local clip dropped into assets/clips/ (if present)
    2. Pexels stock video API (if PEXELS_API_KEY is configured)
    3. NASA Image and Video Library (public domain, no key required)
    """
    if local_clips_dir and local_clips_dir.exists():
        local_files = sorted(
            p
            for p in local_clips_dir.iterdir()
            if p.is_file() and p.suffix.lower() in {".mp4", ".mov", ".mkv"}
        )
        if local_files:
            return local_files[0], "Local authorized clip"

    if pexels_api_key:
        clip = _fetch_pexels_clip(search_terms, pexels_api_key, dest_path)
        if clip:
            return clip, "Pexels License (Free Stock Video)"

    for query in (search_terms, "earth space science technology"):
        clip = _fetch_nasa_clip(query, dest_path)
        if clip:
            return clip, "NASA Public Domain Video Library"

    raise RuntimeError(
        "No authorized clip could be fetched. Add .mp4 clips to assets/clips/ or set PEXELS_API_KEY."
    )
