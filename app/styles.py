# app/styles.py

"""MrCoopersPDF – stylesheet strings (dark + light themes)."""

import os
import tempfile

from app.constants import (
    ACCENT, ACCENT_H, ACCENT_P,
    BG_BASE, BG_SIDE, BG_CARD, BG_INPUT, BG_INNER,
    BORDER, TEXT_PRI, TEXT_SEC,
    _LA, _LAH, _LAP, _LB, _LS, _LC, _LI, _LN, _LO, _LP, _LQ,
)

_CHECK_SVG_CONTENT = """<svg xmlns="http://www.w3.org/2000/svg" width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="#FFFFFF" stroke-width="3.5" stroke-linecap="round" stroke-linejoin="round">
<polyline points="20 6 9 17 4 12"/>
</svg>"""

_CHECK_SVG_FILE = os.path.join(tempfile.gettempdir(), "MrCoopersPDF_check_white.svg")
try:
    with open(_CHECK_SVG_FILE, "w", encoding="utf-8") as _f:
        _f.write(_CHECK_SVG_CONTENT)
except Exception:
    pass
_CHECK_SVG_PATH = _CHECK_SVG_FILE.replace("\\", "/")

STYLE = f"""
/* ── Globals ─────────────────────────────────────────────────────────── */
QMainWindow {{ background: {BG_BASE}; }}
#central_widget {{ background: {BG_BASE}; }}
#content_area {{ background: {BG_INNER}; }}
QWidget     {{ background: transparent; color: {TEXT_PRI};
              font-family: "Segoe UI Variable Text", "Segoe UI", Arial, sans-serif; font-size: 11pt; }}
QDialog     {{ background: {BG_CARD}; color: {TEXT_PRI}; }}
QMenu       {{ background: #262626; color: {TEXT_PRI}; border: 1px solid {BORDER}; border-radius: 6px; padding: 4px; menu-scrollable: 1; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; margin: 2px 4px; background: transparent; }}
QMenu::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
QMenu::separator {{ height: 1px; background: {BORDER}; margin: 4px 6px; }}
QMenu::scroller {{ height: 18px; }}
QMenu::scroller:hover {{ background: #333333; }}
QMessageBox {{ background: {BG_CARD}; color: {TEXT_PRI}; }}
QToolTip    {{ background: #262626; color: {TEXT_PRI}; border: 1px solid {BORDER}; border-radius: 4px; padding: 4px 6px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

/* ── Sidebar ─────────────────────────────────────────────────────────── */
#sidebar    {{ background: {BG_SIDE}; border-right: 1px solid {BORDER}; }}
#sidebar QScrollBar:vertical, #sidebar QScrollBar:horizontal {{
    width: 0px; height: 0px; max-width: 0px; max-height: 0px;
    background: transparent; border: none;
}}
#brand_area {{ background: {BG_SIDE}; padding: 0; }}

#app_title {{ font-size: 14pt; font-weight: 700; color: #FFFFFF;
             background: transparent; padding: 0; }}
#app_sub   {{ font-size: 9.5pt; color: {TEXT_SEC};
             background: transparent; padding: 0; }}

#nav_sep   {{ background: {BORDER}; max-height: 1px; margin: 4px 12px 8px 12px; }}
#nav_group_sep {{ background: {BORDER}; max-height: 1px; margin: 0 8px 0 4px; }}

#nav_search {{ background: #1E1E1E; border: 1px solid {BORDER}; border-radius: 6px;
              color: {TEXT_PRI}; padding: 6px 10px; margin: 4px 12px 4px 12px; font-size: 10pt; }}
#nav_search:focus {{ border: 1px solid {ACCENT}; }}

#nav_list  {{ background: transparent; border: none; outline: none;
             color: #CCCCCC; font-size: 11pt; }}
#nav_list QScrollBar:vertical, #nav_list QScrollBar:horizontal {{
    width: 0px; height: 0px; max-width: 0px; max-height: 0px;
    background: transparent; border: none;
}}
#nav_list::item          {{ padding: 9px 12px; margin: 2px 8px; border-radius: 6px; }}
#nav_list::item:hover    {{ background: #333333; color: #FFFFFF; }}
#nav_list::item:selected {{ background: #264F78; border: 1px solid {ACCENT};
                           color: #FFFFFF; font-weight: 600; }}

#sidebar_footer {{ background: transparent; color: #888888;
                  font-size: 9pt; padding: 10px 16px; }}

#workspace_bar {{ background: {BG_SIDE}; border-bottom: 1px solid {BORDER}; }}
#workspace_title {{ font-size: 11pt; font-weight: 700; color: #FFFFFF; background: transparent; }}
#workspace_hint  {{ font-size: 9pt; color: {TEXT_SEC}; background: transparent; }}
#workspace_badge {{
    background: #264F78; border: 1px solid {ACCENT}; color: #FFFFFF;
    border-radius: 10px; padding: 4px 10px; font-size: 9pt; font-weight: 600;
}}
#quick_btn {{
    background: #333333; border: 1px solid {BORDER}; border-radius: 6px;
    padding: 6px 14px; min-height: 30px; font-size: 10pt; font-weight: 600; color: #FFFFFF;
}}
#quick_btn:hover   {{ background: #3C3F41; border-color: {ACCENT}; }}
#quick_btn:pressed {{ background: {ACCENT}; }}
#workspace_shell {{ background: {BG_BASE}; }}

/* ── Tool header ─────────────────────────────────────────────────────── */
#tool_header  {{ background: {BG_CARD}; border-bottom: 1px solid {BORDER};
                min-height: 68px; padding: 0 24px; }}
#th_icon      {{ background: #333333; border: 1px solid {BORDER}; border-radius: 8px; padding: 0; }}
#th_title     {{ font-size: 14pt; font-weight: 700; background: transparent;
                color: #FFFFFF; }}
#th_desc      {{ font-size: 10.5pt; background: transparent; color: {TEXT_SEC}; }}

/* ── Scroll inner ────────────────────────────────────────────────────── */
#scroll_inner {{ background: {BG_INNER}; }}

/* ── Action bar & small save button ──────────────────────────────────── */
#action_bar   {{ background: {BG_INNER}; border: none; }}

#btn_action_small {{
    background: {ACCENT}; color: #FFFFFF; border: 1px solid #005A9E;
    border-radius: 6px; font-size: 10pt; font-weight: 600;
    padding: 4px 16px; min-height: 24px;
}}
#btn_action_small:hover   {{ background: {ACCENT_H}; border-color: {ACCENT}; }}
#btn_action_small:pressed {{ background: {ACCENT_P}; }}
#btn_action_small:disabled {{ background: #3A3D40; border-color: #4A4D50; color: #777777; }}

/* ── Progress Bar ─────────────────────────────────────────────────────── */
QProgressBar {{
    background: #1E1E1E;
    border: 1px solid #444444;
    border-radius: 6px;
    text-align: center;
    color: #F0F0F0;
    font-size: 10pt;
    font-weight: 600;
    min-height: 20px;
    max-height: 20px;
}}
QProgressBar::chunk {{
    background: {ACCENT};
    border-radius: 5px;
}}

/* ── Primary button ──────────────────────────────────────────────────── */
#btn_primary {{
    background: {ACCENT}; color: #FFFFFF; border: 1px solid #005A9E;
    border-radius: 6px; font-size: 11pt; font-weight: 700;
    padding: 10px 24px; min-height: 40px;
}}
#btn_primary:hover   {{ background: {ACCENT_H}; }}
#btn_primary:pressed {{ background: {ACCENT_P}; }}
#btn_primary:disabled {{ background: #3A3D40; border-color: #4A4D50; color: #777777; }}

/* ── Secondary buttons ───────────────────────────────────────────────── */
QPushButton {{
    background: #3C3F41; border: 1px solid #555555;
    border-radius: 6px; padding: 6px 14px; color: {TEXT_PRI}; font-size: 10.5pt;
}}
QPushButton:hover   {{ background: #4F5254; border-color: {ACCENT}; color: #FFFFFF; }}
QPushButton:pressed {{ background: {ACCENT}; color: #FFFFFF; }}

#btn_danger {{
    background: #4A1D1D; color: #FCA5A5; font-size: 10.5pt;
    border: 1px solid #7F1D1D; border-radius: 6px; padding: 6px 14px;
}}
#btn_danger:hover {{ background: #5C2323; color: #FFFFFF; border-color: #B91C1C; }}

/* ── Section labels ──────────────────────────────────────────────────── */
#section_lbl {{
    font-size: 9pt; font-weight: 700; color: {TEXT_SEC};
    background: transparent; padding: 12px 0 4px 0;
    letter-spacing: 1px;
}}

/* ── Cards (GroupBox) ────────────────────────────────────────────────── */
QGroupBox {{
    background: {BG_CARD}; border: 1px solid {BORDER};
    border-radius: 8px; margin-top: 20px;
    padding: 16px 14px 12px 14px;
    font-size: 10pt; font-weight: 600; color: #CCCCCC;
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    padding: 2px 8px; left: 14px; top: -1px;
    background: {BG_CARD}; color: {TEXT_PRI};
}}
QGroupBox QWidget  {{ background: transparent; }}
QGroupBox QLabel   {{ background: transparent; }}
QGroupBox QLineEdit, QGroupBox QSpinBox,
QGroupBox QComboBox {{ background: {BG_INPUT}; }}
QGroupBox QCheckBox {{ background: transparent; }}
QGroupBox QCheckBox::indicator {{ background-color: {BG_INPUT}; }}

/* ── Checkboxes ──────────────────────────────────────────────────────── */
QCheckBox {{
    color: {TEXT_PRI};
    font-size: 10pt;
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1.5px solid #666666;
    border-radius: 4px;
    background-color: {BG_INPUT};
}}
QCheckBox::indicator:hover {{
    border-color: {ACCENT};
    background-color: #282828;
}}
QCheckBox::indicator:focus {{
    border-color: {ACCENT};
}}
QCheckBox::indicator:checked {{
    background-color: {ACCENT};
    border-color: {ACCENT};
    image: url("{_CHECK_SVG_PATH}");
}}
QCheckBox::indicator:checked:hover {{
    background-color: {ACCENT_H};
    border-color: {ACCENT_H};
    image: url("{_CHECK_SVG_PATH}");
}}
QCheckBox:disabled {{
    color: #666666;
}}
QCheckBox::indicator:disabled {{
    border-color: #444444;
    background-color: #222222;
}}

/* ── Inputs ──────────────────────────────────────────────────────────── */
QLineEdit, QSpinBox, QComboBox {{
    background: {BG_INPUT}; border: 1px solid {BORDER};
    border-radius: 6px; padding: 6px 10px; color: {TEXT_PRI};
    font-size: 10.5pt; min-height: 22px;
}}
QLineEdit:focus, QSpinBox:focus {{
    border: 1px solid {ACCENT}; background: #262626;
}}
QPushButton:focus, QComboBox:focus {{
    border: 2px solid {ACCENT};
}}
QLineEdit[readOnly="true"] {{ background: #242424; color: {TEXT_SEC}; }}

QComboBox::drop-down       {{ border: none; width: 26px; }}
QComboBox::down-arrow      {{ width: 11px; }}
QComboBox QAbstractItemView {{
    background: #2B2B2B; border: 1px solid {BORDER};
    border-radius: 6px; color: {TEXT_PRI}; font-size: 10.5pt;
    selection-background-color: {ACCENT}; selection-color: white;
}}

QTextEdit {{
    background: #1E1E1E; border: 1px solid {BORDER};
    border-radius: 6px; padding: 10px; color: {TEXT_PRI}; font-size: 10.5pt;
}}

/* ── Drop zone ───────────────────────────────────────────────────────── */
#drop_zone {{
    background: {BG_CARD}; border: 1px dashed {BORDER};
    border-radius: 8px; min-height: 60px;
}}
#drop_zone[drag_active="true"] {{
    background: #1E293B; border: 1px dashed {ACCENT};
}}
#drop_icon {{ background: transparent; border: none; padding: 0; min-width: 0; }}
#drop_zone_lbl {{ font-size: 10.5pt; color: {TEXT_SEC}; background: transparent; }}
#drop_zone_lbl[has_file="true"] {{ color: #FFFFFF; font-weight: 600; }}
#drop_clear {{
    background: transparent; border: none; color: {TEXT_SEC};
    font-size: 13pt; padding: 0 4px; min-width: 0;
}}
#drop_clear:hover {{ color: #EF4444; border: none; }}

/* ── Lists & Tables ──────────────────────────────────────────────────── */
QListWidget, QTableWidget {{
    background: #1E1E1E; border: 1px solid {BORDER};
    border-radius: 6px; outline: none; font-size: 10.5pt;
    alternate-background-color: #242424; color: {TEXT_PRI};
}}
QListWidget::item          {{ padding: 8px 12px; margin: 0; border-radius: 4px; }}
QListWidget::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
QListWidget::item:hover:!selected {{ background: #2E2E2E; }}
QTableWidget::item:selected {{ background: {ACCENT}; color: #FFFFFF; }}
QHeaderView::section {{
    background: #2B2B2B; border: none;
    border-bottom: 1px solid {BORDER};
    padding: 6px 10px; font-weight: 700;
    color: {TEXT_SEC}; font-size: 9.5pt;
}}
QTableWidget {{ gridline-color: {BORDER}; }}

/* ── Scrollbars ──────────────────────────────────────────────────────── */
QScrollBar:vertical   {{ width: 8px; background: transparent; margin: 0; border: none; }}
QScrollBar:horizontal {{ height: 8px; background: transparent; margin: 0; border: none; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: #555555; border-radius: 4px; min-height: 20px;
}}
QScrollBar::handle:vertical:hover,
QScrollBar::handle:horizontal:hover {{ background: #6A6D70; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

/* -- Mode buttons (checkable) -----------------------------------------------*/
QPushButton:checkable {{ background: #333333; border: 1px solid #444444;
    border-radius: 6px; padding: 6px 8px; text-align: left; font-size: 10pt; color: #CCCCCC; }}
QPushButton:checkable:hover   {{ background: #3C3F41; border-color: {ACCENT}; color: #FFFFFF; }}
QPushButton:checkable:checked {{ background: #264F78; border: 1px solid {ACCENT}; color: #FFFFFF; font-weight: 600; }}
QPushButton:checkable:pressed {{ background: {ACCENT}; color: #FFFFFF; }}

/* ── Info label ──────────────────────────────────────────────────────── */
#info_lbl {{ color: {TEXT_SEC}; font-size: 9.5pt; background: transparent;
            padding: 2px 4px; }}

/* ── Status bar ──────────────────────────────────────────────────────── */
QStatusBar {{ background: {BG_SIDE}; border-top: 1px solid {BORDER};
             color: {TEXT_SEC}; font-size: 9.5pt; padding: 4px 14px; }}

/* ── TOC tree (PDF bookmarks panel) ──────────────────────────────────── */
#toc_tree {{ background: {BG_SIDE}; border: none; border-right: 1px solid {BORDER};
            color: {TEXT_PRI}; font-size: 10pt; outline: 0; padding: 4px; }}
#toc_tree::item {{ padding: 4px 6px; border: none; }}
#toc_tree::item:hover {{ background: #333333; }}
#toc_tree::item:selected {{ background: {ACCENT}; color: white; }}

/* ── PDF Viewer panel ────────────────────────────────────────────────── */
#viewer_panel  {{ background: {BG_INNER}; border-left: 1px solid {BORDER}; }}
#viewer_header {{ background: {BG_CARD}; border-bottom: 1px solid {BORDER}; }}
#viewer_title  {{ font-size: 10.5pt; font-weight: 600; color: #FFFFFF;
                 background: transparent; }}
#viewer_page_lbl {{ font-size: 10pt; color: {TEXT_SEC}; background: transparent;
                   min-width: 54px; }}
#viewer_nav_btn  {{ background: #333333; border: 1px solid #555555;
                   border-radius: 6px; color: {TEXT_PRI};
                   padding: 0; margin: 0; }}
#viewer_nav_btn:hover   {{ background: #4F5254; border-color: {ACCENT}; color: #FFFFFF; }}
#viewer_nav_btn:pressed {{ background: {ACCENT}; color: #FFFFFF; }}
#viewer_nav_btn:disabled {{ background: #242424; border-color: #333333; color: #555555; }}
#page_input {{ background: #1E1E1E; border: 1px solid {BORDER}; border-radius: 4px;
               color: {TEXT_PRI}; font-size: 10pt; padding: 2px; }}
#viewer_placeholder {{ font-size: 12pt; color: {TEXT_SEC}; background: {BG_INNER}; }}
#viewer_sel_status  {{ font-size: 9pt; color: {TEXT_SEC}; background: {BG_CARD};
                       border-top: 1px solid {BORDER}; padding: 4px 8px; }}
QPdfView {{ background: {BG_INNER}; border: none; }}
QSplitter::handle {{ background: {BORDER}; width: 1px; }}

#theme_btn {{
    background: #333333; border: 1px solid #555555; border-radius: 6px;
    padding: 0; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; color: {TEXT_PRI};
}}
#theme_btn:hover {{ background: #4F5254; border-color: {ACCENT}; }}

/* ── Split Screen Secondary Container ────────────────────────────────── */
#secondary_split_container {{
    background: {BG_INNER};
    border-left: 1px solid {BORDER};
}}

/* ── Tab bar container & Tabs (Dark Mode) ────────────────────────────── */
#tab_bar_container {{
    background: #202020; border-bottom: 1px solid #3A3A3A; min-height: 36px;
}}
#viewer_tabs {{
    background: transparent; border: none;
}}
#viewer_tabs::tab {{
    background: #282828; color: #A0A0A0; border: 1px solid #383838; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
    padding: 5px 10px 5px 12px; margin-right: 3px; min-height: 22px;
}}
#viewer_tabs::tab:selected {{
    color: #FFFFFF; background: #1E1E1E; border-color: #444444; border-bottom: 2px solid {ACCENT}; font-weight: 600;
}}
#viewer_tabs::tab:hover:!selected {{ color: #FFFFFF; background: #323232; }}

QPushButton#tab_close_btn {{
    border: none;
    background: transparent;
    border-radius: 9px;
    min-width: 18px;
    max-width: 18px;
    min-height: 18px;
    max-height: 18px;
    margin: 0px;
    padding: 0px;
}}
QPushButton#tab_close_btn:hover {{
    background: rgba(255, 255, 255, 0.16);
}}
QPushButton#tab_close_btn:pressed {{
    background: rgba(255, 255, 255, 0.25);
}}
"""

STYLE_LIGHT = f"""
QMainWindow {{ background: #CBD5E1; }}
#central_widget {{ background: #CBD5E1; }}
#content_area {{ background: {_LN}; }}
QWidget     {{ background: transparent; color: {_LP};
              font-family: "Segoe UI Variable Text", "Segoe UI", Arial, sans-serif; font-size: 11pt; }}
QDialog     {{ background: {_LC}; color: {_LP}; }}
QMenu       {{ background: {_LC}; color: {_LP}; border: 1px solid {_LO}; border-radius: 6px; padding: 4px; menu-scrollable: 1; }}
QMenu::item {{ padding: 6px 22px 6px 12px; border-radius: 4px; margin: 2px 4px; background: transparent; }}
QMenu::item:selected {{ background: {_LA}; color: #FFFFFF; }}
QMenu::separator {{ height: 1px; background: {_LO}; margin: 4px 6px; }}
QMenu::scroller {{ height: 18px; }}
QMenu::scroller:hover {{ background: #E0E7FF; }}
QMessageBox {{ background: {_LC}; color: {_LP}; }}
QToolTip    {{ background: {_LC}; color: {_LP}; border: 1px solid {_LO}; border-radius: 4px; padding: 4px 6px; }}
QScrollArea {{ background: transparent; border: none; }}
QScrollArea > QWidget > QWidget {{ background: transparent; }}

#sidebar    {{ background: {_LS}; border-right: 1px solid {_LO}; }}
#sidebar QScrollBar:vertical, #sidebar QScrollBar:horizontal {{
    width: 0px; height: 0px; max-width: 0px; max-height: 0px;
    background: transparent; border: none;
}}
#brand_area {{ background: {_LS}; padding: 0; }}
#app_title  {{ font-size: 14pt; font-weight: 700; color: {_LP};
              background: transparent; padding: 0; }}
#app_sub    {{ font-size: 9.5pt; color: {_LQ};
              background: transparent; padding: 0; }}
#nav_sep    {{ background: {_LO}; max-height: 1px; margin: 4px 12px 8px 12px; }}
#nav_group_sep {{ background: {_LO}; max-height: 1px; margin: 0 8px 0 4px; }}
#nav_search {{ background: #FFFFFF; border: 1px solid {_LO}; border-radius: 6px;
              color: {_LP}; padding: 6px 10px; margin: 4px 12px 4px 12px; font-size: 10pt; }}
#nav_search:focus {{ border: 1px solid {_LA}; }}
#nav_list   {{ background: transparent; border: none; outline: none;
              color: {_LQ}; font-size: 11pt; }}
#nav_list QScrollBar:vertical, #nav_list QScrollBar:horizontal {{
    width: 0px; height: 0px; max-width: 0px; max-height: 0px;
    background: transparent; border: none;
}}
#nav_list::item          {{ padding: 9px 12px; margin: 2px 8px; border-radius: 6px; }}
#nav_list::item:hover    {{ background: #E0E7FF; color: {_LP}; }}
#nav_list::item:selected {{ background: #D6E8FA; border: 1px solid #70A7DB;
                           color: {_LA}; font-weight: 700; }}
#sidebar_footer {{ background: transparent; color: {_LQ};
                  font-size: 9pt; padding: 10px 16px; }}

#workspace_bar {{ background: #F1F5F9; border-bottom: 1px solid #CBD5E1; }}
#workspace_title {{ font-size: 11pt; font-weight: 700; color: #1E293B; background: transparent; }}
#workspace_hint  {{ font-size: 9pt; color: #64748B; background: transparent; }}
#workspace_badge {{
    background: #D6E8FA; border: 1px solid #70A7DB; color: {_LA};
    border-radius: 10px; padding: 4px 10px; font-size: 9pt; font-weight: 600;
}}
#quick_btn {{
    background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
    padding: 6px 14px; min-height: 30px; font-size: 10pt; font-weight: 600; color: {_LP};
}}
#quick_btn:hover   {{ background: #E2E8F0; border-color: #94A3B8; }}
#quick_btn:pressed {{ background: #CBD5E1; }}
#workspace_shell {{ background: #CBD5E1; }}

#tool_header  {{ background: {_LC}; border-bottom: 1px solid {_LO};
                min-height: 68px; padding: 0 24px; }}
#th_icon      {{ background: #EEF4FB; border: 1px solid {_LO}; border-radius: 8px; padding: 0; }}
#th_title     {{ font-size: 14pt; font-weight: 700; background: transparent; color: {_LP}; }}
#th_desc      {{ font-size: 10.5pt; background: transparent; color: {_LQ}; }}

#scroll_inner {{ background: {_LN}; }}

/* ── Action bar & small save button ──────────────────────────────────── */
#action_bar   {{ background: {_LN}; border: none; }}

#btn_action_small {{
    background: {_LA}; color: #FFFFFF; border: none;
    border-radius: 6px; font-size: 10pt; font-weight: 600;
    padding: 4px 16px; min-height: 24px;
}}
#btn_action_small:hover   {{ background: {_LAH}; }}
#btn_action_small:pressed {{ background: {_LAP}; }}
#btn_action_small:disabled {{ background: #CBD5E1; color: #94A3B8; }}

/* ── Progress Bar ─────────────────────────────────────────────────────── */
QProgressBar {{
    background: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 6px;
    text-align: center;
    color: #1A2B28;
    font-size: 10pt;
    font-weight: 600;
    min-height: 20px;
    max-height: 20px;
}}
QProgressBar::chunk {{
    background: {_LA};
    border-radius: 5px;
}}

/* ── Primary button ──────────────────────────────────────────────────── */
#btn_primary {{
    background: {_LA}; color: #FFFFFF; border: none;
    border-radius: 6px; font-size: 11pt; font-weight: 700;
    padding: 10px 24px; min-height: 40px;
}}
#btn_primary:hover   {{ background: {_LAH}; }}
#btn_primary:pressed {{ background: {_LAP}; }}
#btn_primary:disabled {{ background: #CBD5E1; color: #94A3B8; }}

QPushButton {{
    background: {_LC}; border: 1px solid {_LO};
    border-radius: 6px; padding: 6px 14px; color: {_LP}; font-size: 10.5pt;
}}
QPushButton:hover   {{ background: #E0E7FF; border-color: {_LA}; color: {_LP}; }}
QPushButton:pressed {{ background: #C7D8F2; }}

#btn_danger {{
    background: #FEF2F2; color: #DC2626; font-size: 10.5pt;
    border: 1px solid #FECACA; border-radius: 6px; padding: 6px 14px;
}}
#btn_danger:hover {{ background: #FEE2E2; color: #B91C1C; border-color: #FCA5A5; }}

#section_lbl {{
    font-size: 9pt; font-weight: 700; color: {_LQ};
    background: transparent; padding: 12px 0 4px 0; letter-spacing: 1px;
}}

QGroupBox {{
    background: {_LC}; border: 1px solid {_LO};
    border-radius: 8px; margin-top: 20px; padding: 16px 14px 12px 14px;
    font-size: 10pt; font-weight: 600; color: {_LQ};
}}
QGroupBox::title {{
    subcontrol-origin: margin; subcontrol-position: top left;
    padding: 2px 8px; left: 14px; top: -1px;
    background: {_LC}; color: {_LP};
}}
QGroupBox QWidget  {{ background: transparent; }}
QGroupBox QLabel   {{ background: transparent; }}
QGroupBox QLineEdit, QGroupBox QSpinBox,
QGroupBox QComboBox {{ background: {_LI}; }}
QGroupBox QCheckBox {{ background: transparent; }}
QGroupBox QCheckBox::indicator {{ background-color: {_LI}; }}

/* ── Checkboxes ──────────────────────────────────────────────────────── */
QCheckBox {{
    color: {_LP};
    font-size: 10pt;
    spacing: 8px;
    background: transparent;
}}
QCheckBox::indicator {{
    width: 16px;
    height: 16px;
    border: 1.5px solid #94A3B8;
    border-radius: 4px;
    background-color: {_LI};
}}
QCheckBox::indicator:hover {{
    border-color: {_LA};
    background-color: #F8FAFC;
}}
QCheckBox::indicator:focus {{
    border-color: {_LA};
}}
QCheckBox::indicator:checked {{
    background-color: {_LA};
    border-color: {_LA};
    image: url("{_CHECK_SVG_PATH}");
}}
QCheckBox::indicator:checked:hover {{
    background-color: {_LAH};
    border-color: {_LAH};
    image: url("{_CHECK_SVG_PATH}");
}}
QCheckBox:disabled {{
    color: #94A3B8;
}}
QCheckBox::indicator:disabled {{
    border-color: #CBD5E1;
    background-color: #F1F5F9;
}}

QLineEdit, QSpinBox, QComboBox {{
    background: {_LI}; border: 1px solid {_LO};
    border-radius: 6px; padding: 6px 10px; color: {_LP};
    font-size: 10.5pt; min-height: 22px;
}}
QLineEdit:focus, QSpinBox:focus {{ border: 1px solid {_LA}; background: #FFFFFF; }}
QPushButton:focus, QComboBox:focus {{ border: 2px solid {_LA}; }}
QLineEdit[readOnly="true"] {{ background: #EEEEEE; color: {_LQ}; }}

QComboBox::drop-down {{ border: none; width: 26px; }}
QComboBox::down-arrow {{ width: 11px; }}
QComboBox QAbstractItemView {{
    background: {_LC}; border: 1px solid {_LO};
    border-radius: 6px; color: {_LP}; font-size: 10.5pt;
    selection-background-color: {_LA}; selection-color: white;
}}

QTextEdit {{
    background: {_LC}; border: 1px solid {_LO};
    border-radius: 6px; padding: 10px; color: {_LP}; font-size: 10.5pt;
}}

#drop_zone {{
    background: {_LC}; border: 1px dashed {_LO};
    border-radius: 8px; min-height: 60px;
}}
#drop_zone[drag_active="true"] {{ background: #EBF2FF; border: 1px dashed {_LA}; }}
#drop_icon {{ background: transparent; border: none; padding: 0; min-width: 0; }}
#drop_zone_lbl {{ font-size: 10.5pt; color: {_LQ}; background: transparent; }}
#drop_zone_lbl[has_file="true"] {{ color: {_LP}; font-weight: 600; }}
#drop_clear {{
    background: transparent; border: none; color: {_LQ};
    font-size: 13pt; padding: 0 4px; min-width: 0;
}}
#drop_clear:hover {{ color: #DC2626; border: none; }}

QListWidget, QTableWidget {{
    background: {_LC}; border: 1px solid {_LO};
    border-radius: 6px; outline: none; font-size: 10.5pt;
    alternate-background-color: {_LN}; color: {_LP};
}}
QListWidget::item          {{ padding: 8px 12px; margin: 0; border-radius: 4px; }}
QListWidget::item:selected {{ background: {_LA}; color: #FFFFFF; }}
QListWidget::item:hover    {{ background: #DDE6F0; }}
QTableWidget::item:selected {{ background: {_LA}; color: #FFFFFF; }}
QHeaderView::section {{
    background: {_LC}; border: none; border-bottom: 1px solid {_LO};
    padding: 6px 10px; font-weight: 700; color: {_LQ}; font-size: 9.5pt;
}}
QTableWidget {{ gridline-color: {_LO}; }}

QScrollBar:vertical   {{ width: 8px; background: transparent; margin: 0; border: none; }}
QScrollBar:horizontal {{ height: 8px; background: transparent; margin: 0; border: none; }}
QScrollBar::handle:vertical, QScrollBar::handle:horizontal {{
    background: {_LO}; border-radius: 4px; min-height: 20px;
}}
QScrollBar::handle:vertical:hover, QScrollBar::handle:horizontal:hover {{ background: #94A3B8; }}
QScrollBar::add-line, QScrollBar::sub-line {{ width: 0; height: 0; border: none; }}
QScrollBar::add-page, QScrollBar::sub-page {{ background: transparent; }}

#info_lbl {{ color: {_LQ}; font-size: 9.5pt; background: transparent; padding: 2px 4px; }}

QStatusBar {{ background: {_LS}; border-top: 1px solid {_LO};
             color: {_LQ}; font-size: 9.5pt; padding: 4px 14px; }}

#toc_tree {{ background: {_LS}; border: none; border-right: 1px solid {_LO};
            color: {_LP}; font-size: 10pt; outline: 0; padding: 4px; }}
#toc_tree::item {{ padding: 4px 6px; border: none; }}
#toc_tree::item:hover {{ background: #E0E7FF; }}
#toc_tree::item:selected {{ background: {_LA}; color: white; }}

#viewer_panel  {{ background: {_LN}; border-left: 1px solid {_LO}; }}
#viewer_header {{ background: {_LC}; border-bottom: 1px solid {_LO}; }}
#viewer_title  {{ font-size: 10.5pt; font-weight: 600; color: {_LP}; background: transparent; }}
#viewer_page_lbl {{ font-size: 10pt; color: {_LQ}; background: transparent; min-width: 54px; }}
#viewer_nav_btn  {{ background: #FFFFFF; border: 1px solid #CBD5E1;
                   border-radius: 6px; color: {_LP};
                   padding: 0; margin: 0; }}
#viewer_nav_btn:hover   {{ background: #E2E8F0; border-color: {_LA}; color: {_LP}; }}
#viewer_nav_btn:pressed {{ background: #CBD5E1; }}
#viewer_nav_btn:disabled {{ background: {_LN}; border-color: {_LO}; color: {_LO}; }}
#page_input {{ background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 4px;
               color: {_LP}; font-size: 10pt; padding: 2px; }}

#viewer_placeholder {{ font-size: 12pt; color: {_LQ}; background: {_LN}; }}
#viewer_sel_status  {{ font-size: 9pt; color: {_LQ}; background: {_LC};
                       border-top: 1px solid {_LO}; padding: 4px 8px; }}
QPdfView {{ background: {_LN}; border: none; }}
QSplitter::handle {{ background: {_LO}; width: 1px; }}

#theme_btn {{
    background: #FFFFFF; border: 1px solid #CBD5E1; border-radius: 6px;
    padding: 0; min-width: 28px; max-width: 28px; min-height: 28px; max-height: 28px; color: {_LP};
}}
#theme_btn:hover {{ background: #E2E8F0; border-color: {_LA}; }}

/* ── Split Screen Secondary Container ────────────────────────────────── */
#secondary_split_container {{
    background: {_LN};
    border-left: 1px solid {_LO};
}}

/* ── Tab bar container & Tabs (Light Mode) ────────────────────────────── */
#tab_bar_container {{
    background: #E8EEF3; border-bottom: 1px solid #CBD5E1; min-height: 36px;
}}
#viewer_tabs {{
    background: transparent; border: none;
}}
#viewer_tabs::tab {{
    background: #DEE4EA; color: {_LQ}; border: 1px solid #CBD5E1; border-bottom: none;
    border-top-left-radius: 6px; border-top-right-radius: 6px;
    padding: 5px 10px 5px 12px; margin-right: 3px; min-height: 22px;
}}
#viewer_tabs::tab:selected {{
    color: {_LA}; background: #FFFFFF; border-color: #CBD5E1; border-bottom: 2px solid {_LA}; font-weight: 600;
}}
#viewer_tabs::tab:hover:!selected {{ color: {_LP}; background: #E8EEF3; }}

QPushButton#tab_close_btn {{
    border: none;
    background: transparent;
    border-radius: 9px;
    min-width: 18px;
    max-width: 18px;
    min-height: 18px;
    max-height: 18px;
    margin: 0px;
    padding: 0px;
}}
QPushButton#tab_close_btn:hover {{
    background: rgba(0, 0, 0, 0.09);
}}
QPushButton#tab_close_btn:pressed {{
    background: rgba(0, 0, 0, 0.16);
}}
"""