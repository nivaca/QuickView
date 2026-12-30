# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Mustapha Alioglou
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""The client↔daemon wire format. No Qt, so this runs anywhere."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import install  # noqa: E402
import ipc  # noqa: E402


class RoundTrip(unittest.TestCase):
    def rt(self, cwd, args):
        return ipc.decode_request(ipc.encode_request(cwd, args))

    def test_absolute_paths_survive(self):
        self.assertEqual(self.rt("/tmp", ["/a/b.txt"]), ["/a/b.txt"])

    def test_relative_resolved_against_the_senders_cwd(self):
        # Not the daemon's: under systemd its cwd is $HOME, which is why the
        # request carries the client's.
        self.assertEqual(self.rt("/etc", ["hostname"]), ["/etc/hostname"])

    def test_file_url_is_decoded(self):
        self.assertEqual(
            self.rt("/tmp", ["file:///tmp/a%20b%25c.txt"]), ["/tmp/a b%c.txt"]
        )

    def test_newline_in_a_filename(self):
        # Legal in a path; only NUL is not, which is why NUL is the separator.
        self.assertEqual(self.rt("/tmp", ["we ird\nname"]), ["/tmp/we ird\nname"])

    def test_dotdot_is_collapsed_lexically(self):
        self.assertEqual(self.rt("/tmp/x", ["../y.txt"]), ["/tmp/y.txt"])

    def test_multiple_arguments(self):
        self.assertEqual(self.rt("/tmp", ["a", "/b"]), ["/tmp/a", "/b"])

    def test_non_utf8_filename_round_trips(self):
        # The regression that mattered: errors="replace" turned an
        # undecodable byte into U+FFFD, i.e. a path that does not exist, and
        # the file silently failed to open.
        name = "qv-\udcff.txt"
        self.assertEqual(self.rt("/tmp", [name]), ["/tmp/" + name])

    def test_non_utf8_in_a_file_url(self):
        self.assertEqual(
            self.rt("/tmp", ["file:///tmp/qv-%FF.txt"]), ["/tmp/qv-\udcff.txt"]
        )

    def test_empty_and_whitespace_arguments_are_dropped(self):
        self.assertEqual(self.rt("/tmp", ["", "   ", "a"]), ["/tmp/a"])

    def test_a_message_with_no_arguments(self):
        self.assertEqual(ipc.decode_request(b"/tmp"), [])

    def test_normalize_is_idempotent(self):
        # quickview.py forwards already-normalized paths through the same
        # request format, so re-normalizing must be a no-op.
        once = ipc.normalize_arg("file:///tmp/a%20b.txt")
        self.assertEqual(ipc.normalize_arg(once, "/somewhere/else"), once)


class SocketPath(unittest.TestCase):
    def test_uses_xdg_runtime_dir(self):
        os.environ["XDG_RUNTIME_DIR"] = "/run/user/4242"
        self.assertEqual(
            ipc.socket_path(), f"/run/user/4242/quickview-{os.getuid()}"
        )

    def test_falls_back_to_run_user_never_tmp(self):
        uid = os.getuid()
        for value in (None, "", "relative/dir"):
            env = dict(os.environ)
            env.pop("XDG_RUNTIME_DIR", None)
            if value is not None:
                env["XDG_RUNTIME_DIR"] = value
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertEqual(ipc.socket_path(),
                                 f"/run/user/{uid}/quickview-{uid}", value)
                self.assertEqual(str(install.runtime_socket()),
                                 f"/run/user/{uid}/quickview-{uid}", value)

    @unittest.skipUnless(shutil.which("rustc"), "rustc is not installed")
    def test_the_compiled_client_agrees(self):
        # client.rs, built as install.py builds it, connects where ipc says.
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        with tempfile.TemporaryDirectory() as tmp:
            exe = os.path.join(tmp, "client")
            built = subprocess.run(["rustc", "-O", "--edition", "2021", "-o", exe,
                                    os.path.join(root, "client.rs")],
                                   capture_output=True, text=True)
            self.assertEqual(built.returncode, 0, built.stderr)
            env = {"PATH": os.environ.get("PATH", "/usr/bin")}
            if not shutil.which("strace"):
                self.skipTest("strace is not installed")
            # The path it tries is the real daemon's socket: strace makes the
            # connect fail, so a running daemon gets no request (it used to
            # open a "File not found" window for x.txt on every test run).
            out = subprocess.run(
                ["strace", "-f", "-e", "trace=connect",
                 "-e", "inject=connect:error=ECONNREFUSED", exe, "x.txt"],
                env=env, capture_output=True, text=True)
            uid = os.getuid()
            self.assertIn(f"/run/user/{uid}/quickview-{uid}", out.stderr)
            self.assertIn("ECONNREFUSED (Connection refused) (INJECTED)",
                          out.stderr)
            self.assertNotEqual(out.returncode, 0, "the client got through")
            self.assertNotIn("/tmp/quickview", out.stderr)


if __name__ == "__main__":
    unittest.main()
