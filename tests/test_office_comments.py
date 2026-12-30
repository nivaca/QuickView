# QuickView — a Quick Look style file previewer for KDE Plasma.
# Copyright (C) 2026 Nicolas Vaughan <nicolasvaughan@proton.me>
#
# This program is free software: you can redistribute it and/or modify it
# under the terms of the GNU General Public License as published by the
# Free Software Foundation, either version 3 of the License, or (at your
# option) any later version. This program is distributed WITHOUT ANY
# WARRANTY; see the LICENSE file, or <https://www.gnu.org/licenses/>.

"""Los comentarios de los documentos de texto (docx, odt, doc, rtf).

Con el ajuste show_comments, LibreOffice pone cada comentario en el margen
de la página, con su autor y su fecha. Aquí se comprueba lo que se le pide
a LibreOffice, que el ajuste llegue a los trabajos del worker y a la clave
de la caché, que un archivo de 1.1.x con el nombre viejo (pdf_annotations)
siga valiendo y, donde LibreOffice está instalado, que el texto del
comentario aparezca en las páginas solo cuando se pide.
"""

import os
import sys
import tempfile
import unittest
import unittest.mock
import zipfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication  # noqa: E402

_app = QApplication.instance() or QApplication([sys.argv[0]])

import common  # noqa: E402
import config  # noqa: E402
import renderers  # noqa: E402
import worker  # noqa: E402
from renderers import suite as r_suite  # noqa: E402
from view_office import OfficeViewMixin  # noqa: E402

NOTE = "MARGINNOTE check this claim"  # the comment's text
BODY = "The quokka is a small marsupial."


def commented_odt(path: str):
    """An ODF text document of one paragraph with one comment."""
    content = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<office:document-content '
        'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
        'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/" office:version="1.3">'
        f'<office:body><office:text><text:p>{BODY}<office:annotation>'
        '<dc:creator>Reviewer</dc:creator><dc:date>2026-12-01T10:00:00</dc:date>'
        f'<text:p>{NOTE}</text:p></office:annotation> It lives on islands.'
        '</text:p></office:text></office:body></office:document-content>')
    manifest = (
        '<?xml version="1.0" encoding="UTF-8"?><manifest:manifest '
        'xmlns:manifest="urn:oasis:names:tc:opendocument:xmlns:manifest:1.0" '
        'manifest:version="1.3"><manifest:file-entry manifest:full-path="/" '
        'manifest:media-type="application/vnd.oasis.opendocument.text"/>'
        '<manifest:file-entry manifest:full-path="content.xml" '
        'manifest:media-type="text/xml"/></manifest:manifest>')
    with zipfile.ZipFile(path, "w") as z:
        # El mimetype va primero y sin comprimir, como manda ODF.
        z.writestr(zipfile.ZipInfo("mimetype"),
                   "application/vnd.oasis.opendocument.text")
        z.writestr("META-INF/manifest.xml", manifest, zipfile.ZIP_DEFLATED)
        z.writestr("content.xml", content, zipfile.ZIP_DEFLATED)


def commented_docx(path: str):
    """A Word document of one paragraph with one comment."""
    w = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
    rel = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
    ct = "application/vnd.openxmlformats-officedocument.wordprocessingml"
    parts = {
        "[Content_Types].xml":
            '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas'
            '.openxmlformats.org/package/2006/content-types"><Default Extension='
            '"rels" ContentType="application/vnd.openxmlformats-package.'
            'relationships+xml"/><Default Extension="xml" ContentType='
            f'"application/xml"/><Override PartName="/word/document.xml" '
            f'ContentType="{ct}.document.main+xml"/><Override PartName='
            f'"/word/comments.xml" ContentType="{ct}.comments+xml"/></Types>',
        "_rels/.rels":
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http:'
            '//schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/officeDocument" '
            'Target="word/document.xml"/></Relationships>',
        "word/_rels/document.xml.rels":
            '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http:'
            '//schemas.openxmlformats.org/package/2006/relationships">'
            f'<Relationship Id="rId1" Type="{rel}/comments" '
            'Target="comments.xml"/></Relationships>',
        "word/document.xml":
            f'<?xml version="1.0" encoding="UTF-8"?><w:document {w}><w:body>'
            '<w:p><w:commentRangeStart w:id="0"/><w:r><w:t>'
            f'{BODY}</w:t></w:r><w:commentRangeEnd w:id="0"/><w:r>'
            '<w:commentReference w:id="0"/></w:r><w:r><w:t xml:space="preserve">'
            ' It lives on islands.</w:t></w:r></w:p></w:body></w:document>',
        "word/comments.xml":
            f'<?xml version="1.0" encoding="UTF-8"?><w:comments {w}>'
            '<w:comment w:id="0" w:author="Reviewer" '
            'w:date="2026-12-01T10:00:00Z"><w:p><w:r><w:t>'
            f'{NOTE}</w:t></w:r></w:p></w:comment></w:comments>',
    }
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in parts.items():
            z.writestr(name, data)


class Target(unittest.TestCase):
    """What --convert-to is given."""

    def test_text_documents_get_the_margin(self):
        for kind in (".docx", ".odt", ".doc", ".rtf"):
            target = r_suite.pdf_target(kind, True)
            self.assertTrue(target.startswith("pdf:writer_pdf_Export:"), kind)
            self.assertIn('"ExportNotesInMargin":{"type":"boolean","value":"true"}',
                          target)
            # Sin la nota del PDF, que pondría un icono sobre el texto.
            self.assertIn('"ExportNotes":{"type":"boolean","value":"false"}',
                          target)

    def test_plain_pdf_otherwise(self):
        self.assertEqual(r_suite.pdf_target(".docx", False), "pdf")
        # Writer's filter is for text documents only.
        for kind in (".pptx", ".odp", ".ppt", ".xls"):
            self.assertEqual(r_suite.pdf_target(kind, True), "pdf", kind)


class NoMargin(unittest.TestCase):
    """A LibreOffice without a GUI refuses the margin: the plain PDF then."""

    def convert(self, fails):
        tried = []

        def fake(fh, kind, target, tmp):
            tried.append(target)
            if fails(target):
                raise RuntimeError("no PDF produced (exit 1) … Io Class:Write")
            return os.path.join(tmp, "doc.pdf")
        with unittest.mock.patch.object(r_suite, "_suite_convert", fake), \
                unittest.mock.patch("sys.stderr"):
            try:
                return r_suite._convert_pdf(None, ".odt", True, "/t"), tried
            except RuntimeError:
                return None, tried

    def test_the_plain_pdf_when_the_margin_fails(self):
        pdf, tried = self.convert(lambda t: t != "pdf")
        self.assertEqual(pdf, "/t/doc.pdf")
        self.assertEqual(tried, [r_suite._PDF_WITH_COMMENTS, "pdf"])

    def test_the_margin_when_it_works(self):
        pdf, tried = self.convert(lambda t: False)
        self.assertEqual(tried, [r_suite._PDF_WITH_COMMENTS])

    def test_a_document_that_fails_anyway_fails(self):
        pdf, tried = self.convert(lambda t: True)
        self.assertIsNone(pdf)
        self.assertEqual(tried, [r_suite._PDF_WITH_COMMENTS, "pdf"])


class Setting(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = os.path.join(tmp.name, "quickview.conf")
        env = unittest.mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        for name in ("QUICKVIEW_SHOW_COMMENTS", "QUICKVIEW_PDF_ANNOTATIONS"):
            os.environ.pop(name, None)

    def write(self, text: str):
        with open(self.path, "w") as fh:
            fh.write(text)

    def test_the_old_name_still_counts(self):
        self.write("[preview]\npdf_annotations = false\n")
        self.assertIs(config.load(self.path)["show_comments"], False)
        os.environ["QUICKVIEW_PDF_ANNOTATIONS"] = "true"
        self.assertIs(config.load(self.path)["show_comments"], True)

    def test_the_new_name_wins(self):
        self.write("[preview]\npdf_annotations = false\nshow_comments = true\n")
        self.assertIs(config.load(self.path)["show_comments"], True)

    def test_save_renames_the_old_line_in_place(self):
        self.write("[preview]\n# my note\npdf_annotations = false\npdf_max_pages = 9\n")
        config.save({"show_comments": True}, self.path)
        with open(self.path) as fh:
            self.assertEqual(fh.read(), "[preview]\n# my note\nshow_comments = true\n"
                                        "pdf_max_pages = 9\n")


class Jobs(unittest.TestCase):
    def setUp(self):
        saved = dict(common.SETTINGS)
        self.addCleanup(lambda: (common.SETTINGS.clear(),
                                 common.SETTINGS.update(saved)))
        tmp = tempfile.NamedTemporaryFile(suffix=".docx", delete=False)
        tmp.close()
        self.addCleanup(os.remove, tmp.name)
        self.doc = tmp.name

    def test_cache_key_and_job_follow_the_setting(self):
        st = os.stat(self.doc)
        key = OfficeViewMixin.office_page_key
        common.SETTINGS["show_comments"] = True
        lo_on = key(self.doc, st, 800, 1.0, "lo")(0)
        self.assertEqual(OfficeViewMixin.office_comments(), {"comments": True})
        builtin_on = key(self.doc, st, 800, 1.0, "qt2")(0)
        common.SETTINGS["show_comments"] = False
        lo_off = key(self.doc, st, 800, 1.0, "lo")(0)
        self.assertEqual(OfficeViewMixin.office_comments(), {"comments": False})
        # LibreOffice's pages with and without comments are kept apart; the
        # built-in layout shows none, so its pages are the same either way.
        self.assertNotEqual(lo_on, lo_off)
        self.assertEqual(builtin_on, key(self.doc, st, 800, 1.0, "qt2")(0))

    def test_worker_passes_the_flag(self):
        seen = []

        def pages(*args):
            seen.append(args[-1])
            return iter(())

        def text(*args):
            seen.append(args[-1])
            return {"pages": []}

        out = unittest.mock.Mock()
        job = {"op": "office", "page_w": 800, "max_pages": 5, "limit": 10}
        with unittest.mock.patch.object(renderers, "office_pages", pages), \
                unittest.mock.patch.object(renderers, "office_preview",
                                           lambda *a: {}), \
                unittest.mock.patch.object(renderers, "office_text", text):
            worker.op_office({**job, "comments": True}, self.doc, 0, out)
            worker.op_office(job, self.doc, 0, out)
            worker.op_officetext({**job, "comments": True}, self.doc, 0, out)
        # Missing means off: a job from an older daemon asks for none.
        self.assertEqual(seen, [True, False, True])


@unittest.skipUnless(renderers.office_suite(), "LibreOffice is not installed")
class WithLibreOffice(unittest.TestCase):
    """The real conversion: the comment's text is on the page only when
    asked for, in both formats. A few seconds each."""

    def text(self, path: str, comments: bool) -> str:
        fd = os.open(path, os.O_RDONLY)
        try:
            doc = r_suite._text_via_office_suite(fd, 800, 3, comments)
        finally:
            os.close(fd)
        return " ".join(page["text"] for page in doc["pages"])

    def check(self, make, suffix: str):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "commented" + suffix)
            make(path)
            plain = self.text(path, False)
            with_comments = self.text(path, True)
        self.assertIn(BODY, plain)
        self.assertNotIn("MARGINNOTE", plain)
        self.assertIn(BODY, with_comments)
        self.assertIn("MARGINNOTE", with_comments)
        self.assertIn("Reviewer", with_comments)

    def test_odt(self):
        self.check(commented_odt, ".odt")

    def test_docx(self):
        self.check(commented_docx, ".docx")


if __name__ == "__main__":
    unittest.main()
