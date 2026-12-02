"""Domain models for Random Chunk Player."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    {".mp4", ".mkv", ".mov", ".avi", ".ts", ".webm", ".m4v", ".flv", ".wmv"}
)


@dataclass
class VideoSource:
    """Represents a loaded video file and its probed media metadata."""

    id: str
    path: str
    filename: str
    duration: float
    width: int = 0
    height: int = 0
    fps: float = 0.0
    video_codec: str = ""
    audio_codec: str | None = None
    has_audio: bool = False
    display_rotation: int = 0
    color_transfer: str | None = None
    color_primaries: str | None = None
    pix_fmt: str | None = None
    is_hdr: bool = False
    playback_mode: str = "direct"

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "path": self.path,
            "filename": self.filename,
            "duration": self.duration,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "video_codec": self.video_codec,
            "audio_codec": self.audio_codec,
            "has_audio": self.has_audio,
            "display_rotation": self.display_rotation,
            "color_transfer": self.color_transfer,
            "color_primaries": self.color_primaries,
            "pix_fmt": self.pix_fmt,
            "is_hdr": self.is_hdr,
            "playback_mode": self.playback_mode,
        }


@dataclass
class ChunkItem:
    """A virtual time-slice of a VideoSource."""

    id: str
    video_id: str
    chunk_index_in_video: int
    start_seconds: float
    end_seconds: float
    completed: bool = False

    @property
    def duration(self) -> float:
        return max(0.0, self.end_seconds - self.start_seconds)

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "video_id": self.video_id,
            "chunk_index_in_video": self.chunk_index_in_video,
            "start_seconds": self.start_seconds,
            "end_seconds": self.end_seconds,
            "duration": round(self.duration, 3),
            "completed": self.completed,
        }


@dataclass
class PlayerConfig:
    """User-configurable playback settings."""

    chunk_minutes: float = 5.0
    loop_forever: bool = False
    live_mode: bool = False

    def __post_init__(self) -> None:
        if self.chunk_minutes <= 0:
            raise ValueError("chunk_minutes must be greater than 0")

    @property
    def chunk_seconds(self) -> float:
        return self.chunk_minutes * 60.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "chunk_minutes": self.chunk_minutes,
            "chunk_seconds": round(self.chunk_seconds, 3),
            "loop_forever": self.loop_forever,
            "live_mode": self.live_mode,
        }


@dataclass
class PlaybackQueue:
    """Ordered playback queue of virtual chunks."""

    chunks: list[ChunkItem] = field(default_factory=list)
    current_index: int = 0
    seed: int | None = None

    @property
    def total_chunks(self) -> int:
        return len(self.chunks)

    @property
    def completed_chunks(self) -> int:
        return sum(1 for c in self.chunks if c.completed)

    @property
    def total_duration(self) -> float:
        return sum(c.duration for c in self.chunks)

    @property
    def completed_duration(self) -> float:
        return sum(c.duration for c in self.chunks if c.completed)

    @property
    def remaining_duration(self) -> float:
        return max(0.0, self.total_duration - self.completed_duration)

    @property
    def current_chunk(self) -> ChunkItem | None:
        if 0 <= self.current_index < len(self.chunks):
            return self.chunks[self.current_index]
        return None
