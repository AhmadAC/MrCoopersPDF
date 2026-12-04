# app/editor/canvas_inline_keys.py
"""Keyboard and right-click behaviour for the inline text box: Ctrl+Arrow nudge, Ctrl +/- resize, right-click exit."""

from __future__ import annotations

import time
from typing import Any

from PySide6.QtCore import QEvent, Qt
from PySide6.QtWidgets import QApplication

from app.editor.canvas_events_helpers import _find_tab_editar
from app.editor.tab_constants import _MODE_SELECT

_ARROWS = {
    Qt.Key.Key_Left: (-1.0, 0.0),
    Qt.Key.Key_Right: (1.0, 0.0),
    Qt.Key.Key_Up: (0.0, -1.0),
    Qt.Key.Key_Down: (0.0, 1.0),
}
_GROW_KEYS = (Qt.Key.Key_Plus, Qt.Key.Key_Equal)
_SHRINK_KEYS = (Qt.Key.Key_Minus, Qt.Key.Key_Underscore)
_RIGHT_CLICK_WINDOW_S = 0.75


def _is_movable(mgr: Any) -> bool:
    """Only boxes the user added can be moved; original PDF text stays where it is."""
    if mgr.mode == "insert":
        return mgr.insert_point is not None
    return bool(mgr.mode == "edit" and mgr.target_overlay and mgr.target_overlay.get("type") == "text")


def handle_inline_ctrl_key(mgr: Any, event: Any) -> bool:
    """Handle Ctrl+Arrow and Ctrl +/- for the inline editor. Returns True if the event was consumed."""
    etype = event.type()
    if etype not in (QEvent.Type.ShortcutOverride, QEvent.Type.KeyPress):
        return False
    mods = event.modifiers()
    if not (mods & Qt.KeyboardModifier.ControlModifier) or (mods & Qt.KeyboardModifier.MetaModifier):
        return False
    key = event.key()
    is_nudge = key in _ARROWS and _is_movable(mgr)
    is_resize = key in _GROW_KEYS or key in _SHRINK_KEYS
    if not (is_nudge or is_resize):
        return False
    event.accept()
    if etype == QEvent.Type.KeyPress:
        if is_nudge:
            step = 15.0 if (mods & Qt.KeyboardModifier.ShiftModifier) else (
                1.0 if (mods & Qt.KeyboardModifier.AltModifier) else 4.0
            )
            ux, uy = _ARROWS[key]
            nudge_inline_box(mgr, ux * step, uy * step)
        else:
            resize_inline_text(mgr, 1.10 if key in _GROW_KEYS else 0.90)
    return True


def nudge_inline_box(mgr: Any, dx: float, dy: float) -> None:
    """Move the open text box by (dx, dy) PDF points, keeping its anchor on the page."""
    c = mgr.canvas
    if not (0 <= mgr.page_idx < len(c._page_offsets)):
        return
    z = c._zoom or 1.0
    _yo, pw, ph = c._page_offsets[mgr.page_idx]
    max_x, max_y = pw / z, ph / z
    if mgr.mode == "insert" and mgr.insert_point is not None:
        px, py = mgr.insert_point
        mgr.insert_point = (
            max(0.0, min(max_x - 4.0, px + dx)),
            max(0.0, min(max_y - 4.0, py + dy)),
        )
    elif mgr.mode == "edit" and mgr.span is not None:
        bb = list(mgr.span["bbox"])
        dx = max(-bb[0], min(max(-bb[0], max_x - 4.0 - bb[0]), dx))
        dy = max(-bb[1], min(max(-bb[1], max_y - 4.0 - bb[1]), dy))
        mgr.span["bbox"] = [bb[0] + dx, bb[1] + dy, bb[2] + dx, bb[3] + dy]
        origin = mgr.span.get("origin")
        if origin:
            mgr.span["origin"] = [origin[0] + dx, origin[1] + dy]
        mgr.span["_moved"] = True
    else:
        return
    mgr.reposition()
    c.update()


def resize_inline_text(mgr: Any, factor: float) -> None:
    """Grow or shrink the font size of the open text box."""
    if mgr.mode == "insert":
        current = float(mgr.insert_size)
    elif mgr.mode == "edit" and mgr.span is not None:
        current = float(mgr.span.get("font_size") or mgr.span.get("size") or 0)
        if current <= 0:
            bb = mgr.span["bbox"]
            current = max(6.0, float(bb[3] - bb[1]) * 0.75)
    else:
        return
    new_size = max(4.0, min(220.0, round(current * factor, 2)))
    if mgr.mode == "insert":
        mgr.insert_size = new_size
        mgr._style_inline_insert(preserve_runs=True)
    else:
        mgr.span["size"] = new_size
        mgr.span["font_size"] = new_size
        mgr._style_inline_edit(mgr.span, preserve_runs=True)
    mgr.reposition()
    tab = _find_tab_editar(mgr.canvas)
    spin = getattr(tab, "_text_size", None)
    if spin is not None:
        spin.blockSignals(True)
        spin.setValue(type(spin.value())(round(new_size)))
        spin.blockSignals(False)
    mgr.canvas.update()


def note_focus_lost(canvas: Any) -> None:
    """Remember that a right-click closed the text box (Qt moves focus before delivering the press)."""
    if QApplication.mouseButtons() & Qt.MouseButton.RightButton:
        canvas._rclick_closed_box_at = time.monotonic()


def exit_text_box_on_right_click(canvas: Any, e: Any) -> bool:
    """On a right-click away from an open text box: commit it, leave Add Text, and swallow the context menu."""
    closed_at = getattr(canvas, "_rclick_closed_box_at", 0.0)
    canvas._rclick_closed_box_at = 0.0
    if e.button() != Qt.MouseButton.RightButton:
        canvas._suppress_next_context_menu = False
        return False
    still_open = canvas._inline_edit.isVisible()
    if not still_open and not (closed_at and time.monotonic() - closed_at < _RIGHT_CLICK_WINDOW_S):
        canvas._suppress_next_context_menu = False
        return False
    if still_open:
        canvas._commit_inline()
    canvas._drag_start = None
    canvas._drag_end = None
    canvas._drag_rect = None
    canvas._selected_overlay_idx = -1
    canvas._suppress_next_context_menu = True
    tab = _find_tab_editar(canvas)
    if tab is not None:
        tab._set_mode_by_idx(_MODE_SELECT)
    else:
        canvas.set_text_mode(False)
        canvas.mode_change_requested.emit(_MODE_SELECT)
    canvas.update()
    e.accept()
    return True


__all__ = [
    "exit_text_box_on_right_click",
    "handle_inline_ctrl_key",
    "note_focus_lost",
    "nudge_inline_box",
    "resize_inline_text",
]
