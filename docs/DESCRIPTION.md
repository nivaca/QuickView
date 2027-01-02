How QuickView was made
======================

QuickView is a file previewer for KDE Plasma in the manner of Quick Look
on macOS: you select a file in Dolphin, press Space, and a panel shows the
file at once, whatever it is (a photo, a PDF, a Word document, a book, a
video, source code, an archive), and Space again closes it.  Mustapha
Alioglou wrote the first versions between June and October 2026.  Nicolas
Vaughan made a fork of it in November 2026, and the fork is the program
described here, which reached version 1.0 on 19 November 2026.  Here I
explain how it was made, in twenty stages.

QuickView is free software, under the GNU General Public License, version 3
or later.  It is written with PySide6, the Python binding of Qt 6 (LGPL
3.0), whose QtPdf module renders the PDFs with PDFium (BSD); Pygments
(BSD-2-Clause) colours the source code; bubblewrap (LGPL 2.0 or later) makes
the jail in which every file is read.  Two external programs are used when
they are installed, and never linked: `pdftotext`, from Poppler (GPL 2.0 or
later), for the text of PDFs, and LibreOffice (MPL 2.0) for the exact layout
of office documents.  The full list of the open-source software QuickView
uses, and their licences, is in [THIRD-PARTY.md](THIRD-PARTY.md).

Nicolas Vaughan is Associate Professor of Literature at the School of Arts
and Humanities of the Universidad de los Andes, Bogotá, Colombia.

1. The original program
-----------------------

Mustapha Alioglou's program already had the shape it still has.  A daemon
keeps Qt loaded, so the panel appears in about 50 milliseconds, and a
small client, later rewritten in Rust, passes it the file Dolphin gives it
through a Unix socket.  The idea that matters most was there from the
first commit: the daemon never parses a file itself.  Every file is opened
once, and its descriptor is passed to a worker that runs inside a
bubblewrap jail, with no network, no home folder and a read-only system;
the worker decodes the file and sends back pixels or text.  A PDF made to
crash its parser crashes the worker, not the panel.

Over the summer the program learned to show images (also PSD, Krita and
Illustrator files), PDFs page by page, source code with colours, the
contents of archives, Word documents (first with its own layout, then
exactly through LibreOffice), slide decks, spreadsheets, EPUB books with
themes and a table of contents, Markdown, and video and sound with a
player.  It had a disk cache of rendered pages, a settings file, a second
theme that takes its colours from Plasma, and tests that ran on GitHub
Actions.

2. The fork, and a cleanup
--------------------------

I started the fork on 10 November 2026.  The first work was to make the
code easier to change.  The panel was one large module; I split it into a
module per kind of preview (`view_image.py`, `view_document.py`,
`view_office.py` and so on), mixed into one window.  The worker's jobs went
into a table of operations, and the decoders into a package of their own,
`renderers/`.  The check that a worker's answer is still wanted (the user
may have moved to another file while the worker was working) was written
once, instead of in every view.

Some things were missing for my own use.  I have LibreOffice only from
Flathub, so the jail learned to run the Flatpak version inside itself,
with its own nested sandbox.  An office document now appears at once with
the quick layout, and LibreOffice's pages replace it when they are ready,
about a second later.  The neighbours of the file shown, in the folder or
in the selection, are rendered in advance, so the arrows move to the next
file without waiting.  The settings now apply when the file is saved,
without a restart.

3. Running on demand, and a package
-----------------------------------

A daemon that is always loaded costs about 130 MB.  So QuickView is now
started by systemd the first time Space is pressed, through a socket that
is always open, and it can exit when it has been idle for a while; a
setting chooses between this, staying loaded, or exiting after each
preview.  A settings window, with tabs, replaced the editing of the file
by hand, and an About box says who made what.

Then came the package.  `packaging/build-rpm.sh` builds an RPM for
Fedora, signed with my key, and `packaging/release.py` makes a whole
release in one command: it checks that everything is ready, changes the
version, builds and signs the packages, publishes them on GitHub and on
Codeberg, downloads them again to check the signatures as `dnf` would, and
builds them on Copr, from where `dnf upgrade` keeps QuickView current.  An
upgrade restarts a running daemon, so the new code runs at once.  Each
build also leaves the RPM in `dist/`, and nothing else; a Zip bundle of
the program goes to `build/release/`, which the release script deletes once
it is published.  The program requires Python 3.15 or later.

4. Space in Dolphin
-------------------

A Dolphin service menu cannot bring its own shortcut: Dolphin keeps those
in the user's copy of its settings, `dolphinui.rc`.  So
`dolphin_shortcut.py` writes "Space opens Quick Look" there when QuickView
starts, and moves Dolphin's own Selection Mode off Space, but only while it
still has its default; a shortcut the user chose is never changed.

This was not enough, and the shortcut kept getting lost.  Reading
Dolphin's source showed why: Dolphin 26.08 forgets the shortcuts of
service menus in its open windows whenever its settings are applied, even
without changes, and saving its shortcuts window afterwards writes the
loss to the file.  The developers of Dolphin fixed it for 26.12.  Until
then, QuickView does two things.  At each login it gives Space back to
Quick Look if the file lost it, unless Space was given to something else.
And a small background service listens for the two moments in which
Dolphin loses the shortcut (signals that Dolphin itself sends on the
session bus) and shows a notification with a button to restart Dolphin,
which closes each window as its own close button would.  With Dolphin
26.12 the service exits at once.  Uninstalling takes the shortcut out
again and gives Space back to Selection Mode.

5. Selecting text
-----------------

The pages of a PDF are pictures, so to select their text QuickView has to
know where each word is.  The jail runs Poppler's `pdftotext
-bbox-layout`, which gives each word of a page with its box, in reading
order, in about 25 milliseconds; QtPdf is used when Poppler is missing.
The text of a page is asked for only when the mouse presses on it.  The
daemon checks every offset and every box before using them
(`text_select.py`), and works out the line and paragraph breaks from the
position of the lines, so a list is not copied with empty lines between
its items.

Markdown files and EPUB books are also shown as pages, laid out by Qt.
For them the jail lays the text out again, with the same width, font and
colours, and reads each word's box from that layout, so the daemon uses
the same selection code.  Office documents use whichever layout drew
their pages: the text of the PDF that LibreOffice makes of them, or Qt's
layout.  Since a LibreOffice conversion takes about a second, all the
pages come back at once, and only the first press waits.  Plain text and
code were always selectable.

6. Zoom
-------

Ctrl and the plus and minus keys, or Ctrl and the mouse wheel, zoom from
25% to 400%.  A zoomed photo is decoded again in the jail at its new size,
never past the original, so it stays sharp; the pages on screen are
rendered again at the new resolution, and those scrolled away go back to
their normal size, so a long reading at 400% does not fill the memory.
The text selection and the search highlights follow the zoom, and the
point under the pointer stays still.

7. Towards 1.0
--------------

With several files selected, the arrows already moved through the
selection.  Version 1.0 adds Quick Look's index sheet: Ctrl+Enter, or a
button, shows all the selected files as thumbnails.  The thumbnails are
the ones Dolphin has already made, read from the freedesktop cache only
while they match the file, or for images, decoded in the jail.

Before 1.0 the whole program was reviewed, and some real problems were
found and corrected.  The worst was that the daemon decoded some images
(the embedded thumbnail of a slide deck, the pages from the cache) with
Qt's automatic detection of the format, so a "thumbnail" that was really
a PDF or an SVG was parsed outside the jail; now the daemon decodes only
PNG and JPEG, by name.  A named pipe called `a.txt` froze the daemon, file
names that are not UTF-8 showed nothing, and a slow search could paint its
results on the next document.  More of what the workers send is now
checked before it is used.

8. After 1.0
------------

Version 1.0.1 only adds a document, `docs/THIRD-PARTY.md`, with the
open-source software QuickView uses and the licence of each.

Version 1.0.2 corrects the Dolphin watch, which had kept silent when it
should have spoken.  It showed one notification at a time and waited for
an answer before showing another.  But in Plasma a notification with a
button keeps waiting after its popup has faded into the history, so if
the first was not answered (because Dolphin had been restarted by hand,
for instance), every later loss of the shortcut passed without a word.
I found it by sending the watch a false signal from Dolphin while a
notification waited: nothing was logged and nothing appeared.  Now a new
loss replaces the waiting notification with a fresh one, and the
notification is critical, so Plasma keeps it on screen until it is
answered.

9. Every release signed
-----------------------

The RPMs were signed from the start, and the release script checked them
after downloading them back from GitHub, but the Zip bundle and the tag
went out with nothing to show where they came from.  Now a release signs
everything with the same key: a detached signature for each file (both
RPMs too, so that gpg can check them where there is no `rpm`), a list of
their SHA-256 sums with its own signature, and the tag, signed by git and
checked at once.  A signature nobody checks proves little, so
`packaging/sign_release.py` checks each one before anything is pushed,
the way a user would, in a keyring of its own that holds only the public
key published with the files; after publishing, the script checks them
again on the files it downloads from GitHub.  A file changed after
signing, or a published key that is not the one that signed, stops the
release.  The tests sign with a key made for them, in a folder of their
own, never with mine.  Later the release went to Codeberg through
Codeberg's own API instead of `tea`, its command-line client, which
sometimes waited for ever on the TLS handshake and could not replace a
file already attached.

10. Two faults in the HTML view
-------------------------------

Version 1.0.4 corrects two faults of the HTML preview.  In 1.0.3 the
daemon crashed as soon as the mouse passed over one.  The cause was in
the zoom of stage 6: to catch Ctrl and the wheel before a text box or a
web page used it for its own zoom, I had put an event filter on the whole
application.  PySide must wrap in Python every object whose events go
through such a filter, and a web view is full of Qt Quick objects made in
C++; wrapping one of them crashed it, with PySide 6.11 as with 6.12.  A
script of twenty lines was enough to show it, without QuickView.  The
filter now sits on the widgets of the preview window only, and on each
new widget once it is polished.

With the crash gone, a second fault appeared that the first had hidden:
the page was white.  Qt drew it well (a picture of the panel taken by Qt
had the text), but the screen did not, so I compared real screenshots.
A bare web view showed its page, and the same view under the panel's drop
shadow, a `QGraphicsDropShadowEffect`, showed white: the effect composes
an image of the panel in which the Qt Quick drawing of the page is
missing.  The shadow is now switched off while an HTML page shows.

11. Comments in PDFs
--------------------

A PDF with comments came out of the preview without them.  The comments that
a PDF reader adds (a highlight, a rectangle, a note, a text box) are not
part of the page: they are kept apart from it, as annotations, each with its
own drawing, until somebody flattens them into the page.  QtPdf draws the
annotations only when it is asked to, with a flag, and QuickView never
asked; so the page was right and the comments were missing.  The flag is now
set by default, and a setting, then called `pdf_annotations` (**Show
comments** in the settings window), can leave them out again.  The jailed
worker gets the setting with each job, and the pages with comments are
cached under another key than those without, so that changing the setting
never shows a page of the other kind.  A note shows only as its icon: its
text is in a popup, and to open it would mean reading the annotations and
drawing them myself.

To test it I wrote by hand a PDF of one empty page whose only mark is a red
square kept as an annotation: with the flag the middle of the page is red,
without it white.  I also compared, page by page, a set of PDFs with
comments of every kind rendered with the flag and without it.

12. GitHub only, and Copr first
-------------------------------

Until 1.1.0 a release went out to GitHub and to Codeberg, and Copr built
the package last, after the tag and both releases were already public.
Now the releases are on GitHub only: the repository on Codeberg is no
longer kept up to date, and the release script lost its Codeberg steps.
The order changed too.  The script builds the source RPM on Copr first,
waits, and checks that the repository of every chroot serves the new
version; only then does it push the tag and make the release on GitHub.
If the build fails, nothing has left the machine but the RPM sent to
Copr, and the script says how to undo the local commit and tag.

13. Comments in documents
-------------------------

After the PDFs, I wanted the comments of Word and ODF documents too.
QuickView shows such a document through a PDF that LibreOffice makes of
it, in the jail, and that PDF had no comments.  LibreOffice can print them
in the margin, as it does on paper when asked: each comment in a box at
the side, with its author and date, a line to the text it comments on,
and that text highlighted.  Its PDF filter takes the same option, and
`--convert-to` accepts a filter's options written in JSON, so the change
is in what QuickView asks for: for a text document
(`docx`, `odt`, `doc`, `rtf`), `pdf:writer_pdf_Export` with
`ExportNotesInMargin` on.  With it LibreOffice also put a note in the PDF,
which QuickView then drew as an icon over the commented line, so I turned
that off (`ExportNotes`).  The page comes out a little smaller, to make
room for the margin.  Slide decks are left as they were: that option is
Writer's, and the built-in layout has no comments to show.

The selectable text comes from the same conversion, so the words fall
where the page shows them, comments included, and the pages with comments
are cached apart from those without.  The PDF setting became one for both
kinds of document, `show_comments`.  The old name is still read, so a
settings file from 1.1 keeps its choice, and the settings window rewrites
the old line with the new name the first time it saves.

To test it I wrote by hand an `odt` and a `docx` of one sentence with one
comment, and converted each with LibreOffice, with and without the margin:
the comment's text and its author are in the first and not in the second.
I also ran the conversion inside the real jail, with LibreOffice from
Flathub, and looked at the two pages side by side.

14. The install scripts in Python
---------------------------------

Up to 1.2.0, QuickView was installed from a checkout by two shell
scripts, `install.sh` and `uninstall.sh`, about four hundred lines
together.  My other programs install with Python scripts, and I wanted
QuickView to do the same, so I wrote `install.py` and `uninstall.py` in
their place.  They take the same options (`--pip-qt` to install a private
PySide6, `--purge` to remove the settings and the virtualenv as well),
print the same messages and write the same files; `install.py
--uninstall` does what `uninstall.py` does, which only calls it.

The work was mostly in the small things the shell did without saying.
`sed` changes only the first placeholder of each line in the systemd
units, and one comment of a template carries a placeholder too, so the
new script does the same.  A `%` in the folder's name must be doubled for
systemd.  `set -e` ended the old script at the first command that failed,
except where a failure was allowed on purpose, and each of those places
had to keep its own rule.  Other things became simpler: the folder's
path no longer needs escaping for `sed`.  The package copies every `.py`
of the top folder, so the spec now leaves the two scripts out.

To be sure that nothing changed, I ran the old scripts and the new ones
one after the other, in the same temporary folders, with a home folder
of their own and with stand-ins for every command that would reach the
real session (`systemctl`, `pkill`, `setsid`, `rustc`, `pip`).  There
were six cases: a new install and a second one over it; an older
install, with the virtualenv made without the system packages and the
service menu as a symlink, then `--pip-qt` and `--purge`; a private
PySide6 in the virtualenv, and a launcher on the PATH that is not
QuickView's; a system without systemd; a virtualenv that lost its
`pyvenv.cfg`; and no bubblewrap.  I ran them again in a folder whose name
has `|`, `&`, `%` and a space.  `diff -r` found the written files the
same in every case, and the messages and the commands given to the
stand-ins were the same too, except for the name of the script in two
messages.  The new tests check the same files without running any
command.

One case came later, on my own computer.  I had masked the Dolphin watch
there, as it was of no use while I waited for a Dolphin with the fix,
and `install.py` stopped when `systemctl` refused to enable it.  A
masked unit is a link to `/dev/null` in place of the unit file, so the
script was also writing the unit into nothing, and the uninstaller,
which deletes the file, would have removed the mask.  Both now see the
link and leave it, and the install says so and goes on.

15. The settings window remembers its tab
-----------------------------------------

The settings window always opened on its first tab, Appearance, even
when I had closed it on another a moment before.  Now it opens on the tab
it was closed on.  Every way of closing it (OK, Cancel, Esc, the button
of the title bar) passes through the dialog's `done()`, so the tab is
saved there.  It is saved by a fixed name and not by its position, so
that a new tab or a change of order does not open the wrong one, and it
goes in a file of its own, `.settings-tab`, next to the settings file
and the window's lock file: it is the state of a window, not a setting,
and it has no place in `quickview.conf`.  A file that names no tab, or
that cannot be read or written, leaves the window on its first tab and
never keeps it from closing.

16. Page Down and Page Up
------------------------

A long document could only be scrolled with the mouse.  The page column
of a PDF is a scroll area, which knows Page Down, but when the panel
opens the keyboard's focus is on its close button, and the key went
nowhere.  Now the panel takes Page Down and Page Up itself, when no
part of it uses them, and moves the document by one
screen, the same step as the scroll area's own.  The page column comes
first, because the contents sidebar beside it is also a scroll area and
must not be the one that moves; then any other view with a scroll bar
(text, code, a sheet).  A web page keeps its JavaScript off, so it
cannot be scrolled from outside by a script: it gets the key itself, as
if it had been typed there.  The thumbnails of several files keep these
keys for their own use, and so does a text box that has the focus.

17. A security audit
--------------------

At the end of 1.2.3 I read the whole program again, this time as someone
who wants to misuse it: a person who sends a document, names a file,
shares the machine, or touches the release on its way to GitHub.  Each
lead was followed from where the data comes in to where it is used, and
the serious ones were tried with a small example, in folders of their
own, far from my settings.

The worst was in the daemon, the one part that is meant to parse
nothing.  The panel's title showed the file name with Qt's guess of its
format, and Qt takes a text with something like `<img src=…>` in it for
rich text.  A file named so (with `&#47;` for the slash a name cannot
hold) made the title read another picture from the disk and decode it
outside the jail, with any image plugin installed.  The same happened
with the tooltips of the contents sidebar, whose titles come from the
document.  Now the title and the messages are plain text and the
tooltips are escaped.  The embedded thumbnail of an office document was
the other way around the jail: its bytes went as they were to the
daemon's JPEG decoder.  The worker decodes it now, and sends a PNG of
its own.

Then came smaller things, each with its test.  Qt read its own options
from the command line, so `quickview *` in a folder with a file named
`-platformpluginpath` could load a plugin; Qt now gets only the
program's name, and `--` ends QuickView's own options.  The cache, with
a picture of every document previewed, and the log, with their names,
were readable by other accounts; they are `0700` and `0600` now.
Without `XDG_RUNTIME_DIR` the socket went to `/tmp`, where anyone can
create it first; it goes to `/run/user/UID`.  The HTML view no longer
hands an `smb:` or `mailto:` link to the desktop on a click.  A `%` in
a setting stopped the daemon from loading its settings, and a newline
in a file name wrote a false line in the log.

The release scripts got the same reading.  The packages were made from
the files on disk, checked as clean only once, before the tests, so
anything written meanwhile would go signed into a package that is not
the tag; the tree is checked again just before and after the build, and
a symbolic link stops it.  The check after publishing compared the
downloaded signatures with the downloaded key; now the key and
`SHA256SUMS` on GitHub must be the very files made here.  Ruff and the
actions of the CI are at fixed versions, and the CI may only read the
repository.

Some things I left as they are, on purpose.  The media player needs the
sound server's socket, and a decoder broken into inside the jail could
use it; the jails have no limit of memory of their own.  Both need a
fault in FFmpeg or Qt first, and closing them costs more than it is
worth for now.

18. Fonts, and More info…
------------------------

For 1.3.0 I wanted to see a font as one sees it in a font manager: a
`.ttf` or `.otf` opens now as pages, like a book, with its name, its
alphabet and accents, a line of sample text from 12 to 96 pixels, a
paragraph, the other scripts it covers and a grid of its glyphs.  The
worker loads the font from the file's own bytes with `QRawFont`.  To ask
Qt for it by its family name would have been simpler, but an installed
font of the same name would be shown instead, and the jail sees the
installed fonts.

Qt had three surprises.  A `QRawFont` made from data draws nothing at all
above 64 device pixels, so the big lines (and every line, on a screen
at scale 2) were empty; the glyphs are filled from their outlines now,
which hold at any size.  `supportsCharacter` says that DejaVu has no Ã
and no Greek, which it has; the glyph indexes tell the truth.  And no
road in this Qt draws a colour emoji font of the COLRv1 kind, so such a
font gets a short note in place of its glyphs.  The letters are drawn
one by one, without shaping, so a line of Arabic would come out in
pieces: running text is shown only when the font has nearly all its
letters, and the rest goes to the grid.

Then came a button, **More info…**, which shows what a system tool says
of the file: `otfinfo -i` for a font, `pdfinfo` for a PDF, `ffprobe` for
video and sound, `exiftool` for photos, books and office documents.
These tools read the same untrusted files as the decoders, so they run
in the jail, on the file's descriptor, by a fixed table: the daemon
never names a program to the worker.  My `otfinfo` is the one of TeX
Live, in `/opt/texlive`, which is outside the jail and outside the
daemon's `PATH`; it needs nothing but the C library, so that one file is
bound in, read-only.  `ffprobe` failed in the jail without a word, and
the view quietly fell back to `exiftool`: the jail had no
`/etc/ld.so.cache`, and its `libjack` lives in a folder the loader knows
only from there.  A test now starts every installed tool in the real
jail.  At first the information stayed with the file it was asked for,
so opening the same file again showed it instead of the preview; now a
file always opens on its preview.

Three smaller things went with this version.  An RPM upgrade no longer
complains about the Dolphin watch when it is masked.  A LibreOffice built
without a GUI, as Ubuntu's `-nogui` packages are, refused to put the
comments in the margin and so lost the whole page; the pages now come
without the margin.  And one of my own tests, written for the audit,
connected to the real daemon's socket and opened a "File not found"
window for `x.txt` on every run; its connection is now refused before
it leaves.

19. Holes in the letters
------------------------

Two days after 1.3.0, a variable font showed white holes in its letters,
just where two strokes cross: the bar of the A, the middle of the &, the
stroke through the $.  A variable font keeps the strokes of a glyph as
contours of their own, laid one over the other.  TrueType and CFF fill them
by the nonzero rule, so that what is covered twice is still covered; a
`QPainterPath`, by default, fills by the even-odd rule, and leaves empty
what is covered twice.  The outlines that 1.3.0 drew, to pass the limit of
64 pixels, inherited that default.  One line sets the right rule.  The test
draws the same glyph twice in the same place: with the old rule it
disappeared entirely, with the new one it is the same as a single glyph.
This is version 1.3.2.

20. Drawings in SVG
-------------------

QuickView had opened SVG files from the beginning, but it treated them as
photographs.  An icon of 16×16 was shown as a stamp of 16 pixels in the
middle of the panel, and the zoom stretched those pixels, since it never
asks for more than the original has.  An SVG has no pixels of its own.  Now
a small one is drawn with its longest side at 512 pixels, and the zoom, or
a HiDPI screen, has the jail draw it again at the new size.

Most of the small icons of a desktop are black, and black on a dark panel
cannot be seen.  When nearly all of a drawing is about as light as the
panel, it gets a backing of the opposite tone.  My first threshold was half
of the drawing, and it put a white sheet behind a frame made for dark
pages, which was perfectly visible; now it is 85%.

What started this stage was that same frame, opened while its file was
still incomplete: the panel showed only a card with its type and size.  An
SVG that cannot be drawn now shows its source, where the error can be
found.  One more mistake came out only in the real jail.  There the file is
a descriptor without a name, and Qt no longer knows its format once it has
read its size, so nothing was enlarged, although my tests, which opened
files by their path, all passed.  The format is now asked for first, and a
test reads from a descriptor.  This is version 1.4.0.

21. Workbooks only in name
--------------------------

A report that I had downloaded, with the extension `.xls`, showed only the
card.  Old Excel workbooks had opened as a grid for a long time, but this
file was not one: it was the XML that Excel 2003 could write, and the
program which made the report had given it the old extension.  I then tried
twenty `.xls` files of my own, this one among them, and six failed.  Four
were text from the university's gradebook, separated by tabs or commas, in
UTF-16.

Now the content decides.  LibreOffice converts the XML, and HTML tables too,
which other programs save under that name.  It cannot be given the text:
when I tried, it took the UTF-16 for another encoding and spoilt every
accent.  So the worker reads the text itself, and leaves each cell as it is
written, with its leading zeros and its decimal commas.

The sixth file was a real workbook.  It had a zip embedded near its end,
and Python's `is_zipfile`, which looks for the end of an archive, took the
whole file for an xlsx.  The signature of the old format is now looked at
first.  This is version 1.4.1.

Testing
-------

There are 708 automatic tests, in 45 files, which run without a display (the
Qt ones run offscreen); GitHub Actions runs them with each push.
`tools/test.py` runs every file in a process of its own, all at once, so the
suite takes about as long as its slowest file, some twenty seconds.  They
cover the routing of each kind of file, the decoders, the jail and the
checks of what comes out of it, the cache, the settings, the font pages and
the information tools (each started in the real jail), the comments of PDFs
and documents, the text selection, the zoom, the index sheet, the Dolphin
shortcut and its watch (with stand-ins, so that no test sends anything on
the real session bus), the install from a checkout, the package, the release
script and the signing of a release (with a key made in the test), and the
cases of the security audit: file names with markup, Qt options among the
files, the modes of the cache and the logs, the socket's folder, and a tree
that changes during a release.  The tests of LibreOffice run only where it
is installed.

The new worker operations were also tried inside the real jail, and the
views were checked by eye, by saving pictures of the panel drawn
offscreen.  The diagnosis of the lost Dolphin shortcut was made by reading
Dolphin's source, and the watch was tried against a running Dolphin
without closing it.  The HTML view was checked with screenshots of the
real screen, since a picture drawn by Qt can show a page that the
screen does not; after the audit, on a display of its own (Xvfb), by
the pixels of the display itself.  The font pages and **More info…** were
checked the same way, for a PDF, a photo, a song, a video, a document,
a book and a font, at 96 and at 192 dpi.  The SVG drawings
were checked there too, at both resolutions.  The repository has 120 files
and around 29,400 lines of code, of which about 10,800 are tests.
