# app/viewer/panel_page_ops.py
"""MrCoopersPDF – Multi-page operations, page clipboard (cut/copy/paste), drag/drop reordering, and thumbnail action handlers."""
from __future__ import annotations

import contextlib
import os
import re
import tempfile
from typing import TYPE_CHECKING, Any

import fitz
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QInputDialog,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from app.constants import DESKTOP
from app.i18n import t
from app.pdf_io import atomic_pdf_write
from app.utils import parse_pages, show_error

if TYPE_CHECKING:
    from PySide6.QtWidgets import QScrollArea
    from app.viewer.canvas_1 import _SelectCanvas
    from app.viewer.thumbnails import ThumbnailPanel
    _Base = QWidget
else:
    _Base = object

# Shared cross-tab clipboard for cut/copied PDF pages
_PAGE_CLIPBOARD: dict[str, Any] = {
    "temp_pdf": "",
    "count": 0,
    "source_name": "",
}
_CLEANUP_HOOK_INSTALLED = False


def has_cut_pages() -> bool:
    """Return True if the page clipboard currently holds cut/copied PDF pages."""
    p = _PAGE_CLIPBOARD.get("temp_pdf", "")
    return bool(p and os.path.isfile(p) and _PAGE_CLIPBOARD.get("count", 0) > 0)


def cleanup_page_clipboard() -> None:
    """Delete any temporary PDF file stored in the shared page clipboard."""
    p = _PAGE_CLIPBOARD.get("temp_pdf", "")
    if p and os.path.isfile(p):
        with contextlib.suppress(Exception):
            os.unlink(p)
    _PAGE_CLIPBOARD["temp_pdf"] = ""
    _PAGE_CLIPBOARD["count"] = 0
    _PAGE_CLIPBOARD["source_name"] = ""


def _ensure_clipboard_cleanup_hook() -> None:
    global _CLEANUP_HOOK_INSTALLED
    if _CLEANUP_HOOK_INSTALLED:
        return
    app = QApplication.instance()
    if app is not None:
        app.aboutToQuit.connect(cleanup_page_clipboard)
        _CLEANUP_HOOK_INSTALLED = True


class _PageTransitionsDialog(QDialog):
    """Dialog to configure presentation page transitions and auto-advance timing."""

    def __init__(self, parent: QWidget | None, pages: list[int], total_pages: int, current_info: dict | None = None):
        super().__init__(parent)
        self.setWindowTitle(t("viewer.transitions", default="Page Transitions"))
        self.setMinimumWidth(400)
        self.setModal(True)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 18, 18, 16)
        layout.setSpacing(12)

        grp_effect = QGroupBox("Transition Effect")
        form_effect = QFormLayout(grp_effect)
        form_effect.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form_effect.setSpacing(8)

        self.cmb_effect = QComboBox()
        self.effects = [
            ("None (Remove transition)", "None"),
            ("Split", "Split"),
            ("Blinds", "Blinds"),
            ("Box", "Box"),
            ("Wipe", "Wipe"),
            ("Dissolve", "Dissolve"),
            ("Glitter", "Glitter"),
            ("Push", "Push"),
            ("Cover", "Cover"),
            ("Uncover", "Uncover"),
            ("Fade", "Fade"),
        ]
        for label, val in self.effects:
            self.cmb_effect.addItem(label, val)
        form_effect.addRow("Style:", self.cmb_effect)

        self.spin_duration = QDoubleSpinBox()
        self.spin_duration.setRange(0.1, 10.0)
        self.spin_duration.setSingleStep(0.5)
        self.spin_duration.setValue(1.0)
        self.spin_duration.setSuffix(" s")
        form_effect.addRow("Duration:", self.spin_duration)

        self.cmb_direction = QComboBox()
        self.directions = [
            ("Left to Right (0°)", 0),
            ("Bottom to Top (90°)", 90),
            ("Right to Left (180°)", 180),
            ("Top to Bottom (270°)", 270),
        ]
        for label, val in self.directions:
            self.cmb_direction.addItem(label, val)
        form_effect.addRow("Direction:", self.cmb_direction)

        self.cmb_dimension = QComboBox()
        self.cmb_dimension.addItem("Horizontal", "H")
        self.cmb_dimension.addItem("Vertical", "V")
        form_effect.addRow("Dimension:", self.cmb_dimension)

        self.cmb_motion = QComboBox()
        self.cmb_motion.addItem("Inward", "I")
        self.cmb_motion.addItem("Outward", "O")
        form_effect.addRow("Motion:", self.cmb_motion)

        layout.addWidget(grp_effect)

        grp_timing = QGroupBox("Auto-Advance & Duration")
        form_timing = QFormLayout(grp_timing)
        form_timing.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        form_timing.setSpacing(8)

        self.chk_auto_advance = QCheckBox("Auto-advance to next page after:")
        self.spin_advance_seconds = QSpinBox()
        self.spin_advance_seconds.setRange(1, 3600)
        self.spin_advance_seconds.setValue(5)
        self.spin_advance_seconds.setSuffix(" s")
        self.spin_advance_seconds.setEnabled(False)
        self.chk_auto_advance.toggled.connect(self.spin_advance_seconds.setEnabled)

        form_timing.addRow(self.chk_auto_advance, self.spin_advance_seconds)
        layout.addWidget(grp_timing)

        grp_range = QGroupBox("Page Range")
        v_range = QVBoxLayout(grp_range)
        v_range.setSpacing(6)

        self.cmb_range = QComboBox()
        sel_str = ", ".join(str(p + 1) for p in pages) if pages else "1"
        if len(pages) > 5:
            sel_str = f"{len(pages)} pages"
        self.cmb_range.addItem(f"Selected page(s) ({sel_str})", "selected")
        self.cmb_range.addItem(f"All pages in document (1-{total_pages})", "all")
        self.cmb_range.addItem("Custom range:", "custom")

        range_row = QHBoxLayout()
        self.edit_custom = QLineEdit()
        self.edit_custom.setPlaceholderText("e.g. 1-3, 5")
        self.edit_custom.setEnabled(False)
        if pages:
            self.edit_custom.setText(",".join(str(p + 1) for p in pages))
        range_row.addWidget(self.cmb_range)
        range_row.addWidget(self.edit_custom)
        v_range.addLayout(range_row)

        self.cmb_range.currentIndexChanged.connect(
            lambda idx: self.edit_custom.setEnabled(self.cmb_range.currentData() == "custom")
        )
        layout.addWidget(grp_range)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)
        btn_box.addStretch()

        self.btn_cancel = QPushButton(t("btn.cancel"))
        self.btn_cancel.clicked.connect(self.reject)
        btn_box.addWidget(self.btn_cancel)

        self.btn_ok = QPushButton(t("btn.ok"))
        self.btn_ok.setObjectName("btn_primary")
        self.btn_ok.clicked.connect(self.accept)
        btn_box.addWidget(self.btn_ok)

        layout.addLayout(btn_box)

        self.cmb_effect.currentIndexChanged.connect(self._update_effect_fields)
        self._update_effect_fields()

        if current_info:
            eff = current_info.get("effect", "None")
            for idx in range(self.cmb_effect.count()):
                if self.cmb_effect.itemData(idx) == eff:
                    self.cmb_effect.setCurrentIndex(idx)
                    break
            self.spin_duration.setValue(current_info.get("duration", 1.0))
            di = current_info.get("direction", 0)
            for idx in range(self.cmb_direction.count()):
                if self.cmb_direction.itemData(idx) == di:
                    self.cmb_direction.setCurrentIndex(idx)
                    break
            dm = current_info.get("dimension", "H")
            for idx in range(self.cmb_dimension.count()):
                if self.cmb_dimension.itemData(idx) == dm:
                    self.cmb_dimension.setCurrentIndex(idx)
                    break
            m = current_info.get("motion", "I")
            for idx in range(self.cmb_motion.count()):
                if self.cmb_motion.itemData(idx) == m:
                    self.cmb_motion.setCurrentIndex(idx)
                    break
            adv = current_info.get("auto_advance")
            if adv is not None and adv > 0:
                self.chk_auto_advance.setChecked(True)
                self.spin_advance_seconds.setValue(int(round(adv)))

    def _update_effect_fields(self):
        eff = self.cmb_effect.currentData()
        is_none = (eff == "None")
        self.spin_duration.setEnabled(not is_none)
        self.cmb_direction.setEnabled(eff in ("Wipe", "Glitter", "Push", "Cover", "Uncover"))
        self.cmb_dimension.setEnabled(eff in ("Split", "Blinds"))
        self.cmb_motion.setEnabled(eff in ("Split", "Box"))

    def get_settings(self) -> dict:
        return {
            "effect": self.cmb_effect.currentData(),
            "duration": self.spin_duration.value(),
            "direction": self.cmb_direction.currentData(),
            "dimension": self.cmb_dimension.currentData(),
            "motion": self.cmb_motion.currentData(),
            "auto_advance": self.spin_advance_seconds.value() if self.chk_auto_advance.isChecked() else None,
            "range_type": self.cmb_range.currentData(),
            "custom_range": self.edit_custom.text().strip(),
        }


class PanelPageOpsMixin(_Base):
    """Mixin for page modification, clipboard cut/copy/paste, duplicate, reordering, extraction, and insertion."""

    if TYPE_CHECKING:
        _current_path: str
        _original_doc_path: str
        _fitz_doc: fitz.Document | None
        _pdf_password: str
        _pages_sidebar_collapsed: bool
        _saved_sidebar_width: int
        _viewer_splitter: QSplitter
        _canvas_scroll: QScrollArea
        _canvas: _SelectCanvas
        _thumbnails: ThumbnailPanel

        def undo(self) -> None: ...
        def redo(self) -> None: ...
        def _prev_page(self) -> None: ...
        def _next_page(self) -> None: ...
        def _update_page_label(self) -> None: ...
        def _save_and_reload(
            self,
            doc_to_save: fitz.Document,
            target_page: int | None = None,
            selected_pages: list[int] | None = None,
            scroll_to_target: bool = False,
        ) -> None: ...
        def _print_pdf(self, page_indices: list[int] | None = None) -> None: ...

    def _set_sidebar_width(self, target_w: int) -> None:
        target_w = max(70, min(600, target_w))
        self._saved_sidebar_width = target_w
        from app.viewer.panel import PdfViewerPanel
        PdfViewerPanel._saved_sidebar_width_pref = target_w
        if not getattr(self, "_pages_sidebar_collapsed", False) and hasattr(self, "_viewer_splitter"):
            sizes = self._viewer_splitter.sizes()
            if len(sizes) >= 2:
                total = sum(sizes)
                canvas_w = max(200, total - target_w)
                self._viewer_splitter.setSizes([target_w, canvas_w])
        try:
            from app.i18n import _update_config
            _update_config(lambda cfg: cfg.__setitem__("sidebar_panel_width", target_w))
        except Exception:
            pass

    def _on_thumbnail_action(self, action: str, pages_arg: object) -> None:
        if action == "fit_sidebar_width":
            if isinstance(pages_arg, (int, float)):
                self._set_sidebar_width(int(pages_arg))
            return

        if action == "prev_page":
            self._prev_page()
            return
        if action == "next_page":
            self._next_page()
            return
        if action == "go_to_page":
            if isinstance(pages_arg, int) and hasattr(self, "_canvas_scroll") and hasattr(self, "_canvas"):
                self._canvas_scroll.verticalScrollBar().setValue(self._canvas.scroll_to_page(pages_arg))
                if hasattr(self, "_thumbnails"):
                    self._thumbnails.set_current_page(pages_arg)
                self._update_page_label()
            return

        doc = getattr(self, "_fitz_doc", None)
        if doc is None or getattr(doc, "is_closed", False) or not self._current_path:
            return

        if action == "undo":
            self.undo()
            return
        if action == "redo":
            self.redo()
            return

        if action == "reorder":
            if isinstance(pages_arg, (tuple, list)) and len(pages_arg) == 2:
                pages_to_move, target_index = pages_arg
                if isinstance(pages_to_move, (list, tuple, set)):
                    self._move_pages_to(sorted(list(pages_to_move)), int(target_index))
                    return

        count = 1
        if isinstance(pages_arg, dict):
            count = max(1, int(pages_arg.get("count", 1)))
            raw_pages = pages_arg.get("pages", [0])
            if isinstance(raw_pages, int):
                pages = [raw_pages]
            elif isinstance(raw_pages, (list, tuple, set)):
                pages = sorted(list(raw_pages))
            else:
                pages = [0]
        elif isinstance(pages_arg, int):
            pages = [pages_arg]
        elif isinstance(pages_arg, (list, tuple, set)):
            pages = sorted(list(pages_arg))
        else:
            pages = [0]

        if not pages:
            pages = [0]

        if action in ("rotate_right", "rotate_left", "rotate_180"):
            delta = 90 if action == "rotate_right" else (270 if action == "rotate_left" else 180)
            self._rotate_pages(pages, delta)
        elif action == "delete":
            self._delete_pages(pages)
        elif action == "cut":
            self._cut_pages(pages)
        elif action == "copy_pages":
            self._copy_pages(pages)
        elif action == "paste_pages":
            self._paste_pages(pages)
        elif action == "extract":
            self._extract_pages(pages)
        elif action == "insert_blank":
            self._insert_blank_page(pages[-1], count=count)
        elif action == "insert_file":
            self._insert_pages_from_file(pages[-1], count=count)
        elif action == "duplicate":
            self._duplicate_pages(pages, count=count)
        elif action == "reverse":
            self._reverse_pages(pages)
        elif action == "swap":
            self._swap_page_dialog(pages[0])
        elif action == "move":
            self._move_page_dialog(pages)
        elif action == "replace":
            self._replace_page_dialog(pages[0])
        elif action == "resize":
            self._resize_pages_dialog(pages)
        elif action == "crop":
            self._trigger_crop_tool(pages)
        elif action == "page_numbers":
            self._trigger_page_numbers_tool(pages)
        elif action == "split":
            self._trigger_split_tool()
        elif action == "transitions":
            self._page_transitions_dialog(pages)
        elif action == "embed_thumbnails":
            self._embed_all_thumbnails()
        elif action == "remove_thumbnails":
            self._remove_all_thumbnails()
        elif action == "print":
            self._print_pdf(pages)
        elif action == "properties":
            self._show_properties_dialog()
        elif action == "copy":
            self._copy_page_content(pages)
        elif action == "paste":
            self._paste_page_content(pages[0])

    @staticmethod
    def _get_page_transition_info(doc: fitz.Document, page_idx: int) -> dict:
        info = {
            "effect": "None",
            "duration": 1.0,
            "direction": 0,
            "dimension": "H",
            "motion": "I",
            "auto_advance": None,
        }
        if 0 <= page_idx < doc.page_count:
            page = doc[page_idx]
            try:
                dur_val = doc.xref_get_key(page.xref, "Dur")
                if dur_val and dur_val[0] != "null":
                    info["auto_advance"] = float(dur_val[1].strip())
            except Exception:
                pass
            try:
                trans_val = doc.xref_get_key(page.xref, "Trans")
                if trans_val and trans_val[0] != "null":
                    raw = trans_val[1]
                    m_s = re.search(r"/S\s+/([A-Za-z]+)", raw)
                    if m_s:
                        info["effect"] = m_s.group(1)
                    m_d = re.search(r"/D\s+([\d\.]+)", raw)
                    if m_d:
                        info["duration"] = float(m_d.group(1))
                    m_di = re.search(r"/Di\s+(\d+)", raw)
                    if m_di:
                        info["direction"] = int(m_di.group(1))
                    m_dm = re.search(r"/Dm\s+/([A-Za-z]+)", raw)
                    if m_dm:
                        info["dimension"] = m_dm.group(1).upper()
                    m_m = re.search(r"/M\s+/([A-Za-z]+)", raw)
                    if m_m:
                        info["motion"] = m_m.group(1).upper()
            except Exception:
                pass
        return info

    def _page_transitions_dialog(self, pages: list[int]) -> None:
        doc = getattr(self, "_fitz_doc", None)
        if doc is None or getattr(doc, "is_closed", False) or not self._current_path:
            return
        total = doc.page_count
        if total <= 0:
            return

        ref_page = pages[0] if pages else 0
        current_info = self._get_page_transition_info(doc, ref_page)

        dlg = _PageTransitionsDialog(self, pages, total, current_info)
        if dlg.exec() != QDialog.DialogCode.Accepted:
            return

        settings = dlg.get_settings()
        range_type = settings["range_type"]
        if range_type == "selected":
            target_pages = [p for p in pages if 0 <= p < total]
        elif range_type == "all":
            target_pages = list(range(total))
        else:
            try:
                target_pages = parse_pages(settings["custom_range"], total)
            except ValueError as ex:
                QMessageBox.warning(self, t("msg.warning"), str(ex))
                return

        if not target_pages:
            QMessageBox.warning(self, t("msg.warning"), "No pages selected for transition.")
            return

        try:
            doc_to_modify = fitz.open(self._current_path)
            if self._pdf_password and doc_to_modify.needs_pass:
                doc_to_modify.authenticate(self._pdf_password)

            effect = settings["effect"]
            duration = settings["duration"]
            direction = settings["direction"]
            dimension = settings["dimension"]
            motion = settings["motion"]
            auto_advance = settings["auto_advance"]

            for p_idx in target_pages:
                if 0 <= p_idx < doc_to_modify.page_count:
                    page = doc_to_modify[p_idx]
                    if effect == "None":
                        doc_to_modify.xref_set_key(page.xref, "Trans", "null")
                    else:
                        parts = ["/Type /Trans", f"/S /{effect}", f"/D {duration:g}"]
                        if effect in ("Split", "Blinds"):
                            parts.append(f"/Dm /{dimension}")
                        if effect in ("Split", "Box"):
                            parts.append(f"/M /{motion}")
                        if effect in ("Wipe", "Glitter", "Push", "Cover", "Uncover"):
                            parts.append(f"/Di {direction}")
                        trans_dict = "<< " + " ".join(parts) + " >>"
                        doc_to_modify.xref_set_key(page.xref, "Trans", trans_dict)

                    if auto_advance is not None and auto_advance > 0:
                        doc_to_modify.xref_set_key(page.xref, "Dur", f"{auto_advance:g}")
                    else:
                        doc_to_modify.xref_set_key(page.xref, "Dur", "null")

            self._save_and_reload(doc_to_modify, target_page=target_pages[0], selected_pages=target_pages)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                desc = "removed" if effect == "None" else f"'{effect}'"
                win._set_status(f"Page transition {desc} applied to {len(target_pages)} page(s)")
        except Exception as exc:
            show_error(self, exc)

    def _remove_all_thumbnails(self) -> None:
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            doc.scrub(thumbnails=True)
            for page in doc:
                doc.xref_set_key(page.xref, "Thumb", "null")
            self._save_and_reload(doc)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status("Removed embedded page thumbnails")
            QMessageBox.information(self, t("msg.done"), "Removed all embedded page thumbnails.")
        except Exception as exc:
            show_error(self, exc)

    def _embed_all_thumbnails(self) -> None:
        QMessageBox.information(
            self,
            t("msg.info"),
            "MrCoopersPDF renders page thumbnails dynamically on the fly without increasing the PDF file size. Embedded thumbnail streams are an obsolete legacy feature not needed for modern viewers.",
        )

    def _rotate_pages(self, pages: list[int], delta: int) -> None:
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            for p_idx in pages:
                if 0 <= p_idx < doc.page_count:
                    page = doc[p_idx]
                    cur_rot = page.rotation
                    new_rot = (cur_rot + delta) % 360
                    page.set_rotation(new_rot)
            first_page = min(pages) if pages else None
            self._save_and_reload(doc, target_page=first_page, selected_pages=pages)
        except Exception as exc:
            show_error(self, exc)

    def _delete_pages(self, pages: list[int]) -> None:
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)

            valid_pages = sorted({p for p in pages if 0 <= p < doc.page_count})
            if not valid_pages:
                doc.close()
                return

            all_del = bool(doc.page_count <= len(valid_pages))
            if all_del:
                ans = QMessageBox.question(
                    self, t("msg.confirm"),
                    "Deleting all pages will reset the document to a single blank page. Continue?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No,
                )
                if ans != QMessageBox.StandardButton.Yes:
                    doc.close()
                    return
                ref_rect = doc[0].rect if doc.page_count > 0 else fitz.Rect(0, 0, 595, 842)
                doc.new_page(pno=doc.page_count, width=ref_rect.width, height=ref_rect.height)

            for p_idx in sorted(valid_pages, reverse=True):
                doc.delete_page(p_idx)

            target = 0 if all_del else min(valid_pages[0], doc.page_count - 1)
            self._save_and_reload(doc, target_page=target, selected_pages=[target])
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(f"Deleted {len(valid_pages)} page(s) (Ctrl+Z to undo)")
        except Exception as exc:
            show_error(self, exc)

    def _cut_pages(self, pages: list[int]) -> None:
        """Cut selected pages into the shared page clipboard and remove them from this document."""
        if not self._current_path or not os.path.isfile(self._current_path):
            return
        _ensure_clipboard_cleanup_hook()
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)

            valid_pages = sorted({p for p in pages if 0 <= p < doc.page_count})
            if not valid_pages:
                doc.close()
                return

            cut_doc = fitz.open()
            for p_idx in valid_pages:
                cut_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)

            fd, tmp_cut = tempfile.mkstemp(prefix="MrCoopersPDF_cut_", suffix=".pdf")
            os.close(fd)
            atomic_pdf_write(
                cut_doc,
                tmp_cut,
                save_opts={"garbage": 4, "deflate": True},
                close_writer=True,
            )

            cleanup_page_clipboard()
            _PAGE_CLIPBOARD["temp_pdf"] = tmp_cut
            _PAGE_CLIPBOARD["count"] = len(valid_pages)
            _PAGE_CLIPBOARD["source_name"] = os.path.basename(
                getattr(self, "_original_doc_path", "") or self._current_path
            )

            all_cut = bool(doc.page_count <= len(valid_pages))
            if all_cut:
                ref_rect = doc[0].rect if doc.page_count > 0 else fitz.Rect(0, 0, 595, 842)
                doc.new_page(pno=doc.page_count, width=ref_rect.width, height=ref_rect.height)

            for p_idx in sorted(valid_pages, reverse=True):
                doc.delete_page(p_idx)

            target = 0 if all_cut else min(valid_pages[0], doc.page_count - 1)
            self._save_and_reload(doc, target_page=target, selected_pages=[target])
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                if all_cut:
                    win._set_status(
                        f"Cut {len(valid_pages)} page(s) (document replaced with blank page) — press Ctrl+V in another open PDF tab to paste (Ctrl+Z to undo)"
                    )
                else:
                    win._set_status(
                        f"Cut {len(valid_pages)} page(s) — press Ctrl+V in any open PDF tab to paste (Ctrl+Z to undo)"
                    )
        except Exception as exc:
            show_error(self, exc)

    def _copy_pages(self, pages: list[int]) -> None:
        """Copy selected pages into the shared page clipboard without removing them from this document."""
        if not self._current_path or not os.path.isfile(self._current_path):
            return
        _ensure_clipboard_cleanup_hook()
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)

            valid_pages = sorted({p for p in pages if 0 <= p < doc.page_count})
            if not valid_pages:
                doc.close()
                return

            copy_doc = fitz.open()
            for p_idx in valid_pages:
                copy_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
            doc.close()

            fd, tmp_copy = tempfile.mkstemp(prefix="MrCoopersPDF_copy_", suffix=".pdf")
            os.close(fd)
            atomic_pdf_write(
                copy_doc,
                tmp_copy,
                save_opts={"garbage": 4, "deflate": True},
                close_writer=True,
            )

            cleanup_page_clipboard()
            _PAGE_CLIPBOARD["temp_pdf"] = tmp_copy
            _PAGE_CLIPBOARD["count"] = len(valid_pages)
            _PAGE_CLIPBOARD["source_name"] = os.path.basename(
                getattr(self, "_original_doc_path", "") or self._current_path
            )

            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(
                    f"Copied {len(valid_pages)} page(s) — press Ctrl+V in any open PDF tab to paste"
                )
        except Exception as exc:
            show_error(self, exc)

    def _paste_pages(self, pages: list[int]) -> None:
        """Paste cut/copied pages from the shared page clipboard.
        If the first page is selected (page 0), inserts before it at position 0."""
        if not self._current_path or not os.path.isfile(self._current_path):
            return
        if not has_cut_pages():
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status("No cut pages in clipboard")
            return

        temp_pdf = _PAGE_CLIPBOARD["temp_pdf"]
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            src = fitz.open(temp_pdf)
            n_inserted = src.page_count
            if n_inserted <= 0:
                src.close()
                doc.close()
                return

            valid_pages = [p for p in pages if 0 <= p < doc.page_count]
            if not valid_pages or valid_pages == [0] or (pages and pages[0] == -1):
                insert_at = 0
            else:
                insert_at = min(doc.page_count, max(valid_pages) + 1)

            doc.insert_pdf(src, start_at=insert_at)
            src.close()

            new_selected = list(range(insert_at, insert_at + n_inserted))
            self._save_and_reload(
                doc,
                target_page=insert_at,
                selected_pages=new_selected,
                scroll_to_target=True,
            )
            win = self.window()
            if win and hasattr(win, "_set_status"):
                pos_desc = "before page 1" if insert_at == 0 else f"at page {insert_at + 1}"
                win._set_status(
                    f"Pasted {n_inserted} page(s) {pos_desc} (Ctrl+Z to undo, Ctrl+S to save)"
                )
        except Exception as exc:
            show_error(self, exc)

    def _extract_pages(self, pages: list[int]) -> None:
        orig_name = getattr(self, "_original_doc_path", "") or self._current_path
        base, ext = os.path.splitext(os.path.basename(orig_name))
        save_dir = os.path.dirname(orig_name) or os.path.dirname(self._current_path)
        if len(pages) == 1:
            default_name = f"{base}_page_{pages[0] + 1}{ext or '.pdf'}"
        else:
            default_name = f"{base}_extracted_pages{ext or '.pdf'}"
        out_path, _ = QFileDialog.getSaveFileName(
            self, t("tool.extract.name"),
            os.path.join(save_dir, default_name),
            t("file_filter.pdf"),
        )
        if not out_path:
            return
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            new_doc = fitz.open()
            for p_idx in pages:
                if 0 <= p_idx < doc.page_count:
                    new_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
            doc.close()
            atomic_pdf_write(new_doc, out_path, close_writer=True)

            box = QMessageBox(self)
            box.setIcon(QMessageBox.Icon.Information)
            box.setWindowTitle(t("msg.done"))
            box.setText(f"{len(pages)} page(s) extracted to:\n{out_path}")
            btn_open = box.addButton("Open Extracted PDF", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Ok)
            box.setDefaultButton(btn_open)
            box.exec()

            if box.clickedButton() == btn_open:
                win: Any = self.window()
                if win and hasattr(win, "_load_and_track"):
                    win._load_and_track(out_path)
                elif win and hasattr(win, "_add_viewer_tab"):
                    win._add_viewer_tab(out_path)
        except Exception as exc:
            show_error(self, exc)

    def _insert_blank_page(self, page_idx: int, count: int = 1) -> None:
        count = max(1, int(count))
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            ref_rect = doc[page_idx].rect if 0 <= page_idx < doc.page_count else fitz.Rect(0, 0, 595, 842)
            insert_at = min(doc.page_count, max(0, page_idx + 1))
            new_selected: list[int] = []
            for offset in range(count):
                doc.new_page(pno=insert_at + offset, width=ref_rect.width, height=ref_rect.height)
                new_selected.append(insert_at + offset)
            self._save_and_reload(doc, target_page=insert_at, selected_pages=new_selected, scroll_to_target=True)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(f"Inserted {count} blank page(s) (Ctrl+Z to undo, Ctrl+S to save)")
        except Exception as exc:
            show_error(self, exc)

    def _insert_pages_from_file(self, page_idx: int, count: int = 1) -> None:
        count = max(1, int(count))
        p, _ = QFileDialog.getOpenFileName(self, "Insert Pages from PDF", DESKTOP, t("file_filter.pdf"))
        if not p or not os.path.isfile(p):
            return
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            src = fitz.open(p)
            if src.needs_pass:
                from app.utils import prompt_pdf_password
                ok, src_pwd = prompt_pdf_password(p, self)
                if not ok:
                    src.close()
                    doc.close()
                    return
                src.authenticate(src_pwd)
            src_count = src.page_count
            if src_count <= 0:
                src.close()
                doc.close()
                return
            insert_at = min(doc.page_count, max(0, page_idx + 1))
            for i in range(count):
                doc.insert_pdf(src, start_at=insert_at + i * src_count)
            src.close()
            total_inserted = count * src_count
            new_selected = list(range(insert_at, insert_at + total_inserted))
            self._save_and_reload(doc, target_page=insert_at, selected_pages=new_selected, scroll_to_target=True)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(
                    f"Inserted {total_inserted} page(s) ({count}x from {os.path.basename(p)}) (Ctrl+Z to undo, Ctrl+S to save)"
                )
        except Exception as exc:
            show_error(self, exc)

    def _duplicate_pages(self, pages: list[int], count: int = 1) -> None:
        count = max(1, int(count))
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            new_doc = fitz.open()
            pages_set = set(pages)
            new_selected: list[int] = []
            for p_idx in range(doc.page_count):
                new_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                if p_idx in pages_set:
                    for _ in range(count):
                        new_doc.insert_pdf(doc, from_page=p_idx, to_page=p_idx)
                        new_selected.append(new_doc.page_count - 1)
            doc.close()
            target_pg = new_selected[0] if new_selected else 0
            self._save_and_reload(new_doc, target_page=target_pg, selected_pages=new_selected)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(
                    f"Duplicated {len(pages_set)} page(s) × {count} (Ctrl+Z to undo, Ctrl+S to save)"
                )
        except Exception as exc:
            show_error(self, exc)

    def _reverse_pages(self, pages: list[int]) -> None:
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            n = doc.page_count
            if n <= 1:
                doc.close()
                return
            order = list(range(n))
            if len(pages) > 1:
                sub_order = list(reversed(pages))
                for orig_idx, rev_idx in zip(pages, sub_order):
                    order[orig_idx] = rev_idx
            else:
                order = list(reversed(order))
            new_doc = fitz.open()
            for idx in order:
                new_doc.insert_pdf(doc, from_page=idx, to_page=idx)
            doc.close()
            self._save_and_reload(new_doc, target_page=pages[0] if pages else 0, selected_pages=pages)
        except Exception as exc:
            show_error(self, exc)

    def _swap_page_dialog(self, page_idx: int) -> None:
        doc = getattr(self, "_fitz_doc", None)
        total = doc.page_count if (doc is not None and not getattr(doc, "is_closed", False)) else 1
        target, ok = QInputDialog.getInt(
            self, "Swap Pages",
            f"Swap page {page_idx + 1} with page (1-{total}):",
            min(total, max(1, page_idx + 2)), 1, total, 1
        )
        if not ok or target == page_idx + 1:
            return
        try:
            target_idx = target - 1
            doc_to_mod = fitz.open(self._current_path)
            if self._pdf_password and doc_to_mod.needs_pass:
                doc_to_mod.authenticate(self._pdf_password)
            order = list(range(doc_to_mod.page_count))
            order[page_idx], order[target_idx] = order[target_idx], order[page_idx]
            new_doc = fitz.open()
            for idx in order:
                new_doc.insert_pdf(doc_to_mod, from_page=idx, to_page=idx)
            doc_to_mod.close()
            self._save_and_reload(new_doc, target_page=target_idx, selected_pages=[target_idx])
        except Exception as exc:
            show_error(self, exc)

    def _move_pages_to(self, pages: list[int], target_index: int) -> None:
        """Move one or more pages to target_index using standard reordering logic."""
        doc_ref = getattr(self, "_fitz_doc", None)
        if doc_ref is None or getattr(doc_ref, "is_closed", False) or not self._current_path:
            return
        total = doc_ref.page_count
        if total <= 1 or not pages:
            return

        pages = [p for p in pages if 0 <= p < total]
        if not pages or len(pages) == total:
            return

        order = [i for i in range(total) if i not in pages]
        dest_pos = sum(1 for i in order if i < target_index)
        dest_pos = max(0, min(dest_pos, len(order)))

        for i, p in enumerate(pages):
            order.insert(dest_pos + i, p)

        if order == list(range(total)):
            return

        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)

            new_doc = fitz.open()
            for idx in order:
                new_doc.insert_pdf(doc, from_page=idx, to_page=idx)
            doc.close()

            new_selected = list(range(dest_pos, dest_pos + len(pages)))
            target_view_page = dest_pos
            self._save_and_reload(new_doc, target_page=target_view_page, selected_pages=new_selected, scroll_to_target=True)

            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(f"Moved {len(pages)} page(s)")
        except Exception as exc:
            show_error(self, exc)

    def _move_page_dialog(self, pages: list[int]) -> None:
        doc = getattr(self, "_fitz_doc", None)
        total = doc.page_count if (doc is not None and not getattr(doc, "is_closed", False)) else 1
        page_str = ", ".join(str(p + 1) for p in pages)
        dest, ok = QInputDialog.getInt(
            self, "Move Pages",
            f"Move page(s) {page_str} to position (1-{total}):",
            min(total, max(1, max(pages) + 2)), 1, total, 1
        )
        if not ok:
            return
        dest_idx = dest - 1
        order = [i for i in range(total) if i not in pages]
        dest_clamped = max(0, min(dest_idx, len(order)))
        target_index = order[dest_clamped] if dest_clamped < len(order) else total
        self._move_pages_to(pages, target_index)

    def _replace_page_dialog(self, page_idx: int) -> None:
        p, _ = QFileDialog.getOpenFileName(self, "Replace with PDF", DESKTOP, t("file_filter.pdf"))
        if not p or not os.path.isfile(p):
            return
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            src = fitz.open(p)
            doc.insert_pdf(src, from_page=0, to_page=0, start_at=page_idx)
            doc.delete_page(page_idx + 1)
            src.close()
            self._save_and_reload(doc, target_page=page_idx, selected_pages=[page_idx])
        except Exception as exc:
            show_error(self, exc)

    def _resize_pages_dialog(self, pages: list[int]) -> None:
        sizes = {
            "A4 (595 × 842 pt)": (595.0, 842.0),
            "Letter (612 × 792 pt)": (612.0, 792.0),
            "A3 (842 × 1191 pt)": (842.0, 1191.0),
            "A5 (420 × 595 pt)": (420.0, 595.0),
        }
        item, ok = QInputDialog.getItem(
            self, "Resize Pages", f"Select page size for {len(pages)} page(s):", list(sizes.keys()), 0, False
        )
        if not ok or item not in sizes:
            return
        try:
            new_w, new_h = sizes[item]
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            for p_idx in pages:
                if 0 <= p_idx < doc.page_count:
                    doc[p_idx].set_mediabox(fitz.Rect(0, 0, new_w, new_h))
            self._save_and_reload(doc, target_page=pages[0] if pages else 0, selected_pages=pages)
        except Exception as exc:
            show_error(self, exc)

    def _copy_page_content(self, pages: list[int]) -> None:
        doc = getattr(self, "_fitz_doc", None)
        if doc is None or getattr(doc, "is_closed", False):
            return
        texts: list[str] = []
        for p_idx in pages:
            if 0 <= p_idx < doc.page_count:
                raw_text = doc[p_idx].get_text("text")
                t_str = raw_text.strip() if isinstance(raw_text, str) else str(raw_text).strip()
                if t_str:
                    texts.append(t_str)
        if texts:
            combined = "\n\n--- Page Break ---\n\n".join(texts)
            cb = QApplication.clipboard()
            if cb is not None:
                cb.setText(combined)
            win: Any = self.window()
            if win and hasattr(win, "_set_status"):
                win._set_status(f"Copied text from {len(texts)} page(s) to clipboard")

    def _paste_page_content(self, page_idx: int) -> None:
        cb = QApplication.clipboard()
        text = cb.text().strip() if cb is not None else ""
        if not text:
            return
        try:
            doc = fitz.open(self._current_path)
            if self._pdf_password and doc.needs_pass:
                doc.authenticate(self._pdf_password)
            page = doc[page_idx]
            r = page.rect
            margin_x = min(36.0, r.width * 0.1)
            margin_y = min(36.0, r.height * 0.1)
            target_box = fitz.Rect(r.x0 + margin_x, r.y0 + margin_y, r.x1 - margin_x, r.y1 - margin_y)
            page.insert_textbox(target_box, text, fontsize=11, fontname="helv")
            self._save_and_reload(doc, target_page=page_idx, selected_pages=[page_idx])
        except Exception as exc:
            show_error(self, exc)

    def _show_properties_dialog(self) -> None:
        if not self._current_path or not os.path.isfile(self._current_path):
            return
        win: Any = self.window()
        if win and hasattr(win, "_open_tool_by_name"):
            win._open_tool_by_name(t("nav.info"))

    def _trigger_crop_tool(self, pages: list[int] | None = None) -> None:
        win: Any = self.window()
        if win and hasattr(win, "_open_tool_by_name"):
            win._open_tool_by_name(t("nav.crop"))
            if pages and hasattr(win, "stack") and hasattr(win, "_crop_tool_idx"):
                crop_idx = win._crop_tool_idx()
                if crop_idx >= 0:
                    crop_w = win.stack.widget(crop_idx)
                    if hasattr(crop_w, "cmb_page_mode") and hasattr(crop_w, "edit_custom_pages"):
                        crop_w.cmb_page_mode.setCurrentIndex(2)
                        crop_w.edit_custom_pages.setText(",".join(str(p + 1) for p in pages))

    def _trigger_page_numbers_tool(self, pages: list[int] | None = None) -> None:
        win: Any = self.window()
        if win and hasattr(win, "_open_tool_by_name"):
            win._open_tool_by_name(t("nav.page_numbers"))
            if pages and hasattr(win, "stack"):
                for i in range(win.stack.count()):
                    w = win.stack.widget(i)
                    if hasattr(w, "edit_pages") and hasattr(w, "spin_start_page"):
                        w.edit_pages.setText(",".join(str(p + 1) for p in pages))
                        break

    def _trigger_split_tool(self) -> None:
        win: Any = self.window()
        if win and hasattr(win, "_open_tool_by_name"):
            win._open_tool_by_name(t("nav.split"))