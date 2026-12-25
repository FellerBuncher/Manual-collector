"""Search all sources (`find`), then copy and download the chosen items (`collect`)."""

from __future__ import annotations

import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from pathlib import Path, PurePosixPath
from urllib.parse import quote

from . import online, scanner
from .catalog import LANGUAGES
from .models import GENERAL, KIND_LABEL, KNEEBOARD, Cancelled, FileRef, Item, Module, Options
from .net import DownloadError, Http, filename_from

MANIFEST = ".manual-collector.json"
SAFE_EXT = scanner.IMAGE_EXT | {".pdf", ".txt"}
RESERVED = {"con", "prn", "aux", "nul", *(f"{p}{n}" for p in ("com", "lpt") for n in range(1, 10))}
Log = Callable[[str], None]


def safe_name(name: str, limit: int = 90) -> str:
    """A file or folder name that is valid on Windows."""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "-", name)
    stem, ext = os.path.splitext(name)
    if len(ext) > 6 or " " in ext:
        stem, ext = name, ""
    name = (stem.strip()[: limit - len(ext)].strip() + ext).rstrip(". ")
    if not name:
        return "unnamed"
    return f"_{name}" if name.split(".")[0].lower() in RESERVED else name


def safe_rel(rel: str) -> Path:
    parts = [p for p in PurePosixPath(rel.replace("\\", "/")).parts if p not in ("/", "..", ".")]
    return Path(*(safe_name(p) for p in parts)) if parts else Path("unnamed")


def item_dir(item: Item, opts: Options) -> Path:
    """Destination folder of an item, relative to the library."""
    kind, module = KIND_LABEL[item.kind], safe_name(item.module)
    base = Path(module, kind) if opts.layout == "module" else Path(kind, module)
    return base / safe_name(item.pack, 70) if item.pack else base


# ------------------------------------------------------------------------- find


def find(modules: list[Module], opts: Options, cancel: threading.Event, log: Log,
         progress: Callable[[int, int], None], problems: list[str] | None = None) -> list[Item]:
    """`problems` receives a line for every source that could not be read."""
    problems = [] if problems is None else problems

    def trouble(text: str) -> None:
        problems.append(text)
        log(text)

    http = Http(cancel)
    items: list[Item] = []
    total, step = len(modules) + 2, 0

    pages: dict[str, list[str]] = {}
    if opts.chuck and modules:
        log("Reading the list of Chuck's Guides...")
        try:
            pages = online.chuck_pages(http)
            log(f"Chuck's Guides: guides listed for {len(pages)} known aircraft")
        except DownloadError as exc:
            trouble(f"Chuck's Guides: {exc}")
    official: list[Item] = []
    if opts.manuals_online and modules:
        log("Reading the list of official manuals on the DCS website...")
        try:
            official = online.official_index(http, list(LANGUAGES) if opts.all_languages else opts.languages)
            log(f"DCS website: {len(official)} aircraft manuals listed")
        except DownloadError as exc:
            trouble(f"DCS website: {exc}")
    if opts.general_docs:
        on_disk = scanner.general_documents(opts)
        items += on_disk
        if not on_disk or opts.manuals_online_always:
            items += [i for i in official if i.module == GENERAL]
    progress(step := step + 1, total)

    for module in modules:
        http.check()
        log(f"Searching {module.name}...")
        on_disk = scanner.module_manuals(module, opts) if opts.manuals else []
        items += on_disk
        if not on_disk or opts.manuals_online_always:
            items += [i for i in official if i.module == module.name]
        if opts.kb_local:
            items += scanner.local_kneeboards(module, opts)
        if opts.chuck:
            items += online.chuck_guides(http, module.name, pages, trouble)
        if opts.kb_userfiles:
            items += online.userfile_kneeboards(http, module.name, opts, log)
        progress(step := step + 1, total)

    if opts.kb_github and modules:
        log("Searching GitHub for kneeboards...")
        try:
            items += online.github_kneeboards(http, [m.name for m in modules], opts, log)
        except DownloadError as exc:
            log(f"GitHub: {exc}")
    progress(total, total)
    log(f"Search finished: {len(items)} items found")
    return items


# ---------------------------------------------------------------------- collect


@dataclass
class Report:
    new: int = 0
    unchanged: int = 0
    done: list[Item] = field(default_factory=list)
    failed: list[tuple[Item, str]] = field(default_factory=list)
    cancelled: bool = False


class Collector:
    def __init__(self, opts: Options, cancel: threading.Event, log: Log,
                 progress: Callable[[int, int], None], status: Callable[[Item, str], None]):
        self.opts, self.log, self.progress, self.status = opts, log, progress, status
        self.http = Http(cancel)
        self.root = Path(opts.destination)
        self.report = Report()
        self._lock = threading.RLock()
        self._manifest: dict[str, dict] = {}
        self._claimed: set[str] = set()
        self._dirs: dict[int, Path] = {}
        self.stamps: dict[str, str] = {}  # by address, what tells one version from the next

    # -- public

    def run(self, items: list[Item]) -> Report:
        check_destination(self.opts)
        self.root.mkdir(parents=True, exist_ok=True)
        self._load_manifest()
        self._plan(items)
        done = 0
        self.progress(0, len(items))

        def work(item: Item) -> None:
            nonlocal done
            try:
                self.http.check()
                self.status(item, "Working...")
                changed = self._item(item)
                with self._lock:
                    self.report.new += changed
                    self.report.unchanged += not changed
                    self.report.done.append(item)
                self.status(item, "Done" if changed else "Up to date")
            except Cancelled:
                self.report.cancelled = True
                self.status(item, "Cancelled")
            except (DownloadError, OSError, zipfile.BadZipFile) as exc:
                with self._lock:
                    self.report.failed.append((item, str(exc)))
                self.log(f"Failed: {item.module}: {item.title}: {exc}")
                self.status(item, f"Failed: {exc}")
                self._shortcut(item)
            finally:
                with self._lock:
                    done += 1
                    self.progress(done, len(items))

        try:
            with ThreadPoolExecutor(max(1, self.opts.parallel)) as pool:
                list(pool.map(work, items))
        finally:
            self._save_manifest()
        if self.opts.write_index:
            write_index(self.root)
        return self.report

    def compare(self, items: list[Item], is_new: Callable[[Item], bool]) -> list[tuple[Item, str]]:
        """What `run` would do, without doing it: "changed", "new" or "" for each item.

        Items missing from the library count only when `is_new` says so. Sizes are filled in.
        """
        self._load_manifest()
        self._plan(items)
        done = 0
        self.progress(0, len(items))

        def work(item: Item) -> str:
            nonlocal done
            try:
                self.http.check()
                return self._compare(item, is_new)
            except (DownloadError, OSError) as exc:
                self.log(f"Not checked: {item.module}: {item.title}: {exc}")
                return ""
            finally:
                with self._lock:
                    done += 1
                    self.progress(done, len(items))

        with ThreadPoolExecutor(max(1, self.opts.parallel)) as pool:
            return list(zip(items, pool.map(work, items)))

    def _compare(self, item: Item, is_new: Callable[[Item], bool]) -> str:
        folder, ref = self._dirs[id(item)], item.files[0]
        if not item.online:
            target = folder / safe_rel(ref.rel)
            self.stamps[ref.src] = str(Path(ref.src).stat().st_mtime)
            if target.exists():
                return "changed" if self.opts.existing != "skip" and self._differs(Path(ref.src), target) else ""
            return "new" if is_new(item) else ""
        known, present = self._known(ref, folder)[1:]
        if present and self.opts.existing == "skip" or not present and not is_new(item):
            return ""
        headers = self._conditions(known, ref.src) if present else {}
        with self.http.open(ref.src, headers, throttle=False) as reply:
            if present and self._unchanged(reply, known, ref.src):
                return ""
            ref.size = int(reply.headers.get("Content-Length") or 0)
            self.stamps[ref.src] = str(reply.headers.get("ETag") or reply.headers.get("Last-Modified") or ref.size)
        # A new edition often gets a new address, but keeps its name.
        same_name = (folder / safe_name(ref.rel.rsplit("/", 1)[-1])).is_file()
        if same_name and self.opts.existing == "skip":
            return ""
        return "changed" if present or same_name else "new"

    # -- planning

    def _plan(self, items: list[Item]) -> None:
        """Give every item its folder; two packs never share one."""
        used: dict[str, int] = {}
        for item in items:
            folder = item_dir(item, self.opts)
            if item.pack:
                key = str(folder).lower()
                used[key] = used.get(key, 0) + 1
                if used[key] > 1:
                    folder = folder.with_name(f"{folder.name} ({used[key]})")
            self._dirs[id(item)] = self.root / folder

    def _claim(self, target: Path) -> Path:
        """Reserve a path, so two sources with the same file name do not overwrite each other."""
        with self._lock:
            candidate, n = target, 1
            while str(candidate).lower() in self._claimed:
                n += 1
                candidate = target.with_name(f"{target.stem} ({n}){target.suffix}")
            self._claimed.add(str(candidate).lower())
            return candidate

    # -- manifest: remembers what each download produced, to skip it next time

    def _load_manifest(self) -> None:
        try:
            data = json.loads((self.root / MANIFEST).read_text("utf-8"))
            self._manifest = {k: v for k, v in data.items() if isinstance(v, dict)}
        except (OSError, ValueError, AttributeError):
            self._manifest = {}

    def _save_manifest(self) -> None:
        temp = self.root / (MANIFEST + ".tmp")
        temp.write_text(json.dumps(self._manifest, indent=1), "utf-8")
        temp.replace(self.root / MANIFEST)

    # -- one item

    def _item(self, item: Item) -> bool:
        folder = self._dirs[id(item)]
        if not item.online:
            results = []
            for f in item.files:
                self.http.check()
                results.append(self._copy(Path(f.src), self._claim(folder / safe_rel(f.rel))))
            return any(results)
        if sum(f.size for f in item.files) > self.opts.max_mb * 1_000_000:
            raise DownloadError(f"larger than the size limit ({item.size / 1e6:.0f} MB)")
        return any([self._download(item, f, folder) for f in item.files])

    def _put(self, temp: Path, target: Path) -> None:
        """Move a finished file into place, keeping the old version when asked to."""
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists() and self.opts.existing == "archive":
            stamp = time.strftime("%Y-%m-%d", time.localtime(target.stat().st_mtime))
            base = target.with_name(f"{target.stem} (old {stamp}){target.suffix}")
            old, n = base, 1
            while old.exists():
                n += 1
                old = base.with_name(f"{base.stem} {n}{base.suffix}")
            target.replace(old)
        if temp.parent == target.parent:
            temp.replace(target)
            return
        # From the temp folder, possibly on another drive. Contents only: Android's shared
        # storage refuses the permission bits that shutil.move would copy along.
        part = target.with_name(target.name + ".part")
        try:
            shutil.copyfile(temp, part)
            part.replace(target)
        finally:
            part.unlink(missing_ok=True)

    def _copy(self, source: Path, target: Path) -> bool:
        if target.exists() and self.opts.existing != "overwrite":
            if self.opts.existing == "skip":
                return False
            if not self._differs(source, target):
                return False
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".part")
        try:
            shutil.copy2(source, temp)
            self._put(temp, target)
        finally:
            temp.unlink(missing_ok=True)
        return True

    @staticmethod
    def _differs(source: Path, target: Path) -> bool:
        a, b = source.stat(), target.stat()
        return a.st_size != b.st_size or abs(a.st_mtime - b.st_mtime) >= 3

    def _known(self, ref: FileRef, folder: Path) -> tuple[str, dict, list[Path]]:
        """Manifest key and entry of a download, and its files when they are all still there."""
        key = f"{ref.src}|{folder.relative_to(self.root).as_posix()}"
        known = self._manifest.get(key, {})
        files = [self.root / p for p in known.get("files", [])]
        return key, known, files if all(p.is_file() for p in files) else []

    @staticmethod
    def _conditions(known: dict, url: str) -> dict:
        """Headers that make the server answer 304 when nothing changed."""
        if known.get("url") == url:
            if known.get("etag"):
                return {"If-None-Match": known["etag"]}
            if known.get("modified"):
                return {"If-Modified-Since": known["modified"]}
        return {}

    @staticmethod
    def _unchanged(reply, known: dict, url: str) -> bool:
        if reply.status_code == 304:
            return True
        if known.get("url") != url:
            return False
        # Some servers ignore the condition and send everything: compare their answer ourselves.
        for name, header in (("etag", "ETag"), ("modified", "Last-Modified"), ("length", "Content-Length")):
            if known.get(name) and reply.headers.get(header):
                return known[name] == reply.headers[header]
        return False

    def _download(self, item: Item, ref: FileRef, folder: Path) -> bool:
        key, known, present = self._known(ref, folder)
        if present and self.opts.existing == "skip":
            self._keep(present)
            return False

        url = ref.src
        if item.resolve:
            url = online.resolve_download(self.http, ref.src, self.opts.kb_external)
        compare = present and self.opts.existing != "overwrite"
        headers = self._conditions(known, url) if compare else {}
        with self.http.open(url, headers, throttle=item.resolve) as reply:
            if compare and self._unchanged(reply, known, url):
                self._keep(present)
                return False
            length = reply.headers.get("Content-Length")
            name = safe_name(ref.rel.rsplit("/", 1)[-1] or filename_from(reply))
            with tempfile.TemporaryDirectory(prefix="dcs-collector-") as work:
                temp = Path(work) / "download"
                self.http.save(reply, temp, self.opts.max_mb * 1_000_000)
                verify(temp, name)
                rel = safe_rel(ref.rel).with_name(name) if ref.rel else Path(name)
                files = self._store(item, temp, folder / rel)
            meta = {"url": url, "etag": reply.headers.get("ETag"),
                    "modified": reply.headers.get("Last-Modified"), "length": length,
                    "files": [f.relative_to(self.root).as_posix() for f in files]}
        with self._lock:
            self._manifest[key] = meta
        return True

    def _keep(self, files: list[Path]) -> None:
        with self._lock:
            self._claimed.update(str(f).lower() for f in files)

    def _store(self, item: Item, temp: Path, target: Path) -> list[Path]:
        """Place a download: unpack zipped kneeboards, move everything else as is."""
        files: list[Path] = []
        if item.kind == KNEEBOARD and target.suffix.lower() == ".zip" and self.opts.kb_extract:
            files = self._unzip(temp, target.parent)
            if not files:
                self.log(f"{item.title}: the zip holds no kneeboard pages; it was kept as a zip")
        elif item.kind == KNEEBOARD and target.suffix.lower() in (".7z", ".rar") and self.opts.kb_extract:
            files = self._unpack_external(temp, target)
            if not files:
                self.log(f"{item.title}: could not unpack the {target.suffix} file; installing 7-Zip may help")
        if not files or self.opts.kb_keep_archive and target.suffix.lower() in online.ARCHIVE_EXT:
            target = self._claim(target)
            self._put(temp, target)
            files.append(target)
        return files

    def _unzip(self, archive: Path, folder: Path) -> list[Path]:
        """Extract only pages and documents, never scripts or programs."""
        files: list[Path] = []
        budget = self.opts.max_mb * 1_000_000 * 3
        with zipfile.ZipFile(archive) as zf:
            infos = [i for i in zf.infolist()
                     if not i.is_dir() and "__MACOSX" not in i.filename
                     and os.path.splitext(i.filename)[1].lower() in SAFE_EXT]
            if any(i.flag_bits & 1 for i in infos):
                raise DownloadError("the zip is password protected")
            if not any(not i.filename.lower().endswith(".txt") for i in infos):
                return []
            if sum(i.file_size for i in infos) > budget:
                raise DownloadError("the zip unpacks to more than the size limit allows")
            for info in infos:
                self.http.check()
                target = self._claim(folder / safe_rel(info.filename))
                target.parent.mkdir(parents=True, exist_ok=True)
                part = target.with_name(target.name + ".part")
                try:
                    with zf.open(info) as src, open(part, "wb") as out:
                        shutil.copyfileobj(src, out)
                    self._put(part, target)
                except (RuntimeError, NotImplementedError) as exc:
                    raise DownloadError(f"cannot unpack the zip ({exc})") from exc
                finally:
                    part.unlink(missing_ok=True)
                files.append(target)
        return files

    def _unpack_external(self, archive: Path, target: Path) -> list[Path]:
        """Unpack .7z and .rar with a program already on the PC; empty when none can.

        Everything goes to a scratch folder first, and only pages and documents leave it.
        """
        named = archive.with_name("pack" + target.suffix.lower())
        shutil.copyfile(archive, named)
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        for n, command in enumerate(unpack_commands()):
            work = archive.with_name(f"unpacked{n}")
            work.mkdir()
            try:
                done = subprocess.run([a.format(archive=named, folder=work) for a in command],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                      stderr=subprocess.DEVNULL, timeout=120, creationflags=flags)
            except (OSError, subprocess.TimeoutExpired):
                continue
            pages = [p for p in sorted(work.rglob("*"))
                     if p.is_file() and not p.is_symlink() and p.suffix.lower() in SAFE_EXT]
            if done.returncode or not any(p.suffix.lower() != ".txt" for p in pages):
                continue
            files = []
            for page in pages:
                self.http.check()
                place = self._claim(target.parent / safe_rel(page.relative_to(work).as_posix()))
                self._put(page, place)
                files.append(place)
            return files
        return []

    def _shortcut(self, item: Item) -> None:
        """Leave a link to the web page of a kneeboard that could not be downloaded."""
        if not item.page or item.kind != KNEEBOARD:
            return
        folder = self._dirs[id(item)]
        try:
            folder.mkdir(parents=True, exist_ok=True)
            (folder / "Open download page.url").write_text(
                f"[InternetShortcut]\nURL={item.page}\n", "utf-8")
        except OSError as exc:
            self.log(f"Could not write a shortcut for {item.title}: {exc}")


def unpack_commands() -> list[list[str]]:
    """Programs that may open .7z and .rar files: 7-Zip, and the tar that Windows includes."""
    found = []
    folders = [os.environ.get(v, "") for v in ("ProgramFiles", "ProgramFiles(x86)")]
    seven = next((p for f in folders if f and (p := Path(f, "7-Zip", "7z.exe")).is_file()), None)
    if seven:
        found.append([str(seven), "x", "-y", "-p-", "-o{folder}", "{archive}"])
    windows_tar = Path(os.environ.get("SystemRoot", ""), "System32", "tar.exe")
    tar = str(windows_tar) if sys.platform == "win32" and windows_tar.is_file() else shutil.which("bsdtar")
    if tar:
        found.append([tar, "-xf", "{archive}", "-C", "{folder}"])
    return found


def verify(path: Path, name: str) -> None:
    """Reject login or error pages that were served in place of the file."""
    with open(path, "rb") as f:
        head = f.read(1024)
    if not head:
        raise DownloadError("the server sent an empty file")
    ext = os.path.splitext(name)[1].lower()
    if ext == ".pdf" and b"%PDF" not in head or ext == ".zip" and head[:2] != b"PK":
        raise DownloadError(f"the server did not send a valid {ext[1:]} file (login page?)")
    if head.lstrip()[:15].lower().startswith((b"<!doctype html", b"<html")):
        raise DownloadError("the server sent a web page instead of a file")


def check_destination(opts: Options) -> None:
    """The library must not live inside the folders being scanned."""
    if not opts.destination.strip():
        raise ValueError("Choose a destination folder first.")
    dest = Path(opts.destination).expanduser()
    if not dest.is_absolute():
        raise ValueError("The destination must be a full path, such as D:\\DCS Library.")
    dest = dest.resolve()
    for source in map(Path, opts.installs + opts.saved_games):
        if dest.is_relative_to(source.resolve()):
            raise ValueError(f"The destination is inside a DCS folder ({source}). Choose another one.")


# ------------------------------------------------------------------------ index


def refresh_index(root: Path) -> None:
    """Update index.html after a deletion, when this program made one here."""
    if (root / MANIFEST).is_file() and (root / "index.html").is_file():
        write_index(root)


def write_index(root: Path) -> Path:
    """index.html: a clickable, searchable overview of the whole library."""
    groups: dict[tuple[str, str], list[Path]] = {}
    for current, _dirs, names in os.walk(root):
        for name in names:
            rel = (Path(current) / name).relative_to(root)
            if len(rel.parts) >= 3 and not name.startswith(".") and not name.endswith(".part"):
                groups.setdefault((rel.parts[0], rel.parts[1]), []).append(rel)
    body, last = [], None
    for (top, sub), files in sorted(groups.items(), key=lambda g: (g[0][0].lower(), g[0][1])):
        if top != last:
            body.append(f"<h2>{html.escape(top)}</h2>")
            last = top
        rows = "".join(
            f'<li><a href="{html.escape(quote(f.as_posix()))}">'
            f"{html.escape(' / '.join(f.parts[2:]))}</a></li>"
            for f in sorted(files, key=lambda f: str(f).lower()))
        body.append(f"<details data-group='{html.escape(top + ' ' + sub, quote=True)}'>"
                    f"<summary>{html.escape(sub)} <small>{len(files)}</small></summary><ul>{rows}</ul></details>")
    page = f"""<!doctype html><html lang="en"><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>DCS Library</title><style>
:root{{color-scheme:light dark}}body{{font:16px/1.5 system-ui,sans-serif;max-width:900px;margin:2rem auto;padding:0 1rem}}
input{{font:inherit;width:100%;padding:.5rem;box-sizing:border-box}}h2{{margin:1.5rem 0 .3rem}}
summary{{cursor:pointer;padding:.2rem 0}}small{{opacity:.6}}li{{overflow-wrap:anywhere}}</style>
<h1>DCS Library</h1><input id="q" type="search" placeholder="Filter by aircraft or file name" aria-label="Filter">
{''.join(body)}
<script>q.oninput=()=>{{const t=q.value.toLowerCase();
document.querySelectorAll('details').forEach(d=>{{let n=0,g=d.dataset.group.toLowerCase().includes(t);
d.querySelectorAll('li').forEach(l=>{{const s=g||l.textContent.toLowerCase().includes(t);l.hidden=!s;n+=s}});
d.hidden=!n;d.open=!!t&&!g}});
document.querySelectorAll('h2').forEach(h=>{{let e=h.nextElementSibling,v=false;
while(e&&e.tagName==='DETAILS'){{v=v||!e.hidden;e=e.nextElementSibling}}h.hidden=!v}})}}</script></html>"""
    path = root / "index.html"
    path.write_text(page, "utf-8")
    return path
