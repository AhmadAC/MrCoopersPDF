# app/viewer/pinyin_hover.py
"""Hover over Chinese text on a PDF page or in the HTML preview to see tone-coloured pinyin (same rules as MrCoopersNotepad)."""

from __future__ import annotations

import json
import re
from typing import Any

from PySide6.QtCore import QEvent, QObject, Qt, QTimer
from PySide6.QtGui import QCursor
from PySide6.QtWidgets import QLabel

_HANZI = re.compile(r"[\u4e00-\u9fff]")
_TONE_COLORS = {1: "#FF4444", 2: "#2ECC71", 3: "#3DAEE9", 4: "#9B59B6"}
_SANDHI_COLOR = "#FFA500"
_NEUTRAL_COLOR = "#9E9E9E"
_THIRD_TO_SECOND = str.maketrans("ǎěǐǒǔǚǍĚǏǑǓǙ", "áéíóúǘÁÉÍÓÚǗ")


def pinyin_html(text: str) -> str:
    """Coloured pinyin for the Chinese characters in text; "" if pypinyin is missing."""
    try:
        import pypinyin
    except ImportError:
        return ""
    chars = "".join(_HANZI.findall(text))
    if not chars:
        return ""
    marks = pypinyin.pinyin(chars, style=pypinyin.Style.TONE)
    nums = pypinyin.pinyin(chars, style=pypinyin.Style.TONE3)
    parts = []
    for m, n in zip(marks, nums):
        if m and n:
            tone = int(n[0][-1]) if n[0][-1:].isdigit() else 5
            parts.append([m[0], tone, False])
    # Third-tone sandhi: a 3rd tone before another 3rd tone is said as a 2nd tone.
    for cur, nxt in zip(parts, parts[1:]):
        if cur[1] == 3 and nxt[1] == 3:
            cur[0], cur[1], cur[2] = cur[0].translate(_THIRD_TO_SECOND), 2, True
    return " ".join(
        f"<span style='color: {_SANDHI_COLOR if s else _TONE_COLORS.get(t, _NEUTRAL_COLOR)};'>{m}</span>"
        for m, t, s in parts
    )


class PinyinHover(QObject):
    def __init__(self, canvas: Any) -> None:
        super().__init__(canvas)
        self.canvas = canvas
        self._text = ""
        self._key: tuple | None = None
        self._tip: QLabel | None = None
        self._timer = QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(400)
        self._timer.timeout.connect(self._show)
        canvas.setMouseTracking(True)
        canvas.installEventFilter(self)

    def eventFilter(self, watched, event) -> bool:
        kind = event.type()
        if kind == QEvent.Type.MouseMove and event.buttons() == Qt.MouseButton.NoButton:
            key, text = self._run_at(event.position())
            if key != self._key:
                self.hide()
                self._key, self._text = key, text
                if text:
                    self._timer.start()
        elif kind in (
            QEvent.Type.Leave, QEvent.Type.Hide, QEvent.Type.MouseButtonPress,
            QEvent.Type.Wheel, QEvent.Type.KeyPress, QEvent.Type.WindowDeactivate,
        ):
            self.hide()
        return False

    def hide(self) -> None:
        self._timer.stop()
        self._key, self._text = None, ""
        if self._tip is not None:
            self._tip.hide()

    def _tip_parent(self):
        return self.canvas.window()

    def _run_at(self, pos) -> tuple[tuple | None, str]:
        """(identity, text) of the unbroken run of Chinese characters under the pointer."""
        c = self.canvas
        z = c._zoom or 1.0
        for page_idx, entry in enumerate(c._entries):
            if not entry.y_off <= pos.y() <= entry.y_off + entry.h:
                continue
            px = (pos.x() - c.page_x_offset(entry)) / z
            py = (pos.y() - entry.y_off) / z
            for line_idx, line in enumerate(c._interaction.ensure_entry_lines(entry)):
                if not line["y0"] <= py <= line["y1"]:
                    continue
                chars = line["chars"]
                for i, ch in enumerate(chars):
                    if ch[0] <= px <= ch[2] and _HANZI.match(ch[4]):
                        start, end = i, i + 1
                        while start > 0 and _HANZI.match(chars[start - 1][4]):
                            start -= 1
                        while end < len(chars) and _HANZI.match(chars[end][4]):
                            end += 1
                        return (page_idx, line_idx, start), "".join(x[4] for x in chars[start:end])
        return None, ""

    def _show(self) -> None:
        html = pinyin_html(self._text)
        if not html:
            return
        if self._tip is None:
            tip = QLabel(
                self._tip_parent(),
                Qt.WindowType.ToolTip | Qt.WindowType.FramelessWindowHint
                | Qt.WindowType.WindowStaysOnTopHint | Qt.WindowType.WindowTransparentForInput,
            )
            tip.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            tip.setWindowOpacity(0.9)
            tip.setTextFormat(Qt.TextFormat.RichText)
            tip.setStyleSheet(
                "QLabel { background-color: #1e1e1e; border: 1px solid #555; border-radius: 6px;"
                " padding: 4px 8px; font-size: 18px; font-family: 'Segoe UI', Arial, sans-serif; }"
            )
            self._tip = tip
        tip = self._tip
        tip.setWordWrap(False)
        tip.setMinimumWidth(0)
        tip.setMaximumWidth(16777215)
        tip.setText(html)
        tip.adjustSize()
        if tip.width() > 640:  # long sentences wrap instead of running off screen
            tip.setWordWrap(True)
            tip.setFixedWidth(640)
            tip.adjustSize()
        cursor = QCursor.pos()
        x, y = cursor.x() - tip.width() // 2, cursor.y() - tip.height() - 10
        screen = self.canvas.screen()
        if screen is not None:
            area = screen.availableGeometry()
            x = max(area.left(), min(x, area.right() - tip.width()))
            if y < area.top():
                y = cursor.y() + 20
        tip.move(x, y)
        tip.show()


# Returns JSON {text, rects} for the run of Chinese characters at (x, y), or null.
# A run may cross inline tags (<b>, <span>, links) but not blocks, <br> or images.
_HTML_RUN_JS = r"""
(function (x, y) {
    const hanzi = /[\u4e00-\u9fff]/;
    const caret = document.caretRangeFromPoint(x, y);
    if (!caret || caret.startContainer.nodeType !== Node.TEXT_NODE) return null;
    const node = caret.startContainer;
    const rectsOf = (n, i) => {
        const r = document.createRange();
        r.setStart(n, i);
        r.setEnd(n, i + 1);
        return Array.from(r.getClientRects());
    };
    const inside = r => x >= r.left && x <= r.right && y >= r.top && y <= r.bottom;
    // The caret can land on either side of the character under the pointer.
    const offset = [caret.startOffset, caret.startOffset - 1].find(
        i => i >= 0 && i < node.length && hanzi.test(node.data[i]) && rectsOf(node, i).some(inside));
    if (offset === undefined) return null;

    const inline = el => /^(inline$|ruby|contents)/.test(getComputedStyle(el).display);
    let block = node.parentElement;
    while (block.parentElement && inline(block)) block = block.parentElement;

    const chars = [];  // [textNode, index], or null where a run must break
    let hit = -1;
    (function walk(parent) {
        for (const child of parent.childNodes) {
            if (child.nodeType === Node.TEXT_NODE) {
                for (let i = 0; i < child.length; i++) {
                    if (child === node && i === offset) hit = chars.length;
                    chars.push(hanzi.test(child.data[i]) ? [child, i] : null);
                }
            } else if (child.nodeType === Node.ELEMENT_NODE) {
                if (/^(RT|RP|SCRIPT|STYLE)$/.test(child.tagName)) continue;
                if (getComputedStyle(child).display === "none") continue;
                const breaks = /^(BR|IMG)$/.test(child.tagName) || !inline(child);
                if (breaks) chars.push(null);
                walk(child);
                if (breaks) chars.push(null);
            }
        }
    })(block);
    if (hit < 0) return null;

    let start = hit, end = hit + 1;
    while (start > 0 && chars[start - 1]) start--;
    while (end < chars.length && chars[end]) end++;
    const run = chars.slice(start, end);
    return JSON.stringify({
        text: run.map(c => c[0].data[c[1]]).join(""),
        rects: run.flatMap(c => rectsOf(c[0], c[1])).map(r => [r.left, r.top, r.right, r.bottom])
    });
})
"""


class HtmlPinyinHover(PinyinHover):
    """The same popup for a QWebEngineView. The page is asked for the text once the pointer rests."""

    def __init__(self, view: Any) -> None:
        super().__init__(view)
        self._pos = None
        self._rects: list = []  # page areas of the current run, in CSS pixels
        self._request = 0  # makes late answers from the page harmless
        view.loadStarted.connect(self.hide)
        # Mouse events go to the web view's internal child widget, not to the view itself.
        for child in view.children():
            self._watch(child)

    def _watch(self, child) -> None:
        if child.isWidgetType():
            child.setMouseTracking(True)
            child.installEventFilter(self)

    def _tip_parent(self):
        return self.canvas  # so the popup is destroyed along with the preview

    def eventFilter(self, watched, event) -> bool:
        if self._tip is not None and watched is self._tip:
            return False
        kind = event.type()
        if kind == QEvent.Type.ChildPolished and watched is self.canvas:
            if event.child() is not self._tip:
                self._watch(event.child())  # the engine can replace its input widget
        elif kind == QEvent.Type.MouseMove:
            if event.buttons() == Qt.MouseButton.NoButton:
                self._moved(event.position())
            return False
        return super().eventFilter(watched, event)

    def _moved(self, pos) -> None:
        zoom = self.canvas.zoomFactor() or 1.0
        x, y = pos.x() / zoom, pos.y() / zoom
        if any(l <= x <= r and t <= y <= b for l, t, r, b in self._rects):
            return  # still on the same run, keep the popup
        self.hide()
        self._pos = (x, y)
        self._timer.start()

    def hide(self) -> None:
        self._request += 1
        self._rects = []
        super().hide()

    def _show(self) -> None:
        from PySide6.QtWebEngineCore import QWebEngineScript

        request = self._request

        def answer(run) -> None:
            if request != self._request or not run:
                return
            run = json.loads(run)
            self._text, self._rects = run["text"], run["rects"]
            PinyinHover._show(self)

        self.canvas.page().runJavaScript(
            f"{_HTML_RUN_JS}({json.dumps(self._pos[0])}, {json.dumps(self._pos[1])})",
            QWebEngineScript.ScriptWorldId.ApplicationWorld,
            answer,
        )
