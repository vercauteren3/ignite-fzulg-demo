# FZulG engine

This package holds the structured intake record, deterministic rules and report-generation code used by the local demo. The [project README](../README.md) explains setup and the complete workflow.

Inside `src/fzulg_draft/`:

- `ai/` defines the extraction schema and original provider adapter.
- `records/` constructs, checks and stores versioned JSON records.
- `rules/` screens the project and calculates costs, credit and application requirements.
- `reports/` prepares the deterministic report and PDF.
- `samples/` contains fictional fixtures; `web/` is the earlier engine interface retained for compatibility.

Configuration and source references are in `config/`; tests are in `tests/`. The exercise's simplified rules are not a substitute for checking current law and the client's facts.
