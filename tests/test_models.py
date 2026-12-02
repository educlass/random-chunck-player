"""Tests for domain models."""

import pytest

from src.domain.models import ChunkItem, PlaybackQueue, PlayerConfig, VideoSource


def test_chunk_item_duration():
    c = ChunkItem(id="v1:0", video_id="v1", chunk_index_in_video=0, start_seconds=10.0, end_seconds=45.5)
    assert c.duration == pytest.approx(35.5)


def test_player_config_validation():
    cfg = PlayerConfig(chunk_minutes=2.5)
    assert cfg.chunk_seconds == pytest.approx(150.0)

    with pytest.raises(ValueError):
        PlayerConfig(chunk_minutes=0)
    with pytest.raises(ValueError):
        PlayerConfig(chunk_minutes=-1)


def test_playback_queue_stats():
    chunks = [
        ChunkItem(id="v1:0", video_id="v1", chunk_index_in_video=0, start_seconds=0, end_seconds=60, completed=True),
        ChunkItem(id="v2:0", video_id="v2", chunk_index_in_video=0, start_seconds=0, end_seconds=30, completed=False),
    ]
    q = PlaybackQueue(chunks=chunks, current_index=1)
    assert q.total_chunks == 2
    assert q.completed_chunks == 1
    assert q.total_duration == pytest.approx(90.0)
    assert q.completed_duration == pytest.approx(60.0)
    assert q.remaining_duration == pytest.approx(30.0)
    assert q.current_chunk is chunks[1]


def test_video_source_to_dict():
    v = VideoSource(id="v1", path="/tmp/a.mp4", filename="a.mp4", duration=120.0)
    d = v.to_dict()
    assert d["id"] == "v1"
    assert d["filename"] == "a.mp4"
    assert d["duration"] == 120.0
