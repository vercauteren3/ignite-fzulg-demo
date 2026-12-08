// Intake: how the facts for a report go in, and the one final record that comes out.
//
// Two ways in, one result:
//   Manual entry           -> the analyst types the facts              -+
//   Extract from enquiry   -> Claude's answer, checked by code          -+-> Review information -> final record -> report
//
// The page only shows the form and colours. Every rule (field list, parsing, checks, statuses, the final
// record) lives in the tested Python package fzulg-draft, reached through server.py:
//   GET  /api/intake/fields   the fields: label, main or more details, input kind, options, description
//   POST /api/intake/extract  enquiry text -> Claude's answer checked by code (the sample only, no API key)
//   POST /api/intake/record   the form (+ Claude's record if prefilled) -> the final record
//
// Colours on the review page:
//   red    Claude inferred it, or the code check failed: the analyst must confirm or change it
//   grey   not known yet: becomes a question for the client
//   green  taken from the enquiry, quote found and number re-read by code (or confirmed by the analyst)
//   blue   entered or changed by the analyst

const SECTION_TITLES = {funding_scan: 'Funding scan', contact: 'Contact details', company: 'Company', project: 'Project', team: 'Team', costs: 'Costs', claim: 'Claim'};

// The analyst's version of the sample, typed by hand (Manual entry -> Load sample).
const MANUAL_SAMPLE = {
  'company.company_name': 'Musterfeld Sensorik GmbH',
  'company.city': 'Augsburg',
  'company.business_description': 'Makes vibration sensors for industrial pumps.',
  'company.employees': '85',
  'company.annual_revenue_eur': '14000000',
  'project.problem': 'A sensor that warns of bearing damage in a pump weeks before it fails, running on a small battery-powered chip.',
  'project.uncertainty': 'Whether the early signal of damage can be told apart from normal pump noise with so little computing power on the chip.',
  'project.approach': 'Testing three signal-processing methods on a test rig.',
  'project.project_start': '2025-03',
  'team.team_size': '4',
  'team.team_roles': 'engineers',
  'team.time_share_pct': '60',
  'costs.personnel_costs_eur': '280000',
  'costs.contractor_costs_eur': '50000',
  'costs.contractor': 'A university lab runs part of the signal-processing research under contract.',
  'costs.equipment_depreciation_eur': '20000',
  'costs.equipment': 'test rig',
  'costs.cost_year': '2026',
  'claim.claim_years': '2026',
};

// The brief's second test case: routine work (a website redesign). The report is held, not drafted.
const ROUTINE_SAMPLE = {
  'company.company_name': 'Brandt Haushaltswaren GmbH',
  'company.city': 'Hamburg',
  'company.business_description': 'Online retailer of household goods.',
  'company.employees': '40',
  'company.annual_revenue_eur': '6000000',
  'project.problem': 'We want to redesign our company website so it looks modern and works well on mobile phones.',
  'project.uncertainty': 'We are not sure customers will like the new design.',
  'project.novelty': 'New design, new product photos and a new online shop plugin.',
  'project.approach': 'An agency will build it on a standard CMS with an existing theme and migrate our content.',
  'project.project_start': '2026-01',
  'team.team_size': '2',
  'team.time_share_pct': '30',
  'costs.personnel_costs_eur': '40000',
  'costs.contractor_costs_eur': '60000',
  'costs.contractor': 'Web design agency',
  'costs.equipment_depreciation_eur': '0',
  'costs.cost_year': '2026',
  'claim.claim_years': '2026',
};

const SAMPLE_ENQUIRY = `Musterfeld Sensorik GmbH, Augsburg, makes vibration sensors for industrial pumps. 85
employees, annual revenue about EUR 14 million.
They want a sensor that warns of bearing damage in a pump weeks before it fails, running on
a small battery-powered chip. Nobody knows yet whether the early signal of damage can be
told apart from normal pump noise with so little computing power on the chip. They are testing
three signal-processing methods on a test rig. The project started in March 2025.
Four engineers work on it, each about 60% of their time. For 2026 they expect about EUR
280,000 in personnel costs for that time, EUR 50,000 for a university lab that runs part of the
signal-processing research under contract, and EUR 20,000 depreciation on the test rig. They
are claiming for 2026.
`;

// The report step (buildReport, the reports list) still reads the older flat keys; this maps them.
const LEGACY_KEYS = {
  company: 'company.company_name', business: 'company.business_description', employees: 'company.employees',
  revenue: 'company.annual_revenue_eur', project: 'project.problem', novelty: 'project.novelty',
  uncertainty: 'project.uncertainty', approach: 'project.approach', start: 'project.project_start',
  team: 'team.team_size', time: 'team.time_share_pct', personnel: 'costs.personnel_costs_eur',
  contractors: 'costs.contractor_costs_eur', equipment: 'costs.equipment_depreciation_eur',
};

let fieldDefs = [];   // from /api/intake/fields
let intake = null;    // the form being filled in (see newIntake)
let liveExtractionAvailable = false;
let reportCreationInProgress = false;

function newIntake() {
  return {
    mode: 'manual',        // 'manual', 'ai' or 'website'
    websiteScan: {},       // original choices submitted through the website scan
    country: 'Germany', scheme: 'FZulG',
    values: {},            // 'section.field' -> text as typed
    confirmed: new Set(),  // fields whose red value the analyst confirmed
    previous: null,        // Claude's checked record, when the form was prefilled by extraction
    extractionQA: null,    // Independent reviewer feedback, separate from the record
    enquiryText: '',
    errors: {},            // 'section.field' -> message from the server
    showMore: false,
    other: {}, checklistRecord: null, showAll: false, expandedSections: {},
    editing: null,         // the saved report, when its information is being changed
  };
}

async function loadFieldDefs() {
  if (fieldDefs.length) return true;
  try {
    const res = await fetch('/api/intake/fields');
    if (!res.ok) throw Error();
    fieldDefs = (await res.json()).fields;
    try { const capability = await fetch('/api/intake/capabilities'); liveExtractionAvailable = capability.ok && !!(await capability.json()).live_extraction; } catch (_) { liveExtractionAvailable = false; }
    return true;
  } catch (e) {
    app.innerHTML = '<div class="warning">The intake needs the local server with the fzulg-draft engine. '
      + 'Start it as described in the project README, then reload this page.</div>';
    return false;
  }
}

// ---- Step 1: enquiry --------------------------------------------------------------------------------

async function newReport() {
  if (document.querySelector('[data-field]') && !confirm('Start a new report? Unsaved information on this form will be lost.')) return;
  if (!await loadFieldDefs()) return;
  editing = false; selectedRange = null; current = null;
  intake = newIntake();
  form();
}

function form() {
  const ai = intake.mode === 'ai', website = intake.mode === 'website';
  app.innerHTML = '<div class="crumb"><button class="link" onclick="list()">‹ All reports</button></div>'
    + steps(1)
    + '<div class="intake-heading"><h1>New report</h1><p>Start with information from a website enquiry, email or call.</p></div>'
    + '<div class="intake-methods" aria-label="Entry method"><span>Start with</span><div class="intake-method-buttons"><button type="button" class="method-button ' + (!ai ? 'active' : '') + '" aria-pressed="' + !ai + '" onclick="switchMode(\'manual\')">Enter details</button>'
    + '<button type="button" class="method-button ' + (ai ? 'active' : '') + '" aria-pressed="' + ai + '" onclick="switchMode(\'ai\')">Paste enquiry</button></div></div>'
    + (website ? websitePanel() : ai ? extractPanel() : manualPanel());
  requestAnimationFrame(() => { const box = document.getElementById('enquiryText'); if (box) resizeEnquiry(box); });
}

function steps(n) {
  return '<div class="steps">' + ['1. Enquiry', '2. Review information', '3. Report']
    .map((s, i) => i + 1 === n ? '<b aria-current="step">' + s + '</b>' : i + 1 < n || (i === 2 && current) ? '<button class="link step-link" onclick="goStep(' + (i + 1) + ')">' + s + '</button>' : '<span>' + s + '</span>').join('<span> / </span>') + '</div>';
}

function goStep(n) {
  if (n === 1) { if (current && !intake) { list(); return; } readForm(); form(); }
  else if (n === 2) { if (current && !intake) { editInfo(); return; } readForm(); if (intake.checklistRecord) review(); else startChecklist(); }
  else if (n === 3 && current) showReport();
}

function extractPanel() {
  return '<div class="panel"><h2>Client enquiry</h2>'
    + '<p class="notice">Paste the client’s enquiry or your call notes. You can check the extracted information before creating the report.</p>'
    + (liveExtractionAvailable ? '' : '<p class="notice">The sample works without a key. Other enquiries need an API key configured on the local server.</p>')
    + '<textarea id="enquiryText" aria-label="Client enquiry" oninput="resizeEnquiry(this)" placeholder="Paste an enquiry here">' + esc(intake.enquiryText) + '</textarea>'
    + '<div class="actions" style="margin-bottom:0"><button class="outline" onclick="loadSampleEnquiry()">Load sample enquiry</button>'
    + '<button class="primary" onclick="extract()">Extract information</button></div>'
    + '<p id="extractStatus" class="help">' + esc(intake.errors.enquiry || '') + '</p></div>';
}

function manualPanel() {
  const sections = Object.entries(SECTION_TITLES).map(([key, title]) => {
    const fields = fieldDefs.filter(f => f.section === key);
    if (!fields.length) return '';
    const main = fields.filter(f => f.group === 'main');
    const more = fields.filter(f => f.group !== 'main');
    if (!main.length || key === 'contact' || key === 'funding_scan') return '<details class="intake-section optional-section" data-expand="' + esc(key) + '" ' + (intake.expandedSections[key] ? 'open' : '') + '><summary>' + esc(title) + '</summary><div class="grid">' + fields.map(plainInput).join('') + '</div></details>';
    return '<section class="intake-section"><h3>' + esc(title) + '</h3><div class="grid">'
      + main.map(plainInput).join('') + '</div>' + (more.length ? '<details class="extra-details" data-expand="' + esc(key) + '" ' + (intake.expandedSections[key] ? 'open' : '') + '><summary>More ' + esc(key === 'costs' ? 'cost' : title.toLowerCase()) + ' details</summary><div class="grid">' + more.map(plainInput).join('') + '</div></details>' : '') + '</section>';
  }).join('');
  return '<div class="panel"><div class="panel-head"><div><h2>Client information</h2><p class="notice">Enter what you know. Leave anything else blank.</p></div>'
    + '<div><button class="outline" onclick="loadManualSample()">Load sample</button> <button class="outline" onclick="loadManualSample(ROUTINE_SAMPLE)">Load routine example</button></div></div>'
    + '<div class="grid">' + countrySchemeInputs() + '</div>' + sections + '</div>'
    + '<div class="actions"><button class="outline" onclick="list()">Cancel</button><button class="primary" onclick="toReview()">Next: review information</button></div>';
}

function websitePanel() {
  const scanFields = fieldDefs.filter(f => f.section === 'funding_scan');
  const controls = scanFields.map(f => {
    const value = intake.websiteScan[f.field] || '';
    const options = f.options.map(o => '<option value="' + esc(o) + '" ' + (o === value ? 'selected' : '') + '>' + esc(choiceLabel(o)) + '</option>').join('');
    return '<div class="field"><div class="field-label"><label for="scan-' + esc(f.field) + '">' + esc(f.label) + '</label>' + fieldGuidance(f) + '</div>'
      + '<select id="scan-' + esc(f.field) + '" data-website-field="' + esc(f.field) + '" onfocus="showGuidance(this)" onchange="websiteFieldChanged(this)"><option value="">Not provided</option>' + options + '</select>'
      + '</div>';
  }).join('');
  return '<div class="panel"><div class="panel-head"><div><h2>Website funding scan</h2>'
    + '<p class="notice">Enter the client’s five answers exactly as received. Leave unanswered questions blank.</p></div></div>'
    + '<div class="grid">' + countrySchemeInputs() + controls + '</div></div>'
    + '<div class="panel"><h2>Enquiry text <span class="optional-label">Optional</span></h2>'
    + '<p class="notice">Add the enquiry to compare it with the website answers. Sample extraction is currently available.</p>'
    + '<textarea id="enquiryText" aria-label="Client enquiry" oninput="resizeEnquiry(this)" placeholder="Paste the client’s enquiry">' + esc(intake.enquiryText) + '</textarea>'
    + '<div class="actions compact-actions"><button class="outline" onclick="loadSampleEnquiry()">Load sample enquiry</button>'
    + '<button class="outline" onclick="extract()">Extract and compare</button></div><p id="extractStatus" class="help"></p></div>'
    + '<div class="actions"><button class="outline" onclick="list()">Cancel</button><button class="primary" onclick="reviewWebsiteScan()">Next: review information</button></div>';
}

function websiteFieldChanged(el) {
  const name = el.dataset.websiteField;
  intake.confirmed.delete(name);
  if (el.value) {
    intake.websiteScan[name] = el.value;
    intake.values[name] = el.value;
  } else {
    delete intake.websiteScan[name];
    const extracted = intake.previous && intake.previous.fields.find(field => field.field === name);
    intake.values[name] = extracted ? rawValue(extracted.value) : '';
  }
}

function reviewWebsiteScan() {
  readForm();
  for (const [name, value] of Object.entries(intake.websiteScan)) {
    if (value) intake.values[name] = value;
  }
  intake.errors = {};
  startChecklist();
}

function countrySchemeInputs() {
  const select = (id, options, value) => '<select id="' + id + '" data-setting="' + id + '">'
    + options.map(o => '<option ' + (o === value ? 'selected' : '') + '>' + o + '</option>').join('') + '</select>';
  return '<div class="field"><label for="country">Country</label>' + select('country', ['Germany', 'Netherlands'], intake.country) + '</div>'
    + '<div class="field"><label for="scheme">Funding scheme</label>' + select('scheme', ['FZulG', 'WBSO'], intake.scheme) + fieldError('scheme') + '</div>';
}

const CHOICE_LABELS = {
  yes: 'Yes', no: 'No',
  company: 'Company', research_institution: 'Research institution', sole_proprietor: 'Sole proprietor or self-employed',
  start_up: 'Start-up', government: 'Government or public authority', educational_institution: 'Educational institution',
  research_development: 'Research and development', digitalisation: 'Digitalisation',
  business_model_innovation: 'Business model innovation', energy_resource_efficiency: 'Energy and resource efficiency',
  climate_cleantech_environment: 'Climate, clean technology and environment', investment_regional_development: 'Investment and regional development', other: 'Other',
  alone: 'Working alone', national_partner: 'Partner in the same country', international_partner: 'International partner',
  idea_planning: 'Idea or planning', ongoing: 'In progress', completed: 'Completed',
  under_100k: 'Under €100,000', '100k_500k': '€100,000–€500,000', '500k_2_5m': '€500,000–€2.5 million', over_2_5m: 'Over €2.5 million',
  own_project: 'Own project', contract_research_for_others: 'Research for another company',
  cooperation: 'Joint project with partners'
};

function choiceLabel(value) {
  return CHOICE_LABELS[value] || value.replaceAll('_', ' ');
}

function control(f) {
  const v = intake.values[f.field] ?? '', id = 'field-' + f.field;
  const attrs = 'id="' + id + '" data-field="' + f.field + '" oninput="fieldChanged(this)" onfocus="showGuidance(this)"';
  if (f.kind === 'textarea') return '<textarea ' + attrs + '>' + esc(v) + '</textarea>';
  if (f.kind === 'choice') { const options = [...f.options]; if (f.other_allowed && !options.includes('other')) options.push('other'); return '<select ' + attrs + ' onchange="if(this.value===\'other\'){readForm();form()}"><option value="">Not known</option>'
    + options.map(o => '<option value="' + esc(o) + '" ' + (o === v ? 'selected' : '') + '>' + esc((f.option_labels || {})[o] || choiceLabel(o)) + '</option>').join('') + '</select>' + (v === 'other' ? '<input type="text" data-other="' + esc(f.field) + '" value="' + esc(intake.other[f.field] || '') + '" placeholder="Please specify" oninput="ruleOtherChanged(this)">' : ''); }
  const type = f.kind === 'month' ? 'month' : 'text';
  const hint = f.kind === 'years' ? ' placeholder="e.g. 2026 or 2025, 2026"' : f.kind === 'number' ? ' inputmode="decimal"' : '';
  return '<input type="' + type + '" ' + attrs + hint + ' value="' + esc(v) + '">';
}

function plainInput(f) {
  return '<div class="field ' + (f.kind === 'textarea' ? 'wide' : '') + '"><div class="field-label"><label for="field-' + f.field + '">' + esc(f.label) + '</label>' + fieldGuidance(f) + '</div>'
    + control(f) + fieldError(f.field) + '</div>';
}

const FIELD_HELP = {
  'funding_scan.applicant_type': 'Select the type of organisation applying for funding.',
  'funding_scan.project_theme': 'Choose the category that best describes the project.',
  'funding_scan.collaboration': 'Choose whether the applicant is working alone or with project partners. A paid contractor is not necessarily a partner.',
  'funding_scan.project_stage': 'Choose whether the work is being planned, is under way or has finished.',
  'funding_scan.project_volume': 'Choose the expected total project or investment budget, not just one year’s costs.',
  'company.legal_form': 'Enter the legal form, for example GmbH, B.V. or N.V.',
  'company.city': 'Enter the city where the applicant is based.',
  'company.federal_state': 'Enter the German federal state where the applicant is based, if known.',
  'company.business_description': 'Describe what the applicant makes, sells or does.',
  'company.industry': 'Enter the applicant’s industry, for example industrial sensor manufacturing.',
  'company.taxable_in_germany': 'Choose whether the applicant is subject to tax in Germany. Confirm if the enquiry does not say.',
  'project.project_title': 'Enter the project name if the client provided one.',
  'project.alternatives_tested': 'Enter the number of methods, designs or prototypes the team is comparing.',
  'project.technical_field': 'Enter the technical field, for example signal processing or embedded electronics.',
  'project.project_type': 'Choose whether the applicant is working for itself, for another company or with project partners.',
  'project.project_start': 'Enter when the project started or is expected to start.',
  'project.project_end': 'Enter when the project ended or is expected to end.',
  'team.team_roles': 'Describe the roles involved, for example engineers or software developers.',
  'costs.cost_year': 'Enter the year or years covered by the cost figures.',
  'costs.contractor': 'Enter the organisation carrying out contracted research.',
  'costs.equipment': 'Describe the equipment used for the research project.',
  'costs.equipment_project_only': 'Choose whether the equipment is used only for this project.',
  'costs.other_public_funding': 'Describe other public funding for this project, if any.',
  'company.company_name': 'Enter the legal name of the applicant, including its legal form, for example Musterfeld Sensorik GmbH.',
  'company.employees': 'Enter the applicant company’s headcount. Check whether a number refers to the whole group.',
  'company.annual_revenue_eur': 'Enter the applicant company’s annual turnover in euros.',
  'project.problem': 'Describe what the team wants to achieve or build, using the client’s own words.',
  'project.uncertainty': 'Describe the technical question they cannot yet answer, or what could fail technically.',
  'project.novelty': 'Describe what is new compared with existing products or methods.',
  'project.approach': 'Describe the experiments, prototypes, test rigs or methods the team will use.',
  'team.team_size': 'Enter the number of people working on this project.',
  'team.time_share_pct': 'Enter the percentage of working time spent on this project, from 1 to 100.',
  'costs.personnel_costs_eur': 'Enter the annual personnel costs already allocated to this project.',
  'costs.contractor_costs_eur': 'Enter the annual amount paid to contractors for research on this project.',
  'costs.equipment_depreciation_eur': 'Enter annual depreciation for equipment used for this project.',
  'claim.claim_years': 'Enter each claim year as four digits, separated by commas, for example 2025, 2026.'
};

function fieldGuidance(f) {
  const help = FIELD_HELP[f.field] || f.description;
  return '<details class="meaning field-guidance"><summary aria-label="Help for ' + esc(f.label) + '">?</summary><p>' + esc(help) + '</p></details>';
}

function showGuidance(el) {} // Help opens only when the analyst selects the question mark.

function fieldError(key) {
  return intake.errors[key] ? '<p class="field-error">' + esc(intake.errors[key]) + '</p>' : '';
}

function readForm() {
  document.querySelectorAll('[data-expand]').forEach(e => intake.expandedSections[e.dataset.expand] = e.open);
  document.querySelectorAll('[data-field]').forEach(e => intake.values[e.dataset.field] = e.value);
  document.querySelectorAll('[data-setting]').forEach(e => intake[e.dataset.setting] = e.value);
  document.querySelectorAll('[data-website-field]').forEach(e => {
    if (e.value) intake.websiteScan[e.dataset.websiteField] = e.value;
    else delete intake.websiteScan[e.dataset.websiteField];
  });
  document.querySelectorAll('[data-other]').forEach(e => intake.other[e.dataset.other] = e.value);
  const text = document.getElementById('enquiryText');
  if (text) intake.enquiryText = text.value;
}

function switchMode(mode) { readForm(); intake.mode = mode; intake.errors = {}; form(); }
function toggleMore() { readForm(); intake.showMore = !intake.showMore; form(); }
function loadManualSample(sample = MANUAL_SAMPLE) { intake.values = {...sample}; intake.previous = null; intake.confirmed = new Set(); intake.errors = {}; form(); }
function resizeEnquiry(box) { box.style.height = 'auto'; box.style.height = Math.min(box.scrollHeight, 480) + 'px'; box.style.overflowY = box.scrollHeight > 480 ? 'auto' : 'hidden'; }
function loadSampleEnquiry() { const box = document.getElementById('enquiryText'); box.value = SAMPLE_ENQUIRY; resizeEnquiry(box); }

async function extract() {
  readForm();
  const status = document.getElementById('extractStatus');
  if (!intake.enquiryText.trim()) { status.textContent = 'Paste an enquiry first.'; return; }
  status.textContent = 'Reading the enquiry…';
  let res, data;
  try {
    res = await fetch('/api/intake/extract', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({text: intake.enquiryText})});
    data = await res.json();
  } catch (error) {
    status.textContent = 'The enquiry could not be processed. The intake service may need to be updated or restarted. Your enquiry is still here.';
    return;
  }
  if (!res.ok) { status.textContent = (data.errors && data.errors.enquiry) || data.error || 'Extraction failed.'; return; }
  intake.previous = data.record;
  intake.extractionQA = data.extraction_qa || null;
  intake.values = valuesFromRecord(data.record);
  if (intake.mode === 'website') Object.assign(intake.values, intake.websiteScan);
  intake.confirmed = new Set();
  intake.errors = {};
  await startChecklist();
}

async function toReview() { readForm(); intake.errors = {}; await startChecklist(); }

// ---- Step 2: review information ---------------------------------------------------------------------

// What the page shows for a field right now. The server decides the final status; this mirrors its rules
// so the colours follow the analyst's typing.
function activeWebsiteScan() {
  return intake.mode === 'website' || intake.editing ? intake.websiteScan : {};
}

function liveStatus(f) {
  const typed = (intake.values[f.field] ?? '').trim();
  const claude = intake.previous && intake.previous.fields.find(x => x.field === f.field);
  const website = activeWebsiteScan()[f.field];
  if (website && typed === website) {
    const conflict = claude && claude.value != null && rawValue(claude.value) !== website;
    if (conflict && !intake.confirmed.has(f.field)) return {colour: 'red', label: 'Please check this answer', claude, website};
    return {colour: 'green', label: conflict ? 'Confirmed by you' : 'Client website scan', claude, website};
  }
  if (website && typed && typed !== website) {
    return {colour: 'blue', label: 'Changed by you', claude, website};
  }
  if (claude && typed === rawValue(claude.value)) {
    if (['inferred', 'check'].includes(claude.status)) {
      return intake.confirmed.has(f.field)
        ? {colour: 'green', label: 'Confirmed by you', claude}
        : {colour: 'red', label: 'Please check this answer', claude};
    }
    if (claude.status === 'missing') return {colour: 'grey', label: 'Not in the enquiry: ask the client', claude};
    if (claude.status === 'ok') return {colour: 'green', label: 'From the enquiry', claude};
    return {colour: 'blue', label: claude.status === 'edited' ? 'Changed by you' : 'Entered by you', claude};
  }
  if (!typed) return {colour: 'grey', label: claude ? 'Removed by you: ask the client' : 'Not filled in: ask the client', claude};
  if (claude && claude.value !== null) return {colour: 'blue', label: 'Changed by you (Claude read ' + rawValue(claude.value) + ')', claude};
  return {colour: 'blue', label: 'Entered by you', claude};
}

function review() {
  const states = fieldDefs.filter(f => Object.hasOwn(SECTION_TITLES, f.section)).map(f => [f, liveStatus(f)]);
  const red = states.filter(([, s]) => s.colour === 'red').length;
  const fromClaude = !!intake.previous;
  app.innerHTML = '<div class="crumb"><button class="link" onclick="backFromReview()">' + (intake.editing ? '‹ Back to report' : '‹ Back to enquiry') + '</button></div>'
    + steps(2)
    + '<h1>Review information</h1><p class="muted">' + (fromClaude
      ? 'Review each answer and its source. Please check the answers marked below before creating the report.'
      : 'Check what you entered. Unanswered fields become questions for the client.') + '</p>'
    + ['previous', 'scheme', 'general'].filter(key => intake.errors[key]).map(key => '<p class="field-error" role="alert">' + esc(intake.errors[key]) + '</p>').join('')
    + '<div class="review-summary" role="status">' + summaryInner(states) + '</div>'
    + '<div class="panel"><div class="grid">' + countrySchemeInputs() + '</div></div>'
    + Object.keys(SECTION_TITLES).map(section => {
      const sectionStates = states.filter(([f]) => f.section === section);
      return sectionStates.length ? sectionPanel(section, sectionStates) : '';
    }).join('')
    + '<div class="actions"><button class="outline" onclick="backFromReview()">Back</button>'
    + '<button class="outline" onclick="downloadRecord()">Download JSON</button>'
    + '<button class="primary" id="finishBtn" onclick="finishIntake()">' + (intake.editing ? 'Save information' : 'Create report') + '</button></div>'
    + '<p class="help right" id="redLeft"></p>';
  updateFinish(red);
  window.scrollTo(0, 0);
}

function summaryInner(states) {
  const count = states.filter(([, state]) => state.colour === 'red').length;
  return count
    ? '<span class="attention-summary"><strong>' + count + '</strong> answer' + (count === 1 ? '' : 's')
      + ' need' + (count === 1 ? 's' : '') + ' an extra check</span>'
      + '<button class="link" onclick="nextRed()">Go to next answer</button>'
    : '<span class="all-clear">All answers ready for review</span>';
}

function updateFinish(red) {
  const button = document.getElementById('finishBtn'), help = document.getElementById('redLeft');
  button.disabled = red > 0;
  button.title = red ? 'Confirm or change the answers marked for checking first' : '';
  help.textContent = red ? red + ' item' + (red === 1 ? '' : 's') + ' to review: confirm or change ' + (red === 1 ? 'it' : 'them') + ' to continue.' : '';
}

function chip(colour, n, text) {
  return '<span class="count ' + colour + '"><b>' + n + '</b> ' + text + '</span>';
}

function sectionPanel(section, states) {
  return '<section class="panel review-section"><h2>' + SECTION_TITLES[section] + '</h2>'
    + '<div class="review-fields">' + states.map(([f, state]) => reviewField(f, state)).join('') + '</div></section>';
}

function reviewField(f, s) {
  return '<div class="review-field ' + s.colour + (f.kind === 'textarea' ? ' wide' : '') + '" id="row-' + f.field + '">'
    + '<div class="review-head">' + reviewHead(f, s) + '</div>'
    + control(f) + fieldError(f.field) + '<div class="extras">' + reviewExtras(f, s) + '</div></div>';
}

function reviewHead(f, s) {
  const needsCheck = s.colour === 'red';
  const button = needsCheck
    ? '<button class="confirm" onclick="confirmField(\'' + f.field + '\')">Confirm</button>'
    : s.label === 'Confirmed by you' ? '<button class="link small" onclick="unconfirmField(\'' + f.field + '\')">Undo confirmation</button>' : '';
  const notice = needsCheck ? '<span class="check-notice">Please check this answer</span>' : '';
  const source = s.website && !needsCheck ? '<span class="source-label">Website scan</span>' : '';
  return '<span class="field-label"><label for="field-' + f.field + '">' + esc(f.label) + '</label>' + fieldGuidance(f) + '</span>' + notice + source + button;
}

// The quote shows while the value is still Claude's; the reason shows while the field is red.
function reviewExtras(f, s) {
  if (s.colour !== 'red') return '';
  if (s.website && s.claude && s.claude.value != null && rawValue(s.claude.value) !== s.website) {
    return '<p class="source-comparison"><strong>Website scan</strong> ' + esc(choiceLabel(s.website))
      + '<br><strong>Enquiry</strong> ' + esc(choiceLabel(rawValue(s.claude.value)))
      + (s.claude.quote ? '<br><span class="quote">“' + esc(s.claude.quote.replace(/\s+/g, ' ')) + '”</span>' : '')
      + '</p><p class="why">These answers differ. Confirm the website choice or select the correct answer.</p>';
  }
  return s.claude && s.claude.quote
    ? '<p class="quote">From the enquiry: “' + esc(s.claude.quote.replace(/\s+/g, ' ')) + '”</p>'
    : '';
}

function updateRow(f) {
  const row = document.getElementById('row-' + f.field), s = liveStatus(f);
  row.className = 'review-field ' + s.colour + (f.kind === 'textarea' ? ' wide' : '');
  row.querySelector('.review-head').innerHTML = reviewHead(f, s);
  row.querySelector('.extras').innerHTML = reviewExtras(f, s);
}

function updateSummary() {
  const states = fieldDefs.filter(f => Object.hasOwn(SECTION_TITLES, f.section)).map(f => [f, liveStatus(f)]);
  document.querySelector('.review-summary').innerHTML = summaryInner(states);
  updateFinish(states.filter(([, s]) => s.colour === 'red').length);
}

function fieldChanged(el) {
  intake.values[el.dataset.field] = el.value;
  document.querySelectorAll('[data-field]').forEach(x => { if (x !== el && x.dataset.field === el.dataset.field) x.value = el.value; });
  if (el.tagName === 'SELECT' && el.value !== 'other') delete intake.other[el.dataset.field];
  if (!document.querySelector('.review-fields')) return;  // step 1: just remember the value
  intake.confirmed.delete(el.dataset.field);
  updateRow(fieldDefs.find(x => x.field === el.dataset.field));
  updateSummary();
}

function confirmField(name) { intake.confirmed.add(name); updateRow(fieldDefs.find(f => f.field === name)); updateSummary(); }
function unconfirmField(name) { intake.confirmed.delete(name); updateRow(fieldDefs.find(f => f.field === name)); updateSummary(); }

function nextRed() {
  const row = document.querySelector('.review-field.red');
  if (row) { row.scrollIntoView({behavior: 'smooth', block: 'center'}); const input = row.querySelector('[data-field]'); if (input) input.focus({preventScroll: true}); }
}

function backFromReview() {
  readForm();
  if (intake.editing) { current = intake.editing; showReport(); return; }
  form();
}

// ---- The final record ------------------------------------------------------------------------------

function containsContactDetails(text) {
  return /[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}/i.test(text)
    || /(?:tel(?:ephone)?|mobile|phone|contact number)\s*[:.]?\s*\+?[\d ()-]{7,}/i.test(text)
    || /\+\d[\d ()-]{7,}\d/.test(text);
}

async function makeRecord() {
  readForm();
  const body = {
    form: {country: intake.country, scheme: intake.scheme, values: intake.values, other: intake.other, confirmed: [...intake.confirmed], website_scan: activeWebsiteScan()},
    based_on: intake.savedRecordId || (intake.editing && intake.editing.record && intake.editing.record.provenance && intake.editing.record.provenance.record_id) || (intake.previous && intake.previous.provenance && intake.previous.provenance.record_id) || null,
    previous: intake.previous,
  };
  let res, data;
  try {
    res = await fetch('/api/intake/record', {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    data = await res.json();
  } catch (error) {
    alert('The intake service could not be reached. Your information is still on this page. Restart the local server and try again.');
    return null;
  }
  if (res.ok) {
    const sourceLost = Object.entries(body.form.website_scan).some(([name, value]) => {
      const field = data.record.fields.find(item => item.field === name);
      return value && (!field || field.website_value !== value);
    });
    if (sourceLost) {
      alert('The original website answer could not be preserved. Your changes remain on this page. Confirm the original website answer, or wait for the intake service update before saving a different answer.');
      return null;
    }
    intake.errors = {};
    intake.savedRecordId = data.record.provenance.record_id;
    intake.checklistRecord = data.record;
    return data.record;
  }
  intake.errors = data.errors || {general: data.error || 'The information could not be saved.'};
  if (res.status === 409) intake.errors.general = 'A newer version exists. Reload the latest version before saving.';
  review();
  const first = document.querySelector('.field-error');
  if (first) first.scrollIntoView({block: 'center'});
  if (intake.errors.general) alert(intake.errors.general);
  return null;
}

async function downloadRecord() {
  const record = await makeRecord();
  if (record) { blob('report-data.json', JSON.stringify(record, null, 2), 'application/json'); review(); }
}

async function finishIntake() {
  if (reportCreationInProgress) return;
  reportCreationInProgress = true;
  const button = document.getElementById('createReportButton');
  const label = button ? button.textContent : '';
  if (button) { button.disabled = true; button.textContent = 'Creating report…'; }
  try {
    const record = await makeRecord();
    if (!record) return;
    if (!record.ready_for_report) { review(); alert('Confirm or correct the answers marked for checking first.'); return; }
    const flat = legacyValues(record);
    const draft = await reportFromEngine(record, flat);
    if (!draft) return;
    if (intake.editing) {
      Object.assign(intake.editing, flat, {record, claudeRecord: intake.previous, extractionQA: intake.extractionQA, enquiryText: record.enquiry_text || '', html: draft.html, amount: draft.amount, qualityNotes: draft.qualityNotes, stale: false, fallback: draft.fallback});
      save(); current = intake.editing; showReport(); return;
    }
    const r = {id: crypto.randomUUID(), ...flat, record, claudeRecord: intake.previous, extractionQA: intake.extractionQA, enquiryText: record.enquiry_text || '',
      status: 'New', date: new Date().toISOString().slice(0, 10), html: draft.html, amount: draft.amount, qualityNotes: draft.qualityNotes, fallback: draft.fallback};
    reports.unshift(r); save(); current = r; showReport();
  } finally {
    reportCreationInProgress = false;
    const currentButton = document.getElementById('createReportButton');
    if (currentButton) { currentButton.disabled = false; currentButton.textContent = label || 'Create report'; }
  }
}

async function reportFromEngine(record, flat) {
  let res;
  try { res = await fetch('/api/report', {method:'POST', headers:{'Content-Type':'application/json'}, body:JSON.stringify({record_id: record.provenance.record_id, analyst: record.provenance.analyst || null})}); }
  catch (_) { const draft = buildReport(flat); draft.qualityNotes = ['The report service is unavailable. Check the draft against the enquiry.']; draft.fallback = true; return draft; }
  let data; try { data = await res.json(); } catch (_) { alert('The report service returned an invalid response.'); return null; }
  if (!res.ok) { alert(res.status === 409 ? 'A newer version exists. Reload the latest version before continuing.' : Object.values(data.errors || {error:data.error || 'Report could not be created.'}).join('\n')); return null; }
  return {html:data.html, amount:data.held ? null : data.amount, qualityNotes:data.quality_notes || [], fallback:false, held:!!data.held};
}

// "Review information" on a saved report: reopen its record (or an older report's flat values) for review.
async function editInfo() {
  updateDoc();
  if (!await loadFieldDefs()) return;
  intake = newIntake();
  intake.editing = current;
  intake.extractionQA = current.extractionQA || null;
  intake.country = current.country || 'Germany';
  intake.scheme = current.scheme || 'FZulG';
  if (current.record) {
    intake.values = valuesFromRecord(current.record);
    intake.previous = current.claudeRecord || null;
    intake.confirmed = new Set(current.record.fields.filter(f => f.confirmed).map(f => f.field));
    intake.websiteScan = Object.fromEntries(current.record.fields.filter(f => f.website_value != null).map(f => [f.field, rawValue(f.website_value)]));
  } else {
    for (const [old, name] of Object.entries(LEGACY_KEYS)) intake.values[name] = current[old] ?? '';
    intake.values['claim.claim_years'] = current.year ?? '';
    intake.values['costs.equipment_project_only'] = {Yes: 'yes', No: 'no'}[current.exclusive] || '';
  }
  intake.checklistRecord = current.record;
  if (!intake.checklistRecord || !intake.checklistRecord.application) await startChecklist(); else review();
  const warning = document.createElement('div');
  warning.className = 'warning';
  warning.textContent = 'Saving updates the source information and estimate. Your report text stays editable and will be marked for review.';
  document.querySelector('.actions').before(warning);
}

// ---- Conversions ------------------------------------------------------------------------------------

function rawValue(value) {
  if (value === null || value === undefined) return '';
  return Array.isArray(value) ? value.join(', ') : String(value);
}

function valuesFromRecord(record) {
  if (intake) record.fields.filter(f => f.choice_other).forEach(f => intake.other[f.field] = rawValue(f.value));
  return Object.fromEntries(record.fields.map(f => [f.field, f.choice_other ? 'other' : rawValue(f.value)]));
}

function legacyValues(record) {
  const get = name => record.fields.find(f => f.field === name).value;
  const flat = {country: record.country, scheme: record.scheme};
  for (const [old, name] of Object.entries(LEGACY_KEYS)) flat[old] = rawValue(get(name));
  flat.year = rawValue(get('claim.claim_years'));
  flat.exclusive = {yes: 'Yes', no: 'No'}[get('costs.equipment_project_only')] || 'Unknown';
  return flat;
}

// Report data download: the final record for new reports; the flat values for reports made before it.
function downloadData(type) {
  updateDoc();
  if (current.record) {
    const record = {...current.record, report: {status: current.status, created: current.date, indicative_credit: current.amount}};
    if (type === 'json') { blob('report-data.json', JSON.stringify(record, null, 2), 'application/json'); return; }
    const rows = current.record.fields.map(f => [f.field, f.label, rawValue(f.value), f.status, f.confirmed ? 'yes' : '', (f.quote || '').replace(/\s+/g, ' ')]);
    const csv = [['field', 'label', 'value', 'status', 'confirmed', 'quote'], ...rows]
      .map(r => r.map(x => '"' + String(x ?? '').replace(/"/g, '""') + '"').join(',')).join('\r\n');
    blob('report-data.csv', csv, 'text/csv'); return;
  }
  const obj = {country: current.country, scheme: current.scheme, year: current.year, exclusive: current.exclusive};
  for (const old of Object.keys(LEGACY_KEYS)) obj[old] = current[old] ?? '';
  Object.assign(obj, {enquiryText: current.enquiryText || '', status: current.status, created: current.date, indicative_credit: current.amount});
  if (type === 'json') { blob('report-data.json', JSON.stringify(obj, null, 2), 'application/json'); return; }
  const csv = Object.entries(obj).map(([k, v]) => [k, v].map(x => '"' + String(x ?? '').replace(/"/g, '""') + '"').join(',')).join('\r\n');
  blob('report-data.csv', 'field,value\r\n' + csv, 'text/csv');
}

// Rules-driven review: the engine owns applicability and status.
async function startChecklist() {
  const record = await makeRecord();
  if (record) { review(); window.scrollTo(0, 0); }
}
function checklistGroup(rule) {
  if (rule.group) return rule.group;
  const id = rule.requirement;
  if (['taxable','own_rnd','start_after_2020','elster'].includes(id)) return 'Eligibility';
  if (['company_details','linked_companies','company_figures'].includes(id)) return 'Company';
  if (['contractor_work','contractor_details','cooperation','equipment_only','equipment_details'].includes(id)) return 'Contractors / partners / equipment';
  if (['financial_frame','other_funding'].includes(id)) return 'Money';
  if (id.startsWith('fa_')) return 'Tax office';
  return 'Project';
}
function ruleControl(f, rule) {
  const name = f.field, value = intake.values[name] || '', other = intake.other[name] || '';
  const id = 'rule-' + rule.requirement + '-' + name;
  const attrs = 'id="' + esc(id) + '" data-field="' + esc(name) + '" oninput="ruleFieldChanged(this)"';
  let input;
  if (f.kind === 'choice') {
    const opts = [...f.options]; if (f.other_allowed && !opts.includes('other')) opts.push('other');
    input = '<select ' + attrs + '><option value="">Not known</option>' + opts.map(o => '<option value="' + esc(o) + '" ' + (o === value ? 'selected' : '') + '>' + esc((f.option_labels || {})[o] || choiceLabel(o)) + '</option>').join('') + '</select>';
    if (value === 'other') input += '<input type="text" data-other="' + esc(name) + '" value="' + esc(other) + '" placeholder="Please specify" oninput="ruleOtherChanged(this)">';
  } else if (f.kind === 'textarea') input = '<textarea ' + attrs + '>' + esc(value) + '</textarea>';
  else input = '<input type="' + (f.kind === 'month' ? 'month' : 'text') + '" ' + attrs + ' value="' + esc(value) + '">';
  const state = liveStatus(f);
  return '<div class="rule-field"><label for="' + esc(id) + '">' + esc(f.label) + '</label>' + input + fieldError(name) + (state.colour === 'red' ? '<p class="check-notice">' + (value ? 'Please check this answer' : 'No answer extracted. Please check the passage below.') + '</p><button class="outline" type="button" onclick="ruleConfirm(\'' + esc(name) + '\')">' + (value ? 'Confirm' : 'Confirm no answer') + '</button>' : '') + reviewExtras(f,state) + '</div>';
}
function ruleFieldChanged(el) {
  const name = el.dataset.field; intake.values[name] = el.value; intake.confirmed.delete(name);
  if (el.value !== 'other') delete intake.other[name];
  document.querySelectorAll('[data-field]').forEach(x => { if (x !== el && x.dataset.field === name) x.value = el.value; });
  if (el.tagName === 'SELECT') { readForm(); review(); }
}
function ruleOtherChanged(el) { intake.other[el.dataset.other] = el.value; document.querySelectorAll('[data-other]').forEach(x => { if(x !== el && x.dataset.other === el.dataset.other) x.value=el.value; }); }
async function ruleConfirm(name) { readForm(); intake.confirmed.add(name); await saveChecklist(); }
async function confirmAllAnswers() {
  readForm();
  fieldDefs.filter(f => liveStatus(f).colour === 'red').forEach(f => intake.confirmed.add(f.field));
  await saveChecklist();
}
async function saveChecklist() { readForm(); document.querySelectorAll('[data-other]').forEach(e => intake.other[e.dataset.other] = e.value); const record = await makeRecord(); if (record) review(); }
function setChecklistView(all) { readForm(); intake.showAll=all; review(); }
function review() {
  const record = intake.checklistRecord || (intake.editing && intake.editing.record);
  if (!record) { app.innerHTML='<div class="warning">Save the enquiry before reviewing it.</div><button class="outline" onclick="form()">Back to enquiry</button>'; return; }
  const present = fieldDefs.filter(f => (intake.values[f.field] ?? '').trim() !== '' || (intake.other[f.field] ?? '').trim() !== '' || (activeWebsiteScan()[f.field] ?? '') !== '' || (liveStatus(f).colour === 'red' && liveStatus(f).claude && liveStatus(f).claude.quote));
  const checks = present.filter(f => liveStatus(f).colour === 'red').length;
  const enquiryWarnings = (record.warnings || []).filter(w => w.startsWith('Unclear in the enquiry:') || w.includes('tries to give instructions')).map(w => w.includes('tries to give instructions') ? 'The enquiry contains instructions to the AI. Check the original text.' : w.replace('Conflicting employee count:', 'Check the company and group employee counts:').replace('Conflicting project start dates:', 'Check the possible project start date discrepancy:'));
  const qa = intake.extractionQA;
  const qaWarnings = qa && qa.status === 'issues' ? (qa.issues || []).map(x => (x.field ? x.field + ': ' : '') + x.detail) : [];
  if (qa && qa.status === 'unavailable') qaWarnings.push('The independent extraction check was unavailable. Check every answer against the original enquiry.');
  if (qa && qa.status === 'not_run') qaWarnings.push('The independent extraction check was not run. Check every answer against the original enquiry.');
  enquiryWarnings.push(...qaWarnings);
  const sections = Object.entries(SECTION_TITLES).map(([key,title]) => {
    const fields = present.filter(f => f.section === key);
    if (!fields.length) return '';
    return '<section class="panel review-values"><h2>'+esc(title)+'</h2><div class="review-values-grid">'+fields.map(f=>'<div class="review-value">'+ruleControl(f,{requirement:'review'})+'</div>').join('')+'</div></section>';
  }).join('');
  app.innerHTML='<div class="crumb"><button class="link" onclick="backFromReview()">‹ Back to enquiry</button></div>'+steps(2)+'<h1>Review information</h1><p class="muted">Check the information from the enquiry and correct anything that is wrong.</p>'+['previous','scheme','general'].filter(k=>intake.errors[k]).map(k=>'<p class="field-error" role="alert">'+esc(intake.errors[k])+'</p>').join('')+(enquiryWarnings.length?'<div class="enquiry-check" role="status"><strong>Check the original enquiry</strong><ul>'+enquiryWarnings.map(w=>'<li>'+esc(w.replace(/^Unclear in the enquiry:\s*/, ''))+'</li>').join('')+'</ul></div>':'')+(checks?'<div class="confirm-all"><p class="review-attention">'+checks+' '+(checks===1?'answer needs':'answers need')+' an extra check.</p><button class="outline" type="button" onclick="confirmAllAnswers()">Confirm all checked answers</button></div>':'')+((record.enquiry_text || intake.enquiryText)?'<details class="panel original-enquiry"><summary>View original enquiry</summary><p style="white-space:pre-wrap">'+esc(record.enquiry_text || intake.enquiryText)+'</p></details>':'')+'<section class="panel review-values"><h2>Application</h2><div class="grid">'+countrySchemeInputs()+'</div></section>'+(sections || '<p class="notice">No information has been entered yet. Go back to the enquiry to add details.</p>')+'<div class="actions"><button class="outline" onclick="backFromReview()">Back</button><button class="outline" onclick="saveChecklist()">Save changes</button><button class="outline" onclick="downloadRecord()">Download JSON</button><button id="createReportButton" class="primary" onclick="finishIntake()">'+(intake.editing?'Save information':'Create report')+'</button></div>';
}

function reportQualityNotes(report) {
  const notes = report.qualityNotes || [];
  return notes.length ? '<div class="panel"><div class="label">Check the draft</div><ul>' + notes.map(n => '<li>' + esc(n) + '</li>').join('') + '</ul></div>' : '';
}

function consultantNotesLink(report) {
  return /class=["'][^"']*\bdoc-(?:consultant-)?notes\b/.test(report.html || '')
    ? '<button class="outline" type="button" onclick="showConsultantNotes()">View consultant notes</button>' : '';
}

function showConsultantNotes() {
  const heading = document.querySelector('#editor .doc-consultant-notes, #editor .doc-notes');
  if (heading) { heading.scrollIntoView({behavior: 'smooth', block: 'start'}); heading.tabIndex = -1; heading.focus({preventScroll: true}); }
}
