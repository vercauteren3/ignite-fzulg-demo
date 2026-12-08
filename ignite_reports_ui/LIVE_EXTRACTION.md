# Live enquiry extraction preview

`live_server.py` is a separate preview while `server.py` and the Python engine are claimed by the other agent. It serves the same interface on port 8767 and delegates the rest of the application to `server.py`. The original enquiry is retained in the record and can be opened on the review page. Extraction uses the engine's schema, prompt and checks; it does not guarantee every relevant fact has a dedicated field.

The fictional Musterfeld enquiry uses its recorded answer without a key. Other enquiries require a configured OpenAI or Anthropic API key, account access to the model and network access. The pasted text is sent to the configured provider when live extraction runs. Do not put keys in the repository or paste them into the interface or chat.

Start from the IGNITE folder in a terminal, entering the key at the hidden prompt:

```sh
read -s 'ANTHROPIC_API_KEY?Anthropic API key: '
export ANTHROPIC_API_KEY
.venv/bin/python ignite_reports_ui/live_server.py
```

Then open http://127.0.0.1:8767. This uses the existing local record database by default; `IGNITE_RECORDS_DB` can point to a separate SQLite file and `IGNITE_PORT` can change the port. Stop the server with Ctrl+C. The separate server must be restarted after its environment changes.

Without a key, non-sample enquiries show an error and manual entry remains available. The standard server on port 8765 is not changed by this preview.

## OpenAI option

The preview can use OpenAI instead of Anthropic. Install the dependencies as described in the repository README. From the repository root, in a terminal:

```sh
read -s 'OPENAI_API_KEY?OpenAI API key: '
export OPENAI_API_KEY
export IGNITE_EXTRACTION_PROVIDER=openai
.venv/bin/python ignite_reports_ui/live_server.py
```

The default model is `gpt-4o`; set `IGNITE_OPENAI_MODEL` to a model available to the account that supports Structured Outputs. The request uses OpenAI's Responses API with structured output and `store=False`, followed by the same engine checks as the Anthropic path. The original enquiry is sent to OpenAI. The API is billed separately from ChatGPT/Codex. The original model output and its claims still require review; schema adherence is not proof of factual accuracy.

Live OpenAI extraction and an earlier report-writing version were tested using a fictional packaging enquiry on 8 December. After code changes the server must be restarted with the provider and key in its environment.

## Independent review passes

In the updated OpenAI preview, an extraction reviewer compares the extracted values with the enquiry and gives feedback to the extractor, which can revise up to twice using both its previous result and the reviewer's concerns. The advisor sees unresolved feedback or an unavailable-check warning on the review page. The fictional recorded Musterfeld sample does not run this check. Manual entry does not run extraction QA.

For reports that are not held, a writer drafts the narrative from selected reviewed fields. A separate report reviewer compares it with those fields and feeds any concerns back to the writer along with its previous draft, for up to two revisions. If a follow-up review is unavailable, the last reviewed version and its concerns are retained. Unresolved concerns or an unavailable check appear on the report. The code checks that activities cite verbatim excerpts of the reviewed approach, rejects financial figures in model-written narrative, and checks digits and common number words occur in the reviewed source fields. A matching number does not prove that the writer used it in the right context. Financial figures and scheme checks remain the deterministic engine's output. AI checks and quote matching cannot prove factual accuracy or catch every possible unsupported assertion; the consultant must review the enquiry, record and report. Review calls incur additional API usage and can increase wait time. The stored JSON record is still the engine's schema; extraction QA feedback is kept separately in the browser's report data.
