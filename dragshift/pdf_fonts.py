"""Fonts for editing PDF text: reuse the PDF's own font, else the same font installed on this
computer, else a free lookalike.

Fonts inside PDFs are usually cut down to the letters used, with the table that says which letter
is which removed. The page still draws those letters by number, so the table can be rebuilt from
the page itself. Letters the document never used simply aren't in the file: those need a fallback."""
from __future__ import annotations

import io
import os
import re
import statistics
import sys
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from .convert import fitz

ORIGINAL, INSTALLED, LOOKALIKE = "original", "installed", "lookalike"
MAX_FONT_BYTES = 20_000_000        # don't embed giant (mostly CJK) system fonts
SCAN_PAGES = 60                    # how far to look for more letters of a font

LIGATURES = {"ff": 0xFB00, "fi": 0xFB01, "fl": 0xFB02, "ffi": 0xFB03, "ffl": 0xFB04}
SERIF, MONO, ITALIC, BOLD = 4, 8, 2, 16          # MuPDF span flags
STANDARD = {"helvetica": "helv", "arial": "helv", "times": "tiro", "timesroman": "tiro", "timesnewroman": "tiro",
            "courier": "cour", "couriernew": "cour"}
FAMILY_CODES = {"helv": ("helv", "hebo", "heit", "hebi"), "tiro": ("tiro", "tibo", "tiit", "tibi"),
                "cour": ("cour", "cobo", "coit", "cobi")}


def plain(name: str) -> str:
    """A font name without its 'ABCDEF+' tag and punctuation, which vary from place to place."""
    return re.sub(r"[^a-z0-9]", "", re.sub(r"^[A-Z]{6}\+", "", name).lower())


@dataclass(frozen=True)
class FontKey:
    """What a letter looks like: the font's name in the PDF plus its style flags."""
    name: str
    flags: int

    @property
    def bold(self) -> bool:
        return bool(self.flags & BOLD) or bool(re.search(r"bold|black|heavy|semibold|demi", self.name, re.I))

    @property
    def italic(self) -> bool:
        return bool(self.flags & ITALIC) or bool(re.search(r"ital|obli", self.name, re.I))

    @property
    def family(self) -> str:
        n = re.sub(r"^[A-Z]{6}\+", "", self.name)
        n = re.sub(r"(PS|PSMT|MT)?([-, ](Regular|Roman|Book|Semi|Demi|Bold|Black|Heavy|Italic|Oblique|Ital|Obli)+)?(PSMT|MT)?$",
                   "", n)
        return re.sub(r"[^a-z0-9]", "", n.lower())


@dataclass(frozen=True)
class Resolved:
    """What to write with. Several fonts only when they're copies of one typeface holding different letters."""
    fonts: tuple[fitz.Font, ...]
    source: str        # ORIGINAL, INSTALLED or LOOKALIKE
    name: str

    def font_for(self, cp: int) -> fitz.Font:
        return next((f for f in self.fonts if has(f, cp)), self.fonts[0])

    def has(self, cp: int) -> bool:
        return any(has(f, cp) for f in self.fonts)


def has(font: fitz.Font, cp: int) -> bool:
    return bool(font.has_glyph(cp))


# ---------------------------------------------------------------- rebuilding embedded fonts
def _cmap_table(mapping: dict[int, str]):
    from fontTools.ttLib import newTable
    from fontTools.ttLib.tables._c_m_a_p import CmapSubtable
    sub = CmapSubtable.newSubtable(12)
    sub.platformID, sub.platEncID, sub.language, sub.cmap = 3, 10, 0, mapping
    table = newTable("cmap")
    table.tableVersion, table.tables = 0, [sub]
    return table


def _set_name(font, name: str) -> None:
    """Keep the font's real name, so a later edit of the same text finds the same font again."""
    from fontTools.ttLib import newTable
    family, _, style = re.sub(r"^[A-Z]{6}\+", "", name).partition("-")
    style = style or "Regular"
    table = newTable("name")
    table.names = []
    for i, text in ((1, family), (2, style), (4, f"{family} {style}"), (6, f"{family}-{style}".replace(" ", ""))):
        table.setName(text, i, 3, 1, 0x409)
        table.setName(text, i, 1, 0, 0)
    font["name"] = table


def _one_code_each(known: dict[int, str], from_page: dict[int, str]) -> dict[int, str]:
    """One code per shape, preferring what the page itself says. With two (space and no-break space
    are often one shape) the wrong one can come back when the text is copied or searched."""
    taken = set(from_page.values())
    out = dict(from_page)
    for u, g in sorted(known.items()):
        if g not in taken and u not in out:
            taken.add(g)
            out[u] = g
    return out


def _names_to_unicode(order: list[str]) -> dict[int, str]:
    from fontTools.agl import toUnicode
    out: dict[int, str] = {}
    for g in order:
        u = "" if re.fullmatch(r"cid\d+|glyph\d+|g\d+", g) else toUnicode(g)
        if len(u) == 1 or u in LIGATURES:
            out.setdefault(LIGATURES.get(u) or ord(u), g)
    return out


def _drawable(font, mapping: dict[int, str]) -> dict[int, str]:
    """Drop letters whose entry is there but whose shape was emptied out: they'd print as nothing."""
    from fontTools.pens.boundsPen import ControlBoundsPen
    glyphs = font.getGlyphSet()
    out = {}
    for u, g in mapping.items():
        if not chr(u).isspace() and u not in (0xA0, 0xAD):
            pen = ControlBoundsPen(glyphs)
            try:
                glyphs[g].draw(pen)
            except Exception:  # noqa: BLE001 - a broken shape is as good as none
                continue
            if pen.bounds is None:
                continue
        out[u] = g
    return out


def _from_sfnt(buf: bytes, gids: dict[int, int], name: str) -> bytes:
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(buf), lazy=False)
    order = font.getGlyphOrder()
    known: dict[int, str] = {}
    if "cmap" in font:
        try:
            known = dict(font["cmap"].getBestCmap() or {})
        except Exception:  # noqa: BLE001 - damaged table: rebuild it from the page alone
            pass
    known = _drawable(font, known)
    font["cmap"] = _cmap_table(_one_code_each(known, {u: order[g] for u, g in gids.items() if 0 < g < len(order)}))
    _set_name(font, name)
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def _wrap_cff(cff, mapping: dict[int, str], order: list[str], upm: int, name: str) -> bytes:
    """Bare PostScript outlines → an OpenType font, which is what new text can be written with."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.recordingPen import RecordingPen
    from fontTools.ttLib import newTable
    strings = cff.topDictIndex[0].CharStrings
    metrics, empty = {}, set()
    for g in order:
        cs, pen = strings[g], RecordingPen()
        cs.draw(pen)
        metrics[g] = (int(round(cs.width or 0)), 0)
        if not pen.value:
            empty.add(g)
    mapping = {u: g for u, g in mapping.items() if g not in empty or chr(u).isspace()}
    fb = FontBuilder(unitsPerEm=upm, isTTF=False)
    fb.font.sfntVersion = "OTTO"
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(mapping)
    table = newTable("CFF ")
    table.cff = cff
    fb.font["CFF "] = table
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=int(upm * 0.8), descent=-int(upm * 0.2))
    _set_name(fb.font, name)
    fb.setupOS2(sTypoAscender=int(upm * 0.8), sTypoDescender=-int(upm * 0.2))
    fb.setupPost(keepGlyphNames=False)
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


def _from_cff(buf: bytes, gids: dict[int, int], name: str, by_position: bool = False) -> bytes:
    from fontTools.cffLib import CFFFontSet
    cff = CFFFontSet()
    cff.decompile(io.BytesIO(buf), None)
    top = cff.topDictIndex[0]
    order = list(top.charset)
    matrix = getattr(top, "FontMatrix", None) or [0.001]
    by_id = {u: f"cid{g:05d}" for u, g in gids.items()}
    if hasattr(top, "ROS") and not by_position:
        have = set(order)                  # these fonts usually number letters by id, not by position
        on_page = {u: g for u, g in by_id.items() if g in have}
    else:
        on_page = {u: order[g] for u, g in gids.items() if 0 < g < len(order)}
    mapping = _one_code_each(_names_to_unicode(order), on_page)
    upm = int(round(1 / matrix[0])) if matrix[0] else 1000
    data = _wrap_cff(cff, mapping, order, upm, name)
    if not hasattr(top, "ROS"):
        return data
    # letters in these are looked up by id, which new text can't do: redraw them as an ordinary font
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data))
    return _redraw(font.getGlyphSet(), font.getGlyphOrder(), font.getBestCmap(), upm, name)


def _read_type1(buf: bytes) -> tuple[dict, int]:
    """Letter name → drawing program, and units per em. Only reads what's needed, so the many
    slightly broken Type 1 fonts found in real PDFs still work."""
    from fontTools.misc.eexec import decrypt
    from fontTools.misc.psCharStrings import T1CharString
    if buf[:1] == b"\x80":                    # PFB: drop the segment headers
        parts, i = [], 0
        while i + 6 <= len(buf) and buf[i] == 0x80 and buf[i + 1] in (1, 2):
            n = int.from_bytes(buf[i + 2:i + 6], "little")
            parts.append(buf[i + 6:i + 6 + n])
            i += 6 + n
        buf = b"".join(parts)
    cut = buf.index(b"eexec") + 5
    head, body = buf[:cut], buf[cut:].lstrip(b" \t\r\n")
    if re.fullmatch(rb"[0-9A-Fa-f\s]{8}", body[:8]):
        digits = re.match(rb"[0-9A-Fa-f\s]+", body)[0]
        digits = b"".join(digits.split())
        body = bytes.fromhex(digits[:len(digits) // 2 * 2].decode())
    private = decrypt(body, 55665)[0][4:]
    m = re.search(rb"/lenIV\s+(\d+)", private)
    skip = int(m[1]) if m else 4

    def program(at: int, n: int) -> bytes:
        return decrypt(private[at:at + n], 4330)[0][skip:]
    start = private.index(b"/CharStrings")
    subrs: dict[int, T1CharString] = {}
    pos = 0
    rx = re.compile(rb"dup\s+(\d+)\s+(\d+)\s+(?:RD|-\|)\s")
    while (m := rx.search(private, pos, start)):
        subrs[int(m[1])] = T1CharString(program(m.end(), int(m[2])))
        pos = m.end() + int(m[2])
    table = [subrs.get(i) or T1CharString(b"\x0b") for i in range(max(subrs, default=-1) + 1)]     # 0x0b = return
    glyphs: dict[str, T1CharString] = {}
    pos = start
    rx = re.compile(rb"/([^\s/{}<>()\[\]%]+)\s+(\d+)\s+(?:RD|-\|)\s")
    while (m := rx.search(private, pos)):
        glyphs[m[1].decode("latin-1")] = T1CharString(program(m.end(), int(m[2])), subrs=table)
        pos = m.end() + int(m[2])
    for cs in [*table, *glyphs.values()]:
        cs.subrs = table
    m = re.search(rb"/FontMatrix\s*\[\s*([\d.eE+-]+)", head)
    return glyphs, int(round(1 / float(m[1]))) if m and float(m[1]) else 1000


def _from_type1(buf: bytes, name: str) -> bytes:
    """Type 1 (typical for LaTeX) keeps its letter names, so no page data is needed. It has to be
    converted: written back as it is, it shows correctly here but as wrong letters in Preview."""
    from fontTools.pens.basePen import NullPen
    glyphs, upm = _read_type1(buf)
    order = [".notdef", *sorted(g for g in glyphs if g != ".notdef")]
    for g in glyphs.values():
        g.draw(NullPen())                      # a first pass, just to learn the widths
    return _redraw(glyphs, order, _one_code_each(_names_to_unicode(order), {}), upm, name)


def _redraw(glyphs, order: list[str], mapping: dict[int, str], upm: int, name: str) -> bytes:
    """Draw every letter into a new, ordinary OpenType font. `glyphs`: name → something with draw() and width."""
    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.t2CharStringPen import T2CharStringPen
    strings, metrics = {}, {}
    for g in order:
        shape = glyphs[g] if g in glyphs else None
        width = int(round(getattr(shape, "width", 0) or 0))
        pen = T2CharStringPen(width, glyphs)
        if shape is not None:
            shape.draw(pen)
        strings[g] = pen.getCharString()
        metrics[g] = (width, 0)
    fb = FontBuilder(unitsPerEm=upm, isTTF=False)
    fb.setupGlyphOrder(order)
    fb.setupCharacterMap(mapping)
    fb.setupCFF(re.sub(r"[^A-Za-z0-9-]", "", name) or "Font", {}, strings, {})
    fb.setupHorizontalMetrics(metrics)
    fb.setupHorizontalHeader(ascent=int(upm * 0.8), descent=-int(upm * 0.2))
    _set_name(fb.font, name)
    fb.setupOS2()
    fb.setupPost(keepGlyphNames=False)
    out = io.BytesIO()
    fb.save(out)
    return out.getvalue()


def _without(data: bytes, drop: frozenset[int]) -> bytes:
    """The same font minus some letters, so they count as missing."""
    from fontTools.ttLib import TTFont
    font = TTFont(io.BytesIO(data))
    font["cmap"] = _cmap_table({u: g for u, g in font.getBestCmap().items() if u not in drop})
    out = io.BytesIO()
    font.save(out)
    return out.getvalue()


def rebuild(buf: bytes, ext: str, gids: dict[int, int], name: str, drop: frozenset[int] = frozenset(),
            by_position: bool = False) -> fitz.Font | None:
    """A usable font from a PDF's embedded one, or None if it can't be recovered."""
    try:
        if ext in ("ttf", "otf", "ttc"):
            data = _from_sfnt(buf, gids, name)
        elif ext in ("cff", "cid"):
            data = _from_cff(buf, gids, name, by_position)
        elif ext in ("pfa", "pfb"):
            data = _from_type1(buf, name)
        else:
            return None
        return fitz.Font(fontbuffer=_without(data, drop) if drop else data)
    except Exception:  # noqa: BLE001 - odd or damaged fonts fall back to a lookalike
        return None


# ---------------------------------------------------------------- fonts installed on this computer
def font_dirs() -> list[Path]:
    home = Path.home()
    if sys.platform == "darwin":
        dirs = ["/System/Library/Fonts", "/Library/Fonts", home / "Library/Fonts"]
    elif sys.platform == "win32":
        dirs = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
                Path(os.environ.get("LOCALAPPDATA", home)) / "Microsoft/Windows/Fonts"]
    else:
        dirs = ["/usr/share/fonts", "/usr/local/share/fonts", home / ".fonts", home / ".local/share/fonts"]
    return [Path(d) for d in dirs if Path(d).is_dir()]


@dataclass(frozen=True)
class Face:
    path: Path
    index: int
    family: str          # normalised like FontKey.family
    bold: bool
    italic: bool


@lru_cache(maxsize=1)
def installed_faces() -> tuple[Face, ...]:
    from fontTools.ttLib import TTCollection, TTFont
    faces = []
    for d in font_dirs():
        for path in sorted(d.rglob("*")):
            if path.suffix.lower() not in (".ttf", ".otf", ".ttc") or path.stat().st_size > MAX_FONT_BYTES:
                continue
            try:
                fonts = TTCollection(str(path), lazy=True).fonts if path.suffix.lower() == ".ttc" \
                    else [TTFont(str(path), lazy=True)]
                for i, f in enumerate(fonts):
                    os2 = f["OS/2"]
                    if os2.fsType & 0x000F == 2 or "fvar" in f:      # may not be embedded / variable
                        continue
                    ps = str(f["name"].getDebugName(6) or "")
                    key = FontKey(ps, 0)
                    faces.append(Face(path, i, key.family, key.bold or os2.usWeightClass >= 600,
                                      key.italic or bool(os2.fsSelection & 1)))
            except Exception:  # noqa: BLE001 - skip files that aren't proper fonts
                continue
    return tuple(faces)


@lru_cache(maxsize=32)
def _load_face(face: Face) -> fitz.Font | None:
    try:
        if face.path.suffix.lower() != ".ttc":
            return fitz.Font(fontfile=str(face.path))
        from fontTools.ttLib import TTFont
        out = io.BytesIO()
        TTFont(str(face.path), fontNumber=face.index).save(out)
        return fitz.Font(fontbuffer=out.getvalue())
    except Exception:  # noqa: BLE001
        return None


def find_installed(key: FontKey, bold: bool, italic: bool) -> fitz.Font | None:
    if not key.family:
        return None
    face = next((f for f in installed_faces() if f.family == key.family and f.bold == bold and f.italic == italic), None)
    return _load_face(face) if face else None


@lru_cache(maxsize=16)
def lookalike(kind: str, bold: bool, italic: bool) -> fitz.Font:
    """Free stand-ins for Helvetica, Times and Courier that come with the PDF library."""
    return fitz.Font(FAMILY_CODES[kind][bold + 2 * italic])


def lookalike_kind(key: FontKey) -> str:
    f = key.family
    if f in STANDARD:
        return STANDARD[f]
    if key.flags & MONO or re.search(r"mono|courier|consol|menlo|cmtt|code", f):
        return "cour"
    if re.search(r"sans|arial|helvet|calibri|verdana|tahoma|roboto|inter|segoe|gothic|cmss|lato|montserrat", f):
        return "helv"
    if key.flags & SERIF or re.search(r"serif|times|georgia|garamond|cambria|palatino|minion|^cm|^lm|roman|book", f):
        return "tiro"
    return "helv"


# ---------------------------------------------------------------- does it draw the right letters?
LETTER_PX = 26           # size letters are compared at
SAME_SHAPE = 0.75        # how alike two drawings of a letter must be (1 = identical)
SAME_SHAPE_SLANTED = 0.58            # the letters next to a slanted one lean into its picture
SAME_WEIGHT = (0.8, 1.25)


def _patch(samples: bytes, w: int, h: int, stride: int, rows: int):
    """A grey picture as (numbers scaled so colour and contrast don't matter, amount of ink)."""
    import numpy as np
    a = np.frombuffer(samples, np.uint8).reshape(h, stride)[:rows, :w].astype(float)
    a = np.abs(a - np.median(a))
    n = np.linalg.norm(a)
    return (a / n, float(a.sum() / a.max())) if n > 1 else None


def _alike_where_inked(page, own) -> float:
    import numpy as np
    seen = page * (own > 0.1 * own.max())
    n = np.linalg.norm(seen)
    return float((seen * own).sum() / n) if n > 0 else 0.0


def wrong_letters(page, spots: dict[int, tuple[float, float, float]], font: fitz.Font, slanted: bool = False) -> set[int]:
    """Letters the font draws differently from the page. `spots`: code → (x, y, size) on the page.
    A font can claim to hold a letter and draw another one, or nothing: the text would then read
    correctly to a computer and wrongly to a person."""
    shown = page.get_displaylist()
    bad, weights = set(), []
    for cp, (x, y, size) in spots.items():
        zoom = LETTER_PX / size
        wide = max(font.glyph_advance(cp) * size, 0.2 * size)
        clip = fitz.Rect(x - 0.05 * size, y - 0.95 * size, x + wide + 0.05 * size, y + 0.3 * size)
        m = fitz.Matrix(zoom, zoom)
        a = shown.get_pixmap(matrix=m, colorspace=fitz.csGRAY, alpha=0, clip=clip)
        sheet = fitz.open()
        q = sheet.new_page(width=page.rect.width, height=page.rect.height)
        tw = fitz.TextWriter(q.rect)
        tw.append((x, y), chr(cp), font=font, fontsize=size)
        tw.write_text(q)
        b = q.get_pixmap(matrix=m, colorspace=fitz.csGRAY, alpha=False, clip=clip)
        w, h = min(a.width, b.width), min(a.height, b.height)
        if w < 2 or h < 2:
            continue
        pa, pb = _patch(a.samples, w, a.height, a.stride, h), _patch(b.samples, w, b.height, b.stride, h)
        if pb is None or pa is None:
            bad.add(cp)
        elif float((pa[0] * pb[0]).sum()) < (SAME_SHAPE_SLANTED if slanted else SAME_SHAPE):
            # a dot or dash is so small that its neighbours fill the picture: look only where it has ink
            if chr(cp).isalnum() or _alike_where_inked(pa[0], pb[0]) < 0.9:
                bad.add(cp)
        else:
            weights.append(pb[1] / pa[1])
    if len(weights) > 3 and not SAME_WEIGHT[0] < statistics.median(weights) < SAME_WEIGHT[1]:
        return set(spots)              # the right letters, but regular standing in for bold
    return bad


# ---------------------------------------------------------------- choosing
class FontBook:
    """Finds the best font for new text in one open document, remembering what it rebuilt."""

    def __init__(self, doc):
        self.doc = doc
        self._rebuilt: dict[str, fitz.Font | None] = {}
        # per (page, font name): two pages can hold different cuts of a font under one name
        self._gids: dict[tuple[int, str], dict[int, int]] = {}
        self._widths: dict[tuple[int, str], list[tuple[int, float]]] = {}
        self._spots: dict[tuple[int, str], dict[int, list[tuple[float, float, float]]]] = {}   # where letters stand
        self._seen: set[int] = set()
        self._used: dict[str, list[fitz.Font]] = {}       # fonts earlier edits wrote with, by name

    def used(self, font: fitz.Font) -> None:
        known = self._used.setdefault(plain(font.name), [])
        if font not in known:
            known.append(font)

    def _scan(self, pno: int) -> None:
        """Learn letter numbers from how a page draws its text."""
        if pno in self._seen:
            return
        self._seen.add(pno)
        for span in self.doc[pno].get_texttrace():
            gids = self._gids.setdefault((pno, span["font"]), {})
            widths = self._widths.setdefault((pno, span["font"]), [])
            spots = self._spots.setdefault((pno, span["font"]), {})
            level = span["dir"][0] > 0.999 and span["type"] == 0 and span["opacity"] > 0.5
            chars = span["chars"]
            for i, (u, g, origin, _box) in enumerate(chars):
                joined = i + 1 < len(chars) and chars[i + 1][1] < 0       # a ligature drawn as one shape
                if g > 0 and not joined and u not in (0, 0xFFFD):
                    gids.setdefault(u, g)
                    if level and u > 32 and span["size"] > 3 and len(spots.setdefault(u, [])) < 3:
                        spots[u].append((*origin, span["size"]))
                    if len(widths) < 60 and span["size"] > 0 and u != 32 and i + 1 < len(chars):
                        step = chars[i + 1][2][0] - origin[0]          # how far the page moved for it
                        if 0.05 < step / span["size"] < 1.5:
                            widths.append((u, step / span["size"]))

    def _xrefs(self, name: str, pno: int):
        """Font files on the page whose name matches (names in text lose their 'ABCDEF+' tag)."""
        for f in self.doc[pno].get_fonts(full=True):
            if plain(f[3]) == plain(name):
                yield f[0]

    def original(self, key: FontKey, pno: int, needed: set[int]) -> fitz.Font | None:
        """The PDF's own font, if it can be rebuilt and holds every needed letter."""
        for font in self._used.get(plain(key.name), []):
            if all(has(font, c) for c in needed):
                return font
        self._scan(pno)
        cache = f"{pno}:{key.name}"
        if cache not in self._rebuilt:
            self._rebuilt[cache] = self._build(key, pno)
        font = self._rebuilt[cache]
        return font if font and all(has(font, c) for c in needed) else None

    def elsewhere(self, key: FontKey, bold: bool, italic: bool, pno: int, needed: set[int]) -> list[fitz.Font]:
        """Copies of the same typeface on other pages that add some of the missing letters."""
        found: list[fitz.Font] = []
        missing = set(needed)
        tried: set[int] = set()
        for n in sorted(range(self.doc.page_count), key=lambda n: abs(n - pno))[:SCAN_PAGES]:
            for f in self.doc[n].get_fonts(full=True):
                other = FontKey(re.sub(r"^[A-Z]{6}\+", "", f[3]), 0)
                if f[0] in tried or other.family != key.family or (other.bold, other.italic) != (bold, italic):
                    continue
                tried.add(f[0])
                self._scan(n)
                seen = next((k for page, k in self._gids if page == n and plain(k) == plain(other.name)), None)
                font = self.original(FontKey(seen, 0), n, set()) if seen else None
                if font and any(has(font, c) for c in missing):
                    found.append(font)
                    missing = {c for c in missing if not has(font, c)}
            if not missing:
                break
        return found

    def _build(self, key: FontKey, pno: int) -> fitz.Font | None:
        name, best = key.name, None
        label = name if "-" in name else (name or "Font") + "-" + (("Bold" * key.bold + "Italic" * key.italic) or "Regular")
        for xref in dict.fromkeys(self._xrefs(name, pno)):
            try:
                _n, ext, _t, buf = self.doc.extract_font(xref)
            except Exception:  # noqa: BLE001
                continue
            if not buf:
                kind = STANDARD.get(FontKey(name, 0).family)
                if kind:       # Helvetica, Times, Courier aren't stored: every reader supplies them
                    k = FontKey(name, 0)
                    return lookalike(kind, k.bold, k.italic)
                continue
            font = None
            for by_position in ((False, True) if ext in ("cff", "cid") else (False,)):     # keep what draws right
                font = rebuild(buf, ext, self._gids.get((pno, name), {}), label, by_position=by_position)
                try:
                    font = self._checked(font, buf, ext, label, pno, name, by_position) \
                        if font and self._plausible(font, pno, name) else None
                except Exception:  # noqa: BLE001 - e.g. its maker doesn't allow embedding it again
                    font = None
                if font:
                    break
            if font and (best is None or font.glyph_count > best.glyph_count):
                best = font
        return best

    def _checked(self, font: fitz.Font, buf: bytes, ext: str, label: str, pno: int, name: str,
                 by_position: bool) -> fitz.Font | None:
        """The font without any letters it draws wrongly; None if it gets too many wrong to be trusted."""
        spots = {u: s for u, s in self._spots.get((pno, name), {}).items() if has(font, u)}
        if not spots:
            return None
        page, bad = self.doc[pno], set(spots)
        for turn in range(3):              # a letter over a line or picture may only match somewhere else
            again = {u: spots[u][turn] for u in bad if len(spots[u]) > turn}
            bad -= set(again) - wrong_letters(page, again, font, FontKey(label, 0).italic)
        if len(bad) > 0.25 * len(spots):
            return None
        return rebuild(buf, ext, self._gids.get((pno, name), {}), label, frozenset(bad), by_position) \
            if bad else font

    def _plausible(self, font: fitz.Font, pno: int, name: str) -> bool:
        """Letters must be as wide as the page shows them, or the table was matched up wrongly."""
        pairs = [(font.glyph_advance(u), w) for u, w in self._widths.get((pno, name), []) if has(font, u)]
        if not pairs:
            return font.glyph_count > 1 and bool(self._gids.get((pno, name)))
        return statistics.median(abs(a - w) for a, w in pairs) < 0.06

    def pick(self, key: FontKey, pno: int, needed: set[int], bold: bool | None = None,
             italic: bool | None = None) -> Resolved | None:
        """The best font holding every needed letter (code points; spaces don't count)."""
        needed = {c for c in needed if c not in (0x20, 0xA0)}
        b, i = key.bold if bold is None else bold, key.italic if italic is None else italic
        own: list[fitz.Font] = []
        if (b, i) == (key.bold, key.italic):
            font = self.original(key, pno, needed) or self.original(key, pno, set())
            own = [font] if font else []

        def missing() -> set[int]:
            return {c for c in needed if not any(has(f, c) for f in own)}
        if missing():
            own += self.elsewhere(key, b, i, pno, missing())
        if own and not missing():
            return Resolved(tuple(own), ORIGINAL, key.name)
        font = find_installed(key, b, i)
        if font and all(has(font, c) for c in missing()):
            return Resolved((*own, font), INSTALLED, font.name)
        font = lookalike(lookalike_kind(key), b, i)
        if all(has(font, c) for c in needed):
            return Resolved((font,), LOOKALIKE, font.name)
        return None
