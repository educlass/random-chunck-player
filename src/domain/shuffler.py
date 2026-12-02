"""Virtual chunk slicing and weighted anti-consecutive shuffling."""

from __future__ import annotations

import random

from src.domain.models import ChunkItem, PlaybackQueue, PlayerConfig, VideoSource

MIN_RESIDUE_SECONDS: float = 0.5


def slice_video_into_chunks(video: VideoSource, chunk_seconds: float) -> list[ChunkItem]:
    """Slice a VideoSource into contiguous virtual chunks without modifying disk files.

    The last chunk keeps whatever remainder time exists, unless the remaining
    tail after a full chunk is strictly less than ``MIN_RESIDUE_SECONDS`` (0.5s).
    Videos shorter than ``chunk_seconds`` produce a single chunk ``[0, duration)``.
    """
    if chunk_seconds <= 0:
        raise ValueError("chunk_seconds must be greater than 0")
    if video.duration <= 0:
        return []

    chunks: list[ChunkItem] = []
    start = 0.0
    idx = 0

    while start < video.duration:
        if idx > 0 and (video.duration - start) < MIN_RESIDUE_SECONDS:
            break
        end = min(start + chunk_seconds, video.duration)
        chunks.append(
            ChunkItem(
                id=f"{video.id}:{idx}",
                video_id=video.id,
                chunk_index_in_video=idx,
                start_seconds=round(start, 3),
                end_seconds=round(end, 3),
            )
        )
        if end >= video.duration:
            break
        start = end
        idx += 1

    return chunks


def shuffle_chunks_weighted(
    chunks: list[ChunkItem],
    seed: int | None = None,
    last_video_id: str | None = None,
) -> list[ChunkItem]:
    """Shuffle chunks 100% randomly without repetition, avoiding consecutive same-video chunks.

    Uses weighted random selection proportional to each video's remaining chunk count
    so shorter videos are not exhausted too early.
    """
    if not chunks:
        return []

    rng = random.Random(seed)
    buckets: dict[str, list[ChunkItem]] = {}
    for chunk in chunks:
        buckets.setdefault(chunk.video_id, []).append(chunk)

    for bucket in buckets.values():
        rng.shuffle(bucket)

    result: list[ChunkItem] = []
    prev_video_id = last_video_id

    while True:
        non_empty = [vid for vid, items in buckets.items() if items]
        if not non_empty:
            break

        candidates = [vid for vid in non_empty if vid != prev_video_id]
        if not candidates:
            candidates = non_empty

        weights = [len(buckets[vid]) for vid in candidates]
        chosen_vid = rng.choices(candidates, weights=weights, k=1)[0]
        result.append(buckets[chosen_vid].pop())
        prev_video_id = chosen_vid

    return result


def build_playback_queue(
    videos: list[VideoSource],
    config: PlayerConfig,
    seed: int | None = None,
) -> PlaybackQueue:
    """Slice all videos according to config and build a shuffled PlaybackQueue."""
    all_chunks: list[ChunkItem] = []
    for video in videos:
        all_chunks.extend(slice_video_into_chunks(video, config.chunk_seconds))

    shuffled = shuffle_chunks_weighted(all_chunks, seed=seed)
    return PlaybackQueue(chunks=shuffled, current_index=0, seed=seed)


def reshuffle_remaining(
    queue: PlaybackQueue,
    seed: int | None = None,
) -> PlaybackQueue:
    """Reshuffle only pending (uncompleted) chunks while preserving completed ones.

    If ``current_index`` points to an uncompleted chunk, it is kept in place
    right after the completed chunks so current playback is not interrupted,
    and all other pending chunks are reshuffled after it.
    """
    completed = [c for c in queue.chunks if c.completed]
    current = queue.current_chunk

    if current is not None and not current.completed:
        pending_others = [
            c for c in queue.chunks if not c.completed and c.id != current.id
        ]
        reshuffled_others = shuffle_chunks_weighted(
            pending_others,
            seed=seed,
            last_video_id=current.video_id,
        )
        new_chunks = [*completed, current, *reshuffled_others]
        new_index = len(completed)
    else:
        pending = [c for c in queue.chunks if not c.completed]
        last_vid = completed[-1].video_id if completed else None
        reshuffled = shuffle_chunks_weighted(pending, seed=seed, last_video_id=last_vid)
        new_chunks = [*completed, *reshuffled]
        new_index = len(completed) if reshuffled else max(0, len(new_chunks) - 1)

    return PlaybackQueue(chunks=new_chunks, current_index=new_index, seed=seed)
