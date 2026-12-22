"""A large view of one PDF page, with next, previous and zoom."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QEvent, Qt, QTimer, Signal
from PySide6.QtGui import QImage, QPixmap
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QScrollArea, QVBoxLayout, QWidget

from .convert import fitz, open_pdf

ZOOM_STEP = 1.4
ZOOM_RANGE = (0.2, 5.0)
MAX_PIXELS = 40_000_000        # a poster-sized page zoomed right in would otherwise fill the memory


class PagePreview(QWidget):
    turned = Signal(int)       # the page now showing (0-based), after a next/previous click

    def __init__(self, path: str | Path):
        super().__init__()
        self.doc = open_pdf(path, in_memory=True)
        self.count = self.doc.page_count
        self.page = 0
        self.zoom: float | None = None       # None = fit the whole page
        self.destroyed.connect(lambda *_, d=self.doc: d.close())
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        self.bar = QHBoxLayout()
        self.where = QLabel()
        self.back_btn = self._button("‹", "Previous page", lambda: self._turn(-1))
        self.next_btn = self._button("›", "Next page", lambda: self._turn(1))
        self.zoom_out = self._button("−", "Zoom out", lambda: self._scale(1 / ZOOM_STEP))
        self.fit_btn = self._button("Fit", "Show the whole page", self._fit)
        self.zoom_in = self._button("+", "Zoom in", lambda: self._scale(ZOOM_STEP))
        for w in (self.back_btn, self.where, self.next_btn):
            self.bar.addWidget(w)
        self.bar.addStretch(1)
        for w in (self.zoom_out, self.fit_btn, self.zoom_in):
            self.bar.addWidget(w)
        v.addLayout(self.bar)
        self.paper = QLabel()
        self.paper.setAlignment(Qt.AlignCenter)
        self.area = QScrollArea()
        self.area.setWidget(self.paper)
        self.area.setAlignment(Qt.AlignCenter)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.setStyleSheet("QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; }")
        self.area.viewport().installEventFilter(self)
        v.addWidget(self.area, 1)
        self._resized = QTimer(self, singleShot=True, interval=60)
        self._resized.timeout.connect(self._draw)
        self.show_page(0)

    def _button(self, text: str, tip: str, on_click) -> QPushButton:
        b = QPushButton(text)
        b.setToolTip(tip)
        b.setFocusPolicy(Qt.NoFocus)
        b.clicked.connect(lambda *_: on_click())
        return b

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Resize and self.zoom is None:
            self._resized.start()
        elif e.type() == QEvent.Wheel and e.modifiers() & Qt.ControlModifier:
            self._scale(ZOOM_STEP if e.angleDelta().y() > 0 else 1 / ZOOM_STEP)
            return True
        return super().eventFilter(obj, e)

    def image(self) -> QImage:
        return self.paper.pixmap().toImage()

    # ---- moving around
    def show_page(self, n: int):
        self.page = min(max(n, 0), self.count - 1)
        self.where.setText(f"Page {self.page + 1} of {self.count}")
        self.back_btn.setEnabled(self.page > 0)
        self.next_btn.setEnabled(self.page < self.count - 1)
        self.area.verticalScrollBar().setValue(0)
        self._draw()

    def _turn(self, by: int):
        self.show_page(self.page + by)
        self.turned.emit(self.page)

    # ---- zoom
    def _fit_zoom(self, rect) -> float:
        room = self.area.viewport().size()
        return max(ZOOM_RANGE[0] / 4, min(room.width() / max(1, rect.width), room.height() / max(1, rect.height)))

    def _scale(self, by: float):
        now = self.zoom or self._fit_zoom(self.doc[self.page].rect)
        self.zoom = min(max(now * by, ZOOM_RANGE[0]), ZOOM_RANGE[1])
        self._draw()

    def _fit(self):
        self.zoom = None
        self._draw()

    def _draw(self):
        try:
            page, ratio = self.doc[self.page], self.devicePixelRatioF()
            k = (self.zoom or self._fit_zoom(page.rect)) * ratio
            k = min(k, (MAX_PIXELS / max(1.0, page.rect.width * page.rect.height)) ** 0.5)
            pix = page.get_pixmap(matrix=fitz.Matrix(k, k), alpha=False)
            pm = QPixmap.fromImage(QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy())
            pm.setDevicePixelRatio(ratio)
            self.paper.setPixmap(pm)
        except Exception:  # noqa: BLE001 - a damaged page can still be split off
            self.paper.setText("This page can't be shown, but it can still be split.")
        self.paper.adjustSize()
