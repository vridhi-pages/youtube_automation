"""Gemini (Google AI Studio) metadata generator for YouTube Shorts."""

from __future__ import annotations

import json
from dataclasses import dataclass

from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from youtube_remixer.discovery import TopicCandidate

YOUTUBE_CATEGORIES: dict[str, str] = {
    "1": "Film & Animation",
    "2": "Autos & Vehicles",
    "10": "Music",
    "15": "Pets & Animals",
    "17": "Sports",
    "19": "Travel & Events",
    "20": "Gaming",
    "22": "People & Blogs",
    "23": "Comedy",
    "24": "Entertainment",
    "25": "News & Politics",
    "26": "Howto & Style",
    "27": "Education",
    "28": "Science & Technology",
    "29": "Nonprofits & Activism",
}


class _GeminiMetadataSchema(BaseModel):
    title: str = Field(description="YouTube video title under 95 characters")
    description: str = Field(description="Engaging YouTube description with hashtags")
    tags: list[str] = Field(description="8 to 12 relevant YouTube SEO tags")
    category_id: str = Field(description="Numeric YouTube category ID such as 28 or 25")
    hook_overlay: str = Field(description="Short 4 to 7 word on-screen hook text")


@dataclass(frozen=True)
class GeneratedMetadata:
    """Validated metadata ready for ffmpeg overlay and YouTube upload."""

    title: str
    description: str
    tags: list[str]
    category_id: str
    hook_overlay: str


def normalize_metadata(
    raw: dict[str, object], candidate: TopicCandidate, clip_credit: str
) -> GeneratedMetadata:
    """Validate and normalize raw metadata JSON with safe defaults and attribution."""
    title = str(raw.get("title") or candidate.title).strip()[:95]
    if not title:
        title = "Science & Tech Discovery #Shorts"

    base_desc = str(raw.get("description") or candidate.summary).strip()
    attribution = (
        f"\n\n---\nSource Topic: {candidate.title} ({candidate.publisher})\n"
        f"Source URL: {candidate.url}\n"
        f"Topic License: {candidate.license_label}\n"
        f"Visual Clip Credit: {clip_credit}"
    )
    description = f"{base_desc}{attribution}"[:4900]

    raw_tags = raw.get("tags")
    if isinstance(raw_tags, list):
        tags = [str(t).strip() for t in raw_tags if str(t).strip()][:15]
    else:
        tags = ["shorts", "science", "technology", "ai", "discover"]

    cat = str(raw.get("category_id") or "").strip()
    if cat not in YOUTUBE_CATEGORIES:
        cat = "25" if candidate.source_type == "news" else "28"

    hook = str(raw.get("hook_overlay") or title).strip()[:48]
    return GeneratedMetadata(
        title=title,
        description=description,
        tags=tags,
        category_id=cat,
        hook_overlay=hook,
    )


def generate_metadata(
    *,
    api_key: str,
    model: str,
    candidate: TopicCandidate,
    clip_credit: str,
) -> GeneratedMetadata:
    """Use Google AI Studio (Gemini) to generate title, description, tags, and category."""
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required to generate metadata.")

    categories_text = ", ".join(f"{k}={v}" for k, v in YOUTUBE_CATEGORIES.items())
    prompt = (
        "You are a YouTube Shorts strategist for a science, space, AI, and tech channel.\n"
        f"Source type: {candidate.source_type}\n"
        f"Source title: {candidate.title}\n"
        f"Publisher/Creator: {candidate.publisher}\n"
        f"Summary: {candidate.summary}\n"
        f"Valid category_id values: {categories_text}\n\n"
        "Create an original, catchy YouTube Shorts title (<= 95 chars, include #Shorts), "
        "a concise engaging description with relevant hashtags, 8-12 SEO tags, "
        "the single best numeric category_id, and a 4-7 word on-screen hook_overlay."
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_GeminiMetadataSchema,
            temperature=0.7,
        ),
    )
    payload = json.loads(response.text)
    return normalize_metadata(payload, candidate, clip_credit)
