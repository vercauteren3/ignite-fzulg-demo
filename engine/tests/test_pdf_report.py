"""The report document and its PDF: the same template every time, at most 4 pages: 2 for the application,
up to 2 for the consultant notes."""

from __future__ import annotations

import re
from datetime import UTC, date, datetime

from reportlab.platypus import PageBreak

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.records.extraction_result import ReviewStatus
from fzulg_draft.records.intake import IntakeForm, extract_sample, record_from_form
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.pdf_export import MAX_PAGES, _flowables, parse, to_pdf
from fzulg_draft.reports.record_report import report_from_record
from fzulg_draft.reports.report_document import NOTES_TITLE, document_html
from fzulg_draft.rules.requirements import load_requirements
from fzulg_draft.rules.rules_loader import Settings, load_settings
from fzulg_draft.samples import load_sample_text

TODAY = date(2026, 12, 8)


def _sample_report_html() -> str:
    claude = extract_sample(load_sample_text("musterfeld"), created_at=datetime(2026, 12, 8, tzinfo=UTC))
    values = {f.field: _raw(f.value) for f in claude.fields}
    confirm = [f.field for f in claude.fields if f.status is ReviewStatus.INFERRED]
    form = IntakeForm(country="Germany", scheme="FZulG", values=values, confirmed=confirm, analyst="LV")
    record = record_from_form(form, previous=claude, created_at=datetime(2026, 12, 8, 1, tzinfo=UTC))
    report = report_from_record(record, load_settings(), today=TODAY)
    return document_html(report.draft, report.record, report.notes)


def _raw(value: object) -> str:
    if value is None:
        return ""
    return ", ".join(map(str, value)) if isinstance(value, list) else str(value)


# --- the document ----------------------------------------------------------------------------------


def test_the_application_part_has_no_quotes_ratings_or_prompts(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    html = document_html(build_draft(musterfeld, settings, today=today))
    application = html.split(NOTES_TITLE)[0]
    for internal in ("“", "Confidence", "Consultant to add", "Client said", "Suggested"):
        assert internal not in application, internal
    for heading in ("1 Project summary", "2 Technical uncertainty", "3 Qualifying R&amp;D activities",
                    "4 Eligible costs and estimated tax credit"):  # fmt: skip
        assert heading in application
    assert "€117,250" in application


def test_the_notes_page_holds_only_what_to_verify_and_ask(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    notes = document_html(build_draft(musterfeld, settings, today=today)).split(NOTES_TITLE)[1]
    for part in ("Ignite does when filing", "Check the estimate", "€110,250", "time records"):
        assert part in notes, part
    for extra in ("Confidence", "“", "Screen result"):  # the brief asks for the bare minimum
        assert extra not in notes, extra


def test_the_approach_sentence_is_not_repeated_down_the_activities(
    musterfeld: Enquiry, settings: Settings, today: date
) -> None:
    html = document_html(build_draft(musterfeld, settings, today=today)).split(NOTES_TITLE)[0]
    assert html.count("testing three signal-processing methods") == 2  # summary and uncertainty only
    assert "Feasibility investigation" not in html  # the open question itself is section 2, not a row


def test_the_record_report_names_its_record_on_the_notes_page() -> None:
    html = _sample_report_html()
    assert "reviewed by LV" in html.split(NOTES_TITLE)[1]


def test_a_held_draft_has_no_cost_table_or_figures(website: Enquiry, settings: Settings, today: date) -> None:
    html = document_html(build_draft(website, settings, today=today))
    assert "doc-costs" not in html and "doc-kpis" not in html
    assert "Draft held" in html


def test_client_text_is_escaped(make_enquiry, settings: Settings, today: date) -> None:  # type: ignore[no-untyped-def]
    html = document_html(build_draft(make_enquiry(company_name="<b>Evil</b> GmbH"), settings, today=today))
    assert "<b>Evil</b>" not in html and "&lt;b&gt;Evil&lt;/b&gt;" in html


# --- the PDF -----------------------------------------------------------------------------------------


def test_the_sample_is_a_pdf_of_at_most_four_pages() -> None:
    result = to_pdf(_sample_report_html(), title="Sample")
    assert result.pdf.startswith(b"%PDF")
    assert result.pages <= MAX_PAGES
    assert result.scale[0] == 1.0  # the application text is never shrunk for the sample


def test_the_notes_always_start_on_a_new_page() -> None:
    flow = _flowables(parse(_sample_report_html()), (1.0, 1.0), 400)
    breaks = [i for i, f in enumerate(flow) if isinstance(f, PageBreak)]
    assert len(breaks) == 1


def test_too_much_text_is_made_smaller_and_reported() -> None:
    long = "<h1>Long</h1>" + "".join(f"<p>{'Many words in this paragraph. ' * 40}</p>" for _ in range(40))
    result = to_pdf(long)
    assert result.scale == (0.82, 0.78)  # tried every size
    assert not result.fits and result.pages > MAX_PAGES  # the page can warn


def test_editor_html_is_read_as_the_consultant_left_it() -> None:
    blocks = parse(
        "<h2>1 Summary</h2><div>Typed in a <b>div</b><br>new line</div><p><i>open italic</p>"
        "<ul><li>one</li><li>two</li></ul><span>loose text</span>"
    )
    kinds = [(b.kind, b.text or b.items) for b in blocks]
    assert kinds[0] == ("h2", "1 Summary")
    assert kinds[1] == ("p", "Typed in a <b>div</b><br/>new line")
    assert kinds[2] == ("p", "<i>open italic</i>")  # an unclosed tag is closed
    assert kinds[3] == ("ul", ["one", "two"])
    assert kinds[4] == ("p", "loose text")  # nothing typed is lost
    assert to_pdf("<p>a &amp; b &lt;c&gt;</p>").pdf.startswith(b"%PDF")


# --- content review ---------------------------------------------------------------------------------


def _application() -> str:
    return _sample_report_html().split(NOTES_TITLE)[0]


def _notes_part() -> str:
    return _sample_report_html().split(NOTES_TITLE)[1]


def test_the_summary_is_one_paragraph_with_approach_partner_and_effort() -> None:
    summary = _application().split("<h2>1 Project summary</h2>")[1].split("<h2>")[0]
    assert summary.count("<p>") == 1
    for part in ("Musterfeld Sensorik GmbH (Augsburg, 85 employees) makes vibration sensors",
                 "three signal-processing methods", "A university lab runs part of",
                 "Four engineers work on it", "about 29 person-months a year"):  # fmt: skip
        assert part in summary, part


def test_each_activity_names_this_projects_own_work() -> None:
    table = _application().split("doc-wp")[1].split("</table>")[0]
    for part in ("Based on", "Develop three signal-processing methods", "on the test rig",
                 "Compare the three signal-processing methods", "A university lab runs part of",
                 "Approach", "Contract research costs"):  # fmt: skip
        assert part in table, part
    generic_text = ("at the core of the technical problem", "Plan and run experiments on a test rig or")
    for generic in generic_text:
        assert generic not in table, generic
    assert "Total effort: about 29 person-months a year" in _application()


def test_the_cost_table_shows_why_35_percent_and_the_cap() -> None:
    application = _application()
    assert "Tax credit rate: SME" in application
    assert "85 employees (fewer than 250) and revenue of €14,000,000 (up to €50,000,000)" in application
    assert "Below the €12,000,000 annual cap" in application


NOTE_GROUPS = (  # Strengthen the draft appears only when the draft has gaps no row asks about
    "Ask the client",
    "Check the estimate",
    "Ignite does when filing",
    "After the certificate: claim at the tax office",
)


def test_the_notes_are_a_plain_to_do_list_before_filing() -> None:
    """No internal banner, a short clear summary, item + plain English how, no sources."""
    notes = _notes_part()
    assert "Remove this page" not in notes
    for technical in (
        "requirements_fzulg.toml",
        "BSFZ form overview",
        "BSFZ guide",
        "FZulG §",
        "(Client enquiry)",
    ):
        assert technical not in notes, technical
    assert re.search(r"Before filing: \d+ to ask the client", notes)
    assert re.search(r"\d+ of \d+ items from the client are in", notes)
    assert [notes.index(g) for g in NOTE_GROUPS] == sorted(notes.index(g) for g in NOTE_GROUPS)
    assert "Questions for the client" not in notes  # the questions are the rows of Ask the client


def test_ask_the_client_says_what_to_ask_in_plain_words() -> None:
    notes = _notes_part()
    ask = notes.split("Ask the client")[1].split("Check the estimate")[0]
    for part in ("Liable to tax in Germany", "Is the company liable to tax in Germany",
                 "ELSTER", "apply now", "Project period", "end missing", "Work plan",
                 "What is new compared with existing products or methods"):  # fmt: skip
        assert part in ask, part
    assert notes.count("What is new compared with existing products or methods") == 1  # asked once
    assert "§ 290 HGB" not in ask and "(question b)" not in ask
    assert "(equipment details missing)" not in ask
    filing = notes.split("Ignite does when filing")[1].split("After the certificate")[0]
    for part in ("German", "Ignite as the paid advisor", "closing declarations"):
        assert part in filing, part
    estimate = notes.split("Check the estimate")[1].split("Ignite does when filing")[0]
    for part in ("simplified rules", "planned figures", "No 20% overhead", "€110,250"):
        assert part in estimate, part


def test_every_rule_has_a_plain_ask() -> None:
    for r in load_requirements():
        assert r.ask and len(r.ask) <= 140, r.id


def test_a_website_only_record_still_fits() -> None:
    """Only the contact form and the funding scan: nearly every rule is missing, the PDF still fits."""
    website = {"contact.first_name": "Anna", "company.company_name": "Beispiel GmbH",
               "funding_scan.applicant_type": "company", "funding_scan.collaboration": "alone",
               "company.employees": "40", "company.annual_revenue_eur": "5000000",
               "team.team_size": "2", "team.time_share_pct": "50", "costs.personnel_costs_eur": "120000",
               "claim.claim_years": "2026", "project.problem": "A self-cleaning filter for dairy lines.",
               "company.business_description": "Makes filters.",
               "project.project_start": "2026-01"}  # fmt: skip
    form = IntakeForm(country="Germany", scheme="FZulG", values=website, analyst="LV")
    record = record_from_form(form, created_at=datetime(2026, 12, 8, 1, tzinfo=UTC))
    report = report_from_record(record, load_settings(), today=TODAY)
    result = to_pdf(document_html(report.draft, report.record, report.notes), title="Website only")
    assert result.fits, result.pages


def test_ask_the_client_is_split_into_short_groups() -> None:
    ask = _notes_part().split("Ask the client")[1].split("Check the estimate")[0]
    labels = re.findall(r'<tr class="doc-group"><td colspan="3">([^<]+)</td></tr>', ask)
    assert labels[:2] == ["Eligibility", "Company"] and "Project" in labels
    assert ask.index("Company") < ask.index("ELSTER") < ask.index("Project") < ask.index("Work plan")


def test_the_notes_use_the_reports_own_tables() -> None:
    """The notes look like the report, not like a different document."""
    notes = _notes_part()
    assert "<ul>" not in notes and "<li>" not in notes
    for title in ("Ask the client", "Check the estimate", "Ignite does when filing",
                  "After the certificate: claim at the tax office"):  # fmt: skip
        section = notes.split(title)[1]
        assert section.removeprefix("</h3>").startswith(
            ('<p class="doc-intro">', '<table class="doc-todo">')
        ), title


def test_the_summary_stands_out_in_a_panel() -> None:
    assert re.search(r'<p class="doc-key">Before filing: \d+ to ask the client', _notes_part())


def test_every_rule_has_a_group_and_the_record_carries_it() -> None:
    assert {r.group for r in load_requirements()} == {
        "Eligibility", "Company", "Project", "Contractors, partners and equipment", "Costs and funding",
        "Tax office",
    }  # fmt: skip
    record = extract_sample(load_sample_text("musterfeld"), created_at=datetime(2026, 12, 8, tzinfo=UTC))
    assert record.application[0].group == "Eligibility"


def test_to_do_tables_have_a_box_column_and_full_width_group_rows() -> None:
    from fzulg_draft.reports.pdf_export import _Box, _fonts, _styles, _table  # noqa: PLC0415

    _fonts()
    html = ('<table class="doc-todo"><tr><th></th><th>Item</th><th>What to ask</th></tr>'
            '<tr class="doc-group"><td colspan="3">Company</td></tr>'
            "<tr><td></td><td><strong>Linked companies</strong></td><td>Part of a group?</td></tr>"
            "</table>")  # fmt: skip
    table = _table(parse(html)[0], _styles(1.0), 1.0, 400)
    assert len(table._colWidths) == 3
    assert isinstance(table._cellvalues[2][0], _Box)  # the tick box, like the NO. column of the activities
    assert any(c[0] == "SPAN" and tuple(c[1]) == (0, 1) for c in table._spanCmds)  # the group label spans
    assert any(c[0] == "NOSPLIT" and tuple(c[1]) == (0, 1) for c in table._nosplitCmds)  # stays with its row


def test_the_activities_list_is_numbered() -> None:
    from reportlab.platypus import ListFlowable  # noqa: PLC0415

    html = "<h2>3 Qualifying R&amp;D activities</h2><ul><li>Build a chamber.</li><li>Compare.</li></ul>"
    flow = _flowables(parse(html), (1.0, 1.0), 400)
    lists = [f for f in flow if isinstance(f, ListFlowable)]
    assert lists and lists[0]._bulletType == "1"
