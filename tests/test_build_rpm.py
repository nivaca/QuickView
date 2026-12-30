# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""packaging/build-rpm.sh's options, short of building anything.

Every case here stops in the checks before the build — so they run in a
second, need no rpm-sign, and never touch build/ or the user's keys: gpg
looks in an empty, temporary GNUPGHOME.
"""

import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "packaging", "build-rpm.sh")


@unittest.skipUnless(shutil.which("rpmbuild") and shutil.which("rpmspec"),
                     "rpm-build not installed")
class Options(unittest.TestCase):
    def run_script(self, *args, **env):
        gnupg = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, gnupg, True)
        os.chmod(gnupg, 0o700)
        full_env = dict(os.environ, GNUPGHOME=gnupg, **env)
        result = subprocess.run([SCRIPT, *args], env=full_env, timeout=60,
                                capture_output=True, text=True)
        return result.returncode, result.stdout + result.stderr

    def test_help_is_the_comment_block(self):
        code, out = self.run_script("--help")
        self.assertEqual(code, 0)
        self.assertIn("--sign[=KEY]", out)
        self.assertNotIn("set -euo", out)
        self.assertNotIn("GNU General Public License", out)

    def test_an_unknown_option_is_refused(self):
        code, out = self.run_script("--signn")
        self.assertEqual(code, 1)
        self.assertIn("unknown option --signn", out)

    def test_an_empty_key_name_is_refused(self):
        code, out = self.run_script("--sign=")
        self.assertEqual(code, 1)
        self.assertIn("--sign= needs a key", out)

    def test_a_missing_rpmsign_is_named_before_building(self):
        code, out = self.run_script("--sign", RPMSIGN="no-such-rpmsign-qv")
        self.assertEqual(code, 1)
        self.assertIn("dnf install rpm-sign", out)

    def test_no_key_says_how_to_make_one(self):
        # An rpmsign that exists, so the key check is what fails; it would
        # never run, as nothing gets that far. A plain --sign asks for the
        # project's key, which the empty test keyring does not hold.
        code, out = self.run_script("--sign", RPMSIGN="/bin/true")
        self.assertEqual(code, 1)
        self.assertIn("no secret key matching "
                      "81870643CA221AF90C30554EBE6832CD35994948", out)
        self.assertIn("gpg --quick-generate-key", out)

    def test_signing_key_names_another_key(self):
        code, out = self.run_script("--sign", RPMSIGN="/bin/true",
                                    SIGNING_KEY="nobody@example.invalid")
        self.assertEqual(code, 1)
        self.assertIn("no secret key matching nobody@example.invalid", out)

    def test_an_unknown_key_is_named(self):
        code, out = self.run_script("--sign=nobody@example.invalid",
                                    RPMSIGN="/bin/true")
        self.assertEqual(code, 1)
        self.assertIn("no secret key matching nobody@example.invalid", out)


@unittest.skipUnless(shutil.which("rpmbuild") and shutil.which("rpmspec"),
                     "rpm-build not installed")
class Files(unittest.TestCase):
    """What goes into the packages, in a checkout of its own."""

    def test_a_symbolic_link_stops_the_build(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = os.path.join(tmp, "repo")
            os.makedirs(os.path.join(repo, "packaging"))
            for name in ("build-rpm.sh", "quickview.spec"):
                shutil.copy2(os.path.join(ROOT, "packaging", name),
                             os.path.join(repo, "packaging", name))
            secret = os.path.join(tmp, "outside.txt")
            with open(secret, "w") as fh:
                fh.write("not the project's\n")
            os.symlink(secret, os.path.join(repo, "notes.txt"))
            git = ["git", "-C", repo, "-c", "user.name=t", "-c", "user.email=t@t"]
            subprocess.run([*git, "init", "-q"], check=True)
            subprocess.run([*git, "add", "-A"], check=True)
            subprocess.run([*git, "commit", "-qm", "x"], check=True)
            result = subprocess.run(
                [os.path.join(repo, "packaging", "build-rpm.sh")],
                capture_output=True, text=True, timeout=60)
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("notes.txt is a symbolic link", result.stderr)
            # Stopped before anything was built.
            self.assertFalse(os.path.exists(os.path.join(repo, "build")))


@unittest.skipUnless(shutil.which("rpmspec"), "rpm-build not installed")
@unittest.skipUnless(os.path.isdir("/run/systemd/system"), "no systemd here")
class Scriptlets(unittest.TestCase):
    """An upgrade marks the user units to restart, but not a masked one."""

    def section(self, name):
        text = subprocess.run(["rpmspec", "-P", os.path.join(ROOT, "packaging",
                                                         "quickview.spec")],
                              capture_output=True, text=True, check=True).stdout
        import re
        start = text.index(f"\n%{name}\n") + len(name) + 2
        # The next section; a macro rpm left unexpanded (no systemd
        # macros, as on Ubuntu) also starts with "%" but ends nothing.
        end = re.compile(r"\n%(pre|post|preun|postun|files|changelog)\n").search(
            text, start).start()
        return text[start:end]

    def run_section(self, name):
        with tempfile.TemporaryDirectory() as tmp:
            log = os.path.join(tmp, "calls")
            fake = os.path.join(tmp, "systemctl")
            with open(fake, "w") as fh:
                fh.write(f"""#!/bin/sh
echo "$*" >> {log}
case "$*" in
    "list-units user@* --legend=no") echo "  user@1000.service loaded active running User Manager for UID 1000" ;;
    *is-enabled\ quickview-dolphin-watch.service) echo masked; exit 1 ;;
    *is-enabled*) echo enabled ;;
    *set-property\ quickview-dolphin-watch.service*) echo "Unit is masked." >&2; exit 1 ;;
esac
""")
            os.chmod(fake, 0o755)
            done = subprocess.run(["sh", "-c", self.section(name), "sh", "2"],
                                  env={"PATH": f"{tmp}:/usr/bin:/bin"},
                                  capture_output=True, text=True)
            calls = []
            if os.path.exists(log):
                with open(log) as fh:
                    calls = fh.read().splitlines()
        return done, calls

    def test_postun_skips_a_masked_watch(self):
        done, calls = self.run_section("postun")
        self.assertEqual((done.returncode, done.stdout, done.stderr), (0, "", ""))
        marked = [c for c in calls if "set-property" in c]
        self.assertEqual(marked, ["--user -M 1000@ set-property quickview.service "
                                  "Markers=+needs-restart"])

    def test_post_skips_it_too(self):
        done, calls = self.run_section("post")
        # (Where the systemd macros are missing, their literal line fails.)
        self.assertNotIn("masked", done.stdout + done.stderr)
        marked = [c for c in calls if "set-property" in c]
        self.assertEqual(marked, ["--user -M 1000@ set-property quickview.service "
                                  "Markers=+needs-restart"])


if __name__ == "__main__":
    unittest.main()
