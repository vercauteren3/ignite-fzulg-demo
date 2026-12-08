"""Local preview and export service for the Ignite reports prototype."""
import io
import json
import os
import sys
import zipfile
from datetime import UTC, datetime
from html.parser import HTMLParser
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent
FRONTEND = ROOT.parent / "ignite_frontend"
# The web app and tests use the same record, rules and report engine.
ENGINE = ROOT.parent / "engine" / "src"
sys.path.insert(0, str(ENGINE))
from fzulg_draft.ai.extraction import ExtractionError  # noqa: E402
from fzulg_draft.records.extraction_result import ExtractionResult  # noqa: E402
from fzulg_draft.reports.record_report import ReportError, report_view  # noqa: E402
from fzulg_draft.records.intake import IntakeError, IntakeForm, extract_sample, intake_fields, record_from_form  # noqa: E402
from fzulg_draft.reports.pdf_export import to_pdf  # noqa: E402
from fzulg_draft.records.record_store import RecordStore, StoreConflictError, StoreError  # noqa: E402

# Every record (Claude's and each analyst version) and every report is added here, never changed or deleted.
# A local SQLite file for this prototype; it holds client contact details, so it stays out of git and zips.
STORE = RecordStore(Path(os.environ.get("IGNITE_RECORDS_DB", ROOT / "data" / "records.sqlite3")))


class Paragraphs(HTMLParser):
    """Keep the editor's headings, lists and basic inline formatting."""
    def __init__(self):
        super().__init__()
        self.paragraphs = []
        self.runs = []
        self.kind = "p"
        self.bold = 0
        self.italic = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("p", "h1", "h2", "h3", "li", "div"):
            self.flush()
            self.kind = tag
        elif tag in ("b", "strong"):
            self.bold += 1
        elif tag in ("i", "em"):
            self.italic += 1
        elif tag == "br":
            self.runs.append(("\n", bool(self.bold), bool(self.italic)))

    def handle_data(self, data):
        if data:
            self.runs.append((data, bool(self.bold), bool(self.italic)))

    def handle_endtag(self, tag):
        if tag in ("p", "h1", "h2", "h3", "li", "div"):
            self.flush()
        elif tag in ("b", "strong"):
            self.bold = max(0, self.bold - 1)
        elif tag in ("i", "em"):
            self.italic = max(0, self.italic - 1)

    def flush(self):
        if self.runs and any(text.strip() for text, _, _ in self.runs):
            self.paragraphs.append((self.kind, self.runs))
        self.runs = []
        self.kind = "p"


def docx(title, html):
    parser = Paragraphs()
    parser.feed(html)
    parser.flush()
    paragraphs = [("h1", [(title, False, False)]), *parser.paragraphs]
    body = []
    for kind, parts in paragraphs:
        style = ""
        runs = []
        heading_sizes = {"h1": "36", "h2": "30", "h3": "26"}
        heading_size = heading_sizes.get(kind)
        if kind == "li":
            runs.append('<w:r><w:t xml:space="preserve">• </w:t></w:r>')
        for value, bold, italic in parts:
            props = ('<w:b/>' if bold or heading_size else '') + ('<w:i/>' if italic else '') + (f'<w:sz w:val="{heading_size}"/>' if heading_size else '')
            prop_xml = '<w:rPr>' + props + '</w:rPr>' if props else ''
            contents = '<w:br/>'.join('<w:t xml:space="preserve">' + escape(part) + '</w:t>' for part in value.split("\n"))
            runs.append('<w:r>' + prop_xml + contents + '</w:r>')
        body.append('<w:p>' + style + ''.join(runs) + '</w:p>')
    doc = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"><w:body>' + ''.join(body) + '<w:sectPr/></w:body></w:document>'
    content = '<?xml version="1.0" encoding="UTF-8"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/word/document.xml" ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>'
    rels = '<?xml version="1.0" encoding="UTF-8"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>'
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', content)
        z.writestr('_rels/.rels', rels)
        z.writestr('word/document.xml', doc)
    return stream.getvalue()


class Handler(SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(FRONTEND), **kwargs)

    def send_data(self, code, payload, mime, headers=None):
        self.send_response(code)
        self.send_header("Content-Type", mime)
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        self.send_header("Content-Length", str(len(payload)))
        self.end_headers()
        self.wfile.write(payload)

    def send_json(self, code, obj):
        self.send_data(code, json.dumps(obj, ensure_ascii=False).encode(), 'application/json')

    def do_GET(self):
        parts = self.path.split('?')[0].strip('/').split('/')
        try:
            if self.path == '/api/intake/fields':
                self.send_json(200, {'fields': intake_fields()})
            elif parts == ['api', 'cases']:
                self.send_json(200, {'cases': [_plain(case) for case in STORE.cases()]})
            elif parts[:2] == ['api', 'cases'] and len(parts) == 3:
                # One enquiry: every version (oldest first) and the reports made from each
                versions = [_plain(v) | {'reports': [_plain(r, short=True) for r in STORE.reports_for(v.record_id)]}
                            for v in STORE.history(parts[2])]
                if not versions:
                    raise StoreError(f'Case {parts[2]} is not saved.')
                self.send_json(200, {'case_id': parts[2], 'versions': versions})
            elif parts[:2] == ['api', 'records'] and len(parts) == 3:
                self.send_json(200, {'record': STORE.get_record(parts[2]).model_dump(mode='json')})
            elif parts[:2] == ['api', 'reports'] and len(parts) == 3:
                self.send_json(200, _plain(STORE.get_report(parts[2])))
            elif parts in ([''], ['index.html'], ['intake.js'], ['intake.css'], ['report.css'], ['ignite-logo.png']):
                super().do_GET()
            else:
                self.send_error(404)
        except StoreError as exc:
            self.send_json(404, {'error': str(exc)})

    def do_HEAD(self):
        # Only the GET routes above serve static files; do not expose other local files via HEAD.
        self.send_error(405)

    def do_POST(self):
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 500000:
                raise ValueError("Request too large")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object.")
            now = datetime.now(UTC)
            if self.path == '/api/word':
                self.send_data(200, docx(data['title'], data['html']), 'application/vnd.openxmlformats-officedocument.wordprocessingml.document')
            elif self.path == '/api/pdf':
                # The edited report in Ignite's template: logo top right, at most 3 pages (fzulg_draft.reports.pdf_export)
                result = to_pdf(data['html'], title=data.get('title') or 'Report')
                self.send_data(200, result.pdf, 'application/pdf', {
                    'X-Page-Count': str(result.pages),
                    'X-Fits': 'yes' if result.fits else 'no',
                    'Access-Control-Expose-Headers': 'X-Page-Count, X-Fits',
                })
            elif self.path == '/api/intake/extract':
                # Step 2 + 3: Claude's answer (recorded, for the sample) checked by code -> the record to review
                record = extract_sample(data['text'], created_at=now)
                stored = STORE.add_record(record)  # Claude's record starts a new case
                self.send_json(200, {'record': record.model_dump(mode='json'), 'case_id': stored.case_id})
            elif self.path == '/api/intake/record':
                # Step 4: the analyst's form (+ Claude's record if prefilled) -> the final record
                # based_on: the id of the version the analyst opened (Claude's or their last save). The server
                # reads Claude's record from the store itself, so the page cannot change it.
                form = IntakeForm.model_validate(data['form'])
                if data.get('based_on'):
                    base = STORE.info(data['based_on'])
                    claude = STORE.claude_record(base.case_id)
                    record = record_from_form(form, previous=claude, replaces=base.record_id, created_at=now)
                else:  # older page: Claude's record sent back whole (checked again by the engine)
                    previous = ExtractionResult.model_validate(data['previous']) if data.get('previous') else None
                    record = record_from_form(form, previous=previous, created_at=now)
                    if previous and not _saved(previous.provenance.record_id):
                        STORE.add_record(previous)
                stored = STORE.add_record(record)
                self.send_json(200, {'record': record.model_dump(mode='json'), 'case_id': stored.case_id,
                                     'version': len(STORE.history(stored.case_id))})
            elif self.path == '/api/report':
                # Step 5: the report from the final record only, written by the fzulg-draft engine
                # From a saved version (record_id), or a record sent whole, which is saved first
                if data.get('record_id'):
                    record = STORE.get_record(data['record_id'])
                else:
                    record = ExtractionResult.model_validate(data['record'])
                    if not _saved(record.provenance.record_id):
                        STORE.add_record(record)
                view = report_view(record, today=now.date().isoformat(), override_hold=bool(data.get('override_hold')))
                report = STORE.add_report(record.provenance.record_id, markdown=view['markdown'], html=view['html'],
                                          amount_eur=view['amount_eur'], analyst=data.get('analyst'), created_at=now)
                self.send_json(200, view | {'report_id': report.report_id, 'case_id': report.case_id})
            else:
                self.send_error(404)
        except (IntakeError, ReportError) as exc:
            self.send_json(400, {'errors': exc.errors})
        except StoreConflictError as exc:  # someone saved a newer version first: nothing is overwritten
            self.send_json(409, {'error': str(exc)})
        except ExtractionError as exc:  # Claude gave no usable answer: the analyst fills the form by hand
            self.send_json(502, {'error': str(exc)})
        except (ValueError, KeyError, TypeError) as exc:  # JSONDecodeError and pydantic errors are ValueErrors
            self.send_json(400, {'error': str(exc)})


def _saved(record_id):
    try:
        STORE.info(record_id)
        return True
    except StoreError:
        return False


def _plain(item, short=False):
    """A stored row as JSON-ready data; `short` leaves out a report's text."""
    data = {key: value.isoformat() if isinstance(value, datetime) else value for key, value in vars(item).items()}
    return {k: v for k, v in data.items() if not (short and k in ('markdown', 'html'))}


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 8765), Handler).serve_forever()
