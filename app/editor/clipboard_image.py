# app/editor/clipboard_image.py
"""MrCoopersPDF – Read images from the system clipboard (Windows + Linux) and store them as temp PNG files.

Supported clipboard contents:
  * Raw bitmap data (Win+Shift+S / Snipping Tool / PrtScn, "Copy image" in browsers or image editors,
    Linux screenshot tools such as Flameshot / Spectacle / GNOME Screenshot).
  * Copied image *files* (Explorer / Nautilus / Dolphin / Thunar: ``text/uri-list``, GNOME copied-files).
  * A plain-text path to an image file (e.g. Windows "Copy as path").
  * HTML containing an inline ``data:image/...;base64`` image.
  * Linux fallback through ``wl-paste`` (Wayland) or ``xclip`` (X11) when Qt itself sees no image.
"""

from __future__ import annotations

import atexit
import base64
import contextlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid
from dataclasses import dataclass

from PySide6.QtCore import QUrl
from PySide6.QtGui import QGuiApplication, QImage, QImageReader

_IMAGE_EXTS = (
    ".png", ".jpg", ".jpeg", ".bmp", ".gif", ".webp", ".tif", ".tiff", ".ico", ".jfif",
)

# 100 megapixels – same limit used by the "Image" picker (utils_ui.check_image_size).
_MAX_PIXELS = 100_000_000

_TEMP_DIR_NAME = "MrCoopersPDF_clipboard"
_STALE_SECONDS = 2 * 24 * 3600


@dataclass
class ClipboardImage:
    """One image taken from the clipboard."""
    image: QImage
    name: str = "clipboard"
    from_file: str = ""


# ── Temp storage ────────────────────────────────────────────────────────────

def _temp_dir() -> str:
    d = os.path.join(tempfile.gettempdir(), _TEMP_DIR_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def _purge_stale() -> None:
    """Delete pasted images left behind by crashed sessions (older than two days)."""
    d = os.path.join(tempfile.gettempdir(), _TEMP_DIR_NAME)
    if not os.path.isdir(d):
        return
    cutoff = time.time() - _STALE_SECONDS
    for name in os.listdir(d):
        p = os.path.join(d, name)
        with contextlib.suppress(OSError):
            if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                os.unlink(p)


_purged_once = False
_session_files: set[str] = set()


def _remove_session_files() -> None:
    for p in list(_session_files):
        with contextlib.suppress(OSError):
            if os.path.isfile(p):
                os.unlink(p)
    _session_files.clear()
    d = os.path.join(tempfile.gettempdir(), _TEMP_DIR_NAME)
    with contextlib.suppress(OSError):
        os.rmdir(d)  # only succeeds when empty


atexit.register(_remove_session_files)


def save_image_to_temp(img: QImage, hint: str = "paste") -> str:
    """Write *img* to a fresh PNG in the temp folder and return its path ('' on failure)."""
    global _purged_once
    if img is None or img.isNull():
        return ""
    if not _purged_once:
        _purged_once = True
        _purge_stale()
    safe = re.sub(r"[^A-Za-z0-9_-]+", "_", hint)[:24] or "paste"
    name = f"{safe}_{time.strftime('%Y%m%d_%H%M%S')}_{uuid.uuid4().hex[:6]}.png"
    path = os.path.join(_temp_dir(), name)
    if not img.save(path, "PNG"):
        return ""
    _session_files.add(path)
    return path


# ── Helpers ─────────────────────────────────────────────────────────────────

def _too_big(img: QImage) -> bool:
    return img.width() * img.height() > _MAX_PIXELS


def _load_file(path: str) -> QImage | None:
    if not path or not os.path.isfile(path):
        return None
    if not path.lower().endswith(_IMAGE_EXTS):
        reader = QImageReader(path)
        if not reader.canRead():
            return None
    reader = QImageReader(path)
    reader.setAutoTransform(True)  # honour EXIF rotation
    img = reader.read()
    if img.isNull():
        return None
    return img


def _local_path(url: QUrl) -> str:
    if url.isLocalFile():
        return url.toLocalFile()
    return ""


def _images_from_urls(md) -> list[ClipboardImage]:
    out: list[ClipboardImage] = []
    for url in md.urls():
        p = _local_path(url)
        img = _load_file(p)
        if img is not None and not _too_big(img):
            out.append(ClipboardImage(img, os.path.splitext(os.path.basename(p))[0], p))
    return out


def _images_from_gnome_files(md) -> list[ClipboardImage]:
    """Nautilus puts 'x-special/gnome-copied-files' = 'copy\\nfile:///a.png\\nfile:///b.png'."""
    out: list[ClipboardImage] = []
    for fmt in ("x-special/gnome-copied-files", "x-special/nautilus-clipboard"):
        if not md.hasFormat(fmt):
            continue
        raw = bytes(md.data(fmt)).decode("utf-8", "ignore")
        for line in raw.splitlines():
            line = line.strip()
            if line.startswith("file://"):
                p = _local_path(QUrl(line))
                img = _load_file(p)
                if img is not None and not _too_big(img):
                    out.append(ClipboardImage(img, os.path.splitext(os.path.basename(p))[0], p))
        if out:
            break
    return out


def _images_from_text(md) -> list[ClipboardImage]:
    if not md.hasText():
        return []
    txt = md.text().strip()
    if not txt or len(txt) > 4096:
        return []
    out: list[ClipboardImage] = []
    for line in txt.splitlines()[:50]:
        line = line.strip().strip('"').strip("'")
        if line.startswith("file://"):
            line = _local_path(QUrl(line))
        if not line or not os.path.isabs(line):
            continue
        img = _load_file(line)
        if img is not None and not _too_big(img):
            out.append(ClipboardImage(img, os.path.splitext(os.path.basename(line))[0], line))
    return out


_DATA_URI_RE = re.compile(r"""src\s*=\s*["']data:image/[a-zA-Z0-9.+-]+;base64,([A-Za-z0-9+/=\s]+)["']""", re.I)


def _images_from_html(md) -> list[ClipboardImage]:
    if not md.hasHtml():
        return []
    out: list[ClipboardImage] = []
    for m in _DATA_URI_RE.finditer(md.html()):
        try:
            data = base64.b64decode(re.sub(r"\s+", "", m.group(1)))
        except Exception:
            continue
        img = QImage()
        if img.loadFromData(data) and not _too_big(img):
            out.append(ClipboardImage(img, "web_image"))
    return out


def _image_from_external_tool() -> QImage | None:
    """Linux fallback: ask wl-paste / xclip for a PNG (some compositors hide images from Qt)."""
    if sys.platform.startswith(("win", "darwin")):
        return None
    cmds: list[list[str]] = []
    if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-paste"):
        cmds.append(["wl-paste", "--no-newline", "--type", "image/png"])
    if shutil.which("xclip"):
        cmds.append(["xclip", "-selection", "clipboard", "-t", "image/png", "-o"])
    for cmd in cmds:
        try:
            res = subprocess.run(cmd, capture_output=True, timeout=3)
        except (OSError, subprocess.SubprocessError):
            continue
        if res.returncode == 0 and res.stdout[:4] == b"\x89PNG":
            img = QImage()
            if img.loadFromData(res.stdout, "PNG") and not _too_big(img):
                return img
    return None


# ── Public API ──────────────────────────────────────────────────────────────

def clipboard_has_image() -> bool:
    """Cheap check (no subprocess) used to decide whether to show 'Paste Image' in menus."""
    cb = QGuiApplication.clipboard()
    md = cb.mimeData() if cb is not None else None
    if md is None:
        return False
    if md.hasImage():
        return True
    if md.hasUrls():
        for url in md.urls():
            p = _local_path(url)
            if p and p.lower().endswith(_IMAGE_EXTS) and os.path.isfile(p):
                return True
    if md.hasFormat("x-special/gnome-copied-files"):
        raw = bytes(md.data("x-special/gnome-copied-files")).decode("utf-8", "ignore").lower()
        if any(ext in raw for ext in _IMAGE_EXTS):
            return True
    if md.hasHtml() and "data:image/" in md.html():
        return True
    if md.hasText():
        t = md.text().strip().strip('"').lower()
        if len(t) < 1024 and t.endswith(_IMAGE_EXTS):
            return True
    return False


def read_clipboard_images() -> list[ClipboardImage]:
    """Return every image currently on the clipboard (empty list when there is none)."""
    cb = QGuiApplication.clipboard()
    md = cb.mimeData() if cb is not None else None
    if md is not None:
        # 1. Copied files first: an Explorer/Nautilus copy also carries a small thumbnail bitmap on some
        #    platforms, and the real file is always the better source.
        files = _images_from_urls(md) or _images_from_gnome_files(md)
        if files:
            return files

        # 2. Raw bitmap (screenshots, "Copy image").
        if md.hasImage():
            img = cb.image()
            if img is not None and not img.isNull() and not _too_big(img):
                return [ClipboardImage(img, "pasted_image")]

        # 3. Text path / inline HTML image.
        found = _images_from_text(md) or _images_from_html(md)
        if found:
            return found

    # 4. Linux CLI fallback.
    img = _image_from_external_tool()
    if img is not None:
        return [ClipboardImage(img, "pasted_image")]
    return []
