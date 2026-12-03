"""FastAPI application with REST API and HTTP Range video streaming."""

from __future__ import annotations

from contextlib import asynccontextmanager
import asyncio
import mimetypes
import os
from pathlib import Path
import re
from typing import AsyncIterator

import anyio
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from src.services import file_dialogs
from src.services.ffprobe_service import is_supported_video
from src.web.state import SessionState

STATIC_DIR = Path(__file__).parent / "static"
STREAM_CHUNK_SIZE = 256 * 1024  # 256 KB
OPEN_RANGE_MAX_BYTES = 4 * 1024 * 1024  # 4 MB window for open-ended Range requests
_RANGE_RE = re.compile(r"^bytes=(\d*)-(\d*)$")


class AddPathsRequest(BaseModel):
    paths: list[str]
    recursive: bool = False


class FolderDialogRequest(BaseModel):
    recursive: bool = True


class ConfigRequest(BaseModel):
    chunk_minutes: float = Field(..., gt=0)
    regenerate: bool = False


class GenerateQueueRequest(BaseModel):
    chunk_minutes: float | None = Field(default=None, gt=0)
    seed: int | None = None


class SeedRequest(BaseModel):
    seed: int | None = None


class SelectChunkRequest(BaseModel):
    index: int = Field(..., ge=0)


class CompleteChunkRequest(BaseModel):
    index: int = Field(..., ge=0)
    advance: bool = True


class LiveStartRequest(BaseModel):
    chunk_minutes: float | None = Field(default=None, gt=0)
    loop_forever: bool = True
    seed: int | None = None


async def _aiter_file_range(
    path: str,
    start: int,
    end: int,
    request: Request,
) -> AsyncIterator[bytes]:
    remaining = end - start + 1
    try:
        async with await anyio.open_file(path, "rb") as f:
            await f.seek(start)
            while remaining > 0:
                if await request.is_disconnected():
                    break
                chunk = await f.read(min(STREAM_CHUNK_SIZE, remaining))
                if not chunk:
                    break
                remaining -= len(chunk)
                yield chunk
    except (asyncio.CancelledError, ConnectionResetError, BrokenPipeError):
        return


def _parse_range_header(range_header: str, file_size: int) -> tuple[int, int] | None:
    match = _RANGE_RE.match(range_header.strip())
    if not match:
        return None
    start_s, end_s = match.groups()
    if not start_s and not end_s:
        return None

    if start_s and end_s:
        start = int(start_s)
        end = min(int(end_s), file_size - 1)
    elif start_s:
        start = int(start_s)
        end = min(start + OPEN_RANGE_MAX_BYTES - 1, file_size - 1)
    else:
        suffix = int(end_s)
        if suffix <= 0:
            return None
        start = max(0, file_size - suffix)
        end = file_size - 1

    if start < 0 or start >= file_size or start > end:
        return None
    return start, end


def create_app(state: SessionState | None = None) -> FastAPI:
    session = state or SessionState()

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        try:
            yield
        finally:
            session.proxy_service.cleanup_all()

    app = FastAPI(title="Random Chunk Player", lifespan=lifespan)
    app.state.session = session

    if STATIC_DIR.is_dir():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    @app.get("/")
    def index():
        return FileResponse(str(STATIC_DIR / "index.html"))

    @app.get("/mobile")
    @app.get("/tv")
    def mobile_viewer():
        return FileResponse(str(STATIC_DIR / "mobile.html"))

    @app.get("/api/health")
    def health():
        return {"status": "ok"}

    @app.get("/api/state")
    def get_state():
        return session.to_dict()

    @app.post("/api/videos/add")
    def add_videos(req: AddPathsRequest):
        return session.add_paths(req.paths, recursive=req.recursive)

    @app.delete("/api/videos/{video_id}")
    def delete_video(video_id: str):
        return session.remove_video(video_id)

    @app.post("/api/videos/clear")
    def clear_videos():
        return session.clear_all()

    @app.post("/api/dialogs/files")
    async def dialog_files():
        paths = await anyio.to_thread.run_sync(file_dialogs.pick_video_files)
        if not paths:
            return {"cancelled": True, "added": 0, "state": session.to_dict()}
        return session.add_paths(paths, recursive=False)

    @app.post("/api/dialogs/folder")
    async def dialog_folder(req: FolderDialogRequest):
        folder = await anyio.to_thread.run_sync(file_dialogs.pick_folder)
        if not folder:
            return {"cancelled": True, "added": 0, "state": session.to_dict()}
        return session.add_paths([folder], recursive=req.recursive)

    @app.post("/api/dialogs/network")
    async def dialog_network(req: FolderDialogRequest):
        paths = await anyio.to_thread.run_sync(file_dialogs.pick_network_path)
        if not paths:
            return {"cancelled": True, "added": 0, "state": session.to_dict()}
        return session.add_paths(paths, recursive=req.recursive)

    @app.post("/api/config")
    def update_config(req: ConfigRequest):
        return session.update_config(req.chunk_minutes, regenerate=req.regenerate)

    @app.post("/api/queue/generate")
    def generate_queue(req: GenerateQueueRequest):
        return session.generate_queue(chunk_minutes=req.chunk_minutes, seed=req.seed)

    @app.post("/api/queue/reshuffle-remaining")
    def reshuffle_remaining(req: SeedRequest):
        return session.reshuffle_pending(seed=req.seed)

    @app.post("/api/queue/reset")
    def reset_queue(req: SeedRequest):
        return session.reset_queue(seed=req.seed)

    @app.post("/api/queue/select")
    def select_chunk(req: SelectChunkRequest):
        try:
            return session.select_chunk(req.index)
        except IndexError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.post("/api/queue/complete")
    def complete_chunk(req: CompleteChunkRequest):
        try:
            return session.complete_chunk(req.index, advance=req.advance)
        except IndexError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @app.get("/api/live")
    def get_live(include_state: bool = False):
        live = session.get_live_position()
        if include_state:
            return {"live": live, "state": session.to_dict()}
        return live

    @app.post("/api/live/start")
    def start_live(req: LiveStartRequest):
        state_dict = session.start_live(
            chunk_minutes=req.chunk_minutes,
            loop_forever=req.loop_forever,
            seed=req.seed,
        )
        return {"live": session.get_live_position(), "state": state_dict}

    @app.post("/api/live/stop")
    def stop_live():
        return session.stop_live()

    @app.get("/api/fs/list")
    def list_filesystem(path: str | None = None):
        root = Path(session.media_root).resolve() if session.media_root else None
        if path:
            target = Path(path).expanduser().resolve()
        elif root is not None:
            target = root
        else:
            target = Path.home().resolve()

        if root is not None and not target.is_relative_to(root):
            raise HTTPException(status_code=403, detail="Access outside media_root is forbidden")
        if not target.exists() or not target.is_dir():
            raise HTTPException(status_code=404, detail="Directory not found")

        parent_path: str | None = None
        if target.parent != target:
            if root is None or target.parent.is_relative_to(root):
                parent_path = str(target.parent)

        dirs: list[dict[str, str]] = []
        files: list[dict[str, str]] = []
        try:
            for item in sorted(target.iterdir(), key=lambda p: p.name.lower()):
                if item.name.startswith("."):
                    continue
                if item.is_dir():
                    dirs.append({"name": item.name, "path": str(item)})
                elif item.is_file() and is_supported_video(item):
                    files.append({"name": item.name, "path": str(item)})
        except PermissionError as exc:
            raise HTTPException(status_code=403, detail="Permission denied") from exc

        return {
            "path": str(target),
            "parent": parent_path,
            "dirs": dirs,
            "files": files,
        }

    @app.get("/api/videos/{video_id}/status")
    def video_status(video_id: str):
        video = session.videos.get(video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="Video not found")
        return {
            "video_id": video_id,
            "playback_mode": video.playback_mode,
            "status": session.proxy_service.get_status(video),
        }

    @app.post("/api/prewarm/{video_id}")
    def prewarm_video(video_id: str):
        video = session.videos.get(video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="Video not found")
        session.proxy_service.prewarm(video)
        return {"video_id": video_id, "status": session.proxy_service.get_status(video)}

    @app.api_route("/api/stream/{video_id}", methods=["GET", "HEAD"])
    async def stream_video(video_id: str, request: Request):
        video = session.videos.get(video_id)
        if video is None:
            raise HTTPException(status_code=404, detail="Video not found")

        try:
            playable_path = await anyio.to_thread.run_sync(
                session.proxy_service.get_playable_path, video
            )
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"Proxy failed: {exc}") from exc

        if not os.path.exists(playable_path):
            raise HTTPException(status_code=404, detail="Media file not found")

        file_size = os.path.getsize(playable_path)
        mime_type, _ = mimetypes.guess_type(playable_path)
        media_type = mime_type or "video/mp4"

        if request.method == "HEAD":
            return Response(
                status_code=200,
                media_type=media_type,
                headers={
                    "Accept-Ranges": "bytes",
                    "Content-Length": str(file_size),
                    "Cache-Control": "no-store",
                },
            )

        range_header = request.headers.get("range")
        if range_header:
            parsed = _parse_range_header(range_header, file_size)
            if parsed is None:
                raise HTTPException(
                    status_code=416,
                    detail="Range Not Satisfiable",
                    headers={"Content-Range": f"bytes */{file_size}"},
                )
            start, end = parsed
            content_length = end - start + 1
            headers = {
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(content_length),
                "Cache-Control": "no-store",
            }
            return StreamingResponse(
                _aiter_file_range(playable_path, start, end, request),
                status_code=206,
                media_type=media_type,
                headers=headers,
            )

        headers = {
            "Accept-Ranges": "bytes",
            "Content-Length": str(file_size),
            "Cache-Control": "no-store",
        }
        return StreamingResponse(
            _aiter_file_range(playable_path, 0, max(0, file_size - 1), request),
            status_code=200,
            media_type=media_type,
            headers=headers,
        )

    return app
