"""Tests for FFprobe, ProxyService, and file dialog URI resolution."""

import os
import subprocess
from unittest.mock import patch

import pytest

from src.services.ffprobe_service import discover_videos, probe_videos_batch
from src.services.file_dialogs import resolve_uri_to_local_path
from src.services.proxy_service import ProxyService, classify_playback_mode


def _gen_video(path: str, vcodec: str = "libx264", acodec: str = "aac", duration: int = 2) -> None:
    cmd = [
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
        vcodec,
        *(["-pix_fmt", "yuv420p"] if vcodec == "libx264" else []),
        "-c:a",
        acodec,
        "-shortest",
        path,
    ]
    subprocess.run(cmd, check=True)


def test_classify_playback_mode():
    assert classify_playback_mode(".mp4", "h264", "aac", True, False, "yuv420p") == "direct"
    assert classify_playback_mode(".mp4", "h264", "aac", True, False, "yuv422p") == "transcode"
    assert classify_playback_mode(".mp4", "h264", "aac", True, False, "yuv444p") == "transcode"
    assert classify_playback_mode(".mkv", "h264", "aac", True, False, "yuv420p") == "remux"
    assert classify_playback_mode(".avi", "mpeg4", "mp3", True, False, "yuv420p") == "transcode"
    assert classify_playback_mode(".mp4", "hevc", "aac", True, True, "yuv420p10le") == "transcode"


def test_discover_probe_and_proxy(tmp_path):
    mp4 = str(tmp_path / "clip1.mp4")
    mkv = str(tmp_path / "clip2.mkv")
    mov = str(tmp_path / "clip3.mov")
    ignored = str(tmp_path / "notes.txt")

    _gen_video(mp4, vcodec="libx264", acodec="aac")
    _gen_video(mkv, vcodec="libx264", acodec="aac")
    _gen_video(mov, vcodec="mpeg4", acodec="aac")
    with open(ignored, "w") as f:
        f.write("not a video")

    found = discover_videos([str(tmp_path)], recursive=False)
    assert len(found) == 3

    videos, errors = probe_videos_batch(found)
    assert errors == []
    assert len(videos) == 3

    by_name = {v.filename: v for v in videos}
    assert by_name["clip1.mp4"].playback_mode == "direct"
    assert by_name["clip2.mkv"].playback_mode == "remux"
    assert by_name["clip3.mov"].playback_mode == "transcode"
    assert by_name["clip1.mp4"].duration == pytest.approx(2.0, abs=0.25)

    proxy = ProxyService()
    try:
        assert proxy.get_playable_path(by_name["clip1.mp4"]) == by_name["clip1.mp4"].path
        remuxed = proxy.get_playable_path(by_name["clip2.mkv"])
        assert os.path.exists(remuxed) and remuxed.endswith(".mp4")

        transcoded = proxy.get_playable_path(by_name["clip3.mov"])
        assert os.path.exists(transcoded) and transcoded.endswith(".mp4")
        assert proxy.get_status(by_name["clip3.mov"]) == "ready"
    finally:
        proxy.cleanup_all()
        assert not proxy.cache_dir.exists()


def test_persistent_proxy_cache(tmp_path):
    mov = str(tmp_path / "clip.mov")
    _gen_video(mov, vcodec="mpeg4", acodec="aac")
    videos, _ = probe_videos_batch([mov])
    video = videos[0]

    cache_dir = tmp_path / "persistent_cache"
    p1 = ProxyService(cache_dir=str(cache_dir))
    out1 = p1.get_playable_path(video)
    assert os.path.exists(out1)
    p1.cleanup_all()
    assert cache_dir.exists()
    assert os.path.exists(out1)

    p2 = ProxyService(cache_dir=str(cache_dir))
    assert p2.get_playable_path(video) == out1
    p2.cleanup_all()


def test_resolve_uri_to_local_path():
    assert resolve_uri_to_local_path("file:///tmp/my%20video.mp4") == "/tmp/my video.mp4"
    assert resolve_uri_to_local_path("/home/edu/video.mp4") == "/home/edu/video.mp4"

    fake_gio = subprocess.CompletedProcess(
        args=["gio", "info", "smb://nas/share/vid.mp4"],
        returncode=0,
        stdout="display name: vid.mp4\nlocal path: /run/user/1000/gvfs/smb-share:server=nas,share=share/vid.mp4\n",
        stderr="",
    )
    with patch("src.services.file_dialogs.subprocess.run", return_value=fake_gio), patch(
        "src.services.file_dialogs.shutil.which", return_value="/usr/bin/gio"
    ):
        resolved = resolve_uri_to_local_path("smb://nas/share/vid.mp4")
        assert resolved == "/run/user/1000/gvfs/smb-share:server=nas,share=share/vid.mp4"
