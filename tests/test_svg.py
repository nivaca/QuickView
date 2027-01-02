# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Las imágenes SVG: su tamaño, el zoom, el fondo y los archivos rotos."""

import gzip
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QFile, QIODevice, QSize  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import common  # noqa: E402
import quickview  # noqa: E402
import renderers  # noqa: E402
import view_image  # noqa: E402
import view_zoom  # noqa: E402


def svg(w=16, h=16, colour="#000", body=None):
    body = body or f'<rect width="{w // 2}" height="{h}" fill="{colour}"/>'
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" '
            f'height="{h}">{body}</svg>').encode()


class FakeJob:
    made = []

    def __init__(self, pool, path, job, on_frame, on_done, parent=None, **_kw):
        self.path, self.job, self.on_frame, self.on_done = path, job, on_frame, on_done
        self.header = {"ok": True, "count": 1}
        FakeJob.made.append(self)

    def cancel(self):
        pass


class Folder(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def file(self, name, data):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path


class Decoding(Folder):
    def size(self, data, *args, name="x.svg"):
        img, orig = renderers.decode_image(self.file(name, data), *args)
        return img.size(), orig

    def test_a_small_one_is_enlarged_and_keeps_its_dimensions(self):
        self.assertEqual(self.size(svg(16, 8), 1600, 1000),
                         (QSize(512, 256), "16×8"))

    def test_the_box_still_rules(self):
        self.assertEqual(self.size(svg(16, 16), 200, 100)[0], QSize(100, 100))
        self.assertEqual(self.size(svg(4000, 2000), 1000, 1000)[0], QSize(1000, 500))

    def test_one_that_fits_keeps_its_size(self):
        self.assertEqual(self.size(svg(800, 600), 1600, 1000)[0], QSize(800, 600))

    def test_fill_draws_it_as_large_as_the_box(self):
        self.assertEqual(self.size(svg(16, 8), 2000, 2000, True)[0], QSize(2000, 1000))

    def test_it_is_drawn_sharp_not_scaled_up(self):
        img, _ = renderers.decode_image(self.file("x.svg", svg()), 1600, 1000)
        # El borde del rectángulo, a mitad de la imagen: de negro a nada.
        self.assertEqual(img.pixelColor(254, 100).alpha(), 255)
        self.assertEqual(img.pixelColor(257, 100).alpha(), 0)

    def test_from_a_descriptor_as_the_worker_reads_it(self):
        # Sin nombre ni extensión: solo el contenido dice que es un SVG.
        for name, data in (("x.svg", svg()), ("x.svgz", gzip.compress(svg()))):
            with self.subTest(name=name), open(self.file(name, data), "rb") as fh:
                src = QFile()
                self.assertTrue(src.open(fh.fileno(), QIODevice.OpenModeFlag.ReadOnly))
                img, orig = renderers.decode_image(src, 1600, 1000)
                self.assertEqual((img.size(), orig), (QSize(512, 512), "16×16"))

    def test_a_compressed_one(self):
        self.assertEqual(self.size(gzip.compress(svg()), 1600, 1000, name="x.svgz")[0],
                         QSize(512, 512))

    def test_a_very_thin_one_is_never_empty(self):
        self.assertEqual(self.size(svg(100000, 2), 1000, 1000)[0], QSize(1000, 1))

    def test_a_small_bitmap_is_not_enlarged(self):
        path = os.path.join(self.dir, "x.png")
        img = QImage(16, 16, QImage.Format.Format_RGB32)
        img.fill(0)
        img.save(path)
        for fill in (False, True):
            self.assertEqual(renderers.decode_image(path, 800, 800, fill)[0].size(),
                             QSize(16, 16))


class Backing(unittest.TestCase):
    def pick(self, colour, panel):
        img = QImage(100, 100, QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(0)
        if colour:
            for y in range(50):
                for x in range(100):
                    img.setPixelColor(x, y, QColor(colour))
        return view_image.backing_for(img, QColor(panel))

    def test_black_on_the_dark_panel_gets_a_light_one(self):
        self.assertEqual(self.pick("black", "#222226"), view_image.BACKING_LIGHT)

    def test_white_on_a_light_panel_gets_a_dark_one(self):
        self.assertEqual(self.pick("white", "#eff0f1"), view_image.BACKING_DARK)

    def test_what_can_be_seen_is_left_alone(self):
        self.assertEqual(self.pick("white", "#222226"), "")
        self.assertEqual(self.pick("black", "#eff0f1"), "")
        self.assertEqual(self.pick("", "#222226"), "")

    def test_an_opaque_image_needs_none(self):
        img = QImage(10, 10, QImage.Format.Format_RGB32)
        img.fill(0)
        self.assertEqual(view_image.backing_for(img, QColor("#222226")), "")


class View(Folder):
    def setUp(self):
        super().setUp()
        FakeJob.made = []
        for module in (view_image, view_zoom, sys.modules["view_text"]):
            saved = module.SandboxJob
            module.SandboxJob = FakeJob
            self.addCleanup(setattr, module, "SandboxJob", saved)
        saved = common.CACHE_DIR
        common.CACHE_DIR = self.dir  # never the real cache
        self.addCleanup(setattr, common, "CACHE_DIR", saved)
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)

    def open(self, name, data):
        path = self.w.current_path = self.file(name, data)
        self.w.show_image(path)
        return FakeJob.made[-1]

    def draw(self, job):
        img, orig = renderers.decode_image(
            job.path, job.job["max_w"], job.job["max_h"], job.job.get("fill", False))
        raw, geom = renderers.raw_frame(img)
        job.header.update(geom, orig=orig)
        job.on_frame(raw)

    def test_a_zoom_draws_it_again_past_its_own_size(self):
        self.draw(self.open("x.svg", svg()))
        label = self.w._image_zoom["label"]
        base = label.width()
        self.w._zoom_to(4.0, None)
        self.w._hires_now()
        job = FakeJob.made[-1]
        self.assertTrue(job.job["fill"])
        self.assertEqual(job.job["max_w"], base * 4)
        self.draw(job)
        self.assertEqual(label.pixmap().width(), base * 4)

    def test_on_a_hidpi_screen_it_is_drawn_at_the_screens_pixels(self):
        self.w.devicePixelRatioF = lambda: 2.0
        self.draw(self.open("x.svg", svg()))
        label = self.w._image_zoom["label"]
        base = label.width()
        self.assertTrue(self.w._hires_timer.isActive())
        self.w._hires_now()
        self.draw(FakeJob.made[-1])
        self.assertEqual(label.pixmap().width(), base * 2)
        self.assertEqual(label.width(), base)  # the same size on screen

    def test_black_on_the_panel_gets_its_backing(self):
        self.draw(self.open("x.svg", svg()))
        self.assertIn("background", self.w._image_zoom["label"].styleSheet())
        self.draw(self.open("y.svg", svg(colour="#fff")))
        self.assertEqual(self.w._image_zoom["label"].styleSheet(), "")

    def test_one_cut_short_shows_its_source(self):
        job = self.open("x.svg", svg()[:-20])
        with self.assertRaises(RuntimeError):
            renderers.decode_image(job.path, 800, 800)
        job.on_done(False, "Unable to read image data")
        self.assertEqual(FakeJob.made[-1].job["op"], "text")

    def test_binary_data_called_svg_keeps_the_card(self):
        for name, data in (("._x.svg", b"\0\5\x16\7\0\2\0\0Mac OS X" + b"\0" * 64),
                           ("x.svgz", gzip.compress(svg())[:-30])):
            with self.subTest(name=name):
                job = self.open(name, data)
                job.on_done(False, "broken")
                self.assertIs(FakeJob.made[-1], job)

    def test_the_largest_drawing_fits_in_one_frame(self):
        for size in (QSize(512, 512), QSize(1600, 900), QSize(3, 900), QSize(1, 1)):
            big = view_zoom.vector_limit(size)
            self.assertLessEqual(big.width() * big.height() * 4, common.MAX_FRAME_BYTES)
            self.assertLessEqual(max(big.width(), big.height()), view_zoom.IMAGE_MAX_SIDE)


if __name__ == "__main__":
    unittest.main()
