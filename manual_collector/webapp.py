"""Touch interface for the Android app: a local web page on top of the same engine.

It collects and reads manuals and guides. Kneeboards are left to the desktop tool.

The server listens on this device only, and every request needs a random token,
so neither other apps nor websites can use it.
"""

from __future__ import annotations

import json
import os
import pkgutil
import re
import secrets
import tempfile
import threading
from dataclasses import asdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import parse_qs, urlsplit

from . import __version__, updater
from .catalog import BY_NAME, LANGUAGES
from .collector import Collector, check_destination, find, refresh_index
from .library import ReadingState, delete_documents, list_documents, progress_text, resolve
from .models import KIND_LABEL, Cancelled, Item, Module, Options
from .net import DownloadError, Http
from .news import News, library_aircraft

LIBRARY = "Documents/DCS Library"


class App:
    def __init__(self, default_destination: str = "", storage_root: str = "", cards: list[str] | None = None,
                 access: bool = True):
        """`cards` are the roots of SD cards; `access` tells whether files can be read already."""
        self.token = secrets.token_urlsafe(24)
        self.storage_root = storage_root or str(Path.home())
        self.opts = Options.load()
        if default_destination and not Options.path().exists():
            self.opts.destination = default_destination
        self.cards = cards or []
        self._prefer_card(default_destination, access)
        self._load_reading()
        self.lock = threading.Lock()
        self.cancel = threading.Event()
        self.busy = ""
        self.progress = [0, 0]
        self.log: list[str] = []
        self.items: list[Item] = []
        self.unticked: set[int] = set()  # in `items`, at first
        self.version = 0  # grows when `items` is replaced
        self.status: dict[int, str] = {}
        self.summary = ""
        self.news = News(self.opts.destination)
        self.auto_check = True  # until the user cancels one
        self.newer: updater.Update | None = None
        self.apk = ""  # downloaded update, ready to install

    def _prefer_card(self, internal: str, access: bool) -> None:
        """Make the SD card the library's place, once, unless there is a library elsewhere already."""
        if not self.cards or self.opts.sd_card_seen or self.opts.destination != internal:
            return
        if Options.path().exists() and (not access or list_documents(internal)):
            return
        self.opts.destination = str(Path(self.cards[0]) / LIBRARY)
        self.opts.sd_card_seen = True
        self.opts.save()

    def card_missing(self) -> bool:
        """The library is on an SD card that is not in the tablet."""
        parts = PurePosixPath(self.opts.destination).parts
        return (parts[:2] == ("/", "storage") and len(parts) > 2 and parts[2] not in ("emulated", "self")
                and not Path(*parts[:3]).is_dir())

    def _load_reading(self) -> None:
        self.reading = ReadingState(self.opts.destination)
        self.reread = self.card_missing() or self.reading.unreadable

    # -- what the page asks for

    def init(self, _query) -> dict:
        return {"modules": list(BY_NAME), "tech": [a.name for a in BY_NAME.values() if a.tech],
                "unreleased": [a.name for a in BY_NAME.values() if not a.released], "options": asdict(self.opts), "languages": LANGUAGES,
                "kinds": KIND_LABEL, "version": __version__}

    def _reading(self) -> ReadingState:
        """Reading state of the current library; reread when the folder has changed or was out of reach."""
        if self.reread or self.reading.root != Path(self.opts.destination):
            self._load_reading()
        return self.reading

    def reload(self, _body) -> dict:
        """Read positions again, after file access was granted or a sync tool changed them."""
        self._load_reading()
        return {}

    def state(self, query) -> dict:
        since, version = int(query.get("since", 0)), int(query.get("version", -1))
        reply = {"busy": self.busy, "progress": self.progress, "log": self.log[since:],
                 "logSize": len(self.log), "status": dict(self.status), "version": self.version,
                 "summary": self.summary, "apk": self.apk}
        news = self._news()
        reply["news"] = {"text": news.text(), "lines": news.lines(), "ready": sum(not e.other for e in news.entries),
                         "size": sum(e.item.size for e in news.entries if not e.other)}
        if version != self.version:
            reply["items"] = [{"id": n, "module": i.module, "kind": i.kind, "title": i.title,
                               "source": i.source, "size": i.size, "off": n in self.unticked} for n, i in enumerate(self.items)]
        return reply

    def library(self, _query) -> dict:
        reading = self._reading()
        docs = list_documents(self.opts.destination, kneeboards=False)

        def size(rel: str) -> int:
            try:
                return (reading.root / rel).stat().st_size
            except OSError:
                return 0

        return {"root": self.opts.destination, "cardMissing": self.card_missing(), "recent": reading.recent(),
                "files": [{"rel": d.rel, "group": d.group, "kind": d.kind, "title": d.title, "size": size(d.rel),
                           "place": reading.positions.get(d.rel),
                           "progress": progress_text(reading.positions.get(d.rel))} for d in docs],
                "bookmarks": reading.visible_bookmarks()}

    def position(self, body) -> dict:
        self._reading().set_position(str(body["file"]), body["page"], body["offset"], body["pages"])
        return {}

    def bookmark(self, body) -> dict:
        return self._reading().add_bookmark(str(body["file"]), body["page"], body["offset"], body["name"])

    def rename(self, body) -> dict:
        self._reading().rename_bookmark(body["id"], body["name"])
        return {}

    def unmark(self, body) -> dict:
        self._reading().remove_bookmark(body["id"])
        return {}

    def delete(self, body) -> dict:
        """Delete manuals from the library for good."""
        files = body.get("files")
        if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
            raise ValueError("Choose at least one manual to delete.")
        with self.lock:  # also keeps a new task from starting meanwhile
            if self.busy not in ("", "check"):  # a check only reads
                raise ValueError("Wait until the current task is finished, then delete.")
            root = Path(self.opts.destination)
            failed = delete_documents(root, files)
            try:
                refresh_index(root)
            except OSError as exc:
                self.add_log(f"index.html was not updated: {exc}")
        for rel, reason in failed.items():
            self.add_log(f"Not deleted: {rel}: {reason}")
        return {"deleted": len(set(files)) - len(failed), "failed": failed}

    def dirs(self, query) -> dict:
        path = Path(query.get("path") or self.storage_root)
        while not path.is_dir() and path != path.parent:
            path = path.parent
        try:
            names = sorted((p.name for p in path.iterdir() if p.is_dir() and not p.name.startswith(".")),
                           key=str.lower)
        except OSError:
            names = []
        places = [["Tablet", self.storage_root]] + [
            [f"SD card {n}" if len(self.cards) > 1 else "SD card", card] for n, card in enumerate(self.cards, 1)]
        return {"path": str(path), "parent": str(path.parent), "dirs": names, "places": places}

    def update(self, _body) -> dict:
        """Is there a newer release? Remembers it for `get_update`."""
        try:
            self.newer = updater.check(Http(), updater.ANDROID_FILE)
        except DownloadError as exc:
            raise ValueError(f"Could not look for updates: {exc}") from exc
        return {"version": self.newer.version if self.newer else ""}

    def get_update(self, _body) -> dict:
        """Download the release found by `update`; `state` then reports the APK to install."""
        update = self.newer
        if not update:
            raise ValueError("There is no update to install.")
        self.apk = ""

        def job() -> None:
            self.add_log(f"Downloading version {update.version}...")
            target = Path(tempfile.gettempdir()) / "update.apk"
            self.apk = str(updater.download(Http(self.cancel), update, target, self.set_progress))
            self.summary = "Update downloaded"

        return self._start("update", job)

    def options(self, body) -> dict:
        self.opts.apply(body.get("options"))
        # No DCS installation and no kneeboards on a tablet.
        self.opts.manuals = False
        self.opts.kb_userfiles = self.opts.kb_github = self.opts.kb_local = False
        self.opts.save()
        return {}

    def find(self, body) -> dict:
        self.options(body)
        modules = [Module(n) for n in self.opts.selected if n in BY_NAME]
        if not modules:
            raise ValueError("Tick at least one module first.")

        def job() -> None:
            items = find(modules, self.opts, self.cancel, self.add_log, self.set_progress)
            with self.lock:
                self._set_items(items)
            self.summary = f"{len(items)} documents found"

        return self._start("find", job)

    def _set_items(self, items: list[Item]) -> None:
        self.items, self.status, self.unticked = items, {}, set()
        self.version += 1

    def _news(self) -> News:
        if self.news.library != self.opts.destination:
            self.news = News(self.opts.destination)
        return self.news

    def check(self, body) -> dict:
        """Look for new and updated manuals; with `auto` only when it is time to."""
        if body.get("auto"):
            if self.busy or not self.auto_check or self.card_missing() or not self._news().due(self.opts):
                return {"started": False}
        elif self.card_missing():
            raise ValueError("The library is on an SD card that is not in the tablet.")
        names = library_aircraft(self.opts.destination) | set(self.opts.selected)
        modules = [Module(n) for n in BY_NAME if n in names]
        if not modules:
            raise ValueError("Tick or collect at least one module first.")
        news = self._news()

        def job() -> None:
            try:
                self.summary = news.check(modules, self.opts, self.cancel, self.add_log, self.set_progress)
            except Cancelled:
                self.auto_check = False
                raise
            except DownloadError as exc:
                self.summary = f"Could not look for new manuals: {exc}"

        return {"started": True, **self._start("check", job)}

    def show_news(self, _body) -> dict:
        """Put what the check found on the Results page."""
        with self.lock:
            if self.busy:
                raise ValueError("Still working on the previous task.")
            entries = self._news().entries
            self._set_items([e.item for e in entries])
            self.status = {n: e.state for n, e in enumerate(entries)}
            self.unticked = {n for n, e in enumerate(entries) if e.other}
        return {}

    def dismiss(self, _body) -> dict:
        self._news().dismiss()
        return {}

    def collect(self, body) -> dict:
        self.options(body)
        check_destination(self.opts)
        if self.card_missing():
            raise ValueError("The library is on an SD card that is not in the tablet. Insert it, or choose "
                             "another folder on the Options page.")
        chosen = {n: self.items[n] for n in body.get("ids", [])
                  if isinstance(n, int) and 0 <= n < len(self.items)}
        ids = {id(item): n for n, item in chosen.items()}
        if not ids:
            raise ValueError("Tick at least one document first.")

        def job() -> None:
            report = Collector(self.opts, self.cancel, self.add_log, self.set_progress,
                               lambda item, text: self.status.__setitem__(ids[id(item)], text)
                               ).run(list(chosen.values()))
            self._news().settle(report.done)
            self.summary = (f"{'Cancelled: ' if report.cancelled else ''}{report.new} collected, "
                            f"{report.unchanged} already up to date, {len(report.failed)} failed")

        return self._start("collect", job)

    def stop(self, _body) -> dict:
        self.cancel.set()
        return {}

    # -- background work

    def add_log(self, text: str) -> None:
        self.log.append(text)

    def set_progress(self, done: int, total: int) -> None:
        self.progress = [done, total]

    def _start(self, name: str, job) -> dict:
        with self.lock:
            if self.busy:
                raise ValueError("Still working on the previous task.")
            self.busy, self.summary, self.progress = name, "", [0, 0]
            self.cancel.clear()

        def run() -> None:
            try:
                job()
            except Cancelled:
                self.summary = "Cancelled"
            except Exception as exc:  # reported to the user; the server must live on
                self.summary = f"Stopped by an error: {exc or type(exc).__name__}"
            self.add_log(self.summary)
            self.busy = ""

        threading.Thread(target=run, daemon=True).start()
        return {}


GET = ("init", "state", "library", "dirs")
POST = ("options", "find", "collect", "stop", "reload", "position", "bookmark", "rename", "unmark", "delete", "check", "show_news", "dismiss",
        "update", "get_update")


def _handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _send(self, status: int, body: bytes, kind: str) -> None:
            self.send_response(status)
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("Referrer-Policy", "no-referrer")
            self.end_headers()
            self.wfile.write(body)

        def _call(self, allowed: tuple[str, ...], argument) -> None:
            name = urlsplit(self.path).path.removeprefix("/api/")
            if not self._allowed():
                self._send(403, b"{}", "application/json")
            elif name not in allowed:
                self._send(404, b"{}", "application/json")
            else:
                status = 200
                try:
                    reply = getattr(app, name)(argument())
                except (ValueError, KeyError, OSError) as exc:
                    status, reply = 400, {"error": str(exc)}
                self._send(status, json.dumps(reply).encode(), "application/json")

        def _allowed(self) -> bool:
            token = self.headers.get("X-Token", "")
            return secrets.compare_digest(token.encode(), app.token.encode())

        def _document(self, query) -> None:
            """A PDF, in the parts the viewer asks for: guides can be hundreds of MB."""
            if not self._allowed():
                return self._send(403, b"", "text/plain")
            try:
                path = resolve(app.opts.destination, query.get("file", [""])[0])
                with open(path, "rb") as f:
                    size = os.fstat(f.fileno()).st_size
                    start, end, status = 0, size - 1, 200
                    match = re.fullmatch(r"bytes=(\d+)-(\d*)", self.headers.get("Range", ""))
                    if match and int(match.group(1)) < size:
                        start, status = int(match.group(1)), 206
                        end = min(end, int(match.group(2) or end))
                    self.send_response(status)
                    self.send_header("Content-Type", "application/pdf")
                    self.send_header("Accept-Ranges", "bytes")
                    self.send_header("Content-Length", str(end - start + 1))
                    if status == 206:
                        self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                    self.end_headers()
                    f.seek(start)
                    left = end - start + 1
                    while left > 0 and (chunk := f.read(min(left, 1 << 18))):
                        self.wfile.write(chunk)
                        left -= len(chunk)
            except ValueError as exc:
                self._send(404, str(exc).encode(), "text/plain")
            except ConnectionError:
                pass  # the viewer closes requests it no longer needs

        def do_GET(self) -> None:
            url = urlsplit(self.path)
            if url.path == "/doc":
                self._document(parse_qs(url.query))
            elif re.fullmatch(r"/pdfjs/(?:[\w-]+/)?[\w.-]+", url.path) and ".." not in url.path:
                try:
                    data = pkgutil.get_data(__package__, "assets" + url.path)
                except OSError:
                    return self._send(404, b"", "text/plain")
                kind = "text/javascript" if url.path.endswith(".mjs") else "application/octet-stream"
                self._send(200, data, kind)
            elif url.path == "/":
                self._send(200, pkgutil.get_data(__package__, "assets/mobile.html"), "text/html")
            else:
                self._call(GET, lambda: {k: v[0] for k, v in parse_qs(url.query).items()})

        def do_POST(self) -> None:
            def body() -> dict:
                data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
                if not isinstance(data, dict):
                    raise ValueError("Unexpected request")
                return data

            self._call(POST, body)

    return Handler


def serve(app: App) -> str:
    """Start the server in the background; returns the address of the page."""
    server = ThreadingHTTPServer(("127.0.0.1", 0), _handler(app))
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    # The token sits after '#', so it is never sent or logged as part of an address.
    return f"http://127.0.0.1:{server.server_port}/#{app.token}"


_running = ""


def start_android(files_dir: str, cache_dir: str, storage: str, cards: str = "", access: bool = False) -> str:
    """Called by MainActivity; returns the same address when the activity is recreated.

    `cards`: roots of the SD cards this app can write to, one per line.
    """
    global _running
    if not _running:
        os.environ["XDG_CONFIG_HOME"] = files_dir
        os.environ["TMPDIR"] = cache_dir
        _running = serve(App(f"{storage}/{LIBRARY}", storage, cards.split(), access))
    return _running
