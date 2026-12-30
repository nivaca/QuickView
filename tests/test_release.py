# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""What packaging/release.py writes: spec entry, changelog, release notes.

Only the text work — nothing here commits, builds, pushes or publishes.
"""

import datetime
import importlib.util
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
import unittest.mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
_spec = importlib.util.spec_from_file_location(
    "release", os.path.join(ROOT, "packaging", "release.py"))
release = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release)

FPR = "81870643CA221AF90C30554EBE6832CD35994948"
WHEN = datetime.date(2026, 11, 12)

CHANGELOG = """# Changelog

Intro.

## Unreleased

### Added

- **A new thing.** Described at some
  length, over two lines.
- A change without a bold headline. And a second sentence.

### Fixed

- **`build-rpm.sh` no longer fails.** Because.

## 0.1.2 — 2026-11-11

### Added

- **Old.** Old.
"""


class Changelog(unittest.TestCase):
    def test_the_unreleased_section_is_what_is_released(self):
        section = release.unreleased_section(CHANGELOG)
        self.assertTrue(section.startswith("### Added"))
        self.assertNotIn("Old.", section)

    def test_each_change_becomes_one_line(self):
        lines = release.headlines(release.unreleased_section(CHANGELOG))
        self.assertEqual(lines, ["A new thing",
                                 "A change without a bold headline",
                                 "build-rpm.sh no longer fails"])

    def test_nothing_unreleased_is_refused(self):
        for text in ("# Changelog\n\n## 0.1.2 — x\n- **Old.**\n",
                     "# Changelog\n\n## Unreleased\n\n## 0.1.2 — x\n"):
            with self.subTest(text=text[:30]):
                with self.assertRaises(release.ReleaseError):
                    release.unreleased_section(text)

    def test_unreleased_becomes_the_version(self):
        out = release.bump_changelog(CHANGELOG, "0.1.3", "2026-11-12")
        self.assertIn("## 0.1.3 — 2026-11-12\n\n### Added", out)
        self.assertNotIn("## Unreleased", out)

    def test_the_real_changelog_has_something_to_release(self):
        with open(os.path.join(ROOT, "CHANGELOG.md"), encoding="utf-8") as fh:
            text = fh.read()
        if "## Unreleased" not in text:
            self.skipTest("nothing unreleased right now")
        self.assertTrue(release.headlines(release.unreleased_section(text)))


class Spec(unittest.TestCase):
    def bumped(self):
        with open(release.SPEC, encoding="utf-8") as fh:
            original = fh.read()
        lines = ["A new thing", "x" * 100]
        return original, release.bump_spec(original, "9.8.7", WHEN, lines)

    def test_version_release_and_entry(self):
        original, spec = self.bumped()
        self.assertRegex(spec, r"(?m)^Version:\s+9\.8\.7$")
        self.assertRegex(spec, r"(?m)^Release:\s+1%\{\?dist\}$")
        entry = spec.split("%changelog\n", 1)[1]
        self.assertTrue(entry.startswith(
            "* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 9.8.7-1\n"
            "- A new thing\n"))
        # The older entries are all still there, after the new one.
        self.assertIn(original.split("%changelog\n", 1)[1], entry)

    def test_long_lines_are_wrapped(self):
        _, spec = self.bumped()
        entry = spec.split("%changelog\n", 1)[1].split("\n\n", 1)[0]
        self.assertTrue(all(len(line) <= 72 for line in entry.splitlines()[1:]))

    @unittest.skipUnless(shutil.which("rpmspec"), "rpm-build not installed")
    def test_rpm_reads_the_bumped_spec(self):
        _, spec = self.bumped()
        with tempfile.NamedTemporaryFile("w", suffix=".spec") as fh:
            fh.write(spec)
            fh.flush()
            out = subprocess.run(
                ["rpmspec", "-q", "--srpm", "--qf",
                 "%{version}-%{release}\\n", fh.name],
                capture_output=True, text=True)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertTrue(out.stdout.startswith("9.8.7-1"))


class Notes(unittest.TestCase):
    def test_the_zip_bundle_is_offered_to_other_distributions(self):
        files = {"quickview-0.1.3-1.fc45.x86_64.rpm": "a" * 64,
                 "quickview-0.1.3-1.fc45.src.rpm": "b" * 64,
                 "quickview-0.1.3.zip": "c" * 64}
        notes = release.release_notes("0.1.3", "0.1.2", "- x\n", files, FPR)
        self.assertIn("download `quickview-0.1.3.zip`, unzip it, and run "
                      "`./install.py` in the `quickview-0.1.3` folder", notes)
        self.assertIn("| `quickview-0.1.3.zip` | `" + "c" * 64 + "` |", notes)

    def test_without_a_bundle_the_notes_say_to_clone(self):
        self.assertIn("clone the repository and run `./install.py`.", self.notes())

    def notes(self):
        files = {"quickview-0.1.3-1.fc45.x86_64.rpm": "a" * 64,
                 "quickview-0.1.3-1.fc45.src.rpm": "b" * 64}
        section = release.unreleased_section(CHANGELOG)
        return release.release_notes("0.1.3", "0.1.2", section, files, FPR)

    def test_what_a_user_needs_is_there(self):
        notes = self.notes()
        for expected in (
                "sudo dnf copr enable nivaca/quickview",
                "sudo rpm --import RPM-GPG-KEY-quickview",
                "sudo dnf install ./quickview-0.1.3-1.fc45.x86_64.rpm",
                "rpmbuild --rebuild quickview-0.1.3-1.fc45.src.rpm",
                "| `quickview-0.1.3-1.fc45.x86_64.rpm` | `" + "a" * 64 + "` |",
                "/releases/tag/v0.1.2",
                "/blob/v0.1.3/CHANGELOG.md",
                "**A new thing.**",
                "QuickView is by Nicolas Vaughan (forked from the QuickView "
                "app by Mustapha Alioglou)."):
            self.assertIn(expected, notes)

    def test_the_fingerprint_is_written_as_gpg_writes_it(self):
        self.assertEqual(release.spaced_fingerprint(FPR),
                         "8187 0643 CA22 1AF9 0C30  554E BE68 32CD 3599 4948")
        self.assertIn(release.spaced_fingerprint(FPR), self.notes())

    def test_how_to_check_a_download_is_said(self):
        files = {"quickview-0.1.3-1.fc45.x86_64.rpm": "a" * 64,
                 "quickview-0.1.3-1.fc45.src.rpm": "b" * 64,
                 "quickview-0.1.3.zip": "c" * 64}
        notes = release.release_notes("0.1.3", "0.1.2", "- x\n", files, FPR)
        for expected in (
                "gpg --import RPM-GPG-KEY-quickview",
                "gpg --verify quickview-0.1.3.zip.asc quickview-0.1.3.zip",
                "gpg --verify SHA256SUMS.asc SHA256SUMS && "
                "sha256sum -c --ignore-missing SHA256SUMS",
                "the tag `v0.1.3`"):
            self.assertIn(expected, notes)

    def test_no_ai_credit(self):
        notes = self.notes().lower()
        for word in ("claude", "anthropic"):
            self.assertNotIn(word, notes)


class Signing(unittest.TestCase):
    PATHS = ["/x/build/rpm/RPMS/x86_64/quickview-0.1.3-1.fc45.x86_64.rpm",
             "/x/build/rpm/SRPMS/quickview-0.1.3-1.fc45.src.rpm",
             "/x/build/release/quickview-0.1.3.zip"]

    def test_only_the_rpms_are_kept_here(self):
        # Las sumas y lo que se publica, salvo los RPM, van en build/release/;
        # al final se borra eso y build/zenodo/, nunca build/rpm/ ni dist/.
        out = os.path.join(release.ROOT, "build", "release")
        self.assertEqual(os.path.dirname(release.SUMS), out)
        self.assertIn(out, release.CLEANED)
        self.assertIn(os.path.join(release.ROOT, "build", "zenodo"), release.CLEANED)
        for kept in ("dist", os.path.join("build", "rpm")):
            self.assertNotIn(os.path.join(release.ROOT, kept), release.CLEANED)

    def test_dist_keeps_the_newest_zip(self):
        """dist/ keeps the newest zip; the RPM stays, old source tarballs go."""
        with tempfile.TemporaryDirectory() as tmp:
            for made, _ in release.kept("0.2.0", tmp):
                os.makedirs(os.path.dirname(made), exist_ok=True)
                with open(made, "w") as fh:
                    fh.write("new")
            dist = os.path.join(tmp, "dist")
            os.mkdir(dist)
            # (el código fuente de un depósito de antes también se borra)
            for name in ("quickview-0.1.0.zip", "quickview-0.1.0-source.tar.gz",
                         "quickview-0.0.9-source.tar.gz", "quickview-0.1.0-1.fc45.x86_64.rpm",
                         "notes.txt"):
                with open(os.path.join(dist, name), "w") as fh:
                    fh.write("old")
            with unittest.mock.patch.object(release, "say"):
                release.keep_in_dist("0.2.0", tmp)
            self.assertEqual(sorted(os.listdir(dist)), [
                "notes.txt", "quickview-0.1.0-1.fc45.x86_64.rpm", "quickview-0.2.0.zip"])

    def test_the_zenodo_source_is_not_kept(self):
        # Solo el zip: el del depósito de Zenodo tiene los mismos archivos
        self.assertEqual([os.path.basename(made) for made, _ in release.kept("0.2.0", "/x")],
                         ["quickview-0.2.0.zip"])

    def test_dist_copy_needs_the_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(release.ReleaseError):
                release.keep_in_dist("0.2.0", tmp)

    def test_every_file_goes_with_its_signature_the_sums_and_the_key(self):
        files = release.published(self.PATHS)
        for path in self.PATHS:
            self.assertIn(path, files)
            self.assertIn(path + ".asc", files)
        self.assertIn(release.SUMS, files)
        self.assertIn(release.SUMS + ".asc", files)
        self.assertEqual(files[-1], release.KEY_FILE)
        # GitHub guarda los archivos por su nombre: ninguno
        # puede repetirse.
        names = [os.path.basename(f) for f in files]
        self.assertEqual(len(names), len(set(names)))

    def test_the_files_are_signed_with_the_published_key(self):
        cmd = release.sign_command(FPR, self.PATHS)
        self.assertTrue(cmd[1].endswith("sign_release.py"))
        self.assertEqual(cmd[cmd.index("--key") + 1], FPR)
        self.assertEqual(cmd[cmd.index("--public") + 1], release.KEY_FILE)
        self.assertEqual(cmd[-3:], self.PATHS)

    def test_the_tag_is_signed_and_checked(self):
        make, check = release.tag_commands(FPR, "0.1.3")
        # El correo de quien etiqueta es el de la clave (GitHub la verifica así)
        self.assertEqual(make[:3], ["git", "-c", "user.email=nivaca@fastmail.com"])
        self.assertEqual(make[3:7], ["tag", "--sign", "--local-user", FPR])
        self.assertEqual(make[-1], "v0.1.3")
        self.assertEqual(check, ["git", "tag", "--verify", "v0.1.3"])


class CleanTree(unittest.TestCase):
    """Packages are made from the tag: the tree is checked around the build."""

    def fake_git(self, status="", head="abc", tag="abc"):
        def run(cmd, capture=False, check=True, env=None):
            if cmd[:2] == ["git", "status"]:
                return status
            if cmd[:3] == ["git", "rev-parse", "HEAD"]:
                return head
            if cmd[:2] == ["git", "rev-parse"]:
                return tag
            raise AssertionError(cmd)
        return unittest.mock.patch.object(release, "run", run)

    def test_a_clean_tree_at_the_tag_passes(self):
        with self.fake_git():
            release.require_clean("9.9.9", "before")

    def test_a_file_written_meanwhile_stops_the_release(self):
        with self.fake_git(status="?? notes (conflicted copy).md"):
            with self.assertRaisesRegex(release.ReleaseError, "tree changed"):
                release.require_clean("9.9.9", "after")

    def test_another_commit_stops_the_release(self):
        with self.fake_git(head="def"):
            with self.assertRaisesRegex(release.ReleaseError, "HEAD is not"):
                release.require_clean("9.9.9", "before")

    def test_build_checks_before_and_after(self):
        calls = []
        def run(cmd, capture=False, check=True, env=None):
            calls.append(cmd[0] if cmd[0] != "git" else " ".join(cmd[:2]))
            if cmd[:2] == ["git", "status"]:
                return ""
            if cmd[:2] == ["git", "rev-parse"]:
                return "abc"
            raise release.ReleaseError("stop here")  # build-rpm.sh
        with unittest.mock.patch.object(release, "run", run), \
                unittest.mock.patch.object(release, "say", lambda *_: None):
            with self.assertRaises(release.ReleaseError):
                release.build("FPR", "9.9.9")
        self.assertEqual(calls[:3], ["git status", "git rev-parse", "git rev-parse"])
        self.assertTrue(calls[3].endswith("build-rpm.sh"))


class Download(unittest.TestCase):
    """The check of what GitHub serves, after publishing."""

    def test_rpmkeys_must_say_signatures_ok(self):
        self.assertTrue(release.rpm_signed("/x/a.rpm: digests signatures OK\n"))
        self.assertFalse(release.rpm_signed("/x/a.rpm: digests OK\n"))
        self.assertFalse(release.rpm_signed(""))
        self.assertFalse(release.rpm_signed(
            "/x/a.rpm: digests SIGNATURES NOT OK\n"))

    def published_pair(self, key=b"KEY", sums=b"SUMS"):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        here, dl = os.path.join(tmp.name, "here"), os.path.join(tmp.name, "dl")
        os.makedirs(here), os.makedirs(dl)
        for folder, k, s in ((here, b"KEY", b"SUMS"), (dl, key, sums)):
            with open(os.path.join(folder, "RPM-GPG-KEY-quickview"), "wb") as fh:
                fh.write(k)
            with open(os.path.join(folder, "SHA256SUMS"), "wb") as fh:
                fh.write(s)
        patches = [unittest.mock.patch.object(release, "KEY_FILE",
                                              os.path.join(here, "RPM-GPG-KEY-quickview")),
                   unittest.mock.patch.object(release, "SUMS",
                                              os.path.join(here, "SHA256SUMS")),
                   unittest.mock.patch.object(release, "say", lambda *_: None)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        return dl

    def test_the_same_key_and_sums_pass(self):
        release.check_published_copies(self.published_pair())

    def test_another_key_is_refused(self):
        with self.assertRaisesRegex(release.ReleaseError, "RPM-GPG-KEY"):
            release.check_published_copies(self.published_pair(key=b"OTHER"))

    def test_other_sums_are_refused(self):
        with self.assertRaisesRegex(release.ReleaseError, "SHA256SUMS"):
            release.check_published_copies(self.published_pair(sums=b"OTHER"))


class Pinned(unittest.TestCase):
    """What the release and CI run from outside is at a fixed version."""

    def test_release_runs_a_pinned_ruff(self):
        import re
        self.assertRegex(release.RUFF, r"^ruff@\d+\.\d+\.\d+$")
        with open(release.__file__, encoding="utf-8") as fh:
            source = fh.read()
        self.assertFalse(re.search(r'"uvx", "ruff"', source))

    def test_ci_reads_only_and_pins_its_actions(self):
        import re
        with open(os.path.join(ROOT, ".github", "workflows", "tests.yml"),
                  encoding="utf-8") as fh:
            ci = fh.read()
        self.assertRegex(ci, r"(?m)^permissions:\n  contents: read$")
        uses = re.findall(r"uses: (\S+)", ci)
        self.assertTrue(uses)
        for action in uses:
            self.assertRegex(action, r"@[0-9a-f]{40}$", action)
        self.assertIn("PySide6==", ci)
        self.assertIn("Pygments==", ci)
        self.assertIn("ruff==", ci)


class Versions(unittest.TestCase):
    def test_version_py_matches_the_spec(self):
        import version
        with open(release.SPEC, encoding="utf-8") as fh:
            spec = fh.read()
        self.assertRegex(spec, rf"(?m)^Version:\s+{re.escape(version.VERSION)}$")

    def test_a_release_bumps_version_py(self):
        with open(release.VERSION_FILE, encoding="utf-8") as fh:
            original = fh.read()
        bumped = release.bump_version_file(original, "9.8.7")
        self.assertIn('VERSION = "9.8.7"\n', bumped)
        self.assertEqual(len(bumped.splitlines()), len(original.splitlines()))
        with self.assertRaises(release.ReleaseError):
            release.bump_version_file("nothing here", "9.8.7")

    def test_versions_compare_as_numbers(self):
        self.assertGreater(release.version_tuple("0.1.10"),
                           release.version_tuple("0.1.9"))

    def test_a_malformed_version_is_refused(self):
        for bad in ("v0.1.3", "0.1.x", "1", ""):
            with self.subTest(bad=bad):
                with self.assertRaises(release.ReleaseError):
                    release.version_tuple(bad)


if __name__ == "__main__":
    unittest.main()
