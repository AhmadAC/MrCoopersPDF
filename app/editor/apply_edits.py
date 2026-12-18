# app/editor/apply_edits.py
"""MrCoopersPDF – Two-phase edit-application dispatcher supporting multi-line & multi-color text runs, grouped objects, z-order, opacity, rotation, flip, and batched surgical image/drawing removal."""

from __future__ import annotations

import contextlib
import io
import os
import re
import logging
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.editor.text_reinsert import (
    _build_embed_archive,
    _color_value_to_rgb,
    _reinsert_edited_text,
    _text_edit_redaction_rect,
    _text_edit_size,
)
from app.utils import find_system_font_file

if TYPE_CHECKING:
    import fitz

_log = logging.getLogger(__name__)


@dataclass
class ApplyResult:
    """Outcome of apply_pending_edits."""

    text_fit_warnings: list = field(default_factory=list)
    embedded_font: bool = False


def _draw_highlight_quad(page: fitz.Page, vis_r: fitz.Rect, color: tuple[float, float, float], opacity: float) -> None:
    """Add an exact, sharp-cornered rectangular highlight covering only vis_r (visual coords)."""
    import re as _re
    import fitz as _fitz

    r = (_fitz.Rect(vis_r) * _fitz.Matrix(page.derotation_matrix)).normalize()
    r = r & page.mediabox
    if r.is_empty or r.width <= 0 or r.height <= 0:
        return
    col = tuple(float(x) for x in color[:3])

    annot = page.add_rect_annot(r)
    annot.set_colors(stroke=col, fill=col)
    annot.set_border(width=0)
    annot.set_opacity(float(opacity))
    annot.update()

    # MuPDF may pad the annotation rect/BBox; pin both to exactly r and redraw the fill
    # as a plain rectangle so nothing outside the dragged area is painted.
    try:
        doc = page.parent
        doc.xref_set_key(annot.xref, "RD", "null")
        annot.set_rect(r)
        kind, val = doc.xref_get_key(annot.xref, "AP/N")
        if kind == "xref":
            ap = int(val.split()[0])
            doc.xref_set_key(ap, "Matrix", "[1 0 0 1 0 0]")
            doc.xref_set_key(ap, "BBox", f"[{r.x0:.4f} {r.y0:.4f} {r.x1:.4f} {r.y1:.4f}]")
            old = doc.xref_stream(ap).decode("latin-1", errors="ignore")
            m = _re.match(r"^(.*?\b(?:rg|g|k)\b)", old, _re.DOTALL)
            head = m.group(1) if m else f"{col[0]:.4f} {col[1]:.4f} {col[2]:.4f} rg"
            doc.update_stream(ap, f"{head}\n{r.x0:.4f} {r.y0:.4f} {r.width:.4f} {r.height:.4f} re\nf\n".encode("latin-1"))
    except Exception:
        pass


def _scale_drawing_pt(pt: tuple[float, float], orig_r, new_r) -> tuple[float, float]:
    sx = (new_r.width / orig_r.width) if orig_r.width > 1e-3 else 1.0
    sy = (new_r.height / orig_r.height) if orig_r.height > 1e-3 else 1.0
    return (
        new_r.x0 + (float(pt[0]) - orig_r.x0) * sx,
        new_r.y0 + (float(pt[1]) - orig_r.y0) * sy,
    )


def _build_transform_matrix(fitz, rotation: int = 0, flip_h: bool = False, flip_v: bool = False):
    """Build a 2x2 linear fitz.Matrix for clockwise rotation followed by horizontal/vertical flip."""
    rot = int(rotation) % 360
    if rot == 90:
        a, b, c, d = 0.0, 1.0, -1.0, 0.0
    elif rot == 180:
        a, b, c, d = -1.0, 0.0, 0.0, -1.0
    elif rot == 270:
        a, b, c, d = 0.0, -1.0, 1.0, 0.0
    else:
        a, b, c, d = 1.0, 0.0, 0.0, 1.0

    if flip_h:
        a, c = -a, -c
    if flip_v:
        b, d = -b, -d
    return fitz.Matrix(a, b, c, d, 0.0, 0.0)


def _prepare_image_bytes(
    fitz,
    path: str,
    rotation: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    opacity: float = 1.0,
) -> bytes | None:
    """Return PNG byte stream if SVG or image transforms (rotate/flip/opacity) are needed, else None."""
    rot = int(rotation) % 360
    op = max(0.0, min(1.0, float(opacity)))
    needs_transform = bool(rot != 0 or flip_h or flip_v or op < 0.999)
    is_svg = path.lower().endswith((".svg", ".svgz"))

    raw_bytes: bytes | None = None
    if is_svg:
        try:
            sdoc = fitz.open(path)
            spix = sdoc[0].get_pixmap(dpi=300, alpha=True)
            raw_bytes = spix.tobytes("png")
            sdoc.close()
        except Exception:
            try:
                from PySide6.QtSvg import QSvgRenderer
                from PySide6.QtGui import QImage, QPainter
                from PySide6.QtCore import QByteArray, QBuffer, QIODevice, Qt
                renderer = QSvgRenderer(path)
                if renderer.isValid():
                    ds = renderer.defaultSize()
                    w = 1200
                    h = max(10, int(w * (ds.height() / ds.width()))) if ds.width() > 0 else 400
                    qimg = QImage(w, h, QImage.Format.Format_ARGB32_Premultiplied)
                    qimg.fill(Qt.GlobalColor.transparent)
                    qp = QPainter(qimg)
                    renderer.render(qp)
                    qp.end()
                    ba = QByteArray()
                    buf = QBuffer(ba)
                    buf.open(QIODevice.OpenModeFlag.WriteOnly)
                    qimg.save(buf, b"PNG")
                    raw_bytes = bytes(ba.data())
            except Exception:
                raw_bytes = None

    if not needs_transform:
        return raw_bytes

    try:
        from PIL import Image
        if raw_bytes is not None:
            img = Image.open(io.BytesIO(raw_bytes)).convert("RGBA")
        else:
            img = Image.open(path).convert("RGBA")

        if rot != 0:
            img = img.rotate(-rot, expand=True)
        if flip_h:
            img = img.transpose(Image.Transpose.FLIP_LEFT_RIGHT)
        if flip_v:
            img = img.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
        if op < 0.999:
            r_c, g_c, b_c, a_c = img.split()
            a_c = a_c.point(lambda a: int(round(a * op)))
            img.putalpha(a_c)

        out_buf = io.BytesIO()
        img.save(out_buf, format="PNG")
        return out_buf.getvalue()
    except Exception:
        _log.exception("Failed to transform image %s", path)
        return raw_bytes


def _remove_single_image_do_from_page(doc, pg, xref: int) -> bool:
    """Remove a single /Name Do image invocation directly from page content streams
    so other pages sharing xref and overlapping background images stay intact."""
    try:
        infos = [im for im in pg.get_images(full=True) if im[0] == xref]
        if len(infos) != 1:
            return False
        if len(pg.get_image_rects(xref)) != 1:
            return False
        img_name = infos[0][7]
        ref_xref = infos[0][9] if len(infos[0]) > 9 else 0
        if not img_name or ref_xref != 0:
            return False

        pattern = re.compile(rb"/" + re.escape(img_name.encode("latin-1")) + rb"\s+Do\b")
        contents_xrefs = pg.get_contents() or []
        matches: list[tuple[int, bytes, int]] = []
        total_hits = 0
        for cxref in contents_xrefs:
            stream = doc.xref_stream(cxref)
            if not stream:
                continue
            hits = len(pattern.findall(stream))
            if hits > 0:
                total_hits += hits
                matches.append((cxref, stream, hits))

        if total_hits != 1 or len(matches) != 1:
            return False

        cxref, stream, _ = matches[0]
        new_stream = pattern.sub(b"", stream, count=1)
        doc.update_stream(cxref, new_stream)
        return True
    except Exception:
        return False


def _insert_drawing_overlay(fitz, pg, e: dict) -> None:
    new_r = fitz.Rect(e["rect"])
    orig_raw = e.get("_items_rect") or e.get("_orig_rect")
    orig_r = fitz.Rect(orig_raw) if orig_raw else fitz.Rect(new_r)
    op = max(0.0, min(1.0, float(e.get("opacity", 1.0))))
    overlay_flag = not bool(e.get("_z_back", False))

    shape = pg.new_shape()
    for item in e.get("items", []):
        op_code = item[0]
        if op_code == "l":
            p1 = fitz.Point(*_scale_drawing_pt(item[1], orig_r, new_r))
            p2 = fitz.Point(*_scale_drawing_pt(item[2], orig_r, new_r))
            shape.draw_line(p1, p2)
        elif op_code == "re":
            rx0, ry0, rx1, ry1 = item[1]
            tl = _scale_drawing_pt((rx0, ry0), orig_r, new_r)
            br = _scale_drawing_pt((rx1, ry1), orig_r, new_r)
            shape.draw_rect(fitz.Rect(tl[0], tl[1], br[0], br[1]).normalize())
        elif op_code == "qu":
            pts = [fitz.Point(*_scale_drawing_pt(pt, orig_r, new_r)) for pt in item[1]]
            if len(pts) == 4:
                shape.draw_quad(fitz.Quad(pts[0], pts[1], pts[3], pts[2]))
        elif op_code == "c":
            p1 = fitz.Point(*_scale_drawing_pt(item[1], orig_r, new_r))
            p2 = fitz.Point(*_scale_drawing_pt(item[2], orig_r, new_r))
            p3 = fitz.Point(*_scale_drawing_pt(item[3], orig_r, new_r))
            p4 = fitz.Point(*_scale_drawing_pt(item[4], orig_r, new_r))
            shape.draw_bezier(p1, p2, p3, p4)

    sx = (new_r.width / orig_r.width) if orig_r.width > 1e-3 else 1.0
    sy = (new_r.height / orig_r.height) if orig_r.height > 1e-3 else 1.0
    avg_scale = (sx + sy) * 0.5

    stroke_col = e.get("color")
    fill_col = e.get("fill")
    stroke_rgb = tuple(float(x) for x in stroke_col[:3]) if stroke_col else None
    fill_rgb = tuple(float(x) for x in fill_col[:3]) if fill_col else None

    base_fo = float(e["fill_opacity"]) if e.get("fill_opacity") is not None else 1.0
    base_so = float(e["stroke_opacity"]) if e.get("stroke_opacity") is not None else 1.0

    finish_kw: dict = {
        "color": stroke_rgb,
        "fill": fill_rgb,
        "width": max(0.5, float(e.get("width", 1.0)) * avg_scale),
        "even_odd": bool(e.get("even_odd", False)),
        "closePath": bool(e.get("closePath", False)),
        "fill_opacity": max(0.0, min(1.0, base_fo * op)),
        "stroke_opacity": max(0.0, min(1.0, base_so * op)),
    }

    lc = e.get("lineCap")
    if isinstance(lc, (tuple, list)) and lc:
        finish_kw["lineCap"] = int(max(lc))
    elif isinstance(lc, int):
        finish_kw["lineCap"] = lc

    lj = e.get("lineJoin")
    if isinstance(lj, int):
        finish_kw["lineJoin"] = lj

    dashes = e.get("dashes")
    if isinstance(dashes, str) and dashes.strip() and not dashes.strip().startswith("[]"):
        finish_kw["dashes"] = dashes

    shape.finish(**finish_kw)
    shape.commit(overlay=overlay_flag)


def _delete_existing_annot(fitz, pg, e: dict) -> bool:
    axref = e.get("_existing_annot")
    if axref:
        for annot in list(pg.annots() or []):
            if getattr(annot, "xref", None) == axref:
                pg.delete_annot(annot)
                return True
    target_bbox = e.get("_orig_rect") or e.get("_annot_bbox") or e.get("bbox")
    if target_bbox is not None:
        target_rect = fitz.Rect(target_bbox)
        target_type = e.get("_annot_type", e.get("annot_type"))
        for annot in list(pg.annots() or []):
            atype = annot.type[0] if isinstance(annot.type, (tuple, list)) else annot.type
            if target_type is not None and atype != target_type:
                continue
            if abs(annot.rect.x0 - target_rect.x0) < 1.5 and abs(annot.rect.y0 - target_rect.y0) < 1.5:
                pg.delete_annot(annot)
                return True
    return False


def _flatten_active_edits(
    edits: list[dict],
    *,
    parent_op: float = 1.0,
    parent_deleted: bool = False,
    parent_dirty: bool = False,
    parent_z_back: bool = False,
    parent_visible: bool = True,
    parent_page: int | None = None,
) -> list[dict]:
    """Expand 'group' overlays recursively into flat child edits while propagating group properties."""
    flat: list[dict] = []
    for e in edits:
        if (
            e.get("_existing")
            and not e.get("_dirty")
            and not e.get("_deleted")
            and not parent_dirty
            and not parent_deleted
            and e.get("type") != "delete_annot"
        ):
            continue

        if e.get("type") == "group":
            g_op = max(0.0, min(1.0, float(e.get("opacity", 1.0)) * parent_op))
            g_del = bool(e.get("_deleted") or parent_deleted)
            g_dirty = bool(e.get("_dirty") or parent_dirty)
            g_z_back = bool(e.get("_z_back") or parent_z_back)
            g_vis = bool(e.get("_visible", True) and parent_visible)
            g_page = e.get("page") if e.get("page") is not None else parent_page
            flat.extend(
                _flatten_active_edits(
                    e.get("children", []),
                    parent_op=g_op,
                    parent_deleted=g_del,
                    parent_dirty=g_dirty,
                    parent_z_back=g_z_back,
                    parent_visible=g_vis,
                    parent_page=g_page,
                )
            )
            continue

        c_copy = dict(e)
        if parent_page is not None and c_copy.get("page") is None:
            c_copy["page"] = parent_page
        if parent_deleted:
            c_copy["_deleted"] = True
        if parent_dirty:
            c_copy["_dirty"] = True
        if parent_z_back:
            c_copy["_z_back"] = True
        if not parent_visible:
            c_copy["_visible"] = False
        default_op = 0.45 if c_copy.get("type") == "highlight" else 1.0
        c_copy["opacity"] = max(0.0, min(1.0, float(c_copy.get("opacity", default_op)) * parent_op))
        flat.append(c_copy)
    return flat


def _apply_batched_redactions(pg, rect_bg_pairs: list[tuple], *, images: int, graphics: int, text: int) -> None:
    if not rect_bg_pairs:
        return
    try:
        for rect, _bg in rect_bg_pairs:
            pg.add_redact_annot(rect, fill=False, cross_out=False)
        pg.apply_redactions(images=images, graphics=graphics, text=text)
    except Exception:
        for rect, bg_col in rect_bg_pairs:
            fill_col = tuple(c / 255.0 for c in bg_col) if bg_col else (1.0, 1.0, 1.0)
            pg.add_redact_annot(rect, fill=fill_col)
            pg.apply_redactions()


def _resolve_fitz_font(fitz, font_req: str, is_bold: bool, is_italic: bool, force_base14: bool = False):
    ttf_path = None if force_base14 else find_system_font_file(font_req, bold=is_bold, italic=is_italic)
    _log.debug("[APPLY] _resolve_fitz_font req=%r bold=%s italic=%s force_base14=%s -> ttf=%r",
               font_req, is_bold, is_italic, force_base14, ttf_path)
    if ttf_path and os.path.isfile(ttf_path):
        try:
            return "user_font", ttf_path, fitz.Font(fontfile=ttf_path), True
        except Exception:
            pass

    fname = (font_req or "Helvetica").lower()
    if "times" in fname or "serif" in fname or "roman" in fname:
        fontname = "tiro"
    elif "mono" in fname or "courier" in fname or "consol" in fname:
        fontname = "cour"
    else:
        fontname = "helv"
    if is_bold:
        if fontname == "helv": fontname = "hebo"
        elif fontname == "tiro": fontname = "tibo"
        elif fontname == "cour": fontname = "cobo"
    if is_italic:
        if fontname == "helv": fontname = "heit"
        elif fontname == "hebo": fontname = "hebi"
        elif fontname == "tiro": fontname = "tiit"
        elif fontname == "tibo": fontname = "tibi"
        elif fontname == "cour": fontname = "coit"
        elif fontname == "cobo": fontname = "cobi"
    return fontname, None, fitz.Font(fontname), False


def apply_pending_edits(doc, pending, *, warn_fn=None) -> ApplyResult:
    return _apply_pending_edits_impl(doc, pending, warn_fn=warn_fn)


def _apply_pending_edits_impl(doc, pending, *, warn_fn=None) -> ApplyResult:
    """Apply pending edits to open doc in two phases so moved/deleted elements never collide or duplicate."""
    import fitz

    img_none = getattr(fitz, "PDF_REDACT_IMAGE_NONE", 0)
    img_remove = getattr(fitz, "PDF_REDACT_IMAGE_REMOVE", 1)
    la_none = getattr(fitz, "PDF_REDACT_LINE_ART_NONE", 0)
    la_covered = getattr(fitz, "PDF_REDACT_LINE_ART_REMOVE_IF_COVERED", 1)
    txt_remove = getattr(fitz, "PDF_REDACT_TEXT_REMOVE", 0)
    txt_none = getattr(fitz, "PDF_REDACT_TEXT_NONE", 1)

    result = ApplyResult()

    def _collect_warning(edit):
        result.text_fit_warnings.append(edit)
        if warn_fn is not None:
            warn_fn(edit)

    active_edits = _flatten_active_edits(pending)

    # Pre-extract embedded font archives before Phase 1 redacts text from pages
    prebuilt_archives: dict[int, tuple] = {}
    for e in active_edits:
        if e.get("type") == "text_edit" and not e.get("_deleted") and e.get("_visible", True):
            new_txt = (e.get("new_text") or "").strip()
            if new_txt:
                p_idx = min(len(doc) - 1, max(0, e.get("page", 0)))
                pg = doc[p_idx]
                prebuilt_archives[id(e)] = _build_embed_archive(fitz, doc, pg, e, new_txt)

    # Phase 1: Remove or redact all original existing elements being moved, edited, hidden, or deleted
    img_redactions: dict[int, list[tuple]] = {}
    draw_redactions: dict[int, list[tuple]] = {}
    text_redactions: dict[int, list[tuple]] = {}

    for e in active_edits:
        etype = e.get("type")
        p_idx = min(len(doc) - 1, max(0, e.get("page", 0)))
        pg = doc[p_idx]

        if e.get("_existing"):
            if e.get("_existing_annot") or e.get("_annot_bbox"):
                _delete_existing_annot(fitz, pg, e)
                continue

            if etype in ("image", "signature") and e.get("_orig_rect"):
                xref = e.get("_existing_xref")
                orig_r = fitz.Rect(e["_orig_rect"])

                if not xref or not any(im[0] == xref for im in pg.get_images()):
                    for im in pg.get_images():
                        for ir in pg.get_image_rects(im[0]):
                            if abs(ir.x0 - orig_r.x0) < 2.5 and abs(ir.y0 - orig_r.y0) < 2.5:
                                xref = im[0]
                                break
                        if xref and any(im[0] == xref for im in pg.get_images()):
                            break

                removed_cleanly = False
                if xref:
                    try:
                        used_elsewhere = any(
                            op.number != pg.number and any(im[0] == xref for im in op.get_images())
                            for op in doc
                        )
                        same_pg_rects = pg.get_image_rects(xref)
                        if not used_elsewhere and len(same_pg_rects) <= 1 and hasattr(pg, "delete_image"):
                            pg.delete_image(xref)
                            removed_cleanly = True
                        else:
                            removed_cleanly = _remove_single_image_do_from_page(doc, pg, xref)
                    except Exception:
                        removed_cleanly = False
                if not removed_cleanly:
                    img_redactions.setdefault(p_idx, []).append((orig_r, e.get("_bg_color")))
                continue

            if etype == "drawing" and e.get("_orig_rect"):
                pad = max(1.0, float(e.get("width", 1.0)) * 0.75 + 0.5)
                orig_r = fitz.Rect(e["_orig_rect"]) + fitz.Rect(-pad, -pad, pad, pad)
                draw_redactions.setdefault(p_idx, []).append((orig_r, e.get("_bg_color")))
                continue

        if etype == "text_edit":
            size = _text_edit_size(e)
            redact_r = _text_edit_redaction_rect(fitz, e, size)
            text_redactions.setdefault(p_idx, []).append((redact_r, e.get("_bg_color")))

    for p_idx, pairs in img_redactions.items():
        _apply_batched_redactions(doc[p_idx], pairs, images=img_remove, graphics=la_none, text=txt_none)
    for p_idx, pairs in draw_redactions.items():
        _apply_batched_redactions(doc[p_idx], pairs, images=img_none, graphics=la_covered, text=txt_none)
    for p_idx, pairs in text_redactions.items():
        _apply_batched_redactions(doc[p_idx], pairs, images=img_none, graphics=la_none, text=txt_remove)

    # Phase 2: Insert back-layer items first, then foreground items.
    visible_edits = [e for e in active_edits if not e.get("_deleted") and e.get("_visible", True)]
    back_edits = [e for e in visible_edits if e.get("_z_back") and e.get("type") != "highlight"]
    front_edits = [e for e in visible_edits if not e.get("_z_back") or e.get("type") == "highlight"]
    ordered_phase2 = list(reversed(back_edits)) + front_edits

    embedded_font = False
    for e in ordered_phase2:
        etype = e.get("type")
        p_idx = min(len(doc) - 1, max(0, e.get("page", 0)))
        pg = doc[p_idx]
        default_op = 0.45 if etype == "highlight" else 1.0
        op = max(0.0, min(1.0, float(e.get("opacity", default_op))))
        overlay_flag = not bool(e.get("_z_back", False))
        rot = int(e.get("rotation", 0)) % 360
        flip_h = bool(e.get("flip_h", False))
        flip_v = bool(e.get("flip_v", False))

        if etype == "redact":
            pg.add_redact_annot(e["rect"], fill=e["fill"])
            pg.apply_redactions()

        elif etype == "check":
            r = fitz.Rect(e["rect"])
            w = r.width
            h = r.height
            pts = [
                (r.x0 + 0.16 * w, r.y0 + 0.52 * h),
                (r.x0 + 0.40 * w, r.y0 + 0.82 * h),
                (r.x0 + 0.86 * w, r.y0 + 0.18 * h),
            ]
            if rot or flip_h or flip_v:
                cx, cy = (r.x0 + r.x1) / 2.0, (r.y0 + r.y1) / 2.0
                mat = _build_transform_matrix(fitz, rot, flip_h, flip_v)
                fpts = []
                for px, py in pts:
                    v = fitz.Point(px - cx, py - cy) * mat
                    fpts.append(fitz.Point(cx + v.x, cy + v.y))
            else:
                fpts = [fitz.Point(px, py) for px, py in pts]
            stroke_w = max(1.5, float(e.get("width", min(w, h) * 0.12)))
            color = e.get("color", (0, 0, 0))
            col = tuple(float(x) for x in color[:3]) if isinstance(color, (list, tuple)) and len(color) >= 3 else (0.0, 0.0, 0.0)
            shape = pg.new_shape()
            shape.draw_polyline(fpts)
            shape.finish(color=col, width=stroke_w, stroke_opacity=op, lineCap=1, lineJoin=1)
            shape.commit(overlay=overlay_flag)

        elif etype == "cross":
            r = fitz.Rect(e["rect"])
            w = r.width
            h = r.height
            p1 = fitz.Point(r.x0 + 0.20 * w, r.y0 + 0.20 * h)
            p2 = fitz.Point(r.x0 + 0.80 * w, r.y0 + 0.80 * h)
            p3 = fitz.Point(r.x0 + 0.80 * w, r.y0 + 0.20 * h)
            p4 = fitz.Point(r.x0 + 0.20 * w, r.y0 + 0.80 * h)
            stroke_w = max(1.5, float(e.get("width", min(w, h) * 0.12)))
            color = e.get("color", (0, 0, 0))
            col = tuple(float(x) for x in color[:3]) if isinstance(color, (list, tuple)) and len(color) >= 3 else (0.0, 0.0, 0.0)
            shape = pg.new_shape()
            shape.draw_line(p1, p2)
            shape.draw_line(p3, p4)
            shape.finish(color=col, width=stroke_w, stroke_opacity=op, lineCap=1, lineJoin=1)
            shape.commit(overlay=overlay_flag)

        elif etype == "drawing":
            _insert_drawing_overlay(fitz, pg, e)

        elif etype == "text":
            font_req = str(e.get("font", "Helvetica") or "Helvetica")
            flags = int(e.get("flags", 0) or 0)
            is_bold = bool((flags & 16) or "bold" in font_req.lower())
            is_italic = bool((flags & 2) or "italic" in font_req.lower() or "oblique" in font_req.lower())
            sz = float(e.get("size", 12))
            raw_ls = e.get("line_step")
            line_step = float(raw_ls) if (raw_ls and float(raw_ls) > 0) else (sz * 1.2)
            base_x = float(e["point"].x)
            base_y = float(e["point"].y)
            _force14 = bool(e.get("_force_base14"))
            _log.info(
                "[APPLY] text insert: page=%d idx_rect=%s page.rect=%s mediabox=%s cropbox=%s page.rotation=%s "
                "point=(%.2f,%.2f) size=%.2f font_req=%r flags=%d bold=%s italic=%s color_raw=%r opacity=%.3f "
                "overlay=%s rot=%s flip=(%s,%s) has_runs=%s force_base14=%s text=%r",
                p_idx, e.get("rect"), pg.rect, pg.mediabox, pg.cropbox, pg.rotation, base_x, base_y, sz,
                font_req, flags, is_bold, is_italic, e.get("color"), op, overlay_flag, rot, flip_h, flip_v,
                bool(e.get("runs")), _force14, str(e.get("text", ""))[:60])

            morph_arg = None
            if rot or flip_h or flip_v:
                rr = fitz.Rect(e["rect"]) if e.get("rect") else None
                if rr:
                    cx, cy = (rr.x0 + rr.x1) / 2.0, (rr.y0 + rr.y1) / 2.0
                else:
                    cx, cy = base_x, base_y
                morph_arg = (fitz.Point(cx, cy), _build_transform_matrix(fitz, rot, flip_h, flip_v))

            # Burn Cloud panel matching presentation mode: 40% white, no harsh border
            if (e.get("has_cloud") or e.get("cloud_enabled")) and e.get("rect"):
                r_cloud = fitz.Rect(e["rect"])
                shape_cloud = pg.new_shape()
                shape_cloud.draw_rect(r_cloud)
                shape_cloud.finish(
                    color=None,
                    fill=(1.0, 1.0, 1.0),
                    fill_opacity=0.4 * op,
                    stroke_opacity=0.0,
                )
                shape_cloud.commit(overlay=overlay_flag)

            has_stroke = bool(e.get("has_stroke") or e.get("outline_enabled"))
            out_col = _color_value_to_rgb(e.get("outline_color", (0, 0, 0)))
            stroke_r = max(0.65, min(1.2, sz * 0.035))
            stroke_offsets = [
                (-stroke_r, 0.0), (stroke_r, 0.0), (0.0, -stroke_r), (0.0, stroke_r),
                (-stroke_r * 0.707, -stroke_r * 0.707), (stroke_r * 0.707, stroke_r * 0.707),
                (-stroke_r * 0.707, stroke_r * 0.707), (stroke_r * 0.707, -stroke_r * 0.707),
            ] if has_stroke else []

            runs = e.get("runs")
            if runs and len(runs) > 0:
                line_runs_list: list[list[dict]] = [[]]
                for run in runs:
                    parts = run.get("text", "").split("\n")
                    for idx, part in enumerate(parts):
                        if idx > 0:
                            line_runs_list.append([])
                        if part:
                            line_runs_list[-1].append(dict(run, text=part))

                for li, line_runs in enumerate(line_runs_list):
                    cur_x = base_x
                    cur_y = base_y + li * line_step
                    for run in line_runs:
                        rt = run.get("text", "")
                        if not rt:
                            continue
                        r_bold = bool(run.get("bold", is_bold))
                        r_italic = bool(run.get("italic", is_italic))
                        r_fontname, r_fontfile, r_probe, r_emb = _resolve_fitz_font(fitz, font_req, r_bold, r_italic, _force14)
                        if r_emb:
                            embedded_font = True
                        r_sz = float(run.get("size") or sz)
                        if r_sz < 1.0:  # a bogus tiny per-run size would make the text invisible
                            r_sz = sz
                        r_kw: dict = {
                            "fontsize": r_sz,
                            "color": _color_value_to_rgb(run.get("color", e.get("color", (0, 0, 0)))),
                            "fontname": r_fontname,
                            "fill_opacity": op,
                            "overlay": overlay_flag,
                        }
                        if r_fontfile:
                            r_kw["fontfile"] = r_fontfile
                        if morph_arg is not None:
                            r_kw["morph"] = morph_arg

                        if stroke_offsets:
                            s_kw = dict(r_kw, color=out_col)
                            for dx, dy in stroke_offsets:
                                pg.insert_text(fitz.Point(cur_x + dx, cur_y + dy), rt, **s_kw)

                        pg.insert_text(fitz.Point(cur_x, cur_y), rt, **r_kw)
                        r_adv = r_probe.text_length(rt, fontsize=r_sz)
                        if run.get("underline"):
                            ul_y = cur_y + float(e.get("underline_gap", 3.0) or 3.0)
                            ul_shape = pg.new_shape()
                            ul_shape.draw_line(fitz.Point(cur_x, ul_y), fitz.Point(cur_x + r_adv, ul_y))
                            ul_kw: dict = {
                                "color": r_kw["color"],
                                "width": max(0.6, r_sz * 0.05),
                                "stroke_opacity": op,
                            }
                            if morph_arg is not None:
                                ul_kw["morph"] = morph_arg
                            ul_shape.finish(**ul_kw)
                            ul_shape.commit(overlay=overlay_flag)
                        cur_x += r_adv
            else:
                fontname, fontfile_arg, _f_probe, is_emb = _resolve_fitz_font(fitz, font_req, is_bold, is_italic, _force14)
                _log.info("[APPLY] text font resolved: fontname=%r fontfile=%r embedded=%s", fontname, fontfile_arg, is_emb)
                if is_emb:
                    embedded_font = True
                color = _color_value_to_rgb(e.get("color", (0, 0, 0)))
                for li, line_txt in enumerate(str(e.get("text", "")).split("\n")):
                    if not line_txt:
                        continue
                    kw: dict = {
                        "fontsize": sz,
                        "color": color,
                        "fontname": fontname,
                        "fill_opacity": op,
                        "overlay": overlay_flag,
                    }
                    if fontfile_arg:
                        kw["fontfile"] = fontfile_arg
                    if morph_arg is not None:
                        kw["morph"] = morph_arg

                    target_pt = fitz.Point(base_x, base_y + li * line_step)
                    if stroke_offsets:
                        s_kw = dict(kw, color=out_col)
                        for dx, dy in stroke_offsets:
                            pg.insert_text(fitz.Point(target_pt.x + dx, target_pt.y + dy), line_txt, **s_kw)

                    _rc = pg.insert_text(target_pt, line_txt, **kw)
                    _log.info("[APPLY] insert_text line=%d at=%s -> returned %r (negative = text did not fit/was rejected)",
                              li, target_pt, _rc)

        elif etype in ("image", "signature"):
            path = e.get("path", "")
            if not path or not os.path.isfile(path):
                continue
            stream_bytes = _prepare_image_bytes(
                fitz, path, rotation=rot, flip_h=flip_h, flip_v=flip_v, opacity=op
            )
            if stream_bytes is not None:
                pg.insert_image(e["rect"], stream=stream_bytes, overlay=overlay_flag, keep_proportion=False)
            else:
                pg.insert_image(e["rect"], filename=path, overlay=overlay_flag, keep_proportion=False)

        elif etype == "highlight":
            stroke_color = e.get("color", (1, 1, 0))
            col = tuple(float(x) for x in stroke_color[:3]) if isinstance(stroke_color, (list, tuple)) and len(stroke_color) >= 3 else (1.0, 1.0, 0.0)
            rects = e.get("rects")
            target_rects = [fitz.Rect(r) for r in rects] if rects else ([fitz.Rect(e["rect"])] if "rect" in e else [])
            fill_alpha = max(0.02, min(1.0, op))
            for r_item in target_rects:
                _draw_highlight_quad(pg, fitz.Rect(r_item), col, fill_alpha)

        elif etype == "note":
            pg.add_text_annot(e["point"], e["text"])

        elif etype == "draw":
            stroke = [(float(x), float(y)) for x, y in e.get("points", [])]
            col = e.get("color", (1, 0, 0))
            col_rgb = tuple(float(x) for x in col[:3]) if isinstance(col, (list, tuple)) and len(col) >= 3 else (1.0, 0.0, 0.0)
            w = max(1.0, float(e.get("width", 2)))
            is_dot = len(stroke) == 1 or (
                len(stroke) == 2
                and abs(stroke[0][0] - stroke[1][0]) < 1e-3
                and abs(stroke[0][1] - stroke[1][1]) < 1e-3
            )
            if is_dot and stroke:
                pt = fitz.Point(stroke[0][0], stroke[0][1])
                shape = pg.new_shape()
                shape.draw_circle(pt, max(0.5, w / 2.0))
                shape.finish(color=None, fill=col_rgb, fill_opacity=op)
                shape.commit(overlay=overlay_flag)
            elif len(stroke) >= 2:
                annot = pg.add_ink_annot([stroke])
                annot.set_colors(stroke=col_rgb)
                annot.set_border(width=max(1, int(round(w))))
                if op < 0.999:
                    annot.update(opacity=op)
                else:
                    annot.update()

        elif etype == "delete_annot":
            target_type = e.get("annot_type")
            target_bbox = e.get("bbox")
            if target_bbox is not None:
                target_rect = fitz.Rect(target_bbox)
                for annot in list(pg.annots() or []):
                    if (annot.type[0] == target_type
                            and abs(annot.rect.x0 - target_rect.x0) < 1
                            and abs(annot.rect.y0 - target_rect.y0) < 1):
                        pg.delete_annot(annot)
                        break

        elif etype == "text_edit":
            if _reinsert_edited_text(
                fitz, doc, pg, e,
                warn_fn=_collect_warning,
                redact=False,
                prebuilt_archive=prebuilt_archives.get(id(e)),
            ):
                embedded_font = True

    result.embedded_font = embedded_font
    _skip_subset = any(e.get("_skip_subset") for e in ordered_phase2)
    _log.info("[APPLY] done: edits=%d embedded_font=%s skip_subset=%s", len(ordered_phase2), embedded_font, _skip_subset)
    if embedded_font and not _skip_subset:
        try:
            doc.subset_fonts()
        except Exception:
            _log.exception("subset_fonts after text edit failed")
    return result