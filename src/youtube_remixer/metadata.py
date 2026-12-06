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

MAX_YOUTUBE_TAGS_CHARS = 480


class _GeminiMetadataSchema(BaseModel):
    title: str = Field(description="High-CTR SEO YouTube Shorts title under 95 characters")
    description: str = Field(
        description="SEO-optimized YouTube description with keyword hook and hashtags"
    )
    tags: list[str] = Field(
        description="15 to 20 high-volume and long-tail YouTube SEO tags"
    )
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


def _fit_tags_budget(raw_tags: list[str], max_chars: int = MAX_YOUTUBE_TAGS_CHARS) -> list[str]:
    """Keep unique SEO tags within YouTube's 500-character total tag budget."""
    fitted: list[str] = []
    seen: set[str] = set()
    used = 0
    for item in raw_tags:
        tag = item.strip().replace('"', "")
        if not tag:
            continue
        lower = tag.lower()
        if lower in seen:
            continue
        # YouTube counts quotes/commas overhead when estimating tag length.
        cost = len(tag) + (3 if " " in tag else 1)
        if used + cost > max_chars:
            continue
        seen.add(lower)
        fitted.append(tag)
        used += cost
    return fitted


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
        tags = _fit_tags_budget([str(t) for t in raw_tags])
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
    """Use Google AI Studio (Gemini) to generate SEO-maximized title, description, tags, and category."""
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required to generate metadata.")

    categories_text = ", ".join(f"{k}={v}" for k, v in YOUTUBE_CATEGORIES.items())
    prompt = (
        "You are an expert YouTube SEO strategist growing a science, space, AI, and technology channel.\n"
        f"Source type: {candidate.source_type}\n"
        f"Source title: {candidate.title}\n"
        f"Publisher/Creator: {candidate.publisher}\n"
        f"Summary: {candidate.summary}\n"
        f"Valid category_id values: {categories_text}\n\n"
        "Generate metadata optimized for maximum search & Shorts feed reach:\n"
        "1. title: Front-load the primary high-search keyword, keep <= 95 characters, high curiosity/CTR, include #Shorts.\n"
        "2. description: Start with a 2-line keyword-rich hook (visible above the fold), follow with a concise factual breakdown incorporating related search terms naturally, a subscribe CTA, and 6-10 relevant hashtags including #Shorts.\n"
        "3. tags: Provide 15-20 diverse SEO keywords mixing broad head terms, exact topic entities, long-tail search phrases, and Shorts discovery tags (keep total under 480 characters).\n"
        "4. category_id: Pick the single best numeric YouTube category ID.\n"
        "5. hook_overlay: A punchy 4-7 word on-screen hook for the top of the video."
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
