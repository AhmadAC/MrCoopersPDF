# app\pdf_io.py

"""MrCoopersPDF – pdf_io: low-level atomic PDF write and writability helpers.

Extracted from :class:`app.base.BasePage` (R3) so the same safe-write
logic is shared by BOTH the tool pages (via
``BasePage._atomic_pdf_write``) and the visual editor
(``TabEditar._run``) WITHOUT either side re-implementing the tempfile +
``os.replace`` dance, the same-source guard, or the fitz/pypdf writer
dispatch.

This module is deliberately pure and low-level: it imports only stdlib
at load time (``app.i18n`` is imported lazily inside the one function
that needs a translated message). It pulls in no Qt and no other app
module, so it sits at the bottom of the dependency graph and is safe to
import from ``app.base`` and ``app.editor.tab`` alike with no import
cycle.
"""

import contextlib
import os
import stat
import sys
import tempfile
import threading
import time
from collections import OrderedDict
from typing import Iterable

__all__ = [
    "atomic_pdf_write",
    "cached_remote_bytes",
    "check_not_same_path",
    "is_path_writable",
    "is_remote_path",
    "open_pdf",
]

# ── Fast opening of PDFs that live on network shares ───────────────────────
# MuPDF reads a PDF with many small random reads. Over SMB every read is a network round
# trip, and the viewer opens the same file again for every render/thumbnail worker, so a
# 6-page scan could take many seconds to open. For network paths the file is read ONCE
# (one sequential read) into a small in-memory cache keyed by (path, mtime, size) and every
# open after that is served from memory. Local files are opened exactly as before.
_REMOTE_CACHE: "OrderedDict[tuple, bytes]" = OrderedDict()
_REMOTE_CACHE_LOCK = threading.Lock()
_REMOTE_CACHE_MAX_ENTRIES = 3
_REMOTE_CACHE_MAX_TOTAL = 256 * 1024 * 1024
_REMOTE_CACHE_MAX_FILE = 128 * 1024 * 1024
_DRIVE_REMOTE_CACHE: dict[str, bool] = {}


def is_remote_path(path: "str | os.PathLike") -> bool:
    """True for UNC paths (\\\\server\\share) and mapped network drives on Windows."""
    if sys.platform != "win32" or os.environ.get("MRCOOPERSPDF_NO_REMOTE_CACHE") == "1":
        return False
    try:
        p = os.path.normpath(os.fspath(path))
    except TypeError:
        return False
    if p.upper().startswith("\\\\?\\UNC\\"):
        return True
    if p.startswith("\\\\?\\") or p.startswith("\\\\.\\"):
        p = p[4:]
    if p.startswith("\\\\"):
        return True
    drive = os.path.splitdrive(p)[0]
    if len(drive) == 2 and drive[1] == ":":
        key = drive.upper()
        known = _DRIVE_REMOTE_CACHE.get(key)
        if known is None:
            try:
                import ctypes
                known = ctypes.windll.kernel32.GetDriveTypeW(key + "\\") == 4  # DRIVE_REMOTE
            except Exception:
                known = False
            _DRIVE_REMOTE_CACHE[key] = known
        return known
    return False


def cached_remote_bytes(path: "str | os.PathLike") -> "bytes | None":
    """Return the file's bytes (read once, then cached) for network paths, else None."""
    try:
        path = os.fspath(path)
        if not path or not is_remote_path(path):
            return None
        st = os.stat(path)
        if st.st_size > _REMOTE_CACHE_MAX_FILE:
            return None
        norm = os.path.normcase(os.path.abspath(path))
        key = (norm, st.st_mtime_ns, st.st_size)
        with _REMOTE_CACHE_LOCK:
            data = _REMOTE_CACHE.get(key)
            if data is not None:
                _REMOTE_CACHE.move_to_end(key)
                return data
            with open(path, "rb") as fh:
                data = fh.read()
            for old in [k for k in _REMOTE_CACHE if k[0] == norm]:
                del _REMOTE_CACHE[old]
            _REMOTE_CACHE[key] = data
            while (len(_REMOTE_CACHE) > _REMOTE_CACHE_MAX_ENTRIES
                   or sum(len(v) for v in _REMOTE_CACHE.values()) > _REMOTE_CACHE_MAX_TOTAL) \
                    and len(_REMOTE_CACHE) > 1:
                _REMOTE_CACHE.popitem(last=False)
            return data
    except Exception:
        return None


def open_pdf(path: "str | os.PathLike"):
    """Drop-in replacement for ``fitz.open(path)`` that is fast for files on network shares."""
    import fitz
    data = cached_remote_bytes(path)
    if data is not None:
        return fitz.open(stream=data, filetype="pdf")
    return fitz.open(path)


def is_path_writable(path: str) -> bool:
    """Return True if ``path`` appears writable via OS permissions and file attributes.

    Checks without opening a write handle so active read handles held by the
    viewer do not trigger false negatives on Windows.
    """
    if not path:
        return False
    try:
        if os.path.exists(path):
            if not os.access(path, os.W_OK):
                return False
            if sys.platform == "win32":
                attrs = getattr(os.stat(path), "st_file_attributes", 0)
                ro_flag = getattr(stat, "FILE_ATTRIBUTE_READONLY", 0x1)
                if attrs & ro_flag:
                    return False
            return True
        parent = os.path.dirname(path) or "."
        return os.path.isdir(parent) and os.access(parent, os.W_OK)
    except OSError:
        return False


def check_not_same_path(dst: str,
                        sources: "Iterable[str] | None" = None) -> None:
    """Raise RuntimeError if ``dst`` resolves to any of ``sources``.

    Shared invariant for every tool that takes a PDF in and writes
    a result back to disk: if the user picks the same path for
    input and output, opening the output for writing truncates the
    input before the writer's lazy stream reads complete and we
    get silent dataloss + corrupted output.
    """
    from app.i18n import t
    try:
        dst_real = os.path.realpath(dst)
    except OSError:
        return
    for src in (sources or ()):
        if not src:
            continue
        try:
            if os.path.realpath(src) == dst_real:
                raise RuntimeError(t("tool.err.same_source_output"))
        except OSError:
            continue


def atomic_pdf_write(writer, dst: str, *,
                     sources: "Iterable[str] | None" = None,
                     save_opts: "dict | None" = None,
                     close_writer: bool = False) -> None:
    """Write a PdfWriter (pypdf) or fitz.Document to ``dst`` atomically.

    Two defensive layers fix the silent dataloss bug where opening
    ``open(dst, "wb")`` truncates the input file BEFORE the writer's
    lazy stream reads complete (PdfWriter holds references into
    the PdfReader; same applies to fitz.Document.save() with
    incremental flags).

    1. Reject up-front if ``dst`` resolves to any path in
       ``sources`` (via ``os.path.realpath``) — this catches the
       "user picked the same path for input and output" case which
       was producing corrupt output + losing the original.

    2. Write to a same-directory tempfile and atomically rename to
       ``dst`` via :func:`os.replace` (works on POSIX and Windows).

    ``writer`` may be a pypdf ``PdfWriter`` (uses ``writer.write(fh)``)
    or a PyMuPDF ``fitz.Document`` (uses ``writer.save(tmp)``).
    Anything else with a ``.write(fh)`` method is accepted.

    ``close_writer`` closes the writer AFTER a successful save but
    BEFORE ``os.replace``. The visual editor needs this: it opens the
    document from the SAME file it may be overwriting, so on Windows
    the handle must be released before the rename or ``os.replace``
    fails with a sharing violation. The tool pages leave the writer
    open (default ``False``) — they never save back onto the input
    handle, and some reuse the writer/doc after the call.

    Raises :class:`RuntimeError` with a translated message when the
    same-source check fails; the caller's existing ``show_error``
    path surfaces it as a friendly dialog.
    """
    check_not_same_path(dst, sources)

    dst_dir = os.path.dirname(dst) or os.getcwd()
    # mkstemp returns an OS-level fd; close via os.fdopen so the
    # writer can stream into it. Same-volume placement guarantees
    # os.replace() stays atomic.
    fd, tmp = tempfile.mkstemp(suffix=".pdf", dir=dst_dir)
    # Detect fitz.Document via its module to avoid importing fitz
    # here (this module is imported by every page through BasePage).
    # Modern PyMuPDF reports module="pymupdf"; legacy versions used
    # "fitz". Both expose Document.save(path, ...).
    writer_mod = type(writer).__module__
    is_fitz_doc = (writer_mod.startswith("pymupdf")
                   or writer_mod.startswith("fitz")) and hasattr(writer, "save")
    try:
        if is_fitz_doc:
            # fitz.Document.save(path, ...) accepts a filesystem
            # path and writes through cleanly. We close the fd
            # we opened first so save() can take exclusive access.
            os.close(fd)
            writer.save(tmp, **(save_opts or {}))
        else:
            # pypdf.PdfWriter (and anything else with .write(fh))
            # streams into the open file handle.
            with os.fdopen(fd, "wb") as fh:
                writer.write(fh)
        # Release the writer's file lock (if any) before the rename —
        # see the ``close_writer`` note in the docstring. Placed
        # between save and replace to preserve the editor's original
        # save→close→replace ordering exactly.
        if close_writer:
            writer.close()

        # On Windows, releasing file handles or transient OS indexer locks
        # can briefly delay atomic replacement. Retry briefly before raising.
        for attempt in range(5):
            try:
                os.replace(tmp, dst)
                break
            except PermissionError:
                if attempt == 4 or sys.platform != "win32":
                    raise
                time.sleep(0.05)
    except Exception:
        with contextlib.suppress(Exception):
            if os.path.exists(tmp):
                os.unlink(tmp)
        raise