"""Thumbnails for the review UI.

Thumbnails are cached under OUT/thumbs/<sha1 of source path>.jpg. Nothing is
ever written next to the source; the source is only read.
"""
from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

VIDEO_EXT = {".mov", ".mp4", ".m4v", ".avi", ".mpg", ".mpeg", ".3gp", ".mts",
             ".m2ts", ".wmv", ".mkv"}
TIMEOUT = 60

PLACEHOLDER_SVG = (
    '<svg xmlns="http://www.w3.org/2000/svg" width="256" height="256" '
    'viewBox="0 0 256 256"><rect width="256" height="256" fill="#e5e5e5"/>'
    '<rect x="64" y="84" width="128" height="88" rx="8" fill="none" '
    'stroke="#999" stroke-width="6"/><circle cx="128" cy="128" r="22" '
    'fill="none" stroke="#999" stroke-width="6"/>'
    '<text x="128" y="214" font-family="sans-serif" font-size="16" '
    'text-anchor="middle" fill="#888">no thumbnail</text></svg>'
).encode()


def thumb_path(src_path: str | Path, out_dir: str | Path) -> Path:
    h = hashlib.sha1(str(src_path).encode()).hexdigest()
    return Path(out_dir) / "thumbs" / f"{h}.jpg"


def is_video(src_path: str | Path) -> bool:
    return Path(src_path).suffix.lower() in VIDEO_EXT


def _run(cmd: list[str]) -> bool:
    try:
        r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                           timeout=TIMEOUT)
    except (OSError, subprocess.SubprocessError):
        return False
    return r.returncode == 0


def thumbnail(src_path: str | Path, out_dir: str | Path) -> Path | None:
    """Return the cached 256px JPEG for `src_path`, making it if needed.

    None when the source is missing or no tool could render it.
    """
    src = Path(src_path)
    dst = thumb_path(src, out_dir)
    if dst.exists() and dst.stat().st_size > 0:
        return dst
    if not src.is_file():
        return None
    dst.parent.mkdir(parents=True, exist_ok=True)
    tmp = dst.with_name(dst.stem + ".part.jpg")
    ok = False
    if is_video(src):
        ffmpeg = shutil.which("ffmpeg")
        if ffmpeg:
            ok = _run([ffmpeg, "-y", "-loglevel", "error", "-ss", "0", "-i",
                       str(src), "-frames:v", "1", "-vf",
                       "scale='min(256,iw)':'min(256,ih)':"
                       "force_original_aspect_ratio=decrease",
                       "-f", "image2", str(tmp)])
    else:
        magick = shutil.which("magick")
        if magick:
            ok = _run([magick, f"{src}[0]", "-auto-orient", "-thumbnail",
                       "256x256", f"jpg:{tmp}"])
    if ok and tmp.exists() and tmp.stat().st_size > 0:
        tmp.replace(dst)
        return dst
    tmp.unlink(missing_ok=True)
    return None
