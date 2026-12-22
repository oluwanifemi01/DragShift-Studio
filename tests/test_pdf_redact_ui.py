"""The Redact and Unlock windows and the PDF menu, driven offscreen."""
import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import pytest
from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QMouseEvent
from PySide6.QtWidgets import QApplication

from dragshift import imaging, pdf_redact
from dragshift.convert import fitz
from dragshift.tools_pdf_redact import PdfRedactWindow, UnlockWindow


@pytest.fixture(scope="module")
def qapp():
    return QApplication.instance() or QApplication([])


@pytest.fixture
def pdf(tmp_path):
    d = fitz.open()
    d.new_page().insert_text((72, 100), "Call Ada Obi on 515-555-0142 or ada@example.com")
    d.new_page().insert_text((72, 100), "Ada Obi signed here")
    d.save(tmp_path / "Form.pdf")
    return tmp_path / "Form.pdf"


class Notes:
    def __init__(self):
        self.calls = []

    def __call__(self, action, srcs, outs, extra=""):
        self.calls.append((action, outs, extra))


def rows(w):
    return [w.list.item(i).text().split("   ")[1] for i in range(w.list.count())]


def drag(view, a, b):
    for kind, pt in ((QMouseEvent.MouseButtonPress, a), (QMouseEvent.MouseMove, b), (QMouseEvent.MouseButtonRelease, b)):
        QApplication.sendEvent(view, QMouseEvent(kind, pt, pt, Qt.LeftButton, Qt.LeftButton, Qt.NoModifier))


def test_search_untick_and_save(qapp, pdf):
    notes = Notes()
    w = PdfRedactWindow(pdf, notes)
    assert not w.primary_btn.isEnabled()
    w.query.setText("ada obi")
    w.search()
    w.search()                                            # searching twice adds nothing twice
    assert rows(w) == ["Ada Obi", "Ada Obi"]
    w.list.item(1).setCheckState(Qt.Unchecked)
    assert w.primary_btn.text() == "Remove 1 and save"
    w.save()
    (action, (out,), extra), = notes.calls
    texts = [p.text for p in pdf_redact.read_pages(out)]
    assert action == "tool:Redact" and extra == "1 area"
    assert "Ada" not in texts[0] and "Ada Obi" in texts[1]


def test_detecting_types_can_be_turned_off_again(qapp, pdf):
    w = PdfRedactWindow(pdf, Notes())
    w.kinds["Emails"].setChecked(True)
    w.kinds["Phone numbers"].setChecked(True)
    assert rows(w) == ["ada@example.com", "515-555-0142"]
    w.kinds["Emails"].setChecked(False)
    assert rows(w) == ["515-555-0142"]


def test_drawn_box_and_undo(qapp, pdf):
    notes = Notes()
    w = PdfRedactWindow(pdf, notes)
    w.view.resize(600, 800)
    r = pdf_redact.find_text(w.pages, "Call")[0].rects[0]
    k = 1.8
    a, b = (w.view.to_widget(QPointF(x * k, y * k)) for x, y in ((r[0] - 2, r[1] - 2), (r[2] + 1, r[3] + 2)))
    drag(w.view, a, b)
    assert rows(w) == ["Drawn box"]
    w.undo_box()
    assert rows(w) == [] and not w.primary_btn.isEnabled()
    drag(w.view, a, b)
    w.save()
    assert pdf_redact.read_pages(notes.calls[0][1][0])[0].text.startswith("Ada Obi")


def test_window_does_not_keep_the_file_open(qapp, pdf):
    w = PdfRedactWindow(pdf, Notes())
    assert w.doc.name != str(pdf)          # opened from memory, so Windows can still move the file
    pdf.rename(pdf.with_name("moved.pdf"))


def test_scan_says_search_wont_work(qapp, tmp_path):
    d = fitz.open()
    d.new_page()
    d.save(tmp_path / "scan.pdf")
    assert "looks like a scan" in PdfRedactWindow(tmp_path / "scan.pdf", Notes()).hint.text()


def test_unlock_window(qapp, pdf):
    locked = imaging.protect_pdf(pdf, "letmein")
    notes = Notes()
    w = UnlockWindow(locked, notes)
    w.pw.setText("nope")
    w.save()
    assert not notes.calls and "doesn't open" in w.msg.text()
    w.pw.setText("letmein")
    w.save()
    assert not pdf_redact.is_locked(notes.calls[0][1][0])


def test_menus(qapp, pdf):
    from dragshift.app import DragShiftApp

    def tools(*paths):
        return [i.label for i in DragShiftApp.build_rings(None, [str(p) for p in paths])["Tools"]]
    assert tools(pdf) == ["Edit text", "Redact", "Compress", "Split", "Rotate", "Protect", "Extract", "Metadata"]
    assert tools(pdf, pdf) == ["Merge", "Compress", "Split", "Rotate", "Extract"]
    locked = imaging.protect_pdf(pdf, "pw12")
    assert list(DragShiftApp.build_rings(None, [str(locked)])) == ["Tools"] and tools(locked) == ["Unlock"]
