# PyInstaller recipe for the single-file Windows program. Run from the repository root:
#   pyinstaller --noconfirm packaging/windows.spec
import lzma
import re
import tarfile
from pathlib import Path

root = Path(SPECPATH).parent
assets = root / "manual_collector" / "assets"

a = Analysis(
    [str(root / "manual_collector" / "__main__.py")],
    pathex=[str(root)],
    datas=[(str(p), "manual_collector/assets") for p in assets.glob("*.png")],
    runtime_hooks=[str(root / "packaging" / "unpack.py")],
    excludes=["setuptools", "pkg_resources", "_distutils_hack", "packaging", "multiprocessing", "asyncio", "tkinter", "unittest", "pydoc", "doctest", "sqlite3", "xmlrpc", "PySide6.QtNetwork",
              "PySide6.QtQml", "PySide6.QtQuick", "PySide6.QtOpenGL", "PySide6.QtSvg"],
    optimize=1,
)

# Parts of Qt that PyInstaller adds but this program never loads: software 3D, QML, the on-screen
# keyboard, translations, the C runtime that every Windows 10 has, Qt's own networking plugins (downloads use Python), extra image formats.
unused = re.compile(
    r"ucrtbase|api-ms-win-|opengl32sw|d3dcompiler|Qt6?(Qml|Quick|VirtualKeyboard|OpenGL|Svg)|PySide6[/\\]translations"
    r"|plugins[/\\](tls|networkinformation|generic|iconengines|imageformats|styles|platforminputcontexts)[/\\]"
    r"|plugins[/\\]platforms[/\\]q(direct2d|minimal|offscreen)", re.I)
a.binaries = [b for b in a.binaries if not unused.search(b[0])]
a.datas = [d for d in a.datas if not unused.search(d[0])]

for size, name in sorted(((Path(b[1]).stat().st_size, b[0]) for b in a.binaries), reverse=True)[:25]:
    print(f"{size / 1e6:6.1f} MB  {name}")

# PyInstaller compresses each file by itself, for speed. One strongly compressed archive with all of Qt
# saves a third of the download; unpack.py opens it before the program starts.
packed = [b for b in a.binaries if re.match(r"PySide6|shiboken6|libcrypto|libssl", b[0])]
archive = Path(workpath) / "libraries.tar.xz"
filters = [{"id": lzma.FILTER_X86}, {"id": lzma.FILTER_LZMA2, "preset": 9 | lzma.PRESET_EXTREME, "dict_size": 1 << 26}]
with lzma.open(archive, "wb", filters=filters) as out, tarfile.open(fileobj=out, mode="w") as tar:
    for dest, source, _kind in packed:
        tar.add(Path(source).resolve(), dest.replace("\\", "/"))
a.binaries = [b for b in a.binaries if b not in packed]
a.datas.append((archive.name, str(archive), "DATA"))

exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, name="DCS-Manual-Collector", console=False,
          upx=False, icon=str(assets / "icon.ico"))
