# app/viewer/html_preview.py
"""In-tab HTML preview for PdfViewerPanel (viewing only; conversion lives in Import)."""

from __future__ import annotations

from typing import Any

from PySide6.QtCore import QUrl

from app.viewer.pinyin_hover import HtmlPinyinHover

HTML_EXTS = (".html", ".htm", ".xhtml")


def is_html(path: str) -> bool:
    return str(path or "").lower().endswith(HTML_EXTS)


def show_html(panel: Any, path: str) -> None:
    """Replace the PDF area of the panel with a live web view of path."""
    from PySide6.QtWebEngineWidgets import QWebEngineView

    panel.close_doc()
    view = QWebEngineView()
    view.setAcceptDrops(False)  # dropped files open as tabs instead of navigating the preview
    HtmlPinyinHover(view)  # owned by the view
    layout = panel.layout()
    layout.insertWidget(layout.indexOf(panel._viewer_splitter), view, 1)
    panel._placeholder.setVisible(False)
    panel._viewer_splitter.setVisible(False)
    view.load(QUrl.fromLocalFile(path))
    panel._html_view = view
    panel._current_path = path
    panel._original_doc_path = path


def clear_html(panel: Any) -> None:
    """Remove the preview, if any, and give the panel back to the PDF widgets."""
    view = getattr(panel, "_html_view", None)
    if view is None:
        return
    panel._html_view = None
    panel._current_path = ""
    panel.layout().removeWidget(view)
    view.hide()
    view.deleteLater()
    panel._viewer_splitter.setVisible(True)
