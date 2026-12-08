"""Load the editable instructions for each live AI role."""

from pathlib import Path

PROMPT_DIR = Path(__file__).with_name("prompts")
PROMPTS = {"extractor", "extraction_reviewer", "report_writer", "report_reviewer", "report_validation_retry"}


def load_agent_prompt(name: str) -> str:
    if name not in PROMPTS:
        raise ValueError(f"Unknown agent prompt: {name}")
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8").rstrip("\n")
