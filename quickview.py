#!/usr/bin/env python3
# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Mustapha Alioglou
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.
"""QuickView — a macOS Quick Look style previewer for KDE.

Usage: quickview <file> [file ...]
       quickview --settings     open the settings window
       quickview --daemon       run the daemon (quickview.socket starts it)
       quickview --clear-cache  empty the disk preview cache
       quickview -- <file> ...  files whose names start with "-"

Keys:
  Space / Esc / Q   close the preview
  Left / Right      previous / next file (the selection if several files
                    were passed, otherwise siblings in the same folder)
  Enter             open the file in its default application

A second invocation while a preview is open is forwarded to the running
instance: same file toggles the window closed (like Quick Look), a
different file switches the preview.
"""

import html
import os
import socket
import stat
import sys
from collections import OrderedDict

import config
import ipc
import theme
# What the daemon asks the renderers: which engine the workers will use for
# office documents, for the cache key, and the bounds a workbook is held to.
# renderers imports nothing at module level, so this loads no parser here.

from PySide6.QtCore import (
    Qt, QUrl, QEvent, QPoint, QSize, QTimer, QFileInfo, QFileSystemWatcher,
    QMimeDatabase, QProcess, QSocketNotifier,
)
from PySide6.QtGui import (
    QGuiApplication, QKeySequence, QRegion,
    QShortcut, QColor, QDesktopServices,
)
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import (
    QApplication, QFileIconProvider, QFrame, QLabel, QStackedLayout, QVBoxLayout, QWidget,
    QGraphicsDropShadowEffect,
)

from common import (
    AI_EXTENSIONS,
    ANIM_MIMES,
    APP_DIR,
    apply_log_level,
    ARCHIVE_EXTENSIONS,
    ARCHIVE_MIMES,
    clear_cache,
    EPUB_EXTENSIONS,
    EPUB_MIMES,
    FONT_EXTENSIONS,
    FONT_MIMES,
    human_size,
    LAYERED_EXTENSIONS,
    LEGACY_SPREADSHEET_MIMES,
    log,
    LOG_FILE,
    MARKDOWN_EXTENSIONS,
    MARKDOWN_MIMES,
    OFFICE_MIMES,
    PANEL_STYLE,
    prune_cache,
    SETTINGS,
    setup_logging,
    SOCKET_PATH,
    SPREADSHEET_EXTENSIONS,
    SPREADSHEET_MIMES,
    SUITE_ONLY_MIMES,
    TEXT_EXTENSIONS,
)
# Aliased: QuickView.reload_settings() is the window's, which applies what
# this one reads.
from common import reload_settings as read_settings_file
from common import info_tool_exists
from renderers.info import info_tool_names

# What "More info…" turns into while the information shows: the way back.
INFO_BACK = {"font": "Specimen"}
from sandbox import (
    WorkerPool,
)
from view_document import (
    DocumentViewMixin,
)
from view_image import (
    ImageViewMixin,
)
from view_media import (
    MediaViewMixin,
)
from view_office import (
    OfficeViewMixin,
)
from view_selection import (
    TextSelectionMixin,
)
from view_text import (
    TextViewMixin,
)
from view_index import (
    IndexSheetMixin,
)
from view_zoom import (
    ZoomMixin,
)
from widgets import (
    TitleBar,
)

class QuickView(ImageViewMixin, DocumentViewMixin, MediaViewMixin,
                TextViewMixin, OfficeViewMixin, TextSelectionMixin, ZoomMixin,
                IndexSheetMixin, QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(
            Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Dialog
        )
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("QuickView")

        # Resolved first: the titlebar's layout and every stylesheet below
        # read from it. QApplication.palette() is the running desktop's,
        # which is what "breeze" follows — so this has to happen after the
        # application exists, not at import time with the rest of SETTINGS.
        self.theme_name = SETTINGS["panel_theme"]
        self.theme = self._load_theme(self.theme_name)
        self.mime_db = QMimeDatabase()
        self.icon_provider = QFileIconProvider()
        self.current_path = None
        self.selection = []
        self.sel_index = 0
        self.anim_timer = None
        self.media = None
        self._mem_cache = OrderedDict()  # key -> (pixmap, dims, nbytes)
        self.pool = WorkerPool()
        self._render_job = None
        self._prefetch_job = None
        # Background work that belongs to the preview on screen, such as the
        # LibreOffice layout that replaces an office document's quick one:
        # cancelled the moment the user moves on, so paging through a folder
        # never leaves a trail of conversions running for files gone by.
        self._preview_jobs = []
        self._prefetch_queue = []  # (path, key, job) awaiting a warm render
        self._pdf_gen = None  # token invalidating in-flight page appends
        self._pdf_labels = []  # one placeholder per page of the open PDF
        self._reset_text_selection()
        self._init_zoom(QApplication.instance())
        self._pdf_overlays = []  # a MatchOverlay per page, for find results
        self._find_bar = None    # the Ctrl+F row, while a PDF is showing
        self._find_scroll = None  # the page column's QScrollArea
        self._find_path = None   # the document find is currently bound to
        self._find_op = None     # which search op that document needs
        self._find_hits = []     # [[page, x, y, w, h], ...] for the query
        self._find_of = None     # the query _find_hits belongs to
        self._find_loose = False  # hits came from the spaces-ignored pass
        self._find_at = -1       # index into _find_hits
        self._find_page_w = 0    # pixel width the hits were computed for
        self._page_scale = 1.0   # device pixel ratio the page images are for
        self._find_job = None
        self._text_readers = set()  # readers still on a pool thread
        self._html_rendered = True  # HTML mode: rendered page vs. source
        self._md_rendered = True    # Markdown mode: rendered pages vs. source
        self._office_text = False   # office mode: thumbnail vs. extracted text
        self._info_shown = False  # si lo que se ve es "More info…", no la vista
        self._info_tools = {}   # view -> tools there for it, looked up once
        self._office_doc = None     # (path, payload) so the toggle is instant
        self._toc_entries = []   # chapters/bookmarks of the open document
        self._toc_sidebar = None  # the tree widget, while one is showing
        self._toc_body = None     # layout it lives in, for a late arrival
        self._toc_open = False    # sidebar shown? remembered across files
        self._toc_job = None      # the PDF outline fetch, while in flight
        self._page_scroll = None  # the page column, for scroll-to-page
        self._page_size = None    # panel size without the sidebar
        self._web_profile = None  # lazy; one hardened profile for all pages

        self.panel = QFrame(self)
        self.panel.setObjectName("panel")
        shadow = QGraphicsDropShadowEffect(self)
        shadow.setBlurRadius(40)
        shadow.setOffset(0, 8)
        shadow.setColor(QColor(0, 0, 0, 160))
        self.panel.setGraphicsEffect(shadow)
        self._shadow = shadow  # off while a web page shows (_show_html_rendered)

        # Room left around the panel for the drop shadow; the panel is
        # placed inside the overlay by _place_panel(), not by a layout.
        self._margins = (24, 24, 24, 32)  # left, top, right, bottom
        self._panel_size = QSize(520 + 48, 320 + 56 + 40)
        self._panel_pos = None  # None = centred; a point once dragged

        self.titlebar = TitleBar(self)
        self.content = QStackedLayout()
        self.content.setContentsMargins(0, 0, 0, 0)

        panel_lay = QVBoxLayout(self.panel)
        panel_lay.setContentsMargins(1, 0, 1, 1)
        panel_lay.setSpacing(0)
        panel_lay.addWidget(self.titlebar)
        panel_lay.addLayout(self.content, 1)

        # Fully opaque: every colour below is solid, including the ones that
        # used to be white-over-panel blends. WA_TranslucentBackground stays
        # on above — it is what lets the rounded corners and the drop shadow
        # composite against the desktop — but nothing shows through the panel
        # itself any more.
        self.setStyleSheet(PANEL_STYLE.substitute(self.theme))

        # Kept in a list because every one of them is a *single* key, and a
        # QShortcut outranks the key events of a focused child widget: with
        # the find field open, typing a space or a "q" would dismiss the
        # preview and the arrows would switch files. _set_nav_shortcuts()
        # turns them off for exactly as long as that field has focus.
        self._nav_shortcuts = [
            QShortcut(QKeySequence(keys), self, activated=fn)
            for keys, fn in (
                (Qt.Key_Space, lambda: self.dismiss("space")),
                (Qt.Key_Escape, lambda: self.dismiss("escape")),
                (Qt.Key_Q, lambda: self.dismiss("q")),
                (Qt.Key_Left, lambda: self.step_sibling(-1)),
                (Qt.Key_Right, lambda: self.step_sibling(+1)),
                (Qt.Key_Return, self.open_externally),
                (Qt.Key_Enter, self.open_externally),
            )
        ]
        QShortcut(
            QKeySequence(Qt.CTRL | Qt.Key_F), self,
            activated=self.open_find,
        )
        QShortcut(
            QKeySequence(Qt.CTRL | Qt.Key_Q), self,
            activated=QApplication.instance().quit,
        )
        self._init_index()

    def dismiss(self, reason: str = "request"):
        """Hide the preview; the process stays for as long as daemon_mode
        says (see manage_lifetime)."""
        if self.isVisible():
            log.debug("dismissed (%s)", reason)
        self.clear_content()
        self.hide()
        # The next preview starts centred again, whatever this one was
        # dragged to.
        self._panel_pos = None
        self.arm_idle_exit()

    def closeEvent(self, event):
        event.ignore()
        self.dismiss("window closed")

    def event(self, event):
        # Handled here rather than in changeEvent() because changeEvent()
        # never sees it: QWidget.event() consumes ApplicationPaletteChange
        # itself and passes on only the widget-level PaletteChange, which
        # also arrives mid-__init__ and on every stylesheet re-polish.
        #
        # The daemon outlives any number of colour-scheme changes: there is
        # one QuickView for its whole lifetime, so a theme resolved once in
        # __init__ would keep the scheme that happened to be set at login.
        # Only breeze reads the palette, so only breeze has to be redone.
        if (event.type() == QEvent.ApplicationPaletteChange
                and getattr(self, "theme_name", None) == "breeze"):
            self.theme = self._load_theme("breeze")
            # The panel only. Content widgets carry stylesheets built when
            # the preview was made, and the sole way to recolour those is to
            # re-render, which would lose the scroll position, the PDF page,
            # the EPUB chapter. A preview lasts seconds and nobody reaches
            # System Settings past it — the next one is built from the new
            # palette anyway.
            self.setStyleSheet(PANEL_STYLE.substitute(self.theme))
        return super().event(event)

    # ------------------------------------------------------------ lifetime
    # How long the process outlives a preview, per SETTINGS["daemon_mode"]:
    # on-demand exits after idle_minutes with no preview open, off as soon
    # as the preview closes, resident never. Under systemd the socket stays
    # open when the process exits, so the next Space press starts it again
    # rather than going unanswered. Switched on by main() alone: a window
    # made anywhere else — a test's, say — must not quit the application.

    def manage_lifetime(self, exit_app=None):
        self._exit_app = exit_app or QApplication.instance().quit
        self._idle_exit = QTimer(self)
        self._idle_exit.setSingleShot(True)
        self._idle_exit.timeout.connect(self._exit_if_idle)
        if not self.isVisible():
            self.arm_idle_exit()

    def arm_idle_exit(self):
        """Start the countdown to exit; for when no preview is open."""
        timer = getattr(self, "_idle_exit", None)
        if timer is None:
            return  # not the daemon's window
        timer.stop()
        mode = SETTINGS["daemon_mode"]
        if mode == "resident":
            return
        timer.start(0 if mode == "off" else SETTINGS["idle_minutes"] * 60_000)

    def disarm_idle_exit(self):
        timer = getattr(self, "_idle_exit", None)
        if timer is not None:
            timer.stop()

    def _exit_if_idle(self):
        if self.isVisible():
            return  # a preview opened in the meantime
        mode = SETTINGS["daemon_mode"]
        log.info("exiting (daemon_mode = %s%s)", mode,
                 f", idle {SETTINGS['idle_minutes']} min"
                 if mode == "on-demand" else "")
        self._exit_app()

    # ------------------------------------------------------------ settings
    # The config file is re-read when it changes, so a setting takes effect
    # on the next preview without restarting the daemon. Everything that
    # reads SETTINGS at the point of use picks the new value up by itself;
    # what is built once — the log level, the panel theme — is redone here.

    def watch_settings(self, path: str = config.CONFIG_FILE):
        self._settings_path = path
        self._settings_watcher = QFileSystemWatcher(self)
        # Editors save in bursts (truncate, write, rename), and a reload
        # halfway through would read a half-written file: wait for quiet.
        self._settings_quiet = QTimer(self)
        self._settings_quiet.setSingleShot(True)
        self._settings_quiet.setInterval(250)
        self._settings_quiet.timeout.connect(self.reload_settings)
        self._settings_watcher.fileChanged.connect(self._settings_quiet.start)
        # The directory as well: an editor that saves by renaming a new
        # file into place leaves a file watch on the old, unlinked one, and
        # a file created after startup has nothing to watch yet.
        self._settings_watcher.directoryChanged.connect(
            self._settings_quiet.start)
        # Read once more now that the watch is in place: SETTINGS was loaded
        # at import, and an edit saved while the daemon was still starting
        # up would otherwise wait for the next save to be noticed.
        self.reload_settings()

    def _rewatch_settings(self):
        watcher, path = self._settings_watcher, self._settings_path
        folder = os.path.dirname(path)
        if os.path.isdir(folder) and folder not in watcher.directories():
            watcher.addPath(folder)
        if os.path.isfile(path) and path not in watcher.files():
            watcher.addPath(path)

    def reload_settings(self) -> set:
        """Apply the config file as it is now; the names that changed."""
        self._rewatch_settings()
        changed = read_settings_file(self._settings_path)
        if not changed:
            return changed
        log.info("settings reloaded: %s", ", ".join(sorted(changed)))
        if "log_level" in changed:
            apply_log_level()
        if changed & {"panel_theme", "code_font", "code_font_size",
                      "ui_font_size"}:
            self.apply_panel_theme(SETTINGS["panel_theme"])
        if "disk_cache_mb" in changed:
            prune_cache()  # a smaller cap applies now, not after more writes
        if changed & {"daemon_mode", "idle_minutes"} and not self.isVisible():
            self.arm_idle_exit()  # count down by the new rule
        return changed

    @staticmethod
    def _load_theme(name: str) -> dict:
        """The panel's tokens — colours and type — from current SETTINGS."""
        return theme.tokens(
            name, QApplication.palette(),
            code_font=SETTINGS["code_font"],
            code_font_size=SETTINGS["code_font_size"],
            ui_font_size=SETTINGS["ui_font_size"],
        )

    def apply_panel_theme(self, name: str):
        """Switch the panel's theme in place. Content already on screen
        keeps the colours it was built with, as on a palette change —
        except text in the panel's own style sheet, such as the code font,
        which follows at once."""
        self.theme_name = name
        self.theme = self._load_theme(name)
        self.titlebar.arrange()
        self.setStyleSheet(PANEL_STYLE.substitute(self.theme))

    # ---------------------------------------------------------------- helpers

    def screen_avail(self) -> QSize:
        screen = self.screen() or QGuiApplication.primaryScreen()
        return screen.availableGeometry().size()

    def page_scale(self) -> float:
        """Device pixels per logical pixel, for rendering page images.

        Pages were rendered at their logical width and then stretched by
        the compositor on a scaled screen — 1.25x or 1.5x on a 4K monitor
        — which is what made them blurry next to Okular. The window's own
        ratio is asked first: under Wayland fractional scaling only the
        window knows the exact 1.25; the screen reports it rounded up.
        """
        handle = self.windowHandle()
        ratio = handle.devicePixelRatio() if handle else 0.0
        if ratio <= 0:
            screen = self.screen() or QGuiApplication.primaryScreen()
            ratio = screen.devicePixelRatio() if screen else 1.0
        return round(min(max(ratio, 1.0), 4.0), 2)

    def set_panel_size(self, w: int, h: int):
        avail = self.screen_avail()
        w = min(max(w, 480), int(avail.width() * 0.85))
        h = min(max(h, 320), int(avail.height() * 0.85))
        # Sizes the panel, not the window: the window is a full-screen
        # overlay, so a preview that grows (a PDF swapping its "Loading…"
        # card for the page column) re-centres instead of drifting away
        # from wherever the compositor first put it.
        self._panel_size = QSize(w + 48, h + 56 + 40)
        self._place_panel()
        # Which caller sized the panel, and against which screen. A preview
        # that opens too small is either a fallback card sized 520x320 or a
        # screen this ran before the window had one.
        log.debug(
            "panel sized %dx%d (panel %dx%d at %d,%d in overlay %dx%d, "
            "screen %dx%d)",
            w, h, self.panel.width(), self.panel.height(),
            self.panel.x(), self.panel.y(), self.width(), self.height(),
            avail.width(), avail.height(),
        )

    def fit_overlay(self):
        """Cover the work area. Only the size lands on Wayland; that is
        enough, because the panel is centred against the screen below."""
        screen = self.screen() or QGuiApplication.primaryScreen()
        self.setGeometry(screen.availableGeometry())

    def _place_panel(self):
        """Lay the panel out inside the overlay: centred unless dragged."""
        left, top, right, bottom = self._margins
        pw = min(self._panel_size.width(), self.width()) - left - right
        ph = min(self._panel_size.height(), self.height()) - top - bottom
        self.panel.resize(max(pw, 1), max(ph, 1))
        if self._panel_pos is None:
            self.center_panel()
        else:
            self.move_panel(self._panel_pos)
        self._apply_mask()

    def _apply_mask(self):
        """Take input only where the panel is.

        The overlay spans the work area so the panel can be positioned
        exactly, but it must not *behave* like a window that size: without
        this mask every click meant for Dolphin lands on the preview
        instead. Masked, the rest of the overlay is not even there as far
        as clicks are concerned — they go to whatever is underneath, as
        they did when the window was panel-sized.
        """
        handle = self.windowHandle()
        if handle is None:
            return  # not created yet; _place_panel runs again after show()
        left, top, right, bottom = self._margins
        # QWindow.setMask(), not QWidget.setMask(): the widget one clips
        # painting as well as input, so shrinking it left the previous,
        # larger panel's pixels on screen with the new panel drawn inside
        # them — a window within a window. The window one is an input hint
        # and nothing more.
        handle.setMask(
            QRegion(
                # Grown by the margins so the drop shadow stays clickable
                # rather than being cut out of the input region.
                self.panel.geometry().adjusted(-left, -top, right, bottom)
            )
        )
        self.clearMask()  # undo any widget-level mask from an older build
        self.update()     # repaint the whole overlay, stale frame included

    def center_panel(self):
        """Centre the panel on the screen itself and forget any drag.

        Centred in global coordinates, not in the overlay: a compositor
        that puts the overlay somewhere other than the work-area origin
        then still leaves the panel dead centre on screen.
        """
        self._panel_pos = None
        screen = self.screen() or QGuiApplication.primaryScreen()
        geo = screen.availableGeometry()
        target = QPoint(
            geo.x() + (geo.width() - self.panel.width()) // 2,
            geo.y() + (geo.height() - self.panel.height()) // 2,
        )
        self.panel.move(self._clamped(self.mapFromGlobal(target)))

    def move_panel(self, pos):
        """Move the panel within the overlay (a titlebar drag)."""
        self._panel_pos = self._clamped(pos)
        self.panel.move(self._panel_pos)

    def _clamped(self, pos) -> QPoint:
        """A panel position kept fully inside the overlay."""
        left, top, right, bottom = self._margins
        return QPoint(
            max(left, min(pos.x(), self.width() - self.panel.width() - right)),
            max(top, min(pos.y(), self.height() - self.panel.height() - bottom)),
        )

    def resizeEvent(self, event):
        # The overlay follows the screen (resolution change, another output).
        super().resizeEvent(event)
        self._place_panel()
        log.debug(
            "overlay %dx%d, panel %dx%d at %d,%d",
            self.width(), self.height(), self.panel.width(),
            self.panel.height(), self.panel.x(), self.panel.y(),
        )

    def _cancel_render(self):
        job = self._render_job
        self._render_job = None
        if job is not None:
            job.cancel()

    def _is_current(self, job, path: str) -> bool:
        """Whether an answer from job is still wanted.

        Workers answer asynchronously, and the user may have moved on in the
        meantime: only the job rendering the panel now — none has replaced
        it — and only for the file the panel now shows, may touch the view.
        Every render callback starts with this; an answer that skipped it
        would paint one file's preview under another's name.
        """
        return (job is not None and job is self._render_job
                and path == self.current_path)

    def clear_content(self):
        self._cancel_render()
        for job in self._preview_jobs:
            job.cancel()
        self._preview_jobs = []
        # A table of contents belongs to one document. Cleared here rather
        # than in _clear_widgets(), which also runs mid-render when the
        # page column replaces the loading card — and would throw away a
        # sidebar the worker has already delivered.
        self._toc_entries = []
        if self._toc_job is not None:
            self._toc_job.cancel()
            self._toc_job = None
        if self.media is not None:
            # Killing the worker is the whole teardown: the decoder, the
            # audio stream and the frame buffer all live in that process, so
            # no late signal can reach widgets we are about to destroy.
            self.media.stop()
            self.media.deleteLater()
            self.media = None
        if self.anim_timer is not None:
            self.anim_timer.stop()
            self.anim_timer.deleteLater()
            self.anim_timer = None
        self._clear_widgets()

    def _clear_widgets(self):
        # Widgets only — no process/player teardown. The PDF path swaps its
        # "Loading…" message for the page column while its helper is still
        # streaming, so it must not go through clear_content().
        self._pdf_gen = None
        # The text and the selection belong to the pages being torn down.
        self._reset_text_selection()
        self._pdf_labels = []  # they are about to be deleted with the view
        self._pdf_overlays = []
        # The sidebar is a child of the view being torn down; the entries
        # themselves belong to the file and are cleared by clear_content().
        self._toc_sidebar = None
        self._toc_body = None
        self._page_scroll = None
        self._page_size = None
        # The find row is a child of the view being torn down, so drop every
        # reference to it rather than leaving Ctrl+F pointed at a dead widget.
        self._find_bar = None
        self._find_scroll = None
        self._find_path = None
        self._find_op = None
        self._find_hits = []
        self._find_of = None
        self._find_at = -1
        if self._find_job is not None:
            self._find_job.cancel()
            self._find_job = None
        self._shadow.setEnabled(True)
        self._set_nav_shortcuts(True)
        self._forget_zoom_view()
        self._forget_index()
        while self.content.count():
            w = self.content.takeAt(0).widget()
            if w is not None:
                w.deleteLater()

    # ------------------------------------------------------------- prefetch
    # Warm the cache for the files ← → would show next. Each view that has
    # a cache tier offers a task for a neighbour of its kind (_image_prefetch,
    # _pdf_prefetch, _office_prefetch); a task is start(done) -> job, and
    # the tasks run here one at a time.

    def _neighbor_paths(self) -> list:
        if len(self.selection) > 1:
            n = len(self.selection)
            return [
                self.selection[(self.sel_index + d) % n] for d in (1, -1)
            ]
        if not self.current_path:
            return []
        folder = os.path.dirname(self.current_path) or "."
        try:
            names = sorted(
                (n for n in os.listdir(folder) if not n.startswith(".")),
                key=str.lower,
            )
        except OSError:
            return []
        cur = os.path.basename(self.current_path)
        if cur not in names:
            return []
        idx = names.index(cur)
        return [
            os.path.join(folder, names[(idx + d) % len(names)])
            for d in (1, -1)
        ]

    def _prefetch_neighbors(self):
        offers = {
            "image": self._image_prefetch,
            "pdf": self._pdf_prefetch,
            "office": self._office_prefetch,
        }
        queue = []
        for p in self._neighbor_paths():
            if p == self.current_path or not os.path.isfile(p):
                continue
            view, mime = self.route(p)
            # Only what a view would read back from the cache: animations,
            # say, take a path whose frames no cache key is ever read for.
            offer = offers.get(view)
            task = offer(p, mime) if offer is not None else None
            if task is not None:
                queue.append(task)
        self._prefetch_queue = queue
        self._start_next_prefetch()

    def _start_next_prefetch(self):
        # One worker at a time, so speculative work never competes with a
        # render the user is actually waiting on for a whole core — nor with
        # the preview's own background work, such as an office document's
        # LibreOffice layout, which calls this again when it is done.
        if (self._prefetch_job is not None or not self._prefetch_queue
                or self._preview_jobs):
            return
        task = self._prefetch_queue.pop(0)

        def done():
            self._prefetch_job = None
            self._start_next_prefetch()

        self._prefetch_job = task(done)

    def open_settings(self):
        """The settings window, as a process of its own.

        Not a dialog of this one: the panel stays on top of everything, so
        a window it opened could sit hidden behind it, and an idle exit
        (daemon_mode) must not take an open settings window down with it.
        The preview closes, as it does when a file is opened elsewhere.
        """
        self.dismiss("settings")
        QProcess.startDetached(
            sys.executable, [os.path.join(APP_DIR, "quickview.py"), "--settings"])

    def open_externally(self):
        if self.current_path:
            QDesktopServices.openUrl(QUrl.fromLocalFile(self.current_path))
            self.dismiss("opened externally")

    def step_sibling(self, delta: int):
        # With a multi-file selection, ← → page through it (like Quick Look
        # on several selected files); otherwise walk the folder's siblings.
        if len(self.selection) > 1:
            self.sel_index = (self.sel_index + delta) % len(self.selection)
            self.show_file(self.selection[self.sel_index])
            return
        if not self.current_path:
            return
        folder = os.path.dirname(self.current_path) or "."
        try:
            names = sorted(
                (n for n in os.listdir(folder) if not n.startswith(".")),
                key=str.lower,
            )
        except OSError:
            return
        if not names:
            return
        cur = os.path.basename(self.current_path)
        idx = names.index(cur) if cur in names else 0
        nxt = names[(idx + delta) % len(names)]
        self.show_files([os.path.join(folder, nxt)])

    # ---------------------------------------------------------------- preview

    def set_title(self, text: str):
        if len(self.selection) > 1:
            text = f"{text}  ·  {self.sel_index + 1}/{len(self.selection)}"
        self.titlebar.title.setText(text)

    def show_files(self, paths, index: int = 0):
        self.selection = [os.path.abspath(p) for p in paths]
        self.sel_index = max(0, min(index, len(self.selection) - 1))
        self.show_file(self.selection[self.sel_index])

    def show_file(self, path: str, info: bool = False):
        """Preview a file. info: its "More info…" text instead, which only
        toggle_info asks for; every other open (a new file, the same one
        again, a settings reload) shows the preview."""
        self.disarm_idle_exit()
        path = os.path.abspath(path)
        self.current_path = path
        self._info_shown = False  # set below, only when info was asked for
        self._zoom = 1.0  # each file opens at 100%
        self.clear_content()
        log.info("preview: %s", path)

        name = os.path.basename(path) or path
        self.set_title(name)
        self.titlebar.mode_btn.setVisible(False)  # show_html() re-enables
        self.titlebar.info_btn.setVisible(False)  # below, for views with tools
        self.titlebar.toc_btn.setVisible(False)   # _set_toc() re-enables
        self.titlebar.index_btn.setVisible(len(self.selection) > 1)

        if not os.path.exists(path):
            self.show_message(f"File not found:\n{path}")
        elif os.path.isdir(path):
            self.show_folder(path)
        elif not is_regular_file(path):
            # A named pipe, socket or device: opening one to preview it
            # would block (a FIFO waits for a writer) or read for ever.
            # Its name may still say .txt or .zip; the card reads nothing.
            self.show_fallback(path, self.mime_db.mimeTypeForFile(path).name())
        else:
            view, mime = self.route(path)
            tools = self.info_tools(view)
            btn = self.titlebar.info_btn
            btn.setVisible(bool(tools))
            self._info_shown = bool(tools) and info
            if self._info_shown:
                # "More info…" was pressed on this file: its text, not the
                # preview, until the button is pressed again.
                btn.setText(INFO_BACK.get(view, "Preview"))
                btn.setToolTip("Back to the preview")
                self.show_info(path, view)
            else:
                if tools:
                    btn.setText("More info…")
                    btn.setToolTip(f"What {tools[0]} says of this file")
                self._show_view(path, view, mime)

        # Transparent overlay the size of the work area, with the panel
        # centred inside it: the one way to put a preview at a chosen spot
        # under Wayland, which ignores move() outright. Deliberately *not*
        # fullscreen — KWin lowers an inactive fullscreen window below the
        # focused one, so a preview raised without an activation token
        # (from the daemon, not a click) would vanish behind other windows.
        self.fit_overlay()
        self.show()
        self.raise_()
        self.activateWindow()

    def _show_view(self, path: str, view: str, mime: str):
        """The preview of a regular file, by the view route() chose."""
        {
            "anim": lambda: self.show_anim(path),
            "image": lambda: self.show_image(path),
            "pdf": lambda: self.show_pdf(path),
            "html": lambda: self.show_html(path),
            "video": lambda: self.show_media(path, video=True),
            "audio": lambda: self.show_media(path, video=False),
            "epub": lambda: self.show_epub(path),
            "font": lambda: self.show_font(path),
            "archive": lambda: self.show_archive(path, mime),
            "sheets": lambda: self.show_sheets(path, mime),
            "office": lambda: self.show_office(path, mime),
            "markdown": lambda: self.show_markdown(path),
            "text": lambda: self.show_text(path),
            "fallback": lambda: self.show_fallback(path, mime),
        }[view]()

    def info_tools(self, view: str) -> list:
        """The tools "More info…" would use for a view, by name; [] hides
        the button. Looked up once per view: the jail's binds are fixed when
        the workers start, so a tool installed later needs a restart anyway."""
        if view not in self._info_tools:
            self._info_tools[view] = info_tool_names(view, info_tool_exists)
        return self._info_tools[view]

    def toggle_info(self):
        """The titlebar's "More info…": the file's information, and back."""
        path = self.current_path
        if not path:
            return
        self.show_file(path, info=not self._info_shown)

    def route(self, path: str) -> tuple:
        """(view, MIME type) for a file: which show_*() previews it.

        Asked by show_file() and by the prefetch, which must warm exactly
        what show_file() will then look for.

        This routing is the sandbox enforcement point. Every view below
        hands the file to a jailed worker (show_image, show_pdf, show_anim,
        show_media) or reads plain bytes (text/fallback). The one exception
        is HTML, which QtWebEngine parses in its own Chromium renderer
        sandbox rather than in our jail; QUICKVIEW_STRICT_SANDBOX=1 drops it
        to the source view for anyone who would rather not rely on that.
        """
        mime = self.mime_db.mimeTypeForFile(path).name()
        ext = os.path.splitext(path)[1].lower()
        allow_webengine = os.environ.get("QUICKVIEW_STRICT_SANDBOX") != "1"
        if mime in ANIM_MIMES:
            return "anim", mime
        if mime.startswith("image/") or ext in LAYERED_EXTENSIONS:
            return "image", mime
        if mime == "application/pdf" or (
            ext in AI_EXTENSIONS and self.is_pdf(path)
        ):
            return "pdf", mime
        if (mime == "text/html" or ext in (".html", ".htm")) and allow_webengine:
            return "html", mime
        if mime.startswith("video/"):
            return "video", mime
        if mime.startswith("audio/"):
            return "audio", mime
        if mime in EPUB_MIMES or ext in EPUB_EXTENSIONS:
            return "epub", mime
        if mime in FONT_MIMES or ext in FONT_EXTENSIONS:
            return "font", mime
        if mime in ARCHIVE_MIMES or ext in ARCHIVE_EXTENSIONS:
            return "archive", mime
        if mime in SPREADSHEET_MIMES or ext in SPREADSHEET_EXTENSIONS or (
            mime in LEGACY_SPREADSHEET_MIMES and self.office_suite_in_use()
        ):
            return "sheets", mime
        if mime in OFFICE_MIMES or (
            mime in SUITE_ONLY_MIMES and self.office_suite_in_use()
        ):
            return "office", mime
        if mime in MARKDOWN_MIMES or ext in MARKDOWN_EXTENSIONS:
            return "markdown", mime
        if mime.startswith("text/") or ext in TEXT_EXTENSIONS:
            return "text", mime
        return "fallback", mime

    def is_pdf(self, path: str) -> bool:
        """Does this file start with %PDF?

        Illustrator has written PDF-compatible .ai files by default since
        version 9 — the artwork is in there as PDF pages, which the existing
        page view renders for free. Older, PostScript-only .ai files are not,
        and get the metadata card as before. Reading four bytes is a sniff
        rather than a parse, so it does not put a decoder back in the daemon;
        QPdfDocument still runs in the jail like every other one.
        """
        try:
            fd = os.open(path, os.O_RDONLY | os.O_CLOEXEC | os.O_NONBLOCK)
        except OSError:
            return False
        try:
            return (stat.S_ISREG(os.fstat(fd).st_mode)
                    and os.read(fd, 4) == b"%PDF")
        except OSError:
            return False
        finally:
            os.close(fd)

    def show_message(self, text: str):
        label = QLabel(text)
        # Messages carry paths and error texts: plain text, not markup.
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setAlignment(Qt.AlignCenter)
        label.setWordWrap(True)
        self.content.addWidget(label)
        self.set_panel_size(520, 320)

    def show_fallback(self, path: str, mime: str):
        info = QFileInfo(path)
        icon = self.icon_provider.icon(info)
        wrap = QWidget()
        lay = QVBoxLayout(wrap)
        lay.setAlignment(Qt.AlignCenter)
        pic = QLabel()
        pic.setAlignment(Qt.AlignCenter)
        pic.setPixmap(icon.pixmap(128, 128))
        details = QLabel(
            f"<div align='center'>"
            f"<b>{html.escape(info.fileName())}</b><br><br>"
            f"{html.escape(mime)}<br>"
            f"{human_size(info.size())}<br>"
            f"Modified {info.lastModified().toString('yyyy-MM-dd hh:mm')}"
            f"</div>"
        )
        details.setTextFormat(Qt.RichText)
        lay.addWidget(pic)
        lay.addWidget(details)
        self.content.addWidget(wrap)
        self.set_panel_size(520, 360)


def is_regular_file(path: str) -> bool:
    """A regular file, following symlinks: the only kind that is previewed."""
    try:
        return stat.S_ISREG(os.stat(path).st_mode)
    except OSError:
        return False


def connect_to_daemon() -> QLocalSocket | None:
    sock = QLocalSocket()
    sock.connectToServer(SOCKET_PATH)
    if not sock.waitForConnected(300):
        return None
    return sock


def forward_to_running_instance(paths: list) -> bool:
    sock = connect_to_daemon()
    if sock is None:
        return False
    # Already-normalized absolute paths, sent through the same request
    # format the other clients use; normalize_arg is idempotent on them,
    # so the daemon re-running it is a no-op.
    sock.write(ipc.encode_request(os.getcwd(), paths))
    sock.flush()
    sock.waitForBytesWritten(500)
    sock.disconnectFromServer()
    return True


def daemon_already_running() -> bool:
    sock = connect_to_daemon()
    if sock is None:
        return False
    sock.disconnectFromServer()
    return True


def systemd_listener(environ=os.environ, pid: int = None, fd: int = 3):
    """The listening socket systemd handed this process, or None.

    Socket activation (sd_listen_fds(3)): systemd binds the socket itself,
    keeps it open across restarts of the service, and starts the service
    on the first connection, passing the socket as descriptor 3. It is
    ours only if LISTEN_PID names this process. The variables are cleared
    so nothing started from here believes it was passed a socket too.
    """
    if environ.get("LISTEN_PID") != str(pid or os.getpid()):
        return None
    try:
        count = int(environ.get("LISTEN_FDS", "0"))
    except ValueError:
        return None
    for name in ("LISTEN_PID", "LISTEN_FDS", "LISTEN_FDNAMES"):
        environ.pop(name, None)
    if count < 1:
        return None
    try:
        sock = socket.socket(fileno=fd)
    except OSError:
        return None
    if sock.family != socket.AF_UNIX or sock.type != socket.SOCK_STREAM:
        sock.detach()  # not ours to close
        return None
    sock.setblocking(False)
    os.set_inheritable(fd, False)  # never into a worker
    return sock


def accept_from(listener: socket.socket, handle, parent):
    """Serve a listening socket systemd owns, handing each connection to
    handle() as a QLocalSocket — the same thing QLocalServer would give.

    Not QLocalServer.listen(descriptor): Qt then removes the socket file
    when the server closes, as it would one it had created, which leaves
    systemd listening on a path nobody can reach — every Space press
    after the first idle exit would go unanswered. Accepting here leaves
    the file alone. Returns the notifier, which must be kept alive.
    """
    def accept_all():
        while True:
            try:
                conn, _addr = listener.accept()
            except BlockingIOError:
                return
            except OSError as exc:
                log.warning("accept failed: %s", exc)
                return
            local = QLocalSocket(parent)
            if local.setSocketDescriptor(conn.detach()):
                handle(local)
            else:
                local.deleteLater()

    notifier = QSocketNotifier(listener.fileno(), QSocketNotifier.Type.Read,
                               parent)
    notifier.activated.connect(accept_all)
    return notifier


OPTIONS = ("--clear-cache", "--daemon", "--settings")


def parse_args(args: list):
    """QuickView's options, and the files: (options, files).

    After "--" every argument is a file, so a file named "--settings" can
    be opened too."""
    options, files = set(), []
    for i, arg in enumerate(args):
        if arg == "--":
            files += args[i + 1:]
            break
        if arg in OPTIONS:
            options.add(arg)
        else:
            files.append(arg)
    return options, files


def qt_argv(argv: list) -> list:
    """What Qt gets of the command line: the program's name alone.

    Qt reads options of its own from argv (-platformpluginpath, -plugin,
    -stylesheet…), and the arguments here are file names, which a shell
    glob takes from a folder anyone may have filled."""
    return argv[:1]


def main():
    options, args = parse_args(sys.argv[1:])
    if "--clear-cache" in options:
        clear_cache()
        return 0
    daemon = "--daemon" in options
    settings = "--settings" in options

    paths = [ipc.normalize_arg(raw) for raw in args]
    if not paths and not daemon and not settings:
        print(__doc__)
        return 1

    # Fail with a clear message instead of letting QApplication abort —
    # e.g. the systemd unit started before the session env was imported,
    # or `systemctl --user start` from an SSH login. RestartSec in the
    # unit paces the retries so this can't trip the start limit.
    if not (
        os.environ.get("DISPLAY")
        or os.environ.get("WAYLAND_DISPLAY")
        or os.environ.get("QT_QPA_PLATFORM")
    ):
        print(
            "quickview: no DISPLAY or WAYLAND_DISPLAY — graphical session "
            "not up yet?",
            file=sys.stderr,
        )
        return 1

    # QtWebEngine (HTML previews) is imported lazily on first use, which Qt
    # only allows if contexts are shareable from the start.
    QGuiApplication.setAttribute(Qt.AA_ShareOpenGLContexts)
    # Ni una opción de Qt desde la línea de comandos: son nombres de archivo.
    app = QApplication(qt_argv(sys.argv))
    if settings:
        # A window of its own, in the desktop's style rather than the
        # panel's pinned Fusion below. It only writes the config file; a
        # running daemon applies that by itself.
        import settings_dialog
        return settings_dialog.run()
    # Draw with Qt's own style, not the desktop's. The panel is painted
    # entirely by the stylesheets below, so a third-party QStyle has nothing
    # to contribute here — but it can still act on the window, and some do:
    # Kvantum reads blurring/blur_translucent from its theme and asks KWin
    # to blur behind any translucent window, which turns the overlay's
    # WA_TranslucentBackground (there for the rounded corners and the drop
    # shadow) into a blur over the whole desktop, and reduce_window_opacity
    # makes the deliberately opaque panel see-through.
    #
    # This only became visible when the installer started preferring a
    # system PySide6: a bundled Qt cannot see /usr/lib/qt6/plugins, so it
    # always fell back to Fusion. Pinning it keeps the two installs
    # identical. Colours are unaffected — panel_theme = breeze follows the
    # Plasma scheme through QApplication.palette(), which the platform
    # theme still provides.
    app.setStyle("Fusion")
    app.setApplicationName("QuickView")
    # Closing the panel only hides it: whether the process then exits is
    # daemon_mode's decision (QuickView.manage_lifetime), not Qt's.
    app.setQuitOnLastWindowClosed(False)

    # Started by systemd's socket, the instance already is the single one:
    # the checks below would connect to that very socket and conclude that
    # another daemon is running — and exit, over and over.
    listener = systemd_listener()
    # Single instance: forward the paths to a running viewer, which toggles
    # or switches the preview — like pressing Space again in Finder.
    if listener is None:
        if paths and forward_to_running_instance(paths):
            return 0
        if daemon and not paths and daemon_already_running():
            return 0

    setup_logging()
    log.info("daemon starting (pid %d), logging to %s", os.getpid(), LOG_FILE)
    # A commented template, so the settings are discoverable without going
    # to the README. Only ever created, never rewritten.
    if config.write_default_if_missing():
        log.info("wrote default settings to %s", config.CONFIG_FILE)

    viewer = QuickView()
    viewer.watch_settings()

    def handle(conn):
        # A large selection arrives in several chunks; accumulate until the
        # client closes its end (that close is the message framing) instead
        # of acting on the first readyRead and truncating the path list.
        buf = bytearray()

        def on_ready():
            buf.extend(bytes(conn.readAll()))

        def on_done():
            buf.extend(bytes(conn.readAll()))
            conn.deleteLater()
            new_paths = ipc.decode_request(bytes(buf))
            if not new_paths:
                return
            if (
                len(new_paths) == 1
                and viewer.isVisible()
                and viewer.current_path
                # realpath, so re-triggering through a symlink still toggles
                and os.path.realpath(new_paths[0])
                == os.path.realpath(viewer.current_path)
            ):
                viewer.dismiss("same path sent again")
            else:
                viewer.show_files(new_paths)

        conn.readyRead.connect(on_ready)
        conn.disconnected.connect(on_done)

        def on_guard_timeout():
            # The message is incomplete by definition here — detach on_done
            # first so the forced close drops the buffer instead of acting
            # on a truncated path list.
            conn.disconnected.disconnect(on_done)
            conn.abort()
            conn.deleteLater()

        # A client that never closes must not hold the slot open forever;
        # the timer dies with conn, so it can't fire on a deleted socket.
        guard = QTimer(conn)
        guard.setSingleShot(True)
        guard.timeout.connect(on_guard_timeout)
        guard.start(2000)

    if listener is not None:
        log.info("started by systemd on %s", SOCKET_PATH)
        notifier = accept_from(listener, handle, app)  # noqa: F841 — kept alive
    else:
        # A name containing '/' makes QLocalServer use it as the literal
        # socket path instead of placing it in QDir::tempPath(), keeping the
        # location independent of TMPDIR and identical to what client.py
        # computes.
        QLocalServer.removeServer(SOCKET_PATH)
        server = QLocalServer(app)
        if not server.listen(SOCKET_PATH):
            # Without the socket every later invocation spawns another
            # daemon; better to fail loudly and let systemd retry.
            log.error(
                "cannot listen on %s: %s", SOCKET_PATH, server.errorString()
            )
            return 1

        def on_connection():
            conn = server.nextPendingConnection()
            if conn is not None:
                handle(conn)

        server.newConnection.connect(on_connection)
    # Boot the first workers now, while the user is still reaching for the
    # keyboard: the ~150 ms Qt import in the jail is what previews used to
    # wait on, and a resident daemon can pay it ahead of time.
    QTimer.singleShot(0, viewer.pool.prime)
    app.aboutToQuit.connect(viewer.pool.shutdown)
    viewer.manage_lifetime()
    if paths:
        viewer.show_files(paths)
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
