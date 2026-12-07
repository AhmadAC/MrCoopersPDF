
# app/tools/printer_acct/manager_print.py
import os
import sys
import tempfile
import subprocess
import contextlib
from typing import TYPE_CHECKING
from PySide6.QtWidgets import (
    QMessageBox, QWidget, QLineEdit, QComboBox, QSpinBox, 
    QCheckBox, QRadioButton, QPushButton, QProgressBar, QLabel,
    QFileDialog
)

from app.print_engine import _FastPrintWorker, parse_host_port

try:
    import fitz
    HAS_FITZ = True
except Exception:
    fitz = None
    HAS_FITZ = False

try:
    from pypdf import PdfReader, PdfWriter
    HAS_PYPDF = True
except Exception:
    PdfReader, PdfWriter = None, None
    HAS_PYPDF = False


if TYPE_CHECKING:
    _Base = QWidget
else:
    _Base = object

class ManagerPrintMixin(_Base):
    """Mixin processing page ranges, slicing temporary PDFs and launching worker threads."""

    file_input: QLineEdit
    dest_mode_combo: QComboBox
    dest_ip_input: QLineEdit
    cups_queue_combo: QComboBox
    page_scope_combo: QComboBox
    total_pages: int
    duplex_combo: QComboBox
    paper_combo: QComboBox
    color_combo: QComboBox
    copies_spin: QSpinBox
    chk_collate: QCheckBox
    user_input: QLineEdit
    pass_input: QLineEdit
    account_input: QLineEdit
    doc_path: str
    temp_slice_path: str | None
    password: str
    rad_custom: QRadioButton
    rad_current: QRadioButton
    send_pdf_btn: QPushButton
    print_progress: QProgressBar
    status_badge: QLabel
    print_thread: _FastPrintWorker | None

    def parse_pages(self, scope_idx: int, total_pages: int) -> list[int]: ...
    def save_preferences(self) -> None: ...

    def extract_pdf_pages_fast(self, input_pdf: str, page_list: list[int]) -> str:
        tmp_fd, out_path = tempfile.mkstemp(suffix=".pdf")
        os.close(tmp_fd)

        if HAS_FITZ and fitz is not None:
            doc = fitz.open(input_pdf)
            new_doc = fitz.open()
            for p in page_list:
                if 1 <= p <= doc.page_count:
                    new_doc.insert_pdf(doc, from_page=p-1, to_page=p-1)
            new_doc.save(out_path)
            new_doc.close()
            doc.close()
            return out_path

        if HAS_PYPDF and PdfReader is not None and PdfWriter is not None:
            reader = PdfReader(input_pdf)
            writer = PdfWriter()
            for p in page_list:
                if 1 <= p <= len(reader.pages):
                    writer.add_page(reader.pages[p-1])
            with open(out_path, "wb") as f:
                writer.write(f)
            return out_path

        page_str = ",".join(str(p) for p in page_list)
        try:
            res = subprocess.run(["qpdf", "--empty", "--pages", input_pdf, page_str, "--", out_path], capture_output=True)
            if res.returncode == 0:
                return out_path
        except FileNotFoundError:
            pass

        try:
            temp_dir = tempfile.mkdtemp()
            chunk_files = []
            for p in page_list:
                single_page = os.path.join(temp_dir, f"pg_{p}.pdf")
                subprocess.run(["pdfseparate", "-f", str(p), "-l", str(p), input_pdf, single_page], check=True)
                chunk_files.append(single_page)

            subprocess.run(["pdfunite"] + chunk_files + [out_path], check=True)
            for f in chunk_files:
                os.remove(f)
            os.rmdir(temp_dir)
            return out_path
        except Exception:
            if os.path.exists(out_path):
                os.remove(out_path)
            raise RuntimeError("Could not slice pages. Please install 'pymupdf' or 'qpdf'.")

    def execute_print_job(self):
        pdf_path = self.file_input.text().strip()
        if not pdf_path or not os.path.isfile(pdf_path):
            QMessageBox.warning(self, "Invalid File", "Please select a valid PDF file first.")
            return
        if self.print_thread is not None and self.print_thread.isRunning():
            return  # never queue the same job twice

        is_direct = (self.dest_mode_combo.currentIndex() == 0)
        ip = self.dest_ip_input.text().strip()
        queue = self.cups_queue_combo.currentText().strip()

        if is_direct:
            try:
                parse_host_port(ip)
            except ValueError as e:
                QMessageBox.warning(self, "Printer Address", str(e))
                return
        elif not queue:
            QMessageBox.warning(self, "Missing Queue", "No print queue selected.")
            return

        scope_idx = self.page_scope_combo.currentIndex()
        try:
            pages_to_print = self.parse_pages(scope_idx, self.total_pages or 9999)  # 1-based
        except Exception as e:
            QMessageBox.warning(self, "Page Range Error", str(e))
            return
        if not pages_to_print:
            QMessageBox.warning(self, "Page Range Error", "No pages selected to print.")
            return

        self.save_preferences()

        whole_doc = (scope_idx == 0)
        job = {
            # None = whole document -> engine sends the original file untouched (fastest path)
            "pages": None if whole_doc else [p - 1 for p in pages_to_print],
            "password": getattr(self, "password", "") or "",
            "copies": self.copies_spin.value(),
            "collate": self.chk_collate.isChecked(),
            "duplex": self.duplex_combo.currentText(),
            "paper": self.paper_combo.currentText(),
            "color": self.color_combo.currentText(),
            "orient": "Auto (Match PDF)",
            "user": self.user_input.text().strip() or "none",
            "pin": self.pass_input.text().strip(),
            "acct": self.account_input.text().strip(),
            "jobname": os.path.basename(pdf_path),
        }

        if is_direct:
            self._dispatch_worker("socket", ip, pdf_path, {**job, "port": 9100})
        elif sys.platform.startswith("linux") or sys.platform == "darwin":
            self._dispatch_worker("cups", queue, pdf_path, job)
        else:
            self._dispatch_worker("qprinter", queue, pdf_path, {**job, "output_file": None})

    def _dispatch_worker(self, job_type: str, target: str, payload_or_pdf, kwargs):
        self.send_pdf_btn.setEnabled(False)
        self.print_progress.setValue(0)
        self.print_progress.setVisible(True)

        self.print_thread = _FastPrintWorker(job_type, target, payload_or_pdf, kwargs, parent=self)

        def on_prog(pct, msg):
            self.print_progress.setValue(pct)
            self.status_badge.setText(msg)

        def on_done(success, msg):
            try:
                self.send_pdf_btn.setEnabled(True)
                self.print_progress.setVisible(False)
                self.status_badge.setText("Engine: Ready")
                self.temp_slice_path = None  # the worker deletes its own temp files
                if success:
                    QMessageBox.information(self, "Success", msg)
                elif not msg.startswith("Cancelled"):
                    QMessageBox.critical(self, "Print Error", msg)
            except RuntimeError:
                pass  # window closed while the job was still running

        self.print_thread.progress.connect(on_prog)
        self.print_thread.finished.connect(on_done)
        self.print_thread.start()
