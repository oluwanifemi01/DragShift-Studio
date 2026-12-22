"""Edit PDF text: click words on the page and type. Drag a paragraph to move it."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QPointF, QRectF, QSize, Qt, QThreadPool, QTimer, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QImage, QKeySequence, QPainter, QPen, QPixmap, QShortcut, QTextCursor
from PySide6.QtWidgets import (QApplication, QCheckBox, QColorDialog, QDoubleSpinBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
                               QListWidget, QListWidgetItem, QMessageBox, QPlainTextEdit, QPushButton, QScrollArea,
                               QWidget)

from .convert import fitz
from .pdf_fonts import INSTALLED, ORIGINAL, lookalike_kind
from .pdf_text import Outcome, Paragraph, PdfText, Style, write_copy
from .tools import ToolWindow
from .tools_pdf import BATCH, _ThumbJob, placeholder
from .util import UserError, keep, release
from .widgets import button, icon_button, well

ZOOMS = (0.75, 1.0, 1.25, 1.5, 2.0, 3.0)
DRAG_AT = 5                    # pixels the mouse must travel before a click becomes a move
SCREEN_FONT = {"helv": "Helvetica", "tiro": "Times New Roman", "cour": "Courier New"}
PAGE_THUMB = QSize(84, 110)


# ---------------------------------------------------------------- typing box
class InlineEditor(QPlainTextEdit):
    """The box that appears over a paragraph while it's being typed in."""
    finished = Signal(bool)          # True = keep the text, False = cancelled

    def keyPressEvent(self, e):
        if e.key() == Qt.Key_Escape:
            self.finished.emit(False)
        elif e.key() in (Qt.Key_Return, Qt.Key_Enter) and e.modifiers() & (Qt.ControlModifier | Qt.MetaModifier):
            self.finished.emit(True)
        else:
            super().keyPressEvent(e)


# ---------------------------------------------------------------- the page
class PageCanvas(QWidget):
    """The page at the current zoom, with outlines on the paragraph under the mouse."""

    def __init__(self, owner: "PdfEditWindow"):
        super().__init__()
        self.owner = owner
        self.pix = QPixmap()
        self.hot: int | None = None
        self._press: QPointF | None = None
        self._shift = QPointF()
        self.setMouseTracking(True)

    def show_image(self, image: QImage, size: QSize):
        self.pix = QPixmap.fromImage(image)
        self.setFixedSize(size)
        self.hot = None
        self.update()

    def box(self, para: Paragraph) -> QRectF:
        x0, y0, x1, y1 = (v * self.owner.zoom for v in para.rect)
        return QRectF(x0, y0, x1 - x0, y1 - y0).adjusted(-3, -2, 3, 2)

    def hit(self, pos: QPointF) -> int | None:
        found = [i for i, p in enumerate(self.owner.paragraphs()) if self.box(p).contains(pos)]
        return min(found, key=lambda i: self.box(self.owner.paragraphs()[i]).height()) if found else None

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        self.owner.finish_typing()
        self._press, self._shift = e.position(), QPointF()
        self.hot = self.hit(e.position())
        self.update()

    def mouseMoveEvent(self, e):
        if self._press is not None and e.buttons() & Qt.LeftButton:
            d = e.position() - self._press
            if self.hot is not None and not self.owner.adding and (self._shift != QPointF() or d.manhattanLength() > DRAG_AT):
                self._shift = d
                self.setCursor(Qt.ClosedHandCursor)
                self.update()
            return
        hot = self.hit(e.position())
        if hot != self.hot:
            self.hot = hot
            self.update()
        self.setCursor(Qt.CrossCursor if self.owner.adding else Qt.IBeamCursor if hot is not None else Qt.ArrowCursor)

    def mouseReleaseEvent(self, e):
        start, shift = self._press, self._shift
        self._press, self._shift = None, QPointF()
        if start is None:
            return
        if self.owner.adding:
            self.owner.start_new_text(e.position())
        elif self.hot is None:
            self.owner.choose(None)
        elif shift != QPointF():
            self.owner.drop_at(self.hot, shift / self.owner.zoom)
        else:
            self.owner.choose(self.hot)
            self.owner.start_typing(self.hot)

    def leaveEvent(self, e):
        self.hot = None
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHint(QPainter.SmoothPixmapTransform)
        p.drawPixmap(self.rect(), self.pix)
        paras = self.owner.paragraphs()
        for i, colour in ((self.owner.chosen, "#2f7dff"), (self.hot, "#7aaeff")):
            if i is None or i >= len(paras):
                continue
            r = self.box(paras[i])
            if i == self.hot and self._shift != QPointF():
                r.translate(self._shift)
            locked = bool(paras[i].locked)
            p.setPen(QPen(QColor("#999999" if locked else colour), 1.4, Qt.DashLine if locked else Qt.SolidLine))
            p.setBrush(QColor(47, 125, 255, 18))
            p.drawRoundedRect(r, 3, 3)


# ---------------------------------------------------------------- the window
class PdfEditWindow(ToolWindow):
    tool_name = "Edit text"

    def __init__(self, path, notify):
        super().__init__("Edit PDF text", path, notify, size=(1120, 860))
        self.pdf = PdfText(self.path)
        self.page_no = 0
        self.zoom = 1.25
        self.chosen: int | None = None
        self.adding = False
        self.editor: InlineEditor | None = None
        self._typing: tuple | None = None         # ("edit", paragraph index) or ("add", x, y)
        self._saved = False
        n = self.pdf.page_count
        self.subtitle.setText(f"{self.subtitle.text()}  ·  {n} page{'s' if n != 1 else ''}")
        self.body.addLayout(self._style_bar())
        self.body.addLayout(self._find_bar())
        self.body.addLayout(self._pages(), 1)
        self.msg = QLabel()
        self.msg.setObjectName("dim")
        self.msg.setWordWrap(True)
        self.msg.setMinimumHeight(34)
        self.body.addWidget(self.msg)
        self.body.addLayout(self.footer("Save edited copy", self.save))
        QShortcut(QKeySequence.Undo, self, activated=self.undo_change)
        QShortcut(QKeySequence.Redo, self, activated=self.redo_change)
        self.show_page(0)
        self._load_thumbs(0)
        self._welcome()

    # ---- layout
    def _button(self, text: str, tip: str, on_click, checkable: bool = False) -> QPushButton:
        glyph, _, label = text.rpartition(":")
        b = button(label, on_click, glyph, tip, checkable)
        b.setFocusPolicy(Qt.NoFocus)          # so a click doesn't close the typing box first
        return b

    def _icon(self, glyph: str, name: str, on_click) -> QPushButton:
        b = icon_button(glyph, name, on_click)
        b.setFocusPolicy(Qt.NoFocus)
        return b

    def _style_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.undo_btn = self._icon("undo", "Undo", lambda: self.undo_change())
        self.redo_btn = self._icon("redo", "Redo", lambda: self.redo_change())
        self.size_box = QDoubleSpinBox()
        self.size_box.setRange(3, 200)
        self.size_box.setDecimals(1)
        self.size_box.setSuffix(" pt")
        self.size_box.setSpecialValueText("Size")       # shown while nothing is chosen
        self.size_box.setAccessibleName("Text size")
        self.size_box.setMinimumWidth(100)
        self.size_box.setKeyboardTracking(False)
        self.bold_btn = self._button("B", "Bold", lambda on: self.restyle(Style(bold=on)), True)
        self.italic_btn = self._button("I", "Italic", lambda on: self.restyle(Style(italic=on)), True)
        self.bold_btn.setStyleSheet("font-weight: 800; padding: 5px 11px;")
        self.italic_btn.setStyleSheet("font-style: italic; padding: 5px 12px;")
        self.colour_btn = self._button("palette:Colour", "Text colour", lambda: self._pick_colour())
        self.delete_btn = self._icon("trash", "Delete the chosen text", lambda: self.delete_chosen())
        self.add_btn = self._button("plus:Add text", "Then click where it should go", lambda on: self._set_adding(on), True)
        zoom_out = self._icon("minus", "Zoom out", lambda: self._step_zoom(-1))
        zoom_in = self._icon("plus", "Zoom in", lambda: self._step_zoom(1))
        self.zoom_label = QLabel()
        for w in (self.undo_btn, self.redo_btn):
            row.addWidget(w)
        row.addSpacing(12)
        for w in (self.size_box, self.bold_btn, self.italic_btn, self.colour_btn, self.delete_btn):
            row.addWidget(w)
        row.addSpacing(12)
        row.addWidget(self.add_btn)
        row.addStretch(1)
        for w in (zoom_out, self.zoom_label, zoom_in):
            row.addWidget(w)
        self.size_box.valueChanged.connect(lambda v: self.restyle(Style(size=v)))
        return row

    def _find_bar(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.query, self.swap = QLineEdit(), QLineEdit()
        self.query.setPlaceholderText("Find in this PDF")
        self.swap.setPlaceholderText("Replace with")
        self.match_case = QCheckBox("Match case")
        row.addWidget(self.query, 1)
        row.addWidget(self._button("Find next", "Go to the next match", lambda: self.find_next()))
        row.addWidget(self.swap, 1)
        row.addWidget(self._button("Replace all", "Replace every match in the document", lambda: self.replace_everywhere()))
        row.addWidget(self.match_case)
        return row

    def _pages(self) -> QHBoxLayout:
        row = QHBoxLayout()
        self.thumbs = QListWidget()
        self.thumbs.setIconSize(PAGE_THUMB)
        self.thumbs.setFixedWidth(136)
        self.thumbs.setObjectName("pages")
        for i in range(self.pdf.page_count):
            self.thumbs.addItem(QListWidgetItem(placeholder(i + 1), str(i + 1)))
        self.thumbs.setVisible(self.pdf.page_count > 1)
        self.thumbs.currentRowChanged.connect(lambda r: r >= 0 and r != self.page_no and self.show_page(r))
        row.addWidget(self.thumbs)
        self.canvas = PageCanvas(self)
        self.area = QScrollArea()
        self.area.setWidget(self.canvas)
        self.area.setAlignment(Qt.AlignCenter)
        self.area.setFrameShape(QFrame.NoFrame)
        self.area.viewport().installEventFilter(self)
        row.addWidget(well(self.area), 1)
        return row

    def eventFilter(self, obj, e):
        if e.type() == QEvent.Wheel and e.modifiers() & Qt.ControlModifier:
            self._step_zoom(1 if e.angleDelta().y() > 0 else -1)
            return True
        return super().eventFilter(obj, e)

    def _load_thumbs(self, start: int):
        if start >= self.pdf.page_count or self.pdf.page_count == 1:
            return
        job = _ThumbJob(self.path, start, BATCH)

        def done(first, images):
            release(job)
            try:
                for k, img in enumerate(images):
                    self.thumbs.item(first + k).setIcon(QIcon(QPixmap.fromImage(img)))
                self._load_thumbs(first + BATCH)
            except (RuntimeError, AttributeError):      # window closed while loading
                pass

        job.sig.done.connect(done)
        QThreadPool.globalInstance().start(keep(job))

    # ---- showing
    def paragraphs(self) -> list[Paragraph]:
        try:
            return self.pdf.paragraphs(self.page_no)
        except UserError:          # a damaged page: show it, with nothing to click
            return []

    def _welcome(self):
        text = "Click any text to change it. Drag text to move it."
        if not any(not p.locked for p in self.paragraphs()):
            locked = next((p.locked for p in self.paragraphs()), "")
            text = locked or "There's no text on this page to edit. If you can see words, the page is a picture (a scan)."
        if self.pdf.signed:
            text = "This PDF is digitally signed. Editing it makes the signature invalid.  " + text
        self.msg.setText(text)

    def show_page(self, n: int):
        self.finish_typing()
        self.page_no = min(max(n, 0), self.pdf.page_count - 1)
        self.chosen = None
        self.thumbs.setCurrentRow(self.page_no)
        self._draw()

    def _draw(self):
        page, ratio = self.pdf.doc[self.page_no], self.devicePixelRatioF()
        k = self.zoom * ratio
        pix = page.get_pixmap(matrix=fitz.Matrix(k, k), alpha=False)
        img = QImage(pix.samples, pix.width, pix.height, pix.stride, QImage.Format_RGB888).copy()
        self.canvas.show_image(img, QSize(round(page.rect.width * self.zoom), round(page.rect.height * self.zoom)))
        self.zoom_label.setText(f"{self.zoom:.0%}")
        self._sync()

    def _step_zoom(self, by: int):
        self.finish_typing()
        near = min(range(len(ZOOMS)), key=lambda i: abs(ZOOMS[i] - self.zoom))
        self.zoom = ZOOMS[min(max(near + by, 0), len(ZOOMS) - 1)]
        self._draw()

    def _sync(self):
        """Match the buttons to what's chosen."""
        para = self.paragraphs()[self.chosen] if self.chosen is not None and self.chosen < len(self.paragraphs()) else None
        usable = para is not None and not para.locked
        for w in (self.size_box, self.bold_btn, self.italic_btn, self.colour_btn, self.delete_btn):
            w.setEnabled(usable)
        if usable:
            look = para.style
            self.size_box.blockSignals(True)
            self.size_box.setValue(look.size)
            self.size_box.blockSignals(False)
            self.bold_btn.setChecked(look.font.bold)
            self.italic_btn.setChecked(look.font.italic)
        else:
            self.size_box.blockSignals(True)
            self.size_box.setValue(self.size_box.minimum())
            self.size_box.blockSignals(False)
        self.undo_btn.setEnabled(self.pdf.can_undo)
        self.redo_btn.setEnabled(self.pdf.can_redo)
        self.primary_btn.setEnabled(self.pdf.can_undo)
        self.canvas.update()

    def choose(self, index: int | None):
        self.chosen = index
        self._sync()

    # ---- typing
    def _open_editor(self, rect: QRectF, text: str, family: str, size: float, bold: bool, italic: bool):
        ed = InlineEditor(self.canvas)
        f = QFont(family)
        f.setPixelSize(max(6, round(size * self.zoom)))
        f.setBold(bold)
        f.setItalic(italic)
        ed.setFont(f)
        ed.setPlainText(text)
        ed.setStyleSheet("QPlainTextEdit { background: #ffffff; color: #111111; border: 2px solid #2f7dff;"
                         " border-radius: 4px; padding: 0; selection-background-color: #b7d3ff;"
                         " selection-color: #111111; }")
        ed.document().setDocumentMargin(2)
        ed.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        wide = max(rect.width() * 1.06 + 24, 140)
        lines = max(1, round(rect.height() / max(1.0, size * self.zoom * 1.15)))
        tall = max(rect.height() + 14, (lines + 0.6) * ed.fontMetrics().lineSpacing() + 12)
        ed.setGeometry(round(rect.x() - 4), round(rect.y() - 6), round(min(wide, self.canvas.width() - rect.x() + 4)), round(tall))
        ed.finished.connect(self._typing_done)
        self.editor = ed
        ed.show()
        ed.setFocus()
        ed.moveCursor(QTextCursor.End)

    def start_typing(self, index: int):
        para = self.paragraphs()[index]
        if para.locked:
            self.msg.setText(para.locked)
            return
        look = para.style
        self._typing = ("edit", index)
        self._open_editor(self.canvas.box(para), para.text, SCREEN_FONT[lookalike_kind(look.font)], look.size,
                          look.font.bold, look.font.italic)
        self.msg.setText("Type your change, then click anywhere outside the box. Esc cancels. Enter starts a new line.")

    def start_new_text(self, pos: QPointF):
        self._set_adding(False)
        size = 12.0
        self._typing = ("add", pos.x() / self.zoom, pos.y() / self.zoom)
        self._open_editor(QRectF(pos.x(), pos.y() - size * self.zoom, 260, size * self.zoom * 1.3), "", "Helvetica", size,
                          False, False)
        self.msg.setText("Type the new text, then click anywhere outside the box.")

    def finish_typing(self):
        if self.editor is not None:
            self._typing_done(True)

    def _typing_done(self, keep_it: bool):
        ed, job, self.editor, self._typing = self.editor, self._typing, None, None
        if ed is None:
            return
        text = ed.toPlainText()
        ed.hide()
        ed.deleteLater()
        if not keep_it or job is None:
            self.msg.setText("Cancelled. Nothing changed.")
        elif job[0] == "edit":
            self._apply(lambda: self.pdf.edit(self.page_no, job[1], text))
        elif text.strip():
            self._apply(lambda: self.pdf.add(self.page_no, job[1], job[2], text))

    # ---- changes
    def _apply(self, change) -> bool:
        steps = self.pdf.steps
        QApplication.setOverrideCursor(Qt.WaitCursor)       # a crowded page can take a few seconds
        try:
            out = change()
        except UserError as e:
            self.msg.setText(str(e))
            self._draw()
            return False
        finally:
            QApplication.restoreOverrideCursor()
        if self.pdf.steps != steps:
            self.chosen = None
            self.msg.setText(self.explain(out))
        self._draw()
        return True

    @staticmethod
    def explain(out: Outcome) -> str:
        if out.font == ORIGINAL:
            text = "Done, in the document's own font."
        else:
            letters = " ".join(out.missing[:8])
            if out.font == INSTALLED:
                text = (f"Done. This PDF's font has no {letters}; taken from the same font on this computer." if letters
                        else f"Done, in {out.font_name} from this computer: the same font the PDF asks for.")
            else:
                why = f"This PDF's font has no {letters}" if letters else "This PDF's own font can't be reused"
                text = f"{why}, so the text you edited now uses a similar font ({out.font_name})."
        return text + ("  ⚠ It now runs into something else or off the page: shorten it, make it smaller or move it."
                       if out.overflow else "")

    def _on_chosen(self, make):
        """Apply a change to the chosen paragraph and keep it chosen."""
        self.finish_typing()
        if self.chosen is None or self.chosen >= len(self.paragraphs()):
            return
        i, old = self.chosen, self.paragraphs()[self.chosen]
        if self._apply(lambda: make(i)):
            self.choose(self._nearest(old))

    def _nearest(self, old: Paragraph, dx: float = 0, dy: float = 0) -> int | None:
        paras = self.paragraphs()
        x, y = old.rect[0] + dx, old.lines[0].y + dy
        return min(range(len(paras)), key=lambda k: abs(paras[k].rect[0] - x) + abs(paras[k].lines[0].y - y)) if paras else None

    def restyle(self, look: Style):
        self._on_chosen(lambda i: self.pdf.edit(self.page_no, i, style=look))

    def _pick_colour(self):
        self.finish_typing()
        if self.chosen is None:
            return
        c = QColorDialog.getColor(QColor(self.paragraphs()[self.chosen].style.color), self, "Text colour")
        if c.isValid():
            self.restyle(Style(color=c.rgb() & 0xFFFFFF))

    def delete_chosen(self):
        if self.editor is not None:
            self._typing_done(False)
        if self.chosen is not None:
            i = self.chosen
            self._apply(lambda: self.pdf.edit(self.page_no, i, ""))
            self.msg.setText("Deleted. Undo brings it back.")

    def drop_at(self, index: int, by: QPointF):
        old = self.paragraphs()[index]
        if old.locked:
            self.msg.setText(old.locked)
            self.canvas.update()
        elif self._apply(lambda: self.pdf.edit(self.page_no, index, move=(by.x(), by.y()))):
            self.choose(self._nearest(old, by.x(), by.y()))

    def _set_adding(self, on: bool):
        self.finish_typing()
        self.adding = on
        self.add_btn.setChecked(on)
        if on:
            self.msg.setText("Click where the new text should go.")

    def _travel(self, page: int | None):
        if page is None:
            return
        self.chosen = None
        if page != self.page_no:
            self.show_page(page)
        else:
            self._draw()

    def undo_change(self):
        if self.editor is not None:       # while typing, undo belongs to the typing box
            self.editor.undo()
        else:
            self._travel(self.pdf.undo())

    def redo_change(self):
        if self.editor is not None:
            self.editor.redo()
        else:
            self._travel(self.pdf.redo())

    # ---- find and replace
    def find_next(self):
        self.finish_typing()
        hits = self.pdf.find(self.query.text(), self.match_case.isChecked())
        spots = sorted({h[:2] for h in hits})
        if not spots:
            self.msg.setText(f"“{self.query.text()}” wasn't found in text that can be edited." if self.query.text() else "Type what to find first.")
            return
        here = (self.page_no, -1 if self.chosen is None else self.chosen)
        page, index = next((s for s in spots if s > here), spots[0])
        if page != self.page_no:
            self.show_page(page)
        self.choose(index)
        r = self.canvas.box(self.paragraphs()[index]).center()
        self.area.ensureVisible(round(r.x()), round(r.y()), 120, 120)
        self.msg.setText(f"Found {len(hits)} time{'s' if len(hits) != 1 else ''} in the document.")

    def replace_everywhere(self):
        self.finish_typing()
        if not self.query.text():
            self.msg.setText("Type what to find first.")
            return
        try:
            n, outs = self.pdf.replace_all(self.query.text(), self.swap.text(), self.match_case.isChecked())
        except UserError as e:
            self.msg.setText(str(e))
            self._draw()
            return
        self.chosen = None
        self._draw()
        worst = next((o for o in outs if o.overflow or o.font != ORIGINAL), None)
        self.msg.setText(f"Replaced {n} time{'s' if n != 1 else ''}." + (f" {self.explain(worst)}" if worst else ""))

    # ---- leaving
    def _enter(self):
        """Enter never saves by surprise: it finds, or does nothing."""
        if self.query.hasFocus():
            self.find_next()
        elif self.swap.hasFocus():
            self.replace_everywhere()

    def save(self):
        self.finish_typing()
        if not self.pdf.can_undo:
            return
        src, data, n = self.path, self.pdf.current_bytes(), self.pdf.steps
        self._saved = True
        self.run(lambda: write_copy(src, data), "Saving…", extra=f"{n} change{'s' if n != 1 else ''}")

    def closeEvent(self, e):
        self.finish_typing()
        if self.pdf.can_undo and not self._saved and not self._confirm_discard():
            e.ignore()
            return
        super().closeEvent(e)
        QTimer.singleShot(0, self.pdf.close)

    def _confirm_discard(self) -> bool:
        ask = QMessageBox.question(self, "Discard changes?", "Your changes to this PDF haven't been saved. Close anyway?",
                                   QMessageBox.Discard | QMessageBox.Cancel, QMessageBox.Cancel)
        return ask == QMessageBox.Discard

