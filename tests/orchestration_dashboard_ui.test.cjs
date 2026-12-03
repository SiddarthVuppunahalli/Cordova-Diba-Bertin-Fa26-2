// Run with node --test tests/orchestration_dashboard_ui.test.cjs.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const test = require('node:test');
const vm = require('node:vm');

function dashboard(fetch) {
  const elements = new Map();
  const document = {getElementById(id) {
    if (!elements.has(id)) elements.set(id, {addEventListener() {}, disabled: true});
    return elements.get(id);
  }};
  const source = fs.readFileSync(path.join(__dirname, '../insync/orchestration/dashboard/dashboard.js'), 'utf8');
  const context = {document, fetch, testAPI: null, setInterval() {}};
  // Expose closure functions only in this test VM; suppress automatic connection.
  const instrumented = source.replace('  connect();',
    '  this.testAPI = {requestAllItems, updateButtons, state, ready() {apiToken = "test-token"; state.connected = true;}};');
  vm.runInNewContext(instrumented.replace('this.testAPI =', 'testAPI ='), context);
  return {...context.testAPI, elements};
}

test('queue and audit pagination retain the oldest and newest records', async () => {
  for (const kind of ['deliveries', 'attempts', 'operator-actions']) {
    const rows = Array.from({length: 205}, (_, id) => ({id}));
    const offsets = [];
    const app = dashboard(async (url) => {
      const parsed = new URL(url, 'http://127.0.0.1');
      const offset = Number(parsed.searchParams.get('offset'));
      assert.equal(parsed.searchParams.get('limit'), '100');
      offsets.push(offset);
      return {ok: true, json: async () => ({items: rows.slice(offset, offset + 100)})};
    });
    const result = await app.requestAllItems('/' + kind);
    assert.deepEqual(Array.from(result.items, row => row.id), rows.map(row => row.id));
    assert.deepEqual(offsets, [0, 100, 200]);
  }
});

test('an exact page boundary stops after the empty following page', async () => {
  let calls = 0;
  const app = dashboard(async () => ({ok: true, json: async () => ({items: calls++ ? [] : Array(100).fill({id: 1})})}));
  assert.equal((await app.requestAllItems('/deliveries')).items.length, 100);
  assert.equal(calls, 2);
});

test('worker availability follows durable counts even outside the visible rows', () => {
  const app = dashboard();
  app.ready();
  app.state.deliveries = Array.from({length: 100}, (_, id) => ({alert_id: String(id), status: 'accepted'}));
  app.state.snapshot = {counts: {queued: 1}};
  app.updateButtons();
  assert.equal(app.elements.get('process-worker').disabled, false);
  app.state.snapshot.counts.queued = 0;
  app.updateButtons();
  assert.equal(app.elements.get('process-worker').disabled, true);
  app.state.snapshot.counts.queued = 1;
  app.state.busy = true;
  app.updateButtons();
  assert.equal(app.elements.get('process-worker').disabled, true);
});

test('a failed later page is reported instead of presenting a partial audit', async () => {
  let calls = 0;
  const app = dashboard(async () => calls++ === 0
    ? {ok: true, json: async () => ({items: Array(100).fill({})})}
    : {ok: false, status: 503, json: async () => ({detail: 'Unavailable'})});
  await assert.rejects(app.requestAllItems('/attempts'), /HTTP 503/);
});
