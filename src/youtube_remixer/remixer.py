"""FFmpeg video remixing into 9:16 vertical YouTube Shorts."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

FONT_CANDIDATES = (
    Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
    Path("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf"),
    Path("C:/Windows/Fonts/arialbd.ttf"),
)


def escape_drawtext(text: str) -> str:
    """Escape characters that have special meaning in FFmpeg drawtext."""
    return (
        text.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
        .replace("\n", " ")
    )


def find_font_file() -> Path | None:
    """Locate an existing bold TrueType font on Linux or Windows."""
    for path in FONT_CANDIDATES:
        if path.exists():
            return path
    return None


def build_ffmpeg_command(
    *,
    input_video: Path,
    output_video: Path,
    hook_text: str,
    credit_text: str,
    duration_sec: int,
    music_path: Path | None = None,
    font_path: Path | None = None,
) -> list[str]:
    """Construct the FFmpeg command to render a 1080x1920 vertical remix Short."""
    font_opt = f":fontfile='{escape_drawtext(str(font_path))}'" if font_path else ""
    safe_hook = escape_drawtext(hook_text)
    safe_credit = escape_drawtext(credit_text[:60])

    # Blurred vertical background + crisp centered foreground + top/bottom overlays.
    vf_chain = (
        "[0:v]split=2[bg][fg];"
        "[bg]scale=1080:1920:force_original_aspect_ratio=increase,"
        "crop=1080:1920,boxblur=20:5[bg_blur];"
        "[fg]scale=1080:-2:force_original_aspect_ratio=decrease[fg_scaled];"
        "[bg_blur][fg_scaled]overlay=(W-w)/2:(H-h)/2,"
        f"drawtext=text='{safe_hook}'{font_opt}:fontsize=54:fontcolor=white:"
        "box=1:boxcolor=black@0.65:boxborderw=20:x=(w-text_w)/2:y=160,"
        f"drawtext=text='{safe_credit}'{font_opt}:fontsize=30:fontcolor=white@0.9:"
        "box=1:boxcolor=black@0.55:boxborderw=12:x=(w-text_w)/2:y=h-180[vout]"
    )

    cmd: list[str] = ["ffmpeg", "-y", "-t", str(duration_sec), "-i", str(input_video)]

    if music_path and music_path.exists():
        cmd.extend(["-stream_loop", "-1", "-t", str(duration_sec), "-i", str(music_path)])
        cmd.extend(
            [
                "-filter_complex",
                f"{vf_chain};[1:a]volume=0.22,loudnorm[aout]",
                "-map",
                "[vout]",
                "-map",
                "[aout]",
            ]
        )
    else:
        cmd.extend(["-filter_complex", vf_chain, "-map", "[vout]", "-map", "0:a?"])

    cmd.extend(
        [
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
            "128k",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    return cmd


def remix_video(
    *,
    input_video: Path,
    output_video: Path,
    hook_text: str,
    credit_text: str,
    duration_sec: int,
    music_dir: Path | None = None,
) -> Path:
    """Render a vertical remixed MP4 Short using FFmpeg."""
    if not shutil.which("ffmpeg"):
        raise RuntimeError("ffmpeg binary was not found on PATH.")

    music_path: Path | None = None
    if music_dir and music_dir.exists():
        tracks = sorted(
            p for p in music_dir.iterdir() if p.is_file() and p.suffix.lower() in {".mp3", ".wav", ".aac"}
        )
        if tracks:
            music_path = tracks[0]

    output_video.parent.mkdir(parents=True, exist_ok=True)
    cmd = build_ffmpeg_command(
        input_video=input_video,
        output_video=output_video,
        hook_text=hook_text,
        credit_text=credit_text,
        duration_sec=duration_sec,
        music_path=music_path,
        font_path=find_font_file(),
    )
    subprocess.run(cmd, check=True)
    return output_video
