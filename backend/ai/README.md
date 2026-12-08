# AI workflow

- `extract.py` asks the configured provider to extract values from an enquiry into the engine's schema. It adds safeguards for unsupported assumptions.
- `review.py` performs separate AI reviews of extraction and report wording. Reviewers return feedback; writers can revise up to twice. Unresolved issues are shown for human review.
- `report_writer.py` drafts a title, summary, uncertainty and activities using the reviewed record. It checks activity evidence against the record and keeps financial calculations in the deterministic engine.

## Edit the agents' instructions

The live OpenAI instructions are Markdown files in `prompts/`:

| File | Role |
|---|---|
| `extractor.md` | Extract structured values from the enquiry. |
| `extraction_reviewer.md` | Review those values against the enquiry. |
| `report_writer.md` | Write the project narrative from the reviewed record. |
| `report_reviewer.md` | Review that narrative against the record. |
| `report_validation_retry.md` | Ask the writer to correct a failed code check; `{reason}` is filled by the app. |

The app loads these files when it makes a request. The separate `engine/config/extraction_prompt.md` is retained for the legacy Anthropic/engine path and recorded sample; it is not the OpenAI prompt above. The extractor records a fingerprint of the prompt it actually used. Restart the server after changing Python code; prompt edits are read on the next request.

OpenAI is the live demo path; Anthropic extraction is also supported. The recorded fictional Musterfeld example skips live extraction. Manual entry skips extraction review. If the writer or a check fails, the app labels the template fallback or review warning.

AI reviews, quote matching and checking number tokens do not prove a claim is correct in context. The advisor must check the enquiry, record, calculation and report. Review calls incur additional API usage and can increase wait time. See the [project README](../../README.md) to run the app.
