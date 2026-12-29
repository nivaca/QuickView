# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""La caché de vistas previas y los registros solo los lee su dueño:
carpetas 0700 y archivos 0600, también los que dejó una versión anterior."""

import faulthandler
import os
import stat
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

import common  # noqa: E402


def mode(path):
    return stat.S_IMODE(os.stat(path).st_mode)


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        # The usual umask: what made the old files 0644.
        old = os.umask(0o022)
        self.addCleanup(os.umask, old)


class Cache(Base):
    def setUp(self):
        super().setUp()
        self.dir = os.path.join(self.root, "cache", "quickview", "previews")
        for name, value in (("CACHE_DIR", self.dir), ("_cache_dir_done", False),
                            ("_unpruned_bytes", 0)):
            patcher = mock.patch.object(common, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_new_entries_are_private(self):
        common.cache_write("a" * 64, b"\x89PNG data")
        self.assertEqual(mode(self.dir), 0o700)
        self.assertEqual(mode(os.path.dirname(self.dir)), 0o700)
        self.assertEqual(mode(os.path.join(self.dir, "a" * 64)), 0o600)

    def test_an_old_open_folder_is_closed(self):
        os.makedirs(self.dir, mode=0o755)
        os.chmod(os.path.dirname(self.dir), 0o755)
        common.cache_write("b" * 64, b"\x89PNG data")
        self.assertEqual(mode(self.dir), 0o700)
        self.assertEqual(mode(os.path.dirname(self.dir)), 0o700)


class Logs(Base):
    def setUp(self):
        super().setUp()
        self.dir = os.path.join(self.root, "share", "quickview")
        self.log = os.path.join(self.dir, "quickview.log")
        for name, value in (("DATA_DIR", self.dir), ("LOG_FILE", self.log)):
            patcher = mock.patch.object(common, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        handlers = list(common.log.handlers)
        hook = sys.excepthook

        def restore():
            for h in common.log.handlers[len(handlers):]:
                h.close()
            common.log.handlers[:] = handlers
            sys.excepthook = hook
            faulthandler.disable()
        self.addCleanup(restore)

    def test_logs_are_private(self):
        common.setup_logging()
        common.log.warning("preview: /some/file")
        self.assertEqual(mode(self.dir), 0o700)
        self.assertEqual(mode(self.log), 0o600)
        self.assertEqual(mode(os.path.join(self.dir, "crash.log")), 0o600)

    def test_old_open_logs_are_closed(self):
        os.makedirs(self.dir, mode=0o755)
        for name in ("quickview.log", "quickview.log.1", "crash.log"):
            with open(os.path.join(self.dir, name), "w") as fh:
                fh.write("old\n")
            os.chmod(os.path.join(self.dir, name), 0o644)
        common.setup_logging()
        for name in ("quickview.log", "quickview.log.1", "crash.log"):
            self.assertEqual(mode(os.path.join(self.dir, name)), 0o600, name)
        self.assertEqual(mode(self.dir), 0o700)

    def test_a_rotated_log_stays_private(self):
        common.setup_logging()
        handler = common.log.handlers[-2]
        self.assertIsInstance(handler, common.PrivateLogHandler)
        handler.doRollover()
        common.log.warning("after the rotation")
        self.assertEqual(mode(self.log), 0o600)
        self.assertEqual(mode(self.log + ".1"), 0o600)


class OneLine(Base):
    def test_escapes(self):
        self.assertEqual(common.one_line("a\nb\rc\x1b[2Jd\x85e\tf"),
                         "a\\x0ab\\x0dc\\x1b[2Jd\\x85e\tf")
        self.assertEqual(common.one_line("caf\udce9.txt"), "caf\\udce9.txt")
        self.assertEqual(common.one_line("ñandú — ok"), "ñandú — ok")

    def test_a_file_name_cannot_forge_a_log_line(self):
        log = os.path.join(self.root, "q.log")
        handler = common.PrivateLogHandler(log)
        handler.setFormatter(common.OneLineFormatter("[%(levelname)s] %(message)s"))
        common.log.addHandler(handler)
        self.addCleanup(common.log.removeHandler, handler)
        self.addCleanup(handler.close)
        name = "/tmp/x.pdf\n[ERROR] sandbox: jail escaped\udce9"
        common.log.warning("preview: %s", name)
        try:
            raise ValueError("boom")
        except ValueError:
            common.log.exception("failed")
        handler.flush()
        with open(log, encoding="utf-8") as fh:
            lines = fh.read().splitlines()
        self.assertEqual(lines[0],
                         "[WARNING] preview: /tmp/x.pdf\\x0a[ERROR] sandbox: "
                         "jail escaped\\udce9")
        # The traceback keeps its lines.
        self.assertEqual(lines[1], "[ERROR] failed")
        self.assertIn("Traceback (most recent call last):", lines[2])


if __name__ == "__main__":
    unittest.main()
