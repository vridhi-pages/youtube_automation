"""Unit tests for the YouTube auto-remixer pipeline."""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from youtube_remixer.config import PipelineConfig
from youtube_remixer.discovery import (
    TopicCandidate,
    find_high_view_cc_videos,
    parse_google_news_rss,
)
from youtube_remixer.metadata import YOUTUBE_CATEGORIES, normalize_metadata
from youtube_remixer.music_video import (
    build_music_ffmpeg_command,
    normalize_music_concept,
    run_daily_music_pipeline,
)
from youtube_remixer.pipeline import run_pipeline
from youtube_remixer.remixer import build_ffmpeg_command, escape_filter_path
from youtube_remixer.state import StateStore


class TestStateStore(unittest.TestCase):
    def test_quota_and_deduplication(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            state_file = Path(tmp) / "state.json"
            store = StateStore(state_file)
            self.assertTrue(store.can_upload_today(5, date_key="2026-12-06"))

            for idx in range(5):
                store.record_upload(
                    source_id=f"yt:vid{idx}",
                    uploaded_video_id=f"up{idx}",
                    title=f"Title {idx}",
                    category_id="28",
                    source_type="youtube_cc",
                    date_key="2026-12-06",
                )
            store.save()

            reloaded = StateStore(state_file)
            self.assertFalse(reloaded.can_upload_today(5, date_key="2026-12-06"))
            self.assertTrue(reloaded.is_processed("yt:vid0"))
            self.assertEqual(reloaded.uploads_today("2026-12-06"), 5)


class TestDiscovery(unittest.TestCase):
    def test_find_high_view_cc_videos_ranks_and_filters(self) -> None:
        mock_yt = MagicMock()
        mock_yt.search.return_value.list.return_value.execute.return_value = {
            "items": [
                {"id": {"videoId": "seen1"}},
                {"id": {"videoId": "low1"}},
                {"id": {"videoId": "high1"}},
                {"id": {"videoId": "noncc"}},
            ]
        }
        mock_yt.videos.return_value.list.return_value.execute.return_value = {
            "items": [
                {
                    "id": "low1",
                    "status": {"license": "creativeCommon"},
                    "snippet": {"title": "Low", "description": "d", "channelTitle": "C1"},
                    "statistics": {"viewCount": "500"},
                },
                {
                    "id": "high1",
                    "status": {"license": "creativeCommon"},
                    "snippet": {"title": "High", "description": "d", "channelTitle": "C2"},
                    "statistics": {"viewCount": "95000"},
                },
                {
                    "id": "noncc",
                    "status": {"license": "youtube"},
                    "snippet": {"title": "Standard", "description": "d", "channelTitle": "C3"},
                    "statistics": {"viewCount": "999999"},
                },
            ]
        }

        results = find_high_view_cc_videos(
            mock_yt,
            query="science",
            region_code="IN",
            relevance_language="en",
            processed_ids={"seen1"},
        )
        self.assertEqual([c.source_id for c in results], ["yt:high1", "yt:low1"])
        self.assertEqual(results[0].view_count, 95000)

    def test_parse_google_news_rss(self) -> None:
        xml_sample = """<?xml version="1.0" encoding="UTF-8"?>
        <rss><channel>
          <item>
            <title>New AI Breakthrough in Space Tech</title>
            <link>https://example.com/news/1</link>
            <source>Tech Daily</source>
          </item>
        </channel></rss>"""
        items = parse_google_news_rss(xml_sample, processed_ids=set())
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0].source_type, "news")
        self.assertEqual(items[0].publisher, "Tech Daily")
        # Deduplicates when ID already seen.
        again = parse_google_news_rss(xml_sample, processed_ids={items[0].source_id})
        self.assertEqual(again, [])


class TestMetadataAndRemixer(unittest.TestCase):
    def test_normalize_metadata_validates_category_and_attribution(self) -> None:
        candidate = TopicCandidate(
            source_id="yt:abc123",
            source_type="youtube_cc",
            title="Fusion Reactor Test",
            summary="Summary",
            publisher="Science Lab",
            url="https://www.youtube.com/watch?v=abc123",
            view_count=12000,
            license_label="Creative Commons (CC BY)",
        )
        meta = normalize_metadata(
            {
                "title": "Fusion Breakthrough Explained #Shorts",
                "description": "Quick breakdown of the new fusion milestone.",
                "tags": ["fusion", "science", "shorts"],
                "category_id": "invalid_cat",
                "hook_overlay": "Fusion Energy Breakthrough!",
            },
            candidate,
            "NASA Public Domain Video Library",
        )
        self.assertIn(meta.category_id, YOUTUBE_CATEGORIES)
        self.assertEqual(meta.category_id, "28")
        self.assertIn("Science Lab", meta.description)
        self.assertIn("NASA Public Domain Video Library", meta.description)

    def test_tags_budget_enforced(self) -> None:
        candidate = TopicCandidate(
            source_id="yt:abc123",
            source_type="youtube_cc",
            title="AI Chips",
            summary="Summary",
            publisher="Lab",
            url="https://www.youtube.com/watch?v=abc123",
            view_count=100,
            license_label="Creative Commons (CC BY)",
        )
        many_tags = [f"very long seo keyword phrase number {i}" for i in range(30)]
        meta = normalize_metadata({"tags": many_tags}, candidate, "NASA")
        self.assertLessEqual(sum(len(t) for t in meta.tags), 480)
        self.assertGreater(len(meta.tags), 5)

    def test_ffmpeg_command_and_escaping(self) -> None:
        escaped = escape_filter_path(Path("C:/Fonts/DejaVuSans-Bold.ttf"))
        self.assertEqual(escaped, "C\\:/Fonts/DejaVuSans-Bold.ttf")

        cmd = build_ffmpeg_command(
            input_video=Path("in.mp4"),
            output_video=Path("out.mp4"),
            hook_textfile=Path("out.hook.txt"),
            credit_textfile=Path("out.credit.txt"),
            duration_sec=45,
        )
        self.assertEqual(cmd[0], "ffmpeg")
        filter_str = " ".join(cmd)
        self.assertIn("1080:1920", filter_str)
        self.assertIn("textfile='out.hook.txt':expansion=none", filter_str)
        self.assertEqual(cmd[-1], "out.mp4")


class TestPipelineOrchestration(unittest.TestCase):
    def test_dry_run_end_to_end_mocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clips_dir = root / "assets" / "clips"
            clips_dir.mkdir(parents=True)
            sample_clip = clips_dir / "sample.mp4"
            sample_clip.write_bytes(b"fake-mp4")

            state_path = root / "data" / "state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps({"processed_ids": [], "daily_uploads": {}, "history": []}),
                encoding="utf-8",
            )

            cfg = PipelineConfig(
                gemini_api_key="fake-gemini",
                gemini_model="gemini-4-neon",
                youtube_client_id="",
                youtube_client_secret="",
                youtube_refresh_token="",
                youtube_api_key="fake-yt-key",
                discovery_mode="youtube_cc",
                niche_query="space",
                region_code="IN",
                relevance_language="en",
                target_duration_sec=30,
                max_uploads_per_day=5,
                privacy_status="private",
                pexels_api_key="",
                zapier_webhook_url="",
                state_path=state_path,
                assets_clips_dir=clips_dir,
                assets_music_dir=root / "assets" / "music",
                output_dir=root / "output",
            )

            fake_candidate = TopicCandidate(
                source_id="yt:vid99",
                source_type="youtube_cc",
                title="James Webb Deep Field",
                summary="Deep space discovery",
                publisher="Space Channel",
                url="https://www.youtube.com/watch?v=vid99",
                view_count=50000,
                license_label="Creative Commons (CC BY)",
            )

            with (
                patch("youtube_remixer.pipeline.build_youtube_read_client", return_value=MagicMock()),
                patch("youtube_remixer.pipeline.find_high_view_cc_videos", return_value=[fake_candidate]),
                patch(
                    "youtube_remixer.pipeline.generate_metadata",
                    return_value=normalize_metadata(
                        {
                            "title": "Webb Sees Earliest Galaxies #Shorts",
                            "description": "Mind-blowing space discovery.",
                            "tags": ["space", "webb", "shorts"],
                            "category_id": "28",
                            "hook_overlay": "Webb's Deepest View Yet!",
                        },
                        fake_candidate,
                        "Local authorized clip",
                    ),
                ),
                patch(
                    "youtube_remixer.pipeline.remix_video",
                    return_value=root / "output" / "remixed_short.mp4",
                ),
            ):
                result = run_pipeline(cfg, dry_run=True)

            self.assertEqual(result["status"], "dry_run_complete")
            self.assertEqual(result["candidate"], "yt:vid99")
            self.assertEqual(result["category_id"], "28")


class TestDailyMusicVideo(unittest.TestCase):
    def test_music_concept_and_ffmpeg_synth_command(self) -> None:
        concept = normalize_music_concept(
            {
                "title": "LGTM: Humans & AI Wonders ✨ | Ambient Focus Music",
                "description": "Uplifting music celebrating human-AI breakthroughs.",
                "tags": ["LGTM", "AI music video", "ambient focus music"],
                "hook_overlay": "LGTM: Humans + AI Wonders",
                "visual_search_query": "aurora space earth",
                "base_freq_hz": 174.0,
            },
            run_date="2026-12-07",
            clip_credit="NASA Public Domain Video Library",
        )
        self.assertEqual(concept.metadata.category_id, "10")
        self.assertIn("2026-12-07", concept.metadata.description)

        cmd = build_music_ffmpeg_command(
            input_video=Path("clip.mp4"),
            output_video=Path("music.mp4"),
            hook_textfile=Path("music.hook.txt"),
            credit_textfile=Path("music.credit.txt"),
            duration_sec=45,
            base_freq_hz=174.0,
            music_path=None,
        )
        filter_str = " ".join(cmd)
        self.assertIn("amix=inputs=4", filter_str)
        self.assertIn("sine=frequency=174.0", filter_str)

    def test_daily_music_pipeline_dry_run_mocked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clips_dir = root / "assets" / "clips"
            clips_dir.mkdir(parents=True)
            (clips_dir / "space.mp4").write_bytes(b"fake-mp4")

            state_path = root / "data" / "state.json"
            state_path.parent.mkdir(parents=True)
            state_path.write_text(
                json.dumps({"processed_ids": [], "daily_uploads": {}, "history": []}),
                encoding="utf-8",
            )

            cfg = PipelineConfig(
                gemini_api_key="fake-gemini",
                gemini_model="gemini-3.5-flash-lite",
                youtube_client_id="",
                youtube_client_secret="",
                youtube_refresh_token="",
                youtube_api_key="",
                discovery_mode="hybrid",
                niche_query="music",
                region_code="IN",
                relevance_language="en",
                target_duration_sec=45,
                max_uploads_per_day=24,
                privacy_status="public",
                pexels_api_key="",
                zapier_webhook_url="",
                state_path=state_path,
                assets_clips_dir=clips_dir,
                assets_music_dir=root / "assets" / "music",
                output_dir=root / "output",
            )

            concept = normalize_music_concept(
                {
                    "title": "LGTM: Starlight Code & AI Wonders | Ambient Music",
                    "description": "Celebration of human and AI creativity.",
                    "tags": ["LGTM", "ambient music", "Vridhi Pages"],
                    "hook_overlay": "LGTM: Building Wonders With AI",
                    "visual_search_query": "earth aurora",
                    "base_freq_hz": 196.0,
                },
                run_date="2026-12-07",
                clip_credit="Local authorized clip",
            )

            with (
                patch("youtube_remixer.music_video.generate_lgtm_music_concept", return_value=concept),
                patch(
                    "youtube_remixer.music_video.render_music_video",
                    return_value=root / "output" / "daily_lgtm_music.mp4",
                ),
            ):
                result = run_daily_music_pipeline(cfg, dry_run=True)

            self.assertEqual(result["status"], "dry_run_complete")
            self.assertEqual(result["category_id"], "10")
            self.assertIn("LGTM", result["title"])


if __name__ == "__main__":
    unittest.main()
