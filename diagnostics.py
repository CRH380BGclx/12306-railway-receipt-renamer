"""Capture native/Python errors in windowed executables without a console."""
import faulthandler
import logging
import os
import sys
import tempfile
from pathlib import Path

_stream = None
LOG_PATH = None


def initialize():
    global _stream, LOG_PATH
    if _stream is not None:
        return LOG_PATH
    base = Path(os.environ.get("RAILWAY_DIAGNOSTICS_DIR") or
                os.path.join(os.environ.get("LOCALAPPDATA", tempfile.gettempdir()), "RailwayReceiptRenamer", "logs"))
    base.mkdir(parents=True, exist_ok=True)
    LOG_PATH = base / f"railway-{os.getpid()}.log"
    _stream = LOG_PATH.open("a", encoding="utf-8", buffering=1)
    # pythonw / PyInstaller --windowed otherwise provides no stderr at all.
    if sys.stderr is None:
        sys.stderr = _stream
    if sys.stdout is None:
        sys.stdout = _stream
    faulthandler.enable(file=_stream, all_threads=True)
    logging.basicConfig(stream=_stream, level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.info("Started pid=%s frozen=%s argv=%r", os.getpid(), getattr(sys, "frozen", False), sys.argv)
    def exception_hook(typ, value, trace):
        logging.critical("Unhandled exception", exc_info=(typ, value, trace))
    sys.excepthook = exception_hook
    return LOG_PATH


initialize()
