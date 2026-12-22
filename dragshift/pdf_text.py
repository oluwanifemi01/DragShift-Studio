"""Edit the text that's already in a PDF. No UI here.

A page is read as paragraphs of letters with exact positions. An edit works out which lines change,
removes just those lines, writes them again (untouched letters go back exactly where they were),
and then reads the page to confirm it says what it should. Anything unexpected is rolled back."""
from __future__ import annotations

import difflib
import re
import statistics
import unicodedata
from dataclasses import dataclass, replace
from pathlib import Path

from .convert import atomic_save, fitz, make_upright, open_pdf
from .pdf_fonts import LIGATURES, LOOKALIKE, ORIGINAL, FontBook, FontKey, Resolved
from .util import UserError, sibling

NO_CODE = 0                    # drawn as one shape that has no code of its own: written as plain letters
UNLIGATURE = {chr(v): k for k, v in LIGATURES.items()}
UNDO_BYTES = 400_000_000       # forget the oldest steps beyond this much memory
RTL = re.compile(r"[\u0590-\u08ff\ufb1d-\ufdff\ufe70-\ufeff]")
AMOUNT = re.compile(r"^[\s$€£¥(+−–-]*\d[\d.,\s]*[%)]?$")
MARKER = re.compile(r"^(?:[•‣◦▪●○■□–—*-]|\(?(?:\d{1,3}|[A-Za-z]|[ivx]+)[.)])(?:\s|$)")


# ---------------------------------------------------------------- what's on the page
@dataclass(frozen=True)
class Glyph:
    text: str              # what it reads as; two or three letters for a ligature
    cp: int                # the code the PDF's own font knows it by
    font: FontKey
    size: float
    color: int             # 0xRRGGBB
    alpha: float
    x: float               # origin: left edge on the baseline
    y: float
    advance: float


@dataclass(frozen=True)
class Line:
    glyphs: tuple[Glyph, ...]
    size: float
    y: float               # baseline

    @property
    def x0(self) -> float:
        return self.glyphs[0].x

    @property
    def x1(self) -> float:
        return max(g.x + g.advance for g in self.glyphs)

    @property
    def text(self) -> str:
        return "".join(g.text for g in self.glyphs)


@dataclass(frozen=True)
class Paragraph:
    lines: tuple[Line, ...]
    align: str = "left"            # left, center or right
    justified: bool = False
    locked: str = ""               # why it can't be edited ("" = it can)

    @property
    def text(self) -> str:
        return "".join(u.text for u in self.units())

    @property
    def rect(self) -> tuple[float, float, float, float]:
        top, bottom = self.lines[0], self.lines[-1]
        return (min(ln.x0 for ln in self.lines), top.y - 0.8 * top.size,
                max(ln.x1 for ln in self.lines), bottom.y + 0.25 * bottom.size)

    @property
    def pitch(self) -> float:
        gaps = [b.y - a.y for a, b in zip(self.lines, self.lines[1:])]
        return statistics.median(gaps) if gaps else self.lines[0].size * 1.2

    @property
    def style(self) -> Glyph:
        """The most common look, for showing in the toolbar."""
        gs = [g for ln in self.lines for g in ln.glyphs if g.text.strip()] or [self.lines[0].glyphs[0]]
        keys = [(g.font, g.size, g.color) for g in gs]
        top = max(set(keys), key=keys.count)
        return gs[keys.index(top)]

    def units(self) -> list["Unit"]:
        """Letters in reading order, with the line breaks a reader wouldn't see turned into spaces."""
        out: list[Unit] = []
        for i, ln in enumerate(self.lines):
            glyphs = ln.glyphs
            last = i == len(self.lines) - 1
            for j, g in enumerate(glyphs):
                split_word = (not last and j == len(glyphs) - 1 and g.text in ("-", "\u00ad", "\u2010") and j > 0
                              and glyphs[j - 1].text[-1:].isalpha() and self.lines[i + 1].text[:1].islower())
                out.append(Unit("" if split_word else g.text, g, i, hyphen=split_word))
            if not last and not out[-1].hyphen:
                out.append(Unit(" ", None, i))
        return out


@dataclass(frozen=True)
class Unit:
    text: str
    glyph: Glyph | None    # None for the space standing in for a line break
    line: int
    hyphen: bool = False   # a word-splitting hyphen at a line end: dropped if the text re-wraps


@dataclass(frozen=True)
class Style:
    """Changes to apply to a whole paragraph; None leaves that part as it is."""
    size: float | None = None
    color: int | None = None
    bold: bool | None = None
    italic: bool | None = None

    def __bool__(self) -> bool:
        return any(v is not None for v in (self.size, self.color, self.bold, self.italic))


@dataclass(frozen=True)
class Outcome:
    page: int
    font: str = ORIGINAL           # ORIGINAL, INSTALLED or LOOKALIKE (the least faithful one used)
    font_name: str = ""
    missing: str = ""              # letters the PDF's own font doesn't contain
    overflow: bool = False         # runs into something else or off the page


# ---------------------------------------------------------------- reading
def _char_glyphs(line: dict) -> list[Glyph]:
    out: list[Glyph] = []
    for span in line["spans"]:
        key = FontKey(span["font"], span["flags"])
        for c in span["chars"]:
            ch = c["c"]
            if unicodedata.category(ch[:1] or " ") == "Cc":       # stray control codes only take up space
                ch = " "
            x0, _t, x1, _b = c["bbox"]
            x, y = c["origin"]
            if out and x1 - x0 < 0.01 and ch.isalpha() and out[-1].text[-1:].isalpha():
                joined = out[-1].text + ch             # the rest of letters drawn as one shape, like "fi" or "ft"
                out[-1] = replace(out[-1], text=joined, cp=LIGATURES.get(joined, NO_CODE))
                continue
            out.append(Glyph(UNLIGATURE.get(ch, ch), ord(ch[0]) if ch else 0xFFFD, key, span["size"], span["color"],
                             span.get("alpha", 255) / 255, x, y, x1 - x0))
    while out and not out[-1].text.strip():
        out.pop()
    while out and not out[0].text.strip():
        out.pop(0)
    return out


def _make_line(glyphs: list[Glyph]) -> Line:
    inked = [g for g in glyphs if g.text.strip()]
    size = statistics.mode(round(g.size, 2) for g in inked)
    return Line(tuple(glyphs), size, statistics.mode(round(g.y, 2) for g in inked if abs(g.size - size) < 0.02))


def _merge_fragments(lines: list[Line]) -> list[Line]:
    """Pieces of one line can be stored apart; put neighbours on the same baseline back together."""
    out: list[Line] = []
    for ln in sorted(lines, key=lambda a: (round(a.y), a.x0)):
        prev = next((p for p in reversed(out[-12:]) if abs(p.y - ln.y) < 0.6 and abs(p.size - ln.size) < 0.6
                     and -0.3 * ln.size < ln.x0 - p.x1 < 0.45 * ln.size), None)
        if prev is None:
            out.append(ln)
            continue
        gap = ln.x0 - prev.x1
        last = prev.glyphs[-1]
        space = (replace(last, text=" ", cp=32, x=prev.x1, advance=gap),) if gap > 0.15 * ln.size else ()
        out[out.index(prev)] = _make_line([*prev.glyphs, *space, *ln.glyphs])
    return out


def _first_word(ln: Line) -> float:
    end = ln.x0
    for g in ln.glyphs:
        if not g.text.strip():
            break
        end = g.x + g.advance
    return end - ln.x0


def _continues(para: list[Line], ln: Line, right: float) -> bool:
    """Would a reader see `ln` as the next line of this paragraph?"""
    prev = para[-1]
    dy = ln.y - prev.y
    if abs(ln.size - prev.size) > 0.05 * prev.size or not 0.85 * ln.size < dy < 2.1 * ln.size:
        return False
    if len(para) > 1:
        if abs(dy - (prev.y - para[-2].y)) > 0.12 * ln.size or abs(ln.x0 - prev.x0) > 1.5:
            return False
    elif abs(ln.x0 - prev.x0) > 1.5:           # second line set differently from the first:
        if abs(ln.x0 + ln.x1 - prev.x0 - prev.x1) < 2:
            return False                       # centred lines, as in table cells and titles
        hanging = MARKER.match(prev.text) and 0 < ln.x0 - prev.x0 < 4 * ln.size
        indented = 0 < prev.x0 - ln.x0 < 4 * ln.size
        if not (hanging or indented):
            return False
    if MARKER.match(ln.text) or AMOUNT.match(ln.text) or AMOUNT.match(prev.text):
        return False
    if prev.text.endswith(("-", "\u00ad", "\u2010")):
        return True
    # a line that stopped although the next word would have fitted ended on purpose
    return prev.x1 + 0.25 * ln.size + _first_word(ln) > right - 0.4 * ln.size


def _alignment(ln: Line, others: list[Line], width: float) -> str:
    """Left unless this line clearly shares a right edge or a centre with its neighbours instead."""
    near = [o for o in others if o is not ln and abs(o.y - ln.y) < 12 * ln.size and abs(o.y - ln.y) > 1]
    mid = (ln.x0 + ln.x1) / 2
    if AMOUNT.match(ln.text) and any(abs(o.x1 - ln.x1) < 1 and AMOUNT.match(o.text) for o in near):
        return "right"                         # a column of numbers
    if any(abs(o.x0 - ln.x0) < 1 for o in near):
        return "left"
    same_middle = [o for o in near if abs((o.x0 + o.x1) / 2 - mid) < 1]
    if abs(mid - width / 2) < 1.5 or len(same_middle) >= 2 or any(abs(o.y - ln.y) < 2.2 * ln.size for o in same_middle):
        return "center"
    if sum(abs(o.x1 - ln.x1) < 1 for o in near) >= 1:
        return "right"
    return "left"


def read_paragraphs(page) -> list[Paragraph]:
    hidden = {(round(c[2][0], 1), round(c[2][1], 1)) for s in page.get_texttrace() if s["type"] == 3 for c in s["chars"]}
    flags = fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE
    fields = [w.rect for w in page.widgets() or []]
    notes = [a.rect for a in page.annots() or [] if a.type[0] in (fitz.PDF_ANNOT_FREE_TEXT, fitz.PDF_ANNOT_STAMP)]
    lines: list[Line] = []
    locked: list[Paragraph] = []
    for block in page.get_text("rawdict", flags=flags)["blocks"]:
        for raw in block.get("lines", []):
            glyphs = _char_glyphs(raw)
            if not glyphs:
                continue
            ln = _make_line(glyphs)
            why = ""
            middle = fitz.Point((ln.x0 + ln.x1) / 2, ln.y - 0.3 * ln.size)
            if any(r.contains(middle) for r in fields):
                why = "This is a form field. Fill it in with a PDF reader."
            elif any(r.contains(middle) for r in notes):
                why = "This is a comment on the page, not part of its text."
            elif raw["dir"][0] < 0.999 or raw["wmode"]:
                why = "Turned text can't be edited yet."
            elif RTL.search(ln.text):
                why = "Right-to-left text can't be edited yet."
            elif hidden and (round(ln.glyphs[0].x, 1), round(ln.glyphs[0].y, 1)) in hidden:
                why = "This is a scanned page. Its visible words are part of the picture."
            elif "\ufffd" in ln.text:
                why = "This text doesn't say which letters it uses, so it can't be edited."
            if why:
                locked.append(Paragraph((ln,), locked=why))
            else:
                lines.append(ln)
    lines = _merge_fragments(lines)
    open_paras: list[list[Line]] = []
    for ln in lines:
        same_left = [o.x1 for o in lines if abs(o.x0 - ln.x0) < 1.5 and abs(o.size - ln.size) < 0.6
                     and abs(o.y - ln.y) < 30 * ln.size]
        best = None
        for para in reversed(open_paras[-40:]):
            right = max([*same_left, *(p.x1 for p in para)])
            if para[-1].x0 < ln.x1 and ln.x0 < para[-1].x1 and _continues(para, ln, right):
                best = para
                break
        if best is not None:
            best.append(ln)
        else:
            open_paras.append([ln])
    width = page.rect.width
    paras = []
    for ls in open_paras:
        if len(ls) == 1:
            paras.append(Paragraph(tuple(ls), align=_alignment(ls[0], lines, width)))
        else:
            rights = [ln.x1 for ln in ls[:-1]]
            paras.append(Paragraph(tuple(ls), justified=len(ls) > 2 and max(rights) - min(rights) < 0.8))
    return sorted([*paras, *locked], key=lambda p: (p.rect[1], p.rect[0]))


# ---------------------------------------------------------------- laying out the new text
@dataclass(frozen=True)
class Item:
    text: str
    glyph: Glyph                   # its own glyph, or the neighbour whose look a new letter copies
    old: int | None = None         # index into the paragraph's units (None = newly typed)


@dataclass(frozen=True)
class Placed:
    cp: int
    font: fitz.Font
    size: float
    color: int
    alpha: float
    x: float
    y: float


def _line_after(unit: Unit) -> int:
    """The line that text typed right after this letter lands on: past a line break, that's the next one."""
    return unit.line + (unit.glyph is None)


def _match_items(units: list[Unit], new: str) -> tuple[list[Item], set[int]]:
    """Pair the new text with the old letters. Returns the new sequence and the lines that changed."""
    old = "".join(u.text for u in units)
    owner = [(i, k) for i, u in enumerate(units) for k in range(len(u.text))]
    keep: list[tuple[int, int] | None] = [None] * len(new)
    lo = 0
    while lo < min(len(old), len(new)) and old[lo] == new[lo]:
        lo += 1
    hi = 0
    while hi < min(len(old), len(new)) - lo and old[-1 - hi] == new[-1 - hi]:
        hi += 1
    for n in range(lo):
        keep[n] = owner[n]
    for n in range(hi):
        keep[len(new) - 1 - n] = owner[len(old) - 1 - n]
    middle = difflib.SequenceMatcher(None, old[lo:len(old) - hi], new[lo:len(new) - hi], autojunk=False)
    for a, b, n in middle.get_matching_blocks():
        for k in range(n):
            keep[lo + b + k] = owner[lo + a + k]

    items: list[Item] = []
    used: set[int] = set()
    kept = {k[0] for k in keep if k}
    first = next(u.glyph for u in units if u.glyph)
    look = first
    n = 0
    while n < len(new):
        hit = keep[n]
        if hit:
            i, k = hit
            size = len(units[i].text)
            if k == 0 and keep[n:n + size] == [(i, j) for j in range(size)]:
                look = units[i].glyph or look
                items.append(Item(units[i].text, look, i))
                used.add(i)
                n += size
                continue
        items.append(Item(new[n], _look_for_new(units, kept, items, new[n:], keep[n:], look)))
        n += 1
    changed = {u.line for i, u in enumerate(units) if i not in used and u.text}
    for pos, it in enumerate(items):           # a new letter belongs to the line it was typed on
        if it.old is None:
            near = next((items[j].old for j in range(pos, -1, -1) if items[j].old is not None),
                        next((x.old for x in items if x.old is not None), 0))
            changed.add(_line_after(units[near]))
    return items, changed


def _look_for_new(units: list[Unit], kept: set[int], items: list[Item], text: str, ahead: list, look: Glyph) -> Glyph:
    """Typed letters look like the letters they replace; otherwise like the word they're typed into."""
    last = next((it.old for it in reversed(items) if it.old is not None), -1)
    if last + 1 < len(units):
        replaced = units[last + 1]
        if last + 1 not in kept and replaced.glyph and replaced.text.strip():
            return replaced.glyph
    after_space = not items or items[-1].text.isspace()
    at = next((k for k, hit in enumerate(ahead) if hit), None)
    following = ahead[at] if at is not None and not re.search(r"\s", text[:at]) else None    # typed right against it
    if after_space and following and units[following[0]].glyph and units[following[0]].text.strip():
        return units[following[0]].glyph
    return look


class _Fonts:
    """One font decision per original font for a whole edit, so a word never mixes looks."""

    def __init__(self, book: FontBook, pno: int, items: list[Item], style: Style):
        self.style = style
        self.choice: dict[FontKey, Resolved] = {}
        self.missing: set[str] = set()
        needs: dict[FontKey, set[int]] = {}
        raw: dict[FontKey, set[int]] = {}
        for it in items:
            letters = {ord(c) for c in it.text if not c.isspace()}
            needs.setdefault(it.glyph.font, set()).update(letters)
            raw.setdefault(it.glyph.font, set()).update(
                {it.glyph.cp} if it.old is not None and not it.text.isspace() else letters)
        for key, letters in raw.items():
            restyled = (style.bold is not None and style.bold != key.bold) or \
                       (style.italic is not None and style.italic != key.italic)
            own = None if restyled else book.original(key, pno, letters)
            if own:
                self.choice[key] = Resolved((own,), ORIGINAL, key.name)
                continue
            have = book.original(key, pno, set())
            if have and not restyled:
                self.missing |= {chr(c) for c in letters if not have.has_glyph(c)}
            found = book.pick(key, pno, needs[key], style.bold, style.italic)
            if found is None:
                bad = "".join(sorted(chr(c) for c in needs[key]))[:12]
                raise UserError(f"No font on this computer has all of these letters: {bad}")
            self.choice[key] = found

    def codes(self, it: Item) -> list[int]:
        """What to write for an item: its old code (a ligature stays one shape) or plain letters."""
        r = self.choice[it.glyph.font]
        if it.old is not None and r.source != LOOKALIKE and r.has(it.glyph.cp):
            return [it.glyph.cp]
        return [ord(c) for c in it.text]

    def size(self, it: Item) -> float:
        return it.glyph.size * self.scale

    scale = 1.0

    def width(self, it: Item) -> float:
        """How far the pen moves for this item when it isn't sitting in its old place."""
        if it.old is not None and it.glyph.cp != NO_CODE and self.scale == 1 and self.choice[it.glyph.font].source != LOOKALIKE:
            return it.glyph.advance
        if it.text.isspace():
            return self.space * self.size(it)
        r = self.choice[it.glyph.font]
        return sum(r.font_for(c).glyph_advance(c) for c in self.codes(it)) * self.size(it)

    space = 0.25

    def put(self, it: Item, x: float, y: float) -> list[Placed]:
        r = self.choice[it.glyph.font]
        color = it.glyph.color if self.style.color is None else self.style.color
        size = self.size(it)
        out = []
        for cp in self.codes(it):
            font = r.font_for(cp)
            if font.has_glyph(cp):
                out.append(Placed(cp, font, size, color, it.glyph.alpha, x, y))
            elif not chr(cp).isspace():       # LaTeX fonts have no space: the gap alone does the job
                raise UserError(f"The letter {it.text!r} is missing from the font, so nothing was changed.")
            x += font.glyph_advance(cp) * size
        return out


def _natural_space(para: Paragraph) -> float:
    """The paragraph's usual word gap, as a share of the font size."""
    gaps = [g.advance / g.size for ln in para.lines for g in ln.glyphs if g.text == " " and g.size]
    return min(max(statistics.median(gaps), 0.15), 0.6) if gaps else 0.26


def _in_place(para: Paragraph, units: list[Unit], items: list[Item], changed: set[int], fonts: _Fonts,
              limit: float) -> list[Placed] | None:
    """Re-set only the changed lines, or None if one of them no longer fits."""
    by_line: dict[int, list[Item]] = {}
    line = 0
    for it in items:
        if it.old is not None:
            by_line.setdefault(units[it.old].line, []).append(it)
            line = _line_after(units[it.old])
        else:
            by_line.setdefault(line, []).append(it)
    out: list[Placed] = []
    for i in sorted(changed):
        ln = para.lines[i]
        row = [it for it in by_line.get(i, []) if it.old is None or units[it.old].glyph]
        while row and row[-1].text.isspace():
            row.pop()
        tail = [Item("-", u.glyph, k) for k, u in enumerate(units) if u.hyphen and u.line == i]   # keep a split word's hyphen
        row += tail
        if not row:
            continue
        xs, x = [], ln.x0
        for a, it in enumerate(row):
            xs.append(x)
            nxt = row[a + 1] if a + 1 < len(row) else None
            step = fonts.width(it)
            if it.old is not None and nxt is not None and nxt.old == it.old + 1 and units[nxt.old].glyph \
                    and fonts.choice[it.glyph.font].source != LOOKALIKE and fonts.scale == 1:
                if it.glyph.cp != NO_CODE:
                    step = units[nxt.old].glyph.x - units[it.old].glyph.x      # keep the original spacing exactly
            elif it.old is not None and it.text.isspace() and it.old + 1 < len(units) and units[it.old + 1].glyph \
                    and units[it.old + 1].line == i and fonts.scale == 1:
                step = units[it.old + 1].glyph.x - units[it.old].glyph.x   # a word gap may be stretched
            x += step
        end, old_w = x, ln.x1 - ln.x0
        new_w = end - ln.x0
        spaces = [a for a, it in enumerate(row) if it.text.isspace()]
        slack = old_w - new_w
        if para.justified and i < len(para.lines) - 1 and spaces and abs(slack) < 0.12 * old_w \
                and slack / len(spaces) > -0.1 * ln.size:
            each = slack / len(spaces)
            xs = [v + each * sum(s < a for s in spaces) for a, v in enumerate(xs)]
        else:
            if ln.x0 + new_w > limit + 0.5 and new_w > old_w and para.align == "left" and len(para.lines) > 1:
                return None
            shift = {"right": slack, "center": slack / 2}.get(para.align, 0.0)
            xs = [v + shift for v in xs]
        for it, v in zip(row, xs):
            y = it.glyph.y if it.old is not None else ln.y
            out += fonts.put(it, v, y)
    return out


def _rewrap(para: Paragraph, items: list[Item], start: int, left: float, limit: float, fonts: _Fonts) -> list[Placed]:
    """Flow the items from line `start` to the end of the paragraph inside its original width."""
    pitch = para.pitch * fonts.scale
    first_x, y = para.lines[start].x0, para.lines[start].y
    if start == 0 and fonts.scale != 1:
        y = para.rect[1] + 0.8 * para.lines[0].size * fonts.scale
    words: list[list[Item] | None] = [[]]              # None = a line break that was typed
    for it in items:
        if it.text == "\n":
            words += [None, []]
        elif it.text.isspace():
            words.append([])
        else:
            words[-1].append(it)
    rows: list[tuple[list[list[Item]], bool]] = [([], False)]     # (words, ends on purpose)
    x = first_x
    for w in words:
        if w is None:
            rows[-1] = (rows[-1][0], True)
            rows.append(([], False))
            x = left
            continue
        if not w:
            continue
        wide = sum(fonts.width(it) for it in w)
        gap = fonts.space * fonts.size(w[0])
        if rows[-1][0] and x + gap + wide > limit + 0.5:
            rows.append(([], False))
            x = left
        x += (gap if rows[-1][0] else 0) + wide
        rows[-1][0].append(w)
    out: list[Placed] = []
    for r, (row, forced) in enumerate(rows):
        x = first_x if r == 0 else left
        size = fonts.size(row[0][0]) if row else 0
        gap = fonts.space * size
        used = sum(fonts.width(it) for w in row for it in w) + gap * max(0, len(row) - 1)
        room = limit - x - used
        if para.justified and len(row) > 1 and not forced and r < len(rows) - 1 and room > 0:
            gap += room / (len(row) - 1)
        elif para.align != "left":
            old = para.lines[start]
            x = old.x1 - used if para.align == "right" else (old.x0 + old.x1 - used) / 2
        for n, w in enumerate(row):
            if n:
                out += fonts.put(Item(" ", w[0].glyph), x, y)
                x += gap
            for it in w:
                out += fonts.put(it, x, y)
                x += fonts.width(it)
        y += pitch
    return out


# ---------------------------------------------------------------- the document
class PdfText:
    """An open PDF whose text can be changed, with undo and redo."""

    def __init__(self, src: str | Path):
        self.src = Path(src)
        self.doc = open_pdf(src, in_memory=True)
        make_upright(self.doc)
        self.signed = self.doc.get_sigflags() > 0
        self.book = FontBook(self.doc)
        self._cache: dict[int, list[Paragraph]] = {}
        # Undo keeps whole copies of the document. The PDF library has its own undo, but it forgets
        # to un-embed fonts, which breaks later edits.
        self._now: bytes = self.doc.tobytes()
        self._back: list[tuple[int, bytes]] = []        # (page changed, document before the change)
        self._ahead: list[tuple[int, bytes]] = []

    def close(self) -> None:
        self.doc.close()

    @property
    def page_count(self) -> int:
        return self.doc.page_count

    def paragraphs(self, pno: int) -> list[Paragraph]:
        if pno not in self._cache:
            try:
                self._cache[pno] = read_paragraphs(self.doc[pno])
            except Exception as e:  # noqa: BLE001 - a damaged page can still be looked at
                raise UserError("This page is damaged, so its text can't be edited.") from e
        return self._cache[pno]

    # ---- undo
    @property
    def can_undo(self) -> bool:
        return bool(self._back)

    @property
    def can_redo(self) -> bool:
        return bool(self._ahead)

    def _load(self, data: bytes) -> None:
        self.doc.close()
        self.doc = self.book.doc = fitz.open("pdf", data)
        self._now = data
        self._cache.clear()

    def undo(self) -> int | None:
        """Take back the last change; returns the page it was on."""
        if not self._back:
            return None
        page, data = self._back.pop()
        self._ahead.append((page, self._now))
        self._load(data)
        return page

    def redo(self) -> int | None:
        if not self._ahead:
            return None
        page, data = self._ahead.pop()
        self._back.append((page, self._now))
        self._load(data)
        return page

    def _remember(self, pno: int) -> None:
        self._back.append((pno, self._now))
        self._ahead.clear()
        self._now = self.doc.tobytes()
        while len(self._back) > 1 and sum(len(d) for _, d in self._back) > UNDO_BYTES:
            self._back.pop(0)

    # ---- changing
    def edit(self, pno: int, index: int, text: str | None = None, style: Style = Style(),
             move: tuple[float, float] = (0.0, 0.0)) -> Outcome:
        """Change a paragraph's words, look or position. An empty text deletes it."""
        para = self.paragraphs(pno)[index]
        if para.locked:
            raise UserError(para.locked)
        old = para.text
        new = old if text is None else re.sub(r"[\r\t\x0b\x0c]", " ", text.replace("\r\n", "\n")).rstrip()
        moved = move != (0.0, 0.0)
        if new == old and not style and not moved:
            return Outcome(pno)
        if not new.strip():
            return self._commit(pno, para, range(len(para.lines)), [], None, "")
        units = para.units()
        items, changed = _match_items(units, new)
        everything = bool(style) or moved
        if everything:
            changed = set(range(len(para.lines)))
        rewrap = "\n" in new or (style.size is not None or style.bold is not None or style.italic is not None)
        limit = para.rect[2] if len(para.lines) > 1 else 1e9
        placed = None
        if not rewrap:
            fonts = self._fonts(pno, para, [it for it in items if self._line_of(units, items, it) in changed], style)
            placed = _in_place(para, units, items, changed, fonts, limit)
            lines = sorted(changed)
            wanted = "".join(it.text for it in items if self._line_of(units, items, it) in changed) + \
                "-" * sum(u.hyphen and u.line in changed for u in units)
        if placed is None:
            start = 0 if everything else min(changed)
            rest = self._from_line(units, items, start)
            fonts = self._fonts(pno, para, rest, style)
            left = para.lines[1].x0 if len(para.lines) > 1 else para.lines[0].x0
            placed = _rewrap(para, rest, start, left, limit, fonts)
            wanted = "".join(it.text for it in rest)
            lines = list(range(start, len(para.lines)))
        if moved:
            placed = [replace(p, x=p.x + move[0], y=p.y + move[1]) for p in placed]
        return self._commit(pno, para, lines, placed, fonts, wanted)

    def add(self, pno: int, x: float, y: float, text: str, size: float = 12, color: int = 0, bold: bool = False,
            italic: bool = False) -> Outcome:
        """Write new text with its first baseline at (x, y), in the look of the page's main font."""
        if not text.strip():
            raise UserError("Type some text first.")
        paras = [p for p in self.paragraphs(pno) if not p.locked]
        looks = [p.style.font for p in paras for _ in range(len(p.text))]
        key = max(set(looks), key=looks.count) if looks else FontKey("Helvetica", 0)
        style = Style(size, color, bold, italic)
        glyph = Glyph(" ", 32, key, size, color, 1.0, x, y, 0)
        items = [Item(c, glyph) for c in text.replace("\r\n", "\n").replace("\t", " ").rstrip()]
        fonts = _Fonts(self.book, pno, items, style)
        base = Paragraph((Line((glyph,), size, y),))
        return self._commit(pno, None, [], _rewrap(base, items, 0, x, 1e9, fonts), fonts, text)

    def find(self, query: str, match_case: bool = False) -> list[tuple[int, int, int]]:
        """(page, paragraph, position) of every editable place the text appears."""
        rx = re.compile(re.escape(query), 0 if match_case else re.IGNORECASE)
        return [(n, i, m.start()) for n in range(self.page_count) for i, p in enumerate(self.paragraphs(n))
                if query and not p.locked for m in rx.finditer(p.text)]

    def replace_all(self, query: str, new: str, match_case: bool = False) -> tuple[int, list[Outcome]]:
        rx = re.compile(re.escape(query), 0 if match_case else re.IGNORECASE)
        count, outcomes = 0, []
        for n in sorted({h[0] for h in self.find(query, match_case)}):
            targets = [p.rect for p in self.paragraphs(n) if not p.locked and rx.search(p.text)]
            for rect in targets:       # indexes shift after an edit, so find each paragraph by its place
                paras = self.paragraphs(n)
                i = min(range(len(paras)), key=lambda k: abs(paras[k].rect[0] - rect[0]) + abs(paras[k].rect[1] - rect[1]))
                text, hits = rx.subn(lambda _m: new, paras[i].text)
                if hits:
                    outcomes.append(self.edit(n, i, text))
                    count += hits
        return count, outcomes

    # ---- helpers
    @staticmethod
    def _line_of(units: list[Unit], items: list[Item], it: Item) -> int:
        if it.old is not None:
            return units[it.old].line
        pos = next(k for k, x in enumerate(items) if x is it)
        near = next((items[j].old for j in range(pos, -1, -1) if items[j].old is not None),
                    next((x.old for x in items if x.old is not None), 0))
        return _line_after(units[near])

    def _from_line(self, units, items, start):
        out = []
        for it in items:
            if out or self._line_of(units, items, it) >= start:
                out.append(it)
        while out and out[0].text == " " and out[0].old is not None and units[out[0].old].glyph is None:
            out.pop(0)
        return out

    def _fonts(self, pno: int, para: Paragraph, items: list[Item], style: Style) -> _Fonts:
        fonts = _Fonts(self.book, pno, items, style)
        fonts.scale = style.size / para.style.size if style.size else 1.0
        fonts.space = _natural_space(para)
        return fonts

    def _commit(self, pno: int, para: Paragraph | None, lines, placed: list[Placed], fonts: _Fonts | None,
                new: str) -> Outcome:
        """Swap the old lines for the new letters as one undoable step, then check the page."""
        page = self.doc[pno]
        if any(a.type[0] == fitz.PDF_ANNOT_REDACT for a in page.annots() or []):
            raise UserError("This page has unfinished redaction marks. Finish them before editing its text.")
        before, places = self._all_text(pno), self._places(page)
        old_glyphs = [g for i in lines for g in para.lines[i].glyphs] if para else []
        try:
            if old_glyphs:
                self._erase(page, old_glyphs)
            self._write(page, placed)
        except Exception as e:
            self._load(self._now)
            if isinstance(e, UserError):
                raise
            raise UserError("This part of the PDF is damaged or unusual and can't be changed, so nothing was changed.") from e
        self._cache.pop(pno, None)
        after = self._all_text(pno)
        gone = _letters("".join(g.text for g in old_glyphs))
        came = _letters(new)
        old_spots = {_spot(g.x, g.y) for g in old_glyphs}
        now = self._places(self.doc[pno])
        shifted = [k for k in places if _spot(*k[1:]) not in old_spots and not _near(k, now)]
        self.last_shift = shifted
        if after != _add(_add(before, gone, -1), came, 1) or shifted:
            self.last_mismatch = (_add(after, _add(_add(before, gone, -1), came, 1), -1))
            self._load(self._now)
            raise UserError("This text is stored in an unusual way and can't be changed safely, so nothing was changed.")
        self._remember(pno)
        for font in {id(p.font): p.font for p in placed}.values():
            self.book.used(font)
        worst = ORIGINAL
        name = ""
        if fonts:
            order = [ORIGINAL, "installed", LOOKALIKE]
            r = max(fonts.choice.values(), key=lambda c: order.index(c.source))
            worst, name = r.source, r.name
        return Outcome(pno, worst, name, "".join(sorted(fonts.missing)) if fonts else "",
                       self._overflows(pno, para, placed))

    @staticmethod
    def _places(page) -> set[tuple[int, int, int]]:
        """Every letter and where it stands, in tenths of a point."""
        return {(c[0], round(c[2][0] * 10), round(c[2][1] * 10)) for s in page.get_texttrace() for c in s["chars"]
                if c[0] not in (32, 160) and c[1] >= 0}

    def _all_text(self, pno: int) -> dict[str, int]:
        flags = fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_CID_FOR_UNKNOWN_UNICODE
        return _letters("".join(UNLIGATURE.get(c, c) for c in self.doc[pno].get_text("text", flags=flags)))

    @staticmethod
    def _erase(page, glyphs: list[Glyph]) -> None:
        links = page.get_links()
        runs: list[list[Glyph]] = []
        for g in glyphs:
            prev = runs[-1][-1] if runs else None
            if prev and abs(prev.y - g.y) < 0.05 and abs(prev.size - g.size) < 0.05 and abs(prev.x + prev.advance - g.x) < g.size:
                runs[-1].append(g)
            else:
                runs.append([g])
        for run in runs:       # a thin band through the letters, so lines above and below are never touched
            x0, x1, y, size = run[0].x, run[-1].x + run[-1].advance, run[0].y, run[0].size
            pad = min(0.5, (x1 - x0) * 0.1)
            page.add_redact_annot(fitz.Rect(x0 + pad, y - 0.35 * size, x1 - pad, y - 0.15 * size), fill=False)
        page.apply_redactions(images=fitz.PDF_REDACT_IMAGE_NONE, graphics=fitz.PDF_REDACT_LINE_ART_NONE,
                              text=fitz.PDF_REDACT_TEXT_REMOVE)
        # removing text also drops the links over it: put those back, and only those
        band = fitz.Rect(min(g.x for g in glyphs), min(g.y - g.size for g in glyphs),
                         max(g.x + g.advance for g in glyphs), max(g.y + 0.3 * g.size for g in glyphs))
        over = [ln for ln in links if ln["from"].intersects(band)]
        left = {tuple(round(v) for v in ln["from"]) for ln in page.get_links()} if over else set()
        for ln in over:
            if tuple(round(v) for v in ln["from"]) not in left:
                try:
                    page.insert_link(ln)
                except Exception:  # noqa: BLE001 - an odd link target isn't worth failing the edit
                    pass

    @staticmethod
    def _write(page, placed: list[Placed]) -> None:
        writers: dict[tuple[int, float], fitz.TextWriter] = {}
        for p in placed:
            tw = writers.setdefault((p.color, p.alpha), fitz.TextWriter(page.rect))
            tw.append((p.x, p.y), chr(p.cp), font=p.font, fontsize=p.size)
        for (color, alpha), tw in writers.items():
            rgb = tuple((color >> s & 255) / 255 for s in (16, 8, 0))
            tw.write_text(page, color=rgb, opacity=alpha)

    def _overflows(self, pno: int, para: Paragraph | None, placed: list[Placed]) -> bool:
        if not placed:
            return False
        w, h = self.doc[pno].rect.width, self.doc[pno].rect.height
        boxes = [(p.x, p.y - 0.7 * p.size, p.x + p.font.glyph_advance(p.cp) * p.size, p.y + 0.15 * p.size)
                 for p in placed if p.cp != 32]
        x0, y0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        x1, y1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        if x0 < -1 or y0 < -1 or x1 > w - 2 or y1 > h - 2:
            return True
        mine = {(round(p.x, 1), round(p.y, 1)) for p in placed}
        for other in self.paragraphs(pno):
            for ln in other.lines:
                if any((round(g.x, 1), round(g.y, 1)) in mine for g in ln.glyphs):
                    continue
                o = (ln.x0, ln.y - 0.65 * ln.size, ln.x1, ln.y)
                if any(b[0] < o[2] - 0.5 and o[0] < b[2] - 0.5 and b[1] < o[3] - 0.5 and o[1] < b[3] - 0.5 for b in boxes):
                    return True
        return False

    # ---- saving
    def current_bytes(self) -> bytes:
        return self._now

    @property
    def steps(self) -> int:
        """How many changes could be undone right now."""
        return len(self._back)

    def save(self) -> list[Path]:
        if not self.can_undo:
            raise UserError("Nothing has been changed yet.")
        return write_copy(self.src, self._now)


def write_copy(src: str | Path, data: bytes) -> list[Path]:
    """Save an edited document beside the original. Takes plain bytes, so it can run in the background."""
    out = sibling(Path(src), "Edited", ".pdf")
    with fitz.open("pdf", data) as doc:
        atomic_save(lambda dst: doc.save(dst, garbage=4, deflate=True), out)
    return [out]


def _spot(x: float, y: float) -> tuple[int, int]:
    """Coarse position, for asking whether two letters stand in the same place."""
    return (round(x if isinstance(x, int) else x * 10) // 8, round(y if isinstance(y, int) else y * 10) // 8)


def _near(key: tuple[int, int, int], places: set[tuple[int, int, int]], reach: int = 6) -> bool:
    cp, x, y = key
    return any((cp, x + dx, y + dy) in places for dx in range(-reach, reach + 1) for dy in (-1, 0, 1))


def _letters(text: str) -> dict[str, int]:
    out: dict[str, int] = {}
    for c in text:
        if c in "\u00ad\u2010\u2011":           # the hyphens a line break may use
            c = "-"
        if not c.isspace() and unicodedata.category(c) != "Cc":
            out[c] = out.get(c, 0) + 1
    return out


def _add(a: dict[str, int], b: dict[str, int], sign: int) -> dict[str, int]:
    out = {k: a.get(k, 0) + sign * b.get(k, 0) for k in {*a, *b}}
    return {k: v for k, v in out.items() if v}
