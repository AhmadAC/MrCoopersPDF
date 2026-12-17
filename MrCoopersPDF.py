

# MrCoopersPDF.py
import argparse
import ctypes
import importlib.util
import logging
import os
import re
import sys
from functools import wraps
from pathlib import Path

# Configure environment for native KDE Plasma 6 / Dolphin file picker dialogs on Linux / Fedora Kinoite
# via XDG desktop portal integration before PySide6/Qt initializes.
if sys.platform.startswith("linux"):
    os.environ["QT_USE_PORTAL"] = "1"
    _desktop = (
        os.environ.get("XDG_CURRENT_DESKTOP", "")
        + ":"
        + os.environ.get("DESKTOP_SESSION", "")
    ).upper()
    if "KDE" in _desktop or "PLASMA" in _desktop or os.environ.get("KDE_FULL_SESSION"):
        if not os.environ.get("QT_QPA_PLATFORMTHEME") or os.environ.get("QT_QPA_PLATFORMTHEME") == "kde":
            os.environ["QT_QPA_PLATFORMTHEME"] = "xdgdesktopportal"

# Ensure the project directory is always the first lookup path in sys.path,
# preventing ModuleNotFoundError when Windows launches the script from another folder.
PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtGui import QFileOpenEvent, QIcon, QImageReader
from PySide6.QtWidgets import QApplication, QMessageBox


def _clean_action_text(text: str) -> str:
    """Strips mnemonic '&' prefixes while preserving escaped '&&' and standalone ' & ' as '&'."""
    return re.sub(r'&&|&(?=\S)', lambda m: '&' if m.group(0) == '&&' else '', text)


_AMPERSAND_FIX_INSTALLED = False


def install_global_ampersand_fix() -> None:
    """Globally strips mnemonic '&' prefixes across PySide6 actions, menus, buttons, tabs, and group boxes."""
    global _AMPERSAND_FIX_INSTALLED
    if _AMPERSAND_FIX_INSTALLED:
        return

    from PySide6 import QtGui, QtWidgets

    def _clean_kwargs(kwargs: dict) -> dict:
        for kw in ("text", "title", "label"):
            if kw in kwargs and isinstance(kwargs[kw], str):
                kwargs[kw] = _clean_action_text(kwargs[kw])
        return kwargs

    def _clean_text_or_icon_text(args: tuple, kwargs: dict):
        if args:
            if isinstance(args[0], str):
                args = (_clean_action_text(args[0]),) + args[1:]
            elif len(args) > 1 and isinstance(args[0], QIcon) and isinstance(args[1], str):
                args = (args[0], _clean_action_text(args[1])) + args[2:]
        return args, _clean_kwargs(kwargs)

    def _clean_after_one_arg(args: tuple, kwargs: dict):
        if len(args) > 1:
            if isinstance(args[1], str):
                args = (args[0], _clean_action_text(args[1])) + args[2:]
            elif len(args) > 2 and isinstance(args[1], QIcon) and isinstance(args[2], str):
                args = (args[0], args[1], _clean_action_text(args[2])) + args[3:]
        return args, _clean_kwargs(kwargs)

    def _clean_after_two_args(args: tuple, kwargs: dict):
        if len(args) > 2:
            if isinstance(args[2], str):
                args = (args[0], args[1], _clean_action_text(args[2])) + args[3:]
            elif len(args) > 3 and isinstance(args[2], QIcon) and isinstance(args[3], str):
                args = (args[0], args[1], args[2], _clean_action_text(args[3])) + args[4:]
        return args, _clean_kwargs(kwargs)

    def _wrap_method(cls, method_name: str, cleaner) -> None:
        if cls is None or method_name not in cls.__dict__:
            return
        orig = cls.__dict__[method_name]
        if getattr(orig, "_ampersand_fixed", False):
            return

        @wraps(orig)
        def wrapper(self, *args, **kwargs):
            args, kwargs = cleaner(args, kwargs)
            return orig(self, *args, **kwargs)

        wrapper._ampersand_fixed = True
        setattr(cls, method_name, wrapper)

    # Actions
    QAction = getattr(QtGui, "QAction", None)
    for m in ("__init__", "setText", "setIconText"):
        _wrap_method(QAction, m, _clean_text_or_icon_text)

    # Buttons
    for cls_name in (
        "QAbstractButton",
        "QPushButton",
        "QCheckBox",
        "QRadioButton",
        "QToolButton",
        "QCommandLinkButton",
    ):
        cls = getattr(QtWidgets, cls_name, None)
        for m in ("__init__", "setText"):
            _wrap_method(cls, m, _clean_text_or_icon_text)

    # Menus, menu bars, toolbars, and widget actions
    QMenu = getattr(QtWidgets, "QMenu", None)
    for m in ("__init__", "setTitle", "addAction", "addMenu"):
        _wrap_method(QMenu, m, _clean_text_or_icon_text)

    QMenuBar = getattr(QtWidgets, "QMenuBar", None)
    for m in ("addAction", "addMenu"):
        _wrap_method(QMenuBar, m, _clean_text_or_icon_text)

    _wrap_method(getattr(QtWidgets, "QToolBar", None), "addAction", _clean_text_or_icon_text)
    _wrap_method(getattr(QtWidgets, "QWidget", None), "addAction", _clean_text_or_icon_text)

    # Tabs
    QTabBar = getattr(QtWidgets, "QTabBar", None)
    _wrap_method(QTabBar, "addTab", _clean_text_or_icon_text)
    _wrap_method(QTabBar, "insertTab", _clean_after_one_arg)
    _wrap_method(QTabBar, "setTabText", _clean_after_one_arg)

    QTabWidget = getattr(QtWidgets, "QTabWidget", None)
    _wrap_method(QTabWidget, "addTab", _clean_after_one_arg)
    _wrap_method(QTabWidget, "insertTab", _clean_after_two_args)
    _wrap_method(QTabWidget, "setTabText", _clean_after_one_arg)

    # Group boxes & dialog buttons
    QGroupBox = getattr(QtWidgets, "QGroupBox", None)
    for m in ("__init__", "setTitle"):
        _wrap_method(QGroupBox, m, _clean_text_or_icon_text)

    _wrap_method(QMessageBox, "addButton", _clean_text_or_icon_text)
    _wrap_method(getattr(QtWidgets, "QDialogButtonBox", None), "addButton", _clean_text_or_icon_text)

    _AMPERSAND_FIX_INSTALLED = True


install_global_ampersand_fix()

# Fast non-importing dependency availability checks
if importlib.util.find_spec("pypdf") is None:
    _app = QApplication(sys.argv)
    QMessageBox.critical(
        None, "Missing dependency", "Install the pypdf library:\n\npip install pypdf"
    )
    sys.exit(1)

if (
    importlib.util.find_spec("pymupdf") is None
    and importlib.util.find_spec("fitz") is None
):
    _app = QApplication(sys.argv)
    QMessageBox.critical(
        None, "Missing dependency", "Install PyMuPDF:\n\npip install pymupdf"
    )
    sys.exit(1)

from app.constants import APP_VERSION
from app.styles import STYLE, STYLE_LIGHT
from app.utils import _make_palette, setup_logging
from app.window import MainWindow

_SUPPORTED_CLI_EXTS = (".pdf", ".html", ".htm", ".xhtml")


class MrCoopersPDFApplication(QApplication):
    """Custom QApplication subclass to handle operating system file open events."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.main_window: MainWindow | None = None
        self._pending_files: list[str] = []

    def set_main_window(self, window: MainWindow) -> None:
        self.main_window = window
        for f in self._pending_files:
            _open_file_in_window(self.main_window, f)
        self._pending_files.clear()

    def event(self, event: QEvent) -> bool:
        if event.type() == QEvent.Type.FileOpen:
            assert isinstance(event, QFileOpenEvent)
            file_path = event.file()
            if file_path:
                clean_path = _clean_and_resolve_path(file_path)
                if self.main_window is not None:
                    _open_file_in_window(self.main_window, clean_path)
                else:
                    self._pending_files.append(clean_path)
                return True
        return super().event(event)


def _clean_and_resolve_path(raw_path: str) -> str:
    """Strips quotes and handles URL/file prefixes from OS Open With arguments."""
    p = raw_path.strip().strip('"').strip("'")
    if p.startswith("file:///"):
        p = p[8:] if sys.platform == "win32" else p[7:]
    elif p.startswith("file://"):
        p = p[7:]
    return os.path.abspath(os.path.expanduser(p))


def _open_file_in_window(window: MainWindow, file_path: str) -> bool:
    """Safely loads a PDF or HTML file into MainWindow using available loader methods."""
    if not os.path.isfile(file_path):
        return False

    try:
        if hasattr(window, "_load_and_track"):
            window._load_and_track(file_path)
            return True
        elif hasattr(window, "open_file"):
            window.open_file(file_path)
            return True
        elif hasattr(window, "open_document"):
            window.open_document(file_path)
            return True
        elif hasattr(window, "load_file"):
            window.load_file(file_path)
            return True
        else:
            logging.getLogger(__name__).error("No valid document open method found on MainWindow")
            return False
    except Exception as exc:
        logging.getLogger(__name__).error("Failed opening document '%s': %s", file_path, exc)
        return False


def _ensure_icons():
    """Ensure icon_512.png and icon.ico are generated and in sync with MrCoopersPDF.svg."""
    ico_path = PROJECT_ROOT / "icon.ico"
    png_path = PROJECT_ROOT / "icon_512.png"
    svg_path = PROJECT_ROOT / "MrCoopersPDF.svg"

    if not svg_path.is_file():
        return

    needs_generation = False
    if not ico_path.is_file() or not png_path.is_file():
        needs_generation = True
    else:
        try:
            svg_mtime = svg_path.stat().st_mtime
            if svg_mtime > ico_path.stat().st_mtime or svg_mtime > png_path.stat().st_mtime:
                needs_generation = True
        except Exception:
            pass

    if needs_generation:
        try:
            from generate_icons import generate_all_icons

            generate_all_icons(PROJECT_ROOT)
        except Exception as exc:
            logging.getLogger(__name__).warning("Icon auto-generation skipped: %s", exc)


def _excepthook(exc_type, exc_value, exc_traceback):
    """Route uncaught exceptions through the logging framework."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc_value, exc_traceback)
        return
    logging.getLogger(__name__).critical(
        "Uncaught exception",
        exc_info=(exc_type, exc_value, exc_traceback),
    )
    try:
        if QApplication.instance() is not None:
            QMessageBox.critical(
                None,
                "Unexpected error",
                f"{exc_type.__name__}: {exc_value}\n\nDetails logged.",
            )
    except Exception:
        pass


def _load_dark_pref() -> bool:
    try:
        import json
        from app.i18n import _CONFIG_PATH

        with open(_CONFIG_PATH, "r", encoding="utf-8") as f:
            return json.load(f).get("dark_mode", True)
    except Exception:
        return True


def _parse_args(argv: list[str]) -> list[str]:
    """
    Parses CLI arguments safely. Uses parse_known_args so unknown flags or
    filenames with leading hyphens never crash the application on launch.
    """
    parser = argparse.ArgumentParser(
        prog="MrCoopersPDF",
        description="MrCoopersPDF — fast desktop PDF editor.",
        add_help=True,
    )
    parser.add_argument(
        "files",
        nargs="*",
        metavar="FILE",
        help="One or more PDF or HTML files to open.",
    )
    parser.add_argument(
        "-v",
        "--version",
        action="version",
        version=f"MrCoopersPDF {APP_VERSION}",
    )

    args, unknown = parser.parse_known_args(argv)

    extracted_files: list[str] = list(args.files or [])
    for extra in unknown:
        if extra and not extra.startswith("-"):
            extracted_files.append(extra)
        elif extra and (extra.lower().endswith(_SUPPORTED_CLI_EXTS) or os.path.isfile(extra)):
            extracted_files.append(extra)

    return extracted_files


def main():
    if sys.platform == "win32":
        try:
            myappid = "MrCoopersPDF.desktop.editor.release"
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(myappid)
        except Exception:
            pass

    setup_logging()
    sys.excepthook = _excepthook

    # Resolve all incoming file arguments to absolute paths immediately
    raw_files = _parse_args(sys.argv[1:])
    input_files: list[str] = []
    for f in raw_files:
        clean_p = _clean_and_resolve_path(f)
        if os.path.isfile(clean_p) and clean_p.lower().endswith(_SUPPORTED_CLI_EXTS):
            input_files.append(clean_p)

    # If another instance is running, pass the files and exit
    if input_files:
        try:
            from app.single_instance import send_to_existing

            if send_to_existing(input_files):
                sys.exit(0)
        except Exception as exc:
            logging.getLogger(__name__).warning("Single-instance check failed: %s", exc)

    # Set working directory to project root for consistent relative asset lookups
    try:
        os.chdir(PROJECT_ROOT)
    except Exception:
        pass

    QImageReader.setAllocationLimit(0)
    # Required before QApplication creation when QtWebEngineWidgets is lazily imported later
    QApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts, True)
    app = MrCoopersPDFApplication(sys.argv)
    app.setAttribute(Qt.ApplicationAttribute.AA_DontUseNativeDialogs, False)

    _ensure_icons()

    ico_path = PROJECT_ROOT / "icon.ico"
    png_path = PROJECT_ROOT / "icon_512.png"
    svg_path = PROJECT_ROOT / "MrCoopersPDF.svg"
    icon_file = (
        ico_path
        if ico_path.is_file()
        else (png_path if png_path.is_file() else (svg_path if svg_path.is_file() else None))
    )
    if icon_file:
        app_icon = QIcon(str(icon_file))
        app.setWindowIcon(app_icon)

    app.setApplicationName("MrCoopersPDF")
    app.setApplicationDisplayName("")
    app.setStyle("Fusion")
    dark = _load_dark_pref()
    app.setPalette(_make_palette(dark))
    app.setStyleSheet(STYLE if dark else STYLE_LIGHT)

    try:
        from app.recovery import purge_old_recovery

        purge_old_recovery()
    except Exception:
        pass

    window = MainWindow()
    app.set_main_window(window)

    if icon_file:
        window.setWindowIcon(QIcon(str(icon_file)))

    window.showMaximized()

    # Open all target files (PDFs in tabs, HTML files in maximized HTML to PDF Studio)
    if input_files:
        QTimer.singleShot(
            0,
            lambda files=list(input_files): [
                _open_file_in_window(window, fp) for fp in files
            ],
        )

    sys.exit(app.exec())


if __name__ == "__main__":
    main()
