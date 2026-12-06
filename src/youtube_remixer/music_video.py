"""Daily LGTM ('Humans & AI Creating Wonders') music video generator & publisher."""

from __future__ import annotations

import argparse
import json
import subprocess
import shutil
import sys
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from google import genai
from google.genai import types
from pydantic import BaseModel, Field

from youtube_remixer.config import PipelineConfig
from youtube_remixer.discovery import TopicCandidate, fetch_authorized_clip
from youtube_remixer.metadata import GeneratedMetadata

try:
    from youtube_remixer.metadata import _fit_tags_budget
except ImportError:
    def _fit_tags_budget(raw_tags: list[str], max_chars: int = 480) -> list[str]:
        fitted: list[str] = []
        used = 0
        for item in raw_tags:
            tag = item.strip().replace('"', "")
            if not tag or tag.lower() in {t.lower() for t in fitted}:
                continue
            cost = len(tag) + (3 if " " in tag else 1)
            if used + cost > max_chars:
                continue
            fitted.append(tag)
            used += cost
        return fitted
try:
    from youtube_remixer.remixer import escape_filter_path, find_font_file
except ImportError:
    _FONT_CANDIDATES = (
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
        Path("C:/Windows/Fonts/arialbd.ttf"),
    )

    def escape_filter_path(path: Path) -> str:
        return path.as_posix().replace("\\", "/").replace(":", "\\:").replace("'", "\\'")

    def find_font_file() -> Path | None:
        return next((p for p in _FONT_CANDIDATES if p.exists()), None)
from youtube_remixer.state import StateStore
from youtube_remixer.uploader import (
    build_youtube_oauth_client,
    push_metadata_webhook,
    upload_to_youtube,
)


class _MusicConceptSchema(BaseModel):
    title: str = Field(description="High-CTR SEO YouTube Music title <= 95 chars")
    description: str = Field(description="SEO-rich description with hook, CTA, and hashtags")
    tags: list[str] = Field(description="15 to 20 broad and long-tail SEO tags")
    hook_overlay: str = Field(description="Short 4 to 7 word on-screen hook")
    visual_search_query: str = Field(description="2 to 4 word stock/NASA visual search query")
    base_freq_hz: float = Field(description="Warm ambient root frequency between 130 and 262 Hz")


@dataclass(frozen=True)
class MusicVideoConcept:
    """Validated daily LGTM music video concept and YouTube metadata."""

    metadata: GeneratedMetadata
    visual_search_query: str
    base_freq_hz: float


def normalize_music_concept(
    raw: dict[str, object], *, run_date: str, clip_credit: str
) -> MusicVideoConcept:
    """Validate and normalize Gemini output for the daily LGTM music video."""
    title = str(
        raw.get("title") or "LGTM: Humans & AI Creating Wonders Together | Ambient Music"
    ).strip()[:95]

    base_desc = str(
        raw.get("description")
        or "An uplifting daily ambient soundtrack celebrating how humans and AI build wonders together."
    ).strip()
    attribution = (
        f"\n\n---\nSeries: Daily LGTM Human + AI Music ({run_date})\n"
        f"Visual Clip Credit: {clip_credit}"
    )
    description = f"{base_desc}{attribution}"[:4900]

    raw_tags = raw.get("tags")
    if isinstance(raw_tags, list):
        tags = _fit_tags_budget([str(t) for t in raw_tags])
    else:
        tags = [
            "LGTM",
            "AI music video",
            "ambient focus music",
            "human AI collaboration",
            "Vridhi Pages",
        ]

    hook = str(raw.get("hook_overlay") or "LGTM: Humans + AI Wonders").strip()[:48]
    visual_query = str(raw.get("visual_search_query") or "earth aurora space").strip()[:60]

    try:
        freq = float(raw.get("base_freq_hz") or 174.0)
    except (TypeError, ValueError):
        freq = 174.0
    freq = max(130.0, min(262.0, freq))

    metadata = GeneratedMetadata(
        title=title,
        description=description,
        tags=tags,
        category_id="10",  # YouTube Music category
        hook_overlay=hook,
    )
    return MusicVideoConcept(
        metadata=metadata,
        visual_search_query=visual_query,
        base_freq_hz=freq,
    )


def generate_lgtm_music_concept(
    *,
    api_key: str,
    model: str,
    run_date: str,
    recent_titles: list[str],
    clip_credit: str = "NASA Public Domain Video Library",
) -> MusicVideoConcept:
    """Use Google AI Studio (Gemini) to create today's LGTM music video concept and SEO metadata."""
    if not api_key:
        raise ValueError("GEMINI_API_KEY is required to generate music video metadata.")

    avoid_note = ", ".join(recent_titles[-10:]) if recent_titles else "None yet"
    prompt = (
        "You are the creative director for the 'Vridhi Pages' YouTube channel.\n"
        "Theme: 'LGTM' — celebrating how AI is helping humans create wonders together "
        "(software engineering, space discovery, clean energy, science, healthcare, art).\n"
        f"Date: {run_date}\n"
        f"Avoid repeating recent titles: {avoid_note}\n\n"
        "Create today's unique daily ambient/cinematic music video concept:\n"
        "1. title: <= 95 chars, front-loaded SEO keywords, inspiring, mention LGTM or Human + AI.\n"
        "2. description: 2-line keyword hook, uplifting story of today's wonder, subscribe CTA for Vridhi Pages, and 6-10 hashtags.\n"
        "3. tags: 15-20 broad and long-tail SEO tags (ambient focus music, coding music, LGTM, AI and humans, futuristic soundtrack, etc.).\n"
        "4. hook_overlay: 4-7 word punchy overlay for the video.\n"
        "5. visual_search_query: 2-4 words for background space/nature/tech footage (e.g. 'aurora space earth').\n"
        "6. base_freq_hz: harmonic ambient root note frequency in Hz between 130.0 and 262.0."
    )

    client = genai.Client(api_key=api_key)
    response = client.models.generate_content(
        model=model,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=_MusicConceptSchema,
            temperature=0.85,
        ),
    )
    payload = json.loads(response.text)
    return normalize_music_concept(payload, run_date=run_date, clip_credit=clip_credit)


def build_music_ffmpeg_command(
    *,
    input_video: Path,
    output_video: Path,
    hook_textfile: Path,
    credit_textfile: Path,
    duration_sec: int,
    base_freq_hz: float = 174.0,
    music_path: Path | None = None,
    font_path: Path | None = None,
) -> list[str]:
    """Build FFmpeg command rendering a 1080x1920 music video with track or synth pad audio."""
    font_opt = f":fontfile='{escape_filter_path(font_path)}'" if font_path else ""
    hook_opt = f"textfile='{escape_filter_path(hook_textfile)}':expansion=none"
    credit_opt = f"textfile='{escape_filter_path(credit_textfile)}':expansion=none"

    vf_chain = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:5,eq=saturation=1.15:contrast=1.05[bg_blur];"
        "[fg]scale=1080:-2:force_original_aspect_ratio=decrease[fg_scaled];"
        "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2,"
        f"drawtext={hook_opt}{font_opt}:fontsize=52:fontcolor=white:"
        "box=1:boxcolor=black@0.65:boxborderw=20:x=(w-text_w)/2:y=160,"
        f"drawtext={credit_opt}{font_opt}:fontsize=30:fontcolor=white@0.9:"
        "box=1:boxcolor=black@0.55:boxborderw=12:x=(w-text_w)/2:y=h-180[vout]"
    )

    cmd: list[str] = ["ffmpeg", "-y", "-stream_loop", "-1", "-t", str(duration_sec), "-i", str(input_video)]

    if music_path and music_path.exists():
        cmd.extend(["-stream_loop", "-1", "-t", str(duration_sec), "-i", str(music_path)])
        fade_out_start = max(1, duration_sec - 3)
        filter_complex = (
            f"{vf_chain};"
            f"[1:a]afade=t=in:st=0:d=2,afade=t=out:st={fade_out_start}:d=3,loudnorm[aout]"
        )
    else:
        # Synthesize a warm ambient triad + octave pad using FFmpeg sine + amix.
        f1 = round(base_freq_hz, 2)
        f2 = round(base_freq_hz * 1.25, 2)   # major third
        f3 = round(base_freq_hz * 1.5, 2)    # perfect fifth
        f4 = round(base_freq_hz * 2.0, 2)    # octave shimmer
        fade_out_start = max(1, duration_sec - 3)
        filter_complex = (
            f"{vf_chain};"
            f"sine=frequency={f1}:sample_rate=44100:duration={duration_sec}[s1];"
            f"sine=frequency={f2}:sample_rate=44100:duration={duration_sec}[s2];"
            f"sine=frequency={f3}:sample_rate=44100:duration={duration_sec}[s3];"
            f"sine=frequency={f4}:sample_rate=44100:duration={duration_sec}[s4];"
            f"[s1][s2][s3][s4]amix=inputs=4:duration=shortest:normalize=1,"
            f"lowpass=f=1200,aecho=0.8:0.88:60|120:0.4|0.3,"
            f"afade=t=in:st=0:d=2,afade=t=out:st={fade_out_start}:d=3,volume=0.55[aout]"
        )

    cmd.extend(
        [
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "23",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "160k",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    return cmd


def _pick_music_track(music_dir: Path | None, run_date: str) -> Path | None:
    if not music_dir or not music_dir.exists():
        return None
    tracks = sorted(
        p for p in music_dir.iterdir() if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".aac"}
    )
    if not tracks:
        return None
    day_index = sum(ord(c) for c in run_date) % len(tracks)
    return tracks[day_index]


def render_music_video(
    *,
    input_video: Path,
    output_video: Path,
    hook_text: str,
    credit_text: str,
    duration_sec: int,
    base_freq_hz: float,
    music_dir: Path | None,
    run_date: str,
) -> Path:
    """Render the daily music video MP4 using FFmpeg."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg binary was not found on PATH.")

    output_video.parent.mkdir(parents=True, exist_ok=True)
    hook_file = output_video.with_suffix(".music.hook.txt")
    credit_file = output_video.with_suffix(".music.credit.txt")
    hook_file.write_text(hook_text.replace("\n", " ").strip(), encoding="utf-8")
    credit_file.write_text(credit_text.replace("\n", " ").strip()[:60], encoding="utf-8")

    cmd = build_music_ffmpeg_command(
        input_video=input_video,
        output_video=output_video,
        hook_textfile=hook_file,
        credit_textfile=credit_file,
        duration_sec=duration_sec,
        base_freq_hz=base_freq_hz,
        music_path=_pick_music_track(music_dir, run_date),
        font_path=find_font_file(),
    )
    subprocess.run(cmd, check=True)
    return output_video


def run_daily_music_pipeline(
    config: PipelineConfig, *, dry_run: bool = False
) -> dict[str, object]:
    """Generate and publish today's LGTM AI music video to YouTube."""
    store = StateStore(config.state_path)
    run_date = store.today_key()
    source_id = f"lgtm-music:{run_date}"

    if not dry_run and store.is_processed(source_id):
        return {"status": "skipped", "reason": "already_published_today", "source_id": source_id}

    if not dry_run and not store.can_upload_today(config.max_uploads_per_day):
        return {
            "status": "skipped",
            "reason": "daily_quota_limit_reached",
            "uploads_today": store.uploads_today(),
        }

    recent_titles = [
        str(entry.get("title", ""))
        for entry in store.data.get("history", [])
        if entry.get("source_type") == "lgtm_music"
    ]

    concept = generate_lgtm_music_concept(
        api_key=config.gemini_api_key,
        model=config.gemini_model,
        run_date=run_date,
        recent_titles=recent_titles,
    )

    clip_path, clip_credit = fetch_authorized_clip(
        search_terms=concept.visual_search_query,
        dest_path=config.output_dir / "music_source_clip.mp4",
        pexels_api_key=config.pexels_api_key,
        local_clips_dir=config.assets_clips_dir,
    )

    # Refresh description attribution with the actual clip source used.
    concept = normalize_music_concept(
        {
            "title": concept.metadata.title,
            "description": concept.metadata.description.split("\n\n---\n")[0],
            "tags": concept.metadata.tags,
            "hook_overlay": concept.metadata.hook_overlay,
            "visual_search_query": concept.visual_search_query,
            "base_freq_hz": concept.base_freq_hz,
        },
        run_date=run_date,
        clip_credit=clip_credit,
    )

    rendered_path = render_music_video(
        input_video=clip_path,
        output_video=config.output_dir / "daily_lgtm_music.mp4",
        hook_text=concept.metadata.hook_overlay,
        credit_text=f"LGTM | Vridhi Pages | {clip_credit}",
        duration_sec=config.target_duration_sec,
        base_freq_hz=concept.base_freq_hz,
        music_dir=config.assets_music_dir,
        run_date=run_date,
    )

    if dry_run:
        return {
            "status": "dry_run_complete",
            "source_id": source_id,
            "title": concept.metadata.title,
            "category_id": concept.metadata.category_id,
            "tags": concept.metadata.tags,
            "rendered_path": str(rendered_path),
        }

    yt_upload = build_youtube_oauth_client(config)
    uploaded_id = upload_to_youtube(
        yt_upload,
        video_path=rendered_path,
        metadata=concept.metadata,
        privacy_status=config.privacy_status,
    )
    candidate_ref = TopicCandidate(
        source_id=source_id,
        source_type="lgtm_music",
        title=concept.metadata.title,
        summary=concept.metadata.hook_overlay,
        publisher="Vridhi Pages",
        url=f"https://www.youtube.com/watch?v={uploaded_id}",
        view_count=0,
        license_label="Original AI LGTM Music Video",
    )
    push_metadata_webhook(
        config.zapier_webhook_url,
        uploaded_video_id=uploaded_id,
        metadata=concept.metadata,
        candidate=candidate_ref,
    )

    store.record_upload(
        source_id=source_id,
        uploaded_video_id=uploaded_id,
        title=concept.metadata.title,
        category_id=concept.metadata.category_id,
        source_type="lgtm_music",
    )
    store.save()

    return {
        "status": "uploaded",
        "source_id": source_id,
        "uploaded_video_id": uploaded_id,
        "title": concept.metadata.title,
        "category_id": concept.metadata.category_id,
        "privacy_status": config.privacy_status,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint for the daily LGTM music video workflow."""
    load_dotenv()
    parser = argparse.ArgumentParser(description="Publish daily LGTM AI music video.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Generate concept and render MP4 locally without uploading.",
    )
    args = parser.parse_args(argv)
    config = PipelineConfig.from_env(Path.cwd())
    result = run_daily_music_pipeline(config, dry_run=args.dry_run)
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
