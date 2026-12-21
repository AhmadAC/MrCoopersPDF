
# app/editor/tab_ui.py
"""MrCoopersPDF – tab_ui: UI builder and styling manager for TabEditar with Fill & Sign check/cross tools, highlight opacity persistence, and text effects using SVG icons."""

import json
import os
import fitz

from PySide6.QtCore import Qt, QSize
from PySide6.QtWidgets import (
    QCheckBox, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QScrollArea, QFrame, QStackedWidget, QGroupBox,
    QSizePolicy, QListWidget, QTableWidget, QHeaderView,
    QTextEdit, QApplication, QSlider, QGridLayout,
    QSplitter, QTabWidget, QTreeWidget,
)

from app.constants import ACCENT, TEXT_PRI, TEXT_SEC, DESKTOP, BG_INNER, _LN, _LP, _LQ
from app.styles import _CHECK_SVG_PATH
from app.utils import (
    ToolHeader, ActionBar, info_lbl, svg_for_name, svg_icon,
    get_system_font_families, is_dark,
    SVG_BOLD, SVG_CHECK, SVG_CLOSE, SVG_COPY, SVG_EDIT, SVG_ERASER,
    SVG_HIGHLIGHTER, SVG_ITALIC, SVG_PASTE, SVG_PLUS, SVG_ROTATE_LEFT, SVG_ROTATE_RIGHT,
    SVG_CHEVRON_LEFT, SVG_CHEVRON_RIGHT, SVG_SIGNATURE, SVG_TRASH,
)
from app.i18n import t, get_saved_signature, get_highlight_opacity, _CONFIG_PATH
from app.widgets import DropFileEdit, ColorPickerButton, FocusSpinBox, FocusComboBox
from app.editor.canvas import PdfEditCanvas
from app.editor.dialogs import load_signature_pixmap
from app.editor.tab_constants import (
    _MODE_KEYS, _MODE_TEXT,
)
from app.viewer.thumbnails import ThumbnailPanel, DEFAULT_THUMB_WIDTH


def _delete_selection_helper(tab):
    if hasattr(tab, "_canvas") and tab._canvas._selected_overlay_idx >= 0:
        tab._canvas.delete_selected_overlay()
        return
    page_idx = getattr(tab, "_last_selected_page", -1)
    rect = getattr(tab, "_last_selected_rect", None)
    if page_idx < 0 or rect is None:
        return
    old_txt = tab._sel_result.toPlainText().strip() if hasattr(tab, "_sel_result") else ""
    edit = {
        "type": "text_edit",
        "page": page_idx,
        "bbox": [rect.x0, rect.y0, rect.x1, rect.y1],
        "old_text": old_txt,
        "new_text": "",
        "size": max(8.0, rect.height * 0.8),
        "font_size": max(8.0, rect.height * 0.8),
        "color": (0, 0, 0),
        "font": "Helvetica",
        "flags": 0,
        "origin": [rect.x0, rect.y1],
        "_existing": True,
        "_orig_rect": [rect.x0, rect.y0, rect.x1, rect.y1],
    }
    tab._add(edit)
    if hasattr(tab._canvas, "_active_sel_rect"):
        tab._canvas._active_sel_rect = None
    tab._last_selected_rect = None
    if hasattr(tab, "_sel_result"):
        tab._sel_result.setPlainText("")
    tab._canvas.update()
    tab._status("Selected element deleted (Ctrl+Z to undo)")


def _edit_selection_helper(tab):
    page_idx = getattr(tab, "_last_selected_page", -1)
    rect = getattr(tab, "_last_selected_rect", None)
    if page_idx < 0 or rect is None:
        if hasattr(tab, "_canvas") and tab._canvas._selected_overlay_idx >= 0:
            ov = tab._canvas._overlays[tab._canvas._selected_overlay_idx]
            if ov.get("type") in ("text", "text_edit"):
                span = {
                    "text": ov.get("new_text", ov.get("text", "")),
                    "bbox": ov.get("bbox", [ov.get("rect").x0, ov.get("rect").y0, ov.get("rect").x1, ov.get("rect").y1] if "rect" in ov else [0, 0, 0, 0]),
                    "size": float(ov.get("font_size", ov.get("size", 12))),
                    "font": ov.get("font", "Helvetica"),
                    "color": ov.get("color", 0),
                    "flags": int(ov.get("flags", 0) or 0),
                }
                tab._canvas.begin_inline_text_edit(span, ov.get("page", 0))
        return
    center = fitz.Point((rect.x0 + rect.x1) / 2.0, (rect.y0 + rect.y1) / 2.0)
    hit = tab._canvas.get_span_at(page_idx, center, max_dist=12.0)
    if hit:
        tab._canvas.begin_inline_text_edit(hit, page_idx)
    else:
        txt = tab._sel_result.toPlainText() if hasattr(tab, "_sel_result") else ""
        span = {
            "text": txt,
            "bbox": [rect.x0, rect.y0, rect.x1, rect.y1],
            "size": max(8.0, rect.height * 0.8),
            "font": "Helvetica",
            "color": 0,
            "flags": 0,
            "origin": [rect.x0, rect.y1],
        }
        tab._canvas.begin_inline_text_edit(span, page_idx)


def _apply_text_edit_from_selection_helper(tab):
    page_idx = getattr(tab, "_last_selected_page", -1)
    rect = getattr(tab, "_last_selected_rect", None)
    new_txt = tab._sel_result.toPlainText() if hasattr(tab, "_sel_result") else ""
    if page_idx < 0 or rect is None:
        if hasattr(tab, "_canvas") and tab._canvas._selected_overlay_idx >= 0:
            ov = tab._canvas._overlays[tab._canvas._selected_overlay_idx]
            if ov.get("type") in ("text", "text_edit"):
                ov["new_text"] = new_txt
                ov["text"] = new_txt
                tab._canvas.overlay_changed.emit()
                tab._canvas.update()
                tab._status("Updated text applied (Ctrl+Z to undo)")
        return
    old_txt = getattr(tab, "_last_selected_original_text", "")
    edit = {
        "type": "text_edit",
        "page": page_idx,
        "bbox": [rect.x0, rect.y0, rect.x1, rect.y1],
        "old_text": old_txt,
        "new_text": new_txt,
        "size": max(8.0, rect.height * 0.8),
        "font_size": max(8.0, rect.height * 0.8),
        "color": (0, 0, 0),
        "font": "Helvetica",
        "flags": 0,
        "origin": [rect.x0, rect.y1],
        "_existing": True,
        "_orig_rect": [rect.x0, rect.y0, rect.x1, rect.y1],
    }
    tab._add(edit)
    if hasattr(tab._canvas, "_active_sel_rect"):
        tab._canvas._active_sel_rect = None
    tab._last_selected_rect = None
    tab._canvas.update()
    tab._status("Edited text applied (Ctrl+Z to undo)")


def _redact_selection_helper(tab):
    page_idx = getattr(tab, "_last_selected_page", -1)
    rect = getattr(tab, "_last_selected_rect", None)
    if page_idx < 0 or rect is None:
        return
    tab._add({
        "type": "redact",
        "page": page_idx,
        "rect": rect,
        "fill": (0, 0, 0),
    })
    if hasattr(tab._canvas, "_active_sel_rect"):
        tab._canvas._active_sel_rect = None
    tab._last_selected_rect = None
    if hasattr(tab, "_sel_result"):
        tab._sel_result.setPlainText("")
    tab._canvas.update()
    tab._status("Selection redacted (Ctrl+Z to undo)")


def setup_editor_ui(tab) -> None:
    """Build and attach all UI components to the TabEditar facade instance."""
    tab.setObjectName("content_area")
    root = QVBoxLayout(tab)
    root.setContentsMargins(0, 0, 0, 0)
    root.setSpacing(0)

    if not hasattr(tab, "_delete_selection"):
        tab._delete_selection = lambda: _delete_selection_helper(tab)
    if not hasattr(tab, "_edit_selection"):
        tab._edit_selection = lambda: _edit_selection_helper(tab)
    if not hasattr(tab, "_apply_text_edit_from_selection"):
        tab._apply_text_edit_from_selection = lambda: _apply_text_edit_from_selection_helper(tab)
    if not hasattr(tab, "_redact_selection"):
        tab._redact_selection = lambda: _redact_selection_helper(tab)

    body = QWidget()
    body_h = QHBoxLayout(body)
    body_h.setContentsMargins(0, 0, 0, 0)
    body_h.setSpacing(0)

    # Canvas Scroll Area
    tab._canvas = PdfEditCanvas()
    canvas_scroll = QScrollArea()
    canvas_scroll.setFrameShape(QFrame.Shape.NoFrame)
    canvas_scroll.setWidgetResizable(False)
    canvas_scroll.setAlignment(Qt.AlignmentFlag.AlignHCenter | Qt.AlignmentFlag.AlignTop)
    canvas_scroll.setStyleSheet(f"QScrollArea {{ background: {BG_INNER}; }}")
    canvas_scroll.setWidget(tab._canvas)
    canvas_scroll.setMinimumWidth(150)
    canvas_scroll.viewport().installEventFilter(tab)
    canvas_scroll.verticalScrollBar().valueChanged.connect(tab._on_canvas_scroll)
    canvas_scroll.horizontalScrollBar().valueChanged.connect(tab._on_canvas_scroll)
    tab._canvas_scroll = canvas_scroll

    # Left Sidebar: TOC tree & Thumbnails
    tab._toc_tree = QTreeWidget()
    tab._toc_tree.setObjectName("toc_tree")
    tab._toc_tree.setHeaderHidden(True)
    tab._toc_tree.setMinimumWidth(70)
    tab._toc_tree.itemClicked.connect(tab._on_toc_clicked)

    tab._thumbnails = ThumbnailPanel(tab)
    tab._thumbnails.page_requested.connect(tab._scroll_to)
    tab._thumbnails.action_requested.connect(tab._on_thumbnail_action)
    tab._thumbnails.viewport_scroll_requested.connect(tab._on_thumbnail_viewport_scroll)

    tab._sidebar_tabs = QTabWidget()
    tab._sidebar_tabs.setObjectName("viewer_sidebar_tabs")
    tab._sidebar_tabs.setDocumentMode(True)
    tab._sidebar_tabs.setMinimumWidth(70)
    tab._toc_tab_idx = tab._sidebar_tabs.addTab(tab._toc_tree, t("viewer.sidebar.contents"))
    tab._pages_tab_idx = tab._sidebar_tabs.addTab(tab._thumbnails, t("viewer.sidebar.pages"))

    tab._sidebar_panel = QWidget()
    tab._sidebar_panel.setObjectName("viewer_left_sidebar")
    sp_lay = QVBoxLayout(tab._sidebar_panel)
    sp_lay.setContentsMargins(0, 0, 0, 0)
    sp_lay.setSpacing(0)
    sp_lay.addWidget(tab._sidebar_tabs, 1)

    initial_open = True
    saved_w = 220
    try:
        if os.path.isfile(_CONFIG_PATH):
            with open(_CONFIG_PATH, "r", encoding="utf-8") as _f:
                cfg = json.load(_f)
                initial_open = bool(cfg.get("pages_sidebar_open", True))
                val = cfg.get("sidebar_panel_width")
                if val is not None:
                    saved_w = max(70, min(600, int(val)))
                else:
                    scale = getattr(ThumbnailPanel, "_thumb_scale_pref", 1.0) or 1.0
                    saved_w = int(DEFAULT_THUMB_WIDTH * scale) + 40
    except Exception:
        pass

    tab._pages_sidebar_collapsed = not initial_open
    tab._saved_sidebar_width = saved_w

    tab._edit_splitter = QSplitter(Qt.Orientation.Horizontal)
    tab._edit_splitter.addWidget(tab._sidebar_panel)
    tab._edit_splitter.addWidget(canvas_scroll)
    tab._edit_splitter.setStretchFactor(0, 0)
    tab._edit_splitter.setStretchFactor(1, 1)
    if initial_open:
        tab._edit_splitter.setSizes([tab._saved_sidebar_width, 500])
        tab._sidebar_panel.setVisible(True)
    else:
        tab._edit_splitter.setSizes([0, 500])
        tab._sidebar_panel.setVisible(False)
    tab._edit_splitter.setCollapsible(0, True)
    tab._edit_splitter.setCollapsible(1, False)
    tab._edit_splitter.splitterMoved.connect(tab._on_edit_splitter_moved)

    handle = tab._edit_splitter.handle(1)
    if handle:
        handle.installEventFilter(tab)

    body_h.addWidget(tab._edit_splitter, 1)

    # Control Sidebar (Right window)
    ctrl_inner = QWidget()
    ctrl_inner.setObjectName("scroll_inner")
    ctrl_inner.setMinimumWidth(260)
    ctrl_inner.setMaximumWidth(400)
    cv = QVBoxLayout(ctrl_inner)
    cv.setContentsMargins(10, 10, 10, 10)
    cv.setSpacing(8)

    cv.addWidget(ToolHeader("fa5s.edit", t("edit.title"), t("edit.subtitle")))

    # 1. PDF File Group
    tab._grp_file = QGroupBox(t("edit.pdf_file"))
    gf = QVBoxLayout(tab._grp_file)
    gf.setSpacing(4)
    tab._drop_in = DropFileEdit()
    try:
        tab._drop_in.btn.clicked.disconnect()
    except RuntimeError:
        pass
    tab._drop_in.btn.clicked.connect(tab._pick_pdf)
    tab._drop_in.path_changed.connect(tab._load_pdf)
    tab._drop_in._clr.clicked.connect(tab._close_pdf)
    tab._lbl_info = info_lbl()
    gf.addWidget(tab._drop_in)
    gf.addWidget(tab._lbl_info)
    cv.addWidget(tab._grp_file)

    # 2. Page Navigation Group
    grp_page = QGroupBox(t("edit.page"))
    gp = QHBoxLayout(grp_page)
    gp.setSpacing(6)
    tab._btn_prev = QPushButton()
    tab._btn_prev.setIcon(svg_icon(SVG_CHEVRON_LEFT, color=TEXT_PRI, size=14))
    tab._btn_prev.setIconSize(QSize(14, 14))
    tab._btn_prev.setFixedSize(28, 28)
    tab._btn_prev.setObjectName("viewer_nav_btn")
    tab._btn_prev.setToolTip(t("nav.prev_page"))
    tab._btn_prev.setAccessibleName(t("nav.prev_page"))
    tab._btn_prev.clicked.connect(tab._prev_page)

    tab._lbl_page = QLabel("---")
    tab._lbl_page.setAlignment(Qt.AlignmentFlag.AlignCenter)

    tab._btn_next = QPushButton()
    tab._btn_next.setIcon(svg_icon(SVG_CHEVRON_RIGHT, color=TEXT_PRI, size=14))
    tab._btn_next.setIconSize(QSize(14, 14))
    tab._btn_next.setFixedSize(28, 28)
    tab._btn_next.setObjectName("viewer_nav_btn")
    tab._btn_next.setToolTip(t("nav.next_page"))
    tab._btn_next.setAccessibleName(t("nav.next_page"))
    tab._btn_next.clicked.connect(tab._next_page)

    gp.addWidget(tab._btn_prev)
    gp.addWidget(tab._lbl_page, 1)
    gp.addWidget(tab._btn_next)
    cv.addWidget(grp_page)

    # 3. Edit Modes Grid
    grp_mode = QWidget()
    gm = QGridLayout(grp_mode)
    gm.setContentsMargins(0, 2, 0, 2)
    gm.setSpacing(4)
    tab._mode_btns = []
    tab._mode_btn_idx = {}
    cols = 5
    for i, (label, icon_name) in enumerate(tab._MODE_DEFS):
        btn = QPushButton()
        btn.setIcon(svg_for_name(icon_name, color=TEXT_SEC, size=18))
        btn.setIconSize(QSize(18, 18))
        btn.setToolTip(label)
        btn.setCheckable(True)
        btn.setFixedSize(36, 36)
        tab._mode_btn_idx[id(btn)] = i
        btn.clicked.connect(lambda checked, b=btn: tab._on_mode_btn(b))
        tab._mode_btns.append(btn)
        gm.addWidget(btn, i // cols, i % cols)
    cv.addWidget(grp_mode)

    # 4. Mode Options Stack
    grp_opts = QWidget()
    go = QVBoxLayout(grp_opts)
    go.setContentsMargins(0, 0, 0, 0)
    tab._opt_stack = QStackedWidget()
    tab._hint_labels = []

    _build_mode_options(tab)
    go.addWidget(tab._opt_stack)
    cv.addWidget(grp_opts)

    # 5. Pending Edits Group
    grp_pend = QGroupBox(t("edit.pending"))
    gpe = QVBoxLayout(grp_pend)
    gpe.setSpacing(4)
    tab._pending_list = QListWidget()
    tab._pending_list.setMaximumHeight(110)
    gpe.addWidget(tab._pending_list)
    pend_btns = QHBoxLayout()
    pend_btns.setSpacing(4)
    tab._btn_undo = QPushButton()
    tab._btn_undo.setIcon(svg_icon(SVG_ROTATE_LEFT, color=TEXT_PRI, size=14))
    tab._btn_undo.setIconSize(QSize(14, 14))
    tab._btn_undo.setToolTip(t("edit.undo_tip"))
    tab._btn_undo.setAccessibleName(t("edit.undo_tip"))
    tab._btn_undo.setFixedSize(28, 28)
    tab._btn_undo.clicked.connect(tab._undo)

    tab._btn_redo = QPushButton()
    tab._btn_redo.setIcon(svg_icon(SVG_ROTATE_RIGHT, color=TEXT_PRI, size=14))
    tab._btn_redo.setIconSize(QSize(14, 14))
    tab._btn_redo.setToolTip(t("edit.redo_tip"))
    tab._btn_redo.setAccessibleName(t("edit.redo_tip"))
    tab._btn_redo.setFixedSize(28, 28)
    tab._btn_redo.clicked.connect(tab._redo)

    btn_clear = QPushButton(t("btn.clear_all"))
    btn_clear.clicked.connect(tab._clear_pending)
    pend_btns.addWidget(tab._btn_undo)
    pend_btns.addWidget(tab._btn_redo)
    pend_btns.addWidget(btn_clear)
    pend_btns.addStretch()
    gpe.addLayout(pend_btns)
    cv.addWidget(grp_pend)

    # 6. Save Group
    tab._grp_save = QGroupBox(t("edit.save_to"))
    gs = QVBoxLayout(tab._grp_save)
    tab._drop_out = DropFileEdit(save=True, default_name="result.pdf")
    gs.addWidget(tab._drop_out)
    cv.addWidget(tab._grp_save)

    tab.action_btn = QPushButton(t("btn.apply_save"))
    tab.action_btn.setObjectName("btn_primary")
    tab.action_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    tab.action_btn.setFixedHeight(38)
    tab.action_btn.clicked.connect(tab._run)
    cv.addWidget(tab.action_btn)
    cv.addStretch()

    # Sidebar Scroll Container
    ctrl_scroll = QScrollArea()
    ctrl_scroll.setWidgetResizable(True)
    ctrl_scroll.setFrameShape(QFrame.Shape.NoFrame)
    ctrl_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
    ctrl_scroll.setWidget(ctrl_inner)
    ctrl_scroll.setMinimumWidth(280)
    ctrl_scroll.setMaximumWidth(400)
    ctrl_scroll.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Expanding)
    body_h.addWidget(ctrl_scroll)
    tab._ctrl_scroll = ctrl_scroll

    root.addWidget(body, 1)

    tab._action_bar, _ = ActionBar(t("btn.apply_save"), tab._run)
    tab._action_bar.setVisible(False)

    if hasattr(tab, "_load_text_settings"):
        tab._load_text_settings()

    from app.utils_ui import strip_group_titles
    strip_group_titles(tab)


def _build_mode_options(tab) -> None:
    """Build individual option sub-panels for each editing mode."""
    # 0 - Redact
    w0 = QWidget(); v0 = QVBoxLayout(w0); v0.setContentsMargins(0, 4, 0, 0); v0.setSpacing(4)
    v0.addWidget(QLabel(t("edit.color")))
    tab._red_color = ColorPickerButton((0, 0, 0))
    v0.addWidget(tab._red_color)
    hint0 = QLabel(t("edit.hint.redact")); hint0.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;")
    tab._hint_labels.append(hint0)
    v0.addWidget(hint0); v0.addStretch()
    tab._opt_stack.addWidget(w0)

    # 1 - Text & Typography Options
    w1 = QWidget(); v1 = QVBoxLayout(w1); v1.setContentsMargins(0, 4, 0, 0); v1.setSpacing(6)

    mode_btn_row = QHBoxLayout()
    mode_btn_row.setSpacing(4)
    tab._btn_text_add = QPushButton(t("Add Text", default="Add Text"))
    tab._btn_text_add.setIcon(svg_icon(SVG_PLUS, color=TEXT_PRI, size=13))
    tab._btn_text_add.setIconSize(QSize(13, 13))
    tab._btn_text_add.setCheckable(True)
    tab._btn_text_add.setChecked(True)
    tab._btn_text_add.setFixedHeight(28)
    tab._btn_text_add.setCursor(Qt.CursorShape.PointingHandCursor)

    tab._btn_text_edit = QPushButton(t("Edit Text", default="Edit Text"))
    tab._btn_text_edit.setIcon(svg_icon(SVG_EDIT, color=TEXT_PRI, size=13))
    tab._btn_text_edit.setIconSize(QSize(13, 13))
    tab._btn_text_edit.setCheckable(True)
    tab._btn_text_edit.setChecked(False)
    tab._btn_text_edit.setFixedHeight(28)
    tab._btn_text_edit.setCursor(Qt.CursorShape.PointingHandCursor)

    tab._btn_text_add.clicked.connect(lambda: tab._set_text_submode("add"))
    tab._btn_text_edit.clicked.connect(lambda: tab._set_text_submode("edit"))

    mode_btn_row.addWidget(tab._btn_text_add)
    mode_btn_row.addWidget(tab._btn_text_edit)
    v1.addLayout(mode_btn_row)

    # Typography controls live in one container so the very same widgets can be shown in Text mode
    # and in Select mode (see TabModesActionsMixin._place_format_box).
    tab._fmt_box = QWidget()
    fv = QVBoxLayout(tab._fmt_box)
    fv.setContentsMargins(0, 0, 0, 0)
    fv.setSpacing(6)

    font_row = QHBoxLayout()
    font_row.addWidget(QLabel(t("edit.fmt.font", default="Font:")))
    tab._text_font = FocusComboBox()
    tab._text_font.setMaxVisibleItems(20)
    tab._text_font.addItems(get_system_font_families())
    tab._text_font.currentTextChanged.connect(lambda *_: tab._on_text_format_changed(attr="font"))
    font_row.addWidget(tab._text_font, 1)
    fv.addLayout(font_row)

    row1 = QHBoxLayout(); row1.setSpacing(8)
    row1.addWidget(QLabel(t("dialog.insert_size")))
    tab._text_size = FocusSpinBox()
    tab._text_size.setMinimum(4); tab._text_size.setMaximum(200); tab._text_size.setValue(12)
    tab._text_size.valueChanged.connect(lambda *_: tab._on_text_format_changed(attr="size"))
    row1.addWidget(tab._text_size)

    tab._btn_bold = QPushButton(); tab._btn_bold.setIcon(svg_icon(SVG_BOLD, color=TEXT_PRI, size=14))
    tab._btn_bold.setIconSize(QSize(14, 14))
    tab._btn_bold.setCheckable(True); tab._btn_bold.setFixedSize(32, 32); tab._btn_bold.setToolTip("Bold (Ctrl+B)")
    tab._btn_bold.toggled.connect(lambda *_: tab._on_text_format_changed(attr="bold"))
    row1.addWidget(tab._btn_bold)

    tab._btn_italic = QPushButton(); tab._btn_italic.setIcon(svg_icon(SVG_ITALIC, color=TEXT_PRI, size=14))
    tab._btn_italic.setIconSize(QSize(14, 14))
    tab._btn_italic.setCheckable(True); tab._btn_italic.setFixedSize(32, 32); tab._btn_italic.setToolTip("Italic (Ctrl+I)")
    tab._btn_italic.toggled.connect(lambda *_: tab._on_text_format_changed(attr="italic"))
    row1.addWidget(tab._btn_italic)
    fv.addLayout(row1)

    row_col = QHBoxLayout()
    row_col.addWidget(QLabel(t("dialog.insert_color")))
    tab._text_color = ColorPickerButton((0, 0, 0))
    tab._text_color.color_changed.connect(lambda c: tab._on_text_format_changed(attr="color"))
    row_col.addWidget(tab._text_color); row_col.addStretch()
    fv.addLayout(row_col)

    tab._btn_del_text = QPushButton(t("btn.delete"))
    tab._btn_del_text.setIcon(svg_icon(SVG_TRASH, color="#EF4444", size=14))
    tab._btn_del_text.setIconSize(QSize(14, 14))
    tab._btn_del_text.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_del_text.clicked.connect(tab._delete_active_text)

    # Optional Drop Shadow & Outline Thickness Effects
    fx_hdr_row = QHBoxLayout()
    fx_hdr_row.setSpacing(6)
    tab._chk_shadow = QCheckBox("Drop Shadow")
    tab._chk_shadow.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._chk_shadow.toggled.connect(tab._on_shadow_toggled)
    fx_hdr_row.addWidget(tab._chk_shadow)

    tab._shadow_color = ColorPickerButton((0.0, 0.0, 0.0))
    tab._shadow_color.setFixedHeight(24)
    tab._shadow_color.setToolTip("Shadow Color")
    tab._shadow_color.color_changed.connect(lambda _c: tab._on_text_format_changed())
    tab._shadow_color.setVisible(False)
    fx_hdr_row.addWidget(tab._shadow_color)
    fx_hdr_row.addStretch()
    fv.addLayout(fx_hdr_row)

    tab._shadow_opts_w = QWidget()
    sh_grid = QGridLayout(tab._shadow_opts_w)
    sh_grid.setContentsMargins(12, 2, 0, 2)
    sh_grid.setSpacing(4)

    tab._shadow_angle = FocusSpinBox()
    tab._shadow_angle.setRange(0, 360)
    tab._shadow_angle.setValue(45)
    tab._shadow_angle.setToolTip("Shadow angle in degrees (0=Right, 45=Bottom-Right, 90=Down)")
    tab._shadow_angle.valueChanged.connect(tab._on_text_format_changed)

    tab._shadow_opacity = FocusSpinBox()
    tab._shadow_opacity.setRange(5, 100)
    tab._shadow_opacity.setValue(50)
    tab._shadow_opacity.setToolTip("Shadow opacity (5–100%)")
    tab._shadow_opacity.valueChanged.connect(tab._on_text_format_changed)

    tab._shadow_distance = FocusSpinBox()
    tab._shadow_distance.setRange(0, 40)
    tab._shadow_distance.setValue(3)
    tab._shadow_distance.setToolTip("Shadow offset distance")
    tab._shadow_distance.valueChanged.connect(tab._on_text_format_changed)

    tab._shadow_thickness = FocusSpinBox()
    tab._shadow_thickness.setRange(0, 15)
    tab._shadow_thickness.setValue(0)
    tab._shadow_thickness.setToolTip("Shadow thickness / spread")
    tab._shadow_thickness.valueChanged.connect(tab._on_text_format_changed)

    sh_grid.addWidget(QLabel("Angle:"), 0, 0)
    sh_grid.addWidget(tab._shadow_angle, 0, 1)
    sh_grid.addWidget(QLabel("Opacity:"), 0, 2)
    sh_grid.addWidget(tab._shadow_opacity, 0, 3)
    sh_grid.addWidget(QLabel("Distance:"), 1, 0)
    sh_grid.addWidget(tab._shadow_distance, 1, 1)
    sh_grid.addWidget(QLabel("Thickness:"), 1, 2)
    sh_grid.addWidget(tab._shadow_thickness, 1, 3)
    tab._shadow_opts_w.setVisible(False)
    fv.addWidget(tab._shadow_opts_w)

    out_hdr_row = QHBoxLayout()
    out_hdr_row.setSpacing(6)
    tab._chk_outline = QCheckBox("Outline")
    tab._chk_outline.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._chk_outline.toggled.connect(tab._on_outline_toggled)
    out_hdr_row.addWidget(tab._chk_outline)

    tab._outline_opts_w = QWidget()
    out_lay = QHBoxLayout(tab._outline_opts_w)
    out_lay.setContentsMargins(0, 0, 0, 0)
    out_lay.setSpacing(4)
    out_lay.addWidget(QLabel("Thick:"))
    tab._outline_thickness = FocusSpinBox()
    tab._outline_thickness.setRange(1, 15)
    tab._outline_thickness.setValue(1)
    tab._outline_thickness.setToolTip("Outline stroke thickness")
    tab._outline_thickness.valueChanged.connect(tab._on_text_format_changed)
    out_lay.addWidget(tab._outline_thickness)

    tab._outline_color = ColorPickerButton((0.0, 0.0, 0.0))
    tab._outline_color.setFixedHeight(24)
    tab._outline_color.setToolTip("Outline Color")
    tab._outline_color.color_changed.connect(lambda _c: tab._on_text_format_changed())
    out_lay.addWidget(tab._outline_color)
    tab._outline_opts_w.setVisible(False)
    out_hdr_row.addWidget(tab._outline_opts_w)
    out_hdr_row.addStretch()
    fv.addLayout(out_hdr_row)

    dark = is_dark()
    chk_border = "#666666" if dark else "#94A3B8"
    chk_bg = "#1E1E1E" if dark else "#FFFFFF"
    chk_qss = (
        f"QCheckBox {{ color: {TEXT_PRI if dark else _LP}; font-size: 10pt; spacing: 8px; background: transparent; }}"
        f"QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid {chk_border}; border-radius: 4px; background-color: {chk_bg}; }}"
        f"QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}"
        f"QCheckBox::indicator:checked {{ background-color: {ACCENT}; border-color: {ACCENT}; image: url(\"{_CHECK_SVG_PATH}\"); }}"
    )
    tab._chk_shadow.setStyleSheet(chk_qss)
    tab._chk_outline.setStyleSheet(chk_qss)

    tab._text_hint = QLabel("Click anywhere on the page to insert new text exactly where you click.")
    tab._text_hint.setWordWrap(True)
    tab._text_hint.setStyleSheet(f"color:{ACCENT}; font-size:11px;")
    # Text-mode host for the typography box (moved to the Select panel while Select mode is active).
    tab._fmt_host_text = QVBoxLayout(); tab._fmt_host_text.setContentsMargins(0, 0, 0, 0)
    tab._fmt_host_text.addWidget(tab._fmt_box)
    v1.addLayout(tab._fmt_host_text)
    v1.addWidget(tab._btn_del_text, 0, Qt.AlignmentFlag.AlignLeft)
    v1.addWidget(tab._text_hint); v1.addStretch()
    tab._opt_stack.addWidget(w1)

    # 2 - Image
    w2 = QWidget(); v2 = QVBoxLayout(w2); v2.setContentsMargins(0, 4, 0, 0); v2.setSpacing(4)
    v2.addWidget(QLabel(t("edit.image")))
    tab._img_drop = DropFileEdit(placeholder=t("edit.image_hint"), filters=t("file_filter.images"))
    try: tab._img_drop.btn.clicked.disconnect()
    except RuntimeError: pass
    tab._img_drop.btn.clicked.connect(tab._pick_image)
    v2.addWidget(tab._img_drop)
    tab._btn_paste_image = QPushButton(t("edit.paste_image"))
    tab._btn_paste_image.setIcon(svg_icon(SVG_PASTE, color=ACCENT, size=14))
    tab._btn_paste_image.setIconSize(QSize(14, 14))
    tab._btn_paste_image.setToolTip(t("edit.paste_image.btn"))
    tab._btn_paste_image.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_paste_image.clicked.connect(lambda: tab.paste_image_from_clipboard())
    v2.addWidget(tab._btn_paste_image)
    hint2 = QLabel(t("edit.hint.image")); hint2.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;")
    tab._hint_labels.append(hint2); v2.addWidget(hint2)
    hint2b = QLabel(t("edit.paste_image.hint")); hint2b.setWordWrap(True); hint2b.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;")
    tab._hint_labels.append(hint2b); v2.addWidget(hint2b); v2.addStretch()
    tab._opt_stack.addWidget(w2)

    init_hi_pct = max(5, min(100, int(round(get_highlight_opacity() * 100))))

    # 3 - Highlight Text
    w3 = QWidget(); v3 = QVBoxLayout(w3); v3.setContentsMargins(0, 4, 0, 0); v3.setSpacing(6)
    v3.addWidget(QLabel(t("edit.color")))
    tab._hi_color = ColorPickerButton((1, 1, 0))
    tab._hi_color.color_changed.connect(
        lambda c: tab._canvas.set_highlight_mode(
            tab._mode_idx == 3, color=c, cursor_shape=Qt.CursorShape.IBeamCursor,
            opacity=getattr(tab._canvas, "_highlight_opacity", get_highlight_opacity()),
        )
    )
    v3.addWidget(tab._hi_color)
    v3.addWidget(QLabel("Opacity:"))
    hi_op_row = QHBoxLayout()
    hi_op_row.setSpacing(6)
    tab._hi_opacity_slider = QSlider(Qt.Orientation.Horizontal)
    tab._hi_opacity_slider.setRange(5, 100)
    tab._hi_opacity_slider.setValue(init_hi_pct)
    tab._hi_opacity_spin = FocusSpinBox()
    tab._hi_opacity_spin.setRange(5, 100)
    tab._hi_opacity_spin.setSuffix("%")
    tab._hi_opacity_spin.setValue(init_hi_pct)
    tab._hi_opacity_spin.setFixedWidth(68)
    tab._hi_opacity_slider.valueChanged.connect(tab._on_highlight_opacity_changed)
    tab._hi_opacity_spin.valueChanged.connect(tab._on_highlight_opacity_changed)
    hi_op_row.addWidget(tab._hi_opacity_slider, 1)
    hi_op_row.addWidget(tab._hi_opacity_spin)
    v3.addLayout(hi_op_row)
    hint3 = QLabel(t("edit.hint.highlight", default="Drag across text or click a word to highlight it (snaps to lines)."))
    hint3.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint3.setWordWrap(True)
    tab._hint_labels.append(hint3); v3.addWidget(hint3); v3.addStretch()
    tab._opt_stack.addWidget(w3)

    # 4 - Highlight Rectangle
    w3_rect = QWidget(); v3_r = QVBoxLayout(w3_rect); v3_r.setContentsMargins(0, 4, 0, 0); v3_r.setSpacing(6)
    v3_r.addWidget(QLabel(t("edit.color")))
    tab._hi_rect_color = ColorPickerButton((1, 1, 0))
    tab._hi_rect_color.color_changed.connect(
        lambda c: tab._canvas.set_highlight_mode(
            tab._mode_idx == 4, color=c, cursor_shape=Qt.CursorShape.CrossCursor,
            opacity=getattr(tab._canvas, "_highlight_opacity", get_highlight_opacity()),
        )
    )
    v3_r.addWidget(tab._hi_rect_color)
    v3_r.addWidget(QLabel("Opacity:"))
    hi_rect_op_row = QHBoxLayout()
    hi_rect_op_row.setSpacing(6)
    tab._hi_rect_opacity_slider = QSlider(Qt.Orientation.Horizontal)
    tab._hi_rect_opacity_slider.setRange(5, 100)
    tab._hi_rect_opacity_slider.setValue(init_hi_pct)
    tab._hi_rect_opacity_spin = FocusSpinBox()
    tab._hi_rect_opacity_spin.setRange(5, 100)
    tab._hi_rect_opacity_spin.setSuffix("%")
    tab._hi_rect_opacity_spin.setValue(init_hi_pct)
    tab._hi_rect_opacity_spin.setFixedWidth(68)
    tab._hi_rect_opacity_slider.valueChanged.connect(tab._on_highlight_opacity_changed)
    tab._hi_rect_opacity_spin.valueChanged.connect(tab._on_highlight_opacity_changed)
    hi_rect_op_row.addWidget(tab._hi_rect_opacity_slider, 1)
    hi_rect_op_row.addWidget(tab._hi_rect_opacity_spin)
    v3_r.addLayout(hi_rect_op_row)
    hint3_r = QLabel(t("edit.hint.highlight_rect", default="Drag across any area to draw highlight rectangles (right-click to stop)."))
    hint3_r.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint3_r.setWordWrap(True)
    tab._hint_labels.append(hint3_r); v3_r.addWidget(hint3_r); v3_r.addStretch()
    tab._opt_stack.addWidget(w3_rect)

    # 5 - Note
    w4 = QWidget(); v4 = QVBoxLayout(w4); v4.setContentsMargins(0, 4, 0, 0); v4.setSpacing(4)
    v4.addWidget(QLabel(t("edit.note_text")))
    tab._note_txt = QTextEdit(); tab._note_txt.setMaximumHeight(80)
    v4.addWidget(tab._note_txt)
    hint4 = QLabel(t("edit.hint.note")); hint4.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;")
    tab._hint_labels.append(hint4); v4.addWidget(hint4); v4.addStretch()
    tab._opt_stack.addWidget(w4)

    # 6 - Forms
    w5 = QWidget(); v5 = QVBoxLayout(w5); v5.setContentsMargins(0, 4, 0, 0); v5.setSpacing(4)
    v5.addWidget(QLabel(t("edit.fields_detected")))
    tab._form_table = QTableWidget(0, 2)
    tab._form_table.setHorizontalHeaderLabels([t("edit.field"), t("edit.value")])
    tab._form_table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    tab._form_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
    tab._form_table.setObjectName("pdf_table"); tab._form_table.setMinimumHeight(130)
    v5.addWidget(tab._form_table)
    tab._form_status = QLabel("")
    tab._form_status.setWordWrap(True)
    tab._form_status.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;")
    tab._hint_labels.append(tab._form_status); v5.addWidget(tab._form_status)
    tab._opt_stack.addWidget(w5)

    # 7 - Fill & Sign
    w6 = QWidget(); v6s = QVBoxLayout(w6); v6s.setContentsMargins(0, 4, 0, 0); v6s.setSpacing(6)

    lbl_fill_title = QLabel("Form Stamps (Never stripped on save):")
    lbl_fill_title.setStyleSheet(f"color:{TEXT_PRI}; font-size:10pt; font-weight:600;")
    v6s.addWidget(lbl_fill_title)

    stamp_btn_row = QHBoxLayout()
    stamp_btn_row.setSpacing(6)
    tab._btn_stamp_check = QPushButton(t("tool.stamp.check", default="Checkmark"))
    tab._btn_stamp_check.setIcon(svg_icon(SVG_CHECK, color="#FFFFFF", size=14))
    tab._btn_stamp_check.setIconSize(QSize(14, 14))
    tab._btn_stamp_check.setStyleSheet(f"QPushButton {{ background: #264F78; border: 1.5px solid {ACCENT}; color: white; font-weight: bold; padding: 6px; border-radius: 4px; }} QPushButton:hover {{ background: #326496; }}")
    tab._btn_stamp_check.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_stamp_check.setToolTip("Place a vector checkmark in form boxes or cells")
    tab._btn_stamp_check.clicked.connect(tab._start_stamp_check)

    tab._btn_stamp_cross = QPushButton(t("tool.stamp.cross", default="Crossmark"))
    tab._btn_stamp_cross.setIcon(svg_icon(SVG_CLOSE, color="#FCA5A5", size=14))
    tab._btn_stamp_cross.setIconSize(QSize(14, 14))
    tab._btn_stamp_cross.setStyleSheet("QPushButton { background: #452424; border: 1.5px solid #EF4444; color: #FCA5A5; font-weight: bold; padding: 6px; border-radius: 4px; } QPushButton:hover { background: #5E2F2F; color: white; }")
    tab._btn_stamp_cross.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_stamp_cross.setToolTip("Place a vector crossmark in form boxes or cells")
    tab._btn_stamp_cross.clicked.connect(tab._start_stamp_cross)

    stamp_btn_row.addWidget(tab._btn_stamp_check)
    stamp_btn_row.addWidget(tab._btn_stamp_cross)
    v6s.addLayout(stamp_btn_row)

    stamp_opt_row = QHBoxLayout()
    stamp_opt_row.addWidget(QLabel("Size:"))
    tab._stamp_size = FocusSpinBox()
    tab._stamp_size.setRange(8, 72)
    tab._stamp_size.setValue(20)
    tab._stamp_size.setSuffix(" pt")
    stamp_opt_row.addWidget(tab._stamp_size)

    stamp_opt_row.addWidget(QLabel("Color:"))
    tab._stamp_color = ColorPickerButton((0, 0, 0))
    stamp_opt_row.addWidget(tab._stamp_color)
    v6s.addLayout(stamp_opt_row)

    hint_fill = QLabel("Click Checkmark or Crossmark, then click directly inside any box on the page to stamp it.")
    hint_fill.setStyleSheet(f"color:{ACCENT}; font-size:11px;")
    hint_fill.setWordWrap(True)
    v6s.addWidget(hint_fill)

    v6s.addSpacing(6)
    lbl_sig_title = QLabel("Digital Signature:")
    lbl_sig_title.setStyleSheet(f"color:{TEXT_PRI}; font-size:10pt; font-weight:600;")
    v6s.addWidget(lbl_sig_title)

    tab._sig_preview = QLabel(t("edit.signature.none"))
    tab._sig_preview.setAlignment(Qt.AlignmentFlag.AlignCenter)
    tab._sig_preview.setMinimumHeight(60)
    tab._sig_preview.setStyleSheet("background: white; border: 1.5px dashed #ccc; border-radius: 6px;")
    v6s.addWidget(tab._sig_preview)

    tab._sig_choose = QPushButton(t("edit.signature.choose"))
    tab._sig_choose.setIcon(svg_icon(SVG_SIGNATURE, color=TEXT_PRI, size=15))
    tab._sig_choose.setIconSize(QSize(15, 15))
    tab._sig_choose.clicked.connect(tab._pick_signature)
    v6s.addWidget(tab._sig_choose)

    sig_clear = QPushButton(t("edit.signature.clear"))
    sig_clear.clicked.connect(tab._clear_signature)
    v6s.addWidget(sig_clear)

    hint6s = QLabel("Click placed signatures, checkmarks, or stamps to resize or move (Del to delete).")
    hint6s.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint6s.setWordWrap(True)
    tab._hint_labels.append(hint6s); v6s.addWidget(hint6s); v6s.addStretch()
    tab._opt_stack.addWidget(w6)

    saved = get_saved_signature()
    if saved:
        tab._signature_path = saved
        pix = load_signature_pixmap(saved, max_size=(200, 50))
        if not pix.isNull():
            tab._sig_preview.setPixmap(pix)

    # 8 - Draw
    w_draw = QWidget(); v_d = QVBoxLayout(w_draw); v_d.setContentsMargins(0, 4, 0, 0); v_d.setSpacing(4)
    v_d.addWidget(QLabel(t("edit.color")))
    tab._draw_color_cb = ColorPickerButton((1, 0, 0))
    tab._draw_color_cb.color_changed.connect(tab._on_draw_color_changed)
    v_d.addWidget(tab._draw_color_cb)
    v_d.addWidget(QLabel(t("edit.draw.width")))
    tab._draw_width_slider = QSlider(Qt.Orientation.Horizontal)
    tab._draw_width_slider.setMinimum(1); tab._draw_width_slider.setMaximum(12); tab._draw_width_slider.setValue(2)
    tab._draw_width_lbl = QLabel("2")
    tab._draw_width_slider.valueChanged.connect(tab._on_draw_width_changed)
    wrow = QHBoxLayout(); wrow.addWidget(tab._draw_width_slider, 1); wrow.addWidget(tab._draw_width_lbl)
    v_d.addLayout(wrow)
    hint_d = QLabel(t("edit.hint.draw")); hint_d.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint_d.setWordWrap(True)
    tab._hint_labels.append(hint_d); v_d.addWidget(hint_d); v_d.addStretch()
    tab._opt_stack.addWidget(w_draw)

    # 9 - Select
    w8 = QWidget(); v8 = QVBoxLayout(w8); v8.setContentsMargins(0, 4, 0, 0); v8.setSpacing(6)
    hint8 = QLabel(t("edit.hint.select", default="Drag or click to select elements. Edit, delete, copy, or press Del key."))
    hint8.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint8.setWordWrap(True)
    tab._hint_labels.append(hint8)

    lbl_sel = QLabel(t("edit.selected_text", default="Selected text:"))
    lbl_sel.setStyleSheet(f"color:{TEXT_PRI}; font-size:10pt; font-weight:600;")

    tab._sel_result = QTextEdit()
    tab._sel_result.setReadOnly(False)
    tab._sel_result.setMaximumHeight(85)
    tab._sel_result.setPlaceholderText(t("edit.select_placeholder", default="No element selected. Drag on page or click any element to select."))

    sel_btn_row1 = QHBoxLayout()
    sel_btn_row1.setSpacing(4)
    tab._btn_edit_sel = QPushButton(t("tool.text.edit_mode", default="Edit Text"))
    tab._btn_edit_sel.setIcon(svg_icon(SVG_EDIT, color=TEXT_PRI, size=14))
    tab._btn_edit_sel.setIconSize(QSize(14, 14))
    tab._btn_edit_sel.setToolTip("Edit selected text in-place on canvas")
    tab._btn_edit_sel.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_edit_sel.clicked.connect(tab._edit_selection)

    tab._btn_apply_sel_edit = QPushButton(t("btn.apply", default="Apply Edit"))
    tab._btn_apply_sel_edit.setIcon(svg_icon(SVG_CHECK, color="#FFFFFF", size=14))
    tab._btn_apply_sel_edit.setIconSize(QSize(14, 14))
    tab._btn_apply_sel_edit.setObjectName("btn_primary")
    tab._btn_apply_sel_edit.setToolTip("Replace selected text with the text typed above")
    tab._btn_apply_sel_edit.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_apply_sel_edit.clicked.connect(tab._apply_text_edit_from_selection)
    sel_btn_row1.addWidget(tab._btn_edit_sel)
    sel_btn_row1.addWidget(tab._btn_apply_sel_edit)

    sel_btn_row2 = QHBoxLayout()
    sel_btn_row2.setSpacing(4)
    tab._btn_delete_sel = QPushButton(t("btn.delete", default="Delete"))
    tab._btn_delete_sel.setIcon(svg_icon(SVG_TRASH, color="#EF4444", size=14))
    tab._btn_delete_sel.setIconSize(QSize(14, 14))
    tab._btn_delete_sel.setToolTip("Delete selected element from page (Del)")
    tab._btn_delete_sel.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_delete_sel.clicked.connect(tab._delete_selection)

    tab._btn_copy = QPushButton(t("btn.copy", default="Copy"))
    tab._btn_copy.setIcon(svg_icon(SVG_COPY, color=TEXT_PRI, size=14))
    tab._btn_copy.setIconSize(QSize(14, 14))
    tab._btn_copy.setToolTip("Copy selected text to clipboard (Ctrl+C)")
    tab._btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_copy.clicked.connect(lambda: QApplication.clipboard().setText(tab._sel_result.toPlainText()))
    sel_btn_row2.addWidget(tab._btn_delete_sel)
    sel_btn_row2.addWidget(tab._btn_copy)

    sel_btn_row3 = QHBoxLayout()
    sel_btn_row3.setSpacing(4)
    tab._btn_highlight = QPushButton(t("edit.mode.highlight", default="Highlight"))
    tab._btn_highlight.setIcon(svg_icon(SVG_HIGHLIGHTER, color=ACCENT, size=14))
    tab._btn_highlight.setIconSize(QSize(14, 14))
    tab._btn_highlight.setToolTip("Highlight selected text")
    tab._btn_highlight.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_highlight.clicked.connect(tab._highlight_selection)

    tab._btn_redact_sel = QPushButton(t("edit.mode.redact", default="Redact"))
    tab._btn_redact_sel.setIcon(svg_icon(SVG_ERASER, color="#EF4444", size=14))
    tab._btn_redact_sel.setIconSize(QSize(14, 14))
    tab._btn_redact_sel.setToolTip("Redact and blackout selected area")
    tab._btn_redact_sel.setCursor(Qt.CursorShape.PointingHandCursor)
    tab._btn_redact_sel.clicked.connect(tab._redact_selection)
    sel_btn_row3.addWidget(tab._btn_highlight)
    sel_btn_row3.addWidget(tab._btn_redact_sel)

    v8.addWidget(hint8)
    v8.addWidget(lbl_sel)
    v8.addWidget(tab._sel_result)
    v8.addLayout(sel_btn_row1)
    v8.addLayout(sel_btn_row2)
    v8.addLayout(sel_btn_row3)

    lbl_fmt = QLabel(t("edit.fmt.title", default="Text format"))
    lbl_fmt.setStyleSheet(f"color:{TEXT_PRI}; font-size:10pt; font-weight:600; margin-top:6px;")
    v8.addWidget(lbl_fmt)
    tab._fmt_host_select = QVBoxLayout(); tab._fmt_host_select.setContentsMargins(0, 0, 0, 0)
    v8.addLayout(tab._fmt_host_select)
    hint8b = QLabel(t("edit.fmt.hint", default=(
        "Click a text box or select page text, then change font, size, color, bold or italic. "
        "While editing a box, highlight part of the text to format only that part "
        "(font applies to the whole box).")))
    hint8b.setStyleSheet(f"color:{TEXT_SEC}; font-size:11px;"); hint8b.setWordWrap(True)
    tab._hint_labels.append(hint8b)
    v8.addWidget(hint8b)
    v8.addStretch()
    tab._opt_stack.addWidget(w8)


def update_tab_theme(tab, dark: bool) -> None:
    """Apply active dark/light palette to TabEditar controls."""
    tab._dark_mode = dark
    bg = BG_INNER if dark else _LN
    tab._canvas.set_dark_mode(dark)
    tab._canvas_scroll.setStyleSheet(f"QScrollArea {{ background: {bg}; }}")
    if hasattr(tab, "_thumbnails"):
        tab._thumbnails.update_theme(dark)
    pri = TEXT_PRI if dark else _LP
    sec = TEXT_SEC if dark else _LQ

    tab._btn_prev.setIcon(svg_icon(SVG_CHEVRON_LEFT, color=pri, size=14))
    tab._btn_next.setIcon(svg_icon(SVG_CHEVRON_RIGHT, color=pri, size=14))
    tab._btn_undo.setIcon(svg_icon(SVG_ROTATE_LEFT, color=pri, size=14))
    tab._btn_redo.setIcon(svg_icon(SVG_ROTATE_RIGHT, color=pri, size=14))
    tab._btn_copy.setIcon(svg_icon(SVG_COPY, color=pri, size=14))
    if hasattr(tab, "_btn_text_add"):
        tab._btn_text_add.setIcon(svg_icon(SVG_PLUS, color=pri, size=13))
    if hasattr(tab, "_btn_text_edit"):
        tab._btn_text_edit.setIcon(svg_icon(SVG_EDIT, color=pri, size=13))
    if hasattr(tab, "_btn_edit_sel"):
        tab._btn_edit_sel.setIcon(svg_icon(SVG_EDIT, color=pri, size=14))
    if hasattr(tab, "_btn_apply_sel_edit"):
        tab._btn_apply_sel_edit.setIcon(svg_icon(SVG_CHECK, color="#FFFFFF", size=14))
    if hasattr(tab, "_btn_highlight"):
        tab._btn_highlight.setIcon(svg_icon(SVG_HIGHLIGHTER, color=ACCENT, size=14))
    if hasattr(tab, "_btn_delete_sel"):
        tab._btn_delete_sel.setIcon(svg_icon(SVG_TRASH, color="#EF4444" if dark else "#DC2626", size=14))
    if hasattr(tab, "_btn_del_text"):
        tab._btn_del_text.setIcon(svg_icon(SVG_TRASH, color="#EF4444" if dark else "#DC2626", size=14))
    if hasattr(tab, "_btn_redact_sel"):
        tab._btn_redact_sel.setIcon(svg_icon(SVG_ERASER, color="#EF4444" if dark else "#DC2626", size=14))
    tab._sig_choose.setIcon(svg_icon(SVG_SIGNATURE, color=pri, size=15))
    tab._btn_bold.setIcon(svg_icon(SVG_BOLD, color=pri, size=14))
    tab._btn_italic.setIcon(svg_icon(SVG_ITALIC, color=pri, size=14))

    chk_border = "#666666" if dark else "#94A3B8"
    chk_bg = "#1E1E1E" if dark else "#FFFFFF"
    chk_qss = (
        f"QCheckBox {{ color: {pri}; font-size: 10pt; spacing: 8px; background: transparent; }}"
        f"QCheckBox::indicator {{ width: 16px; height: 16px; border: 1.5px solid {chk_border}; border-radius: 4px; background-color: {chk_bg}; }}"
        f"QCheckBox::indicator:hover {{ border-color: {ACCENT}; }}"
        f"QCheckBox::indicator:checked {{ background-color: {ACCENT}; border-color: {ACCENT}; image: url(\"{_CHECK_SVG_PATH}\"); }}"
    )
    if hasattr(tab, "_chk_shadow"):
        tab._chk_shadow.setStyleSheet(chk_qss)
    if hasattr(tab, "_chk_outline"):
        tab._chk_outline.setStyleSheet(chk_qss)

    for lbl in tab._hint_labels:
        try:
            lbl.setStyleSheet(f"color:{sec}; font-size:11px;")
        except RuntimeError:
            pass

    for dfe in (tab._drop_in, tab._img_drop, tab._drop_out):
        fn = getattr(dfe, "update_theme", None)
        if callable(fn):
            fn(dark)

    fn = getattr(tab._action_bar, "update_theme", None)
    if callable(fn):
        fn(dark)

    for i, b in enumerate(tab._mode_btns):
        icon_name = tab._MODE_DEFS[i][1]
        if not b.isChecked():
            b.setIcon(svg_for_name(icon_name, color=sec, size=18))
            b.setStyleSheet(
                "background:#333333; border:1px solid #444444; color:#CCCCCC; border-radius:6px;"
                if dark else
                "background:#FFFFFF; border:1px solid #D1D5DB; color:#555555; border-radius:6px;"
            )
        else:
            b.setIcon(svg_for_name(icon_name, color=ACCENT, size=18))
            b.setStyleSheet(
                f"background:#264F78; border:1px solid {ACCENT}; color:#FFFFFF; border-radius:6px;"
                if dark else
                f"background:#D6E8FA; border:1px solid #70A7DB; color:{ACCENT}; border-radius:6px;"
            )


