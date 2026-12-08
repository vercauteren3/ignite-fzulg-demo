"""Separate preview server adding live enquiry extraction without changing the owned server."""
import json
import os
import html
import sys
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer

import http_api as server
from fzulg_draft.ai.extraction import ExtractionError
from fzulg_draft.records.intake import IntakeError
from ai.extract import LiveExtractionUnavailable, extract_enquiry
from ai.report_writer import apply_wording, generate_wording, reviewed_fields, safe_fallback
from ai.review import review_and_revise, review_report


class Handler(server.Handler):
    def do_GET(self):
        if self.path == '/api/intake/capabilities':
            provider = os.environ.get('IGNITE_EXTRACTION_PROVIDER', 'anthropic').lower()
            key = {'openai': 'OPENAI_API_KEY', 'anthropic': 'ANTHROPIC_API_KEY'}.get(provider)
            self.send_json(200, {'live_extraction': bool(key and os.environ.get(key)), 'provider': provider})
            return
        super().do_GET()

    def do_POST(self):
        if self.path == '/api/report' and os.environ.get('IGNITE_EXTRACTION_PROVIDER', '').lower() == 'openai':
            return self.report_with_wording()
        if self.path != '/api/intake/extract':
            return super().do_POST()
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > 500000:
                raise ValueError('Request too large')
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError('Send a JSON object.')
            record, qa = extract_enquiry(data.get('text'), datetime.now(UTC))
            stored = server.STORE.add_record(record)
            self.send_json(200, {'record': record.model_dump(mode='json'), 'case_id': stored.case_id, 'extraction_qa': qa})
        except IntakeError as exc:
            self.send_json(400, {'errors': exc.errors})
        except (LiveExtractionUnavailable, ExtractionError) as exc:
            self.send_json(503, {'error': str(exc)})
        except (ValueError, TypeError) as exc:
            self.send_json(400, {'error': str(exc)})

    def report_with_wording(self):
        """Keep the engine's eligibility, costs and checks; improve narrative when possible."""
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if size > 500000:
                raise ValueError('Request too large')
            data = json.loads(self.rfile.read(size))
            now = datetime.now(UTC)
            if data.get('record_id'):
                record = server.STORE.get_record(data['record_id'])
            else:
                record = server.ExtractionResult.model_validate(data['record'])
                if not server._saved(record.provenance.record_id):
                    server.STORE.add_record(record)
            view = server.report_view(record, today=now.date().isoformat(), override_hold=bool(data.get('override_hold')))
            wording_status = 'not used: report held for review'
            if not view['held']:
                try:
                    wording, qa = review_and_revise(lambda feedback, previous: generate_wording(record, feedback, previous),
                                                     lambda draft: review_report(reviewed_fields(record), draft))
                    view = apply_wording(view, wording, record)
                    if qa is None:
                        wording_status = 'AI narrative review unavailable; consultant review required'
                        warning = 'The independent AI report check was unavailable. Check every statement against the enquiry.'
                    elif qa.issues:
                        wording_status = 'AI report check found issues; consultant review required'
                        warning = 'Independent report check: ' + '; '.join(f'{x.field}: {x.detail}' for x in qa.issues)
                    else:
                        wording_status = 'AI-assisted narrative checked; consultant review required'
                        warning = ''
                    if warning:
                        view['html'] = '<p class="doc-key">' + html.escape(warning) + '</p>' + view['html']
                        view['markdown'] = '**' + warning + '**\n\n' + view['markdown']
                except Exception as exc:
                    # Preserve a usable deterministic report, and make the fallback visible.
                    print(f'Report wording failed: {type(exc).__name__}', file=sys.stderr, flush=True)
                    wording_status = 'AI wording unavailable; template narrative requires careful review'
                    if isinstance(exc, ValueError):
                        wording_status += f' (draft did not pass checks: {type(exc).__name__})'
                        allowed = {'Invalid narrative text', 'Narrative contains a number not found in reviewed fields',
                                   'Financial figures belong in the deterministic calculation', 'Title too long',
                                   'Activity evidence does not match the reviewed record', 'No structured wording returned',
                                   'Unexpected report format', 'Unexpected Markdown report format',
                                   'Insufficient reviewed project information'}
                        if str(exc) in allowed:
                            wording_status += ': ' + str(exc)
                    else:
                        wording_status += f' ({type(exc).__name__})'
                    try:
                        view = safe_fallback(view, record)
                    except ValueError:
                        pass  # The warning remains visible even if the engine format has changed.
                    note = '<p class="doc-basis">AI wording unavailable. Review template activities against the enquiry before use.</p>'
                    view['html'] = note + view['html']
                    view['markdown'] = '**AI wording unavailable. Review template activities against the enquiry before use.**\n\n' + view['markdown']
            report = server.STORE.add_report(record.provenance.record_id, markdown=view['markdown'], html=view['html'],
                                             amount_eur=view['amount_eur'], analyst=data.get('analyst'), created_at=now)
            self.send_json(200, view | {'report_id': report.report_id, 'case_id': report.case_id,
                                       'wording_status': wording_status})
        except (IntakeError, server.ReportError) as exc:
            self.send_json(400, {'errors': exc.errors})
        except server.StoreConflictError as exc:
            self.send_json(409, {'error': str(exc)})
        except (ValueError, KeyError, TypeError) as exc:
            self.send_json(400, {'error': str(exc)})


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', int(os.environ.get('IGNITE_PORT', '8767'))), Handler).serve_forever()
