# app/viewer/annotation_painter.py
"""MrCoopersPDF – Annotation overlay painter rendering strokes, text boxes, brush circle cursor, and laser pointer."""

from __future__ import annotations

from typing import TYPE_CHECKING

from PySide6.QtCore import Qt, QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPainter, QPen

from app.constants import ACCENT
from app.viewer.annotation_richtext import (
    UNDERLINE_GAP_PX,
    layout_runs,
    prefix_width,
    selection_rects,
)
from app.viewer.annotation_types import ToolMode, _LASER_RADIUS, _OUTLINE_OFFSETS

if TYPE_CHECKING:
    from app.viewer.annotation_layer import AnnotationOverlay


class AnnotationPainter:
    """Renders freehand strokes, transparent cloud boxes, text outlines, brush circle cursor, and laser highlights."""

    @staticmethod
    def paint(overlay: AnnotationOverlay) -> None:
        p = QPainter(overlay)
        p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        p.setBrush(Qt.BrushStyle.NoBrush)

        # 1. Draw strokes and text boxes in page canvas space (transforming with panning offsets)
        p.save()
        parent = overlay.parentWidget()
        if parent is not None and hasattr(parent, "_pan_x") and hasattr(parent, "_pan_y"):
            p.translate(float(parent._pan_x), float(parent._pan_y))

        for s in overlay._strokes.get(overlay._current_page, ()):
            if len(s.points) == 1:
                radius = max(1.0, float(s.width) / 2.0)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(s.color)
                p.drawEllipse(QPointF(s.points[0]), radius, radius)
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                pen = QPen(s.color, s.width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.drawPath(s.path)

        if overlay._current_stroke is not None and len(overlay._current_stroke.points) >= 1:
            s = overlay._current_stroke
            if len(s.points) == 1:
                radius = max(1.0, float(s.width) / 2.0)
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(s.color)
                p.drawEllipse(QPointF(s.points[0]), radius, radius)
                p.setBrush(Qt.BrushStyle.NoBrush)
            else:
                pen = QPen(s.color, s.width)
                pen.setCapStyle(Qt.PenCapStyle.RoundCap)
                pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
                p.setPen(pen)
                p.drawPath(s.path)

        for box in overlay._text_boxes.get(overlay._current_page, []):
            is_active = (box is overlay._active_box)
            font = QFont("Segoe UI", int(box.font_size))
            font.setPointSizeF(box.font_size)
            p.setFont(font)
            fm = QFontMetricsF(font)

            if box.has_cloud:
                p.setPen(Qt.PenStyle.NoPen)
                p.setBrush(QColor(255, 255, 255, 102))
                p.drawRoundedRect(box.rect, 8.0, 8.0)
                p.setBrush(Qt.BrushStyle.NoBrush)

            inner_rect = box.rect.adjusted(7, 5, -7, -5)

            runs = layout_runs(box, inner_rect)
            ul_thick = max(1.5, box.font_size * 0.07)

            if box.has_stroke:
                p.setPen(QPen(QColor("#000000")))
                for run in runs:
                    p.setFont(run.font)
                    for dx, dy in _OUTLINE_OFFSETS:
                        p.drawText(QPointF(run.x + dx, run.baseline + dy), run.text)
                    if run.underline:
                        p.setPen(QPen(QColor("#000000"), ul_thick + 2.0))
                        uy = run.baseline + UNDERLINE_GAP_PX
                        p.drawLine(QPointF(run.x, uy), QPointF(run.x + run.width, uy))
                        p.setPen(QPen(QColor("#000000")))

            for run in runs:
                p.setFont(run.font)
                p.setPen(QPen(run.color))
                p.drawText(QPointF(run.x, run.baseline), run.text)
                if run.underline:
                    p.setPen(QPen(run.color, ul_thick))
                    uy = run.baseline + UNDERLINE_GAP_PX
                    p.drawLine(QPointF(run.x, uy), QPointF(run.x + run.width, uy))

            if is_active:
                p.setPen(QPen(QColor(ACCENT), 1.5, Qt.PenStyle.DashLine))
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.drawRect(box.rect)

                for h_rect in overlay._box_handles(box.rect).values():
                    p.setPen(QPen(QColor(ACCENT), 1.5))
                    p.setBrush(QColor("#FFFFFF"))
                    p.drawRect(h_rect)

                if overlay._has_text_selection():
                    s_min, s_max = overlay._get_selection_range()
                    for sel_rect in selection_rects(box, inner_rect, s_min, s_max):
                        p.fillRect(sel_rect, QColor(0, 120, 212, 90))

                elif overlay._cursor_visible and overlay.hasFocus():
                    line_idx, x_off = prefix_width(box, overlay._cursor_pos)
                    cx = inner_rect.left() + x_off
                    cy = inner_rect.top() + line_idx * fm.lineSpacing()
                    cursor_h = max(14.0, fm.height())
                    p.setPen(QPen(box.color, 1.8))
                    p.drawLine(QPointF(cx, cy), QPointF(cx, cy + cursor_h))

        p.restore()

        # 2. Draw brush circle cursor for Pen and Highlighter in screen space
        brush_pos = getattr(overlay, "_brush_pos", None)
        if overlay._tool in (ToolMode.PEN, ToolMode.HIGHLIGHTER) and brush_pos is not None:
            if overlay._tool == ToolMode.HIGHLIGHTER:
                qcol = QColor(overlay._highlighter_color)
                diameter = max(1.0, float(overlay._highlighter_width))
            else:
                qcol = QColor(overlay._pen_color)
                diameter = max(1.0, float(overlay._pen_width))
            radius = diameter / 2.0
            center = QPointF(brush_pos.x() + 0.5, brush_pos.y() + 0.5)
            lum = 0.299 * qcol.red() + 0.587 * qcol.green() + 0.114 * qcol.blue()
            ring = QColor(255, 255, 255) if lum < 140 else QColor(0, 0, 0)
            p.save()
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qcol)
            p.drawEllipse(center, radius, radius)
            p.setPen(QPen(ring, 1.0))
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawEllipse(center, radius + 0.5, radius + 0.5)
            p.restore()

        # 3. Draw laser pointer (20% opacity) in screen space
        if overlay._tool == ToolMode.LASER and overlay._laser_pos is not None:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(QColor(239, 68, 68, 51))
            p.drawEllipse(overlay._laser_pos, _LASER_RADIUS, _LASER_RADIUS)
            p.setBrush(QColor(255, 255, 255, 20))
            p.drawEllipse(overlay._laser_pos, _LASER_RADIUS // 3, _LASER_RADIUS // 3)

        p.end()