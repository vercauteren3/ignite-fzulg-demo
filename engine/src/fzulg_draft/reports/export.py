"""The draft as Markdown and as Word, from one shared layout.

`draft_blocks` turns a Draft into a flat list of neutral blocks (heading, paragraph, quote, bullets,
table). `blocks_markdown`, `blocks_docx` and `blocks_html` only format those blocks, so every format says the
same thing: Markdown for the command line, quick copying and the golden-file test; Word so the consultant
can edit the draft before sending; HTML for the reports page's editor.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from html import escape
from io import BytesIO

import docx

from fzulg_draft.records.result_types import (
    STATUS_LABELS,
    VERDICT_LABELS,
    Activity,
    CostEstimate,
    Draft,
    Evidence,
    Section,
)
from fzulg_draft.reports.phrasing import in_this_project
from fzulg_draft.reports.text_helpers import format_pct, year_list
from fzulg_draft.rules.tax_credit import format_eur

DRAFT_NOTICE = "FIRST DRAFT: for consultant review"


@dataclass(frozen=True)
class Heading:
    text: str
    level: int  # 1 = document title, 2 = section


@dataclass(frozen=True)
class Paragraph:
    text: str
    emphasis: bool = False


@dataclass(frozen=True)
class Quote:
    text: str
    label: str


@dataclass(frozen=True)
class Bullets:
    items: tuple[str, ...]


@dataclass(frozen=True)
class Table:
    header: tuple[str, ...]
    rows: tuple[tuple[str, ...], ...]


Block = Heading | Paragraph | Quote | Bullets | Table


def draft_blocks(draft: Draft, *, more: Iterable[Block] = (), footer: str | None = None) -> tuple[Block, ...]:
    """The whole draft, top to bottom; `more` goes before the closing line, `footer` replaces its text."""
    blocks: list[Block] = [*_header(draft)]
    for section in draft.sections:
        blocks.extend(_section(draft, section))
    if draft.questions:
        blocks += [Heading("Questions for the client", 2), Bullets(draft.questions)]
    if draft.checklist:
        items = tuple(f"{item.text} (Source: {item.source})" for item in draft.checklist)
        blocks += [Heading("Check before submitting", 2), Bullets(items)]
    blocks.extend(more)
    blocks.append(
        Paragraph(footer or draft.rules_label + ". No AI was used: rules and templates only.", True)
    )
    return tuple(blocks)


def _header(draft: Draft) -> list[Block]:
    enquiry = draft.enquiry
    years = year_list(draft.costs.years)
    lines: list[Block] = [
        Heading(draft.title, 1),
        Paragraph(f"{enquiry.company_name} · claim year(s) {years} · {DRAFT_NOTICE}", emphasis=True),
    ]
    verdict = VERDICT_LABELS[draft.screen.verdict]
    if draft.held:
        lines.append(Paragraph(f"Draft held. Screen result: {verdict}.", emphasis=True))
    elif draft.overridden:
        lines.append(
            Paragraph(f"Overridden by consultant: drafted although the screen says {verdict}.", True)
        )
    else:
        lines.append(Paragraph(f"Screen result: {verdict}.", emphasis=True))
    lines.extend(Paragraph(reason) for reason in draft.screen.reasons)
    return lines


def _section(draft: Draft, section: Section) -> list[Block]:
    blocks: list[Block] = [
        Heading(section.title, 2),
        Paragraph(f"Confidence: {STATUS_LABELS[section.confidence]}. {section.confidence_reason}", True),
        *(Paragraph(text) for text in section.paragraphs),
    ]
    if section.key == "activities":
        blocks.append(Bullets(tuple(activity_line(a) for a in draft.activities)))
    if section.key == "costs" and not draft.held:
        blocks.append(cost_table(draft.costs))
    if section.gaps:
        blocks += [Paragraph("To add before sending:"), Bullets(section.gaps)]
    quotes = unique_evidence(section.evidence)
    if quotes:
        blocks.append(Paragraph("Client said:"))
        blocks.extend(Quote(item.sentence, item.label) for item in quotes)
    return blocks


def activity_line(activity: Activity) -> str:
    """'Title: description.' plus what it means in this project, from the client's triggering sentence."""
    line = f"{activity.title}: {activity.description}"
    if not activity.supported:
        return f"{line} Suggested: confirm with the client."
    project = in_this_project(activity.evidence[0].sentence).rstrip(".")
    return f"{line} In this project: {project}."


def cost_table(costs: CostEstimate) -> Table:
    rows: list[tuple[str, ...]] = [
        (line.label, format_eur(line.input_eur), format_pct(line.share), format_eur(line.eligible_eur))
        for line in costs.lines
    ]
    rows.append(("Eligible costs", "", "", format_eur(costs.eligible_eur)))
    if costs.cap_applied:
        rows.append(("After the annual cap", "", "", format_eur(costs.capped_eligible_eur)))
    size = "SME" if costs.sme else "standard"
    rows.append((f"Rate ({size})", "", format_pct(costs.rate), ""))
    rows.append(("Indicative credit per year", "", "", format_eur(costs.credit_per_year_eur)))
    if len(costs.years) > 1:
        rows.append(
            (f"Indicative credit, {len(costs.years)} years", "", "", format_eur(costs.credit_total_eur))
        )
    if costs.credit_without_equipment_per_year_eur is not None:
        without = format_eur(costs.credit_without_equipment_per_year_eur)
        rows.append(("Per year if the equipment is not project-only", "", "", without))
    return Table(("Cost line", "Amount entered", "Share counted", "Eligible"), tuple(rows))


def unique_evidence(evidence: tuple[Evidence, ...]) -> tuple[Evidence, ...]:
    """Each client sentence once per section, in first-seen order (two cues can hit the same sentence)."""
    seen: set[tuple[str, str]] = set()
    unique: list[Evidence] = []
    for item in evidence:
        key = (item.field, item.sentence)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return tuple(unique)


# Markdown


def to_markdown(draft: Draft) -> str:
    """The full draft as one Markdown document, ending in a newline."""
    return blocks_markdown(draft_blocks(draft))


def blocks_markdown(blocks: Iterable[Block]) -> str:
    return "\n\n".join(_block(block) for block in blocks) + "\n"


def _block(block: Block) -> str:
    match block:
        case Heading(text, level):
            return f"{'#' * level} {text}"
        case Paragraph(text, emphasis):
            return f"**{text}**" if emphasis else text
        case Quote(text, label):
            return f"> “{text}”  \n> _{label}_"
        case Bullets(items):
            return "\n".join(f"- {item}" for item in items)
        case Table(header, rows):
            lines = [_row(header), _row(tuple("---" for _ in header)), *(_row(row) for row in rows)]
            return "\n".join(lines)
    raise TypeError(f"unknown block: {block!r}")  # pragma: no cover - Block is a closed union


def _row(cells: tuple[str, ...]) -> str:
    return "| " + " | ".join(cell.replace("|", "\\|") for cell in cells) + " |"


# Word


def to_docx(draft: Draft) -> bytes:
    """The full draft as .docx bytes (python-docx's default template: Quote, List Bullet, Table Grid)."""
    return blocks_docx(draft_blocks(draft))


def blocks_docx(blocks: Iterable[Block]) -> bytes:
    document = docx.Document()
    for block in blocks:
        _add(document, block)
    buffer = BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _add(document: docx.document.Document, block: Block) -> None:
    match block:
        case Heading(text, level):
            document.add_heading(text, level=0 if level == 1 else 1)
        case Paragraph(text, emphasis):
            document.add_paragraph().add_run(text).bold = emphasis
        case Quote(text, label):
            document.add_paragraph(f"“{text}” ({label})", style="Quote")
        case Bullets(items):
            for item in items:
                document.add_paragraph(item, style="List Bullet")
        case Table(header, rows):
            table = document.add_table(rows=1 + len(rows), cols=len(header), style="Table Grid")
            for row_cells, values in zip(table.rows, (header, *rows), strict=True):
                for cell, value in zip(row_cells.cells, values, strict=True):
                    cell.text = value


# HTML (for the reports page: only the tags its editor and its Word export keep)


def blocks_html(blocks: Iterable[Block]) -> str:
    """The blocks as simple HTML, every text escaped. A table becomes a list, one row per item."""
    return "".join(_html(block) for block in blocks)


def _html(block: Block) -> str:
    match block:
        case Heading(text, level):
            return f"<h{level}>{escape(text)}</h{level}>"
        case Paragraph(text, emphasis):
            return f"<p><strong>{escape(text)}</strong></p>" if emphasis else f"<p>{escape(text)}</p>"
        case Quote(text, label):
            return f"<p><em>“{escape(text)}”</em> ({escape(label)})</p>"
        case Bullets(items):
            return "<ul>" + "".join(f"<li>{escape(item)}</li>" for item in items) + "</ul>"
        case Table(header, rows):
            lines = [  # 'Personnel: amount entered €280,000, share counted 100%, eligible €280,000'
                row[0]
                + ": "
                + ", ".join(f"{h.lower()} {c}" for h, c in zip(header[1:], row[1:], strict=True) if c)
                for row in rows
            ]
            return _html(Bullets(tuple(lines)))
    raise TypeError(f"unknown block: {block!r}")  # pragma: no cover - Block is a closed union
