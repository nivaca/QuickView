# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Re Pág y Av Pág: desplazan el documento una pantalla, en la columna de
páginas, el texto, las hojas de cálculo y las páginas web."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import Qt  # noqa: E402
from PySide6.QtGui import QImage  # noqa: E402
from PySide6.QtTest import QTest  # noqa: E402
from PySide6.QtWidgets import (  # noqa: E402
    QApplication, QTableWidget, QWidget,
)

_app = QApplication.instance() or QApplication([sys.argv[0]])

import quickview  # noqa: E402
import view_zoom  # noqa: E402
from tests.test_zoom import FakeJob, png  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        FakeJob.made = []
        saved = view_zoom.SandboxJob
        view_zoom.SandboxJob = FakeJob
        self.addCleanup(setattr, view_zoom, "SandboxJob", saved)
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)
        self.w.resize(600, 500)
        self.w.current_path = "/x"
        self.w.show()
        self.w.activateWindow()
        QApplication.processEvents()

    def press(self, key, mods=Qt.KeyboardModifier.NoModifier):
        # Como el teclado: la tecla va al widget con el foco, si lo hay.
        QTest.keyClick(QApplication.focusWidget() or self.w, key, mods)
        QApplication.processEvents()


class Pages(Base):
    def setUp(self):
        super().setUp()
        self.w._page_scale = 1.0
        # Five tall pages: far more than the window shows.
        self.w._pdf_begin_view("/x.pdf", 5, [(300, 800)] * 5,
                               op="pdf", page_w=300)
        for i in range(5):
            self.w._pdf_fill_page(i, QImage.fromData(png(300, 800)))
        QApplication.processEvents()
        self.bar = self.w._page_scroll.verticalScrollBar()

    def test_page_down_and_up_move_one_screen(self):
        self.assertEqual(self.bar.value(), 0)
        self.press(Qt.Key.Key_PageDown)
        step = self.bar.pageStep()
        self.assertGreater(step, 0)
        self.assertEqual(self.bar.value(), step)
        self.press(Qt.Key.Key_PageDown)
        self.assertEqual(self.bar.value(), 2 * step)
        self.press(Qt.Key.Key_PageUp)
        self.assertEqual(self.bar.value(), step)

    def test_it_stops_at_the_ends(self):
        self.press(Qt.Key.Key_PageUp)
        self.assertEqual(self.bar.value(), 0)
        for _ in range(30):
            self.press(Qt.Key.Key_PageDown)
        self.assertEqual(self.bar.value(), self.bar.maximum())

    def test_the_keypad_keys_too(self):
        self.press(Qt.Key.Key_PageDown, Qt.KeyboardModifier.KeypadModifier)
        self.assertGreater(self.bar.value(), 0)

    def test_the_contents_sidebar_is_not_what_scrolls(self):
        self.w._toc_open = True
        self.w._toc_entries = [{"title": f"Chapter {i}", "page": i % 5,
                                "level": 0} for i in range(60)]
        self.w._refresh_toc()
        QApplication.processEvents()
        self.assertTrue(self.w._toc_sidebar.isVisible())
        self.press(Qt.Key.Key_PageDown)
        self.assertGreater(self.bar.value(), 0)

    def test_other_files_keep_the_arrows(self):
        # Left and right still step between files: only the page keys are new.
        self.press(Qt.Key.Key_PageDown)
        self.assertEqual(self.w.current_path, "/x")


class Others(Base):
    def test_text(self):
        self.w._show_text_widget("\n".join(f"line {i}" for i in range(500)))
        edit = self.w.content.currentWidget()
        QApplication.processEvents()
        bar = edit.verticalScrollBar()
        self.press(Qt.Key.Key_PageDown)
        self.assertGreater(bar.value(), 0)
        self.press(Qt.Key.Key_PageUp)
        self.assertEqual(bar.value(), 0)

    def test_a_sheet(self):
        self.w._clear_widgets()
        table = QTableWidget(500, 3)
        self.w.content.addWidget(table)
        self.w.content.setCurrentWidget(table)
        QApplication.processEvents()
        self.press(Qt.Key.Key_PageDown)
        self.assertGreater(table.verticalScrollBar().value(), 0)

    def test_a_web_page_gets_the_key(self):
        # Stand-in for QWebEngineView, which needs a display: the key must
        # reach its focus proxy, where Chromium would scroll the page.
        got = []

        class Inner(QWidget):
            def keyPressEvent(self, event):
                got.append(event.key())

        QWebEngineView = type("QWebEngineView", (QWidget,), {})
        view = QWebEngineView()
        inner = Inner(view)
        view.setFocusProxy(inner)
        self.w._clear_widgets()
        self.w.content.addWidget(view)
        self.w.content.setCurrentWidget(view)
        QApplication.processEvents()
        self.assertTrue(self.w.scroll_by_page(+1))
        self.assertTrue(self.w.scroll_by_page(-1))
        self.assertEqual(got, [Qt.Key.Key_PageDown, Qt.Key.Key_PageUp])

    def test_nothing_to_scroll(self):
        self.w.show_message("Nothing here")
        QApplication.processEvents()
        self.assertFalse(self.w.scroll_by_page(+1))
        self.press(Qt.Key.Key_PageDown)  # and no error

    def test_with_modifiers_it_is_left_alone(self):
        self.w._show_text_widget("\n".join(f"line {i}" for i in range(500)))
        QApplication.processEvents()
        bar = self.w.content.currentWidget().verticalScrollBar()
        QTest.keyClick(self.w, Qt.Key.Key_PageDown, Qt.KeyboardModifier.ControlModifier)
        self.assertEqual(bar.value(), 0)


if __name__ == "__main__":
    unittest.main()
