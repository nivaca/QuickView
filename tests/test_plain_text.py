# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Los nombres de archivo y los títulos de un documento se muestran como
texto, nunca como marcado: un "<img src=…>" en ellos no carga nada."""

import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication, QLabel  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import quickview  # noqa: E402
import widgets  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # A tall picture elsewhere on disk, named only through markup.
        self.far = os.path.join(tmp.name, "far.png")
        img = QImage(40, 400, QImage.Format.Format_RGB32)
        img.fill(QColor("red"))
        img.save(self.far)
        # "/" cannot be in a file name, but "&#47;" can, and means "/".
        self.name = "report <img src=" + self.far.replace("/", "&#47;") + ">.txt"
        self.assertNotIn("/", self.name)
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)


class Title(Base):
    def test_a_file_name_loads_no_picture(self):
        self.w.set_title(self.name)
        title = self.w.titlebar.title
        self.assertEqual(title.textFormat(), Qt.TextFormat.PlainText)
        self.assertEqual(title.text(), self.name)
        # A line of text, not the 400 px picture.
        self.assertLess(title.sizeHint().height(), 100)

    def test_messages_are_plain_text(self):
        self.w.show_message(f"Cannot read {self.name}")
        label = self.w.content.currentWidget()
        self.assertIsInstance(label, QLabel)
        self.assertEqual(label.textFormat(), Qt.TextFormat.PlainText)
        self.assertLess(label.sizeHint().height(), 100)


class Tooltips(Base):
    def test_plain_tooltip_escapes(self):
        tip = widgets.plain_tooltip("<b>x</b> & y")
        self.assertEqual(tip, "<p>&lt;b&gt;x&lt;/b&gt; &amp; y</p>")

    def test_a_bookmark_title_stays_text(self):
        from PySide6.QtWidgets import QTreeWidget
        box = self.w._build_toc([{"title": self.name, "page": 0, "level": 0}])
        tree = box.findChild(QTreeWidget)
        item = tree.topLevelItem(0)
        self.assertEqual(item.text(0), self.name)
        tip = item.toolTip(0)
        self.assertTrue(tip.startswith("<p>"), tip)
        self.assertNotIn("<img", tip)
        self.assertIn("&lt;img", tip)


if __name__ == "__main__":
    unittest.main()
