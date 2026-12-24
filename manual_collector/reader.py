"""The PDF reader page of the desktop window."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QFile, QIODevice, QMargins, QModelIndex, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QGuiApplication, QKeySequence, QShortcut
from PySide6.QtPdf import QPdfBookmarkModel, QPdfDocument, QPdfSearchModel
from PySide6.QtPdfWidgets import QPdfView
from PySide6.QtWidgets import (
    QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMessageBox,
    QPushButton, QSpinBox, QSplitter, QTabWidget, QTreeView, QVBoxLayout, QWidget,
)

from .library import ReadingState, resolve

ROLE = Qt.ItemDataRole.UserRole


class PdfDocument(QPdfDocument):
    """QPdfDocument that lets go of its file when closed.

    Qt itself keeps the file open, and Windows then refuses to replace or delete it.
    """

    def __init__(self, parent=None):
        super().__init__(parent)
        self._file: QFile | None = None

    def open_file(self, path: str) -> QPdfDocument.Error:
        self.close_file()
        self._file = QFile(path)
        if not self._file.open(QIODevice.OpenModeFlag.ReadOnly):
            return QPdfDocument.Error.FileNotFound
        self.load(self._file)
        return self.error()

    def close_file(self) -> None:
        self.close()
        if self._file:
            self._file.close()


class PdfView(QPdfView):
    """QPdfView that can tell and restore the exact place on a page.

    The view only knows its page number, so the page positions are recomputed here
    in the same way Qt lays them out.
    """

    moved = Signal()
    resized = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setPageMode(QPdfView.PageMode.MultiPage)
        self.setZoomMode(QPdfView.ZoomMode.FitToWidth)
        self.setPageSpacing(8)
        self.setDocumentMargins(QMargins(8, 8, 8, 8))
        self.verticalScrollBar().valueChanged.connect(lambda _v: self.moved.emit())

    def _tops(self) -> list[tuple[int, int]]:
        """(top, height) of every page in scroll coordinates."""
        doc, margins = self.document(), self.documentMargins()
        resolution = QGuiApplication.primaryScreen().logicalDotsPerInch() / 72
        room = self.viewport().size() - QSize(margins.left() + margins.right(), self.pageSpacing())
        tops, y = [], margins.top()
        for n in range(doc.pageCount()):
            points = doc.pagePointSize(n)
            if self.zoomMode() == QPdfView.ZoomMode.Custom:
                size = (points * resolution * self.zoomFactor()).toSize()
            else:
                size = (points * resolution).toSize()
                if self.zoomMode() == QPdfView.ZoomMode.FitToWidth:
                    size *= room.width() / max(1, size.width())
                else:
                    size = size.scaled(room, Qt.AspectRatioMode.KeepAspectRatio)
            tops.append((y, max(1, size.height())))
            y += size.height() + self.pageSpacing()
        return tops

    def place(self) -> tuple[int, float]:
        value, page, offset = self.verticalScrollBar().value(), 0, 0.0
        for n, (top, height) in enumerate(self._tops()):
            if n and top > value + self.pageSpacing():
                break
            page, offset = n, min(1.0, max(0.0, (value - top) / height))
        return page, offset

    def go(self, page: int, offset: float = 0.0) -> None:
        tops = self._tops()
        if tops:
            top, height = tops[min(max(page, 0), len(tops) - 1)]
            self.verticalScrollBar().setValue(round(top + offset * height))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.resized.emit()  # ReaderPage then returns to the last known place


class ReaderPage(QWidget):
    closed = Signal()
    bookmarks_changed = Signal()

    def __init__(self):
        super().__init__(objectName="page")
        self.state: ReadingState | None = None
        self.rel = ""
        self.where: tuple[int, float] = (0, 0.0)
        self._settling = False
        self.doc = PdfDocument(self)
        self.view = PdfView()
        self.view.setDocument(self.doc)
        self.outline = QPdfBookmarkModel(self)
        self.outline.setDocument(self.doc)
        self.search_model = QPdfSearchModel(self)
        self.search_model.setDocument(self.doc)
        self.view.setSearchModel(self.search_model)
        self.hit: tuple[int, int] | None = None  # page, number on that page

        def tool(text: str, slot, tip: str) -> QPushButton:
            b = QPushButton(text)
            b.setToolTip(tip)
            b.setAccessibleName(tip)
            b.setFocusPolicy(Qt.FocusPolicy.TabFocus)
            b.clicked.connect(lambda: slot())
            return b

        self.title = QLabel(objectName="heading")
        self.title.setMinimumWidth(60)
        self.page_box = QSpinBox(minimum=1, keyboardTracking=False)
        self.page_box.setAccessibleName("Page")
        self.page_box.valueChanged.connect(lambda n: self.jump(n - 1))
        self.total = QLabel()
        self.search = QLineEdit(placeholderText="Search in this document", clearButtonEnabled=True)
        self.search.setMaximumWidth(260)
        self.search.textChanged.connect(self._new_search)
        self.search.returnPressed.connect(self.next_hit)
        self.hits = QLabel(objectName="dim")
        self.back_button = tool("Back", self.go_back, "Return to the previous place")
        self.back_button.setEnabled(False)
        self.history: list[tuple[int, float]] = []

        top = QHBoxLayout()
        top.addWidget(tool("Library", self.closed.emit, "Close the document"))
        top.addWidget(self.title, 1)
        top.addWidget(tool("Add bookmark", self.add_bookmark, "Bookmark this place (Ctrl+D)"))
        bar = QHBoxLayout()
        for w in (tool("Contents", self.toggle_side, "Show or hide contents and bookmarks"),
                  self.back_button, tool("\u2039", lambda: self.step(-1), "Previous page"), self.page_box, self.total,
                  tool("\u203a", lambda: self.step(1), "Next page"),
                  tool("\u2212", lambda: self.zoom(1 / 1.2), "Zoom out"),
                  tool("+", lambda: self.zoom(1.2), "Zoom in"),
                  tool("Fit width", lambda: self.fit(QPdfView.ZoomMode.FitToWidth), "Fit the page width"),
                  tool("Fit page", lambda: self.fit(QPdfView.ZoomMode.FitInView), "Fit the whole page")):
            bar.addWidget(w)
        bar.addStretch(1)
        bar.addWidget(self.hits)
        bar.addWidget(self.search)
        bar.addWidget(tool("Next", self.next_hit, "Next match"))

        self.toc = QTreeView(headerHidden=True)
        self.toc.setModel(self.outline)
        self.toc.setAccessibleName("Contents")
        self.toc.clicked.connect(self._open_chapter)
        self.toc.activated.connect(self._open_chapter)
        self.marks = QListWidget(wordWrap=True)
        self.marks.setAccessibleName("Bookmarks in this document")
        self.marks.itemClicked.connect(self._open_mark)
        self.marks.itemActivated.connect(self._open_mark)
        self.side = QTabWidget()
        self.side.addTab(self.toc, "Contents")
        self.side.addTab(self.marks, "Bookmarks")
        split = QSplitter()
        split.addWidget(self.side)
        split.addWidget(self.view)
        split.setStretchFactor(1, 1)
        split.setSizes([240, 800])
        self.side.hide()

        box = QVBoxLayout(self)
        box.setContentsMargins(14, 10, 14, 10)
        box.addLayout(top)
        box.addLayout(bar)
        box.addWidget(split, 1)

        self.saver = QTimer(self, singleShot=True, interval=1000)
        self.saver.timeout.connect(self.save)
        self.view.moved.connect(self._moved)
        self.view.resized.connect(self._settle)
        for keys, slot in (("Ctrl+D", self.add_bookmark), ("Ctrl+F", self._focus_search),
                           ("Ctrl++", lambda: self.zoom(1.2)), ("Ctrl+=", lambda: self.zoom(1.2)),
                           ("Ctrl+-", lambda: self.zoom(1 / 1.2)), ("Alt+Left", self.go_back),
                           ("Ctrl+PgDown", lambda: self.step(1)), ("Ctrl+PgUp", lambda: self.step(-1))):
            QShortcut(QKeySequence(keys), self, slot)

    # -- opening and position

    def open(self, state: ReadingState, rel: str, place: tuple[int, float] | None = None) -> bool:
        """Show a document at `place`, or where the reader left off."""
        if rel != self.rel or state is not self.state:
            self.close_document()
            try:
                path = resolve(state.root, rel)
            except ValueError as exc:
                QMessageBox.warning(self, "Cannot open", str(exc))
                return False
            error = self.doc.open_file(str(path))
            if error != QPdfDocument.Error.None_:
                reason = {QPdfDocument.Error.IncorrectPassword: "It is protected with a password.",
                          QPdfDocument.Error.InvalidFileFormat: "The file is damaged or not a PDF."}
                self.doc.close_file()
                QMessageBox.warning(self, "Cannot open", f"{path.name}\n" + reason.get(error, "It could not be read."))
                return False
            self.state, self.rel = state, rel
            self.title.setText(Path(rel).stem)
            self.title.setToolTip(rel)
            self.page_box.blockSignals(True)
            self.page_box.setMaximum(self.doc.pageCount())
            self.page_box.blockSignals(False)
            self.total.setText(f"of {self.doc.pageCount()}")
            self.search.clear()
            self.history.clear()
            self.back_button.setEnabled(False)
            saved = state.positions.get(rel)
            self.where = (saved["page"], saved["offset"]) if saved else (0, 0.0)
            self.side.setTabVisible(0, self.outline.rowCount(QModelIndex()) > 0)
            self.show_marks()
        if place:
            self.where = place
        self._settle()
        self.saver.start()
        return True

    def _settle(self) -> None:
        """Return to `where` once Qt has finished laying the pages out again."""
        if self.rel and not self._settling:
            self._settling = True

            def restore() -> None:
                self._settling = False
                self.view.go(*self.where)
                self._show_page()

            QTimer.singleShot(0, restore)

    def _moved(self) -> None:
        if self.rel and not self._settling:
            self.where = self.view.place()
            self._show_page()
            self.saver.start()

    def _show_page(self) -> None:
        self.page_box.blockSignals(True)
        self.page_box.setValue(self.where[0] + 1)
        self.page_box.blockSignals(False)

    def save(self) -> None:
        self.saver.stop()
        if self.rel and self.state:
            try:
                self.state.set_position(self.rel, *self.where, self.doc.pageCount())
            except OSError as exc:
                self.hits.setText(f"Place not saved: {exc.strerror}")

    def close_document(self) -> None:
        self.save()
        self.rel = ""
        self.doc.close_file()

    # -- moving around

    def jump(self, page: int, offset: float = 0.0) -> None:
        if self.rel:
            self.history = self.history[-49:] + [self.where]
            self.back_button.setEnabled(True)
            self.view.go(page, offset)

    def go_back(self) -> None:
        if self.history:
            self.view.go(*self.history.pop())
            self.back_button.setEnabled(bool(self.history))

    def step(self, by: int) -> None:
        self.view.go(self.where[0] + by)

    def zoom(self, factor: float) -> None:
        if self.view.zoomMode() != QPdfView.ZoomMode.Custom and self.rel:
            # Start from the size shown now, not from 100%.
            page = self.where[0]
            dots = QGuiApplication.primaryScreen().logicalDotsPerInch() / 72
            now = self.view._tops()[page][1] / max(1.0, self.doc.pagePointSize(page).height() * dots)
        else:
            now = self.view.zoomFactor()

        def change() -> None:
            self.view.setZoomFactor(min(6.0, max(0.1, now * factor)))
            self.view.setZoomMode(QPdfView.ZoomMode.Custom)

        self._relayout(change)

    def fit(self, mode: QPdfView.ZoomMode) -> None:
        self._relayout(lambda: self.view.setZoomMode(mode))

    def _relayout(self, change: Callable[[], None]) -> None:
        if self.rel:
            self._settle()
            change()

    def _open_chapter(self, index: QModelIndex) -> None:
        self.jump(index.data(int(QPdfBookmarkModel.Role.Page)))

    def toggle_side(self) -> None:
        self._settle()
        self.side.setVisible(not self.side.isVisible())

    # -- search

    def _focus_search(self) -> None:
        self.search.setFocus()
        self.search.selectAll()

    def _new_search(self, text: str) -> None:
        self.hit = None
        self.hits.setText("")
        self.search_model.setSearchString(text if len(text) > 1 else "")

    def next_hit(self) -> None:
        """Go to the next match after the current one, wrapping at the end.

        Pages are searched one by one from here on: the model's own full index takes
        half a minute on a guide of 700 pages.
        """
        pages = self.doc.pageCount()
        if len(self.search.text()) < 2 or not pages:
            return
        start, after = self.hit or (self.where[0], -1)
        self.hits.setText("Searching...")
        self.hits.repaint()
        for step in range(pages + 1):
            page = (start + step) % pages
            found = self.search_model.resultsOnPage(page)
            index = after + 1 if step == 0 else 0
            if index < len(found):
                self.hit = (page, index)
                height = max(1.0, self.doc.pagePointSize(page).height())
                self.jump(page, max(0.0, found[index].location().y() / height - 0.15))
                self.hits.setText(f"Match on page {page + 1}")
                return
        self.hits.setText("Not found")

    # -- bookmarks

    def chapter(self) -> str:
        """Title of the last contents entry at or before this page."""
        best = ""

        def walk(parent: QModelIndex) -> None:
            nonlocal best
            for r in range(self.outline.rowCount(parent)):
                index = self.outline.index(r, 0, parent)
                if index.data(int(QPdfBookmarkModel.Role.Page)) <= self.where[0]:
                    best = index.data(int(QPdfBookmarkModel.Role.Title)) or best
                    walk(index)

        walk(QModelIndex())
        return best

    def add_bookmark(self) -> None:
        if not self.rel:
            return
        page, offset = self.where
        name, ok = QInputDialog.getText(self, "Add bookmark", f"Name for page {page + 1}:",
                                        text=self.chapter() or f"Page {page + 1}")
        if ok:
            try:
                self.state.add_bookmark(self.rel, page, offset, name)
            except OSError as exc:
                QMessageBox.warning(self, "Bookmark not saved", str(exc))
            self.show_marks()
            self.bookmarks_changed.emit()

    def show_marks(self) -> None:
        self.marks.clear()
        if self.state:
            for mark in sorted((b for b in self.state.bookmarks if b["file"] == self.rel),
                               key=lambda b: (b["page"], b["offset"])):
                item = QListWidgetItem(f"{mark['name']}\nPage {mark['page'] + 1}")
                item.setData(ROLE, mark)
                self.marks.addItem(item)

    def _open_mark(self, item: QListWidgetItem) -> None:
        mark = item.data(ROLE)
        self.jump(mark["page"], mark["offset"])
