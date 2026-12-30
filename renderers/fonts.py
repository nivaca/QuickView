# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Las fuentes (TTF, OTF y colecciones) como páginas de muestra.

La fuente se carga con QRawFont, desde los bytes del archivo y nada más:
pedirla por su nombre de familia podría dar una fuente instalada con el
mismo nombre, que la jaula también ve. Se dibuja sin componer (sin
HarfBuzz), así que solo se muestran escrituras que no lo necesitan."""

from .base import (
    PAGE_RATIO,
    _encode,
    _rewound,
)
from .epub import (
    DEFAULT_BOOK_THEME,
    book_theme,
)
from .pdf import (
    _scaled_px,
)

# Fonts are small; a CJK one is 20 MiB, a variable one with every axis
# a little more. Past this it is not a font one previews.
FONT_MAX_BYTES = 48 * 1024 * 1024
# La rejilla de glifos: más allá de esto son decenas de páginas.
FONT_MAX_GLYPHS = 1500
FONT_GRID_COLUMNS = 12
# Names come from the font itself: kept to a line.
FONT_MAX_NAME = 120

FONT_PANGRAM = "The quick brown fox jumps over the lazy dog"
# El juego de caracteres que se muestra; los que la fuente no tiene se
# omiten, en vez de dibujar su caja vacía.
FONT_CHARSET = (
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    "abcdefghijklmnopqrstuvwxyz",
    "0123456789",
    "!\"#$%&'()*+,-./:;<=>?@[\\]^_`{|}~",
    "ÀÁÂÃÄÅÆÇÈÉÊËÌÍÎÏÑÒÓÔÕÖØÙÚÛÜÝ",
    "àáâãäåæçèéêëìíîïñòóôõöøùúûüýÿß",
    "¡¿“”‘’–—…€£¥©®°±×÷§¶",
)
FONT_PARAGRAPH = (
    "A typeface is judged in running text more than in any single line. "
    "This paragraph shows how its letters sit together at reading size: "
    "the colour of the page, the rhythm of the words, how the capitals, "
    "the figures 0123456789 and the punctuation (commas, colons; dashes "
    "and question marks?) keep their place in a line of ordinary prose."
)
# Una línea de texto corrido se muestra solo si la fuente tiene casi todas
# sus letras: una fuente árabe no deja de la frase más que la puntuación.
FONT_MIN_COVER = 0.8
FONT_NO_OUTLINES = (
    "The glyphs of this font are colour or bitmap images without outlines, "
    "which the preview cannot draw."
)
# otfinfo inside the jail: bound here by sandbox.py when it lives outside
# /usr, or the distribution's own in /usr/bin.
OTFINFO_IN_JAIL = "/run/quickview/otfinfo"
OTFINFO_PATHS = (OTFINFO_IN_JAIL, "/usr/bin/otfinfo")
# Su salida: unas pocas KiB; con la licencia entera, decenas.
OTFINFO_MAX_BYTES = 256 * 1024
OTFINFO_TIMEOUT = 15
# Pixel sizes for a page 1000 px wide; scaled with the page.
FONT_WATERFALL = (12, 14, 18, 24, 32, 48, 64, 96)

# Escrituras que se pueden mostrar sin componer: de izquierda a derecha y
# sin formas contextuales. El árabe, el hebreo o las índicas saldrían mal.
_SIMPLE_SCRIPTS = (
    "Greek", "Cyrillic", "Armenian", "Georgian", "Vietnamese", "Ogham",
    "Runic", "SimplifiedChinese", "TraditionalChinese", "Japanese",
    "Korean",
)


def font_pages(fd: int, page_w: int, max_pages: int, start: int = 0,
               theme: str = DEFAULT_BOOK_THEME, scale: float = 1.0):
    """Yield (count, png_bytes) for a font file, as specimen pages."""
    from PySide6.QtCore import QRectF
    from PySide6.QtGui import QColor, QImage, QPainter

    with _rewound(fd) as fh:
        data = fh.read(FONT_MAX_BYTES + 1)
    if len(data) > FONT_MAX_BYTES:
        raise RuntimeError("too large for a font")
    raw = _load(data)
    page_h = int(page_w * PAGE_RATIO)
    palette = book_theme(theme)
    pages = _paginate(_specimen(raw, page_w, palette), page_h,
                      page_w * 0.06)
    count = min(len(pages), max_pages)
    background = QColor(palette["bg"])
    sw, sh, used = _scaled_px(page_w, page_h, scale)
    for index in range(max(start, 0), count):
        page = QImage(sw, sh, QImage.Format.Format_RGB32)
        page.fill(background)
        painter = QPainter(page)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing)
        painter.scale(sw / page_w, sh / page_h)
        # Nada se sale de la página, por grande que diga ser un glifo.
        painter.setClipRect(QRectF(0, 0, page_w, page_h))
        for y, paint in pages[index]:
            paint(painter, y)
        painter.end()
        page.setText("QuickView:PageCount", str(len(pages)))
        page.setText("QuickView:Scale", "%.4f" % used)
        yield count, _encode(page)


def font_otfinfo(fd: int, name: str) -> dict:
    """What "otfinfo -i" says of the font: {"text", "ok"}, or {"text": None}
    when the jail has no otfinfo. The tool reads the descriptor through
    /dev/fd, like the archive listers, since the jail has no path to it."""
    import os
    import subprocess

    tool = next((t for t in OTFINFO_PATHS if os.path.exists(t)), "")
    if not tool:
        return {"text": None, "ok": False}
    os.lseek(fd, 0, os.SEEK_SET)
    dev = "/dev/fd/%d" % fd
    try:
        proc = subprocess.run(
            [tool, "-i", dev], stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            pass_fds=(fd,), timeout=OTFINFO_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        return {"text": "otfinfo took too long.", "ok": False}
    except OSError as exc:
        return {"text": f"otfinfo could not run: {exc.strerror}", "ok": False}
    out = _plain(proc.stdout[:OTFINFO_MAX_BYTES])
    if len(proc.stdout) > OTFINFO_MAX_BYTES:
        out += "\n[... truncated ...]"
    if proc.returncode == 0 and out.strip():
        return {"text": out, "ok": True}
    # El error, con el nombre del archivo en lugar de /dev/fd/N.
    err = _plain(proc.stderr[:4096]).strip().replace(dev, name)
    return {"text": err or f"otfinfo failed (exit {proc.returncode}).",
            "ok": False}


def _plain(data: bytes) -> str:
    # Texto de la propia fuente: sin caracteres de control, salvo los saltos.
    text = data.decode("utf-8", errors="replace")
    return "".join(c if c.isprintable() or c in "\n\t" else " "
                   for c in text)


def _load(data: bytes):
    """The font as a QRawFont, or RuntimeError if it is not one."""
    from PySide6.QtCore import QByteArray
    from PySide6.QtGui import QRawFont

    raw = QRawFont(QByteArray(data), 16)
    if not raw.isValid():
        raise RuntimeError("not a font Qt can read")
    return raw


def font_info(raw) -> dict:
    """What the first lines of the specimen say about the font."""
    from PySide6.QtGui import QFontDatabase

    def table(tag: str) -> bytes:
        return bytes(raw.fontTable(tag))

    # numGlyphs, two bytes at offset 4 of the "maxp" table.
    maxp = table("maxp")
    glyphs = int.from_bytes(maxp[4:6], "big") if len(maxp) >= 6 else 0
    if table("CFF ") or table("CFF2"):
        outlines = "OpenType (PostScript outlines)"
    elif table("glyf"):
        outlines = "TrueType outlines"
    else:
        outlines = "bitmap"
    colour = any(table(t) for t in ("COLR", "CBDT", "sbix", "SVG "))
    systems = []
    for ws in writing_systems(raw):
        name = QFontDatabase.writingSystemName(ws)
        if name and name not in systems:
            systems.append(name)
    return {
        "family": _name(raw.familyName()) or "Unnamed font",
        "style": _name(raw.styleName()),
        "outlines": outlines + (", colour" if colour else ""),
        "glyphs": glyphs,
        "systems": systems,
    }


def writing_systems(raw) -> list:
    """The scripts the font covers. Qt reads them from bits of the OS/2
    table, which some fonts (DejaVu among them) leave unset; then each
    script counts if the font has every letter of Qt's sample of it."""
    from PySide6.QtGui import QFontDatabase

    found = list(raw.supportedWritingSystems())
    if found:
        return found
    for ws in QFontDatabase.WritingSystem:
        if ws in (QFontDatabase.WritingSystem.Any,
                  QFontDatabase.WritingSystem.Other,
                  QFontDatabase.WritingSystem.Symbol):
            continue
        sample = [c for c in QFontDatabase.writingSystemSample(ws)
                  if not c.isspace()]
        # glyphIndexesForString, not supportsCharacter: that one misses
        # letters the font has (Ã, Greek in DejaVu).
        if sample and all(raw.glyphIndexesForString("".join(sample))):
            found.append(ws)
    return found


def _name(text: str) -> str:
    # Sin caracteres de control y en una línea: los escribe quien hizo la fuente.
    text = "".join(c if c.isprintable() else " " for c in (text or ""))
    return " ".join(text.split())[:FONT_MAX_NAME]


# ---------------------------------------------------------------- layout
# The specimen is a list of items, (height, paint); paint(painter, y)
# draws the item with its top at y. _paginate puts them on pages.

def _specimen(raw, page_w: int, palette: dict) -> list:
    from PySide6.QtGui import QFontDatabase

    k = page_w / 1000
    margin = page_w * 0.06
    width = page_w - 2 * margin
    info = font_info(raw)
    items = []
    # El nombre y los datos, en la letra de la interfaz: el nombre podría
    # no tener glifos en la propia fuente (una de símbolos, por ejemplo).
    items.append(_label(info["family"], 30 * k, margin, width,
                        palette["head"], bold=True))
    details = [info["style"], info["outlines"]]
    if info["glyphs"]:
        details.append(f"{info['glyphs']:,} glyphs")
    if info["systems"]:
        details.append(", ".join(info["systems"]))
    items.append(_label("  ·  ".join(d for d in details if d), 15 * k,
                        margin, width, palette["muted"]))
    items.append(_gap(24 * k))
    if not _has_outlines(raw, info["glyphs"]):
        # Nada que dibujar: se dice, en vez de dejar la página en blanco.
        items.append(_label(FONT_NO_OUTLINES, 15 * k, margin, width,
                            palette["fg"]))
        return items

    for text in FONT_CHARSET:
        line = _glyph_line(raw, 30 * k, text, margin, width, palette["fg"])
        if line:
            items.append(line)
    items.append(_gap(24 * k))

    # La cascada: una línea por tamaño, cortada al ancho de la página.
    shown = False
    for size in FONT_WATERFALL:
        line = _glyph_line(raw, size * k, FONT_PANGRAM, margin + 46 * k,
                           width - 46 * k, palette["fg"],
                           label=(str(size), 11 * k, palette["muted"], margin),
                           whole_words=True, cover=FONT_MIN_COVER)
        if line:
            items.append(line)
            shown = True
    if shown:
        items.append(_gap(24 * k))
        items += _paragraph(raw, 18 * k, FONT_PARAGRAPH, margin, width,
                            palette["fg"])
    items.append(_gap(24 * k))

    # Las otras escrituras, con la muestra que Qt tiene de cada una.
    for ws in writing_systems(raw):
        if getattr(ws, "name", "") not in _SIMPLE_SCRIPTS:
            continue
        line = _glyph_line(raw, 28 * k, QFontDatabase.writingSystemSample(ws),
                           margin, width, palette["fg"],
                           above=(QFontDatabase.writingSystemName(ws),
                                  12 * k, palette["muted"]))
        if line:
            items.append(line)
    items.append(_gap(24 * k))

    items += _grid(raw, info["glyphs"], margin, width, k, palette)
    return items


def _has_outlines(raw, total: int) -> bool:
    """Whether any of the first glyphs has an outline to draw."""
    font = _sized(raw, 32)
    for glyph in range(1, min(total, 200)):
        if not font.pathForGlyph(glyph).isEmpty():
            return True
    return False


def _covers(font, text: str) -> float:
    """The share of text's letters (spaces aside) that the font has."""
    chars = [c for c in text if not c.isspace()]
    if not chars:
        return 0.0
    have = sum(1 for c in chars if any(font.glyphIndexesForString(c)))
    return have / len(chars)


def _paginate(items: list, page_h: float, margin: float) -> list:
    """The items on pages: [[(y, paint), ...], ...], at least one page."""
    pages = [[]]
    y = margin
    for height, paint in items:
        # Un hueco al pie de una página no pasa a la siguiente.
        if paint is None:
            y += height
            continue
        if y + height > page_h - margin and pages[-1]:
            pages.append([])
            y = margin
        pages[-1].append((y, paint))
        y += height
    return pages


def _gap(height: float) -> tuple:
    return (height, None)


def _label(text: str, px: float, x: float, width: float, colour: str,
           bold: bool = False) -> tuple:
    """A line in the interface's own font. QPainter.drawText draws plain
    text: a name with markup in it is only drawn, never read as markup."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QFont, QFontMetricsF

    font = QFont()
    font.setPixelSize(max(1, round(px)))
    font.setBold(bold)
    metrics = QFontMetricsF(font)
    # Una sola línea, cortada con puntos suspensivos si no cabe.
    shown = metrics.elidedText(text, Qt.TextElideMode.ElideRight, width)
    height = metrics.height() * 1.35

    def paint(painter, y):
        painter.setFont(font)
        painter.setPen(QColor(colour))
        painter.drawText(QRectF(x, y, width, height),
                         int(Qt.AlignmentFlag.AlignLeft
                             | Qt.AlignmentFlag.AlignVCenter), shown)
    return (height, paint)


def _sized(raw, px: float):
    from PySide6.QtGui import QRawFont

    font = QRawFont(raw)
    font.setPixelSize(max(1.0, px))
    return font


def _metrics(font, px: float) -> tuple:
    """(ascent, line height), held to sane bounds: a hostile font can claim
    any ascent at all."""
    ascent = min(max(font.ascent(), 0.0), px * 3)
    descent = min(max(font.descent(), 0.0), px * 3)
    return ascent or px * 0.8, max(px * 1.25, min(ascent + descent, px * 4) * 1.15)


def _run(font, text: str, max_w: float, whole_words: bool = False):
    """(glyphs, positions, width) for as much of text as fits in max_w,
    without the characters the font lacks; None if it has none of them.
    whole_words cuts a line that does not fit after its last whole word."""
    from PySide6.QtGui import QRawFont

    glyphs = [g for g in font.glyphIndexesForString(text) if g]
    if not glyphs:
        return None
    advances = font.advancesForGlyphIndexes(
        glyphs, QRawFont.LayoutFlag.KernedAdvances)
    space = [g for g in font.glyphIndexesForString(" ") if g]
    positions, x, cut = [], 0.0, None
    for glyph, advance in zip(glyphs, advances):
        step = advance.x()
        if step != step or step < 0:
            step = 0.0  # NaN or negative: a broken font, drawn in place
        if x + step > max_w and positions:
            if whole_words and cut:
                positions = positions[:cut[0]]
                x = cut[1]
            break
        if space and glyph == space[0]:
            cut = (len(positions), x)  # the line may end before this space
        positions.append(x)
        x += step
    return glyphs[:len(positions)], positions, x


def _outline(font, glyphs: list, positions: list):
    """The glyphs as one QPainterPath, or None for a font without outlines
    (a bitmap or colour one). Qt draws a QRawFont made from data only up to
    64 device pixels; past that, and on a HiDPI page, it draws nothing,
    while the outlines hold at any size."""
    from PySide6.QtGui import QPainterPath

    path = QPainterPath()
    for glyph, x in zip(glyphs, positions):
        path.addPath(font.pathForGlyph(glyph).translated(x, 0))
    return None if path.isEmpty() else path


def _draw(painter, font, glyphs, positions, outline, x: float, y: float,
          colour: str):
    """Glyphs with their baseline at (x, y)."""
    from PySide6.QtCore import QPointF
    from PySide6.QtGui import QColor, QGlyphRun

    if outline is not None:
        painter.fillPath(outline.translated(x, y), QColor(colour))
        return
    # Sin contornos: el dibujo de Qt, que sí sabe de mapas de bits.
    run = QGlyphRun()
    run.setRawFont(font)
    run.setGlyphIndexes(glyphs)
    run.setPositions([QPointF(p, 0) for p in positions])
    painter.setPen(QColor(colour))
    painter.drawGlyphRun(QPointF(x, y), run)


def _glyph_line(raw, px: float, text: str, x: float, width: float,
                colour: str, label: tuple = None, above: tuple = None,
                whole_words: bool = False, cover: float = 0.0):
    """A line of text in the font itself, or None if it has no glyph for any
    of it. label: (text, px, colour, x) to its left; above: (text, px,
    colour) on a line of its own over it. cover: the share of its letters
    the font must have for the line to be shown at all."""
    font = _sized(raw, px)
    if cover and _covers(font, text) < cover:
        return None
    got = _run(font, text, width, whole_words)
    if got is None:
        return None
    glyphs, positions, _w = got
    outline = _outline(font, glyphs, positions)
    ascent, height = _metrics(font, px)
    head = _label(above[0], above[1], x, width, above[2]) if above else None
    side = (_label(label[0], label[1], label[3], x - label[3], label[2])
            if label else None)
    top = head[0] if head else 0.0

    def paint(painter, y):
        if head:
            head[1](painter, y)
        if side:
            side[1](painter, y + top + ascent - side[0] * 0.7)
        _draw(painter, font, glyphs, positions, outline, x, y + top + ascent,
              colour)
    return (top + height, paint)


def _paragraph(raw, px: float, text: str, x: float, width: float,
               colour: str) -> list:
    """The text wrapped at width, a line per item, so a page break can fall
    between its lines."""
    font = _sized(raw, px)
    if _covers(font, text) < FONT_MIN_COVER:
        return []
    lines, current = [], ""
    for word in text.split():
        trial = f"{current} {word}" if current else word
        got = _run(font, trial, float("inf"))
        if got and got[2] > width and current:
            lines.append(current)
            current = word
        else:
            current = trial
    if current:
        lines.append(current)
    out = []
    for line in lines:
        item = _glyph_line(raw, px, line, x, width, colour)
        if item:
            out.append(item)
    return out


def _grid(raw, total: int, x: float, width: float, k: float,
          palette: dict) -> list:
    """Every glyph (up to FONT_MAX_GLYPHS) in a grid, a row per item; the
    heading goes with the first row, so it never ends a page alone."""
    from PySide6.QtCore import QRectF, Qt
    from PySide6.QtGui import QColor, QPen

    shown = min(max(total - 1, 0), FONT_MAX_GLYPHS)
    if not shown:
        return []
    title = (f"Glyphs ({total - 1:,})" if shown == total - 1
             else f"Glyphs (the first {shown:,} of {total - 1:,})")
    head_h, head = _label(title, 15 * k, x, width, palette["muted"], bold=True)
    cell = width / FONT_GRID_COLUMNS
    font = _sized(raw, cell * 0.55)
    ascent = min(max(font.ascent(), 0.0), cell)
    border = QColor(palette["muted"])
    border.setAlphaF(0.35)
    # El glifo 0 es .notdef, la caja de lo que falta: se empieza en el 1.
    glyphs = list(range(1, shown + 1))
    advances = font.advancesForGlyphIndexes(glyphs)
    items = []
    for row in range(0, shown, FONT_GRID_COLUMNS):
        cells = []
        for glyph, advance in zip(glyphs[row:row + FONT_GRID_COLUMNS],
                                  advances[row:row + FONT_GRID_COLUMNS]):
            step = advance.x()
            step = step if step == step and 0 <= step <= cell * 4 else 0.0
            cells.append((glyph, step, _outline(font, [glyph], [0.0])))
        top = head_h if row == 0 else 0.0

        def paint(painter, y, cells=cells, top=top):
            if top:
                head(painter, y)
            y += top
            pen = QPen(border)
            pen.setWidthF(max(0.5, k))
            for col, (glyph, step, outline) in enumerate(cells):
                box = QRectF(x + col * cell, y, cell, cell)
                painter.setPen(pen)
                painter.drawRect(box)
                painter.save()
                # Cada glifo en su celda, aunque diga medir más.
                painter.setClipRect(box, Qt.ClipOperation.IntersectClip)
                _draw(painter, font, [glyph], [0.0], outline,
                      box.x() + (cell - step) / 2,
                      box.y() + (cell - ascent) / 2 + ascent * 0.95,
                      palette["fg"])
                painter.restore()
        items.append((top + cell, paint))
    return items
