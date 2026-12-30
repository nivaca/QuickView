# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""What the daemon refuses to do with what an untrusted file, a worker or
the disk cache hands it, and files that are not what their names say.
"""

import os
import signal
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtCore import QBuffer  # noqa: E402
from PySide6.QtGui import QColor, QImage  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import common  # noqa: E402
import view_document  # noqa: E402
import view_media  # noqa: E402
import quickview  # noqa: E402
import sandbox  # noqa: E402

# The smallest PDF QtPdf's image plugin renders: if the daemon's decoder
# were chosen by sniffing, this would come back as a picture.
TINY_PDF = (b"%PDF-1.1\n1 0 obj<</Type/Catalog/Pages 2 0 R>>endobj\n"
            b"2 0 obj<</Type/Pages/Kids[3 0 R]/Count 1>>endobj\n"
            b"3 0 obj<</Type/Page/Parent 2 0 R/MediaBox[0 0 20 20]>>endobj\n"
            b"trailer<</Root 1 0 R>>\n%%EOF\n")
SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="9" height="9"/>'


def encoded(fmt: str) -> bytes:
    img = QImage(8, 4, QImage.Format.Format_RGB32)
    img.fill(QColor("green"))
    buf = QBuffer()
    buf.open(QBuffer.OpenModeFlag.WriteOnly)
    img.save(buf, fmt)
    return bytes(buf.data())


class DecodeFrame(unittest.TestCase):
    def test_png_and_jpeg_decode(self):
        for fmt in ("PNG", "JPEG"):
            with self.subTest(fmt=fmt):
                self.assertEqual(common.decode_frame(encoded(fmt)).width(), 8)

    def test_nothing_else_reaches_a_decoder(self):
        for name, data in (("pdf", TINY_PDF), ("svg", SVG), ("bmp", encoded("BMP")),
                           ("empty", b""), ("none", None)):
            with self.subTest(name):
                self.assertTrue(common.decode_frame(data).isNull())

    def test_a_png_header_on_something_else_fails_as_png(self):
        self.assertTrue(common.decode_frame(b"\x89PNG" + TINY_PDF).isNull())


class NotARegularFile(unittest.TestCase):
    """A named pipe opened for reading waits for a writer: on the GUI
    thread, that froze the daemon for good."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        # A hang fails the test instead of the whole suite.
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(
            AssertionError("blocked on a FIFO")))
        signal.alarm(10)
        self.addCleanup(signal.alarm, 0)

    def fifo(self, name):
        path = os.path.join(self.dir, name)
        os.mkfifo(path)
        return path

    def test_a_fifo_named_like_a_document_gets_the_card(self):
        w = quickview.QuickView()
        self.addCleanup(w.deleteLater)
        for name in ("a.zip", "a.txt", "a.md", "a.pdf", "a.psd"):
            with self.subTest(name):
                w.show_files([self.fifo(name)])
                self.assertIsNone(w._render_job)
                self.assertEqual(w._preview_jobs, [])

    def test_the_sandbox_refuses_one_without_blocking(self):
        with self.assertRaises(OSError):
            sandbox.open_regular(self.fifo("b.png"))

    def test_a_regular_file_opens_blocking(self):
        path = os.path.join(self.dir, "c.txt")
        with open(path, "w") as fh:
            fh.write("x")
        fd = sandbox.open_regular(path)
        self.addCleanup(os.close, fd)
        self.assertTrue(os.get_blocking(fd))

    def test_the_ai_sniff_does_not_open_a_fifo(self):
        w = quickview.QuickView()
        self.addCleanup(w.deleteLater)
        self.assertFalse(w.is_pdf(self.fifo("d.ai")))


class NotUtf8(unittest.TestCase):
    def test_a_latin1_name_is_previewed(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        raw = os.path.join(os.fsencode(tmp.name), b"caf\xe9.txt")
        with open(raw, "wb") as fh:
            fh.write(b"hello")
        path = os.fsdecode(raw)  # what ipc.decode_request hands on
        st = os.stat(path)
        self.assertNotEqual(common.cache_key(path, st, 1, 1),
                            common.cache_key(path.replace("\udce9", "e"), st, 1, 1))
        w = quickview.QuickView()
        self.addCleanup(w.deleteLater)
        w.show_files([path])  # raised UnicodeEncodeError before
        self.assertEqual(w.current_path, path)


class FakeJob:
    made = []

    def __init__(self, pool, path, job, on_frame, on_done, parent=None, **_kw):
        self.path, self.job, self.on_frame, self.on_done = path, job, on_frame, on_done
        self.cancelled = False
        FakeJob.made.append(self)

    def cancel(self):
        self.cancelled = True

    def answer(self, matches):
        import json
        self.on_frame(json.dumps({"matches": matches}).encode())
        self.on_done(True, "")


class Find(unittest.TestCase):
    def setUp(self):
        FakeJob.made = []
        saved = view_document.SandboxJob
        view_document.SandboxJob = FakeJob
        self.addCleanup(setattr, view_document, "SandboxJob", saved)
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)
        self.w._page_scale = 1.0
        self.w._pdf_begin_view("/x.pdf", 2, [(200, 100)] * 2, op="pdf", page_w=200)

    def search(self, query):
        self.w._find_input.setText(query)
        self.w._find_submit()
        return FakeJob.made[-1]

    def test_a_newer_search_wins(self):
        first = self.search("foo")
        second = self.search("bar")
        self.assertTrue(first.cancelled)
        first.answer([{"page": 0, "rects": [[1, 1, 5, 5]]}])
        self.assertEqual(self.w._find_hits, [], "foo's answer is not bar's")
        self.assertIs(self.w._find_job, second)
        second.answer([{"page": 1, "rects": [[2, 2, 5, 5]]}])
        self.assertEqual([h["page"] for h in self.w._find_hits], [1])

    def test_a_malformed_answer_is_cleaned(self):
        self.search("foo").answer([
            "x", {"page": "1", "rects": [[1, 1, 1, 1]]}, {"page": 0, "rects": [[1, 1]]},
            {"page": 1, "rects": [[1, 1, 1, 1e999]]}, {"page": 1, "rects": [[3, 3, 4, 4]]}])
        self.assertEqual(self.w._find_hits, [{"page": 1, "rects": [[3.0, 3.0, 4.0, 4.0]]}])


class WorkerAnswers(unittest.TestCase):
    """Shapes a compromised worker could send, each of which used to
    freeze or break the panel."""

    def setUp(self):
        signal.signal(signal.SIGALRM, lambda *_: (_ for _ in ()).throw(
            AssertionError("hung on a worker answer")))
        signal.alarm(10)
        self.addCleanup(signal.alarm, 0)
        self.w = quickview.QuickView()
        self.addCleanup(self.w.deleteLater)

    def test_a_huge_contents_level_does_not_hang(self):
        self.w._page_scale = 1.0
        self.w.current_path = "/x.pdf"
        self.w._pdf_begin_view("/x.pdf", 1, [(200, 100)], op="pdf", page_w=200)
        self.w._set_toc("/x.pdf", [{"title": "a", "level": 10**12, "page": 0},
                                   "junk", {"title": "b", "level": "x"}])
        self.assertEqual(len(self.w._toc_entries), 2)

    def test_a_contents_cache_entry_that_is_not_a_list(self):
        self.assertEqual(view_document.clean_toc({"title": "a"}), [])
        self.assertEqual(view_document.clean_toc(7), [])

    def test_a_header_that_is_not_an_object_fails_the_job(self):
        import socket
        from PySide6.QtCore import QTimer
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)

        class Worker:
            sock = ours

        job = sandbox.SandboxJob.__new__(sandbox.SandboxJob)
        results = []
        job._done, job._complete, job._header, job.header = False, False, None, {}
        job._buf, job._worker, job._timeout_ms = bytearray(), Worker(), 1000
        job._watchdog = QTimer()
        job._on_frame = lambda data: None
        job._finish = lambda ok, error="": results.append((ok, error))
        payload = b"[1, 2]"
        theirs.sendall(len(payload).to_bytes(4, "big") + payload)
        job._readable()
        self.assertEqual(results, [(False, "malformed worker header")])

    def header_job(self):
        import socket
        from PySide6.QtCore import QTimer
        ours, theirs = socket.socketpair()
        self.addCleanup(ours.close)
        self.addCleanup(theirs.close)

        class Worker:
            sock = ours

        job = sandbox.SandboxJob.__new__(sandbox.SandboxJob)
        results = []
        job._done, job._complete, job._header, job.header = False, False, None, {}
        job._buf, job._worker, job._timeout_ms = bytearray(), Worker(), 1000
        job._watchdog = QTimer()
        job._on_frame = lambda data: None
        job._finish = lambda ok, error="": results.append((ok, error))
        return job, theirs, results

    def test_a_deeply_nested_header_fails_the_job(self):
        job, theirs, results = self.header_job()
        payload = b"[" * 100000 + b"]" * 100000
        theirs.sendall(len(payload).to_bytes(4, "big") + payload)
        # 200 KB: each call reads what the socket has, until the job ends.
        for _ in range(1000):
            if results:
                break
            job._readable()
        self.assertEqual(results, [(False, "malformed worker header")])

    def test_an_error_that_is_not_text_becomes_text(self):
        job, theirs, results = self.header_job()
        payload = b'{"ok": false, "error": {"x": 1}}'
        theirs.sendall(len(payload).to_bytes(4, "big") + payload)
        job._readable()
        self.assertEqual(results, [(False, "{'x': 1}")])

    def test_the_media_file_is_opened_as_a_regular_file(self):
        # A FIFO in place of the film: refused at once, not waited on.
        import inspect
        source = inspect.getsource(sandbox.MediaSession)
        self.assertIn("open_regular(path)", source)
        fifo = os.path.join(tempfile.mkdtemp(), "film.mp4")
        self.addCleanup(lambda: os.path.exists(fifo) and os.unlink(fifo))
        os.mkfifo(fifo)
        with self.assertRaises(OSError):
            sandbox.open_regular(fifo)

    def test_player_times_are_bounded_ints(self):
        for value, want in ((5, 5), (-3, 0), (2**40, 2**31 - 1), ("7", 0),
                            (None, 0), (True, 0), (float("inf"), 0), (1.9, 1)):
            with self.subTest(value=value):
                self.assertEqual(view_media._millis(value), want)

    def test_colour_spans_that_are_not_ints_are_skipped(self):
        self.w._show_text_widget("hello world", spans=[["0", 5, 0], [0, 5, "0"], [0, 5, 0]],
                                 styles=["#ff0000"])


if __name__ == "__main__":
    unittest.main()
