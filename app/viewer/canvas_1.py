# app/viewer/canvas_1.py
"""MrCoopersPDF – _SelectCanvas: continuous-scroll visual PDF viewer canvas with zoom, highlights, signatures, and notes."""

from __future__ import annotations

import contextlib
import json
import os
from typing import Any

import fitz
from PySide6.QtCore import QPoint, QPointF, QRect, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QCursor, QPixmap
from PySide6.QtWidgets import QApplication, QSizePolicy, QWidget

from app.constants import BG_INNER, _LN
from app.editor.dialogs import _SignatureDialog, load_signature_pixmap
from app.highlight_colors import COLOR_SHORTCUTS
from app.i18n import _CONFIG_PATH, _update_config, get_highlight_opacity
from app.viewer.canvas_interaction import CanvasInteractionHandler
from app.viewer.canvas_painter import CanvasPainter
from app.viewer.pinyin_hover import PinyinHover
from app.viewer.canvas_worker import (
    _BUFFER_PGS,
    _MAX_THREADS,
    _PAGE_GAP,
    _PageEntry,
    _PageJob,
    _RenderSignals,
)

_PDF_ANNOT_TEXT: int = getattr(fitz, "PDF_ANNOT_TEXT", 0)


class _SelectCanvas(QWidget):
    """Continuous-scroll PDF viewer canvas supporting text selection, search highlights,
    page notes, cropping, live signature placement, and smooth flash-free zooming."""

    zoom_changed = Signal(int)
    doc_replaced = Signal(object)
    crop_selected = Signal(int, object)
    crop_applied = Signal()
    crop_undo_requested = Signal()
    crop_redo_requested = Signal()
    page_action_requested = Signal(str, object)
    text_copied = Signal(str)
    signature_committed = Signal(int, object, str)

    HANDLE_NONE = 0
    HANDLE_TL = 1
    HANDLE_TR = 2
    HANDLE_BL = 3
    HANDLE_BR = 4

    _saved_zoom_factor_pref: float | None = None

    def __init__(self):
        super().__init__()
        self._doc = None
        self._path = ""
        self._password = ""
        self._entries: list[Any] = []
        self._active_page_idx: int = 0

        if _SelectCanvas._saved_zoom_factor_pref is None:
            try:
                if os.path.isfile(_CONFIG_PATH):
                    with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
                        cfg = json.load(f)
                        val = cfg.get("viewer_zoom_factor")
                        if val is not None:
                            _SelectCanvas._saved_zoom_factor_pref = max(0.2, min(8.0, float(val)))
            except Exception:
                pass
            if _SelectCanvas._saved_zoom_factor_pref is None:
                _SelectCanvas._saved_zoom_factor_pref = 1.0

        self._zoom_factor = _SelectCanvas._saved_zoom_factor_pref or 1.0
        self._zoom = 1.0
        self._base_avail = 1000
        self._gen = 0
        self._pending: set[int] = set()
        self._bg_color = BG_INNER
        self._night_mode = False
        self._page_rotations: dict[int, int] = {}
        self._page_crops: dict[int, tuple[float, float, float, float]] = {}
        self._page_order: list[int] | None = None
        self._search_highlights: list = []
        self._search_current: int = -1
        self._sel_rects: list[QRect] = []
        self._sel_text: str = ""
        self._drag_start: QPoint | None = None
        self._drag_end: QPoint | None = None
        self._open_note: tuple[int, int] | None = None
        self._crop_mode = False
        self._crop_preview: dict | None = None
        self._crop_active_page = 0
        self._crop_drag_start: QPoint | None = None
        self._crop_drag_cur: QPoint | None = None
        self._numbers_preview: dict | None = None
        self._screen_signal_window = None

        self._rect_hi_mode: bool = False
        self._rect_hi_color: tuple[float, float, float] = (1.0, 1.0, 0.0)
        self._rect_hi_opacity: float = get_highlight_opacity()
        self._rect_hi_drag_start: QPoint | None = None
        self._rect_hi_drag_cur: QPoint | None = None
        self._suppress_next_context_menu: bool = False

        self._placing_signature: bool = False
        self._placing_sig_path: str = ""
        self._placing_sig_pixmap = None
        self._sig_cursor_pos: QPoint | None = None
        self._active_sig: dict | None = None

        self._render_signals = _RenderSignals()
        self._render_signals.page_ready.connect(self._on_page_ready)
        self._interaction = CanvasInteractionHandler(self)
        self._pinyin_hover = PinyinHover(self)

        self._render_debounce_timer = QTimer(self)
        self._render_debounce_timer.setSingleShot(True)
        self._render_debounce_timer.setInterval(40)
        self._render_debounce_timer.timeout.connect(self._schedule_visible_now)

        self.setMouseTracking(True)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
        self.setMinimumSize(300, 400)

    def select_all(self):
        self._interaction.select_all()

    def page_x_offset(self, entry) -> int:
        if not entry:
            return 0
        return max(0, (self.width() - entry.w) // 2)

    def _save_zoom_pref(self) -> None:
        type(self)._saved_zoom_factor_pref = self._zoom_factor
        try:
            val = self._zoom_factor
            _update_config(lambda cfg: cfg.__setitem__("viewer_zoom_factor", val))
        except Exception:
            pass

    def get_viewport_width(self) -> int:
        sa = self._get_scroll_area()
        if sa and sa.viewport() and sa.viewport().width() > 100:
            return sa.viewport().width()
        p = self.parentWidget()
        while p:
            if p.width() > 200:
                return max(400, p.width() - 32)
            p = p.parentWidget()
        screen = QApplication.primaryScreen()
        if screen:
            return max(600, screen.availableGeometry().width() - 280)
        return 1200

    def set_dark_mode(self, dark: bool):
        self._bg_color = BG_INNER if dark else _LN
        self.update()

    def set_night_mode(self, night: bool):
        if self._night_mode == night:
            return
        self._night_mode = night
        self._invalidate_and_relayout(preserve_pixmaps=False)

    def set_crop_mode(self, active: bool):
        self._crop_mode = active
        if active:
            self._rect_hi_mode = False
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.IBeamCursor)
            self._crop_drag_start = None
            self._crop_drag_cur = None
        self.update()

    def set_rect_highlight_mode(
        self,
        active: bool,
        color: tuple[float, float, float] = (1.0, 1.0, 0.0),
        opacity: float | None = None,
    ):
        self._rect_hi_mode = active
        self._rect_hi_color = color
        if opacity is not None:
            self._rect_hi_opacity = max(0.05, min(1.0, float(opacity)))
        if active:
            self._crop_mode = False
            self.setCursor(Qt.CursorShape.CrossCursor)
        else:
            self.setCursor(Qt.CursorShape.IBeamCursor)
            self._rect_hi_drag_start = None
            self._rect_hi_drag_cur = None
        self.update()

    def apply_highlight_color_shortcut(self, digit: int) -> bool:
        """Ctrl+1..0 while the rectangle highlighter is active: change its color. Returns True if handled."""
        if not self._rect_hi_mode:
            return False
        entry = COLOR_SHORTCUTS.get(digit)
        if entry is None:
            return False
        color_name, col = entry
        self.set_rect_highlight_mode(True, col)

        # Keep the right-click "Highlight and Pen Color" selection in step (used by Highlight Text etc.).
        mb = getattr(getattr(self, "_interaction", None), "menu_builder", None)
        if mb is not None:
            mb._current_hi_color = col

        win: Any = self.window()
        msg = f"Highlight color set to {color_name}"
        set_color_status = getattr(win, "_set_color_status", None)
        if callable(set_color_status):
            set_color_status(msg, col)
        else:
            set_status = getattr(win, "_set_status", None)
            if callable(set_status):
                set_status(msg)
        return True

    def set_highlight_opacity(self, opacity: float) -> None:
        self._rect_hi_opacity = max(0.05, min(1.0, float(opacity)))
        self.update()

    def set_crop_preview(self, crop_data: dict | None):
        self._crop_preview = crop_data
        self.update()

    def set_numbers_preview(self, preview_data: dict | None):
        self._numbers_preview = preview_data
        self.update()

    def set_page_rotations(self, rotations: dict[int, int]):
        new_rot = dict(rotations)
        # Switching tools resets these previews to "empty" every time. Re-laying out and
        # re-rendering every page for an unchanged preview is what made tool navigation slow.
        if {k: v % 360 for k, v in new_rot.items() if v % 360} == \
                {k: v % 360 for k, v in self._page_rotations.items() if v % 360}:
            self._page_rotations = new_rot
            return
        self._page_rotations = new_rot
        self._invalidate_and_relayout(preserve_pixmaps=False)

    def set_page_crops(self, crops: dict[int, tuple[float, float, float, float]]):
        new_crops = dict(crops)
        if new_crops == self._page_crops:
            return
        self._page_crops = new_crops
        self._invalidate_and_relayout(preserve_pixmaps=False)

    def set_page_order(self, order: list[int] | None):
        new_order = list(order) if order is not None else None
        if new_order == self._page_order:
            return
        self._page_order = new_order
        self._invalidate_and_relayout(preserve_pixmaps=False)

    def set_search_highlights(self, highlights: list, current: int = -1):
        self._search_highlights = highlights
        self._search_current = current
        self.update()

    def start_add_signature_flow(self, pos: QPoint | None = None):
        dlg = _SignatureDialog(self)
        if dlg.exec() == _SignatureDialog.DialogCode.Accepted:
            path = dlg.selected_signature_path()
            if path and os.path.isfile(path):
                self.begin_signature_placement(path)

    def begin_signature_placement(self, sig_path: str):
        if self._active_sig is not None:
            self.commit_active_signature()
        self._placing_signature = True
        self._placing_sig_path = sig_path
        self._placing_sig_pixmap = load_signature_pixmap(sig_path, max_size=(320, 140))
        self.setCursor(Qt.CursorShape.CrossCursor)
        self.update()

    def cancel_signature_placement(self):
        self._placing_signature = False
        self._placing_sig_path = ""
        self._placing_sig_pixmap = None
        self._sig_cursor_pos = None
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.update()

    def commit_active_signature(self):
        if not self._active_sig:
            return
        sig = dict(self._active_sig)
        self._active_sig = None
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.update()
        page_idx = sig["page"]
        rect = sig["rect"]
        path = sig["path"]
        self.signature_committed.emit(page_idx, rect, path)

    def delete_active_signature(self):
        self._active_sig = None
        self.setCursor(Qt.CursorShape.IBeamCursor)
        self.update()

    def load(
        self,
        doc,
        target_page: int = 0,
        path: str = "",
        password: str = "",
        target_scroll: int = -1,
        initial_pixmaps: dict[int, QPixmap] | None = None,
    ):
        if self._doc:
            with contextlib.suppress(Exception):
                self._doc.close()
        self._doc = doc
        self._path = path
        self._password = password
        self._active_page_idx = target_page
        self._zoom_factor = type(self)._saved_zoom_factor_pref or 1.0
        self._gen += 1
        self._pending.clear()
        self._open_note = None
        self._search_highlights.clear()
        self._search_current = -1
        self.cancel_signature_placement()
        self.set_rect_highlight_mode(False)
        self._active_sig = None
        self._interaction.clear_selection()
        self._entries.clear()
        self._layout_and_schedule(old_pixmaps=initial_pixmaps)

    def close_doc(self):
        self._gen += 1
        self._pending.clear()
        self._render_debounce_timer.stop()
        self.cancel_signature_placement()
        self.set_rect_highlight_mode(False)
        self._active_sig = None
        if self._doc:
            with contextlib.suppress(Exception):
                self._doc.close()
            self._doc = None
        self._entries.clear()
        self._interaction.clear_selection()
        self._open_note = None
        self._search_highlights.clear()
        self._search_current = -1
        self.setMinimumSize(300, 400)
        self.setMaximumSize(16777215, 16777215)
        self.update()

    def _prepare_for_save(self):
        self._gen += 1
        self._pending.clear()

    def _reopen_document(self):
        if not self._path:
            return None
        try:
            if self._doc:
                with contextlib.suppress(Exception):
                    self._doc.close()
            from app.pdf_io import open_pdf

            doc = open_pdf(self._path)
            if self._password and doc.needs_pass:
                doc.authenticate(self._password)
            self._doc = doc
            self.doc_replaced.emit(doc)
            return doc
        except Exception:
            return None

    def _get_scroll_area(self):
        from PySide6.QtWidgets import QScrollArea as _SA
        vp = self.parent()
        sa = vp.parent() if vp else None
        return sa if isinstance(sa, _SA) else None

    def page_count(self) -> int:
        return len(self._entries)

    def scroll_to_page(self, idx: int) -> int:
        if 0 <= idx < len(self._entries):
            return self._entries[idx].y_off
        return 0

    def page_at_y(self, y: int) -> int:
        for i, entry in enumerate(self._entries):
            if y < entry.y_off + entry.h + _PAGE_GAP:
                return i
        return max(0, len(self._entries) - 1)

    def zoom_in(self, anchor_pos: QPoint | None = None):
        self._zoom_factor = min(8.0, round(self._zoom_factor * 1.25, 4))
        self._save_zoom_pref()
        self._invalidate_and_relayout(anchor_pos=anchor_pos, preserve_pixmaps=True)

    def zoom_out(self, anchor_pos: QPoint | None = None):
        self._zoom_factor = max(0.2, round(self._zoom_factor / 1.25, 4))
        self._save_zoom_pref()
        self._invalidate_and_relayout(anchor_pos=anchor_pos, preserve_pixmaps=True)

    def zoom_reset(self):
        self._zoom_factor = 1.0
        self._save_zoom_pref()
        self._invalidate_and_relayout(preserve_pixmaps=True)

    def _on_viewport_resized(self):
        if not self._doc:
            return
        vp_w = self.get_viewport_width()
        target_fit_w = max(400, vp_w - 36)
        if abs(target_fit_w - self._base_avail) > 24 or self.width() < vp_w:
            anchor = self._calc_anchor()
            self._layout_and_schedule(anchor=anchor)

    def _calc_anchor(self, anchor_pos: Any = None) -> tuple[int, float, float, float, float] | None:
        sa = self._get_scroll_area()
        if not sa or not self._entries or self.height() <= 0:
            return None

        vp = sa.viewport()
        vp_w = float(vp.width())
        vp_h = float(vp.height())
        if vp_w <= 0 or vp_h <= 0:
            return None

        cursor_global = QCursor.pos()
        cursor_vp = vp.mapFromGlobal(cursor_global)

        if 0 <= cursor_vp.x() <= vp_w and 0 <= cursor_vp.y() <= vp_h:
            vp_x = float(cursor_vp.x())
            vp_y = float(cursor_vp.y())
        elif isinstance(anchor_pos, (QPoint, QPointF)) and 0 <= anchor_pos.x() <= vp_w and 0 <= anchor_pos.y() <= vp_h:
            vp_x = float(anchor_pos.x())
            vp_y = float(anchor_pos.y())
        elif isinstance(anchor_pos, (QPoint, QPointF)):
            vp_x = float(anchor_pos.x() - sa.horizontalScrollBar().value())
            vp_y = float(anchor_pos.y() - sa.verticalScrollBar().value())
            vp_x = max(0.0, min(vp_w, vp_x))
            vp_y = max(0.0, min(vp_h, vp_y))
        else:
            vp_x = vp_w / 2.0
            vp_y = vp_h / 2.0

        canvas_x = sa.horizontalScrollBar().value() + vp_x
        canvas_y = sa.verticalScrollBar().value() + vp_y

        target_page = 0
        for i, entry in enumerate(self._entries):
            if canvas_y < entry.y_off + entry.h + _PAGE_GAP:
                target_page = i
                break
        else:
            target_page = max(0, len(self._entries) - 1)

        entry = self._entries[target_page]
        x_off = self.page_x_offset(entry)

        current_zoom = self._zoom if self._zoom > 0 else 1.0
        pdf_x = (canvas_x - x_off) / current_zoom
        pdf_y = (canvas_y - entry.y_off) / current_zoom

        return (target_page, pdf_x, pdf_y, vp_x, vp_y)

    def _invalidate_and_relayout(self, anchor_pos: Any = None, preserve_pixmaps: bool = True):
        self._gen += 1
        self._pending.clear()
        anchor = self._calc_anchor(anchor_pos)
        old_pixmaps: dict[int, QPixmap] = {}
        if preserve_pixmaps:
            for e in self._entries:
                p = e.pixmap if e.pixmap is not None else e.prev_pixmap
                if p is not None and not p.isNull():
                    old_pixmaps[e.src_page] = p

        self._layout_and_schedule(old_pixmaps=old_pixmaps, anchor=anchor)

    def _layout_and_schedule(
        self,
        old_pixmaps: dict[int, QPixmap] | None = None,
        anchor: tuple[int, float, float, float, float] | None = None,
    ):
        if not self._doc or self._doc.page_count <= 0:
            return

        # Cancel renders still in flight for the previous layout (they would be the wrong size).
        self._gen += 1
        self._pending.clear()

        vp_w = self.get_viewport_width()

        first_src_idx = self._page_order[0] if self._page_order is not None and len(self._page_order) > 0 else 0
        if first_src_idx < 0 or first_src_idx >= self._doc.page_count:
            first_src_idx = 0

        page0 = self._doc[first_src_idx]
        rot0 = self._page_rotations.get(first_src_idx, 0) % 360
        crop0 = self._page_crops.get(first_src_idx)

        orig_rot0 = page0.rotation
        orig_crop0 = page0.cropbox
        try:
            if crop0:
                cr0 = fitz.Rect(crop0) & page0.mediabox
                if not cr0.is_empty and cr0.width >= 10 and cr0.height >= 10:
                    page0.set_cropbox(cr0)
            if rot0:
                page0.set_rotation((orig_rot0 + rot0) % 360)
            ref_w = max(page0.rect.width, 1.0)
        finally:
            if rot0:
                page0.set_rotation(orig_rot0)
            if crop0:
                page0.set_cropbox(orig_crop0)

        target_fit_w = max(400, vp_w - 36)
        self._base_avail = target_fit_w
        self._zoom = (self._base_avail / ref_w) * self._zoom_factor

        self._entries.clear()
        y_off = 0
        max_w = 0

        page_count = len(self._page_order) if self._page_order is not None else self._doc.page_count
        for i in range(page_count):
            src_idx = self._page_order[i] if self._page_order is not None and i < len(self._page_order) else i
            if src_idx < 0 or src_idx >= self._doc.page_count:
                continue
            pg = self._doc[src_idx]
            rot = self._page_rotations.get(src_idx, 0) % 360
            crop = self._page_crops.get(src_idx)

            orig_rot = pg.rotation
            orig_crop = pg.cropbox
            try:
                if crop:
                    cr = fitz.Rect(crop) & pg.mediabox
                    if not cr.is_empty and cr.width >= 10 and cr.height >= 10:
                        pg.set_cropbox(cr)
                if rot:
                    pg.set_rotation((orig_rot + rot) % 360)
                w = pg.rect.width
                h = pg.rect.height
            finally:
                if rot:
                    pg.set_rotation(orig_rot)
                if crop:
                    pg.set_cropbox(orig_crop)

            pw = round(w * self._zoom)
            ph = round(h * self._zoom)

            entry: Any = _PageEntry(y_off, pw, ph, src_page=src_idx)
            if old_pixmaps and src_idx in old_pixmaps:
                entry.prev_pixmap = old_pixmaps[src_idx]

            annots = []
            try:
                rx0 = pg.rect.x0
                ry0 = pg.rect.y0
                for a in pg.annots() or []:
                    a_type = getattr(a, "type", (None, None))
                    if (isinstance(a_type, (tuple, list)) and len(a_type) >= 2 and (a_type[0] == _PDF_ANNOT_TEXT or a_type[1] == "Text")) or a_type == _PDF_ANNOT_TEXT:
                        info = getattr(a, "info", None) or {}
                        content = info.get("content", "") if isinstance(info, dict) else ""
                        if not content:
                            raw_t = a.get_text()
                            content = raw_t if isinstance(raw_t, str) else str(raw_t)
                        txt = content.strip()
                        norm_rect = fitz.Rect(a.rect.x0 - rx0, a.rect.y0 - ry0, a.rect.x1 - rx0, a.rect.y1 - ry0)
                        annots.append((norm_rect, txt))
            except Exception:
                pass
            entry.annots = annots

            self._entries.append(entry)
            max_w = max(max_w, pw)
            y_off += ph + _PAGE_GAP

        total_h = y_off - _PAGE_GAP if y_off > 0 else 400
        canvas_w = max(max_w + 32, vp_w, 300)
        canvas_h = max(total_h, 400)
        self.setFixedSize(canvas_w, canvas_h)

        sa = self._get_scroll_area()
        if sa:
            vp = sa.viewport()
            max_scroll_x = max(0, canvas_w - vp.width())
            max_scroll_y = max(0, canvas_h - vp.height())
            sb_h = sa.horizontalScrollBar()
            sb_v = sa.verticalScrollBar()
            if sb_h:
                sb_h.setRange(0, max_scroll_x)
            if sb_v:
                sb_v.setRange(0, max_scroll_y)

            if anchor is not None:
                target_page, pdf_x, pdf_y, vp_x, vp_y = anchor
                if 0 <= target_page < len(self._entries):
                    new_entry = self._entries[target_page]
                    new_x_off = self.page_x_offset(new_entry)
                    new_canvas_x = new_x_off + pdf_x * self._zoom
                    new_canvas_y = new_entry.y_off + pdf_y * self._zoom

                    target_scroll_x = int(round(new_canvas_x - vp_x))
                    target_scroll_y = int(round(new_canvas_y - vp_y))

                    if sb_h:
                        sb_h.setValue(max(0, min(target_scroll_x, max_scroll_x)))
                    if sb_v:
                        sb_v.setValue(max(0, min(target_scroll_y, max_scroll_y)))

        self.zoom_changed.emit(round(self._zoom_factor * 100))
        self.update()
        self._schedule_visible()

    def _visible_range(self) -> tuple[int, int]:
        from PySide6.QtWidgets import QScrollArea as _SA
        vp = self.parent()
        sa = vp.parent() if vp else None
        n = len(self._entries)
        if not n:
            return (0, 0)
        buf = 0 if self._zoom_factor >= 2.0 else _BUFFER_PGS
        if not isinstance(sa, _SA):
            return (0, min(n - 1, buf * 2))
        y0 = sa.verticalScrollBar().value()
        vp_h = sa.viewport().height()
        y1 = y0 + (vp_h if vp_h > 0 else 600)
        first = last = 0
        found = False
        for i, entry in enumerate(self._entries):
            if not found and entry.y_off + entry.h >= y0:
                first = i; found = True
            if entry.y_off <= y1:
                last = i
        return (max(0, first - buf), min(n - 1, last + buf))

    def on_scroll(self):
        self._schedule_visible()

    def _schedule_visible(self):
        if not self._entries or not self._path:
            return
        self._render_debounce_timer.start(40)

    def _schedule_visible_now(self):
        if not self._entries or not self._path:
            return
        first, last = self._visible_range()
        dpr = self.devicePixelRatioF() or 1.0
        gen = self._gen
        pool = QThreadPool.globalInstance()
        max_threads = 1 if self._zoom_factor >= 2.0 else _MAX_THREADS
        pool.setMaxThreadCount(max_threads)
        for i in range(first, last + 1):
            entry = self._entries[i]
            if entry.pixmap is None and i not in self._pending:
                self._pending.add(i)
                src_idx = entry.src_page
                rot = self._page_rotations.get(src_idx, 0)
                crop = self._page_crops.get(src_idx)
                job = _PageJob(
                    self._path, self._password, src_idx,
                    self._zoom, dpr, gen, self._render_signals,
                    night_mode=self._night_mode, rotation=rot,
                    crop=crop, pos=i,
                    is_valid=lambda g=gen: g == self._gen,
                )
                pool.start(job)

    def _on_page_ready(self, gen: int, pos: int, pixmap, lines):
        if gen != self._gen:
            return
        self._pending.discard(pos)
        if 0 <= pos < len(self._entries):
            entry: Any = self._entries[pos]
            entry.pixmap = pixmap
            entry.prev_pixmap = None
            entry.lines = lines
            self.update()

    def clear_active_selection(self):
        self._interaction.clear_selection()
        self.update()

    def release_doc(self):
        if self._doc:
            self._doc.close()
            self._doc = None

    def showEvent(self, event):
        super().showEvent(event)
        win = self.window().windowHandle() if self.window() else None
        prev_win = self._screen_signal_window
        if win is prev_win:
            return
        if prev_win is not None:
            with contextlib.suppress(TypeError, RuntimeError):
                prev_win.screenChanged.disconnect(self._on_screen_changed)
        if win is not None:
            win.screenChanged.connect(self._on_screen_changed)
        self._screen_signal_window = win

    def _on_screen_changed(self, _screen):
        self._gen += 1
        self._pending.clear()
        for e in self._entries:
            if e.pixmap is not None:
                e.prev_pixmap = e.pixmap
                e.pixmap = None
        self._schedule_visible()
        self.update()

    def mousePressEvent(self, e):
        self._interaction.mouse_press(e)

    def mouseMoveEvent(self, e):
        self._interaction.mouse_move(e)

    def mouseDoubleClickEvent(self, e):
        self._interaction.mouse_double_click(e)

    def mouseReleaseEvent(self, e):
        self._interaction.mouse_release(e)

    def keyPressEvent(self, e):
        self._interaction.key_press(e)
        if not e.isAccepted():
            super().keyPressEvent(e)

    def contextMenuEvent(self, e):
        self._interaction.context_menu(e)

    def paintEvent(self, event):
        CanvasPainter.paint(self, event)

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            pos = e.position().toPoint()
            if e.angleDelta().y() > 0:
                self.zoom_in(anchor_pos=pos)
            else:
                self.zoom_out(anchor_pos=pos)
            e.accept()
        else:
            super().wheelEvent(e)
