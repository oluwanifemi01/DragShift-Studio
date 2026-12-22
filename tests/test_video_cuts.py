"""Cutting out several sections, removing black borders, and encoding on the graphics chip."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import subprocess

import pytest
from PySide6.QtCore import QPointF, Qt, QThreadPool
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from dragshift import tools_video, tools_video_edit, util, video, video_edit
from dragshift.util import UserError
from dragshift.video_edit import EditSpec

from test_video import make_clip
from test_video_ui import Notes

pytestmark = pytest.mark.skipif(not video.available(), reason="ffmpeg not available")


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


def ff(*args):
    subprocess.run([video.ffmpeg_exe(), "-loglevel", "error", "-y", *map(str, args)], check=True)


def second_colours(path, tmp_path):
    """Average colour of each second, to see which seconds survived."""
    from PIL import Image
    out = []
    for i in range(int(video.probe(path).duration + 0.4)):
        ff("-ss", i + 0.5, "-i", path, "-frames:v", "1", tmp_path / "f.png")
        with Image.open(tmp_path / "f.png") as im:
            out.append(max(zip(im.convert("RGB").resize((1, 1)).getpixel((0, 0)), "RGB"))[1])
    return "".join(out)


@pytest.fixture
def rgb(tmp_path):
    """6 s: one second each of red, green, blue, red, green, blue, with sound."""
    parts = "".join(f"color=c={c}:s=320x240:r=25:d=1[c{i}];" for i, c in enumerate(["red", "lime", "blue"] * 2))
    ff("-filter_complex", parts + "".join(f"[c{i}]" for i in range(6)) + "concat=n=6[v];sine=d=6[a]", "-map", "[v]",
       "-map", "[a]", "-pix_fmt", "yuv420p", tmp_path / "RGB.mp4")
    return tmp_path / "RGB.mp4"


def boxed(path, box="1024:576", frame="1280:720", at="128:72", src="testsrc2=size=1024x576:rate=10"):
    ff("-f", "lavfi", "-i", src, "-t", "3", "-vf", f"scale={box},pad={frame}:{at}:black", "-pix_fmt", "yuv420p", path)
    return path


# ---------------------------------------------------------------- several cuts
def test_tidy_sections():
    assert video.tidy_sections([(5, 7), (0, 2), (1.5, 3), (8, 8.01), (9, 99)], 10) == [(0, 3), (5, 7), (9, 10)]


def test_keep_sections(rgb, tmp_path):
    out, = video.keep_sections(rgb, video.Control(), [(0, 1), (2, 3), (4, 6)])
    info = video.probe(out)
    assert out.name == "RGB Trimmed.mp4" and info.duration == pytest.approx(4, abs=0.1) and info.has_audio
    assert second_colours(out, tmp_path) == "RBGB"


def test_keep_sections_without_sound(tmp_path):
    src = make_clip(tmp_path / "Quiet.mp4", seconds=3, audio=False)
    out, = video.keep_sections(src, video.Control(), [(0, 1), (2, 3)])
    assert video.probe(out).duration == pytest.approx(2, abs=0.1) and not video.probe(out).has_audio


def test_keep_nothing(rgb):
    with pytest.raises(UserError, match="whole video"):
        video.keep_sections(rgb, video.Control(), [])


def test_trim_window_cuts(qapp, rgb, tmp_path):
    notes = Notes()
    w = tools_video.TrimWindow(rgb, notes)
    tl = w.timeline
    tl.resize(800, 90)
    assert not w.keep_btn.isEnabled() and w.precise.isEnabled()
    for at in (1.0, 3.0):
        tl.pos = at
        w.cut_btn.click()
        tl.cuts[-1][1] = at + 1
    w._update(tl.start, tl.end)
    assert tl.kept() == [(0.0, 1.0), (2.0, 3.0), (4.0, pytest.approx(6, abs=0.05))]
    assert "2 cut out" in w.length.text() and w.precise.isChecked() and not w.precise.isEnabled()
    w.save()
    (action, (out,), extra), = notes.calls
    assert action == "tool:Trim" and extra == "2 sections cut out"
    assert second_colours(out, tmp_path) == "RBGB"
    QThreadPool.globalInstance().waitForDone(5000)


def test_dragging_a_cut_edge_and_keeping_it_after_all(qapp, rgb):
    w = tools_video.TrimWindow(rgb, Notes())
    tl = w.timeline
    tl.resize(800, 90)
    tl.pos = 2.0
    w.cut_btn.click()

    def mouse(kind, t):
        pt = QPointF(tl.x_of(t), 25)
        QApplication.sendEvent(tl, QMouseEvent(kind, pt, pt, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))
    mouse(QMouseEvent.MouseButtonPress, tl.cuts[0][1])
    mouse(QMouseEvent.MouseMove, 4.0)
    mouse(QMouseEvent.MouseButtonRelease, 4.0)
    assert tl.cuts[0] == [pytest.approx(2.0), pytest.approx(4.0, abs=0.02)] and w.keep_btn.isEnabled()
    w.keep_btn.click()
    assert tl.cuts == [] and w.precise.isEnabled()
    QThreadPool.globalInstance().waitForDone(5000)


# ---------------------------------------------------------------- black borders
def test_finds_and_removes_borders(tmp_path):
    src = boxed(tmp_path / "Boxed.mp4")
    box = video_edit.find_borders(src)
    assert all(abs(a - b) <= 2 for a, b in zip(box, (1024, 576, 128, 72)))
    out, = video_edit.edit(src, video.Control(), EditSpec(borders=box))
    info = video.probe(out)
    assert (info.width, info.height) == box[:2] and video_edit.find_borders(out) is None


def test_no_borders(tmp_path):
    assert video_edit.find_borders(make_clip(tmp_path / "Full.mp4", seconds=1)) is None


def test_a_dark_scene_does_not_shrink_the_crop(tmp_path):
    """Half the video shows only a small light in a dark room."""
    src = tmp_path / "Dark.mp4"
    ff("-filter_complex", "color=black:s=640x360:r=10:d=2,drawbox=300:160:40:40:white:fill[a];"
       "testsrc2=s=640x360:r=10:d=2[b];[a][b]concat=n=2[v]", "-map", "[v]", "-pix_fmt", "yuv420p", src)
    assert video_edit.find_borders(src) is None


def test_all_black_video(tmp_path):
    src = tmp_path / "Black.mp4"
    ff("-f", "lavfi", "-i", "color=black:s=320x240:r=10:d=1", "-pix_fmt", "yuv420p", src)
    assert video_edit.find_borders(src) is None


def test_borders_come_off_before_turning_and_cropping():
    info = video.Info(10, 1280, 720, "h264", "", 30)
    spec = EditSpec(borders=(1024, 576, 128, 72), rotate=90, crop="1:1")
    assert video_edit.output_size(info, spec) == (576, 576)
    assert video_edit.preview_filter(spec, info).startswith("crop=1024:576:128:72,transpose=1,crop=576:576")
    assert video_edit.describe(spec).startswith("borders removed")


def test_edit_window_border_button(qapp, tmp_path):
    def settle():
        for _ in range(8):
            QThreadPool.globalInstance().waitForDone(8000)
            qapp.processEvents()
    w = tools_video_edit.VideoEditWindow(boxed(tmp_path / "Boxed.mp4"), Notes())
    w.trim_black.click()
    settle()
    assert w.spec().borders and "1280×720 → 102" in w.summary.text() and w.primary_btn.isEnabled()
    w.reset()
    assert w.spec().is_noop()
    full = tools_video_edit.VideoEditWindow(make_clip(tmp_path / "Full.mp4", seconds=1), Notes())
    full.trim_black.click()
    settle()
    assert full.trim_black.text() == "No black borders found" and not full.trim_black.isChecked()


# ---------------------------------------------------------------- graphics chip
@pytest.fixture
def hw(monkeypatch):
    monkeypatch.setitem(util.CONFIG, "video_hw", True)


def test_software_is_the_default():
    assert "libx264" in video.h264_codec(20)


def test_a_failing_chip_falls_back_to_software(hw, monkeypatch, tmp_path):
    monkeypatch.setattr(video, "hardware_encoder", lambda: "h264_nvenc" if os.name != "nt" else "h264_videotoolbox")
    src = make_clip(tmp_path / "Clip.mp4", seconds=1)
    assert "libx264" not in video.h264_codec(20)
    out, = video.resize(src, video.Control(), 240)
    assert video.probe(out).height == 240


def test_real_chip_if_there_is_one(hw, tmp_path):
    name = video.hardware_encoder()
    if not name:
        pytest.skip("no hardware encoder here")
    src = make_clip(tmp_path / "Clip.mp4", seconds=2, size="1280x720")
    out, = video.compress(src, video.Control(), quality="High")
    assert name in " ".join(video.h264_codec(20)) and video.probe(out).vcodec == "h264"


def test_size_limit_never_uses_the_chip(hw, monkeypatch, tmp_path):
    used = []
    real = video.run
    monkeypatch.setattr(video, "run", lambda args, *a: (used.extend(args), real(args, *a))[1])
    src = make_clip(tmp_path / "Noise.mp4", seconds=2, noisy=True)
    video.compress(src, video.Control(), target_bytes=200 * 1024)
    assert "libx264" in used and not any(a.startswith("h264_") for a in used)


def test_setting_is_saved_and_applied(qapp, monkeypatch):
    from dragshift.settings import DEFAULTS
    assert DEFAULTS["video_hw"] is False and util.CONFIG["video_hw"] is False
