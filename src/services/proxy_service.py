"""FFmpeg proxy service for universal HTML5 compatibility, lookahead prewarming, and cache cleanup."""

from __future__ import annotations

from concurrent.futures import Future, ThreadPoolExecutor
from dataclasses import dataclass
import hashlib
import logging
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading

from src.domain.models import VideoSource

logger = logging.getLogger("rcp.proxy")


def classify_playback_mode(
    ext: str,
    video_codec: str,
    audio_codec: str | None,
    has_audio: bool,
    is_hdr: bool,
    pix_fmt: str | None,
) -> str:
    """Classify how a video should be served to the HTML5 <video> element.

    Returns:
        - ``"direct"``: browser-compatible container & codecs (zero CPU/disk cost).
        - ``"remux"``: compatible codecs in an incompatible container (fast ``-c copy``).
        - ``"transcode"``: incompatible codec/HDR/10-bit (transcode to H.264 8-bit + AAC).
    """
    ext = ext.lower()
    vcodec = (video_codec or "").lower()
    acodec = (audio_codec or "").lower() if audio_codec else None
    pfmt = (pix_fmt or "").lower()
    is_10bit = any(tok in pfmt for tok in ("10le", "10be", "p10", "12le", "12be"))

    if is_hdr or is_10bit:
        return "transcode"

    if vcodec == "h264" and pfmt not in {"", "yuv420p", "yuvj420p"}:
        return "transcode"

    if (
        ext in {".mp4", ".m4v"}
        and vcodec in {"h264", "av1", "vp9"}
        and (not has_audio or acodec in {"aac", "mp3", "opus"})
        and (vcodec != "h264" or pfmt in {"", "yuv420p", "yuvj420p"})
    ):
        return "direct"

    if (
        ext == ".webm"
        and vcodec in {"vp8", "vp9", "av1"}
        and (not has_audio or acodec in {"opus", "vorbis"})
    ):
        return "direct"

    if vcodec in {"h264", "av1", "vp9"} and (not has_audio or acodec in {"aac", "mp3"}):
        return "remux"

    return "transcode"


@dataclass
class _ProxyEntry:
    status: str  # "processing" | "ready" | "error"
    output_path: str
    future: Future[str] | None = None
    error: str | None = None


class ProxyService:
    """Manages on-demand FFmpeg remux/transcode proxies with lookahead prewarming."""

    def __init__(self, max_workers: int = 1, cache_dir: str | None = None) -> None:
        if cache_dir:
            self.cache_dir = Path(cache_dir).expanduser().resolve()
            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self._ephemeral_cache = False
        else:
            self.cache_dir = Path(tempfile.mkdtemp(prefix="rcp_proxy_"))
            self._ephemeral_cache = True
        self._executor = ThreadPoolExecutor(max_workers=max_workers, thread_name_prefix="rcp-proxy")
        self._lock = threading.Lock()
        self._entries: dict[str, _ProxyEntry] = {}
        self._active_procs: set[subprocess.Popen[bytes]] = set()

    def _cache_key(self, video: VideoSource) -> str:
        if self._ephemeral_cache:
            return video.id
        try:
            st = os.stat(video.path)
            raw = f"{video.path}|{st.st_size}|{st.st_mtime_ns}|{video.playback_mode}"
        except OSError:
            raw = f"{video.path}|{video.playback_mode}"
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:16]

    def get_status(self, video: VideoSource) -> str:
        if video.playback_mode == "direct":
            return "direct"
        with self._lock:
            entry = self._entries.get(video.id)
            if entry is None:
                return "pending"
            return entry.status

    def prewarm(self, video: VideoSource) -> None:
        """Start preparing a proxy in the background if needed."""
        if video.playback_mode == "direct":
            return
        self._ensure_job(video)

    def get_playable_path(self, video: VideoSource) -> str:
        """Return a browser-playable file path, blocking until proxy is ready if needed."""
        if video.playback_mode == "direct":
            return video.path

        entry = self._ensure_job(video)
        if entry.status == "ready" and os.path.exists(entry.output_path):
            return entry.output_path
        if entry.future is not None:
            return entry.future.result()
        if entry.error:
            raise RuntimeError(entry.error)
        return entry.output_path

    def _ensure_job(self, video: VideoSource) -> _ProxyEntry:
        with self._lock:
            entry = self._entries.get(video.id)
            if entry is not None:
                if entry.status == "ready" and os.path.exists(entry.output_path):
                    return entry
                if entry.status == "processing" and entry.future is not None:
                    return entry

            output_path = str(self.cache_dir / f"{self._cache_key(video)}.mp4")
            if not self._ephemeral_cache and os.path.exists(output_path):
                entry = _ProxyEntry(status="ready", output_path=output_path)
                self._entries[video.id] = entry
                return entry
            entry = _ProxyEntry(status="processing", output_path=output_path)
            entry.future = self._executor.submit(self._build_proxy, video, output_path)
            self._entries[video.id] = entry
            return entry

    def _build_proxy(self, video: VideoSource, output_path: str) -> str:
        tmp_path = f"{output_path}.tmp.mp4"
        if video.playback_mode == "remux":
            cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                video.path,
                "-c",
                "copy",
                "-movflags",
                "+faststart",
                tmp_path,
            ]
        else:
            threads = str(min(4, max(1, (os.cpu_count() or 2) // 2)))
            audio_args = ["-c:a", "aac", "-b:a", "160k"] if video.has_audio else ["-an"]
            cmd = [
                "ffmpeg",
                "-y",
                "-hide_banner",
                "-loglevel",
                "error",
                "-i",
                video.path,
                "-c:v",
                "libx264",
                "-preset",
                "veryfast",
                "-crf",
                "22",
                "-pix_fmt",
                "yuv420p",
                "-g",
                "48",
                "-threads",
                threads,
                *audio_args,
                "-movflags",
                "+faststart",
                tmp_path,
            ]

        preexec = (lambda: os.nice(10)) if hasattr(os, "nice") else None
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            preexec_fn=preexec,
        )
        with self._lock:
            self._active_procs.add(proc)
        try:
            _, stderr = proc.communicate()
            if proc.returncode != 0:
                err_msg = stderr.decode("utf-8", errors="replace").strip() or f"ffmpeg exited with {proc.returncode}"
                with self._lock:
                    if video.id in self._entries:
                        self._entries[video.id].status = "error"
                        self._entries[video.id].error = err_msg
                if os.path.exists(tmp_path):
                    os.remove(tmp_path)
                raise RuntimeError(err_msg)

            os.replace(tmp_path, output_path)
            with self._lock:
                if video.id in self._entries:
                    self._entries[video.id].status = "ready"
                    self._entries[video.id].error = None
            return output_path
        finally:
            with self._lock:
                self._active_procs.discard(proc)

    def remove_video(self, video_id: str) -> None:
        with self._lock:
            entry = self._entries.pop(video_id, None)
        if entry and os.path.exists(entry.output_path):
            try:
                os.remove(entry.output_path)
            except OSError:
                pass

    def cleanup_all(self) -> None:
        with self._lock:
            procs = list(self._active_procs)
            self._entries.clear()
        for proc in procs:
            try:
                proc.terminate()
            except OSError:
                pass
        self._executor.shutdown(wait=False, cancel_futures=True)
        if self._ephemeral_cache:
            shutil.rmtree(self.cache_dir, ignore_errors=True)
