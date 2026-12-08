"""Prepare a concise consultant draft using the challenge's stated rules."""
import re
from html import escape


def _value(record, name):
    try:
        return record.field(name).value
    except KeyError:
        return None


def _questions(record):
    """Ask only about missing project facts, not extra legal interpretations."""
    questions = []
    if not _value(record, 'project.uncertainty'):
        questions.append('Ask what is technically unknown and what could fail.')
    if not _value(record, 'project.novelty') and not _value(record, 'project.beyond_routine'):
        questions.append('Confirm what is new and why existing methods do not solve the problem.')
    if not _value(record, 'project.success_criteria'):
        questions.append('Confirm how the team will measure success.')
    if not _value(record, 'project.work_plan'):
        questions.append('Confirm the work plan and when each part will happen.')
    if not _value(record, 'project.project_end'):
        questions.append('Confirm the planned project end date.')
    years = _value(record, 'claim.claim_years')
    if isinstance(years, list) and len(years) > 1:
        questions.append('Confirm the costs for each claim year.')
    contractor = _value(record, 'costs.contractor_costs_eur')
    equipment = _value(record, 'costs.equipment_depreciation_eur')
    if contractor is None:
        questions.append('Confirm whether there are any contractor costs.')
    elif contractor and not _value(record, 'costs.contractor_details'):
        questions.append('Confirm what research the contractor carries out.')
    if equipment is None:
        questions.append('Confirm whether there is any equipment depreciation.')
    elif equipment and _value(record, 'costs.equipment_project_only') in (None, '', 'unknown'):
        questions.append('Confirm whether the equipment is used only for this project.')
    return questions


def present_report(view, record):
    """Keep the engine's cost calculation and replace lengthy notes with relevant checks."""
    marker = '<h2 class="doc-notes">Notes for the consultant</h2>'
    before, found, _ = view['html'].partition(marker)
    if not found:
        raise ValueError('Unexpected report notes format')
    notes = _questions(record)
    if not notes:
        notes = ['Confirm the project description and figures with the client.']
    result = dict(view)
    heading = '<h2 class="doc-consultant-notes">Notes for the consultant</h2>'
    result['html'] = before + heading + '<ul>' + ''.join('<li>' + escape(n) + '</li>' for n in notes) + '</ul>'
    markdown = view['markdown']
    match = re.search(r'(?m)^## (?:Questions for the client|Check before submitting|Where the facts come from)\b', markdown)
    if match:
        markdown = markdown[:match.start()].rstrip()
    result['markdown'] = markdown + '\n\n## Notes for the consultant\n\n' + '\n'.join('- ' + n for n in notes) + '\n'
    return result
