from __future__ import annotations

from fzulg_draft.records.enquiry import Enquiry
from fzulg_draft.reports.text_helpers import collect_evidence, find_cues, split_sentences


def test_split_sentences() -> None:
    assert split_sentences("A b. C d? E") == ["A b.", "C d?", "E"]
    assert split_sentences("  \n ") == []
    assert split_sentences("One line\nSecond line") == ["One line", "Second line"]


def test_prefix_cue_matches_word_start_only() -> None:
    assert find_cues("We are testing it.", ["test*"]) == [("test*", "We are testing it.")]
    assert find_cues("the latest model", ["test*"]) == []


def test_whole_word_cue() -> None:
    assert find_cues("Ob es geht, ist offen.", ["ob"]) == [("ob", "Ob es geht, ist offen.")]
    assert find_cues("A new job.", ["ob"]) == []


def test_phrase_cue_and_case() -> None:
    assert find_cues("NOBODY  KNOWS yet.", ["nobody knows"]) == [("nobody knows", "NOBODY  KNOWS yet.")]


def test_first_sentence_per_cue_in_cue_order() -> None:
    text = "We compare. Then we test. We test again."
    assert find_cues(text, ["test*", "compar*"]) == [("test*", "Then we test."), ("compar*", "We compare.")]


def test_umlaut_cue() -> None:
    assert find_cues("Wir nutzen einen Prüfstand.", ["prüfstand"]) == [
        ("prüfstand", "Wir nutzen einen Prüfstand.")
    ]


def test_collect_evidence_labels_fields(musterfeld: Enquiry) -> None:
    ev = collect_evidence(musterfeld, ["uncertainty", "approach"], ["whether", "test rig"])
    assert [(e.field, e.cue) for e in ev] == [("uncertainty", "whether"), ("approach", "test rig")]
    assert ev[0].sentence == musterfeld.uncertainty
    assert ev[0].label
