"""Tests for FastAPI REST endpoints and HTTP Range streaming."""

import os
import subprocess

from fastapi.testclient import TestClient

from src.web.server import OPEN_RANGE_MAX_BYTES, create_app


def _gen_mp4(path: str, duration: int = 3) -> None:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"testsrc=duration={duration}:size=160x120:rate=24",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency=440:duration={duration}",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-shortest",
            path,
        ],
        check=True,
    )


def test_api_lifecycle_and_range_streaming(tmp_path):
    v1 = str(tmp_path / "video1.mp4")
    v2 = str(tmp_path / "video2.mp4")
    _gen_mp4(v1, duration=3)
    _gen_mp4(v2, duration=3)

    app = create_app()
    with TestClient(app) as client:
        # Health & mobile viewer routes
        r = client.get("/api/health")
        assert r.status_code == 200
        assert r.json() == {"status": "ok"}

        assert client.get("/mobile").status_code == 200
        assert client.get("/tv").status_code == 200

        # Add videos (should not auto-generate or shuffle queue)
        r = client.post("/api/videos/add", json={"paths": [v1, v2], "recursive": False})
        assert r.status_code == 200
        data = r.json()
        assert data["added"] == 2
        assert len(data["state"]["videos"]) == 2
        assert data["state"]["queue"]["total_chunks"] == 0

        # Generate queue with 1.5s chunks (0.025 min)
        r = client.post("/api/queue/generate", json={"chunk_minutes": 0.025, "seed": 42})
        assert r.status_code == 200
        q = r.json()["queue"]
        assert q["total_chunks"] == 4

        # Select & complete chunk
        r = client.post("/api/queue/select", json={"index": 1})
        assert r.status_code == 200
        assert r.json()["queue"]["current_index"] == 1

        r = client.post("/api/queue/complete", json={"index": 1, "advance": True})
        assert r.status_code == 200
        assert r.json()["queue"]["completed_chunks"] == 1
        assert r.json()["queue"]["current_index"] == 2

        # Reshuffle remaining
        r = client.post("/api/queue/reshuffle-remaining", json={"seed": 99})
        assert r.status_code == 200
        assert r.json()["queue"]["completed_chunks"] == 1
        assert r.json()["queue"]["total_chunks"] == 4

        # Reset queue
        r = client.post("/api/queue/reset", json={"seed": 10})
        assert r.status_code == 200
        assert r.json()["queue"]["completed_chunks"] == 0
        assert r.json()["queue"]["current_index"] == 0

        # Streaming HEAD
        vid = r.json()["videos"][0]["id"]
        file_size = os.path.getsize(r.json()["videos"][0]["path"])
        r_head = client.head(f"/api/stream/{vid}")
        assert r_head.status_code == 200
        assert r_head.headers["accept-ranges"] == "bytes"
        assert int(r_head.headers["content-length"]) == file_size

        # Streaming 200 OK
        r_full = client.get(f"/api/stream/{vid}")
        assert r_full.status_code == 200
        assert r_full.headers["accept-ranges"] == "bytes"
        assert len(r_full.content) == file_size

        # Streaming 206 Partial Content
        r_part = client.get(f"/api/stream/{vid}", headers={"Range": "bytes=0-1023"})
        assert r_part.status_code == 206
        assert r_part.headers["content-range"] == f"bytes 0-1023/{file_size}"
        assert len(r_part.content) == 1024

        # Open-ended range capped at OPEN_RANGE_MAX_BYTES
        r_open = client.get(f"/api/stream/{vid}", headers={"Range": "bytes=1024-"})
        assert r_open.status_code == 206
        assert len(r_open.content) == min(OPEN_RANGE_MAX_BYTES, file_size - 1024)

        # 416 Range Not Satisfiable
        r_bad = client.get(f"/api/stream/{vid}", headers={"Range": f"bytes={file_size + 100}-"})
        assert r_bad.status_code == 416

        # 404 unknown video
        assert client.get("/api/stream/unknown_id").status_code == 404

        # Remove one video, then clear
        r_del = client.delete(f"/api/videos/{vid}")
        assert r_del.status_code == 200
        assert len(r_del.json()["videos"]) == 1

        r_clr = client.post("/api/videos/clear")
        assert r_clr.status_code == 200
        assert r_clr.json()["videos"] == []
        assert r_clr.json()["queue"]["total_chunks"] == 0


def test_live_tv_mode_loop_and_fs_list(tmp_path):
    v1 = str(tmp_path / "a.mp4")
    v2 = str(tmp_path / "b.mp4")
    _gen_mp4(v1, duration=2)
    _gen_mp4(v2, duration=2)

    from src.web.state import SessionState

    state = SessionState(media_root=str(tmp_path))
    app = create_app(state=state)
    with TestClient(app) as client:
        # /api/fs/list within media_root
        r_fs = client.get("/api/fs/list")
        assert r_fs.status_code == 200
        assert len(r_fs.json()["files"]) == 2

        # Forbidden outside media_root
        assert client.get("/api/fs/list", params={"path": "/etc"}).status_code == 403

        # Generate queue first, then start 24/7 live mode -> must reuse same chunk order
        client.post("/api/videos/add", json={"paths": [v1, v2], "recursive": False})
        r_gen = client.post("/api/queue/generate", json={"chunk_minutes": 0.05})
        gen_ids = [c["id"] for c in r_gen.json()["queue"]["chunks"]]

        r_live = client.post("/api/live/start", json={"chunk_minutes": 0.05, "loop_forever": True})
        assert r_live.status_code == 200
        assert r_live.json()["live"]["active"] is True
        assert r_live.json()["live"]["cycle"] == 1
        assert [c["id"] for c in r_live.json()["state"]["queue"]["chunks"]] == gen_ids

        # Simulate time advancing past total_duration -> rolls over to cycle 2
        total_dur = state.queue.total_duration
        pos = state.get_live_position(now=state.live_started_at + total_dur + 0.5)
        assert pos["active"] is True
        assert pos["cycle"] == 2
