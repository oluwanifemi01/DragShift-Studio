"""The look of every window: one set of colours for light, one for dark, and the stylesheet.

Rules the windows follow:
  * one accent colour, used only for the main button, the filled part of a slider, ticks and focus
  * text is 13 px, details 12 px, results 20 px (Apple's and Microsoft's desktop sizes)
  * spacing comes in steps of 4
The rainbow glass belongs to the drop menu and the notifications (see glass.py)."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

ASSETS = Path(__file__).with_name("assets")


@dataclass(frozen=True)
class Palette:
    name: str
    surface: str        # the window
    raised: str         # cards, lists, text boxes
    well: str           # the area behind a picture or page
    control: str        # buttons, and the track behind a choice
    control_hover: str
    control_down: str
    chosen: str         # the picked option in a choice
    line: str           # hairlines and borders
    text: str
    dim: str
    off: str            # text and icons of something that can't be used now
    accent: str
    accent_hover: str
    on_accent: str
    selection: str      # the picked row in a list
    good: str
    warn: str


DARK = Palette("dark", surface="#1e1f23", raised="#292a30", well="#141518", control="#34363d", control_hover="#3f414a",
               control_down="#2c2e34", chosen="#5a5d69", line="#3d3f47", text="#f3f3f5", dim="#adafba", off="#6d6f79",
               accent="#2b6bed", accent_hover="#2160de", on_accent="#ffffff", selection="#2f4574", good="#6fdc9c",
               warn="#f2c14e")
LIGHT = Palette("light", surface="#f6f6f8", raised="#ffffff", well="#e6e7eb", control="#e7e8ec", control_hover="#dcdde3",
                control_down="#d0d2d9", chosen="#ffffff", line="#d3d5dc", text="#1c1d21", dim="#5b5e69", off="#a3a5ae",
                accent="#1f5fe0", accent_hover="#184fc2", on_accent="#ffffff", selection="#d6e3fd", good="#0f7a3f",
                warn="#8a5a00")


def is_dark() -> bool:
    """Follows the computer's light or dark setting. DRAGSHIFT_THEME overrides it (for screenshots)."""
    forced = os.environ.get("DRAGSHIFT_THEME")
    if forced in ("light", "dark"):
        return forced == "dark"
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    app = QGuiApplication.instance()
    return app is None or app.styleHints().colorScheme() != Qt.ColorScheme.Light


def current() -> Palette:
    return DARK if is_dark() else LIGHT


def _asset(name: str) -> str:
    return f'"{(ASSETS / name).as_posix()}"'


_QSS = """
* { color: @text; font-family: "@FONT@", sans-serif; font-size: 13px; }
QWidget#window { background: @surface; }
QLabel { background: transparent; }
QLabel#dim { color: @dim; font-size: 12px; }
QLabel#section { color: @dim; font-size: 12px; font-weight: 600; }
QLabel#big { font-size: 20px; font-weight: 600; }
QLabel#head { font-size: 22px; font-weight: 700; }
QLabel#good { color: @good; font-weight: 600; }
QLabel#warn { color: @warn; font-weight: 600; }
QLabel#step { background: @control; border-radius: 13px; font-weight: 600; }

QPushButton {
  background: @control; border: 1px solid transparent; border-radius: 8px;
  padding: 5px 14px; min-height: 18px; font-weight: 500;
}
QPushButton:hover { background: @control_hover; }
QPushButton:pressed { background: @control_down; }
QPushButton:focus { border-color: @accent; }
QPushButton:checked { background: @chosen; border-color: @line; }
QPushButton:disabled { color: @off; }
QPushButton#primary { background: @accent; color: @on_accent; font-weight: 600; padding: 5px 18px; }
QPushButton#primary:hover { background: @accent_hover; }
QPushButton#primary:focus { border-color: @text; }
QPushButton#primary:disabled { background: @control; color: @off; }
QPushButton#icon { padding: 5px 7px; }

QFrame#choice { background: @control; border-radius: 9px; }
QFrame#choice QPushButton { background: transparent; border-radius: 7px; padding: 3px 11px; color: @text; }
QFrame#choice QPushButton:hover:!checked { background: @control_hover; }
QFrame#choice QPushButton:checked { background: @chosen; border-color: @line; font-weight: 600; }
QFrame#choice QPushButton:focus { border-color: @accent; }

QFrame#card, QFrame#well { border-radius: 10px; }
QFrame#card { background: @raised; border: 1px solid @line; }
QFrame#well { background: @well; }
QFrame#rule { background: @line; border: none; max-height: 1px; min-height: 1px; }

QSpinBox, QDoubleSpinBox, QLineEdit, QComboBox {
  background: @raised; border: 1px solid @line; border-radius: 8px; padding: 4px 8px; min-height: 20px;
  selection-background-color: @accent; selection-color: @on_accent;
}
QAbstractSpinBox QLineEdit { background: transparent; border: none; border-radius: 0; padding: 0; min-height: 0; }
QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus, QComboBox:focus { border-color: @accent; }
QSpinBox, QDoubleSpinBox { padding: 4px 0 4px 8px; }
QSpinBox:disabled, QDoubleSpinBox:disabled, QLineEdit:disabled, QComboBox:disabled { color: @off; }
QSpinBox::up-button, QDoubleSpinBox::up-button { subcontrol-position: top right; width: 18px; border: none; background: transparent; margin: 2px 3px 0 0; }
QSpinBox::down-button, QDoubleSpinBox::down-button { subcontrol-position: bottom right; width: 18px; border: none; background: transparent; margin: 0 3px 2px 0; }
QSpinBox::up-arrow, QDoubleSpinBox::up-arrow { image: url(@UP@); width: 10px; height: 10px; }
QSpinBox::down-arrow, QDoubleSpinBox::down-arrow { image: url(@DOWN@); width: 10px; height: 10px; }
QComboBox::drop-down { border: none; width: 24px; }
QComboBox::down-arrow { image: url(@DOWN@); width: 12px; height: 12px; }
QComboBox QAbstractItemView { background: @raised; border: 1px solid @line; outline: none; padding: 4px; selection-background-color: @accent; selection-color: @on_accent; }

QCheckBox { spacing: 8px; min-height: 20px; }
QCheckBox:disabled { color: @off; }
QCheckBox::indicator, QListWidget::indicator { width: 16px; height: 16px; border-radius: 5px; border: 1px solid @dim; background: @raised; }
QCheckBox::indicator:checked, QListWidget::indicator:checked { background: @accent; border-color: @accent; image: url(@CHECK@); }
QCheckBox::indicator:focus { border: 2px solid @accent; }
QCheckBox::indicator:disabled { border-color: @line; background: @control; }

QListWidget { background: @raised; border: 1px solid @line; border-radius: 10px; padding: 4px; outline: none; }
QListWidget#pages { background: transparent; border: none; padding: 0; }
QListWidget::item { color: @text; border-radius: 7px; padding: 6px; }
QListWidget::item:selected { background: @selection; color: @text; }
QListWidget::item:hover:!selected { background: @control; }

QTableWidget { background: @raised; border: 1px solid @line; border-radius: 8px; gridline-color: @line; selection-background-color: @selection; selection-color: @text; }
QHeaderView { background: transparent; }
QTableCornerButton::section { background: transparent; border: none; }
QHeaderView::section { background: @control; border: none; padding: 5px 8px; font-weight: 600; }

QScrollArea, QScrollArea > QWidget > QWidget { background: transparent; border: none; }
QScrollBar:vertical { background: transparent; width: 10px; margin: 2px; }
QScrollBar:horizontal { background: transparent; height: 10px; margin: 2px; }
QScrollBar::handle { background: @off; border-radius: 3px; }
QScrollBar::handle:vertical { min-height: 32px; }
QScrollBar::handle:horizontal { min-width: 32px; }
QScrollBar::handle:hover { background: @dim; }
QScrollBar::add-line, QScrollBar::sub-line { width: 0; height: 0; }
QScrollBar::add-page, QScrollBar::sub-page { background: transparent; }

QToolTip { background: @raised; color: @text; border: 1px solid @line; padding: 5px 7px; font-size: 12px; }
QMenu { background: @raised; border: 1px solid @line; border-radius: 8px; padding: 5px; }
QMenu::item { padding: 6px 20px; border-radius: 5px; }
QMenu::item:selected { background: @accent; color: @on_accent; }
QMenu::item:disabled { color: @dim; background: transparent; }
QMenu::separator { height: 1px; background: @line; margin: 5px 8px; }
"""


def qss() -> str:
    """The stylesheet for the current colours, with a font that is really installed."""
    from .util import ui_family
    p = current()
    out = _QSS.replace("@FONT@", ui_family(False)).replace("@CHECK@", _asset("check.png"))
    out = out.replace("@UP@", _asset(f"up-{p.name}.png")).replace("@DOWN@", _asset(f"down-{p.name}.png"))
    for key in sorted(vars(p), key=len, reverse=True):      # longest first: @control_hover before @control
        out = out.replace(f"@{key}", getattr(p, key))
    return out
