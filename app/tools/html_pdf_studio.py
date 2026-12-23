# app/tools/html_pdf_studio.py
"""MrCoopersPDF – HTML to PDF Studio dialog with Chromium WebEngine live preview, column reflow, and editor integration."""

from __future__ import annotations

import contextlib
import copy
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

import fitz
from PySide6.QtCore import (
    QBuffer,
    QByteArray,
    QFileSystemWatcher,
    QIODevice,
    QMargins,
    QSize,
    Qt,
    QTimer,
    QUrl,
    Signal,
)
from PySide6.QtGui import QDesktopServices
from PySide6.QtPdf import QPdfDocument
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineSettings
from PySide6.QtWebEngineWidgets import QWebEngineView
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QSplitter,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)
from shiboken6 import isValid

from app.constants import (
    ACCENT,
    BG_BASE,
    BG_CARD,
    BG_INPUT,
    BG_SIDE,
    BORDER,
    TEXT_PRI,
    TEXT_SEC,
    _LA,
    _LC,
    _LI,
    _LN,
    _LO,
    _LP,
    _LQ,
)
from app.tools.html_pdf_core import (
    ANALYSIS_KEYS,
    DEFAULTS,
    JS_LIB,
    PAGE_NUMBER_BOXES,
    PAGE_NUMBER_FORMATS,
    PAGE_SIZES,
    build_page_layout,
    build_pdf_css,
    format_pages,
    load_settings,
    parse_page_spec,
    save_settings,
    spec_is_all,
)
from app.utils import (
    SVG_CHECK,
    SVG_CLOSE,
    SVG_EYE,
    SVG_FILE_CODE,
    SVG_FOLDER,
    SVG_HISTORY,
    SVG_REFRESH,
    SVG_SAVE,
    is_dark,
    svg_icon,
    svg_pixmap,
)


# --------------------------------------------------------------------------- #
# Wheel-safe widgets: spin boxes / combo boxes only react to the mouse wheel once
# they have been clicked (focused). Otherwise the wheel scrolls the settings panel.
# --------------------------------------------------------------------------- #
class _WheelMixin:
    def _init_wheel(self) -> None:
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

    def wheelEvent(self, event) -> None:
        if self.hasFocus():
            super().wheelEvent(event)
        else:
            event.ignore()


class SafeComboBox(_WheelMixin, QComboBox):
    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._init_wheel()


class SafeSpinBox(_WheelMixin, QSpinBox):
    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._init_wheel()


class SafeDoubleSpinBox(_WheelMixin, QDoubleSpinBox):
    def __init__(self, *a, **k) -> None:
        super().__init__(*a, **k)
        self._init_wheel()


class _StudioResultBanner(QFrame):
    """Inline confirmation banner displayed when a PDF is exported, offering one-click View in Editor."""

    view_in_editor_requested = Signal()
    open_folder_requested = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("html_studio_banner")
        self.setVisible(False)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(12, 8, 10, 8)
        lay.setSpacing(10)

        self.lbl_icon = QLabel()
        self.lbl_icon.setFixedSize(16, 16)
        lay.addWidget(self.lbl_icon)

        self.lbl_msg = QLabel("")
        self.lbl_msg.setWordWrap(True)
        self.lbl_msg.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        lay.addWidget(self.lbl_msg, 1)

        self.btn_view = QPushButton("View in Editor")
        self.btn_view.setObjectName("banner_view_btn")
        self.btn_view.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view.clicked.connect(self.view_in_editor_requested)
        lay.addWidget(self.btn_view)

        self.btn_folder = QPushButton("Open folder")
        self.btn_folder.setObjectName("banner_action_btn")
        self.btn_folder.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_folder.clicked.connect(self.open_folder_requested)
        lay.addWidget(self.btn_folder)

        self.btn_close = QPushButton()
        self.btn_close.setObjectName("banner_close_btn")
        self.btn_close.setFixedSize(22, 22)
        self.btn_close.setIconSize(QSize(12, 12))
        self.btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_close.clicked.connect(lambda: self.setVisible(False))
        lay.addWidget(self.btn_close)

    def show_saved(self, path: Path) -> None:
        self.lbl_msg.setText(f"Saved: {path}")
        self.lbl_msg.setToolTip(str(path))
        self.setVisible(True)

    def update_theme(self, dark: bool, dpr: float = 1.0) -> None:
        bg = "#132E25" if dark else "#ECFDF5"
        brd = "#10B981" if dark else "#059669"
        txt = "#E2F8F0" if dark else "#064E3B"
        sec_bg = "rgba(16, 185, 129, 0.14)" if dark else "rgba(5, 150, 105, 0.10)"
        sec_hover = "rgba(16, 185, 129, 0.28)" if dark else "rgba(5, 150, 105, 0.22)"
        sec_fg = "#A7F3D0" if dark else "#065F46"

        self.setStyleSheet(
            f"#html_studio_banner {{ background: {bg}; border: 1px solid {brd}; border-radius: 8px; }}"
            f"#html_studio_banner QLabel {{ color: {txt}; font-size: 9.5pt; font-weight: 500; background: transparent; border: none; }}"
            f"#html_studio_banner QPushButton#banner_view_btn {{ color: #FFFFFF; background: #10B981; border: none; border-radius: 5px; font-size: 9.5pt; font-weight: 600; padding: 5px 14px; }}"
            f"#html_studio_banner QPushButton#banner_view_btn:hover {{ background: #059669; }}"
            f"#html_studio_banner QPushButton#banner_action_btn {{ color: {sec_fg}; background: {sec_bg}; border: 1px solid {brd}; border-radius: 5px; font-size: 9.5pt; padding: 4px 12px; }}"
            f"#html_studio_banner QPushButton#banner_action_btn:hover {{ background: {sec_hover}; }}"
            f"#html_studio_banner QPushButton#banner_close_btn {{ color: {sec_fg}; border: none; background: transparent; padding: 0; border-radius: 4px; }}"
            f"#html_studio_banner QPushButton#banner_close_btn:hover {{ background: {sec_hover}; }}"
        )
        self.lbl_icon.setPixmap(svg_pixmap(SVG_CHECK, color=brd, size=16, dpr=dpr))
        self.btn_view.setIcon(svg_icon(SVG_EYE, color="#FFFFFF", size=14))
        self.btn_close.setIcon(svg_icon(SVG_CLOSE, color=sec_fg, size=12))


class HtmlToPdfDialog(QDialog):
    """Maximized HTML to PDF Studio dialog integrated into MrCoopersPDF."""

    open_pdf_in_editor = Signal(str)
    before_write_pdf = Signal(str)

    def __init__(self, html_path: str = "", dark_mode: bool | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("html_pdf_studio_dialog")
        self.setWindowTitle("HTML to PDF Studio")
        self.setWindowFlags(
            Qt.WindowType.Window
            | Qt.WindowType.WindowMinMaxButtonsHint
            | Qt.WindowType.WindowCloseButtonHint
        )
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose, True)
        self.setModal(False)
        self.resize(1280, 760)

        self._dark_mode = is_dark() if dark_mode is None else bool(dark_mode)
        self.s = load_settings()

        if html_path:
            norm_html = os.path.normpath(os.path.abspath(html_path))
            prev_html = self.s.get("html_path", "")
            self.s["html_path"] = norm_html
            if not prev_html or os.path.normcase(prev_html) != os.path.normcase(norm_html):
                self.s["output_name"] = ""
            if not self.s.get("output_dir") or not Path(self.s["output_dir"]).is_dir():
                self.s["output_dir"] = str(Path(norm_html).parent)
            save_settings(self.s)

        self._loading_ui = True
        self._render_page_ready = False
        self._busy = False
        self._again = False
        self._export_pending = False
        self._last_pdf: bytes = b""
        self._last_exported_path: str = ""
        self._pdf_buffer: QBuffer | None = None
        self._saved_scroll = 0
        self._tmp_dir = tempfile.mkdtemp(prefix="html2pdf_")
        self._tmp_counter = 0
        self._tmp_pdf = ""
        self._stage = "final"
        self._load_gen = 0
        self._render_token = 0
        self._js_cb = None
        self._nblocks = 0
        self._ana_key = None
        self._ana = None
        self._col_note = ""
        self._cleaned_up = False

        self._render_timer = QTimer(self, singleShot=True, interval=450)
        self._render_timer.timeout.connect(self._start_render)
        self._save_timer = QTimer(self, singleShot=True, interval=400)
        self._save_timer.timeout.connect(lambda: save_settings(self.s))
        self._reload_timer = QTimer(self, singleShot=True, interval=300)
        self._reload_timer.timeout.connect(self._reload_html)

        self._watcher = QFileSystemWatcher(self)
        self._watcher.fileChanged.connect(self._on_file_changed)

        self.render_page = QWebEnginePage(self)
        rs = self.render_page.settings()
        rs.setAttribute(QWebEngineSettings.WebAttribute.PrintElementBackgrounds, True)
        rs.setAttribute(QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True)
        self.render_page.loadFinished.connect(self._on_render_page_loaded)
        self.render_page.pdfPrintingFinished.connect(self._on_pdf_printed)

        self._build_ui()
        self._apply_settings_to_ui()
        self._apply_theme()
        self._loading_ui = False

        QTimer.singleShot(0, self._load_html_from_settings)

    # ------------------------------------------------------------------ UI
    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(10, 8, 10, 6)
        root.setSpacing(6)

        # ---- top bar: files + export ----
        top = QGridLayout()
        top.setHorizontalSpacing(8)
        top.setVerticalSpacing(6)
        root.addLayout(top)

        self.html_edit = QLineEdit(readOnly=True, placeholderText="Select an HTML file...")
        self.btn_html = QPushButton("Select HTML...")
        self.btn_html.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_html.clicked.connect(self._pick_html)

        self.out_edit = QLineEdit(readOnly=True, placeholderText="Select an output folder...")
        self.btn_out = QPushButton("Output folder...")
        self.btn_out.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_out.clicked.connect(self._pick_output_dir)

        self.name_edit = QLineEdit(placeholderText="file name (default: same as HTML)")
        self.name_edit.textChanged.connect(self._on_name_changed)

        self.btn_export = QPushButton("Export PDF")
        self.btn_export.setObjectName("btn_primary")
        self.btn_export.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_export.setStyleSheet("font-weight: 700; padding: 6px 18px;")
        self.btn_export.clicked.connect(self._export)

        self.btn_view_editor = QPushButton("View in Editor")
        self.btn_view_editor.setObjectName("studio_view_editor_btn")
        self.btn_view_editor.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_view_editor.setEnabled(False)
        self.btn_view_editor.setToolTip("Open the saved PDF directly in MrCoopersPDF")
        self.btn_view_editor.clicked.connect(self._view_in_editor)

        self.btn_open_dir = QPushButton("Open folder")
        self.btn_open_dir.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_open_dir.clicked.connect(self._open_output_dir)

        chk_row = QHBoxLayout()
        chk_row.setContentsMargins(0, 0, 0, 0)
        chk_row.setSpacing(12)
        self.chk_view_editor = QCheckBox("View in editor after export")
        self.chk_view_editor.toggled.connect(
            lambda v: self._set("view_in_editor_after_export", v, render=False)
        )
        self.chk_open = QCheckBox("Open externally after export")
        self.chk_open.toggled.connect(
            lambda v: self._set("open_after_export", v, render=False)
        )
        chk_row.addWidget(self.chk_view_editor)
        chk_row.addWidget(self.chk_open)
        chk_row.addStretch(1)

        top.addWidget(QLabel("HTML file:"), 0, 0)
        top.addWidget(self.html_edit, 0, 1)
        top.addWidget(self.btn_html, 0, 2)
        top.addWidget(QLabel("PDF name:"), 0, 3)
        top.addWidget(self.name_edit, 0, 4)
        top.addWidget(self.btn_export, 0, 5, 2, 1)
        top.addWidget(self.btn_view_editor, 0, 6, 2, 1)

        top.addWidget(QLabel("Output folder:"), 1, 0)
        top.addWidget(self.out_edit, 1, 1)
        top.addWidget(self.btn_out, 1, 2)
        top.addLayout(chk_row, 1, 3)
        top.addWidget(self.btn_open_dir, 1, 4)
        top.setColumnStretch(1, 3)
        top.setColumnStretch(4, 2)

        # ---- inline export result banner ----
        self.result_banner = _StudioResultBanner(self)
        self.result_banner.view_in_editor_requested.connect(self._view_in_editor)
        self.result_banner.open_folder_requested.connect(self._open_output_dir)
        root.addWidget(self.result_banner)

        # ---- main splitter ----
        self.splitter = QSplitter(Qt.Orientation.Horizontal)
        root.addWidget(self.splitter, 1)

        self.splitter.addWidget(self._build_settings_panel())
        self.splitter.addWidget(self._build_html_panel())
        self.splitter.addWidget(self._build_pdf_panel())
        self.splitter.setStretchFactor(0, 0)
        self.splitter.setStretchFactor(1, 1)
        self.splitter.setStretchFactor(2, 1)
        self.splitter.setCollapsible(0, False)
        self.splitter.splitterMoved.connect(self._on_splitter_moved)

        # ---- status bar ----
        self.status = QStatusBar(self)
        self.status_label = QLabel("Ready")
        self.status.addWidget(self.status_label)
        self.page_label = QLabel("")
        self.status.addPermanentWidget(self.page_label)
        root.addWidget(self.status)

    def _build_settings_panel(self) -> QWidget:
        inner = QWidget()
        inner.setObjectName("scroll_inner")
        lay = QVBoxLayout(inner)
        lay.setContentsMargins(4, 4, 8, 4)

        # Page group
        g = QGroupBox()
        f = QFormLayout(g)
        self.cb_size = SafeComboBox()
        self.cb_size.addItems(list(PAGE_SIZES.keys()))
        self.cb_size.currentTextChanged.connect(lambda v: self._set("page_size", v))
        self.cb_orient = SafeComboBox()
        self.cb_orient.addItems(["Portrait", "Landscape"])
        self.cb_orient.currentTextChanged.connect(lambda v: self._set("orientation", v))
        f.addRow("Size", self.cb_size)
        f.addRow("Orientation", self.cb_orient)

        self.sp_margins = {}
        for key, label in (
            ("margin_top", "Margin top (mm)"),
            ("margin_right", "Margin right (mm)"),
            ("margin_bottom", "Margin bottom (mm)"),
            ("margin_left", "Margin left (mm)"),
        ):
            sp = SafeDoubleSpinBox()
            sp.setRange(0, 80)
            sp.setDecimals(1)
            sp.setSingleStep(1)
            sp.valueChanged.connect(lambda v, k=key: self._set(k, float(v)))
            self.sp_margins[key] = sp
            f.addRow(label, sp)

        self.sp_scale = SafeSpinBox()
        self.sp_scale.setRange(25, 200)
        self.sp_scale.setSuffix(" %")
        self.sp_scale.setSingleStep(5)
        self.sp_scale.valueChanged.connect(lambda v: self._set("scale", int(v)))
        f.addRow("Content scale", self.sp_scale)
        lay.addWidget(g)

        # Rendering group
        g2 = QGroupBox()
        v2 = QVBoxLayout(g2)
        self.chk_bg = QCheckBox("Print backgrounds")
        self.chk_bg.toggled.connect(lambda v: self._set("print_backgrounds", v))
        self.chk_exact = QCheckBox("Exact colours (no printer colour saving)")
        self.chk_exact.toggled.connect(lambda v: self._set("exact_colors", v))
        self.chk_flat = QCheckBox("Flatten page chrome (full width, no card/shadow/padding)")
        self.chk_flat.toggled.connect(lambda v: self._set("flatten_chrome", v))
        for w in (self.chk_bg, self.chk_exact, self.chk_flat):
            v2.addWidget(w)
        lay.addWidget(g2)

        # Columns group
        gc = QGroupBox()
        fc = QFormLayout(gc)
        self.sp_cols = SafeSpinBox()
        self.sp_cols.setRange(1, 3)
        self.sp_cols.setToolTip("Flow the page content into 1-3 newspaper-style columns")
        self.sp_cols.valueChanged.connect(lambda v: self._set("columns", int(v)))
        self.cb_grid = SafeComboBox()
        self.cb_grid.addItems(["Auto (as designed)", "1", "2", "3"])
        self.cb_grid.setToolTip(
            "Force every top-level CSS grid (card grids etc.) to this many columns"
        )
        self.cb_grid.currentIndexChanged.connect(lambda i: self._set("grid_columns", int(i)))
        self.cb_heading = SafeComboBox()
        self.cb_heading.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_heading.setMinimumContentsLength(18)
        self.cb_heading.setToolTip(
            "Keep everything down to this heading as it is, and start the columns below it"
        )
        self.cb_heading.addItem("Off (use page numbers)", "")
        self.cb_heading.currentIndexChanged.connect(lambda _: self._on_heading_picked())
        self.ed_col_pages = QLineEdit()
        self.ed_col_pages.setPlaceholderText("all  |  3-5  |  last 3  |  4-  |  1,3-4")
        self.ed_col_pages.setToolTip(
            "Which pages get the columns. Page numbers refer to the single-column "
            "layout: the content that sits on those pages is re-flowed into columns, "
            "so the final PDF may have fewer pages.\n"
            "Examples: all, 3-5, last 3, first 2, 4-, 1,3-4"
        )
        self.ed_col_pages.textChanged.connect(lambda v: self._set("column_pages", v.strip()))
        self.chk_col_newpage = QCheckBox("Column sections start/end on a new page")
        self.chk_col_newpage.toggled.connect(lambda v: self._set("column_new_page", v))
        self.sp_gap = SafeDoubleSpinBox()
        self.sp_gap.setRange(0, 30)
        self.sp_gap.setDecimals(1)
        self.sp_gap.setSuffix(" mm")
        self.sp_gap.valueChanged.connect(lambda v: self._set("column_gap", float(v)))
        self.ed_col_target = QLineEdit()
        self.ed_col_target.setPlaceholderText("body")
        self.ed_col_target.setToolTip("CSS selector of the element that gets the columns")
        self.ed_col_target.textChanged.connect(lambda v: self._set("column_target", v))
        self.ed_col_span = QLineEdit()
        self.ed_col_span.setToolTip("Elements that stretch across all columns")
        self.ed_col_span.textChanged.connect(lambda v: self._set("column_span_selectors", v))
        fc.addRow("Page columns (1-3)", self.sp_cols)
        fc.addRow("Start columns after", self.cb_heading)
        fc.addRow("Apply to pages", self.ed_col_pages)
        fc.addRow(self.chk_col_newpage)
        fc.addRow("Card-grid columns", self.cb_grid)
        fc.addRow("Column gap", self.sp_gap)
        fc.addRow("Columns on element", self.ed_col_target)
        fc.addRow("Span all columns", self.ed_col_span)
        lay.addWidget(gc)

        # Page numbers group
        gp = QGroupBox()
        fp = QFormLayout(gp)
        self.chk_pn = QCheckBox("Add page numbers")
        self.chk_pn.toggled.connect(lambda v: self._set("page_numbers", v))
        self.cb_pn_fmt = SafeComboBox()
        self.cb_pn_fmt.addItems(list(PAGE_NUMBER_FORMATS.keys()))
        self.cb_pn_fmt.currentTextChanged.connect(lambda v: self._set("page_number_format", v))
        self.cb_pn_pos = SafeComboBox()
        self.cb_pn_pos.addItems(list(PAGE_NUMBER_BOXES.keys()))
        self.cb_pn_pos.currentTextChanged.connect(lambda v: self._set("page_number_position", v))
        self.sp_pn_size = SafeSpinBox()
        self.sp_pn_size.setRange(6, 24)
        self.sp_pn_size.setSuffix(" pt")
        self.sp_pn_size.valueChanged.connect(lambda v: self._set("page_number_size", int(v)))
        fp.addRow(self.chk_pn)
        fp.addRow("Format", self.cb_pn_fmt)
        fp.addRow("Position", self.cb_pn_pos)
        fp.addRow("Font size", self.sp_pn_size)
        lay.addWidget(gp)

        # Page breaks group
        g3 = QGroupBox()
        v3 = QVBoxLayout(g3)
        self.chk_avoid = QCheckBox("Keep these elements from splitting across pages")
        self.chk_avoid.toggled.connect(lambda v: self._set("avoid_breaks", v))
        self.txt_avoid = QPlainTextEdit()
        self.txt_avoid.setPlaceholderText("CSS selectors, comma separated")
        self.txt_avoid.setFixedHeight(80)
        self.txt_avoid.textChanged.connect(
            lambda: self._set("avoid_break_selectors", self.txt_avoid.toPlainText())
        )
        self.chk_forced = QCheckBox("Ignore forced page breaks (less blank space)")
        self.chk_forced.setToolTip("Drop the HTML file's own 'start a new page here' rules")
        self.chk_forced.toggled.connect(lambda v: self._set("ignore_forced_breaks", v))
        v3.addWidget(self.chk_forced)
        v3.addWidget(self.chk_avoid)
        v3.addWidget(self.txt_avoid)
        lay.addWidget(g3)

        # Hide
        g4 = QGroupBox()
        v4 = QVBoxLayout(g4)
        self.txt_hide = QLineEdit()
        self.txt_hide.setPlaceholderText("Hide in PDF, e.g. .quiz-header, button, nav")
        self.txt_hide.textChanged.connect(lambda v: self._set("hide_selectors", v))
        v4.addWidget(self.txt_hide)
        lay.addWidget(g4)

        # Custom CSS
        g5 = QGroupBox()
        v5 = QVBoxLayout(g5)
        self.txt_css = QPlainTextEdit()
        self.txt_css.setStyleSheet("font-family: Consolas, 'Courier New', monospace;")
        self.txt_css.setMinimumHeight(140)
        self.txt_css.setPlaceholderText("Custom CSS (PDF only)")
        self.txt_css.textChanged.connect(
            lambda: self._set("custom_css", self.txt_css.toPlainText())
        )
        v5.addWidget(self.txt_css)
        lay.addWidget(g5)

        self.btn_reset = QPushButton("Reset page / rendering settings")
        self.btn_reset.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reset.clicked.connect(self._reset_settings)
        lay.addWidget(self.btn_reset)
        lay.addStretch(1)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setWidget(inner)
        scroll.setMinimumWidth(320)
        return scroll

    def _build_html_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        self.lbl_html_head = QLabel("HTML preview (as in a browser)")
        self.lbl_html_head.setStyleSheet("font-weight: 700;")
        head.addWidget(self.lbl_html_head)
        head.addStretch(1)
        self.btn_reload = QPushButton("Reload")
        self.btn_reload.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_reload.clicked.connect(self._reload_html)
        head.addWidget(self.btn_reload)
        v.addLayout(head)
        self.html_view = QWebEngineView()
        self.html_view.settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessFileUrls, True
        )
        v.addWidget(self.html_view, 1)
        return w

    def _build_pdf_panel(self) -> QWidget:
        w = QWidget()
        v = QVBoxLayout(w)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(4)
        head = QHBoxLayout()
        head.setContentsMargins(4, 2, 4, 2)
        self.lbl_pdf_head = QLabel("PDF preview (live)")
        self.lbl_pdf_head.setStyleSheet("font-weight: 700;")
        head.addWidget(self.lbl_pdf_head)
        head.addStretch(1)
        head.addWidget(QLabel("Zoom:"))
        self.cb_pdf_zoom = SafeComboBox()
        self.cb_pdf_zoom.addItems(["Fit width", "Fit page", "75%", "100%", "125%", "150%"])
        self.cb_pdf_zoom.currentTextChanged.connect(self._on_pdf_zoom_changed)
        head.addWidget(self.cb_pdf_zoom)
        v.addLayout(head)

        self.pdf_doc = QPdfDocument(self)
        self.pdf_doc.statusChanged.connect(self._on_pdf_status)
        self.pdf_view = QPdfView()
        self.pdf_view.setDocument(self.pdf_doc)
        self.pdf_view.setPageMode(QPdfView.PageMode.MultiPage)
        self.pdf_view.setPageSpacing(12)
        self.pdf_view.setDocumentMargins(QMargins(12, 12, 12, 12))
        v.addWidget(self.pdf_view, 1)
        return w

    # ------------------------------------------------------- theme
    def update_theme(self, dark: bool) -> None:
        self._dark_mode = bool(dark)
        self._apply_theme()

    def _apply_theme(self) -> None:
        dark = self._dark_mode
        bg_base = BG_BASE if dark else _LN
        bg_card = BG_CARD if dark else _LC
        bg_inp = BG_INPUT if dark else _LI
        bg_side = BG_SIDE if dark else "#E9EFEC"
        brd = BORDER if dark else _LO
        fg = TEXT_PRI if dark else _LP
        sec = TEXT_SEC if dark else _LQ
        accent = ACCENT if dark else _LA

        self.setStyleSheet(
            f"QDialog#html_pdf_studio_dialog {{ background: {bg_base}; color: {fg}; }}"
            f"QDoubleSpinBox {{ background: {bg_inp}; border: 1px solid {brd}; border-radius: 6px; padding: 6px 10px; color: {fg}; font-size: 10.5pt; min-height: 22px; }}"
            f"QDoubleSpinBox:focus {{ border: 1px solid {accent}; }}"
            f"QPlainTextEdit {{ background: {bg_inp}; border: 1px solid {brd}; border-radius: 6px; padding: 8px; color: {fg}; font-size: 10pt; }}"
            f"QPlainTextEdit:focus {{ border: 1px solid {accent}; }}"
            f"QPushButton#studio_view_editor_btn {{ background: #10B981; color: #FFFFFF; border: 1px solid #059669; border-radius: 6px; font-weight: 700; padding: 6px 16px; }}"
            f"QPushButton#studio_view_editor_btn:hover:enabled {{ background: #059669; }}"
            f"QPushButton#studio_view_editor_btn:disabled {{ background: {'#3A3D40' if dark else '#CBD5E1'}; border-color: {'#4A4D50' if dark else '#CBD5E1'}; color: {'#777777' if dark else '#94A3B8'}; }}"
            f"QGroupBox {{ margin-top: 0px; padding-top: 6px; }}"
            f"QStatusBar {{ background: {bg_side}; border-top: 1px solid {brd}; color: {sec}; }}"
            f"QPdfView {{ background: {bg_card}; border: 1px solid {brd}; border-radius: 4px; }}"
        )

        self.btn_html.setIcon(svg_icon(SVG_FILE_CODE, color=fg, size=15))
        self.btn_out.setIcon(svg_icon(SVG_FOLDER, color=fg, size=15))
        self.btn_open_dir.setIcon(svg_icon(SVG_FOLDER, color=fg, size=15))
        self.btn_export.setIcon(svg_icon(SVG_SAVE, color="#FFFFFF", size=15))
        self.btn_view_editor.setIcon(
            svg_icon(SVG_EYE, color="#FFFFFF" if self.btn_view_editor.isEnabled() else sec, size=15)
        )
        self.btn_reload.setIcon(svg_icon(SVG_REFRESH, color=fg, size=14))
        self.btn_reset.setIcon(svg_icon(SVG_HISTORY, color=fg, size=14))

        dpr = self.devicePixelRatioF() if hasattr(self, "devicePixelRatioF") else 1.0
        self.result_banner.update_theme(dark, dpr=dpr if dpr > 0 else 1.0)

    # ------------------------------------------------------- settings <-> UI
    def _apply_settings_to_ui(self) -> None:
        s = self.s
        self.html_edit.setText(s["html_path"])
        self.out_edit.setText(s["output_dir"])
        self.name_edit.setText(s["output_name"])
        self.chk_open.setChecked(bool(s["open_after_export"]))
        self.chk_view_editor.setChecked(bool(s.get("view_in_editor_after_export", False)))
        self.cb_size.setCurrentText(s["page_size"])
        self.cb_orient.setCurrentText(s["orientation"])
        for k, sp in self.sp_margins.items():
            sp.setValue(float(s[k]))
        self.sp_scale.setValue(int(s["scale"]))
        self.sp_cols.setValue(int(s["columns"]))
        self.cb_grid.setCurrentIndex(max(0, min(3, int(s["grid_columns"]))))
        self.sp_gap.setValue(float(s["column_gap"]))
        self.ed_col_pages.setText(s["column_pages"])
        self.chk_col_newpage.setChecked(bool(s["column_new_page"]))
        self.ed_col_target.setText(s["column_target"])
        self.ed_col_span.setText(s["column_span_selectors"])
        self.chk_pn.setChecked(bool(s["page_numbers"]))
        self.cb_pn_fmt.setCurrentText(s["page_number_format"])
        self.cb_pn_pos.setCurrentText(s["page_number_position"])
        self.sp_pn_size.setValue(int(s["page_number_size"]))
        self.chk_bg.setChecked(bool(s["print_backgrounds"]))
        self.chk_exact.setChecked(bool(s["exact_colors"]))
        self.chk_flat.setChecked(bool(s["flatten_chrome"]))
        self.chk_forced.setChecked(bool(s["ignore_forced_breaks"]))
        self.chk_avoid.setChecked(bool(s["avoid_breaks"]))
        self.txt_avoid.setPlainText(s["avoid_break_selectors"])
        self.txt_hide.setText(s["hide_selectors"])
        self.txt_css.setPlainText(s["custom_css"])
        self.cb_pdf_zoom.setCurrentText(s["pdf_zoom"])
        self._on_pdf_zoom_changed(s["pdf_zoom"])
        sizes = s.get("splitter_sizes") or DEFAULTS["splitter_sizes"]
        self.splitter.setSizes([int(x) for x in sizes])

    def _set(self, key: str, value, render: bool = True) -> None:
        if self._loading_ui:
            return
        if self.s.get(key) == value:
            return
        self.s[key] = value
        self._save_timer.start()
        if render:
            self.schedule_render()

    def _reset_settings(self) -> None:
        keep = {
            k: self.s[k]
            for k in (
                "html_path",
                "output_dir",
                "output_name",
                "open_after_export",
                "view_in_editor_after_export",
                "pdf_zoom",
                "splitter_sizes",
            )
        }
        self.s = copy.deepcopy(DEFAULTS)
        self.s.update(keep)
        self._loading_ui = True
        self._apply_settings_to_ui()
        self._loading_ui = False
        self._save_timer.start()
        self.schedule_render()

    def _on_splitter_moved(self) -> None:
        self.s["splitter_sizes"] = self.splitter.sizes()
        self._save_timer.start()

    def _on_name_changed(self, text: str) -> None:
        self._set("output_name", text.strip(), render=False)

    def _on_pdf_zoom_changed(self, text: str) -> None:
        if text == "Fit width":
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        elif text == "Fit page":
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.FitInView)
        else:
            self.pdf_view.setZoomMode(QPdfView.ZoomMode.Custom)
            self.pdf_view.setZoomFactor(int(text.rstrip("%")) / 100)
        self._set("pdf_zoom", text, render=False)

    # ------------------------------------------------------------- files
    def load_html_file(self, path: str) -> None:
        """Load a new HTML file into the already-open Studio dialog."""
        if not path or not Path(path).is_file():
            return
        norm_path = os.path.normpath(os.path.abspath(path))
        prev_html = self.s.get("html_path", "")
        self.s["html_path"] = norm_path
        self.html_edit.setText(norm_path)
        if not prev_html or os.path.normcase(prev_html) != os.path.normcase(norm_path):
            self.s["output_name"] = ""
            self.name_edit.blockSignals(True)
            self.name_edit.setText("")
            self.name_edit.blockSignals(False)
        if not self.s["output_dir"] or not Path(self.s["output_dir"]).is_dir():
            self.s["output_dir"] = str(Path(norm_path).parent)
            self.out_edit.setText(self.s["output_dir"])
        self._last_exported_path = ""
        self._ana = None
        self._ana_key = None
        self.btn_view_editor.setEnabled(False)
        self.result_banner.setVisible(False)
        self._save_timer.start()
        self._load_html_from_settings()

    def _pick_html(self) -> None:
        start = self.s["html_path"] or str(Path.home())
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Select HTML file",
            start,
            "HTML files (*.html *.htm *.xhtml);;All files (*)",
        )
        if not path:
            return
        self.load_html_file(path)

    def _pick_output_dir(self) -> None:
        start = self.s["output_dir"] or self.s["html_path"] or str(Path.home())
        if Path(start).is_file():
            start = str(Path(start).parent)
        d = QFileDialog.getExistingDirectory(self, "Select output folder", start)
        if not d:
            return
        self.s["output_dir"] = d
        self.out_edit.setText(d)
        self._save_timer.start()

    def _open_output_dir(self) -> None:
        d = self.s["output_dir"]
        if d and Path(d).is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(d))

    def _output_path(self) -> Path | None:
        if not self.s["output_dir"] or not self.s["html_path"]:
            return None
        name = self.s["output_name"].strip() or Path(self.s["html_path"]).stem
        if not name.lower().endswith(".pdf"):
            name += ".pdf"
        return Path(self.s["output_dir"]) / name

    # ----------------------------------------------------------- HTML load
    def _load_html_from_settings(self) -> None:
        path = self.s["html_path"]
        if not path or not Path(path).is_file():
            self.status_label.setText("Select an HTML file to begin.")
            return
        if self._watcher.files():
            self._watcher.removePaths(self._watcher.files())
        self._watcher.addPath(path)
        self._reload_html()

    def _reload_html(self) -> None:
        path = self.s["html_path"]
        if not path or not Path(path).is_file():
            return
        url = QUrl.fromLocalFile(path)
        self._render_page_ready = False
        self._ana = None
        self._ana_key = None
        self.setWindowTitle(f"HTML to PDF Studio — {Path(path).name}")
        self.status_label.setText("Loading HTML...")
        self.html_view.setUrl(url)
        self.render_page.setUrl(url)

    def _on_file_changed(self, path: str) -> None:
        if Path(path).exists() and path not in self._watcher.files():
            self._watcher.addPath(path)
        self._reload_timer.start()

    def _on_render_page_loaded(self, ok: bool) -> None:
        if not ok:
            self.status_label.setText("Failed to load HTML.")
            return
        self._render_page_ready = True
        self._load_gen += 1
        self._ana = None
        self._ana_key = None
        self._list_headings()
        self._render_timer.start(350)

    # -------------------------------------------------------------- render
    def schedule_render(self) -> None:
        self._render_timer.start()
        self.status_label.setText("Updating preview...")

    def _on_heading_picked(self) -> None:
        title = self.cb_heading.currentData() or ""
        self.ed_col_pages.setEnabled(not title)
        self.chk_col_newpage.setEnabled(not title)
        self._set("column_after_heading", title)

    def _after_heading(self) -> str:
        return self.s["column_after_heading"] if int(self.s["columns"]) > 1 else ""

    def _list_headings(self) -> None:
        def got(result):
            if not isValid(self):
                return
            titles = json.loads(result or "[]")
            saved = self.s["column_after_heading"]
            self.cb_heading.blockSignals(True)
            self.cb_heading.clear()
            self.cb_heading.addItem("Off (use page numbers)", "")
            for title in dict.fromkeys(titles):
                self.cb_heading.addItem(title, title)
            self.cb_heading.setCurrentIndex(max(0, self.cb_heading.findData(saved)))
            self.cb_heading.blockSignals(False)
            self._on_heading_picked()  # drops a saved heading that this file doesn't have

        self._headings_cb = got
        self.render_page.runJavaScript(JS_LIB + "window.__pdfs.headings();", 0, self._headings_cb)

    def _is_scoped(self) -> bool:
        return int(self.s["columns"]) > 1 and not spec_is_all(self.s["column_pages"])

    def _block_selectors(self) -> tuple[str, str]:
        avoid_sel = self.s["avoid_break_selectors"].strip().strip(",") if self.s["avoid_breaks"] else ""
        span_sel = self.s["column_span_selectors"].strip().strip(",")
        return avoid_sel, span_sel

    def _js_apply(self, css: str, runs, heading: str = "") -> str:
        mark = int(self.s["grid_columns"]) > 0
        avoid_sel, span_sel = self._block_selectors()
        return (
            JS_LIB
            + f"window.__pdfs.apply({json.dumps(css)}, "
            f"{json.dumps(self.s['column_target'].strip() or 'body')}, "
            f"{'true' if mark else 'false'}, {json.dumps(runs)}, "
            f"{json.dumps(avoid_sel)}, {json.dumps(span_sel)}, {json.dumps(heading)});"
        )

    def _start_render(self) -> None:
        if not self._render_page_ready:
            return
        if self._busy:
            self._again = True
            return
        self._busy = True
        self._again = False
        self._render_token += 1
        self._col_note = ""

        self.render_page.settings().setAttribute(
            QWebEngineSettings.WebAttribute.PrintElementBackgrounds,
            bool(self.s["print_backgrounds"]),
        )
        if self._is_scoped() and not self._after_heading():
            self._run_analysis()
        else:
            self._apply_final(None)

    def _analysis_key(self) -> str:
        data = {k: self.s[k] for k in ANALYSIS_KEYS}
        return json.dumps(data, sort_keys=True) + f"#{self._load_gen}"

    def _run_analysis(self) -> None:
        key = self._analysis_key()
        if key == self._ana_key and self._ana is not None:
            self._after_analysis()
            return
        self._stage = "analysis"
        self.status_label.setText("Measuring page breaks...")
        css = build_pdf_css(self.s, "analysis")
        mark = int(self.s["grid_columns"]) > 0
        avoid_sel, span_sel = self._block_selectors()
        js = (
            JS_LIB
            + f"window.__pdfs.analyze({json.dumps(css)}, "
            f"{json.dumps(self.s['column_target'].strip() or 'body')}, "
            f"{'true' if mark else 'false'}, "
            f"{json.dumps(avoid_sel)}, {json.dumps(span_sel)});"
        )
        token = self._render_token

        def got(n):
            if not isValid(self) or token != self._render_token:
                return
            self._nblocks = int(n or 0)
            QTimer.singleShot(150, lambda t=token: self._print(t))

        self._js_cb = got
        self.render_page.runJavaScript(js, 0, self._js_cb)

    def _on_analysis_printed(self, file_path: str, success: bool) -> None:
        total, block_page = 0, {}
        if success:
            try:
                with fitz.open(file_path) as doc:
                    total = doc.page_count
                    for pg in range(total):
                        text = str(doc[pg].get_text("text") or "")
                        for m in re.finditer(r"PGMK\s*(\d+)\s*Z", text):
                            block_page.setdefault(int(m.group(1)), pg + 1)
            except Exception as exc:
                print(f"Page analysis failed: {exc}", file=sys.stderr)
                success = False
        try:
            os.remove(file_path)
        except OSError:
            pass
        if not success or total == 0:
            self._busy = False
            self.status_label.setText("Page analysis failed.")
            if self._again:
                self._start_render()
            return
        self._ana_key = self._analysis_key()
        self._ana = (total, block_page, self._nblocks)
        if self._again:
            self._busy = False
            self._start_render()
            return
        self._after_analysis()

    def _after_analysis(self) -> None:
        total, block_page, n = self._ana  # type: ignore[misc]
        spec = self.s["column_pages"]
        cols = int(self.s["columns"])
        sel = parse_page_spec(spec, total)
        runs: list[list[int]] = []
        if sel is None:
            self._col_note = "invalid page range - columns not applied"
        elif not block_page:
            self._col_note = "page boundaries not detected - columns not applied"
        elif not sel:
            self._col_note = f"no pages matched '{spec}' (document has {total} original pages)"
        else:
            page_of, last = [], 1
            for i in range(n):
                last = block_page.get(i, last)
                page_of.append(last)
            chosen = [i for i in range(n) if page_of[i] in sel]
            for i in chosen:
                if runs and i == runs[-1][1] + 1:
                    runs[-1][1] = i
                else:
                    runs.append([i, i])
            shown = format_pages(sel)
            if chosen:
                self._col_note = f"{cols} columns on original pages {shown} (of {total})"
            else:
                self._col_note = f"no blocks found on original pages {shown} (of {total})"
        self._apply_final(runs)

    def _apply_final(self, runs) -> None:
        self._stage = "final"
        heading = self._after_heading()
        if heading:
            mode = "after"
            self._col_note = f"{int(self.s['columns'])} columns after '{heading}'"
        elif runs is None:
            mode = "normal"
        elif runs:
            mode = "scoped"
        else:
            mode = "plain"
        css = build_pdf_css(self.s, mode)
        js = self._js_apply(css, runs or None, heading)
        token = self._render_token

        def done(_r):
            if not isValid(self) or token != self._render_token:
                return
            QTimer.singleShot(150, lambda t=token: self._print(t))

        self._js_cb = done
        self.render_page.runJavaScript(js, 0, self._js_cb)

    def _print(self, token: int | None = None) -> None:
        if token is not None and token != self._render_token:
            return
        self._tmp_counter += 1
        self._tmp_pdf = os.path.join(self._tmp_dir, f"preview_{self._tmp_counter}.pdf")
        self.render_page.printToPdf(self._tmp_pdf, build_page_layout(self.s))

    def _on_pdf_printed(self, file_path: str, success: bool) -> None:
        if self._stage == "analysis":
            self._on_analysis_printed(file_path, success)
            return
        self._busy = False
        data = b""
        if success:
            try:
                with open(file_path, "rb") as f:
                    data = f.read()
            except OSError:
                success = False
        try:
            os.remove(file_path)
        except OSError:
            pass

        if not success or not data:
            self.status_label.setText("PDF rendering failed.")
            self._export_pending = False
        else:
            self._last_pdf = data
            self._show_pdf(data)
            note = f" - {self._col_note}" if self._col_note else ""
            self.status_label.setText("Preview up to date" + note)

        if self._again:
            self._start_render()
            return
        if self._export_pending and self._last_pdf:
            self._export_pending = False
            self._write_export()

    def _show_pdf(self, data: bytes) -> None:
        self._saved_scroll = self.pdf_view.verticalScrollBar().value()
        buf = QBuffer(self)
        buf.setData(QByteArray(data))
        buf.open(QIODevice.OpenModeFlag.ReadOnly)
        old = self._pdf_buffer
        self.pdf_doc.load(buf)
        self._pdf_buffer = buf
        if old is not None:
            old.deleteLater()

    def _on_pdf_status(self, status) -> None:
        if status == QPdfDocument.Status.Ready:
            n = self.pdf_doc.pageCount()
            self.page_label.setText(f"{n} page{'s' if n != 1 else ''}")
            QTimer.singleShot(
                30, lambda: self.pdf_view.verticalScrollBar().setValue(self._saved_scroll)
            )

    # -------------------------------------------------------------- export
    def _export(self) -> None:
        if not self.s["html_path"]:
            QMessageBox.information(self, "Export", "Please select an HTML file first.")
            return
        if not self.s["output_dir"]:
            self._pick_output_dir()
            if not self.s["output_dir"]:
                return
        self._export_pending = True
        self._render_timer.stop()
        if self._busy:
            self._again = True
        else:
            self._start_render()
        self.status_label.setText("Exporting...")

    def _write_export(self) -> None:
        out = self._output_path()
        if out is None:
            return
        tmp_path: Path | None = None
        try:
            out.parent.mkdir(parents=True, exist_ok=True)
            self.before_write_pdf.emit(str(out))
            fd, tmp_str = tempfile.mkstemp(prefix=".html2pdf_", suffix=".pdf", dir=str(out.parent))
            tmp_path = Path(tmp_str)
            with os.fdopen(fd, "wb") as fh:
                fh.write(self._last_pdf)
            for attempt in range(5):
                try:
                    os.replace(tmp_path, out)
                    tmp_path = None
                    break
                except PermissionError:
                    if attempt == 4 or sys.platform != "win32":
                        raise
                    time.sleep(0.05)
        except OSError as exc:
            if tmp_path is not None:
                with contextlib.suppress(OSError):
                    tmp_path.unlink(missing_ok=True)
            QMessageBox.critical(self, "Export failed", str(exc))
            self.status_label.setText("Export failed.")
            return

        self._last_exported_path = str(out)
        self.btn_view_editor.setEnabled(True)
        self.btn_view_editor.setIcon(svg_icon(SVG_EYE, color="#FFFFFF", size=15))
        self.result_banner.show_saved(out)
        self.status_label.setText(f"Saved: {out}")

        if self.s["open_after_export"]:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(out)))

        if self.s.get("view_in_editor_after_export"):
            self._view_in_editor()
            return

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Information)
        box.setWindowTitle("PDF Saved")
        box.setText(f"Saved PDF to:\n{out}")
        btn_view = box.addButton("View in Editor", QMessageBox.ButtonRole.AcceptRole)
        btn_stay = box.addButton("Stay in Studio", QMessageBox.ButtonRole.RejectRole)
        box.setDefaultButton(btn_view)
        box.exec()

        if box.clickedButton() == btn_view:
            self._view_in_editor()
        elif box.clickedButton() == btn_stay:
            pass

    def _view_in_editor(self) -> None:
        if not self._last_exported_path or not os.path.isfile(self._last_exported_path):
            return
        target = self._last_exported_path
        self.open_pdf_in_editor.emit(target)
        self.accept()

    # --------------------------------------------------------------- close
    def _cleanup(self) -> None:
        if self._cleaned_up:
            return
        self._cleaned_up = True
        self._render_token += 1
        self._js_cb = None
        self._render_timer.stop()
        self._save_timer.stop()
        self._reload_timer.stop()
        if self._watcher.files():
            self._watcher.removePaths(self._watcher.files())
        self.s["splitter_sizes"] = self.splitter.sizes()
        save_settings(self.s)
        with contextlib.suppress(Exception):
            self.render_page.setUrl(QUrl("about:blank"))
        with contextlib.suppress(Exception):
            self.html_view.setUrl(QUrl("about:blank"))
        with contextlib.suppress(Exception):
            self.pdf_doc.close()
        try:
            for fn in os.listdir(self._tmp_dir):
                os.remove(os.path.join(self._tmp_dir, fn))
            os.rmdir(self._tmp_dir)
        except OSError:
            pass

    def done(self, result: int) -> None:
        self._cleanup()
        super().done(result)

    def closeEvent(self, event) -> None:
        self._cleanup()
        super().closeEvent(event)