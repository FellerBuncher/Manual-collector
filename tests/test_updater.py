import hashlib
import json

import pytest
from test_collector import web  # noqa: F401  (fixture)

from manual_collector import updater
from manual_collector.net import DownloadError, Http

BODY = b"new program"


def release(web, tag="v99.0.0", sha=hashlib.sha256(BODY).hexdigest()):
    web[updater.LATEST] = json.dumps({"tag_name": tag, "html_url": "https://x/r", "assets": [
        {"name": "DCS-Manuals.apk", "browser_download_url": "https://x/a.apk", "digest": "sha256:" + sha, "size": 11},
        {"name": "DCS-Manual-Collector.exe", "browser_download_url": "https://x/a.exe"}]}).encode()
    web["https://x/a.apk"] = BODY


def test_newer_release_is_downloaded(web, tmp_path):
    release(web)
    update = updater.check(Http(), "DCS-Manuals.apk")
    assert update.version == "99.0.0"
    assert updater.download(Http(), update, tmp_path / "u").read_bytes() == BODY
    assert updater.check(Http(), "DCS-Manual-Collector.exe") is None  # no published checksum
    assert updater.check(Http(), "DCS-Manuals-32bit.apk") is None


@pytest.mark.parametrize("tag", ["v0.0.1", "v" + updater.__version__, "nightly"])
def test_other_releases_are_ignored(web, tag):
    release(web, tag)
    assert updater.check(Http(), "DCS-Manuals.apk") is None


def test_altered_download_is_refused(web, tmp_path):
    release(web, sha="0" * 64)
    with pytest.raises(DownloadError):
        updater.download(Http(), updater.check(Http(), "DCS-Manuals.apk"), tmp_path / "u")
    assert not (tmp_path / "u").exists()


def test_swap_restores_the_old_program_on_failure(tmp_path):
    exe, new = tmp_path / "t.exe", tmp_path / "t.exe.new"
    exe.write_text("old")
    with pytest.raises(OSError):
        updater.swap(exe, new)
    assert exe.read_text() == "old"
    new.write_text("new")
    updater.swap(exe, new)
    assert (exe.read_text(), (tmp_path / "t.exe.old").read_text()) == ("new", "old")
