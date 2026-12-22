"""Small building blocks shared by every window."""
from __future__ import annotations

from html import escape
from typing import Callable

from PySide6.QtCore import QPointF, QRectF, QSize, Qt
from PySide6.QtGui import QBrush, QColor, QImage, QLinearGradient, QPainter, QPen, QPixmap
from PySide6.QtWidgets import (QAbstractButton, QButtonGroup, QFrame, QGridLayout, QHBoxLayout, QLabel, QPushButton,
                               QSizePolicy, QSlider, QVBoxLayout, QWidget)

from . import icons, theme

ICON = 16
PANEL_WIDTH = 288


# ---------------------------------------------------------------- text
def section(text: str) -> QLabel:
    l = QLabel(text)
    l.setObjectName("section")
    return l


def note(text: str = "") -> QLabel:
    l = QLabel(text)
    l.setObjectName("dim")
    l.setWordWrap(True)
    return l


class FileLabel(QLabel):
    """"name  ·  size  ·  …" with the name standing out. `text()` stays plain."""
    SEP = "  ·  "

    def __init__(self, text: str = ""):
        super().__init__()
        self._plain = ""
        self.setTextFormat(Qt.RichText)
        self.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._plain = text
        self.recolor()

    def recolor(self) -> None:
        name, _, facts = self._plain.partition(self.SEP)
        dim = theme.current().dim
        rest = f'<span style="color:{dim}">&nbsp;&nbsp;{escape(facts.replace(self.SEP, " · "))}</span>' if facts else ""
        super().setText(f"<b>{escape(name)}</b>{rest}")
        self.setAccessibleName(self._plain)

    def text(self) -> str:
        return self._plain


# ---------------------------------------------------------------- buttons
def set_icon(b: QAbstractButton, name: str) -> None:
    c = theme.current()
    b.setProperty("glyph", name)
    gap = 3 if b.text() else 0
    b.setIcon(icons.icon(name, ICON, c.text, c.off, gap))
    b.setIconSize(QSize(ICON + gap, ICON))


def button(text: str, on_click: Callable | None = None, icon: str = "", tip: str = "", checkable: bool = False) -> QPushButton:
    b = QPushButton(text)
    b.setCheckable(checkable)
    if icon:
        set_icon(b, icon)
    if tip:
        b.setToolTip(tip)
    if on_click is not None:
        b.clicked.connect(on_click)
    return b


def icon_button(icon: str, name: str, on_click: Callable | None = None, checkable: bool = False, tip: str = "") -> QPushButton:
    """A button with only a picture. `name` is what screen readers say, and its tooltip."""
    b = button("", on_click, icon, tip or name, checkable)
    b.setObjectName("icon")
    b.setAccessibleName(name)
    return b


def toggle_row(labels: list[str], checked: int = 0, columns: int = 0,
               glyphs: list[str] | None = None) -> tuple[QHBoxLayout, QButtonGroup]:
    """One choice out of several, joined together. `columns` folds a long list over several lines."""
    frame = QFrame()
    frame.setObjectName("choice")
    grid = QGridLayout(frame)
    grid.setContentsMargins(2, 2, 2, 2)
    grid.setSpacing(2)
    row = QHBoxLayout()
    row.setSpacing(8)
    grp = QButtonGroup(row)
    grp.setExclusive(True)
    per_line = columns or len(labels)
    for i, t in enumerate(labels):
        b = button(t, icon=glyphs[i] if glyphs else "", checkable=True)
        b.setChecked(i == checked)
        grp.addButton(b, i)
        grid.addWidget(b, i // per_line, i % per_line)
    row.addWidget(frame, 1 if columns else 0)
    if not columns:
        row.addStretch(1)
    return row, grp


class Swatch(QPushButton):
    """A round colour. The picked one gets a ring, so it shows on any colour."""

    def __init__(self, colors: list[str], name: str):
        super().__init__()
        self.colors = colors
        self.setCheckable(True)
        self.setFixedSize(28, 28)
        self.setToolTip(name)
        self.setAccessibleName(name)

    def paintEvent(self, e):
        c = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        mid = QRectF(self.rect()).center()
        g = QLinearGradient(0, 0, self.width(), self.height())
        for i, col in enumerate(self.colors):
            g.setColorAt(i / max(1, len(self.colors) - 1), QColor(col))
        p.setBrush(QBrush(g))
        p.setPen(QPen(QColor(c.dim if self.underMouse() else c.line), 1))
        p.drawEllipse(mid, 9.5, 9.5)
        if self.isChecked() or self.hasFocus():
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(c.accent), 2))
            p.drawEllipse(mid, 12.5, 12.5)


# ---------------------------------------------------------------- sliders
class Slider(QSlider):
    """The blue part starts at the neutral value, so "no change" looks like no change."""

    def __init__(self, lo: int, hi: int, val: int, neutral: int | None = None):
        super().__init__(Qt.Horizontal)
        self.setRange(lo, hi)
        self.setValue(val)
        self.neutral = neutral if neutral is not None else (0 if lo < 0 < hi else lo)
        self.setMinimumHeight(22)

    def _x(self, v: int) -> float:
        room = self.width() - 18
        return 9 + room * (v - self.minimum()) / max(1, self.maximum() - self.minimum())

    def mousePressEvent(self, e):
        """Jump to where you click, then drag from there."""
        if e.button() == Qt.LeftButton:
            self.setSliderDown(True)
            self._to(e.position().x())

    def mouseMoveEvent(self, e):
        if self.isSliderDown():
            self._to(e.position().x())

    def mouseReleaseEvent(self, e):
        self.setSliderDown(False)

    def mouseDoubleClickEvent(self, e):
        if self.minimum() < self.neutral:
            self.setValue(self.neutral)

    def _to(self, x: float):
        k = (x - 9) / max(1, self.width() - 18)
        self.setValue(round(self.minimum() + min(max(k, 0.0), 1.0) * (self.maximum() - self.minimum())))

    def paintEvent(self, e):
        c = theme.current()
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        y, x, x0 = self.height() / 2, self._x(self.value()), self._x(self.neutral)
        p.setBrush(QColor(c.chosen if c.name == "dark" else c.control_down))
        p.drawRoundedRect(QRectF(9, y - 2, self.width() - 18, 4), 2, 2)
        if self.isEnabled():
            p.setBrush(QColor(c.accent))
            p.drawRoundedRect(QRectF(min(x, x0), y - 2, abs(x - x0), 4), 2, 2)
        if self.minimum() < self.neutral:
            p.setBrush(QColor(c.off))
            p.drawRoundedRect(QRectF(x0 - 1, y - 5, 2, 10), 1, 1)
        p.setBrush(QColor("#ffffff"))
        p.setPen(QPen(QColor(c.accent), 2) if self.hasFocus() else QPen(QColor(0, 0, 0, 60), 1))
        p.drawEllipse(QPointF(x, y), 8, 8)


def slider(lo: int, hi: int, val: int, neutral: int | None = None) -> Slider:
    return Slider(lo, hi, val, neutral)


def slider_row(grid: QGridLayout, r: int, label: str, s: QSlider, fmt: Callable[[int], str]) -> QLabel:
    grid.addWidget(QLabel(label), r, 0)
    grid.addWidget(s, r, 1)
    grid.setColumnStretch(1, 1)
    s.setAccessibleName(label)
    val = QLabel(fmt(s.value()))
    val.setObjectName("dim")
    val.setMinimumWidth(44)
    val.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
    s.valueChanged.connect(lambda v: val.setText(fmt(v)))
    grid.addWidget(val, r, 2)
    return val


# ---------------------------------------------------------------- layout
def rule() -> QFrame:
    f = QFrame()
    f.setObjectName("rule")
    return f


def well(*widgets: QWidget) -> QFrame:
    """The quiet area that a picture or page sits in."""
    f = QFrame()
    f.setObjectName("well")
    v = QVBoxLayout(f)
    v.setContentsMargins(4, 4, 4, 4)
    v.setSpacing(4)
    for w in widgets:
        v.addWidget(w, 1 if w is widgets[0] else 0)
    return f


def side_panel() -> tuple[QWidget, QVBoxLayout]:
    """The column of controls beside a picture."""
    w = QWidget()
    w.setFixedWidth(PANEL_WIDTH)
    v = QVBoxLayout(w)
    v.setContentsMargins(0, 0, 0, 0)
    v.setSpacing(8)
    return w, v


def card(rows: list[tuple[str, QWidget | QHBoxLayout]]) -> QFrame:
    """Label on the left, control on the right, a hairline between rows."""
    f = QFrame()
    f.setObjectName("card")
    v = QVBoxLayout(f)
    v.setContentsMargins(14, 6, 10, 6)
    v.setSpacing(6)
    for i, (label, control) in enumerate(rows):
        if i:
            v.addWidget(rule())
        h = QHBoxLayout()
        h.setContentsMargins(0, 2, 0, 2)
        if label:
            h.addWidget(QLabel(label))
            h.addStretch(1)
        if isinstance(control, QWidget):
            h.addWidget(control)
        else:
            h.addLayout(control)
        v.addLayout(h)
    return f


def fit_image(label: QLabel, img: QImage, margin: int = 16) -> None:
    """Show `img` as large as it fits, sharp on high-resolution screens."""
    k = label.devicePixelRatioF()
    room = QSize(round((label.width() - margin) * k), round((label.height() - margin) * k))
    if room.width() < 1 or room.height() < 1:
        return
    pm = QPixmap.fromImage(img).scaled(room, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    pm.setDevicePixelRatio(k)
    label.setPixmap(pm)
