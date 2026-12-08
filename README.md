# FZulG enquiry-to-report prototype

A local demo that helps an advisor turn a client enquiry into a structured record and an editable first draft for a German R&D tax incentive. The advisor reviews the facts and the report; the estimate follows the challenge's simplified rules.

## Project layout

```text
ignite_frontend/               Pages, JavaScript, styling and fictional examples

backend/
  app.py                     Start the local app; connect the API and AI workflow
  http_api.py                Record, report and download endpoints
  ai/
    extract.py               Read an enquiry with an LLM
    review.py                Review extraction/report and return feedback
    report_writer.py         Draft narrative from the reviewed record
    prompts/                 Editable Markdown instructions for each AI role
  tests/                     Tests for the AI workflow

engine/
  config/                    Extraction prompt and deterministic scheme rules
  src/fzulg_draft/
    ai/                      Extraction response schema and provider adapter
    records/                 JSON record, intake validation and storage
    rules/                   Eligibility screening, requirements and calculations
    reports/                 Report content, formatting and PDF export
    samples/                 Fictional examples
    web/                     Earlier engine interface, retained for compatibility
  tests/                     Tests of the record, rules and report engine
  docs/                      Rule and storage documentation
```

The engine also retains a small CLI and browser artifact for the existing tests. The main demo uses `ignite_frontend/` and `backend/`.

## How it works

1. The advisor pastes an enquiry or enters information manually.
2. With live AI enabled, the extractor proposes values and a separate reviewer checks them. The advisor confirms or corrects the structured record.
3. Deterministic code screens the project and calculates indicative costs and the tax credit. The AI writer drafts project wording from the reviewed record; a reviewer can give it feedback.
4. The advisor edits and downloads the report. Records are stored locally in SQLite; browser edits are stored in the browser.

Reviewers can miss errors. A matched quote or number does not prove a claim is correct in context. The consultant must check the enquiry, record, report and applicable rules.

## Run locally

Requires Python 3.11 or later. From the repository root:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -e './engine[dev]' openai
```

Set `OPENAI_API_KEY` in your terminal or secret manager for live OpenAI extraction and writing. Do not commit the key or paste it into the app. Then run:

```bash
IGNITE_EXTRACTION_PROVIDER=openai IGNITE_PORT=8768 .venv/bin/python backend/app.py
```

Open http://127.0.0.1:8768. The fictional Musterfeld example uses a recorded extraction; manual entry is also available without a key. Live AI sends the relevant enquiry or reviewed fields to the provider and can incur API charges. Restart the server after changing code or environment variables.

By default the app stores records in `backend/data/records.sqlite3`. To keep using a database from an older checkout, set `IGNITE_RECORDS_DB` to its absolute path before starting the server; records are not automatically moved between checkouts. Keep that database private and backed up separately.

## Tests

```bash
.venv/bin/python -m pytest engine/tests
PYTHONPATH="$PWD/backend" .venv/bin/python -m unittest discover -s backend/tests -p 'test_*.py'
node --test ignite_frontend/tests/*.test.js
```

This is a demo, not a production client-data system or tax advice. WBSO can be recorded but its calculation is not implemented. Do not commit API keys, `.env`, real enquiries, records or exports. The included fixtures are fictional; logos are for this private interview prototype.
