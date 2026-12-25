# PyInstaller spec: one-file Linux executable.
# Build:  pyinstaller packaging/hyprutility.spec   (or ./build.sh)
import os

ROOT = os.path.abspath(os.path.join(SPECPATH, ".."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "entry.py")],
    pathex=[ROOT],
    binaries=[],
    datas=[],
    hiddenimports=["hyprutility.gui"],
    hookspath=[],
    runtime_hooks=[],
    excludes=[],
    noarchive=False,
)
pyz = PYZ(a.pure)
exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="hyprutility",
    debug=False,
    strip=False,
    upx=False,
    console=True,  # CLI subcommands need stdout; GUI still opens fine
)
