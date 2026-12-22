"""Editing PDF text: fonts are reused, nothing else on the page moves, and the file says what it shows."""
import io

import pytest

from dragshift import pdf_fonts, pdf_text
from dragshift.convert import fitz
from dragshift.pdf_text import PdfText, Style
from dragshift.util import UserError


def subset_font_pdf(path, lines=("Invoice total: 1200 dollars", "Second line stays put."), family="Charis SIL"):
    """A PDF whose fonts hold only the letters used, like real-world files."""
    d = fitz.open()
    p = d.new_page()
    p.draw_rect(fitz.Rect(50, 50, 545, 130), fill=(.93, .95, 1), color=None)
    html = "".join(f"<p>{t}</p>" for t in lines)
    p.insert_htmlbox(fitz.Rect(60, 60, 540, 700), html, css="p{font-family:serif;font-size:14px}")
    d.subset_fonts()
    d.save(path, garbage=4, deflate=True)
    return path


@pytest.fixture
def pdf(tmp_path):
    return subset_font_pdf(tmp_path / "Invoice.pdf")


def index(doc, text, page=0):
    return next(i for i, p in enumerate(doc.paragraphs(page)) if text in p.text)


def change(doc, old, new, page=0, **kw):
    i = index(doc, old, page)
    return doc.edit(page, i, doc.paragraphs(page)[i].text.replace(old, new), **kw)


def pixels(doc, page=0, clip=None):
    return doc.doc[page].get_pixmap(dpi=100, clip=clip).samples


def words(path, page=0):
    with fitz.open(path) as d:
        return " ".join(d[page].get_text(sort=True).split())


# ---------------------------------------------------------------- the basic promise
def test_letters_already_in_the_file_keep_the_original_font(pdf):
    d = PdfText(pdf)
    out = change(d, "1200", "2100")
    assert out.font == pdf_fonts.ORIGINAL and not out.missing and not out.overflow
    saved, = d.save()
    assert saved.name == "Invoice Edited.pdf"
    assert "Invoice total: 2100 dollars" in words(saved) and "1200" not in words(saved)


def test_new_letters_fall_back_for_the_whole_line(pdf):
    d = PdfText(pdf)
    out = change(d, "1200", "7389")
    assert out.font != pdf_fonts.ORIGINAL and set("7389") <= set(out.missing)
    line = d.paragraphs(0)[index(d, "7389")]
    assert line.text == "Invoice total: 7389 dollars"
    assert len({g.font for g in line.lines[0].glyphs}) == 1            # no mixed looks within the line


def test_only_the_edited_line_changes(pdf):
    d = PdfText(pdf)
    r = d.paragraphs(0)[index(d, "Invoice")].rect
    below = fitz.Rect(0, r[3] + 1, 595, 842)
    before = pixels(d, clip=below)
    change(d, "1200", "2100")
    assert pixels(d, clip=below) == before
    assert len(d.doc[0].get_drawings()) == 1                              # the shaded box is still there


def test_editing_there_and_back_is_the_same_picture(pdf):
    d = PdfText(pdf)
    before = pixels(d)
    change(d, "1200", "2100")
    out = change(d, "2100", "1200")                                       # a second edit of the same line
    assert out.font == pdf_fonts.ORIGINAL
    now = pixels(d)
    assert sum(abs(a - b) > 40 for a, b in zip(before, now)) < len(before) * 0.001


def test_undo_and_redo_then_edit_again(pdf):
    """The PDF library's own undo broke every edit made after it."""
    d = PdfText(pdf)
    before = pixels(d)
    assert not d.can_undo
    change(d, "1200", "2100")
    after = pixels(d)
    assert d.undo() == 0 and pixels(d) == before and d.can_redo
    assert d.redo() == 0 and pixels(d) == after
    d.undo()
    assert change(d, "1200", "2010").font == pdf_fonts.ORIGINAL
    assert not d.can_redo and "2010" in d.doc[0].get_text()


def test_saving_needs_a_change_and_never_touches_the_original(pdf):
    before = pdf.read_bytes()
    d = PdfText(pdf)
    with pytest.raises(UserError, match="Nothing has been changed"):
        d.save()
    change(d, "1200", "2100")
    d.save()
    assert pdf.read_bytes() == before


# ---------------------------------------------------------------- paragraphs
LONG = ("The committee reviewed the annual report and agreed that the changes made during the year had improved the "
        "service for most members, although several members asked for more detail about the cost of the new building "
        "and the reasons for the delay in opening it to the public.")


def test_the_file_is_not_held_open(pdf):
    """Windows won't move, rename or delete a file that is still open."""
    d = PdfText(pdf)
    assert "<memory" in repr(d.doc)       # not opened from the path
    pdf.rename(pdf.with_name("Moved.pdf"))
    assert change(d, "1200", "2100").font == "original"


def test_wrapped_lines_read_as_one_paragraph(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Long.pdf", (LONG, "A separate paragraph.")))
    para = d.paragraphs(0)[index(d, "committee")]
    assert len(para.lines) >= 3 and para.text == LONG


def test_longer_text_rewraps_inside_its_own_width(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Long.pdf", (LONG,)))
    i = index(d, "committee")
    old = d.paragraphs(0)[i]
    new = LONG.replace("annual report", "annual report and the reasons for the delay in the opening of the new building")
    d.edit(0, i, new)
    para = d.paragraphs(0)[index(d, "committee")]
    assert para.text == new and len(para.lines) > len(old.lines)
    assert para.rect[2] <= old.rect[2] + 1 and para.rect[0] == pytest.approx(old.rect[0], abs=0.5)


def test_small_change_leaves_the_other_lines_alone(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Long.pdf", (LONG,)))
    lines = [ln.text for ln in d.paragraphs(0)[0].lines]
    change(d, "members, although", "members, though")
    after = [ln.text for ln in d.paragraphs(0)[0].lines]
    assert sum(a != b for a, b in zip(lines, after)) == 1 and len(after) == len(lines)


def test_replacing_the_first_word_of_a_line_keeps_it_on_that_line(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Long.pdf", (LONG,)))
    lines = [ln.text.strip() for ln in d.paragraphs(0)[0].lines]
    for n in range(1, len(lines)):
        word = lines[n].split()[0]
        wanted = [*lines[:n], lines[n].replace(word, word[::-1], 1), *lines[n + 1:]]
        d.edit(0, 0, " ".join(wanted))
        assert [ln.text.strip() for ln in d.paragraphs(0)[0].lines] == wanted
        d.undo()


def test_running_into_other_text_is_reported(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Long.pdf", ("The report made changes.", "A separate paragraph.")))
    i = index(d, "report made")
    assert d.edit(0, i, "The report made\nchanges and\nchanges and\nchanges.").overflow


def test_bold_words_stay_bold_when_retyped(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Mix.pdf", ("plain text with <b>important</b> words in it",)))
    change(d, "important", "potent")
    para = d.paragraphs(0)[0]
    at = para.text.index("potent")
    assert para.text == "plain text with potent words in it"
    looks = [u.glyph.font.bold for u in para.units()]
    assert all(looks[at:at + 6]) and not looks[at - 2] and not looks[at + 8]


def test_words_typed_before_an_italic_word_are_not_italic(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Mix.pdf", ("read it or ask <i>us</i> about that studio",)))
    change(d, "ask us", "ask the studio about us")
    units = [u for u in d.paragraphs(0)[0].units() if u.text.strip()]
    italic = "".join(u.text for u in units if u.glyph.font.italic)
    assert italic == "us"


def test_column_of_amounts_keeps_its_right_edge(tmp_path):
    d = fitz.open()
    p = d.new_page()
    f = fitz.Font("helv")
    for y, t in ((100, "Amount"), (120, "1,250.00"), (140, "310.50")):
        x = 300 if t == "Amount" else 300 + f.text_length("1,250.00", 11) - f.text_length(t, 11)
        p.insert_text((x, y), t)                       # the heading shares the first amount's left edge
    d.save(tmp_path / "t.pdf")
    doc = PdfText(tmp_path / "t.pdf")
    right = doc.paragraphs(0)[index(doc, "1,250.00")].rect[2]
    change(doc, "1,250.00", "950.00")
    assert doc.paragraphs(0)[index(doc, "950.00")].rect[2] == pytest.approx(right, abs=0.3)


# ---------------------------------------------------------------- look, position, new text
def test_style_changes(pdf):
    d = PdfText(pdf)
    i = index(d, "Second")
    size = d.paragraphs(0)[i].style.size
    d.edit(0, i, style=Style(size=size * 2, color=0xCC0000, bold=True))
    g = d.paragraphs(0)[index(d, "Second")].style
    assert g.size == pytest.approx(size * 2, abs=0.1) and g.color == 0xCC0000 and g.font.bold


def test_moving_and_deleting(pdf):
    d = PdfText(pdf)
    i = index(d, "Second")
    x0, y0, *_ = d.paragraphs(0)[i].rect
    assert d.edit(0, i, move=(40, 100)).font == pdf_fonts.ORIGINAL
    r = d.paragraphs(0)[index(d, "Second")].rect
    assert (r[0], r[1]) == (pytest.approx(x0 + 40, abs=0.2), pytest.approx(y0 + 100, abs=0.2))
    d.edit(0, index(d, "Second"), "")
    assert "Second" not in d.doc[0].get_text() and "Invoice" in d.doc[0].get_text()


def test_adding_text(pdf):
    d = PdfText(pdf)
    d.add(0, 100, 400, "Paid in full\nThank you", size=16, color=0x0000FF)
    para = d.paragraphs(0)[index(d, "Paid")]
    assert para.lines[0].x0 == pytest.approx(100, abs=1) and para.lines[0].y == pytest.approx(400, abs=0.5)
    assert "Thank you" in d.doc[0].get_text()


def test_find_and_replace_all(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Many.pdf", ("Total cost and total tax", "Grand total", "Nothing here")))
    assert len(d.find("total")) == 3 and len(d.find("total", match_case=True)) == 2
    n, outcomes = d.replace_all("total", "tot")
    assert n == 3 and len(outcomes) == 2
    text = d.doc[0].get_text()
    assert "total" not in text.lower() and "Nothing here" in text


def test_missing_letters_are_borrowed_from_another_page(tmp_path):
    one, two = subset_font_pdf(tmp_path / "1.pdf"), subset_font_pdf(tmp_path / "2.pdf", ("Order 3456789 and <b>Second</b> bold",))
    with fitz.open(one) as d, fitz.open(two) as e:
        d.insert_pdf(e)
        d.save(tmp_path / "Both.pdf")
    d = PdfText(tmp_path / "Both.pdf")
    out = change(d, "Invoice total: 1200 dollars", "Invoice total: 3456 dollars")
    assert out.font == pdf_fonts.ORIGINAL
    assert d.edit(0, index(d, "Second"), "Second", Style(bold=True)).font == pdf_fonts.ORIGINAL     # the document's own bold
    assert d.paragraphs(0)[index(d, "Second")].style.font.bold


# ---------------------------------------------------------------- things that must be left alone
def test_links_survive(tmp_path):
    src = subset_font_pdf(tmp_path / "a.pdf")
    with fitz.open(src) as d:
        d[0].insert_link({"kind": fitz.LINK_URI, "from": fitz.Rect(60, 60, 300, 90), "uri": "https://example.com"})
        d.save(tmp_path / "Links.pdf")
    d = PdfText(tmp_path / "Links.pdf")
    change(d, "1200", "2100")
    assert [ln["uri"] for ln in d.doc[0].get_links()] == ["https://example.com"]


def test_locked_text_says_why(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((100, 300), "sideways", rotate=90)
    p.insert_text((100, 400), "scanned words", render_mode=3)
    w = fitz.Widget()
    w.field_name, w.field_type, w.field_value, w.rect = "n", fitz.PDF_WIDGET_TYPE_TEXT, "typed", fitz.Rect(72, 500, 300, 520)
    p.add_widget(w)
    d.save(tmp_path / "locked.pdf")
    doc = PdfText(tmp_path / "locked.pdf")
    why = {p.text: p.locked for p in doc.paragraphs(0)}
    assert "Turned" in why["sideways"] and "scanned page" in why["scanned words"] and "form field" in why["typed"]
    with pytest.raises(UserError, match="Turned"):
        doc.edit(0, index(doc, "sideways"), "x")


def test_a_mismatch_rolls_everything_back(pdf, monkeypatch):
    d = PdfText(pdf)
    before = pixels(d)
    monkeypatch.setattr(PdfText, "_write", staticmethod(lambda page, placed: None))      # writing silently fails
    with pytest.raises(UserError, match="nothing was changed"):
        change(d, "1200", "2100")
    assert pixels(d) == before and not d.can_undo


def test_rotated_page(tmp_path):
    src = subset_font_pdf(tmp_path / "a.pdf")
    with fitz.open(src) as d:
        d[0].set_rotation(90)
        d.save(tmp_path / "Turned.pdf")
    d = PdfText(tmp_path / "Turned.pdf")
    assert all("Turned text" in p.locked for p in d.paragraphs(0))        # reads sideways on screen


# ---------------------------------------------------------------- fonts
def test_font_names():
    k = pdf_fonts.FontKey("ABCDEF+Calibri-BoldItalic", 0)
    assert k.family == "calibri" and k.bold and k.italic
    assert pdf_fonts.FontKey("TimesNewRomanPS-BoldMT", 0).family == "timesnewroman"
    assert pdf_fonts.lookalike_kind(pdf_fonts.FontKey("CMR12", 4)) == "tiro"
    assert pdf_fonts.lookalike_kind(pdf_fonts.FontKey("Menlo-Regular", 0)) == "cour"
    assert pdf_fonts.lookalike_kind(pdf_fonts.FontKey("Inter", 0)) == "helv"


def test_ligature_is_kept_or_spelled_out(tmp_path):
    d = PdfText(subset_font_pdf(tmp_path / "Lig.pdf", ("You may find the first office useful",)))
    change(d, "useful", "lufesu")
    assert d.paragraphs(0)[0].text == "You may find the first office lufesu"


def type1_font() -> bytes:
    """A tiny Type 1 font (letters A and B), encrypted the way real ones are."""
    from fontTools.misc.eexec import encrypt
    from fontTools.misc.psCharStrings import T1CharString

    def cs(program):
        c = T1CharString(program=program)
        c.compile()
        return encrypt(b"\0\0\0\0" + c.bytecode, 4330)[0]

    def box(w):
        return [0, w, "hsbw", 50, 0, "rmoveto", 400, "hlineto", 700, "vlineto", -400, "hlineto", "closepath", "endchar"]
    glyphs = {".notdef": [0, 500, "hsbw", "endchar"], "A": box(600), "B": box(650)}
    body = b"dup /Private 8 dict dup begin /lenIV 4 def /Subrs 0 array\n2 index /CharStrings 3 dict dup begin\n"
    for name, prog in glyphs.items():
        c = cs(prog)
        body += b"/%s %d RD " % (name.encode(), len(c)) + c + b" ND\n"
    head = b"%!PS-AdobeFont-1.0: Tiny\n/FontMatrix [0.001 0 0 0.001 0 0] readonly def\ncurrentfile eexec\n"
    return head + encrypt(b"\0\0\0\0" + body + b"end\n", 55665)[0]


def test_type1_fonts_are_converted():
    """Written back unconverted, they show as wrong letters in Preview."""
    font = pdf_fonts.rebuild(type1_font(), "pfa", {}, "Tiny")
    assert font is not None and font.has_glyph(ord("A")) and font.glyph_advance(ord("B")) == pytest.approx(0.65)
    from fontTools.ttLib import TTFont
    assert TTFont(io.BytesIO(font.buffer)).sfntVersion == "OTTO"


def test_emptied_letters_do_not_count_as_available(pdf):
    """Some PDFs keep a letter's entry but blank its shape. Using it would print nothing."""
    with fitz.open(pdf) as d:
        xref = d[0].get_fonts(full=True)[0][0]
        _n, ext, _t, buf = d.extract_font(xref)
        book = pdf_fonts.FontBook(d)
        book._scan(0)
        font = pdf_fonts.rebuild(buf, ext, next(iter(book._gids.values())), "Charis")
        assert font.has_glyph(ord("2")) and not font.has_glyph(ord("7"))


def test_a_font_that_draws_other_letters_is_refused(pdf):
    """The file would say "Prepared" and show "DOKON"."""
    with fitz.open(pdf) as d:
        book = pdf_fonts.FontBook(d)
        book._scan(0)
        (_, name), gids = next(iter(book._gids.items()))
        spots = {u: s[0] for u, s in book._spots[(0, name)].items()}
        good = book.original(pdf_fonts.FontKey(name, 0), 0, set())
        assert pdf_fonts.wrong_letters(d[0], spots, good) == set()
        buf = d.extract_font(d[0].get_fonts(full=True)[0][0])
        letters = sorted(gids)
        mixed = dict(zip(letters, [gids[u] for u in letters[1:]] + [gids[letters[0]]]))       # every letter off by one
        bad = pdf_fonts.rebuild(buf[3], buf[1], mixed, "Mixed")
        assert len(pdf_fonts.wrong_letters(d[0], spots, bad)) > 0.5 * len(spots)
        book._gids[(0, name)], book._rebuilt = mixed, {}
        assert book.original(pdf_fonts.FontKey(name, 0), 0, set()) is None


def test_damaged_font_is_not_fatal():
    assert pdf_fonts.rebuild(b"not a font", "ttf", {}, "X") is None
    assert pdf_fonts.rebuild(b"not a font", "pfa", {}, "X") is None


def test_text_module_needs_no_ui():
    import subprocess
    import sys
    code = "import sys, dragshift.pdf_text; print(any(m.startswith('PySide6') for m in sys.modules))"
    assert subprocess.run([sys.executable, "-c", code], capture_output=True, text=True).stdout.strip() == "False"
    assert pdf_text.PdfText
