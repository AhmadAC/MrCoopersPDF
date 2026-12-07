# app/tools/printer_acct/worker.py
"""Compatibility shim - this tool used to carry its own copy of the print worker, which
drifted from the viewer's copy.  Both now share app/print_engine.py."""
from app.print_engine import PrintCancelled, _FastPrintWorker  # noqa: F401

__all__ = ["_FastPrintWorker", "PrintCancelled"]
