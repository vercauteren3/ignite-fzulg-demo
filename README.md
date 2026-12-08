# FZulG enquiry-to-report prototype

A local prototype for the Ignite Stage III FDE challenge. It turns a fictional client enquiry or manually entered information into a reviewable record and an editable first draft for a German R&D tax incentive. It combines model-assisted extraction and narrative drafting with deterministic eligibility checks and calculations. The consultant remains responsible for confirming the record and report.

## Structure

- `ignite_reports_ui/` — browser interface, local API, OpenAI extraction and feedback-only QA passes.
- `08_stage3_challenge/fzulg-draft/` — schema, rules, calculation, report and PDF engine; fixtures and tests.
- The saved SQLite database and browser-local report data are local runtime data, not part of this repository.

## Run locally

Requires Python 3.11 or later. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e '08_stage3_challenge/fzulg-draft[dev]' openai
```

To enable live OpenAI extraction and narrative generation, set `OPENAI_API_KEY` as an environment variable in your terminal, using your own key. Do not commit the key or paste it into the app. Then run:

```bash
IGNITE_EXTRACTION_PROVIDER=openai IGNITE_PORT=8768 .venv/bin/python ignite_reports_ui/live_server.py
```

Open http://127.0.0.1:8768. The fictional Musterfeld example has a recorded extraction and can be used without a live provider; manual entry is also available. Live extraction sends the enquiry to the configured provider and can incur API charges. The server must be restarted after code or environment changes.

## Tests

```bash
.venv/bin/python -m pytest 08_stage3_challenge/fzulg-draft/tests
.venv/bin/python -m unittest discover -s ignite_reports_ui -p 'test_live_*.py'
```

## Limits

This is a demo, not a production client-data system or tax advice. The financial logic implements the exercise's simplified rules; verify eligibility, SME status, figures and current law independently. An AI reviewer can miss unsupported statements, and source-number matching does not prove a claim is correct in context. Some generated activity descriptions can be brief and may need editing. If the AI wording fails a check, the interface labels its template fallback. WBSO is available for recording information but its calculation is not implemented.

Do not commit real enquiries, records, exports, API keys or `.env` files. The repository fixtures are fictional. Logos are included for the private interview prototype and should not be used to imply endorsement.
