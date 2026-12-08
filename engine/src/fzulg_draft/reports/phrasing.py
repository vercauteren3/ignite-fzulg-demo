"""The client's sentences in application language, by fixed rules only: never a new fact.

An enquiry says "Nobody knows yet whether …", "They are testing …", "They want a sensor …". An application
speaks about the company: "At the start of the project it was not known whether …", "The company is
testing …", "Objective: a sensor …". Each rule below changes only the opening words; the rest of the
client's sentence is kept exactly. When no rule fits, the text is returned unchanged, so the consultant
sees the client's own words and can edit them.
"""

from __future__ import annotations

import re

from fzulg_draft.reports.text_helpers import split_sentences

# "Nobody knows yet whether X" -> "whether X": the open question, ready for "it was not known …".
_UNKNOWN = re.compile(
    r"^(?:nobody|no one|no-one) knows(?: yet)?|^it is (?:not (?:yet )?(?:known|clear)|unclear|uncertain)"
    r"|^(?:we|they) (?:do not|don't|did not|didn't) (?:yet )?know",
    re.IGNORECASE,
)
_QUESTION_WORDS = ("whether ", "if ", "how ", "which ", "what ")

# Sentence openings in the first or third person -> the company as subject.
_SUBJECTS: tuple[tuple[str, str], ...] = (
    ("we are ", "The company is "),
    ("they are ", "The company is "),
    ("we have ", "The company has "),
    ("they have ", "The company has "),
    ("we will ", "The team will "),
    ("they will ", "The team will "),
    ("we plan to ", "The company plans to "),
    ("they plan to ", "The company plans to "),
)

# "They want a sensor …" / "We want to build …" -> "a sensor …" / "to build …".
_WANT = re.compile(
    r"^(?:we|they|the company) (?:want|wants|would like|aim|aims|intend|intends"
    r"|(?:are|is) (?:developing|building|designing|creating)) (?=to |a |an |the )",
    re.IGNORECASE,
)


def open_question(text: str) -> tuple[str, str] | None:
    """('whether X', the sentences after it) when the text opens with 'nobody knows whether X'; else None."""
    sentences = split_sentences(text)
    if not sentences:
        return None
    first = sentences[0].rstrip(".")
    match = _UNKNOWN.match(first)
    if not match and not first.lower().startswith(_QUESTION_WORDS):
        return None
    clause = first[match.end() :].lstrip(" ,") if match else first  # 'Whether X …' is the question itself
    if not clause.lower().startswith(_QUESTION_WORDS):
        return None
    return clause[0].lower() + clause[1:], " ".join(sentences[1:])


def company_voice(text: str) -> str:
    """Each sentence that opens with 'We are' / 'They are' (have, will, plan to) speaks about the company, and
    'our' becomes 'the company's'."""
    return " ".join(_company_sentence(sentence) for sentence in split_sentences(text))


_GERUND = ("testing ", "comparing ", "developing ", "building ", "evaluating ", "investigating ")


_OUR = re.compile(r"\b([Oo])ur\b")


def _company_sentence(sentence: str) -> str:
    sentence = _OUR.sub(lambda m: "The company's" if m[1] == "O" else "the company's", sentence)
    lower = sentence.lower()
    for opening, replacement in _SUBJECTS:
        if lower.startswith(opening):
            return replacement + sentence[len(opening) :]
    if lower.startswith(_GERUND):  # notes such as 'Testing three methods on a test rig.'
        return "The company is " + sentence[:1].lower() + sentence[1:]
    return sentence


_BUSINESS = re.compile(r"^(?:we are|we're|we have|we) ", re.IGNORECASE)
_THIRD_PERSON = {"we are": "is", "we're": "is", "we have": "has"}


def business_clause(text: str) -> str:
    """'We are a food-processing company' -> 'is a food-processing company'; 'We make X' -> 'makes X'.
    Text that does not open with 'we' is returned unchanged."""
    match = _BUSINESS.match(text)
    if not match:
        return text
    opening, rest = match.group(0).strip().lower(), text[match.end() :]
    if opening in _THIRD_PERSON:
        return f"{_THIRD_PERSON[opening]} {rest}"
    verb, _, tail = rest.partition(" ")
    return f"{verb}s {tail}".strip() if verb.isalpha() and verb.islower() else text


def objective(text: str) -> str:
    """'They want a sensor that …' / 'We are developing a process …' -> 'a sensor that …'; else unchanged."""
    match = _WANT.match(text)
    return text[match.end() :] if match else text


def in_this_project(sentence: str) -> str:
    """What a work package means for this project, from the client sentence that triggered it."""
    question = open_question(sentence)
    if question:
        return f"Establishing {question[0]}."
    text = company_voice(sentence)
    return text[:1].upper() + text[1:]


# "whether X can be told apart … with so little computing power …": a target and a limit that pull against
# each other. Only these limit words split the question, and only when the target part says what 'can' be
# done; any other question is left for the consultant.
_LIMIT = re.compile(
    r"\s(?:with|within|under|using only|on only)\s(?!.*\s(?:with|within|under)\s)", re.IGNORECASE
)
_CAN = re.compile(r"\b(?:can|could)\b(?: be)?", re.IGNORECASE)


def competing_requirements(question: str) -> tuple[str, str] | None:
    """'whether X can be done with Y' -> ('X must be done', 'Y'); None when the question has no such form."""
    clause = question.removeprefix("whether ").removeprefix("if ")
    if clause == question:
        return None
    match = _LIMIT.search(clause)
    if not match:
        return None
    target, limit = clause[: match.start()], clause[match.end() :]
    can = _CAN.search(target)
    if not can or not limit.strip():
        return None
    verb = "must be" if can.group(0).lower().endswith("be") else "must"
    target = target[: can.start()] + verb + target[can.end() :]
    limit = re.sub(r"^(?:so|such|very|only) ", "", limit.strip().rstrip("."), flags=re.IGNORECASE)
    return target.strip(), limit


# "They are testing three signal-processing methods on a test rig" -> "three signal-processing methods".
_OBJECT = re.compile(
    r"(?:\b(?:testing|comparing|developing|evaluating|trying|investigating)"
    r"|\b(?:to|we|they|the team|the company) (?:test|compare|develop|evaluate|try|investigate)s?)\s+(.+?)"
    r"(?:\s+(?:on|in|at|with|using|against|for)\b|[.,;]|$)",
    re.IGNORECASE,
)


def approach_object(approach: str) -> str | None:
    """What the company develops or tests, as the client named it; None when no such verb is found."""
    match = _OBJECT.search(approach)
    return match.group(1).strip() if match else None


# "a university lab that runs part of X" -> "A university lab runs part of X."
_THAT = re.compile(r"^((?:\S+ ){0,5}?\S+) (?:that|which|who) (\w+s\b.*)$", re.IGNORECASE)
_ARTICLE = ("a ", "an ", "the ")
# 'University lab that …' gets an article; a name ('Fraunhofer IIS that …') keeps its own words.
_COMMON_NOUNS = {
    "university",
    "lab",
    "laboratory",
    "institute",
    "research",
    "engineering",
    "partner",
    "company",
}


# 'a university laboratory carrying out moisture analysis' -> '… carries out moisture analysis'.
_DOING = re.compile(
    r"^((?:\S+ ){0,5}?\S+) (carrying out|running|performing|conducting|doing) (.+)$", re.IGNORECASE
)
_SENTENCE = re.compile(
    r"^(?:a|an|the) (?:\S+ ){0,4}?"
    r"(?:runs|carries out|performs|conducts|does|develops|tests|analyses|analyzes)\b",
    re.IGNORECASE,
)
_DOES = {"carrying out": "carries out", "running": "runs", "performing": "performs", "conducting": "conducts",
         "doing": "does"}  # fmt: skip


def contractor_sentence(description: str) -> str | None:
    """The contractor description as a sentence, when it reads '(a) X that does Y' or '(a) X doing Y';
    else None."""
    text = description.strip().rstrip(".")
    match = _THAT.match(text)
    if not match and _SENTENCE.match(text):  # 'A university lab runs part of X' is already a sentence
        return f"{text[:1].upper()}{text[1:]}."
    doing = None if match else _DOING.match(text)
    if doing:
        subject, rest = doing.group(1), f"{_DOES[doing.group(2).lower()]} {doing.group(3)}"
    elif match:
        subject, rest = match.group(1), match.group(2)
    else:
        return None
    if not subject.lower().startswith(_ARTICLE) and subject.split()[0].lower() in _COMMON_NOUNS:
        subject = "a " + subject[:1].lower() + subject[1:]
    return f"{subject[:1].upper()}{subject[1:]} {rest}."
