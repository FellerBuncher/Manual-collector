from manual_collector import library
from manual_collector.library import ReadingState, list_documents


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
