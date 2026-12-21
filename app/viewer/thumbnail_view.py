# app/viewer/thumbnail_view.py
"""Thumbnail custom QListView with drag-and-drop reordering, auto-scroll, multi-column grid support, and interactive viewport box navigation."""

from __future__ import annotations

import json
import logging
from typing import TYPE_CHECKING

from PySide6.QtCore import (
    QItemSelectionModel,
    QMimeData,
    QModelIndex,
    QPoint,
    QRect,
    Qt,
    QTimer,
)
from PySide6.QtGui import (
    QColor,
    QDrag,
    QFont,
    QPainter,
    QPen,
    QPixmap,
)
from PySide6.QtWidgets import (
    QApplication,
    QListView,
)

from app.constants import ACCENT, TEXT_SEC

if TYPE_CHECKING:
    from app.viewer.thumbnail_panel import ThumbnailPanel

_log = logging.getLogger(__name__)


class ThumbnailListView(QListView):
    """QListView supporting multi-selection, drag-and-drop page reordering, responsive multi-column layout, and Foxit-style viewport box navigation."""

    def __init__(self, panel: ThumbnailPanel) -> None:
        super().__init__(panel)
        self._panel = panel
        self._drop_target_row: int = -1
        self._auto_scroll_delta: int = 0
        self._last_drag_pos: QPoint = QPoint()
        self._drag_start_pos: QPoint = QPoint()
        self._pending_deselect_others: bool = False
        self._pending_clicked_idx: QModelIndex = QModelIndex()

        self._is_dragging_viewport: bool = False
        self._drag_start_mouse: QPoint = QPoint()
        self._drag_start_viewport: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0)
        self._drag_page_idx: int = -1
        self._drag_pix_rect: QRect = QRect()

        self._auto_scroll_timer = QTimer(self)
        self._auto_scroll_timer.setInterval(30)
        self._auto_scroll_timer.timeout.connect(self._handle_auto_scroll)

    def wheelEvent(self, event):
        if event.modifiers() & Qt.KeyboardModifier.ControlModifier:
            if event.angleDelta().y() > 0:
                self._panel._enlarge_thumbnails()
            else:
                self._panel._reduce_thumbnails()
            event.accept()
            return
        super().wheelEvent(event)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self._panel._update_grid_layout()

    # ── Drag & Drop Implementation ────────────────────────────────────────

    def _create_drag_pixmap(self, selected_pages: list[int]) -> QPixmap:
        n = len(selected_pages)
        if n == 0:
            return QPixmap()
        first_page = selected_pages[0]
        base_pix = self._panel._model._cache.get(first_page)

        target_w = 90
        target_h = 120
        dpr = self.devicePixelRatioF() or 1.0

        stack_offset = 5 if n > 1 else 0
        total_w = target_w + stack_offset * min(2, n - 1)
        total_h = target_h + stack_offset * min(2, n - 1)

        drag_pix = QPixmap(int(total_w * dpr), int(total_h * dpr))
        drag_pix.fill(Qt.GlobalColor.transparent)
        drag_pix.setDevicePixelRatio(dpr)

        p = QPainter(drag_pix)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        if n > 2:
            p.setBrush(QColor(210, 220, 225, 200))
            p.setPen(QPen(QColor(120, 140, 150, 160), 1))
            p.drawRoundedRect(
                QRect(stack_offset * 2, 0, target_w, target_h), 4, 4
            )
        if n > 1:
            p.setBrush(QColor(230, 235, 240, 220))
            p.setPen(QPen(QColor(120, 140, 150, 180), 1))
            p.drawRoundedRect(
                QRect(stack_offset, stack_offset, target_w, target_h), 4, 4
            )

        front_rect = QRect(0, stack_offset * min(2, n - 1), target_w, target_h)
        p.setBrush(QColor(255, 255, 255))
        p.setPen(QPen(QColor(ACCENT), 2))
        p.drawRoundedRect(front_rect, 4, 4)

        if base_pix and not base_pix.isNull():
            scaled = base_pix.scaled(
                target_w - 6,
                target_h - 6,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation,
            )
            pix_dpr = scaled.devicePixelRatio() or 1.0
            scaled_w = round(scaled.width() / pix_dpr)
            scaled_h = round(scaled.height() / pix_dpr)
            cx = front_rect.x() + (target_w - scaled_w) // 2
            cy = front_rect.y() + (target_h - scaled_h) // 2
            p.drawPixmap(cx, cy, scaled)
        else:
            p.setPen(QColor(TEXT_SEC))
            p.drawText(
                front_rect, Qt.AlignmentFlag.AlignCenter, f"Page {first_page + 1}"
            )

        if n > 1:
            badge_text = f"{n} pages"
            font = QFont("Segoe UI", 9, QFont.Weight.Bold)
            p.setFont(font)
            fm = p.fontMetrics()
            bw = fm.horizontalAdvance(badge_text) + 12
            bh = fm.height() + 4
            bx = total_w - bw
            by = total_h - bh
            p.setBrush(QColor(ACCENT))
            p.setPen(Qt.PenStyle.NoPen)
            p.drawRoundedRect(QRect(bx, by, bw, bh), 4, 4)
            p.setPen(QColor(255, 255, 255))
            p.drawText(
                QRect(bx, by, bw, bh), Qt.AlignmentFlag.AlignCenter, badge_text
            )

        p.end()
        return drag_pix

    def startDrag(self, supportedActions):
        selected_pages = self._panel.selected_pages()
        if (
            not selected_pages
            or not self._panel._model
            or self._panel._model.rowCount() <= 0
        ):
            return

        drag = QDrag(self)
        mime_data = QMimeData()
        mime_data.setData(
            "application/x-MrCoopersPDF-thumbnail-pages",
            json.dumps(selected_pages).encode("utf-8"),
        )
        drag.setMimeData(mime_data)

        pixmap = self._create_drag_pixmap(selected_pages)
        if pixmap and not pixmap.isNull():
            drag.setPixmap(pixmap)
            drag.setHotSpot(QPoint(pixmap.width() // 2, 20))

        try:
            drag.exec(Qt.DropAction.MoveAction)
        finally:
            self._drop_target_row = -1
            self._auto_scroll_timer.stop()
            self._auto_scroll_delta = 0
            self.viewport().update()

    def _update_drop_target(self, pos: QPoint) -> int:
        m = self.model()
        count = m.rowCount() if m is not None else 0
        if count == 0 or m is None:
            self._drop_target_row = -1
            self.viewport().update()
            return -1

        idx = self.indexAt(pos)
        cols = self._panel.column_count()
        if idx.isValid():
            rect = self.visualRect(idx)
            if cols > 1:
                target = idx.row() if pos.x() < rect.center().x() else idx.row() + 1
            else:
                target = idx.row() if pos.y() < rect.center().y() else idx.row() + 1
        else:
            first_rect = self.visualRect(m.index(0, 0))
            last_rect = self.visualRect(m.index(count - 1, 0))
            if pos.y() <= first_rect.top():
                target = 0
            elif pos.y() >= last_rect.bottom():
                target = count
            else:
                target = count
                for r in range(count):
                    r_rect = self.visualRect(m.index(r, 0))
                    if r_rect.contains(pos):
                        target = r if pos.x() < r_rect.center().x() else r + 1
                        break
                    elif pos.y() < r_rect.bottom():
                        target = r
                        break

        target = max(0, min(target, count))
        if self._drop_target_row != target:
            self._drop_target_row = target
            self.viewport().update()
        return target

    def _handle_auto_scroll(self) -> None:
        if self._auto_scroll_delta != 0:
            sb = self.verticalScrollBar()
            if sb:
                old_val = sb.value()
                sb.setValue(sb.value() + self._auto_scroll_delta)
                if sb.value() != old_val:
                    self._update_drop_target(self._last_drag_pos)

    def dragEnterEvent(self, event):
        if event.mimeData().hasFormat("application/x-MrCoopersPDF-thumbnail-pages"):
            m = self.model()
            if not m or m.rowCount() <= 0:
                event.ignore()
                return
            event.acceptProposedAction()
            self._drop_target_row = -1
        else:
            super().dragEnterEvent(event)

    def dragMoveEvent(self, event):
        if event.mimeData().hasFormat("application/x-MrCoopersPDF-thumbnail-pages"):
            pos = (
                event.position().toPoint()
                if hasattr(event, "position")
                else event.pos()
            )
            self._last_drag_pos = pos
            self._update_drop_target(pos)

            vp_height = self.viewport().height()
            margin = 40
            if pos.y() < margin:
                self._auto_scroll_delta = -max(5, int((margin - pos.y()) * 0.6))
                if not self._auto_scroll_timer.isActive():
                    self._auto_scroll_timer.start()
            elif pos.y() > vp_height - margin:
                self._auto_scroll_delta = max(
                    5, int((pos.y() - (vp_height - margin)) * 0.6)
                )
                if not self._auto_scroll_timer.isActive():
                    self._auto_scroll_timer.start()
            else:
                self._auto_scroll_delta = 0
                self._auto_scroll_timer.stop()

            event.acceptProposedAction()
        else:
            super().dragMoveEvent(event)

    def dragLeaveEvent(self, event):
        self._auto_scroll_timer.stop()
        self._auto_scroll_delta = 0
        self._drop_target_row = -1
        self.viewport().update()
        super().dragLeaveEvent(event)

    def dropEvent(self, event):
        self._auto_scroll_timer.stop()
        self._auto_scroll_delta = 0
        target = self._drop_target_row
        self._drop_target_row = -1
        self.viewport().update()

        if event.mimeData().hasFormat("application/x-MrCoopersPDF-thumbnail-pages"):
            try:
                raw_bytes = bytes(
                    event.mimeData().data(
                        "application/x-MrCoopersPDF-thumbnail-pages"
                    )
                )
                pages = json.loads(raw_bytes.decode("utf-8"))
            except Exception as exc:
                _log.warning("Failed to decode dropped thumbnail pages: %s", exc)
                return

            if not pages or target < 0:
                return

            event.acceptProposedAction()
            self._panel.action_requested.emit("reorder", (pages, target))
        else:
            super().dropEvent(event)

    def paintEvent(self, event):
        super().paintEvent(event)

        m = self.model()
        if (
            self._drop_target_row >= 0
            and m is not None
            and m.rowCount() > 0
        ):
            count = m.rowCount()
            target = max(0, min(self._drop_target_row, count))
            cols = self._panel.column_count()

            painter = QPainter(self.viewport())
            painter.setRenderHint(QPainter.RenderHint.Antialiasing)

            accent_col = QColor(ACCENT)
            pen = QPen(accent_col, 3)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            painter.setPen(pen)
            painter.setBrush(accent_col)

            if cols > 1:
                if target < count:
                    r = self.visualRect(m.index(target, 0))
                    x_draw = max(2, r.left() - 2)
                    y0 = r.top() + 4
                    y1 = r.bottom() - 4
                else:
                    r = self.visualRect(m.index(count - 1, 0))
                    x_draw = min(self.viewport().width() - 2, r.right() + 2)
                    y0 = r.top() + 4
                    y1 = r.bottom() - 4
                painter.drawLine(x_draw, y0, x_draw, y1)
                painter.drawEllipse(QPoint(x_draw, y0), 3, 3)
                painter.drawEllipse(QPoint(x_draw, y1), 3, 3)
            else:
                if target < count:
                    r = self.visualRect(m.index(target, 0))
                    y = r.top()
                else:
                    r = self.visualRect(m.index(count - 1, 0))
                    y = r.bottom()
                y_draw = max(2, min(y, self.viewport().height() - 2))
                vp_w = self.viewport().width()
                x0 = 8
                x1 = vp_w - 8
                painter.drawLine(x0, y_draw, x1, y_draw)
                painter.drawEllipse(QPoint(x0, y_draw), 3, 3)
                painter.drawEllipse(QPoint(x1, y_draw), 3, 3)

            painter.end()

    # ── Mouse, Key and Context Menu Handlers ──────────────────────────────

    def mousePressEvent(self, event):
        pos = (
            event.position().toPoint()
            if hasattr(event, "position")
            else event.pos()
        )
        if event.button() == Qt.MouseButton.LeftButton:
            self._drag_start_pos = pos
            idx = self.indexAt(pos)

            # Viewport dragging: only if explicitly clicking inside the small red box
            curr_page = self._panel._delegate._current_page
            if idx.isValid() and idx.row() == curr_page:
                rect = self.visualRect(idx)
                red_box = self._panel._delegate.get_red_box_rect(rect, curr_page)
                if red_box and red_box.contains(pos):
                    pix_rect = self._panel._delegate.get_thumbnail_pixmap_rect(rect, curr_page)
                    v_rect = self._panel._delegate._viewport_rect or (0.0, 0.0, 1.0, 1.0)
                    self._is_dragging_viewport = True
                    self._drag_start_mouse = pos
                    self._drag_page_idx = curr_page
                    self._drag_pix_rect = pix_rect
                    self._drag_start_viewport = v_rect
                    self.setCursor(Qt.CursorShape.ClosedHandCursor)
                    event.accept()
                    return

            # Multi-selection dragging: if user clicks on an already selected item without modifier,
            # don't clear the selection on press so they can drag all selected thumbnails together.
            modifiers = event.modifiers()
            has_mod = bool(modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.ShiftModifier))
            if idx.isValid() and not has_mod:
                selected_pages = self._panel.selected_pages()
                if idx.row() in selected_pages and len(selected_pages) > 1:
                    self._pending_deselect_others = True
                    self._pending_clicked_idx = idx
                    event.accept()
                    return

        self._pending_deselect_others = False
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event):
        pos = (
            event.position().toPoint()
            if hasattr(event, "position")
            else event.pos()
        )
        if getattr(self, "_is_dragging_viewport", False):
            dx = pos.x() - self._drag_start_mouse.x()
            dy = pos.y() - self._drag_start_mouse.y()
            v_x, v_y, v_w, v_h = self._drag_start_viewport
            lw = max(1, self._drag_pix_rect.width())
            lh = max(1, self._drag_pix_rect.height())
            norm_dx = dx / float(lw)
            norm_dy = dy / float(lh)
            new_vx = max(0.0, min(1.0 - v_w, v_x + norm_dx))
            new_vy = max(0.0, min(1.0 - v_h, v_y + norm_dy))
            self._panel.viewport_scroll_requested.emit(self._drag_page_idx, new_vx, new_vy)
            event.accept()
            return

        if (event.buttons() & Qt.MouseButton.LeftButton) and hasattr(self, "_drag_start_pos"):
            dist = (pos - self._drag_start_pos).manhattanLength()
            if dist >= QApplication.startDragDistance():
                self._pending_deselect_others = False
                self.startDrag(Qt.DropAction.MoveAction)
                event.accept()
                return

        super().mouseMoveEvent(event)

        if not (event.buttons() & Qt.MouseButton.LeftButton):
            idx = self.indexAt(pos)
            curr_page = self._panel._delegate._current_page
            if idx.isValid() and idx.row() == curr_page:
                rect = self.visualRect(idx)
                red_box = self._panel._delegate.get_red_box_rect(rect, curr_page)
                if red_box and red_box.contains(pos):
                    self.setCursor(Qt.CursorShape.SizeAllCursor)
                    return
            self.unsetCursor()

    def mouseReleaseEvent(self, event):
        if getattr(self, "_is_dragging_viewport", False):
            self._is_dragging_viewport = False
            self.unsetCursor()
            event.accept()
            return

        if getattr(self, "_pending_deselect_others", False):
            self._pending_deselect_others = False
            clicked_idx = getattr(self, "_pending_clicked_idx", None)
            if clicked_idx and clicked_idx.isValid():
                self.setCurrentIndex(clicked_idx)
                sm = self.selectionModel()
                if sm is not None:
                    sm.select(clicked_idx, QItemSelectionModel.SelectionFlag.ClearAndSelect)
                self._panel._on_activated(clicked_idx)
            event.accept()
            return

        super().mouseReleaseEvent(event)

    def leaveEvent(self, event):
        if getattr(self, "_is_dragging_viewport", False):
            self._is_dragging_viewport = False
        self.unsetCursor()
        super().leaveEvent(event)

    def _selected_rows_for_rotation(self) -> list[int]:
        """Return the sorted rows of the selected thumbnails (falls back to the current/clicked
        thumbnail when nothing is formally selected). Never expands to the whole document."""
        m = self.model()
        count = m.rowCount() if m is not None else 0
        if count <= 0:
            return []
        rows = sorted(
            {i.row() for i in self.selectedIndexes() if i.isValid() and 0 <= i.row() < count}
        )
        if rows:
            return rows
        cur = self.currentIndex()
        if cur.isValid() and 0 <= cur.row() < count:
            return [cur.row()]
        anchor = getattr(self._panel, "_anchor", -1)
        if 0 <= anchor < count:
            return [anchor]
        return []

    def keyPressEvent(self, event):
        key = event.key()
        modifiers = event.modifiers()

        # Left / Right Arrow navigation to cycle through pages when clicking on thumbnails
        if not (modifiers & (Qt.KeyboardModifier.ControlModifier | Qt.KeyboardModifier.AltModifier)):
            if key == Qt.Key.Key_Left:
                selected_pages = self._panel.selected_pages()
                cur = selected_pages[0] if selected_pages else self._panel._anchor
                if cur > 0:
                    target = cur - 1
                    self._panel.set_selected_pages([target])
                    self._panel.page_requested.emit(target)
                    self._panel.action_requested.emit("go_to_page", target)
                event.accept()
                return

            if key == Qt.Key.Key_Right:
                selected_pages = self._panel.selected_pages()
                cur = selected_pages[-1] if selected_pages else self._panel._anchor
                m = self.model()
                count = m.rowCount() if m is not None else 0
                if cur < count - 1:
                    target = cur + 1
                    self._panel.set_selected_pages([target])
                    self._panel.page_requested.emit(target)
                    self._panel.action_requested.emit("go_to_page", target)
                event.accept()
                return

            if key == Qt.Key.Key_Down:
                cols = self._panel.column_count()
                selected_pages = self._panel.selected_pages()
                cur = selected_pages[-1] if selected_pages else self._panel._anchor
                m = self.model()
                count = m.rowCount() if m is not None else 0
                if cur < count - 1:
                    target = min(count - 1, cur + cols)
                    self._panel.set_selected_pages([target])
                    self._panel.page_requested.emit(target)
                    self._panel.action_requested.emit("go_to_page", target)
                event.accept()
                return

            if key == Qt.Key.Key_Up:
                cols = self._panel.column_count()
                selected_pages = self._panel.selected_pages()
                cur = selected_pages[0] if selected_pages else self._panel._anchor
                if cur > 0:
                    target = max(0, cur - cols)
                    self._panel.set_selected_pages([target])
                    self._panel.page_requested.emit(target)
                    self._panel.action_requested.emit("go_to_page", target)
                event.accept()
                return

        # Ctrl+Left / Ctrl+Right rotate ONLY the thumbnails that are currently selected
        # (one clicked page or a multi-selection), never the whole document.
        if (
            (modifiers & Qt.KeyboardModifier.ControlModifier)
            and not (
                modifiers
                & (
                    Qt.KeyboardModifier.AltModifier
                    | Qt.KeyboardModifier.ShiftModifier
                    | Qt.KeyboardModifier.MetaModifier
                )
            )
            and key in (Qt.Key.Key_Left, Qt.Key.Key_Right)
        ):
            # Each rotation rewrites and reloads the document, so ignore key auto-repeat
            # to avoid flooding it with dozens of rotations while the keys are held down.
            if not event.isAutoRepeat():
                rotate_pages = self._selected_rows_for_rotation()
                if rotate_pages:
                    self._panel.action_requested.emit(
                        "rotate_right" if key == Qt.Key.Key_Right else "rotate_left",
                        rotate_pages,
                    )
            event.accept()
            return

        if key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            selected_pages = self._panel.selected_pages()
            if selected_pages:
                self._panel.action_requested.emit("delete", selected_pages)
                event.accept()
                return

        if modifiers & Qt.KeyboardModifier.ControlModifier:
            if key == Qt.Key.Key_D:
                selected_pages = self._panel.selected_pages()
                if selected_pages:
                    self._panel.action_requested.emit("duplicate", selected_pages)
                event.accept()
                return
            elif key == Qt.Key.Key_X:
                selected_pages = self._panel.selected_pages()
                if selected_pages:
                    self._panel.action_requested.emit("cut", selected_pages)
                event.accept()
                return
            elif key == Qt.Key.Key_C:
                selected_pages = self._panel.selected_pages()
                if selected_pages:
                    self._panel.action_requested.emit("copy_pages", selected_pages)
                event.accept()
                return
            elif key == Qt.Key.Key_V:
                selected_pages = self._panel.selected_pages()
                self._panel.action_requested.emit("paste_pages", selected_pages)
                event.accept()
                return
            elif key == Qt.Key.Key_Z:
                if modifiers & Qt.KeyboardModifier.ShiftModifier:
                    self._panel.action_requested.emit("redo", [])
                else:
                    self._panel.action_requested.emit("undo", [])
                event.accept()
                return
            elif key == Qt.Key.Key_Y:
                self._panel.action_requested.emit("redo", [])
                event.accept()
                return

        super().keyPressEvent(event)

    def contextMenuEvent(self, event):
        pos = event.pos()
        idx = self.indexAt(pos)
        selected_indexes = self.selectedIndexes()
        selected_pages = sorted(
            {i.row() for i in selected_indexes if i.isValid()}
        )

        if idx.isValid():
            clicked_page = idx.row()
            if clicked_page not in selected_pages:
                self.setCurrentIndex(idx)
                selected_pages = [clicked_page]
        else:
            if not selected_pages:
                selected_pages = (
                    [self._panel._anchor] if self._panel._anchor >= 0 else [0]
                )

        if not selected_pages:
            selected_pages = [0]

        self._panel._show_context_menu(event.globalPos(), selected_pages)


_ThumbnailListView = ThumbnailListView