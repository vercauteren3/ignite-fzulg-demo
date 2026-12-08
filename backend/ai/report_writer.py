"""Optional evidence-linked narrative for the local OpenAI demo.

Calculations, decisions and consultant checks remain the rules engine's output.
The model sees only the reviewed project fields, not the original enquiry.
"""
import html
import json
import os
import re
import unicodedata

from pydantic import BaseModel, Field
from ai.prompt_loader import load_agent_prompt


class Activity(BaseModel):
    text: str
    field: str
    evidence: str


class ReportWording(BaseModel):
    title: str
    summary: str
    uncertainty: str
    activities: list[Activity] = Field(min_length=1, max_length=6)


FIELDS = {'project.problem', 'project.novelty', 'project.uncertainty', 'project.approach',
          'project.state_of_art', 'project.technical_risks', 'project.success_criteria',
          'company.business_description', 'costs.contractor_details', 'costs.contractor'}
ACTIVITY_FIELDS = {'project.approach'}
NUMBER_WORDS = re.compile(r'\b(?:zero|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|twenty|thirty|forty|fifty|sixty|seventy|eighty|ninety|hundred|thousand|million|billion|dozen|twice)\b|\b\d+(?:[.,]\d+)*\b', re.I)
MONEY_OR_RATE = re.compile(r'€|\b(?:eur|euro|euros|percent|percentage)\b|%', re.I)


def _normal_evidence(text):
    """Normalize typography only; the same words and punctuation must still be present."""
    replacements = {'’': "'", '‘': "'", '“': '"', '”': '"', '–': '-', '—': '-'}
    text = unicodedata.normalize('NFKC', text).translate(str.maketrans(replacements))
    return ' '.join(text.split()).lower()


def reviewed_fields(record):
    return {f.field: str(f.value) for f in record.fields
            if f.field in FIELDS and f.value is not None and str(f.value).strip()}


def validate_wording(output, record):
    fields = reviewed_fields(record)
    source_numbers = {match.group().lower() for value in fields.values() for match in NUMBER_WORDS.finditer(value)}
    for text in [output.title, output.summary, output.uncertainty, *(a.text for a in output.activities)]:
        if not text.strip() or len(text) > 2200:
            raise ValueError('Invalid narrative text')
        if MONEY_OR_RATE.search(text):
            raise ValueError('Financial figures belong in the deterministic calculation')
        if any(match.group().lower() not in source_numbers for match in NUMBER_WORDS.finditer(text)):
            raise ValueError('Narrative contains a number not found in reviewed fields')
    if len(output.title) > 160:
        raise ValueError('Title too long')
    for item in output.activities:
        if (item.field not in ACTIVITY_FIELDS or not item.evidence.strip()
                or _normal_evidence(item.evidence) not in _normal_evidence(fields.get(item.field, ''))):
            raise ValueError('Activity evidence does not match the reviewed record')
    return output


def generate_wording(record, feedback=None, previous=None):
    from openai import OpenAI
    fields = reviewed_fields(record)
    if not fields.get('project.approach') or not fields.get('project.uncertainty'):
        raise ValueError('Insufficient reviewed project information')
    client = OpenAI(timeout=30, max_retries=0)
    system = load_agent_prompt('report_writer')
    validation_feedback = []
    previous_draft = previous.model_dump(mode='json') if previous else None
    for attempt in range(2):
        response = client.responses.parse(model=os.environ.get('IGNITE_OPENAI_MODEL', 'gpt-4o'), store=False,
            input=[{'role': 'system', 'content': system},
                   {'role': 'user', 'content': json.dumps({'reviewed_fields': fields, 'previous_draft': previous_draft,
                                                          'reviewer_feedback': (feedback or []) + validation_feedback}, ensure_ascii=False)}],
            text_format=ReportWording)
        if response.output_parsed is None:
            raise ValueError('No structured wording returned')
        try:
            return validate_wording(response.output_parsed, record)
        except ValueError as exc:
            if attempt:
                raise
            previous_draft = response.output_parsed.model_dump(mode='json')
            validation_feedback = [load_agent_prompt('report_validation_retry').replace('{reason}', str(exc))]
    raise ValueError('Wording validation failed')


def apply_wording(view, wording, record=None):
    """Replace narrative only; leave the deterministic cost and checks sections intact."""
    document = view['html']
    before, marker, after = document.partition('<h2>1 Project summary</h2>')
    _, marker4, rest = after.partition('<h2>4 Eligible costs and estimated tax credit</h2>')
    if not marker or not marker4 or not re.search(r'<h1>.*?</h1>', before, re.S):
        raise ValueError('Unexpected report format')
    e = html.escape
    company = next((str(f.value) for f in record.fields if f.field == 'company.company_name' and f.value), '') if record else ''
    title = f'{company} — {wording.title}' if company else wording.title
    before = re.sub(r'<h1>.*?</h1>', lambda _: '<h1>' + e(title) + '</h1>', before, count=1, flags=re.S)
    before = re.sub(r'<td><strong>[^<]*</strong><br>R&amp;D team</td>', '', before, count=1)
    activities_html = ''.join('<li>' + e(a.text) + '</li>' for a in wording.activities)
    narrative = ('<h2>1 Project summary</h2><p>' + e(wording.summary) + '</p>'
                 '<h2>2 Technical uncertainty</h2><p class="doc-key">' + e(wording.uncertainty) + '</p>'
                 '<h2>3 Qualifying R&amp;D activities</h2><ul>' + activities_html + '</ul>')
    result = dict(view)
    result['title'] = title
    result['html'] = before + narrative + marker4 + rest
    # The Markdown export and the stored report must describe the same narrative as the page.
    markdown = view['markdown']
    split = re.search(r'^## Estimated eligible costs', markdown, re.M)
    if not split:
        raise ValueError('Unexpected Markdown report format')
    activities = '\n'.join('- ' + a.text for a in wording.activities)
    result['markdown'] = ('# ' + title + '\n\n'
                          '## Project title and summary\n\n' + wording.summary +
                          '\n\n## Statement of technical uncertainty\n\n' + wording.uncertainty +
                          '\n\n## Qualifying R&D activities\n\n' + activities + '\n\n' + markdown[split.start():])
    return result


def safe_fallback(view, record):
    """Use the reviewed approach verbatim instead of speculative work packages."""
    approach = reviewed_fields(record).get('project.approach', '')
    text = html.escape(approach or 'Consultant to add the activities described by the client.')
    activities = '<ul><li>' + text + '</li></ul>'
    result = dict(view)
    company = next((str(f.value) for f in record.fields if f.field == 'company.company_name' and f.value), '')
    supplied_title = next((str(f.value).strip() for f in record.fields if f.field == 'project.project_title' and f.value), '')
    problem = reviewed_fields(record).get('project.problem', '').strip()
    first_sentence = re.split(r'(?<=[.!?])\s+', problem, maxsplit=1)[0].rstrip('.!? ')
    project_title = supplied_title or (first_sentence if len(first_sentence) <= 180 else '') or 'R&D project'
    if company:
        result['title'] = company + ' — ' + project_title
    result['html'], count = re.subn(r'<table class="doc-wp">.*?</table>', lambda _: activities,
                                    view['html'], count=1, flags=re.S)
    if not count:
        raise ValueError('Unexpected report format')
    result['html'] = re.sub(r'<td><strong>[^<]*</strong><br>R&amp;D team</td>', '', result['html'], count=1)
    result['html'] = re.sub(r'<p class="doc-basis">Total effort:.*?</p>', '', result['html'], count=1, flags=re.S)
    if result.get('title') != view.get('title'):
        result['html'] = re.sub(r'<h1>.*?</h1>', lambda _: '<h1>' + html.escape(result['title']) + '</h1>', result['html'], count=1, flags=re.S)
    fields = reviewed_fields(record)
    business, problem = fields.get('company.business_description', ''), fields.get('project.problem', '')
    if company and business and problem:
        summary = (company + ' ' + business if business[:1].islower() else business).rstrip('. ')
        summary += '. ' + problem.strip()
        novelty = fields.get('project.novelty', '').strip()
        if novelty and novelty.casefold() not in summary.casefold():
            if summary[-1] not in '.!?':
                summary += '.'
            summary += ' ' + novelty
        start, first, rest = result['html'].partition('<h2>1 Project summary</h2>')
        _, second, remaining = rest.partition('<h2>2 Technical uncertainty</h2>')
        if first and second:
            result['html'] = start + first + '<p>' + html.escape(summary) + '</p>' + second + remaining
    markdown, count = re.subn(r'(?ms)^## Qualifying R&D activities\n.*?(?=^## Estimated eligible costs)',
                              lambda _: '## Qualifying R&D activities\n\n' +
                              (approach or 'Consultant to add the activities described by the client.') + '\n\n',
                              view['markdown'], count=1)
    if not count:
        raise ValueError('Unexpected Markdown report format')
    if result.get('title') != view.get('title'):
        markdown = re.sub(r'^# .*$', lambda _: '# ' + result['title'], markdown, count=1, flags=re.M)
    result['markdown'] = markdown
    return result
