#!/usr/bin/env bash
# Build a single-file Linux executable at dist/hyprutility (PyInstaller).
set -euo pipefail
cd "$(dirname "$0")"
python3 -m unittest discover -s tests
if ! python3 -c "import PyInstaller" 2>/dev/null; then
    echo "Installing PyInstaller into a local venv (.venv-build)..."
    python3 -m venv .venv-build
    .venv-build/bin/pip install --quiet pyinstaller
    PY=.venv-build/bin/python
else
    PY=python3
fi
"$PY" -m PyInstaller --noconfirm packaging/hyprutility.spec
echo "Built: dist/hyprutility"
./dist/hyprutility --help >/dev/null && echo "Smoke test (--help) OK"
