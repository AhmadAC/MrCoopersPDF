# app/tools/printer_acct/worker.py
import contextlib
import os
import socket
import subprocess
from PySide6.QtCore import Qt, QThread, Signal, QRectF
from PySide6.QtGui import QImage, QPainter, QPageLayout, QPageSize, QTransform
from PySide6.QtPrintSupport import QPrinter


class _FastPrintWorker(QThread):
    """Background worker thread for asynchronous high-speed printing."""
    progress = Signal(int, str)
    finished = Signal(bool, str)

    def __init__(self, job_type: str, target: str, payload_or_pdf, job_kwargs: dict, parent=None):
        super().__init__(parent)
        self.job_type = job_type  # "socket", "cups", "qprinter"
        self.target = target
        self.payload_or_pdf = payload_or_pdf
        self.kwargs = job_kwargs
        self._is_cancelled = False

    def cancel(self):
        self._is_cancelled = True

    def run(self):
        try:
            if self.job_type == "socket":
                self._run_socket()
            elif self.job_type == "cups":
                self._run_cups()
            elif self.job_type == "qprinter":
                self._run_qprinter()
        except Exception as exc:
            self.finished.emit(False, str(exc))

    def _run_socket(self):
        ip = self.target
        port = int(self.kwargs.get("port", 9100))
        if isinstance(self.payload_or_pdf, str):
            if os.path.isfile(self.payload_or_pdf):
                with open(self.payload_or_pdf, "rb") as f:
                    data = f.read()
            else:
                data = self.payload_or_pdf.encode("latin-1")
        else:
            data = self.payload_or_pdf

        total = len(data)
        self.progress.emit(10, f"Connecting to {ip}:{port}...")

        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 262144)
            s.settimeout(15)
            s.connect((ip, port))

            chunk_size = 65536
            sent = 0
            self.progress.emit(25, f"Streaming {total / 1024:.1f} KB to printer...")

            while sent < total:
                if self._is_cancelled:
                    raise RuntimeError("Print job cancelled by user.")
                chunk = data[sent:sent + chunk_size]
                s.sendall(chunk)
                sent += len(chunk)
                pct = 25 + int((sent / total) * 70)
                self.progress.emit(pct, f"Sending data: {sent // 1024} / {total // 1024} KB...")

            self.progress.emit(100, "Print job accepted by printer.")
        self.finished.emit(True, f"Successfully sent to {ip}:{port}!")

    def _run_cups(self):
        queue = self.target
        pdf_path = self.payload_or_pdf
        copies = self.kwargs.get("copies", 1)
        collate = self.kwargs.get("collate", True)
        duplex = self.kwargs.get("duplex", "1-Sided")
        paper = self.kwargs.get("paper", "A4")
        color = self.kwargs.get("color", "Color")
        user = self.kwargs.get("user", "")
        orient = self.kwargs.get("orient", "Auto (Match PDF)")
        is_color = (color == "Color")

        self.progress.emit(30, f"Spooling to CUPS queue '{queue}'...")
        cmd = ["lp", "-d", queue, "-n", str(copies)]

        if collate:
            cmd.extend(["-o", "Collate=True"])
        else:
            cmd.extend(["-o", "Collate=False"])

        if "Long Edge" in duplex:
            cmd.extend(["-o", "sides=two-sided-long-edge"])
        elif "Short Edge" in duplex:
            cmd.extend(["-o", "sides=two-sided-short-edge"])
        else:
            cmd.extend(["-o", "sides=one-sided"])

        if paper:
            cmd.extend(["-o", f"media={paper}"])

        if "Landscape" in orient:
            cmd.extend(["-o", "orientation-requested=4", "-o", "landscape"])
        elif "Portrait" in orient:
            cmd.extend(["-o", "orientation-requested=3", "-o", "portrait"])

        if is_color:
            cmd.extend(["-o", "ColorModel=Color", "-o", "print-color-mode=color"])
        else:
            cmd.extend([
                "-o", "ColorModel=Gray", "-o", "ColorModel=Grayscale",
                "-o", "CNColorMode=mono", "-o", "print-color-mode=monochrome",
            ])

        if user:
            cmd.extend(["-o", f"job-originating-user-name={user}"])

        cmd.append(str(pdf_path))
        res = subprocess.run(cmd, capture_output=True, text=True)
        if res.returncode != 0:
            raise RuntimeError(res.stderr.strip() or f"CUPS returned code {res.returncode}")

        self.progress.emit(100, "Dispatched to CUPS spooler.")
        self.finished.emit(True, f"Sent to CUPS printer '{queue}'!\n{res.stdout.strip()}")

    @staticmethod
    def _page_is_landscape(page) -> bool:
        # page.rect already accounts for the page's /Rotate entry
        rect = page.rect
        return rect.width > rect.height

    def _choose_sheet_landscape(self, doc, pages_to_render, orient: str) -> bool:
        """Decide the physical sheet orientation for the whole job.

        An explicit Portrait/Landscape choice wins. In "Auto (Match PDF)" mode the
        majority orientation of the pages being printed wins (ties -> first page).
        """
        if "Landscape" in orient:
            return True
        if "Portrait" in orient:
            return False
        landscape_count = sum(1 for p in pages_to_render if self._page_is_landscape(doc[p]))
        if landscape_count * 2 == len(pages_to_render):
            return self._page_is_landscape(doc[pages_to_render[0]])
        return landscape_count * 2 > len(pages_to_render)

    def _run_qprinter(self):
        import fitz

        printer_name = self.target
        pdf_path = self.payload_or_pdf
        page_indices = self.kwargs.get("page_indices", [])
        copies = self.kwargs.get("copies", 1)
        collate = self.kwargs.get("collate", True)
        color = self.kwargs.get("color", "Color")
        orient = self.kwargs.get("orient", "Auto (Match PDF)")
        output_file = self.kwargs.get("output_file")
        is_color = (color == "Color")

        doc = fitz.open(str(pdf_path))
        try:
            total_pages = doc.page_count
            pages_to_render = [p for p in page_indices if 0 <= p < total_pages] if page_indices else list(range(total_pages))
            if not pages_to_render:
                raise RuntimeError("No pages to print.")

            # The sheet orientation MUST be set explicitly on the QPrinter before painting.
            # Previously "Auto (Match PDF)" left it untouched, so the printer's own default
            # orientation was used: a landscape PDF page was then drawn into a viewport whose
            # orientation did not match the physical sheet and came out scaled up and cropped.
            sheet_landscape = self._choose_sheet_landscape(doc, pages_to_render, orient)

            self.progress.emit(15, f"Initializing {printer_name}...")
            printer = QPrinter(QPrinter.PrinterMode.HighResolution)
            printer.setPrinterName(printer_name)
            printer.setDocName(os.path.basename(str(pdf_path)))
            if output_file:
                printer.setOutputFileName(str(output_file))

            if is_color:
                printer.setColorMode(QPrinter.ColorMode.Color)
            else:
                printer.setColorMode(QPrinter.ColorMode.GrayScale)

            # Set Duplex
            duplex = self.kwargs.get("duplex", "1-Sided")
            if "Long Edge" in duplex:
                printer.setDuplex(QPrinter.DuplexMode.DuplexLongSide)
            elif "Short Edge" in duplex:
                printer.setDuplex(QPrinter.DuplexMode.DuplexShortSide)
            else:
                printer.setDuplex(QPrinter.DuplexMode.DuplexNone)

            # Set Paper Size (before orientation so the orientation is applied to this size)
            paper = self.kwargs.get("paper", "A4")
            _PAGE_SIZES = {
                "A4": QPageSize.PageSizeId.A4,
                "A3": QPageSize.PageSizeId.A3,
                "Letter": QPageSize.PageSizeId.Letter,
                "Legal": QPageSize.PageSizeId.Legal,
                "A5": QPageSize.PageSizeId.A5,
            }
            if paper in _PAGE_SIZES:
                printer.setPageSize(QPageSize(_PAGE_SIZES[paper]))

            printer.setPageOrientation(
                QPageLayout.Orientation.Landscape if sheet_landscape else QPageLayout.Orientation.Portrait
            )

            # Check if the printer supports driver/hardware-level multiple copies and collation
            is_file_printer = bool(output_file) or any(
                k in printer_name.lower() for k in ("pdf", "xps", "document writer", "print to file")
            )

            use_driver_copies = False
            if not is_file_printer and printer.supportsMultipleCopies():
                printer.setCopyCount(copies)
                if collate:
                    with contextlib.suppress(Exception):
                        printer.setCollateCopies(True)
                use_driver_copies = True
                job_copies = 1
            else:
                printer.setCopyCount(1)
                job_copies = copies

            painter = QPainter()
            if not painter.begin(printer):
                raise RuntimeError(f"Could not open printer '{printer_name}' for writing.")

            try:
                total_steps = len(pages_to_render) * job_copies
                step_count = 0

                # Trust what the device actually reports, not what we asked for: if the driver
                # ignored the orientation request, rotate the page content to fit instead.
                viewport = painter.viewport()
                viewport_landscape = viewport.width() > viewport.height()

                target_dpi = min(200, max(120, printer.resolution() // 2))
                zoom = target_dpi / 72.0

                Matrix = getattr(fitz, "Matrix")
                mat = Matrix(zoom, zoom)
                cs = getattr(fitz, "csRGB") if is_color else getattr(fitz, "csGRAY")
                fmt = QImage.Format.Format_RGB888 if is_color else QImage.Format.Format_Grayscale8

                # In-memory page raster cache: rasterize each page ONCE and reuse for all copies
                rendered_cache: dict[int, QImage] = {}

                def get_rendered_page(p_idx: int) -> QImage:
                    if p_idx in rendered_cache:
                        return rendered_cache[p_idx]
                    page = doc[p_idx]
                    pix = page.get_pixmap(matrix=mat, colorspace=cs, alpha=False)
                    img = QImage(pix.samples, pix.width, pix.height, pix.stride, fmt).copy()
                    if (img.width() > img.height()) != viewport_landscape:
                        img = img.transformed(
                            QTransform().rotate(90), Qt.TransformationMode.SmoothTransformation
                        )
                    rendered_cache[p_idx] = img
                    return img

                first_page = True

                def print_page(p_idx):
                    nonlocal step_count, first_page
                    if self._is_cancelled:
                        raise RuntimeError("Print job cancelled.")

                    step_count += 1
                    pct = int((step_count / max(1, total_steps)) * 95)
                    self.progress.emit(pct, f"Printing page {p_idx + 1} ({step_count}/{total_steps})...")

                    if not first_page:
                        printer.newPage()
                    first_page = False

                    img = get_rendered_page(p_idx)

                    target_rect = QRectF(painter.viewport())
                    source_rect = QRectF(0, 0, img.width(), img.height())
                    scale = min(target_rect.width() / source_rect.width(), target_rect.height() / source_rect.height())
                    w = source_rect.width() * scale
                    h = source_rect.height() * scale
                    x = target_rect.x() + (target_rect.width() - w) / 2
                    y = target_rect.y() + (target_rect.height() - h) / 2
                    painter.drawImage(QRectF(x, y, w, h), img, source_rect)

                if collate or use_driver_copies:
                    for _ in range(job_copies):
                        for p_idx in pages_to_render:
                            print_page(p_idx)
                else:
                    for p_idx in pages_to_render:
                        for _ in range(job_copies):
                            print_page(p_idx)

                rendered_cache.clear()
            finally:
                painter.end()
        finally:
            with contextlib.suppress(Exception):
                doc.close()

        self.progress.emit(100, "Sent to Windows Print Spooler.")
        self.finished.emit(True, f"Successfully spooled to '{printer_name}'.")
