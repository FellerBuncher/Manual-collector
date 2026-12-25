import io
import sys
import threading
import zipfile
from pathlib import Path

import pytest

from manual_collector import collector, online, scanner
from manual_collector.catalog import CATALOG, language_of, match_folder, mentioned
from manual_collector.collector import Collector, check_destination, find, safe_name, safe_rel
from manual_collector.models import CHUCK, KNEEBOARD, FileRef, Item, Module, Options
from manual_collector.net import DownloadError, Http

PDF = b"%PDF-1.4 test"
PNG = b"\x89PNG test"


def zipped(**files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, data in files.items():
            z.writestr(name.replace("__", "/").replace("_DOT_", "."), data)
    return buf.getvalue()


class Reply:
    def __init__(self, url, body, status=200, headers=None):
        self.url, self.body, self.status_code = url, body, status
        self.headers = {"Content-Length": str(len(body)), **(headers or {})}
        self.encoding = None

    text = property(lambda self: self.body.decode())

    def json(self):
        import json
        return json.loads(self.body)

    def iter_content(self, n):
        yield self.body

    def close(self):
        pass

    def __enter__(self):
        return self

    def __exit__(self, *a):
        pass


@pytest.fixture
def web(monkeypatch):
    """Dict of url -> bytes standing in for the internet; `hits` records requests."""
    pages, hits = {}, []

    def fake_open(self, url, headers=None, throttle=True):
        self.check()
        hits.append(url)
        if url not in pages:
            raise DownloadError(f"HTTP 404 for {url}")
        if headers and headers.get("If-None-Match") == '"1"':
            return Reply(url, b"", 304)
        return Reply(url, pages[url], headers={"ETag": '"1"'})

    monkeypatch.setattr(Http, "open", fake_open)
    pages["hits"] = hits
    return pages


@pytest.fixture
def opts(tmp_path):
    dcs, saved = tmp_path / "DCS World", tmp_path / "Saved Games" / "DCS"
    files = {
        dcs / "Mods/aircraft/F-16C/Doc/DCS F-16C Guide EN.pdf": PDF,
        dcs / "Mods/aircraft/F-16C/Doc/DCS F-16C Guide DE.pdf": PDF,
        dcs / "Mods/aircraft/F-16C/Cockpit/KNEEBOARD/1.png": PNG,
        dcs / "Mods/aircraft/Uh-1H/entry.lua": b"",
        dcs / "Mods/aircraft/A-4E-C/Doc/A-4E Guide.pdf": PDF,
        dcs / "Mods/aircraft/AircraftWeaponPack/entry.lua": b"",
        dcs / "Mods/terrains/Syria/Doc/Syria.pdf": PDF,
        dcs / "Doc/DCS User Manual EN.pdf": PDF,
        saved / "Kneeboard/F-16C_50/mine.png": PNG,
    }
    for path, data in files.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return Options(destination=str(tmp_path / "Library"), installs=[str(dcs)], saved_games=[str(saved)],
                   show_all=False, chuck=False, kb_userfiles=False, kb_github=False, manuals_online=False)


def run_find(opts, modules=None):
    logs = []
    modules = scanner.scan_modules(opts) if modules is None else modules
    return find(modules, opts, threading.Event(), logs.append, lambda *a: None), logs


def collect(opts, items):
    logs = []
    report = Collector(opts, threading.Event(), logs.append, lambda *a: None, lambda *a: None).run(items)
    return report, logs


def tree(opts):
    root = Path(opts.destination)
    return sorted(p.relative_to(root).as_posix() for p in root.rglob("*")
                  if p.is_file() and p.name not in ("index.html", ".manual-collector.json"))


@pytest.mark.parametrize("folder,name", [
    ("FA-18C", "F/A-18C Hornet"), ("FA-18C_hornet", "F/A-18C Hornet"), ("f-16cm", "F-16C Viper"),
    ("F14", "F-14 Tomcat"), ("A-10C_2", "A-10C Warthog"), ("Ka-50_3", "Ka-50 Black Shark"),
    ("Su-25T", "Su-25T Frogfoot"), ("Su-25", "Su-25 Frogfoot"), ("AV8BNA", "AV-8B Night Attack Harrier"),
    ("Mirage-F1", "Mirage F1"), ("M-2000C", "M-2000C Mirage"), ("Hawk", "Hawk T.1A"),
    ("NS430", "NS 430 Navigation System"), ("CombinedArms", "Combined Arms"), ("Supercarrier", "Supercarrier"),
])
def test_match_folder(folder, name):
    assert match_folder(folder).name == name


def test_catalog_aliases_are_unambiguous():
    for a in CATALOG:
        for alias in a.aliases + a.folders:
            assert [b.name for b in CATALOG if b.is_folder(alias)] == [a.name], alias


def test_mentioned():
    assert mentioned("FA18C Checklists v2") == {"F/A-18C Hornet"}
    assert mentioned("Su-25T guide") == {"Su-25T Frogfoot"}
    assert mentioned("AIM-120 for the F-15E") == {"F-15E Strike Eagle"}
    assert mentioned("generic checklist") == set()


def test_language():
    assert language_of("DCS F-16C Guide EN.pdf") == "EN"
    assert language_of("Manual_German.pdf") == "DE"
    assert language_of("How it works.pdf") == ""


def test_scan(opts):
    names = [m.name for m in scanner.scan_modules(opts)]
    assert names == ["A-4E-C", "F-16C Viper", "UH-1H Huey"]
    opts.show_all = True
    modules = scanner.scan_modules(opts)
    assert len(modules) == len(CATALOG) + 1
    assert sum(m.installed for m in modules) == 3


def test_steam_libraries(tmp_path):
    (tmp_path / "steamapps").mkdir()
    (tmp_path / "steamapps/libraryfolders.vdf").write_text('"0" { "path"  "D:\\\\Steam" }')
    assert str(scanner.steam_libraries(tmp_path)[1]) == "D:\\Steam"


def test_local_collection_both_layouts(opts, tmp_path):
    items, _ = run_find(opts)
    report, _ = collect(opts, items)
    assert not report.failed
    assert tree(opts) == [
        "A-4E-C/Official Manuals/A-4E Guide.pdf",
        "F-16C Viper/Kneeboards/Module kneeboards - F-16C - Cockpit/1.png",
        "F-16C Viper/Kneeboards/My kneeboards - DCS - F-16C_50/mine.png",
        "F-16C Viper/Official Manuals/DCS F-16C Guide EN.pdf",
        "_General DCS/Official Manuals/DCS User Manual EN.pdf",
        "_General DCS/Official Manuals/Terrains/Syria/Syria.pdf",
    ]
    assert "DCS F-16C Guide EN.pdf" in (Path(opts.destination) / "index.html").read_text("utf-8")
    again, _ = collect(opts, items)
    assert (again.new, again.unchanged) == (0, len(items))
    opts.layout, opts.destination = "type", str(tmp_path / "Other")
    collect(opts, items)
    assert "Official Manuals/F-16C Viper/DCS F-16C Guide EN.pdf" in tree(opts)


def test_archive_keeps_old_version(opts):
    items, _ = run_find(opts, [m for m in scanner.scan_modules(opts) if m.name == "A-4E-C"])
    collect(opts, items)
    Path(items[-1].files[0].src).write_bytes(PDF + b" newer")
    opts.existing = "archive"
    collect(opts, items)
    names = [n for n in tree(opts) if n.startswith("A-4E-C")]
    assert len(names) == 2 and any("(old " in n for n in names)


def test_chuck(opts, web):
    opts.chuck = True
    page = "https://chucksguides.com/aircraft/dcs/uh-1h/"
    pdf = "https://assets.chucksguides.com/pdf/DCS%20UH-1H%20Guide.pdf"
    web[online.CHUCK_HOME] = b'<a href="/aircraft/dcs/uh-1h/"><img>UH-1H</a><a href="/aircraft/bms/f-16/">x</a>'
    web[page] = f'<a href="{pdf}">PDF</a>'.encode()
    web[pdf] = PDF
    items, _ = run_find(opts, [Module("UH-1H Huey")])
    report, _ = collect(opts, items)
    assert report.new == 3 and not report.failed
    assert "UH-1H Huey/Chuck's Guides/DCS UH-1H Guide.pdf" in tree(opts)
    again, _ = collect(opts, items)
    assert again.new == 0


def test_official_manual_for_module_not_installed(opts, web):
    opts.manuals_online = True
    base = online.DOCS_SITES["EN"]
    card = '<h3>{}</h3><img><a href="/upload/iblock/1/{}" class="btn">Download</a>'
    web[f"{base}?PAGEN_1=1"] = web[f"{base}?PAGEN_1=2"] = "".join((
        card.format("DCS: UH-1H Huey Flight Manual", "DCS UH-1H Flight Manual_EN.pdf"),
        card.format("DCS: UH-1H Flughandbuch", "DCS-UH-1H_Flight_Manual_DE.pdf"),
        card.format("DCS: F-16C Viper", "DCS F-16C EN.pdf"),
        card.format("DCS World Controller Walk Through", "DCS Controllers EN.pdf"))).encode()
    web["https://www.digitalcombatsimulator.com/upload/iblock/1/DCS UH-1H Flight Manual_EN.pdf"] = PDF
    items, _ = run_find(opts, [Module("UH-1H Huey")] + [m for m in scanner.scan_modules(opts) if "16" in m.name])
    online_items = [i for i in items if i.online]
    # The F-16C manual and general documents are on disk already; German is not chosen.
    assert [i.title for i in online_items] == ["DCS: UH-1H Huey Flight Manual [EN]"]
    report, _ = collect(opts, online_items)
    assert not report.failed
    assert tree(opts) == ["UH-1H Huey/Official Manuals/DCS UH-1H Flight Manual_EN.pdf"]
    opts.installs, opts.saved_games = [], []
    items, _ = run_find(opts, [Module("UH-1H Huey")])
    assert sorted(i.module for i in items) == ["UH-1H Huey", "_General DCS"]


def test_userfiles_when_site_ignores_the_filter(opts, web):
    web[online.filter_url("la-7", "downloads", 1)] = b"""<a href="/en/files/1/">F-16C kneeboard</a>
      <a href="/en/files/2/">AH-64D kneeboard</a><a href="/en/files/3/">Nice kneeboard</a><a href="/en/files/4/">La-7 kneeboard</a>
      <a href="/en/files/5/">Su-27 guide</a>"""
    assert [i.title for i in online.userfile_kneeboards(Http(), "La-7", opts, print)] == ["La-7 kneeboard"]


def test_userfiles(opts, web):
    opts.kb_userfiles, opts.general_docs, opts.kb_max = True, False, 2
    unit = "uh-1h"
    web[online.filter_url(unit, "downloads", 1)] = b"""
      <a href="/en/files/1/">UH-1H checklist</a><a href="/en/files/1/">Detail</a>
      <a href="/en/files/2/">Huey Kneeboard: day/night</a>
      <a href="/en/files/3/">F-16C Kneeboard</a><a href="/en/files/4/">Paint kit</a>"""
    items, _ = run_find(opts, [Module("UH-1H Huey")])
    assert [i.title for i in items] == ["Huey Kneeboard: day/night", "UH-1H checklist"]
    web["https://www.digitalcombatsimulator.com/en/files/2/"] = b'<a href="/upload/a/kb.zip">Download</a>'
    web["https://www.digitalcombatsimulator.com/upload/a/kb.zip"] = zipped(
        UH__1_DOT_png=PNG, evil_DOT_exe=b"MZ")
    report, _ = collect(opts, items)
    assert (report.new, len(report.failed)) == (1, 1)
    assert tree(opts) == [
        "UH-1H Huey/Kneeboards/Huey Kneeboard- day-night (2)/UH/1.png",
        "UH-1H Huey/Kneeboards/UH-1H checklist (1)/Open download page.url",
    ]


def test_external_link_obeys_option(web):
    page = "https://www.digitalcombatsimulator.com/en/files/9/"
    web[page] = b'<a href="https://dimon.example/kb.zip">zip</a>'
    assert online.resolve_download(Http(), page, True) == "https://dimon.example/kb.zip"
    with pytest.raises(DownloadError):
        online.resolve_download(Http(), page, False)


def test_github(opts, web):
    import json
    web[f"{online.GITHUB_API}/search/repositories?q=dcs+kneeboards&sort=stars&per_page=15"] = json.dumps(
        {"items": [{"full_name": "a/b", "default_branch": "main"}]}).encode()
    web[f"{online.GITHUB_API}/repos/a/b/git/trees/main?recursive=1"] = json.dumps({"tree": [
        {"type": "blob", "path": "KB/UH-1H/IMAGES/p 1#.png", "size": 5},
        {"type": "blob", "path": "KB/F-16C_50/1.png", "size": 5},
        {"type": "blob", "path": "src/main.py", "size": 5}]}).encode()
    items = online.github_kneeboards(Http(), ["UH-1H Huey"], opts, print)
    assert len(items) == 1 and items[0].files[0].rel == "IMAGES/p 1#.png"
    assert items[0].files[0].src.endswith("/a/b/main/KB/UH-1H/IMAGES/p%201%23.png")


def test_login_page_is_not_saved_as_pdf(opts, web):
    web["https://x/a.pdf"] = b"<!DOCTYPE html><p>Log in"
    report, _ = collect(opts, [Item("M", CHUCK, "a", "x", [FileRef("https://x/a.pdf", "a.pdf")])])
    assert len(report.failed) == 1 and tree(opts) == []


def test_zip_cannot_escape(opts, web):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("../../../../evil.png", PNG)
    web["https://x/k.zip"] = buf.getvalue()
    collect(opts, [Item("M", KNEEBOARD, "k", "x", [FileRef("https://x/k.zip", "k.zip")], pack="k")])
    assert tree(opts) == ["M/Kneeboards/k/evil.png"]


def test_names():
    assert safe_name('F/A-18: "x"?.pdf') == "F-A-18- -x--.pdf"
    assert safe_name("CON.pdf") == "_CON.pdf"
    assert safe_name("v1. My pack name") == "v1. My pack name"
    assert len(safe_name("a" * 300 + ".pdf")) <= 90
    assert safe_rel("../../C:/x.png").as_posix() == "C-/x.png"


def test_destination_checks(opts):
    for bad in ("", "relative/path", opts.installs[0] + "/Library"):
        opts.destination = bad
        with pytest.raises(ValueError):
            check_destination(opts)


def test_external_unpacker(opts, web, monkeypatch, tmp_path):
    """A stand-in for 7-Zip that unpacks one page and one program."""
    script = tmp_path / "fake.py"
    script.write_text("import sys, pathlib\np = pathlib.Path(sys.argv[2]) / 'UH-1H'\np.mkdir()\n"
                      "(p / '1.png').write_bytes(b'x')\n(p / 'bad.exe').write_bytes(b'x')\n")
    monkeypatch.setattr(collector, "unpack_commands",
                        lambda: [["no-such-program"], [sys.executable, str(script), "{archive}", "{folder}"]])
    web["https://x/k.rar"] = b"Rar!"
    item = Item("M", KNEEBOARD, "k", "x", [FileRef("https://x/k.rar", "k.rar")], pack="k")
    collect(opts, [item])
    assert tree(opts) == ["M/Kneeboards/k/UH-1H/1.png"]
    assert collect(opts, [item])[0].unchanged == 1


def test_tech_modules(opts, web):
    tech = Path(opts.installs[0]) / "Mods/tech"
    for name in ("Supercarrier/Doc/Operations Guide EN.pdf", "Other Pack/Doc/Other.pdf"):
        (tech / name).parent.mkdir(parents=True)
        (tech / name).write_bytes(PDF)
    modules = scanner.scan_modules(opts)
    assert modules[-1].name == "Supercarrier" and modules[-1].installed
    collect(opts, run_find(opts, modules)[0])
    assert "Supercarrier/Official Manuals/Operations Guide EN.pdf" in tree(opts)
    assert "_General DCS/Official Manuals/Tech/Other Pack/Other.pdf" in tree(opts)
    assert not [f for f in tree(opts) if f.startswith("_General") and "Operations" in f]


def test_tech_manuals_online(web):
    page = "https://www.digitalcombatsimulator.com/en/downloads/documentation/?PAGEN_1="
    listed = '<h3>DCS: NS 430 Manual</h3><a href="/upload/DCS NS 430 Manual EN.pdf">Download</a>'
    web[page + "1"] = web[page + "2"] = listed.encode()
    found = {i.module: i for i in online.official_index(Http(threading.Event()), ["EN"])}
    assert set(found) == {"NS 430 Navigation System", "Combined Arms"}
    assert found["Combined Arms"].files[0].rel == "Combined Arms Manual EN.pdf"
    web[page + "1"] = web[page + "2"] = (
        listed + '<h3>DCS: Combined Arms Manual</h3><a href="/upload/CA EN.pdf">Download</a>').encode()
    found = [i for i in online.official_index(Http(threading.Event()), ["EN"]) if i.module == "Combined Arms"]
    assert [i.source for i in found] == ["DCS website"]


@pytest.mark.parametrize("before,after,same", [
    ({"ETag": "a", "Content-Length": "5"}, {"ETag": "a", "Content-Length": "5"}, True),
    ({"ETag": "a", "Content-Length": "5"}, {"ETag": "b", "Content-Length": "5"}, False),
    ({"Last-Modified": "x"}, {"Last-Modified": "x"}, True),
    ({"Last-Modified": "x", "Content-Length": "5"}, {"Last-Modified": "y", "Content-Length": "5"}, False),
    ({"Content-Length": "5"}, {"Content-Length": "5"}, True),
    ({"Content-Length": "5"}, {"Content-Length": "6"}, False),
    ({}, {}, False),
])
def test_server_that_ignores_conditions(before, after, same):
    known = {"url": "u", "etag": before.get("ETag"), "modified": before.get("Last-Modified"),
             "length": before.get("Content-Length")}
    reply = type("R", (), {"status_code": 200, "headers": after})
    assert Collector._unchanged(reply, known, "u") is same
    assert not Collector._unchanged(reply, known, "other")
