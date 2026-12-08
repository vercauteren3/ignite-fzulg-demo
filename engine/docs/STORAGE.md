# Storing records and reports

## What the prototype does (`record_store.py`, one local SQLite file)

One enquiry is one **case**. Every save adds a row; nothing is ever changed or deleted.

```
records   Claude's record ─► analyst version 1 ─► analyst version 2 ─► …   (previous_record_id)
             │                     │                     │
reports      └─ (none yet)         └─ report A           └─ report B, report C   (record_id)
```

| Table | One row per | Key columns |
|---|---|---|
| `records` | version of an intake record | `record_id`, `case_id`, `previous_record_id` (the version it replaces), `made_by` (claude / analyst), `analyst`, `created_at`, `format_version`, `json` (the whole record), `sha256` |
| `reports` | report made | `report_id`, `record_id` (the exact version it was made from), `case_id`, `analyst`, `created_at`, `engine_commit`, `amount_eur`, `markdown`, `html`, `sha256` |

How "add, never overwrite" is kept:
- **The database refuses changes.** Triggers abort every `UPDATE` and `DELETE` on both tables, whatever tool is used.
- **Tampering is detected.** Each row keeps a SHA-256 of its content, checked on every read, so an edit made around the triggers is reported, not trusted.
- **No silent overwrite between two people.** A new version must replace the case's *latest* version. If someone saved in between, the save is refused with a conflict (HTTP 409) and the analyst reloads.
- **The chain is checked.** The version a record replaces must already be saved, and a record id can be saved only once.
- **The page cannot rewrite Claude's record.** The server sends the page an id (`based_on`) and reads Claude's record from the store itself.

Each record also says which code made it (version, git commit, schema fingerprint), which prompt and model read the enquiry, and which analyst saved it. A report names the code that wrote it. Any figure in a report can be followed back: report → record version → field (value, quote, status, who confirmed or changed it) → the enquiry text.

**Why SQLite here:**
- It is one file, needs no server, ships with Python and supports transactions.
- It is enough for one analyst's machine or a demo.
- The file (`data/records.sqlite3`) holds client contact details, so it is git-ignored and never zipped.

## What changes on a shared server (not built: there is no server for this exercise)

| Topic | Prototype | Production |
|---|---|---|
| Database | SQLite file on one machine | Managed PostgreSQL in an EU region. The same two tables (JSON in a `jsonb` column), with the same no-update/no-delete rules as triggers plus database roles: the app can only `INSERT` and `SELECT` |
| Who the analyst is | Typed by the analyst | Taken from the company login (SSO), never typed, and stored with every version and report |
| Access | Anyone on the machine | Roles: analysts see their team's cases; only an administrator can export |
| Personal data and GDPR | Contact details sit inside the record JSON | Keep personal data (the `contact` section) in a **separate table with its own key per client**. A deletion request then deletes the key ("crypto-shredding"), while the anonymous history and reports stay intact. Never-delete and the right to erasure can then both hold |
| Retention | Kept forever | A retention period agreed with Ignite (e.g. as long as tax records must be kept), then the personal-data key is deleted |
| Proof against tampering | A hash per row | A hash chain (each row also hashes the previous one), with daily hashes written to write-once storage |
| Backups | None | Point-in-time recovery, with a tested restore |
| Format changes | `format_version` on every record | Old versions stay readable; readers for older formats are kept, never migrated in place |
| Two people editing | Conflict on save (409) | The same, plus showing who has the case open |
| Integration | The reports page | The website forms and CRM write into the same `records` table through the same API, so nothing is typed twice |
