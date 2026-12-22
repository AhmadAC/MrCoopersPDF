
# app/window_actions.py
"""MrCoopersPDF – WindowActionsMixin facade: navigation, themes, titlebar formatting, unsaved dirty indicators, presentation mode, reset, and viewer UI interactions."""

from __future__ import annotations

import contextlib
import logging
import os
import tempfile
from typing import TYPE_CHECKING, Any, cast

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QMainWindow,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QStatusBar,
    QTextEdit,
    QWidget,
)
from shiboken6 import isValid

from app.constants import ACCENT, DESKTOP, OPEN_ALL_FILES_FILTER, TEXT_PRI, TEXT_SEC, _LP, _LQ
from app.i18n import t
from app.nav_config import NAV_ITEMS, _NAV_KEYS
from app.styles import STYLE, STYLE_LIGHT
from app.utils import SVG_MOON, SVG_SUN, _make_palette, show_error, svg_for_name, svg_icon
from app.viewer.presentation import PresentationWidget
from app.viewer.split_presentation import SplitPresentationWidget
from app.widgets import DropFileEdit, MultiDropWidget
from app.window_nav_page import WindowNavPageMixin
from app.window_recent_menu import WindowRecentMenuMixin
from app.window_tools_router import WindowToolsRouterMixin

if TYPE_CHECKING:
    from app.viewer.panel import PdfViewerPanel
    from app.window_tabs import _ViewerTabBar
    from app.workspace_bar import ElidedLabel, WorkspaceBar
    _Base = QMainWindow
else:
    _Base = object


def _has_dirty_user_pending(pending_list: list) -> bool:
    for e in pending_list or []:
        if not e.get("_existing") or e.get("_dirty") or e.get("_deleted") or e.get("type") == "delete_annot":
            return True
    return False


class WindowActionsMixin(WindowRecentMenuMixin, WindowNavPageMixin, WindowToolsRouterMixin, _Base):
    """Facade orchestrating zoom actions, theme switching, clean title formatting, dirty indicators, presentation launch, reset, and file drag-and-drop."""

    if TYPE_CHECKING:
        stack: QStackedWidget
        nav: QListWidget
        _tab_bar: _ViewerTabBar
        _tab_bar_container: QWidget
        _viewers: list[PdfViewerPanel]
        _viewer: PdfViewerPanel | None
        _viewer_stack: QStackedWidget
        _current_tool: int
        _saved_right_width: int
        _right_tool_container: QWidget
        _splitter: QSplitter
        _breadcrumb: ElidedLabel
        _undo_top_btn: QPushButton
        _redo_top_btn: QPushButton
        _tool_usage: dict[str, int]
        _pipeline_state: dict[int, dict[str, Any]]
        _zoom_widget: QWidget
        _zm_btn: QPushButton
        _zp_btn: QPushButton
        _z0_btn: QPushButton
        _lbl_zoom: QLabel
        _sidebar_collapsed: bool
        _sidebar: QWidget
        _brand_layout: QHBoxLayout
        _brand_text_w: QWidget
        _brand_title: QLabel
        _brand_sub: QLabel
        _nav_search: QLineEdit
        _footer_w: QWidget
        _sidebar_toggle_btn: QPushButton
        _pages_toggle_btn: QPushButton
        _right_pane_toggle_btn: QPushButton
        _tab_container: QWidget
        _page_nav_widget: QWidget
        _first_pg_btn: QPushButton
        _prev_pg_btn: QPushButton
        _next_pg_btn: QPushButton
        _last_pg_btn: QPushButton
        _page_input: QLineEdit
        _page_total_lbl: QLabel
        _lang_btn: QPushButton
        _toc_top_btn: QPushButton
        _night_top_btn: QPushButton
        _presentation: PresentationWidget | SplitPresentationWidget | None
        _html_studio_dlg: Any
        _dark_mode: bool
        _qapp: QApplication
        _workspace_bar: WorkspaceBar
        _sb: QStatusBar
        _fullscreen: bool
        _left_viewer: PdfViewerPanel | None
        _right_viewer: PdfViewerPanel | None
        _secondary_viewer: PdfViewerPanel | None
        _split_active: bool
        _body_layout: QHBoxLayout

        def _get_or_create_tool(self, index: int) -> QWidget | None: ...
        def _add_viewer_tab(self, path: str = ...) -> PdfViewerPanel: ...
        def _update_tab_bar_visibility(self) -> None: ...
        def _wait_for_workers_on_all_pages(self) -> None: ...
        def _wipe_all_pdf_passwords(self) -> None: ...

    def _edit_has_unsaved_for_path(self, path: str) -> bool:
        if not path:
            return False
        edit_idx = self._edit_tool_idx() if hasattr(self, "_edit_tool_idx") else -1
        if edit_idx < 0 or edit_idx >= self.stack.count():
            return False
        edit_w = self.stack.widget(edit_idx)
        if edit_w is None or getattr(edit_w, "_is_lazy_placeholder", False):
            return False
        norm_p = os.path.normcase(os.path.normpath(os.path.abspath(path)))
        cur_edit_p = getattr(edit_w, "_doc_path", None)
        cur_out_p = edit_w._drop_out.path() if hasattr(edit_w, "_drop_out") else ""
        matches_cur = any(
            cp and os.path.normcase(os.path.normpath(os.path.abspath(cp))) == norm_p
            for cp in (cur_edit_p, cur_out_p)
        )
        if matches_cur:
            has_page_ops = hasattr(edit_w, "_history") and edit_w._history.has_page_ops()
            return bool(getattr(edit_w, "_user_pending", None) or has_page_ops)
        doc_states = getattr(edit_w, "_doc_states", None)
        if isinstance(doc_states, dict):
            for k, state in doc_states.items():
                if os.path.normcase(os.path.normpath(os.path.abspath(k))) == norm_p:
                    has_page_ops = any(act.get("kind") == "page_doc" for act in state.get("undo_stack", []))
                    return bool(_has_dirty_user_pending(state.get("pending", [])) or has_page_ops)
        return False

    def _is_viewer_dirty(self, viewer) -> bool:
        if viewer is None:
            return False
        ps_map = getattr(self, "_pipeline_state", {})
        ps = ps_map.get(id(viewer)) if isinstance(ps_map, dict) else None
        if ps and ps.get("temp_path"):
            return True
        curr_p = viewer.current_path() if hasattr(viewer, "current_path") else ""
        orig_p = getattr(viewer, "_original_doc_path", "") or curr_p
        return bool(self._edit_has_unsaved_for_path(curr_p) or self._edit_has_unsaved_for_path(orig_p))

    def _sync_edit_dirty_indicator(self) -> None:
        if hasattr(self, "_tab_bar") and hasattr(self, "_viewers"):
            ps_map = getattr(self, "_pipeline_state", {})
            for idx, v in enumerate(self._viewers):
                curr_p = v.current_path() if hasattr(v, "current_path") else ""
                ps = ps_map.get(id(v)) if isinstance(ps_map, dict) else None
                disp_path = (ps.get("original_path") if ps else None) or getattr(v, "_original_doc_path", "") or curr_p
                if not disp_path:
                    continue
                base_name = os.path.basename(disp_path)
                dirty = self._is_viewer_dirty(v)
                self._tab_bar.setTabText(idx, f"* {base_name}" if dirty else base_name)
                self._tab_bar.setTabToolTip(idx, f"{disp_path} (unsaved changes)" if dirty else disp_path)

        active_v = getattr(self, "_viewer", None)
        active_dirty = False
        active_name = ""
        if active_v and active_v.current_path():
            ps_map = getattr(self, "_pipeline_state", {})
            ps = ps_map.get(id(active_v)) if isinstance(ps_map, dict) else None
            disp_path = (ps.get("original_path") if ps else None) or getattr(active_v, "_original_doc_path", "") or active_v.current_path()
            active_name = os.path.basename(disp_path)
            active_dirty = self._is_viewer_dirty(active_v)
        else:
            edit_idx = self._edit_tool_idx() if hasattr(self, "_edit_tool_idx") else -1
            if edit_idx >= 0 and self._current_tool == edit_idx:
                edit_w: Any = self.stack.widget(edit_idx)
                ep = getattr(edit_w, "_doc_path", None) if edit_w and not getattr(edit_w, "_is_lazy_placeholder", False) else None
                if ep:
                    out_p = edit_w._drop_out.path() if hasattr(edit_w, "_drop_out") else ep
                    active_name = os.path.basename(out_p or ep)
                    has_page_ops = hasattr(edit_w, "_history") and edit_w._history.has_page_ops()
                    active_dirty = bool(getattr(edit_w, "_user_pending", None) or has_page_ops)

        if hasattr(self, "setWindowTitle"):
            if active_name:
                self.setWindowTitle(f"MrCoopersPDF - {'* ' if active_dirty else ''}{active_name}")
            else:
                self.setWindowTitle("MrCoopersPDF")
        self._update_breadcrumb()

    def _handle_global_reset(self) -> None:
        """Reset the active PDF (deleting all added text, drawings, and edits) without confirmation, undoable via Ctrl+Z."""
        edit_idx = self._edit_tool_idx() if hasattr(self, "_edit_tool_idx") else -1
        if self._current_tool == edit_idx and edit_idx >= 0:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            reset_fn = getattr(edit_w, "reset_pdf", None)
            if callable(reset_fn):
                reset_fn()
                self._update_undo_redo_buttons()
                self._sync_edit_dirty_indicator()
                return
        viewer = getattr(self, "_viewer", None)
        if viewer:
            reset_fn = getattr(viewer, "reset_pdf", None)
            if callable(reset_fn):
                reset_fn()
                self._update_undo_redo_buttons()
                self._sync_edit_dirty_indicator()

    def _zoom_in_current(self):
        pres = getattr(self, "_presentation", None)
        if pres is not None and isValid(pres) and pres.isVisible():
            return
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            canvas = getattr(edit_w, "_canvas", None)
            if canvas is not None:
                if getattr(canvas, "_selected_overlay_idx", -1) >= 0:
                    scale_fn = getattr(canvas, "scale_selected_overlay", None)
                    if callable(scale_fn):
                        scale_fn(1.10)
                        return
                zoom_in_fn = getattr(canvas, "zoom_in", None)
                if callable(zoom_in_fn):
                    zoom_in_fn()
                    return
        if self._viewer:
            canvas = getattr(self._viewer, "_canvas", None)
            if canvas is not None and hasattr(canvas, "zoom_in"):
                canvas.zoom_in()

    def _zoom_out_current(self):
        pres = getattr(self, "_presentation", None)
        if pres is not None and isValid(pres) and pres.isVisible():
            return
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            canvas = getattr(edit_w, "_canvas", None)
            if canvas is not None:
                if getattr(canvas, "_selected_overlay_idx", -1) >= 0:
                    scale_fn = getattr(canvas, "scale_selected_overlay", None)
                    if callable(scale_fn):
                        scale_fn(0.90)
                        return
                zoom_out_fn = getattr(canvas, "zoom_out", None)
                if callable(zoom_out_fn):
                    zoom_out_fn()
                    return
        if self._viewer:
            canvas = getattr(self._viewer, "_canvas", None)
            if canvas is not None and hasattr(canvas, "zoom_out"):
                canvas.zoom_out()

    def _zoom_reset_current(self):
        pres = getattr(self, "_presentation", None)
        if pres is not None and isValid(pres) and pres.isVisible():
            return
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            canvas = getattr(edit_w, "_canvas", None)
            if canvas is not None:
                reset_fn = getattr(canvas, "zoom_reset", None)
                if callable(reset_fn):
                    reset_fn()
                    return
        if self._viewer:
            canvas = getattr(self._viewer, "_canvas", None)
            if canvas is not None and hasattr(canvas, "zoom_reset"):
                canvas.zoom_reset()

    def _toggle_pages_sidebar(self):
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            toggle_fn = getattr(edit_w, "toggle_pages_sidebar", None)
            if callable(toggle_fn):
                toggle_fn()
                return
        viewer = self._viewer
        if viewer:
            viewer._toggle_pages_sidebar()
            if self.sender() is getattr(self, "_toc_top_btn", None) and not viewer._pages_sidebar_collapsed:
                if viewer._toc_tree.topLevelItemCount() > 0:
                    viewer._sidebar_tabs.setCurrentIndex(viewer._toc_tab_idx)

    def _toggle_right_pane(self):
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            toggle_fn = getattr(edit_w, "toggle_controls", None)
            if callable(toggle_fn):
                toggle_fn()
            return
        if self._right_tool_container.isVisible():
            self._saved_right_width = max(260, self._right_tool_container.width())
            self._right_tool_container.setVisible(False)
            total = self._splitter.width()
            self._splitter.setSizes([total, 0])
        else:
            self._right_tool_container.setVisible(True)
            total = self._splitter.width()
            tool_w = max(280, getattr(self, "_saved_right_width", 380))
            self._splitter.setSizes([max(260, total - tool_w), tool_w])

    def _update_breadcrumb(self):
        full_path = ""
        is_dirty = False
        viewer = self._viewer
        if viewer and viewer.current_path():
            ps_map = getattr(self, "_pipeline_state", {})
            ps = ps_map.get(id(viewer)) if isinstance(ps_map, dict) else None
            if ps and ps.get("original_path"):
                raw_path = ps["original_path"]
                is_dirty = bool(ps.get("temp_path"))
            else:
                raw_path = getattr(viewer, "_original_doc_path", "") or viewer.current_path()
            full_path = os.path.normpath(raw_path) if raw_path else ""
            if self._is_viewer_dirty(viewer):
                is_dirty = True

        edit_idx = self._edit_tool_idx() if hasattr(self, "_edit_tool_idx") else -1
        if getattr(self, "_current_tool", -1) == edit_idx and edit_idx >= 0:
            edit_w: Any = self.stack.widget(edit_idx)
            if edit_w and not getattr(edit_w, "_is_lazy_placeholder", False):
                edit_path = getattr(edit_w, "_doc_path", None)
                out_path = edit_w._drop_out.path() if hasattr(edit_w, "_drop_out") else ""
                disp_p = out_path or edit_path
                if disp_p:
                    full_path = os.path.normpath(disp_p)
                    has_page_ops = hasattr(edit_w, "_history") and edit_w._history.has_page_ops()
                    is_dirty = is_dirty or bool(getattr(edit_w, "_user_pending", None) or has_page_ops)

        prefix = "* " if is_dirty else ""
        if getattr(self, "_current_tool", -1) >= 0 and self._current_tool < len(NAV_ITEMS):
            tool_name = NAV_ITEMS[self._current_tool][0]
            if full_path:
                self._breadcrumb.setText(f"{prefix}{full_path}  >  {tool_name}")
            else:
                self._breadcrumb.setText(f"{prefix}{tool_name}")
        elif full_path:
            self._breadcrumb.setText(f"{prefix}{full_path}")
        else:
            self._breadcrumb.setText("")

        if hasattr(self._breadcrumb, "setCopyText"):
            self._breadcrumb.setCopyText(full_path)
        self._breadcrumb.setToolTip(f"{full_path}\n(Click to copy path)" if full_path else "")

    def _update_undo_redo_buttons(self):
        if not hasattr(self, "_undo_top_btn") or not hasattr(self, "_redo_top_btn"):
            return
        edit_idx = self._edit_tool_idx()
        crop_idx = self._crop_tool_idx()
        page_numbers_idx = self._page_numbers_tool_idx()
        viewer = self._viewer

        if self._current_tool == edit_idx:
            self._undo_top_btn.setVisible(True)
            self._redo_top_btn.setVisible(True)
            edit_w: Any = self._get_or_create_tool(edit_idx)
            can_u = edit_w.can_undo() if (edit_w and hasattr(edit_w, "can_undo")) else bool(getattr(edit_w, "_user_pending", None))
            can_r = edit_w.can_redo() if (edit_w and hasattr(edit_w, "can_redo")) else bool(getattr(edit_w, "_redo_stack", None))
            self._undo_top_btn.setEnabled(can_u)
            self._redo_top_btn.setEnabled(can_r)
        elif self._current_tool in (crop_idx, page_numbers_idx):
            self._undo_top_btn.setVisible(True)
            self._redo_top_btn.setVisible(True)
            tool_w: Any = self._get_or_create_tool(self._current_tool)
            btn_u = getattr(tool_w, "btn_undo", None)
            btn_r = getattr(tool_w, "btn_redo", None)
            self._undo_top_btn.setEnabled(btn_u.isEnabled() if btn_u else False)
            self._redo_top_btn.setEnabled(btn_r.isEnabled() if btn_r else False)
        elif viewer and (viewer.can_undo() or viewer.can_redo() or getattr(self, "_current_tool", -1) == -1):
            self._undo_top_btn.setVisible(True)
            self._redo_top_btn.setVisible(True)
            self._undo_top_btn.setEnabled(viewer.can_undo())
            self._redo_top_btn.setEnabled(viewer.can_redo())
        else:
            self._undo_top_btn.setVisible(False)
            self._redo_top_btn.setVisible(False)

    def _handle_global_select_all(self):
        focus_w = self.focusWidget()
        if isinstance(focus_w, (QLineEdit, QTextEdit, QPlainTextEdit)):
            focus_w.selectAll()
            return
        edit_idx = self._edit_tool_idx()
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            canvas = getattr(edit_w, "_canvas", None)
            if canvas is not None:
                inline_edit = getattr(canvas, "_inline_edit", None)
                if inline_edit and inline_edit.isVisible():
                    inline_edit.selectAll()
                    return
        if self._viewer:
            self._viewer._select_all_text()

    def _setup_zoom_bar(self, active: bool, canvas=None):
        self._zoom_widget.setVisible(active)
        import warnings
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)
            for btn in (self._zm_btn, self._zp_btn, self._z0_btn):
                try:
                    btn.clicked.disconnect()
                except (RuntimeError, TypeError):
                    pass
        if canvas is None and hasattr(self, "_edit_tool_idx"):
            edit_idx = self._edit_tool_idx()
            if edit_idx >= 0 and self._current_tool == edit_idx:
                edit_w: Any = self._get_or_create_tool(edit_idx)
                canvas = getattr(edit_w, '_canvas', None)
        viewer = self._viewer
        if canvas is None and viewer:
            canvas = getattr(viewer, '_canvas', None)
        if canvas is None:
            return
        if active:
            self._zm_btn.clicked.connect(lambda: canvas.zoom_out())
            self._zp_btn.clicked.connect(lambda: canvas.zoom_in())
            self._z0_btn.clicked.connect(lambda: canvas.zoom_reset())
            canvas.zoom_changed.connect(lambda pct: self._lbl_zoom.setText(f"{pct}%"))
            self._lbl_zoom.setText(f"{round(canvas._zoom_factor * 100)}%")

    def _open_pdf(self):
        paths, _ = QFileDialog.getOpenFileNames(
            self,
            t("btn.open_pdf"),
            DESKTOP,
            OPEN_ALL_FILES_FILTER,
        )
        for path in paths:
            self._load_and_track(path)

    def _load_and_track(self, path: str):
        from app.window_tabs import WindowTabsMixin
        return WindowTabsMixin._load_and_track(cast(Any, self), path)

    def _on_second_instance(self, paths: list):
        _wlog = logging.getLogger(__name__)
        for path in paths:
            if isinstance(path, str) and os.path.isfile(path):
                try:
                    self._load_and_track(path)
                except Exception as exc:
                    _wlog.warning("second instance: failed to load %s: %s", path, exc)
        if self.isMinimized():
            self.showNormal()
        self.raise_()
        self.activateWindow()

    def _on_status(self, msg: str):
        self._sb.showMessage(msg)

    def _set_status(self, msg: str):
        self._sb.showMessage(msg)

    def _set_color_status(self, msg: str, rgb) -> None:
        """Status message with a swatch of the actual color.

        QStatusBar.showMessage only draws plain text, so the message is shown through a small widget
        (swatch + text). Qt hides such widgets whenever a normal message is shown, so the next
        _set_status() call replaces it as usual.
        """
        try:
            r, g, b = (max(0, min(255, int(float(x) * 255))) for x in tuple(rgb)[:3])
        except Exception:
            self._set_status(msg)
            return

        sb = self._sb
        box = getattr(self, "_sb_color_box", None)
        if box is None or not isValid(box):
            box = QWidget()
            box.setObjectName("sb_color_box")
            box.setStyleSheet("#sb_color_box { background: transparent; }")
            lay = QHBoxLayout(box)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(8)
            swatch = QLabel()
            swatch.setFixedSize(18, 12)
            text = QLabel()
            lay.addWidget(swatch)
            lay.addWidget(text)
            sb.addWidget(box)
            self._sb_color_box = box
            self._sb_color_swatch = swatch
            self._sb_color_text = text
            self._sb_color_busy = False

            def _on_message_changed(shown: str) -> None:
                if not shown and not self._sb_color_busy and isValid(box):
                    box.hide()

            sb.messageChanged.connect(_on_message_changed)

        dark = getattr(self, "_dark_mode", True)
        self._sb_color_swatch.setStyleSheet(
            f"background: rgb({r},{g},{b}); border: 1px solid #8A8A8A; border-radius: 3px;"
        )
        self._sb_color_text.setStyleSheet(
            f"background: transparent; border: none; padding: 0; font-size: 9.5pt; "
            f"color: {TEXT_SEC if dark else _LQ};"
        )
        self._sb_color_text.setText(msg)

        self._sb_color_busy = True
        try:
            sb.clearMessage()
        finally:
            self._sb_color_busy = False
        box.show()

    def dragEnterEvent(self, e):
        if not e.mimeData().hasUrls():
            return
        for url in e.mimeData().urls():
            local = url.toLocalFile()
            if not local:
                continue
            if os.path.isfile(local) or os.path.isdir(local):
                e.acceptProposedAction()
                return

    def dropEvent(self, e):
        for url in e.mimeData().urls():
            path = url.toLocalFile()
            if not path:
                scheme = url.scheme().lower() if url.isValid() else ""
                if scheme in ("http", "https", "ftp"):
                    QMessageBox.warning(self, t("msg.warning"), t("viewer.drop_url_not_supported"))
                    return
                continue
            if os.path.isdir(path):
                try:
                    entries = os.listdir(path)
                except OSError:
                    entries = []
                valid_files = sorted(os.path.join(path, f) for f in entries if os.path.isfile(os.path.join(path, f)))
                if len(valid_files) > 20:
                    reply = QMessageBox.question(
                        self,
                        t("msg.confirm"),
                        t("viewer.drop_many_pdfs_confirm", count=len(valid_files)),
                        QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                        QMessageBox.StandardButton.No,
                    )
                    if reply != QMessageBox.StandardButton.Yes:
                        continue
                for fpath in valid_files:
                    self._load_and_track(fpath)
                continue
            if os.path.isfile(path):
                self._load_and_track(path)

    def _toggle_night_mode_top(self):
        viewer = self._viewer
        if viewer:
            active = self._night_top_btn.isChecked()
            canvas = getattr(viewer, "_canvas", None)
            if canvas:
                canvas.set_night_mode(active)
            bar_color = TEXT_PRI if self._dark_mode else _LP
            self._night_top_btn.setIcon(svg_icon(SVG_SUN if active else SVG_MOON, color=ACCENT if active else bar_color, size=15))

    def _refresh_viewer_top_buttons(self):
        try:
            v = self._viewer
            if v:
                self._toc_top_btn.setVisible(v._toc_tree.topLevelItemCount() > 0)
                canvas = getattr(v, "_canvas", None)
                is_night = bool(getattr(canvas, "_night_mode", False))
                self._night_top_btn.setChecked(is_night)
                bar_color = TEXT_PRI if self._dark_mode else _LP
                self._night_top_btn.setIcon(svg_icon(SVG_SUN if is_night else SVG_MOON, color=ACCENT if is_night else bar_color, size=15))
            else:
                self._toc_top_btn.setVisible(False)
                self._night_top_btn.setChecked(False)
        except Exception:
            self._toc_top_btn.setVisible(False)
            self._night_top_btn.setChecked(False)

    def _toggle_fullscreen(self):
        self._fullscreen = not self._fullscreen
        body_h = getattr(self, "_body_layout", None)
        if self._fullscreen:
            self._workspace_bar.setVisible(False)
            self._sidebar.setVisible(False)
            self._sb.setVisible(False)
            self._tab_bar.setVisible(False)
            if hasattr(self, "_tab_bar_container"):
                self._tab_bar_container.setVisible(False)
            if hasattr(self, "_vertical_tabs"):
                self._vertical_tabs.setVisible(False)
            if body_h is not None:
                body_h.setContentsMargins(0, 0, 0, 0)
            self.showFullScreen()
        else:
            self._workspace_bar.setVisible(True)
            if not self._sidebar_collapsed:
                self._sidebar.setVisible(True)
            self._sb.setVisible(True)
            self._update_tab_bar_visibility()
            if body_h is not None:
                body_h.setContentsMargins(10, 10, 10, 0)
            self.showMaximized()
        self._relayout_viewer()
        QTimer.singleShot(50, self._relayout_viewer)

    def _toggle_presentation(self):
        """Alt+1: close the running presentation if there is one, otherwise start one."""
        _plog = logging.getLogger("presentation.debug")
        pres = getattr(self, "_presentation", None)
        running = pres is not None and isValid(pres) and pres.isVisible()
        _plog.info("[PRES] _toggle_presentation: running=%s pres=%s", running, type(pres).__name__ if pres is not None else None)
        if running:
            try:
                pres.close()
            except Exception:
                _plog.exception("[PRES] closing presentation via toggle failed")
            return
        self._start_presentation()

    def _start_presentation(self):
        _plog = logging.getLogger("presentation.debug")
        _plog.info("[PRES] _start_presentation called; split_active=%s current_tool=%s",
                   getattr(self, "_split_active", False), getattr(self, "_current_tool", None))
        if getattr(self, "_split_active", False):
            v_left = getattr(self, "_left_viewer", None)
            if v_left is None and hasattr(self, "_viewer_stack"):
                w = self._viewer_stack.currentWidget()
                if isinstance(w, PdfViewerPanel):
                    v_left = w
            v_right = getattr(self, "_right_viewer", None) or getattr(self, "_secondary_viewer", None)

            if v_left is not None and v_right is not None and v_left is not v_right:
                try:
                    split_pres = SplitPresentationWidget(
                        v_left, v_right, dark_mode=self._dark_mode, parent=self
                    )
                    split_pres.destroyed.connect(
                        lambda _=None, w=split_pres: setattr(self, "_presentation", None) if getattr(self, "_presentation", None) is w else None
                    )
                    self._presentation = split_pres
                    self._presentation.show()
                    return
                except Exception as e:
                    show_error(self, e)
                    return

        edit_idx = self._edit_tool_idx()
        in_edit_mode = (self._current_tool == edit_idx)
        edit_w: Any = self._get_or_create_tool(edit_idx) if in_edit_mode else None
        _plog.info("[PRES] edit_idx=%s in_edit_mode=%s edit_w=%s doc_path=%r", edit_idx, in_edit_mode,
                   type(edit_w).__name__, getattr(edit_w, "_doc_path", None))

        viewer = self._viewer
        pres_path = ""
        pres_password = ""
        start_page = 0
        total_pages = 0
        temp_pres_path = ""

        if in_edit_mode and edit_w is not None and getattr(edit_w, "_doc_path", None):
            edit_canvas = getattr(edit_w, "_canvas", None)
            if edit_canvas is not None:
                if hasattr(edit_canvas, "_inline_edit") and edit_canvas._inline_edit.isVisible():
                    edit_canvas._commit_inline()

                pres_path = edit_w._doc_path
                pres_password = getattr(edit_w, "_pdf_password", "")
                total_pages = self._get_canvas_page_count(edit_canvas)
                sb_scroll = getattr(edit_w, "_canvas_scroll", None)
                sb = sb_scroll.verticalScrollBar() if sb_scroll else None
                start_page = edit_canvas.page_at_y(sb.value()) if total_pages > 0 and sb else 0

                user_pending = getattr(edit_w, "_user_pending", [])
                _plog.info("[PRES] user_pending count=%d (all pending=%d)", len(user_pending),
                           len(getattr(edit_w, "_pending", [])))
                for _i, _e in enumerate(user_pending):
                    _plog.info("[PRES]   pending[%d] type=%s page=%s point=%s rect=%s size=%s font=%r flags=%s "
                               "line_step=%s runs=%s text=%r keys=%s", _i, _e.get("type"), _e.get("page"),
                               _e.get("point"), _e.get("rect"), _e.get("size"), _e.get("font"), _e.get("flags"),
                               _e.get("line_step"), _e.get("runs"), _e.get("text"), sorted(_e.keys()))
                if user_pending and os.path.isfile(pres_path):
                    import fitz
                    from app.editor.apply_edits import apply_pending_edits

                    doc = None
                    try:
                        doc = fitz.open(pres_path)
                        if pres_password and doc.needs_pass:
                            doc.authenticate(pres_password)
                        pending_copy = [dict(e) for e in user_pending]
                        apply_pending_edits(doc, pending_copy)
                        fd, temp_pres_path = tempfile.mkstemp(prefix="MrCoopersPDF_pres_", suffix=".pdf")
                        os.close(fd)
                        doc.save(temp_pres_path, garbage=4, deflate=True)
                        pres_path = temp_pres_path
                        pres_password = ""
                        _plog.info("[PRES] temp copy with edits saved: %s (text on p%d: %r)", temp_pres_path,
                                   start_page, doc[min(start_page, len(doc) - 1)].get_text()[:200] if len(doc) else "")
                    except Exception:
                        _plog.exception("[PRES] applying pending edits to temp copy FAILED")
                        if temp_pres_path and os.path.isfile(temp_pres_path):
                            with contextlib.suppress(Exception):
                                os.unlink(temp_pres_path)
                        temp_pres_path = ""
                        pres_path = edit_w._doc_path
                    finally:
                        if doc is not None:
                            with contextlib.suppress(Exception):
                                doc.close()

        if not pres_path:
            if not viewer or not viewer._current_path:
                return
            canvas = getattr(viewer, "_canvas", None)
            if canvas is None:
                return
            sb_scroll = getattr(viewer, "_canvas_scroll", None)
            sb = sb_scroll.verticalScrollBar() if sb_scroll else None
            start_page = canvas.page_at_y(sb.value()) if canvas.page_count() > 0 and sb else 0
            total_pages = canvas.page_count()
            pres_path = viewer._current_path
            pres_password = getattr(viewer, "_pdf_password", "")
            edit_w = None

        _plog.info("[PRES] creating PresentationWidget path=%r start_page=%s total=%s edit_tab=%s",
                   pres_path, start_page, total_pages, type(edit_w).__name__ if edit_w is not None else None)
        try:
            pres = PresentationWidget(
                pres_path,
                pres_password,
                start_page,
                total_pages,
                dark_mode=self._dark_mode,
                viewer=viewer,
                edit_tab=edit_w,
                temp_source_path=temp_pres_path,
            )
        except Exception as e:
            if temp_pres_path and os.path.isfile(temp_pres_path):
                with contextlib.suppress(Exception):
                    os.unlink(temp_pres_path)
            show_error(self, e)
            return
        pres.destroyed.connect(lambda _=None, w=pres: setattr(self, "_presentation", None) if getattr(self, "_presentation", None) is w else None)
        self._presentation = pres
        self._presentation.show()

    def _toggle_sidebar(self):
        if not self._sidebar_collapsed and self._sidebar.width() > 60:
            self._sidebar_collapsed = False
            self._sidebar.setFixedWidth(52)
            self._brand_layout.setContentsMargins(0, 10, 0, 10)
            self._brand_layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self._brand_text_w.setVisible(False)
            self._brand_title.setVisible(False)
            self._brand_sub.setVisible(False)
            self._nav_search.setVisible(False)
            self._footer_w.setVisible(False)
            for r in range(self.nav.count()):
                it = self.nav.item(r)
                if it:
                    idx = it.data(Qt.ItemDataRole.UserRole)
                    if idx is not None and idx < 0:
                        it.setHidden(True)
            self._sidebar_toggle_btn.setIcon(self._workspace_bar._ico_bars)
            self.nav.updateGeometries()
            self.nav.viewport().update()
        elif not self._sidebar_collapsed:
            self._sidebar_collapsed = True
            self._sidebar.setVisible(False)
            self._sidebar_toggle_btn.setIcon(self._workspace_bar._ico_bars)
        else:
            self._sidebar_collapsed = False
            self._sidebar.setVisible(True)
            self._sidebar.setFixedWidth(228)
            self._brand_layout.setContentsMargins(12, 10, 10, 10)
            self._brand_layout.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter)
            self._brand_text_w.setVisible(True)
            self._brand_title.setVisible(True)
            self._brand_sub.setVisible(True)
            self._nav_search.setVisible(True)
            self._footer_w.setVisible(True)
            for r in range(self.nav.count()):
                it = self.nav.item(r)
                if it:
                    idx = it.data(Qt.ItemDataRole.UserRole)
                    if idx is not None and idx < 0:
                        it.setHidden(False)
            self._sidebar_toggle_btn.setIcon(self._workspace_bar._ico_bars)
            self.nav.updateGeometries()
            self.nav.viewport().update()
        QTimer.singleShot(50, self._relayout_viewer)

    def _relayout_viewer(self):
        for v in self._viewers:
            canvas = getattr(v, "_canvas", None)
            if canvas and getattr(canvas, "_doc", None):
                anchor = canvas._calc_anchor()
                canvas._layout_and_schedule(anchor=anchor)

        edit_idx = self._edit_tool_idx() if hasattr(self, "_edit_tool_idx") else -1
        if self._current_tool == edit_idx:
            edit_w: Any = self._get_or_create_tool(edit_idx)
            if edit_w and hasattr(edit_w, "_relayout_canvas"):
                edit_w._relayout_canvas()

    def _toggle_theme(self):
        self._dark_mode = not self._dark_mode
        self._apply_theme()
        from app.i18n import _update_config
        dark = self._dark_mode
        try:
            _update_config(lambda cfg: cfg.__setitem__("dark_mode", dark))
        except Exception:
            pass

    def _apply_theme(self):
        style = STYLE if self._dark_mode else STYLE_LIGHT
        nav_color = TEXT_SEC if self._dark_mode else _LQ
        self._qapp.setPalette(_make_palette(self._dark_mode))
        self._qapp.setStyleSheet(style)
        self._workspace_bar.update_theme(self._dark_mode, self._sidebar_collapsed)
        if hasattr(self, "_tab_bar") and hasattr(self._tab_bar, "update_theme"):
            self._tab_bar.update_theme(self._dark_mode)
        if hasattr(self, "_vertical_tabs"):
            self._vertical_tabs.update_theme(self._dark_mode)
            self._sb.set_pane_state(
                self._vertical_tabs_enabled and not self._vtab_pane_hidden, self._dark_mode
            )
        for r in range(self.nav.count()):
            it = self.nav.item(r)
            if it:
                tool_idx = it.data(Qt.ItemDataRole.UserRole)
                if tool_idx is not None and tool_idx >= 0:
                    _, icon_name, _ = _NAV_KEYS[tool_idx]
                    it.setIcon(svg_for_name(icon_name, color=nav_color, size=20))
                else:
                    it.setForeground(QColor(nav_color))
        self.nav.viewport().update()
        for v in self._viewers:
            v.update_theme(self._dark_mode)
        for i in range(self.stack.count()):
            w = self.stack.widget(i)
            if w and not getattr(w, "_is_lazy_placeholder", False):
                fn = getattr(w, "update_theme", None)
                if callable(fn):
                    fn(self._dark_mode)
                for cls in (DropFileEdit, MultiDropWidget):
                    for child in w.findChildren(cls):
                        child_fn = getattr(child, "update_theme", None)
                        if callable(child_fn):
                            with contextlib.suppress(RuntimeError):
                                child_fn(self._dark_mode)
        pres = getattr(self, "_presentation", None)
        if pres is not None and isValid(pres):
            pres.update_theme(self._dark_mode)
        html_dlg = getattr(self, "_html_studio_dlg", None)
        if html_dlg is not None and isValid(html_dlg):
            html_dlg.update_theme(self._dark_mode)

    def _on_global_paste(self, force: bool = False):
        """Ctrl+V: paste a clipboard image / text onto the PDF; from the Viewer this jumps into Edit mode first."""
        from PySide6.QtWidgets import QAbstractSpinBox, QComboBox, QLineEdit, QPlainTextEdit, QTextEdit
        from app.editor.tab_actions_paste import pdbg
        fw = QApplication.focusWidget()
        edit_idx = self._edit_tool_idx()
        pdbg(f"Ctrl+V: focus={type(fw).__name__}, tool={self._current_tool} (edit={edit_idx}), force={force}")
        if not force and isinstance(fw, (QLineEdit, QTextEdit, QPlainTextEdit, QAbstractSpinBox)):
            pdbg("ignored: a text field has focus (normal text paste)")
            return
        if isinstance(fw, QComboBox) and fw.isEditable():
            pdbg("ignored: editable combo box has focus")
            return
        viewer = getattr(self, "_viewer", None)
        if self._current_tool not in (-1, edit_idx):
            pdbg("ignored: another tool is active")
            return

        from app.viewer.panel_page_ops import has_cut_pages
        from app.editor.clipboard_image import clipboard_has_image
        if self._current_tool == -1 and has_cut_pages() and not clipboard_has_image():
            if viewer and viewer.current_path() and hasattr(viewer, "_paste_pages"):
                pages = viewer._thumbnails.selected_pages() if hasattr(viewer, "_thumbnails") else [0]
                viewer._paste_pages(pages)
            return

        cb = QApplication.clipboard()
        md = cb.mimeData() if cb is not None else None
        if md is None:
            return
        if not (clipboard_has_image() or (md.hasText() and md.text().strip())):
            pdbg(f"ignored: clipboard has no image/text (formats={list(md.formats())})")
            return
        if self._current_tool == -1:
            if not (viewer and viewer.current_path()):
                pdbg("ignored: no PDF open")
                return
            self._open_tool_by_name(t("nav.edit"))
            self._paste_opened_edit = True
            QApplication.processEvents()
        edit_w: Any = self._get_or_create_tool(edit_idx)
        if edit_w is not None and hasattr(edit_w, "paste_from_clipboard"):
            came_from_viewer = self._current_tool == edit_idx and getattr(self, "_paste_opened_edit", False)
            if hasattr(edit_w, "set_options_pane_visible") and came_from_viewer:
                edit_w.set_options_pane_visible(False)
            self._paste_opened_edit = False
            edit_w.paste_from_clipboard()

