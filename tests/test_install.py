# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""install.py y uninstall.py: los archivos que escriben en la carpeta
personal y los que borran, las unidades con la ruta de la carpeta, la
configuración, que la instalación nunca toca, y las opciones.

Todo ocurre en carpetas temporales: una carpeta personal y una copia de las
plantillas que hace de carpeta del código. Ningún comando corre de verdad
(run y Popen se reemplazan por uno que anota lo que se le pide), así que
nada de esto toca systemd, el demonio ni la sesión.
"""

import contextlib
import io
import os
import shutil
import subprocess
import stat
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import install
import uninstall

ROOT = Path(__file__).resolve().parent.parent
# lo que la instalación lee de la carpeta del código
TEMPLATES = ("quickview-servicemenu.desktop", "quickview-settings.desktop",
             "packaging/quickview.socket.in", "packaging/quickview.service.in",
             "packaging/quickview-dolphin-watch.service.in", "bin/quickview",
             "dolphin_shortcut.py")


class Work(unittest.TestCase):
    """Una carpeta personal y una carpeta del código, las dos de mentira."""

    def setUp(self):
        top = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, top, True)
        self.home = top / "home"
        self.home.mkdir()
        # (a path with characters that mean something to sed and systemd)
        self.dir = top / "Quick|View & 100%"
        for name in TEMPLATES:
            (self.dir / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(ROOT / name, self.dir / name)
        self.runtime = top / "run"
        self.runtime.mkdir()
        self.calls = []

        env = {"HOME": str(self.home), "XDG_RUNTIME_DIR": str(self.runtime)}
        for name in ("XDG_CONFIG_HOME", "XDG_CACHE_HOME", "XDG_DATA_HOME"):
            env[name] = ""
        patches = contextlib.ExitStack()
        self.addCleanup(patches.close)
        patches.enter_context(mock.patch.dict(os.environ, env))
        patches.enter_context(mock.patch.object(install, "DIR", str(self.dir)))
        patches.enter_context(mock.patch.object(install, "HERE", self.dir))
        patches.enter_context(mock.patch.object(install, "PY", f"{self.dir}/.venv/bin/python"))
        # nothing really runs: every command is only written down
        patches.enter_context(mock.patch.object(install, "run", self.fake_run))
        patches.enter_context(mock.patch.object(install.subprocess, "Popen", self.fake_popen))
        self.out = io.StringIO()
        patches.enter_context(contextlib.redirect_stdout(self.out))
        patches.enter_context(contextlib.redirect_stderr(self.out))
        self.files = install.paths(self.home)

    def fake_run(self, cmd, **kw):
        self.calls.append(list(cmd))
        return 0

    def fake_popen(self, cmd, **kw):
        self.calls.append(["Popen", *cmd])

    def with_systemd(self, present=True):
        """shutil.which, con o sin systemctl (lo demás, como en el sistema)."""
        real = shutil.which

        def which(name, *a, **kw):
            if name == "systemctl":
                return "/usr/bin/systemctl" if present else None
            return real(name, *a, **kw)
        return mock.patch.object(install.shutil, "which", which)

    def install_files(self, systemd=True):
        """install(), salvo las dependencias (bwrap, el venv, PySide6, rustc)."""
        steps = ("check_bwrap", "ensure_venv", "system_site_packages", "pygments",
                 "build_client")
        with contextlib.ExitStack() as stack:
            for step in steps:
                stack.enter_context(mock.patch.object(install, step, lambda *a: None))
            stack.enter_context(mock.patch.object(install, "pyside6", lambda *a: None))
            stack.enter_context(self.with_systemd(systemd))
            install.install()


class Files(Work):
    def test_what_the_install_writes(self):
        self.install_files()
        for key in ("menu", "settings", "launcher", "socket", "service", "watch"):
            self.assertTrue(self.files[key].exists(), key)
        self.assertFalse(self.files["autostart"].exists())
        # the service menu, with the folder, executable for KDE
        menu = self.files["menu"].read_text()
        self.assertIn(f'Exec="{self.dir}/bin/quickview" %U', menu)
        self.assertNotIn("@DIR@", menu)
        self.assertTrue(self.files["menu"].stat().st_mode & stat.S_IXUSR)
        self.assertIn(f'Exec="{self.dir}/bin/quickview" --settings',
                      self.files["settings"].read_text())
        # el lanzador es un enlace a bin/quickview de la carpeta
        self.assertEqual(os.readlink(self.files["launcher"]), f"{self.dir}/bin/quickview")

    def test_units_carry_the_folder_with_percent_doubled(self):
        self.install_files()
        unit_dir = str(self.dir).replace("%", "%%")
        socket = self.files["socket"].read_text()
        self.assertIn(f'ExecStartPost=-"{unit_dir}/.venv/bin/python" '
                      f'"{unit_dir}/dolphin_shortcut.py"', socket)
        self.assertIn(f'ExecStart="{unit_dir}/bin/quickview" --daemon',
                      self.files["service"].read_text())
        self.assertIn(f'"{unit_dir}/dolphin_watch.py"', self.files["watch"].read_text())
        for key in ("socket", "service", "watch"):
            self.assertNotRegex(self.files[key].read_text(), r"^[^#]*@[A-Z]+@")

    def test_systemd_commands_in_order(self):
        self.install_files()
        systemctl = [c[1:] for c in self.calls if c[0] == "systemctl"]
        self.assertEqual(systemctl, [
            ["--user", "disable", "--now", "quickview.service"],
            ["--user", "daemon-reload"],
            ["--user", "enable", "quickview.socket"],
            ["--user", "restart", "quickview.socket"],
            ["--user", "enable", "quickview-dolphin-watch.service"],
            ["--user", "restart", "quickview-dolphin-watch.service"]])
        # the old daemon of this folder is stopped, and its stale socket goes
        # "|" escaped: unescaped, it would be an alternation for pkill.
        esc = str(self.dir).replace("|", "\\|")
        self.assertIn(["pkill", "-f", f"^{esc}/\\.venv/bin/python {esc}/quickview\\.py"],
                      self.calls)
        # Espacio en Dolphin, al final, con el Python del venv
        self.assertEqual(self.calls[-1], [f"{self.dir}/.venv/bin/python",
                                          f"{self.dir}/dolphin_shortcut.py"])

    def test_stale_socket_and_autostart_go(self):
        socket = self.runtime / f"quickview-{os.getuid()}"
        socket.touch()
        self.files["autostart"].parent.mkdir(parents=True)
        self.files["autostart"].write_text("old\n")
        self.install_files()
        self.assertFalse(socket.exists())
        self.assertFalse(self.files["autostart"].exists())

    def test_without_systemd_autostart(self):
        self.install_files(systemd=False)
        entry = self.files["autostart"].read_text()
        self.assertIn(f'Exec="{self.dir}/bin/quickview" --daemon', entry)
        self.assertFalse(self.files["socket"].exists())
        self.assertIn(["Popen", "setsid", f"{self.dir}/bin/quickview", "--daemon"], self.calls)
        self.assertFalse(any(c[0] == "systemctl" for c in self.calls))

    def test_old_symlinked_menu_leaves_the_template_alone(self):
        # una instalación vieja enlazaba el menú a la plantilla de la carpeta
        template = self.dir / "quickview-servicemenu.desktop"
        before = template.read_bytes()
        self.files["menu"].parent.mkdir(parents=True)
        self.files["menu"].symlink_to(template)
        self.install_files()
        self.assertFalse(self.files["menu"].is_symlink())
        self.assertEqual(template.read_bytes(), before)

    def test_settings_never_touched(self):
        conf = self.home / ".config" / "quickview" / "quickview.conf"
        conf.parent.mkdir(parents=True)
        conf.write_text("[preview]\nshow_comments = false\n")
        self.install_files()
        self.install_files()
        self.assertEqual(conf.read_text(), "[preview]\nshow_comments = false\n")
        self.assertEqual(sorted(p.name for p in conf.parent.iterdir()), ["quickview.conf"])


class MaskedWatch(Work):
    """A watch masked by hand stays masked, through install and uninstall."""

    def mask(self):
        self.files["watch"].parent.mkdir(parents=True, exist_ok=True)
        self.files["watch"].symlink_to("/dev/null")

    def test_install_leaves_it_and_goes_on(self):
        self.mask()
        self.install_files()
        # Nada se escribió a través del enlace, y no se intentó activarla.
        self.assertEqual(os.readlink(self.files["watch"]), "/dev/null")
        systemctl = [c[1:] for c in self.calls if c[0] == "systemctl"]
        self.assertNotIn(["--user", "enable", "quickview-dolphin-watch.service"], systemctl)
        self.assertNotIn(["--user", "restart", "quickview-dolphin-watch.service"], systemctl)
        self.assertIn("quickview-dolphin-watch.service is masked", self.out.getvalue())
        # the rest of the install still ran
        self.assertIn(["--user", "restart", "quickview.socket"], systemctl)
        self.assertTrue(self.files["socket"].exists())

    def test_uninstall_keeps_the_mask(self):
        self.mask()
        self.install_files()
        with self.with_systemd():
            uninstall.main([])
        self.assertEqual(os.readlink(self.files["watch"]), "/dev/null")
        self.assertFalse(self.files["socket"].exists())

    def test_a_link_elsewhere_is_not_a_mask(self):
        self.assertFalse(install.masked(self.home / "nothing"))
        other = self.home / "unit"
        other.symlink_to(self.home / "target")
        self.assertFalse(install.masked(other))


class Uninstall(Work):
    def setUp(self):
        super().setUp()
        self.install_files()
        self.calls.clear()
        self.conf = self.home / ".config" / "quickview"
        self.conf.mkdir(parents=True)
        (self.conf / "quickview.conf").write_text("[preview]\n")
        for sub in (".cache/quickview", ".local/share/quickview"):
            (self.home / sub).mkdir(parents=True)
            (self.home / sub / "x").write_text("x")
        (self.dir / ".venv").mkdir()
        (self.dir / "bin" / "quickview-client").write_text("client")

    def uninstall(self, *args):
        with self.with_systemd():
            uninstall.main(list(args))

    def test_removes_what_was_written_keeps_settings(self):
        self.uninstall()
        for key, path in self.files.items():
            self.assertFalse(os.path.lexists(path), key)
        self.assertFalse((self.home / ".cache" / "quickview").exists())
        self.assertFalse((self.home / ".local" / "share" / "quickview").exists())
        self.assertFalse((self.dir / "bin" / "quickview-client").exists())
        # la configuración y el venv se quedan
        self.assertTrue((self.conf / "quickview.conf").exists())
        self.assertTrue((self.dir / ".venv").exists())
        self.assertIn("uninstall.py --purge", self.out.getvalue())
        # Space goes back to Dolphin first, then the units are disabled
        self.assertEqual(self.calls[0], ["python3", f"{self.dir}/dolphin_shortcut.py", "--remove"])
        for unit in install.UNITS:
            self.assertIn(["systemctl", "--user", "disable", "--now", unit], self.calls)

    def test_purge(self):
        self.uninstall("--purge")
        self.assertFalse(self.conf.exists())
        self.assertFalse((self.dir / ".venv").exists())
        # la carpeta del código sigue ahí
        self.assertTrue((self.dir / "dolphin_shortcut.py").exists())

    def test_purge_a_linked_config_keeps_the_other_side(self):
        # p. ej. una configuración en Dropbox: se quita el enlace, no la carpeta
        real = self.home / "synced"
        shutil.move(self.conf, real)
        self.conf.symlink_to(real)
        self.uninstall("--purge")
        self.assertFalse(os.path.lexists(self.conf))
        self.assertTrue((real / "quickview.conf").exists())

    def test_a_launcher_that_is_not_ours_stays(self):
        self.files["launcher"].unlink()
        self.files["launcher"].write_text("#!/bin/sh\n")
        self.uninstall()
        self.assertTrue(self.files["launcher"].exists())
        self.assertIn("alone", self.out.getvalue())

    def test_twice_is_harmless(self):
        self.uninstall()
        self.uninstall()
        self.assertTrue((self.conf / "quickview.conf").exists())


class Pieces(Work):
    def test_fill_first_per_line_or_every(self):
        text = "@A@ @A@\n@A@\n"
        self.assertEqual(install.fill(text, [("@A@", "x")]), "x @A@\nx\n")
        self.assertEqual(install.fill(text, [("@A@", "x")], every=True), "x x\nx\n")

    def test_old_venv_gets_system_site_packages(self):
        cfg = self.dir / ".venv" / "pyvenv.cfg"
        cfg.parent.mkdir()
        cfg.write_text("home = /usr/bin\nInclude-System-Site-Packages = False\nversion = 3.15\n")
        install.system_site_packages()
        self.assertEqual(cfg.read_text(), "home = /usr/bin\ninclude-system-site-packages = true\n"
                                          "version = 3.15\n")

    def test_reachable_in_jail(self):
        self.assertTrue(install.reachable_in_jail("/usr/lib/python3.15/site-packages/PySide6"))
        self.assertTrue(install.reachable_in_jail(f"{self.dir}/.venv/lib/PySide6"))
        self.assertFalse(install.reachable_in_jail(f"{self.home}/.local/lib/PySide6"))
        self.assertFalse(install.reachable_in_jail(""))


class Options(unittest.TestCase):
    def refused(self, main, *args):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as caught:
            main(list(args))
        self.assertEqual(caught.exception.code, 2)

    def test_purge_needs_uninstall(self):
        self.refused(install.main, "--purge")

    def test_pip_qt_is_not_for_uninstalling(self):
        self.refused(install.main, "--uninstall", "--pip-qt")

    def test_unknown_options(self):
        self.refused(install.main, "--pipqt")
        self.refused(uninstall.main, "--pip-qt")


class KillPattern(unittest.TestCase):
    """pkill -f gets the checkout's folder as a literal, not a regex."""

    def grep(self, pattern, line):
        return subprocess.run(["grep", "-qE", pattern], input=line,
                              text=True).returncode == 0

    def test_dots_and_pluses_are_literal(self):
        folder = "/home/u/a.b+c (x)"
        with mock.patch.object(install, "DIR", folder):
            pattern = install.kill_pattern()
        ours = f"{folder}/.venv/bin/python {folder}/quickview.py --daemon"
        self.assertTrue(self.grep(pattern, ours))
        other = "/home/u/aXbbc (x)/.venv/bin/python /home/u/aXbbc (x)/quickview.py"
        self.assertFalse(self.grep(pattern, other))
        self.assertFalse(self.grep(pattern, ours.replace(".venv", "Xvenv")))


if __name__ == "__main__":
    unittest.main()
