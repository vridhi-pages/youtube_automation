"""Main pipeline orchestrator for hourly discovery, remixing, and upload."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from dotenv import load_dotenv

from youtube_remixer.config import PipelineConfig
from youtube_remixer.discovery import (
    TopicCandidate,
    fetch_authorized_clip,
    find_high_view_cc_videos,
    find_news_topics,
)
from youtube_remixer.metadata import generate_metadata
from youtube_remixer.remixer import remix_video
from youtube_remixer.state import StateStore
from youtube_remixer.uploader import (
    build_youtube_oauth_client,
    build_youtube_read_client,
    push_metadata_webhook,
    upload_to_youtube,
)


def select_candidate(
    config: PipelineConfig,
    processed_ids: set[str],
    youtube_read_client: object | None,
) -> TopicCandidate | None:
    """Pick the top unprocessed Creative Commons or news topic candidate."""
    if config.discovery_mode in {"youtube_cc", "hybrid"} and youtube_read_client is not None:
        cc_candidates = find_high_view_cc_videos(
            youtube_read_client,
            query=config.niche_query,
            region_code=config.region_code,
            relevance_language=config.relevance_language,
            processed_ids=processed_ids,
        )
        if cc_candidates:
            return cc_candidates[0]

    if config.discovery_mode in {"news", "hybrid"}:
        news_candidates = find_news_topics(
            query=config.niche_query,
            region_code=config.region_code,
            relevance_language=config.relevance_language,
            processed_ids=processed_ids,
        )
        if news_candidates:
            return news_candidates[0]

    return None


def run_pipeline(config: PipelineConfig, *, dry_run: bool = False) -> dict[str, object]:
    """Execute one run of the hourly YouTube Shorts remix & upload pipeline."""
    store = StateStore(config.state_path)
    if not dry_run and not store.can_upload_today(config.max_uploads_per_day):
        return {
            "status": "skipped",
            "reason": "daily_quota_limit_reached",
            "uploads_today": store.uploads_today(),
        }

    processed_raw = set(store.data["processed_ids"])
    # Strip "yt:" prefix for YouTube video ID checks.
    processed_yt = {pid.removeprefix("yt:") for pid in processed_raw}
    processed_all = processed_raw | processed_yt

    yt_read = None
    if config.discovery_mode in {"youtube_cc", "hybrid"} and (
        config.youtube_api_key
        or (
            config.youtube_client_id
            and config.youtube_client_secret
            and config.youtube_refresh_token
        )
    ):
        yt_read = build_youtube_read_client(config)

    candidate = select_candidate(config, processed_all, yt_read)
    if candidate is None:
        return {"status": "skipped", "reason": "no_new_candidates"}

    clip_path, clip_credit = fetch_authorized_clip(
        search_terms=candidate.title,
        dest_path=config.output_dir / "source_clip.mp4",
        pexels_api_key=config.pexels_api_key,
        local_clips_dir=config.assets_clips_dir,
    )

    metadata = generate_metadata(
        api_key=config.gemini_api_key,
        model=config.gemini_model,
        candidate=candidate,
        clip_credit=clip_credit,
    )

    rendered_path = remix_video(
        input_video=clip_path,
        output_video=config.output_dir / "remixed_short.mp4",
        hook_text=metadata.hook_overlay,
        credit_text=f"Source: {candidate.publisher} | {clip_credit}",
        duration_sec=config.target_duration_sec,
        music_dir=config.assets_music_dir,
    )

    if dry_run:
        return {
            "status": "dry_run_complete",
            "candidate": candidate.source_id,
            "title": metadata.title,
            "category_id": metadata.category_id,
            "tags": metadata.tags,
            "rendered_path": str(rendered_path),
        }

    yt_upload = build_youtube_oauth_client(config)
    uploaded_id = upload_to_youtube(
        yt_upload,
        video_path=rendered_path,
        metadata=metadata,
        privacy_status=config.privacy_status,
    )
    push_metadata_webhook(
        config.zapier_webhook_url,
        uploaded_video_id=uploaded_id,
        metadata=metadata,
        candidate=candidate,
    )

    store.record_upload(
        source_id=candidate.source_id,
        uploaded_video_id=uploaded_id,
        title=metadata.title,
        category_id=metadata.category_id,
        source_type=candidate.source_type,
    )
    store.save()

    return {
        "status": "uploaded",
        "uploaded_video_id": uploaded_id,
        "title": metadata.title,
        "category_id": metadata.category_id,
        "privacy_status": config.privacy_status,
    }


def main(argv: list[str] | None = None) -> int:
    """CLI entrypoint."""
    load_dotenv()
    parser = argparse.ArgumentParser(description="Run YouTube auto-remixer pipeline.")
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Discover, generate metadata, and render locally without uploading.",
    )
    args = parser.parse_args(argv)
    config = PipelineConfig.from_env(Path.cwd())
    result = run_pipeline(config, dry_run=args.dry_run)
    print(result)
    return 0


if __name__ == "__main__":
    sys.exit(main())
