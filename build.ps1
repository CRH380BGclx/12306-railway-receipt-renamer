$ErrorActionPreference = 'Stop'
Set-Location -LiteralPath $PSScriptRoot
py -3 -m venv .venv
if ($LASTEXITCODE -ne 0) { throw 'Install Python 3.12 or 3.13 before building.' }
& '.\.venv\Scripts\python.exe' -m pip install -r requirements.txt
if ($LASTEXITCODE -ne 0) { throw 'Dependency installation failed.' }
& '.\.venv\Scripts\python.exe' -m unittest -v test_core test_app
if ($LASTEXITCODE -ne 0) { throw 'Tests failed.' }
& '.\.venv\Scripts\python.exe' package_windows.py
if ($LASTEXITCODE -ne 0) { throw 'Build failed.' }
