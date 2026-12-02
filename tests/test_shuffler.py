"""Tests for virtual chunk slicing and weighted anti-consecutive shuffling."""

import pytest

from src.domain.models import PlayerConfig, VideoSource
from src.domain.shuffler import (
    build_playback_queue,
    reshuffle_remaining,
    slice_video_into_chunks,
)


def _make_video(vid: str, duration: float) -> VideoSource:
    return VideoSource(id=vid, path=f"/tmp/{vid}.mp4", filename=f"{vid}.mp4", duration=duration)


def test_slice_exact_and_remainder():
    # 12 min = 720s with 5 min = 300s -> [0,300), [300,600), [600,720)
    v = _make_video("v1", 720.0)
    chunks = slice_video_into_chunks(v, 300.0)
    assert len(chunks) == 3
    assert [(c.start_seconds, c.end_seconds) for c in chunks] == [
        (0.0, 300.0),
        (300.0, 600.0),
        (600.0, 720.0),
    ]


def test_slice_shorter_than_chunk_size():
    v = _make_video("short", 42.5)
    chunks = slice_video_into_chunks(v, 300.0)
    assert len(chunks) == 1
    assert chunks[0].start_seconds == 0.0
    assert chunks[0].end_seconds == 42.5


def test_slice_ignores_tiny_residue():
    # 300.3s with 300s chunk -> tail is 0.3s < 0.5s, so only 1 chunk
    v = _make_video("tiny_tail", 300.3)
    chunks = slice_video_into_chunks(v, 300.0)
    assert len(chunks) == 1
    assert (chunks[0].start_seconds, chunks[0].end_seconds) == (0.0, 300.0)


def test_slice_decimal_chunk_minutes():
    v = _make_video("v1", 75.0)
    chunks = slice_video_into_chunks(v, 30.0)  # 0.5 min
    assert [(c.start_seconds, c.end_seconds) for c in chunks] == [
        (0.0, 30.0),
        (30.0, 60.0),
        (60.0, 75.0),
    ]


def test_full_coverage_no_duplicates():
    videos = [_make_video("v1", 720.0), _make_video("v2", 450.0), _make_video("v3", 95.0)]
    cfg = PlayerConfig(chunk_minutes=5.0)
    q = build_playback_queue(videos, cfg, seed=42)

    expected_ids = {"v1:0", "v1:1", "v1:2", "v2:0", "v2:1", "v3:0"}
    actual_ids = [c.id for c in q.chunks]
    assert len(actual_ids) == len(expected_ids)
    assert set(actual_ids) == expected_ids
    assert q.total_duration == pytest.approx(720.0 + 450.0 + 95.0)


def test_anti_consecutive_same_video_balanced():
    videos = [_make_video("a", 500.0), _make_video("b", 500.0), _make_video("c", 500.0)]
    cfg = PlayerConfig(chunk_minutes=1.0)  # 9 chunks per video -> 27 total
    q = build_playback_queue(videos, cfg, seed=123)

    for i in range(len(q.chunks) - 1):
        assert q.chunks[i].video_id != q.chunks[i + 1].video_id


def test_unbalanced_videos_completes_all():
    videos = [_make_video("long", 600.0), _make_video("short", 120.0)]
    cfg = PlayerConfig(chunk_minutes=1.0)  # 10 + 2 = 12 chunks
    q = build_playback_queue(videos, cfg, seed=7)
    assert q.total_chunks == 12
    assert q.total_duration == pytest.approx(720.0)


def test_deterministic_seed():
    videos = [_make_video("v1", 600.0), _make_video("v2", 600.0)]
    cfg = PlayerConfig(chunk_minutes=2.0)
    q1 = build_playback_queue(videos, cfg, seed=99)
    q2 = build_playback_queue(videos, cfg, seed=99)
    q3 = build_playback_queue(videos, cfg, seed=100)
    assert [c.id for c in q1.chunks] == [c.id for c in q2.chunks]
    assert [c.id for c in q1.chunks] != [c.id for c in q3.chunks]


def test_reshuffle_remaining_preserves_completed_and_current():
    videos = [_make_video("v1", 300.0), _make_video("v2", 300.0)]
    cfg = PlayerConfig(chunk_minutes=1.0)  # 10 chunks
    q = build_playback_queue(videos, cfg, seed=1)

    q.chunks[0].completed = True
    q.chunks[1].completed = True
    q.current_index = 2
    current_id = q.chunks[2].id
    completed_ids = [q.chunks[0].id, q.chunks[1].id]

    new_q = reshuffle_remaining(q, seed=2)
    assert [c.id for c in new_q.chunks[:2]] == completed_ids
    assert new_q.chunks[2].id == current_id
    assert new_q.current_index == 2
    assert {c.id for c in new_q.chunks} == {c.id for c in q.chunks}
