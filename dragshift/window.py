"""The window every tool lives in, and the image view the editors share.

Windows use the computer's own title bar, so moving, snapping, resizing and closing work the way
people expect on Mac, Windows and Linux, and follow its light or dark setting."""
from __future__ import annotations

import sys

import shiboken6
from PySide6.QtCore import QPointF, QRectF, Qt, Signal
from PySide6.QtGui import QColor, QGuiApplication, QImage, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtWidgets import QAbstractButton, QAbstractSpinBox, QLayout, QLineEdit, QPushButton, QVBoxLayout, QWidget

from . import theme
from .widgets import FileLabel, set_icon

MARGIN = 20


class GlassWindow(QWidget):
    """Top-level window. Put content in `self.body`. `compact` windows are always exactly as tall
    as what's in them; the others can be resized."""

    def __init__(self, title: str, parent=None, size=(760, 640), compact: bool = False):
        super().__init__(parent)
        self.setWindowTitle(f"{title} — DragShift")
        self.setWindowFlags(Qt.Window)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setAttribute(Qt.WA_StyledBackground)
        self.setObjectName("window")
        self.setAttribute(Qt.WA_ContentsMarginsRespectsSafeArea, False)     # the title bar already keeps clear of the notch
        self.compact = compact
        self._placed = False
        self.body = QVBoxLayout(self)
        self.body.setContentsMargins(MARGIN, 14, MARGIN, MARGIN)
        self.body.setSpacing(12)
        if compact:
            strut = QWidget()                 # keeps the width while the height follows the content
            strut.setFixedSize(size[0] - 2 * MARGIN, 0)
            self.body.addWidget(strut)
            self.body.setContentsMargins(MARGIN, 2, MARGIN, MARGIN)     # the strut brings its own gap
            self.body.setSizeConstraint(QLayout.SetFixedSize)
        else:
            self.resize(*size)
        QShortcut(QKeySequence.Close, self, activated=self.close)
        self.setStyleSheet(theme.qss())
        QGuiApplication.styleHints().colorSchemeChanged.connect(self._recolor)

    def _recolor(self, *_):
        """The computer switched between light and dark."""
        self.setStyleSheet(theme.qss())
        for b in self.findChildren(QPushButton):
            if b.property("glyph"):
                set_icon(b, b.property("glyph"))
        for l in self.findChildren(FileLabel):
            l.recolor()
        self._title_bar()
        self.update()

    def _title_bar(self):
        if sys.platform == "darwin" and self.isVisible():
            from . import platform_mac
            platform_mac.blend_title_bar(self, theme.current().surface)

    def _adopt(self):
        """Give every widget to its parent. One put in a row before the row was in the window still
        counts as Python's own, and would be deleted twice (a crash) if the app quits meanwhile."""
        for w in self.findChildren(QWidget):
            if shiboken6.ownedByPython(w):
                w.setParent(w.parentWidget())

    # ---- window behaviour
    def _place(self):
        """Centre on the screen the pointer is on."""
        from PySide6.QtGui import QCursor
        scr = (QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()).availableGeometry()
        if self.compact:
            self.layout().activate()
        else:
            self.resize(min(self.width(), scr.width() - 40), min(self.height(), scr.height() - 60))
        self.move(scr.center() - self.rect().center())
        self._placed = True

    def present(self):
        """Place the window, then bring it to the front."""
        self._place()
        self.show()
        if sys.platform == "darwin":
            from . import platform_mac
            platform_mac.activate()   # menu-bar apps aren't brought forward automatically
        self.raise_()
        self.activateWindow()

    def showEvent(self, e):
        super().showEvent(e)
        if not self._placed:
            self._place()
        for b in self.findChildren(QAbstractButton):
            if b.focusPolicy() == Qt.StrongFocus:
                b.setFocusPolicy(Qt.TabFocus)      # a click shouldn't leave a focus ring behind; Tab still does
        for s in self.findChildren(QAbstractSpinBox):
            s.findChild(QLineEdit).setTextMargins(6, 0, 0, 0)      # stylesheet padding doesn't reach it
        self._title_bar()
        self._adopt()

    def closeEvent(self, e):
        self._adopt()
        super().closeEvent(e)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.close()
        else:
            super().keyPressEvent(e)


class ImageView(QWidget):
    """Shows an image scaled to fit, with helpers to map between widget and image coords.
    Subclasses override `paint_overlay` and the mouse hooks."""

    changed = Signal()

    def __init__(self, image: QImage, parent=None):
        super().__init__(parent)
        self.setMinimumSize(320, 240)
        self.setMouseTracking(True)
        self.set_image(image)

    def set_image(self, image: QImage):
        self.image = image
        self.pix = QPixmap.fromImage(image)
        self.update()

    # geometry
    def target_rect(self) -> QRectF:
        if self.image.isNull():
            return QRectF()
        avail = QRectF(self.rect()).adjusted(10, 10, -10, -10)
        s = min(avail.width() / self.image.width(), avail.height() / self.image.height())
        w, h = self.image.width() * s, self.image.height() * s
        return QRectF(avail.center().x() - w / 2, avail.center().y() - h / 2, w, h)

    def scale(self) -> float:
        t = self.target_rect()
        return t.width() / max(1, self.image.width())

    def to_image(self, pt: QPointF) -> QPointF:
        t = self.target_rect()
        s = self.scale() or 1
        return QPointF((pt.x() - t.left()) / s, (pt.y() - t.top()) / s)

    def to_widget(self, pt: QPointF) -> QPointF:
        t = self.target_rect()
        s = self.scale()
        return QPointF(t.left() + pt.x() * s, t.top() + pt.y() * s)

    def rect_to_widget(self, r: QRectF) -> QRectF:
        a = self.to_widget(r.topLeft())
        b = self.to_widget(r.bottomRight())
        return QRectF(a, b)

    def clamp_image(self, pt: QPointF) -> QPointF:
        return QPointF(min(max(pt.x(), 0), self.image.width()), min(max(pt.y(), 0), self.image.height()))

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.setRenderHint(QPainter.Antialiasing)
        t = self.target_rect()
        # a grey tint so see-through parts show
        p.fillRect(t, QColor(128, 128, 128, 40))
        p.drawPixmap(t, self.pix, QRectF(self.pix.rect()))
        self.paint_overlay(p, t)

    def paint_overlay(self, p: QPainter, t: QRectF):
        pass
