"""Self-update from the releases on GitHub.

A download is used only when it matches the SHA-256 that GitHub publishes for it. Android
also refuses an APK that was signed with a different key than the installed app.
"""

from __future__ import annotations

import hashlib
import os
import re
import subprocess
import sys
import threading
import time
from dataclasses import dataclass
from pathlib import Path

from . import __version__
from .net import DownloadError, Http

LATEST = "https://api.github.com/repos/FellerBuncher/Manual-collector/releases/latest"
WINDOWS_FILE = "DCS-Manual-Collector.exe"
ANDROID_FILE = "DCS-Manuals.apk" if sys.maxsize > 2**32 else "DCS-Manuals-32bit.apk"
MAX_BYTES = 500_000_000


@dataclass(frozen=True)
class Update:
    version: str
    url: str
    sha256: str
    size: int
    page: str


def _version(text: str) -> tuple[int, ...]:
    match = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", text.strip())
    return tuple(map(int, match.groups())) if match else ()


def check(http: Http, filename: str) -> Update | None:
    """The newest release when it is newer than this program and holds a file for it."""
    release = http.json(LATEST)
    if _version(str(release.get("tag_name", ""))) <= _version(__version__):
        return None
    for asset in release.get("assets", []):
        digest = str(asset.get("digest") or "")
        if asset["name"] == filename and digest.startswith("sha256:"):
            return Update(release["tag_name"].lstrip("v"), asset["browser_download_url"],
                          digest[7:].lower(), asset.get("size", 0), release.get("html_url", ""))
    return None


def _sha256(file) -> str:
    digest = hashlib.sha256()
    while chunk := file.read(1 << 20):
        digest.update(chunk)
    return digest.hexdigest()


def download(http: Http, update: Update, target: Path, progress=None) -> Path:
    """Fetch the update to `target`; nothing is left there unless it is exactly the released file."""
    done = 0

    def count(n: int) -> None:
        nonlocal done
        done += n
        if progress:
            progress(done, update.size)

    with http.open(update.url, throttle=False) as reply:
        http.save(reply, target, MAX_BYTES, count)
    with open(target, "rb") as f:
        actual = _sha256(f)
    if actual != update.sha256:
        target.unlink()
        raise DownloadError("the update did not arrive intact; try again later")
    return target


# --------------------------------------------------------------------- Windows


def exe_path() -> Path | None:
    """The running .exe, or None when started from source."""
    frozen = getattr(sys, "frozen", False) and sys.platform == "win32"
    return Path(sys.executable) if frozen else None


def swap(exe: Path, new: Path) -> None:
    """Put `new` in place of `exe`. Windows lets a running program be renamed, not overwritten."""
    old = exe.with_name(exe.name + ".old")
    old.unlink(missing_ok=True)
    exe.replace(old)
    try:
        new.replace(exe)
    except OSError:
        old.replace(exe)
        raise


def install(new: Path, *arguments: str) -> None:
    """Replace the running .exe and start the new one; the caller then quits."""
    exe = exe_path()
    swap(exe, new)
    # Tells the packaged program to unpack itself afresh instead of sharing our files.
    subprocess.Popen([str(exe), *arguments], cwd=exe.parent, close_fds=True,
                     env={**os.environ, "PYINSTALLER_RESET_ENVIRONMENT": "1"})


def clean_up() -> None:
    """Delete the previous version, once it has finished closing."""
    exe = exe_path()
    old = exe and exe.with_name(exe.name + ".old")
    if not old or not old.exists():
        return

    def work() -> None:
        for _ in range(30):
            try:
                old.unlink(missing_ok=True)
                return
            except OSError:
                time.sleep(1)

    threading.Thread(target=work, daemon=True).start()
