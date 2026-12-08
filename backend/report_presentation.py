"""Preserve the engine's rule-based consultant notes in the report."""

import re
from html.parser import HTMLParser


class _NotesText(HTMLParser):
    """Turn the engine's note headings, paragraphs and table rows into plain text."""

    def __init__(self):
        super().__init__()
        self.parts = []
        self.current = []
        self.tag = None

    def handle_starttag(self, tag, attrs):
        if tag in ("h3", "p", "tr"):
            self.tag, self.current = tag, []
        elif tag in ("td", "th") and self.tag == "tr" and self.current:
            self.current.append(" — ")

    def handle_data(self, data):
        if self.tag:
            self.current.append(data)

    def handle_endtag(self, tag):
        if tag == self.tag:
            value = "".join(self.current).strip(" —\n")
            if value and not value.startswith(("Item — What to", "What to add", "Point to check")):
                self.parts.append(("### " if tag == "h3" else "- " if tag == "tr" else "") + value)
            self.tag, self.current = None, []


def present_report(view, record):
    """Keep the engine's conditional checks; carry the same notes into Markdown."""
    del record
    marker = '<h2 class="doc-notes">Notes for the consultant</h2>'
    _, found, notes = view["html"].partition(marker)
    if not found:
        raise ValueError("Unexpected report notes format")
    # Provenance remains in the record; avoid a mostly blank page for its footer.
    notes = re.sub(r'<p class="doc-basis">Drafted from intake record [^<]*</p>', "", notes)
    parser = _NotesText()
    parser.feed(notes)
    markdown = view["markdown"]
    match = re.search(
        r"(?m)^## (?:Questions for the client|Check before submitting|Where the facts come from)\b", markdown
    )
    if match:
        markdown = markdown[: match.start()].rstrip()
    result = dict(view)
    result["html"] = view["html"].partition(marker)[0] + marker + notes
    result["markdown"] = markdown + "\n\n## Notes for the consultant\n\n" + "\n\n".join(parser.parts) + "\n"
    return result
