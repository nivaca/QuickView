# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Las fuentes como páginas de muestra: el dibujo, la jaula y la ruta.

Las pruebas usan una fuente instalada (DejaVu, si está); sin ninguna, se
saltan las que la necesitan."""

import glob
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QColor, QImage, QPainter  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import renderers  # noqa: E402
from renderers import fonts  # noqa: E402
from tests import test_worker  # noqa: E402 (the module: its tests stay there)


def _find_font(ext: str) -> str:
    # DejaVu first (CI installs it), then whatever the system has.
    patterns = [f"/usr/share/fonts/**/DejaVuSans{ext}",
                f"/usr/share/fonts/**/*{ext}",
                os.path.expanduser(f"~/.local/share/fonts/**/*{ext}")]
    for pattern in patterns:
        for path in sorted(glob.glob(pattern, recursive=True)):
            if os.path.getsize(path) < 4 * 1024 * 1024:
                return path
    return ""


TTF = _find_font(".ttf")
OTF = _find_font(".otf")
needs_ttf = unittest.skipUnless(TTF, "no TrueType font installed")


def read(path: str) -> bytes:
    with open(path, "rb") as fh:
        return fh.read()


def pages(data: bytes, page_w: int = 500, scale: float = 1.0,
          theme: str = "paper", max_pages: int = 50) -> list:
    with tempfile.TemporaryFile() as fh:
        fh.write(data)
        fh.flush()
        return list(fonts.font_pages(fh.fileno(), page_w, max_pages, 0,
                                     theme, scale))


def dark_pixels(img: QImage) -> int:
    return sum(1 for y in range(0, img.height(), 2)
               for x in range(0, img.width(), 2)
               if img.pixelColor(x, y).lightness() < 128)


class Specimen(unittest.TestCase):
    @needs_ttf
    def test_a_truetype_font_makes_pages_with_their_count(self):
        out = pages(read(TTF))
        self.assertGreaterEqual(len(out), 1)
        img = QImage.fromData(out[0][1])
        self.assertFalse(img.isNull())
        self.assertEqual(int(img.text("QuickView:PageCount")), len(out))
        self.assertEqual(img.width(), 500)
        self.assertGreater(dark_pixels(img), 500, "the page is blank")

    @unittest.skipUnless(OTF, "no OpenType font installed")
    def test_an_opentype_font_makes_pages_too(self):
        out = pages(read(OTF))
        self.assertGreaterEqual(len(out), 1)
        # An .otf has PostScript outlines, or (less often) TrueType ones.
        outlines = fonts.font_info(fonts._load(read(OTF)))["outlines"]
        self.assertIn("outlines", outlines)

    @needs_ttf
    def test_the_info_comes_from_the_file(self):
        info = fonts.font_info(fonts._load(read(TTF)))
        self.assertTrue(info["family"])
        self.assertGreater(info["glyphs"], 50)
        self.assertIn("Latin", info["systems"])

    @needs_ttf
    def test_a_hidpi_page_is_twice_the_pixels(self):
        one = QImage.fromData(pages(read(TTF), scale=1.0)[0][1])
        two = QImage.fromData(pages(read(TTF), scale=2.0)[0][1])
        self.assertEqual((two.width(), two.height()),
                         (one.width() * 2, one.height() * 2))
        self.assertEqual(two.text("QuickView:Scale"), "2.0000")
        # The glyphs are drawn at that size too, not left out.
        self.assertGreater(dark_pixels(two), dark_pixels(one) * 3)

    @needs_ttf
    def test_large_sizes_are_drawn(self):
        # Qt draws a QRawFont made from data only up to 64 device pixels;
        # the specimen draws outlines so the big lines are still there.
        raw = fonts._load(read(TTF))
        height, paint = fonts._glyph_line(raw, 96, "Hamburg", 10, 900, "#000")
        img = QImage(1000 * 2, int(height + 20) * 2, QImage.Format.Format_RGB32)
        img.fill(QColor("white"))
        painter = QPainter(img)
        painter.scale(2, 2)
        paint(painter, 10)
        painter.end()
        self.assertGreater(dark_pixels(img), 2000)

    @needs_ttf
    def test_the_theme_paints_the_page(self):
        img = QImage.fromData(pages(read(TTF), theme="dark")[0][1])
        self.assertEqual(img.pixelColor(2, 2).name(),
                         renderers.book_theme("dark")["bg"])

    @needs_ttf
    def test_max_pages_caps_the_render(self):
        self.assertEqual(len(pages(read(TTF), max_pages=1)), 1)

    @needs_ttf
    def test_lines_stay_inside_the_page(self):
        # The waterfall is cut at the page's width, at a whole word.
        raw = fonts._load(read(TTF))
        font = fonts._sized(raw, 96)
        glyphs, positions, width = fonts._run(font, fonts.FONT_PANGRAM, 400,
                                              whole_words=True)
        self.assertLessEqual(width, 400)
        self.assertLess(len(glyphs), len(fonts.FONT_PANGRAM))

    @needs_ttf
    def test_running_text_needs_most_of_its_letters(self):
        # A font with only the punctuation of a line leaves it out.
        raw = fonts._load(read(TTF))
        self.assertIsNone(fonts._glyph_line(
            raw, 20, "\ue000\ue001\ue002\ue003 a.", 0, 500, "#000",
            cover=fonts.FONT_MIN_COVER))
        self.assertIsNotNone(fonts._glyph_line(
            raw, 20, fonts.FONT_PANGRAM, 0, 500, "#000",
            cover=fonts.FONT_MIN_COVER))

    @needs_ttf
    def test_overlapping_contours_are_filled(self):
        # Dos veces el mismo glifo en el mismo sitio: con la regla
        # par-impar se anulaba entero (así salían en blanco los cruces de
        # trazos de las fuentes variables); con la no nula queda igual.
        font = fonts._sized(fonts._load(read(TTF)), 80)
        glyph = font.glyphIndexesForString("O")[0]

        def ink(glyphs, positions):
            img = QImage(120, 120, QImage.Format.Format_RGB32)
            img.fill(QColor("white"))
            painter = QPainter(img)
            fonts._draw(painter, font, glyphs, positions,
                        fonts._outline(font, glyphs, positions), 10, 90,
                        "#000")
            painter.end()
            return dark_pixels(img)

        once = ink([glyph], [0.0])
        self.assertGreater(once, 0)
        self.assertEqual(ink([glyph, glyph], [0.0, 0.0]), once)

    @needs_ttf
    def test_a_font_without_outlines_says_so(self):
        # Colour emoji fonts: Qt draws none of their glyphs here, so the
        # page has the name and a note rather than empty lines.
        saved = fonts._has_outlines
        fonts._has_outlines = lambda raw, total: False
        try:
            out = pages(read(TTF))
        finally:
            fonts._has_outlines = saved
        self.assertEqual(len(out), 1)


class Hostile(unittest.TestCase):
    def test_bytes_that_are_not_a_font_are_refused(self):
        with self.assertRaises(RuntimeError):
            pages(b"not a font at all" * 100)

    def test_an_empty_file_is_refused(self):
        with self.assertRaises(RuntimeError):
            pages(b"")

    @needs_ttf
    def test_a_cut_font_does_not_crash(self):
        data = read(TTF)[:4096]
        try:
            pages(data)
        except RuntimeError:
            pass  # refused is as good as drawn

    def test_a_file_past_the_cap_is_refused(self):
        saved = fonts.FONT_MAX_BYTES
        fonts.FONT_MAX_BYTES = 1000
        try:
            with self.assertRaises(RuntimeError):
                pages(b"\0" * 2000)
        finally:
            fonts.FONT_MAX_BYTES = saved

    def test_names_are_one_printable_line(self):
        name = fonts._name("Evil\n\x1b[31mFont\u202e" + "x" * 500)
        self.assertNotIn("\n", name)
        self.assertNotIn("\x1b", name)
        self.assertNotIn("\u202e", name)
        self.assertLessEqual(len(name), fonts.FONT_MAX_NAME)


class Worker(unittest.TestCase):
    # Solo el ayudante de test_worker, no sus pruebas (que se correrían dos veces).
    setUp = test_worker.Serve.setUp
    request = test_worker.Serve.request

    @needs_ttf
    def test_the_font_op_streams_pages(self):
        code, out = self.request(
            {"op": "font", "page_w": 400, "max_pages": 3, "start": 0,
             "scale": 1.0, "theme": "sepia"}, read(TTF), "f.ttf")
        self.assertEqual(code, 0)
        head = json.loads(out[0])
        self.assertTrue(head["ok"])
        self.assertEqual(head["kind"], "pages")
        self.assertFalse(QImage.fromData(out[1]).isNull())

    def test_a_bad_font_is_an_error_answer(self):
        code, out = self.request(
            {"op": "font", "page_w": 400, "max_pages": 3}, b"junk", "f.ttf")
        self.assertFalse(json.loads(out[0])["ok"])


class Routing(unittest.TestCase):
    def setUp(self):
        import quickview

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.window = quickview.QuickView()
        self.addCleanup(self.window.deleteLater)

    def test_font_files_go_to_the_font_view(self):
        data = read(TTF) if TTF else b"\0\1\0\0" + b"\0" * 60
        for name in ("a.ttf", "b.otf", "c.TTF", "d.ttc"):
            path = os.path.join(self.tmp.name, name)
            with open(path, "wb") as fh:
                fh.write(data)
            with self.subTest(name=name):
                self.assertEqual(self.window.route(path)[0], "font")


if __name__ == "__main__":
    unittest.main()
