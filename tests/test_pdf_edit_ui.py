"""The Edit PDF text window, driven offscreen with real mouse events."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from dragshift.convert import fitz
from dragshift.pdf_text import Outcome, Style
from dragshift.tools_pdf_edit import PdfEditWindow

from test_pdf_text import subset_font_pdf, words


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


class Notes:
    def __init__(self):
        self.calls = []

    def __call__(self, action, srcs, outs, extra=""):
        self.calls.append((action, outs, extra))


@pytest.fixture
def win(qapp, tmp_path):
    w = PdfEditWindow(subset_font_pdf(tmp_path / "Invoice.pdf"), Notes())
    w._confirm_discard = lambda: True
    yield w
    w.close()


def at(w, text):
    i = next(i for i, p in enumerate(w.paragraphs()) if text in p.text)
    return i, w.canvas.box(w.paragraphs()[i]).center()


def mouse(w, *steps):
    kinds = [QMouseEvent.MouseButtonPress] + [QMouseEvent.MouseMove] * (len(steps) - 2) + [QMouseEvent.MouseButtonRelease]
    for kind, pt in zip(kinds, steps):
        held = Qt.NoButton if kind == QMouseEvent.MouseButtonRelease else Qt.LeftButton
        QApplication.sendEvent(w.canvas, QMouseEvent(kind, pt, pt, Qt.LeftButton, held, Qt.NoModifier))


def test_click_type_click_away_save(win):
    assert not win.primary_btn.isEnabled()
    _, c = at(win, "Invoice")
    mouse(win, c, c)
    assert win.editor is not None and win.editor.toPlainText() == "Invoice total: 1200 dollars"
    win.editor.setPlainText("Invoice total: 2100 dollars")
    mouse(win, QPointF(5, 5), QPointF(5, 5))                    # click on empty page
    assert win.editor is None and "own font" in win.msg.text() and win.primary_btn.isEnabled()
    win.save()
    (action, (out,), extra), = win.notify.calls
    assert action == "tool:Edit text" and extra == "1 change" and "2100 dollars" in words(out)


def test_escape_cancels_typing_not_the_window(win):
    i, _ = at(win, "Invoice")
    win.start_typing(i)
    win.editor.setPlainText("oops")
    QTest.keyClick(win.editor, Qt.Key_Escape)
    assert win.editor is None and not win.pdf.can_undo and "Invoice total" in win.pdf.doc[0].get_text()


def test_dragging_moves_the_text(win):
    i, c = at(win, "Second")
    y = win.paragraphs()[i].lines[0].y
    mouse(win, c, c + QPointF(10, 60), c + QPointF(20, 125), c + QPointF(20, 125))
    j, _ = at(win, "Second")
    assert win.paragraphs()[j].lines[0].y == pytest.approx(y + 125 / win.zoom, abs=0.5)
    assert win.chosen == j and win.editor is None


def test_style_buttons_keep_the_text_chosen(win):
    i, _ = at(win, "Second")
    win.choose(i)
    win.bold_btn.click()
    assert win.paragraphs()[win.chosen].style.font.bold and win.bold_btn.isChecked()
    win.restyle(Style(color=0x112233))
    assert win.paragraphs()[win.chosen].style.color == 0x112233


def test_undo_redo_delete(win):
    i, _ = at(win, "Second")
    win.choose(i)
    win.delete_chosen()
    assert "Second" not in win.pdf.doc[0].get_text()
    win.undo_change()
    assert "Second" in win.pdf.doc[0].get_text() and win.redo_btn.isEnabled()
    win.redo_change()
    assert "Second" not in win.pdf.doc[0].get_text()


def test_add_text(win):
    win.add_btn.click()
    mouse(win, QPointF(120, 500), QPointF(120, 500))
    win.editor.setPlainText("Paid")
    win.finish_typing()
    assert "Paid" in win.pdf.doc[0].get_text() and not win.adding


def test_find_and_replace(win):
    win.query.setText("total")
    win.find_next()
    assert "total" in win.paragraphs()[win.chosen].text
    win.swap.setText("lot")
    win.replace_everywhere()
    assert "Invoice lot:" in win.pdf.doc[0].get_text() and win.msg.text().startswith("Replaced 1 time")
    win.query.setText("zebra")
    win.find_next()
    assert "wasn't found" in win.msg.text()


def test_enter_never_saves(win):
    i, _ = at(win, "Second")
    win.choose(i)
    win.delete_chosen()
    win._enter()
    assert not win.notify.calls


def test_unsaved_changes_are_not_lost_by_accident(win):
    win.choose(at(win, "Second")[0])
    win.delete_chosen()
    win._confirm_discard = lambda: False
    assert win.close() is False
    win._confirm_discard = lambda: True


def test_scan_explains_itself(qapp, tmp_path):
    d = fitz.open()
    d.new_page()
    d.save(tmp_path / "scan.pdf")
    w = PdfEditWindow(tmp_path / "scan.pdf", Notes())
    assert "a scan" in w.msg.text()


def test_font_messages():
    say = PdfEditWindow.explain
    assert "own font" in say(Outcome(0))
    assert "has no 3 4" in say(Outcome(0, "lookalike", "Times-Roman", "34")) and "similar font" in say(Outcome(0, "lookalike", "X", "3"))
    assert "Georgia from this computer" in say(Outcome(0, "installed", "Georgia"))
    assert "has no 7; taken from the same font" in say(Outcome(0, "installed", "Georgia", "7"))
    assert "runs into" in say(Outcome(0, overflow=True))
