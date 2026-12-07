// serve.workers.mjs — the admin's Workers page: which workers the server knows (BE-0558).
//
// A serve.*.mjs section module (BE-0247 ES-module split). The list is admin-only and needs a queue;
// the boot read's capability block reports both, so the entry shows only where the list would
// answer. The page fetches when it opens and on refresh, never on a timer, and says when it did, so
// a frozen age never reads as live. The body only defines; the entry module (serve.author.mjs)
// calls initWorkersView() once every section has evaluated.
import {$, esc, getJSON, unavailableReason, screenSectionsChanged, registerHooks} from './serve.core.mjs';
import {component} from './serve.components.mjs';

// Which fetch is the latest, so a slow earlier answer never overwrites a newer one.
let workersFetch = 0;

// Group tokens by the text before the first colon, in first-seen order. Done here rather than by the
// server, so a new routing axis shows up without a server change.
function groupTokens(tokens) {
  const groups = new Map();
  for (const token of tokens) {
    const colon = token.indexOf(':');
    const axis = colon < 0 ? '' : token.slice(0, colon);
    if (!groups.has(axis)) groups.set(axis, []);
    groups.get(axis).push(colon < 0 ? token : token.slice(colon + 1));
  }
  return groups;
}

// A worker advertises a token per step and setting it can serve, often over a hundred, so a large
// axis starts folded to keep the short ones (platform, device) in view.
const FOLD_ABOVE = 8;

function capabilityGroup([axis, values]) {
  const tokens = values.map(v => `<span class="wcap">${esc(v)}</span>`).join('');
  const label = axis ? `<span class="wcapaxis">${esc(axis)}</span>` : '';
  if (values.length <= FOLD_ABOVE) return `<div class="wcapgroup">${label}${tokens}</div>`;
  return `<details><summary>${label} ${values.length} tokens</summary><div class="wcapgroup">${tokens}</div></details>`;
}

// The id and every token come from the worker's own lease body, so each one is escaped.
function workerRow(w) {
  const caps = [...groupTokens(w.capabilities)].map(capabilityGroup).join('');
  const jobs = w.leasedJobs.length ? w.leasedJobs.map(esc).join(', ') : 'idle';
  return `<tr data-testid="workers.row" data-worker="${esc(w.id)}">
    <td data-testid="workers.id">${esc(w.id)}</td>
    <td data-testid="workers.capabilities">${caps}</td>
    <td data-testid="workers.last-seen">${Math.round(w.lastSeenSecondsAgo)} s ago</td>
    <td data-testid="workers.jobs">${jobs}</td>
  </tr>`;
}

function renderWorkers(data) {
  const host = $('#workers-host');
  if (!data) {
    host.innerHTML = component('empty-state').render('normal', {testid: 'workers.error', text: 'Couldn’t load the workers. Refresh to retry.'});
    return;
  }
  if (!data.workers.length) {
    host.innerHTML = component('empty-state').render('normal', {testid: 'workers.empty', text: `No worker polled within the lease timeout (${data.leaseTimeoutSeconds} s). Queued jobs wait until a worker starts.`});
    return;
  }
  const head = ['<th>Worker</th>', '<th>Capabilities</th>', '<th>Last seen</th>', '<th>Jobs</th>'];
  host.innerHTML = component('table').render('normal', {cls: 'wtable', testid: 'workers.table', head, rows: data.workers.map(workerRow)});
}

async function loadWorkers() {
  if (unavailableReason('workers')) return;
  const mine = ++workersFetch;
  const data = await getJSON('/api/workers', null);
  if (mine !== workersFetch) return;
  const ok = !!data && Array.isArray(data.workers);
  $('#workers-fetched').textContent = ok ? `Fetched at ${new Date().toLocaleTimeString()}` : '';
  renderWorkers(ok ? data : null);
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
    if (e.target.closest('#workers-refresh')) loadWorkers();
  });
}

registerHooks({loadWorkers, applyWorkersCapability});

export {loadWorkers, initWorkersView};
