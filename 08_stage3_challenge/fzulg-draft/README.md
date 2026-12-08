# fzulg-draft: a first-draft assistant for Forschungszulage enquiries

When a client enquiry comes in, a consultant enters it in a short form. The tool then:

1. **Screens it:** does it read as R&D (technical uncertainty, novelty, a planned approach) or as routine work?
2. **Drafts the BSFZ application from the client's own words:** title and summary, statement of technical uncertainty, qualifying R&D activities.
3. **Calculates eligible costs and the indicative tax credit** under the brief's 2026 rules, showing the working.
4. **Lists what to verify and what to ask the client**, each item with its source.

Every check, figure and sentence comes from Python rules and fixed templates. **No AI is used**, so the same enquiry always gives the same draft, and the draft never contains a technical claim the client did not make.

## Quickstart (about 1 minute, no API key, no internet)

```bash
python3 -m venv .venv && source .venv/bin/activate      # Python 3.11 or newer
pip install -e .
fzulg-draft serve                                        # then open http://127.0.0.1:8000
```

In the browser: **New enquiry → Load sample enquiry → Screen and draft**. Try **Load routine example** to see a held draft. Each draft can be downloaded as Word or Markdown.

Without a browser:

```bash
fzulg-draft draft --sample musterfeld                        # the brief's sample, as Markdown
fzulg-draft draft --sample website                           # routine work: the draft is held
fzulg-draft draft my_enquiry.json --format docx --out draft.docx
fzulg-draft check-config                                     # after editing the rules or cue words
```

## Or try it in the browser (no install)

`artifact/` holds a browser version that runs **this same Python package** inside the browser with
[Pyodide](https://pyodide.org) (Python compiled for the browser). It calls `fzulg_draft.browser_api`, which uses the
same form checks, rules and draft builder as the web app; only the page around it is different. Rebuild it with
`python artifact/build.py` (writes `artifact/dist/`).

## What you get for the sample enquiry (Musterfeld Sensorik GmbH)

| | Result | Why |
|---|---|---|
| Screen | **Likely R&D** | Uncertainty is stated ("Nobody knows yet whether…") and tested ("testing three signal-processing methods on a test rig") |
| Eligible costs | **€335,000** | €280,000 personnel + 70% × €50,000 university lab + €20,000 test-rig depreciation |
| Rate | **35% (SME)** | 85 employees < 250 and €14m revenue ≤ €50m |
| Indicative credit | **€117,250 for 2026** | €110,250 if the test rig turns out not to be used only for this project |
| Activities | 5 based on the client's words, 2 suggested | Each shows the sentence it comes from |
| Questions for the client | 2 | What is new compared with existing sensors, and why existing methods fall short (the state of the art) |
| Checks | 6 | Full SME test, overheads rule, university contract, test-rig use, time records, indicative status |

The full sample draft is committed as [`tests/golden/musterfeld.md`](tests/golden/musterfeld.md).

## The test cases, and why I chose them

1. **The brief's sample.** This is the case the BSFZ would accept: clear uncertainty, a planned test. The tool must draft it, get the money exactly right, and still ask for what is missing (the state of the art).
2. **A routine website redesign** (`--sample website`: "standard CMS", "existing theme", "agency", "not sure customers will like it"). The tool **holds** this draft instead of dressing it up as R&D. It shows the routine signals and the commercial-uncertainty signal with the client's sentences, and asks what goes beyond standard work. A consultant can still choose "Draft anyway"; every technical section is then rated weak.
3. **The boundaries the money depends on:** 249 vs 250 employees, €50,000,000 vs €50,000,001 revenue, the €12m cap (credit at most €4.2m for an SME and €3m otherwise), equipment use unconfirmed or not project-only, several claim years, past years.
4. **Wrong input, the way people type it:** "280.000 €", "280,000" and "EUR 50 000" are read correctly; "1.5", "-5" and text are refused with a clear message. Also: time share above 100%, no costs at all, claim years outside the 4-year window or before the project started, German text, `<script>` in a field, 6,000-character answers.
5. **Text that sounds like R&D but isn't:** "There is no technical uncertainty, we know how to build it." The tool treats it as routine.

## How it works

```
form ──► checks ──► screen ─────────► draft ──► review page / Word / Markdown
         (models)   (cue words)        (templates + client sentences)
                    costs (rules) ────►    │
                    activities ───────►    └─ checklist + questions for the client
```

| Module | Job |
|---|---|
| `enquiry.py` | The enquiry and every input check (limits, the claim-year window, at least one cost) |
| `rules_loader.py` + `config/*.toml` | Rates, caps, SME limits, cue words (EN + DE), questions, activity templates, checklist wording. **Configuration, not code** |
| `result_types.py`, `text_helpers.py` | Shared by the steps below: the result shapes and their labels; sentence splitting, cue matching and number/date formatting |
| `rnd_screen.py` | Scores uncertainty, novelty and approach from cue words; spots routine and commercial signals; gives a verdict |
| `tax_credit.py` | Eligible costs, cap, SME test, rate and credit, in exact decimals |
| `work_packages.py` | Matches activity templates to the client's sentences |
| `application_draft.py` + `checklist.py` | Builds the sections, ratings, checklist and questions; holds routine work |
| `export.py` | One layout, two formats (Markdown and Word), so they can't disagree |
| `database.py` | SQLite queue of enquiries |
| `web/form_input.py`, `web/page_data.py`, `web/app.py` | Reads what people type; what each page shows (no web framework, so the browser version reuses it); the FastAPI routes |
| `command_line.py` | `serve`, `draft`, `check-config` |
| `browser_api.py` + `artifact/` | The browser version: the same package run with Pyodide, JSON in and out |
| `extraction.py` + `config/extraction_prompt.md` | Free-text enquiries: the fixed schema Claude fills (see below) and the call to the Claude API |
| `extraction_check.py` | Checks Claude's answer in code: every quote is in the enquiry, every number re-read from its quote, sanity rules; can lower a section's confidence, never raise it |
| `extraction_result.py` | The final record: Claude's answer and the checks joined, one entry per field (meaning, value, quote, basis, status); `fzulg-draft extract` writes it |
| `field_guide.py` | How each field appears on the form: label, main or more details, input type, dropdown wording |
| `intake.py` | The analyst's form (typed, or prefilled by Claude) becomes the final record; "Other" answers are flagged as typed by the analyst; every version names the analyst and the version it replaces |
| `record_report.py` | The report from the final record only: record → enquiry → the same draft engine, plus where every fact came from |
| `record_store.py` | Records and reports in SQLite, **added, never changed or deleted** (database triggers, a hash per row, conflicts on stale saves). See `docs/STORAGE.md`, which also covers what a shared server would change |

### The extraction format

Claude fills one fixed schema, `ExtractedEnquiry` in `extraction.py`. Every field has a description, and the
Claude API sends the schema with those descriptions on every request, so the format and its rules live in one
place: Pydantic validates the answer against it, and a test fails if any field or choice option is left unexplained.

- `understanding` comes first: what kind of message it is, who writes, which company applies, how many projects,
  which period the figures cover, and everything unclear (`ambiguities`) or trying to instruct the reader.
- Then seven sections, `funding_scan` (Ignite's website scan questions), `contact`, `company`, `project`, `team`,
  `costs`, `claim`, each with a `confidence` (high, medium, low)
  and a one-line reason.
- Every field is `{value, quote, basis}`: the value, the exact words it comes from, and `stated`, `inferred` or
  `not_given`. Ranges, group or multi-year totals, other currencies and figures that would need arithmetic are
  left `not_given` and listed as ambiguities, never chosen silently.

`fzulg-draft extract` writes one final record per enquiry (`ExtractionResult`): where and when it was made
(model, prompt fingerprint), the enquiry text, Claude's `understanding`, each section's confidence (Claude's
and after the checks), and one entry per field with its description, value, quote, basis, status and message,
plus warnings, unused numbers and `ready_for_report` (no field left to check). Claude's answer can be rebuilt
from it exactly, so nothing is lost.

Print the full schema Claude receives:

```
python -c "import json; from fzulg_draft.extraction import ExtractedEnquiry as E; print(json.dumps(E.model_json_schema(), indent=2))"
```

## Main decisions, and what I rejected

- **Rules and templates instead of an AI writer.** The BSFZ judges only what is written, and an invented technical claim in an application is a real risk for Ignite and the client. With rules, the tool is testable, explainable, and runs without a key. The draft is a scaffold built from the client's sentences, with marked gaps. *Rejected:* letting an LLM write the application. Where AI would help next is rewording, but only inside checks (below).
- **Hold, don't draft, when the screen says routine.** The website case is the real test: a tool that turns any input into a plausible application is dangerous. The consultant stays in charge through "Draft anyway".
- **Transparent cue words, each finding shown with the client's sentence.** A consultant can see why the tool decided what it did, and a specialist can add cue words in `config/screen.toml` without code. *Rejected:* a trained classifier, because there is no labelled data yet. The cue words are the baseline to measure one against.
- **Novelty counts as strong only if it is compared with something existing.** This follows Ignite's own list of why BSFZ applications fail ("the state of the art is not clearly delimited"). The sample therefore gets a question about the state of the art.
- **Flag gaps, don't block intake.** Only the facts needed for the money and the screen are required. A missing uncertainty or novelty answer becomes a question for the client.
- **Store the enquiry, recompute the draft.** The draft is a pure function of the enquiry, the rules and the date it was entered, so reopening a draft gives the same result.
- **Exact money.** `Decimal`, rounded half up to cents per line, so the table adds up.
- **FastAPI with server-rendered pages, SQLite, python-docx.** Simple to run locally and fully testable. *Rejected:* Streamlit (harder to test end to end, less control over the review layout) and n8n/Replit (needs hosting or a key, and can't be properly tested).
- **Word, not PDF.** The consultant edits before sending.

## Quality

`make check` runs ruff, `mypy --strict` and the test suite (all offline, under a second). Among the tests:

- **A no-invention test:** every paragraph of a draft must be a fixed template filled from the enquiry, or a screen reason. Gaps must be marked "[Consultant to add: …]".
- **The golden sample draft:** any change to the output shows up in review.
- **Boundary tests** for the money, and **end-to-end tests** of the web pages, including bad and hostile input.

CI runs the same checks on Python 3.11 and 3.12.

## Limits

- **Cue words are a blunt instrument.** A routine project described in R&D language can pass the screen, and the reverse can happen too. Negation is handled only by phrases ("no technical uncertainty"). English and German only.
- **The draft quotes the client.** It is not polished prose. A consultant writes the state of the art and the final wording.
- **Simplified rules, as the brief asks:** no balance-sheet or linked-company SME test, no year-specific caps and shares for 2020–2025, no overhead flat rate, no own contributions of owners. Each appears as a checklist item instead.
- **Single user, local.** No logins, audit trail or hosting.
- **Not yet measured against real BSFZ outcomes.**

## What I would do next

1. **Measure before adding anything.** Run the screen on about 50 anonymised past enquiries that consultants have labelled. Report precision and recall for "R&D vs routine" and the time to an acceptable draft.
2. **AI wording inside checks.** An LLM may rephrase the summary and uncertainty statement. Code then checks that every number appears in the enquiry, every gap is kept, and no new technical claim appears. Otherwise the template stays.
3. **Year-specific rules** (2020–2025 caps, rates, 60% vs 70% contract research), versioned and owned by a scheme specialist.
4. **Consultant workflow:** edit in the browser, status per enquiry, hand-off to the BSFZ portal.
5. **A WBSO comparison** for clients that also operate in the Netherlands.

## What it would take before consultants rely on it every day

- **A pilot** with two consultants on real enquiries. Measure time saved per enquiry, how many flagged gaps were real, and unsupported claims that survive review (target: zero).
- **Rules and wording signed off** by a German scheme specialist, with a named owner and versioning.
- **Hosting fit for client data:** logins, an audit trail of who changed what, backups, and GDPR and ISO 27001 controls.
- **Integration** with intake (CRM or web form) and Ignite's existing tools, so nothing is typed twice.
- **What I would fix first:** the screen's blind spots, found in the pilot's labelled sample.

## Data

Both samples are fictional: the brief's Musterfeld Sensorik, and a website redesign written for this exercise. Nothing leaves the machine. Rule sources: the challenge brief, and Ignite's pages on the [Forschungszulagengesetz](https://ignite-group.com/de-en/grants/forschungszulage/forschungszulagengesetz/) and the [BSFZ](https://ignite-group.com/de-en/grants/forschungszulage/bsfz/).

*Built with an AI coding assistant (Claude Code): I designed it, directed the work and reviewed every module; the tests are the evidence that it does what this README says.*
