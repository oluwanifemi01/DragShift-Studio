"""Joining videos and light editing (rotate, flip, crop, speed, colour, fades, mute)."""
from pathlib import Path

import pytest

from dragshift import report, video, video_edit
from dragshift.util import UserError, file_size
from dragshift.video_edit import EditSpec

from test_video import make_clip

pytestmark = pytest.mark.skipif(not video.available(), reason="ffmpeg not available")


@pytest.fixture
def clip(tmp_path) -> Path:
    return make_clip(tmp_path / "Clip.mp4", seconds=2)


def frame_brightness(path: Path, t: float = 0.5) -> float:
    from io import BytesIO
    from PIL import Image, ImageStat
    with Image.open(BytesIO(video.grab_frame(path, t))) as im:
        return ImageStat.Stat(im.convert("L")).mean[0]


# ---------------------------------------------------------------- join: planning
def test_same_format_clips_join_by_copy(tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=2)
    plan = video_edit.plan_join([a, b])
    assert plan.copy and plan.duration == pytest.approx(3, abs=0.2)
    assert (plan.width, plan.height) == (640, 360)


def test_different_sizes_need_reencoding(tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=1, size="320x240")
    plan = video_edit.plan_join([a, b])
    assert not plan.copy and (plan.width, plan.height) == (640, 360)
    assert "different sizes" in plan.reason


def test_join_needs_two_videos(clip):
    with pytest.raises(UserError, match="at least two"):
        video_edit.plan_join([clip])


# ---------------------------------------------------------------- join: output
def test_join_by_copy(tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=2)
    out = video_edit.join([a, b], video.Control())[0]
    assert out.name == "A Joined.mp4"
    info = video.probe(out)
    assert info.duration == pytest.approx(3, abs=0.25) and info.has_audio


def test_join_mixed_sizes_and_missing_sound(tmp_path):
    a = make_clip(tmp_path / "Wide.mp4", seconds=1)
    b = make_clip(tmp_path / "Small.mp4", seconds=1, size="320x240", audio=False)
    c = make_clip(tmp_path / "Tall.mp4", seconds=1, size="360x640")
    seen = []
    out = video_edit.join([a, b, c], video.Control(seen.append))[0]
    info = video.probe(out)
    assert (info.width, info.height) == (640, 360)        # first clip sets the frame
    assert info.duration == pytest.approx(3, abs=0.25)
    assert info.has_audio                                  # silent clip padded with silence
    assert seen and seen[-1] == pytest.approx(1.0)


def test_join_keeps_order_given(tmp_path):
    short = make_clip(tmp_path / "Short.mp4", seconds=1)
    long = make_clip(tmp_path / "Long.mp4", seconds=2)
    out = video_edit.join([long, short], video.Control())[0]
    assert out.name == "Long Joined.mp4"


def test_join_cancel_leaves_nothing(tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=1, size="320x240")
    ctl = video.Control()
    ctl.cancel()
    with pytest.raises(video.Cancelled):
        video_edit.join([a, b], ctl)
    assert sorted(p.name for p in tmp_path.iterdir()) == ["A.mp4", "B.mp4"]


# ---------------------------------------------------------------- edit: filters
def test_nothing_to_change(clip):
    with pytest.raises(UserError, match="Nothing to change"):
        video_edit.edit(clip, video.Control(), EditSpec())


def test_output_size_preview():
    info = video.Info(duration=10, width=1920, height=1080, vcodec="h264", acodec="aac", fps=30)
    assert video_edit.output_size(info, EditSpec(rotate=90)) == (1080, 1920)
    assert video_edit.output_size(info, EditSpec(crop="1:1")) == (1080, 1080)
    assert video_edit.output_size(info, EditSpec(crop="9:16")) == (606, 1080)
    assert video_edit.output_size(info, EditSpec(rotate=90, crop="16:9")) == (1080, 606)
    assert video_edit.output_duration(info, EditSpec(speed=2)) == pytest.approx(5)


def test_atempo_chain():
    assert video_edit.atempo(2) == "atempo=2"
    assert video_edit.atempo(4) == "atempo=2,atempo=2"
    assert video_edit.atempo(0.25) == "atempo=0.5,atempo=0.5"


# ---------------------------------------------------------------- edit: output
def test_rotate_and_crop(clip):
    out = video_edit.edit(clip, video.Control(), EditSpec(rotate=90, crop="1:1"))[0]
    assert out.name == "Clip Edited.mp4"
    info = video.probe(out)
    assert (info.width, info.height) == (360, 360)


def test_vertical_crop_for_reels(clip):
    out = video_edit.edit(clip, video.Control(), EditSpec(crop="9:16"))[0]
    info = video.probe(out)
    assert (info.width, info.height) == (202, 360)


def test_speed_changes_length_and_keeps_sound(clip):
    fast = video_edit.edit(clip, video.Control(), EditSpec(speed=2))[0]
    info = video.probe(fast)
    assert info.duration == pytest.approx(1, abs=0.15) and info.has_audio
    slow = video_edit.edit(clip, video.Control(), EditSpec(speed=0.5))[0]
    assert video.probe(slow).duration == pytest.approx(4, abs=0.25)


def test_brightness(clip):
    brighter = video_edit.edit(clip, video.Control(), EditSpec(brightness=0.3))[0]
    assert frame_brightness(brighter) > frame_brightness(clip) + 20


def test_fade_in_starts_black(clip):
    out = video_edit.edit(clip, video.Control(), EditSpec(fade_in=1.0))[0]
    assert frame_brightness(out, 0.0) < 10 < frame_brightness(out, 1.5)


def test_mute(clip):
    out = video_edit.edit(clip, video.Control(), EditSpec(mute=True, flip_h=True))[0]
    assert not video.probe(out).has_audio


def test_summary_text():
    s = EditSpec(rotate=90, crop="9:16", speed=2, brightness=0.1, fade_in=1, mute=True)
    assert video_edit.describe(s) == "rotated 90° · 9:16 · 2× speed · colour · fade in · no sound"


def test_preview_filter_excludes_timing():
    vf = video_edit.preview_filter(EditSpec(rotate=180, speed=2, fade_in=1, brightness=0.2))
    assert "transpose" in vf or "hflip" in vf
    assert "setpts" not in vf and "fade" not in vf and "eq=" in vf


# ---------------------------------------------------------------- notifications
def test_summaries(tmp_path):
    a = make_clip(tmp_path / "A.mp4", seconds=1)
    b = make_clip(tmp_path / "B.mp4", seconds=1)
    joined = video_edit.join([a, b], video.Control())
    r = report.summarize("tool:Join", [a, b], joined)
    assert r.title == "Joined 2 videos" and "0:02" in r.detail
    edited = video_edit.edit(a, video.Control(), EditSpec(crop="1:1"))
    r = report.summarize("tool:Edit", [a], edited, "1:1")
    assert r.title == "Edited" and "640×360 → 360×360" in r.detail and file_size(edited[0]) > 0
