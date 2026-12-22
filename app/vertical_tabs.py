# app/vertical_tabs.py
"""Left-hand vertical tab list that mirrors the top tab bar (which stays the source of truth)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QModelIndex, QRect, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QKeyEvent, QMouseEvent, QPainter, QPen
from PySide6.QtWidgets import (
    QAbstractItemView,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QStatusBar,
    QLabel,
    QStyle,
    QStyledItemDelegate,
    QStyleOptionViewItem,
    QVBoxLayout,
    QWidget,
)

from app.constants import ACCENT, TEXT_PRI, _LP
from app.utils import svg_icon

_ROW_H = 34
_CLOSE_W = 30


def _close_rect(row: QRect) -> QRect:
    return QRect(row.right() - _CLOSE_W, row.top() + (row.height() - 22) // 2, 22, 22)


class _TabDelegate(QStyledItemDelegate):
    def __init__(self, view: "_TabList") -> None:
        super().__init__(view)
        self.view = view
        self.dark = True

    def sizeHint(self, option: QStyleOptionViewItem, index: QModelIndex) -> QSize:
        return QSize(100, _ROW_H + 3)

    def paint(self, painter: QPainter, option: QStyleOptionViewItem, index: QModelIndex) -> None:
        selected = bool(option.state & QStyle.StateFlag.State_Selected)
        hover = bool(option.state & QStyle.StateFlag.State_MouseOver)
        row = option.rect.adjusted(0, 0, 0, -3)
        if self.dark:
            bg = "#1E1E1E" if selected else ("#323232" if hover else "#282828")
            fg = "#FFFFFF" if selected or hover else "#A0A0A0"
            border = "#444444" if selected else "#383838"
        else:
            bg = "#FFFFFF" if selected else ("#EEF2F6" if hover else "#DEE4EA")
            fg = _LP if selected or hover else "#4B5563"
            border = "#CBD5E1"

        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(QColor(border), 1))
        painter.setBrush(QColor(bg))
        painter.drawRoundedRect(row.adjusted(0, 0, -1, -1), 6, 6)
        if selected:
            painter.fillRect(QRect(row.left() + 1, row.top() + 6, 3, row.height() - 12), QColor(ACCENT))

        font = QFont(option.font)
        font.setBold(selected)
        painter.setFont(font)
        painter.setPen(QColor(fg))
        text_rect = row.adjusted(12, 0, -(_CLOSE_W + 6), 0)
        text = painter.fontMetrics().elidedText(
            str(index.data() or ""), Qt.TextElideMode.ElideMiddle, text_rect.width()
        )
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, text)

        c = _close_rect(row).center()
        painter.setPen(QPen(QColor(fg), 1.5, Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap))
        painter.drawLine(c.x() - 3, c.y() - 3, c.x() + 3, c.y() + 3)
        painter.drawLine(c.x() + 3, c.y() - 3, c.x() - 3, c.y() + 3)
        painter.restore()


class _TabList(QListWidget):
    def __init__(self, win: Any, tab_bar: Any) -> None:
        super().__init__()
        self.win = win
        self.tab_bar = tab_bar
        self.setFrameShape(QListWidget.Shape.NoFrame)
        self.setMouseTracking(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollMode(QAbstractItemView.ScrollMode.ScrollPerPixel)
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

    def _context_menu(self, pos) -> None:
        item = self.itemAt(pos)
        if item is not None:
            self.win._on_tab_context_menu(pos, self.row(item), self.viewport().mapToGlobal(pos))

    def mousePressEvent(self, event: QMouseEvent) -> None:
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item is None:
            return
        row = self.row(item)
        button = event.button()
        on_close = _close_rect(self.visualItemRect(item).adjusted(0, 0, 0, -3)).contains(pos)
        if button == Qt.MouseButton.MiddleButton or (button == Qt.MouseButton.LeftButton and on_close):
            # Deferred: closing may open a dialog and rebuilds this list.
            QTimer.singleShot(0, lambda r=row: self.tab_bar.tabCloseRequested.emit(r))
            event.accept()
            return
        if button == Qt.MouseButton.LeftButton:
            was_current = row == self.tab_bar.currentIndex()
            super().mousePressEvent(event)
            if was_current:
                self.tab_bar.active_tab_clicked.emit()
            else:
                self.tab_bar.setCurrentIndex(row)

    def mouseDoubleClickEvent(self, event: QMouseEvent) -> None:
        if self.itemAt(event.position().toPoint()) is None:
            self.win._open_pdf()
            event.accept()

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if (event.modifiers() & Qt.KeyboardModifier.ControlModifier) and event.key() == Qt.Key.Key_V:
            self.tab_bar.keyPressEvent(event)
            return
        super().keyPressEvent(event)
        if event.key() in (Qt.Key.Key_Up, Qt.Key.Key_Down, Qt.Key.Key_Home, Qt.Key.Key_End):
            self.tab_bar.setCurrentIndex(self.currentRow())

    def dropEvent(self, event) -> None:
        if event.source() is not self:
            event.ignore()  # let file drops reach the main window
            return
        src = self.currentRow()
        pos = event.position().toPoint()
        item = self.itemAt(pos)
        if item is None:
            dst = self.count() - 1
        else:
            dst = self.row(item)
            below = pos.y() > self.visualItemRect(item).center().y()
            if below:
                dst += 1
            if src < dst:
                dst -= 1
        # The window moves viewers and tabs together; Qt must not move rows itself.
        event.setDropAction(Qt.DropAction.IgnoreAction)
        event.accept()
        self.win.reorder_tab(src, max(0, min(dst, self.count() - 1)))


_SVG_PANE = (
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24" fill="none" stroke="{color}" '
    'stroke-width="2" stroke-linecap="round" stroke-linejoin="round">'
    '<rect x="3" y="3" width="18" height="18" rx="2"/><path d="M9 3v18"/></svg>'
)


class TabPaneStatusBar(QStatusBar):
    """Status bar with a permanent show/hide button at the far left.

    QStatusBar hides left-side widgets while showMessage() text is up, so the
    message is drawn in a label next to the button instead.
    """

    def __init__(self) -> None:
        super().__init__()
        self.pane_btn = QPushButton()
        self.pane_btn.setFixedSize(24, 20)
        self.pane_btn.setIconSize(QSize(15, 15))
        self.pane_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.pane_btn.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.pane_btn.setToolTip("Show / Hide Vertical Tab Pane (Alt+B)")
        self.pane_btn.setAccessibleName("Show / Hide Vertical Tab Pane")
        self.pane_btn.setStyleSheet(
            "QPushButton { border: none; border-radius: 4px; background: transparent;"
            " padding: 0px; min-width: 24px; min-height: 20px; }"
            "QPushButton:hover { background: rgba(128, 128, 128, 0.30); }"
        )
        self._msg = QLabel()
        self._msg.setMinimumWidth(1)  # long messages must not widen the window
        self.addWidget(self.pane_btn)
        self.addWidget(self._msg, 1)
        self._clear_timer = QTimer(self)
        self._clear_timer.setSingleShot(True)
        self._clear_timer.timeout.connect(self.clearMessage)
        self.set_pane_state(False, True)

    def showMessage(self, message: str, timeout: int = 0) -> None:
        self._msg.setText(message)
        self._clear_timer.stop()
        if timeout > 0:
            self._clear_timer.start(timeout)

    def currentMessage(self) -> str:
        return self._msg.text()

    def clearMessage(self) -> None:
        self._msg.clear()

    def set_pane_state(self, shown: bool, dark: bool) -> None:
        color = ACCENT if shown else (TEXT_PRI if dark else _LP)
        self.pane_btn.setIcon(svg_icon(_SVG_PANE, color=color, size=15))


class VerticalTabPanel(QWidget):
    def __init__(self, win: Any, tab_bar: Any) -> None:
        super().__init__()
        self.win = win
        self.tab_bar = tab_bar
        self.setObjectName("vertical_tabs_panel")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setMinimumWidth(150)
        self.setMaximumWidth(480)

        lay = QVBoxLayout(self)
        lay.setContentsMargins(6, 6, 6, 6)
        self.list = _TabList(win, tab_bar)
        self.delegate = _TabDelegate(self.list)
        self.list.setItemDelegate(self.delegate)
        lay.addWidget(self.list)

        # Coalesce bursts of tab changes into one rebuild.
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(0)
        self._timer.timeout.connect(self.refresh)

        tab_bar.on_tabs_changed = self.schedule_refresh
        tab_bar.currentChanged.connect(lambda _: self.schedule_refresh())

        self.update_theme(getattr(win, "_dark_mode", True))
        self.setVisible(False)

    def schedule_refresh(self) -> None:
        self._timer.start()

    def refresh(self) -> None:
        bar = self.tab_bar
        while self.list.count() > bar.count():
            self.list.takeItem(self.list.count() - 1)
        while self.list.count() < bar.count():
            self.list.addItem(QListWidgetItem())
        for i in range(bar.count()):
            item = self.list.item(i)
            item.setText(bar.tabText(i))
            item.setToolTip(bar.tabToolTip(i))
        current = bar.currentIndex()
        if 0 <= current < self.list.count():
            self.list.setCurrentRow(current)
            self.list.scrollToItem(self.list.item(current))

    def save_width(self) -> None:
        if not self.isVisible():
            return
        from app.i18n import _update_config

        width = self.width()
        try:
            _update_config(lambda cfg: cfg.__setitem__("vertical_tabs_width", width))
        except Exception:
            pass

    def update_theme(self, dark: bool) -> None:
        self.delegate.dark = dark
        bg, border = ("#202020", "#3A3A3A") if dark else ("#E8EEF3", "#CBD5E1")
        self.setStyleSheet(
            f"#vertical_tabs_panel {{ background: {bg}; border-right: 1px solid {border}; }}"
            "QListWidget { background: transparent; border: none; outline: none; }"
        )
        self.list.viewport().update()
