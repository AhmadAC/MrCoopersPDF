
# app/editor/canvas_text1.py
"""Inline text editor controller for Foxit-style in-place editing & insertion with per-selection color, live shadow/outline preview, downward multi-line expansion, and pixel-locked typography."""

from __future__ import annotations

import math
import time
import fitz
from PySide6.QtCore import QPoint, Qt, QEvent, QTimer, Signal
from PySide6.QtGui import (
    QColor,
    QContextMenuEvent,
    QFont,
    QFontDatabase,
    QFontMetricsF,
    QPalette,
    QTextCharFormat,
    QTextCursor,
    QTextFormat,
)
from PySide6.QtWidgets import QApplication, QFrame, QGraphicsDropShadowEffect, QTextEdit
from shiboken6 import isValid

from app.constants import ACCENT
from app.editor.canvas_inline_keys import handle_inline_ctrl_key, note_focus_lost
from app.editor.font_fit import fit_fields, fit_scale, make_fit
from app.utils_fonts import register_office_font

_EFFECT_KEYS = (
    "shadow_enabled",
    "shadow_angle",
    "shadow_opacity",
    "shadow_distance",
    "shadow_thickness",
    "shadow_color",
    "outline_enabled",
    "outline_thickness",
    "outline_color",
    "has_cloud",
    "cloud_enabled",
    "has_stroke",
)


def _resolve_font_family(fname: str) -> str:
    """Resolve font name to an installed system font family or suitable fallback."""
    if not fname:
        return "Arial"
    try:
        fams = QFontDatabase.families()
        if fname in fams:
            return fname
        fn = fname.strip().lower()
        for fam in fams:
            if fam.lower() == fn:
                return fam
    except Exception:
        pass

    office_family = register_office_font(fname)
    if office_family:
        return office_family

    fn = fname.strip().lower()
    if "times" in fn or "serif" in fn or "roman" in fn:
        return "Times New Roman"
    if "mono" in fn or "courier" in fn or "consol" in fn:
        return "Courier New"
    if "segoe" in fn:
        return "Segoe UI"
    if "georgia" in fn:
        return "Georgia"
    if "calibri" in fn:
        return "Calibri"
    if "verdana" in fn:
        return "Verdana"
    if "trebuchet" in fn:
        return "Trebuchet MS"
    if "comic" in fn:
        return "Comic Sans MS"
    if "arial" in fn or "helvetica" in fn:
        return "Arial"
    return fname


def build_canvas_qfont(
    device,
    font_name: str,
    pt_size: float,
    zoom: float,
    bold: bool = False,
    italic: bool = False,
) -> QFont:
    """Build the exact QFont shared by both _InlineRichEdit and CanvasPainter."""
    resolved_fam = _resolve_font_family(font_name)
    fnt = QFont(resolved_fam)
    dpi_y = (
        float(device.logicalDpiY())
        if (device is not None and hasattr(device, "logicalDpiY") and device.logicalDpiY() > 0)
        else 96.0
    )
    dpi_scale = 72.0 / dpi_y
    # Text must scale linearly with the page (like Word / any PDF viewer): no hard
    # minimum size and no hinting, otherwise glyphs snap to pixel sizes and look
    # bigger than the page when zooming.
    fnt.setPointSizeF(max(0.5, float(pt_size) * float(zoom or 1.0) * dpi_scale))
    fnt.setHintingPreference(QFont.HintingPreference.PreferNoHinting)
    fn_low = (font_name or "").lower()
    if bold or "bold" in fn_low:
        fnt.setBold(True)
    if italic or "italic" in fn_low or "oblique" in fn_low:
        fnt.setItalic(True)
    return fnt


def qt_fit_scale(device, source: dict | None, font_name: str, bold: bool, italic: bool) -> float:
    """Shrink factor that keeps a substitute screen font as wide as the original PDF text."""
    def measure(text: str, size: float) -> float:
        fnt = build_canvas_qfont(device, font_name, size, 1.0, bold, italic)
        return QFontMetricsF(fnt, device).horizontalAdvance(text)

    return fit_scale(source, font_name, measure)


def _find_tab_editar(canvas):
    p = canvas.parentWidget() if hasattr(canvas, "parentWidget") else None
    while p is not None:
        if hasattr(p, "_set_mode_by_idx") and hasattr(p, "_set_text_submode"):
            return p
        p = p.parentWidget()
    return None


def _color_value_to_qcolor(c) -> QColor:
    if isinstance(c, QColor):
        return QColor(c)
    if isinstance(c, int):
        return QColor((c >> 16) & 0xFF, (c >> 8) & 0xFF, c & 0xFF)
    if isinstance(c, (list, tuple)) and len(c) >= 3:
        return QColor(
            max(0, min(255, int(round(float(c[0]) * 255)))),
            max(0, min(255, int(round(float(c[1]) * 255)))),
            max(0, min(255, int(round(float(c[2]) * 255)))),
        )
    return QColor(0, 0, 0)


def _color_value_to_tuple(c) -> tuple[float, float, float]:
    qc = _color_value_to_qcolor(c)
    return (round(qc.redF(), 4), round(qc.greenF(), 4), round(qc.blueF(), 4))


class _InlineRichEdit(QTextEdit):
    """Inline editor supporting per-selection rich text colors, downward multi-line Enter expansion, and exact font sync."""

    returnPressed = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("inline_pdf_text_edit")
        self.setFrameShape(QFrame.Shape.NoFrame)
        self._base_color = QColor(0, 0, 0)
        self._base_pt = 0.0  # exact point size of the box's base font (per-selection sizes are relative to it)
        self._multiline_enter = False
        self._context_handler = None  # set by CanvasInlineTextManager
        self.setAcceptRichText(False)
        self.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setTabChangesFocus(False)
        self.document().setDocumentMargin(2.0)
        self.setViewportMargins(0, 0, 0, 0)
        self.viewport().setAutoFillBackground(False)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Base, Qt.GlobalColor.transparent)
        self.setPalette(pal)

    def set_multiline_enter(self, enabled: bool) -> None:
        self._multiline_enter = bool(enabled)

    def set_context_handler(self, handler) -> None:
        self._context_handler = handler

    def contextMenuEvent(self, e):
        handler = self._context_handler
        if handler is not None and handler(e):
            e.accept()
            return
        super().contextMenuEvent(e)

    def reset_scroll_offsets(self) -> None:
        hsb = self.horizontalScrollBar()
        vsb = self.verticalScrollBar()
        if hsb:
            hsb.setValue(0)
        if vsb:
            vsb.setValue(0)

    def text(self) -> str:
        return self.toPlainText()

    def setText(self, txt: str) -> None:
        self.setPlainText(txt or "")

    def set_base_text_color(self, col: QColor) -> None:
        self._base_color = QColor(col)
        pal = self.palette()
        pal.setColor(QPalette.ColorRole.Text, self._base_color)
        self.setPalette(pal)

    def hasSelectedText(self) -> bool:
        return self.textCursor().hasSelection()

    def selectedText(self) -> str:
        return self.textCursor().selectedText()

    def selectionStart(self) -> int:
        c = self.textCursor()
        return min(c.anchor(), c.position()) if c.hasSelection() else -1

    def selectionLength(self) -> int:
        c = self.textCursor()
        return abs(c.position() - c.anchor()) if c.hasSelection() else 0

    def setSelection(self, start: int, length: int) -> None:
        c = self.textCursor()
        doc_len = max(0, self.document().characterCount() - 1)
        s = max(0, min(start, doc_len))
        e = max(0, min(start + length, doc_len))
        c.setPosition(s)
        c.setPosition(e, QTextCursor.MoveMode.KeepAnchor)
        self.setTextCursor(c)

    def cursorPosition(self) -> int:
        return self.textCursor().position()

    def setCursorPosition(self, pos: int) -> None:
        c = self.textCursor()
        doc_len = max(0, self.document().characterCount() - 1)
        c.setPosition(max(0, min(pos, doc_len)))
        self.setTextCursor(c)

    def load_runs(
        self,
        runs: list[dict],
        base_font: QFont,
        base_color: QColor,
        base_size: float = 0.0,
    ) -> None:
        self.blockSignals(True)
        self.clear()
        self.setFont(base_font)
        self.document().setDefaultFont(base_font)
        self.set_base_text_color(base_color)
        cur = self.textCursor()
        cur.movePosition(QTextCursor.MoveOperation.Start)
        for run in runs:
            r_txt = run.get("text", "")
            if not r_txt:
                continue
            fmt = QTextCharFormat()
            fmt.setFontFamily(base_font.family())
            r_size = float(run.get("size") or 0)
            bpt = self._base_pt or base_font.pointSizeF()
            if r_size > 0 and base_size > 0:
                fmt.setFontPointSize(bpt * r_size / base_size)
            else:
                fmt.setFontPointSize(bpt)
            fmt.setForeground(_color_value_to_qcolor(run.get("color", base_color)))
            is_b = bool(run.get("bold", base_font.bold()))
            is_i = bool(run.get("italic", base_font.italic()))
            fmt.setFontWeight(QFont.Weight.Bold if is_b else QFont.Weight.Normal)
            fmt.setFontItalic(is_i)
            cur.insertText(r_txt, fmt)
        self.blockSignals(False)

    def _scale_fragment_sizes(self, ratio: float, old_pt: float) -> None:
        """Multiply every character's point size by *ratio* (characters without an explicit size use old_pt)."""
        doc = self.document()
        n = max(0, doc.characterCount() - 1)
        if n == 0 or ratio <= 0:
            return
        groups: list[tuple[int, int, float]] = []
        cur = QTextCursor(doc)
        for pos in range(n):
            cur.setPosition(pos)
            cur.setPosition(pos + 1, QTextCursor.MoveMode.KeepAnchor)
            pt = cur.charFormat().fontPointSize() or old_pt
            if groups and abs(groups[-1][2] - pt) < 1e-6 and groups[-1][1] == pos:
                groups[-1] = (groups[-1][0], pos + 1, pt)
            else:
                groups.append((pos, pos + 1, pt))
        was_blocked = self.blockSignals(True)
        try:
            for s, e, pt in groups:
                cur.setPosition(s)
                cur.setPosition(e, QTextCursor.MoveMode.KeepAnchor)
                f = QTextCharFormat()
                f.setFontPointSize(max(0.5, pt * ratio))
                cur.mergeCharFormat(f)
        finally:
            self.blockSignals(was_blocked)

    def apply_uniform_style(
        self,
        base_font: QFont,
        base_color: QColor,
        preserve_runs: bool = False,
        rescale_only: bool = False,
    ) -> None:
        """Style the whole box. With *rescale_only* (zoom changes) the per-selection family / size / bold /
        italic are kept and only scaled with the zoom, so partly formatted text survives zooming."""
        old_pt = self._base_pt or self.document().defaultFont().pointSizeF()
        self._base_pt = base_font.pointSizeF()
        self.setFont(base_font)
        self.document().setDefaultFont(base_font)
        self.set_base_text_color(base_color)
        if rescale_only:
            new_pt = base_font.pointSizeF()
            if old_pt > 0 and abs(new_pt - old_pt) > 1e-6:
                self._scale_fragment_sizes(new_pt / old_pt, old_pt)
            return
        fmt = QTextCharFormat()
        fmt.setFontFamily(base_font.family())
        fmt.setFontPointSize(base_font.pointSizeF())
        fmt.setFontWeight(QFont.Weight.Bold if base_font.bold() else QFont.Weight.Normal)
        fmt.setFontItalic(base_font.italic())
        if not preserve_runs:
            fmt.setForeground(base_color)
        c_all = QTextCursor(self.document())
        c_all.select(QTextCursor.SelectionType.Document)
        c_all.mergeCharFormat(fmt)
        self.mergeCurrentCharFormat(fmt)

    def extract_runs(
        self,
        default_color: tuple[float, float, float],
        default_bold: bool,
        default_italic: bool,
        default_size: float = 0.0,
    ) -> list[dict]:
        base_pt = self._base_pt or self.document().defaultFont().pointSizeF()
        cur = QTextCursor(self.document())
        cur.setPosition(0)
        runs: list[dict] = []
        while not cur.atEnd():
            cur.clearSelection()
            if not cur.movePosition(QTextCursor.MoveOperation.NextCharacter, QTextCursor.MoveMode.KeepAnchor):
                break
            ch = cur.selectedText().replace("\u2029", "\n")
            if not ch:
                break
            cf = cur.charFormat()
            if cf.hasProperty(QTextFormat.Property.ForegroundBrush) and cf.foreground().style() != Qt.BrushStyle.NoBrush:
                qc = cf.foreground().color()
                col = (round(qc.redF(), 4), round(qc.greenF(), 4), round(qc.blueF(), 4))
            else:
                col = default_color
            if cf.hasProperty(QTextFormat.Property.FontWeight):
                bold = cf.fontWeight() >= QFont.Weight.Bold
            else:
                bold = default_bold
            if cf.hasProperty(QTextFormat.Property.FontItalic):
                italic = cf.fontItalic()
            else:
                italic = default_italic

            size = 0.0
            if default_size > 0 and base_pt > 0 and cf.hasProperty(QTextFormat.Property.FontPointSize):
                pt = cf.fontPointSize()
                if pt > 0:
                    size = round(default_size * pt / base_pt, 2)
            if abs(size - default_size) <= 0.05:
                size = 0.0

            if (
                runs and runs[-1]["color"] == col and runs[-1]["bold"] == bold
                and runs[-1]["italic"] == italic and runs[-1].get("size", 0.0) == size
            ):
                runs[-1]["text"] += ch
            else:
                run = {"text": ch, "color": col, "bold": bold, "italic": italic}
                if size > 0:
                    run["size"] = size
                runs.append(run)
        return runs

    def wheelEvent(self, e):
        if e.modifiers() & Qt.KeyboardModifier.ControlModifier:
            e.ignore()
            return
        super().wheelEvent(e)

    def keyPressEvent(self, e):
        if e.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
            mods = e.modifiers()
            if mods & Qt.KeyboardModifier.ControlModifier:
                e.accept()
                self.returnPressed.emit()
                return
            if self._multiline_enter or (mods & Qt.KeyboardModifier.ShiftModifier):
                super().keyPressEvent(e)
                self.reset_scroll_offsets()
                QTimer.singleShot(0, lambda: self.reset_scroll_offsets() if isValid(self) and self.isVisible() else None)
                return
            e.accept()
            self.returnPressed.emit()
            return
        super().keyPressEvent(e)
        self.reset_scroll_offsets()


class CanvasInlineTextManager:
    def __init__(self, canvas):
        self.canvas = canvas
        self.edit = _InlineRichEdit(canvas)
        self.edit.hide()
        self.edit.installEventFilter(canvas)
        self.edit.returnPressed.connect(self.commit)
        self._wrapping = False
        self.edit.textChanged.connect(self._on_edit_text_changed)
        self._syncing_fmt = False
        self.edit.selectionChanged.connect(self._emit_selection_format)
        self.edit.cursorPositionChanged.connect(self._emit_selection_format)
        self.edit.set_context_handler(self._on_edit_context_menu)

        # Window de/re-activation (clicking into another app and back) must not close the open text box.
        self.reactivated_at: float = 0.0
        self._ctx_swallow_armed_at: float = 0.0
        app = QApplication.instance()
        if app is not None:
            app.applicationStateChanged.connect(self._on_app_state_changed)

        self.mode: str | None = None
        self.span: dict | None = None
        self.target_overlay: dict | None = None
        self.page_idx: int = -1
        self.original_text: str = ""
        self.insert_point: tuple[float, float] | None = None
        self.insert_size: float = 12.0
        self.insert_color: tuple = (0.0, 0.0, 0.0)
        self.insert_font: str = "Helvetica"
        self.insert_flags: int = 0
        self.insert_effects: dict = {}

    @staticmethod
    def _resolve_font_family(fname: str) -> str:
        return _resolve_font_family(fname)

    def _on_edit_text_changed(self, *_args) -> None:
        if self.mode not in ("insert", "edit"):
            return
        self._wrap_to_view()
        self.reposition()

    def _wrap_right_limit(self) -> float | None:
        """Canvas-x of the right edge text may reach: the visible screen edge, but never past the page edge."""
        c = self.canvas
        limit: float | None = None
        try:
            sa = c._get_scroll_area()
            if sa is not None and sa.viewport() is not None:
                vp = sa.viewport()
                limit = float(c.mapFrom(vp, QPoint(vp.width(), 0)).x())
        except Exception:
            limit = None
        try:
            if 0 <= self.page_idx < len(c._page_offsets):
                page_right = float(c._page_offsets[self.page_idx][1])
                limit = page_right if limit is None else min(limit, page_right)
        except Exception:
            pass
        return None if limit is None else limit - 6.0

    def _wrap_to_view(self) -> None:
        """Insert real line breaks so typed text never runs off the visible screen / page (matches presentation mode).

        Only text the user is adding is wrapped; existing PDF text being edited in place keeps its own lines.
        """
        if self._wrapping or self.mode is None:
            return
        if self.mode == "edit" and not (self.target_overlay and self.target_overlay.get("type") == "text"):
            return
        right = self._wrap_right_limit()
        if right is None:
            return
        edit = self.edit
        doc = edit.document()
        # Make sure layout is current before measuring caret rectangles.
        doc.documentLayout().documentSize()
        pad_x, _pad_y = self._text_origin_offset_in_edit()
        z = self.canvas._zoom or 1.0
        size_px = max(6.0, (self.insert_size if self.mode == "insert" else float((self.span or {}).get("font_size") or (self.span or {}).get("size") or 12.0)) * z)
        avail = max(right - (edit.x() + pad_x), size_px * 4.0)

        self._wrapping = True
        edit.blockSignals(True)
        caret = edit.textCursor().position()
        changed = False
        try:
            work = QTextCursor(doc)
            for _ in range(2000):
                broke = False
                blk = doc.begin()
                while blk.isValid():
                    text = blk.text()
                    n = len(text)
                    if n >= 2:
                        base = blk.position()
                        work.setPosition(base)
                        x0 = float(edit.cursorRect(work).x())
                        work.setPosition(base + n)
                        if float(edit.cursorRect(work).x()) - x0 > avail:
                            fit = 0
                            for col in range(1, n + 1):
                                work.setPosition(base + col)
                                if float(edit.cursorRect(work).x()) - x0 <= avail:
                                    fit = col
                                else:
                                    break
                            fit = max(1, fit)
                            k = text.rfind(" ", 1, fit + 1)
                            work.beginEditBlock()
                            if k > 0:
                                work.setPosition(base + k)
                                work.setPosition(base + k + 1, QTextCursor.MoveMode.KeepAnchor)
                                work.insertText("\n")
                            else:
                                work.setPosition(base + fit)
                                work.insertText("\n")
                                if caret >= base + fit:
                                    caret += 1
                            work.endEditBlock()
                            broke = True
                            changed = True
                            break
                    blk = blk.next()
                if not broke:
                    break
                doc.documentLayout().documentSize()
        finally:
            edit.blockSignals(False)
            self._wrapping = False
        if changed:
            cur = edit.textCursor()
            cur.setPosition(max(0, min(caret, doc.characterCount() - 1)))
            edit.setTextCursor(cur)
            edit.ensureCursorVisible()
            edit.reset_scroll_offsets()

    def _line0_ascent(self) -> float:
        try:
            blk = self.edit.document().begin()
            lay = blk.layout()
            if lay is not None and lay.lineCount() > 0:
                asc = float(lay.lineAt(0).ascent())
                if asc > 0:
                    return asc
        except Exception:
            pass
        return float(self.edit.fontMetrics().ascent())

    def _line_step_px(self) -> float:
        try:
            doc = self.edit.document()
            if doc.blockCount() >= 2:
                b0 = doc.begin()
                b1 = b0.next()
                p0 = doc.documentLayout().blockBoundingRect(b0).top()
                p1 = doc.documentLayout().blockBoundingRect(b1).top()
                diff = float(p1 - p0)
                if diff > 1.0:
                    return diff
        except Exception:
            pass
        return float(self.edit.fontMetrics().lineSpacing())

    def _text_origin_offset_in_edit(self) -> tuple[int, int]:
        """Pixel offset from (edit.x(), edit.y()) to the top-left of Line 0 text."""
        doc_m = int(round(self.edit.document().documentMargin()))
        vp_x = self.edit.viewport().x() if self.edit.isVisible() else 1
        vp_y = self.edit.viewport().y() if self.edit.isVisible() else 1
        return (vp_x + doc_m, vp_y + doc_m)

    def _apply_edit_stylesheet(self, fnt: QFont, bg_style: str) -> None:
        safe_fam = fnt.family().replace('"', "")
        pt_val = max(0.5, fnt.pointSizeF())
        weight_css = "bold" if fnt.bold() else "normal"
        style_css = "italic" if fnt.italic() else "normal"
        self.edit.setStyleSheet(
            f"QTextEdit#inline_pdf_text_edit {{ "
            f"  background: {bg_style}; background-color: {bg_style}; "
            f"  border: 1px solid {ACCENT}; border-radius: 2px; "
            f"  padding: 0px; margin: 0px; "
            f"  font-family: \"{safe_fam}\"; font-size: {pt_val:.2f}pt; "
            f"  font-weight: {weight_css}; font-style: {style_css}; "
            f"}} "
            f"QTextEdit#inline_pdf_text_edit > QWidget {{ "
            f"  background: {bg_style}; background-color: {bg_style}; "
            f"  border: none; padding: 0px; margin: 0px; "
            f"}}"
        )

    def _apply_viewport_effects(self, effects: dict | None) -> None:
        vp = self.edit.viewport()
        if not effects or not effects.get("shadow_enabled"):
            vp.setGraphicsEffect(None)  # type: ignore[arg-type]
            return
        z = self.canvas._zoom or 1.0
        rad = math.radians(float(effects.get("shadow_angle", 45.0)))
        dist = float(effects.get("shadow_distance", 3.0)) * z
        dx = dist * math.cos(rad)
        dy = dist * math.sin(rad)
        sh_col = _color_value_to_qcolor(effects.get("shadow_color", (0.0, 0.0, 0.0)))
        sh_op = max(0.05, min(1.0, float(effects.get("shadow_opacity", 0.5))))
        sh_col.setAlphaF(sh_op)
        blur = max(0.0, float(effects.get("shadow_thickness", 0.0)) * 2.0 * z)
        eff = QGraphicsDropShadowEffect(vp)
        eff.setOffset(dx, dy)
        eff.setBlurRadius(blur)
        eff.setColor(sh_col)
        vp.setGraphicsEffect(eff)

    def begin_edit(self, span: dict, page_idx: int, target_overlay: dict | None = None, click_pos=None):
        if self.edit.isVisible():
            self.commit()
        if target_overlay is None:
            old = self._replacement_for(span, page_idx)
            if old is not None:
                # The PDF text here was already deleted, moved or retyped: never open the original again.
                moved = bool(old.get("_orig_rect")) and any(
                    abs(float(a) - float(b)) > 0.5 for a, b in zip(old["_orig_rect"][:2], old["bbox"][:2]))
                if not (old.get("_deleted") or moved):
                    self.canvas._event_handler._begin_inline_edit_for_overlay(old, click_pos=click_pos)
                return
        self.mode = "edit"
        self.span = dict(span)
        if target_overlay is None:
            self.span.update(make_fit(
                span.get("text", ""), span["bbox"],
                float(span.get("size") or span.get("font_size") or 0), span.get("font", "Helvetica")))
        else:
            self.span.update(fit_fields(target_overlay))
        self.target_overlay = target_overlay
        self.page_idx = page_idx
        self.original_text = span.get("text", "")
        is_added_overlay = bool(target_overlay and target_overlay.get("type") == "text")
        self.edit.set_multiline_enter(is_added_overlay)

        bb = span["bbox"]
        visual_size = float(span.get("size") or span.get("font_size") or 0)
        if visual_size <= 0:
            visual_size = max(6.0, float(bb[3] - bb[1]) * 0.75)
        font_name = span.get("font", "Helvetica")
        flags = int(span.get("flags", 0) or 0)
        color = _color_value_to_tuple(span.get("color", 0))

        self.span["_orig_color"] = color
        self.span["_orig_font"] = font_name
        self.span["_orig_size"] = visual_size
        self.span["_orig_flags"] = flags
        self.span["_orig_runs"] = [dict(r) for r in span["runs"]] if span.get("runs") else None
        self.span["_orig_effects"] = {k: span[k] for k in _EFFECT_KEYS if k in span}

        self._style_inline_edit(self.span, preserve_runs=True)

        runs = span.get("runs")
        if runs:
            fnt = self.edit.font()
            self.edit.load_runs(runs, fnt, _color_value_to_qcolor(color), base_size=visual_size)
        else:
            self.edit.blockSignals(True)
            self.edit.setText(self.original_text)
            self.edit.blockSignals(False)
            self.edit.apply_uniform_style(self.edit.font(), _color_value_to_qcolor(color), preserve_runs=False)

        self.reposition()
        self.edit.show()
        self.edit.raise_()
        self.reposition()
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)
        if click_pos is not None:
            # Opened by clicking on the text: put the caret where the user clicked (arrow keys work from there).
            try:
                vp_pt = self.edit.viewport().mapFrom(self.canvas, click_pos)
                self.edit.setTextCursor(self.edit.cursorForPosition(vp_pt))
            except Exception:
                self.edit.selectAll()
        else:
            self.edit.selectAll()
        self.canvas.update()  # the overlay being edited is no longer painted underneath the editor

        started_fmt: dict = {
            "font": font_name,
            "size": visual_size,
            "color": color,
            "bold": bool(flags & 16),
            "italic": bool(flags & 2),
            "text": self.original_text,
        }
        for k in _EFFECT_KEYS:
            if k in self.span:
                started_fmt[k] = self.span[k]
        self.canvas.text_edit_started.emit(started_fmt)

    def _replacement_for(self, span: dict, page_idx: int) -> dict | None:
        """The text_edit that has already replaced the PDF text under span, if any (live ones first)."""
        area = fitz.Rect(span["bbox"])
        found = None
        for ov in self.canvas._overlays:
            if ov.get("type") != "text_edit" or ov.get("page") != page_idx or "bbox" not in ov:
                continue
            common = fitz.Rect(ov.get("_orig_rect") or ov["bbox"]) & area
            if common.is_empty or common.get_area() <= 0.5 * area.get_area():
                continue
            found = ov
            if not ov.get("_deleted"):
                break
        return found

    def begin_insert(
        self,
        page_idx: int,
        pdf_point,
        size: float,
        color: tuple,
        font: str = "",
        bold: bool = False,
        italic: bool = False,
        effects: dict | None = None,
    ):
        if self.edit.isVisible():
            self.commit()
        self.mode = "insert"
        self.span = None
        self.target_overlay = None
        self.page_idx = page_idx
        self.original_text = ""
        self.insert_point = (float(pdf_point.x), float(pdf_point.y))
        self.insert_size = float(size)
        self.insert_color = tuple(color)
        self.insert_font = font or "Helvetica"
        self.insert_flags = (16 if bold else 0) | (2 if italic else 0)
        self.insert_effects = dict(effects or {})
        self.edit.set_multiline_enter(True)
        self.edit.blockSignals(True)
        self.edit.setText("")
        self.edit.blockSignals(False)
        self._style_inline_insert(preserve_runs=False)
        self.reposition()
        self.edit.show()
        self.edit.raise_()
        self.reposition()
        self.edit.setFocus(Qt.FocusReason.OtherFocusReason)

        started_fmt: dict = {
            "font": self.insert_font,
            "size": self.insert_size,
            "color": self.insert_color,
            "bold": bold,
            "italic": italic,
            "text": "",
        }
        started_fmt.update(self.insert_effects)
        self.canvas.text_edit_started.emit(started_fmt)

    def apply_color(self, color: tuple[float, float, float]) -> None:
        """Apply color to the selected substring inside the inline editor, or the whole text box if nothing is selected."""
        if not self.edit.isVisible():
            return
        qcol = _color_value_to_qcolor(color)
        fmt = QTextCharFormat()
        fmt.setForeground(qcol)

        cursor = self.edit.textCursor()
        if cursor.hasSelection():
            sel_start = cursor.selectionStart()
            sel_end = cursor.selectionEnd()
            cursor.mergeCharFormat(fmt)
            self.edit.setTextCursor(cursor)
            self.edit.setSelection(sel_start, sel_end - sel_start)
            doc_len = len(self.edit.toPlainText())
            if sel_start == 0 and sel_end >= doc_len:
                if self.mode == "edit" and self.span is not None:
                    self.span["color"] = color
                elif self.mode == "insert":
                    self.insert_color = color
                self.edit.set_base_text_color(qcol)
        else:
            c_all = QTextCursor(self.edit.document())
            c_all.select(QTextCursor.SelectionType.Document)
            c_all.mergeCharFormat(fmt)
            self.edit.mergeCurrentCharFormat(fmt)
            self.edit.set_base_text_color(qcol)
            if self.mode == "edit" and self.span is not None:
                self.span["color"] = color
            elif self.mode == "insert":
                self.insert_color = color
        self.canvas.update()

    # ── Formatting (font / size / color / bold / italic) ─────────────────────────────────────────

    _FMT_ATTRS = ("font", "size", "bold", "italic", "color")

    def update_format(
        self,
        font: str,
        size: float,
        color: tuple,
        bold: bool,
        italic: bool,
        effects: dict | None = None,
        attr: str | None = None,
    ):
        """Apply the format panel to whatever is being edited.

        *attr* names the one control the user just changed ("font", "size", "bold", "italic", "color",
        "effects"); only that property is touched. Size / bold / italic / color then apply to the highlighted
        text only when part of the text is selected in the inline editor, otherwise to the whole box. The font
        family always applies to the whole box. With attr=None every property is applied to the whole box.
        """
        if self.mode == "insert" or (self.mode == "edit" and self.span is not None):
            self._update_inline_format(attr, font, size, color, bold, italic, effects)
            return
        self._update_overlay_format(attr, font, size, color, bold, italic, effects)

    def _partial_selection(self) -> bool:
        cur = self.edit.textCursor()
        if not cur.hasSelection():
            return False
        n = len(self.edit.toPlainText())
        return not (cur.selectionStart() <= 0 and cur.selectionEnd() >= n)

    def _update_inline_format(self, attr, font, size, color, bold, italic, effects) -> None:
        c = self.canvas
        z = c._zoom or 1.0
        edit_mode = self.mode == "edit"
        attrs = set(self._FMT_ATTRS) if attr is None else {attr}
        partial = attr is not None and self._partial_selection()

        if edit_mode:
            h = self.span
            cur_font = h.get("font", font)
            cur_size = float(h.get("font_size") or h.get("size") or size)
            cur_flags = int(h.get("flags", 0) or 0)
            prev_color = _color_value_to_tuple(h.get("color", 0))
        else:
            cur_font, cur_size, cur_flags = self.insert_font, self.insert_size, self.insert_flags
            prev_color = _color_value_to_tuple(self.insert_color)

        new_font = font if "font" in attrs else cur_font
        new_size, new_flags = cur_size, cur_flags
        if attr is None:
            new_size = size
            new_flags = (16 if bold else 0) | (2 if italic else 0)
        elif not partial:
            if "size" in attrs:
                new_size = size
            if "bold" in attrs:
                new_flags = (new_flags | 16) if bold else (new_flags & ~16)
            if "italic" in attrs:
                new_flags = (new_flags | 2) if italic else (new_flags & ~2)

        if edit_mode:
            h["font"] = new_font
            h["size"] = new_size
            h["font_size"] = new_size
            h["flags"] = new_flags
            if effects is not None:
                for k in _EFFECT_KEYS:
                    if k in ("has_cloud", "cloud_enabled", "has_stroke"):
                        if k in effects:
                            h[k] = effects[k]
                        continue
                    if k in effects:
                        h[k] = effects[k]
                    else:
                        h.pop(k, None)
            box_color = h.get("color", 0)
            is_added_overlay = bool(self.target_overlay and self.target_overlay.get("type") == "text")
            bg_style = "transparent" if is_added_overlay else "#FFFFFF"
            fx = h
        else:
            self.insert_font, self.insert_size, self.insert_flags = new_font, new_size, new_flags
            if effects is not None:
                self.insert_effects = dict(effects)
            box_color = self.insert_color
            bg_style = "transparent"
            fx = self.insert_effects

        # New base font for the box (also refreshes the editor's default font / stylesheet).
        fit = qt_fit_scale(
            c, self.span, new_font, bool(new_flags & 16), bool(new_flags & 2)) if edit_mode else 1.0
        fnt = build_canvas_qfont(c, new_font, new_size * fit, z, bool(new_flags & 16), bool(new_flags & 2))
        self._apply_edit_stylesheet(fnt, bg_style)
        self.edit.apply_uniform_style(fnt, _color_value_to_qcolor(box_color), preserve_runs=True, rescale_only=True)

        # Whole-box merges (font family is always box-wide).
        whole = QTextCharFormat()
        any_whole = False
        if "font" in attrs:
            whole.setFontFamily(fnt.family())
            any_whole = True
        if not partial:
            if "size" in attrs:
                whole.setFontPointSize(fnt.pointSizeF())
                any_whole = True
            if "bold" in attrs:
                whole.setFontWeight(QFont.Weight.Bold if (new_flags & 16) else QFont.Weight.Normal)
                any_whole = True
            if "italic" in attrs:
                whole.setFontItalic(bool(new_flags & 2))
                any_whole = True
        if any_whole:
            c_all = QTextCursor(self.edit.document())
            c_all.select(QTextCursor.SelectionType.Document)
            c_all.mergeCharFormat(whole)
            self.edit.mergeCurrentCharFormat(whole)

        # Selection-only merges.
        if partial:
            sel = QTextCharFormat()
            any_sel = False
            if "size" in attrs:
                sel.setFontPointSize(build_canvas_qfont(c, new_font, size * fit, z).pointSizeF())
                any_sel = True
            if "bold" in attrs:
                sel.setFontWeight(QFont.Weight.Bold if bold else QFont.Weight.Normal)
                any_sel = True
            if "italic" in attrs:
                sel.setFontItalic(bool(italic))
                any_sel = True
            if any_sel:
                cur = self.edit.textCursor()
                cur.mergeCharFormat(sel)
                self.edit.setTextCursor(cur)

        if "color" in attrs and (attr is not None or _color_value_to_tuple(color) != prev_color):
            self.apply_color(color)
        if effects is not None:
            self._apply_viewport_effects(fx)
        self.reposition()
        c.update()

    def _emit_selection_format(self) -> None:
        """Mirror the format of the text under the caret / selection into the side-panel controls."""
        if getattr(self, "_syncing_fmt", False) or not self.edit.isVisible():
            return
        if self.mode not in ("edit", "insert"):
            return
        self._syncing_fmt = True
        try:
            if self.mode == "edit" and self.span is not None:
                h = self.span
                box_font = h.get("font", "Helvetica")
                box_size = float(h.get("font_size") or h.get("size") or 12.0)
                box_flags = int(h.get("flags", 0) or 0)
                box_color = _color_value_to_tuple(h.get("color", 0))
                fx = {k: h[k] for k in _EFFECT_KEYS if k in h}
            else:
                box_font, box_size = self.insert_font, self.insert_size
                box_flags = self.insert_flags
                box_color = _color_value_to_tuple(self.insert_color)
                fx = dict(self.insert_effects)
            cur = self.edit.textCursor()
            probe = QTextCursor(cur)
            if cur.hasSelection():
                probe.setPosition(min(cur.anchor(), cur.position()) + 1)
            cf = probe.charFormat()
            size, bold, italic, col = box_size, bool(box_flags & 16), bool(box_flags & 2), box_color
            base_pt = self.edit._base_pt or self.edit.document().defaultFont().pointSizeF()
            if base_pt > 0 and cf.hasProperty(QTextFormat.Property.FontPointSize) and cf.fontPointSize() > 0:
                size = round(box_size * cf.fontPointSize() / base_pt, 2)
            if cf.hasProperty(QTextFormat.Property.FontWeight):
                bold = cf.fontWeight() >= QFont.Weight.Bold
            if cf.hasProperty(QTextFormat.Property.FontItalic):
                italic = cf.fontItalic()
            if cf.hasProperty(QTextFormat.Property.ForegroundBrush) and cf.foreground().style() != Qt.BrushStyle.NoBrush:
                qc = cf.foreground().color()
                col = (round(qc.redF(), 4), round(qc.greenF(), 4), round(qc.blueF(), 4))
            fmt = {"font": box_font, "size": size, "color": col, "bold": bold, "italic": italic, "text": ""}
            fmt.update(fx)
            self.canvas.text_edit_started.emit(fmt)
        except Exception:
            pass
        finally:
            self._syncing_fmt = False

    # ── Selected text box (not being edited): format the whole box ──────────────────────────────

    def _overlay_extent(self, ov: dict) -> tuple[float, float, float]:
        """(width, height, first-line ascent) of a text overlay in PDF points, honouring per-run sizes."""
        c = self.canvas
        base_size = float(ov.get("size") or ov.get("font_size") or 12.0)
        flags = int(ov.get("flags", 0) or 0)
        font = ov.get("font", "Helvetica")
        base_b, base_i = bool(flags & 16), bool(flags & 2)
        fit = qt_fit_scale(c, ov, font, base_b, base_i)
        text = ov.get("new_text") if ov.get("type") == "text_edit" else ov.get("text")
        text = text if text is not None else (ov.get("text") or "")
        runs = ov.get("runs")
        if runs:
            lines: list[list[dict]] = [[]]
            for run in runs:
                parts = str(run.get("text", "")).split("\n")
                for k, part in enumerate(parts):
                    if k > 0:
                        lines.append([])
                    if part:
                        lines[-1].append(dict(run, text=part))
        else:
            lines = [[{"text": ln}] for ln in str(text).split("\n")]
        max_w, asc0 = 0.0, 0.0
        for li, line in enumerate(lines):
            w = 0.0
            for run in line:
                rf = build_canvas_qfont(
                    c, font, float(run.get("size") or base_size) * fit, 1.0,
                    bool(run.get("bold", base_b)), bool(run.get("italic", base_i)),
                )
                fm = QFontMetricsF(rf)
                w += fm.horizontalAdvance(run["text"])
                if li == 0:
                    asc0 = max(asc0, fm.ascent())
            max_w = max(max_w, w)
        if asc0 <= 0:
            asc0 = QFontMetricsF(build_canvas_qfont(c, font, base_size * fit, 1.0, base_b, base_i)).ascent()
        step = float(ov.get("line_step") or 0) or base_size * 1.2
        return max(20.0, max_w), max(12.0, step * max(1, len(lines))), asc0

    def _update_overlay_format(self, attr, font, size, color, bold, italic, effects) -> None:
        c = self.canvas
        idx = c._selected_overlay_idx
        if not (0 <= idx < len(c._overlays)):
            return
        ov = c._overlays[idx]
        if ov.get("type") not in ("text", "text_edit") or ov.get("_deleted"):
            return
        from app.editor.canvas_overlay1 import snapshot_overlay
        before = snapshot_overlay(ov)
        was_untouched = bool(ov.get("_existing") and not ov.get("_dirty"))
        attrs = set(self._FMT_ATTRS) | {"effects"} if attr is None else {attr}
        flags = int(ov.get("flags", 0) or 0)
        old_size = float(ov.get("size") or ov.get("font_size") or size)

        if "font" in attrs:
            ov["font"] = font
            if ov.get("type") == "text_edit":
                ov["_font_changed"] = True
        if "size" in attrs:
            ov["size"] = size
            if ov.get("type") == "text_edit":
                ov["font_size"] = size
            if ov.get("line_step") and old_size > 0:
                ov["line_step"] = float(ov["line_step"]) * size / old_size
            if ov.get("runs"):
                ov["runs"] = [{k: v for k, v in r.items() if k != "size"} for r in ov["runs"]]
        if "bold" in attrs:
            flags = (flags | 16) if bold else (flags & ~16)
            if ov.get("runs"):
                ov["runs"] = [dict(r, bold=bool(bold)) for r in ov["runs"]]
        if "italic" in attrs:
            flags = (flags | 2) if italic else (flags & ~2)
            if ov.get("runs"):
                ov["runs"] = [dict(r, italic=bool(italic)) for r in ov["runs"]]
        ov["flags"] = flags
        if "color" in attrs:
            ov["color"] = color
            if ov.get("runs"):
                ov["runs"] = [dict(r, color=color) for r in ov["runs"]]
        if effects is not None and ("effects" in attrs or attr is None):
            for k in _EFFECT_KEYS:
                if k in ("has_cloud", "cloud_enabled", "has_stroke"):
                    if k in effects:
                        ov[k] = effects[k]
                    continue
                if k in effects:
                    ov[k] = effects[k]
                else:
                    ov.pop(k, None)
        if ov.get("type") == "text_edit" and attrs & {"size", "bold", "italic", "color", "effects"}:
            ov["_font_changed"] = True

        # Keep the selection frame glued to the text after a size / font / weight change.
        if attrs & {"font", "size", "bold", "italic"}:
            try:
                w, h_, asc = self._overlay_extent(ov)
                if ov.get("type") == "text" and ov.get("point") is not None:
                    px, py = float(ov["point"].x), float(ov["point"].y)
                    ov["rect"] = fitz.Rect(px, py - asc, px + w, py - asc + h_)
                elif ov.get("type") == "text_edit" and ov.get("bbox"):
                    ob = ov["bbox"]
                    ov["bbox"] = [ob[0], ob[1], max(ob[2], ob[0] + w), max(ob[3], ob[1] + h_)]
            except Exception:
                pass

        if was_untouched:
            ov["_dirty"] = True
            c.overlay_committed.emit(ov)
        else:
            c.overlay_transformed.emit(ov, before)
        if was_untouched or ov.get("_z_back"):
            c.refresh_pages({ov.get("page", 0)})
        c.overlay_changed.emit()
        c.update()

    def _style_inline_insert(self, preserve_runs: bool = True, rescale_only: bool = False):
        z = self.canvas._zoom or 1.0
        bold = bool(self.insert_flags & 16)
        italic = bool(self.insert_flags & 2)
        fnt = build_canvas_qfont(self.canvas, self.insert_font, self.insert_size, z, bold, italic)
        qcol = _color_value_to_qcolor(self.insert_color)

        self._apply_edit_stylesheet(fnt, "transparent")
        pal = self.edit.palette()
        pal.setColor(QPalette.ColorRole.Base, Qt.GlobalColor.transparent)
        self.edit.setPalette(pal)
        self.edit.apply_uniform_style(fnt, qcol, preserve_runs=preserve_runs, rescale_only=rescale_only)
        self._apply_viewport_effects(self.insert_effects)

    def _style_inline_edit(self, span: dict, preserve_runs: bool = True, rescale_only: bool = False):
        bb = span["bbox"]
        sz = float(span.get("font_size") or span.get("size") or 0)
        if sz <= 0:
            sz = max(6.0, float(bb[3] - bb[1]) * 0.75)
        z = self.canvas._zoom or 1.0
        flags = int(span.get("flags", 0) or 0)
        fname = span.get("font", "")
        bold = bool((flags & 16) or "bold" in fname.lower())
        italic = bool((flags & 2) or "italic" in fname.lower() or "oblique" in fname.lower())
        fit = qt_fit_scale(self.canvas, span, fname, bold, italic)
        fnt = build_canvas_qfont(self.canvas, fname, sz * fit, z, bold, italic)

        qcol = _color_value_to_qcolor(span.get("color", 0))
        is_added_overlay = bool(self.target_overlay and self.target_overlay.get("type") == "text")
        bg_style = "transparent" if is_added_overlay else "#FFFFFF"
        self._apply_edit_stylesheet(fnt, bg_style)
        pal = self.edit.palette()
        pal.setColor(QPalette.ColorRole.Base, Qt.GlobalColor.transparent if is_added_overlay else QColor("#FFFFFF"))
        self.edit.setPalette(pal)
        self.edit.apply_uniform_style(fnt, qcol, preserve_runs=preserve_runs, rescale_only=rescale_only)
        self._apply_viewport_effects(span)

    def restyle_for_zoom(self):
        """Re-apply the editor font at the current zoom so open text scales with the page."""
        if self.mode == "insert":
            self._style_inline_insert(preserve_runs=True, rescale_only=True)
        elif self.mode == "edit" and self.span is not None:
            self._style_inline_edit(self.span, preserve_runs=True, rescale_only=True)

    def reposition(self):
        c = self.canvas
        if self.mode is None or self.page_idx < 0 or self.page_idx >= len(c._page_offsets):
            return
        z = c._zoom or 1.0
        yo = c._page_offsets[self.page_idx][0]
        self.edit.document().setTextWidth(-1)
        doc_sz = self.edit.document().documentLayout().documentSize()
        pad_x, pad_y = self._text_origin_offset_in_edit()
        frame_w = (self.edit.width() - self.edit.viewport().width()) if self.edit.isVisible() else 2
        frame_h = (self.edit.height() - self.edit.viewport().height()) if self.edit.isVisible() else 2
        frame_w = max(2, frame_w)
        frame_h = max(2, frame_h)

        fm = self.edit.fontMetrics()
        txt = self.edit.toPlainText()
        lines = txt.split("\n") if txt else [""]
        max_line_w = max((fm.horizontalAdvance(line) for line in lines), default=0.0)
        content_w = max(max_line_w, float(doc_sz.width()))

        if self.mode == "edit" and self.span is not None:
            bb = self.span["bbox"]
            sz = float(self.span.get("font_size") or self.span.get("size") or 12.0)
            px_size = max(6.0, sz * z)
            origin = self.span.get("origin")
            cursor_extra = max(24, int(round(px_size * 1.8)))
            orig_span_w = int((bb[2] - bb[0]) * z)
            w = max(orig_span_w + 14, int(math.ceil(content_w + cursor_extra + frame_w + 8)), 64)
            content_h = max(
                float(doc_sz.height()),
                fm.lineSpacing() * len(lines) + 2.0 * self.edit.document().documentMargin(),
            )
            h = max(int((bb[3] - bb[1]) * z) + 6, int(math.ceil(content_h + frame_h + 6)), 24)
            if origin:
                baseline_y = yo + origin[1] * z
                ascent = self._line0_ascent()
                x = int(round(origin[0] * z)) - pad_x
                y = int(round(baseline_y - ascent)) - pad_y
            else:
                x = int(round(bb[0] * z)) - pad_x
                y = yo + int(round(bb[1] * z)) - pad_y
            need_w = max(c.width(), x + w + 32)
            need_h = max(c.height(), y + h + 32)
            if need_w > c.width() or need_h > c.height():
                c.setFixedSize(need_w, need_h)
            self.edit.setGeometry(x, y, w, h)
            self.edit.reset_scroll_offsets()
        elif self.mode == "insert" and self.insert_point is not None:
            px, py = self.insert_point
            size = self.insert_size
            px_size = max(6.0, size * z)
            cursor_extra = max(24, int(round(px_size * 1.8)))
            w = max(100, int(math.ceil(content_w + cursor_extra + frame_w + 8)))
            content_h = max(
                float(doc_sz.height()),
                fm.lineSpacing() * len(lines) + 2.0 * self.edit.document().documentMargin(),
            )
            h = max(24, int(math.ceil(content_h + frame_h + 6)))
            x = int(round(px * z)) - pad_x
            y = yo + int(round(py * z)) - pad_y
            need_w = max(c.width(), x + w + 32)
            need_h = max(c.height(), y + h + 32)
            if need_w > c.width() or need_h > c.height():
                c.setFixedSize(need_w, need_h)
            self.edit.setGeometry(x, y, w, h)
            self.edit.reset_scroll_offsets()

    def commit(self):
        if self.mode is None or not self.edit.isVisible():
            return
        new_text = self.edit.toPlainText()
        mode = self.mode
        page_idx = self.page_idx
        span = self.span
        target_ov = self.target_overlay
        ipoint = self.insert_point
        isize = self.insert_size
        icolor = self.insert_color
        ifont = self.insert_font
        iflags = self.insert_flags
        ieffects = dict(self.insert_effects)
        original = self.original_text

        base_color_tuple = (
            _color_value_to_tuple(span.get("color", 0))
            if (mode == "edit" and span is not None)
            else _color_value_to_tuple(icolor)
        )
        base_flags = (
            int(span.get("flags", 0) or 0)
            if (mode == "edit" and span is not None)
            else int(iflags)
        )
        if mode == "edit" and span is not None:
            _bsz = float(span.get("font_size") or span.get("size") or 0)
        else:
            _bsz = float(isize or 0)
        raw_runs = self.edit.extract_runs(
            default_color=base_color_tuple,
            default_bold=bool(base_flags & 16),
            default_italic=bool(base_flags & 2),
            default_size=_bsz,
        )
        if len(raw_runs) > 1:
            runs_to_store: list[dict] | None = raw_runs
            effective_color = raw_runs[0]["color"]
        elif len(raw_runs) == 1:
            runs_to_store = None
            effective_color = raw_runs[0]["color"]
        else:
            runs_to_store = None
            effective_color = base_color_tuple

        z = self.canvas._zoom or 1.0
        fm = self.edit.fontMetrics()
        pad_x, pad_y = self._text_origin_offset_in_edit()
        line0_ascent = self._line0_ascent()
        line_step_px = self._line_step_px()
        edit_x = self.edit.x()
        edit_y = self.edit.y()

        self.edit.viewport().setGraphicsEffect(None)  # type: ignore[arg-type]
        self.edit.hide()
        self.mode = None
        self.span = None
        self.target_overlay = None
        self.page_idx = -1
        self.insert_point = None
        self.original_text = ""
        self.canvas.update()  # edited overlay is painted again (also on early returns below)

        if mode == "edit" and span is not None:
            orig_col = span.get("_orig_color", base_color_tuple)
            orig_font = span.get("_orig_font", span.get("font", "Helvetica"))
            orig_size = float(span.get("_orig_size") or span.get("font_size") or span.get("size") or 12.0)
            orig_flags = int(span.get("_orig_flags", base_flags) or 0)
            orig_runs = span.get("_orig_runs")
            orig_effects = span.get("_orig_effects", {})
            cur_effects = {k: span[k] for k in _EFFECT_KEYS if k in span}

            bb = span["bbox"]
            span_size = float(span.get("font_size") or span.get("size") or 0)
            if span_size <= 0:
                span_size = max(6.0, float(bb[3] - bb[1]) * 0.75)
            font_name = span.get("font", "Helvetica")

            changed = (
                new_text != original
                or bool(span.get("_moved"))
                or effective_color != orig_col
                or runs_to_store != orig_runs
                or font_name != orig_font
                or abs(span_size - orig_size) > 0.05
                or base_flags != orig_flags
                or cur_effects != orig_effects
            )
            if not changed:
                return

            if target_ov is not None and target_ov in self.canvas._overlays:
                from app.editor.canvas_overlay1 import snapshot_overlay
                if target_ov.get("type") in ("text", "text_edit") and not new_text.strip():
                    idx = self.canvas._overlays.index(target_ov)
                    self.canvas._selected_overlay_idx = idx
                    self.canvas.delete_selected_overlay()
                    return

                before_snap = snapshot_overlay(target_ov)
                was_untouched = bool(target_ov.get("_existing") and not target_ov.get("_dirty"))
                target_ov["new_text"] = new_text
                target_ov["text"] = new_text
                target_ov["color"] = effective_color
                target_ov["font"] = font_name
                target_ov["size"] = span_size
                target_ov["font_size"] = span_size
                target_ov["flags"] = base_flags
                target_ov.update(fit_fields(span))
                target_ov["line_step"] = float(line_step_px / z)
                for k in _EFFECT_KEYS:
                    if k in cur_effects:
                        target_ov[k] = cur_effects[k]
                    elif k not in ("has_cloud", "cloud_enabled", "has_stroke"):
                        target_ov.pop(k, None)
                if runs_to_store:
                    target_ov["runs"] = runs_to_store
                else:
                    target_ov.pop("runs", None)
                if target_ov.get("type") == "text_edit" and font_name != orig_font:
                    target_ov["_font_changed"] = True

                lines = new_text.split("\n") or [""]
                est_w = max(20.0, max((fm.horizontalAdvance(ln) for ln in lines), default=20.0) / z)
                est_h = max(12.0, (line_step_px * len(lines)) / z)
                yo = self.canvas._page_offsets[page_idx][0] if page_idx < len(self.canvas._page_offsets) else 0
                screen_x = edit_x + pad_x
                top_screen_y = edit_y + pad_y
                baseline_screen_y = top_screen_y + line0_ascent

                if target_ov.get("type") == "text_edit" and "bbox" in target_ov:
                    ob = target_ov["bbox"]
                    target_ov["bbox"] = [ob[0], ob[1], max(ob[2], ob[0] + est_w), max(ob[3], ob[1] + est_h)]
                elif target_ov.get("type") == "text":
                    pdf_bx = screen_x / z
                    pdf_by = (baseline_screen_y - yo) / z
                    pdf_ty = (top_screen_y - yo) / z
                    target_ov["point"] = fitz.Point(pdf_bx, pdf_by)
                    target_ov["rect"] = fitz.Rect(pdf_bx, pdf_ty, pdf_bx + est_w, pdf_ty + est_h)

                if was_untouched:
                    target_ov["_dirty"] = True
                    self.canvas.overlay_committed.emit(target_ov)
                else:
                    self.canvas.overlay_transformed.emit(target_ov, before_snap)
                if was_untouched or target_ov.get("_z_back"):
                    self.canvas.refresh_pages({page_idx})
                self.canvas.overlay_changed.emit()
                self.canvas.update()
                return

            edit = {
                "type": "text_edit",
                "page": page_idx,
                "bbox": list(bb),
                "old_text": span.get("text", ""),
                "new_text": new_text,
                "size": span_size,
                "font_size": span_size,
                "color": effective_color,
                "font": font_name,
                "flags": base_flags,
                "ascender": float(span.get("ascender") or 0.8),
                "descender": float(span.get("descender") or -0.2),
                "origin": list(span.get("origin", (bb[0], bb[3]))),
                "_font_changed": bool(font_name != orig_font),
            }
            edit.update(fit_fields(span))
            for k in _EFFECT_KEYS:
                if k in cur_effects:
                    edit[k] = cur_effects[k]
            if runs_to_store:
                edit["runs"] = runs_to_store
            self.canvas.text_edit_committed.emit(page_idx, edit)
        elif mode == "insert" and ipoint is not None:
            if not new_text.strip():
                return
            yo = self.canvas._page_offsets[page_idx][0] if page_idx < len(self.canvas._page_offsets) else 0
            lines = new_text.split("\n") or [""]
            screen_x = edit_x + pad_x
            top_screen_y = edit_y + pad_y
            baseline_screen_y = top_screen_y + line0_ascent
            pdf_baseline_x = screen_x / z
            pdf_baseline_y = (baseline_screen_y - yo) / z

            est_w = max(20.0, max((fm.horizontalAdvance(ln) for ln in lines), default=20.0) / z)
            total_h_px = max(float(fm.height()), line_step_px * len(lines))
            pdf_top_y = (top_screen_y - yo) / z
            pdf_bottom_y = pdf_top_y + total_h_px / z
            rect = fitz.Rect(pdf_baseline_x, pdf_top_y, pdf_baseline_x + est_w, pdf_bottom_y)
            edit = {
                "type": "text",
                "page": page_idx,
                "point": fitz.Point(pdf_baseline_x, pdf_baseline_y),
                "rect": rect,
                "text": new_text,
                "size": isize,
                "color": effective_color,
                "font": ifont,
                "flags": iflags,
                "line_step": float(line_step_px / z),
            }
            for k in _EFFECT_KEYS:
                if k in ieffects:
                    edit[k] = ieffects[k]
            if runs_to_store:
                edit["runs"] = runs_to_store
            import logging as _lg
            _lg.getLogger("presentation.debug").info(
                "[EDIT] text inserted: page=%s point=%s rect=%s size=%s font=%r line_step=%s runs=%s text=%r",
                page_idx, edit.get("point"), edit.get("rect"), edit.get("size"), edit.get("font"),
                edit.get("line_step"), edit.get("runs"), new_text)
            self.canvas.text_inserted.emit(page_idx, edit)

    def cancel(self):
        self.edit.viewport().setGraphicsEffect(None)  # type: ignore[arg-type]
        self.edit.hide()
        self.mode = None
        self.span = None
        self.target_overlay = None
        self.page_idx = -1
        self.insert_point = None
        self.original_text = ""
        self.canvas.update()

    # ------------------------------------------------------------------ right-click / window activation
    def arm_context_menu_swallow(self) -> None:
        """A right-click just opened this box for editing: swallow the context menu that click would raise."""
        self._ctx_swallow_armed_at = time.monotonic()
        self.canvas._suppress_next_context_menu = True

    def _consume_context_swallow(self) -> bool:
        armed = self._ctx_swallow_armed_at
        self._ctx_swallow_armed_at = 0.0
        # Only swallow if the canvas has not already consumed the menu event for that same click.
        if armed and time.monotonic() - armed < 2.5 and self.canvas._suppress_next_context_menu:
            self.canvas._suppress_next_context_menu = False
            return True
        return False

    def _on_edit_context_menu(self, e) -> bool:
        """Right-click inside the open editor. The first one (the click that opened it) shows nothing;
        a later one commits the box and shows the normal text-box menu. Returns True if handled."""
        if self._consume_context_swallow():
            return True
        c = self.canvas
        ov = self.target_overlay
        if self.mode == "edit" and ov is not None and ov.get("type") in ("text", "text_edit"):
            self.commit()
            for i, cand in enumerate(c._overlays):
                if cand is ov:
                    c._selected_overlay_idx = i
                    break
            mapped = QContextMenuEvent(e.reason(), self.edit.mapToParent(e.pos()), e.globalPos())
            c._event_handler.handle_context_menu(mapped)
            return True
        return False

    def _on_app_state_changed(self, state) -> None:
        if state != Qt.ApplicationState.ApplicationActive:
            return
        if not isValid(self.edit) or not self.edit.isVisible() or self.mode is None:
            return
        self.reactivated_at = time.monotonic()

        def _refocus():
            if isValid(self.edit) and self.edit.isVisible() and self.mode is not None and not self.edit.hasFocus():
                self.edit.setFocus(Qt.FocusReason.ActiveWindowFocusReason)

        QTimer.singleShot(0, _refocus)

    def handle_event_filter(self, obj, event) -> bool:
        if obj is self.edit:
            if handle_inline_ctrl_key(self, event):
                return True
            etype = event.type()
            if etype == QEvent.Type.ShortcutOverride:
                mods = event.modifiers()
                if (mods & Qt.KeyboardModifier.ControlModifier) and not (
                    mods & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
                ):
                    if Qt.Key.Key_0 <= event.key() <= Qt.Key.Key_9 or event.key() == Qt.Key.Key_R:
                        event.accept()
                        return True
            elif etype == QEvent.Type.KeyPress:
                mods = event.modifiers()
                if (mods & Qt.KeyboardModifier.ControlModifier) and not (
                    mods & (Qt.KeyboardModifier.AltModifier | Qt.KeyboardModifier.MetaModifier)
                ):
                    if event.key() == Qt.Key.Key_R:
                        self.cancel()
                        tab = _find_tab_editar(self.canvas)
                        if tab and hasattr(tab, "reset_pdf"):
                            tab.reset_pdf()
                            event.accept()
                            return True
                    key = event.key()
                    if Qt.Key.Key_0 <= key <= Qt.Key.Key_9:
                        digit = key - Qt.Key.Key_0
                        tab = _find_tab_editar(self.canvas)
                        if tab and hasattr(tab, "_apply_color_shortcut"):
                            if tab._apply_color_shortcut(digit):
                                event.accept()
                                return True
                if event.key() == Qt.Key.Key_Escape:
                    self.cancel()
                    return True
                if event.key() == Qt.Key.Key_Tab:
                    self.commit()
                    return True
            elif etype == QEvent.Type.FocusIn:
                if event.reason() == Qt.FocusReason.ActiveWindowFocusReason:
                    self.reactivated_at = time.monotonic()
            elif etype == QEvent.Type.FocusOut:
                if event.reason() == Qt.FocusReason.ActiveWindowFocusReason:
                    # The whole window lost focus (clicked into another app / Alt+Tab): keep the box open.
                    # Qt hands focus straight back to it when the window is activated again.
                    return False
                note_focus_lost(self.canvas)
                self.commit()
                return False
        return False
