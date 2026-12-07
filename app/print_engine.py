# app/print_engine.py
"""MrCoopersPDF – shared print engine.

One implementation used by both the viewer print dialog and the Printer Accounting
tool.  Three delivery routes, all executed on a background thread so the UI never
freezes:

  socket  – PDF straight to the printer's raw port 9100 behind a PJL header
            (printer RIPs the PDF itself: the fastest route, vector quality).
  cups    – ``lp`` to a CUPS queue (Linux / macOS).
  qprinter– Windows spooler via Qt (pages are rasterised, so this is the slow
            fallback; only used for printers that cannot take PDF directly).

Nothing in this module touches the GUI thread except through Qt signals.
"""
from __future__ import annotations

import contextlib
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import unicodedata

from PySide6.QtCore import QThread, Signal

_log = logging.getLogger(__name__)

# --------------------------------------------------------------------------- #
# Tunables
# --------------------------------------------------------------------------- #
UEL = b"\x1b%-12345X"                 # PJL "Universal Exit Language"
CONNECT_TIMEOUT = 6.0                 # seconds to establish the TCP connection
CONNECT_ATTEMPTS = 3                  # retries are safe: nothing has been sent yet
SEND_STALL_TIMEOUT = 90.0             # printer may stall while warming up / RIPping
DRAIN_TIMEOUT = 2.0                   # wait for the printer to close after the last byte
SEND_CHUNK = 256 * 1024
SOCKET_SNDBUF = 1024 * 1024
PROGRESS_MIN_INTERVAL = 0.06          # throttle signals, a flood of them stalls the UI

COLOR_RENDER_DPI = 200                # QPrinter route only
GRAY_RENDER_DPI = 300
RASTER_CACHE_BYTES = 256 * 1024 * 1024  # QPrinter route: max RAM for the multi-copy cache


class PrintCancelled(Exception):
    """Raised inside the worker when the user cancels."""


class PrinterConnectError(RuntimeError):
    """Printer could not be reached (nothing was sent)."""


# --------------------------------------------------------------------------- #
# Small pure helpers
# --------------------------------------------------------------------------- #
def is_color_mode(text: str) -> bool:
    t = text or ""
    return "Color" in t and "Black" not in t and "Mono" not in t


def pjl_safe(value, maxlen: int = 80, fallback: str = "") -> str:
    """Make a value safe to embed inside a quoted PJL string.

    Strips quotes, CR/LF/ESC and every other control or non-ASCII character
    (accents are folded: "é" -> "e").  An un-sanitised file name such as
    ``Résumé "final".pdf`` used to raise UnicodeEncodeError or break out of the
    PJL string, so the job failed or the attributes were corrupted.
    """
    s = unicodedata.normalize("NFKD", str(value or ""))
    s = s.encode("ascii", "ignore").decode("ascii")
    s = "".join(ch for ch in s if 32 <= ord(ch) < 127 and ch != '"')
    s = s.strip()[:maxlen]
    return s or fallback


def parse_host_port(text: str, default_port: int = 9100) -> tuple[str, int]:
    """Accept ``host``, ``host:port``, ``[v6]:port`` or a bare IPv6 address."""
    t = (text or "").strip()
    if not t:
        raise ValueError("Printer IP address / host name is empty.")
    if re.search(r"\s", t):
        raise ValueError(f"'{t}' is not a valid printer address.")
    host, port = t, default_port
    m = re.match(r"^\[([^\]]+)\](?::(\d+))?$", t)
    if m:
        host = m.group(1)
        port = int(m.group(2)) if m.group(2) else default_port
    elif t.count(":") == 1:
        h, p = t.split(":")
        if p.isdigit():
            host, port = h, int(p)
    if not host or not (0 < port < 65536):
        raise ValueError(f"'{t}' is not a valid printer address.")
    return host, port


def build_pjl_header(*, user: str, pin: str, acct: str, jobname: str, copies: int,
                     collate: bool, paper: str, orient: str, is_color: bool,
                     duplex: str) -> bytes:
    """PJL/JCL header for Fuji Xerox ApeosPort direct PDF printing.

    The commands themselves are unchanged from the original implementation; only
    the *values* are sanitised.
    """
    user = pjl_safe(user, 64, "none")
    pin = pjl_safe(pin, 64)
    acct = pjl_safe(acct, 64)
    jobname = pjl_safe(jobname, 80, "document.pdf")
    paper = pjl_safe(paper, 32, "A4")
    copies = max(1, int(copies or 1))

    pjl = [
        UEL.decode("latin-1") + "@PJL",
        f'@PJL SET JOBATTR = "@JOAU={user}"',
        f'@PJL SET JOBATTR = "@JOAP={pin}"',
    ]
    if acct:
        pjl.append(f'@PJL SET JOBATTR = "@DAID={acct}"')
    pjl.append(f'@PJL SET JOBNAME = "{jobname}"')

    pjl.append(f"@PJL SET QTY = {copies}" if collate else f"@PJL SET COPIES = {copies}")
    pjl.append(f"@PJL SET PAPER = {paper}")

    if "Landscape" in orient:
        pjl.append("@PJL SET ORIENTATION = LANDSCAPE")
    elif "Portrait" in orient:
        pjl.append("@PJL SET ORIENTATION = PORTRAIT")

    if is_color:
        pjl.append("@PJL SET COLORMODE = COLOR")
        pjl.append("@PJL SET RENDERMODE = COLOR")
    else:
        pjl.append("@PJL SET COLORMODE = MONO")
        pjl.append("@PJL SET RENDERMODE = GRAYSCALE")
        pjl.append("@PJL SET DATAMODE = GRAYSCALE")
        pjl.append("@PJL SET COLOR = OFF")
        pjl.append("@PJL SET PROCESSCOLOR = OFF")

    if "Long Edge" in duplex:
        pjl.append("@PJL SET DUPLEX = ON\r\n@PJL SET BINDING = LONGEDGE")
    elif "Short Edge" in duplex:
        pjl.append("@PJL SET DUPLEX = ON\r\n@PJL SET BINDING = SHORTEDGE")
    else:
        pjl.append("@PJL SET DUPLEX = OFF")

    pjl.append("@PJL ENTER LANGUAGE = PDF\r\n")
    return "\r\n".join(pjl).encode("latin-1")


PJL_TRAILER = b"\r\n" + UEL


def describe_net_error(host: str, port: int, exc: BaseException) -> str:
    if isinstance(exc, socket.gaierror):
        return f"Cannot resolve printer address '{host}'. Check the IP / host name."
    if isinstance(exc, ConnectionRefusedError):
        return (f"Printer {host}:{port} refused the connection. It is either off, "
                f"busy with another raw job, or port {port} is disabled.")
    if isinstance(exc, (socket.timeout, TimeoutError)):
        return f"Printer {host}:{port} did not respond (timed out). Check power and network."
    if isinstance(exc, (ConnectionResetError, BrokenPipeError, ConnectionAbortedError)):
        return (f"Printer {host}:{port} dropped the connection mid-job. "
                f"The job may be incomplete - check the printer before re-sending.")
    if isinstance(exc, OSError) and getattr(exc, "errno", None) in (101, 113, 10051, 10065):
        return f"No network route to printer {host}. Check your network / VPN."
    return f"Network error talking to {host}:{port}: {exc}"


# --------------------------------------------------------------------------- #
# PDF preparation (page subset, decrypt, orientation, grayscale)
# --------------------------------------------------------------------------- #
def prepare_print_pdf(src: str, password: str = "", pages: list[int] | None = None,
                      grayscale: bool = False, orient: str = "",
                      cancel=None, progress=None) -> tuple[str, bool]:
    """Return ``(path, is_temp)`` of a PDF that is ready to send to a printer.

    The original file is returned untouched when no change is required, so the
    common "print the whole document" case costs nothing.

    * Page subsets use ``Document.select`` (vector copy, no re-encoding).
    * Encrypted PDFs are decrypted - the printer cannot open them otherwise.
    * Grayscale uses ``Page.recolor`` (stays vector, text stays sharp and tiny).
      Only if that is unavailable does it fall back to a lossless 300 dpi raster.
    """
    import fitz

    cancel = cancel or (lambda: False)
    progress = progress or (lambda pct, msg: None)

    doc = fitz.open(str(src))
    out = None
    try:
        if doc.needs_pass:
            if not password or not doc.authenticate(password):
                raise RuntimeError("The PDF is password-protected and the password was not accepted.")
        encrypted = bool(doc.is_encrypted)

        total = doc.page_count
        if total <= 0:
            raise RuntimeError("The PDF has no pages.")
        sel = [p for p in (pages if pages else range(total)) if 0 <= p < total]
        if not sel:
            raise RuntimeError("No valid pages selected to print.")
        subset = sel != list(range(total))

        deltas: list[int] = []
        for p in sel:
            r = doc[p].rect
            nat_land = r.width > r.height
            force_land = "Landscape" in orient
            force_port = "Portrait" in orient
            deltas.append(90 if ((force_land and not nat_land) or (force_port and nat_land)) else 0)

        if not (encrypted or subset or grayscale or any(deltas)):
            return str(src), False

        progress(5, "Preparing pages...")
        if subset:
            doc.select(sel)
        for i, d in enumerate(deltas):
            if d:
                pg = doc[i]
                pg.set_rotation((pg.rotation + d) % 360)

        if grayscale:
            fallback: list[int] = []
            for i in range(doc.page_count):
                if cancel():
                    raise PrintCancelled("Cancelled.")
                progress(5 + int(20 * (i + 1) / doc.page_count), f"Converting page {i + 1} to grayscale...")
                try:
                    doc[i].recolor(1)
                except Exception:
                    fallback.append(i)
            for i in fallback:
                if cancel():
                    raise PrintCancelled("Cancelled.")
                page = doc[i]
                rect = page.rect
                pix = page.get_pixmap(dpi=300, colorspace=fitz.csGRAY, alpha=False)
                newp = doc.new_page(pno=i, width=rect.width, height=rect.height)
                newp.insert_image(newp.rect, stream=pix.tobytes("png"))
                doc.delete_page(i + 1)

        fd, out = tempfile.mkstemp(prefix="MrCoopersPDF_print_", suffix=".pdf")
        os.close(fd)
        # garbage=1 drops the pages we did not select; no deflate/dedup passes (slow, useless on a LAN)
        doc.save(out, garbage=1, deflate=False, encryption=fitz.PDF_ENCRYPT_NONE)

        chk = fitz.open(out)
        try:
            if chk.page_count != len(sel):
                raise RuntimeError("Internal error: prepared PDF has the wrong page count.")
        finally:
            chk.close()
        return out, True
    except BaseException:
        if out and os.path.exists(out):
            with contextlib.suppress(OSError):
                os.unlink(out)
        raise
    finally:
        with contextlib.suppress(Exception):
            doc.close()


# --------------------------------------------------------------------------- #
# Raw port 9100 transport
# --------------------------------------------------------------------------- #
def _connect(host: str, port: int, cancel, attempts: int = CONNECT_ATTEMPTS) -> socket.socket:
    last: BaseException | None = None
    for i in range(attempts):
        if cancel():
            raise PrintCancelled("Cancelled.")
        try:
            return socket.create_connection((host, port), timeout=CONNECT_TIMEOUT)
        except socket.gaierror as e:
            last = e
            break  # retrying a bad name is pointless
        except OSError as e:
            last = e
            if i + 1 < attempts:
                time.sleep(0.4 * (i + 1))  # printers often need a moment after the previous job closes
    raise PrinterConnectError(describe_net_error(host, port, last or OSError("unknown")))


def probe_printer(host: str, port: int = 9100, cancel=None) -> None:
    """Fail fast (before heavy preparation) when the printer is unreachable."""
    s = _connect(host, port, cancel or (lambda: False), attempts=2)
    s.close()


def send_raw_job(host: str, port: int, header: bytes, body, trailer: bytes,
                 progress, cancel, base_pct: int = 30) -> int:
    """Stream ``header + body + trailer`` to a raw TCP print port.

    ``body`` is a file path (streamed, never fully loaded) or bytes.
    Returns the number of bytes sent.
    """
    if isinstance(body, (bytes, bytearray, memoryview)):
        size = len(body)
    else:
        size = os.path.getsize(body)
    total = len(header) + size + len(trailer)

    progress(base_pct - 10, f"Connecting to {host}:{port}...")
    sock = _connect(host, port, cancel)
    sent = 0
    last_emit = 0.0
    try:
        sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        with contextlib.suppress(OSError):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SOCKET_SNDBUF)
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
        sock.settimeout(SEND_STALL_TIMEOUT)

        def emit(force=False):
            nonlocal last_emit
            now = time.monotonic()
            if force or now - last_emit >= PROGRESS_MIN_INTERVAL:
                last_emit = now
                pct = base_pct + int((sent / max(1, total)) * (95 - base_pct))
                progress(pct, f"Sending {sent // 1024} / {total // 1024} KB...")

        sock.sendall(header)
        sent += len(header)

        if isinstance(body, (bytes, bytearray, memoryview)):
            mv = memoryview(body)
            for off in range(0, len(mv), SEND_CHUNK):
                if cancel():
                    raise PrintCancelled("Cancelled.")
                chunk = mv[off:off + SEND_CHUNK]
                sock.sendall(chunk)
                sent += len(chunk)
                emit()
        else:
            with open(body, "rb") as f:
                while True:
                    if cancel():
                        raise PrintCancelled("Cancelled.")
                    buf = f.read(SEND_CHUNK)
                    if not buf:
                        break
                    sock.sendall(buf)
                    sent += len(buf)
                    emit()

        sock.sendall(trailer)
        sent += len(trailer)
        emit(force=True)

        # Half-close, then wait briefly for the printer to close its side. This proves the
        # whole job left our TCP buffers instead of being dropped by an immediate close().
        with contextlib.suppress(OSError):
            sock.shutdown(socket.SHUT_WR)
        sock.settimeout(DRAIN_TIMEOUT)
        with contextlib.suppress(OSError):  # timeout / reset after a complete send is not an error
            while sock.recv(4096):
                pass
        return sent
    except PrintCancelled:
        _abort_stream(sock, sent)
        raise
    except OSError as e:
        _abort_stream(sock, sent)
        raise RuntimeError(describe_net_error(host, port, e)) from e
    finally:
        with contextlib.suppress(OSError):
            sock.close()


def _abort_stream(sock: socket.socket, sent: int) -> None:
    """Best effort: terminate a half-sent PJL job so the printer does not wait for more data."""
    if sent <= 0:
        return
    with contextlib.suppress(OSError):
        sock.settimeout(1.0)
        sock.sendall(UEL)


# --------------------------------------------------------------------------- #
# CUPS
# --------------------------------------------------------------------------- #
def _cups_gray_option(queue: str) -> list[str]:
    """Pick the ColorModel value the queue's PPD actually offers."""
    try:
        res = subprocess.run(["lpoptions", "-p", queue, "-l"], capture_output=True,
                             text=True, timeout=5)
        for line in res.stdout.splitlines():
            key = line.split("/", 1)[0]
            if key in ("ColorModel", "CNColorMode", "ColorMode"):
                choices = re.sub(r"^[^:]*:\s*", "", line).replace("*", "").split()
                for want in ("Gray", "Grayscale", "KGray", "Mono", "Monochrome", "Black", "mono"):
                    if want in choices:
                        return ["-o", f"{key}={want}"]
    except (OSError, subprocess.SubprocessError):
        pass
    return ["-o", "ColorModel=Gray"]


def build_cups_command(queue: str, pdf_path: str, *, copies: int, collate: bool, duplex: str,
                       paper: str, is_color: bool, orient: str, title: str) -> list[str]:
    cmd = ["lp", "-d", queue, "-n", str(max(1, int(copies or 1))), "-t", title or "document"]
    cmd += ["-o", "Collate=True" if collate else "Collate=False"]
    if "Long Edge" in duplex:
        cmd += ["-o", "sides=two-sided-long-edge"]
    elif "Short Edge" in duplex:
        cmd += ["-o", "sides=two-sided-short-edge"]
    else:
        cmd += ["-o", "sides=one-sided"]
    if paper:
        cmd += ["-o", f"media={paper}"]
    if "Landscape" in orient:
        cmd += ["-o", "orientation-requested=4", "-o", "landscape"]
    elif "Portrait" in orient:
        cmd += ["-o", "orientation-requested=3", "-o", "portrait"]
    if is_color:
        cmd += ["-o", "ColorModel=Color", "-o", "print-color-mode=color"]
    else:
        cmd += _cups_gray_option(queue) + ["-o", "print-color-mode=monochrome"]
    cmd.append(os.path.abspath(str(pdf_path)))
    return cmd


# --------------------------------------------------------------------------- #
# Worker thread
# --------------------------------------------------------------------------- #
class _FastPrintWorker(QThread):
    """Runs one print job off the GUI thread.

    ``job_type``  "socket" | "cups" | "qprinter"
    ``target``    IP/host (socket) or queue / printer name
    ``payload_or_pdf``
                  path of the source PDF.  (Legacy: for "socket" a bytes object is sent
                  as-is, with no preparation and no header.)
    ``job_kwargs``
                  pages (0-based list or None), password, copies, collate, duplex, paper,
                  color, orient, user, pin, acct, jobname, port, output_file
    """
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, job_type: str, target: str, payload_or_pdf, job_kwargs: dict, parent=None):
        super().__init__(parent)
        self.job_type = job_type
        self.target = target
        self.payload_or_pdf = payload_or_pdf
        self.kwargs = job_kwargs or {}
        self._is_cancelled = False
        self._last_progress = 0.0
        self._temp_files: list[str] = []

    # -- public ----------------------------------------------------------- #
    def cancel(self):
        self._is_cancelled = True

    # -- plumbing --------------------------------------------------------- #
    def _cancelled(self) -> bool:
        return self._is_cancelled

    def _emit(self, pct: int, msg: str, force: bool = False):
        now = time.monotonic()
        if force or now - self._last_progress >= PROGRESS_MIN_INTERVAL:
            self._last_progress = now
            self.progress.emit(max(0, min(100, int(pct))), msg)

    def _prepare(self, grayscale: bool, orient: str, lo: int = 0, hi: int = 30) -> str:
        """Run prepare_print_pdf and remember the temp file for cleanup."""
        span = hi - lo
        path, is_temp = prepare_print_pdf(
            self.payload_or_pdf,
            password=self.kwargs.get("password", ""),
            pages=self.kwargs.get("pages", self.kwargs.get("page_indices")),
            grayscale=grayscale,
            orient=orient,
            cancel=self._cancelled,
            progress=lambda p, m: self._emit(lo + p * span // 100, m),
        )
        if is_temp:
            self._temp_files.append(path)
        return path

    def run(self):
        try:
            if self.job_type == "socket":
                msg = self._run_socket()
            elif self.job_type == "cups":
                msg = self._run_cups()
            elif self.job_type == "qprinter":
                msg = self._run_qprinter()
            else:
                raise RuntimeError(f"Unknown print route '{self.job_type}'.")
            self._emit(100, "Done.", force=True)
            self.finished.emit(True, msg)
        except PrintCancelled:
            self.finished.emit(False, "Cancelled.")
        except Exception as exc:  # noqa: BLE001 - everything must reach the user
            _log.exception("Print job failed")
            self.finished.emit(False, str(exc) or exc.__class__.__name__)
        finally:
            for p in self._temp_files:
                with contextlib.suppress(OSError):
                    os.unlink(p)
            self._temp_files.clear()

    # -- route: raw 9100 -------------------------------------------------- #
    def _run_socket(self) -> str:
        host, port = parse_host_port(self.target, int(self.kwargs.get("port", 9100)))

        if isinstance(self.payload_or_pdf, (bytes, bytearray, memoryview)):  # legacy: ready-made payload
            self._emit(10, f"Connecting to {host}:{port}...", force=True)
            send_raw_job(host, port, b"", self.payload_or_pdf, b"", self._emit, self._cancelled)
            return f"Sent successfully to {host}:{port}!"

        k = self.kwargs
        color = is_color_mode(k.get("color", "Color"))
        orient = k.get("orient", "")

        forced_orient = ("Landscape" in orient) or ("Portrait" in orient)
        needs_prep = bool(k.get("pages") or k.get("page_indices") or not color
                          or forced_orient or k.get("password"))
        if needs_prep:
            self._emit(2, f"Checking printer {host}...", force=True)
            probe_printer(host, port, self._cancelled)  # fail before spending time on conversion

        pdf = self._prepare(grayscale=not color, orient=orient)
        header = build_pjl_header(
            user=k.get("user", ""), pin=k.get("pin", ""), acct=k.get("acct", ""),
            jobname=k.get("jobname") or os.path.basename(str(self.payload_or_pdf)),
            copies=k.get("copies", 1), collate=bool(k.get("collate", True)),
            paper=k.get("paper", "A4"), orient=orient, is_color=color,
            duplex=k.get("duplex", "1-Sided"),
        )
        send_raw_job(host, port, header, pdf, PJL_TRAILER, self._emit, self._cancelled)
        return f"Sent successfully to {host}:{port}!"

    # -- route: CUPS ------------------------------------------------------ #
    def _run_cups(self) -> str:
        if shutil.which("lp") is None:
            raise RuntimeError("The CUPS 'lp' command was not found. Install the CUPS client tools.")
        k = self.kwargs
        color = is_color_mode(k.get("color", "Color"))
        orient = k.get("orient", "")
        pdf = self._prepare(grayscale=not color, orient=orient)

        self._emit(35, f"Spooling to CUPS queue '{self.target}'...", force=True)
        cmd = build_cups_command(
            self.target, pdf, copies=k.get("copies", 1), collate=bool(k.get("collate", True)),
            duplex=k.get("duplex", "1-Sided"), paper=k.get("paper", "A4"), is_color=color,
            orient=orient, title=k.get("jobname") or os.path.basename(str(self.payload_or_pdf)),
        )
        try:
            res = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        except subprocess.TimeoutExpired as e:
            raise RuntimeError("CUPS did not accept the job within 60 s. Is the print service running?") from e
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"CUPS returned code {res.returncode}")
        return f"Sent to CUPS printer '{self.target}'!\n{res.stdout.strip()}"

    # -- route: Qt / Windows spooler -------------------------------------- #
    @staticmethod
    def _page_is_landscape(page) -> bool:
        r = page.rect  # already includes /Rotate
        return r.width > r.height

    def _choose_sheet_landscape(self, doc, pages, orient: str) -> bool:
        if "Landscape" in orient:
            return True
        if "Portrait" in orient:
            return False
        land = sum(1 for p in pages if self._page_is_landscape(doc[p]))
        if land * 2 == len(pages):
            return self._page_is_landscape(doc[pages[0]])
        return land * 2 > len(pages)

    def _run_qprinter(self) -> str:
        import fitz
        from PySide6.QtCore import QRectF
        from PySide6.QtGui import QImage, QPageLayout, QPageSize, QPainter
        from PySide6.QtPrintSupport import QPrinter

        k = self.kwargs
        printer_name = self.target
        pdf_path = str(self.payload_or_pdf)
        copies = max(1, int(k.get("copies", 1) or 1))
        collate = bool(k.get("collate", True))
        is_color = is_color_mode(k.get("color", "Color"))
        orient = k.get("orient", "")
        output_file = k.get("output_file")
        pages_arg = k.get("pages", k.get("page_indices"))

        doc = fitz.open(pdf_path)
        try:
            if doc.needs_pass and not doc.authenticate(k.get("password", "")):
                raise RuntimeError("The PDF is password-protected and the password was not accepted.")
            total = doc.page_count
            pages = [p for p in (pages_arg or range(total)) if 0 <= p < total]
            if not pages:
                raise RuntimeError("No pages to print.")
            sheet_landscape = self._choose_sheet_landscape(doc, pages, orient)

            self._emit(10, f"Initializing {printer_name}...", force=True)
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPrinterName(printer_name)
            if not output_file and not printer.isValid():
                raise RuntimeError(f"Printer '{printer_name}' is not available. Is it installed and online?")
            printer.setDocName(os.path.basename(pdf_path))
            if output_file:
                printer.setOutputFileName(str(output_file))

            printer.setColorMode(QPrinter.ColorMode.Color if is_color else QPrinter.ColorMode.GrayScale)

            duplex = k.get("duplex", "1-Sided")
            if "Long Edge" in duplex:
                printer.setDuplex(QPrinter.DuplexMode.DuplexLongSide)
            elif "Short Edge" in duplex:
                printer.setDuplex(QPrinter.DuplexMode.DuplexShortSide)
            else:
                printer.setDuplex(QPrinter.DuplexMode.DuplexNone)

            sizes = {"A4": QPageSize.PageSizeId.A4, "A3": QPageSize.PageSizeId.A3,
                     "Letter": QPageSize.PageSizeId.Letter, "Legal": QPageSize.PageSizeId.Legal,
                     "A5": QPageSize.PageSizeId.A5}
            paper = k.get("paper", "A4")
            if paper in sizes:
                printer.setPageSize(QPageSize(sizes[paper]))
            printer.setPageOrientation(
                QPageLayout.Orientation.Landscape if sheet_landscape else QPageLayout.Orientation.Portrait)

            is_file_printer = bool(output_file) or any(
                w in printer_name.lower() for w in ("pdf", "xps", "document writer", "print to file"))
            if not is_file_printer and printer.supportsMultipleCopies():
                printer.setCopyCount(copies)
                if collate:
                    with contextlib.suppress(Exception):
                        printer.setCollateCopies(True)
                job_copies, driver_copies = 1, True
            else:
                printer.setCopyCount(1)
                job_copies, driver_copies = copies, False

            painter = QPainter()
            if not painter.begin(printer):
                raise RuntimeError(f"Could not open printer '{printer_name}' for writing.")

            try:
                viewport = painter.viewport()
                vp_landscape = viewport.width() > viewport.height()

                res = printer.resolution() or 600
                dpi = GRAY_RENDER_DPI if not is_color else COLOR_RENDER_DPI
                dpi = min(dpi, max(120, res // 2))
                zoom = dpi / 72.0
                mat = fitz.Matrix(zoom, zoom)
                cs = fitz.csRGB if is_color else fitz.csGRAY
                fmt = QImage.Format.Format_RGB888 if is_color else QImage.Format.Format_Grayscale8
                base_rot = {p: doc[p].rotation for p in pages}

                def render(p_idx):
                    """Rasterise one page, already rotated to match the sheet (no resampling)."""
                    page = doc[p_idx]
                    page.set_rotation(base_rot[p_idx])
                    if (page.rect.width > page.rect.height) != vp_landscape:
                        page.set_rotation((base_rot[p_idx] + 90) % 360)  # clockwise, same as before
                    pix = page.get_pixmap(matrix=mat, colorspace=cs, alpha=False)
                    return pix, QImage(pix.samples, pix.width, pix.height, pix.stride, fmt)

                # Cache rasters only when several software copies need them AND they fit in RAM.
                cache: dict[int, QImage] = {}
                cache_bytes = 0
                want_cache = job_copies > 1

                total_steps = len(pages) * job_copies
                step = 0
                first = True

                def print_page(p_idx):
                    nonlocal step, first, cache_bytes
                    if self._is_cancelled:
                        raise PrintCancelled("Cancelled.")
                    step += 1
                    self._emit(int(step / total_steps * 95), f"Printing page {p_idx + 1} ({step}/{total_steps})...")
                    if not first and not printer.newPage():
                        raise RuntimeError("The printer rejected a new page (spooler error).")
                    first = False

                    keep = None
                    img = cache.get(p_idx)
                    if img is None:
                        keep, img = render(p_idx)  # `keep` holds the pixmap memory alive while drawing
                        if want_cache and cache_bytes + img.sizeInBytes() <= RASTER_CACHE_BYTES:
                            img = img.copy()
                            cache[p_idx] = img
                            cache_bytes += img.sizeInBytes()
                            keep = None

                    target = QRectF(painter.viewport())
                    src = QRectF(0, 0, img.width(), img.height())
                    scale = min(target.width() / src.width(), target.height() / src.height())
                    w, h = src.width() * scale, src.height() * scale
                    painter.drawImage(QRectF(target.x() + (target.width() - w) / 2,
                                             target.y() + (target.height() - h) / 2, w, h), img, src)
                    del keep

                try:
                    if collate or driver_copies:
                        for _ in range(job_copies):
                            for p in pages:
                                print_page(p)
                    else:
                        for p in pages:
                            for _ in range(job_copies):
                                print_page(p)
                except BaseException:
                    with contextlib.suppress(Exception):
                        printer.abort()  # discard the half-built job instead of printing a partial one
                    raise
            finally:
                painter.end()
        finally:
            with contextlib.suppress(Exception):
                doc.close()

        return f"Successfully spooled to '{printer_name}'."


__all__ = [
    "PrintCancelled", "PrinterConnectError", "_FastPrintWorker", "build_cups_command",
    "build_pjl_header", "describe_net_error", "is_color_mode", "parse_host_port",
    "pjl_safe", "prepare_print_pdf", "probe_printer", "send_raw_job",
]
