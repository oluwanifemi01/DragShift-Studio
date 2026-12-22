"""The look has rules: readable colours in light and dark, icons that exist, names for icon-only buttons."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QPushButton

from dragshift import app as app_module
from dragshift import icons, radial, theme
from dragshift.widgets import FileLabel, slider, toggle_row


@pytest.fixture(scope="module", autouse=True)
def qapp():
    yield QApplication.instance() or QApplication([])


def contrast(a: str, b: str) -> float:
    def light(c):
        v = [int(c[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        v = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in v]
        return 0.2126 * v[0] + 0.7152 * v[1] + 0.0722 * v[2]
    hi, lo = sorted((light(a), light(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


@pytest.mark.parametrize("p", [theme.LIGHT, theme.DARK], ids=lambda p: p.name)
def test_text_is_readable(p):
    pairs = [(p.text, x) for x in (p.surface, p.raised, p.control, p.control_hover, p.chosen, p.selection, p.well)]
    pairs += [(p.dim, x) for x in (p.surface, p.raised, p.well)]
    pairs += [(p.on_accent, p.accent), (p.on_accent, p.accent_hover), (p.good, p.surface), (p.warn, p.surface), (p.warn, p.raised)]
    for ink, paper in pairs:
        assert contrast(ink, paper) >= 4.5, f"{ink} on {paper}: {contrast(ink, paper):.1f}"


@pytest.mark.parametrize("name", ["light", "dark"])
def test_stylesheet_is_complete(monkeypatch, name):
    monkeypatch.setenv("DRAGSHIFT_THEME", name)
    css = theme.qss()
    assert "@" not in css.replace("@2x", "")
    for part in css.split('url("')[1:]:
        assert os.path.exists(part.split('"')[0])


@pytest.mark.parametrize("name", list(icons.RECIPES))
def test_every_icon_draws_inside_its_box(name):
    outline, solid = icons.paths(name)
    r = outline.boundingRect().united(solid.boundingRect())
    assert r.left() >= 1 and r.top() >= 1 and r.right() <= 23 and r.bottom() <= 23 and max(r.width(), r.height()) > 6


def test_every_tool_has_an_icon():
    tools = {*app_module.IMAGE_TOOLS, *app_module.VIDEO_TOOLS, *app_module.AUDIO_TOOLS, *app_module.PDF_TOOLS,
             *app_module.PDF_TOOLS_MANY, "Join", "Unlock"}
    assert all(app_module.GLYPHS[t] in icons.RECIPES for t in tools)


def test_file_label_reads_as_plain_text_and_is_never_markup():
    l = FileLabel("<b>a & b</b>.png  ·  2 KB  ·  mono")
    assert l.text() == "<b>a & b</b>.png  ·  2 KB  ·  mono"
    assert "&lt;b&gt;a &amp; b" in super(FileLabel, l).text()


def test_choice_can_fold_over_lines():
    _, grp = toggle_row(["a", "b", "c", "d"], 1, columns=2)
    assert grp.checkedId() == 1 and grp.exclusive()


def test_slider_jumps_to_the_click_and_double_click_resets():
    s = slider(-100, 100, 0)
    s.resize(218, 22)
    QTest.mouseClick(s, Qt.LeftButton, pos=QPoint(159, 11))
    assert s.value() == 50
    QTest.keyClick(s, Qt.Key_Right)
    assert s.value() == 51
    QTest.mouseDClick(s, Qt.LeftButton, pos=QPoint(159, 11))
    assert s.value() == 0


def test_crop_never_offers_more_pixels_than_the_picture_has(tmp_path):
    from PIL import Image
    from dragshift.tools import CropWindow
    Image.new("RGB", (1600, 1100)).save(tmp_path / "p.jpg")
    w = CropWindow(tmp_path / "p.jpg", None)
    assert (w.w.value(), w.h.value()) == (1600, 1100)
    w._rotate(90)
    assert (w.w.value(), w.h.value()) == (1100, 1600)
    w.reset()
    assert (w.w.value(), w.h.value()) == (1600, 1100)


def test_window_follows_a_change_between_light_and_dark(tmp_path, monkeypatch):
    from PIL import Image
    from dragshift.tools import EditWindow
    Image.new("RGB", (60, 40)).save(tmp_path / "p.jpg")
    monkeypatch.setenv("DRAGSHIFT_THEME", "light")
    w = EditWindow(tmp_path / "p.jpg", None)
    assert theme.LIGHT.surface in w.styleSheet()
    monkeypatch.setenv("DRAGSHIFT_THEME", "dark")
    w._recolor()
    assert theme.DARK.surface in w.styleSheet()
    nameless = [b for b in w.findChildren(QPushButton) if not b.text() and not b.accessibleName()]
    assert not nameless


def test_menu_marks_the_slice_under_the_pointer():
    pm = radial.sample_picture(200)
    img = pm.toImage()
    lit, plain = img.pixelColor(110, 280).lightness(), img.pixelColor(290, 280).lightness()
    assert lit > plain + 60


def test_closing_a_window_leaves_no_widget_owned_by_python(tmp_path):
    """PySide would delete those twice when the app quits, and crash."""
    import shiboken6
    from PySide6.QtWidgets import QWidget
    from dragshift.settings import Settings, SettingsWindow
    w = SettingsWindow(Settings())
    w._adopt()
    assert not [c for c in w.findChildren(QWidget) if shiboken6.ownedByPython(c)]
