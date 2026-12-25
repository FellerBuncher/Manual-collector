"""Data passed between the scanner, the online sources, the collector and the GUI."""

from __future__ import annotations

import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields
from pathlib import Path

MANUAL, CHUCK, KNEEBOARD = "manual", "chuck", "kneeboard"
KIND_LABEL = {MANUAL: "Official Manuals", CHUCK: "Chuck's Guides", KNEEBOARD: "Kneeboards"}
GENERAL = "_General DCS"


class Cancelled(Exception):
    """The user pressed Cancel."""


@dataclass
class Module:
    name: str
    folders: list[Path] = field(default_factory=list)  # empty: not installed

    @property
    def installed(self) -> bool:
        return bool(self.folders)


@dataclass
class FileRef:
    src: str  # local path or URL
    rel: str  # path below the item's destination folder
    size: int = 0


@dataclass
class Item:
    """One tickable line in the results: a document, or a pack of kneeboard pages."""

    module: str
    kind: str
    title: str
    source: str
    files: list[FileRef]
    pack: str = ""  # own subfolder for this item, when set
    page: str = ""  # web page it came from
    resolve: bool = False  # files[0].src is a web page holding the download link

    @property
    def online(self) -> bool:
        return self.files[0].src.startswith(("http://", "https://"))

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


@dataclass
class Options:
    destination: str = str(Path.home() / "Documents" / "DCS Library")
    installs: list[str] = field(default_factory=list)
    saved_games: list[str] = field(default_factory=list)
    show_all: bool = True
    selected: list[str] = field(default_factory=list)  # aircraft ticked in the tablet app
    # sources
    manuals: bool = True
    manuals_online: bool = True
    manuals_online_always: bool = False  # also when the module has manuals on disk
    general_docs: bool = True
    chuck: bool = True
    kb_userfiles: bool = True
    kb_github: bool = True
    kb_local: bool = True
    # manuals
    languages: list[str] = field(default_factory=lambda: ["EN"])
    all_languages: bool = False
    pdf_only: bool = True
    # kneeboards
    kb_max: int = 5
    kb_sort: str = "downloads"  # downloads | popular | newest
    kb_related: bool = True
    kb_external: bool = True
    kb_extract: bool = True
    kb_keep_archive: bool = False
    # output
    layout: str = "module"  # module | type
    existing: str = "update"  # update | archive | skip | overwrite
    max_mb: int = 500
    parallel: int = 3
    write_index: bool = True
    open_when_done: bool = False
    check_updates: bool = True
    check_manuals: str = "daily"  # daily | weekly | never
    sd_card_seen: bool = False  # Android: the SD card was made the default once; later choices are kept
    theme: str = "dark"  # dark | light

    @staticmethod
    def path() -> Path:
        if sys.platform == "win32":
            base = Path(os.environ.get("APPDATA", Path.home()))
        else:
            base = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
        return base / "DCS Manual Collector" / "settings.json"

    @classmethod
    def load(cls) -> "Options":
        opts = cls()
        try:
            data = json.loads(cls.path().read_text("utf-8"))
        except (OSError, ValueError):
            return opts
        opts.apply(data)
        return opts

    def apply(self, data) -> None:
        """Take over known settings; a value of the wrong type is ignored."""
        if isinstance(data, dict):
            for f in fields(self):
                if type(data.get(f.name)) is type(getattr(self, f.name)):
                    setattr(self, f.name, data[f.name])

    def save(self) -> None:
        self.path().parent.mkdir(parents=True, exist_ok=True)
        self.path().write_text(json.dumps(asdict(self), indent=2), "utf-8")
