import time

import pytest
import requests

from manual_collector import webapp
from manual_collector.models import CHUCK, FileRef, Item


REL = "UH-1H Huey/Chuck's Guides/guide.pdf"


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    app = webapp.App(str(tmp_path / "Library"), str(tmp_path))
    base, token = webapp.serve(app).split("#")
    session = requests.Session()
    session.trust_env = False

    def call(name, body=None, tok=token):
        r = session.request("POST" if body is not None else "GET", f"{base}api/{name}", json=body,
                            headers={"X-Token": tok}, timeout=10)
        return r.status_code, r.json()

    call.session, call.url = session, base
    call.app, call.page = app, lambda: session.get(base, timeout=10).text
    return call


def wait(app):
    for _ in range(100):
        if not app.busy:
            return
        time.sleep(0.02)
    raise AssertionError("still busy")


def test_token_is_required(client):
    assert "DCS Manual Collector" in client.page()
    assert client("init", tok="wrong")[0] == 403
    assert client("init")[0] == 200
    assert client("add_log")[0] == 404


def test_find_and_collect(client, tmp_path, monkeypatch):
    source = tmp_path / "guide.pdf"
    source.write_bytes(b"%PDF")
    item = Item("UH-1H Huey", CHUCK, "Guide", "x", [FileRef(str(source), "guide.pdf", 4)])
    seen = []
    monkeypatch.setattr(webapp, "find", lambda modules, *a: seen.extend(m.name for m in modules) or [item])
    assert client("find", {"options": {"selected": []}})[0] == 400
    assert client("find", {"options": {"selected": ["UH-1H Huey", "nonsense"], "kb_max": "bad"}})[0] == 200
    wait(client.app)
    assert seen == ["UH-1H Huey"] and client.app.opts.kb_max == 5
    assert client("state")[1]["items"][0]["title"] == "Guide"
    assert client("collect", {"ids": [7]})[0] == 400
    assert client("collect", {"ids": [0]})[0] == 200
    wait(client.app)
    state = client("state")[1]
    assert state["status"] == {"0": "Done"} and state["summary"].startswith("1 collected")
    assert [f["rel"] for f in client("library")[1]["files"]] == [REL]
    assert not (client.app.opts.kb_userfiles or client.app.opts.kb_github)


def test_folder_picker_survives_missing_folder(client, tmp_path):
    assert client(f"dirs?path={tmp_path}/no/such")[1]["path"] == str(tmp_path)


def test_reading_and_ranges(client, tmp_path):
    path = tmp_path / "Library" / REL
    path.parent.mkdir(parents=True)
    path.write_bytes(b"%PDF0123456789")
    (tmp_path / "secret.pdf").write_bytes(b"%PDF")
    base = client.url
    get = lambda rel, tok=client.app.token, **h: client.session.get(
        f"{base}doc", params={"file": rel}, headers={"X-Token": tok, **h}, timeout=10)
    part = get(REL, Range="bytes=4-6")
    assert (part.status_code, part.content) == (206, b"012")
    assert part.headers["Content-Range"] == "bytes 4-6/14"
    assert get(REL).content == path.read_bytes()
    assert get(REL, tok="bad").status_code == 403
    assert get("../secret.pdf").status_code == 404
    assert client("position", {"file": REL, "page": 3, "offset": 0.5, "pages": 10})[0] == 200
    assert client("position", {"file": REL, "page": "x", "offset": 0, "pages": 10})[0] == 400
    assert client("position", {"file": REL})[0] == 400
    mark = client("bookmark", {"file": REL, "page": 3, "offset": 0.5, "name": "Radar"})[1]
    client("rename", {"id": mark["id"], "name": "Radar modes"})
    library = client("library")[1]
    assert library["recent"] == [REL] and library["files"][0]["progress"] == "Page 4 of 10 (40%)"
    assert library["bookmarks"][0]["name"] == "Radar modes"
    client("unmark", {"id": mark["id"]})
    assert client("library")[1]["bookmarks"] == []
    assert "javascript" in client.session.get(f"{base}pdfjs/pdf.min.mjs", timeout=10).headers["Content-Type"]
    assert client.session.get(f"{base}pdfjs/none.mjs", timeout=10).status_code == 404


@pytest.fixture
def tablet(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    internal, card = tmp_path / "internal", tmp_path / "card"
    card.mkdir()

    def start(cards=True, access=True):
        return webapp.App(str(internal / webapp.LIBRARY), str(internal), [str(card)] if cards else [], access)

    return start, internal / webapp.LIBRARY, card / webapp.LIBRARY


def test_sd_card_is_the_default(tablet):
    start, _internal, card = tablet
    app = start(access=False)
    assert app.opts.destination == str(card)
    assert [name for name, _ in app.dirs({})["places"]] == ["Tablet", "SD card"]


def test_card_inserted_later_is_used_once(tablet):
    start, internal, card = tablet
    start(cards=False).options({})
    assert start(access=False).opts.destination == str(internal)  # cannot tell yet whether it is empty
    assert start().opts.destination == str(card)
    start().options({"options": {"destination": str(internal)}})
    assert start().opts.destination == str(internal)  # the user's own choice stays


def test_library_on_the_tablet_is_kept(tablet):
    start, internal, _card = tablet
    start(cards=False).options({})
    (internal / "A").mkdir(parents=True)
    (internal / "A" / "a.pdf").write_bytes(b"%PDF")
    assert start().opts.destination == str(internal)


def test_removed_card_does_not_cost_bookmarks(tablet, monkeypatch):
    start, _internal, card = tablet
    app = start()
    card.mkdir(parents=True)
    (card / "a.pdf").write_bytes(b"%PDF")
    app.bookmark({"file": "a.pdf", "page": 1, "offset": 0, "name": "one"})
    card.rename(card.with_name("away"))
    monkeypatch.setattr(webapp.App, "card_missing", lambda self: not card.exists())
    app = start()
    assert app.library({})["cardMissing"] and app.library({})["bookmarks"] == []
    with pytest.raises(ValueError, match="SD card"):
        app.collect({})
    card.with_name("away").rename(card)
    app.bookmark({"file": "a.pdf", "page": 2, "offset": 0, "name": "two"})
    assert [b["name"] for b in start().library({})["bookmarks"]] == ["one", "two"]


def test_missing_card_is_recognised(tablet):
    app = tablet[0]()
    app.opts.destination = "/storage/0000-FFFF/Documents/DCS Library"
    assert app.card_missing()
    app.opts.destination = "/storage/emulated/0/Documents/DCS Library"
    assert not app.card_missing()


def test_delete(client, tmp_path):
    library = tmp_path / "Library"
    for rel in (REL, "UH-1H Huey/Official Manuals/m.pdf", "F-5E/a.pdf"):
        (library / rel).parent.mkdir(parents=True, exist_ok=True)
        (library / rel).write_bytes(b"%PDF")
    client("bookmark", {"file": REL, "page": 1, "offset": 0, "name": "start"})
    client.app.busy = "collect"
    assert client("delete", {"files": [REL]})[0] == 400 and (library / REL).exists()
    client.app.busy = "check"
    assert client("delete", {"files": "x"})[0] == 400
    assert client("delete", {"files": [REL]})[1] == {"deleted": 1, "failed": {}}
    reply = client("library")[1]
    assert [f["rel"] for f in reply["files"]] == ["F-5E/a.pdf", "UH-1H Huey/Official Manuals/m.pdf"]
    assert reply["files"][0]["size"] == 4 and reply["bookmarks"] == []
    (library / REL).parent.mkdir()
    (library / REL).write_bytes(b"%PDF")
    assert len(client("library")[1]["bookmarks"]) == 1
