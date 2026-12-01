# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""packaging/codeberg.py: las versiones en Codeberg por su API, sin tea.

La red se reemplaza: se comprueba lo que se pediría, sin mandarlo. También
que packaging/release.py publique en Codeberg con ese módulo.
"""

import importlib.util
import os
import sys
import tempfile
import unittest
import unittest.mock
from pathlib import Path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "packaging"))

import codeberg  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    "release", os.path.join(ROOT, "packaging", "release.py"))
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)


class Api(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)

    def test_upload_replaces_and_create(self):
        calls = []
        state = {"release": {"id": 7, "assets": [{"name": "a.zip", "id": 70}]}}

        def call(method, path, data=None, content_type="application/json", key=None):
            calls.append((method, path.split("?")[0]))
            if method == "POST" and path.endswith("/releases"):
                state["release"] = {"id": 8, "assets": []}
            return None

        a, b = self.tmp / "a.zip", self.tmp / "b.txt"
        a.write_bytes(b"x")
        b.write_text("y")
        with unittest.mock.patch.object(codeberg, "call", call), \
                unittest.mock.patch.object(codeberg, "release",
                                           lambda repo, tag: state["release"]), \
                unittest.mock.patch("builtins.print"):
            # Un archivo del mismo nombre se borra antes de subirlo otra vez.
            codeberg.upload("me/p", "v1", [a, b])
            self.assertEqual(calls, [
                ("DELETE", "/repos/me/p/releases/7/assets/70"),
                ("POST", "/repos/me/p/releases/7/assets"),
                ("POST", "/repos/me/p/releases/7/assets")])
            calls.clear()
            state["release"] = None
            codeberg.create("me/p", "v2", "Title", "Notes", [a])
            self.assertEqual(calls, [
                ("POST", "/repos/me/p/releases"),
                ("POST", "/repos/me/p/releases/8/assets")])

    def test_token(self):
        (self.tmp / "tea").mkdir()
        (self.tmp / "tea" / "config.yml").write_text(
            "logins:\n- name: gitea\n  token: nope\n- name: codeberg\n"
            "  url: https://codeberg.org\n  token: abc123\n")
        env = {"XDG_CONFIG_HOME": str(self.tmp)}
        with unittest.mock.patch.dict(os.environ, env):
            os.environ.pop("CODEBERG_TOKEN", None)
            self.assertEqual(codeberg.token(), "abc123")
            os.environ["CODEBERG_TOKEN"] = "fromenv"
            self.assertEqual(codeberg.token(), "fromenv")

    def test_no_token_is_an_error(self):
        with unittest.mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(self.tmp)}):
            os.environ.pop("CODEBERG_TOKEN", None)
            with self.assertRaises(codeberg.CodebergError):
                codeberg.token()


class Release(unittest.TestCase):
    def test_release_publishes_through_the_api(self):
        with tempfile.TemporaryDirectory() as tmp:
            notes = os.path.join(tmp, "notes.md")
            with open(notes, "w") as fh:
                fh.write("The notes.")
            seen = {}

            def create(repo, tag, title, text, files):
                seen.update(repo=repo, tag=tag, title=title, text=text,
                            files=[f.name for f in files])

            with unittest.mock.patch.object(release.codeberg_api, "create", create), \
                    unittest.mock.patch.object(release, "say"):
                release.codeberg("1.2.3", notes, ["build/x.rpm", "y.zip"])
        self.assertEqual(seen, {"repo": "nivaca/QuickView", "tag": "v1.2.3",
                                "title": "QuickView 1.2.3", "text": "The notes.",
                                "files": ["x.rpm", "y.zip"]})

    def test_a_failure_says_how_to_finish(self):
        def create(*_):
            raise codeberg.CodebergError("POST ...: 500")

        with tempfile.NamedTemporaryFile("w", suffix=".md") as notes, \
                unittest.mock.patch.object(release.codeberg_api, "create", create):
            with self.assertRaises(release.ReleaseError) as caught:
                release.codeberg("1.2.3", notes.name, [])
        self.assertIn("packaging/codeberg.py create v1.2.3", str(caught.exception))

    def test_tea_is_not_used(self):
        with open(os.path.join(ROOT, "packaging", "release.py")) as fh:
            code = fh.read()
        self.assertNotIn('"tea"', code)


if __name__ == "__main__":
    unittest.main()
