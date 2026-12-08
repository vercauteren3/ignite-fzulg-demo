"""The web app end to end through FastAPI's TestClient: form, errors, review page, downloads and queue.

Every test uses a fresh SQLite file and a clock fixed at 8 December 2026, 10:00 UTC, so pages are the same
on every run. Page text is compared after HTML unescaping ("R&D" is sent as "R&amp;D"), except in the
escaping test, which checks the raw HTML.
"""

from __future__ import annotations

import html
import re
import warnings
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest

from fzulg_draft.records.database import EnquiryStore
from fzulg_draft.records.enquiry import Enquiry, validate_enquiry
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.samples import load_sample
from fzulg_draft.web.app import DOCX_MEDIA_TYPE, create_app
from fzulg_draft.web.form_input import enquiry_to_form
from fzulg_draft.web.page_data import company_slug

with warnings.catch_warnings():
    # Starlette 1.x asks for the httpx2 package; the httpx dev dependency works the same for these tests.
    warnings.simplefilter("ignore", UserWarning)
    from fastapi.testclient import TestClient

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
UNCERTAINTY = (
    "Nobody knows yet whether the early signal of damage can be told apart from normal pump noise "
    "with so little computing power on the chip."
)
NO_COST = "Enter at least one R&D cost: personnel, contractors or depreciation."

Form = dict[str, str | list[str]]


class Clock:
    """A clock the test sets by hand; the app reads the time only through it."""

    def __init__(self, now: datetime) -> None:
        self.now = now

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture
def clock() -> Clock:
    return Clock(NOW)


@pytest.fixture
def store(tmp_path: Path) -> EnquiryStore:
    return EnquiryStore(tmp_path / "enquiries.sqlite3")


@pytest.fixture
def client(settings: Settings, store: EnquiryStore, clock: Clock) -> Iterator[TestClient]:
    with TestClient(create_app(settings, store, clock=clock)) as test_client:
        yield test_client


def sample_form(name: str = "musterfeld", **changes: str | list[str]) -> Form:
    """The form values a browser sends for a sample enquiry, with some fields changed."""
    form = enquiry_to_form(validate_enquiry(load_sample(name), today=NOW.date()))
    form.update(changes)
    return form


def post(client: TestClient, form: Form) -> httpx.Response:
    return client.post("/enquiries", data=form, follow_redirects=False)


def text(response: httpx.Response) -> str:
    return html.unescape(response.text)


def submit(client: TestClient, form: Form) -> str:
    """Post a valid form and return the review page's address."""
    response = post(client, form)
    assert response.status_code == 303, text(response)
    return response.headers["location"]


# --- Posting the samples -----------------------------------------------------------------------------


def test_sample_enquiry_is_screened_and_drafted(client: TestClient) -> None:
    response = post(client, sample_form())
    assert response.status_code == 303
    assert response.headers["location"] == "/enquiries/1"

    page = text(client.get("/enquiries/1"))
    for expected in (
        "entered 8 December 2026, 10:00 UTC",
        "€117,250",
        "Likely R&D",
        UNCERTAINTY,
        "Statement of technical uncertainty",
        "working title",
        "Client said",
        "What makes it technically uncertain?",
        "To add before sending",
        "Questions for the client",
        "Check before submitting",
        "No AI was used: rules and templates only.",
        "Download Word",
        "Back to queue",
    ):
        assert expected in page, expected
    assert "Draft anyway" not in page
    # A checklist source that is a web address becomes a link.
    assert '<a href="https://ignite-group.com/de-en/grants/forschungszulage/forschungszulagengesetz/"' in page


def test_amounts_typed_the_way_people_type_them(client: TestClient) -> None:
    location = submit(client, sample_form(personnel_costs_eur="280.000 €", annual_revenue_eur="14,000,000"))
    assert "€117,250" in text(client.get(location))


def test_routine_enquiry_is_held_until_the_consultant_overrides(client: TestClient) -> None:
    location = submit(client, sample_form("website"))
    held = text(client.get(location))
    assert "Draft held" in held
    assert "Likely routine work" in held
    assert f'href="{location}?override=1"' in held
    assert "Draft anyway" in held
    assert "Statement of technical uncertainty" not in held

    overridden = text(client.get(f"{location}?override=1"))
    assert "Overridden by consultant" in overridden
    assert "Statement of technical uncertainty" in overridden
    assert "Back to screen result" in overridden
    assert "Draft anyway" not in overridden
    assert f'href="{location}/draft.docx?override=1"' in overridden


# --- Wrong input -------------------------------------------------------------------------------------


def test_field_error_is_shown_under_its_field_and_typed_values_are_kept(
    client: TestClient, store: EnquiryStore
) -> None:
    response = post(client, sample_form(time_share_pct="150"))
    assert response.status_code == 422
    page = text(response)
    assert re.search(r'id="time_share_pct-error"[^>]*>\s*Must be 100 or less\.', page)
    assert 'value="Musterfeld Sensorik GmbH"' in page
    assert 'value="150"' in page
    assert UNCERTAINTY in page
    assert re.search(r'value="2026"\s+checked', page)
    assert '<a href="#time_share_pct">Share of their time (%)</a>: Must be 100 or less.' in page
    assert store.list() == []


def test_missing_costs_error_is_shown_at_the_top(client: TestClient) -> None:
    form = sample_form(personnel_costs_eur="0", contractor_costs_eur="0", equipment_depreciation_eur="0")
    response = post(client, form)
    assert response.status_code == 422
    page = text(response)
    assert NO_COST in page
    assert page.index(NO_COST) < page.index('name="company_name"')


def test_blank_form_lists_what_is_missing(client: TestClient) -> None:
    response = post(client, {})
    assert response.status_code == 422
    page = text(response)
    assert re.search(r'id="company_name-error"[^>]*>\s*Required\.', page)
    assert re.search(r'id="claim_years-error"[^>]*>\s*Tick at least one claim year\.', page)


def test_hostile_text_is_escaped_on_every_page(client: TestClient) -> None:
    hostile = "<script>alert(1)</script>"
    rejected = post(client, sample_form(company_name=hostile, time_share_pct="150"))
    location = submit(client, sample_form(company_name=hostile))
    for response in (rejected, client.get(location), client.get(f"{location}?override=1"), client.get("/")):
        assert "&lt;script&gt;" in response.text
        assert "<script>alert(1)" not in response.text


def test_huge_text_gets_a_length_error_next_to_the_field(client: TestClient, store: EnquiryStore) -> None:
    response = post(client, sample_form(problem="x" * 6000))
    assert response.status_code == 422
    assert re.search(r'id="problem-error"[^>]*>\s*Too long', text(response))
    assert store.list() == []


def test_unknown_enquiry_is_a_404_page(client: TestClient) -> None:
    for url in ("/enquiries/999", "/enquiries/abc", "/enquiries/999/draft.docx", "/enquiries/999/draft.md"):
        response = client.get(url)
        assert response.status_code == 404, url
        assert response.headers["content-type"].startswith("text/html")
    assert "No enquiry 999" in text(client.get("/enquiries/999"))
    assert client.get("/no-such-page").status_code == 404
    # After a form with errors the address bar shows /enquiries; opening it leads back to the queue.
    assert client.get("/enquiries", follow_redirects=False).headers["location"] == "/"


def test_unexpected_error_shows_a_plain_error_page(
    settings: Settings, store: EnquiryStore, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken() -> list[object]:
        raise RuntimeError("disk on fire")

    monkeypatch.setattr(store, "list", broken)
    with TestClient(create_app(settings, store, clock=clock), raise_server_exceptions=False) as client:
        response = client.get("/")
    assert response.status_code == 500
    assert "Something went wrong" in text(response)
    assert "disk on fire" not in response.text


# --- Downloads ---------------------------------------------------------------------------------------


def test_word_and_markdown_downloads(client: TestClient) -> None:
    location = submit(client, sample_form())
    word = client.get(f"{location}/draft.docx")
    assert word.status_code == 200
    assert word.headers["content-type"] == DOCX_MEDIA_TYPE
    assert word.headers["content-disposition"] == (
        'attachment; filename="musterfeld-sensorik-gmbh-bsfz-draft.docx"'
    )
    assert word.content.startswith(b"PK")  # a .docx is a zip file

    markdown = client.get(f"{location}/draft.md")
    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/markdown")
    assert markdown.headers["content-disposition"].endswith('-bsfz-draft.md"')
    assert "€117,250" in markdown.text


def test_downloads_follow_the_override(client: TestClient) -> None:
    location = submit(client, sample_form("website"))
    assert "Draft held" in client.get(f"{location}/draft.md").text
    overridden = client.get(f"{location}/draft.md?override=1").text
    assert "Overridden by consultant" in overridden
    assert "Statement of technical uncertainty" in overridden
    assert client.get(f"{location}/draft.docx?override=1").status_code == 200


def test_company_slug() -> None:
    assert company_slug("Musterfeld Sensorik GmbH") == "musterfeld-sensorik-gmbh"
    assert company_slug("Müller & Söhne Straßenbau GmbH") == "mueller-soehne-strassenbau-gmbh"
    assert company_slug("<script>alert(1)</script>") == "script-alert-1-script"
    assert company_slug("株式会社") == "enquiry"
    assert len(company_slug("A" * 300)) <= 60


# --- Queue -------------------------------------------------------------------------------------------


def test_queue_lists_enquiries_newest_first(client: TestClient, clock: Clock) -> None:
    submit(client, sample_form())
    clock.now = NOW + timedelta(hours=1)
    submit(client, sample_form("website"))

    page = text(client.get("/"))
    assert page.index("Brandt Haushaltswaren GmbH") < page.index("Musterfeld Sensorik GmbH")
    for expected in ("8 Dec 2026, 10:00 UTC", "€117,250", "Held", "Likely R&D", "Likely routine work"):
        assert expected in page, expected
    for label in ("Strong", "Needs review", "Weak", "Not drafted"):
        assert label in page, label
    assert 'href="/enquiries/1"' in page and 'href="/enquiries/2"' in page
    assert "New enquiry" in page


def test_empty_queue_offers_the_samples(client: TestClient) -> None:
    page = text(client.get("/"))
    assert "Try the sample enquiry" in page
    assert "Try a routine enquiry" in page
    assert 'href="/enquiries/new?sample=musterfeld"' in page
    assert 'href="/enquiries/new?sample=website"' in page


# --- The form ----------------------------------------------------------------------------------------


def test_form_has_every_field_and_the_claimable_years(client: TestClient) -> None:
    page = text(client.get("/enquiries/new"))
    for name in Enquiry.model_fields:
        assert f'name="{name}"' in page, name
    for year in range(2022, 2027):
        assert f'name="claim_years" value="{year}"' in page
    assert 'value="2021"' not in page and 'value="2027"' not in page
    assert 'type="month"' in page
    assert 'inputmode="numeric"' in page
    assert "What could fail technically? What is not known yet?" in page
    assert "Load sample enquiry" in page and "Load routine example" in page


def test_form_is_prefilled_from_a_sample(client: TestClient) -> None:
    page = text(client.get("/enquiries/new?sample=musterfeld"))
    assert 'value="Musterfeld Sensorik GmbH"' in page
    assert 'value="280000"' in page
    assert 'value="2025-03"' in page
    assert UNCERTAINTY in page

    blank = client.get("/enquiries/new?sample=nope")
    assert blank.status_code == 200
    assert "Musterfeld Sensorik GmbH" not in text(blank)
    assert re.search(r'name="company_name"[^>]*value=""', blank.text)


# --- Determinism and plumbing ------------------------------------------------------------------------


def test_reopening_next_year_gives_the_same_draft(settings: Settings, store: EnquiryStore) -> None:
    with TestClient(create_app(settings, store, clock=Clock(NOW))) as client:
        location = submit(client, sample_form())
        first = client.get(location).text
        first_md = client.get(f"{location}/draft.md").text
    with TestClient(create_app(settings, store, clock=Clock(datetime(2027, 6, 1, tzinfo=UTC)))) as client:
        assert client.get(location).text == first
        assert client.get(f"{location}/draft.md").text == first_md
        assert "Musterfeld Sensorik GmbH" in text(client.get("/"))


def test_pages_use_only_local_assets(client: TestClient) -> None:
    location = submit(client, sample_form())
    for url in ("/", "/enquiries/new", location):
        page = client.get(url).text
        assert "<script" not in page
        links = re.findall(r'<link [^>]*href="([^"]+)"', page)
        assert [link for link in links if not link.startswith("data:")] == ["/static/style.css"]
    css = client.get("/static/style.css")
    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert "@media print" in css.text


def test_healthz(client: TestClient) -> None:
    response = client.get("/healthz")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
