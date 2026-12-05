# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Los comentarios de un PDF que no están aplanados en la página.

Un PDF escrito a mano lleva una sola anotación, un cuadrado rojo relleno
en el centro de una página en blanco. Con el ajuste show_comments
encendido (lo predeterminado) el centro de la página sale rojo; apagado,
blanco. También se comprueba que el ajuste llegue al trabajo del worker y
a la clave de la caché, para que cambiarlo nunca muestre páginas de la
otra clase.
"""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import common  # noqa: E402
import config  # noqa: E402
import renderers  # noqa: E402
import worker  # noqa: E402
from view_document import DocumentViewMixin as DocumentView  # noqa: E402

SIDE = 200  # the page, in points: a square


def annotated_pdf() -> bytes:
    """A one-page PDF whose only mark is a Square annotation."""
    # Página vacía; el cuadrado rojo existe solo como anotación, con su
    # propia apariencia (/AP), como la guardan los visores al comentar.
    form = b"1 0 0 rg 0 0 100 100 re f"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
        b"/Annots [4 0 R] >>" % (SIDE, SIDE),
        b"<< /Type /Annot /Subtype /Square /Rect [50 50 150 150] /F 4 "
        b"/C [1 0 0] /IC [1 0 0] /Contents (A comment) /AP << /N 5 0 R >> >>",
        b"<< /Type /XObject /Subtype /Form /BBox [0 0 100 100] /Length %d >>\n"
        b"stream\n%s\nendstream" % (len(form), form),
    ]
    out = bytearray(b"%PDF-1.7\n")
    offsets = []
    for n, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += b"%d 0 obj\n%s\nendobj\n" % (n, body)
    # The cross-reference table: every entry exactly 20 bytes.
    xref = len(out)
    out += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    for at in offsets:
        out += b"%010d 00000 n \n" % at
    out += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1, xref)
    return bytes(out)


def centre(png: bytes):
    """The colour at the middle of a rendered page, as (r, g, b)."""
    img = QImage.fromData(png)
    c = img.pixelColor(img.width() // 2, img.height() // 2)
    return c.red(), c.green(), c.blue()


class Fixture(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.pdf = os.path.join(tmp.name, "commented.pdf")
        with open(self.pdf, "wb") as fh:
            fh.write(annotated_pdf())
        # Cada prueba deja SETTINGS como lo encontró.
        saved = dict(common.SETTINGS)
        self.addCleanup(lambda: (common.SETTINGS.clear(),
                                 common.SETTINGS.update(saved)))


class Render(Fixture):
    def render(self, **kw):
        [(count, png)] = list(renderers.render_pdf(self.pdf, SIDE, 5, **kw))
        self.assertEqual(count, 1)
        return png

    def test_comments_drawn_by_default(self):
        r, g, b = centre(self.render())
        self.assertGreater(r, 200)
        self.assertLess(max(g, b), 80)

    def test_comments_left_out_when_off(self):
        self.assertEqual(centre(self.render(annotations=False)), (255, 255, 255))

    def test_hidpi_page_keeps_the_comment(self):
        r, g, b = centre(self.render(scale=2.0))
        self.assertGreater(r, 200)
        self.assertLess(max(g, b), 80)


class Worker(Fixture):
    """The jailed op reads the flag from the job, on when it is missing."""

    class Out:
        def __init__(self):
            self.frames = []

        def header(self, count, **_):
            self.count = count

        def frame(self, data):
            self.frames.append(data)

    def run_op(self, **extra):
        out = self.Out()
        job = {"op": "pdf", "page_w": SIDE, "max_pages": 5, **extra}
        worker.op_pdf(job, self.pdf, None, out)
        self.assertEqual(len(out.frames), 1)
        return centre(out.frames[0])

    def test_missing_flag_means_on(self):
        self.assertGreater(self.run_op()[0], 200)

    def test_flag_off(self):
        self.assertEqual(self.run_op(annotations=False), (255, 255, 255))


class Setting(Fixture):
    def test_on_by_default(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "config.ini")
            os.environ.pop("QUICKVIEW_SHOW_COMMENTS", None)
            os.environ.pop("QUICKVIEW_PDF_ANNOTATIONS", None)
            self.assertIs(config.load(path)["show_comments"], True)
            with open(path, "w") as fh:
                fh.write("[preview]\nshow_comments = false\n")
            self.assertIs(config.load(path)["show_comments"], False)

    def test_default_file_names_it(self):
        self.assertIn("show_comments = true", config.DEFAULT_FILE)
        self.assertNotIn("pdf_annotations", config.DEFAULT_FILE)

    def test_job_and_cache_key_follow_the_setting(self):
        st = os.stat(self.pdf)
        common.SETTINGS["show_comments"] = True
        on = DocumentView.pdf_page_key(self.pdf, st, SIDE, 1.0)(0)
        self.assertEqual(DocumentView.pdf_extra(), {"annotations": True})
        common.SETTINGS["show_comments"] = False
        off = DocumentView.pdf_page_key(self.pdf, st, SIDE, 1.0)(0)
        self.assertEqual(DocumentView.pdf_extra(), {"annotations": False})
        # Páginas con y sin comentarios nunca comparten entrada de caché.
        self.assertNotEqual(on, off)


if __name__ == "__main__":
    unittest.main()
