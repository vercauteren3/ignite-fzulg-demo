"""The app server: the record API plus live AI extraction and report wording."""

import json
import os
import sys
from datetime import UTC, datetime
from http.server import ThreadingHTTPServer

import http_api as server
from ai.extract import LiveExtractionUnavailableError, extract_enquiry
from ai.report_writer import MIN_SHOWN_ACTIVITIES, apply_wording, generate_wording, reviewed_fields
from ai.review import review_and_revise, review_report
from fzulg_draft.ai.extraction import ExtractionError
from fzulg_draft.records.intake import IntakeError
from report_presentation import present_report


def live_wording():
    """AI report wording runs only with OpenAI configured and a key set; otherwise the rules-based report."""
    provider = os.environ.get("IGNITE_EXTRACTION_PROVIDER", "openai").lower()
    return provider == "openai" and bool(os.environ.get("OPENAI_API_KEY"))


class Handler(server.Handler):
    def do_GET(self):
        if self.path == "/api/intake/capabilities":
            provider = os.environ.get("IGNITE_EXTRACTION_PROVIDER", "openai").lower()
            key = {"openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}.get(provider)
            self.send_json(200, {"live_extraction": bool(key and os.environ.get(key)), "provider": provider})
            return
        super().do_GET()

    def do_POST(self):
        if self.path == "/api/report":
            return self.report_with_wording()
        if self.path != "/api/intake/extract":
            return super().do_POST()
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 500000:
                raise ValueError("Request too large")
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError("Send a JSON object.")
            record, qa = extract_enquiry(data.get("text"), datetime.now(UTC))
            stored = server.STORE.add_record(record)
            self.send_json(
                200,
                {"record": record.model_dump(mode="json"), "case_id": stored.case_id, "extraction_qa": qa},
            )
        except IntakeError as exc:
            self.send_json(400, {"errors": exc.errors})
        except (LiveExtractionUnavailableError, ExtractionError) as exc:
            self.send_json(503, {"error": str(exc)})
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Send the request as JSON."})
        except (ValueError, TypeError) as exc:
            self.send_json(400, {"error": str(exc)})

    def report_with_wording(self):
        """Keep the engine's eligibility, costs and checks; improve narrative when possible."""
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if size > 500000:
                raise ValueError("Request too large")
            data = json.loads(self.rfile.read(size))
            now = datetime.now(UTC)
            if data.get("record_id"):
                record = server.STORE.get_record(data["record_id"])
            else:
                record = server.ExtractionResult.model_validate(data["record"])
                if not server._saved(record.provenance.record_id):
                    server.STORE.add_record(record)
            view = server.report_view(
                record, today=now.date().isoformat(), override_hold=bool(data.get("override_hold"))
            )
            wording_status = "not used: report held for review"
            quality_notes = []
            if not view["held"] and live_wording():
                try:
                    wording, qa = review_and_revise(
                        lambda feedback, previous: generate_wording(record, feedback, previous),
                        lambda draft: review_report(reviewed_fields(record), draft),
                    )
                    view = apply_wording(view, wording, record)
                    engine_activities = (
                        len(wording.activities) < MIN_SHOWN_ACTIVITIES
                        and '<table class="doc-wp">' in view["html"]
                    )
                    if qa is None:
                        wording_status = "AI narrative review unavailable; consultant review required"
                        quality_notes = [
                            "The report check could not be completed. Check the draft against the enquiry."
                        ]
                    elif qa.issues:
                        wording_status = "AI report check found issues; consultant review required"
                        quality_notes = [f"{x.field}: {x.detail}" for x in qa.issues]
                    else:
                        wording_status = "AI-assisted narrative checked; consultant review required"
                    if engine_activities:
                        quality_notes.append(
                            f"Activities: from the rules-based draft. Only {len(wording.activities)} of the "
                            "AI's activities could be traced to the client's own words."
                        )
                except Exception as exc:
                    # The engine's own draft stays: written from the client's words by fixed rules.
                    reason = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
                    print(f"Report wording failed: {reason}", file=sys.stderr, flush=True)
                    wording_status = f"rules-based draft (AI wording not used: {reason})"
                    quality_notes = [
                        f"AI text not used: {reason}. This draft is written by fixed rules from the "
                        "client's own words; check it against the enquiry."
                    ]
            elif not view["held"]:
                wording_status = "rules-based draft"
            view = present_report(view, record)
            report = server.STORE.add_report(
                record.provenance.record_id,
                markdown=view["markdown"],
                html=view["html"],
                amount_eur=view["amount_eur"],
                analyst=data.get("analyst"),
                created_at=now,
            )
            self.send_json(
                200,
                view
                | {
                    "report_id": report.report_id,
                    "case_id": report.case_id,
                    "wording_status": wording_status,
                    "quality_notes": quality_notes,
                },
            )
        except (IntakeError, server.ReportError) as exc:
            self.send_json(400, {"errors": exc.errors})
        except server.StoreConflictError as exc:
            self.send_json(409, {"error": str(exc)})
        except json.JSONDecodeError:
            self.send_json(400, {"error": "Send the request as JSON."})
        except (ValueError, KeyError, TypeError) as exc:
            self.send_json(400, {"error": str(exc)})


if __name__ == "__main__":
    ThreadingHTTPServer(("127.0.0.1", int(os.environ.get("IGNITE_PORT", "8767"))), Handler).serve_forever()
