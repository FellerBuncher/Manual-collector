"""Find DCS installs, installed modules and the documents already on disk."""

from __future__ import annotations

import os
import re
import sys
from pathlib import Path

from .catalog import BY_NAME, language_of, match_folder
from .models import GENERAL, KNEEBOARD, MANUAL, FileRef, Item, Module, Options

IMAGE_EXT = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff"}
DOC_EXT = {".pdf", ".doc", ".docx", ".rtf", ".txt", ".htm", ".html", ".xls", ".xlsx", ".odt", ".chm"}


def _registry(root: str, key: str, value: str) -> str | None:
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(getattr(winreg, root), key) as handle:
            return os.path.expandvars(str(winreg.QueryValueEx(handle, value)[0]))
    except OSError:
        return None


def is_install(path: Path) -> bool:
    return (path / "Mods" / "aircraft").is_dir()


def steam_libraries(steam: Path) -> list[Path]:
    libs = [steam]
    try:
        text = (steam / "steamapps" / "libraryfolders.vdf").read_text("utf-8", "replace")
    except OSError:
        return libs
    return libs + [Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', text)]


def _unique(paths) -> list[Path]:
    seen: dict[str, Path] = {}
    for p in paths:
        seen.setdefault(os.path.normcase(os.path.realpath(p)), p)
    return list(seen.values())


def find_installs() -> list[Path]:
    found: list[Path] = []
    for name in ("DCS World", "DCS World OpenBeta", "DCS World Server"):
        path = _registry("HKEY_CURRENT_USER", rf"Software\Eagle Dynamics\{name}", "Path")
        if path:
            found.append(Path(path))
    steam = _registry("HKEY_CURRENT_USER", r"Software\Valve\Steam", "SteamPath")
    if steam:
        found += [lib / "steamapps" / "common" / "DCSWorld" for lib in steam_libraries(Path(steam))]
    if sys.platform == "win32":
        for letter in "CDEFGHIJ":
            for parent in ("Program Files\\Eagle Dynamics", "Eagle Dynamics", "Games", ""):
                for name in ("DCS World", "DCS World OpenBeta"):
                    found.append(Path(f"{letter}:\\") / parent / name)
    return _unique(p for p in found if is_install(p))


def find_saved_games() -> list[Path]:
    root = _registry(
        "HKEY_CURRENT_USER",
        r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders",
        "{4C5C32FF-BB9D-43B0-B5B4-2D72E54EAAA4}",
    )
    base = Path(root) if root else Path.home() / "Saved Games"
    try:
        return sorted(p for p in base.iterdir() if p.is_dir() and re.match(r"DCS($|\.)", p.name))
    except OSError:
        return []


def _subdirs(path: Path) -> list[Path]:
    try:
        return sorted(p for p in path.iterdir() if p.is_dir())
    except OSError:
        return []


def _walk(folder: Path, extensions: set[str]) -> list[Path]:
    """Files below `folder`; unreadable directories are skipped."""
    return sorted(
        Path(root) / name
        for root, _dirs, names in os.walk(folder)
        for name in names
        if os.path.splitext(name)[1].lower() in extensions
    )


def _size(path: Path) -> int:
    try:
        return path.stat().st_size
    except OSError:
        return 0


def _doc_dirs(folder: Path) -> list[Path]:
    return [d for d in _subdirs(folder) if d.name.lower() in ("doc", "docs", "documentation")]


def scan_modules(opts: Options) -> list[Module]:
    """Installed modules, plus the rest of the catalog when `show_all` is set."""
    found: dict[str, Module] = {}
    # Tech modules without an entry in the catalog count as general documents.
    for install in opts.installs:
        for folder in _subdirs(Path(install) / "Mods" / "tech"):
            tech = match_folder(folder.name)
            if tech:
                found.setdefault(tech.name, Module(tech.name)).folders.append(folder)
    roots = [Path(i) / "Mods" / "aircraft" for i in opts.installs]
    roots += [Path(s) / "Mods" / "aircraft" for s in opts.saved_games]
    for root in roots:
        for folder in _subdirs(root):
            aircraft = match_folder(folder.name)
            # Unknown folders are community mods or support packs: useful only with documents.
            if aircraft is None and not any(_walk(d, DOC_EXT) for d in _doc_dirs(folder)):
                continue
            name = aircraft.name if aircraft else folder.name
            found.setdefault(name, Module(name)).folders.append(folder)
    if opts.show_all:
        for name in BY_NAME:
            found.setdefault(name, Module(name))
    return sorted(found.values(), key=lambda m: (m.name in BY_NAME and BY_NAME[m.name].tech, m.name.lower()))


def _documents(base: Path, module: str, opts: Options, prefix: str = "") -> list[Item]:
    extensions = {".pdf"} if opts.pdf_only else DOC_EXT
    items = []
    for doc_dir in _doc_dirs(base):
        for path in _walk(doc_dir, extensions):
            lang = language_of(path.name)
            if lang and not opts.all_languages and lang not in opts.languages:
                continue
            rel = path.relative_to(doc_dir).as_posix()
            if prefix:
                rel = f"{prefix}/{rel}"
            label = f"{path.stem} [{lang}]" if lang else path.stem
            items.append(Item(module, MANUAL, label, "DCS install",
                              [FileRef(str(path), rel, _size(path))]))
    return items


def module_manuals(module: Module, opts: Options) -> list[Item]:
    several = len({f.name.lower() for f in module.folders}) > 1
    items = [i for folder in module.folders
             for i in _documents(folder, module.name, opts, folder.name if several else "")]
    # Two DCS installs carry the same manuals: keep the first of each.
    return list({(i.files[0].rel.lower(), i.size): i for i in items}.values())


def general_documents(opts: Options) -> list[Item]:
    """The simulator's own manuals, plus those of maps, campaigns and unknown tech modules."""
    items: list[Item] = []
    for install in map(Path, opts.installs):
        items += _documents(install, GENERAL, opts)
        for group in ("terrains", "campaigns", "tech"):
            for folder in _subdirs(install / "Mods" / group):
                if group == "tech" and match_folder(folder.name):
                    continue  # a module of its own
                items += _documents(folder, GENERAL, opts, f"{group.title()}/{folder.name}")
    return list({(i.files[0].rel.lower(), i.size): i for i in items}.values())


def _pack(module: str, title: str, source: str, folder: Path) -> Item | None:
    files = [FileRef(str(p), p.relative_to(folder).as_posix(), _size(p))
             for p in _walk(folder, IMAGE_EXT | {".pdf"})]
    return Item(module, KNEEBOARD, title, source, files, pack=title) if files else None


def local_kneeboards(module: Module, opts: Options) -> list[Item]:
    """Pages from Saved Games\\DCS\\Kneeboard and those shipped inside the module."""
    aircraft = BY_NAME.get(module.name)
    packs: list[Item | None] = []
    for saved in map(Path, opts.saved_games):
        for folder in _subdirs(saved / "Kneeboard"):
            if aircraft.is_folder(folder.name) if aircraft else folder.name == module.name:
                packs.append(_pack(module.name, f"My kneeboards - {saved.name} - {folder.name}",
                                   "Saved Games", folder))
    for mod in module.folders:
        for root, dirs, _files in os.walk(mod):
            for name in [d for d in dirs if d.lower() == "kneeboard"]:
                dirs.remove(name)  # do not descend and report nested folders twice
                folder = Path(root) / name
                where = " - ".join(folder.relative_to(mod).parts[:-1])
                title = f"Module kneeboards - {mod.name}" + (f" - {where}" if where else "")
                packs.append(_pack(module.name, title, "DCS install", folder))
    return [p for p in packs if p]
