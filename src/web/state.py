"""In-memory session state for Random Chunk Player."""

from __future__ import annotations

import logging
import os
import threading
import time
from typing import Any

from src.domain.models import PlaybackQueue, PlayerConfig, VideoSource
from src.domain.shuffler import build_playback_queue, reshuffle_remaining, shuffle_chunks_weighted, slice_video_into_chunks
from src.services.ffprobe_service import discover_videos, probe_videos_batch
from src.services.proxy_service import ProxyService

logger = logging.getLogger("rcp.state")


class SessionState:
    """Thread-safe session state holding loaded videos, config, queue, and proxy service."""

    def __init__(
        self,
        proxy_service: ProxyService | None = None,
        media_root: str | None = None,
    ) -> None:
        self._lock = threading.RLock()
        self.videos: dict[str, VideoSource] = {}
        self.config = PlayerConfig(chunk_minutes=5.0)
        self.queue = PlaybackQueue()
        self.proxy_service = proxy_service or ProxyService()
        self.media_root = os.path.abspath(os.path.expanduser(media_root)) if media_root else None
        self.live_started_at: float | None = None
        self.live_cycle: int = 0

    def add_paths(self, paths: list[str], recursive: bool = False) -> dict[str, Any]:
        discovered = discover_videos(paths, recursive=recursive)
        with self._lock:
            existing_paths = {v.path for v in self.videos.values()}
            new_paths = [p for p in discovered if p not in existing_paths]

        probed, errors = probe_videos_batch(new_paths)
        logger.info("add_paths: discovered=%d new=%d added=%d errors=%d", len(discovered), len(new_paths), len(probed), len(errors))
        for err in errors:
            logger.warning("Failed to probe %s: %s", err["path"], err["error"])

        with self._lock:
            for video in probed:
                self.videos[video.id] = video

            return {
                "added": len(probed),
                "skipped_duplicates": len(discovered) - len(new_paths),
                "errors": errors,
                "state": self.to_dict(),
            }

    def remove_video(self, video_id: str) -> dict[str, Any]:
        with self._lock:
            self.videos.pop(video_id, None)
            self.queue.chunks = [c for c in self.queue.chunks if c.video_id != video_id]
            if not self.queue.chunks:
                self.queue.current_index = 0
            elif self.queue.current_index >= len(self.queue.chunks):
                self.queue.current_index = len(self.queue.chunks) - 1
            self.proxy_service.remove_video(video_id)
            self._prewarm_lookahead()
            return self.to_dict()

    def clear_all(self) -> dict[str, Any]:
        with self._lock:
            video_ids = list(self.videos.keys())
            self.videos.clear()
            self.queue = PlaybackQueue()
            self.config.live_mode = False
            self.live_started_at = None
            self.live_cycle = 0
            for vid in video_ids:
                self.proxy_service.remove_video(vid)
            return self.to_dict()

    def update_config(self, chunk_minutes: float, regenerate: bool = False) -> dict[str, Any]:
        with self._lock:
            self.config = PlayerConfig(chunk_minutes=chunk_minutes)
            if regenerate and self.videos:
                self.queue = build_playback_queue(list(self.videos.values()), self.config)
                self._prewarm_lookahead()
            return self.to_dict()

    def generate_queue(
        self,
        chunk_minutes: float | None = None,
        seed: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            if chunk_minutes is not None:
                self.config = PlayerConfig(chunk_minutes=chunk_minutes)
            self.queue = build_playback_queue(
                list(self.videos.values()),
                self.config,
                seed=seed,
            )
            self._prewarm_lookahead()
            return self.to_dict()

    def reshuffle_pending(self, seed: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self.queue.chunks:
                self.queue = reshuffle_remaining(self.queue, seed=seed)
                self._prewarm_lookahead()
            return self.to_dict()

    def reset_queue(self, seed: int | None = None) -> dict[str, Any]:
        with self._lock:
            if self.videos:
                self.queue = build_playback_queue(
                    list(self.videos.values()),
                    self.config,
                    seed=seed,
                )
                self._prewarm_lookahead()
            return self.to_dict()

    def select_chunk(self, index: int) -> dict[str, Any]:
        with self._lock:
            if not self.queue.chunks:
                raise IndexError("Queue is empty")
            if index < 0 or index >= len(self.queue.chunks):
                raise IndexError(f"Chunk index {index} out of range")
            self.queue.current_index = index
            self._prewarm_lookahead()
            return self.to_dict()

    def complete_chunk(self, index: int, advance: bool = True) -> dict[str, Any]:
        with self._lock:
            if not self.queue.chunks:
                raise IndexError("Queue is empty")
            if index < 0 or index >= len(self.queue.chunks):
                raise IndexError(f"Chunk index {index} out of range")
            self.queue.chunks[index].completed = True
            if advance and index + 1 < len(self.queue.chunks):
                self.queue.current_index = index + 1
            self._prewarm_lookahead()
            return self.to_dict()

    def start_live(
        self,
        chunk_minutes: float | None = None,
        loop_forever: bool = True,
        seed: int | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            mins = chunk_minutes if chunk_minutes is not None else self.config.chunk_minutes
            reuse_existing = (
                bool(self.queue.chunks)
                and abs(self.config.chunk_minutes - mins) < 1e-6
                and seed is None
            )
            self.config = PlayerConfig(
                chunk_minutes=mins,
                loop_forever=loop_forever,
                live_mode=True,
            )
            if reuse_existing:
                elapsed_before_current = sum(
                    c.duration for c in self.queue.chunks[: self.queue.current_index]
                )
                self.live_started_at = time.time() - elapsed_before_current
            else:
                self.queue = build_playback_queue(
                    list(self.videos.values()),
                    self.config,
                    seed=seed,
                )
                self.live_started_at = time.time()
            self.live_cycle = max(1, self.live_cycle)
            self._prewarm_lookahead()
            logger.info(
                "start_live: chunks=%d reuse=%s cycle=%d",
                len(self.queue.chunks),
                reuse_existing,
                self.live_cycle,
            )
            return self.to_dict()

    def stop_live(self) -> dict[str, Any]:
        with self._lock:
            self.config.live_mode = False
            self.live_started_at = None
            return self.to_dict()

    def get_live_position(self, now: float | None = None) -> dict[str, Any]:
        with self._lock:
            current_now = now if now is not None else time.time()
            if not self.config.live_mode or self.live_started_at is None or not self.queue.chunks:
                return {"active": False, "server_time": round(current_now, 3)}

            elapsed = max(0.0, current_now - self.live_started_at)
            total_dur = self.queue.total_duration

            if total_dur > 0 and elapsed >= total_dur:
                if self.config.loop_forever:
                    cycles_passed = int(elapsed // total_dur)
                    self.live_cycle += cycles_passed
                    self.live_started_at += cycles_passed * total_dur
                    elapsed = max(0.0, current_now - self.live_started_at)
                    last_vid = self.queue.chunks[-1].video_id if self.queue.chunks else None
                    all_chunks = []
                    for video in self.videos.values():
                        all_chunks.extend(slice_video_into_chunks(video, self.config.chunk_seconds))
                    shuffled = shuffle_chunks_weighted(all_chunks, last_video_id=last_vid)
                    self.queue = PlaybackQueue(chunks=shuffled, current_index=0)
                else:
                    for c in self.queue.chunks:
                        c.completed = True
                    self.config.live_mode = False
                    self.live_started_at = None
                    return {"active": False, "ended": True, "server_time": round(current_now, 3)}

            accum = 0.0
            chunk_index = len(self.queue.chunks) - 1
            for idx, c in enumerate(self.queue.chunks):
                if elapsed < accum + c.duration:
                    chunk_index = idx
                    break
                accum += c.duration

            for idx, c in enumerate(self.queue.chunks):
                c.completed = idx < chunk_index

            self.queue.current_index = chunk_index
            self._prewarm_lookahead()

            chunk = self.queue.chunks[chunk_index]
            offset_in_chunk = max(0.0, elapsed - accum)
            video_position = round(min(chunk.end_seconds, chunk.start_seconds + offset_in_chunk), 3)

            return {
                "active": True,
                "server_time": round(current_now, 3),
                "cycle": self.live_cycle,
                "chunk_index": chunk_index,
                "chunk_id": chunk.id,
                "video_id": chunk.video_id,
                "offset_in_chunk": round(offset_in_chunk, 3),
                "video_position": video_position,
                "chunk_start": chunk.start_seconds,
                "chunk_end": chunk.end_seconds,
            }

    def _prewarm_lookahead(self) -> None:
        """Prewarm current and next 3 chunks' video proxies in the background."""
        for offset in (0, 1, 2, 3):
            idx = self.queue.current_index + offset
            if 0 <= idx < len(self.queue.chunks):
                vid = self.queue.chunks[idx].video_id
                video = self.videos.get(vid)
                if video is not None:
                    self.proxy_service.prewarm(video)

    def to_dict(self) -> dict[str, Any]:
        with self._lock:
            video_stats: dict[str, dict[str, Any]] = {
                vid: {"total_chunks": 0, "completed_chunks": 0, "watched_duration": 0.0}
                for vid in self.videos
            }
            for chunk in self.queue.chunks:
                st = video_stats.get(chunk.video_id)
                if st is not None:
                    st["total_chunks"] += 1
                    if chunk.completed:
                        st["completed_chunks"] += 1
                        st["watched_duration"] += chunk.duration

            videos_out = []
            for vid, video in self.videos.items():
                d = video.to_dict()
                st = video_stats[vid]
                d["total_chunks"] = st["total_chunks"]
                d["completed_chunks"] = st["completed_chunks"]
                d["watched_duration"] = round(st["watched_duration"], 3)
                d["proxy_status"] = self.proxy_service.get_status(video)
                videos_out.append(d)

            chunks_out = [c.to_dict() for c in self.queue.chunks]

            return {
                "config": self.config.to_dict(),
                "server": {
                    "has_display": bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")),
                    "media_root": self.media_root,
                },
                "live": {
                    "active": bool(self.config.live_mode and self.live_started_at is not None),
                    "cycle": self.live_cycle,
                    "started_at": self.live_started_at,
                },
                "videos": videos_out,
                "queue": {
                    "chunks": chunks_out,
                    "current_index": self.queue.current_index,
                    "total_chunks": self.queue.total_chunks,
                    "completed_chunks": self.queue.completed_chunks,
                    "total_duration": round(self.queue.total_duration, 3),
                    "completed_duration": round(self.queue.completed_duration, 3),
                    "remaining_duration": round(self.queue.remaining_duration, 3),
                },
            }
