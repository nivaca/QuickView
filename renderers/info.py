# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""“More info…”: lo que dicen de un archivo las herramientas del sistema.

pdfinfo, exiftool, ffprobe, otfinfo o exiv2 leen archivos que no son de
fiar, así que corren en la jaula, sobre el descriptor del archivo
(/dev/fd/N), como los listadores de archivos comprimidos. Este módulo no
importa nada de Qt: el demonio lo consulta para saber si mostrar el botón."""

# otfinfo inside the jail: bound here by sandbox.py when it lives outside
# /usr (TeX Live in /opt), or the distribution's own in /usr/bin.
OTFINFO_IN_JAIL = "/run/quickview/otfinfo"

# Opciones de exiftool: fuera los datos del sistema de archivos (que aquí
# serían los de /dev/fd/3) y los del contenedor ZIP de los documentos.
_EXIFTOOL = (("/usr/bin/exiftool",),
             ["--System:all", "--ExifTool:all", "--ZIP:all"])
_PDFINFO = (("/usr/bin/pdfinfo",), [])
_FFPROBE = (("/usr/bin/ffprobe",), ["-hide_banner"])
_OTFINFO = ((OTFINFO_IN_JAIL, "/usr/bin/otfinfo"), ["-i"])
_EXIV2 = (("/usr/bin/exiv2",), ["-pa"])

# For each view, the tools to try in order: the first one that is there
# and succeeds answers.
INFO_TOOLS = {
    "pdf": (_PDFINFO, _EXIFTOOL),
    "image": (_EXIFTOOL, _EXIV2),
    "anim": (_EXIFTOOL,),
    "video": (_FFPROBE, _EXIFTOOL),
    "audio": (_FFPROBE, _EXIFTOOL),
    "font": (_OTFINFO, _EXIFTOOL),
    "epub": (_EXIFTOOL,),
    "office": (_EXIFTOOL,),
    "sheets": (_EXIFTOOL,),
}

# La salida: unas pocas KiB; con una licencia entera o un EXIF largo, más.
INFO_MAX_BYTES = 256 * 1024
INFO_TIMEOUT = 15


def info_tool_names(kind: str, exists=None) -> list:
    """The tools that would answer for a view, by name, as the jail sees
    them; exists says whether a path is there (os.path.exists inside the
    jail; the daemon passes its own test, which maps OTFINFO_IN_JAIL)."""
    import os

    exists = exists or os.path.exists
    names = []
    for paths, _args in INFO_TOOLS.get(kind, ()):
        if any(exists(p) for p in paths):
            names.append(os.path.basename(paths[-1]))
    return names


def file_info(fd: int, name: str, kind: str) -> dict:
    """{"text", "ok", "tool"}: what the first tool for this view says of the
    file. "text" is None when none of them is in the jail."""
    import os
    import subprocess

    dev = "/dev/fd/%d" % fd
    last = None
    for paths, args in INFO_TOOLS.get(kind, ()):
        tool = next((p for p in paths if os.path.exists(p)), "")
        if not tool:
            continue
        label = os.path.basename(paths[-1])
        os.lseek(fd, 0, os.SEEK_SET)
        try:
            proc = subprocess.run(
                [tool, *args, dev], stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                pass_fds=(fd,), timeout=INFO_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            last = {"text": f"{label} took too long.", "ok": False,
                    "tool": label}
            continue
        except OSError as exc:
            last = {"text": f"{label} could not run: {exc.strerror}",
                    "ok": False, "tool": label}
            continue
        # ffprobe escribe su informe en stderr, y es el informe.
        report = proc.stderr if label == "ffprobe" else proc.stdout
        out = _plain(report[:INFO_MAX_BYTES]).replace(dev, name)
        if len(report) > INFO_MAX_BYTES:
            out += "\n[... truncated ...]"
        if proc.returncode == 0 and out.strip():
            return {"text": out, "ok": True, "tool": label}
        # El error, con el nombre del archivo en lugar de /dev/fd/N.
        err = _plain(proc.stderr[:4096]).strip().replace(dev, name)
        last = {"text": err or f"{label} failed (exit {proc.returncode}).",
                "ok": False, "tool": label}
    return last or {"text": None, "ok": False, "tool": None}


def _plain(data: bytes) -> str:
    # Texto del propio archivo: sin caracteres de control, salvo los saltos.
    text = data.decode("utf-8", errors="replace")
    return "".join(c if c.isprintable() or c in "\n\t" else " "
                   for c in text)
