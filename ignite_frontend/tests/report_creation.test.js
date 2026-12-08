const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');

function appContext() {
  const button = {disabled: false, textContent: 'Create report'};
  const context = vm.createContext({
    document: {getElementById: () => button},
    crypto: {randomUUID: () => 'test-report'},
    reports: [], current: null, save: () => {}, showReport: () => {}, alert: () => {},
  });
  vm.runInContext(fs.readFileSync(path.join(__dirname, '../intake.js'), 'utf8'), context);
  vm.runInContext('intake = newIntake()', context);
  return {context, button};
}

test('repeated clicks make only one report while a request is running', async () => {
  const {context, button} = appContext();
  let release, calls = 0;
  const gate = new Promise(resolve => { release = resolve; });
  context.makeRecord = async () => { calls++; await gate; return {ready_for_report: true}; };
  context.legacyValues = () => ({company: 'Example'});
  context.reportFromEngine = async () => ({html: 'Draft', amount: 10, qualityNotes: []});

  const first = context.finishIntake();
  const second = context.finishIntake();
  assert.equal(calls, 1);
  assert.equal(button.disabled, true);
  assert.match(button.textContent, /creating/i);
  release();
  await Promise.all([first, second]);
  assert.equal(context.reports.length, 1);
  assert.equal(button.disabled, false);
});

test('the create button unlocks after an error', async () => {
  const {context, button} = appContext();
  context.makeRecord = async () => { throw new Error('test failure'); };
  await assert.rejects(context.finishIntake(), /test failure/);
  assert.equal(button.disabled, false);
});

test('consultant notes can be found from the report', () => {
  const {context} = appContext();
  let scrolled = false;
  const heading = {scrollIntoView: () => { scrolled = true; }, focus: () => {}};
  context.document.querySelector = () => heading;
  assert.match(context.consultantNotesLink({html: '<h2 class="doc-consultant-notes">Notes</h2>'}), /View consultant notes/);
  context.showConsultantNotes();
  assert.equal(scrolled, true);
  assert.equal(context.consultantNotesLink({html: '<h1>No notes</h1>'}), '');
});
