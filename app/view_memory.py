# app/view_memory.py
"""MrCoopersPDF - Remembers each document's scroll position and zoom across tab switches and viewer/editor changes."""

from __future__ import annotations

import os
from typing import Any

from PySide6.QtCore import QEvent, QObject, QTimer
from shiboken6 import isValid

_RESTORE_DELAYS_MS = (0, 90)


def _norm(path: str) -> str:
    return os.path.normcase(os.path.normpath(os.path.abspath(path))) if path else ""


def capture_viewer(viewer: Any) -> dict | None:
    """Snapshot the viewer's top-left position in page coordinates."""
    canvas = getattr(viewer, "_canvas", None)
    sa = getattr(viewer, "_canvas_scroll", None)
    if canvas is None or sa is None or not getattr(canvas, "_entries", None) or not viewer.current_path():
        return None
    v_val = sa.verticalScrollBar().value()
    h_val = sa.horizontalScrollBar().value()
    idx = canvas.page_at_y(v_val)
    entry = canvas._entries[idx]
    z = float(canvas._zoom or 1.0)
    return {
        "path": _norm(viewer.current_path()),
        "src_page": int(getattr(entry, "src_page", idx)),
        "pdf_x": max(0.0, (h_val - canvas.page_x_offset(entry)) / z),
        "pdf_y": (v_val - entry.y_off) / z,
        "zoom_factor": float(canvas._zoom_factor or 1.0),
    }


def restore_viewer(viewer: Any, state: dict) -> None:
    """Scroll the viewer back to a captured position (only if it still shows the same file)."""
    canvas = getattr(viewer, "_canvas", None)
    sa = getattr(viewer, "_canvas_scroll", None)
    if canvas is None or sa is None or not getattr(canvas, "_entries", None):
        return
    if _norm(viewer.current_path()) != state["path"]:
        return
    idx = next(
        (i for i, en in enumerate(canvas._entries) if getattr(en, "src_page", i) == state["src_page"]),
        None,
    )
    if idx is None:
        return
    if abs(float(canvas._zoom_factor) - state["zoom_factor"]) > 1e-4:
        canvas._zoom_factor = state["zoom_factor"]
        old = {
            en.src_page: (en.pixmap or en.prev_pixmap)
            for en in canvas._entries
            if (en.pixmap or en.prev_pixmap) is not None
        }
        canvas._gen += 1
        canvas._pending.clear()
        canvas._layout_and_schedule(old_pixmaps=old)
    entry = canvas._entries[idx]
    z = float(canvas._zoom or 1.0)
    sb_v = sa.verticalScrollBar()
    sb_h = sa.horizontalScrollBar()
    target_v = int(round(entry.y_off + state["pdf_y"] * z))
    target_h = int(round(canvas.page_x_offset(entry) + state["pdf_x"] * z)) if state["pdf_x"] > 0 else sb_h.value()
    sb_v.setValue(max(0, min(target_v, sb_v.maximum())))
    sb_h.setValue(max(0, min(target_h, sb_h.maximum())))
    canvas._active_page_idx = idx
    canvas._schedule_visible()


def remembered_viewer_view(viewer: Any) -> dict | None:
    """Return the memory of a hidden viewer in the editor's viewer-view format."""
    state = getattr(viewer, "_view_memory", None)
    if not state or viewer.isVisible() or _norm(viewer.current_path()) != state["path"]:
        return None
    return {
        "page_idx": state["src_page"],
        "zoom_factor": state["zoom_factor"],
        "anchor": (state["src_page"], state["pdf_x"], state["pdf_y"], 0.0, 0.0),
    }


class ViewerViewMemory(QObject):
    """Saves a viewer panel's position when it is hidden and restores it when shown again."""

    def __init__(self, viewer: Any):
        super().__init__(viewer)
        self._viewer = viewer
        self._restoring = False

    def eventFilter(self, watched, event):
        if watched is self._viewer and not event.spontaneous():
            if event.type() == QEvent.Type.Hide and not self._restoring:
                state = capture_viewer(self._viewer)
                if state is not None:
                    self._viewer._view_memory = state
            elif event.type() == QEvent.Type.Show and getattr(self._viewer, "_view_memory", None):
                self._restoring = True
                for delay in _RESTORE_DELAYS_MS:
                    QTimer.singleShot(delay, lambda last=(delay == _RESTORE_DELAYS_MS[-1]): self._restore(last))
        return False

    def _restore(self, last: bool) -> None:
        if not isValid(self) or not isValid(self._viewer):
            return
        state = getattr(self._viewer, "_view_memory", None)
        if state and self._viewer.isVisible():
            restore_viewer(self._viewer, state)
        if last:
            self._restoring = False


def install_viewer_view_memory(viewer: Any) -> None:
    viewer._view_memory = None
    viewer._view_memory_filter = ViewerViewMemory(viewer)
    viewer.installEventFilter(viewer._view_memory_filter)


def push_editor_view_to_viewer(tab: Any) -> None:
    """Copy the editor's current position into the matching viewer tab so leaving Edit mode keeps your place."""
    canvas = getattr(tab, "_canvas", None)
    sa = getattr(tab, "_canvas_scroll", None)
    path = _norm(getattr(tab, "_doc_path", "") or "")
    if canvas is None or sa is None or not path or not getattr(canvas, "_page_offsets", None):
        return
    if getattr(canvas, "_pending_anchor", None) is not None and not canvas.isVisible():
        return
    win = tab.window()
    v_val = sa.verticalScrollBar().value()
    page = canvas.page_at_y(v_val)
    z = float(canvas._zoom or 1.0)
    for viewer in getattr(win, "_viewers", []) or []:
        paths = (_norm(viewer.current_path()), _norm(getattr(viewer, "_original_doc_path", "")))
        if path not in paths:
            continue
        viewer._view_memory = {
            "path": _norm(viewer.current_path()),
            "src_page": page,
            "pdf_x": max(0.0, sa.horizontalScrollBar().value() / z),
            "pdf_y": (v_val - canvas._page_offsets[page][0]) / z,
            "zoom_factor": float(canvas._zoom_factor or 1.0),
        }
        if viewer.isVisible():
            restore_viewer(viewer, viewer._view_memory)


class EditorViewMemory(QObject):
    """Publishes the editor position to the viewer whenever the editor is hidden."""

    def __init__(self, tab: Any):
        super().__init__(tab)
        self._tab = tab

    def eventFilter(self, watched, event):
        if watched is self._tab and event.type() == QEvent.Type.Hide and not event.spontaneous():
            push_editor_view_to_viewer(self._tab)
            self._tab._view_stale = True
        return False


def install_editor_view_memory(tab: Any) -> None:
    tab._view_stale = True
    tab._view_memory_filter = EditorViewMemory(tab)
    tab.installEventFilter(tab._view_memory_filter)
