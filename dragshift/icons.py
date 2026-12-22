"""The app's icons, drawn from short recipes so they stay sharp at any size and take any colour.

Every icon sits on a 24 × 24 grid with the same line weight. A recipe is a list of steps:
  M x y      start a line          L x y            straight line to
  C x y x y x y   curve to         Z                close the shape
  R x y w h r     rounded box      O x y r          circle
  A x y r from sweep    part of a circle (degrees, anticlockwise from 3 o'clock)
  F          fill the shapes that follow instead of outlining them"""
from __future__ import annotations

from PySide6.QtCore import QPointF, QRectF, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPainterPath, QPen, QPixmap

WEIGHT = 1.8
ARGS = {"M": 2, "L": 2, "C": 6, "Z": 0, "R": 5, "O": 3, "A": 5, "F": 0}

RECIPES = {
    # tools
    "compress": "M 20 4 L 14 10 M 14 5 L 14 10 L 19 10 M 4 20 L 10 14 M 5 14 L 10 14 L 10 19",
    "resize": "M 14 10 L 20 4 M 15 4 L 20 4 L 20 9 M 10 14 L 4 20 M 4 15 L 4 20 L 9 20",
    "crop": "M 7 2.5 L 7 17 L 21.5 17 M 2.5 7 L 17 7 L 17 21.5",
    "adjust": "M 3.5 7 L 12.5 7 M 18 7 L 20.5 7 O 15.2 7 2.6 M 3.5 17 L 6 17 M 11.5 17 L 20.5 17 O 8.8 17 2.6",
    "pencil": "M 4 20 L 5 15.5 L 16 4.5 L 19.5 8 L 8.5 19 Z M 13.5 7 L 17 10.5",
    "redact": "M 4 5 L 20 5 M 4 19 L 14 19 F R 3 9 18 6 1.5",
    "backdrop": "R 3 3 18 18 4 F R 7.5 7.5 9 9 2",
    "info": "O 12 12 8.8 M 12 11 L 12 16.5 F O 12 7.7 1.15",
    "split": "M 9.5 4 L 5 4 L 5 20 L 9.5 20 M 14.5 4 L 19 4 L 19 20 L 14.5 20 M 12 3 L 12 6 M 12 10.5 L 12 13.5 M 12 18 L 12 21",
    "rotate-right": "A 12 12.5 7.8 40 -300 M 18.6 3.8 L 18.6 8.2 L 14.2 8.2",
    "rotate-left": "A 12 12.5 7.8 140 300 M 5.4 3.8 L 5.4 8.2 L 9.8 8.2",
    "merge": "R 3.5 3.5 11 11 2.5 M 18 9.5 L 18.5 9.5 C 19.7 9.5 20.5 10.3 20.5 11.5 L 20.5 18.5 C 20.5 19.7 19.7 20.5 18.5 20.5 L 11.5 20.5 C 10.3 20.5 9.5 19.7 9.5 18.5 L 9.5 18",
    "lock": "R 5 10.5 14 10 2.5 M 8 10.5 L 8 7.5 C 8 5 9.8 3.3 12 3.3 C 14.2 3.3 16 5 16 7.5 L 16 10.5",
    "unlock": "R 5 10.5 14 10 2.5 M 8 10.5 L 8 7.5 C 8 5 9.8 3.3 12 3.3 C 13.8 3.3 15.2 4.3 15.8 6",
    "extract": "M 13 4 L 6 4 C 4.8 4 4 4.8 4 6 L 4 18 C 4 19.2 4.8 20 6 20 L 18 20 C 19.2 20 20 19.2 20 18 L 20 11 M 4 16.5 L 8.5 12 L 16 20 M 15 9 L 20.5 3.5 M 16 3.5 L 20.5 3.5 L 20.5 8",
    "scissors": "O 6 6.5 2.7 O 6 17.5 2.7 M 8.2 8.1 L 20 17.5 M 8.2 15.9 L 20 6.5",
    "loop": "M 17 2.5 L 20.5 6 L 17 9.5 M 20.5 6 L 7.5 6 C 5.3 6 3.5 7.8 3.5 10 L 3.5 11 M 7 21.5 L 3.5 18 L 7 14.5 M 3.5 18 L 16.5 18 C 18.7 18 20.5 16.2 20.5 14 L 20.5 13",
    "mute": "M 4 9.5 L 7.5 9.5 L 12 5.5 L 12 18.5 L 7.5 14.5 L 4 14.5 Z M 16 9.5 L 21 14.5 M 21 9.5 L 16 14.5",
    "volume": "M 4 9.5 L 7.5 9.5 L 12 5.5 L 12 18.5 L 7.5 14.5 L 4 14.5 Z A 12 12 4 -42 84 A 12 12 8 -45 90",
    "camera": "M 4.5 7.5 L 8 7.5 L 9.5 5 L 14.5 5 L 16 7.5 L 19.5 7.5 C 20.5 7.5 21 8 21 9 L 21 17.5 C 21 18.5 20.5 19 19.5 19 L 4.5 19 C 3.5 19 3 18.5 3 17.5 L 3 9 C 3 8 3.5 7.5 4.5 7.5 Z O 12 13 3.4",
    "join": "R 3 7 6.5 10 2 R 14.5 7 6.5 10 2 M 9.5 12 L 14.5 12",
    "text-cursor": "M 3.5 18 L 8 6 L 12.5 18 M 5 14.2 L 11 14.2 M 18 5 L 18 19 M 15.8 4 C 17 4 18 4.4 18 5.4 C 18 4.4 19 4 20.2 4 M 15.8 20 C 17 20 18 19.6 18 18.6 C 18 19.6 19 20 20.2 20",
    # drawing
    "arrow": "M 5 19 L 19 5 M 10 5 L 19 5 L 19 14",
    "box": "R 4 5.5 16 13 1.5",
    "circle": "O 12 12 8",
    "pen": "M 3.5 16 C 6 8 9 6 10.5 8.5 C 12 11.5 8.5 16.5 11 17.5 C 13.5 18.5 16 11.5 20.5 10.5",
    "marker": "M 5 20 L 19 20 M 8.5 15.5 L 7.5 11.5 L 14.5 4.5 L 18.5 8.5 L 11.5 15.5 Z",
    "text": "M 5 8 L 5 5 L 19 5 L 19 8 M 12 5 L 12 19 M 9 19 L 15 19",
    "step": "O 12 12 8.8 M 10 9.8 L 12.4 8 L 12.4 16.2",
    # actions
    "undo": "M 8.5 4.5 L 4 9 L 8.5 13.5 M 4 9 L 14.5 9 C 17.8 9 20 11.2 20 14.2 C 20 17.2 17.8 19.5 14.5 19.5 L 11 19.5",
    "redo": "M 15.5 4.5 L 20 9 L 15.5 13.5 M 20 9 L 9.5 9 C 6.2 9 4 11.2 4 14.2 C 4 17.2 6.2 19.5 9.5 19.5 L 13 19.5",
    "flip-h": "M 12 3 L 12 21 M 8.5 7 L 8.5 17 L 3 17 Z M 15.5 7 L 15.5 17 L 21 17 Z",
    "flip-v": "M 3 12 L 21 12 M 7 8.5 L 17 8.5 L 17 3 Z M 7 15.5 L 17 15.5 L 17 21 Z",
    "wand": "M 4 20 L 14.5 9.5 M 17.5 3 L 17.5 7 M 15.5 5 L 19.5 5 M 20.5 11.5 L 20.5 14.5 M 19 13 L 22 13 M 9.5 3.5 L 9.5 6.5 M 8 5 L 11 5",
    "compare": "R 3.5 5 17 14 2.5 M 12 3 L 12 21 F R 12 5 8.5 14 2",
    "trash": "M 4 6.5 L 20 6.5 M 9 6.5 L 9 4 L 15 4 L 15 6.5 M 6 6.5 L 7 20 L 17 20 L 18 6.5 M 10 10.5 L 10.3 16 M 14 10.5 L 13.7 16",
    "copy": "R 8.5 8.5 12 12 2.5 M 5.5 15.5 C 4.3 15.5 3.5 14.7 3.5 13.5 L 3.5 5.5 C 3.5 4.3 4.3 3.5 5.5 3.5 L 13.5 3.5 C 14.7 3.5 15.5 4.3 15.5 5.5",
    "pin": "M 12 21 C 8 16.5 5.5 13.3 5.5 9.8 C 5.5 6 8.4 3.3 12 3.3 C 15.6 3.3 18.5 6 18.5 9.8 C 18.5 13.3 16 16.5 12 21 Z O 12 9.8 2.4",
    "palette": "M 12 3.5 C 9 7.5 6 10.6 6 14.3 C 6 17.9 8.6 20.5 12 20.5 C 15.4 20.5 18 17.9 18 14.3 C 18 10.6 15 7.5 12 3.5 Z",
    "plus": "M 12 5 L 12 19 M 5 12 L 19 12",
    "minus": "M 5 12 L 19 12",
    "check": "M 5 12.8 L 9.8 17.5 L 19 7.2",
    "close": "M 6.5 6.5 L 17.5 17.5 M 17.5 6.5 L 6.5 17.5",
    "alert": "M 12 4 L 21 19.5 L 3 19.5 Z M 12 10 L 12 14 F O 12 16.8 1.1",
    "left": "M 14.5 5.5 L 8 12 L 14.5 18.5",
    "right": "M 9.5 5.5 L 16 12 L 9.5 18.5",
    "up": "M 5.5 14.5 L 12 8 L 18.5 14.5",
    "down": "M 5.5 9.5 L 12 16 L 18.5 9.5",
}


def paths(name: str) -> tuple[QPainterPath, QPainterPath]:
    """(outlined, filled) shapes of an icon on the 24 × 24 grid."""
    outline, solid = QPainterPath(), QPainterPath()
    path, words = outline, RECIPES[name].split()
    i = 0
    while i < len(words):
        op = words[i]
        v = [float(x) for x in words[i + 1:i + 1 + ARGS[op]]]
        i += 1 + len(v)
        if op == "M":
            path.moveTo(*v)
        elif op == "L":
            path.lineTo(*v)
        elif op == "C":
            path.cubicTo(*v)
        elif op == "Z":
            path.closeSubpath()
        elif op == "R":
            path.addRoundedRect(QRectF(*v[:4]), v[4], v[4])
        elif op == "O":
            path.addEllipse(QPointF(v[0], v[1]), v[2], v[2])
        elif op == "A":
            r = QRectF(v[0] - v[2], v[1] - v[2], 2 * v[2], 2 * v[2])
            path.arcMoveTo(r, v[3])
            path.arcTo(r, v[3], v[4])
        else:
            path = solid
    return outline, solid


def paint(p: QPainter, name: str, rect: QRectF, color: QColor, weight: float = WEIGHT) -> None:
    outline, solid = paths(name)
    p.save()
    p.setRenderHint(QPainter.Antialiasing)
    p.translate(rect.topLeft())
    p.scale(rect.width() / 24, rect.height() / 24)
    p.strokePath(outline, QPen(color, weight, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
    p.fillPath(solid, color)
    p.restore()


def pixmap(name: str, size: int, color: QColor, ratio: float = 2.0, gap: int = 0) -> QPixmap:
    """`gap` leaves empty space on the right, before a button's text."""
    pm = QPixmap(round((size + gap) * ratio), round(size * ratio))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    paint(p, name, QRectF(0, 0, pm.height(), pm.height()), color)
    p.end()
    pm.setDevicePixelRatio(ratio)
    return pm


def icon(name: str, size: int, color: str, off: str, gap: int = 0) -> QIcon:
    ic = QIcon()
    for ratio in (1.0, 2.0, 3.0):
        ic.addPixmap(pixmap(name, size, QColor(color), ratio, gap), QIcon.Normal)
        ic.addPixmap(pixmap(name, size, QColor(off), ratio, gap), QIcon.Disabled)
    return ic
