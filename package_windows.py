"""Build the Windows ZIP with the Python and Tcl/Tk runtime from the build machine."""

import os
import shutil
import struct
import sys
import tempfile
from pathlib import Path

import pymupdf

from core import APP_VERSION


def main():
    if sys.platform != "win32" or struct.calcsize("P") != 8 or os.environ.get("PROCESSOR_ARCHITECTURE") != "AMD64":
        raise SystemExit("Build this package with x64 Python for Windows.")

    source = Path(__file__).resolve().parent
    runtime_home = Path(sys.base_prefix)
    pdf_reader = Path(pymupdf.__file__).resolve().parent
    output = source / "dist"
    output.mkdir(exist_ok=True)
    bundle_name = f"12306-railway-receipt-renamer-v{APP_VERSION}-windows-x64"

    with tempfile.TemporaryDirectory(prefix="package-", dir=output) as temp:
        staging = Path(temp)
        bundle = staging / bundle_name
        runtime = bundle / "runtime"
        runtime.mkdir(parents=True)
        app = bundle / "app"
        vendor = app / "vendor" / "pymupdf"
        vendor.mkdir(parents=True)

        for folder in ("DLLs", "Lib", "tcl"):
            shutil.copytree(runtime_home / folder, runtime / folder,
                            ignore=shutil.ignore_patterns("__pycache__", "site-packages"))
        for name in ("python.exe", "pythonw.exe", "LICENSE.txt"):
            shutil.copy2(runtime_home / name, runtime)
        for pattern in ("python*.dll", "vcruntime*.dll"):
            for library in runtime_home.glob(pattern):
                shutil.copy2(library, runtime)

        for name in ("launcher.py", "app.py", "backend.py", "core.py", "diagnostics.py", "app.ico"):
            shutil.copy2(source / name, app)
        for file in pdf_reader.iterdir():
            if file.is_file() and file.suffix in {".py", ".pyd", ".dll"}:
                shutil.copy2(file, vendor)
        pdf_notice = next(pdf_reader.parent.glob("pymupdf-*.dist-info/COPYING"))
        shutil.copy2(pdf_notice, bundle / "PyMuPDF-COPYING.txt")
        shutil.copy2(source / "README.md", bundle)

        (bundle / "启动.cmd").write_text(
            '@echo off\nstart "" /D "%~dp0" "%~dp0runtime\\pythonw.exe" -E -s "%~dp0app\\launcher.py"\n',
            encoding="ascii", newline="\r\n")

        archive = Path(shutil.make_archive(str(staging / bundle_name), "zip", staging, bundle_name))
        destination = output / archive.name
        os.replace(archive, destination)
        print(destination)


if __name__ == "__main__":
    main()
