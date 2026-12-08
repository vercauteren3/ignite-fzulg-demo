# FZulG enquiry → first draft (Ignite Stage III, Track B)

A local tool for an Ignite consultant. You paste a client's enquiry. The tool turns it into a checked list of facts, and then writes a first draft of the BSFZ application. The draft has a title and summary, the technical uncertainty, the R&D activities, the costs and estimated tax credit, and notes on what to check before filing.

The idea in one line: **AI reads and writes text, fixed rules do the money and the checks, and the consultant confirms the facts in between.**

```mermaid
flowchart LR
    A["Client enquiry<br/>(email text)"] --> B["1 Read<br/>AI pulls out the facts,<br/>each with a quote"]
    B --> C["2 Check<br/>code checks every quote<br/>and number"]
    C --> D["3 Review<br/>consultant confirms<br/>or corrects"]
    D --> E["Record<br/>(JSON)"]
    E --> F["4 Draft<br/>rules: R&D check,<br/>costs, notes<br/>AI: wording"]
    F --> G["Report<br/>edit in the browser,<br/>download as PDF"]
```

---

## Contents

1. [Run it](#1-run-it)
2. [Try it: four test enquiries](#2-try-it-four-test-enquiries)
3. [How it works](#3-how-it-works)
4. [Code structure](#4-code-structure)
5. [Main decisions](#5-main-decisions)
6. [What I tried and dropped](#6-what-i-tried-and-dropped)
7. [Limits and what I'd do next](#7-limits-and-what-id-do-next)
8. [Tests](#8-tests)

---

## 1 Run it

You need Python 3.11 or later. Node is only needed for the front-end tests.

```bash
# 1. Install (from the repository root)
python3 -m venv .venv
.venv/bin/python -m pip install -e './engine[dev]' openai

# 2. Optional: an OpenAI key for live reading and writing. Set it in your terminal, never in the code.
export OPENAI_API_KEY=...

# 3. Start
IGNITE_EXTRACTION_PROVIDER=openai IGNITE_PORT=8768 .venv/bin/python backend/app.py
```

Open **http://127.0.0.1:8768**, then click **+ New report**.

| Without a key | With a key |
|---|---|
| The Musterfeld sample works (its AI answer is recorded). You can type any enquiry in by hand. The draft is written by the fixed rules. | Any enquiry can be pasted and read by the AI (default model `gpt-4o`, change it with `IGNITE_OPENAI_MODEL`). The AI also writes the summary, uncertainty and activities. Each call costs a little API usage. |

Records are saved in `backend/data/records.sqlite3` (not in Git). Restart the server after changing Python code. Prompt files are read again on every request.

---

## 2 Try it: four test enquiries

| Enquiry | Why I chose it | What the tool should do |
|---|---|---|
| **Musterfeld Sensorik** (the brief's sample, button in the app) | The brief asks for it; a clear R&D project. | Draft the full report. Eligible costs €335,000 a year (€280,000 personnel + 70% of €50,000 contract research + €20,000 test rig), SME rate 35%: **€117,250** for 2026. |
| **Website redesign** (`engine/docs/test_enquiries/website_redesign.txt`, or "Load routine example" under manual entry) | The brief asks for an enquiry about routine work. | **Hold the draft.** It says the enquiry describes routine work with no technical uncertainty, and asks the client which part goes beyond standard work. If the client later describes a real technical uncertainty, the consultant updates the answers and makes the draft again. |
| **AlpenMühle** (`engine/docs/test_enquiries/alpenmuehle.txt`) | A project that started in **2026**, written in a normal email style ("we", "our engineers"). | Draft in the third person. €71,750 (35% of €205,000). A note that projects started in 2026 also get the extra 20% for overheads under the real law, which the brief's rules leave out. |
| **Ostsee Kunststofftechnik** (`engine/docs/test_enquiries/ostsee.txt`) | The awkward one: part of a **group**, **two claim years** with different costs, and a pilot line also used for **normal production**. | Equipment depreciation counted at 0% (not used only for the project). A firm note that the group's figures decide the SME rate. A note that the enquiry also names **€210,000** for 2026, which is not in the estimate. €162,400, with the note that each year's own costs must be entered before quoting a total. |
| **Kesselbau Hoff phone call** (`engine/docs/test_enquiries/phone_call_kesselbau.txt`) | Real life: a consultant's rough call notes, not a structured enquiry. Vague and missing facts ("22-ish million", "maybe 350k, per year or total?", "March, maybe April"). | List each unclear point on the review screen and **refuse to make a report** until the consultant fills in the missing facts (project start, time share, claim years). After that: a full draft, with the shared test stand left out of the costs. |

Wrong input is handled too: missing facts become questions for the client, an amount the tool could not place is flagged, and a report is only made once every required fact is filled in and every doubtful answer is confirmed.

---

## 3 How it works

### Who does what

| Step | Done by | Why |
|---|---|---|
| Read the enquiry into fields | **AI** (extractor), then a second AI call reviews it | Enquiries are free text; reading them is what an LLM is good at. |
| Check what the AI read | **Code** | Every value must come with a quote that is really in the enquiry, and every number in the quote must match. Numbers nobody used are listed. |
| Confirm the facts | **Consultant** | Values the AI inferred (rather than read) are marked and must be confirmed before a report can be made. |
| Is this R&D or routine? | **Rules** (`engine/config/screen.toml`) | Fixed signs of routine work against signs of technical uncertainty. The same input always gives the same result. |
| Costs and tax credit | **Rules** (`engine/config/rules_2026.toml`) | The brief's formula. Money is never left to an AI. |
| Notes for the consultant | **Rules** (`engine/config/requirements_fzulg.toml`) | Each BSFZ requirement is checked against the record: covered, missing, or to confirm. |
| Summary, uncertainty, activities | **AI** writer + AI reviewer, **checked by code** | If the AI text fails a check (first person, money in the text, an activity not backed by the record), the rules-based draft is used instead and the report says why. |

### The record: one JSON file per enquiry

Everything between the enquiry and the report is one JSON record. Each fact is stored with where it came from:

```json
{
  "field": "company.employees",
  "label": "Employees",
  "value": 85,
  "quote": "85 employees",
  "basis": "stated",
  "status": "ok"
}
```

- `basis` is `stated` (written in the enquiry), `inferred` (the AI's reading, which needs confirming) or `not_given` (to ask the client).
- `status` is `ok`, `inferred`, `missing` or `check`.
- The record also keeps the original enquiry text, warnings, numbers no field used, and questions for the client.

Why this shape: a consultant can see where every sentence of the draft came from, a report can be made again from the same record, and each saved version is kept (who changed what, and when).

### From record to report

```mermaid
flowchart TD
    R["Reviewed record"] --> S{"R&D or routine?<br/>rnd_screen.py"}
    S -- "routine" --> H["Held: explains why,<br/>asks the client"]
    S -- "R&D" --> T["tax_credit.py<br/>eligible costs × 25% or 35%"]
    S -- "R&D" --> Q["requirements.py + checklist.py<br/>notes for the consultant"]
    S -- "R&D" --> W{"OpenAI key set?"}
    W -- "no" --> RB["Rules-based wording<br/>application_draft.py"]
    W -- "yes" --> AI["AI writer → AI reviewer<br/>→ code checks"]
    AI -- "fails a check" --> RB
    AI -- "passes" --> TXT["AI wording"]
    T --> DOC["Report<br/>report_document.py → pdf_export.py"]
    Q --> DOC
    RB --> DOC
    TXT --> DOC
```

The report has the four parts of the application, then a page of **Notes for the consultant**: what to ask the client, what to confirm, what to add to the draft, which points of the estimate to check (overheads, group companies, past years' rules, contract research), and what Ignite does when filing.

---

## 4 Code structure

```mermaid
flowchart LR
    FE["ignite_frontend/<br/>the pages"] -- "HTTP / JSON" --> BE["backend/<br/>server + AI calls"]
    BE --> EN["engine/<br/>record, rules, report"]
    EN --> CFG["engine/config/*.toml<br/>rules as data"]
    BE --> P["backend/ai/prompts/*.md<br/>AI instructions"]
    EN --> DB[("SQLite<br/>records + reports")]
```

```text
ignite_frontend/                 The pages the consultant uses
  index.html                     Reports list: filter, search, open a report
  intake.js                      New report: paste or type, review the facts, edit the draft
  examples/                      Example records (fictional)
  tests/                         Front-end tests (node --test)

backend/                         The local server
  app.py                         Starts the app; adds live AI reading and wording
  http_api.py                    The API: record, report, PDF
  report_presentation.py         Keeps the engine's consultant notes in the final report
  ai/
    extract.py                   AI reads the enquiry into the record's fields
    review.py                    Second AI call: reviews the reading and the wording
    report_writer.py             AI writes summary, uncertainty, activities; code checks them
    prompts/*.md                 The AI instructions, as plain Markdown files
  tests/

engine/                          Everything that must be exact (no AI inside)
  config/
    rules_2026.toml              Cost rules: shares, cap, SME limits, rates, note wording
    screen.toml                  Signs of R&D vs routine work
    requirements_fzulg.toml      What a BSFZ application needs, and what to ask for each item
    activities.toml              Types of R&D activity and their wording
  src/fzulg_draft/
    records/                     The JSON record: fields, quote and number checks, storage
    rules/                       R&D screen, tax credit, requirements, checklist
    reports/                     Draft text, report layout, PDF export
    samples/                     Musterfeld and website enquiries
  docs/RULES.md                  Every rule with its legal source
  docs/test_enquiries/           The AlpenMühle and Ostsee test enquiries
  tests/                         Engine tests
```

The rules live in TOML files, not in code. A consultant can change a rate, a limit or the wording of a note without touching Python. `engine/docs/RULES.md` lists each rule and where it comes from (the brief, the FZulG, the BSFZ guidance).

---

## 5 Main decisions

| Decision | Why | Alternative I considered |
|---|---|---|
| **AI for reading and wording, fixed rules for money and checks** | The BSFZ judges the text, so good wording matters. But a tax credit figure must be exact and the same every time, and a note like "check the group" should never depend on a model's mood. | One LLM call that writes the whole draft. Faster to build, but it can invent facts or miscount, and nobody can say why. |
| **Every fact carries its quote** | The consultant can check a fact in seconds, and code can reject a value whose quote is not in the enquiry. | Free-form extraction. Easier, but you can't tell a read fact from a guessed one. |
| **A human confirms before drafting** | Inferred values (e.g. a legal form guessed from "GmbH") are marked. No report until they are confirmed. | Fully automatic. Quicker, but errors go straight into a client document. |
| **Fall back to rules, not to a weaker AI text** | If the AI text says "we", puts money in the narrative, or lists an activity the record doesn't support, the rules-based draft is used and the report says why. The draft is never worse than the rules. | Retry until it passes, or show the AI text with a warning. |
| **Hold routine work instead of drafting it** | Presenting a website redesign as R&D would hurt the client and Ignite. The tool explains why and what to ask. | Draft everything and let the consultant decide. |
| **Rules as data (TOML), sources in RULES.md** | Rates and rules change by year. A consultant can update them, and each rule can be traced to the law. | Hard-coded constants. |
| **Plain Python, local SQLite, no framework** | Small, easy to run, nothing to host, client data stays on the machine. | n8n or Replit: quicker to click together, but harder to test and to control what happens to client data. |
| **Notes go beyond the brief's simplified rules** | The brief allows simplified rules but asks the tool to tell the consultant what to check. So the notes name the 20% overhead for 2026 starts, the full SME test, earlier years' caps and rates, and depreciation only for project-only equipment. | Apply only the brief's formula and say nothing. |

---

## 6 What I tried and dropped

- **Letting the AI write the narrative freely.** In test runs it added claims about "existing systems" and steps the client never described. Now it may only use facts from the reviewed record, and code checks its text (third person, no money, each activity backed by the record).
- **A one-sentence fallback when the AI text failed.** It replaced the mapped activities with a single line. Now the full rules-based draft is used.
- **A short fixed list of ten checks on the notes page.** It dropped the brief's SME and overhead checks. I went back to the notes worked out from the rule files.
- **Word export.** I removed it to keep one well-tested output (PDF, plus editing in the browser).
- **A flyer-style PDF redesign.** I tried it and dropped it; the current Ignite-style layout reads better.

---

## 7 Limits and what I'd do next

What it does not do yet:
- **One set of yearly costs for all claim years.** The brief's rules allow this. If the enquiry names other amounts (as in Ostsee), the report flags them, but it does not compute each year on its own.
- **The 2026 rules are applied to every year.** The notes say which earlier caps and rates apply; the estimate does not recompute them.
- **SME test on headcount and revenue only.** The notes ask for the full test (balance sheet, linked companies).
- **English drafts.** The BSFZ needs German texts; the notes say so.
- **WBSO** can be recorded, but not calculated.

What I would do next, in order:
1. **Costs per year:** a cost row per claim year, each year with its own rules (cap, rate, overhead).
2. **German output** next to the English draft, from the same record.
3. **A quality score per section** (strong / needs review / weak) shown on the report, from the checks that already run.
4. **Before daily use with real clients:** sign-in, an audit log per consultant, a data-protection review of what is sent to the AI provider, and hosting inside Ignite's own environment.

This is a demo, not tax advice. All example companies are fictional.

---

## 8 Tests

```bash
.venv/bin/python -m pytest engine/tests                                             # record, rules, report, PDF
PYTHONPATH="$PWD/backend" .venv/bin/python -m unittest discover -s backend/tests -p 'test_*.py'   # server and AI checks (no real AI calls)
node --test ignite_frontend/tests/*.test.js                                          # front end
```

Code style: `ruff` and `mypy` (settings in `engine/pyproject.toml`; `backend/ruff.toml` uses the same rules).

Do not commit API keys, `.env`, real enquiries, records or exports.
