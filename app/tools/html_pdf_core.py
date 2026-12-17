# app/tools/html_pdf_core.py
"""MrCoopersPDF – Core CSS, page-layout, page-spec parsing, and settings persistence for HTML to PDF Studio."""

from __future__ import annotations

import copy
import json
import os
import re
import sys
from pathlib import Path

from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize


def _studio_settings_file() -> Path:
    """Resolve persistent settings path in the user config directory."""
    if sys.platform in ("win32", "darwin"):
        return Path.home() / ".MrCoopersPDF_html2pdf_studio_settings.json"
    xdg = os.environ.get("XDG_CONFIG_HOME") or str(Path.home() / ".config")
    cfg_dir = Path(xdg) / "MrCoopersPDF"
    cfg_dir.mkdir(parents=True, exist_ok=True)
    return cfg_dir / "html2pdf_studio_settings.json"


SETTINGS_FILE = _studio_settings_file()
LEGACY_SETTINGS_FILE = Path(__file__).resolve().with_name("html2pdf_studio_settings.json")

PAGE_SIZES = {
    "A3": QPageSize.PageSizeId.A3,
    "A4": QPageSize.PageSizeId.A4,
    "A5": QPageSize.PageSizeId.A5,
    "B5": QPageSize.PageSizeId.B5,
    "Letter": QPageSize.PageSizeId.Letter,
    "Legal": QPageSize.PageSizeId.Legal,
    "Tabloid": QPageSize.PageSizeId.Tabloid,
}

PAGE_NUMBER_BOXES = {
    "Bottom right": ("bottom-right", "right"),
    "Bottom center": ("bottom-center", "center"),
    "Bottom left": ("bottom-left", "left"),
    "Top right": ("top-right", "right"),
}

PAGE_NUMBER_FORMATS = {
    "1/3": 'counter(page) "/" counter(pages)',
    "Page 1 of 3": '"Page " counter(page) " of " counter(pages)',
    "Number only (1)": "counter(page)",
    "- 1 -": '"- " counter(page) " -"',
}

DEFAULT_AVOID_BREAK_SELECTORS = (
    "tr, li, img, svg, figure, pre, blockquote, "
    ".card, .vocab-card, .mcq-card, .compare-card, .check-item, "
    ".diagram-panel, .header-box, .feedback-box"
)

DEFAULTS = {
    # files
    "html_path": "",
    "output_dir": "",
    "output_name": "",  # empty -> <html stem>.pdf
    # page
    "page_size": "A4",
    "orientation": "Portrait",
    "margin_top": 12.0,
    "margin_right": 12.0,
    "margin_bottom": 12.0,
    "margin_left": 12.0,
    "scale": 100,
    # rendering
    "print_backgrounds": True,
    "exact_colors": True,
    "flatten_chrome": True,
    "avoid_breaks": True,
    "avoid_break_selectors": DEFAULT_AVOID_BREAK_SELECTORS,
    "hide_selectors": "",
    "custom_css": "/* Extra CSS applied only to the PDF */\n",
    # columns
    "columns": 1,
    "column_target": "body",
    "column_gap": 6.0,
    "column_span_selectors": ".header-box, h1",
    "column_pages": "all",  # all | 3-5 | last 3 | 4- | 1,3-4
    "column_new_page": True,
    "grid_columns": 0,  # 0 = leave the page's own grid alone
    # page numbers
    "page_numbers": False,
    "page_number_format": "1/3",
    "page_number_position": "Bottom right",
    "page_number_size": 9,
    # app
    "pdf_zoom": "Fit width",
    "open_after_export": False,
    "view_in_editor_after_export": False,
    "splitter_sizes": [360, 700, 800],
}

FLATTEN_CSS = """
html, body { background: #fff !important; margin: 0 !important; padding: 0 !important; }
body > div, body > main, body > article, body > section {
  max-width: none !important; width: auto !important; margin: 0 !important;
  border: 0 !important; box-shadow: none !important; border-radius: 0 !important;
  padding: 0 !important; background: transparent !important;
}
""".strip()

AVOID_BREAK_EXTRA = """
h1, h2, h3, h4, h5, h6, .section-title { break-after: avoid; page-break-after: avoid; }
thead { display: table-header-group; }
""".strip()

# Helper injected into the page that gets printed.
JS_LIB = r"""
(function(){
var W = window.__pdfs = {};
W.css = function(css){
  var s=document.getElementById('__pdf_css');
  if(!s){s=document.createElement('style');s.id='__pdf_css';
    (document.head||document.documentElement).appendChild(s);}
  s.textContent=css;
};
W.cleanup = function(){
  document.querySelectorAll('[data-pdf-marker]').forEach(function(e){e.remove();});
  document.querySelectorAll('[data-pdf-cols-wrap]').forEach(function(w){
    var p=w.parentNode; while(w.firstChild){p.insertBefore(w.firstChild,w);} p.removeChild(w);});
  document.querySelectorAll('[data-pdf-grid]').forEach(function(e){e.removeAttribute('data-pdf-grid');});
};
W.markGrids = function(){
  if(!document.body) return;
  var all=document.body.querySelectorAll('*');
  for(var i=0;i<all.length;i++){
    var e=all[i], d=getComputedStyle(e).display;
    if((d==='grid'||d==='inline-grid') &&
       !(e.parentElement && e.parentElement.closest('[data-pdf-grid]')))
      e.setAttribute('data-pdf-grid','');
  }
};
W.blocks = function(sel){
  var root=document.querySelector(sel)||document.body;
  function kids(el){
    return Array.prototype.filter.call(el.children,function(c){
      if(/^(SCRIPT|STYLE|LINK|META|TEMPLATE|NOSCRIPT)$/i.test(c.tagName)) return false;
      if(c.hasAttribute('data-pdf-marker')) return false;
      return getComputedStyle(c).display!=='none';
    });
  }
  var k=kids(root);
  while(k.length===1){ var nk=kids(k[0]); if(!nk.length) break; root=k[0]; k=nk; }
  return k;
};
W.analyze = function(css, sel, grid){
  W.cleanup(); if(grid) W.markGrids();
  var b=W.blocks(sel);
  for(var i=0;i<b.length;i++){
    var m=document.createElement('span');
    m.setAttribute('data-pdf-marker','');
    m.textContent='PGMK'+i+'Z';
    m.style.cssText='position:absolute;font:6px Arial;color:#000;line-height:1;white-space:nowrap;';
    if(/^(IMG|SVG|BR|HR|INPUT|CANVAS|VIDEO|IFRAME)$/i.test(b[i].tagName))
      b[i].parentNode.insertBefore(m,b[i]);
    else b[i].insertBefore(m,b[i].firstChild);
  }
  W.css(css);
  return b.length;
};
W.apply = function(css, sel, grid, runs){
  W.cleanup(); if(grid) W.markGrids();
  if(runs){
    var b=W.blocks(sel);
    runs.forEach(function(r){
      var w=document.createElement('div'); w.setAttribute('data-pdf-cols-wrap','');
      b[r[0]].parentNode.insertBefore(w,b[r[0]]);
      for(var i=r[0];i<=r[1];i++) w.appendChild(b[i]);
    });
  }
  W.css(css);
  return true;
};
})();
"""

ANALYSIS_KEYS = (
    "page_size", "orientation", "margin_top", "margin_right", "margin_bottom",
    "margin_left", "scale", "flatten_chrome", "avoid_breaks",
    "avoid_break_selectors", "hide_selectors", "custom_css", "grid_columns",
    "column_target",
)


def load_settings() -> dict:
    data = copy.deepcopy(DEFAULTS)
    src = SETTINGS_FILE if SETTINGS_FILE.is_file() else LEGACY_SETTINGS_FILE
    try:
        with open(src, "r", encoding="utf-8") as f:
            saved = json.load(f)
        if isinstance(saved, dict):
            for k, v in saved.items():
                if k in data:
                    data[k] = v
        if data["page_number_format"] not in PAGE_NUMBER_FORMATS:
            data["page_number_format"] = DEFAULTS["page_number_format"]
        if data["page_number_position"] not in PAGE_NUMBER_BOXES:
            data["page_number_position"] = DEFAULTS["page_number_position"]
        if data["page_size"] not in PAGE_SIZES:
            data["page_size"] = DEFAULTS["page_size"]
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass
    return data


def save_settings(data: dict) -> None:
    tmp = SETTINGS_FILE.with_suffix(".json.tmp")
    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        os.replace(tmp, SETTINGS_FILE)
    except OSError as exc:
        print(f"Could not save settings: {exc}", file=sys.stderr)


def build_page_number_css(s: dict) -> str:
    box, align = PAGE_NUMBER_BOXES.get(s["page_number_position"], PAGE_NUMBER_BOXES["Bottom right"])
    content = PAGE_NUMBER_FORMATS.get(s["page_number_format"], PAGE_NUMBER_FORMATS["1/3"])
    size = int(s["page_number_size"])
    return (
        f"@page {{ @{box} {{ content: {content}; font: {size}pt Arial, Helvetica, sans-serif; "
        f"color: #555; text-align: {align}; vertical-align: middle; }} }}"
    )


def build_pdf_css(s: dict, mode: str = "normal") -> str:
    """mode: normal  = columns on `column_target` (all pages)
             scoped  = columns only inside generated [data-pdf-cols-wrap] sections
             plain   = no columns at all
             analysis= no columns, no page numbers (used to measure page breaks)"""
    parts: list[str] = []
    if s["exact_colors"]:
        parts.append(
            "* { -webkit-print-color-adjust: exact !important; "
            "print-color-adjust: exact !important; }"
        )
    if s["flatten_chrome"]:
        parts.append(FLATTEN_CSS)
    if int(s["scale"]) != 100:
        parts.append(f"html {{ zoom: {int(s['scale']) / 100:.4f}; }}")
    cols = int(s["columns"])
    if cols > 1 and mode in ("normal", "scoped"):
        if mode == "normal":
            target = s["column_target"].strip() or "body"
        else:
            target = "[data-pdf-cols-wrap]"
        extra = ""
        if mode == "scoped" and s["column_new_page"]:
            extra = " break-before: page; break-after: page;"
        parts.append(
            f"{target} {{ column-count: {cols}; "
            f"column-gap: {float(s['column_gap'])}mm; column-fill: balance;{extra} }}"
        )
        span = s["column_span_selectors"].strip().strip(",")
        if span:
            parts.append(f"{span} {{ column-span: all; }}")
    if int(s["grid_columns"]) > 0:
        parts.append(
            f"[data-pdf-grid] {{ grid-template-columns: "
            f"repeat({int(s['grid_columns'])}, minmax(0, 1fr)) !important; }}"
        )
    if s["page_numbers"] and mode != "analysis":
        parts.append(build_page_number_css(s))
    if s["avoid_breaks"]:
        sel = s["avoid_break_selectors"].strip().strip(",")
        if sel:
            parts.append(
                f"{sel} {{ break-inside: avoid; page-break-inside: avoid; }}"
            )
        parts.append(AVOID_BREAK_EXTRA)
    hide = s["hide_selectors"].strip().strip(",")
    if hide:
        parts.append(f"{hide} {{ display: none !important; }}")
    if s["custom_css"].strip():
        parts.append(s["custom_css"])
    return "\n".join(parts)


def spec_is_all(spec: str) -> bool:
    return spec.strip().lower() in ("", "all", "*")


def parse_page_spec(spec: str, total: int) -> set[int] | None:
    """'all', '3-5', '4-', 'last 3', 'first 2', '1,4-5'  ->  set of 1-based pages.
    Returns None when the text can't be understood."""
    spec = spec.strip().lower()
    if spec_is_all(spec):
        return set(range(1, total + 1))
    pages: set[int] = set()
    for tok in spec.split(","):
        tok = tok.strip()
        if not tok:
            continue
        if m := re.fullmatch(r"last\s*-?\s*(\d+)", tok):
            n = int(m.group(1))
            pages.update(range(max(1, total - n + 1), total + 1))
        elif m := re.fullmatch(r"first\s*-?\s*(\d+)", tok):
            pages.update(range(1, min(int(m.group(1)), total) + 1))
        elif m := re.fullmatch(r"(\d+)\s*-\s*(\d*)", tok):
            a = int(m.group(1))
            b = int(m.group(2)) if m.group(2) else total
            pages.update(range(max(1, a), min(b, total) + 1))
        elif m := re.fullmatch(r"(\d+)", tok):
            n = int(m.group(1))
            if 1 <= n <= total:
                pages.add(n)
        else:
            return None
    return pages


def format_pages(pages: set[int]) -> str:
    out, run = [], []
    for p in sorted(pages):
        if run and p == run[-1] + 1:
            run.append(p)
        else:
            if run:
                out.append(run)
            run = [p]
    if run:
        out.append(run)
    return ", ".join(str(r[0]) if len(r) == 1 else f"{r[0]}-{r[-1]}" for r in out)


def build_page_layout(s: dict) -> QPageLayout:
    size = QPageSize(PAGE_SIZES.get(s["page_size"], QPageSize.PageSizeId.A4))
    orient = (
        QPageLayout.Orientation.Landscape
        if s["orientation"] == "Landscape"
        else QPageLayout.Orientation.Portrait
    )
    margins = QMarginsF(
        s["margin_left"], s["margin_top"], s["margin_right"], s["margin_bottom"]
    )
    return QPageLayout(size, orient, margins, QPageLayout.Unit.Millimeter)