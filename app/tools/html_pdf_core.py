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
    "ignore_forced_breaks": True,  # drop the page's own "new page here" rules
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
    "column_after_heading": "",  # heading text; columns start below it, "" = use column_pages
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
:is(h1, h2, h3, h4, h5, h6, .section-title):not(#_pdf):not(#_pdf) {
  break-after: avoid !important; page-break-after: avoid !important;
}
thead { display: table-header-group; }
""".strip()

# Skip heavy vector/raster painting during the throwaway analysis print while preserving exact box dimensions
FAST_ANALYSIS_CSS = """
* {
  box-shadow: none !important;
  text-shadow: none !important;
  background-image: none !important;
  transition: none !important;
  animation: none !important;
}
svg *, img { visibility: hidden !important; }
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
    var p=w.parentNode;
    if(!p) return;
    while(w.firstChild){p.insertBefore(w.firstChild,w);}
    p.removeChild(w);
  });
  document.querySelectorAll('[data-pdf-unflex]').forEach(function(e){e.removeAttribute('data-pdf-unflex');});
  document.querySelectorAll('[data-pdf-gap-mb]').forEach(function(e){
    e.style.marginBottom = e.getAttribute('data-pdf-gap-mb') || '';
    e.removeAttribute('data-pdf-gap-mb');
  });
  document.querySelectorAll('[data-pdf-grid]').forEach(function(e){e.removeAttribute('data-pdf-grid');});
  document.querySelectorAll('[data-pdf-card]').forEach(function(e){e.removeAttribute('data-pdf-card');});
};
// A card or question must stay whole, whatever class names the page uses:
// a box with a border on all four sides, or a block that holds answer controls directly.
W._isCard = function(el){
  if(!/^(DIV|SECTION|ARTICLE|FIELDSET)$/.test(el.tagName)) return false;
  if(el.querySelector('h1, h2, section, article, table')) return false;  // a whole part of the page, not a card
  var cs=getComputedStyle(el);
  var boxed=['Top','Right','Bottom','Left'].every(function(side){
    return cs['border'+side+'Style']!=='none' && parseFloat(cs['border'+side+'Width'])>0;
  });
  return boxed || Array.prototype.some.call(el.children,function(c){
    return /^(BUTTON|INPUT|SELECT|TEXTAREA|LABEL)$/.test(c.tagName);
  });
};
// Outer wrappers (depth 0) are never cards, or a bordered page sheet could not be split at all.
W.markCards = function(){
  if(!document.body) return;
  document.body.querySelectorAll('div,section,article,fieldset').forEach(function(e){
    if(e.parentElement!==document.body && W._isCard(e))
      e.setAttribute('data-pdf-card','');
  });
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
W._kids = function(el){
  return Array.prototype.filter.call(el.children,function(c){
    if(/^(SCRIPT|STYLE|LINK|META|TEMPLATE|NOSCRIPT)$/i.test(c.tagName)) return false;
    if(c.hasAttribute('data-pdf-marker')) return false;
    return getComputedStyle(c).display!=='none';
  });
};
W._matchesAny = function(el, sel){
  if(!sel || !el || !el.matches) return false;
  try { return el.matches(sel); } catch(e) { return false; }
};
W.blocks = function(sel, avoidSel, spanSel){
  var root=null;
  try { root=document.querySelector(sel); } catch(e) {}
  root = root || document.body;
  if(!root) return [];
  var k=W._kids(root);
  while(k.length===1){
    var nk=W._kids(k[0]);
    if(!nk.length) break;
    root=k[0]; k=nk;
  }
  var out=[];
  function collect(list, depth){
    for(var i=0;i<list.length;i++){
      var el=list[i];
      var tag=(el.tagName||'').toUpperCase();
      var cs=getComputedStyle(el);
      var disp=cs.display;
      var isVertContainer = (disp==='block' || disp==='flow-root' ||
        ((disp==='flex' || disp==='inline-flex') && (cs.flexDirection||'').indexOf('column')===0));
      var canDescend = depth < 4 &&
        (tag==='DIV' || tag==='MAIN' || tag==='ARTICLE' || tag==='SECTION') &&
        isVertContainer &&
        !W._matchesAny(el, avoidSel) &&
        !el.hasAttribute('data-pdf-card') &&
        !W._matchesAny(el, spanSel);
      if(canDescend){
        var ch=W._kids(el);
        var rect=el.getBoundingClientRect();
        if(ch.length>=2 && rect.height>450){
          collect(ch, depth+1);
          continue;
        }
      }
      out.push(el);
    }
  }
  collect(k, 0);
  return out;
};
W.analyze = function(css, sel, grid, avoidSel, spanSel){
  W.cleanup();
  if(grid) W.markGrids();
  W.css(css);
  W.markCards();
  var b=W.blocks(sel, avoidSel, spanSel);
  for(var i=0;i<b.length;i++){
    var el=b[i];
    var m=document.createElement('span');
    m.setAttribute('data-pdf-marker','');
    m.textContent='PGMK'+i+'Z';
    m.style.cssText='position:absolute;font:6px/1 Arial,sans-serif;color:#000;white-space:nowrap;pointer-events:none;';
    var tag=(el.tagName||'').toUpperCase();
    if(/^(IMG|SVG|BR|HR|INPUT|CANVAS|VIDEO|IFRAME)$/.test(tag)){
      el.parentNode.insertBefore(m,el);
    } else if(/^(TABLE|UL|OL|DL)$/.test(tag)){
      var cell=el.querySelector('td, th, li, dt, dd');
      if(cell) cell.insertBefore(m, cell.firstChild);
      else el.parentNode.insertBefore(m,el);
    } else {
      el.insertBefore(m,el.firstChild);
    }
  }
  return b.length;
};
W._headingText = function(el){ return (el.textContent||'').replace(/\s+/g,' ').trim(); };
W._headings = function(){
  if(!document.body) return [];
  return Array.prototype.filter.call(
    document.body.querySelectorAll('h1, h2, h3, .section-title'),
    function(e){ return W._headingText(e) && !e.parentElement.closest('.section-title') && e.getClientRects().length; });
};
W.headings = function(){ return JSON.stringify(W._headings().map(W._headingText)); };
// Wrap everything that follows the heading, level by level, leaving the heading itself full width.
W.wrapAfter = function(title){
  var h=W._headings().filter(function(e){ return W._headingText(e)===title; })[0];
  if(!h) return false;
  for(var node=h; node && node!==document.body; node=node.parentElement){
    var p=node.parentNode, rest=[];
    for(var n=node.nextSibling; n; n=n.nextSibling){
      if(!/^(SCRIPT|STYLE|TEMPLATE|NOSCRIPT)$/.test(n.nodeName)) rest.push(n);
    }
    if(!rest.some(function(x){ return x.nodeType===1; })) continue;
    if(/flex|grid/.test(getComputedStyle(p).display)) p.setAttribute('data-pdf-unflex','');
    var w=document.createElement('div');
    w.setAttribute('data-pdf-cols-wrap','');
    p.insertBefore(w, rest[0]);
    rest.forEach(function(x){ w.appendChild(x); });
  }
  return true;
};
W.apply = function(css, sel, grid, runs, avoidSel, spanSel, heading){
  W.cleanup();
  if(grid) W.markGrids();
  W.css(css);
  W.markCards();
  if(heading) return W.wrapAfter(heading);
  if(runs && runs.length){
    var b=W.blocks(sel, avoidSel, spanSel);
    var unflexed=[];
    runs.forEach(function(r){
      var s=Math.max(0, r[0]), e=Math.min(b.length-1, r[1]);
      var i=s, first=null, last=null;
      while(i<=e){
        var p=b[i] ? b[i].parentNode : null;
        if(!p){ i++; continue; }
        var j=i;
        while(j+1<=e && b[j+1] && b[j+1].parentNode===p) j++;
        var pcs=getComputedStyle(p);
        var gap=(pcs.rowGap && pcs.rowGap!=='normal') ? pcs.rowGap : '';
        if((pcs.display==='flex' || pcs.display==='inline-flex') && !p.hasAttribute('data-pdf-unflex')){
          p.setAttribute('data-pdf-unflex','');
          unflexed.push({p:p, gap:gap});
        }
        var w=document.createElement('div');
        w.setAttribute('data-pdf-cols-wrap','');
        p.insertBefore(w, b[i]);
        first=first||w;
        last=w;
        for(var k=i; k<=j; k++){
          if(gap && parseFloat(getComputedStyle(b[k]).marginBottom)===0){
            b[k].setAttribute('data-pdf-gap-mb', b[k].style.marginBottom || '');
            b[k].style.marginBottom = gap;
          }
          w.appendChild(b[k]);
        }
        i=j+1;
      }
      if(first){
        first.setAttribute('data-pdf-cols-first','');
        last.setAttribute('data-pdf-cols-last','');
      }
    });
    unflexed.forEach(function(info){
      if(!info.gap) return;
      W._kids(info.p).forEach(function(ch){
        if(!ch.hasAttribute('data-pdf-cols-wrap') && !ch.hasAttribute('data-pdf-gap-mb') &&
           parseFloat(getComputedStyle(ch).marginBottom)===0){
          ch.setAttribute('data-pdf-gap-mb', ch.style.marginBottom || '');
          ch.style.marginBottom = info.gap;
        }
      });
    });
  }
  return true;
};
})();
"""

ANALYSIS_KEYS = (
    "page_size", "orientation", "margin_top", "margin_right", "margin_bottom",
    "margin_left", "scale", "flatten_chrome", "avoid_breaks", "ignore_forced_breaks",
    "avoid_break_selectors", "hide_selectors", "custom_css", "grid_columns",
    "column_target", "column_span_selectors",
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
             after   = columns only below the chosen heading, with no forced page breaks
             plain   = no columns at all
             analysis= no columns, no page numbers (used to measure page breaks)"""
    parts: list[str] = []
    if s["exact_colors"] and mode != "analysis":
        parts.append(
            "* { -webkit-print-color-adjust: exact !important; "
            "print-color-adjust: exact !important; }"
        )
    if s["flatten_chrome"]:
        parts.append(FLATTEN_CSS)
    if int(s["scale"]) != 100:
        parts.append(f"html {{ zoom: {int(s['scale']) / 100:.4f}; }}")
    # The page's own print CSS must not override the Studio's page-break options.
    # :not(#_pdf) raises specificity so that these beat the page's class rules.
    every = "html *:not(#_pdf), html *:not(#_pdf)::before, html *:not(#_pdf)::after"
    if s["ignore_forced_breaks"]:
        parts.append(
            f"{every} {{ break-before: auto !important; page-break-before: auto !important; "
            "break-after: auto !important; page-break-after: auto !important; }"
        )
    if not s["avoid_breaks"]:
        parts.append(f"{every} {{ break-inside: auto !important; page-break-inside: auto !important; }}")
    cols = int(s["columns"])
    if cols > 1 and mode in ("normal", "scoped", "after"):
        if mode == "normal":
            target = s["column_target"].strip() or "body"
        else:
            target = "[data-pdf-cols-wrap]"
        if mode == "scoped" and s["column_new_page"]:
            parts.append(
                "[data-pdf-cols-first]:not(#_pdf):not(#_pdf) { break-before: page !important; }\n"
                "[data-pdf-cols-last]:not(#_pdf):not(#_pdf) { break-after: page !important; }"
            )
        parts.append(
            f"[data-pdf-unflex] {{ display: block !important; }}\n"
            f"{target} {{ display: block !important; column-count: {cols}; "
            f"column-gap: {float(s['column_gap'])}mm; column-fill: balance; }}"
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
        parts.append("[data-pdf-card] { break-inside: avoid; page-break-inside: avoid; }")
        parts.append(AVOID_BREAK_EXTRA)
    hide = s["hide_selectors"].strip().strip(",")
    if hide:
        parts.append(f"{hide} {{ display: none !important; }}")
    if s["custom_css"].strip():
        parts.append(s["custom_css"])
    if mode == "analysis":
        parts.append(FAST_ANALYSIS_CSS)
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