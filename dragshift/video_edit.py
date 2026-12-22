"""Joining videos and light editing: rotate, flip, crop to a ratio, speed, colour, fades, mute.

Built on the ffmpeg plumbing in video.py, so jobs report progress, can be cancelled, and only
ever write a new file next to the source."""
from __future__ import annotations

import re
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

from .util import UserError, sibling
from .video import (EVEN, MP4_FLAGS, Control, Info, _popen_kw, ffmpeg_exe, h264, h264_codec, mp4_ext, probe, run,
                    writing)

RATIOS = {"16:9": (16, 9), "9:16": (9, 16), "1:1": (1, 1), "4:5": (4, 5)}
SPEEDS = (0.25, 0.5, 0.75, 1.0, 1.25, 1.5, 2.0, 3.0, 4.0)
JOIN_RATE = 48000             # audio is resampled to this when clips are re-encoded to join
DEFAULT_FPS = 30.0


# ---------------------------------------------------------------- join
@dataclass(frozen=True)
class JoinPlan:
    paths: tuple[Path, ...]
    infos: tuple[Info, ...]
    copy: bool                 # True: rewrap without re-encoding (instant, no quality loss)
    reason: str                # why re-encoding is needed ("" when copying)
    width: int
    height: int
    fps: float
    duration: float


def plan_join(paths: list, infos: list[Info] | None = None) -> JoinPlan:
    """Decide how to join: copy when every clip matches the first, else re-encode to the first.
    Pass `infos` (same order as `paths`) to skip probing again, e.g. after reordering."""
    paths = [Path(p) for p in paths]
    if len(paths) < 2:
        raise UserError("Pick at least two videos to join.")
    infos = list(infos) if infos is not None else [probe(p) for p in paths]
    if not all(i.has_video for i in infos):
        raise UserError("Every file needs a picture to be joined as a video.")
    first = infos[0]
    reasons = []
    if any((i.width, i.height) != (first.width, first.height) for i in infos):
        reasons.append("different sizes")
    if any(i.vcodec != first.vcodec for i in infos) or len({p.suffix.lower() for p in paths}) > 1:
        reasons.append("different formats")
    if any(abs(i.fps - first.fps) > 0.01 for i in infos):
        reasons.append("different frame rates")
    if any(i.acodec != first.acodec or i.channels != first.channels for i in infos):
        reasons.append("some have no sound" if any(not i.has_audio for i in infos) else "different sound")
    if first.vcodec not in ("h264", "hevc", "vp9", "av1", "mpeg4"):
        reasons.append("older format")
    width, height = first.width - first.width % 2, first.height - first.height % 2
    return JoinPlan(tuple(paths), tuple(infos), not reasons, ", ".join(reasons), width, height,
                    first.fps or DEFAULT_FPS, sum(i.duration for i in infos))


def join(paths: list, ctl: Control) -> list[Path]:
    """Join in the order given. The result is named after (and saved beside) the first clip."""
    plan = plan_join(paths)
    first = plan.paths[0]
    out = sibling(first, "Joined", ext=first.suffix if plan.copy else mp4_ext(first))
    if plan.copy:
        try:
            return [_join_copy(plan, out, ctl)]
        except UserError:          # same-looking clips can still differ inside: re-encode
            out = sibling(first, "Joined", ext=mp4_ext(first))
    return [_join_encode(plan, out, ctl)]


def _join_copy(plan: JoinPlan, out: Path, ctl: Control) -> Path:
    with tempfile.TemporaryDirectory(prefix="dragshift-") as d:
        listing = Path(d) / "clips.txt"
        # the concat list format: one quoted path per line, with ' escaped
        listing.write_text("".join("file '" + str(p.resolve()).replace("'", "'\\''") + "'\n"
                                   for p in plan.paths), encoding="utf-8")
        flags = MP4_FLAGS if out.suffix.lower() in (".mp4", ".mov", ".m4v") else []
        with writing(out) as tmp:
            run(["-f", "concat", "-safe", "0", "-i", str(listing), "-map", "0:v:0", "-map", "0:a:0?",
                 "-c", "copy", *flags, str(tmp)], ctl, plan.duration)
    return out


def _join_encode(plan: JoinPlan, out: Path, ctl: Control) -> Path:
    """Fit every clip into the first clip's frame (black bars, never stretched), same frame rate,
    stereo sound; a clip without sound gets silence so the soundtrack stays in sync."""
    w, h, fps = plan.width, plan.height, plan.fps
    inputs, parts = [], []
    for i, (p, info) in enumerate(zip(plan.paths, plan.infos)):
        inputs += ["-i", str(p)]
        parts.append(f"[{i}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease,"
                     f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps={fps:g},format=yuv420p[v{i}]")
        if info.has_audio:
            parts.append(f"[{i}:a:0]aformat=sample_rates={JOIN_RATE}:channel_layouts=stereo,"
                         f"apad,atrim=0:{info.duration:.3f}[a{i}]")
        else:
            parts.append(f"aevalsrc=0:s={JOIN_RATE}:c=stereo:d={info.duration:.3f}[a{i}]")
    n = len(plan.paths)
    parts.append("".join(f"[v{i}][a{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=1[v][a]")
    with writing(out) as tmp:
        run([*inputs, "-filter_complex", ";".join(parts), "-map", "[v]", "-map", "[a]",
             *h264_codec(20),
             "-c:a", "aac", "-b:a", "160k", *MP4_FLAGS, str(tmp)], ctl, plan.duration)
    return out


# ---------------------------------------------------------------- black borders
Box = tuple[int, int, int, int]            # width, height, x, y
BORDER_SAMPLES = 16
_CROP = re.compile(r"crop=(-?\d+):(-?\d+):(-?\d+):(-?\d+)")


def find_borders(src: str | Path, info: Info | None = None) -> Box | None:
    """The picture inside black bars, or None if there aren't any. Looks at moments spread over the
    whole video and keeps everything that is ever lit, so a dark scene can't cause a bad crop."""
    info = info or probe(src)
    x0, y0, x1, y1 = info.width, info.height, 0, 0
    for i in range(BORDER_SAMPLES):
        t = info.duration * (i + 0.5) / BORDER_SAMPLES
        r = subprocess.run([ffmpeg_exe(), "-hide_banner", "-nostdin", "-ss", f"{t:.3f}", "-i", str(src), "-frames:v", "2",
                            "-vf", "cropdetect=limit=24:round=2:skip=0:reset=1", "-an", "-f", "null", "-"],
                           capture_output=True, text=True, errors="replace", **_popen_kw())
        for w, h, x, y in (map(int, m) for m in _CROP.findall(r.stderr)):
            if w > 0 and h > 0:             # a fully black frame reports nonsense sizes
                x0, y0, x1, y1 = min(x0, x), min(y0, y), max(x1, x + w), max(y1, y + h)
    x0, y0 = x0 + x0 % 2, y0 + y0 % 2
    w, h = (x1 - x0) // 2 * 2, (y1 - y0) // 2 * 2
    if w < 16 or h < 16 or (w >= info.width - 4 and h >= info.height - 4):
        return None
    return w, h, x0, y0


# ---------------------------------------------------------------- edit
@dataclass(frozen=True)
class EditSpec:
    borders: Box | None = None # cut the picture down to this first (see find_borders)
    rotate: int = 0            # clockwise: 0, 90, 180, 270
    flip_h: bool = False
    flip_v: bool = False
    crop: str | None = None    # a key of RATIOS
    speed: float = 1.0
    brightness: float = 0.0    # -1 … 1 (0 = unchanged)
    contrast: float = 1.0      # 0.5 … 2
    saturation: float = 1.0    # 0 (grey) … 2
    fade_in: float = 0.0       # seconds
    fade_out: float = 0.0
    mute: bool = False

    @property
    def colour(self) -> bool:
        return (self.brightness, self.contrast, self.saturation) != (0.0, 1.0, 1.0)

    def is_noop(self) -> bool:
        return self == EditSpec()


def _validate(spec: EditSpec) -> None:
    if spec.rotate not in (0, 90, 180, 270):
        raise UserError("Rotate by 90, 180 or 270 degrees.")
    if spec.crop is not None and spec.crop not in RATIOS:
        raise UserError(f"Unknown crop ratio: {spec.crop}")
    if not 0.25 <= spec.speed <= 4:
        raise UserError("Speed must be between 0.25× and 4×.")
    if min(spec.fade_in, spec.fade_out) < 0:
        raise UserError("Fades can't be negative.")


def rotated_size(info: Info, spec: EditSpec) -> tuple[int, int]:
    w, h = spec.borders[:2] if spec.borders else (info.width, info.height)
    return (h, w) if spec.rotate in (90, 270) else (w, h)


def crop_box(width: int, height: int, ratio: str | None) -> tuple[int, int]:
    """The largest centred box with that ratio, in even pixels."""
    if ratio is None:
        return width - width % 2, height - height % 2
    a, b = RATIOS[ratio]
    w = int(min(width, height * a / b))
    h = int(min(height, width * b / a))
    return w - w % 2, h - h % 2


def output_size(info: Info, spec: EditSpec) -> tuple[int, int]:
    return crop_box(*rotated_size(info, spec), spec.crop)


def output_duration(info: Info, spec: EditSpec) -> float:
    return info.duration / spec.speed


def atempo(speed: float) -> str:
    """atempo only takes 0.5–2 per step, so bigger changes are chained."""
    steps, left = [], speed
    while left > 2:
        steps.append(2.0)
        left /= 2
    while left < 0.5:
        steps.append(0.5)
        left /= 0.5
    steps.append(left)
    return ",".join(f"atempo={s:g}" for s in steps if abs(s - 1) > 1e-9) or "anull"


def _picture_filters(spec: EditSpec, info: Info) -> list[str]:
    """Rotate, flip, crop and colour: everything that changes how a frame looks."""
    vf = ["crop={}:{}:{}:{}".format(*spec.borders)] if spec.borders else []
    vf += {90: ["transpose=1"], 180: ["hflip", "vflip"], 270: ["transpose=2"]}.get(spec.rotate, [])
    if spec.flip_h:
        vf.append("hflip")
    if spec.flip_v:
        vf.append("vflip")
    if spec.crop:
        w, h = output_size(info, spec)
        vf.append(f"crop={w}:{h}")          # centred by default
    if spec.colour:
        vf.append(f"eq=brightness={spec.brightness:.3f}:contrast={spec.contrast:.3f}:"
                  f"saturation={spec.saturation:.3f}")
    return vf


def preview_filter(spec: EditSpec, info: Info | None = None) -> str:
    """The filters a still preview frame needs (timing changes like speed and fades don't show)."""
    info = info or Info(0, 1920, 1080, "h264", "", 0)
    return ",".join(_picture_filters(spec, info)) or "null"


def describe(spec: EditSpec) -> str:
    """Short text for the notification: 'rotated 90° · 9:16 · 2× speed · …'."""
    bits = ["borders removed"] if spec.borders else []
    if spec.rotate:
        bits.append(f"rotated {spec.rotate}°")
    if spec.flip_h or spec.flip_v:
        bits.append("flipped")
    if spec.crop:
        bits.append(spec.crop)
    if spec.speed != 1:
        bits.append(f"{spec.speed:g}× speed")
    if spec.colour:
        bits.append("colour")
    if spec.fade_in and spec.fade_out:
        bits.append("fades")
    elif spec.fade_in or spec.fade_out:
        bits.append("fade in" if spec.fade_in else "fade out")
    if spec.mute:
        bits.append("no sound")
    return " · ".join(bits)


def edit(src: str | Path, ctl: Control, spec: EditSpec) -> list[Path]:
    src = Path(src)
    _validate(spec)
    if spec.is_noop():
        raise UserError("Nothing to change yet. Pick a rotation, crop, speed, colour or fade first.")
    info = probe(src)
    if not info.has_video:
        raise UserError("This file has no picture to edit.")
    length = output_duration(info, spec)
    vf = _picture_filters(spec, info)
    if spec.speed != 1:
        vf.append(f"setpts=PTS/{spec.speed:g}")
    fade_in, fade_out = min(spec.fade_in, length / 2), min(spec.fade_out, length / 2)
    if fade_in:
        vf.append(f"fade=t=in:st=0:d={fade_in:.3f}")
    if fade_out:
        vf.append(f"fade=t=out:st={length - fade_out:.3f}:d={fade_out:.3f}")
    vf.append(EVEN)

    audio = ["-an"]
    if info.has_audio and not spec.mute:
        af = []
        if spec.speed != 1:
            af.append(atempo(spec.speed))      # keeps the pitch natural
        if fade_in:
            af.append(f"afade=t=in:st=0:d={fade_in:.3f}")
        if fade_out:
            af.append(f"afade=t=out:st={length - fade_out:.3f}:d={fade_out:.3f}")
        audio = ["-map", "0:a:0", *(["-af", ",".join(af)] if af else []), "-c:a", "aac", "-b:a", "160k"]

    out = sibling(src, "Edited", ext=mp4_ext(src))
    with writing(out) as tmp:
        run(["-i", str(src), "-map", "0:v:0", *h264(20, ",".join(vf)), *audio, "-sn", "-dn",
             *MP4_FLAGS, str(tmp)], ctl, length)
    return [out]

