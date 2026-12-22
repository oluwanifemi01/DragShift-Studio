"""PDF Split window: pick pages (tick them or type ranges), every N pages, or every page.

Thumbnails render in the background a few pages at a time, so big PDFs open instantly."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QObject, QRunnable, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PySide6.QtWidgets import (QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem, QPushButton,
                               QSpinBox, QVBoxLayout, QWidget)

from . import pages
from .convert import fitz
from .glass import ACCENT_A, ACCENT_B
from .pdf_preview import PagePreview
from .tools import ToolWindow, toggle_row
from .util import UserError, keep, release, ui_font

THUMB = QSize(96, 124)
BATCH = 8                       # pages rendered per background job

GRID_QSS = """
QListWidget { background: transparent; border: none; outline: none; }
QListWidget::item { color: rgba(255,255,255,0.85); border-radius: 10px; padding: 4px; }
QListWidget::item:selected { background: rgba(120,170,255,0.38); color: white; }
QListWidget::item:hover:!selected { background: rgba(255,255,255,0.10); }
"""

TICK_QSS = f"""
QListWidget::indicator {{ width: 18px; height: 18px; border-radius: 5px; border: 1px solid rgba(255,255,255,0.55);
                          background: rgba(255,255,255,0.10); }}
QListWidget::indicator:checked {{ background: qlineargradient(x1:0,y1:0,x2:1,y2:1, stop:0 {ACCENT_A}, stop:1 {ACCENT_B});
                                  border: 1px solid white; }}
"""


# ---------------------------------------------------------------- thumbnails
class _ThumbSig(QObject):
    done = Signal(int, list)        # first page index, [QImage]


class _ThumbJob(QRunnable):
    def __init__(self, path: Path, start: int, count: int):
        super().__init__()
        self.path, self.start, self.count = path, start, count
        self.sig = _ThumbSig()

    def run(self):
        images: list[QImage] = []
        try:
            with fitz.open(self.path) as doc:
                for i in range(self.start, min(self.start + self.count, doc.page_count)):
                    page = doc[i]
                    zoom = THUMB.height() / max(1.0, page.rect.height)
                    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
                    img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888)
                    images.append(img.copy())     # detach from fitz's buffer
        except Exception:  # noqa: BLE001 - placeholders stay; splitting still works
            pass
        self.sig.done.emit(self.start, images)


def placeholder(n: int) -> QIcon:
    pm = QPixmap(THUMB.width(), THUMB.height())
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    p.setPen(Qt.NoPen)
    p.setBrush(QColor(255, 255, 255, 40))
    p.drawRoundedRect(8, 0, THUMB.width() - 16, THUMB.height(), 6, 6)
    p.setPen(QColor(255, 255, 255, 120))
    p.setFont(ui_font(18, bold=True))
    p.drawText(pm.rect(), Qt.AlignCenter, str(n))
    p.end()
    return QIcon(pm)


# ---------------------------------------------------------------- window
class SplitWindow(ToolWindow):
    tool_name = "Split"
    MODES = ["Pick pages", "Every few pages", "Every page"]

    def __init__(self, path, notify):
        super().__init__("Split PDF", path, notify, size=(1040, 820))
        self.preview = PagePreview(self.path)
        self.count = self.preview.count
        self.subtitle.setText(f"{self.subtitle.text()}  ·  {self.count} page{'s' if self.count != 1 else ''}")
        self._syncing = self._marking = False
        self._alive = True
        self.destroyed.connect(lambda *_: setattr(self, "_alive", False))

        row, self.mode = toggle_row(self.MODES)
        self.body.addLayout(row)
        self._build_pick()
        self._build_every()
        self._build_pages()

        self.summary = QLabel()
        self.summary.setObjectName("big")
        self.summary.setWordWrap(True)
        self.body.addWidget(self.summary)
        self.body.addLayout(self.footer("Split", self.save))

        self.mode.idClicked.connect(lambda *_: self._update())
        self.output.idClicked.connect(lambda *_: self._update())
        self.every.valueChanged.connect(lambda *_: self._update())
        self.ranges.textChanged.connect(self._typed)
        self.grid.itemChanged.connect(self._ticked)
        self.grid.currentRowChanged.connect(self._look)
        self.preview.turned.connect(self.grid.setCurrentRow)
        self._update()
        self._load_thumbs(0)
        QTimer.singleShot(0, self.ranges.setFocus)

    # ---- layout
    def _build_pick(self):
        self.pick_box = QWidget()
        v = QVBoxLayout(self.pick_box)
        v.setContentsMargins(0, 0, 0, 0)
        h = QHBoxLayout()
        h.addWidget(QLabel("Pages"))
        self.ranges = QLineEdit()
        self.ranges.setPlaceholderText("e.g. 1-3, 7, 10-12   ·   8- means page 8 to the end")
        self.ranges.setClearButtonEnabled(True)
        h.addWidget(self.ranges, 1)
        v.addLayout(h)
        r, self.output = toggle_row(["One PDF per range", "All in one PDF"])
        v.addLayout(r)
        self.body.addWidget(self.pick_box)

    def _build_every(self):
        self.every_box = QWidget()
        h = QHBoxLayout(self.every_box)
        h.setContentsMargins(0, 0, 0, 0)
        h.addWidget(QLabel("A new PDF every"))
        self.every = QSpinBox()
        self.every.setRange(1, max(1, self.count))
        self.every.setValue(min(2, self.count))
        self.every.setFixedWidth(80)
        h.addWidget(self.every)
        h.addWidget(QLabel("pages"))
        h.addStretch(1)
        self.body.addWidget(self.every_box)

    def _build_pages(self):
        row = QHBoxLayout()
        self.grid = QListWidget()
        self.grid.setIconSize(THUMB)
        self.grid.setFixedWidth(THUMB.width() + 136)
        self.grid.setUniformItemSizes(True)
        self.grid.setStyleSheet(GRID_QSS + TICK_QSS)
        for i in range(1, self.count + 1):
            self.grid.addItem(QListWidgetItem(placeholder(i), f"Page {i}\n"))
        self.grid.setCurrentRow(0)
        row.addWidget(self.grid)
        self.pick_btn = QPushButton()
        self.pick_btn.setFocusPolicy(Qt.NoFocus)
        self.pick_btn.clicked.connect(lambda *_: self._pick(self.preview.page))
        self.preview.bar.insertWidget(3, self.pick_btn)
        row.addWidget(self.preview, 1)
        self.hint = QLabel("Click a page to see it. Tick the pages you want, or type them above.")
        self.hint.setObjectName("dim")
        self.body.addWidget(self.hint)
        self.body.addLayout(row, 1)

    # ---- thumbnails
    def _load_thumbs(self, start: int):
        if start >= self.count:
            return
        job = _ThumbJob(self.path, start, BATCH)

        def done(first, images):
            release(job)
            if not self._alive:
                return
            for k, img in enumerate(images):
                item = self.grid.item(first + k)
                if item is not None:
                    self._marking = True
                    item.setIcon(QIcon(QPixmap.fromImage(img)))
                    self._marking = False
            self._load_thumbs(first + BATCH)

        job.sig.done.connect(done)
        QThreadPool.globalInstance().start(keep(job))

    # ---- selection <-> text
    def _parsed(self) -> list[pages.Range]:
        return pages.parse_ranges(self.ranges.text(), self.count)

    def selected_pages(self) -> list[int]:
        try:
            return pages.pages_in(self._parsed())
        except UserError:
            return []

    def _typed(self, _text: str):
        if not self._syncing:
            try:
                self.grid.setCurrentRow(self._parsed()[-1][0] - 1)      # show the page just typed
            except UserError:
                pass
        self._update()

    def _look(self, row: int):
        if row >= 0:
            self.preview.show_page(row)
            self._update_pick_button()

    def _pick(self, row: int):
        chosen = set(self.selected_pages()) ^ {row + 1}
        self._syncing = True
        self.ranges.setText(pages.compact(pages.runs(list(chosen))))
        self._syncing = False

    def _ticked(self, item: QListWidgetItem):
        if self._marking:
            return                # we changed the item ourselves
        row = self.grid.row(item)
        if (item.checkState() == Qt.Checked) != (row + 1 in self.selected_pages()):
            self._pick(row)

    def _destinations(self) -> dict[int, str]:
        """Which new PDF each page ends up in, for the labels beside the pages."""
        m = self.mode.checkedId()
        if m == 0 and self.output.checkedId() == 1:
            where: dict[int, str] = {}
            for n, page in enumerate(self.selected_pages(), 1):
                where[page] = f"{where[page]}, {n}" if page in where else f"→ page {n}"
            return where
        try:
            parts = self._parsed() if m == 0 else pages.chunks(self.count, self.every.value() if m == 1 else 1)
        except UserError:
            return {}
        where = {}
        for n, part in enumerate(parts, 1):
            for page in pages.pages_in([part]):
                where[page] = f"{where[page]}, {n}" if page in where else f"→ PDF {n}"
        return where

    def _mark_pages(self):
        """Match the ticks and labels to the current choice."""
        picking = self.mode.checkedId() == 0
        chosen, where = set(self.selected_pages()), self._destinations()
        self._marking = True
        for i in range(self.count):
            item = self.grid.item(i)
            item.setText(f"Page {i + 1}\n{where.get(i + 1, '')}")
            item.setData(Qt.CheckStateRole, (Qt.Checked if i + 1 in chosen else Qt.Unchecked) if picking else None)
        self._marking = False
        self._update_pick_button()

    def _update_pick_button(self):
        self.pick_btn.setVisible(self.mode.checkedId() == 0)
        picked = self.preview.page + 1 in self.selected_pages()
        self.pick_btn.setText("✓ Picked" if picked else "Pick this page")

    # ---- summary
    def _plan(self) -> tuple[bool, str]:
        m = self.mode.checkedId()
        if m == 2:
            return True, f"{self.count} PDFs, one per page"
        if m == 1:
            n = self.every.value()
            parts = pages.chunks(self.count, n)
            if len(parts) == 1:
                return False, f"That's all {self.count} pages in one PDF. Pick a smaller number."
            return True, f"{len(parts)} PDFs of up to {n} page{'s' if n != 1 else ''}"
        if not self.ranges.text().strip():
            return False, "Pick some pages"
        try:
            ranges = self._parsed()
        except UserError as e:
            return False, str(e)
        total = len(pages.pages_in(ranges))
        if self.output.checkedId() == 1:
            return True, f"1 PDF with {total} page{'s' if total != 1 else ''}  ·  {pages.compact(ranges)}"
        n = len(ranges)
        return True, f"{n} PDF{'s' if n != 1 else ''}  ·  " + "  ·  ".join(
            f"page {a}" if a == b else f"pages {a}-{b}" for a, b in ranges[:6]) + (" …" if n > 6 else "")

    def _update(self):
        m = self.mode.checkedId()
        self.pick_box.setVisible(m == 0)
        self.every_box.setVisible(m == 1)
        self.hint.setText("Click a page to see it. Tick the pages you want, or type them above." if m == 0
                          else "Click a page to see it. The label shows which new PDF it goes into.")
        self._mark_pages()
        ok, text = self._plan()
        self.summary.setText(text)
        if self.primary_btn:
            combine = m == 0 and self.output.checkedId() == 1
            self.primary_btn.setText("Extract" if combine else "Split")
            self.primary_btn.setEnabled(ok)

    # ---- save
    def save(self):
        src, m = self.path, self.mode.checkedId()
        if m == 2:
            ranges, combine = pages.chunks(self.count, 1), False
        elif m == 1:
            ranges, combine = pages.chunks(self.count, self.every.value()), False
        else:
            try:
                ranges = self._parsed()
            except UserError as e:
                self.summary.setText(str(e))
                return
            combine = self.output.checkedId() == 1
        working = "Extracting pages…" if combine else "Splitting…"
        self.run(lambda: pages.split_ranges(src, ranges, combine), working)
