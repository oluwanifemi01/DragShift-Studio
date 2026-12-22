"""Join and Edit windows, driven offscreen."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from dragshift import tools_video_edit, video
from dragshift.util import UserError

from test_video import make_clip

pytestmark = pytest.mark.skipif(not video.available(), reason="ffmpeg not available")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Notes:
    def __init__(self):
        self.calls = []

    def __call__(self, action, srcs, outs, extra=""):
        self.calls.append((action, outs, extra))


def settle(qapp):
    """Previews load in steps (a finished frame can start the next one), so wait a few rounds."""
    for _ in range(6):
        QThreadPool.globalInstance().waitForDone(10000)
        qapp.processEvents()


# ---------------------------------------------------------------- Join
def test_join_window_reorders_and_saves(qapp, tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=2)
    notes = Notes()
    w = tools_video_edit.JoinWindow([a, b], notes)
    settle(qapp)
    assert w.list.item(0).icon().isNull() is False               # thumbnails arrived
    assert "instantly" in w.detail.text()
    w.list.setCurrentRow(1)
    w.shift_clip(-1)                                                   # B first
    assert [p.name for p in w.order()] == ["B.mp4", "A.mp4"]
    w.save()
    (action, outs, _), = notes.calls
    assert action == "tool:Join" and outs[0].name == "B Joined.mp4"
    assert video.probe(outs[0]).duration == pytest.approx(3, abs=0.25)


def test_join_window_explains_reencoding(qapp, tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=1, size="320x240", audio=False)
    w = tools_video_edit.JoinWindow([a, b], Notes())
    assert "re-encoded" in w.detail.text() and "different sizes" in w.detail.text()
    assert "640×360" in w.summary.text()


def test_join_window_needs_two(qapp, tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    with pytest.raises(UserError, match="at least two"):
        tools_video_edit.JoinWindow([a], Notes())


# ---------------------------------------------------------------- Edit
def test_edit_window_summary_and_preview(qapp, tmp_path):
    clip = make_clip(tmp_path / "Clip.mp4", seconds=2)
    w = tools_video_edit.VideoEditWindow(clip, Notes())
    settle(qapp)
    assert not w.primary_btn.isEnabled() and "no changes yet" in w.summary.text()
    w.right.click()                                              # rotate 90°
    w.crop.button(3).click()                                     # 1:1
    settle(qapp)
    assert "640×360 → 360×360" in w.summary.text() and "rotated 90°" in w.summary.text()
    assert w.view.image.width() == w.view.image.height()         # preview shows the square crop
    w.speed.button(4).click()                                    # 2×
    assert "0:02 → 0:01" in w.summary.text()
    assert w.primary_btn.isEnabled()


def test_edit_window_saves_and_resets(qapp, tmp_path):
    clip = make_clip(tmp_path / "Clip.mp4", seconds=2)
    notes = Notes()
    w = tools_video_edit.VideoEditWindow(clip, notes)
    w.crop.button(2).click()                                     # 9:16
    w.mute.setChecked(True)
    w.save()
    (action, outs, extra), = notes.calls
    assert action == "tool:Edit" and extra == "9:16 · no sound"
    info = video.probe(outs[0])
    assert (info.width, info.height) == (202, 360) and not info.has_audio
    settle(qapp)


def test_edit_window_reset(qapp, tmp_path):
    clip = make_clip(tmp_path / "Clip.mp4", seconds=1)
    w = tools_video_edit.VideoEditWindow(clip, Notes())
    w.left.click()
    w.bright.setValue(20)
    w.fade_in.button(2).click()
    assert not w.spec().is_noop()
    w.reset()
    assert w.spec().is_noop() and not w.primary_btn.isEnabled()
    settle(qapp)
