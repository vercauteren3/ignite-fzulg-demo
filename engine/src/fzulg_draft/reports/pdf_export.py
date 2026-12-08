"""The report as a PDF in Ignite's house style: always the same template, at most 4 pages.

The application takes 2 pages and the internal consultant notes up to 2; the notes are removed before
submitting.

Input is the document HTML (report_document.py), as the consultant left it in the editor. A small parser
turns it into blocks, and ReportLab lays them out:
- the type of Ignite's ISDE flyer: Space Grotesk Medium title, Space Grotesk Regular headings, Open Sans
  SemiBold subtitle, Open Sans text (both under the SIL Open Font License, in assets/fonts);
- Ignite's colours: aubergine headings, mint accents, slate secondary text, on white;
- the Ignite Group logo top right on every page (the only image), and the footer of Ignite's flyers:
  "ignite-group.com · page n / N · EXPERTS IN FUNDING";
- the consultant notes always start on a new page, so the application pages can be sent without them.
If the result has more than MAX_PAGES pages it is laid out again with smaller type: first the notes page
(down to 78%), then the application (down to 82%). The page count comes back with the PDF, so the page can
warn when even that is not enough.

Pure Python (ReportLab), so `pip install` is all a reviewer needs; WeasyPrint would need the system library
pango.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from functools import cache
from html import escape
from html.parser import HTMLParser
from io import BytesIO
from pathlib import Path
from typing import Any

from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import (
    CondPageBreak,
    Flowable,
    HRFlowable,
    KeepTogether,
    ListFlowable,
    ListItem,
    PageBreak,
    Paragraph,
    SimpleDocTemplate,
    Spacer,
    Table,
    TableStyle,
)

ASSETS = Path(__file__).parent / "assets"
LOGO = ASSETS / "ignite-logo.png"
MAX_PAGES = 4  # 2 application pages + up to 2 pages of consultant notes
# (application text, notes page): the notes page gets smaller first; the application only as a last resort.
SCALES = ((1.0, 1.0), (1.0, 0.92), (1.0, 0.85), (1.0, 0.78), (0.94, 0.78), (0.88, 0.78), (0.82, 0.78))

AUBERGINE = colors.HexColor("#1E063D")
MINT = colors.HexColor("#0AEBBF")
SLATE = colors.HexColor("#475569")
LIGHT = colors.HexColor("#F1F5F9")
RULE = colors.HexColor("#EDF1F5")
PALE_MINT = colors.HexColor("#E7FBF6")
BOX = colors.HexColor("#94A3B8")
INK = colors.HexColor("#111827")

MARGIN_X, MARGIN_TOP, MARGIN_BOTTOM = 20 * mm, 30 * mm, 20 * mm
LOGO_WIDTH = 26 * mm
FRAME_PADDING = 12  # ReportLab's frame keeps 6 pt free on each side of the text width


@dataclass(frozen=True)
class PdfResult:
    pdf: bytes
    pages: int
    scale: tuple[float, float]  # (application, notes): 1.0, or smaller when the type was reduced to fit

    @property
    def fits(self) -> bool:
        return self.pages <= MAX_PAGES


def to_pdf(html: str, *, title: str = "Report") -> PdfResult:
    """The document HTML as a PDF; the notes, then the application, laid out smaller if needed to fit."""
    blocks = parse(html)
    result = _render(blocks, title, SCALES[0])
    for scale in SCALES[1:]:
        if result.fits:
            break
        result = _render(blocks, title, scale)
    return result


# --- HTML -> blocks -----------------------------------------------------------------------------------


@dataclass
class Block:
    kind: str  # h1 h2 h3 p ul table
    css: str = ""
    text: str = ""  # ReportLab mini-markup (escaped, with <b>/<i>/<br/>)
    items: list[str] = field(default_factory=list)  # ul
    rows: list[tuple[str, list[str]]] = field(default_factory=list)  # table: (row class, cells)
    header_rows: int = 0


class _Parser(HTMLParser):
    """Reads the editor's HTML: headings, paragraphs (also div), lists, tables, bold, italic, line breaks.
    Any other tag is ignored but its text is kept, so nothing the consultant typed is lost."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.blocks: list[Block] = []
        self.buffer: list[str] = []
        self.current: Block | None = None
        self.table: Block | None = None
        self.row: list[str] | None = None
        self.row_css = ""
        self.in_header_row = False
        self.list: Block | None = None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        css = dict(attrs).get("class") or ""
        if tag in ("h1", "h2", "h3", "p", "div") and self.table is None:
            self._flush()
            self.current = Block("p" if tag == "div" else tag, css)
        elif tag in ("ul", "ol"):
            self._flush()
            self.list = Block("ul", css)
        elif tag == "li":
            self._flush_item()
        elif tag == "table":
            self._flush()
            self.table = Block("table", css)
        elif tag == "tr" and self.table is not None:
            self.row, self.row_css, self.in_header_row = [], css, False
        elif tag in ("td", "th") and self.row is not None:
            self.buffer = []
            self.in_header_row = self.in_header_row or tag == "th"
        elif tag in ("b", "strong"):
            self.buffer.append("<b>")
        elif tag in ("i", "em"):
            self.buffer.append("<i>")
        elif tag == "br":
            self.buffer.append("<br/>")

    def handle_endtag(self, tag: str) -> None:
        if tag in ("b", "strong"):
            self.buffer.append("</b>")
        elif tag in ("i", "em"):
            self.buffer.append("</i>")
        elif tag in ("td", "th") and self.row is not None:
            self.row.append(_clean("".join(self.buffer)))
            self.buffer = []
        elif tag == "tr" and self.table is not None and self.row is not None:
            self.table.rows.append((self.row_css, self.row))
            if self.in_header_row:
                self.table.header_rows += 1
            self.row = None
        elif tag == "table" and self.table is not None:
            self.blocks.append(self.table)
            self.table = None
        elif tag == "li":
            self._flush_item()
        elif tag in ("ul", "ol") and self.list is not None:
            self._flush_item()
            if self.list.items:
                self.blocks.append(self.list)
            self.list = None
        elif tag in ("h1", "h2", "h3", "p", "div") and self.table is None:
            self._flush()

    def handle_data(self, data: str) -> None:
        self.buffer.append(escape(data, quote=False))

    def _flush_item(self) -> None:
        text = _clean("".join(self.buffer))
        if self.list is not None and text:
            self.list.items.append(text)
        self.buffer = []

    def _flush(self) -> None:
        if self.list is not None:
            return
        text = _clean("".join(self.buffer))
        self.buffer = []
        if text:
            block = self.current or Block("p")
            block.text = text
            self.blocks.append(block)
        self.current = None


def _clean(markup: str) -> str:
    text = " ".join(markup.split())
    for tag in ("b", "i"):  # an editor may leave a tag open: close it so ReportLab can parse the markup
        text += f"</{tag}>" * max(0, text.count(f"<{tag}>") - text.count(f"</{tag}>"))
    return text.replace("<br/> ", "<br/>").strip()


def parse(html: str) -> list[Block]:
    parser = _Parser()
    parser.feed(html)
    parser.close()
    parser._flush()
    return parser.blocks


# --- blocks -> PDF ------------------------------------------------------------------------------------


@cache
def _fonts() -> None:
    for name, file in (
        ("SG", "SpaceGrotesk-Medium.ttf"),
        ("SG-Regular", "SpaceGrotesk-Regular.ttf"),
        ("SG-Bold", "SpaceGrotesk-Bold.ttf"),
        ("OS", "OpenSans-Regular.ttf"),
        ("OS-Bold", "OpenSans-SemiBold.ttf"),
        ("OS-Italic", "OpenSans-Italic.ttf"),
    ):
        pdfmetrics.registerFont(TTFont(name, str(ASSETS / "fonts" / file)))
    pdfmetrics.registerFontFamily("OS", normal="OS", bold="OS-Bold", italic="OS-Italic", boldItalic="OS-Bold")
    pdfmetrics.registerFontFamily("SG", normal="SG", bold="SG-Bold", italic="SG", boldItalic="SG-Bold")


def _styles(s: float) -> dict[str, ParagraphStyle]:
    body = ParagraphStyle(
        "body", fontName="OS", fontSize=11.5 * s, leading=17 * s, textColor=INK, spaceAfter=6 * s
    )
    return {
        "body": body,
        "kicker": ParagraphStyle(
            "kicker", body, fontName="SG-Regular", fontSize=7.6 * s, leading=9 * s, textColor=SLATE
        ),
        "h1": ParagraphStyle(
            "h1",
            body,
            fontName="SG",
            fontSize=21 * s,
            leading=25 * s,
            textColor=AUBERGINE,
            spaceBefore=3 * s,
            spaceAfter=7 * s,
        ),
        "sub": ParagraphStyle(
            "sub",
            body,
            fontName="OS-Bold",
            fontSize=10.5 * s,
            leading=15 * s,
            textColor=AUBERGINE,
            spaceAfter=8 * s,
        ),
        "h2": ParagraphStyle(
            "h2",
            body,
            fontName="SG-Regular",
            fontSize=14.5 * s,
            leading=18 * s,
            textColor=AUBERGINE,
            spaceBefore=10 * s,
            spaceAfter=4 * s,
            keepWithNext=True,
        ),
        "h3": ParagraphStyle(  # the notes' section headings: the report's heading type, one size down
            "h3",
            body,
            fontName="SG-Regular",
            fontSize=12 * s,
            leading=15 * s,
            textColor=AUBERGINE,
            spaceBefore=9 * s,
            spaceAfter=3 * s,
            keepWithNext=True,
        ),
        "basis": ParagraphStyle(
            "basis", body, fontSize=9.5 * s, leading=13 * s, textColor=SLATE, spaceBefore=5 * s
        ),
        "intro": ParagraphStyle(  # explains the list below it: never left alone at the foot of a page
            "intro",
            body,
            fontSize=8.5 * s,
            leading=12 * s,
            textColor=SLATE,
            spaceAfter=2 * s,
            keepWithNext=True,
        ),
        "cell": ParagraphStyle("cell", body, fontSize=10.2 * s, leading=14 * s, spaceAfter=0),
        "cell_num": ParagraphStyle(
            "cell_num", body, fontSize=10.2 * s, leading=14 * s, spaceAfter=0, alignment=TA_RIGHT
        ),
        "th": ParagraphStyle(
            "th", body, fontName="SG-Bold", fontSize=7.6 * s, leading=10 * s, textColor=SLATE, spaceAfter=0
        ),
        "kpi": ParagraphStyle(
            "kpi", body, fontName="SG-Regular", fontSize=7 * s, leading=9 * s, textColor=SLATE, spaceAfter=0
        ),
        "key": ParagraphStyle(
            "key", body, fontName="OS", fontSize=11 * s, leading=16.5 * s, textColor=AUBERGINE, spaceAfter=0
        ),
        "req": ParagraphStyle("req", body, fontSize=8.6 * s, leading=11.4 * s, spaceAfter=0),
        "req_source": ParagraphStyle(
            "req_source", body, fontSize=7.8 * s, leading=10.4 * s, textColor=SLATE, spaceAfter=0
        ),
        "cell_note": ParagraphStyle(
            "cell_note", body, fontSize=8.5 * s, leading=12 * s, textColor=SLATE, spaceAfter=0
        ),
        "li": ParagraphStyle("li", body, fontSize=11.2 * s, leading=16 * s, spaceAfter=3 * s),
    }


def _flowables(blocks: list[Block], scale: tuple[float, float], width: float) -> list[Flowable]:
    s = scale[0]
    st = _styles(s)
    notes = False
    activities = False  # inside 'Qualifying R&D activities': its list is numbered, like the activity table
    out: list[Flowable] = []
    for block in blocks:
        if block.kind == "h2":
            activities = "activities" in block.text.lower()
        if block.kind == "h2" and "doc-notes" in block.css:  # from here on: the notes page's size
            s = scale[1]
            st = _styles(s)
            notes = True
        if block.kind == "h1":
            out += [
                HRFlowable(width=12 * mm, thickness=2.4, color=MINT, hAlign="LEFT", spaceAfter=5 * s),
                _title(block.text, st["h1"], width),
            ]
        elif block.kind == "h2":
            if "doc-notes" in block.css:
                out.append(PageBreak())
            out.append(CondPageBreak(30 * mm))
            out.append(Paragraph(_numbered(block.text), st["h2"]))
        elif block.kind == "h3":
            out.append(Paragraph(block.text, st["h3"]))
        elif block.kind == "p" and block.css == "doc-key":
            out.append(_panel(Paragraph(block.text, st["key"]), width, s))
        elif block.kind == "ul" and notes:
            out.append(_checklist(block.items, st, s, width))
        elif block.kind == "p":
            style = {
                "doc-kicker": "kicker",
                "doc-sub": "sub",
                "doc-basis": "basis",
                "doc-intro": "intro",
            }.get(block.css, "body")
            text = block.text.upper() if style == "kicker" else block.text
            paragraph = Paragraph(text, st[style])
            out.append(KeepTogether([paragraph]) if style == "basis" else paragraph)
        elif block.kind == "ul":
            out.append(_numbered_list(block.items, st, s) if activities else _bullets(block.items, st, s))
        elif block.kind == "table":
            out.append(_table(block, st, s, width))
    return out


def _bullets(items: list[str], st: dict[str, ParagraphStyle], s: float) -> Flowable:
    paragraphs: list[Any] = [
        ListItem(Paragraph(item, st["li"]), leftIndent=9 * s, value="•") for item in items
    ]
    return ListFlowable(
        paragraphs,
        bulletType="bullet",
        bulletColor=MINT,
        bulletFontSize=7 * s,
        leftIndent=9 * s,
        spaceAfter=2 * s,
    )


def _numbered_list(items: list[str], st: dict[str, ParagraphStyle], s: float) -> Flowable:
    """The activities as 1., 2., 3.: the number in the heading type and colour, level with the text,
    with space between the items."""
    style = ParagraphStyle("activity", st["li"], spaceAfter=6 * s)
    numbered: list[Any] = [ListItem(Paragraph(item, style), leftIndent=18 * s) for item in items]
    return ListFlowable(
        numbered,
        bulletType="1",
        bulletFormat="%s.",
        bulletFontName="SG-Bold",
        bulletFontSize=style.fontSize,
        bulletColor=AUBERGINE,
        leftIndent=18 * s,
        spaceBefore=2 * s,
        spaceAfter=4 * s,
    )


def _title(text: str, style: ParagraphStyle, width: float) -> Paragraph:
    """The title at its size, or a little smaller if that keeps a single word off the last line."""
    for factor in (1.0, 0.96, 0.92, 0.88):
        candidate = ParagraphStyle(
            "h1fit", style, fontSize=style.fontSize * factor, leading=style.leading * factor
        )
        paragraph = Paragraph(text, candidate)
        paragraph.wrap(width - FRAME_PADDING, 1000)
        lines = getattr(paragraph, "blPara").lines  # noqa: B009 - ReportLab sets it in wrap(), untyped
        last = lines[-1] if lines else None
        words = len(last[1]) if isinstance(last, tuple) else len(getattr(last, "words", []) or [])
        if len(lines) == 1 or words > 1:
            return paragraph
    return Paragraph(text, style)


def _panel(content: Flowable, width: float, s: float) -> Flowable:
    """A light panel with a mint edge, for the one statement the BSFZ judges first."""
    panel = Table([[content]], colWidths=[width], hAlign="LEFT")
    panel.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (-1, -1), PALE_MINT),
                ("ROUNDEDCORNERS", [7 * s] * 4),
                ("LEFTPADDING", (0, 0), (-1, -1), 11 * s),
                ("RIGHTPADDING", (0, 0), (-1, -1), 11 * s),
                ("TOPPADDING", (0, 0), (-1, -1), 8 * s),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 9 * s),
            ]
        )
    )
    return KeepTogether([panel, Spacer(1, 8 * s)])


class _Box(Flowable):
    """An empty tick box, so the consultant can work down the notes on paper or on screen."""

    def __init__(self, size: float) -> None:
        super().__init__()
        self.size = size

    def wrap(self, *_: float) -> tuple[float, float]:
        return self.size, self.size

    def draw(self) -> None:
        self.canv.setStrokeColor(BOX)
        self.canv.setLineWidth(0.8)
        self.canv.roundRect(0, 0, self.size, self.size, 2.4, stroke=1, fill=0)


def _checklist(items: list[str], st: dict[str, ParagraphStyle], s: float, width: float) -> Flowable:
    """A list in the notes (e.g. one the editor added): tick boxes, as the to-do tables have."""
    box = 7.5 * s
    gutter = 7 * mm * s
    rows = [[_Box(box), Paragraph(item, st["li"])] for item in items]
    table = Table(rows, colWidths=[gutter, width - gutter], hAlign="LEFT")
    table.setStyle(
        TableStyle(
            [
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 0),
                ("RIGHTPADDING", (0, 0), (-1, -1), 0),
                ("TOPPADDING", (0, 0), (0, -1), 3.2 * s),
                ("TOPPADDING", (1, 0), (1, -1), 0),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 2.5 * s),
            ]
        )
    )
    return table


def _numbered(text: str) -> str:
    """'3 Qualifying R&D activities' -> the number in mint, like Ignite's section markers."""
    number, _, rest = text.partition(" ")
    if number.isdigit() and rest:
        return f'<font color="#0AEBBF" name="SG-Bold">{number}</font>&nbsp;&nbsp;{rest}'
    return text


def _table(block: Block, st: dict[str, ParagraphStyle], s: float, width: float) -> Flowable:
    if "doc-kpis" in block.css:
        return _kpis(block, st, s, width)
    if "doc-todo" in block.css:
        return _todo_table(block, st, s, width)
    numeric = "doc-costs" in block.css
    commands: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2 * s),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2 * s),
        ("LEFTPADDING", (0, 0), (-1, -1), 4 * s),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4 * s),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
    ]
    data = []
    for r, (css, cells) in enumerate(block.rows):
        header = r < block.header_rows
        data.append([_cell(block, css, header, c, cell, st, numeric) for c, cell in enumerate(cells)])
        commands += _row_style(css, r, header)
    table = Table(data, colWidths=_widths(block, width, numeric), repeatRows=block.header_rows, hAlign="LEFT")
    table.setStyle(TableStyle([*commands, ("ROUNDEDCORNERS", [5 * s] * 4)]))
    return table


def _todo_table(block: Block, st: dict[str, ParagraphStyle], s: float, width: float) -> Flowable:
    """The notes' to-do tables, in the report's table style: a tick box where the activities have their
    number, the item in bold, then what to ask or do. A one-cell row is a group label across the table,
    shaded like the cost table's total row."""
    columns = max(len(cells) for _, cells in block.rows)
    gutter = 7 * mm * s
    rest = width - gutter
    widths = [gutter, rest * 0.3, rest * 0.7] if columns == 3 else [gutter, rest]
    commands: list[Any] = [
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("TOPPADDING", (0, 0), (-1, -1), 3.2 * s),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3.2 * s),
        ("LEFTPADDING", (0, 0), (-1, -1), 4 * s),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4 * s),
        ("TOPPADDING", (0, block.header_rows), (0, -1), 5 * s),
        ("LINEBELOW", (0, 0), (-1, -1), 0.5, RULE),
    ]
    data: list[list[Any]] = []
    for r, (css, cells) in enumerate(block.rows):
        if r < block.header_rows:
            data.append([Paragraph(cell, st["th"]) for cell in cells])
            commands += _row_style(css, r, True)
        elif "doc-group" in css:
            label = Paragraph(f'<font name="OS-Bold">{_plain(cells[0])}</font>', st["th"])
            data.append([label] + [""] * (columns - 1))
            commands += [("SPAN", (0, r), (-1, r)), ("TOPPADDING", (0, r), (-1, r), 8 * s)]
            if r + 1 < len(block.rows):  # a group label never ends a page: it stays with its first row
                commands.append(("NOSPLIT", (0, r), (-1, r + 1)))
        else:
            row: list[Any] = [_Box(7.5 * s)]
            for c, cell in enumerate(cells[1:], 1):
                item = c == 1 and columns == 3  # the item: bold and dark, to scan down the table
                text = cell.replace("<b>", '<font name="OS-Bold" color="#1E063D">').replace("</b>", "</font>")
                row.append(Paragraph(text if item else cell, st["cell"]))
            data.append(row)
    table = Table(data, colWidths=widths, repeatRows=block.header_rows, hAlign="LEFT")
    table.setStyle(TableStyle([*commands, ("ROUNDEDCORNERS", [5 * s] * 4)]))
    return table


def _cell(  # noqa: PLR0911, PLR0917 - one cell needs its table, row and column
    block: Block, css: str, header: bool, c: int, cell: str, st: dict[str, ParagraphStyle], numeric: bool
) -> Paragraph:
    right = numeric and c > 0
    if header:
        return Paragraph(cell, ParagraphStyle("thr", st["th"], alignment=TA_RIGHT) if right else st["th"])
    style = st["cell_num"] if right else st["cell"]
    if "doc-credit" in css or ("doc-wp" in block.css and c == 0):  # the credit and WP numbers stand out
        return Paragraph(f'<font name="SG-Bold" color="#1E063D">{_plain(cell)}</font>', style)
    if "doc-req" in block.css:  # the notes' requirement tables: compact
        text = f'<font name="OS-Bold" color="#1E063D">{_plain(cell)}</font>' if c == 0 else cell
        return Paragraph(text, st["req_source"] if c == 2 else st["req"])
    if "doc-wp" in block.css and c == 1:  # the activity name, to scan down the table
        return Paragraph(f'<font name="OS-Bold" color="#1E063D">{_plain(cell)}</font>', style)
    if "doc-wp" in block.css and c == 3:  # 'based on': secondary
        return Paragraph(cell, st["cell_note"])
    if "doc-rate" in css and "<br/>" in cell:  # 'Tax credit rate: SME' and, smaller, why
        head, _, reason = cell.partition("<br/>")
        size = st["cell_note"].fontSize
        return Paragraph(f'{head}<br/><font size="{size:.1f}" color="#475569">{_plain(reason)}</font>', style)
    return Paragraph(cell, style)


def _row_style(css: str, r: int, header: bool) -> list[Any]:
    if header:
        return [("BACKGROUND", (0, r), (-1, r), LIGHT), ("LINEBELOW", (0, r), (-1, r), 0, colors.white)]
    if "doc-total" in css:
        return [("BACKGROUND", (0, r), (-1, r), LIGHT)]
    if "doc-credit" in css:
        return [("LINEABOVE", (0, r), (-1, r), 1.2, MINT), ("LINEBELOW", (0, r), (-1, r), 0, colors.white)]
    return []


def _widths(block: Block, width: float, numeric: bool) -> list[float]:
    if numeric:
        return [width * 0.52, width * 0.16, width * 0.14, width * 0.18]
    if "doc-req" in block.css:  # notes: item | how to supply | source
        return [width * 0.25, width * 0.55, width * 0.2]
    if "doc-wp" in block.css:
        columns = len(block.rows[0][1]) if block.rows else 3
        if columns == 4:  # No. | Activity | Description | Based on
            return [width * 0.06, width * 0.27, width * 0.5, width * 0.17]
        return [width * 0.07, width * 0.31, width * 0.62]
    columns = len(block.rows[0][1]) if block.rows else 1
    return [width / columns] * columns


def _kpis(block: Block, st: dict[str, ParagraphStyle], s: float, width: float) -> Flowable:
    cells = block.rows[0][1] if block.rows else []
    row: list[list[Paragraph]] = []
    for cell in cells:
        value, _, label = cell.partition("<br/>")
        row.append(
            [
                Paragraph(
                    f'<font name="SG" size="{14 * s:.1f}" color="#1E063D">{_plain(value)}</font>',
                    ParagraphStyle("kv", st["kpi"], leading=15 * s),
                ),
                Paragraph(_plain(label), st["kpi"]),
            ]
        )
    n = max(1, len(row))
    gap = 3 * mm  # white gaps between the tiles; the row spans the full text width
    tiles = []
    for figure, caption in row:
        tile = Table([[figure], [caption]], colWidths=[width / n - gap], hAlign="LEFT")
        tile.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, -1), LIGHT),
                    ("ROUNDEDCORNERS", [6 * s] * 4),
                    ("LEFTPADDING", (0, 0), (-1, -1), 8 * s),
                    ("TOPPADDING", (0, 0), (0, 0), 8 * s),
                    ("BOTTOMPADDING", (0, -1), (0, -1), 8 * s),
                ]
            )
        )
        tiles.append(tile)
    table = Table([tiles], colWidths=[width / n] * n, hAlign="LEFT")
    table.setStyle(TableStyle([("LEFTPADDING", (0, 0), (-1, -1), 0), ("RIGHTPADDING", (0, 0), (-1, -1), 0)]))
    return KeepTogether([Spacer(1, 2 * s), table, Spacer(1, 6 * s)])


def _plain(markup: str) -> str:
    """Markup without b/i tags (for cells that get their own font)."""
    for tag in ("<b>", "</b>", "<i>", "</i>"):
        markup = markup.replace(tag, "")
    return markup


def _render(blocks: list[Block], title: str, scale: tuple[float, float]) -> PdfResult:
    _fonts()
    first = _build(blocks, title, scale, total=None)
    pages = first[1]
    pdf, _ = _build(blocks, title, scale, total=pages)
    return PdfResult(pdf, pages, scale)


def _build(
    blocks: list[Block], title: str, scale: tuple[float, float], total: int | None
) -> tuple[bytes, int]:
    buffer = BytesIO()
    doc = SimpleDocTemplate(
        buffer,
        pagesize=A4,
        leftMargin=MARGIN_X,
        rightMargin=MARGIN_X,
        topMargin=MARGIN_TOP,
        bottomMargin=MARGIN_BOTTOM,
        title=title,
        author="Ignite Group",
        subject="BSFZ application draft (FZulG)",
    )
    count = {"pages": 0}
    header = _plain(next((b.text for b in blocks if b.kind == "h1"), title)).replace("&amp;", "&")

    def page(canvas: Any, document: Any) -> None:
        count["pages"] = document.page
        width, height = A4
        canvas.saveState()
        logo_height = LOGO_WIDTH * 370 / 650
        canvas.drawImage(
            str(LOGO),
            width - MARGIN_X - LOGO_WIDTH,
            height - 12 * mm - logo_height,
            width=LOGO_WIDTH,
            height=logo_height,
            mask="auto",
        )
        if document.page > 1:  # running header: which document this page belongs to
            canvas.setFont("SG-Regular", 7.5)
            canvas.setFillColor(SLATE)
            label = header if len(header) <= 95 else header[:92].rstrip() + "…"
            canvas.drawString(MARGIN_X, height - 12 * mm - logo_height + 1.5 * mm, label)
        canvas.setStrokeColor(RULE)
        canvas.setLineWidth(0.5)
        canvas.line(MARGIN_X, 13 * mm, width - MARGIN_X, 13 * mm)
        canvas.setFont("SG-Regular", 7.5)
        canvas.setFillColor(SLATE)
        canvas.drawString(MARGIN_X, 9 * mm, "ignite-group.com")
        number = f"{document.page} / {total}" if total else str(document.page)
        canvas.drawCentredString(width / 2, 9 * mm, number)
        canvas.drawRightString(width - MARGIN_X, 9 * mm, "EXPERTS IN FUNDING")
        canvas.restoreState()

    doc.build(_flowables(blocks, scale, A4[0] - 2 * MARGIN_X), onFirstPage=page, onLaterPages=page)
    return buffer.getvalue(), count["pages"]
