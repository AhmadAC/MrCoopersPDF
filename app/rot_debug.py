"""Verbose rotation debugging. Every line starts with [ROTDBG].

Disable with the environment variable ROTDBG=0.  Set ROTDBG_STACK=0 to hide call stacks.
The most useful line is "set_rotation CHANGED": its stack shows exactly which code rotated a page.
"""
from __future__ import annotations

import os
import time
import traceback

ENABLED = os.environ.get("ROTDBG", "1") != "0"
SHOW_STACK = os.environ.get("ROTDBG_STACK", "1") != "0"
_installed = False


def _ts() -> str:
    t = time.time()
    return time.strftime("%H:%M:%S", time.localtime(t)) + f".{int((t % 1) * 1000):03d}"


def short_stack(limit: int = 10) -> str:
    """Last `limit` frames that belong to this project (not Qt/fitz internals)."""
    frames = [f for f in traceback.extract_stack()[:-2] if "rot_debug" not in f.filename]
    keep = [f for f in frames if os.sep + "app" + os.sep in f.filename or f.filename.endswith("MrCoopersPDF.py")]
    keep = keep[-limit:] or frames[-limit:]
    return " <- ".join(f"{os.path.basename(f.filename)}:{f.lineno}:{f.name}" for f in reversed(keep))


def rdbg(tag: str, msg: str = "", stack: bool = False) -> None:
    if not ENABLED:
        return
    line = f"[ROTDBG {_ts()}] {tag}: {msg}"
    if stack and SHOW_STACK:
        line += f"\n    stack: {short_stack()}"
    print(line, flush=True)


def doc_rotations(doc, limit: int = 12) -> str:
    """e.g. 'p0=90 p1=0 (rect 656x480)' for the first pages of a fitz document."""
    try:
        if doc is None or getattr(doc, "is_closed", False):
            return "<no doc>"
        parts = []
        for i in range(min(doc.page_count, limit)):
            pg = doc[i]
            parts.append(f"p{i}=rot{pg.rotation}({pg.rect.width:.0f}x{pg.rect.height:.0f})")
        more = f" +{doc.page_count - limit} more" if doc.page_count > limit else ""
        return " ".join(parts) + more
    except Exception as exc:  # never let debugging break the app
        return f"<err {exc}>"


def describe_editor_canvas(c) -> str:
    try:
        flags = [n for n in ("_draw_mode", "_text_mode", "_highlight_mode", "_select_mode", "_redact_mode",
                             "_note_mode", "_placing_signature", "_placing_stamp") if getattr(c, n, False)]
        return (f"zoom={getattr(c, '_zoom', None)} modes={flags or 'none'} "
                f"sel_overlay={getattr(c, '_selected_overlay_idx', None)} overlays={len(getattr(c, '_overlays', []))} "
                f"offsets={list(getattr(c, '_page_offsets', []))[:3]} "
                f"doc[{os.path.basename(getattr(c, '_path', '') or '')}] {doc_rotations(getattr(c, '_doc', None))}")
    except Exception as exc:
        return f"<err {exc}>"


def install_rotation_tracer() -> None:
    """Wrap fitz.Page.set_rotation so ANY page rotation anywhere is logged with its caller."""
    global _installed
    if _installed or not ENABLED:
        return
    try:
        import fitz
    except Exception:
        return
    orig = fitz.Page.set_rotation

    def traced(self, rotation):
        try:
            old = self.rotation
        except Exception:
            old = "?"
        result = orig(self, rotation)
        try:
            new = self.rotation
            name = os.path.basename(getattr(self.parent, "name", "") or "<mem>")
            changed = "CHANGED" if old != new else "same"
            rdbg(f"set_rotation {changed}", f"doc={name} page={self.number} {old} -> {new} (requested {rotation})",
                 stack=True)
        except Exception:
            pass
        return result

    fitz.Page.set_rotation = traced
    _installed = True
    rdbg("tracer", "installed: fitz.Page.set_rotation is now logged")
