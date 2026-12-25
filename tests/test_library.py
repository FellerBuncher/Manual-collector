from manual_collector import library
from manual_collector.library import ReadingState, delete_documents, list_documents


def make(root, *names):
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"%PDF")


def test_documents_in_both_layouts(tmp_path):
    make(tmp_path, "UH-1H/Chuck's Guides/a.pdf", "Official Manuals/F-16C/x/b.pdf", "own.pdf", "My/c.pdf",
         "UH-1H/Kneeboards/pack/1.png", "UH-1H/Kneeboards/pack/2.pdf", ".hidden/d.pdf", "readme.txt")
    docs = {(d.group, d.kind, d.title) for d in list_documents(tmp_path)}
    assert docs == {("UH-1H", "Chuck's Guides", "a.pdf"), ("F-16C", "Official Manuals", "x / b.pdf"),
                    ("Other documents", "", "own.pdf"), ("My", "", "c.pdf"),
                    ("UH-1H", "Kneeboards", "pack / 1.png"), ("UH-1H", "Kneeboards", "pack / 2.pdf")}
    assert len(list_documents(tmp_path, kneeboards=False)) == 4


def test_state_survives_restart_and_is_global(tmp_path, monkeypatch):
    monkeypatch.setattr(library.time, "time", lambda: 1000.0)  # a clock that does not move
    make(tmp_path, "a.pdf", "b.pdf")
    state = ReadingState(tmp_path)
    state.set_position("a.pdf", 5, 0.25, 20)
    state.set_position("b.pdf", 1, 0, 3)
    state.add_bookmark("a.pdf", 5, 0.25, "Radar")
    state.add_bookmark("b.pdf", 1, 0, " ")
    again = ReadingState(tmp_path)
    assert (again.positions["a.pdf"]["page"], again.positions["a.pdf"]["offset"]) == (5, 0.25)
    assert [(b["file"], b["name"]) for b in again.bookmarks] == [("a.pdf", "Radar"), ("b.pdf", "Page 2")]
    assert again.recent() == ["b.pdf", "a.pdf"]
    (tmp_path / "b.pdf").unlink()
    assert again.recent() == ["a.pdf"]


def test_damaged_state_is_kept_aside(tmp_path):
    (tmp_path / ".reading.json").write_text("{broken")
    assert ReadingState(tmp_path).bookmarks == []
    assert len(list(tmp_path.glob(".reading.damaged-*"))) == 1


def test_delete_documents_touches_nothing_else(tmp_path):
    root = tmp_path / "lib"
    for rel in ("A/M/one.pdf", "A/M/two.pdf", "A/notes.txt", "B/M/three.pdf"):
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text("x")
    (tmp_path / "outside.pdf").write_text("x")
    failed = delete_documents(root, ["A/M/one.pdf", "A/M/two.pdf", "B/M/three.pdf", "A/notes.txt", "../outside.pdf", "A"])
    assert set(failed) == {"A/notes.txt", "../outside.pdf", "A"}
    assert (tmp_path / "outside.pdf").exists() and (root / "A/notes.txt").exists()
    assert not (root / "A/M").exists() and not (root / "B").exists() and root.exists()


def test_failed_delete_is_reported(tmp_path):
    (tmp_path / "a.pdf").write_text("x")

    def refuse(path):
        raise OSError("in use")

    assert delete_documents(tmp_path, ["a.pdf"], refuse) == {"a.pdf": "in use"}
    assert (tmp_path / "a.pdf").exists()
