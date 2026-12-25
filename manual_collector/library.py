"""The collected library as a reader sees it: documents, reading positions, bookmarks.

Reading state is one file inside the library folder, keyed by path relative to it,
so it moves along when the library is copied or synced between a PC and a tablet.
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .models import KIND_LABEL, KNEEBOARD
from .scanner import IMAGE_EXT

STATE_FILE = ".reading.json"


@dataclass(frozen=True)
class Document:
    rel: str  # path below the library, with forward slashes
    group: str  # aircraft
    kind: str  # "Official Manuals", "Chuck's Guides", "Kneeboards" or ""

    @property
    def title(self) -> str:
        parts = self.rel.split("/")
        shown = parts[2:] if self.kind else parts[1:]
        return " / ".join(shown or parts)


def list_documents(root: str | Path, kneeboards: bool = True) -> list[Document]:
    """PDFs anywhere in the library, plus kneeboard images."""
    root, found, kinds = Path(root), [], set(KIND_LABEL.values())
    for current, dirs, names in os.walk(root):
        dirs[:] = sorted((d for d in dirs if not d.startswith(".")), key=str.lower)
        for name in sorted(names, key=str.lower):
            rel = (Path(current) / name).relative_to(root)
            parts, ext = rel.parts, rel.suffix.lower()
            group, kind = (parts[0] if len(parts) > 1 else "Other documents"), ""
            if len(parts) > 2 and parts[1] in kinds:
                group, kind = parts[0], parts[1]
            elif len(parts) > 2 and parts[0] in kinds:
                group, kind = parts[1], parts[0]
            is_kneeboard = kind == KIND_LABEL[KNEEBOARD]
            if is_kneeboard and not kneeboards:
                continue
            if ext == ".pdf" or ext in IMAGE_EXT and is_kneeboard:
                found.append(Document(rel.as_posix(), group, kind))
    return sorted(found, key=lambda d: d.group.lower())


def resolve(root: str | Path, rel: str) -> Path:
    """The PDF at `rel`; refuses anything outside the library."""
    base = Path(root).resolve()
    path = (base / rel).resolve()
    if not path.is_relative_to(base) or path.suffix.lower() != ".pdf":
        raise ValueError("This is not a document in the library.")
    if not path.is_file():
        raise ValueError("This document is no longer in the library.")
    return path


def delete_documents(root: str | Path, rels: list[str], remove=Path.unlink) -> dict[str, str]:
    """Remove documents and the folders that become empty; returns the error for each that stayed.

    Only what `list_documents` shows can be removed: the library may hold other files of the user.
    """
    root, failed = Path(root), {}
    known = {d.rel for d in list_documents(root)}
    for rel in dict.fromkeys(rels):
        if rel not in known:
            failed[rel] = "not a document in the library"
            continue
        path = root / rel
        try:
            remove(path)
        except OSError as exc:
            failed[rel] = exc.strerror or str(exc)
            continue
        for folder in path.parents:
            if folder == root:
                break
            try:
                folder.rmdir()  # refuses when something is left in it
            except OSError:
                break
    return failed


def _number(value, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
        raise ValueError("Unexpected reading position")
    return min(high, max(low, value))


class ReadingState:
    """Positions and bookmarks. Pages count from 0; `offset` is the part of the page passed."""

    def __init__(self, root: str | Path):
        self.root = Path(root)
        self._lock = threading.Lock()
        self.unreadable = False  # there may be a state file, but it cannot be read now
        self.positions: dict[str, dict] = {}
        self.bookmarks: list[dict] = []
        path = self.root / STATE_FILE
        try:
            data = json.loads(path.read_text("utf-8"))
            for rel, p in data["positions"].items():
                self.positions[rel] = self._position(p["page"], p["offset"], p["pages"], p["read"])
            for b in data["bookmarks"]:
                self.bookmarks.append(
                    {"id": str(b["id"]), "file": str(b["file"]), "name": str(b["name"]),
                     **self._place(b["page"], b["offset"]), "created": _number(b["created"], 0, 1e12)})
        except FileNotFoundError:
            pass
        except OSError:
            self.unreadable = True
        except (ValueError, KeyError, TypeError, AttributeError):
            # Damaged: start over, but never throw away what may be repairable.
            path.replace(path.with_name(f".reading.damaged-{int(time.time())}.json"))
            self.positions, self.bookmarks = {}, []

    @staticmethod
    def _place(page, offset) -> dict:
        return {"page": int(_number(page, 0, 1e6)), "offset": round(_number(offset, 0, 1), 4)}

    def _position(self, page, offset, pages, read) -> dict:
        return {**self._place(page, offset), "pages": int(_number(pages, 1, 1e6)),
                "read": _number(read, 0, 1e12)}

    def _save(self) -> None:
        if self.unreadable:
            raise ValueError("The reading positions in this library cannot be read; allow access to files.")
        self.root.mkdir(parents=True, exist_ok=True)
        temp = self.root / (STATE_FILE + ".tmp")
        temp.write_text(json.dumps({"positions": self.positions, "bookmarks": self.bookmarks},
                                   indent=1, ensure_ascii=False), "utf-8")
        temp.replace(self.root / STATE_FILE)

    def set_position(self, rel: str, page, offset, pages) -> None:
        position = self._position(page, offset, pages, 0)
        with self._lock:
            # Always later than the rest, even when the clock is coarse or differs between devices.
            latest = max((p["read"] for p in self.positions.values()), default=0)
            position["read"] = max(time.time(), latest + 0.001)
            self.positions[rel] = position
            self._save()

    def add_bookmark(self, rel: str, page, offset, name: str) -> dict:
        place = self._place(page, offset)
        mark = {"id": uuid.uuid4().hex, "file": rel, **place,
                "name": str(name).strip()[:200] or f"Page {place['page'] + 1}", "created": time.time()}
        with self._lock:
            self.bookmarks.append(mark)
            self._save()
        return mark

    def rename_bookmark(self, mark_id: str, name: str) -> None:
        with self._lock:
            for mark in self.bookmarks:
                if mark["id"] == mark_id and str(name).strip():
                    mark["name"] = str(name).strip()[:200]
            self._save()

    def remove_bookmark(self, mark_id: str) -> None:
        with self._lock:
            self.bookmarks = [b for b in self.bookmarks if b["id"] != mark_id]
            self._save()

    def visible_bookmarks(self) -> list[dict]:
        """Bookmarks of documents that exist; the others return when the document is collected again."""
        there = {f: (self.root / f).is_file() for f in {b["file"] for b in self.bookmarks}}
        return [b for b in self.bookmarks if there[b["file"]]]

    def recent(self, count: int = 4) -> list[str]:
        """Documents read last, newest first, that still exist."""
        order = sorted(self.positions, key=lambda r: -self.positions[r]["read"])
        return [r for r in order if (self.root / r).is_file()][:count]


def progress_text(position: dict | None) -> str:
    if not position:
        return ""
    page, pages = position["page"] + 1, position["pages"]
    return f"Page {page} of {pages} ({round(100 * page / pages)}%)"
