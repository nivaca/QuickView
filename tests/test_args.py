# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""La línea de comandos: las opciones de QuickView, "--", y que Qt no reciba
nada de ella salvo el nombre del programa."""

import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import quickview  # noqa: E402


class Args(unittest.TestCase):
    def test_options_and_files(self):
        self.assertEqual(quickview.parse_args(["--settings"]), ({"--settings"}, []))
        self.assertEqual(quickview.parse_args(["a.pdf", "--daemon", "b.txt"]),
                         ({"--daemon"}, ["a.pdf", "b.txt"]))

    def test_after_two_dashes_everything_is_a_file(self):
        self.assertEqual(quickview.parse_args(["--", "--settings", "-x"]),
                         (set(), ["--settings", "-x"]))

    def test_qt_options_are_just_files(self):
        # As "quickview *" passes them from a folder someone else filled.
        options, files = quickview.parse_args(
            ["-platformpluginpath", "plugins", "a.txt"])
        self.assertEqual(options, set())
        self.assertEqual(files, ["-platformpluginpath", "plugins", "a.txt"])

    def test_qt_gets_the_program_name_alone(self):
        argv = ["quickview", "-platformpluginpath", "plugins", "-platform", "x"]
        self.assertEqual(quickview.qt_argv(argv), ["quickview"])

    def test_main_gives_qt_no_file_names(self):
        # main() builds the QApplication from qt_argv(sys.argv), not sys.argv.
        import inspect
        source = inspect.getsource(quickview.main)
        self.assertIn("QApplication(qt_argv(sys.argv))", source)
        self.assertNotIn("QApplication(sys.argv)", source)


if __name__ == "__main__":
    unittest.main()
