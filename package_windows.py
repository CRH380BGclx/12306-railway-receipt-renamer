"""Build a Windows executable with an embedded Python and Tcl/Tk runtime."""

import hashlib
import os
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path
from uuid import uuid4

import pypdfium2

from core import APP_VERSION


def main():
    if sys.platform != "win32" or struct.calcsize("P") != 8 or os.environ.get("PROCESSOR_ARCHITECTURE") != "AMD64":
        raise SystemExit("Build this package with x64 Python for Windows.")

    source = Path(__file__).resolve().parent
    runtime_home = Path(sys.base_prefix)
    packages = Path(pypdfium2.__file__).resolve().parent.parent
    output = source / "dist"
    output.mkdir(exist_ok=True)
    bundle_name = f"12306-railway-receipt-renamer-v{APP_VERSION}-windows-x64"
    framework = Path(os.environ["WINDIR"]) / "Microsoft.NET" / "Framework64" / "v4.0.30319"

    with tempfile.TemporaryDirectory(prefix="package-", dir=output) as temp:
        staging = Path(temp)
        bundle = staging / "bundle"
        runtime = bundle / "runtime"
        runtime.mkdir(parents=True)
        app = bundle / "app"
        vendor = app / "vendor"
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
        for name in ("pypdfium2", "pypdfium2_cfg", "pypdfium2_raw"):
            shutil.copytree(packages / name, vendor / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        pdf_licenses = next(packages.glob("pypdfium2-*.dist-info/licenses"))
        shutil.copytree(pdf_licenses, bundle / "licenses" / "pypdfium2")

        archive = Path(shutil.make_archive(str(staging / "payload"), "zip", bundle))
        with archive.open("rb") as payload:
            checksum = hashlib.file_digest(payload, "sha256").hexdigest()
        metadata = staging / "BuildInfo.cs"
        metadata.write_text(
            f'[assembly: System.Reflection.AssemblyVersion("{APP_VERSION}.0")]\n'
            f'internal static class BuildInfo {{ internal const string BundleId = "{APP_VERSION}-{checksum[:16]}"; }}\n',
            encoding="ascii",
        )
        executable = staging / (bundle_name + ".exe")
        subprocess.run([
            str(framework / "csc.exe"), "/nologo", "/target:winexe", "/platform:x64", "/optimize+",
            "/reference:System.Windows.Forms.dll", "/reference:System.IO.Compression.dll",
            f"/win32icon:{source / 'app.ico'}", f"/resource:{archive},runtime.zip",
            f"/out:{executable}", str(source / "WindowsLauncher.cs"), str(metadata),
        ], check=True)
        destination = output / executable.name
        # A Windows TemporaryDirectory has private ACLs. Create a new file
        # alongside the destination so the release inherits the output ACL.
        pending = output / f".{uuid4().hex}.pending"
        try:
            shutil.copyfile(executable, pending)
            os.replace(pending, destination)
        finally:
            pending.unlink(missing_ok=True)
        print(destination)


if __name__ == "__main__":
    main()
