# AI workflow

- `extract.py` asks the configured provider to extract values from an enquiry into the engine's schema. It adds safeguards for unsupported assumptions.
- `review.py` performs separate AI reviews of extraction and report wording. Reviewers return feedback; writers can revise up to twice. Unresolved issues are shown for human review.
- `report_writer.py` drafts a title, summary, uncertainty and activities using the reviewed record. It checks activity evidence against the record and keeps financial calculations in the deterministic engine.

OpenAI is the live demo path; Anthropic extraction is also supported. The recorded fictional Musterfeld example skips live extraction. Manual entry skips extraction review. If the writer or a check fails, the app labels the template fallback or review warning.

AI reviews, quote matching and checking number tokens do not prove a claim is correct in context. The advisor must check the enquiry, record, calculation and report. Review calls incur additional API usage and can increase wait time. See the [project README](../../README.md) to run the app.
