# app/editor/font_fit.py
"""MrCoopersPDF – keep edited PDF text at its original visual size.

When the PDF's own font is not installed, a substitute draws the replacement. Substitutes are often
wider than the original at the same point size, so the text looks bigger. The scale here compares the
original text in the substitute with the width it had on the page, and shrinks to match (never grows).
"""

from __future__ import annotations

FIT_KEYS = ("fit_text", "fit_width", "fit_size", "fit_font")
_MIN_SCALE = 0.8


def make_fit(text: str, bbox, size: float, font: str) -> dict:
    """Reference measurements of one original line of PDF text ({} when they cannot be trusted)."""
    width = float(bbox[2]) - float(bbox[0])
    height = float(bbox[3]) - float(bbox[1])
    # A multi-line union box says nothing about the width of its text.
    if not (text or "").strip() or size <= 0 or width <= 0 or height > size * 1.8 or "\n" in text:
        return {}
    return {"fit_text": text, "fit_width": width, "fit_size": float(size), "fit_font": font}


def fit_fields(source: dict | None) -> dict:
    return {k: source[k] for k in FIT_KEYS if source and k in source}


def fit_scale(source: dict | None, font: str, measure) -> float:
    """*measure(text, size)* returns the advance width, in PDF points, of the font that will draw."""
    ref = fit_fields(source)
    # No reference, or the user picked another font: use the requested size as it is.
    if len(ref) != len(FIT_KEYS) or ref["fit_font"] != font:
        return 1.0
    try:
        drawn = float(measure(ref["fit_text"], ref["fit_size"]))
    except Exception:
        return 1.0
    if drawn <= 0:
        return 1.0
    scale = max(_MIN_SCALE, min(1.0, ref["fit_width"] / drawn))
    return 1.0 if scale > 0.985 else scale
