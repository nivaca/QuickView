# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""“More info…”: las herramientas, la jaula y el botón.

Casi todo con herramientas de mentira (guiones de shell), para que corra en
cualquier máquina; las reales, donde estén, en pruebas que se saltan si no."""

import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import common  # noqa: E402
from renderers import info  # noqa: E402
from tests.test_fonts import TTF, needs_ttf  # noqa: E402
from tests import test_worker  # noqa: E402 (the module: its tests stay there)

REAL_OTFINFO = common.otfinfo_tool()
SAMPLE_PDF = next((os.path.join(d, f) for d in ("/usr/share/doc/fontconfig",)
                   if os.path.isdir(d) for f in sorted(os.listdir(d))
                   if f.endswith(".pdf")), "")


def fake_tool(folder: str, body: str, name: str = "tool") -> str:
    """A stand-in tool: a shell script with the given body."""
    path = os.path.join(folder, name)
    with open(path, "w") as fh:
        fh.write("#!/bin/sh\n" + body + "\n")
    os.chmod(path, 0o755)
    return path


class FileInfo(unittest.TestCase):
    """renderers/info.py file_info, with the tool table swapped."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        patch = mock.patch.dict(info.INFO_TOOLS, {}, clear=False)
        patch.start()
        self.addCleanup(patch.stop)

    def tools(self, *bodies):
        """Install stand-ins for kind "test", tried in this order."""
        info.INFO_TOOLS["test"] = tuple(
            ((fake_tool(self.tmp.name, body, f"tool{i}"),), ["-x"])
            for i, body in enumerate(bodies))

    def run_info(self, data: bytes = b"data", name: str = "f.bin",
                 kind: str = "test") -> dict:
        with tempfile.TemporaryFile() as fh:
            fh.write(data)
            fh.flush()
            return info.file_info(fh.fileno(), name, kind)

    def test_without_tools_there_is_no_text(self):
        info.INFO_TOOLS["test"] = (((os.path.join(self.tmp.name, "no"),), []),)
        self.assertEqual(self.run_info(),
                         {"text": None, "ok": False, "tool": None})

    def test_it_reads_the_descriptor_not_a_path(self):
        # The jail has no path to the file: the tool gets /dev/fd/N, and
        # the answer names the file instead.
        self.tools('echo "args: $1"; echo "file: $2"; cat "$2"')
        out = self.run_info(b"Title: Test", "Mine.pdf")
        self.assertTrue(out["ok"])
        self.assertEqual(out["tool"], "tool0")
        self.assertIn("args: -x", out["text"])
        self.assertIn("file: Mine.pdf", out["text"])
        self.assertIn("Title: Test", out["text"])

    def test_the_next_tool_answers_when_the_first_fails(self):
        self.tools("echo broken >&2; exit 1", "echo second")
        out = self.run_info()
        self.assertEqual((out["text"], out["tool"]), ("second\n", "tool1"))

    def test_an_error_names_the_file_not_the_descriptor(self):
        self.tools('echo "tool: $2: bad magic number" >&2; exit 1')
        out = self.run_info(name="Mine.otf")
        self.assertFalse(out["ok"])
        self.assertEqual(out["text"], "tool: Mine.otf: bad magic number")

    def test_control_characters_are_dropped(self):
        self.tools("printf 'Title:\\033[31m Evil\\n'")
        out = self.run_info()
        self.assertNotIn("\x1b", out["text"])
        self.assertIn("Evil", out["text"])

    def test_a_long_answer_is_cut(self):
        self.tools("head -c 400000 /dev/zero | tr '\\0' a")
        out = self.run_info()
        self.assertLess(len(out["text"]), info.INFO_MAX_BYTES + 100)
        self.assertTrue(out["text"].endswith("[... truncated ...]"))

    def test_ffprobe_reports_on_stderr(self):
        # ffprobe's report is its stderr: that is what is shown.
        path = fake_tool(self.tmp.name, "echo 'Duration: 00:01' >&2",
                         "ffprobe")
        info.INFO_TOOLS["test"] = (((path,), []),)
        self.assertEqual(self.run_info()["text"], "Duration: 00:01\n")

    def test_every_view_has_known_tools(self):
        for kind, tools in info.INFO_TOOLS.items():
            if kind == "test":
                continue
            for paths, args in tools:
                for path in paths:
                    self.assertTrue(path.startswith(("/usr/bin/", "/run/")),
                                    (kind, path))


class Worker(unittest.TestCase):
    setUp = test_worker.Serve.setUp
    request = test_worker.Serve.request

    def test_the_info_op_answers_with_the_text(self):
        tool = fake_tool(self.tmp.name, "echo Title: X")
        with mock.patch.dict(info.INFO_TOOLS, {"pdf": (((tool,), []),)}):
            code, out = self.request({"op": "info", "kind": "pdf",
                                      "name": "f.pdf"}, b"x", "f.pdf")
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out[1]),
                         {"text": "Title: X\n", "ok": True, "tool": "tool"})

    def test_an_unknown_kind_is_refused(self):
        # The job picks a row of the table, never a program.
        code, out = self.request({"op": "info", "kind": "/bin/sh"}, b"x")
        self.assertFalse(json.loads(out[0])["ok"])


class RealTools(unittest.TestCase):
    """The installed tools, on real files, where they are installed."""

    def run_info(self, path: str, kind: str) -> dict:
        fd = os.open(path, os.O_RDONLY)
        try:
            return info.file_info(fd, os.path.basename(path), kind)
        finally:
            os.close(fd)

    @unittest.skipUnless(REAL_OTFINFO, "otfinfo is not installed")
    @needs_ttf
    def test_otfinfo(self):
        with mock.patch.dict(info.INFO_TOOLS,
                             {"font": (((REAL_OTFINFO,), ["-i"]),)}):
            out = self.run_info(TTF, "font")
        self.assertTrue(out["ok"], out)
        self.assertIn("Family:", out["text"])

    @unittest.skipUnless(os.path.exists("/usr/bin/pdfinfo") and SAMPLE_PDF,
                         "pdfinfo or a PDF is missing")
    def test_pdfinfo(self):
        out = self.run_info(SAMPLE_PDF, "pdf")
        self.assertEqual(out["tool"], "pdfinfo")
        self.assertIn("Pages:", out["text"])

    @unittest.skipUnless(os.path.exists("/usr/bin/exiftool"),
                         "exiftool is not installed")
    def test_exiftool_leaves_out_the_descriptor(self):
        from PySide6.QtGui import QColor, QImage

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "a.png")
            img = QImage(8, 6, QImage.Format.Format_RGB32)
            img.fill(QColor("red"))
            img.save(path)
            out = self.run_info(path, "image")
        self.assertEqual(out["tool"], "exiftool")
        self.assertIn("Image Size", out["text"])
        # The System group (file name "3", folder /dev/fd) is left out.
        self.assertNotIn("/dev/fd", out["text"])
        self.assertNotIn("File Permissions", out["text"])


class InTheJail(unittest.TestCase):
    """Every installed tool starts inside the real jail: a library it cannot
    load there makes file_info fall back quietly, which only this shows."""

    def test_each_tool_loads(self):
        import shutil
        import subprocess

        import sandbox

        bwrap = shutil.which("bwrap")
        if not bwrap:
            self.skipTest("bubblewrap is not installed")
        flags = sandbox.sandbox_flags(bwrap)
        tried = set()
        for tools in info.INFO_TOOLS.values():
            for paths, _args in tools:
                for path in paths:
                    if path in tried or not common.info_tool_exists(path):
                        continue
                    tried.add(path)
                    with self.subTest(tool=path):
                        proc = subprocess.run(
                            flags + [path, "--version"], capture_output=True,
                            text=True, timeout=30, stdin=subprocess.DEVNULL)
                        self.assertNotIn("error while loading shared",
                                         proc.stderr)
                        self.assertNotEqual(proc.returncode, 127, proc.stderr)
        if not tried:
            self.skipTest("no information tool is installed")

    def test_the_loader_cache_is_there(self):
        import sandbox

        flags = sandbox.sandbox_flags("bwrap")
        i = flags.index("/etc/ld.so.cache")
        self.assertEqual(flags[i - 1], "--ro-bind-try")


class Lookup(unittest.TestCase):
    """Where the daemon finds otfinfo, and how it gets into the jail."""

    def setUp(self):
        import sandbox

        self.sandbox = sandbox
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)

    def test_tex_live_outside_the_path_is_found(self):
        # systemd starts the daemon without /opt/texlive on its PATH.
        for year in ("2025", "2026"):
            folder = os.path.join(self.tmp.name, year, "bin", "x86_64-linux")
            os.makedirs(folder)
            fake_tool(folder, "true", "otfinfo")
        pattern = os.path.join(self.tmp.name, "*", "bin", "*", "otfinfo")
        with mock.patch("shutil.which", return_value=None), \
                mock.patch.object(common, "OTFINFO_GLOBS", (pattern,)):
            found = common.otfinfo_tool()
        self.assertIn(os.path.join("2026", "bin"), found)

    def test_none_at_all_is_empty(self):
        with mock.patch("shutil.which", return_value=None), \
                mock.patch.object(common, "OTFINFO_GLOBS", ()):
            self.assertEqual(common.otfinfo_tool(), "")

    def test_a_tool_outside_usr_is_bound_read_only(self):
        opt = "/opt/texlive/2026/bin/x/otfinfo"
        with mock.patch.object(self.sandbox, "otfinfo_tool", return_value=opt):
            self.assertEqual(self.sandbox._tool_binds(),
                             ["--ro-bind", opt, info.OTFINFO_IN_JAIL])
        for tool in ("/usr/bin/otfinfo", ""):
            with mock.patch.object(self.sandbox, "otfinfo_tool",
                                   return_value=tool):
                self.assertEqual(self.sandbox._tool_binds(), [], tool)

    def test_the_jail_path_of_otfinfo_maps_to_the_host(self):
        opt = "/opt/texlive/2026/bin/x/otfinfo"
        with mock.patch.object(common, "otfinfo_tool", return_value=opt):
            self.assertTrue(common.info_tool_exists(info.OTFINFO_IN_JAIL))
        with mock.patch.object(common, "otfinfo_tool", return_value=""):
            self.assertFalse(common.info_tool_exists(info.OTFINFO_IN_JAIL))


class Button(unittest.TestCase):
    """The titlebar's "More info…": shown per view, and back."""

    def setUp(self):
        import quickview

        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.window = quickview.QuickView()
        self.addCleanup(self.window.deleteLater)
        self.calls = []
        self.window.show_info = lambda p, kind: self.calls.append(("info", p, kind))
        self.window._show_view = lambda p, view, mime: self.calls.append(
            ("view", p, view))
        for call in ("fit_overlay", "show", "raise_", "activateWindow"):
            setattr(self.window, call, lambda: None)
        self.btn = self.window.titlebar.info_btn

    def file(self, name: str, data: bytes = b"x") -> str:
        path = os.path.join(self.tmp.name, name)
        with open(path, "wb") as fh:
            fh.write(data)
        return path

    def test_it_toggles_between_the_preview_and_the_text(self):
        self.window._info_tools = {"pdf": ["pdfinfo"]}
        path = self.file("a.pdf", b"%PDF-1.4\n")
        self.window.show_file(path)
        self.assertFalse(self.btn.isHidden())
        self.assertEqual(self.btn.text(), "More info…")
        self.assertIn("pdfinfo", self.btn.toolTip())
        self.window.toggle_info()
        self.assertEqual(self.btn.text(), "Preview")
        self.assertEqual(self.calls[-1], ("info", path, "pdf"))
        self.window.toggle_info()
        self.assertEqual(self.calls[-1], ("view", path, "pdf"))

    def test_a_font_goes_back_to_its_specimen(self):
        self.window._info_tools = {"font": ["otfinfo"]}
        self.window.show_file(self.file("a.ttf", b"\0\1\0\0" + b"\0" * 60))
        self.window.toggle_info()
        self.assertEqual(self.btn.text(), "Specimen")

    def test_the_next_file_opens_on_its_preview(self):
        self.window._info_tools = {"pdf": ["pdfinfo"]}
        first = self.file("a.pdf", b"%PDF-1.4\n")
        self.window.show_file(first)
        self.window.toggle_info()
        other = self.file("b.pdf", b"%PDF-1.4\n")
        self.window.show_file(other)
        self.assertEqual(self.calls[-1], ("view", other, "pdf"))
        self.assertEqual(self.btn.text(), "More info…")

    def test_opening_the_same_file_again_shows_the_preview(self):
        # Closing on the information and opening the file again (Space in
        # Dolphin, the arrow keys) is a new open: the preview, always.
        self.window._info_tools = {"pdf": ["pdfinfo"]}
        path = self.file("a.pdf", b"%PDF-1.4\n")
        self.window.show_file(path)
        self.window.toggle_info()
        self.assertEqual(self.calls[-1], ("info", path, "pdf"))
        self.window.show_file(path)
        self.assertEqual(self.calls[-1], ("view", path, "pdf"))
        self.assertEqual(self.btn.text(), "More info…")
        # And the button still works from there.
        self.window.toggle_info()
        self.assertEqual(self.calls[-1], ("info", path, "pdf"))

    def test_no_button_without_tools(self):
        self.window._info_tools = {"pdf": []}
        self.window.show_file(self.file("a.pdf", b"%PDF-1.4\n"))
        self.assertTrue(self.btn.isHidden())

    def test_no_button_for_text(self):
        self.window.show_file(self.file("a.txt", b"hello\n"))
        self.assertTrue(self.btn.isHidden())

    def test_no_button_for_a_folder(self):
        self.window.show_folder = lambda p: None
        self.window.show_file(self.tmp.name)
        self.assertTrue(self.btn.isHidden())


if __name__ == "__main__":
    unittest.main()
