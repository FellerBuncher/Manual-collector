"""PySide6 user interface."""

from __future__ import annotations

import sys
import tempfile
import threading
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path

import requests
from PySide6.QtCore import QFile, QObject, QSize, Qt, QThread, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices, QIcon, QKeySequence, QPalette, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView, QApplication, QButtonGroup, QCheckBox, QComboBox, QFileDialog, QFrame,
    QGridLayout, QGroupBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QListWidget, QMainWindow,
    QMessageBox, QPlainTextEdit, QProgressBar, QPushButton, QScrollArea, QSpinBox, QStackedWidget,
    QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget,
)

from . import __version__, scanner, updater
from .catalog import BY_NAME, LANGUAGES
from .collector import Collector, check_destination, find, item_dir, refresh_index
from .library import ReadingState, delete_documents, list_documents, progress_text
from .models import KIND_LABEL, Cancelled, Item, Module, Options
from .net import Http
from .news import News, library_aircraft
from .reader import PdfDocument, ReaderPage

ROLE = Qt.ItemDataRole.UserRole
ASSETS = (Path(__file__).parent / "assets").as_posix()
LIBRARY, BOOKMARKS, MODULES, OPTIONS, RESULTS, LOG, READER = range(7)
CHECKED, UNCHECKED = Qt.CheckState.Checked, Qt.CheckState.Unchecked

THEMES = {
    "dark": dict(bg="#14181d", panel="#1c2229", field="#11151a", line="#323b46", text="#e4e9ee",
                 dim="#98a4b1", accent="#f0a830", on="#1a1204", hover="#28313b"),
    "light": dict(bg="#f2f4f6", panel="#ffffff", field="#ffffff", line="#c6ced6", text="#1b2229",
                  dim="#586572", accent="#a65f00", on="#ffffff", hover="#e5eaef"),
}
QSS = """
* {{ color: {text}; font-size: 10pt; }}
QMainWindow, QDialog, QMessageBox, QStackedWidget, QScrollArea, #page {{ background: {bg}; }}
QScrollArea {{ border: none; }}
#side, #bar {{ background: {panel}; }}
#side {{ border-right: 1px solid {line}; }}
#bar {{ border-top: 1px solid {line}; }}
#brand {{ font-size: 15pt; font-weight: 700; }}
#title {{ font-size: 16pt; font-weight: 600; }}
#heading {{ font-weight: 600; }}
#dim {{ color: {dim}; }}
QPushButton {{ background: {panel}; border: 1px solid {line}; border-radius: 5px; padding: 6px 14px; }}
QPushButton:hover {{ background: {hover}; }}
QPushButton:focus, QCheckBox:focus {{ border: 1px solid {accent}; }}
QPushButton:disabled {{ color: {dim}; }}
#primary {{ background: {accent}; color: {on}; border-color: {accent}; font-weight: 600; }}
#primary:disabled {{ background: {hover}; color: {dim}; border-color: {line}; }}
#nav {{ text-align: left; border: none; padding: 10px 14px; }}
#nav:checked {{ background: {hover}; color: {accent}; font-weight: 600; }}
QGroupBox {{ background: {panel}; border: 1px solid {line}; border-radius: 6px; margin-top: 22px; padding: 10px; }}
QGroupBox::title {{ subcontrol-origin: margin; left: 2px; padding: 2px 0; font-weight: 600; }}
QCheckBox {{ border: 1px solid transparent; padding: 2px; }}
QCheckBox::indicator, QTreeWidget::indicator {{ width: 14px; height: 14px; border: 1px solid {dim};
  border-radius: 3px; background: {field}; }}
QCheckBox::indicator:checked, QTreeWidget::indicator:checked {{
  background: {accent}; border-color: {accent}; image: url("{assets}/check-{key}.png"); }}
QTreeWidget::indicator:indeterminate {{ border-color: {accent}; image: url("{assets}/part-{key}.png"); }}
QCheckBox::indicator:disabled {{ border-color: {line}; background: {panel}; image: none; }}
QCheckBox:disabled, QLabel:disabled {{ color: {dim}; }}
QTabWidget::pane {{ border: none; }}
QLineEdit, QListWidget, QTreeView, QPlainTextEdit {{
  background: {field}; border: 1px solid {line}; border-radius: 5px; padding: 4px;
  selection-background-color: {hover}; selection-color: {text}; }}
QLineEdit:focus, QTreeWidget:focus, QListWidget:focus {{ border-color: {accent}; }}
QHeaderView::section {{ background: {panel}; border: none; border-bottom: 1px solid {line}; padding: 6px; }}
QTreeWidget::item {{ padding: 3px 0; }}
QTreeWidget::item:selected {{ background: {hover}; color: {text}; }}
QProgressBar {{ background: {field}; border: 1px solid {line}; border-radius: 5px; text-align: center; height: 18px; }}
QProgressBar::chunk {{ background: {line}; border-radius: 4px; }}
QToolTip {{ background: {panel}; color: {text}; border: 1px solid {line}; }}
"""


def human(size: int) -> str:
    if not size:
        return ""
    return f"{size / 1e6:.1f} MB" if size >= 1e5 else f"{max(1, size // 1000)} kB"


class Worker(QThread):
    """Runs one engine call in the background; signals carry its news to the window."""

    log = Signal(str)
    progress = Signal(int, int)
    status = Signal(object, str)
    result = Signal(object)
    failed = Signal(str)

    def __init__(self, job: Callable[["Worker"], object], parent: QObject):
        super().__init__(parent)
        self.job = job
        self.cancel = threading.Event()

    def run(self) -> None:
        try:
            self.result.emit(self.job(self))
        except Cancelled:
            self.failed.emit("")
        except Exception as exc:  # shown to the user; a crash here would only freeze the window
            self.failed.emit(str(exc) or type(exc).__name__)


def button(text: str, slot, tip: str = "", name: str = "") -> QPushButton:
    b = QPushButton(text)
    b.clicked.connect(lambda: slot())
    b.setToolTip(tip)
    if name:
        b.setObjectName(name)
    return b


def label(text: str, name: str = "", wrap: bool = False) -> QLabel:
    w = QLabel(text)
    w.setObjectName(name)
    w.setWordWrap(wrap)
    return w


def row(*widgets, stretch: int = -1) -> QHBoxLayout:
    box = QHBoxLayout()
    for i, w in enumerate(widgets):
        if w is None:
            box.addStretch(1)
        else:
            box.addWidget(w, 1 if i == stretch else 0)
    return box


class PathList(QGroupBox):
    """An editable list of folders."""

    changed = Signal()

    def __init__(self, title: str, paths: list[str], detect: Callable[[], list[Path]], check=None):
        super().__init__(title)
        self.detect_paths, self.check = detect, check
        self.list = QListWidget()
        self.list.setFixedHeight(76)
        self.list.addItems(paths)
        self.list.setAccessibleName(title)
        box = QHBoxLayout(self)
        box.addWidget(self.list, 1)
        side = QVBoxLayout()
        side.addWidget(button("Add...", self.add))
        side.addWidget(button("Remove", self.remove))
        side.addStretch(1)
        box.addLayout(side)

    def paths(self) -> list[str]:
        return [self.list.item(i).text() for i in range(self.list.count())]

    def add(self) -> None:
        path = QFileDialog.getExistingDirectory(self, self.title())
        if not path or path in self.paths():
            return
        problem = self.check(Path(path)) if self.check else ""
        if problem:
            QMessageBox.warning(self, "Folder not added", problem)
            return
        self.list.addItem(path)
        self.changed.emit()

    def remove(self) -> None:
        if self.list.currentRow() >= 0:
            self.list.takeItem(self.list.currentRow())
            self.changed.emit()

    def detect(self) -> None:
        self.list.addItems([str(p) for p in self.detect_paths() if str(p) not in self.paths()])


class MainWindow(QMainWindow):
    def __init__(self, opts: Options):
        super().__init__()
        self.opts = opts
        self.worker: Worker | None = None
        self.closing = False
        self.busy = False
        self.checking = False  # busy with a check for new manuals, which only reads
        self.auto_check = True  # until the user cancels one
        self.news = News(opts.destination)
        self.update: updater.Update | None = None
        self.update_worker: Worker | None = None
        self.rows: dict[int, QTreeWidgetItem] = {}
        self.setWindowTitle("DCS Manual Collector")
        self.resize(1120, 780)

        self.pages = QStackedWidget()
        side = QFrame(objectName="side")
        side.setFixedWidth(210)
        nav = QVBoxLayout(side)
        nav.setContentsMargins(10, 18, 10, 14)
        nav.addWidget(label("DCS Manual\nCollector", "brand"))
        nav.addSpacing(16)
        self.nav = QButtonGroup(self)
        for i, (name, page) in enumerate((
            ("Library", self._library_page()), ("Bookmarks", self._bookmarks_page()),
            ("1  Modules", self._modules_page()), ("2  Sources && options", self._options_page()),
            ("3  Results", self._results_page()), ("Activity log", self._log_page()),
        )):
            if i in (LIBRARY, MODULES):
                nav.addSpacing(12)
                nav.addWidget(label("READ" if i == LIBRARY else "COLLECT", "dim"))
            self.pages.addWidget(page)
            b = QPushButton(name, objectName="nav", checkable=True)
            b.clicked.connect(lambda _=False, i=i: self.show_page(i))
            self.nav.addButton(b, i)
            nav.addWidget(b)
        self.reader = ReaderPage()
        self.reader.closed.connect(lambda: self.show_page(LIBRARY))
        self.pages.addWidget(self.reader)
        nav.addStretch(1)
        self.theme = QComboBox()
        for text, key in (("Dark theme", "dark"), ("Light theme", "light")):
            self.theme.addItem(text, key)
        self.theme.setCurrentIndex(max(0, self.theme.findData(opts.theme)))
        self.theme.currentIndexChanged.connect(self.apply_theme)
        nav.addWidget(self.theme)
        self.update_button = button("Check for updates", self.update_clicked)
        nav.addWidget(self.update_button)
        nav.addWidget(label(f"Version {__version__}", "dim"))

        right = QVBoxLayout()
        right.setSpacing(0)
        right.addWidget(self.pages, 1)
        self.action_bar = self._action_bar()
        right.addWidget(self.action_bar)
        root = QWidget()
        outer = QHBoxLayout(root)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(side)
        outer.addLayout(right, 1)
        self.setCentralWidget(root)
        self.apply_theme()

        if not opts.installs:
            self.installs.detect()
        if not opts.saved_games:
            self.saved.detect()
        self.rescan()
        self._set_busy(False)
        self.dest.editingFinished.connect(self.load_library)
        self.load_library()
        self.show_page(LIBRARY if self.documents else MODULES)

    def show_page(self, index: int) -> None:
        if self.pages.currentIndex() == READER and index != READER:
            self.reader.save()
        if index in (LIBRARY, BOOKMARKS):
            self.load_library()
        self.pages.setCurrentIndex(index)
        self.nav.button(LIBRARY if index == READER else index).setChecked(True)
        self.action_bar.setVisible(index not in (BOOKMARKS, READER))

    # ---------------------------------------------------------------- reading

    def _library_page(self) -> QWidget:
        page, box = self._page("Library", "Double-click a document to read on where you left off.")
        self.news_box = QFrame(objectName="bar")
        news = QVBoxLayout(self.news_box)
        self.news_text, self.news_lines = label(""), label("", "dim", wrap=True)
        self.news_get = button("Download", self.download_news, name="primary")
        self.news_show = button("Show", self.show_news, "See the list first, and choose")
        self.news_dismiss = button("Dismiss", self.dismiss_news)
        news.addLayout(row(self.news_text, None, self.news_get, self.news_show, self.news_dismiss))
        news.addWidget(self.news_lines)
        box.addWidget(self.news_box)
        self.recent_box = QHBoxLayout()
        box.addLayout(self.recent_box)
        self.library_filter = QLineEdit(placeholderText="Filter documents", clearButtonEnabled=True)
        self.library_filter.textChanged.connect(self.filter_library)
        box.addWidget(self.library_filter)
        self.library_tree = self._tree(["Document", "Progress"], "Documents")
        self.library_tree.setColumnWidth(1, 200)
        self.library_tree.itemActivated.connect(self._open_row)
        box.addWidget(self.library_tree, 1)
        self.library_count = label("", "dim")
        self.delete_button = button("Delete...", self.delete_documents,
                                    "Delete the selected documents, or everything of a selected aircraft (Del)")
        self.check_button = button("Check for new manuals", self.check_manuals,
                                   "Look for new and updated manuals of your aircraft now")
        self.library_tree.itemSelectionChanged.connect(
            lambda: self.delete_button.setEnabled(bool(self.library_tree.selectedItems())))
        self.delete_button.setEnabled(False)
        QShortcut(QKeySequence.StandardKey.Delete, self.library_tree, self.delete_documents,
                  context=Qt.ShortcutContext.WidgetShortcut)
        box.addLayout(row(self.delete_button, self.library_count, None, self.check_button))
        self.documents: list = []
        self.reading: ReadingState | None = None
        return page

    def _bookmarks_page(self) -> QWidget:
        page, box = self._page("Bookmarks", "All bookmarks from all your manuals. Double-click one to go there.")
        self.mark_filter = QLineEdit(placeholderText="Filter bookmarks", clearButtonEnabled=True)
        self.mark_filter.textChanged.connect(self.show_bookmarks)
        box.addWidget(self.mark_filter)
        self.mark_tree = self._tree(["Bookmark", "Manual", "Page"], "Bookmarks")
        self.mark_tree.setRootIsDecorated(False)
        self.mark_tree.setColumnWidth(1, 340)
        self.mark_tree.setColumnWidth(2, 70)
        self.mark_tree.itemActivated.connect(lambda row, _c: self.open_bookmark(row.data(0, ROLE)))
        box.addWidget(self.mark_tree, 1)
        box.addLayout(row(button("Rename...", self.rename_bookmark), button("Delete", self.delete_bookmarks), None))
        return page

    def load_library(self) -> None:
        text = self.dest.text().strip()
        root = Path(text)
        usable = bool(text) and root.is_absolute() and root.is_dir()
        if self.reading is None or self.reading.root != root:
            self.reader.close_document()
            try:
                self.reading = ReadingState(root) if usable else None
            except OSError as exc:
                self.reading = None
                self.add_log(f"Reading positions could not be loaded: {exc}")
        self.documents = list_documents(root) if self.reading else []
        if self.news.library != text:
            self.news = News(text)
        self.show_library()
        self.show_bookmarks()
        self.draw_news()

    def show_library(self) -> None:
        positions = self.reading.positions if self.reading else {}
        while self.recent_box.count():
            old = self.recent_box.takeAt(0).widget()
            if old:
                old.deleteLater()
        recent = self.reading.recent(3) if self.reading else []
        if recent:
            self.recent_box.addWidget(label("Continue reading"))
        for n, rel in enumerate(recent):
            name = Path(rel).stem
            b = button(name if len(name) < 30 else name[:28] + "\u2026", lambda rel=rel: self.read(rel),
                       f"{rel}\n{progress_text(positions[rel])}", "" if n else "primary")
            self.recent_box.addWidget(b)
        self.recent_box.addStretch(1)

        closed = {self.library_tree.topLevelItem(i).text(0) for i in range(self.library_tree.topLevelItemCount())
                  if not self.library_tree.topLevelItem(i).isExpanded()}
        self.library_tree.clear()
        nodes: dict[tuple[str, ...], QTreeWidgetItem] = {}
        for doc in self.documents:
            parent = nodes.get((doc.group,))
            if parent is None:
                parent = nodes[(doc.group,)] = QTreeWidgetItem([doc.group])
                self.library_tree.addTopLevelItem(parent)
                parent.setExpanded(doc.group not in closed)
            if doc.kind:
                key = (doc.group, doc.kind)
                if key not in nodes:
                    nodes[key] = QTreeWidgetItem([doc.kind])
                    parent.addChild(nodes[key])
                    nodes[key].setExpanded(doc.kind != KIND_LABEL["kneeboard"])
                parent = nodes[key]
            leaf = QTreeWidgetItem([doc.title, progress_text(positions.get(doc.rel))])
            leaf.setData(0, ROLE, doc)
            leaf.setToolTip(0, doc.rel)
            parent.addChild(leaf)
        self.library_count.setText(f"{len(self.documents)} documents" if self.documents else
                                   "No documents yet. Start with 1 Modules, or choose an existing library below.")
        self.filter_library()

    def filter_library(self) -> None:
        text = self.library_filter.text().lower()

        def visit(node: QTreeWidgetItem) -> bool:
            doc = node.data(0, ROLE)
            seen = text in doc.rel.lower() if doc else any([visit(node.child(i)) for i in range(node.childCount())])
            node.setHidden(not seen)
            return seen

        for i in range(self.library_tree.topLevelItemCount()):
            visit(self.library_tree.topLevelItem(i))

    def _selected_documents(self) -> list[str]:
        """The selected documents; an aircraft or folder stands for what the filter shows of it."""
        found: dict[str, None] = {}

        def visit(node: QTreeWidgetItem) -> None:
            doc = node.data(0, ROLE)
            if node.isHidden():
                return
            if doc:
                found[doc.rel] = None
            for i in range(node.childCount()):
                visit(node.child(i))

        for node in self.library_tree.selectedItems():
            visit(node)
        return list(found)

    def delete_documents(self) -> None:
        chosen = self._selected_documents()
        if not chosen or not self.reading:
            return
        if self.busy and not self.checking:
            QMessageBox.information(self, "Busy", "Wait until the current task is finished, then delete.")
            return
        root, size = self.reading.root, 0
        for rel in chosen:
            try:
                size += (root / rel).stat().st_size
            except OSError:
                pass
        names = "\n".join(chosen[:8]) + (f"\n... and {len(chosen) - 8} more" if len(chosen) > 8 else "")
        many = f"{len(chosen)} documents" if len(chosen) > 1 else "this document"
        if not self._sure(f"Move {many} ({human(size)}) to the Recycle Bin?\n\n{names}\n\nBookmarks in a manual "
                          "return when you collect it again."):
            return
        if self.reader.rel in chosen:
            self.reader.close_document()

        def to_bin(path: Path) -> None:
            if not QFile.moveToTrash(str(path)):
                raise OSError("could not be moved to the Recycle Bin")

        failed = self._delete(root, chosen, to_bin)
        left = [rel for rel in failed if (root / rel).exists()]
        if left and self._sure(f"{len(left)} of {len(chosen)} could not be moved to the Recycle Bin. This happens on "
                               "network and some USB drives, or when a file is open in another program.\n\n"
                               "Delete permanently instead? This cannot be undone."):
            failed = self._delete(root, left, Path.unlink)
        for rel, reason in failed.items():
            self.add_log(f"Not deleted: {rel}: {reason}")
        self.load_library()
        gone = len(chosen) - len(failed)
        self.add_log(f"{gone} document{'' if gone == 1 else 's'} deleted" + (f", {len(failed)} not" if failed else ""))

    def _sure(self, text: str) -> bool:
        yes, no = QMessageBox.StandardButton.Yes, QMessageBox.StandardButton.No
        return QMessageBox.question(self, "Delete", text, yes | no, no) == yes

    def _delete(self, root: Path, rels: list[str], remove) -> dict[str, str]:
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            failed = delete_documents(root, rels, remove)
            try:
                refresh_index(root)
            except OSError as exc:
                self.add_log(f"index.html was not updated: {exc}")
            return failed
        finally:
            QApplication.restoreOverrideCursor()

    def _open_row(self, node: QTreeWidgetItem) -> None:
        doc = node.data(0, ROLE)
        if doc and doc.rel.lower().endswith(".pdf"):
            self.read(doc.rel)
        elif doc:  # kneeboard images open in the picture viewer
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.reading.root / doc.rel)))

    def read(self, rel: str, place: tuple[int, float] | None = None) -> None:
        if self.reading and self.reader.open(self.reading, rel, place):
            self.show_page(READER)
            self.reader.view.setFocus()

    def show_bookmarks(self) -> None:
        text = self.mark_filter.text().lower()
        self.mark_tree.clear()
        marks = self.reading.visible_bookmarks() if self.reading else []
        for mark in sorted(marks, key=lambda b: (b["file"].lower(), b["page"], b["offset"])):
            if text in f"{mark['name']} {mark['file']}".lower():
                node = QTreeWidgetItem([mark["name"], Path(mark["file"]).stem, str(mark["page"] + 1)])
                node.setData(0, ROLE, mark)
                node.setToolTip(1, mark["file"])
                self.mark_tree.addTopLevelItem(node)

    def open_bookmark(self, mark: dict) -> None:
        self.read(mark["file"], (mark["page"], mark["offset"]))

    def rename_bookmark(self) -> None:
        node = self.mark_tree.currentItem()
        if node:
            mark = node.data(0, ROLE)
            name, ok = QInputDialog.getText(self, "Rename bookmark", "Name:", text=mark["name"])
            if ok:
                self._change_marks(lambda: self.reading.rename_bookmark(mark["id"], name))

    def delete_bookmarks(self) -> None:
        chosen = [n.data(0, ROLE)["id"] for n in self.mark_tree.selectedItems()]
        if chosen:
            self._change_marks(lambda: [self.reading.remove_bookmark(i) for i in chosen])

    def _change_marks(self, change: Callable[[], object]) -> None:
        try:
            change()
        except OSError as exc:
            QMessageBox.warning(self, "Bookmarks not saved", str(exc))
        self.show_bookmarks()
        self.reader.show_marks()

    # ------------------------------------------------------------------ pages

    @staticmethod
    def _page(title: str, hint: str) -> tuple[QWidget, QVBoxLayout]:
        page = QWidget(objectName="page")
        box = QVBoxLayout(page)
        box.setContentsMargins(22, 18, 22, 14)
        box.setSpacing(10)
        box.addWidget(label(title, "title"))
        box.addWidget(label(hint, "dim", wrap=True))
        return page, box

    def _tree(self, headers: list[str], name: str) -> QTreeWidget:
        tree = QTreeWidget()
        tree.setHeaderLabels(headers)
        tree.setAccessibleName(name)
        tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        tree.header().setStretchLastSection(False)
        return tree

    def _modules_page(self) -> QWidget:
        page, box = self._page("Modules", "Installed modules are ticked. Tick any other aircraft "
                               "to download its manual, Chuck's guide and kneeboards as well.")

        def check_install(path: Path) -> str:
            return "" if scanner.is_install(path) else (
                "This is not a DCS World folder: it has no Mods\\aircraft inside. "
                "Choose the main folder, such as C:\\Program Files\\Eagle Dynamics\\DCS World.")

        self.installs = PathList("DCS World folders", self.opts.installs,
                                 scanner.find_installs, check_install)
        self.saved = PathList("Saved Games folders", self.opts.saved_games, scanner.find_saved_games)
        self.installs.changed.connect(self.rescan)
        self.saved.changed.connect(self.rescan)
        folders = QHBoxLayout()
        folders.addWidget(self.installs)
        folders.addWidget(self.saved)
        box.addLayout(folders)

        self.module_filter = QLineEdit(placeholderText="Filter modules", clearButtonEnabled=True)
        self.module_filter.textChanged.connect(self.filter_modules)
        self.show_all = QCheckBox("Show modules that are not installed")
        self.show_all.setChecked(self.opts.show_all)
        self.show_all.toggled.connect(self.rescan)
        box.addLayout(row(self.module_filter, self.show_all, stretch=0))
        self.module_tree = self._tree(["Module", "Status"], "Modules")
        self.module_tree.setRootIsDecorated(False)
        self.module_tree.setColumnWidth(1, 150)
        self.module_tree.itemChanged.connect(self._count_modules)
        box.addWidget(self.module_tree, 1)
        self.module_count = label("", "dim")
        box.addLayout(row(
            button("Installed", lambda: self._tick_modules(lambda m: m.installed), "Tick only installed modules"),
            button("All", lambda: self._tick_modules(lambda m: True)),
            button("None", lambda: self._tick_modules(lambda m: False)),
            button("Detect folders and rescan", self.redetect), None, self.module_count))
        return page

    def _check(self, name: str, text: str, tip: str = "") -> QCheckBox:
        box = QCheckBox(text)
        box.setChecked(getattr(self.opts, name))
        box.setToolTip(tip)
        self.checks[name] = box
        return box

    def _combo(self, name: str, choices: list[tuple[str, str]]) -> QComboBox:
        combo = QComboBox()
        for text, key in choices:
            combo.addItem(text, key)
        combo.setCurrentIndex(max(0, combo.findData(getattr(self.opts, name))))
        self.combos[name] = combo
        return combo

    def _spin(self, name: str, low: int, high: int, suffix: str = "") -> QSpinBox:
        spin = QSpinBox(minimum=low, maximum=high, suffix=suffix)
        spin.setValue(getattr(self.opts, name))
        self.spins[name] = spin
        return spin

    def _options_page(self) -> QWidget:
        self.checks: dict[str, QCheckBox] = {}
        self.combos: dict[str, QComboBox] = {}
        self.spins: dict[str, QSpinBox] = {}
        page, box = self._page("Sources and options", "Changes apply to the next search or collection "
                               "and are remembered.")

        def group(title: str, *rows) -> QGroupBox:
            g = QGroupBox(title)
            v = QVBoxLayout(g)
            for r in rows:
                v.addLayout(r) if isinstance(r, QHBoxLayout) else v.addWidget(r)
            v.addStretch(1)
            return g

        always = self._check("manuals_online_always", "Also when manuals are already on disk")
        online = self._check("manuals_online", "Download from the DCS website",
                             "Official manuals for modules that are not installed or came without one")
        always.setEnabled(online.isChecked())
        online.toggled.connect(always.setEnabled)

        self.lang_boxes = {code: QCheckBox(code) for code in LANGUAGES}
        langs = QGridLayout()
        for i, (code, w) in enumerate(self.lang_boxes.items()):
            w.setChecked(code in self.opts.languages)
            langs.addWidget(w, i // 5, i % 5)
        lang_widget = QWidget()
        langs.setContentsMargins(18, 0, 0, 0)
        lang_widget.setLayout(langs)
        every = self._check("all_languages", "All languages",
                            "Files with no language in their name are always included")
        lang_widget.setDisabled(every.isChecked())
        every.toggled.connect(lang_widget.setDisabled)

        extract = self._check("kb_extract", "Unpack archives",
                              "Only images, PDFs and text files are taken out")
        keep = self._check("kb_keep_archive", "Keep the archive after unpacking")
        keep.setEnabled(extract.isChecked())
        extract.toggled.connect(keep.setEnabled)

        grid = QGridLayout()
        grid.setSpacing(14)
        grid.addWidget(group(
            "Official manuals",
            self._check("manuals", "Copy from the DCS installation"), online, always,
            self._check("general_docs", "General DCS, map and campaign documents"),
            self._check("pdf_only", "PDF files only", "Off: also Word, text, web page and Excel files"),
        ), 0, 0)
        grid.addWidget(group("Manual languages", every, lang_widget), 0, 1)
        grid.addWidget(group(
            "Chuck's Guides and kneeboard sources",
            self._check("chuck", "Chuck's Guides (chucksguides.com)"),
            self._check("kb_userfiles", "Kneeboards from DCS User Files"),
            self._check("kb_github", "Kneeboards from GitHub"),
            self._check("kb_local", "My own and module kneeboards on this PC"),
        ), 1, 0)
        grid.addWidget(group(
            "Kneeboard search",
            row(label("At most"), self._spin("kb_max", 1, 50), label("packs per module and website"), None),
            row(label("Prefer"), self._combo("kb_sort", [
                ("Most downloaded", "downloads"), ("Most popular", "popular"), ("Newest", "newest")]), None),
            self._check("kb_related", "Include checklists and cheat sheets"),
            self._check("kb_external", "Follow direct links to other websites",
                        "Some authors host their files elsewhere. Off: a link to the page is saved instead"),
            extract, keep,
        ), 1, 1)
        grid.addWidget(group(
            "Folders",
            row(label("Arrange by"), self._combo("layout", [
                ("Module, then type", "module"), ("Type, then module", "type")]), None),
            row(label("Existing files"), self._combo("existing", [
                ("Replace when changed", "update"), ("Replace, keep the old version", "archive"),
                ("Never touch", "skip"), ("Always replace", "overwrite")]), None),
            self._check("write_index", "Create index.html with links to everything"),
            self._check("open_when_done", "Open the library when finished"),
        ), 2, 0)
        grid.addWidget(group(
            "Downloads",
            row(label("Largest item"), self._spin("max_mb", 10, 5000, " MB"), None),
            self._check("check_updates", "Look for a new version of this tool at startup"),
            row(label("New manuals"), self._combo("check_manuals", [
                ("Check once a day", "daily"), ("Check once a week", "weekly"), ("Only when I ask", "never")]), None),
            row(label("At the same time"), self._spin("parallel", 1, 6), None),
        ), 2, 1)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(1, 1)
        inner = QWidget(objectName="page")
        wrap = QVBoxLayout(inner)
        wrap.setContentsMargins(0, 0, 8, 0)
        wrap.addLayout(grid)
        wrap.addStretch(1)
        scroll = QScrollArea(widgetResizable=True)
        scroll.setWidget(inner)
        box.addWidget(scroll, 1)
        return page

    def _results_page(self) -> QWidget:
        page, box = self._page("Results", "Untick what you do not want, then press Collect. "
                               "Double-click an item to open the file or its web page.")
        self.result_filter = QLineEdit(placeholderText="Filter results", clearButtonEnabled=True)
        self.result_filter.textChanged.connect(self.filter_results)
        self.kind_filter = QComboBox()
        self.kind_filter.addItem("All types", "")
        for key, text in KIND_LABEL.items():
            self.kind_filter.addItem(text, key)
        self.kind_filter.currentIndexChanged.connect(self.filter_results)
        box.addLayout(row(self.result_filter, self.kind_filter, stretch=0))
        self.tree = self._tree(["Item", "Source", "Size", "Status"], "Results")
        for col, width in ((1, 125), (2, 80), (3, 190)):
            self.tree.setColumnWidth(col, width)
        self.tree.itemChanged.connect(self._count_items)
        self.tree.itemDoubleClicked.connect(self.open_item)
        box.addWidget(self.tree, 1)
        self.item_count = label("", "dim")
        box.addLayout(row(button("Tick visible", lambda: self._tick_items(CHECKED)),
                          button("Untick visible", lambda: self._tick_items(UNCHECKED)),
                          button("Expand all", self.tree.expandAll),
                          button("Collapse all", self.tree.collapseAll), None, self.item_count))
        return page

    def _log_page(self) -> QWidget:
        page, box = self._page("Activity log", "Everything the tool did, including what could not be downloaded.")
        self.log = QPlainTextEdit(readOnly=True)
        self.log.setMaximumBlockCount(5000)
        box.addWidget(self.log, 1)
        box.addLayout(row(button("Copy", lambda: QApplication.clipboard().setText(self.log.toPlainText())),
                          button("Clear", self.log.clear), None))
        return page

    def _action_bar(self) -> QWidget:
        bar = QFrame(objectName="bar")
        box = QVBoxLayout(bar)
        box.setContentsMargins(22, 12, 22, 12)
        self.dest = QLineEdit(self.opts.destination)
        self.dest.setAccessibleName("Destination folder")
        box.addLayout(row(label("Destination"), self.dest, button("Browse...", self.browse),
                          button("Open", self.open_destination), stretch=1))
        self.message = label("Ready")
        self.bar = QProgressBar()
        self.bar.setFixedWidth(210)
        self.find_button = button("Find documents", self.start_find)
        self.collect_button = button("Collect", self.start_collect)
        self.cancel_button = button("Cancel", self.cancel)
        box.addLayout(row(self.message, self.bar, self.cancel_button, self.find_button,
                          self.collect_button, stretch=0))
        return bar

    # ---------------------------------------------------------------- modules

    def redetect(self) -> None:
        self.installs.detect()
        self.saved.detect()
        self.rescan()

    def rescan(self) -> None:
        self.read_options()
        before = {i.data(0, ROLE).name: i.checkState(0) for i in self._module_rows()}
        self.module_tree.blockSignals(True)
        self.module_tree.clear()
        for module in scanner.scan_modules(self.opts):
            aircraft = BY_NAME.get(module.name)
            status = ("Installed" if module.installed else "Not installed" if not aircraft or aircraft.released
                      else "Not released yet")
            item = QTreeWidgetItem([module.name, status])
            item.setData(0, ROLE, module)
            item.setToolTip(0, "\n".join(map(str, module.folders)))
            item.setCheckState(0, before.get(module.name, CHECKED if module.installed else UNCHECKED))
            self.module_tree.addTopLevelItem(item)
        self.module_tree.blockSignals(False)
        self.filter_modules()
        self._count_modules()

    def _module_rows(self) -> list[QTreeWidgetItem]:
        return [self.module_tree.topLevelItem(i) for i in range(self.module_tree.topLevelItemCount())]

    def _tick_modules(self, rule: Callable[[Module], bool]) -> None:
        for item in self._module_rows():
            item.setCheckState(0, CHECKED if rule(item.data(0, ROLE)) else UNCHECKED)

    def filter_modules(self) -> None:
        text = self.module_filter.text().lower()
        for item in self._module_rows():
            item.setHidden(text not in item.text(0).lower())

    def chosen_modules(self) -> list[Module]:
        return [i.data(0, ROLE) for i in self._module_rows() if i.checkState(0) == CHECKED]

    def _count_modules(self) -> None:
        rows = self._module_rows()
        installed = sum(i.data(0, ROLE).installed for i in rows)
        self.module_count.setText(f"{installed} installed, {len(self.chosen_modules())} ticked")

    # ---------------------------------------------------------------- options

    def read_options(self) -> None:
        o = self.opts
        o.installs, o.saved_games = self.installs.paths(), self.saved.paths()
        o.show_all = self.show_all.isChecked()
        for name, w in self.checks.items():
            setattr(o, name, w.isChecked())
        for name, w in self.combos.items():
            setattr(o, name, w.currentData())
        for name, w in self.spins.items():
            setattr(o, name, w.value())
        o.languages = [c for c, w in self.lang_boxes.items() if w.isChecked()]
        if hasattr(self, "dest"):  # absent only while the window is being built
            o.destination = self.dest.text().strip()

    def save_options(self) -> None:
        self.read_options()
        try:
            self.opts.save()
        except OSError as exc:
            self.add_log(f"Settings could not be saved: {exc}")

    def apply_theme(self) -> None:
        self.opts.theme = self.theme.currentData()
        dark = self.opts.theme == "dark"
        app = QApplication.instance()
        app.styleHints().setColorScheme(Qt.ColorScheme.Dark if dark else Qt.ColorScheme.Light)
        colors, role = THEMES[self.opts.theme], QPalette.ColorRole
        palette = QPalette(QColor(colors["hover"]), QColor(colors["bg"]))
        for key, roles in (
            ("text", (role.Text, role.WindowText, role.ButtonText, role.ToolTipText, role.HighlightedText)),
            ("field", (role.Base,)), ("panel", (role.AlternateBase, role.ToolTipBase)),
            ("hover", (role.Highlight,)), ("dim", (role.PlaceholderText,)),
        ):
            for r in roles:
                palette.setColor(r, QColor(colors[key]))
        app.setPalette(palette)
        app.setStyleSheet(QSS.format(**colors, key=self.opts.theme, assets=ASSETS))

    def browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Choose the library folder", self.dest.text())
        if path:
            self.dest.setText(path)
            self.load_library()

    def open_destination(self) -> None:
        path = Path(self.dest.text().strip())
        if self.dest.text().strip() and path.is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        else:
            self.message.setText("The destination does not exist yet")

    # ------------------------------------------------------------------- jobs

    def _set_busy(self, busy: bool, lock: bool = True) -> None:
        """`lock`: the task depends on the settings, so they cannot be changed meanwhile."""
        self.busy = busy
        self.cancel_button.setVisible(busy)
        self.bar.setVisible(busy)
        self.find_button.setEnabled(not busy)
        for i in (MODULES, OPTIONS):
            self.pages.widget(i).setEnabled(not (busy and lock))
        self.dest.setEnabled(not busy)
        for b in (self.check_button, self.news_get, self.news_show, self.news_dismiss):
            b.setEnabled(not busy)
        self._count_items()

    def _start(self, job, done, failed=None, lock: bool = True) -> None:
        self.save_options()
        self.worker = Worker(job, self)
        self.worker.log.connect(self.add_log)
        self.worker.progress.connect(self._progress)
        self.worker.status.connect(self._item_status)
        self.worker.result.connect(done)
        self.worker.failed.connect(failed or self._failed)
        self.worker.finished.connect(self._finished)
        self.cancel_button.setEnabled(True)
        self.bar.setRange(0, 0)
        self._set_busy(True, lock)
        self.worker.start()

    def _progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)

    def _failed(self, text: str) -> None:
        self.message.setText("Cancelled" if not text else "Stopped by an error")
        self.add_log(f"Error: {text}" if text else "Cancelled")
        if text and not self.closing:
            QMessageBox.critical(self, "Something went wrong", text)

    def _finished(self) -> None:
        self.worker = None
        self.checking = False
        self._set_busy(False)
        self.update_button.setEnabled(True)
        if self.closing:
            self.close()

    def cancel(self) -> None:
        if self.worker:
            self.worker.cancel.set()
            self.cancel_button.setEnabled(False)
            self.message.setText("Cancelling...")

    def add_log(self, text: str) -> None:
        self.log.appendPlainText(text)
        self.message.setText(text if len(text) < 80 else text[:77] + "...")

    def start_find(self) -> None:
        self.read_options()
        modules, opts = self.chosen_modules(), self.opts
        if not modules and not (opts.general_docs and opts.installs):
            QMessageBox.information(self, "Nothing to search", "Tick at least one module first.")
            return
        self._start(lambda w: find(modules, opts, w.cancel, w.log.emit, w.progress.emit), self.show_results)

    def start_collect(self) -> None:
        self.read_options()
        try:
            check_destination(self.opts)
        except (ValueError, OSError) as exc:
            QMessageBox.warning(self, "Check the destination", str(exc))
            return
        items = [i.data(0, ROLE) for i in self.rows.values() if i.checkState(0) == CHECKED]
        self.show_page(RESULTS)
        self.reader.close_document()  # Windows cannot replace a file that is open
        self._start(lambda w: Collector(self.opts, w.cancel, w.log.emit, w.progress.emit,
                                        w.status.emit).run(items), self.show_report)

    def show_report(self, report) -> None:
        self.news.settle(report.done)
        self.draw_news()
        text = f"{report.new} collected, {report.unchanged} already up to date, {len(report.failed)} failed"
        self.add_log(("Cancelled: " if report.cancelled else "Finished: ") + text)
        if self.opts.open_when_done and not report.cancelled and not self.closing:
            self.open_destination()

    # ---------------------------------------------------------------- results

    def show_results(self, items: list[Item]) -> None:
        self.tree.blockSignals(True)
        self.tree.clear()
        self.rows.clear()
        tops: dict[str, QTreeWidgetItem] = {}
        kinds: dict[tuple[str, str], QTreeWidgetItem] = {}

        def branch(text: str) -> QTreeWidgetItem:
            node = QTreeWidgetItem([text])
            node.setFlags(node.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsAutoTristate)
            return node

        for item in sorted(items, key=lambda i: (i.module.lower(), list(KIND_LABEL).index(i.kind))):
            if item.module not in tops:
                tops[item.module] = branch(item.module)
                self.tree.addTopLevelItem(tops[item.module])
            key = (item.module, item.kind)
            if key not in kinds:
                kinds[key] = branch(KIND_LABEL[item.kind])
                tops[item.module].addChild(kinds[key])
            leaf = QTreeWidgetItem([item.title, item.source, human(item.size), ""])
            leaf.setData(0, ROLE, item)
            leaf.setToolTip(0, f"{item.title}\nTo: {item_dir(item, self.opts)}\nFrom: {item.page or item.files[0].src}")
            leaf.setCheckState(0, CHECKED)
            kinds[key].addChild(leaf)
            self.rows[id(item)] = leaf
        self.tree.expandAll()
        self.tree.blockSignals(False)
        self.filter_results()
        self._count_items()
        self.show_page(RESULTS)

    def filter_results(self) -> None:
        text, kind = self.result_filter.text().lower(), self.kind_filter.currentData()
        for i in range(self.tree.topLevelItemCount()):
            top, top_seen = self.tree.topLevelItem(i), False
            for j in range(top.childCount()):
                group, seen = top.child(j), False
                for k in range(group.childCount()):
                    leaf = group.child(k)
                    item = leaf.data(0, ROLE)
                    show = kind in ("", item.kind) and text in f"{item.module} {item.title} {item.source}".lower()
                    leaf.setHidden(not show)
                    seen = seen or show
                group.setHidden(not seen)
                top_seen = top_seen or seen
            top.setHidden(not top_seen)

    def _tick_items(self, state: Qt.CheckState) -> None:
        for leaf in self.rows.values():
            if not leaf.isHidden():
                leaf.setCheckState(0, state)

    def _count_items(self) -> None:
        ticked = [i.data(0, ROLE) for i in self.rows.values() if i.checkState(0) == CHECKED]
        size = human(sum(i.size for i in ticked))
        self.item_count.setText(f"{len(ticked)} of {len(self.rows)} ticked" + (f", {size} known" if size else ""))
        self.collect_button.setText(f"Collect {len(ticked)}" if ticked else "Collect")
        self.collect_button.setEnabled(bool(ticked) and not self.busy)
        # One highlighted button: the next step.
        for b, primary in ((self.find_button, not self.rows), (self.collect_button, bool(self.rows))):
            b.setObjectName("primary" if primary else "")
            b.style().unpolish(b)
            b.style().polish(b)

    def _item_status(self, item: Item, text: str) -> None:
        leaf = self.rows.get(id(item))
        if leaf:
            leaf.setText(3, text)
            leaf.setToolTip(3, text)

    def open_item(self, leaf: QTreeWidgetItem) -> None:
        item = leaf.data(0, ROLE)
        if item is None:
            return
        if item.online:
            QDesktopServices.openUrl(QUrl(item.page or item.files[0].src))
        else:
            path = Path(item.files[0].src)
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent if item.pack else path)))

    # ------------------------------------------------------------- new manuals

    def draw_news(self) -> None:
        text, ready = self.news.text(), [e.item for e in self.news.entries if not e.other]
        self.news_box.setVisible(bool(text))
        self.news_text.setText(text[:1].upper() + text[1:])
        self.news_lines.setText("\n".join(self.news.lines()))
        size = sum(i.size for i in ready)
        self.news_get.setText(f"Download {len(ready)}" + (f" ({human(size)})" if size else ""))
        self.news_get.setVisible(bool(ready))

    def check_if_due(self) -> None:
        """At startup, and every hour for those who leave the tool open."""
        self.read_options()
        if self.auto_check and not self.busy and not self.closing and self.news.due(self.opts):
            self.check_manuals(quiet=True)

    def check_manuals(self, quiet: bool = False) -> None:
        self.read_options()
        rows = {i.data(0, ROLE).name: i.data(0, ROLE) for i in self._module_rows()}
        names = library_aircraft(self.opts.destination) | {m.name for m in self.chosen_modules()}
        modules, opts, news = [rows.get(n, Module(n)) for n in sorted(names)], replace(self.opts), self.news
        if not modules:
            QMessageBox.information(self, "Nothing to check", "Tick or collect at least one module first.")
            return

        def done(text: str) -> None:
            self.add_log(text)
            self.draw_news()
            if not quiet:
                if news.entries:
                    self.show_page(LIBRARY)
                else:
                    QMessageBox.information(self, "New manuals", text)

        def failed(text: str) -> None:
            if not text:
                self.auto_check = False
            self.add_log(f"Could not look for new manuals: {text}" if text else "Cancelled")
            if text and not quiet and not self.closing:
                QMessageBox.warning(self, "Could not look for new manuals", text)

        self.add_log("Looking for new and updated manuals...")
        self.checking = True
        self._start(lambda w: news.check(modules, opts, w.cancel, w.log.emit, w.progress.emit), done, failed, lock=False)

    def show_news(self) -> None:
        entries = self.news.entries
        self.show_results([e.item for e in entries])
        for e in entries:
            self._item_status(e.item, e.state)
            if e.other:
                self.rows[id(e.item)].setCheckState(0, UNCHECKED)

    def download_news(self) -> None:
        self.show_news()
        self.start_collect()

    def dismiss_news(self) -> None:
        self.news.dismiss()
        self.draw_news()

    # ---------------------------------------------------------------- updates

    def check_for_update(self, quiet: bool = False) -> None:
        """Ask GitHub for a newer release; `quiet` says nothing unless there is one."""
        self.update_button.setEnabled(False)
        worker = Worker(lambda w: updater.check(Http(w.cancel), updater.WINDOWS_FILE), self)

        def found(update) -> None:
            self.update = update
            if update:
                self.update_button.setText(f"Update to {update.version}")
                self.update_button.setObjectName("primary")
                self.update_button.style().polish(self.update_button)
                self.add_log(f"Version {update.version} is available")
            elif not quiet:
                self.message.setText("You have the latest version")
                QMessageBox.information(self, "No update", f"Version {__version__} is the latest.")

        def failed(text: str) -> None:
            self.add_log(f"Could not look for updates: {text}")
            if not quiet:
                QMessageBox.warning(self, "Could not look for updates", text)

        def finished() -> None:
            self.update_worker = None
            self.update_button.setEnabled(True)

        worker.result.connect(found)
        worker.failed.connect(failed)
        worker.finished.connect(finished)
        self.update_worker = worker
        worker.start()

    def update_clicked(self) -> None:
        if not self.update:
            self.check_for_update()
            return
        update, exe = self.update, updater.exe_path()
        if exe is None:  # started from source
            QDesktopServices.openUrl(QUrl(update.page))
            return
        if self.busy:
            QMessageBox.information(self, "Busy", "Wait until the current task is finished, then update.")
            return
        if QMessageBox.question(self, "Update", f"Install version {update.version} now? The tool "
                                "restarts itself. Your library and settings stay as they are."
                                ) != QMessageBox.StandardButton.Yes:
            return
        self.add_log(f"Downloading version {update.version}...")
        self.update_button.setEnabled(False)
        self._start(lambda w: updater.download(Http(w.cancel), update, exe.with_name(exe.name + ".new"),
                                               w.progress.emit), self._install_update)

    def _install_update(self, new: Path) -> None:
        try:
            updater.install(new)
        except OSError as exc:
            QMessageBox.critical(self, "Update not installed", f"{exc}\n\nThe current version still works. You can "
                                 f"also download the new one yourself from\n{self.update.page}")
            return
        self.closing = True  # closes as soon as the download thread has ended

    def closeEvent(self, event) -> None:
        self.reader.save()
        self.save_options()
        if self.update_worker:
            self.update_worker.cancel.set()
            self.update_worker.wait(20000)
        if self.worker:  # finish cancelling first, so no half-written file is left behind
            self.closing = True
            self.cancel()
            event.ignore()
        else:
            event.accept()


def self_test(icon: QIcon) -> int:
    """0 when the parts a packaged program could be missing are there."""
    if icon.pixmap(32).isNull() or not Path(requests.certs.where()).is_file():
        return 2
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / "test.pdf"
        path.write_bytes(b"%PDF-1.4\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
                         b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
                         b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 200 100]>>endobj\n"
                         b"trailer<</Root 1 0 R>>\n%%EOF")
        doc = PdfDocument()
        doc.open_file(str(path))
        drawn = doc.pageCount() == 1 and not doc.render(0, QSize(200, 100)).isNull()
        doc.close_file()
        # Fails on Windows when the reader does not release its file.
        if not QFile.moveToTrash(str(path)) or path.exists():
            return 5
    return 0 if drawn else 3


def run_self_test(icon: QIcon) -> int:
    try:
        return self_test(icon)
    except Exception:  # an exit code for the build, instead of an error window that waits for a click
        return 4


def main() -> int:
    app = QApplication(sys.argv)
    app.setApplicationName("DCS Manual Collector")
    app.setStyle("Fusion")
    icon = QIcon(f"{ASSETS}/icon.png")
    app.setWindowIcon(icon)
    window = MainWindow(Options.load())
    window.show()
    updater.clean_up()
    if "--self-test-update" in sys.argv:  # used by the build: replace this program with another file
        updater.install(Path(sys.argv[-1]), "--self-test")
        return 0
    if "--self-test" not in sys.argv and window.opts.check_updates:
        window.check_for_update(quiet=True)
    if "--self-test" not in sys.argv:
        hourly = QTimer(window, interval=3_600_000)
        hourly.timeout.connect(window.check_if_due)
        hourly.start()
        QTimer.singleShot(1500, window.check_if_due)
    if "--self-test" in sys.argv:  # used by the build: prove that the packaged program starts
        QTimer.singleShot(1000, lambda: app.exit(run_self_test(icon)))
    return app.exec()
