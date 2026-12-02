"""Native Linux file, folder, and GVFS/SMB network dialogs."""

from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
from urllib.parse import unquote, urlparse

from src.domain.models import SUPPORTED_EXTENSIONS


def get_gvfs_mount_dir() -> str | None:
    """Return the user's GVFS mount directory if it exists."""
    uid = os.getuid()
    gvfs_dir = Path(f"/run/user/{uid}/gvfs")
    if gvfs_dir.is_dir():
        return str(gvfs_dir)
    return None


def resolve_uri_to_local_path(uri: str) -> str | None:
    """Resolve a local path, file:// URI, or smb:// GVFS URI to a local filesystem path."""
    if not uri:
        return None
    cleaned = uri.strip()
    if not cleaned:
        return None

    if cleaned.startswith("file://"):
        parsed = urlparse(cleaned)
        return unquote(parsed.path)

    if "://" in cleaned and shutil.which("gio"):
        res = subprocess.run(
            ["gio", "info", cleaned],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                stripped = line.strip()
                if stripped.startswith("local path:"):
                    return stripped.split("local path:", 1)[1].strip()
        return None

    return cleaned


def _zenity_available() -> bool:
    return shutil.which("zenity") is not None


def _video_filter_patterns() -> str:
    exts = sorted(SUPPORTED_EXTENSIONS)
    patterns = [f"*{ext} *{ext.upper()}" for ext in exts]
    return " ".join(patterns)


def pick_video_files(initial_dir: str | None = None) -> list[str]:
    """Open a native file picker for 1 or more video files."""
    if _zenity_available():
        cmd = [
            "zenity",
            "--file-selection",
            "--multiple",
            "--separator=\n",
            "--title=Selecionar Vídeos",
            f"--file-filter=Vídeos | {_video_filter_patterns()}",
            "--file-filter=Todos os arquivos | *",
        ]
        if initial_dir:
            cmd.append(f"--filename={initial_dir.rstrip('/')}/")
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            return []
        paths: list[str] = []
        for line in res.stdout.splitlines():
            resolved = resolve_uri_to_local_path(line)
            if resolved:
                paths.append(resolved)
        return paths

    # Fallback to tkinter
    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        files = filedialog.askopenfilenames(
            title="Selecionar Vídeos",
            initialdir=initial_dir or str(Path.home()),
            filetypes=[("Vídeos", _video_filter_patterns()), ("Todos", "*.*")],
        )
        return [str(f) for f in files]
    finally:
        root.destroy()


def pick_folder(initial_dir: str | None = None) -> str | None:
    """Open a native directory picker."""
    if _zenity_available():
        cmd = [
            "zenity",
            "--file-selection",
            "--directory",
            "--title=Selecionar Pasta de Vídeos",
        ]
        if initial_dir:
            cmd.append(f"--filename={initial_dir.rstrip('/')}/")
        res = subprocess.run(cmd, capture_output=True, text=True, check=False)
        if res.returncode != 0:
            return None
        return resolve_uri_to_local_path(res.stdout.strip())

    import tkinter as tk
    from tkinter import filedialog

    root = tk.Tk()
    root.withdraw()
    root.attributes("-topmost", True)
    try:
        folder = filedialog.askdirectory(
            title="Selecionar Pasta de Vídeos",
            initialdir=initial_dir or str(Path.home()),
        )
        return folder or None
    finally:
        root.destroy()


def pick_network_path() -> list[str]:
    """Pick a GVFS/SMB network folder or resolve an smb:// URI."""
    gvfs_dir = get_gvfs_mount_dir()
    if gvfs_dir and any(Path(gvfs_dir).iterdir()):
        folder = pick_folder(initial_dir=gvfs_dir)
        return [folder] if folder else []

    if _zenity_available():
        res = subprocess.run(
            [
                "zenity",
                "--entry",
                "--title=Abrir Pasta de Rede (SMB/GVFS)",
                "--text=Informe o caminho local montado ou URI (ex.: smb://servidor/compartilhamento):",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        if res.returncode != 0:
            return []
        resolved = resolve_uri_to_local_path(res.stdout.strip())
        return [resolved] if resolved else []

    return []
