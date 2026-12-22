"""Checks that apply to every window."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import importlib
import pkgutil
import subprocess
import sys

import pytest
from PySide6.QtWidgets import QApplication, QWidget

import dragshift
from dragshift import video
from dragshift.window import GlassWindow

from test_video import make_clip

# Qt calls these on purpose when a subclass defines them
MEANT_TO_BE_REPLACED = {"paintEvent", "showEvent", "hideEvent", "moveEvent", "resizeEvent", "closeEvent", "keyPressEvent",
                        "mousePressEvent", "mouseMoveEvent", "mouseReleaseEvent", "mouseDoubleClickEvent", "wheelEvent",
                        "enterEvent", "leaveEvent", "dragEnterEvent", "dragMoveEvent", "dragLeaveEvent", "dropEvent",
                        "eventFilter", "event", "sizeHint", "minimumSizeHint", "changeEvent", "focusInEvent",
                        "focusOutEvent", "contextMenuEvent", "staticMetaObject"}


def widget_classes():
    for m in pkgutil.iter_modules(dragshift.__path__):
        if not m.name.startswith(("platform_", "__main__")):
            mod = importlib.import_module(f"dragshift.{m.name}")
            for c in vars(mod).values():
                if isinstance(c, type) and issubclass(c, QWidget) and c.__module__ == mod.__name__:
                    yield c


@pytest.mark.parametrize("cls", sorted(set(widget_classes()), key=lambda c: c.__name__), ids=lambda c: c.__name__)
def test_no_widget_hides_a_qt_method(cls):
    """JoinWindow.move once replaced QWidget.move, so the window crashed as soon as it opened."""
    clash = {n for n in vars(cls) if hasattr(QWidget, n) and not n.startswith("__")} - MEANT_TO_BE_REPLACED
    assert not clash, f"{cls.__name__} replaces Qt's own {sorted(clash)}"


@pytest.mark.skipif(not video.available(), reason="ffmpeg not available")
def test_join_window_can_be_placed_on_screen(tmp_path, monkeypatch):
    QApplication.instance() or QApplication([])
    from dragshift import tools_video_edit
    clips = [make_clip(tmp_path / f"{n}.mp4", seconds=1) for n in "AB"]
    w = tools_video_edit.JoinWindow(clips, lambda *a, **k: None)
    monkeypatch.setattr(GlassWindow, "show", lambda self: None)              # no real display in tests
    monkeypatch.setattr(w.liquid, "capture_at", lambda *_: None)
    monkeypatch.setattr("dragshift.platform_mac.activate", lambda: None, raising=False)
    w.present()


def test_selftest_opens_every_tool():
    """The check each packaged build runs: every library, every tool window, every format."""
    r = subprocess.run([sys.executable, "-m", "dragshift", "--selftest"], capture_output=True, text=True, timeout=180,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert "SELFTEST OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
