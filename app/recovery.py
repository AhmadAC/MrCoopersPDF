"""Automatic session recovery: instead of asking "save changes?" when the app closes, unsaved work is
written to <parent of app folder>/0_mrcpdf_gen/unsaved-<month>-<day>-<year>.pdf, and recovery files older than a week
are deleted automatically.

Change RECOVERY_DIR / KEEP_DAYS below if you want a different folder or retention.
"""
from __future__ import annotations

import contextlib
import glob
import logging
import os
import shutil
import time
from datetime import datetime
from pathlib import Path

_log = logging.getLogger(__name__)

# Generated files live OUTSIDE the codebase: <project>/app/recovery.py -> parents[2] is the folder that
# contains the project folder (e.g. E:\2027\MrCooperSuite), so we get E:\2027\MrCooperSuite\0_mrcpdf_gen
RECOVERY_DIR_NAME = "0_mrcpdf_gen"
_PROJECT_DIR = Path(__file__).resolve().parent.parent
RECOVERY_DIR = str(_PROJECT_DIR.parent / RECOVERY_DIR_NAME)
_LEGACY_RECOVERY_DIR = str(_PROJECT_DIR / "0_Recovery")
KEEP_DAYS = 7
FILE_PREFIX = "unsaved"


def _migrate_legacy_dir() -> None:
    """One-time move of files from the old in-project 0_Recovery folder into the new folder."""
    old = _LEGACY_RECOVERY_DIR
    if not os.path.isdir(old):
        return
    _log.info("[RECOVERY] migrating legacy folder %s -> %s", old, RECOVERY_DIR)
    os.makedirs(RECOVERY_DIR, exist_ok=True)
    for name in os.listdir(old):
        src = os.path.join(old, name)
        dst = os.path.join(RECOVERY_DIR, name)
        try:
            if os.path.exists(dst):
                base, ext = os.path.splitext(name)
                dst = os.path.join(RECOVERY_DIR, f"{base}_migrated{ext}")
            shutil.move(src, dst)
            _log.info("[RECOVERY] moved %s -> %s", src, dst)
        except OSError as exc:
            _log.warning("[RECOVERY] could not move %s: %s", src, exc)
    with contextlib.suppress(OSError):
        os.rmdir(old)
        _log.info("[RECOVERY] removed empty legacy folder %s", old)


def recovery_dir() -> str:
    os.makedirs(RECOVERY_DIR, exist_ok=True)
    _migrate_legacy_dir()
    _log.debug("[RECOVERY] using folder %s", RECOVERY_DIR)
    return RECOVERY_DIR


def _new_recovery_path() -> str:
    """unsaved-12-2-2026.pdf (month-day-year, no zero padding); _2, _3 ... if it already exists."""
    now = datetime.now()
    stem = f"{FILE_PREFIX}-{now.month}-{now.day}-{now.year}"
    folder = recovery_dir()
    path = os.path.join(folder, f"{stem}.pdf")
    n = 2
    while os.path.exists(path):
        path = os.path.join(folder, f"{stem}_{n}.pdf")
        n += 1
    return path


def purge_old_recovery(days: int = KEEP_DAYS) -> int:
    """Delete unsaved* files in the recovery folder that are older than `days`. Returns how many were removed."""
    folder = RECOVERY_DIR
    if not os.path.isdir(folder):
        return 0
    cutoff = time.time() - days * 86400
    removed = 0
    for p in glob.glob(os.path.join(glob.escape(folder), FILE_PREFIX + "*")):
        try:
            if os.path.isfile(p) and os.path.getmtime(p) < cutoff:
                os.unlink(p)
                removed += 1
        except OSError as exc:
            _log.warning("Recovery cleanup could not delete %s: %s", p, exc)
    if removed:
        _log.info("Recovery cleanup removed %d old file(s) from %s", removed, folder)
    return removed


def _norm(p: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(p))) if p else ""


def _save_edits_to_recovery(doc_path: str, password: str, edits: list) -> str | None:
    """Apply pending edits to a copy of doc_path and write it into the recovery folder."""
    import fitz
    from app.editor.apply_edits import apply_pending_edits
    from app.pdf_io import atomic_pdf_write

    doc = fitz.open(doc_path)
    try:
        if doc.needs_pass and password:
            doc.authenticate(password)
        apply_pending_edits(doc, edits)
        dest = _new_recovery_path()
        atomic_pdf_write(doc, dest, save_opts=dict(garbage=4, deflate=True), close_writer=True)
        return dest
    finally:
        with contextlib.suppress(Exception):
            if not getattr(doc, "is_closed", False):
                doc.close()


def save_session_to_recovery(win) -> list[str]:
    """Save every unsaved document of the main window into the recovery folder (no dialogs).

    Never raises: a failure for one document is logged and the others are still saved.
    """
    from app.window_actions import _has_dirty_user_pending

    saved: list[str] = []
    covered_temp: set[str] = set()

    # 1. Editor tab: current document + any other documents whose edits are cached.
    try:
        edit_idx = win._edit_tool_idx()
        edit_w = win.stack.widget(edit_idx) if edit_idx >= 0 else None
        if edit_w is not None and not getattr(edit_w, "_is_lazy_placeholder", False) and hasattr(edit_w, "_user_pending"):
            canvas = getattr(edit_w, "_canvas", None)
            with contextlib.suppress(Exception):
                if canvas is not None and canvas._inline_edit.isVisible():
                    canvas._commit_inline()
            with contextlib.suppress(Exception):
                if canvas is not None:
                    canvas._overlay_mgr.discard_untouched_existing()

            cur_path = getattr(edit_w, "_doc_path", None)
            pwd = getattr(edit_w, "_pdf_password", "") or ""
            if cur_path and os.path.isfile(cur_path) and edit_w._user_pending:
                try:
                    dest = _save_edits_to_recovery(cur_path, pwd, list(edit_w._user_pending))
                    if dest:
                        saved.append(dest)
                        covered_temp.add(_norm(cur_path))
                except Exception:
                    _log.exception("Recovery: could not save the open editor document %s", cur_path)

            for st_path, st in dict(getattr(edit_w, "_doc_states", {}) or {}).items():
                if _norm(st_path) == _norm(cur_path or ""):
                    continue
                pending = st.get("pending", [])
                if not os.path.isfile(st_path) or not _has_dirty_user_pending(pending):
                    continue
                user_edits = [
                    e for e in pending
                    if not e.get("_existing") or e.get("_dirty") or e.get("_deleted") or e.get("type") == "delete_annot"
                ]
                try:
                    dest = _save_edits_to_recovery(st_path, st.get("password", "") or "", user_edits)
                    if dest:
                        saved.append(dest)
                        covered_temp.add(_norm(st_path))
                except Exception:
                    _log.exception("Recovery: could not save cached editor document %s", st_path)
    except Exception:
        _log.exception("Recovery: editor session could not be saved")

    # 2. Viewer tabs with unsaved page changes (rotate / delete / highlight ... live in a temp file).
    try:
        for v in list(getattr(win, "_viewers", [])):
            ps = win._pipeline_state.get(id(v)) if hasattr(win, "_pipeline_state") else None
            tmp = (ps or {}).get("temp_path")
            if not tmp or not os.path.isfile(tmp) or _norm(tmp) in covered_temp:
                continue
            try:
                dest = _new_recovery_path()
                shutil.copy2(tmp, dest)
                saved.append(dest)
            except Exception:
                _log.exception("Recovery: could not copy %s", tmp)
    except Exception:
        _log.exception("Recovery: viewer sessions could not be saved")

    # Make the recovery files show up in Recent Files so they can be reopened with one click.
    # Oldest first, so the most recently written file ends up on top of the list.
    from app.i18n import add_recent_file

    for p in saved:
        _log.info("Recovery: saved unsaved session to %s", p)
        try:
            add_recent_file(p)
        except Exception:
            _log.exception("Recovery: could not add %s to recent files", p)
    return saved
