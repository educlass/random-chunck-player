"""Concurrent FFprobe metadata extraction and video file discovery."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import subprocess
import uuid

from src.domain.models import SUPPORTED_EXTENSIONS, VideoSource
from src.services.proxy_service import classify_playback_mode


def is_supported_video(path: str | Path) -> bool:
    """Return True if path has a supported video extension (case-insensitive)."""
    return Path(path).suffix.lower() in SUPPORTED_EXTENSIONS


def discover_videos(paths: list[str], recursive: bool = False) -> list[str]:
    """Expand files and directories into a deduplicated list of supported video paths."""
    seen: set[str] = set()
    discovered: list[str] = []

    for raw in paths:
        p = Path(raw).expanduser()
        if not p.exists():
            continue
        if p.is_file():
            resolved = str(p.resolve())
            if is_supported_video(resolved) and resolved not in seen:
                seen.add(resolved)
                discovered.append(resolved)
        elif p.is_dir():
            iterator = p.rglob("*") if recursive else p.iterdir()
            candidates = sorted(
                (str(item.resolve()) for item in iterator if item.is_file() and is_supported_video(item)),
                key=lambda s: s.lower(),
            )
            for resolved in candidates:
                if resolved not in seen:
                    seen.add(resolved)
                    discovered.append(resolved)

    return discovered


def _parse_fps(rate_str: str | None) -> float:
    if not rate_str or rate_str in {"0/0", "0"}:
        return 0.0
    if "/" in rate_str:
        num_s, den_s = rate_str.split("/", 1)
        try:
            num, den = float(num_s), float(den_s)
            return round(num / den, 3) if den > 0 else 0.0
        except ValueError:
            return 0.0
    try:
        return round(float(rate_str), 3)
    except ValueError:
        return 0.0


def _extract_rotation(video_stream: dict) -> int:
    """Extract display rotation in degrees normalized to {0, 90, 180, 270}."""
    for side_data in video_stream.get("side_data_list", []) or []:
        if "rotation" in side_data:
            try:
                rot = int(round(float(side_data["rotation"])))
                # FFmpeg Display Matrix uses negative values for clockwise rotation
                return (-rot) % 360
            except (TypeError, ValueError):
                pass

    tags = video_stream.get("tags") or {}
    if "rotate" in tags:
        try:
            rot = int(round(float(tags["rotate"])))
            return rot % 360
        except (TypeError, ValueError):
            pass

    return 0


def probe_video(path: str) -> VideoSource:
    """Run ffprobe on a single video file and return a populated VideoSource."""
    resolved = str(Path(path).resolve())
    cmd = [
        "ffprobe",
        "-v",
        "quiet",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        resolved,
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(f"ffprobe failed for {resolved}: {res.stderr.strip()}")

    data = json.loads(res.stdout or "{}")
    fmt = data.get("format") or {}
    streams = data.get("streams") or []

    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    audio_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)

    if video_stream is None:
        raise RuntimeError(f"No video stream found in {resolved}")

    duration_raw = fmt.get("duration") or video_stream.get("duration") or 0.0
    duration = round(float(duration_raw), 3)

    width = int(video_stream.get("width") or 0)
    height = int(video_stream.get("height") or 0)
    fps = _parse_fps(video_stream.get("avg_frame_rate") or video_stream.get("r_frame_rate"))
    video_codec = str(video_stream.get("codec_name") or "")
    pix_fmt = video_stream.get("pix_fmt")
    color_transfer = video_stream.get("color_transfer")
    color_primaries = video_stream.get("color_primaries")
    display_rotation = _extract_rotation(video_stream)

    has_audio = audio_stream is not None
    audio_codec = str(audio_stream.get("codec_name")) if audio_stream and audio_stream.get("codec_name") else None

    is_hdr = (
        (color_transfer in {"smpte2084", "arib-std-b67"})
        or (color_primaries == "bt2020")
    )

    ext = Path(resolved).suffix.lower()
    playback_mode = classify_playback_mode(
        ext=ext,
        video_codec=video_codec,
        audio_codec=audio_codec,
        has_audio=has_audio,
        is_hdr=is_hdr,
        pix_fmt=pix_fmt,
    )

    return VideoSource(
        id=uuid.uuid4().hex[:12],
        path=resolved,
        filename=os.path.basename(resolved),
        duration=duration,
        width=width,
        height=height,
        fps=fps,
        video_codec=video_codec,
        audio_codec=audio_codec,
        has_audio=has_audio,
        display_rotation=display_rotation,
        color_transfer=color_transfer,
        color_primaries=color_primaries,
        pix_fmt=pix_fmt,
        is_hdr=is_hdr,
        playback_mode=playback_mode,
    )


def probe_videos_batch(
    paths: list[str],
    max_workers: int | None = None,
) -> tuple[list[VideoSource], list[dict[str, str]]]:
    """Probe multiple video files concurrently, preserving input order."""
    if not paths:
        return [], []

    workers = max_workers or min(8, max(2, os.cpu_count() or 4))
    videos: list[VideoSource] = []
    errors: list[dict[str, str]] = []

    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="rcp-probe") as pool:
        futures = [(path, pool.submit(probe_video, path)) for path in paths]
        for path, fut in futures:
            try:
                videos.append(fut.result())
            except Exception as exc:
                errors.append({"path": path, "error": str(exc)})

    return videos, errors
