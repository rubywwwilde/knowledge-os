"""Authored source oracles for EPUB chapter and saved HTML positioning checks."""

import base64
from hashlib import sha256
from io import BytesIO
from dataclasses import dataclass
from zipfile import ZIP_DEFLATED, ZIP_STORED, ZipFile, ZipInfo
import stat
import warnings

from t325_corpus import _html, _html_resources

from PIL import Image, ImageDraw

def png(color):
    image = Image.new('RGB', (360, 250), 'white')
    draw = ImageDraw.Draw(image)
    draw.rectangle((35, 30, 160, 150), fill=color)
    draw.line(((125, 180), (230, 50), (320, 136)), fill='#146b63', width=11)
    draw.ellipse((252, 156, 310, 216), outline='#d86529', width=8)
    buffer = BytesIO()
    image.save(buffer, format='PNG')
    return buffer.getvalue()


FIRST = png('#613982')
SECOND = png('#18479e')
DATA = 'data:image/png;base64,' + base64.b64encode(FIRST).decode()
TABLE = '''<table><caption>Source calibration grid</caption><thead>
<tr><th rowspan="2">Sector</th><th colspan="2">Gauge</th></tr>
<tr><th>Baseline</th><th>Reading</th></tr></thead><tbody>
<tr><td>North</td><td colspan="2" rowspan="2">42<img src="diagram.png" alt="Cell diagram"/></td></tr>
<tr><td>South</td></tr><tr><td>Overflow</td><td></td><td>79</td></tr>
</tbody></table>'''


def chapter(body, heading=''):
    head = f'<h1>{heading}</h1>' if heading else ''
    return '<html xmlns="http://www.w3.org/1999/xhtml"><head><title>Internal</title></head><body>' + head + body + '</body></html>'


first = chapter('''<p>Порт 🧭 &amp; duplicate signal.</p><ol><li>Check the pier<ol><li>Inspect the lantern</li></ol></li></ol>
<figure><img src="diagram.png" alt="Dock illustration"/><figcaption>Caption for the logbook</figcaption></figure>''' + TABLE
+ '<p>Missing asset follows. <img src="missing.png" alt="Absent marker"/></p>', 'Repeated entry')
second = chapter('''<p>Порт 🧭 &amp; duplicate signal.</p><figure><img src="diagram.png" alt="Dock illustration"/>
<figcaption>Caption for the annex</figcaption></figure><p>After the annex.</p>''', 'Repeated entry')
third = chapter('<p>First unheaded marker carries FLINT 29.</p><img src="https://t327-source.invalid/no.png" alt="Remote marker"/>')
fourth = chapter('<p>Second unheaded marker ends at 20:35.</p><figure><img src="copies/diagram.png" alt="Dock illustration"/><figcaption>A different caption for identical pixels</figcaption></figure>')

title = ('<html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops">'
         '<head><meta name="generator" content="pandoc"/></head><body><section epub:type="titlepage">'
         '<h1 class="title">Fictional Dock Book</h1></section></body></html>')
chapters = {
    'OEBPS/relative/first.xhtml': b'\xfe\xff' + first.encode('utf-16-be'),
    'OEBPS/annex/second.xhtml': second.encode(),
    'OEBPS/relative/third.xhtml': third.encode(),
    'OEBPS/annex/fourth.xhtml': fourth.encode(),
    'OEBPS/title_page.xhtml': title.encode(),
}
manifest_items = {
    'front': ('title_page.xhtml', 'application/xhtml+xml'), 'first': ('relative/first.xhtml', 'application/xhtml+xml'),
    'second': ('annex/second.xhtml', 'application/xhtml+xml'), 'third': ('relative/third.xhtml', 'application/xhtml+xml'),
    'fourth': ('annex/fourth.xhtml', 'application/xhtml+xml'), 'native': ('relative/diagram.png', 'image/png'),
    'annex': ('annex/diagram.png', 'image/png'), 'repeat': ('annex/copies/diagram.png', 'image/png'),
}
spine = ['front', 'second', 'first', 'second', 'third', 'fourth']
manifest_xml = ''.join(f'<item id="{name}" href="{href}" media-type="{media}"/>'
                       for name, (href, media) in manifest_items.items())
spine_xml = ''.join(f'<itemref idref="{identifier}"/>' for identifier in spine)
opf = ('<package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id">'
       '<metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:uuid:fictional</dc:identifier>'
       '<dc:title>Fictional Dock Book</dc:title><dc:language>en</dc:language></metadata><manifest>'
       + manifest_xml + '</manifest><spine>' + spine_xml + '</spine></package>')
container = ('<container xmlns="urn:oasis:names:tc:opendocument:xmlns:container" version="1.0">'
             '<rootfiles><rootfile full-path="OEBPS/package.opf" media-type="application/oebps-package+xml"/>'
             '</rootfiles></container>')


def member(book, name, data, compression=ZIP_DEFLATED):
    entry = ZipInfo(name, (2026, 12, 6, 0, 0, 0))
    entry.compress_type = compression
    book.writestr(entry, data)


htmls = {
    'optional-cyrillic.HTM': ('<meta charset=windows-1251><title>Скрытые метаданные</title><h1>Полевой журнал</h1>'
                             '<p hidden>Скрытый абзац<p>Видимый абзац<ul><li hidden>Скрытая строка<li>Видимая строка</ul>', 'cp1251', b''),
    'iso-alias.HTM': ('<meta charset=iso-8859-1><title>Hidden title</title><p>Élodie said “west”. Cost €4 &amp; tax.', 'cp1252', b''),
    'utf16-grid.html': ('<meta charset=windows-1251><h1>Gauge 🧭</h1><p>Ampersand &amp; marker.</p>'
                        + TABLE.replace('src="diagram.png"', f'src="{DATA}"'), 'utf-16-le', b'\xff\xfe'),
    'aria-prose.html': ('<meta charset=utf-8><p aria-hidden=true>Aria-only neutral marker.</p><p>Visible terminal marker.</p>', 'utf-8', b'\xef\xbb\xbf'),
    'single-visual.html': ('<meta charset=utf-8><h1>Fictional route register</h1><p>The field group archived the diagram.</p>'
                           f'<figure><img src="{DATA}" alt="Inventory diagram"><figcaption>Fictional route figure</figcaption>'
                           '</figure><p>The route log closes after this figure.</p>', 'utf-8', b''),
}

FROZEN = {
    "aria-prose.html": "8a30ba0989d2495a34fb34c38c5aabec6d2f068f2de5e83279e2f8f61d8f3f79",
    "iso-alias.HTM": "96edae12e26e2b99f63e60677f20655eeca55f001437ef06a661fbcf9e3fc70c",
    "optional-cyrillic.HTM": "5eed403ce09a229b2177892fa4f6856110f5970718c687eb6475cd868d32e39b",
    "repeated-spine.epub": "60004a207c89b31a855c47cfc0242fecc14692395230c6772aa08b6691d7f0bf",
    "single-visual.html": "0f32f6a67d73aeacc08d0e10507b7b2c3b3a5a505a2aa5ca20ab7bad7eff288d",
    "utf16-grid.html": "28207e6c545bde61f347722afad31ef39ce3ad72c785c223fbfff78f20ca862f",
    "legacy-epub-b.epub": "25b01471a191ca72459d7af82ca9086f71f635a12f98dff426eaf41f9bcf73f7",
    "saved-html.html": "3c013b437136d02e1ac3230838cd65e1cab28c85a3dc577eb3af80aa0168f766",
    "html-resources.html": "80ed6753794fcde44904e394a11a5ddd66942e8da1ec0ad402cc2ca8be8bff44",
}
MIXED_TABLE = """<table><caption>Mixing records</caption><tbody>
<tr><td>Plain</td><th rowspan="2" data-mdfy-cell="td"><strong>South</strong></th><td>19<br>qualified</td></tr>
<tr><td>Second</td><td data-mdfy-cell="th">24</td></tr></tbody>
<tfoot><tr><td>Footer note</td><td></td><td>sealed</td></tr></tfoot></table>"""
MIXED_ROWS = [
    ["Plain", "South", "19\nqualified"], ["Second", "South", "24"], ["Footer note", "", "sealed"],
]
PIXEL_ORACLE = ("purple rectangle", "teal angled path", "orange outlined circle")
FIRST_SHA = sha256(FIRST).hexdigest()
SECOND_SHA = sha256(SECOND).hexdigest()
SIBLING = "side-book-shelf.png"
SIBLING_BYTES = png("#ba0835")


@dataclass(frozen=True)
class Fixture:
    name: str
    raw: bytes
    present: tuple = ()
    absent: tuple = ()
    candidate_absent: tuple = ()
    probes: tuple = ()
    reason: str | None = None
    encoding: str | None = None
    expected_spine: tuple = ()
    empty_spines: tuple = ()
    grid: bool = False

    @property
    def key(self):
        return self.name.rsplit(".", 1)[0]

    @property
    def alias(self):
        return self.name.rsplit(".", 1)[1].lower()

    @property
    def kind(self):
        return "epub" if self.alias == "epub" else "html"

    @property
    def sha(self):
        return sha256(self.raw).hexdigest()


def epub_raw(modify=None):
    entries = [
        ("mimetype", b"application/epub+zip", ZIP_STORED),
        ("META-INF/container.xml", container.encode(), ZIP_DEFLATED),
        ("OEBPS/package.opf", opf.encode(), ZIP_DEFLATED),
        *((name, data, ZIP_DEFLATED) for name, data in chapters.items()),
        ("OEBPS/relative/diagram.png", FIRST, ZIP_DEFLATED),
        ("OEBPS/annex/diagram.png", SECOND, ZIP_DEFLATED),
        ("OEBPS/annex/copies/diagram.png", FIRST, ZIP_DEFLATED),
        ("OEBPS/outside-spine.xhtml", chapter("<p>Outside spine sentinel</p>").encode(), ZIP_DEFLATED),
    ]
    buffer = BytesIO()
    with warnings.catch_warnings(), ZipFile(buffer, "w") as book:
        # Duplicate member is an intentional negative case.
        warnings.filterwarnings("ignore", "Duplicate name:", UserWarning)
        for name, data, compression in modify(entries) if modify else entries:
            if isinstance(name, ZipInfo):
                book.writestr(name, data, compress_type=compression)
            else:
                member(book, name, data, compression)
    return buffer.getvalue()


def replace_member(entries, target, transform):
    return [(name, transform(data) if name == target else data, compress) for name, data, compress in entries]


def interleaved_book():
    """A literal namespace heading, an internal empty occurrence and a safe parent asset."""
    other_spine = ("first", "front", "second", "second", "third", "fourth")

    def edit(entries):
        entries = replace_member(entries, "OEBPS/package.opf", lambda data: data.replace(
            spine_xml.encode(), "".join(f'<itemref idref="{name}"/>' for name in other_spine).encode()))
        entries = replace_member(entries, "OEBPS/relative/first.xhtml", lambda data: b"\xfe\xff" + chapter(
            '<p>Literal heading remains authored.</p><p>Parent asset is allowed.</p>'
            '<figure><img src="../annex/diagram.png" alt="Parent asset"/><figcaption>Neighbor diagram</figcaption></figure>'
            '<p><img src="../../../../side-book-shelf.png" alt="Outside package"/></p>',
            "epub:spine:2").encode("utf-16-be"))
        return entries

    return Fixture("interleaved.epub", epub_raw(edit), ("Literal heading remains authored.", "Neighbor diagram"),
                   ("Fictional Dock Book", "Outside spine sentinel"), expected_spine=other_spine, empty_spines=(2,))


def resource_fixture(port):
    remote = f"http://127.0.0.1:{port}/should-not-fetch.png"
    markup = (
        '<meta charset="utf-8"><h1>Inert resource audit</h1>'
        f'<style>@import url("{remote}");</style><link href="{remote}" rel="stylesheet">'
        f'<script src="{remote}">Hidden script</script><template><p>Hidden template</p></template>'
        f'<base href="{remote}"><p>Before references <img src="{remote}" alt="loopback refused"> after inline.</p>'
        f'<ul><li>Sibling reference <img src="{SIBLING}" alt="sibling refused"></li>'
        f'<li>Valid list diagram <img src="{DATA}" alt="list diagram"></li></ul>'
        '<p><img src="data:image/png;base64,dGhpcy1pcy1ub3QtYS1wbmc=" alt="damaged diagram"></p>'
        '<p>Final resource marker.</p>'
    )
    return Fixture("inert-resources.HTML", markup.encode(),
                   ("Before references", "after inline.", "Sibling reference", "Final resource marker."),
                   ("Hidden script", "Hidden template", remote, SIBLING))


def corpus(legacy):
    positives = (
        Fixture("legacy-epub-b.epub", legacy.read_bytes(),
                ("pier", "lantern", "CEDAR", "17", "FLINT", "29", "20:35")),
        Fixture("repeated-spine.epub", epub_raw(),
                ("duplicate signal", "Inspect the lantern", "Caption for the logbook", "Caption for the annex",
                 "First unheaded marker", "Second unheaded marker", "A different caption for identical pixels"),
                ("Outside spine sentinel", "Fictional Dock Book"), expected_spine=tuple(spine), empty_spines=(1,),
                grid=True),
        interleaved_book(),
        Fixture("mixed-roles.HTML", ("<h1>Fixture register</h1><p>Before table.</p>" + MIXED_TABLE
                + "<p>After footer.</p>").encode(),
                ("Fixture register", "Before table.", "Mixing records", "After footer."), ("data-mdfy-cell",)),
        Fixture("nul-replacement.htm", b"<meta charset=unknown><p>East\x00west</p>", ("East�west",)),
        Fixture("reserved-fence.html", b"<p>Read the literal example.</p><pre><code>"
                b"&lt;!--mdfy-v3-9-open-f1--&gt;\n</code></pre><p>Last paragraph.</p>",
                ("Read the literal example.", "<!--mdfy-v3-9-open-f1-->", "Last paragraph.")),
        Fixture("optional-cyrillic.HTM", b"", ("Полевой журнал", "Видимый абзац", "Видимая строка"),
                ("Скрытые метаданные", "Скрытый абзац", "Скрытая строка"), encoding="cp1251"),
        Fixture("iso-alias.HTM", b"", ("Élodie said", "west", "Cost €4 & tax."),
                ("Hidden title",), encoding="cp1252"),
        Fixture("windows-western.htm", '<meta charset=windows-1252><p>“West” paid €9 &amp; VAT.</p>'.encode("cp1252"),
                ("West", "paid €9 & VAT."), encoding="cp1252"),
        Fixture("utf16-grid.html", b"", ("Gauge 🧭", "Ampersand & marker.", "Source calibration grid", "42", "79"),
                encoding="utf-16-le", grid=True),
        Fixture("aria-prose.html", b"", ("Visible terminal marker.",), encoding="utf-8-sig"),
        Fixture("single-visual.html", b"", ("Fictional route register", "Fictional route figure",
                "The route log closes after this figure."), encoding="utf-8"),
        Fixture("inline-marker.htm", b"<p>Inspect literal mdfy-v3-0- inside ordinary mid-line prose.</p>",
                ("mdfy-v3-0-",)),
        Fixture("aria-figure.HTML", f'<h1>Visible log</h1><figure aria-hidden="true"><img src="{DATA}">'
                '<figcaption>Ordinary aria figure sentinel.</figcaption></figure><p>Visible tail.</p>'.encode(),
                ("Visible log", "Visible tail."), candidate_absent=("Ordinary aria figure sentinel.",)),
    )
    for fixture in positives:
        raw = fixture.raw
        if fixture.name in htmls:
            markup, encoding, bom = htmls[fixture.name]
            raw = bom + markup.encode(encoding)
        yield Fixture(**(vars(fixture) | {"raw": raw}))
    for name, factory in (("saved-html", _html), ("html-resources", _html_resources)):
        raw, probes = factory()
        yield Fixture(f"{name}.html", raw, probes=tuple(probes))


def refusals():
    yield Fixture("invalid-utf8.htm", b"<meta charset=unknown><p>invalid \xff</p>", reason="html_malformed")
    yield Fixture("invalid-utf16.html", b"\xfe\xff\x00", reason="html_malformed")
    yield Fixture("invalid-zip.epub", b"No EPUB archive", reason="epub_malformed")
    for name, target, body, reason in (
        ("invalid-mimetype", "mimetype", b"application/epub+xml", "epub_malformed"),
        ("invalid-container", "META-INF/container.xml", b"<broken>", "epub_malformed"),
        ("container-dtd", "META-INF/container.xml", b'<!DOCTYPE container>' + container.encode(), "epub_unsafe_archive"),
        ("unknown-spine", "OEBPS/package.opf", opf.replace('idref="front"', 'idref="unmapped"').encode(),
         "epub_malformed"),
    ):
        raw = epub_raw(lambda entries: replace_member(entries, target, lambda _: body))
        yield Fixture(name + ".epub", raw, reason=reason)
    symlink = ZipInfo("OEBPS/unsafe-link")
    symlink.create_system = 3
    symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
    for name, entry, reason in (
        ("duplicate-member", ("OEBPS/package.opf", opf.encode(), ZIP_DEFLATED), "epub_unsafe_archive"),
        ("unsafe-member", ("../escaped-paper.txt", b"Fictional bytes.", ZIP_DEFLATED), "epub_unsafe_archive"),
        ("symlink-member", (symlink, b"../fictional-paper.txt", ZIP_DEFLATED), "epub_unsafe_archive"),
        ("expanded-archive", ("oversized-member.dat", b"x" * (24 * 1024 * 1024 + 1), ZIP_DEFLATED),
         "epub_archive_limit"),
    ):
        yield Fixture(name + ".epub", epub_raw(lambda entries: [*entries, entry]), reason=reason)
    # Replace stored bytes without touching the central-directory CRC.
    raw = epub_raw().replace(b"application/epub+zip", b"application/epub+xml", 1)
    yield Fixture("bad-crc.epub", raw, reason="epub_malformed")
    yield Fixture("oversized-grid.html",
                  b"<h1>Grid bound</h1><table><tr><td colspan=600>42</td></tr></table>",
                  present=("Grid bound", "42"), reason="comparison_web_grid_limit")
    yield Fixture("oversized-markup.html", b"<p>" + b"x" * (12 * 1024 * 1024) + b"</p>",
                  reason="local_document_limit")
