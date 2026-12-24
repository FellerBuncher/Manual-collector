# PyInstaller recipe for the single-file Windows program. Run from the repository root:
#   pyinstaller --noconfirm packaging/windows.spec
import re
from pathlib import Path

root = Path(SPECPATH).parent
assets = root / "manual_collector" / "assets"

a = Analysis(
    [str(root / "manual_collector" / "__main__.py")],
    pathex=[str(root)],
    datas=[(str(p), "manual_collector/assets") for p in assets.glob("*.png")],
    excludes=["tkinter", "unittest", "pydoc", "doctest", "sqlite3", "xmlrpc", "PySide6.QtNetwork",
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtSvg"],
    optimize=1,
)

# Parts of Qt that PyInstaller adds but this program never loads: software 3D, QML, the on-screen
# keyboard, translations, Qt's own networking plugins (downloads use Python), extra image formats.
unused = re.compile(
    r"opengl32sw|d3dcompiler|Qt6?(Qml|Quick|VirtualKeyboard|OpenGL|Svg)|PySide6[/\\]translations"
    r"|plugins[/\\](tls|networkinformation|generic|iconengines|imageformats|styles|platforminputcontexts)[/\\]"
    r"|plugins[/\\]platforms[/\\]q(direct2d|minimal|offscreen)", re.I)
a.binaries = [b for b in a.binaries if not unused.search(b[0])]
a.datas = [d for d in a.datas if not unused.search(d[0])]

for size, name in sorted(((Path(b[1]).stat().st_size, b[0]) for b in a.binaries), reverse=True)[:25]:
    print(f"{size / 1e6:6.1f} MB  {name}")

exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="DCS-Manual-Collector", console=False,
          upx=False, icon=str(assets / "icon.ico"))
