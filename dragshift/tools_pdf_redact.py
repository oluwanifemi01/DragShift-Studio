"""PDF Redact window (search, detect private details, or drag boxes) and the Unlock window."""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt, QTimer
from PySide6.QtGui import QColor, QImage, QKeySequence, QPen, QShortcut
from PySide6.QtWidgets import (QCheckBox, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,
                               QPushButton, QVBoxLayout)

from . import pdf_redact
from .convert import fitz
from .pdf_redact import PATTERNS, Match
from .tools import ToolWindow, section
from .util import UserError
from .window import ImageView

ZOOM = 1.8                     # preview pixels per point

LIST_QSS = """
QListWidget { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14);
              border-radius: 12px; padding: 4px; outline: none; }
QListWidget::item { color: white; border-radius: 6px; padding: 4px; }
QListWidget::item:selected { background: rgba(120,170,255,0.38); }
QListWidget::indicator { width: 15px; height: 15px; border-radius: 4px; border: 1px solid rgba(255,255,255,0.55); }
QListWidget::indicator:checked { background: #ff6f7d; }
"""


def render_page(page, zoom: float = ZOOM) -> QImage:
    pix = page.get_pixmap(matrix=fitz.Matrix(zoom, zoom), alpha=False)
    return QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()


# ---------------------------------------------------------------- page view
class PageView(ImageView):
    """A page with the areas to redact on top. Dragging draws a new box."""

    def __init__(self, owner: "PdfRedactWindow"):
        super().__init__(QImage())
        self.owner = owner
        self.cur: QRectF | None = None
        self._a = QPointF()
        self.setCursor(Qt.CrossCursor)

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton and self.target_rect().contains(e.position()):
            self._a = self.clamp_image(self.to_image(e.position()))
            self.cur = QRectF(self._a, self._a)

    def mouseMoveEvent(self, e):
        if self.cur is not None:
            self.cur = QRectF(self._a, self.clamp_image(self.to_image(e.position()))).normalized()
            self.update()

    def mouseReleaseEvent(self, e):
        cur, self.cur = self.cur, None
        if cur is not None and cur.width() > 3 and cur.height() > 3:
            self.owner.add_box(tuple(v / ZOOM for v in (cur.left(), cur.top(), cur.right(), cur.bottom())))
        self.update()

    def paint_overlay(self, p, t):
        for box, ticked, current in self.owner.areas_on_page():
            r = self.rect_to_widget(QRectF(box[0] * ZOOM, box[1] * ZOOM, (box[2] - box[0]) * ZOOM,
                                           (box[3] - box[1]) * ZOOM)).adjusted(-1, -1, 1, 1)
            p.setPen(QPen(QColor("#4f9dff" if current else "#ff5f6d"), 2 if current else 1.2,
                          Qt.SolidLine if ticked else Qt.DashLine))
            p.setBrush(QColor(0, 0, 0, 150) if ticked else Qt.NoBrush)
            p.drawRect(r)
        if self.cur is not None:
            p.setPen(QPen(QColor("#ff5f6d"), 1.5, Qt.DashLine))
            p.setBrush(QColor(0, 0, 0, 90))
            p.drawRect(self.rect_to_widget(self.cur))


# ---------------------------------------------------------------- Redact
class PdfRedactWindow(ToolWindow):
    tool_name = "Redact"

    def __init__(self, path, notify):
        super().__init__("Redact PDF", path, notify, size=(1020, 760))
        with pdf_redact.open_upright(self.path) as doc:      # work on a copy in memory: Windows locks open files
            self.doc = fitz.open("pdf", doc.tobytes())
        self.pages = [pdf_redact.page_text(p) for p in self.doc]
        self.page = 0
        self.destroyed.connect(lambda *_, d=self.doc: d.close())
        n = len(self.pages)
        self.subtitle.setText(f"{self.subtitle.text()}  ·  {n} page{'s' if n != 1 else ''}")

        row = QHBoxLayout()
        left = QVBoxLayout()
        self.view = PageView(self)
        left.addWidget(self.view, 1)
        nav = QHBoxLayout()
        self.prev, self.next = QPushButton("‹"), QPushButton("›")
        self.where = QLabel()
        for w in (self.prev, self.where, self.next):
            nav.addWidget(w)
        nav.insertStretch(0, 1)
        nav.addStretch(1)
        left.addLayout(nav)
        row.addLayout(left, 1)
        row.addLayout(self._side())
        self.body.addLayout(row, 1)

        self.body.addLayout(self.footer("Save redacted copy", self.save))
        self.prev.clicked.connect(lambda: self.show_page(self.page - 1))
        self.next.clicked.connect(lambda: self.show_page(self.page + 1))
        QShortcut(QKeySequence.Undo, self, activated=self.undo_box)
        self.show_page(0)
        self._update()
        QTimer.singleShot(0, self.query.setFocus)

    def _side(self) -> QVBoxLayout:
        side = QVBoxLayout()
        side.addWidget(section("Find a name, number or phrase"))
        r = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setPlaceholderText("Type it, then press Enter")
        self.find_btn = QPushButton("Find all")
        r.addWidget(self.query, 1)
        r.addWidget(self.find_btn)
        side.addLayout(r)
        side.addWidget(section("Detect private details"))
        self.kinds: dict[str, QCheckBox] = {}
        for k in PATTERNS:
            self.kinds[k] = QCheckBox(k)
            self.kinds[k].toggled.connect(lambda on, k=k: self._toggle_kind(k, on))
            side.addWidget(self.kinds[k])
        side.addWidget(section("Will be removed"))
        self.list = QListWidget()
        self.list.setFixedWidth(300)
        self.list.setStyleSheet(LIST_QSS)
        side.addWidget(self.list, 1)
        self.hint = QLabel()
        self.hint.setObjectName("dim")
        self.hint.setWordWrap(True)
        self.hint.setFixedWidth(300)
        side.addWidget(self.hint)
        self.find_btn.clicked.connect(self.search)
        self.list.itemChanged.connect(lambda *_: self._update())
        self.list.currentItemChanged.connect(lambda item, _old: self._jump(item))
        return side

    # ---- pages
    def show_page(self, n: int):
        self.page = min(max(n, 0), len(self.pages) - 1)
        self.view.set_image(render_page(self.doc[self.page]))
        self.where.setText(f"Page {self.page + 1} of {len(self.pages)}")
        self.prev.setEnabled(self.page > 0)
        self.next.setEnabled(self.page < len(self.pages) - 1)

    def _jump(self, item):
        if item is not None and item.data(Qt.UserRole)[1] != self.page:
            self.show_page(item.data(Qt.UserRole)[1])
        self.view.update()

    # ---- the list: each row holds (kind, page, Match or box)
    def _rows(self) -> list[QListWidgetItem]:
        return [self.list.item(i) for i in range(self.list.count())]

    def _add(self, kind: str, page: int, payload, label: str):
        item = QListWidgetItem(f"p. {page + 1}   {label}")
        item.setData(Qt.UserRole, (kind, page, payload))
        item.setFlags(item.flags() | Qt.ItemIsUserCheckable)
        item.setCheckState(Qt.Checked)
        self.list.addItem(item)
        return item

    def _add_matches(self, matches: list[Match]) -> int:
        have = {r.data(Qt.UserRole)[2].rects for r in self._rows() if r.data(Qt.UserRole)[0] != "Box"}
        fresh = [m for m in matches if m.rects not in have]
        for m in fresh:
            self._add(m.kind, m.page, m, m.text)
        self._update()
        if fresh and all(m.page != self.page for m in fresh):
            self.show_page(fresh[0].page)
        return len(fresh)

    def search(self):
        text = self.query.text().strip()
        if not text:
            return
        found = pdf_redact.find_text(self.pages, text)
        self._add_matches(found)
        n = len(found)
        self.hint.setText(f"“{text}”: found {n} time{'s' if n != 1 else ''}." + self._note() if n
                          else f"“{text}” wasn't found." + self._note())
        self.query.selectAll()

    def _toggle_kind(self, kind: str, on: bool):
        if on:
            self._add_matches(pdf_redact.find_patterns(self.pages, [kind]))
        else:
            for i in reversed(range(self.list.count())):
                if self.list.item(i).data(Qt.UserRole)[0] == kind:
                    self.list.takeItem(i)
        self._update()

    def add_box(self, box):
        self.list.setCurrentItem(self._add("Box", self.page, box, "Drawn box"))
        self._update()

    def undo_box(self):
        for i in reversed(range(self.list.count())):
            if self.list.item(i).data(Qt.UserRole)[0] == "Box":
                self.list.takeItem(i)
                break
        self._update()

    def areas_on_page(self):
        """(box, ticked, selected) for everything listed on the page being shown."""
        for item in self._rows():
            kind, page, payload = item.data(Qt.UserRole)
            if page == self.page:
                for r in ([payload] if kind == "Box" else payload.rects):
                    yield r, item.checkState() == Qt.Checked, item is self.list.currentItem()

    def chosen(self) -> tuple[list[Match], list]:
        rows = [r.data(Qt.UserRole) for r in self._rows() if r.checkState() == Qt.Checked]
        return [p for k, _, p in rows if k != "Box"], [(n, p) for k, n, p in rows if k == "Box"]

    def _note(self) -> str:
        if not any(p.text.strip() for p in self.pages):
            return " This looks like a scan, so its words can't be searched. Drag boxes over them instead."
        return " Detection can miss things: check every page before you share the copy."

    def _update(self):
        matches, boxes = self.chosen()
        n = len(matches) + len(boxes)
        if self.primary_btn:
            self.primary_btn.setEnabled(n > 0)
            self.primary_btn.setText(f"Remove {n} and save" if n else "Save redacted copy")
        self.hint.setText("Search, tick a type, or drag a box on the page." + self._note())
        self.view.update()

    def _enter(self):
        if self.query.hasFocus():      # Enter searches; it must never save by surprise
            self.search()
        else:
            super()._enter()

    def save(self):
        matches, boxes = self.chosen()
        n, src = len(matches) + len(boxes), self.path
        self.run(lambda: pdf_redact.redact(src, matches, boxes), "Redacting…",
                 extra=f"{n} area{'s' if n != 1 else ''}")


# ---------------------------------------------------------------- Unlock
class UnlockWindow(ToolWindow):
    tool_name = "Unlock"

    def __init__(self, path, notify):
        super().__init__("Unlock PDF", path, notify, size=(520, 270))
        r = QHBoxLayout()
        r.addWidget(QLabel("Password"))
        self.pw = QLineEdit()
        self.pw.setEchoMode(QLineEdit.Password)
        r.addWidget(self.pw, 1)
        self.body.addLayout(r)
        self.msg = QLabel("Saves a copy that opens without a password. You need to know the current one.")
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        self.body.addWidget(self.msg)
        self.body.addStretch(1)
        self.body.addLayout(self.footer("Unlock", self.save))
        self.pw.textChanged.connect(lambda t: self.primary_btn.setEnabled(bool(t)))
        self.primary_btn.setEnabled(False)
        QTimer.singleShot(0, self.pw.setFocus)

    def save(self):
        src, pw = self.path, self.pw.text()
        try:
            pdf_redact.check_password(src, pw)
        except UserError as e:         # stay open so it can be retyped
            self.msg.setText(str(e))
            self.pw.selectAll()
            return
        self.run(lambda: pdf_redact.unlock(src, pw), "Unlocking…")
