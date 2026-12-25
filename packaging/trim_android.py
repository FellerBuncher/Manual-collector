"""Makes the Android app smaller: removes parts of Python's standard library it never uses.

Called by android/app/build.gradle with the folder of merged assets.
"""

import hashlib
import io
import json
import re
import sys
import zipfile
from pathlib import Path

# (Chaquopy itself needs pdb, and with it bdb, cmd, code and codeop, at the start of the app.)
# Development tools, servers and clients for other protocols, and support for other systems.
UNUSED = """
    __phello__ _aix_support _bootsubprocess _osx_support _pyio _sqlite3 _testbuffer _testcapi _testclinic
    _testimportmultiple _testinternalcapi _testmultiphase _tkinter _xxsubinterpreters _xxtestfuzz aifc antigravity
    asynchat asyncio _asyncio asyncore audioop cProfile cgi cgitb chunk colorsys crypt curses
    dbm distutils doctest ensurepip filecmp fileinput formatter ftplib idlelib imaplib imghdr lib2to3 mailbox
    mailcap modulefinder msilib nntplib nturl2path optparse ossaudiodev pickletools pipes poplib profile pstats
    pty pyclbr pydoc pydoc_data rlcompleter sched shelve smtpd smtplib sndhdr spwd sqlite3 sunau symtable tabnanny
    telnetlib test this timeit tkinter tomllib trace tracemalloc tty turtle turtledemo unittest uu venv wave
    webbrowser wsgiref xdrlib xmlrpc xxlimited xxlimited_35 xxsubtype zipapp
    _codecs_cn _codecs_hk _codecs_iso2022 _codecs_jp _codecs_kr _codecs_tw _multibytecodec
""".split()


def trim(assets: Path) -> None:
    index = assets / "build.json"
    build = json.loads(index.read_text("utf-8"))
    for path in sorted(assets.glob("stdlib-*.imy")):
        before, out = path.stat().st_size, io.BytesIO()
        with zipfile.ZipFile(path) as old, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as new:
            for info in old.infolist():
                if re.split(r"[/.]", info.filename)[0] not in UNUSED:
                    new.writestr(info, old.read(info), compresslevel=9)
        path.write_bytes(out.getvalue())
        # Chaquopy compares this with what it unpacked earlier, to notice an update.
        assert path.name in build["assets"], path.name
        build["assets"][path.name] = hashlib.sha1(out.getvalue()).hexdigest()
        print(f"{path.name}: {before / 1e6:.2f} -> {path.stat().st_size / 1e6:.2f} MB")
    index.write_text(json.dumps(build, indent=4), "utf-8")


if __name__ == "__main__":
    trim(Path(sys.argv[1]))
