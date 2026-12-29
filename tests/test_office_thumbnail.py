# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""La miniatura incrustada en un documento de oficina llega al demonio
decodificada y codificada de nuevo por el trabajador, nunca tal cual."""

import base64
import io
import os
import sys
import tempfile
import unittest
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer, QIODevice  # noqa: E402
from PySide6.QtGui import QColor, QGuiApplication, QImage  # noqa: E402

_app = QGuiApplication.instance() or QGuiApplication([sys.argv[0]])

import renderers  # noqa: E402

PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def jpeg(w=64, h=36) -> bytes:
    img = QImage(w, h, QImage.Format.Format_RGB32)
    img.fill(QColor("steelblue"))
    buf = QBuffer()
    buf.open(QIODevice.OpenModeFlag.WriteOnly)
    img.save(buf, "JPEG")
    return bytes(buf.data())


class Thumbnail(unittest.TestCase):
    def preview(self, thumb: bytes):
        # A deck with nothing but its thumbnail, as office_preview reads it.
        data = io.BytesIO()
        with zipfile.ZipFile(data, "w") as zf:
            zf.writestr("[Content_Types].xml", "<Types/>")
            zf.writestr("docProps/thumbnail.jpeg", thumb)
        tmp = tempfile.TemporaryFile()
        self.addCleanup(tmp.close)
        tmp.write(data.getvalue())
        tmp.flush()
        return renderers.office_preview(tmp.fileno(), "deck.pptx", 1000)

    def test_sent_as_a_png_the_worker_made(self):
        # Bytes after the JPEG's end: kept by a copy, dropped by a re-encode.
        original = jpeg() + b"trailing bytes the decoder would see"
        out = self.preview(original)
        self.assertEqual(out["kind"], "image")
        self.assertEqual(out["image_type"], "png")
        sent = base64.b64decode(out["image_b64"])
        self.assertTrue(sent.startswith(PNG_MAGIC))
        self.assertNotIn(b"trailing bytes", sent)
        img = QImage.fromData(sent, "PNG")
        self.assertEqual((img.width(), img.height()), (64, 36))

    def test_one_that_does_not_decode_is_not_sent(self):
        with self.assertRaises(RuntimeError):
            self.preview(b"\xff\xd8\xff not really a jpeg")

    def test_a_huge_one_is_made_smaller(self):
        out = self.preview(jpeg(5000, 100))
        img = QImage.fromData(base64.b64decode(out["image_b64"]), "PNG")
        self.assertLessEqual(max(img.width(), img.height()), 2048)


if __name__ == "__main__":
    unittest.main()
