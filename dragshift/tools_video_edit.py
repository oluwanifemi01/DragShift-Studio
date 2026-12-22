"""Join (several videos into one, in an order you choose) and Edit (light editing with a live
preview: rotate, flip, crop to a ratio, speed, colour, fades, remove sound)."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QIcon, QPixmap
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QGridLayout, QHBoxLayout, QLabel,
                               QListWidget, QListWidgetItem, QPushButton)

from . import video, video_edit
from .tools import section, slider, slider_row, toggle_row
from .tools_video import TimelineWindow, VideoToolWindow, call_async, frame_image
from .util import UserError, file_size, human_size
from .video_edit import EditSpec

THUMB = QSize(112, 64)

LIST_QSS = """
QListWidget { background: rgba(255,255,255,0.06); border: 1px solid rgba(255,255,255,0.14);
              border-radius: 12px; padding: 4px; outline: none; }
QListWidget::item { color: white; border-radius: 8px; padding: 6px; }
QListWidget::item:selected { background: rgba(120,170,255,0.38); }
"""


# ---------------------------------------------------------------- Join
class JoinWindow(VideoToolWindow):
    tool_name = "Join"

    def __init__(self, paths, notify):
        super().__init__("Join videos", paths, notify, size=(680, 560))
        if len(self.paths) < 2:
            raise UserError("Pick at least two videos to join.")
        self.info_of = {p: i for p, i in zip(self.paths, self.infos)}
        total = sum(i.duration for i in self.infos)
        self.subtitle.setText(f"{len(self.paths)} videos  ·  {video.fmt_time(total)}  ·  "
                              f"{human_size(sum(file_size(p) for p in self.paths))}")
        self.body.addWidget(section("Order — drag to rearrange, or use the arrows"))
        row = QHBoxLayout()
        self.list = QListWidget()
        self.list.setIconSize(THUMB)
        self.list.setDragDropMode(QAbstractItemView.InternalMove)
        self.list.setDefaultDropAction(Qt.MoveAction)
        self.list.setStyleSheet(LIST_QSS)
        for p in self.paths:
            i = self.info_of[p]
            item = QListWidgetItem(f"{p.name}\n{video.fmt_time(i.duration)}  ·  {i.size_text}"
                                   f"{'' if i.has_audio else '  ·  no sound'}")
            item.setData(Qt.UserRole, str(p))
            self.list.addItem(item)
            call_async(str(p), lambda p=p: frame_image(p, min(1.0, self.info_of[p].duration / 3), 224),
                       self._thumb)
        row.addWidget(self.list, 1)
        arrows = QGridLayout()
        self.up, self.down = QPushButton("↑"), QPushButton("↓")
        self.up.setToolTip("Move up")
        self.down.setToolTip("Move down")
        arrows.addWidget(self.up, 0, 0)
        arrows.addWidget(self.down, 1, 0)
        arrows.setRowStretch(2, 1)
        row.addLayout(arrows)
        self.body.addLayout(row, 1)
        self.summary = QLabel()
        self.summary.setObjectName("big")
        self.summary.setWordWrap(True)
        self.body.addWidget(self.summary)
        self.detail = QLabel()
        self.detail.setObjectName("dim")
        self.detail.setWordWrap(True)
        self.body.addWidget(self.detail)
        self.body.addLayout(self.footer(f"Join {len(self.paths)} videos", self.save))
        self.up.clicked.connect(lambda: self.shift_clip(-1))
        self.down.clicked.connect(lambda: self.shift_clip(1))
        self.list.model().rowsMoved.connect(lambda *_: self._update())
        self.list.setCurrentRow(0)
        self._update()

    def _thumb(self, key, img):
        try:
            for r in range(self.list.count()):
                item = self.list.item(r)
                if item.data(Qt.UserRole) == key and img is not None:
                    item.setIcon(QIcon(QPixmap.fromImage(img)))
        except RuntimeError:     # window closed before the thumbnail arrived
            pass

    def order(self) -> list[Path]:
        return [Path(self.list.item(r).data(Qt.UserRole)) for r in range(self.list.count())]

    def shift_clip(self, step: int):
        r = self.list.currentRow()
        to = r + step
        if r < 0 or not 0 <= to < self.list.count():
            return
        item = self.list.takeItem(r)
        self.list.insertItem(to, item)
        self.list.setCurrentRow(to)
        self._update()

    def _update(self):
        order = self.order()
        plan = video_edit.plan_join(order, [self.info_of[p] for p in order])
        self.summary.setText(f"{len(order)} clips  ·  {video.fmt_time(plan.duration)}  ·  "
                             f"{plan.width}×{plan.height}")
        if plan.copy:
            self.detail.setText("They all match, so they're joined instantly with no quality loss.")
        else:
            self.detail.setText(f"They'll be re-encoded to match the first clip ({plan.reason}). "
                                "Other sizes get black bars rather than being stretched, and clips "
                                "without sound get silence so everything stays in sync.")

    def save(self):
        order = self.order()
        self.run_video(lambda ctl: video_edit.join(order, ctl), f"Joining {len(order)} videos…")


# ---------------------------------------------------------------- Edit
class VideoEditWindow(TimelineWindow):
    tool_name = "Edit"
    mode = "point"
    CROPS = ["Original", "16:9", "9:16", "1:1", "4:5"]
    SPEEDS = [0.25, 0.5, 1.0, 1.5, 2.0, 4.0]
    FADES = [0.0, 0.5, 1.0, 2.0]

    def __init__(self, path, notify):
        super().__init__("Edit video", path, notify)
        self.resize(900, 860)
        self.rotation = 0
        g = QGridLayout()
        g.setHorizontalSpacing(12)
        g.setVerticalSpacing(8)

        g.addWidget(QLabel("Rotate"), 0, 0)
        rot = QHBoxLayout()
        self.left, self.right = QPushButton("⟲ Left"), QPushButton("⟳ Right")
        self.flip_h, self.flip_v = QPushButton("Flip ↔"), QPushButton("Flip ↕")
        for b in (self.flip_h, self.flip_v):
            b.setCheckable(True)
        for b in (self.left, self.right, self.flip_h, self.flip_v):
            rot.addWidget(b)
        rot.addStretch(1)
        g.addLayout(rot, 0, 1, 1, 2)

        g.addWidget(QLabel("Crop"), 1, 0)
        r, self.crop = toggle_row(self.CROPS, 0)
        self.trim_black = QPushButton("Remove black borders")
        self.trim_black.setCheckable(True)
        self.borders: video_edit.Box | None = None
        r.insertSpacing(r.count() - 1, 10)
        r.insertWidget(r.count() - 1, self.trim_black)
        g.addLayout(r, 1, 1, 1, 2)
        g.addWidget(QLabel("Speed"), 2, 0)
        r, self.speed = toggle_row([f"{s:g}×" for s in self.SPEEDS], self.SPEEDS.index(1.0))
        g.addLayout(r, 2, 1, 1, 2)

        self.bright, self.contrast, self.sat = slider(-40, 40, 0), slider(50, 200, 100), slider(0, 200, 100)
        slider_row(g, 3, "Brightness", self.bright, lambda v: f"{v:+d}")
        slider_row(g, 4, "Contrast", self.contrast, lambda v: f"{v}%")
        slider_row(g, 5, "Saturation", self.sat, lambda v: f"{v}%")

        g.addWidget(QLabel("Fade"), 6, 0)
        fades = QHBoxLayout()
        fades.addWidget(QLabel("in"))
        r, self.fade_in = toggle_row(["Off", "0.5 s", "1 s", "2 s"], 0)
        fades.addLayout(r)
        fades.addSpacing(10)
        fades.addWidget(QLabel("out"))
        r, self.fade_out = toggle_row(["Off", "0.5 s", "1 s", "2 s"], 0)
        fades.addLayout(r)
        g.addLayout(fades, 6, 1, 1, 2)
        self.mute = QCheckBox("Remove sound")
        g.addWidget(self.mute, 7, 1, 1, 2)
        self.body.addLayout(g)

        self.summary = QLabel()
        self.summary.setObjectName("big")
        self.summary.setWordWrap(True)
        self.body.addWidget(self.summary)
        self.body.addLayout(self.footer("Save", self.save, on_reset=self.reset))

        self.trim_black.clicked.connect(self._borders)
        self.left.clicked.connect(lambda: self._rotate(-90))
        self.right.clicked.connect(lambda: self._rotate(90))
        for b in (self.flip_h, self.flip_v, self.mute):
            b.toggled.connect(lambda *_: self._changed())
        for grp in (self.crop, self.speed, self.fade_in, self.fade_out):
            grp.idClicked.connect(lambda *_: self._changed())
        for s in (self.bright, self.contrast, self.sat):
            s.valueChanged.connect(lambda *_: self._changed())
        self._changed()

    def _rotate(self, by: int):
        self.rotation = (self.rotation + by) % 360
        self._changed()

    def _borders(self, on: bool):
        self.borders = None
        if not on:
            self._changed()
            return
        self.trim_black.setEnabled(False)
        self.trim_black.setText("Looking…")
        src, info = self.path, self.info
        call_async(0, lambda: video_edit.find_borders(src, info) or "none", self._borders_found)

    def _borders_found(self, _tag, found):
        try:
            self.trim_black.setEnabled(True)
            self.borders = found if isinstance(found, tuple) else None
            self.trim_black.setChecked(self.borders is not None)
            self.trim_black.setText("Remove black borders" if self.borders else "No black borders found")
            self._changed()
        except RuntimeError:         # window closed while looking
            pass

    def spec(self) -> EditSpec:
        crop = self.CROPS[self.crop.checkedId()]
        return EditSpec(borders=self.borders, rotate=self.rotation, flip_h=self.flip_h.isChecked(), flip_v=self.flip_v.isChecked(),
                        crop=None if crop == "Original" else crop,
                        speed=self.SPEEDS[self.speed.checkedId()],
                        brightness=self.bright.value() / 100, contrast=self.contrast.value() / 100,
                        saturation=self.sat.value() / 100,
                        fade_in=self.FADES[self.fade_in.checkedId()], fade_out=self.FADES[self.fade_out.checkedId()],
                        mute=self.mute.isChecked())

    def _changed(self):
        spec, info = self.spec(), self.info
        w, h = video_edit.output_size(info, spec)
        dims = f"{info.width}×{info.height} → {w}×{h}" if (w, h) != (info.width, info.height) else f"{w}×{h}"
        length = video.fmt_time(info.duration)
        if spec.speed != 1:
            length += f" → {video.fmt_time(video_edit.output_duration(info, spec))}"
        what = video_edit.describe(spec) or "no changes yet"
        self.summary.setText(f"{dims}  ·  {length}  ·  {what}")
        if self.primary_btn:
            self.primary_btn.setEnabled(not spec.is_noop())
        filters = video_edit.preview_filter(spec, info)
        if filters != self.loader.filters:
            self.loader.filters = filters
            self.loader.request(self.timeline.pos)

    def reset(self):
        self.rotation, self.borders = 0, None
        self.trim_black.setChecked(False)
        for b in (self.flip_h, self.flip_v, self.mute):
            b.setChecked(False)
        for grp, i in ((self.crop, 0), (self.speed, self.SPEEDS.index(1.0)), (self.fade_in, 0), (self.fade_out, 0)):
            grp.button(i).setChecked(True)
        self.bright.setValue(0)
        self.contrast.setValue(100)
        self.sat.setValue(100)
        self._changed()

    def save(self):
        spec, src = self.spec(), self.path
        self.run_video(lambda ctl: video_edit.edit(src, ctl, spec), "Editing…", extra=video_edit.describe(spec))

