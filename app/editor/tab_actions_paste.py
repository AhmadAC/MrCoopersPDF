# app/editor/tab_actions_paste.py
"""MrCoopersPDF – Paste images from the clipboard straight onto the PDF as movable / resizable image objects."""

from __future__ import annotations

import os
import sys
from typing import TYPE_CHECKING, Any

import fitz
from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QCursor, QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractSpinBox, QApplication, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit, QWidget

from app.editor.clipboard_image import (
    ClipboardImage,
    clipboard_has_image,
    read_clipboard_images,
    save_image_to_temp,
)
from app.editor.tab_constants import (
    _MODE_DRAW,
    _MODE_FORMS,
    _MODE_HIGHLIGHT,
    _MODE_HIGHLIGHT_RECT,
    _MODE_NOTE,
    _MODE_REDACT,
    _MODE_SELECT,
    _MODE_TEXT,
)
from app.i18n import t

if TYPE_CHECKING:
    _Base = QWidget
else:
    _Base = object

# Modes in which an existing overlay cannot be clicked / dragged; pasting switches to Select so the
# new image can be moved and resized immediately.
_MODES_BLOCKING_OBJECT_MOVE = (
    _MODE_REDACT, _MODE_HIGHLIGHT, _MODE_HIGHLIGHT_RECT, _MODE_NOTE, _MODE_FORMS, _MODE_DRAW,
)

_DEFAULT_SCREEN_DPI = 96.0   # screenshots / web images carry no DPI: assume a normal screen
_MAX_PAGE_FRACTION = 0.60    # a pasted image is initially at most 60 % of the page width / height
_MIN_SIDE_PT = 24.0          # never create something too small to grab
_CASCADE_PT = 18.0           # offset between several images pasted in one go

_TEXT_INPUTS = (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)


def pdbg(msg: str) -> None:
    """Verbose paste tracing to the console (set MRCOOPERS_PASTE_DEBUG=0 to silence)."""
    if os.environ.get("MRCOOPERS_PASTE_DEBUG", "1") != "0":
        print(f"[paste] {msg}", file=sys.stderr, flush=True)


class TabPasteActionsMixin(_Base):
    """Ctrl+V / context-menu 'Paste Image' for the edit tab."""

    if TYPE_CHECKING:
        _canvas: Any
        _canvas_scroll: Any
        _mode_idx: int
        _text_submode: str
        _page_idx: int

        def _add(self, edit: dict, *, _from_redo: bool = False) -> None: ...
        def _status(self, msg: str) -> None: ...
        def _sync_thumbnails(self, affected_pages: set[int] | list[int] | None = None) -> None: ...
        def _set_mode_by_idx(self, idx: int) -> None: ...
        def _update_nav(self) -> None: ...

    # ── Setup ────────────────────────────────────────────────────────────

    def _install_paste_shortcut(self) -> None:
        """No-op: global Ctrl+V paste is managed by MainWindow to avoid ambiguous QShortcut conflicts."""
        self._paste_shortcut = None

    def _on_paste_shortcut(self) -> None:
        fw = QApplication.focusWidget()
        if isinstance(fw, _TEXT_INPUTS):
            return
        if isinstance(fw, QComboBox) and fw.isEditable():
            return
        self.paste_from_clipboard()

    # ── Public API ───────────────────────────────────────────────────────

    def set_options_pane_visible(self, visible: bool) -> None:
        """Show / collapse the right-hand Edit options pane (the page canvas then uses the full width)."""
        pane = getattr(self, "_ctrl_scroll", None)
        if pane is not None:
            pane.setVisible(bool(visible))

    def clipboard_has_image(self) -> bool:
        return clipboard_has_image()

    def clipboard_has_text(self) -> bool:
        cb = QApplication.clipboard()
        md = cb.mimeData() if cb is not None else None
        return bool(md is not None and md.hasText() and md.text().strip())

    def can_paste_from_clipboard(self) -> bool:
        return self.clipboard_has_image() or self.clipboard_has_text()

    def paste_from_clipboard(self, canvas_pos: QPoint | None = None) -> bool:
        """Ctrl+V: an image on the clipboard becomes a picture object, otherwise clipboard text becomes a text box."""
        cb = QApplication.clipboard()
        md = cb.mimeData() if cb is not None else None
        pdbg(f"paste_from_clipboard: formats={list(md.formats()) if md is not None else None}")
        if self.clipboard_has_image() and self.paste_image_from_clipboard(canvas_pos):
            return True
        if self.clipboard_has_text():
            ok = self.paste_text_from_clipboard(canvas_pos)
            pdbg(f"text: result={ok}; overlays now {len(self._canvas._overlays)}")
            return ok
        pdbg("nothing pasteable on the clipboard")
        self._status(t("edit.paste_image.none"))
        return False

    def paste_text_from_clipboard(self, canvas_pos: QPoint | None = None) -> bool:
        """Insert the clipboard text as a new text box (current text font / size / color) and select it."""
        c = self._canvas
        doc = getattr(c, "_doc", None)
        if doc is None or doc.page_count == 0:
            self._status(t("edit.paste_image.no_pdf"))
            return False
        txt = QApplication.clipboard().text().replace("\r\n", "\n").replace("\r", "\n").strip("\n")
        if not txt.strip():
            return False
        if c._inline_edit.isVisible():
            c._commit_inline()
        anchor = canvas_pos if canvas_pos is not None else self._paste_anchor()
        page_idx, lx, ly = c._page_and_local(anchor.x(), anchor.y())
        z = c._zoom or 1.0
        pr = doc[page_idx].rect
        size = float(self._text_size.value())
        x, y = self._unstack(page_idx, lx / z, ly / z, use_center=False)
        x = min(max(0.0, x), max(0.0, pr.width - 60.0))
        y = min(max(0.0, y), max(0.0, pr.height - size * 2))
        pdbg(f"text: {len(txt)} chars, page={page_idx}, anchor=({anchor.x()},{anchor.y()}) -> pdf ({x:.0f},{y:.0f})")
        n_before = len(c._overlays)
        c.begin_inline_text_insert(
            page_idx, fitz.Point(x, y), size, self._text_color.color_tuple(), self._text_font.currentText(),
            self._btn_bold.isChecked(), self._btn_italic.isChecked(), effects=self._current_text_effects(),
        )
        c._inline_edit.setText(txt)
        c._commit_inline()
        if len(c._overlays) <= n_before:
            return False
        self._finish_paste(page_idx, c._overlays[-1], {page_idx})
        self._status(t("edit.paste_text.done", default="Pasted text - drag to move, Ctrl+Z to undo."))
        return True

    def paste_image_from_clipboard(self, canvas_pos: QPoint | None = None) -> bool:
        """Paste every image on the clipboard onto the PDF.

        *canvas_pos* (canvas widget coordinates) is where the image is centred – the right-click position
        for the context menu. Without it the image goes under the mouse pointer when that is over the page
        area, otherwise to the centre of what is currently visible.
        Returns True when at least one image was added.
        """
        c = self._canvas
        doc = getattr(c, "_doc", None)
        if doc is None or doc.page_count == 0:
            self._status(t("edit.paste_image.no_pdf"))
            return False

        if hasattr(c, "_inline_edit") and c._inline_edit.isVisible():
            c._commit_inline()

        items = read_clipboard_images()
        if not items:
            pdbg("image: clipboard holds no readable image")
            self._status(t("edit.paste_image.none"))
            return False

        anchor = canvas_pos if canvas_pos is not None else self._paste_anchor()
        page_idx, lx, ly = c._page_and_local(anchor.x(), anchor.y())
        z = c._zoom or 1.0
        cx0, cy0 = self._unstack(page_idx, lx / z, ly / z, use_center=True)
        center = fitz.Point(cx0, cy0)
        pdbg(f"image: {len(items)} item(s), page={page_idx}, anchor=({anchor.x()},{anchor.y()}) -> pdf ({cx0:.0f},{cy0:.0f}), zoom={z:.2f}")

        added: list[dict] = []
        pages_touched: set[int] = set()
        for n, item in enumerate(items):
            path = save_image_to_temp(item.image, item.name)
            if not path:
                continue
            rect = self._initial_paste_rect(page_idx, item, center, n * _CASCADE_PT)
            edit = {"type": "image", "page": page_idx, "rect": rect, "path": path}
            self._add(edit)
            added.append(edit)
            pages_touched.add(page_idx)

        if not added:
            self._status(t("edit.paste_image.failed"))
            return False

        self._finish_paste(page_idx, added[-1], pages_touched)
        pdbg(f"image: pasted {len(added)}; overlays now {len(c._overlays)}; selected idx {c._selected_overlay_idx}; rect {tuple(round(v) for v in added[-1]['rect'])}")
        self._status(t("edit.paste_image.done", n=len(added)))
        return True

    def _finish_paste(self, page_idx: int, last: dict, pages: set[int]) -> None:
        """Select the pasted object so it can be moved / resized straight away."""
        c = self._canvas
        self._page_idx = page_idx
        if hasattr(self, "_update_nav"):
            self._update_nav()
        if self._paste_blocks_object_move():
            self._set_mode_by_idx(_MODE_SELECT)
        for idx, ov in enumerate(c._overlays):
            if ov is last:
                c._selected_overlay_idx = idx
                break
        c._active_sel_rect = None
        c.setFocus()
        c.update()
        if hasattr(c, "overlay_changed"):
            c.overlay_changed.emit()
        if hasattr(self, "_sync_thumbnails"):
            self._sync_thumbnails(pages)

    # ── Internals ────────────────────────────────────────────────────────

    def _unstack(self, page_idx: int, x: float, y: float, use_center: bool) -> tuple[float, float]:
        """Shift (x, y) down-right while another object already sits exactly there, so repeated pastes
        at an unmoved cursor fan out instead of piling up invisibly on top of each other."""
        step = _CASCADE_PT
        for _ in range(40):
            clash = False
            for ov in self._canvas._overlays:
                if ov.get("page") != page_idx or ov.get("_deleted") or ov.get("type") not in ("image", "text", "signature"):
                    continue
                r = ov.get("rect")
                if r is None:
                    continue
                ox, oy = ((r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0) if use_center else (r.x0, r.y0)
                if abs(ox - x) < 14.0 and abs(oy - y) < 14.0:
                    clash = True
                    break
            if not clash:
                break
            x += step
            y += step
        return x, y

    def _paste_blocks_object_move(self) -> bool:
        mode = getattr(self, "_mode_idx", _MODE_SELECT)
        if mode in _MODES_BLOCKING_OBJECT_MOVE:
            return True
        return mode == _MODE_TEXT and getattr(self, "_text_submode", "edit") == "add"

    def _paste_anchor(self) -> QPoint:
        """Canvas-widget coordinates to paste at: mouse pointer if over the page area, else view centre."""
        c = self._canvas
        scroll = getattr(self, "_canvas_scroll", None)
        vp = scroll.viewport() if scroll is not None else c
        local_in_vp = vp.mapFromGlobal(QCursor.pos())
        if vp.rect().contains(local_in_vp):
            return c.mapFrom(vp, local_in_vp)
        return c.mapFrom(vp, vp.rect().center())

    def _initial_paste_rect(self, page_idx: int, item: ClipboardImage, center: fitz.Point, offset: float) -> fitz.Rect:
        img = item.image
        page_rect = self._canvas._doc[page_idx].rect
        pw, ph = float(page_rect.width), float(page_rect.height)

        dpm = img.dotsPerMeterX()
        dpi = dpm * 0.0254 if dpm > 0 else _DEFAULT_SCREEN_DPI
        if dpi < 20:
            dpi = _DEFAULT_SCREEN_DPI
        w = img.width() * 72.0 / dpi
        h = img.height() * 72.0 / dpi

        scale = min(1.0, (pw * _MAX_PAGE_FRACTION) / max(w, 1e-6), (ph * _MAX_PAGE_FRACTION) / max(h, 1e-6))
        w *= scale
        h *= scale
        smallest = min(w, h)
        if smallest < _MIN_SIDE_PT:
            up = _MIN_SIDE_PT / max(smallest, 1e-6)
            w, h = w * up, h * up
        w = min(w, pw)
        h = min(h, ph)

        cx = center.x + offset
        cy = center.y + offset
        x0 = min(max(0.0, cx - w / 2.0), max(0.0, pw - w))
        y0 = min(max(0.0, cy - h / 2.0), max(0.0, ph - h))
        return fitz.Rect(x0, y0, x0 + w, y0 + h)