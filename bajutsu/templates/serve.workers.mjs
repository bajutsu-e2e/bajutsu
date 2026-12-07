// serve.workers.mjs — the admin's Workers page: which workers the server knows (BE-0558).
//
// A serve.*.mjs section module (BE-0247 ES-module split). The list is admin-only and needs a queue;
// the boot read's capability block reports both, so the entry shows only where the list would
// answer. The page fetches when it opens and on refresh, never on a timer, and says when it did, so
// a frozen age never reads as live. The body only defines; the entry module (serve.author.mjs)
// calls initWorkersView() once every section has evaluated.
import {$, esc, getJSON, unavailableReason, screenSectionsChanged, openSheet, closeSheet, registerHooks} from './serve.core.mjs';
import {parseCapabilities} from './serve.pure.mjs';
import {component} from './serve.components.mjs';

// Which fetch is the latest, so a slow earlier answer never overwrites a newer one.
let workersFetch = 0;
// The last list drawn, which the detail panel reads, and the worker it shows.
let workersCache = [];
let detailWorker = null;

// The axes the detail panel names and explains. An axis missing here still shows, under "Other", so
// a new routing axis needs no change on either side.
const SECTIONS = [
  {title: 'Runs on', axes: [
    ['platform', 'Platforms'],
    ['route', 'Routes', 'The ways this worker drives a target.'],
    ['kind', 'Device kinds'],
    ['device', 'Connected devices', 'Real devices plugged into the machine.'],
    ['', 'Device families', 'Simulator and device families it can offer.'],
    ['environment', 'Environment'],
  ]},
  {title: 'Machine', axes: [
    ['host', 'Host OS'],
    ['machine', 'Machine id'],
  ]},
  {title: 'Execution', axes: [
    ['build', 'Can build', 'Platforms whose app it can build from the target’s build setting.'],
    ['runner', 'Test runner', 'resolve: it finds the XCUITest runner for a real iOS device itself.'],
    ['job', 'Job types'],
    ['command-execution', 'Shell commands from', 'Config sources whose command lines it may run.'],
    ['named-execution', 'Named commands from', 'Config sources that may call its named commands.'],
    ['named-command', 'Named commands'],
    ['cap', 'Routing flags'],
  ]},
];

const MATRICES = [
  ['cap', 'Step capabilities', 'What a scenario step may ask for, by route.'],
  ['setting', 'Target settings', 'What a target may configure, by route.'],
];

const chips = values => values.map(v => `<span class="wchip">${esc(v)}</span>`).join('');
const platformPills = values => values.map(v => `<span class="wplat" data-platform="${esc(v)}">${esc(v)}</span>`).join('');

// The id and every token come from the worker's own lease body, so each one is escaped.
function workerRow(w) {
  const caps = parseCapabilities(w.capabilities);
  const axis = new Map(caps.axes);
  const devices = [...(axis.get('kind') || []), ...(axis.get('device') || [])];
  const jobs = w.leasedJobs.length ? w.leasedJobs.map(id => `<span class="wchip">${esc(id)}</span>`).join('') : '<span class="muted">idle</span>';
  return `<tr data-testid="workers.row" data-worker="${esc(w.id)}">
    <td data-testid="workers.id"><b>${esc(w.id)}</b><div class="muted">${esc((axis.get('host') || []).join(', '))}</div></td>
    <td data-testid="workers.capabilities"><div class="wchips">${platformPills(axis.get('platform') || [])}</div><div class="muted">${esc(devices.join(' · '))}</div></td>
    <td data-testid="workers.jobs"><div class="wchips">${jobs}</div></td>
    <td data-testid="workers.last-seen">${Math.round(w.lastSeenSecondsAgo)} s ago</td>
    <td>${component('link-button').render('normal', {label: 'Details', action: 'detail', testid: 'workers.details'})}</td>
  </tr>`;
}

function axisList(entries) {
  return `<dl class="waxes">${entries.map(([label, values, note]) =>
    `<dt>${esc(label)}</dt><dd><div class="wchips">${chips(values)}</div>${note ? `<div class="muted">${esc(note)}</div>` : ''}</dd>`
  ).join('')}</dl>`;
}

// One row per name and one column per route, so a gap between two routes reads at a glance. Names
// sharing a prefix before a dot (`deviceControl.push`) sit under one heading.
function capabilityMatrix({routes, rows}) {
  const groups = new Map([['', []]]);
  for (const row of rows) {
    const dot = row.name.indexOf('.');
    const head = dot < 0 ? '' : row.name.slice(0, dot);
    if (!groups.has(head)) groups.set(head, []);
    groups.get(head).push({...row, label: dot < 0 ? row.name : row.name.slice(dot + 1)});
  }
  const body = [...groups].map(([head, members]) =>
    (head ? `<tr class="wgroup"><th colspan="${routes.length + 1}">${esc(head)}</th></tr>` : '')
    + members.map(r => `<tr><td${head ? ' class="wsub"' : ''}>${esc(r.label)}</td>${routes.map(route => r.routes.includes(route)
      ? '<td class="wyes" aria-label="yes">✓</td>'
      : '<td class="wno" aria-label="no">–</td>').join('')}</tr>`).join('')
  ).join('');
  const head = `<th>Name</th>${routes.map(route => `<th class="wroute">${esc(route)}<div class="muted">${rows.filter(r => r.routes.includes(route)).length}</div></th>`).join('')}`;
  return `<table class="bj-table wmatrix"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table>`;
}

function workerDetail(w) {
  const caps = parseCapabilities(w.capabilities);
  const axis = new Map(caps.axes);
  if (caps.bare.length) axis.set('', caps.bare);
  const known = new Set();
  const section = (title, body) => `<section><h3>${esc(title)}</h3>${body}</section>`;
  let html = `<p class="muted">Last seen ${Math.round(w.lastSeenSecondsAgo)} s ago · ${w.leasedJobs.length ? `holds ${esc(w.leasedJobs.join(', '))}` : 'idle'}</p>`;
  for (const {title, axes} of SECTIONS) {
    const entries = axes.filter(([key]) => axis.has(key)).map(([key, label, note]) => { known.add(key); return [label, axis.get(key), note]; });
    if (entries.length) html += section(title, axisList(entries));
  }
  for (const [key, title, note] of MATRICES) {
    if (caps[key].rows.length) html += section(title, `<p class="muted">${esc(note)}</p>${capabilityMatrix(caps[key])}`);
  }
  const other = [...axis].filter(([key]) => !known.has(key));
  if (other.length) html += section('Other', axisList(other));
  return html + `<details><summary>All ${w.capabilities.length} tokens</summary><pre class="wraw">${esc(w.capabilities.join('\n'))}</pre></details>`;
}

function openWorker(id) {
  const worker = workersCache.find(w => w.id === id);
  if (!worker) return;
  detailWorker = id;
  $('#workerdetail').innerHTML = workerDetail(worker);
  openSheet('worker', id);
}

// An open panel follows a refresh: redrawn while its worker is still live, closed once it is gone.
function syncDetail() {
  const sheet = $('#sheet');
  if (sheet.hidden || sheet.dataset.panel !== 'worker') return;
  const worker = workersCache.find(w => w.id === detailWorker);
  if (worker) $('#workerdetail').innerHTML = workerDetail(worker);
  else closeSheet();
}

function renderWorkers(data) {
  const host = $('#workers-host');
  if (!Array.isArray(data.workers)) {
    host.innerHTML = component('empty-state').render('normal', {testid: 'workers.error', text: data.error});
    return;
  }
  if (!data.workers.length) {
    host.innerHTML = component('empty-state').render('normal', {testid: 'workers.empty', text: `No worker polled within the lease timeout (${data.leaseTimeoutSeconds} s). Queued jobs wait until a worker starts.`});
    return;
  }
  const head = ['<th>Worker</th>', '<th>Runs on</th>', '<th>Jobs</th>', '<th>Last seen</th>', '<th></th>'];
  host.innerHTML = component('table').render('normal', {cls: 'wtable', testid: 'workers.table', head, rows: data.workers.map(workerRow)});
}

async function loadWorkers() {
  if (unavailableReason('workers')) return;
  const mine = ++workersFetch;
  // The server's own reason where it gives one: a refused role or a missing queue is not retryable.
  const data = await getJSON('/api/workers', {error: 'Couldn’t load the workers. Refresh to retry.'});
  if (mine !== workersFetch) return;
  const ok = Array.isArray(data.workers);
  $('#workers-fetched').textContent = ok ? `Fetched at ${new Date().toLocaleTimeString()}` : '';
  workersCache = ok ? data.workers : [];
  renderWorkers(data);
  syncDetail();
}

// Show the entry only where the list is available; an address that asked for Workers before the
// boot read answered opens it now.
function applyWorkersCapability() {
  const tab = document.querySelector('#view-admin [data-section="workers"]');
  if (tab) tab.hidden = !!unavailableReason('workers');
  screenSectionsChanged();
}

// Called by the entry module's boot after every section evaluates.
function initWorkersView() {
  $('#setpanel-workers').addEventListener('click', e => {
    if (e.target.closest('#workers-refresh')) { loadWorkers(); return; }
    const row = e.target.closest('tr[data-worker]');
    if (row) openWorker(row.dataset.worker);
  });
}

registerHooks({loadWorkers, applyWorkersCapability});

export {loadWorkers, initWorkersView};
