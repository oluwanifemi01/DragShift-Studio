"""Persistent settings + the Settings and Welcome windows."""
from __future__ import annotations

import sys

from PySide6.QtCore import QSettings, Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QVBoxLayout

from . import __version__
from .radial import sample_picture
from .util import CONFIG
from .widgets import button, card, note, section, slider
from .window import GlassWindow

IS_WIN = sys.platform == "win32"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
APP = "DragShift"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

DEFAULTS = {
    "output": "next",
    "jpg_quality": 90,
    "pdf_dpi": 200,
    "video_hw": False,
    "trigger": "shift",
    "welcomed": False,
}


class Settings:
    def __init__(self):
        self.q = QSettings(APP, APP)

    def get(self, key):
        v = self.q.value(key, DEFAULTS[key])
        d = DEFAULTS[key]
        if isinstance(d, bool):
            return v in (True, "true", "1", 1)
        if isinstance(d, int):
            try:
                return int(v)
            except (TypeError, ValueError):
                return d
        return v

    def set(self, key, value):
        self.q.setValue(key, value)
        self.apply()

    def apply(self):
        for k in ("output", "jpg_quality", "pdf_dpi", "video_hw"):
            CONFIG[k] = self.get(k)


# ---------------------------------------------------------------- autostart (Windows)
def launch_command() -> str:
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --quiet'
    return f'"{sys.executable}" -m dragshift --quiet'


def autostart_enabled() -> bool:
    if IS_LINUX:
        from . import platform_linux
        return platform_linux.autostart_enabled()
    if IS_MAC:
        from . import platform_mac
        return platform_mac.autostart_enabled()
    if not IS_WIN:
        return False
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as k:
            winreg.QueryValueEx(k, APP)
            return True
    except OSError:
        return False


def set_autostart(on: bool):
    if IS_LINUX:
        from . import platform_linux
        platform_linux.set_autostart(on)
        return
    if IS_MAC:
        from . import platform_mac
        platform_mac.set_autostart(on)
        return
    if not IS_WIN:
        return
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if on:
            winreg.SetValueEx(k, APP, 0, winreg.REG_SZ, launch_command())
        else:
            try:
                winreg.DeleteValue(k, APP)
            except OSError:
                pass


TRIGGERS = ([("shift", "Shift ⇧"), ("ctrl", "Control ⌃"), ("alt", "Option ⌥")] if IS_MAC
            else [("shift", "Shift"), ("ctrl", "Ctrl"), ("alt", "Alt")])
OUTPUTS = [("next", "Next to the original"), ("folder", "In a “DragShift” folder")]
DPIS = [(150, "150 dpi, small"), (200, "200 dpi, balanced"), (300, "300 dpi, for print")]


class SettingsWindow(GlassWindow):
    changed = Signal()

    def __init__(self, settings: Settings):
        super().__init__("Settings", size=(560, 530), compact=True)
        self.s = settings
        self.trigger = self._combo("trigger", TRIGGERS)
        self.output = self._combo("output", OUTPUTS)
        self.dpi = self._combo("pdf_dpi", DPIS)

        quality = QHBoxLayout()
        self.q = slider(60, 100, self.s.get("jpg_quality"))
        self.q.setFixedWidth(190)
        self.q.setAccessibleName("JPG and WebP quality")
        self.qv = QLabel(str(self.q.value()))
        self.qv.setFixedWidth(28)
        self.qv.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self.q.valueChanged.connect(lambda v: (self.qv.setText(str(v)), self._save("jpg_quality", v)))
        quality.addWidget(self.q)
        quality.addWidget(self.qv)

        self.hw = QCheckBox("Save videos faster (bigger files)")
        self.hw.setToolTip("Uses this computer's graphics hardware when it can. Files are larger at the same quality.\n"
                           "“Fit a size limit” always uses the slower, more exact way.")
        self.hw.setChecked(self.s.get("video_hw"))
        self.hw.toggled.connect(lambda on: self._save("video_hw", on))

        self._group("Menu", [("Key to press while dragging a file", self.trigger)])
        self._group("Results", [("Save to", self.output), ("JPG and WebP quality", quality),
                                ("PDF to picture resolution", self.dpi), ("", self.hw)])
        general = []
        if IS_WIN or IS_MAC or IS_LINUX:
            self.auto = QCheckBox("Start DragShift with Windows" if IS_WIN else "Open DragShift at login")
            self.auto.setChecked(autostart_enabled())
            self.auto.toggled.connect(set_autostart)
            general.append(("", self.auto))
        if IS_MAC:
            from . import platform_mac
            if not platform_mac.has_screen_recording():
                general.append(("See your windows through the glass menu",
                                button("Allow…", lambda *_: platform_mac.request_screen_recording(),
                                       tip="Needs the Screen Recording permission. Without it, the menu shows your wallpaper.")))
        if general:
            self._group("General", general)

        foot = QHBoxLayout()
        about = QLabel(f"Version {__version__}  ·  Your original files are never changed")
        about.setObjectName("dim")
        foot.addWidget(about)
        foot.addStretch(1)
        done = button("Done", lambda *_: self.close())
        done.setObjectName("primary")
        foot.addWidget(done)
        self.body.addLayout(foot)

    def _combo(self, key: str, options: list[tuple]) -> QComboBox:
        c = QComboBox()
        for v, label in options:
            c.addItem(label, v)
        c.setCurrentIndex(max(0, c.findData(self.s.get(key))))
        c.setMinimumWidth(200)
        c.currentIndexChanged.connect(lambda _: self._save(key, c.currentData()))
        return c

    def _group(self, title: str, rows: list[tuple]):
        col = QVBoxLayout()
        col.setSpacing(6)
        col.addWidget(section(title))
        col.addWidget(card(rows))
        self.body.addLayout(col)

    def _save(self, key, value):
        self.s.set(key, value)
        self.changed.emit()


class WelcomeWindow(GlassWindow):
    PICTURE = 300

    def __init__(self, settings: Settings, trigger_label: str = "Shift"):
        super().__init__("Welcome to DragShift", size=(720, 430), compact=True)
        self.s = settings
        where = ("in Finder or on the desktop" if IS_MAC else "in your file manager" if IS_LINUX
                 else "in File Explorer or on the desktop")
        steps = [("1", "Start dragging a file", where),
                 ("2", f"Press {trigger_label}", "The menu opens under your pointer"),
                 ("3", "Drop it on a slice", "The result is saved next to the original")]
        row = QHBoxLayout()
        row.setSpacing(28)
        picture = QLabel()
        picture.setPixmap(sample_picture(self.PICTURE))
        picture.setAccessibleName("The DragShift menu, open over a desktop")
        row.addWidget(picture)
        text = QVBoxLayout()
        text.setSpacing(16)
        head = QLabel("Convert and edit files\nwithout uploading them")
        head.setObjectName("head")
        text.addStretch(1)
        text.addWidget(head)
        for n, title, sub in steps:
            line = QHBoxLayout()
            line.setSpacing(12)
            badge = QLabel(n)
            badge.setObjectName("step")
            badge.setAlignment(Qt.AlignCenter)
            badge.setFixedSize(26, 26)
            line.addWidget(badge, 0, Qt.AlignTop)
            col = QVBoxLayout()
            col.setSpacing(1)
            col.addWidget(QLabel(f"<b>{title}</b>"))
            d = QLabel(sub)
            d.setObjectName("dim")
            col.addWidget(d)
            line.addLayout(col, 1)
            text.addLayout(line)
        text.addWidget(note(f"Press {trigger_label} again to switch between Convert and Tools."))
        text.addStretch(1)
        row.addLayout(text, 1)
        self.body.addLayout(row)
        if IS_MAC:
            from . import platform_mac
            if not platform_mac.has_screen_recording():
                self.body.addWidget(card([("", self._permission(platform_mac.request_screen_recording))]))
        if IS_LINUX:
            from . import platform_linux
            if platform_linux.is_wayland():
                warn = QLabel("You're on a Wayland session: the Shift-while-dragging trigger needs X11 (e.g. XFCE). "
                              "Right-click a file → Open With → DragShift still works.")
                warn.setObjectName("warn")
                warn.setWordWrap(True)
                self.body.addWidget(warn)
        foot = QHBoxLayout()
        if IS_WIN or IS_MAC or IS_LINUX:
            self.auto = QCheckBox("Start with Windows" if IS_WIN else "Open at login")
            self.auto.setChecked(True)
            foot.addWidget(self.auto)
        foot.addStretch(1)
        ok = button("Get started", lambda *_: self._done())
        ok.setObjectName("primary")
        foot.addWidget(ok)
        self.body.addLayout(foot)

    @staticmethod
    def _permission(ask) -> QHBoxLayout:
        h = QHBoxLayout()
        h.setSpacing(16)
        h.addWidget(note("Optional: allow Screen Recording to see your windows through the glass menu. "
                         "Without it you'll see your wallpaper. DragShift never saves or sends your screen."), 1)
        h.addWidget(button("Allow…", lambda *_: ask()))
        return h

    def _done(self):
        self.s.set("welcomed", True)
        if IS_WIN or IS_MAC or IS_LINUX:
            set_autostart(self.auto.isChecked())
        self.close()
