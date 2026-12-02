"""Desktop launcher: starts Uvicorn on a free local port and opens an app window."""

from __future__ import annotations

import argparse
import logging
import os
import shutil
import socket
import subprocess
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from src.domain.models import PlayerConfig
from src.services.proxy_service import ProxyService
from src.web.server import create_app
from src.web.state import SessionState


def find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def find_chromium_binary() -> str | None:
    candidates = (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "brave-browser",
        "brave",
        "microsoft-edge",
        "microsoft-edge-stable",
    )
    for name in candidates:
        path = shutil.which(name)
        if path:
            return path
    return None


def open_app_window(url: str) -> subprocess.Popen[bytes] | None:
    binary = find_chromium_binary()
    if binary:
        return subprocess.Popen(
            [binary, f"--app={url}", "--window-size=1280,820"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    webbrowser.open(url)
    return None


def _wait_for_health(url: str, timeout: float = 10.0) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=1.0) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            time.sleep(0.1)
    return False


def _get_lan_ip() -> str | None:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            return s.getsockname()[0]
    except OSError:
        return None


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Random Chunk Player")
    parser.add_argument("--host", type=str, default="127.0.0.1", help="Host to bind (use 0.0.0.0 for LAN)")
    parser.add_argument("--port", type=int, default=0, help="Port to bind (0 = auto)")
    parser.add_argument("--no-browser", action="store_true", help="Do not open a browser window")
    parser.add_argument("--media-dir", action="append", default=None, help="Directory or file to load on startup")
    parser.add_argument("--chunk-minutes", type=float, default=None, help="Chunk duration in minutes")
    parser.add_argument("--live", action="store_true", help="Start 24/7 Virtual Clock broadcast on startup")
    parser.add_argument("--loop", action="store_true", help="Enable infinite loop")
    parser.add_argument("--cache-dir", type=str, default=None, help="Persistent proxy cache directory")
    parser.add_argument("--media-root", type=str, default=None, help="Root directory for web folder browser")
    parser.add_argument("--log-level", type=str, default="info", help="Uvicorn log level (info, warning, debug)")
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
        datefmt="%H:%M:%S",
    )
    logger = logging.getLogger("rcp.launcher")
    for bin_name in ("ffmpeg", "ffprobe"):
        if not shutil.which(bin_name):
            logger.warning("%s not found in PATH! Install with: sudo apt install -y ffmpeg", bin_name)

    port = args.port or find_free_port()
    local_url = f"http://127.0.0.1:{port}"

    proxy_service = ProxyService(cache_dir=args.cache_dir)
    state = SessionState(proxy_service=proxy_service, media_root=args.media_root)

    if args.chunk_minutes is not None:
        state.config = PlayerConfig(
            chunk_minutes=args.chunk_minutes,
            loop_forever=args.loop or args.live,
            live_mode=args.live,
        )
    elif args.loop or args.live:
        state.config.loop_forever = True

    if args.media_dir:
        state.add_paths(args.media_dir, recursive=True)

    if args.live and state.videos:
        state.start_live(chunk_minutes=args.chunk_minutes, loop_forever=True)

    app = create_app(state=state)

    config = uvicorn.Config(
        app,
        host=args.host,
        port=port,
        log_level=args.log_level,
        timeout_graceful_shutdown=2,
    )
    server = uvicorn.Server(config)

    has_display = bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    if not args.no_browser and args.host != "0.0.0.0" and has_display:
        def _launch_ui() -> None:
            if _wait_for_health(local_url):
                open_app_window(local_url)

        threading.Thread(target=_launch_ui, daemon=True).start()

    print(f"Random Chunk Player running at {local_url}")
    if args.host == "0.0.0.0":
        lan_ip = _get_lan_ip()
        if lan_ip:
            print(f"LAN access: http://{lan_ip}:{port}")
    try:
        server.run()
    except KeyboardInterrupt:
        print("\nEncerrando Random Chunk Player...")
    finally:
        app.state.session.proxy_service.cleanup_all()
