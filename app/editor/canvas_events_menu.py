# app/editor/canvas_events_menu.py
"""Right-click context menu handler for PdfEditCanvas."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from PySide6.QtCore import QPoint, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QApplication, QColorDialog, QMenu

from app.constants import ACCENT
from app.editor.canvas_events_helpers import (
    _OpacityAdjustDialog,
    _find_tab_editar,
)
from app.editor.canvas_overlay1 import CanvasOverlayManager, snapshot_overlay
from app.i18n import t
from app.utils import (
    SVG_ARROW_DOWN,
    SVG_ARROW_UP,
    SVG_CHECK,
    SVG_CLONE,
    SVG_CLOSE,
    SVG_COPY,
    SVG_EDIT,
    SVG_ERASER,
    SVG_EYE,
    SVG_FONT,
    SVG_HIGHLIGHTER,
    SVG_MOVE,
    SVG_PASTE,
    SVG_PEN,
    SVG_PLUS_CIRCLE,
    SVG_ROTATE_LEFT,
    SVG_ROTATE_RIGHT,
    SVG_SIGNATURE,
    SVG_SWAP,
    SVG_SYNC,
    SVG_TRASH,
    SVG_VECTOR_SQUARE,
    SVG_ZOOM_IN,
    SVG_ZOOM_OUT,
    svg_icon,
)
from app.viewer.canvas_action_menus import (
    PRESET_COLORS,
    _ScrollableMenuStyle,
    make_circular_color_icon,
    make_rainbow_wheel_icon,
)


# False = right-click never auto-selects highlights or objects already in the PDF (menu stays the same).
RIGHT_CLICK_SELECTS_PAGE_OBJECTS = False


class CanvasContextMenuMixin:
    """Mixin building and executing the right-click context menu for overlays and tools."""

    if TYPE_CHECKING:
        canvas: Any
        _menu_style: _ScrollableMenuStyle | None

        def _begin_inline_edit_for_overlay(self, ov: dict) -> None: ...
        def _is_pos_inside_active_sel(self, pos: QPoint) -> bool: ...

    def _open_opacity_dialog(self, idx: int) -> None:
        c = self.canvas
        if not (0 <= idx < len(c._overlays)):
            return
        ov = c._overlays[idx]
        default_op = 0.45 if ov.get("type") == "highlight" else 1.0
        cur_op = float(ov.get("opacity", default_op))
        dlg = _OpacityAdjustDialog(c, idx, int(round(cur_op * 100)), parent=c)
        dlg.exec()

    def handle_context_menu(self, e) -> None:
        c = self.canvas
        pos = e.pos()
        tab = _find_tab_editar(c)

        if getattr(c, "_suppress_next_context_menu", False):
            c._suppress_next_context_menu = False
            e.accept()
            return

        if c._placing_signature:
            c.cancel_signature_placement()
            return
        if getattr(c, "_placing_stamp", False):
            c.cancel_stamp_placement()
            return

        if getattr(c, "_highlight_mode", False) and not getattr(c, "_highlight_text_mode", False):
            c._drag_start = None
            c._drag_end = None
            c._drag_rect = None
            c._hi_sel_rects = {}
            if tab is not None:
                tab._set_mode_by_idx(9)
            else:
                c.set_highlight_mode(False)
                c.mode_change_requested.emit(9)
            return

        # Right-click always shows the same standard menu. The object section (Arrange / Rotate /
        # Opacity / Delete / Duplicate ...) only appears for items the user added themselves (text,
        # images, signatures, stamps, pen strokes). Highlights and page content that was already in
        # the PDF are NOT selected by a right-click, so the menu never changes after highlighting.
        # Set RIGHT_CLICK_SELECTS_PAGE_OBJECTS = True at the top of this file to restore the old behaviour.
        def _menu_overlay_ok(ov: dict) -> bool:
            if RIGHT_CLICK_SELECTS_PAGE_OBJECTS:
                return True
            return ov.get("type") != "highlight" and not ov.get("_existing")

        sel_idx = c._selected_overlay_idx
        if 0 <= sel_idx < len(c._overlays) and not _menu_overlay_ok(c._overlays[sel_idx]):
            c._selected_overlay_idx = -1
            c.update()

        if not (0 <= c._selected_overlay_idx < len(c._overlays) and c._overlay_mgr.is_pos_inside_overlay(c._selected_overlay_idx, pos)):
            hit_idx = -1
            for idx in reversed(range(len(c._overlays))):
                if _menu_overlay_ok(c._overlays[idx]) and c._overlay_mgr.is_pos_inside_overlay(idx, pos):
                    hit_idx = idx
                    break
            if hit_idx >= 0:
                c._selected_overlay_idx = hit_idx
                c.update()
            elif RIGHT_CLICK_SELECTS_PAGE_OBJECTS:
                c._overlay_mgr.discard_untouched_existing()
                page_idx, lx, ly = c._page_and_local(pos.x(), pos.y())
                pdf_pt = c._to_pdf(page_idx, lx, ly)
                el = (
                    c._overlay_mgr.detect_existing_media_at(page_idx, pdf_pt)
                    or c._overlay_mgr.detect_existing_drawing_at(page_idx, pdf_pt)
                    or c._overlay_mgr.detect_existing_text_at(page_idx, pdf_pt)
                )
                if el and el in c._overlays:
                    c._selected_overlay_idx = c._overlays.index(el)
                    c.update()
            else:
                c._selected_overlay_idx = -1

        menu = QMenu(c)
        self._menu_style = _ScrollableMenuStyle(menu.style())
        menu.setStyle(self._menu_style)
        menu.setStyleSheet("QMenu { menu-scrollable: 1; }")

        has_overlay = (
            0 <= c._selected_overlay_idx < len(c._overlays)
            and _menu_overlay_ok(c._overlays[c._selected_overlay_idx])
            and c._overlay_mgr.is_pos_inside_overlay(c._selected_overlay_idx, pos)
        )

        # ── 1. Target Overlay Actions (Edit, Arrange, Rotate/Flip, Opacity, Duplicate, Delete) ──
        if has_overlay:
            ov_idx = c._selected_overlay_idx
            ov = c._overlays[ov_idx]

            if ov.get("type") in ("text", "text_edit"):
                act_edit_ov = menu.addAction(svg_icon(SVG_EDIT, color=ACCENT, size=15), "Edit Text")
                act_edit_ov.triggered.connect(lambda _=False, o=ov: self._begin_inline_edit_for_overlay(o))

            if ov.get("type") != "note":
                arrange_menu = menu.addMenu(svg_icon(SVG_MOVE, color=ACCENT, size=15), "Arrange (Order)")
                act_front = arrange_menu.addAction(svg_icon(SVG_ARROW_UP, color=ACCENT, size=15), "Bring to Front")
                act_front.triggered.connect(lambda _=False, i=ov_idx: c.arrange_selected_overlay("front", i))
                act_fwd = arrange_menu.addAction(svg_icon(SVG_ARROW_UP, color="#9CA3AF", size=15), "Bring Forward")
                act_fwd.triggered.connect(lambda _=False, i=ov_idx: c.arrange_selected_overlay("forward", i))
                act_bwd = arrange_menu.addAction(svg_icon(SVG_ARROW_DOWN, color="#9CA3AF", size=15), "Send Backward")
                act_bwd.triggered.connect(lambda _=False, i=ov_idx: c.arrange_selected_overlay("backward", i))
                act_back = arrange_menu.addAction(svg_icon(SVG_ARROW_DOWN, color=ACCENT, size=15), "Send to Back")
                act_back.triggered.connect(lambda _=False, i=ov_idx: c.arrange_selected_overlay("back", i))

                rot_menu = menu.addMenu(svg_icon(SVG_SYNC, color=ACCENT, size=15), "Rotate / Flip")
                act_r90 = rot_menu.addAction(svg_icon(SVG_ROTATE_RIGHT, color=ACCENT, size=15), "Rotate Right 90°")
                act_r90.triggered.connect(lambda _=False, i=ov_idx: c.rotate_selected_overlay(90, i))
                act_l90 = rot_menu.addAction(svg_icon(SVG_ROTATE_LEFT, color=ACCENT, size=15), "Rotate Left 90°")
                act_l90.triggered.connect(lambda _=False, i=ov_idx: c.rotate_selected_overlay(270, i))
                act_r180 = rot_menu.addAction(svg_icon(SVG_SYNC, color=ACCENT, size=15), "Rotate 180°")
                act_r180.triggered.connect(lambda _=False, i=ov_idx: c.rotate_selected_overlay(180, i))
                rot_menu.addSeparator()
                act_fh = rot_menu.addAction(svg_icon(SVG_SWAP, color=ACCENT, size=15), "Flip Horizontal")
                act_fh.triggered.connect(lambda _=False, i=ov_idx: c.flip_selected_overlay(True, i))
                act_fv = rot_menu.addAction(svg_icon(SVG_SWAP, color=ACCENT, size=15), "Flip Vertical")
                act_fv.triggered.connect(lambda _=False, i=ov_idx: c.flip_selected_overlay(False, i))

                default_op = 0.45 if ov.get("type") == "highlight" else 1.0
                cur_op_pct = int(round(float(ov.get("opacity", default_op)) * 100))
                op_menu = menu.addMenu(svg_icon(SVG_EYE, color=ACCENT, size=15), f"Opacity ({cur_op_pct}%)")
                presets = (100, 80, 60, 45, 30, 15) if ov.get("type") == "highlight" else (100, 80, 60, 40, 20)
                for pct in presets:
                    is_cur = abs(cur_op_pct - pct) <= 1
                    label = f"{pct}%  (Current)" if is_cur else f"{pct}%"
                    act_op = op_menu.addAction(svg_icon(SVG_CHECK if is_cur else SVG_EYE, color=ACCENT, size=14), label)
                    act_op.triggered.connect(lambda _=False, i=ov_idx, val=pct / 100.0: c.set_selected_overlay_opacity(val, i))
                op_menu.addSeparator()
                act_op_custom = op_menu.addAction(svg_icon(SVG_EDIT, color=ACCENT, size=15), "Custom Opacity...")
                act_op_custom.triggered.connect(lambda _=False, i=ov_idx: self._open_opacity_dialog(i))

            if ov.get("type") in CanvasOverlayManager._RESIZABLE_TYPES:
                act_inc = menu.addAction(svg_icon(SVG_ZOOM_IN, color=ACCENT, size=15), "Increase Size (Ctrl+)")
                act_inc.triggered.connect(lambda _=False: c.scale_selected_overlay(1.10))
                act_dec = menu.addAction(svg_icon(SVG_ZOOM_OUT, color=ACCENT, size=15), "Decrease Size (Ctrl-)")
                act_dec.triggered.connect(lambda _=False: c.scale_selected_overlay(0.90))

            act_del = menu.addAction(svg_icon(SVG_TRASH, color="#EF4444", size=15), "Delete (Del)")
            act_del.triggered.connect(lambda _=False: c.delete_selected_overlay())

            if ov.get("type") != "note":
                act_dup = menu.addAction(svg_icon(SVG_CLONE, color=ACCENT, size=15), "Duplicate")
                act_dup.triggered.connect(lambda _=False: c.duplicate_selected_overlay())

            menu.addSeparator()

        # ── 2. Select Mode Marquee Selection Actions ───────────────────────
        if getattr(c, "_select_mode", False) and (getattr(c, "_active_sel_rect", None) or self._is_pos_inside_active_sel(pos)):
            act_edit = menu.addAction(svg_icon(SVG_EDIT, color=ACCENT, size=15), "Edit Text")
            act_edit.triggered.connect(lambda _=False: c.edit_selection_requested.emit())
            act_del = menu.addAction(svg_icon(SVG_TRASH, color="#EF4444", size=15), "Delete (Del)")
            act_del.triggered.connect(lambda _=False: c.delete_active_selection())
            menu.addSeparator()

            act_copy = menu.addAction(svg_icon(SVG_COPY, color=ACCENT, size=15), t("btn.copy"))
            act_copy.triggered.connect(lambda _=False: QApplication.clipboard().setText(c._sel_text if hasattr(c, "_sel_text") else ""))

            act_hi = menu.addAction(svg_icon(SVG_HIGHLIGHTER, color=ACCENT, size=15), "Highlight Selection")
            act_hi.triggered.connect(lambda _=False: c.highlight_selection_requested.emit())

            act_redact = menu.addAction(svg_icon(SVG_ERASER, color="#EF4444", size=15), "Redact Selection")
            act_redact.triggered.connect(lambda _=False: c.redact_selection_requested.emit())
            menu.addSeparator()

        # ── 3. General Annotation and Document Tools (Always Accessible) ──
        page_idx, lx, ly = c._page_and_local(pos.x(), pos.y())
        pdf_pt = c._to_pdf(page_idx, lx, ly)
        span = c.get_span_at(page_idx, pdf_pt, max_dist=8.0)

        def _activate_mode(m_idx: int, submode: str | None = None):
            if tab is not None:
                tab._set_mode_by_idx(m_idx)
                if submode and hasattr(tab, "_set_text_submode"):
                    tab._set_text_submode(submode)
            else:
                c.mode_change_requested.emit(m_idx)

        def _trigger_add_text():
            _activate_mode(1, "add")
            if hasattr(c, "set_text_submode"):
                c.set_text_submode("add")
            sz = float(tab._text_size.value()) if tab and hasattr(tab, "_text_size") else 12.0
            col = tab._text_color.color_tuple() if tab and hasattr(tab, "_text_color") else (0.0, 0.0, 0.0)
            f_name = tab._text_font.currentText() if tab and hasattr(tab, "_text_font") else "Helvetica"
            is_b = bool(tab._btn_bold.isChecked()) if tab and hasattr(tab, "_btn_bold") else False
            is_i = bool(tab._btn_italic.isChecked()) if tab and hasattr(tab, "_btn_italic") else False
            fx = tab._current_text_effects() if tab and hasattr(tab, "_current_text_effects") else None
            c.begin_inline_text_insert(page_idx, pdf_pt, sz, col, font=f_name, bold=is_b, italic=is_i, effects=fx)

        act_add_text = menu.addAction(svg_icon(SVG_FONT, color=ACCENT, size=15), "Add Text\tAlt+T")
        act_add_text.triggered.connect(lambda _=False: _trigger_add_text())

        edit_text_on = (
            tab is not None
            and getattr(tab, "_mode_idx", None) == 1
            and not c.is_add_text_mode()
        )
        edit_text_label = "Turn Off Edit Text" if edit_text_on else "Edit Text"
        act_edit_text = menu.addAction(svg_icon(SVG_EDIT, color=ACCENT, size=15), edit_text_label + "\tAlt+E")
        if edit_text_on:
            from app.mode_shortcuts import toggle_edit_text
            act_edit_text.triggered.connect(lambda _=False, w=c.window(): toggle_edit_text(w))
        elif span:
            act_edit_text.triggered.connect(
                lambda _=False, s=span, p=page_idx: (
                    _activate_mode(1, "edit"),
                    c.set_text_submode("edit") if hasattr(c, "set_text_submode") else None,
                    c.begin_inline_text_edit(s, p),
                )
            )
        else:
            act_edit_text.triggered.connect(
                lambda _=False: (
                    _activate_mode(1, "edit"),
                    c.set_text_submode("edit") if hasattr(c, "set_text_submode") else None,
                )
            )

        def _edit_object_here():
            """Explicitly pick the image / picture / drawing under the right-click and select it."""
            pg_obj = c._doc[page_idx] if (c._doc and 0 <= page_idx < c._doc.page_count) else None
            if pg_obj is not None and pg_obj.rotation % 360 != 0:
                msg = ("Edit Object is not available on rotated pages yet "
                       f"(page is rotated {pg_obj.rotation}\u00b0); it would move or duplicate the page.")
                if tab is not None and hasattr(tab, "_status"):
                    tab._status(msg)
                return
            _activate_mode(9)
            c._overlay_mgr.discard_untouched_existing()
            el_obj = (
                c._overlay_mgr.detect_existing_media_at(page_idx, pdf_pt)
                or c._overlay_mgr.detect_existing_drawing_at(page_idx, pdf_pt)
            )
            if el_obj and el_obj in c._overlays:
                c._selected_overlay_idx = c._overlays.index(el_obj)
                c._active_sel_rect = None
                c.update()
            elif tab is not None and hasattr(tab, "_status"):
                tab._status("No image or drawing found at that spot")

        act_edit_obj = menu.addAction(svg_icon(SVG_MOVE, color=ACCENT, size=15), "Edit Object")
        act_edit_obj.setToolTip("Select the picture / drawing under the cursor so it can be moved, resized or deleted")
        act_edit_obj.triggered.connect(lambda _=False: _edit_object_here())

        from app.editor.clipboard_image import clipboard_has_image
        act_paste_img = menu.addAction(svg_icon(SVG_PASTE, color=ACCENT, size=15), t("btn.paste", default="Paste") + "\tCtrl+V")
        act_paste_img.setEnabled(tab is not None and tab.can_paste_from_clipboard())
        if tab is not None:
            act_paste_img.triggered.connect(lambda _=False, p=QPoint(pos): tab.paste_from_clipboard(p))
            pane = getattr(tab, "_ctrl_scroll", None)
            if pane is not None:
                show = not pane.isVisible()
                act_pane = menu.addAction(t("edit.panel.show", default="Show Edit Panel") if show else t("edit.panel.hide", default="Hide Edit Panel"))
                act_pane.triggered.connect(lambda _=False, s=show: tab.set_options_pane_visible(s))

        menu.addSeparator()

        act_draw_hi_rect = menu.addAction(svg_icon(SVG_VECTOR_SQUARE, color=ACCENT, size=15), "Draw Highlight (Rectangle)\tAlt+H")
        act_draw_hi_rect.triggered.connect(
            lambda _=False: (
                _activate_mode(4),
                c.set_highlight_mode(True, c._highlight_color, Qt.CursorShape.CrossCursor, opacity=c._highlight_opacity),
            )
        )

        act_hi_text = menu.addAction(svg_icon(SVG_HIGHLIGHTER, color=ACCENT, size=15), "Highlight Text")
        act_hi_text.triggered.connect(
            lambda _=False: (
                _activate_mode(3),
                c.set_highlight_mode(True, c._highlight_color, Qt.CursorShape.IBeamCursor, opacity=c._highlight_opacity),
            )
        )

        act_draw_pen = menu.addAction(svg_icon(SVG_PEN, color=ACCENT, size=15), "Draw (Freehand Pen)\tAlt+D")
        act_draw_pen.triggered.connect(
            lambda _=False: (
                _activate_mode(8),
                c.set_draw_mode(True, color=c._draw_color),
            )
        )

        menu.addSeparator()

        color_menu = menu.addMenu(make_rainbow_wheel_icon(18), "Highlight & Pen Color")
        act_custom = color_menu.addAction(make_rainbow_wheel_icon(16), "Custom Color...")

        def _apply_chosen_color(c_tup: tuple[float, float, float]):
            c._highlight_color = c_tup
            c._draw_color = c_tup
            if tab is not None and hasattr(tab, "_sync_canvas_color"):
                tab._sync_canvas_color(c_tup)

            # If an overlay is selected, update its color immediately
            if 0 <= c._selected_overlay_idx < len(c._overlays):
                ov = c._overlays[c._selected_overlay_idx]
                if not ov.get("_deleted") and ov.get("type") in (
                    "highlight", "draw", "text", "text_edit", "check", "cross", "drawing"
                ):
                    before_snap = snapshot_overlay(ov)
                    was_untouched = bool(ov.get("_existing") and not ov.get("_dirty"))
                    ov["color"] = c_tup
                    if was_untouched:
                        ov["_dirty"] = True
                        if hasattr(c, "overlay_committed"):
                            c.overlay_committed.emit(ov)
                    elif hasattr(c, "overlay_transformed"):
                        c.overlay_transformed.emit(ov, before_snap)
                    c.overlay_changed.emit()
                    if was_untouched or ov.get("_z_back"):
                        c.refresh_pages({ov.get("page", 0)})

            if c._highlight_mode:
                c.set_highlight_mode(True, c_tup, c.cursor().shape(), opacity=c._highlight_opacity)
            elif c._draw_mode:
                c.set_draw_mode(True, c_tup)
            c.update()

        def _on_custom_col():
            curr = QColor(
                int(c._draw_color[0] * 255),
                int(c._draw_color[1] * 255),
                int(c._draw_color[2] * 255),
            )
            col = QColorDialog.getColor(curr, c, "Select Color")
            if col.isValid():
                _apply_chosen_color((col.redF(), col.greenF(), col.blueF()))

        act_custom.triggered.connect(lambda _=False: _on_custom_col())
        color_menu.addSeparator()

        for hex_code, label, rgb_tuple in PRESET_COLORS:
            act_c = color_menu.addAction(make_circular_color_icon(hex_code, 16), label)
            act_c.triggered.connect(lambda _=False, rgb=rgb_tuple: _apply_chosen_color(rgb))

        menu.addSeparator()
        act_add_check = menu.addAction(svg_icon(SVG_CHECK, color=ACCENT, size=15), "Add Checkmark")
        act_add_check.triggered.connect(lambda _=False: c.begin_stamp_placement("check"))
        act_add_cross = menu.addAction(svg_icon(SVG_CLOSE, color="#EF4444", size=15), "Add Crossmark")
        act_add_cross.triggered.connect(lambda _=False: c.begin_stamp_placement("cross"))
        menu.addSeparator()
        act_add_sig = menu.addAction(svg_icon(SVG_SIGNATURE, color=ACCENT, size=15), t("viewer.add_signature"))
        act_add_sig.triggered.connect(lambda _=False: c.start_add_signature_flow(pos))

        menu.exec(e.globalPos())
