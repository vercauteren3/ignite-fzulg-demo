"""Command line: `fzulg-draft serve | draft | check-config`.

The command line is the edge of the program: it is the only place that reads today's date (for `draft`,
unless --today is given) and the system clock (the web app's default clock). Everything below it is pure.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from fzulg_draft.ai.extraction import MODEL, ExtractedEnquiry, ExtractionError, extract_with_claude
from fzulg_draft.records.enquiry import validate_enquiry
from fzulg_draft.records.extraction_check import check_extraction
from fzulg_draft.records.extraction_result import build_result
from fzulg_draft.reports.application_draft import build_draft
from fzulg_draft.reports.export import to_docx, to_markdown
from fzulg_draft.rules.rules_loader import DEFAULT_CONFIG_DIR, ConfigError, load_settings
from fzulg_draft.samples import SAMPLE_TEXTS, SAMPLES, load_sample, load_sample_text

USAGE_ERROR = 2


def main(argv: list[str] | None = None) -> int:
    """Run one command and return its exit code (0 = success, 2 = bad input or config)."""
    args = _parser().parse_args(argv)
    try:
        if args.command == "serve":
            return _serve(args)
        if args.command == "draft":
            return _draft(args)
        if args.command == "extract":
            return _extract(args)
        return _check_config(args)
    except (ConfigError, _InputError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return USAGE_ERROR


class _InputError(ValueError):
    """A problem with the enquiry file or the options, explained for the person running the command."""


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="fzulg-draft",
        description="German R&D enquiry in; first BSFZ draft and indicative Forschungszulage out. No AI.",
    )
    commands = parser.add_subparsers(dest="command", required=True)

    serve = commands.add_parser("serve", help="run the web app for consultants")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument(
        "--db", type=Path, default=Path("data/enquiries.sqlite3"), help="SQLite file for enquiries"
    )
    _add_config_dir(serve)

    draft = commands.add_parser("draft", help="print the draft for one enquiry (JSON file or sample)")
    source = draft.add_mutually_exclusive_group(required=True)
    source.add_argument("file", nargs="?", type=Path, help="enquiry as JSON (field names as in the samples)")
    source.add_argument("--sample", choices=sorted(SAMPLES), help="use a built-in sample enquiry")
    draft.add_argument("--override", action="store_true", help="draft even if the screen holds it")
    draft.add_argument("--format", choices=("md", "docx"), default="md")
    draft.add_argument("--out", type=Path, help="write to this file (required for docx)")
    draft.add_argument("--today", type=date.fromisoformat, help="date to validate claim years against")
    _add_config_dir(draft)

    extract = commands.add_parser(
        "extract",
        help="free-text enquiry in, JSON out: Claude fills the fixed schema, code checks every value",
    )
    text = extract.add_mutually_exclusive_group(required=True)
    text.add_argument("file", nargs="?", type=Path, help="the enquiry as a text file (email, call notes)")
    text.add_argument(
        "--sample", choices=sorted(SAMPLE_TEXTS), help="the brief's sample enquiry, as free text"
    )
    extract.add_argument(
        "--claude-json",
        type=Path,
        help="check a saved Claude answer instead of calling Claude (no key needed)",
    )
    extract.add_argument("--out", type=Path, help="write the JSON here instead of printing it")

    check = commands.add_parser("check-config", help="check the rules and cue files after editing them")
    _add_config_dir(check)
    return parser


def _add_config_dir(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--config-dir", type=Path, default=DEFAULT_CONFIG_DIR, help="folder with the rules and cue files"
    )


def _draft(args: argparse.Namespace) -> int:
    if args.format == "docx" and args.out is None:
        raise _InputError("Word output is binary: add --out draft.docx")
    settings = load_settings(args.config_dir)
    today: date = args.today or date.today()
    data = load_sample(args.sample) if args.sample else _read_json(args.file)
    try:
        enquiry = validate_enquiry(data, today=today)
    except ValidationError as exc:
        raise _InputError("the enquiry has problems:\n" + _describe(exc)) from None
    draft = build_draft(enquiry, settings, today=today, override_hold=args.override)
    if args.format == "docx":
        args.out.write_bytes(to_docx(draft))
    elif args.out is not None:
        args.out.write_text(to_markdown(draft), encoding="utf-8")
    else:
        sys.stdout.write(to_markdown(draft))
    return 0


def _read_json(path: Path) -> dict[str, Any]:
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise _InputError(f"{path}: file not found") from None
    except json.JSONDecodeError as exc:
        raise _InputError(f"{path}: not valid JSON ({exc.msg}, line {exc.lineno})") from None
    if not isinstance(raw, dict):
        raise _InputError(f"{path}: expected a JSON object with the enquiry fields")
    return {key: value for key, value in raw.items() if not str(key).startswith("_")}


def _describe(exc: ValidationError) -> str:
    """One line per problem: '  time_share_pct: Input should be less than or equal to 100'."""
    lines = []
    for error in exc.errors(include_url=False):
        field = ".".join(str(part) for part in error["loc"]) or "enquiry"
        lines.append(f"  {field}: {error['msg'].removeprefix('Value error, ')}")
    return "\n".join(lines)


def _extract(args: argparse.Namespace) -> int:
    text = load_sample_text(args.sample) if args.sample else _read_text(args.file)
    if args.claude_json is not None:
        try:
            extracted = ExtractedEnquiry.model_validate_json(_read_text(args.claude_json))
        except ValidationError as exc:
            raise _InputError(f"{args.claude_json} does not match the schema:\n" + _describe(exc)) from None
        source = f"saved answer: {args.claude_json.name}"
    else:
        extracted, source = _ask_claude(text), MODEL
    report = check_extraction(extracted, text)
    result = build_result(extracted, report, text, source=source, created_at=datetime.now(UTC))
    output = result.model_dump_json(indent=2) + "\n"
    if args.out is not None:
        args.out.write_text(output, encoding="utf-8")
    else:
        sys.stdout.write(output)
    summary = ", ".join(f"{count} {status}" for status, count in result.summary.items())
    print(f"Checked {len(result.fields)} fields: {summary}.", file=sys.stderr)
    return 0


def _ask_claude(text: str) -> ExtractedEnquiry:
    try:
        import anthropic
    except ImportError:
        raise _InputError("the Claude step needs the SDK: pip install -e '.[ai]'") from None
    sign_in = "no Anthropic credentials: run `ant auth login` or set ANTHROPIC_API_KEY"
    try:
        return extract_with_claude(text, anthropic.Anthropic())
    except TypeError as exc:  # the SDK raises this before any request when it finds no credentials
        if "authentication" not in str(exc):
            raise
        raise _InputError(sign_in) from None
    except anthropic.AuthenticationError:
        raise _InputError(
            "no valid Anthropic credentials: run `ant auth login` or set ANTHROPIC_API_KEY"
        ) from None
    except anthropic.APIError as exc:
        raise _InputError(f"the Claude API failed: {exc}") from None
    except ExtractionError as exc:
        raise _InputError(str(exc)) from None


def _read_text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise _InputError(f"{path}: file not found") from None


def _check_config(args: argparse.Namespace) -> int:
    settings = load_settings(args.config_dir)
    cues = settings.screen
    print(
        f"Config OK: {settings.rules.label}; {len(settings.activities)} activity templates; "
        f"{len(cues.technical_uncertainty)} uncertainty, {len(cues.routine)} routine cue words."
    )
    return 0


def _serve(
    args: argparse.Namespace,
) -> int:  # pragma: no cover - starts a server; covered by the browser check
    import uvicorn

    from fzulg_draft.records.database import EnquiryStore
    from fzulg_draft.web.app import create_app

    app = create_app(load_settings(args.config_dir), EnquiryStore(args.db))
    print(f"FZulG draft assistant: open http://{args.host}:{args.port}")
    uvicorn.run(app, host=args.host, port=args.port, log_level="warning")
    return 0
