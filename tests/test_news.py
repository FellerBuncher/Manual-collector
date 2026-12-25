import json
import threading
import time

import pytest
from test_collector import PDF, web  # noqa: F401  (fixture)

from manual_collector import collector, webapp
from manual_collector.models import Options
from manual_collector.net import DownloadError
from manual_collector.news import News
from manual_collector.online import CHUCK_HOME

SITE = "https://chucksguides.com"
VIPER = "F-16C Viper"


@pytest.fixture
def world(web, tmp_path, monkeypatch):
    """A Chuck's Guides site with one guide, collected into a library."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "cfg"))
    monkeypatch.setenv("APPDATA", str(tmp_path / "cfg"))
    opts = Options(destination=str(tmp_path / "Library"), manuals=False, manuals_online=False, general_docs=False,
                   kb_userfiles=False, kb_github=False, kb_local=False)

    def publish(slug, *pdfs):
        web.setdefault("slugs", set()).add(slug)
        web[CHUCK_HOME] = "".join(f'<a href="{SITE}/aircraft/dcs/{s}/">x</a>' for s in web["slugs"]).encode()
        web[f"{SITE}/aircraft/dcs/{slug}/"] = "".join(f'<a href="{SITE}/{p}">x</a>' for p in pdfs).encode()
        for p in pdfs:
            web[f"{SITE}/{p}"] = PDF

    def check():
        news = News(opts.destination)
        return news.check([webapp.Module(VIPER)], opts, threading.Event(), lambda t: None, lambda *a: None), \
            [(e.state, e.item.title, e.other) for e in news.entries]

    def collect(items=None):
        items = items or collector.find([webapp.Module(VIPER)], opts, threading.Event(), lambda t: None, lambda *a: None)
        report = collector.Collector(opts, threading.Event(), lambda t: None, lambda *a: None, lambda *a: None).run(items)
        News(opts.destination).settle(report.done)

    def change(pdf):  # the fake site answers 304 to its one ETag, so forget it in the manifest
        path = tmp_path / "Library" / collector.MANIFEST
        data = json.loads(path.read_text())
        for key, value in data.items():
            if key.startswith(f"{SITE}/{pdf}|"):
                value["etag"] = '"0"'
        path.write_text(json.dumps(data))

    publish("f-16c", "2024/Viper.pdf")
    collect()
    world = type("World", (), {})()
    world.opts, world.web, world.publish, world.check = opts, web, publish, check
    world.collect, world.change = collect, change
    return world


def test_first_check_reports_only_updates(world):
    world.publish("f-16c", "2024/Viper.pdf", "2024/Extra.pdf")
    text, entries = world.check()
    assert entries == [] and "First check" in text
    assert "No new" in world.check()[0]
    world.change("2024/Viper.pdf")
    assert world.check()[1] == [("Updated", "Viper", False)]


def test_new_guide_stays_until_collected(world):
    world.check()
    world.publish("f-16c", "2024/Viper.pdf", "2025/Weapons.pdf")
    assert world.check() == ("Found 1 new manual.", [("New", "Weapons", False)])
    assert world.check()[1] == [("New", "Weapons", False)]
    world.collect()
    assert News(world.opts.destination).entries == [] and world.check()[1] == []


def test_new_edition_at_another_address_is_an_update(world):
    world.check()
    world.publish("f-16c", "2025/Viper.pdf")
    for _ in range(2):
        assert world.check()[1] == [("Updated", "Viper", False)]


def test_deleted_and_dismissed_manuals_are_not_announced_again(world, tmp_path):
    world.check()
    world.change("2024/Viper.pdf")
    world.check()
    News(world.opts.destination).dismiss()
    assert world.check()[1] == []
    next((tmp_path / "Library").rglob("Viper.pdf")).unlink()
    assert world.check()[1] == []


def test_guide_for_another_aircraft(world):
    world.check()
    world.publish("f6f")
    assert world.check()[1] == []  # a page without a guide
    world.publish("f6f", "2026/Hellcat.pdf")
    assert world.check()[1] == [("New", "Hellcat", True)]
    assert world.check()[1] == [("New", "Hellcat", True)]


def test_sources_out_of_reach_change_nothing(world):
    world.check()
    home = world.web.pop(CHUCK_HOME)
    before = News(world.opts.destination).last
    world.web.pop(f"{SITE}/2024/Viper.pdf")
    try:
        world.check()
    except DownloadError:
        assert News(world.opts.destination).last == before
    world.web[CHUCK_HOME], world.web[f"{SITE}/2024/Viper.pdf"] = home, PDF
    assert world.check()[1] == []


def test_due_once_a_day(world, tmp_path):
    news = News(world.opts.destination)
    assert news.due(world.opts)
    world.check()
    news = News(world.opts.destination)
    assert not news.due(world.opts)
    news.last -= 86400
    assert news.due(world.opts)
    world.opts.check_manuals = "weekly"
    assert not news.due(world.opts)
    world.opts.check_manuals = "never"
    news.last = 0
    assert not news.due(world.opts)
    world.opts.check_manuals = "daily"
    news.last = time.time() + 1e6  # the clock was wrong once
    assert news.due(world.opts)
    assert not News(str(tmp_path / "empty")).due(world.opts)


def test_tablet_shows_and_downloads_news(world, tmp_path):
    app = webapp.App(world.opts.destination, str(tmp_path))
    app.opts.general_docs = app.opts.manuals_online = False

    def wait():
        while app.busy:
            time.sleep(0.01)

    assert app.check({"auto": True})["started"]
    wait()
    assert app.check({"auto": True}) == {"started": False}
    world.publish("f-16c", "2024/Viper.pdf", "2025/Weapons.pdf")
    world.publish("f6f", "2026/Hellcat.pdf")
    assert app.check({"auto": False})["started"]
    wait()
    news = app.state({})["news"]
    assert (news["text"], news["ready"], news["size"]) == ("2 new manuals", 1, len(PDF))
    app.show_news({})
    state = app.state({"version": -1})
    assert [(i["title"], i["off"]) for i in state["items"]] == [("Weapons", False), ("Hellcat", True)]
    app.collect({"ids": [0]})
    wait()
    assert app.state({})["news"]["lines"] == ["New: F6F Hellcat, Hellcat"]
    app.dismiss({})
    assert app.state({})["news"]["text"] == ""
