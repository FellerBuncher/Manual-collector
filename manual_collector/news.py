"""Looks for new and updated manuals, without downloading them.

"Updated" is a document in the library that changed at its source. "New" is one that was not
there at an earlier check; everything found at the first check of an aircraft counts as known.
What was found is kept until the user collects or dismisses it.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from . import online
from .catalog import BY_NAME
from .collector import Collector, find
from .library import list_documents
from .models import CHUCK, GENERAL, MANUAL, FileRef, Item, Module, Options
from .net import DownloadError, Http

NEW, UPDATED = "New", "Updated"
# A little less than a day and a week, so starting the tool slightly earlier still counts.
INTERVAL = {"daily": 20 * 3600, "weekly": 6.5 * 86400}


@dataclass
class Entry:
    item: Item
    state: str  # NEW | UPDATED
    other: bool = False  # an aircraft the user does not have: shown, but not ticked
    stamp: str = ""  # version of the document

    @property
    def key(self) -> str:
        return f"{self.item.files[0].src} {self.stamp}"


def library_aircraft(root: str | Path) -> set[str]:
    return {d.group for d in list_documents(root, kneeboards=False) if d.group in BY_NAME}


class News:
    """What earlier checks saw, and what is waiting for the user. One per library."""

    def __init__(self, library: str):
        self.library = library
        self.last = 0.0
        self.known: set[str] = set()  # addresses seen before
        self.covered: set[str] = set()  # "aircraft|kind" that had a first check
        self.guides: set[str] = set()  # aircraft with a Chuck's Guide
        self.dismissed: set[str] = set()  # `Entry.key`
        self.entries: list[Entry] = []
        try:
            data = json.loads(self.path().read_text("utf-8"))
            if data["library"] == library:
                entries = [Entry(Item(**{**e["item"], "files": [FileRef(**f) for f in e["item"]["files"]]}),
                                 str(e["state"]), bool(e["other"]), str(e["stamp"])) for e in data["entries"]]
                self.last, self.known = float(data["last"]), set(data["known"])
                self.covered, self.guides, self.entries = set(data["covered"]), set(data["guides"]), entries
                self.dismissed = set(data["dismissed"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            pass  # no check yet, or damaged: the next check starts afresh

    @staticmethod
    def path() -> Path:
        return Options.path().with_name("checks.json")

    def save(self) -> None:
        path = self.path()
        path.parent.mkdir(parents=True, exist_ok=True)
        temp = path.with_name(path.name + ".tmp")
        temp.write_text(json.dumps({
            "library": self.library, "last": self.last, "known": sorted(self.known), "covered": sorted(self.covered),
            "guides": sorted(self.guides), "dismissed": sorted(self.dismissed),
            "entries": [asdict(e) for e in self.entries]}), "utf-8")
        temp.replace(path)

    def due(self, opts: Options) -> bool:
        """Time for an automatic check; never before there is a library."""
        wait = INTERVAL.get(opts.check_manuals)
        if wait is None or 0 <= time.time() - self.last < wait:
            return False
        return bool(library_aircraft(self.library))

    def text(self) -> str:
        """"2 new and 1 updated manuals", or "" when there is nothing."""
        parts = [f"{n} {state.lower()}" for state in (NEW, UPDATED)
                 if (n := sum(e.state == state for e in self.entries))]
        return f"{' and '.join(parts)} manual{'' if len(self.entries) == 1 else 's'}" if parts else ""

    def lines(self, most: int = 5) -> list[str]:
        shown = [f"{e.state}: {e.item.module}, {e.item.title}" for e in self.entries[:most]]
        more = len(self.entries) - most
        return shown + ([f"and {more} more"] if more > 0 else [])

    def settle(self, items: list[Item]) -> None:
        """These were collected just now."""
        gone = {i.files[0].src for i in items}
        self.known |= gone
        self.entries = [e for e in self.entries if e.item.files[0].src not in gone]
        self.save()

    def dismiss(self) -> None:
        self.dismissed |= {e.key for e in self.entries}
        self.entries = []
        self.save()

    def check(self, modules: list[Module], opts: Options, cancel: threading.Event, log: Callable[[str], None],
              progress: Callable[[int, int], None]) -> str:
        """Look at the sources now; returns a sentence for the user."""
        opts = replace(opts, kb_userfiles=False, kb_github=False, kb_local=False)
        problems: list[str] = []
        found = find(modules, opts, cancel, log, progress, problems)
        if problems:  # leave out the built-in addresses that stand in for an unreadable page
            found = [i for i in found if i.page != online.CHUCK_HOME]
        if problems and not any(i.online for i in found):
            raise DownloadError(problems[0])
        kinds = [k for k, on in ((CHUCK, opts.chuck), (MANUAL, opts.manuals or opts.manuals_online)) if on]
        waiting = {e.item.files[0].src for e in self.entries}

        def is_new(item: Item) -> bool:
            src = item.files[0].src
            return src in waiting or f"{item.module}|{item.kind}" in self.covered and src not in self.known

        collector = Collector(opts, cancel, log, progress, lambda *_: None)
        entries = [Entry(item, UPDATED if state == "changed" else NEW, stamp=collector.stamps[item.files[0].src])
                   for item, state in collector.compare(found, is_new) if state]
        entries = [e for e in entries if e.key not in self.dismissed]
        first = any(f"{m.name}|{k}" not in self.covered for m in modules for k in kinds)

        guides = set(self.guides)
        if opts.chuck:
            http, mine = Http(cancel), {m.name for m in modules}
            try:
                pages = online.chuck_pages(http)
                for name in sorted(set(pages) - self.guides):
                    if not self.guides or name in mine:
                        guides.add(name)
                        continue
                    items = online.chuck_guides(http, name, pages, log)
                    if items:  # a page without a guide is looked at again next time
                        guides.add(name)
                        entries += [Entry(i, NEW, True) for i in items]
            except DownloadError as exc:
                log(f"Chuck's Guides: {exc}")
        listed = {e.item.files[0].src for e in entries}
        entries += [e for e in self.entries if e.other and e.item.files[0].src not in listed]

        self.entries, self.guides = entries, guides
        self.known |= {i.files[0].src for i in found}
        if not problems:  # otherwise what is missing now would look new next time
            general = [Module(GENERAL)] if opts.general_docs else []
            self.covered |= {f"{m.name}|{k}" for m in modules + general for k in kinds}
        self.last = time.time()
        self.save()
        some = " Not every source could be read; see the log." if problems else ""
        if self.entries:
            return f"Found {self.text()}.{some}"
        if first:
            return ("First check done: your manuals are up to date. From now on you will also hear about new ones; "
                    f"use Find to see everything there is now.{some}")
        return f"No new or updated manuals.{some}"
