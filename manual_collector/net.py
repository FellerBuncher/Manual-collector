"""HTTP access: polite, cancellable, with retries."""

from __future__ import annotations

import re
import threading
import time
from pathlib import Path
from urllib.parse import unquote, urlsplit

import requests

from . import __version__
from .models import Cancelled

PAGE_INTERVAL = 1.0  # seconds between requests for web pages on one host
RETRY_STATUS = {429, 500, 502, 503, 504}


class DownloadError(Exception):
    pass


class Http:
    def __init__(self, cancel: threading.Event | None = None):
        self.cancel = cancel or threading.Event()
        self._local = threading.local()
        self._lock = threading.Lock()
        self._next: dict[str, float] = {}

    def check(self) -> None:
        if self.cancel.is_set():
            raise Cancelled

    def _wait(self, seconds: float) -> None:
        if self.cancel.wait(max(0.0, seconds)):
            raise Cancelled

    @property
    def _session(self) -> requests.Session:
        # requests sessions are not guaranteed to be thread-safe: one per thread.
        if not hasattr(self._local, "session"):
            session = requests.Session()
            session.headers["User-Agent"] = f"Mozilla/5.0 (compatible; DCS-Manual-Collector/{__version__})"
            self._local.session = session
        return self._local.session

    def _throttle(self, host: str) -> None:
        with self._lock:
            now = time.monotonic()
            slot = max(now, self._next.get(host, 0.0))
            self._next[host] = slot + PAGE_INTERVAL
        self._wait(slot - now)

    def open(self, url: str, headers: dict | None = None, throttle: bool = True) -> requests.Response:
        """Streamed GET. Raises DownloadError for anything but success or 304."""
        error = ""
        for attempt in range(3):
            self.check()
            if throttle:
                self._throttle(urlsplit(url).netloc)
            try:
                reply = self._session.get(url, headers=headers, timeout=(15, 60), stream=True)
            except requests.RequestException as exc:
                error = f"{type(exc).__name__} for {url}"
                self._wait(2 ** attempt)
                continue
            if reply.status_code < 400:
                return reply
            reply.close()
            error = f"HTTP {reply.status_code} for {url}"
            if reply.status_code not in RETRY_STATUS:
                break
            after = reply.headers.get("Retry-After", "")
            self._wait(min(int(after), 30) if after.isdigit() else 2 ** attempt)
        raise DownloadError(error)

    def text(self, url: str) -> str:
        with self.open(url) as reply:
            try:
                if "charset" not in reply.headers.get("Content-Type", ""):
                    reply.encoding = "utf-8"
                return reply.text
            except requests.RequestException as exc:
                raise DownloadError(f"{type(exc).__name__} for {url}") from exc

    def json(self, url: str):
        with self.open(url) as reply:
            try:
                return reply.json()
            except (ValueError, requests.RequestException) as exc:
                raise DownloadError(f"Unexpected answer from {url}") from exc

    def save(self, reply: requests.Response, target: Path, max_bytes: int, progress=None) -> int:
        """Stream a reply to `target`; removes the partial file on any failure."""
        total = int(reply.headers.get("Content-Length") or 0)
        if total > max_bytes:
            raise DownloadError(f"larger than the size limit ({total / 1e6:.0f} MB)")
        done = 0
        try:
            with open(target, "wb") as out:
                for chunk in reply.iter_content(1 << 16):
                    self.check()
                    done += len(chunk)
                    if done > max_bytes:
                        raise DownloadError("larger than the size limit")
                    out.write(chunk)
                    if progress:
                        progress(len(chunk))
            return done
        except requests.RequestException as exc:
            target.unlink(missing_ok=True)
            raise DownloadError(f"connection lost ({type(exc).__name__})") from exc
        except BaseException:
            target.unlink(missing_ok=True)
            raise


def filename_from(reply: requests.Response) -> str:
    """File name from Content-Disposition, else from the final URL."""
    header = reply.headers.get("Content-Disposition", "")
    match = re.search(r"filename\*=(?:UTF-8'')([^;]+)", header, re.I)
    if match:
        return unquote(match.group(1).strip('" '))
    match = re.search(r'filename="?([^";]+)', header, re.I)
    if match:
        name = match.group(1)
        try:  # servers send raw UTF-8, which arrives decoded as latin-1
            return unquote(name.encode("latin-1").decode("utf-8"))
        except UnicodeError:
            return unquote(name)
    return unquote(urlsplit(reply.url).path.rsplit("/", 1)[-1])
