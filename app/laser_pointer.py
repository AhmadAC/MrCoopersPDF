# app/laser_pointer.py
"""MrCoopersPDF - Laser pointer (Alt+L): the mouse cursor is replaced by a glowing red dot.

Main window (viewer and editor): a transparent overlay paints the dot, ported from PyperPoint.
Slide show: Alt+L toggles the presentation's own laser tool.
"""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QObject, QPoint, QPointF, QRect, Qt, QTimer
from PySide6.QtGui import QColor, QCursor, QGuiApplication, QPainter, QRadialGradient
from PySide6.QtWidgets import QApplication, QWidget
from shiboken6 import isValid

from app.viewer.annotation_types import ToolMode

CORE_RADIUS = 5.0
GLOW_RADIUS = 20.0


class LaserOverlay(QWidget):
    """Transparent layer above the window that only paints the dot; it never takes mouse input."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setStyleSheet("background: transparent;")
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self._point: QPoint | None = None  # in this widget's coordinates, None = hidden

    @property
    def point(self) -> QPoint | None:
        return self._point

    @staticmethod
    def _dirty_rect(p: QPoint) -> QRect:
        r = int(GLOW_RADIUS) + 2
        return QRect(p.x() - r, p.y() - r, 2 * r, 2 * r)

    def set_point(self, point: QPoint | None) -> None:
        if point == self._point:
            return
        old, self._point = self._point, point
        if old is not None:
            self.update(self._dirty_rect(old))
        if point is not None:
            self.update(self._dirty_rect(point))

    def paintEvent(self, event) -> None:
        if self._point is None:
            return
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        c = QPointF(self._point)
        glow = QRadialGradient(c, GLOW_RADIUS)
        glow.setColorAt(0.0, QColor(255, 40, 40, 200))
        glow.setColorAt(0.35, QColor(255, 30, 30, 110))
        glow.setColorAt(1.0, QColor(255, 0, 0, 0))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(glow)
        painter.drawEllipse(c, GLOW_RADIUS, GLOW_RADIUS)
        painter.setBrush(QColor(255, 32, 32))
        painter.drawEllipse(c, CORE_RADIUS, CORE_RADIUS)
        painter.setBrush(QColor(255, 120, 120, 235))
        painter.drawEllipse(c, CORE_RADIUS * 0.45, CORE_RADIUS * 0.45)
        painter.end()


class LaserPointer(QObject):
    """Owns the overlay of one window. The dot follows QCursor.pos(), so it works above any child widget."""

    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self._window = window
        self._enabled = False
        self._cursor_hidden = False
        self._overlay = LaserOverlay(window)
        self._overlay.hide()
        self._timer = QTimer(self)
        self._timer.setInterval(15)
        self._timer.timeout.connect(self._tick)

    def is_enabled(self) -> bool:
        return self._enabled

    def toggle(self) -> None:
        self.set_enabled(not self._enabled)

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)
        if self._enabled:
            self._overlay.setGeometry(self._window.rect())
            self._overlay.show()
            self._overlay.raise_()
            self._timer.start()
            self._tick()
        else:
            self._timer.stop()
            self._set_cursor_hidden(False)
            self._overlay.set_point(None)
            self._overlay.hide()

    def _tick(self) -> None:
        ov = self._overlay
        if not isValid(ov) or not isValid(self._window):
            return
        if ov.geometry() != self._window.rect():
            ov.setGeometry(self._window.rect())
        # Stay above widgets created or raised after the pointer was switched on.
        siblings = [w for w in self._window.children() if isinstance(w, QWidget) and not w.isWindow()]
        if siblings and siblings[-1] is not ov:
            ov.raise_()
        local = ov.mapFromGlobal(QCursor.pos())
        over_window = (
            self._window.isVisible()
            and self._window.isActiveWindow()
            and ov.rect().contains(local)
            and QApplication.activePopupWidget() is None  # menus need the normal cursor
        )
        ov.set_point(local if over_window else None)
        self._set_cursor_hidden(over_window)

    def _set_cursor_hidden(self, hidden: bool) -> None:
        if hidden and not self._cursor_hidden:
            QGuiApplication.setOverrideCursor(Qt.CursorShape.BlankCursor)
            self._cursor_hidden = True
        elif not hidden and self._cursor_hidden:
            QGuiApplication.restoreOverrideCursor()
            self._cursor_hidden = False


def _active_presentation() -> Any:
    """Return the slide-show pane that has the keyboard, or None when no slide show is active."""
    widget = QApplication.focusWidget() or QApplication.activeWindow()
    while widget is not None:
        if hasattr(widget, "_active_pane"):  # split-screen slide show host
            return widget._active_pane()
        if hasattr(widget, "_toggle_tool") and hasattr(widget, "_overlay"):
            return widget
        widget = widget.parentWidget()
    return None


def toggle_laser_pointer(win: Any) -> None:
    """Alt+L: toggle the laser in the running slide show, otherwise on the main window."""
    pres = _active_presentation()
    if pres is not None:
        pres._toggle_tool(ToolMode.LASER)
        return
    laser = getattr(win, "_laser_pointer", None)
    if laser is None:
        laser = win._laser_pointer = LaserPointer(win)
    laser.toggle()
    status = getattr(win, "_set_status", None)
    if callable(status):
        status("Laser pointer on (Alt+L)" if laser.is_enabled() else "Laser pointer off")
