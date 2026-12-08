"""The web app a consultant uses: a queue of enquiries, the enquiry form and the review page.

The library makes every decision (screen, costs, draft); this module only reads the form, stores the
enquiry and shows the result. Time comes only from the injected `clock`, and a stored enquiry is always
drafted with the date it was entered, so reopening it later shows the same draft.
"""

from __future__ import annotations

import http
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, StrictUndefined
from starlette.datastructures import FormData
from starlette.exceptions import HTTPException

from fzulg_draft.records.database import EnquiryStore, StoredEnquiry
from fzulg_draft.records.enquiry import MAX_YEARS_BACK, Enquiry
from fzulg_draft.records.result_types import STATUS_LABELS, VERDICT_LABELS, Draft
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.export import to_docx, to_markdown
from fzulg_draft.rules.rules_loader import Settings
from fzulg_draft.web.form_input import parse_form
from fzulg_draft.web.page_data import (
    QUEUE_SECTIONS,
    SAMPLE_NOTES,
    STATUS_TONES,
    VERDICT_TONES,
    company_slug,
    form_groups,
    queue_row,
    review_data,
    sample_form_values,
)

WEB_DIR = Path(__file__).resolve().parent
DOCX_MEDIA_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
MAX_ID_DIGITS = 18  # SQLite ids are 64-bit; a longer number cannot be an enquiry


def default_clock() -> datetime:
    """The current time in UTC: the only place the app reads the system clock."""
    return datetime.now(UTC)


def create_app(
    settings: Settings, store: EnquiryStore, *, clock: Callable[[], datetime] = default_clock
) -> FastAPI:
    """The consultant's web app over one settings object and one enquiry store."""
    app = FastAPI(title="FZulG draft assistant", docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=WEB_DIR / "static"), name="static")
    templates = _templates(settings)
    groups = form_groups(settings.rules)
    labels = {field.name: field.label for group in groups for field in group.fields}
    labels["claim_years"] = "Claim years"

    def draft_for(stored: StoredEnquiry, override: bool) -> Draft:
        # Drafted as of the day it was entered, so reopening it later gives the same draft.
        return build_draft(stored.enquiry, settings, today=stored.created_at.date(), override_hold=override)

    def find(enquiry_id: str) -> StoredEnquiry:
        stored = None
        if enquiry_id.isascii() and enquiry_id.isdigit() and len(enquiry_id) <= MAX_ID_DIGITS:
            stored = store.get(int(enquiry_id))
        if stored is None:
            raise HTTPException(404, detail=f"No enquiry {enquiry_id} in this database.")
        return stored

    def form_page(
        request: Request,
        values: dict[str, str | list[str]],
        errors: dict[str, str],
        *,
        status_code: int = 200,
        loaded: str = "",
    ) -> Response:
        today = clock().astimezone(UTC).date()
        ticked = values.get("claim_years", [])
        context = {
            "groups": groups,
            "values": values,
            "errors": errors,
            "top_errors": [message for key, message in errors.items() if key not in labels],
            "field_errors": [(name, label, errors[name]) for name, label in labels.items() if name in errors],
            "claim_year_options": range(today.year - MAX_YEARS_BACK, today.year + 1),
            "ticked": {ticked} if isinstance(ticked, str) else set(ticked),
            "max_years_back": MAX_YEARS_BACK,
            "loaded": loaded,
        }
        return templates.TemplateResponse(request, "form.html", context, status_code=status_code)

    @app.get("/")
    def queue(request: Request) -> Response:
        rows = [queue_row(stored, draft_for(stored, False)) for stored in store.list()]
        context = {"rows": rows, "headings": tuple(QUEUE_SECTIONS.values())}
        return templates.TemplateResponse(request, "queue.html", context)

    @app.get("/enquiries/new")
    def new_enquiry(request: Request, sample: str = "") -> Response:
        if sample not in SAMPLE_NOTES:  # no sample, or an unknown one: the empty form
            return form_page(request, {}, {})
        values = sample_form_values(sample, clock().astimezone(UTC).date())
        return form_page(request, values, {}, loaded=SAMPLE_NOTES[sample])

    @app.post("/enquiries")
    async def submit(request: Request) -> Response:
        values = _form_values(await request.form())
        now = clock()
        enquiry, errors = parse_form(values, today=now.astimezone(UTC).date())
        if enquiry is None:
            return form_page(request, values, errors, status_code=422)
        enquiry_id = store.add(enquiry, now=now)
        return RedirectResponse(f"/enquiries/{enquiry_id}", status_code=303)

    @app.get("/enquiries")
    def enquiries() -> Response:
        # The address bar shows /enquiries after a form with errors; opening it again leads to the queue.
        return RedirectResponse("/", status_code=303)

    @app.get("/enquiries/{enquiry_id}")
    def review(request: Request, enquiry_id: str, override: str = "") -> Response:
        stored = find(enquiry_id)
        draft = draft_for(stored, override == "1")
        return templates.TemplateResponse(request, "review.html", _review_context(stored, draft))

    @app.get("/enquiries/{enquiry_id}/draft.docx")
    def download_word(enquiry_id: str, override: str = "") -> Response:
        stored = find(enquiry_id)
        return _attachment(
            to_docx(draft_for(stored, override == "1")), stored.enquiry, "docx", DOCX_MEDIA_TYPE
        )

    @app.get("/enquiries/{enquiry_id}/draft.md")
    def download_markdown(enquiry_id: str, override: str = "") -> Response:
        stored = find(enquiry_id)
        markdown = to_markdown(draft_for(stored, override == "1"))
        return _attachment(markdown.encode("utf-8"), stored.enquiry, "md", "text/markdown; charset=utf-8")

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.exception_handler(HTTPException)
    async def http_error(request: Request, exc: HTTPException) -> Response:
        default = http.HTTPStatus(exc.status_code).phrase
        if exc.status_code == 404:
            title = "Not found"
            message = exc.detail if exc.detail != default else "There is no page at this address."
        else:
            title, message = default, "The page could not be shown for this request."
        context = {"title": title, "message": message}
        return templates.TemplateResponse(
            request, "error.html", context, status_code=exc.status_code, headers=exc.headers
        )

    @app.exception_handler(Exception)
    async def server_error(request: Request, exc: Exception) -> Response:
        context = {
            "title": "Something went wrong",
            "message": "The page could not be built. The details are in the server log.",
        }
        return templates.TemplateResponse(request, "error.html", context, status_code=500)

    return app


def _templates(settings: Settings) -> Jinja2Templates:
    """Jinja with autoescaping on for every template, and strict about undefined names."""
    env = Environment(
        loader=FileSystemLoader(WEB_DIR / "templates"),
        autoescape=True,
        undefined=StrictUndefined,
        trim_blocks=True,
        lstrip_blocks=True,
    )
    env.globals.update(
        rules_label=settings.rules.label,
        status_labels=STATUS_LABELS,
        status_tones=STATUS_TONES,
        verdict_labels=VERDICT_LABELS,
        verdict_tones=VERDICT_TONES,
    )
    env.tests["web_address"] = lambda value: str(value).startswith(("https://", "http://"))
    return Jinja2Templates(env=env)


def _form_values(form: FormData) -> dict[str, str | list[str]]:
    """The submitted form as parse_form expects it; claim years always as a list (no box ticked -> [])."""
    values: dict[str, str | list[str]] = {key: value for key, value in form.items() if isinstance(value, str)}
    values["claim_years"] = [value for value in form.getlist("claim_years") if isinstance(value, str)]
    return values


def _attachment(content: bytes, enquiry: Enquiry, extension: str, media_type: str) -> Response:
    filename = f"{company_slug(enquiry.company_name)}-bsfz-draft.{extension}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}
    return Response(content, media_type=media_type, headers=headers)


def _review_context(stored: StoredEnquiry, draft: Draft) -> dict[str, Any]:
    """The review page's data plus this enquiry's links (downloads keep ?override=1 when overridden)."""
    return {
        "stored": stored,
        "draft": draft,
        "base": f"/enquiries/{stored.id}",
        "suffix": "?override=1" if draft.overridden else "",
        **review_data(draft, stored.created_at),
    }
