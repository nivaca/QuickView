#!/usr/bin/env python3
# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Instala QuickView para el usuario actual, desde esta carpeta (o, con
--uninstall, lo quita):

    ./install.py [--pip-qt]
    ./install.py --uninstall [--purge]      (lo mismo que ./uninstall.py [--purge])

Revisa que esté bubblewrap, crea el virtualenv en .venv (con
--system-site-packages, para usar el PySide6 y el Pygments del sistema si
sirven), compila el cliente rápido si hay rustc, y escribe en la carpeta
personal el menú de servicio de Dolphin, la entrada de la ventana de
configuración, el lanzador en ~/.local/bin y las unidades de systemd del
demonio (o, sin systemd, la entrada de autoarranque de XDG). Al final
configura Espacio en Dolphin (dolphin_shortcut.py).

--pip-qt instala un PySide6 propio dentro de .venv (~650 MB) aunque el
sistema tenga uno.

La desinstalación deshace todo eso y borra la caché y los registros; la
configuración (~/.config/quickview) se queda, salvo con --purge, que borra
también .venv. La carpeta del código nunca se toca.

Reemplaza a install.sh y uninstall.sh: mismas opciones, mismos archivos.
"""

import argparse
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

if sys.version_info < (3, 15):
    sys.exit("quickview: Python 3.15 or newer is required.")

# la carpeta tal como se llamó, sin resolver enlaces (como `pwd` en el shell)
HERE = Path(os.path.abspath(os.path.dirname(__file__)))
DIR = str(HERE)
# el Python del virtualenv, que es el que corre QuickView
PY = f"{DIR}/.venv/bin/python"

# English, for --help
INSTALL_HELP = ("Install QuickView for the current user: dependencies, the Dolphin "
                "service menu, a launcher on PATH and the background daemon.")
UNINSTALL_HELP = ("Remove the daemon, the Dolphin service menu, the launcher on PATH, "
                  "and the preview cache and logs. Your settings stay unless --purge "
                  "is given.")
PIP_QT_HELP = ("install a private PySide6 into .venv (~650 MB) instead of using "
               "the system one")
PURGE_HELP = ("also delete ~/.config/quickview (your settings) and the project's "
              ".venv, which is the ~400 MB PySide6 install")

BWRAP_MISSING = """\
quickview: bubblewrap (bwrap) is required but was not found.

Every file format is parsed inside a bubblewrap jail; without it
QuickView will refuse to decode anything. Install it, then re-run:

  Arch          sudo pacman -S bubblewrap
  Debian/Ubuntu sudo apt install bubblewrap
  Fedora        sudo dnf install bubblewrap
  openSUSE      sudo zypper install bubblewrap"""

# The four Qt modules the daemon needs before it can draw anything. 6.4 is
# where the QtPdf bindings landed, which render_pdf() needs.
QT_PROBE = """\
import sys
from PySide6 import __version__ as v
if tuple(int(p) for p in v.split(".")[:2]) < (6, 4):
    sys.exit(1)
import PySide6.QtCore, PySide6.QtGui, PySide6.QtWidgets, PySide6.QtNetwork
"""

# los módulos que se importan tarde: cada uno es un tipo de archivo, no la app
LAZY_MODULES = (
    ("PySide6.QtPdf", "  QtPdf missing       → PDF, office and .ai previews disabled"),
    ("PySide6.QtWebEngineWidgets", "  QtWebEngine missing → HTML previews disabled"),
    ("PySide6.QtMultimedia", "  QtMultimedia missing → audio and video previews disabled"),
)

AUTOSTART = """\
[Desktop Entry]
Type=Application
Name=QuickView Daemon
Exec="{dir}/bin/quickview" --daemon
X-KDE-StartupNotify=false
NoDisplay=true
"""

UNITS = ("quickview.socket", "quickview.service", "quickview-dolphin-watch.service")


# ------------------------------------------------------------ utilidades

def env_dir(name: str, default: Path) -> Path:
    """Una variable XDG; vacía cuenta como no puesta, como ${X:-…} en el shell."""
    return Path(os.environ.get(name) or default)


def paths(home: Path | None = None) -> dict[str, Path]:
    """Los archivos que la instalación escribe en la carpeta personal."""
    home = home or Path.home()
    units = home / ".config" / "systemd" / "user"
    return {
        "menu": home / ".local/share/kio/servicemenus/quickview-servicemenu.desktop",
        "settings": home / ".local/share/applications/quickview-settings.desktop",
        "launcher": home / ".local/bin/quickview",
        "socket": units / "quickview.socket",
        "service": units / "quickview.service",
        "watch": units / "quickview-dolphin-watch.service",
        "autostart": home / ".config/autostart/quickview-daemon.desktop",
    }


def runtime_socket() -> Path:
    """El enchufe del demonio, que sobrevive a un demonio detenido."""
    # Lo mismo que ipc.runtime_dir: nunca /tmp, donde otro puede adelantarse.
    run = os.environ.get("XDG_RUNTIME_DIR", "")
    if not os.path.isabs(run):
        run = f"/run/user/{os.getuid()}"
    return Path(run) / f"quickview-{os.getuid()}"


def run(cmd: list[str], *, quiet_err: bool = False, quiet_out: bool = False,
        **kw) -> int:
    """Runs CMD and gives its exit status; 127 if it is not there."""
    if quiet_err:
        kw["stderr"] = subprocess.DEVNULL
    if quiet_out:
        kw["stdout"] = subprocess.DEVNULL
    try:
        return subprocess.run(cmd, check=False, **kw).returncode
    except OSError:
        return 127


def must(cmd: list[str], **kw) -> None:
    """Como `set -e`: si CMD falla, la instalación termina con su código."""
    code = run(cmd, **kw)
    if code:
        sys.exit(code)


def output(cmd: list[str], *, check: bool = True) -> str:
    """The output of CMD, without the trailing newlines, as $(…) gives it."""
    try:
        done = subprocess.run(cmd, check=False, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True)
    except OSError:
        if check:
            sys.exit(127)
        return ""
    if check and done.returncode:
        sys.exit(done.returncode)
    return done.stdout.rstrip("\n")


def remove(path: Path) -> None:
    """rm -rf: un enlace se quita sin tocar lo que hay del otro lado."""
    if path.is_symlink() or path.is_file():
        path.unlink()
    elif path.is_dir():
        shutil.rmtree(path)


def add_exec_bit(path: Path) -> None:
    """chmod +x, which leaves out the bits the umask masks."""
    mask = os.umask(0)
    os.umask(mask)
    path.chmod(path.stat().st_mode | (0o111 & ~mask))


def fill(text: str, pairs: list[tuple[str, str]], every: bool = False) -> str:
    """Pone los valores en una plantilla, línea por línea, como sed.

    Sin EVERY solo cambia la primera vez que aparece cada marca en una línea
    (s|…|…| sin g), que es lo que hacían las unidades de install.sh."""
    lines = text.splitlines(keepends=True)
    for i, line in enumerate(lines):
        for old, new in pairs:
            line = line.replace(old, new) if every else line.replace(old, new, 1)
        lines[i] = line
    return "".join(lines)


def unit_escape(path: str) -> str:
    """systemd lee % como especificador: en las unidades va doblado."""
    return path.replace("%", "%%")


# ----------------------------------------------------------- dependencias

def check_bwrap() -> None:
    # bubblewrap is not optional: every parser runs inside its jail, and
    # without it QuickView refuses to decode anything
    if not shutil.which("bwrap"):
        print(BWRAP_MISSING, file=sys.stderr)
        sys.exit(1)


def ensure_venv() -> None:
    """Crea .venv con el Python del sistema, o lo repara si perdió pyvenv.cfg."""
    repair = False
    # Un venv sin pyvenv.cfg (perdido al copiar o sincronizar la carpeta)
    # corre como el Python del sistema: los paquetes de .venv desaparecen y
    # pip apunta a /usr/local. Volver a correr venv encima lo repara.
    if os.access(PY, os.X_OK) and not Path(DIR, ".venv", "pyvenv.cfg").is_file():
        print("Repairing the virtualenv in .venv (its pyvenv.cfg is missing)...")
        repair = True
    if not os.access(PY, os.X_OK) or repair:
        # The system Python on purpose: Miniconda's Kerberos libraries
        # conflict with Qt's networking ones deep inside PySide6.
        sys_py = "/usr/bin/python3"
        if not os.access(sys_py, os.X_OK):
            sys_py = shutil.which("python3") or ""
        if not sys_py:
            print("quickview: no python3 found — install Python 3.15 or newer.",
                  file=sys.stderr)
            sys.exit(1)
        if run([sys_py, "-c", "import sys; sys.exit(sys.version_info < (3, 15))"]):
            print(f"quickview: Python 3.15 or newer is required ({sys_py} is older).",
                  file=sys.stderr)
            sys.exit(1)
        if not repair:
            print(f"Creating the virtualenv in .venv (using {sys_py})...")
        # --system-site-packages: un PySide6 de la distribución se ve desde
        # dentro, y .venv pasa de ~650 MB a unos KB. La jaula ve /usr (no
        # ~/.local), de ahí la prueba de reachable_in_jail() más abajo.
        must([sys_py, "-m", "venv", "--system-site-packages", f"{DIR}/.venv"])
    # todo lo que sigue instala en .venv: con un Python que no lo sea, pip
    # escribiría en el sistema (o fallaría allí)
    if run([PY, "-c", "import sys; sys.exit(sys.prefix == sys.base_prefix)"]):
        print(f"quickview: {DIR}/.venv is not a working virtualenv.", file=sys.stderr)
        print(f'  Remove it (rm -rf "{DIR}/.venv") and run install.py again.',
              file=sys.stderr)
        sys.exit(1)


def system_site_packages() -> None:
    """Turn on include-system-site-packages in a venv made without it."""
    # pyvenv.cfg se lee en cada arranque: basta con cambiar la línea, sin
    # rehacer nada, y lo ya instalado dentro sigue teniendo prioridad
    cfg = Path(DIR, ".venv", "pyvenv.cfg")
    try:
        text = cfg.read_text(encoding="utf-8")
    except OSError:
        return
    pattern = re.compile(r"^include-system-site-packages *= *false", re.I | re.M)
    if pattern.search(text):
        cfg.write_text(pattern.sub("include-system-site-packages = true", text),
                       encoding="utf-8")


def module_dir(module: str) -> str:
    """Dónde se resuelve MODULE en .venv; vacío si no está."""
    return output([PY, "-c", f"import os, {module} as m; print(os.path.dirname(m.__file__))"],
                  check=False)


def reachable_in_jail(path: str) -> bool:
    # La jaula monta solo /usr y la carpeta de la app (sandbox_flags() en
    # sandbox.py). Un PySide6 en ~/.local se importa aquí y luego falta
    # dentro de bubblewrap: todos los workers morirían al importar.
    return path.startswith("/usr/") or path.startswith(f"{DIR}/.venv/")


def qt_usable() -> bool:
    if not reachable_in_jail(module_dir("PySide6")):
        return False
    return run([PY, "-"], input=QT_PROBE.encode(), quiet_out=True, quiet_err=True) == 0


def pip_install_qt() -> None:
    # --ignore-installed: inside a --system-site-packages venv pip takes an
    # importable system copy as enough and does nothing at all
    must([PY, "-m", "pip", "install", "--quiet", "--upgrade", "pip"])
    must([PY, "-m", "pip", "install", "--ignore-installed", "PySide6"],
         env={**os.environ, "PIP_USER": "0"})


def missing_hint() -> str | None:
    """Qué instalar para los módulos que faltan, según el gestor de paquetes."""
    # Debian splits PySide6 into dotted per-module packages; the others ship
    # one package, so a search is safer than a name that may not exist
    if shutil.which("apt"):
        return "  Install e.g. python3-pyside6.qtpdf, python3-pyside6.qtwebenginewidgets"
    if shutil.which("dnf"):
        return "  Try: sudo dnf install python3-pyside6   (dnf search pyside6 for parts)"
    if shutil.which("zypper"):
        return "  Try: sudo zypper install python3-pyside6"
    if shutil.which("pacman"):
        # en Arch faltan las bibliotecas de Qt (libQt6Pdf está en
        # qt6-webengine): reinstalar pyside6 no cambiaría nada
        return "  Try: sudo pacman -S qt6-webengine qt6-multimedia"
    return None


def pyside6(pip_qt: bool) -> None:
    """El PySide6 del sistema si sirve; si no, uno propio en .venv."""
    if pip_qt:
        print("Installing PySide6 into .venv (--pip-qt; a few hundred MB)...")
        pip_install_qt()
    elif qt_usable():
        where = output([PY, "-c", "import PySide6,os;print(os.path.dirname(PySide6.__file__))"])
        version = output([PY, "-c", "import PySide6;print(PySide6.__version__)"])
        if where.startswith(f"{DIR}/.venv/"):
            print(f"Using the PySide6 already in .venv ({version}).")
            # solo vale la pena decirlo si el sistema podría reemplazarlo
            if run(["/usr/bin/python3", "-c", "import PySide6"],
                   quiet_out=True, quiet_err=True) == 0:
                sys_version = output(["/usr/bin/python3", "-c",
                                      "import PySide6;print(PySide6.__version__)"])
                du = output(["du", "-sh", where], check=False)
                size = "\n".join(line.split("\t")[0] for line in du.splitlines())
                print(f"  .venv holds a private PySide6 ({size}); your system has {sys_version}.")
                print("  Reclaim that space with: rm -rf .venv && ./install.py")
        else:
            print(f"Using system PySide6 {version} ({where}).")

        # each lazily imported module is one file format, not the app
        missing = [line for module, line in LAZY_MODULES
                   if run([PY, "-c", f"import {module}"], quiet_out=True, quiet_err=True)]
        if missing:
            print()
            for line in missing:
                print(line)
            hint = missing_hint()
            if hint:
                print(hint)
            print("  Or re-run with --pip-qt for a private PySide6 with everything (~650 MB).")
            print()
    else:
        where = module_dir("PySide6")
        if where and not reachable_in_jail(where):
            # se importa, pero desde donde la jaula no llega
            print(f"Ignoring the PySide6 in {where} — the sandbox binds only /usr,")
            print("so the jailed workers could not import it.")
        print("No usable system PySide6 — installing a private one into .venv")
        print("(a few hundred MB on first run)...")
        pip_install_qt()


def pygments() -> None:
    # Optional: without Pygments the text preview has no colour, nothing else.
    # The same location test as PySide6: one in ~/.local would be missing in
    # the jail, and every source file would preview grey.
    if not reachable_in_jail(module_dir("pygments")):
        print("Installing Pygments (syntax highlighting)...")
        if run([PY, "-m", "pip", "install", "--ignore-installed", "Pygments"],
               env={**os.environ, "PIP_USER": "0"}):
            print("  (skipped — previews will be plain text)")


def build_client() -> None:
    """El cliente compilado, que le pasa una ruta al demonio en menos de 1 ms."""
    # Se borra primero, siempre: bin/quickview lo prefiere cuando es
    # ejecutable, y uno viejo hablaría el formato anterior.
    client = Path(DIR, "bin", "quickview-client")
    client.unlink(missing_ok=True)
    if shutil.which("rustc"):
        print("Building the fast-path client...")
        # no crates, so plain rustc is enough, without Cargo
        if run(["rustc", "-O", "-C", "strip=symbols", "-C", "panic=abort",
                "--edition", "2021", "-o", str(client), f"{DIR}/client.rs"]):
            print("  (build failed — falling back to client.py, ~15 ms slower per preview)")
    else:
        print("rustc not found — using client.py (previews stay correct, ~15 ms slower).")


# --------------------------------------------------------------- archivos

def write_desktop_files(files: dict[str, Path]) -> None:
    """El menú de servicio de Dolphin («Quick Look») y la ventana de configuración."""
    template = Path(DIR, "quickview-servicemenu.desktop").read_text(encoding="utf-8")
    files["menu"].parent.mkdir(parents=True, exist_ok=True)
    # An older install symlinked this path to the template in the checkout:
    # writing through that link would empty the template itself.
    files["menu"].unlink(missing_ok=True)
    files["menu"].write_text(fill(template, [("@DIR@", DIR)], every=True), encoding="utf-8")
    # KDE runs a service menu only if it is executable
    add_exec_bit(files["menu"])

    # la ventana de configuración, en el menú de aplicaciones (y en KRunner)
    template = Path(DIR, "quickview-settings.desktop").read_text(encoding="utf-8")
    files["settings"].parent.mkdir(parents=True, exist_ok=True)
    files["settings"].write_text(fill(template, [("@DIR@", DIR)], every=True),
                                 encoding="utf-8")


def link_launcher(files: dict[str, Path]) -> None:
    """quickview en el PATH (~/.local/bin), para la terminal."""
    link = files["launcher"]
    link.parent.mkdir(parents=True, exist_ok=True)
    if link.is_symlink() or link.exists():
        link.unlink()
    link.symlink_to(f"{DIR}/bin/quickview")


def masked(unit: Path) -> bool:
    """Whether the unit was masked (`systemctl --user mask`): a link to
    /dev/null in its place. A choice made by hand, kept as it is."""
    try:
        return unit.is_symlink() and os.readlink(unit) == "/dev/null"
    except OSError:
        return False


def write_units(files: dict[str, Path]) -> None:
    """Las mismas unidades que instala el RPM (packaging/), con esta carpeta."""
    templates = Path(DIR, "packaging")
    unit_py, unit_dir = unit_escape(PY), unit_escape(DIR)
    jobs = (("socket", "quickview.socket.in", [("@PYTHON@", unit_py), ("@APPDIR@", unit_dir)]),
            ("service", "quickview.service.in", [("@QUICKVIEW@", f"{unit_dir}/bin/quickview")]),
            ("watch", "quickview-dolphin-watch.service.in",
             [("@PYTHON@", unit_py), ("@APPDIR@", unit_dir)]))
    for key, name, pairs in jobs:
        # Una unidad enmascarada se deja: escribir en el enlace iría a
        # /dev/null, y quitarlo la desenmascararía.
        if masked(files[key]):
            continue
        text = (templates / name).read_text(encoding="utf-8")
        files[key].write_text(fill(text, pairs), encoding="utf-8")


def write_autostart(files: dict[str, Path]) -> None:
    """Sin systemd: la entrada de autoarranque de XDG."""
    files["autostart"].parent.mkdir(parents=True, exist_ok=True)
    files["autostart"].write_text(AUTOSTART.format(dir=DIR), encoding="utf-8")


def ere_escape(text: str) -> str:
    """TEXT as a literal in a POSIX extended regex (what pkill -f reads)."""
    # re.escape no sirve: escapa también espacios y guiones, que en ERE no
    # tienen por qué ser literales.
    return "".join("\\" + c if c in ".[]()*+?{}|^$\\" else c for c in text)


def kill_pattern() -> str:
    # The checkout's daemon, whatever its arguments: when the launcher finds
    # none, quickview.py starts with the file and becomes the daemon itself.
    # The folder is escaped: a "." or "+" in it would match other paths.
    return (f"^{ere_escape(DIR)}/\\.venv/bin/python "
            f"{ere_escape(DIR)}/quickview\\.py")


# ---------------------------------------------------------------- demonio

def daemon(files: dict[str, Path]) -> None:
    """Con systemd, el demonio arranca por el enchufe; sin él, al iniciar sesión."""
    if shutil.which("systemctl"):
        files["socket"].parent.mkdir(parents=True, exist_ok=True)
        # Una instalación vieja activaba el servicio mismo; se desactiva
        # mientras su unidad aún dice dónde está el enlace, y se detiene
        # cualquier demonio, para que el enchufe tome la ruta.
        run(["systemctl", "--user", "disable", "--now", "quickview.service"], quiet_err=True)
        run(["pkill", "-f", kill_pattern()], quiet_err=True)
        runtime_socket().unlink(missing_ok=True)
        write_units(files)
        files["autostart"].unlink(missing_ok=True)
        must(["systemctl", "--user", "daemon-reload"])
        must(["systemctl", "--user", "enable", "quickview.socket"])
        # restart, not `enable --now`: --now leaves a listening socket as it
        # is, and a changed unit would wait until the next login
        must(["systemctl", "--user", "restart", "quickview.socket"])
        # el vigía de Dolphin (dolphin_watch.py), para esta sesión y la próxima
        if masked(files["watch"]):
            # systemctl refuses to enable a masked unit; that is not a failure
            print("quickview-dolphin-watch.service is masked: left as it is "
                  "(systemctl --user unmask quickview-dolphin-watch.service "
                  "turns it back on)")
        else:
            must(["systemctl", "--user", "enable", "quickview-dolphin-watch.service"])
            run(["systemctl", "--user", "restart", "quickview-dolphin-watch.service"])
    else:
        write_autostart(files)
        # arrancarlo ya si no corre; setsid lo separa de esta terminal
        try:
            subprocess.Popen(["setsid", f"{DIR}/bin/quickview", "--daemon"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL)
        except OSError:
            pass


def install(pip_qt: bool = False) -> None:
    files = paths()
    check_bwrap()
    ensure_venv()
    system_site_packages()
    pyside6(pip_qt)
    pygments()
    add_exec_bit(Path(DIR, "bin", "quickview"))
    build_client()
    write_desktop_files(files)
    if shutil.which("update-desktop-database"):
        run(["update-desktop-database", str(files["settings"].parent)], quiet_err=True)
    link_launcher(files)
    daemon(files)
    print("Installed.")
    print()
    # Espacio en Dolphin: quickview.socket ya lo hizo al arrancar (así que
    # dirá "unchanged"); sin systemd, es esto lo que lo configura. Nunca
    # pisa un atajo que el usuario haya elegido.
    run([PY, f"{DIR}/dolphin_shortcut.py"])


# --------------------------------------------------------- desinstalación

def stop_and_remove_units(files: dict[str, Path]) -> None:
    # disable before the files go, or systemd leaves dangling links in
    # sockets.target.wants (and graphical-session.target.wants)
    if shutil.which("systemctl"):
        for unit in UNITS:
            run(["systemctl", "--user", "disable", "--now", unit], quiet_err=True)
        for key in ("socket", "service", "watch"):
            # La máscara no es nuestra: se queda.
            if not masked(files[key]):
                files[key].unlink(missing_ok=True)
        run(["systemctl", "--user", "daemon-reload"], quiet_err=True)
    # la entrada de autoarranque, de las instalaciones sin systemd
    files["autostart"].unlink(missing_ok=True)


def remove_launcher(files: dict[str, Path]) -> None:
    """Solo nuestro enlace: otro quickview en el PATH no es nuestro."""
    link = files["launcher"]
    ours = os.path.realpath(f"{DIR}/bin/quickview")
    if link.is_symlink() and os.path.realpath(link) == ours:
        link.unlink()
    elif link.exists():
        print(f"left {link} alone — it is not a link into this checkout")


def uninstall(purge: bool = False) -> None:
    home = Path.home()
    files = paths(home)
    config = env_dir("XDG_CONFIG_HOME", home / ".config") / "quickview"

    # Space back to Dolphin's Selection Mode, before the daemon goes, since
    # the script lives in this checkout
    if Path(DIR, "dolphin_shortcut.py").is_file():
        run(["python3", f"{DIR}/dolphin_shortcut.py", "--remove"])

    stop_and_remove_units(files)
    # cualquier demonio que siga en memoria, de esta carpeta
    run(["pkill", "-f", kill_pattern()], quiet_err=True)
    # un enchufe viejo haría creer al próximo arranque que ya hay una instancia
    runtime_socket().unlink(missing_ok=True)

    files["menu"].unlink(missing_ok=True)
    files["settings"].unlink(missing_ok=True)
    remove_launcher(files)

    # la caché de vistas previas y los registros
    remove(env_dir("XDG_CACHE_HOME", home / ".cache") / "quickview")
    remove(env_dir("XDG_DATA_HOME", home / ".local" / "share") / "quickview")
    Path(DIR, "bin", "quickview-client").unlink(missing_ok=True)

    if purge:
        remove(config)
        # the ~400 MB PySide6 install, if it is a private one
        remove(Path(DIR, ".venv"))
    else:
        print(f"kept your settings in {config}")
        print("  (./uninstall.py --purge removes those too)")
    print(f"Uninstalled. The checkout at {DIR} was not touched.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="./install.py", description=INSTALL_HELP)
    parser.add_argument("--pip-qt", action="store_true", help=PIP_QT_HELP)
    parser.add_argument("--uninstall", action="store_true",
                        help="remove QuickView instead (the same as ./uninstall.py)")
    parser.add_argument("--purge", action="store_true",
                        help="with --uninstall: " + PURGE_HELP)
    args = parser.parse_args(argv)
    if args.purge and not args.uninstall:
        parser.error("--purge goes with --uninstall")
    if args.pip_qt and args.uninstall:
        parser.error("--pip-qt does not go with --uninstall")
    if args.uninstall:
        uninstall(args.purge)
    else:
        install(args.pip_qt)


if __name__ == "__main__":
    # the lines come in order with the output of the commands run
    sys.stdout.reconfigure(line_buffering=True)
    main()
