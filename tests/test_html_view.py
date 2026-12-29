# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""La vista previa de HTML: sin JavaScript, y ningún esquema desconocido
(smb:, mailto:…) que un clic entregue a otro programa del escritorio."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QCoreApplication, Qt  # noqa: E402

QCoreApplication.setAttribute(Qt.ApplicationAttribute.AA_ShareOpenGLContexts)
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import quickview  # noqa: E402
import view_text  # noqa: E402


class Profile(unittest.TestCase):
    def setUp(self):
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)

    def test_unknown_schemes_are_refused(self):
        from PySide6.QtWebEngineCore import QWebEngineSettings
        settings = self.w.html_profile().settings()
        self.assertEqual(
            settings.unknownUrlSchemePolicy(),
            QWebEngineSettings.UnknownUrlSchemePolicy.DisallowUnknownUrlSchemes)
        self.assertFalse(settings.testAttribute(
            QWebEngineSettings.WebAttribute.JavascriptEnabled))

    def test_one_profile_for_every_page(self):
        self.assertIs(self.w.html_profile(), self.w.html_profile())

    def test_only_local_schemes(self):
        self.assertEqual(view_text.LOCAL_SCHEMES, ("file", "data"))


if __name__ == "__main__":
    unittest.main()
