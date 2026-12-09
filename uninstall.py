#!/usr/bin/env python3
# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Quita lo que install.py puso en este computador: el demonio y sus
unidades, el menú de servicio de Dolphin, la entrada de la configuración, el
lanzador en el PATH, el atajo de Espacio en Dolphin, y la caché y los
registros de las vistas previas.

    ./uninstall.py [--purge]

La configuración (~/.config/quickview) se queda, salvo con --purge, que
borra también el .venv del proyecto. Es lo mismo que ./install.py
--uninstall. Esta carpeta queda como está: se borra a mano cuando ya no
haga falta.
"""

import argparse
import sys

import install


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="./uninstall.py", description=install.UNINSTALL_HELP)
    parser.add_argument("--purge", action="store_true", help=install.PURGE_HELP)
    install.uninstall(parser.parse_args(argv).purge)


if __name__ == "__main__":
    # (en orden con la salida de los comandos que corre)
    sys.stdout.reconfigure(line_buffering=True)
    main()
