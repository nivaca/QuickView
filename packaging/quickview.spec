# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.
#
# Build with packaging/build-rpm.sh, which makes the source tarball.

# The one compiled file is the fast-path client, built with plain rustc and
# stripped; there is no debug information to split out of it.
%global debug_package %{nil}

# Marks the daemon and the Dolphin watch to be restarted by every logged-in
# user's systemd, as systemd-update-helper mark-restart-user-units does,
# but skipping a unit the user masked: systemd refuses to mark one, and
# says so on every upgrade.
%global mark_restart_user_units \
if [ -d /run/systemd/system ]; then \
    for user in $(systemctl list-units 'user@*' --legend=no 2>/dev/null | awk 'match($0, /user@[0-9]+[.]service/) { print substr($0, RSTART + 5, RLENGTH - 13) }'); do \
        for unit in quickview.service quickview-dolphin-watch.service; do \
            case "$(systemctl --user -M "$user@" is-enabled "$unit" 2>/dev/null)" in \
                masked|masked-runtime) continue ;; \
            esac \
            SYSTEMD_BUS_TIMEOUT=15s systemctl --user -M "$user@" set-property "$unit" Markers=+needs-restart >/dev/null 2>&1 || : \
        done \
    done \
fi

Name:           quickview
Version:        1.4.1
Release:        1%{?dist}
Summary:        Quick Look style file previewer for KDE Plasma

License:        GPL-3.0-or-later
URL:            https://github.com/nivaca/QuickView
# Shown by rpm -qi and dnf info; set here so Copr's own defaults
# ("Fedora Copr - user nivaca", no packager) do not replace them.
Packager:       Nicolas Vaughan <nicolasvaughan@proton.me>
Vendor:         Nicolas Vaughan
Source0:        %{name}-%{version}.tar.gz

BuildRequires:  python3-devel
BuildRequires:  rust
BuildRequires:  systemd-rpm-macros
BuildRequires:  desktop-file-utils

Requires:       python3 >= 3.15
Requires:       python3-pyside6
Requires:       python3-pygments
# The Dolphin watch's notification, with its "Restart Dolphin" button.
Requires:       /usr/bin/notify-send
# Every parser runs in a bubblewrap jail; without it nothing is previewed.
Requires:       bubblewrap
%{?systemd_requires}
# Selecting a PDF's text: pdftotext gives each word's box quickly and in
# reading order. Without it QtPdf is used, which is several times slower.
Recommends:     poppler-utils

# Optional: archive listings beyond zip and tar, and exact office layout
# (QuickView also finds the Flathub LibreOffice on its own).
Suggests:       bsdtar
Suggests:       7zip
Suggests:       unrar
Suggests:       libreoffice-writer
Suggests:       libreoffice-impress
Suggests:       libreoffice-calc

%description
Select a file in Dolphin, press Space, and a floating preview panel
appears, as in macOS's Quick Look: images, PDFs, EPUB books, Markdown,
office documents, spreadsheets, archives, audio, video, HTML and source
code with syntax highlighting. Every parser runs in a bubblewrap jail
with no network and no filesystem. A small daemon keeps Qt loaded so a
preview appears in ~50 ms; systemd starts it on the first preview, and
by default it exits when idle.

%prep
%autosetup -n %{name}-%{version}

%build
rustc -O -C strip=symbols -C panic=abort --edition 2021 \
    -o quickview-client client.rs

%install
# The application: the top-level modules and the renderers package. Not
# the tests, tools or docs.
install -d %{buildroot}%{_datadir}/%{name}/renderers
install -pm 0644 *.py %{buildroot}%{_datadir}/%{name}/
# install.py and uninstall.py are for a checkout, not for the package.
rm %{buildroot}%{_datadir}/%{name}/install.py %{buildroot}%{_datadir}/%{name}/uninstall.py
install -pm 0644 renderers/*.py %{buildroot}%{_datadir}/%{name}/renderers/
# Compiled now: the jail binds /usr read-only, so a worker could never
# write its own bytecode, and would compile every module on every start.
%py_byte_compile %{python3} %{buildroot}%{_datadir}/%{name}

install -Dpm 0755 quickview-client \
    %{buildroot}%{_libexecdir}/%{name}/quickview-client
install -d %{buildroot}%{_bindir}
sed -e 's|@LIBEXECDIR@|%{_libexecdir}/%{name}|' \
    -e 's|@DATADIR@|%{_datadir}/%{name}|' \
    packaging/quickview-launcher.in > %{buildroot}%{_bindir}/quickview
chmod 0755 %{buildroot}%{_bindir}/quickview

install -d %{buildroot}%{_userunitdir}
sed -e 's|@PYTHON@|%{python3}|' -e 's|@APPDIR@|%{_datadir}/%{name}|' \
    packaging/quickview.socket.in > %{buildroot}%{_userunitdir}/quickview.socket
sed 's|@QUICKVIEW@|%{_bindir}/quickview|' packaging/quickview.service.in \
    > %{buildroot}%{_userunitdir}/quickview.service
sed -e 's|@PYTHON@|%{python3}|' -e 's|@APPDIR@|%{_datadir}/%{name}|' \
    packaging/quickview-dolphin-watch.service.in \
    > %{buildroot}%{_userunitdir}/quickview-dolphin-watch.service
install -Dpm 0644 packaging/80-quickview.preset \
    %{buildroot}%{_userpresetdir}/80-quickview.preset

install -d %{buildroot}%{_datadir}/applications
sed 's|"@DIR@/bin/quickview"|%{_bindir}/quickview|' quickview-settings.desktop \
    > %{buildroot}%{_datadir}/applications/quickview-settings.desktop
# KDE runs a service menu only if the file is executable.
install -d %{buildroot}%{_datadir}/kio/servicemenus
sed 's|"@DIR@/bin/quickview"|%{_bindir}/quickview|' quickview-servicemenu.desktop \
    > %{buildroot}%{_datadir}/kio/servicemenus/quickview-servicemenu.desktop
chmod 0755 %{buildroot}%{_datadir}/kio/servicemenus/quickview-servicemenu.desktop

%check
desktop-file-validate %{buildroot}%{_datadir}/applications/quickview-settings.desktop
# Every module imports nothing at load time that the build lacks; compile
# them all, and make sure no template placeholder was left behind.
%{python3} -m compileall -q %{buildroot}%{_datadir}/%{name}
! grep -rl '@[A-Z]*@' %{buildroot}%{_bindir} %{buildroot}%{_userunitdir} \
    %{buildroot}%{_datadir}/applications %{buildroot}%{_datadir}/kio

# An upgrade from a version without the Dolphin watch: %%systemd_user_post
# enables new units only on a first install, so the watch is enabled here,
# once, by the presets (80-quickview.preset). It runs from the next login.
%pre
if [ $1 -ge 2 ] && [ ! -e %{_userunitdir}/quickview-dolphin-watch.service ]; then
    mkdir -p %{_localstatedir}/lib/rpm-state/%{name}
    touch %{_localstatedir}/lib/rpm-state/%{name}/enable-dolphin-watch
fi

%post
%systemd_user_post quickview.socket quickview-dolphin-watch.service
if [ -e %{_localstatedir}/lib/rpm-state/%{name}/enable-dolphin-watch ]; then
    systemctl --no-reload --global preset quickview-dolphin-watch.service >/dev/null 2>&1 || :
    rm -rf %{_localstatedir}/lib/rpm-state/%{name}
fi
if [ $1 -ge 2 ]; then
%{mark_restart_user_units}
fi

%preun
%systemd_user_preun quickview.socket quickview-dolphin-watch.service

# An upgrade restarts a running daemon, so it runs the new code at once
# rather than at the next login. %postun runs from the package being
# replaced, so the new one also marks it here, which covers an upgrade
# from a version without the %postun. Only a running unit is restarted,
# and a masked one is left alone (%%mark_restart_user_units, above).
%postun
if [ $1 -ge 1 ]; then
%{mark_restart_user_units}
fi

%files
%license LICENSE
%doc README.md CHANGELOG.md
%{_bindir}/quickview
%{_libexecdir}/%{name}/
%{_datadir}/%{name}/
%{_userunitdir}/quickview.socket
%{_userunitdir}/quickview.service
%{_userunitdir}/quickview-dolphin-watch.service
%{_userpresetdir}/80-quickview.preset
%{_datadir}/applications/quickview-settings.desktop
%dir %{_datadir}/kio
%dir %{_datadir}/kio/servicemenus
%{_datadir}/kio/servicemenus/quickview-servicemenu.desktop

%changelog
* Sat Jan 02 2027 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.4.1-1
- More .xls files open as a grid
- A binary .xls with a zip embedded near its end was taken for an xlsx
  and lost its grid; its own signature is now checked first

* Sat Jan 02 2027 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.4.0-1
- SVG drawings are previewed as vectors
- An SVG that would be lost on the panel (black on the dark one, white
  on a light one) gets a backing of the opposite tone (view_image.py
  backing_for)
- An SVG that cannot be drawn, because it is half saved or its XML has
  an error, shows its highlighted source in place of the metadata card

* Fri Jan 01 2027 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.3.2-1
- The documentation was revised, in English and in Spanish: plainer
  wording, no contractions, and curly quotes in the Spanish

* Thu Dec 31 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.3.1-1
- Font previews: where strokes cross (in variable fonts and other fonts
  whose glyphs overlap their contours), the specimen pages showed white
  holes; the outlines are now filled with the nonzero winding rule
  (renderers/fonts.py _outline)

* Tue Dec 29 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.3.0-1
- Fonts
- More info…
- Upgrading the RPM no longer prints "Failed to set unit properties on
  quickview-dolphin-watch.service: Unit … is masked" for a user who
  masked the Dolphin watch: the package marks the daemon and the watch
  to restart itself, and skips a masked unit
- A text document with comments shows its pages with a LibreOffice built
  without a GUI too (the -nogui packages of Debian and Ubuntu): those
  cannot put the comments in the margin and refused the whole PDF, so
  the preview fell back to the built-in layout; now the pages come
  without the margin

* Tue Dec 29 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.2.4-1
- File names and a document's titles are shown as text, never as markup
- The thumbnail embedded in an office document (docProps/thumbnail.jpeg
  and the like) is decoded and encoded again as PNG in the jail, at most
  2048 px a side; the daemon used to decode the document's own bytes
- Qt no longer reads options from the command line: quickview * in a
  folder with files named -platformpluginpath and the like could make it
  load a plugin from there
- The preview cache (~/.cache/quickview) and the logs
  (~/.local/share/quickview) are readable by their owner alone: folders
  0700, files 0600, those an older version left open included
- Without XDG_RUNTIME_DIR (or with a relative one), the daemon's socket
  is in /run/user/UID, never in /tmp, where another account could create
  it first and receive the paths of the files previewed
  (ipc.runtime_dir, install.py, client.rs)
- The HTML preview refuses links of unknown schemes (smb:, mailto:,
  another program's own) and any navigation to a page that is not local:
  a click in a hostile page used to hand such a link to the desktop
- A file rewritten with the same size and its old modification time put
  back (touch -d) no longer shows the previous file's cached preview:
  the cache key also holds the change time and the inode
- Log messages stay on one line: a newline or another control character
  in a file name or in a worker's error is written as \x0a and the like
  in quickview.log and the journal, so a name cannot add a line of its
  own; bytes that are not UTF-8 are written as \udcNN
- A % in a setting (reading_font = 100%) no longer stops the settings,
  and the daemon with them, from loading; a quickview.conf that is not
  UTF-8 gives the defaults instead of an error, and saving from the
  settings window keeps its bytes
- Releases: packaging/release.py checks again, right before and right
  after build-rpm.sh, that the tree is clean and at the tag, so a file
  written during the tests cannot go into signed packages that differ
  from the tag; build-rpm.sh refuses a symbolic link among the files,
  whose target the ZIP would have packed
- The check of a published release compares the public key and
  SHA256SUMS that GitHub serves with the ones made here, byte for byte,
  instead of trusting the downloaded pair; rpmkeys -K must say "digests
  signatures OK", in release.py and build-rpm.sh, not only exit with 0
- Fixed versions of what the release and the tests fetch: release.py
  runs ruff@0.17.8; the CI workflow only reads the repository
  (permissions: contents: read, no stored credentials), its actions are
  pinned to commits, and it installs PySide6 6.12.0, Pygments 2.21.0 and
  ruff 0.17.8
- A worker's reply nested thousands of levels deep, or an error that is
  not text, fails the job cleanly instead of raising inside Qt and
  waiting for the watchdog; the player opens the media file as
  SandboxJob does, refusing a FIFO put in its place instead of blocking
  the window
- install.py gives pkill -f the checkout's folder as a literal, when
  installing and uninstalling: a |, . or + in its name was read as a
  regex, and could stop other programs than this checkout's daemon

* Sat Dec 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.2.3-1
- Page Down and Page Up scroll the document
- ./install.py stopped with "Failed to enable unit … is masked" when the
  Dolphin watch (quickview-dolphin-watch.service) had been masked by
  hand

* Thu Dec 10 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.2.2-1
- The settings window remembers its tab

* Wed Dec 09 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.2.1-1
- The release script (packaging/release.py) makes the tag with
  nicolasvaughan@proton.me, the address of the signing key, as the
  tagger's, so that GitHub shows the tag as verified; the commits keep
  their own address
- The install scripts are in Python: install.py and uninstall.py take
  the place of install.sh and uninstall.sh, with the same options
  (--pip-qt, and --purge to remove the settings and .venv too), the same
  messages and the same files written, so a checkout installed with the
  old scripts is updated or removed by the new ones

* Fri Dec 04 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.2.0-1
- Comments in text documents
- One setting for the comments

* Tue Dec 01 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.1.1-1
- Releases are published on GitHub only; the Codeberg repository is no
  longer kept up to date, and packaging/release.py has no Codeberg steps
- packaging/release.py builds the source RPM on Copr before pushing
  anything: main and the tag reach GitHub, and the release is made
  there, only after Copr has built it and serves the new version

* Tue Dec 01 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.1.0-1
- tools/zenodo.py: the description of the deposit is now the whole
  README of the tag, in HTML
- Comments in PDFs
- A deposit for Zenodo
- packaging/release.py publishes the release on Codeberg through
  Codeberg's API (packaging/codeberg.py, with tea's token or
  $CODEBERG_TOKEN), no longer with tea, which timed out on the TLS
  handshake and could not replace a file
- Dolphin's menu entries in a submenu
- tools/zenodo.py: the description of the deposit leaves out the line
  that points to the README in other languages and the Screenshots
  section, whose images Zenodo does not show
- packaging/release.py now publishes each release on Zenodo
  (tools/zenodo.py upload --publish), instead of leaving a draft;
  --zenodo-draft still leaves one
- Only the RPM is kept in dist/
- The tests run at once

* Tue Nov 24 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.0.4-1
- No crash when the pointer moves over a web page
- HTML previews show their page again, not a white panel

* Sun Nov 22 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.0.3-1
- Every release signed

* Sat Nov 21 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.0.2-1
- The Dolphin watch no longer goes quiet after a notification you did
  not answer
- The Dolphin watch's notification is critical, so Plasma keeps it on
  screen until you choose **Restart Dolphin** or close it

* Sat Nov 21 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.0.1-1
- The open-source software QuickView uses, and their licenses

* Thu Nov 19 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 1.0.0-1
- An index sheet for a multi-file selection
- Select and copy text in office documents
- Dolphin's lost Space shortcut is noticed
- How QuickView was made
- Every build leaves its packages in dist/
- Releases carry the Zip bundle
- Also on Codeberg
- Uninstalling gives Space back to Dolphin
- The Dolphin shortcut lands in the right section
- A checkout in a folder with spaces installs properly
- Find shows the answer to the latest search only
- File names that are not UTF-8 are previewed
- A named pipe no longer freezes QuickView
- The daemon decodes only PNG and JPEG
- More of what the workers send is checked before use

* Sat Nov 14 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.5-1
- Python 3.15 or newer is required

* Sat Nov 14 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.4-1
- Python 3.13 or newer is required

* Fri Nov 13 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.3-1
- The RPM names its author

* Fri Nov 13 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.2-1
- Select and copy text in rendered Markdown and EPUB books

* Fri Nov 13 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.1-1
- "Space opens Quick Look" in Dolphin, kept that way

* Fri Nov 13 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.2.0-1
- Zoom

* Fri Nov 13 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.9-1
- build-rpm.sh --sign always signs with the project's key:

* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.8-1
- The release notes and the README credit the fork the same way as the
  About box:

* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.7-1
- The About box credits the fork first:

* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.6-1
- An About button in the settings window

* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.5-1
- Upgrading the RPM restarts a running daemon

* Thu Nov 12 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.4-1
- A PDF's text can be selected and copied, as in Quick Look
- A new signing key

* Wed Nov 11 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.3-1
- Space opens Quick Look in Dolphin without setting it up
- packaging/release.py VERSION makes a whole release
- The release RPMs are signed

* Wed Nov 11 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.2-1
- Optional OpenPGP signing in build-rpm.sh (--sign)
- A worker job's queued error no longer outlives the job
- Install instructions lead with the Copr repository

* Tue Nov 10 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.1-1
- The launcher starts quickview.socket on the first preview after
  installing, so no logout is needed
- GPL-3 notices in the launcher, the systemd units and the preset

* Tue Nov 10 2026 Nicolas Vaughan <nicolasvaughan@proton.me> - 0.1.0-1
- First package: runs on the system's Python, PySide6 and Pygments, with
  no virtualenv; socket-activated user units enabled by preset
