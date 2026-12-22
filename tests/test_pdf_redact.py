"""Redacting PDFs. The promise under test: a redacted word is gone from the file, not covered up."""
import io
import re

import pytest
from PIL import Image, ImageDraw

from dragshift import pdf_redact, report
from dragshift.convert import fitz
from dragshift.util import UserError

SECRET = "Oluwaseun Adeyemi"


def everything_in(path) -> bytes:
    """All the bytes a snoop could read: raw file, every decompressed stream, every object, all text."""
    parts = [path.read_bytes()]
    with fitz.open(path) as d:
        for x in range(1, d.xref_length()):
            parts.append(d.xref_object(x).encode("utf-8", "replace"))
            if d.xref_is_stream(x):
                parts.append(d.xref_stream(x) or b"")
        parts += [p.get_text().encode() for p in d]
        parts.append(repr(d.metadata).encode() + repr(d.get_toc()).encode())
    return b"\n".join(parts)


@pytest.fixture
def pdf(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.draw_rect(fitz.Rect(40, 40, 555, 140), fill=(.9, .95, 1), color=None)
    p.insert_text((72, 80), f"Tenant: {SECRET}", fontsize=12)
    p.insert_text((72, 94), "Rent is due on the first.", fontsize=12)        # tight line spacing
    p.insert_text((72, 108), "Email seun.a@example.co.uk or call (515) 555-0142", fontsize=12)
    p.insert_text((72, 122), "Card 4111 1111 1111 1111, ref 1234 5678 9012 3456", fontsize=12)
    p.insert_text((72, 136), "SSN 219-09-9999, invoice 000-12-3456", fontsize=12)
    q = d.new_page()
    q.insert_text((72, 80), f"Signed, {SECRET.upper()}", fontsize=14)
    d.set_metadata({"author": SECRET, "title": "Lease"})
    d.set_toc([[1, f"Lease for {SECRET}", 1], [1, "Signatures", 2]])
    d.embfile_add("notes.txt", f"about {SECRET}".encode())
    out = tmp_path / "Lease.pdf"
    d.save(out, deflate=False)
    return out


# ---------------------------------------------------------------- finding
def test_find_text_ignores_case_and_spacing(pdf):
    hits = pdf_redact.find_text(pdf_redact.read_pages(pdf), "oluwaseun   adeyemi")
    assert [(h.page, h.text) for h in hits] == [(0, SECRET), (1, SECRET.upper())]


def test_find_text_across_a_line_break(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((72, 80), "sold to Oluwaseun")
    p.insert_text((72, 96), "Adeyemi in May")
    d.save(tmp_path / "wrap.pdf")
    hit, = pdf_redact.find_text(pdf_redact.read_pages(tmp_path / "wrap.pdf"), SECRET)
    assert len(hit.rects) == 2


def test_find_patterns(pdf):
    found = {k: [m.text for m in pdf_redact.find_patterns(pdf_redact.read_pages(pdf), [k])]
             for k in pdf_redact.PATTERNS}
    assert found["Emails"] == ["seun.a@example.co.uk"]
    assert found["Phone numbers"] == ["(515) 555-0142"]
    assert found["Card numbers"] == ["4111 1111 1111 1111"]      # the ref fails the card checksum
    assert found["US SSNs"] == ["219-09-9999"]                    # 000 is never a real SSN


@pytest.mark.parametrize("text, yes", [("+44 20 7946 0958", True), ("+234 803 555 0199", True), ("515-555-0142", True),
                                       ("515.555.0142", True), ("2026-12-22", False), ("12345", False),
                                       ("10.0.0.255", False), ("$1,234,567.00", False)])
def test_phone_pattern(text, yes):
    assert bool(pdf_redact.scan(f"x {text} y", "Phone numbers")) == yes


# ---------------------------------------------------------------- redacting
def test_redacted_text_is_really_gone(pdf):
    hits = pdf_redact.find_text(pdf_redact.read_pages(pdf), SECRET)
    out, = pdf_redact.redact(pdf, hits, [])
    assert out.name == "Lease Redacted.pdf"
    blob = everything_in(out).lower()
    for word in (b"oluwaseun", b"adeyemi", SECRET.encode().hex().encode(), "Oluwaseun".encode("utf-16-be").hex().encode()):
        assert word.lower() not in blob, word


def test_neighbouring_lines_survive(pdf):
    hits = pdf_redact.find_text(pdf_redact.read_pages(pdf), SECRET)
    with fitz.open(pdf_redact.redact(pdf, hits, [])[0]) as d:
        text = d[0].get_text()
        assert "Tenant:" in text and "Rent is due on the first." in text and "seun.a@example.co.uk" in text
        pix = d[0].get_pixmap()
        r = hits[0].rects[0]
        assert pix.pixel(int((r[0] + r[2]) / 2), int((r[1] + r[3]) / 2)) == (0, 0, 0)
        assert pix.pixel(500, 60) != (255, 255, 255)              # the page background is still there


def test_drawn_box_removes_text_and_picture_pixels(tmp_path):
    im = Image.new("RGB", (600, 300), "white")
    ImageDraw.Draw(im).rectangle((100, 100, 300, 200), fill=(255, 0, 0))
    buf = io.BytesIO()
    im.save(buf, "PNG")
    d = fitz.open()
    p = d.new_page(width=600, height=300)
    p.insert_image(p.rect, stream=buf.getvalue())
    d.save(tmp_path / "scan.pdf")
    out, = pdf_redact.redact(tmp_path / "scan.pdf", [], [(0, (90, 90, 310, 210))])
    with fitz.open(out) as d:
        for img in d[0].get_images():
            px = Image.open(io.BytesIO(d.extract_image(img[0])["image"])).convert("RGB")
            assert not [c for _, c in px.getcolors(1 << 20) if c[0] > 200 and c[1] < 60], "red still in the image"


def test_rotated_pages(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((72, 100), f"Name {SECRET} end")
    p.set_rotation(90)
    d.save(tmp_path / "turned.pdf")
    src = tmp_path / "turned.pdf"
    out, = pdf_redact.redact(src, pdf_redact.find_text(pdf_redact.read_pages(src), SECRET), [])
    with fitz.open(out) as d:
        assert "Adeyemi" not in d[0].get_text() and "Name" in d[0].get_text() and "end" in d[0].get_text()
        assert tuple(d[0].rect.br) == (842, 595)


def test_form_fields_and_comments_under_a_box_are_removed(tmp_path):
    d = fitz.open()
    p = d.new_page()
    w = fitz.Widget()
    w.field_name, w.field_type, w.field_value = "name", fitz.PDF_WIDGET_TYPE_TEXT, SECRET
    w.rect = fitz.Rect(72, 100, 300, 120)
    p.add_widget(w)
    p.add_text_annot((80, 150), f"ask {SECRET}")
    d.save(tmp_path / "form.pdf")
    out, = pdf_redact.redact(tmp_path / "form.pdf", [], [(0, (60, 90, 320, 180))])
    assert b"adeyemi" not in everything_in(out).lower()


def test_unticked_matches_stay(pdf):
    hits = pdf_redact.find_text(pdf_redact.read_pages(pdf), SECRET)
    with fitz.open(pdf_redact.redact(pdf, hits[:1], [])[0]) as d:
        assert "Adeyemi" not in d[0].get_text() and "ADEYEMI" in d[1].get_text()


def test_nothing_chosen(pdf):
    with pytest.raises(UserError, match="Nothing to redact"):
        pdf_redact.redact(pdf, [], [])


def test_failed_check_deletes_the_output(pdf, monkeypatch):
    monkeypatch.setattr(pdf_redact, "_remove", lambda *a: None)      # pretend removal silently failed
    hits = pdf_redact.find_text(pdf_redact.read_pages(pdf), SECRET)
    with pytest.raises(UserError, match="couldn't be removed"):
        pdf_redact.redact(pdf, hits, [])
    assert [p.name for p in pdf.parent.iterdir()] == ["Lease.pdf"]


def test_original_untouched_and_summary(pdf):
    before = pdf.read_bytes()
    out = pdf_redact.redact(pdf, pdf_redact.find_text(pdf_redact.read_pages(pdf), SECRET), [])
    assert pdf.read_bytes() == before
    r = report.summarize("tool:Redact", [pdf], out, "2 areas")
    assert r.title == "Redacted" and r.good == "text removed"


# ---------------------------------------------------------------- unlock
@pytest.fixture
def locked(tmp_path):
    from dragshift import imaging
    d = fitz.open()
    d.new_page().insert_text((72, 72), "hello")
    d.save(tmp_path / "Doc.pdf")
    return imaging.protect_pdf(tmp_path / "Doc.pdf", "right pass")


def test_unlock(locked):
    assert pdf_redact.is_locked(locked)
    out, = pdf_redact.unlock(locked, "right pass")
    assert not pdf_redact.is_locked(out)
    with fitz.open(out) as d:
        assert d[0].get_text().strip() == "hello"


def test_unlock_needs_the_right_password(locked):
    with pytest.raises(UserError, match="password"):
        pdf_redact.unlock(locked, "wrong")


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_rest_of_the_line_does_not_move(tmp_path, rotation):
    """PyMuPDF 2.0-2.3 pull the following words back by the width of the first removed letter."""
    d = fitz.open()
    p = d.new_page()
    p.insert_text((72, 100), f"Name {SECRET} end")
    p.set_rotation(rotation)
    src = tmp_path / "line.pdf"
    d.save(src)
    before = pdf_redact.read_pages(src)[0].boxes[-2]
    out, = pdf_redact.redact(src, pdf_redact.find_text(pdf_redact.read_pages(src), SECRET), [])
    assert pdf_redact.read_pages(out)[0].boxes[-2] == pytest.approx(before, abs=0.1)


@pytest.mark.parametrize("kind, a, b", [("Card numbers", "card 4111", "1111 1111 1111 on file"),
                                        ("Card numbers", "card 4111-1111-", "1111-1111 on file"),
                                        ("Phone numbers", "call (515)", "555-0142 today"),
                                        ("US SSNs", "ssn 219-09-", "9999 end")])
def test_numbers_that_wrap_onto_the_next_line(tmp_path, kind, a, b):
    d = fitz.open()
    p = d.new_page()
    p.insert_text((300, 80), a)
    p.insert_text((72, 94), b)
    src = tmp_path / "wrap.pdf"
    d.save(src)
    m, = pdf_redact.find_patterns(pdf_redact.read_pages(src), [kind])
    assert len(m.rects) == 2
    left = pdf_redact.read_pages(pdf_redact.redact(src, [m], [])[0])[0].text
    assert not re.search(r"\d", left) and left.split()[0] == a.split()[0] and left.split()[-1] == b.split()[-1]


def test_black_bar_stays_off_the_line_above(tmp_path):
    d = fitz.open()
    p = d.new_page()
    p.insert_htmlbox(fitz.Rect(72, 72, 500, 200), f"<p>Signed,<br>{SECRET}</p>")
    src = tmp_path / "tall.pdf"
    d.save(src)

    def signed(path):                       # the ink of the line above
        with fitz.open(path) as doc:
            r = doc[0].search_for("Signed")[0]
            return doc[0].get_pixmap(dpi=150, clip=fitz.Rect(r.x0, r.y0, r.x1, r.y1 - r.height * 0.27)).samples
    out, = pdf_redact.redact(src, pdf_redact.find_text(pdf_redact.read_pages(src), SECRET), [])
    assert signed(out) == signed(src)
