# app/mode_shortcuts.py
"""MrCoopersPDF - Alt+T (Add Text), Alt+E (Edit Text), Alt+H (Area Highlight), Alt+D (Draw) and Alt+L (Laser) toggle shortcuts."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from typing import Any

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut

from app.editor.tab_constants import _MODE_DRAW, _MODE_HIGHLIGHT_RECT, _MODE_SELECT, _MODE_TEXT
from app.i18n import get_highlight_opacity
from app.laser_pointer import toggle_laser_pointer
from app.view_memory import restore_viewer

_log = logging.getLogger(__name__)

ADD_TEXT_SEQ = "Alt+T"
EDIT_TEXT_SEQ = "Alt+E"
AREA_HIGHLIGHT_SEQ = "Alt+H"
DRAW_SEQ = "Alt+D"
LASER_SEQ = "Alt+L"


def install_mode_shortcuts(win: Any) -> None:
    """Register the toggle shortcuts on the main window."""
    for seq, fn in (
        (ADD_TEXT_SEQ, toggle_add_text),
        (EDIT_TEXT_SEQ, toggle_edit_text),
        (AREA_HIGHLIGHT_SEQ, toggle_area_highlight),
        (DRAW_SEQ, toggle_draw),
    ):
        sc = QShortcut(QKeySequence(seq), win)
        sc.setContext(Qt.ShortcutContext.WindowShortcut)
        sc.setAutoRepeat(False)
        sc.activated.connect(lambda w=win, f=fn: f(w))

    # Application-wide so the laser also works inside the separate slide-show window.
    laser = QShortcut(QKeySequence(LASER_SEQ), win)
    laser.setContext(Qt.ShortcutContext.ApplicationShortcut)
    laser.setAutoRepeat(False)
    laser.activated.connect(lambda w=win: toggle_laser_pointer(w))


def _active_editor(win: Any) -> Any:
    edit_idx = win._edit_tool_idx()
    if edit_idx < 0 or win._current_tool != edit_idx:
        return None
    tab = win._get_or_create_tool(edit_idx)
    canvas = getattr(tab, "_canvas", None)
    if canvas is None or not getattr(canvas, "_doc", None):
        return None
    return tab


def _active_viewer_canvas(win: Any) -> Any:
    viewer = getattr(win, "_viewer", None)
    if viewer is None or not viewer.current_path():
        return None
    return getattr(viewer, "_canvas", None)


def toggle_add_text(win: Any) -> None:
    """Enter Add Text mode, or return to the default selection tool if already in it."""
    tab = _active_editor(win)
    if tab is not None:
        canvas = tab._canvas
        if tab._mode_idx == _MODE_TEXT and canvas.is_add_text_mode():
            tab._set_mode_by_idx(_MODE_SELECT)
        else:
            tab._set_mode_by_idx(_MODE_TEXT)
            tab._set_text_submode("add")
        canvas.setFocus()
        return
    canvas = _active_viewer_canvas(win)
    if canvas is None:
        return
    canvas.set_rect_highlight_mode(False)
    canvas._interaction.menu_builder._route_to_edit_tool("add", None)
    tab = _active_editor(win)
    if tab is not None:
        tab._canvas.setFocus()


def is_edit_text_on(tab: Any) -> bool:
    """True while the editor tab is in Edit Text mode (Text mode, not the Add Text submode)."""
    canvas = getattr(tab, "_canvas", None)
    if canvas is None:
        return False
    return tab._mode_idx == _MODE_TEXT and not canvas.is_add_text_mode()


def toggle_edit_text(win: Any) -> None:
    """Enter Edit Text mode, or leave it and go back to the viewer's normal text selection."""
    tab = _active_editor(win)
    _log.info(
        "[ALT+E] pressed: in_editor=%s mode=%s submode=%s pending=%s",
        tab is not None,
        getattr(tab, "_mode_idx", None),
        getattr(tab, "_text_submode", None),
        len(tab._user_pending) if tab is not None else None,
    )
    if tab is not None:
        if is_edit_text_on(tab):
            _leave_edit_text(win, tab)
        else:
            tab._set_mode_by_idx(_MODE_TEXT)
            tab._set_text_submode("edit")
            tab._canvas.setFocus()
        return
    canvas = _active_viewer_canvas(win)
    if canvas is None:
        return
    canvas.set_rect_highlight_mode(False)
    canvas._interaction.menu_builder._route_to_edit_tool("edit", None)
    tab = _active_editor(win)
    if tab is not None:
        tab._canvas.setFocus()


def _leave_edit_text(win: Any, tab: Any) -> None:
    """Turn Edit Text off and return to the viewer's normal (flowing) text selection.

    Unsaved edits are applied to a temporary preview shown in the viewer, the same way the
    other tools do it: the tab is marked modified and Ctrl+S writes the original file.
    """
    # Leaving Text mode also commits any open inline text box.
    tab._set_mode_by_idx(_MODE_SELECT)
    tab._canvas._overlay_mgr.discard_untouched_existing()
    edits = [dict(e) for e in tab._user_pending]
    _log.info("[ALT+E] off: unsaved edits=%d doc=%r", len(edits), tab._doc_path)

    preview = ""
    if edits:
        try:
            preview = _build_preview(tab, edits)
        except Exception:
            _log.exception("[ALT+E] preview failed, staying in the editor")
            tab._status("Could not preview the edits. Save (Ctrl+S) before leaving Edit mode.")
            return

    win._activate_tool(win._edit_tool_idx())  # activating the open tool closes it
    viewer = win._viewer
    _log.info("[ALT+E] back in viewer: tool=%s file=%r", win._current_tool, viewer.current_path())

    if preview:
        position = dict(getattr(viewer, "_view_memory", None) or {})
        state = win._pipeline_state.get(id(viewer))
        old_preview = state.get("temp_path") if state else None
        # The edits now live in the preview, so the editor must reload instead of applying them twice.
        tab._close_pdf()
        win._on_pipeline_done(preview)
        _log.info("[ALT+E] viewer now shows edited preview %r", preview)
        if old_preview and old_preview != preview:
            with contextlib.suppress(OSError):
                os.unlink(old_preview)
        if position:
            position["path"] = os.path.normcase(os.path.normpath(os.path.abspath(preview)))
            viewer._view_memory = position
            QTimer.singleShot(150, lambda: restore_viewer(viewer, position))

    canvas = _active_viewer_canvas(win)
    if canvas is not None:
        canvas.setFocus()


def _build_preview(tab: Any, edits: list) -> str:
    """Write the document with *edits* applied to a temp PDF and return its path."""
    import fitz

    from app.editor.apply_edits import apply_pending_edits

    fd, path = tempfile.mkstemp(prefix="MrCoopersPDF_edit_", suffix=".pdf")
    os.close(fd)
    try:
        with fitz.open(tab._doc_path) as doc:
            if doc.needs_pass and tab._pdf_password:
                doc.authenticate(tab._pdf_password)
            apply_pending_edits(doc, edits)
            doc.save(path, garbage=4, deflate=True, encryption=fitz.PDF_ENCRYPT_KEEP)
    except Exception:
        with contextlib.suppress(OSError):
            os.unlink(path)
        raise
    return path


def toggle_area_highlight(win: Any) -> None:
    """Enter Area (rectangle) Highlight mode, or return to the default selection if already in it."""
    tab = _active_editor(win)
    if tab is not None:
        canvas = tab._canvas
        if tab._mode_idx == _MODE_HIGHLIGHT_RECT and canvas._highlight_mode:
            tab._set_mode_by_idx(_MODE_SELECT)
        else:
            tab._set_mode_by_idx(_MODE_HIGHLIGHT_RECT)
        canvas.setFocus()
        return
    canvas = _active_viewer_canvas(win)
    if canvas is None:
        return
    if canvas._rect_hi_mode:
        canvas.set_rect_highlight_mode(False)
    else:
        builder = canvas._interaction.menu_builder
        opacity = get_highlight_opacity()
        builder._current_hi_opacity = opacity
        canvas.set_rect_highlight_mode(True, builder._current_hi_color, opacity)
        canvas.setFocus()


def toggle_draw(win: Any) -> None:
    """Enter Draw (freehand pen) mode, or return to the default selection tool if already in it."""
    tab = _active_editor(win)
    if tab is not None:
        canvas = tab._canvas
        if tab._mode_idx == _MODE_DRAW and canvas._draw_mode:
            tab._set_mode_by_idx(_MODE_SELECT)
        else:
            tab._set_mode_by_idx(_MODE_DRAW)
        canvas.setFocus()
        return
    canvas = _active_viewer_canvas(win)
    if canvas is None:
        return
    canvas.set_rect_highlight_mode(False)
    canvas._interaction.menu_builder._route_to_edit_tool("draw", None)
    tab = _active_editor(win)
    if tab is not None:
        tab._canvas.setFocus()
