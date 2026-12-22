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


@pytest.fixture(scope="module")
def samples(tmp_path_factory):
    from PIL import Image
    from dragshift import imaging
    from dragshift.convert import fitz
    d = tmp_path_factory.mktemp("samples")
    Image.new("RGB", (640, 480), (200, 120, 80)).save(d / "photo.jpg")
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), "Hello there")
    doc.save(d / "doc.pdf")
    clips = [make_clip(d / f"{n}.mp4", seconds=1, size="854x480") for n in "AB"]
    return {"image": d / "photo.jpg", "pdf": d / "doc.pdf", "locked": imaging.protect_pdf(d / "doc.pdf", "pw12"),
            "video": clips[0], "videos": clips, "audio": video.extract_audio(clips[0], "MP3", video.Control())[0]}


def every_tool():
    from dragshift import app
    yield from (("image", t) for t in app.IMAGE_TOOLS)
    yield from (("pdf", t) for t in app.PDF_TOOLS if t not in ("Compress", "Rotate", "Extract"))      # no window
    yield "locked", "Unlock"
    yield from (("video", t) for t in app.VIDEO_TOOLS if t != "Mute")
    yield "videos", "Join"
    yield from (("audio", t) for t in app.AUDIO_TOOLS)


@pytest.mark.skipif(not video.available(), reason="ffmpeg not available")
@pytest.mark.parametrize("kind, tool", list(every_tool()), ids=lambda v: v)
def test_every_tool_opens_from_the_menu(samples, monkeypatch, kind, tool):
    """Goes through the app's own menu code and places the window on screen, as a real drop does."""
    from dragshift.app import DragShiftApp
    from dragshift.radial import Item
    QApplication.instance() or QApplication([])
    opened, errors = [], []

    class Toasts:
        def error(self, *a):
            errors.append(a)

    class App:
        windows, toasts, notify, submit = [], Toasts(), staticmethod(lambda *a, **k: None), None
        run_video, run_audio, open_window = DragShiftApp.run_video, DragShiftApp.run_audio, DragShiftApp.open_window
    monkeypatch.setattr(GlassWindow, "show", lambda self: opened.append(self))       # there's no real display here
    monkeypatch.setattr("dragshift.glass.LiquidBacking.capture_at", lambda *_: None)
    if sys.platform == "darwin":
        monkeypatch.setattr("dragshift.platform_mac.activate", lambda: None)
    paths = samples[kind] if isinstance(samples[kind], list) else [samples[kind]]
    DragShiftApp.run_item(App(), Item(tool, "", key=f"tool:{tool}"), [str(p) for p in paths])
    assert not errors and len(opened) == 1 and opened[0].tool_name
    opened[0].close()


def test_selftest_opens_every_tool():
    """The check each packaged build runs: every library, every tool window, every format."""
    r = subprocess.run([sys.executable, "-m", "dragshift", "--selftest"], capture_output=True, text=True, timeout=180,
                       env={**os.environ, "QT_QPA_PLATFORM": "offscreen"})
    assert "SELFTEST OK" in r.stdout, r.stdout[-1500:] + r.stderr[-1500:]
