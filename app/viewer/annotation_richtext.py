# app/viewer/annotation_richtext.py
"""MrCoopersPDF – Per-character rich text (bold, underline, color) helpers for presentation text boxes."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Iterator, Optional

from PySide6.QtCore import QPointF, QRectF
from PySide6.QtGui import QColor, QFont, QFontMetricsF

UNDERLINE_GAP_PX = 3.0
FONT_FAMILY = "Segoe UI"


@dataclass(frozen=True)
class CharStyle:
    """Formatting of one character. color None means the text box's base color."""

    bold: bool = False
    underline: bool = False
    color: Optional[tuple[int, int, int]] = None


DEFAULT_STYLE = CharStyle()


@dataclass
class RunLayout:
    """One positioned run of identically formatted characters on a single line."""

    x: float
    baseline: float
    text: str
    font: QFont
    color: QColor
    width: float
    underline: bool
    line_index: int
    start: int


def make_font(size: float, bold: bool = False) -> QFont:
    font = QFont(FONT_FAMILY, int(size))
    font.setPointSizeF(size)
    font.setBold(bool(bold))
    return font


def _fm(size: float, bold: bool, device: Any = None) -> QFontMetricsF:
    font = make_font(size, bold)
    return QFontMetricsF(font, device) if device is not None else QFontMetricsF(font)


def line_height(size: float, device: Any = None) -> float:
    return _fm(size, False, device).lineSpacing()


def line_ascent(size: float, device: Any = None) -> float:
    return _fm(size, False, device).ascent()


def normalize_styles(box: Any) -> list[CharStyle]:
    """Keep box.styles the same length as box.text (pads with the last style, truncates extras)."""
    n = len(box.text)
    st = box.styles
    if len(st) == n:
        return st
    if len(st) > n:
        del st[n:]
    else:
        fill = st[-1] if st else DEFAULT_STYLE
        st.extend([fill] * (n - len(st)))
    return st


def has_formatting(box: Any) -> bool:
    return any(s != DEFAULT_STYLE for s in normalize_styles(box))


def clear_color_overrides(box: Any) -> None:
    st = normalize_styles(box)
    for i, s in enumerate(st):
        if s.color is not None:
            st[i] = CharStyle(s.bold, s.underline, None)


def qcolor_of(style: CharStyle, base: QColor) -> QColor:
    if style.color is None:
        return QColor(base)
    return QColor(style.color[0], style.color[1], style.color[2])


def iter_lines(text: str) -> Iterator[tuple[int, int, str]]:
    """Yield (line_index, start_offset, line_text) for every line of text."""
    pos = 0
    for li, ln in enumerate(text.split("\n")):
        yield li, pos, ln
        pos += len(ln) + 1


def split_runs(box: Any, start: int, line_text: str) -> list[tuple[str, CharStyle]]:
    """Group the characters of one line into runs of identical style."""
    styles = normalize_styles(box)
    runs: list[tuple[str, CharStyle]] = []
    cur = ""
    cur_style: Optional[CharStyle] = None
    for i, ch in enumerate(line_text):
        s = styles[start + i]
        if cur_style is None or s == cur_style:
            cur += ch
            cur_style = s
        else:
            runs.append((cur, cur_style))
            cur, cur_style = ch, s
    if cur_style is not None:
        runs.append((cur, cur_style))
    return runs


def line_width(box: Any, start: int, line_text: str, size: float, device: Any = None) -> float:
    total = 0.0
    for txt, st in split_runs(box, start, line_text):
        total += _fm(size, st.bold, device).horizontalAdvance(txt)
    return total


def max_line_width(box: Any, size: Optional[float] = None, device: Any = None) -> float:
    sz = box.font_size if size is None else size
    return max((line_width(box, s, ln, sz, device) for _li, s, ln in iter_lines(box.text)), default=0.0)


def prefix_width(box: Any, text_index: int, device: Any = None) -> tuple[int, float]:
    """Return (line_index, x offset inside the line) of the caret placed before text_index."""
    text_index = max(0, min(len(box.text), text_index))
    for li, start, ln in iter_lines(box.text):
        if text_index <= start + len(ln):
            col = text_index - start
            return li, line_width(box, start, ln[:col], box.font_size, device)
    return 0, 0.0


def index_at_point(box: Any, pt: QPointF, inner: QRectF, device: Any = None) -> int:
    """Map a point in overlay space to the nearest caret index in the box text."""
    lh = line_height(box.font_size, device)
    lines = list(iter_lines(box.text))
    li = int((pt.y() - inner.top()) // max(1.0, lh))
    li = max(0, min(len(lines) - 1, li))
    _i, start, ln = lines[li]
    x = pt.x() - inner.left()
    best, best_d = 0, abs(x)
    for col in range(1, len(ln) + 1):
        w = line_width(box, start, ln[:col], box.font_size, device)
        d = abs(x - w)
        if d < best_d:
            best, best_d = col, d
    return start + best


def word_range(text: str, idx: int) -> tuple[int, int]:
    """Return the (start, end) of the word, or whitespace run, around caret index idx."""
    if not text:
        return 0, 0
    i = max(0, min(len(text) - 1, idx))
    if idx >= len(text) or text[i] == "\n":
        i = max(0, min(len(text) - 1, idx - 1))
    if text[i] == "\n":
        return i, i

    def kind(c: str) -> int:
        if c.isalnum() or c == "_":
            return 0
        return 1 if c.isspace() else 2

    k = kind(text[i])
    s = i
    while s > 0 and text[s - 1] != "\n" and kind(text[s - 1]) == k:
        s -= 1
    e = i + 1
    while e < len(text) and text[e] != "\n" and kind(text[e]) == k:
        e += 1
    return s, e


def style_at_cursor(box: Any, pos: int) -> CharStyle:
    """Style that newly typed text inherits at caret position pos."""
    styles = normalize_styles(box)
    if not styles:
        return DEFAULT_STYLE
    if pos > 0:
        return styles[min(pos, len(styles)) - 1]
    return styles[0]


def replace_range(box: Any, s_min: int, s_max: int, new_text: str, style: CharStyle) -> None:
    """Replace text[s_min:s_max] with new_text, keeping the style list in sync."""
    styles = normalize_styles(box)
    box.text = box.text[:s_min] + new_text + box.text[s_max:]
    box.styles = styles[:s_min] + [style] * len(new_text) + styles[s_max:]


def toggle_flag(box: Any, s_min: int, s_max: int, flag: str) -> bool:
    """Toggle 'bold' or 'underline' over a range: remove it if the whole range has it, else add it everywhere."""
    styles = normalize_styles(box)
    rng = [i for i in range(s_min, s_max) if box.text[i] != "\n"]
    if not rng:
        return False
    target = not all(getattr(styles[i], flag) for i in rng)
    for i in rng:
        s = styles[i]
        styles[i] = CharStyle(
            target if flag == "bold" else s.bold,
            target if flag == "underline" else s.underline,
            s.color,
        )
    return target


def set_range_color(box: Any, s_min: int, s_max: int, rgb: tuple[int, int, int]) -> None:
    styles = normalize_styles(box)
    for i in range(s_min, s_max):
        s = styles[i]
        styles[i] = CharStyle(s.bold, s.underline, rgb)


def layout_runs(box: Any, inner: QRectF, device: Any = None) -> list[RunLayout]:
    """Position every run of the box on screen (overlay space)."""
    out: list[RunLayout] = []
    lh = line_height(box.font_size, device)
    asc = line_ascent(box.font_size, device)
    for li, start, ln in iter_lines(box.text):
        x = inner.left()
        baseline = inner.top() + li * lh + asc
        offset = 0
        for txt, st in split_runs(box, start, ln):
            font = make_font(box.font_size, st.bold)
            w = QFontMetricsF(font, device).horizontalAdvance(txt) if device is not None else QFontMetricsF(font).horizontalAdvance(txt)
            out.append(RunLayout(x, baseline, txt, font, qcolor_of(st, box.color), w, st.underline, li, start + offset))
            x += w
            offset += len(txt)
    return out


def selection_rects(box: Any, inner: QRectF, s_min: int, s_max: int, device: Any = None) -> list[QRectF]:
    """One highlight rectangle per line touched by the selection."""
    rects: list[QRectF] = []
    lh = line_height(box.font_size, device)
    fm_h = _fm(box.font_size, False, device).height()
    for li, start, ln in iter_lines(box.text):
        a = max(s_min, start)
        b = min(s_max, start + len(ln))
        if b <= a:
            continue
        x0 = line_width(box, start, ln[: a - start], box.font_size, device)
        x1 = line_width(box, start, ln[: b - start], box.font_size, device)
        rects.append(QRectF(inner.left() + x0, inner.top() + li * lh, max(4.0, x1 - x0), fm_h))
    return rects


def text_runs_flat(box: Any) -> list[tuple[str, CharStyle]]:
    """Group the whole text (newlines included) into runs of identical style."""
    styles = normalize_styles(box)
    runs: list[tuple[str, CharStyle]] = []
    cur = ""
    cur_style: Optional[CharStyle] = None
    for ch, s in zip(box.text, styles):
        if cur_style is None or s == cur_style:
            cur += ch
            cur_style = s
        else:
            runs.append((cur, cur_style))
            cur, cur_style = ch, s
    if cur_style is not None:
        runs.append((cur, cur_style))
    return runs


def wrap_box_lines(box: Any, max_w: float, cursor: int) -> int:
    """Break over-wide lines at the last space that fits (or mid-word if none); return the adjusted caret index."""
    for _ in range(2000):
        changed = False
        for _li, start, ln in iter_lines(box.text):
            if len(ln) < 2 or line_width(box, start, ln, box.font_size) <= max_w:
                continue
            fit = 0
            for col in range(1, len(ln) + 1):
                if line_width(box, start, ln[:col], box.font_size) <= max_w:
                    fit = col
                else:
                    break
            fit = max(1, fit)
            k = ln.rfind(" ", 1, fit + 1)
            styles = normalize_styles(box)
            if k > 0:
                replace_range(box, start + k, start + k + 1, "\n", styles[start + k])
            else:
                replace_range(box, start + fit, start + fit, "\n", styles[start + fit - 1])
                if cursor >= start + fit:
                    cursor += 1
            changed = True
            break
        if not changed:
            break
    return cursor
