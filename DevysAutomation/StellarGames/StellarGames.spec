# Build with: pyinstaller StellarGames.spec
import os

skip = ("qt6quick", "qt6qml", "qt6pdf", "qt6network", "qt6virtualkeyboard", "qt6opengl", "opengl32sw",
        "opencv_videoio", "qpdf", "qtvirtualkeyboard", "translations", "networkinformation", "tls\\", "d3dcompiler")

a = Analysis(
    ["StellarGames.py"],
    binaries=[("stellar/bin/blur_engine.dll", "stellar/bin")],
    datas=[("stellar/fonts", "stellar/fonts"), ("LICENSE", "."), ("blur_engine/README.md", "blur_engine")],
    hiddenimports=["secrets"],  # numpy needs it, and PyInstaller misses it
    excludes=["tkinter", "PySide6.QtNetwork", "PySide6.QtQml", "PySide6.QtQuick", "PIL", "matplotlib", "unittest", "pytest"],
)
keep = lambda item: not any(s in item[0].lower() for s in skip)
a.binaries = [b for b in a.binaries if keep(b)]
a.datas = [d for d in a.datas if keep(d)]
exe = EXE(
    PYZ(a.pure), a.scripts, a.binaries, a.datas,
    name="StellarGames",
    console=False,
    upx=False,
    icon="stellar.ico",
    version="version_info.txt",
)
