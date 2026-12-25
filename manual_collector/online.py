"""Online sources: official manuals, Chuck's Guides, DCS User Files and GitHub.

Pages are read by looking at their links rather than their layout, so a visual
redesign of a site does not break the tool as long as its URLs stay the same.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote, unquote, urljoin, urlsplit

from .catalog import BY_NAME, language_of, match_folder, mentioned
from .models import CHUCK, GENERAL, KNEEBOARD, MANUAL, FileRef, Item, Options
from .net import DownloadError, Http
from .scanner import IMAGE_EXT

CHUCK_HOME = "https://chucksguides.com/"
FILES_HOME = "https://www.digitalcombatsimulator.com/en/files/"
DOCS_SITES = {code: f"https://www.digitalcombatsimulator.com/{code.lower()}/downloads/documentation/"
              for code in ("EN", "DE", "FR", "ES", "IT", "CN")}
GITHUB_API = "https://api.github.com"
ARCHIVE_EXT = (".zip", ".7z", ".rar")
DIRECT_EXT = ARCHIVE_EXT + (".pdf", ".png", ".jpg", ".jpeg")

# Used only when an aircraft page cannot be read.
CHUCK_KNOWN = {
    "A-10C Warthog": "https://assets.chucksguides.com/pdf/DCS%20A-10C%20Warthog%20Guide.pdf",
    "AH-64D Apache": "https://assets.chucksguides.com/pdf/DCS%20AH-64D%20Guide.pdf",
    "F-16C Viper": "https://assets.chucksguides.com/pdf/DCS%20F-16C%20Viper%20Guide.pdf",
    "Mi-24P Hind": "https://assets.chucksguides.com/pdf/DCS%20Mi-24P%20Hind%20Guide.pdf",
}

# Official manuals that the DCS website does not list. This one is on the Steam store page.
OFFICIAL_KNOWN = (
    ("Combined Arms", "EN", "DCS: Combined Arms Manual",
     "https://cdn.akamai.steamstatic.com/steam/apps/240300/manuals/Combined%20Arms%20Manual%20EN.pdf"),
)


class _Links(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.links: list[tuple[str, str]] = []
        self.headings: list[str] = []  # for each link, the h3 above it
        self._heading: list[str] = []
        self._in_heading = False
        self._open: tuple[str, list[str]] | None = None

    def handle_starttag(self, tag, attrs):
        if tag == "h3":
            self._heading, self._in_heading = [], True
        if tag != "a":
            return
        self.close_link()
        href = dict(attrs).get("href")
        if href:
            try:
                self._open = (urljoin(self.base, href.strip()), [])
            except ValueError:  # malformed address in user-written text
                pass

    def handle_endtag(self, tag):
        if tag == "a":
            self.close_link()
        elif tag == "h3":
            self._in_heading = False

    def handle_data(self, data):
        if self._in_heading:
            self._heading.append(data)
        if self._open:
            self._open[1].append(data)

    def close_link(self):
        if self._open:
            self.links.append((self._open[0], " ".join("".join(self._open[1]).split())))
            self.headings.append(" ".join("".join(self._heading).split()))
            self._open = None


def _parse(html: str, base: str) -> _Links:
    parser = _Links(base)
    parser.feed(html)
    parser.close()
    parser.close_link()
    return parser


def links_in(html: str, base: str) -> list[tuple[str, str]]:
    return _parse(html, base).links


def _path(url: str) -> str:
    return unquote(urlsplit(url).path)


def _ext(url: str) -> str:
    name = _path(url).rsplit("/", 1)[-1].lower()
    return "." + name.rsplit(".", 1)[-1] if "." in name else ""


# --------------------------------------------------------------- Chuck's Guides


def chuck_pages(http: Http) -> dict[str, list[str]]:
    """Aircraft name -> guide page URLs, read from the site's front page."""
    pages: dict[str, list[str]] = {}
    for url, _text in links_in(http.text(CHUCK_HOME), CHUCK_HOME):
        match = re.search(r"/aircraft/dcs/([^/]+)/?$", _path(url), re.I)
        aircraft = match and match_folder(match.group(1))
        if aircraft:
            page = url.split("#")[0]
            if page not in pages.setdefault(aircraft.name, []):
                pages[aircraft.name].append(page)
    return pages


def chuck_guides(http: Http, module: str, pages: dict[str, list[str]], log) -> list[Item]:
    pdfs: dict[str, str] = {}
    for page in pages.get(module, []):
        try:
            for url, _text in links_in(http.text(page), page):
                if _ext(url) == ".pdf":
                    pdfs.setdefault(url, page)
        except DownloadError as exc:
            log(f"Chuck's Guides: {module}: {exc}")
    if not pdfs and module in CHUCK_KNOWN:
        pdfs[CHUCK_KNOWN[module]] = CHUCK_HOME
    items = []
    for url, page in pdfs.items():
        name = _path(url).rsplit("/", 1)[-1]
        items.append(Item(module, CHUCK, name[:-4], "chucksguides.com", [FileRef(url, name)], page=page))
    return items


# ------------------------------------------------- official manuals (DCS website)


def official_index(http: Http, languages: list[str]) -> list[Item]:
    """Every manual on the public documentation pages, one Item per aircraft.

    Each language version of the site also lists some manuals in other languages.
    """
    items: dict[tuple[str, str], Item] = {}
    for lang in [code for code in DOCS_SITES if code in languages or code == "EN"]:
        base, seen = DOCS_SITES[lang], set()
        for page in range(1, 31):
            url = f"{base}?PAGEN_1={page}"
            try:
                parsed = _parse(http.text(url), url)
            except DownloadError:
                if page == 1:
                    raise
                break
            fresh = [(link, heading) for (link, _), heading in zip(parsed.links, parsed.headings)
                     if _ext(link) == ".pdf" and link not in seen]
            if not fresh:  # past the last page the site repeats it
                break
            seen.update(link for link, _ in fresh)
            for link, heading in fresh:
                name = _path(link).rsplit("/", 1)[-1]
                actual = language_of(name) or language_of(heading) or lang
                for aircraft in mentioned(heading) or mentioned(name) or {GENERAL}:
                    if actual in languages:
                        items.setdefault((aircraft, link), Item(
                            aircraft, MANUAL, f"{heading or name[:-4]} [{actual}]", "DCS website",
                            [FileRef(link, name)], page=url))
    listed = {aircraft for aircraft, _link in items}
    for module, lang, title, link in OFFICIAL_KNOWN:
        if module not in listed and lang in languages:
            name = unquote(_path(link).rsplit("/", 1)[-1])
            items[module, link] = Item(module, MANUAL, f"{title} [{lang}]", "Steam store page",
                                       [FileRef(link, name)], page=link)
    return list(items.values())


# --------------------------------------------------------------- DCS User Files

_STRICT = re.compile(r"knee[\s-]*(?:board|pad)", re.I)
_RELATED = re.compile(r"knee[\s-]*(?:board|pad)|check[\s-]*list|cheat[\s-]*sheet|quick[\s-]*ref", re.I)


@dataclass(frozen=True)
class Listing:
    id: str
    title: str
    url: str


def parse_listing(html: str, base: str) -> list[Listing]:
    """Entries of a User Files list page; several links lead to each entry."""
    titles: dict[str, str] = {}
    for url, text in links_in(html, base):
        match = re.search(r"/files/(\d+)/?(?:index\.php)?$", _path(url))
        if match and "digitalcombatsimulator.com" in urlsplit(url).netloc:
            # Buttons such as "Detail" or "12" (comments) link there too: the title is longest.
            if len(text) > len(titles.get(match.group(1), "")):
                titles[match.group(1)] = text
            else:
                titles.setdefault(match.group(1), "")
    return [Listing(i, t, f"{FILES_HOME}{i}/") for i, t in titles.items() if t]


def filter_url(unit: str, sort: str, page: int) -> str:
    parts = ["type-is-document"]
    if unit:
        parts.append(f"unit-is-{unit}")
    if sort != "newest":
        parts.append(f"sort-is-{sort}")
    return f"{FILES_HOME}filter/{'/'.join(parts)}/apply/?PER_PAGE=100&PAGEN_1={page}"


def userfile_kneeboards(http: Http, module: str, opts: Options, log) -> list[Item]:
    aircraft = BY_NAME.get(module)
    if aircraft is None or aircraft.tech:  # the site has no filter for tech modules
        return []
    wanted = _RELATED if opts.kb_related else _STRICT
    found: dict[str, Listing] = {}
    finished: set[str] = set()
    seen: set[str] = set()
    for unit, page in [(u, p) for u in aircraft.unit_slugs for p in range(1, 4)]:
        if unit in finished:
            continue
        try:
            entries = parse_listing(http.text(filter_url(unit, opts.kb_sort, page)), FILES_HOME)
        except DownloadError as exc:
            log(f"DCS User Files: {module}: {exc}")
            finished.add(unit)
            continue
        fresh = [e for e in entries if e.id not in seen]
        if not fresh:  # past the last page the site repeats it
            finished.add(unit)
            continue
        seen.update(e.id for e in fresh)
        # An aircraft the site does not know gives the unfiltered list: then only trust names.
        others = sum(bool(n) and module not in n for n in (mentioned(e.title) for e in fresh))
        ignored = others > len(fresh) / 2
        for entry in fresh:
            named = mentioned(entry.title)
            if wanted.search(entry.title) and (module in named or not named and not ignored):
                found.setdefault(entry.id, entry)
        if len(found) >= opts.kb_max:
            break
    # Real kneeboards first, then checklists; the site's order is kept within each.
    ranked = sorted(found.values(), key=lambda e: not _STRICT.search(e.title))[: opts.kb_max]
    return [Item(module, KNEEBOARD, e.title, "DCS User Files", [FileRef(e.url, "")],
                 pack=f"{e.title[:55].strip()} ({e.id})", page=e.url, resolve=True) for e in ranked]


def resolve_download(http: Http, page: str, allow_external: bool) -> str:
    """The download address on a User Files or documentation page."""
    external = ""
    for url, text in links_in(http.text(page), page):
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https"):
            continue
        own = parts.netloc.endswith("digitalcombatsimulator.com")
        if own and _ext(url) in DIRECT_EXT and (
            text.lower().startswith("download") or _ext(url) not in IMAGE_EXT
        ):
            return url
        if not own and not external and _ext(url) in DIRECT_EXT:
            external = url
    if external and allow_external:
        return external
    if external:
        raise DownloadError("hosted on another site (external downloads are off)")
    raise DownloadError("no direct download on its page; it may need a login")


# ----------------------------------------------------------------------- GitHub


def github_kneeboards(http: Http, modules: list[str], opts: Options, log) -> list[Item]:
    """Kneeboard repositories, one pack per repository and aircraft folder."""
    url = f"{GITHUB_API}/search/repositories?q=dcs+kneeboards&sort=stars&per_page=15"
    repos = http.json(url).get("items", [])
    wanted, items = set(modules), []
    count = dict.fromkeys(modules, 0)
    for repo in repos:
        name, branch = repo["full_name"], repo["default_branch"]
        try:
            tree = http.json(f"{GITHUB_API}/repos/{name}/git/trees/{quote(branch, safe='')}?recursive=1")
        except DownloadError as exc:
            log(f"GitHub: {name}: {exc}")
            if "HTTP 403" in str(exc) or "HTTP 429" in str(exc):
                log("GitHub: hourly request limit reached; the remaining repositories were skipped")
                break
            continue
        packs: dict[tuple[str, str], list[FileRef]] = {}
        for entry in tree.get("tree", []):
            path = entry.get("path", "")
            if entry.get("type") != "blob" or _ext("/" + quote(path)) not in IMAGE_EXT | {".pdf"}:
                continue
            folders = path.split("/")[:-1]
            for depth, folder in enumerate(folders):
                aircraft = match_folder(folder)
                if aircraft and aircraft.name in wanted:
                    raw = f"https://raw.githubusercontent.com/{name}/{quote(branch)}/{quote(path)}"
                    root = "/".join(folders[: depth + 1])
                    rel = "/".join(path.split("/")[depth + 1:])
                    packs.setdefault((aircraft.name, root), []).append(
                        FileRef(raw, rel, entry.get("size", 0)))
                    break
        for (module, root), files in packs.items():
            if count[module] >= opts.kb_max:
                continue
            count[module] += 1
            title = f"{name.replace('/', ' - ')} - {root.replace('/', ' - ')}"
            items.append(Item(module, KNEEBOARD, f"{title} ({len(files)} files)", "GitHub", files,
                              pack=title, page=f"https://github.com/{name}"))
    return items
