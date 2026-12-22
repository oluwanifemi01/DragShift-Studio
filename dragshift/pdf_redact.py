"""Redact PDFs (find words or private details, remove them for real) and unlock with a password.

Redaction deletes the text and blanks the picture pixels underneath; the black box is only there
so people can see something was removed. Every result is reopened and checked before it is kept."""
from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .convert import atomic_save, fitz, open_pdf
from .util import UserError, sibling

Box = tuple[float, float, float, float]        # x0, y0, x1, y1 in points, page as displayed


@dataclass(frozen=True)
class Match:
    page: int                  # 0-based
    text: str
    kind: str                  # "Text" or a key of PATTERNS
    rects: tuple[Box, ...]     # one per line the match runs over
    vertical: bool = False     # the text runs up or down the page (a page scanned sideways)


@dataclass(frozen=True)
class PageText:
    """A page's characters in reading order; `boxes[i]` belongs to `text[i]` (None for line breaks)."""
    text: str
    boxes: tuple[Box | None, ...]


# ---------------------------------------------------------------- reading
def _upright(doc) -> None:
    """Bake page rotation in, so text, boxes and the preview all share one coordinate system."""
    for page in doc:
        if page.rotation:
            page.remove_rotation()


def open_upright(src: str | Path):
    doc = open_pdf(src)
    _upright(doc)
    return doc


def _ink(c: dict, size: float) -> Box:
    """The part of a letter's box that can hold ink. Fonts often declare much taller boxes, which
    would make the black bars cover the lines above and below."""
    x0, y0, x1, y1 = c["bbox"]
    base = c["origin"][1]
    top, bottom = max(y0, base - 0.8 * size), min(y1, base + 0.25 * size)
    return (x0, top, x1, bottom) if bottom - top > 0.3 * size else (x0, y0, x1, y1)


def page_text(page) -> PageText:
    chars: list[str] = []
    boxes: list[Box | None] = []
    flags = fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for line in block.get("lines", []):
            for span in line["spans"]:
                for c in span["chars"]:
                    box = _ink(c, span["size"]) if line["dir"][0] > 0.99 else tuple(c["bbox"])
                    for ch in c["c"]:
                        chars.append(ch)
                        boxes.append(box)
            chars.append("\n")
            boxes.append(None)
    return PageText("".join(chars), tuple(boxes))


def read_pages(src: str | Path) -> list[PageText]:
    with open_upright(src) as doc:
        return [page_text(p) for p in doc]


# ---------------------------------------------------------------- finding
def _luhn(digits: str) -> bool:
    total = 0
    for i, d in enumerate(reversed(digits)):
        n = int(d) * (2 if i % 2 else 1)
        total += n - 9 if n > 9 else n
    return total % 10 == 0


def _digits(s: str) -> str:
    return re.sub(r"\D", "", s)


def _is_card(s: str) -> bool:
    d = _digits(s)
    return 13 <= len(d) <= 19 and len(set(d)) > 1 and _luhn(d)


def _is_phone(s: str) -> bool:
    n = len(_digits(s))
    return 8 <= n <= 15 if s.startswith("+") else 10 <= n <= 11


PATTERNS = {
    "Emails": (re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+"), lambda s: True),
    "Phone numbers": (re.compile(r"(?<![\w.,$€£#-])(?:\+\d{1,3}[\s.-]{0,2}|1[\s.-]{1,2})?(?:\(\d{2,4}\)|\d{2,4})[\s.-]{0,2}\d{3,4}[\s.-]{0,2}\d{3,4}"
                                 r"(?![\w-]|[.,]\d)"), _is_phone),
    "Card numbers": (re.compile(r"(?<![\w-])\d(?:[\s-]{0,2}\d){12,18}(?![\w-])"), _is_card),
    "US SSNs": (re.compile(r"(?<![\w-])(?!000|666|9)\d{3}-\s?(?!00)\d{2}-\s?(?!0000)\d{4}(?![\w-])"), lambda s: True),
}


def scan(text: str, kind: str) -> list[tuple[int, int]]:
    rx, ok = PATTERNS[kind]
    return [m.span() for m in rx.finditer(text) if ok(m.group())]


def _match(pno: int, page: PageText, start: int, end: int, kind: str) -> Match | None:
    """Turn a slice of the page's text into one tight box per line."""
    lines: list[list[Box]] = [[]]
    for ch, box in zip(page.text[start:end], page.boxes[start:end]):
        if box is None:
            lines.append([])
        elif not ch.isspace():
            lines[-1].append(box)
    rects = tuple((min(b[0] for b in ln), min(b[1] for b in ln), max(b[2] for b in ln), max(b[3] for b in ln))
                  for ln in lines if ln)
    if not rects:
        return None
    first = next(ln for ln in lines if ln)
    dx, dy = (abs(first[-1][i] + first[-1][i + 2] - first[0][i] - first[0][i + 2]) for i in (0, 1))
    return Match(pno, " ".join(page.text[start:end].split()), kind, rects, vertical=dy > dx)


def find_text(pages: list[PageText], query: str) -> list[Match]:
    words = query.split()
    if not words:
        return []
    rx = re.compile(r"\s+".join(map(re.escape, words)), re.IGNORECASE)
    found = (_match(i, p, *m.span(), "Text") for i, p in enumerate(pages) for m in rx.finditer(p.text))
    return [m for m in found if m]


def find_patterns(pages: list[PageText], kinds: list[str]) -> list[Match]:
    found = (_match(i, p, a, b, k) for k in kinds for i, p in enumerate(pages) for a, b in scan(p.text, k))
    return sorted((m for m in found if m), key=lambda m: (m.page, m.rects[0][1], m.rects[0][0]))


# ---------------------------------------------------------------- redacting
Line = tuple[Box, bool]        # a found line and whether it runs vertically


def _core(line: Line) -> fitz.Rect:
    """The middle band of a line. Boxes of tightly set lines overlap, so removing text with the
    full box would also delete parts of the lines next to it."""
    r, vertical = line
    w, h = r[2] - r[0], r[3] - r[1]
    dx, dy = (w * 0.35, min(0.8, h * 0.1)) if vertical else (min(0.8, w * 0.1), h * 0.35)
    return fitz.Rect(r[0] + dx, r[1] + dy, r[2] - dx, r[3] - dy)


def _remove(page, lines: list[Line], boxes: list[Box]) -> None:
    full = [*(r for r, _ in lines), *boxes]
    for obj in [*(page.annots() or []), *(page.widgets() or [])]:       # comments and form fields
        if any(obj.rect.intersects(fitz.Rect(b)) for b in full):
            (page.delete_widget if isinstance(obj, fitz.Widget) else page.delete_annot)(obj)
    for line in lines:
        page.add_redact_annot(_core(line), fill=False)
    for r in boxes:
        page.add_redact_annot(fitz.Rect(r), fill=False)
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                          text=fitz.PDF_REDACT_TEXT_REMOVE)
    # second pass, full size: blank the picture pixels and vector art, and paint the visible box.
    # On scans the recognised letters are only roughly placed, so take a margin there.
    pictures = [fitz.Rect(i["bbox"]) for i in page.get_image_info()]
    for r in full:
        rect = fitz.Rect(r)
        if any(rect.intersects(pic) for pic in pictures):
            m = min(rect.width, rect.height) * 0.2
            rect = fitz.Rect(rect.x0 - m, rect.y0 - m, rect.x1 + m, rect.y1 + m)
        page.add_redact_annot(rect, fill=(0, 0, 0))
    page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_PIXELS, graphics=fitz.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
                          text=fitz.PDF_REDACT_TEXT_NONE)


def _clean_outline(doc, texts: set[str]) -> None:
    toc = doc.get_toc(simple=False)
    if not toc or not texts:
        return
    rx = re.compile("|".join(r"\s+".join(map(re.escape, t.split())) for t in texts), re.IGNORECASE)
    if any(rx.search(row[1]) for row in toc):
        doc.set_toc([[row[0], rx.sub("[redacted]", row[1]), *row[2:]] for row in toc])


def _left_over(path: Path, lines: dict[int, list[Line]], boxes: dict[int, list[Box]]) -> bool:
    """Is any visible or hidden character still sitting in a place that should be empty?"""
    with fitz.open(path) as doc:
        for pno in {*lines, *boxes}:
            page = page_text(doc[pno])
            areas = [_core(r) for r in lines.get(pno, [])] + [fitz.Rect(r) for r in boxes.get(pno, [])]
            for ch, b in zip(page.text, page.boxes):
                if b and not ch.isspace() and any(
                        a.contains(fitz.Point((b[0] + b[2]) / 2, (b[1] + b[3]) / 2)) for a in areas):
                    return True
    return False


def redact(src: str | Path, matches: list[Match], boxes: list[tuple[int, Box]]) -> list[Path]:
    """Remove the chosen matches and everything under the drawn boxes (page number, box)."""
    if not matches and not boxes:
        raise UserError("Nothing to redact yet. Search for something or drag a box first.")
    src = Path(src)
    lines_on: dict[int, list[Line]] = {}
    boxes_on: dict[int, list[Box]] = {}
    for m in matches:
        lines_on.setdefault(m.page, []).extend((r, m.vertical) for r in m.rects)
    for pno, b in boxes:
        boxes_on.setdefault(pno, []).append(b)
    out = sibling(src, "Redacted", ".pdf")
    with open_upright(src) as doc:
        for pno in sorted({*lines_on, *boxes_on}):
            _remove(doc[pno], lines_on.get(pno, []), boxes_on.get(pno, []))
        _clean_outline(doc, {m.text for m in matches})
        # copies of the same details often hide outside the page
        doc.scrub(attached_files=True, embedded_files=True, hidden_text=True, javascript=True, metadata=True,
                  xml_metadata=True, thumbnails=True, reset_responses=True, clean_pages=True,
                  redactions=False, remove_links=False, reset_fields=False)
        atomic_save(lambda dst: doc.save(dst, garbage=4, deflate=True, clean=True), out)
    if _left_over(out, lines_on, boxes_on):
        out.unlink(missing_ok=True)
        raise UserError("Some of that text couldn't be removed, so nothing was saved. "
                        "Convert the PDF to JPG and redact the images instead.")
    return [out]


# ---------------------------------------------------------------- unlock
def is_locked(src: str | Path) -> bool:
    try:
        with fitz.open(src) as doc:
            return bool(doc.needs_pass)
    except Exception:  # noqa: BLE001 - unreadable files are reported when a tool opens them
        return False


def _authenticate(doc, password: str) -> None:
    if doc.needs_pass and not doc.authenticate(password):
        raise UserError("That password doesn't open this PDF.")


def check_password(src: str | Path, password: str) -> None:
    with fitz.open(src) as doc:
        _authenticate(doc, password)


def unlock(src: str | Path, password: str) -> list[Path]:
    """Save a copy that opens without a password. Needs the right password; nothing is guessed."""
    with fitz.open(src) as doc:
        _authenticate(doc, password)
        out = sibling(src, "Unlocked", ".pdf")
        atomic_save(lambda dst: doc.save(dst, encryption=fitz.PDF_ENCRYPT_NONE, garbage=3, deflate=True), out)
    return [out]
