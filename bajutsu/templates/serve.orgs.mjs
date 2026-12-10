// serve.orgs.mjs — the admin's Orgs page: create, retire, and re-member a tenant (BE-0375), and
// issue, list, and revoke a tenant's API keys (BE-0509's routes, driven from the page).
//
// A serve.*.mjs section module (BE-0247 ES-module split). Where
// that page manages what a tenant tests, this one manages the tenant itself: which GitHub login,
// GitHub organization, or flat GitHub Team signs in as this org, and which Team its editors belong
// to. All
// four endpoints behind it are admin-only and need a database. The boot read's capability block
// reports both conditions, so the page asks for the roster only where there is one to ask for and
// hides the tab otherwise; a non-list answer from `/api/orgs` stays the fallback for a role that
// changed after boot (issue 1721). The body only defines; the entry module (serve.author.mjs)
// calls initOrgsView() once every section has evaluated.
import {$, esc, postJSON, setStatus, getJSON, unavailableReason, screenSectionsChanged, registerHooks} from './serve.core.mjs';
import {component} from './serve.components.mjs';

// The last list `/api/orgs` returned, so the edit form can prefill from what the server actually
// holds rather than from what the row happens to render.
let orgsCache = [];

// A comma/whitespace-separated field to a clean list, and back. The API takes arrays; a text input
// is what an admin can paste a roster into.
function parseList(raw) {
  return raw.split(/[\s,]+/).map(s => s.trim()).filter(Boolean);
}

function orgRow(o) {
  // The sign-in fallback is listed — an admin admitted by the admin-Team bypass is sitting in it,
  // and hiding that would hide where their own runs and secrets land — but it is not a tenant: the
  // server refuses to create, re-member, or retire it, so offer no control that can only answer 409.
  const disabled = o.reserved;
  const removeTitle = o.reserved
    ? 'the sign-in fallback cannot be retired — an unmatched sign-in keeps resolving to it'
    : 'retire this org — it stops admitting sign-ins; its history is kept';
  const editTitle = o.reserved
    ? 'the sign-in fallback has no membership to edit — giving it one would make it a tenant'
    : 'replace this org\'s members, GitHub organizations, GitHub Teams, and editor Teams';
  return `<li class="prjrow orgrow" data-testid="orgs.row" data-slug="${esc(o.slug)}"${o.reserved ? ' data-reserved="1"' : ''}>
    <span class="prjname" data-testid="orgs.slug">${esc(o.slug)}</span>
    <span class="prjsrc" data-testid="orgs.summary">${o.reserved ? 'sign-in fallback · ' : ''}${o.name && o.name !== o.slug ? esc(o.name) + ' · ' : ''}${o.members.length} member(s) · ${o.githubOrgs.length} GitHub org(s) · ${o.githubTeams.length} Team(s) · ${o.editorTeams.length} editor Team(s)</span>
    ${component('button-default').render('normal', {label: 'API keys', action: 'keys', testid: 'orgs.keys', title: 'issue, list, and revoke the API keys a script uses to act as this org'})}
    ${component('button-default').render('normal', {label: 'Membership', action: 'edit', testid: 'orgs.edit', title: editTitle, disabled: !!o.reserved})}
    ${component('button-danger').render('normal', {label: 'Delete', action: 'remove', testid: 'orgs.remove', title: removeTitle, disabled})}
  </li>`;
}

// The per-org membership form, revealed by the row's Membership button. All four fields are
// replaced as one unit — the same granularity a config edit had — so the form always shows the
// whole roster rather than offering per-entry adds that could interleave.
function membershipForm(o) {
  const field = (id, testid, placeholder, value) =>
    component('text-field').render('normal', {id, testid, placeholder, value});
  return `<div class="gitsrc orgedit" data-testid="orgs.form" data-slug="${esc(o.slug)}">
    <label class="gitsrclbl" for="orgs-members">Membership of "${esc(o.slug)}" — replaces all four fields</label>
    ${field('orgs-members', 'orgs.members', 'member GitHub logins (comma-separated)', o.members.join(', '))}
    ${field('orgs-github-orgs', 'orgs.github-orgs', 'GitHub organizations (comma-separated)', o.githubOrgs.join(', '))}
    ${field('orgs-github-teams', 'orgs.github-teams', 'GitHub Teams that may sign in, e.g. acme-gh/qa (comma-separated)', o.githubTeams.join(', '))}
    ${field('orgs-editor-teams', 'orgs.editor-teams', 'editor Teams, e.g. acme-gh/scenario-maintainers (comma-separated) — their members may sign in too', o.editorTeams.join(', '))}
    ${component('button-default').render('normal', {label: 'Save', action: 'save', testid: 'orgs.save'})}
    ${component('button-default').render('normal', {label: 'Cancel', action: 'cancel', testid: 'orgs.cancel'})}
  </div>`;
}

function renderOrgsView() {
  const host = $('#orgs-host');
  if (!host) return;
  if (!orgsCache.length) {
    host.innerHTML = component('empty-state').render('normal', {testid: 'orgs.empty', text: 'No orgs yet — create one above.'});
    return;
  }
  host.innerHTML = '<ul class="fslist prjlist" data-testid="orgs.list">' + orgsCache.map(orgRow).join('') + '</ul>';
}

function openMembership(slug) {
  const org = orgsCache.find(o => o.slug === slug);
  if (!org) return;
  // One form at a time: its input ids are singletons, so a second open form would make every
  // `saveMembership` read the *first* form's fields and write one org's roster onto another.
  // Re-rendering first closes any open form; it also rebuilds the host, so the row is queried after.
  renderOrgsView();
  const row = $('#orgs-host').querySelector(`.orgrow[data-slug="${CSS.escape(slug)}"]`);
  row.insertAdjacentHTML('afterend', `<li class="prjrow">${membershipForm(org)}</li>`);
  const form = row.nextElementSibling.querySelector('.orgedit');
  form.querySelector('input').focus();  // its Save/Cancel clicks are the panel's delegated listener's
}

// The per-org API-key panel, revealed by the row's API keys button. Unlike the membership form it
// is not a replace-the-whole-value edit: the list is read from the server each time it opens, an
// issue adds one key, and a revoke removes one. Its input ids are singletons for the same reason
// the membership form's are, so `openKeys` closes any open panel first.
function keysPanel(slug) {
  const roles = '<option value="editor" selected>editor — may import runs</option><option value="viewer">viewer — read-only</option>';
  return `<div class="gitsrc orgkeys" data-testid="orgs.keys-panel" data-slug="${esc(slug)}">
    <label class="gitsrclbl" for="orgs-key-name">API keys of "${esc(slug)}" — a script sends one as <code>Authorization: Bearer &lt;key&gt;</code> and acts as this org</label>
    <div class="gitsrcrow">
      ${component('text-field').render('normal', {id: 'orgs-key-name', testid: 'orgs.key-name', placeholder: 'name, e.g. laptop'})}
      ${component('select').render('normal', {id: 'orgs-key-role', testid: 'orgs.key-role', title: 'the role the key acts with; an editor key can import runs', options: roles})}
      ${component('text-field').render('normal', {id: 'orgs-key-days', testid: 'orgs.key-days', placeholder: 'days until it expires (1-365)', value: '90'})}
      ${component('button-default').render('normal', {label: 'Issue', action: 'key-issue', testid: 'orgs.key-issue'})}
      ${component('button-default').render('normal', {label: 'Close', action: 'cancel', testid: 'orgs.keys-close'})}
    </div>
    <div class="gitsrchint">The key is shown <b>once</b>, right after you issue it, and the server stores only a hash, so a lost key cannot be recovered. Issue a new one and revoke the old one to rotate.</div>
    <div class="orgkey-reveal" data-testid="orgs.key-reveal" hidden></div>
    <div class="orgkeys-list" data-testid="orgs.keys-list"><div class="empty">Loading keys…</div></div>
  </div>`;
}

function keyRow(k) {
  const when = iso => iso ? iso.replace('T', ' ').replace(/\.\d+/, '').replace('+00:00', ' UTC') : '';
  return `<li class="prjrow keyrow" data-testid="orgs.key-row" data-key-id="${esc(k.id)}">
    <span class="prjname" data-testid="orgs.key-name-cell">${esc(k.name)}</span>
    <span class="prjsrc" data-testid="orgs.key-summary">${esc(k.role)} · ${esc(k.id)} · issued by ${esc(k.createdBy || 'the shared token')} · expires ${esc(when(k.expiresAt))} · ${k.lastUsedAt ? 'last used ' + esc(when(k.lastUsedAt)) : 'never used'}</span>
    ${component('button-danger').render('normal', {label: 'Revoke', action: 'key-revoke', testid: 'orgs.key-revoke', title: 'revoke this key — its next request answers 401'})}
  </li>`;
}

const keysUrl = slug => '/api/orgs/' + encodeURIComponent(slug) + '/keys';

async function loadKeys(slug) {
  const host = $('#orgs-host').querySelector('.orgkeys-list');
  if (!host) return;
  const err = $('#orgs-error');
  const d = await getJSON(keysUrl(slug), {error: 'could not load the API keys'});
  // A reply that lands after the admin opened another org's panel must not draw into it, nor push
  // its error into the error line, which the re-render leaves standing.
  if (!host.isConnected || host.closest('.orgkeys').dataset.slug !== slug) return;
  if (!d || d.error || !Array.isArray(d.keys)) {
    host.innerHTML = '';
    err.textContent = (d && d.error) || 'could not load the API keys';
    err.hidden = false;
    return;
  }
  host.innerHTML = d.keys.length
    ? '<ul class="fslist prjlist" data-testid="orgs.key-list">' + d.keys.map(keyRow).join('') + '</ul>'
    : component('empty-state').render('normal', {testid: 'orgs.keys-empty', text: 'No API keys yet.'});
}

function openKeys(slug) {
  if (!orgsCache.some(o => o.slug === slug)) return;
  $('#orgs-error').hidden = true;
  renderOrgsView();  // closes any open membership form or key panel before the singleton ids appear
  const row = $('#orgs-host').querySelector(`.orgrow[data-slug="${CSS.escape(slug)}"]`);
  row.insertAdjacentHTML('afterend', `<li class="prjrow">${keysPanel(slug)}</li>`);
  $('#orgs-key-name').focus();
  return loadKeys(slug);
}

// Issue a key and show it where it can be copied. The reply is the only place the secret exists, so
// the reveal stays until the panel closes or another key is issued.
async function issueKey(slug) {
  const err = $('#orgs-error');
  err.hidden = true;
  const reveal = $('#orgs-host').querySelector('.orgkey-reveal');
  const body = {name: $('#orgs-key-name').value.trim(), role: $('#orgs-key-role').value};
  const days = $('#orgs-key-days').value.trim();
  if (days) body.expiresInDays = /^\d+$/.test(days) ? Number(days) : days;
  const d = await postJSON(keysUrl(slug), body, {error: 'request failed'});
  if (d && d.error) { err.textContent = d.error; err.hidden = false; return; }
  // The panel can close while the request is in flight (Close, refresh, another row's button). `reveal`
  // is then a detached node, and the one copy of the secret would vanish while the key stays live on
  // the server, so say which key to revoke instead. The guard sits before any panel lookup, which
  // would return null.
  if (!reveal.isConnected) {
    err.textContent = `issued key ${d.id}, but the panel closed before its secret could be shown — revoke it from the list and issue another`;
    err.hidden = false;
    return;
  }
  $('#orgs-key-name').value = '';
  reveal.innerHTML = `<div class="gitsrchint"><b>Copy this key now — it is not shown again, and refreshing the list clears it.</b> It expires ${esc(d.expiresAt.slice(0, 10))}.</div>
    <div class="gitsrcrow"><code class="prjsrc" data-testid="orgs.key-value">${esc(d.key)}</code>
    ${component('button-default').render('normal', {label: 'Copy', action: 'key-copy', testid: 'orgs.key-copy'})}</div>${d.signingKey ? `
    <div class="gitsrchint">Its signing key, for <code>BAJUTSU_SIGNING_KEY</code> with <code>bajutsu export --sign</code>. It is not shown again either.</div>
    <div class="gitsrcrow"><code class="prjsrc" data-testid="orgs.signing-key-value">${esc(d.signingKey)}</code>
    ${component('button-default').render('normal', {label: 'Copy', action: 'key-copy', testid: 'orgs.signing-key-copy'})}</div>` : ''}`;
  reveal.hidden = false;
  await loadKeys(slug);
}

async function copyKey(btn) {
  const value = btn.closest('.gitsrcrow').querySelector('code').textContent;
  try {
    await navigator.clipboard.writeText(value);
    btn.textContent = 'Copied';
  } catch (e) {
    btn.textContent = 'Select the key and copy it by hand';
  }
}

async function revokeKey(slug, id) {
  if (!window.confirm(`Revoke the API key ${id}? Any script using it gets 401 from its next request.`)) return;
  const err = $('#orgs-error');
  err.hidden = true;
  let d;
  try {
    d = await (await fetch(keysUrl(slug) + '/' + encodeURIComponent(id), {method: 'DELETE'})).json();
  } catch (e) {
    d = {error: 'request failed'};
  }
  if (d && d.error) { err.textContent = d.error; err.hidden = false; }
  await loadKeys(slug);
}

// Fetch the roster — but only where there is one to fetch. The boot read says whether this
// deployment and this caller can administer orgs at all, so a database-less serve is never asked
// and never answers the 400 that used to sit in the console on every load (#1721). Past that gate a
// non-array answer still hides the tab: the flag was read at boot and a role can change under it,
// and the server, not the page, stays the authority on what this caller may see.
async function loadOrgs() {
  const tab = document.querySelector('#view-admin [data-section="orgs"]');
  const blocked = unavailableReason('orgs');
  const list = blocked ? null : await getJSON('/api/orgs', null);
  const allowed = Array.isArray(list);
  orgsCache = allowed ? list : [];
  if (tab) tab.hidden = !allowed;
  screenSectionsChanged();  // an address that asked for Orgs before this answered opens it now
  renderOrgsView();
}

// Create an org. Its membership starts empty, so it admits nobody until the form above is filled —
// stated inline, because "created but nobody can sign in" would otherwise read as a bug.
async function addOrg() {
  const err = $('#orgs-error');
  err.hidden = true;
  const slug = $('#orgs-add-slug').value.trim();
  if (!slug) { err.textContent = 'Enter an org slug.'; err.hidden = false; return; }
  const name = $('#orgs-add-name').value.trim();
  const d = await postJSON('/api/orgs', {slug, name}, {error: 'request failed'});
  if (d && d.error) { err.textContent = d.error; err.hidden = false; return; }
  $('#orgs-add-slug').value = '';
  $('#orgs-add-name').value = '';
  setStatus($('#orgs-add-status'), `created "${slug}" — it admits nobody until you set its membership`, 'ok');
  await loadOrgs();
}

async function saveMembership(slug) {
  const err = $('#orgs-error');
  err.hidden = true;
  const body = {
    members: parseList($('#orgs-members').value),
    githubOrgs: parseList($('#orgs-github-orgs').value),
    githubTeams: parseList($('#orgs-github-teams').value),
    editorTeams: parseList($('#orgs-editor-teams').value),
  };
  const d = await postJSON('/api/orgs/' + encodeURIComponent(slug) + '/membership', body, {error: 'request failed'});
  if (d && d.error) { err.textContent = d.error; err.hidden = false; return; }
  setStatus($('#orgs-add-status'), `updated "${slug}" — it takes effect on each member's next sign-in`, 'ok');
  await loadOrgs();
}

// Retire an org after confirmation. A soft delete: it stops admitting sign-ins, signs out whoever
// is already signed in as it, and leaves the list — but its runs and audit entries stay queryable
// and its slug stays taken. Say all four, since each is a surprise if discovered afterwards.
async function deleteOrg(slug) {
  const err = $('#orgs-error');
  if (!window.confirm(`Delete org "${slug}"? Anyone signed in as it is signed out immediately, and nobody will be able to sign in as it again. Its runs and audit history are kept, and its slug stays reserved — it cannot be re-created under the same name.`)) return;
  err.hidden = true;
  let d;
  try {
    const r = await fetch('/api/orgs/' + encodeURIComponent(slug), {method: 'DELETE'});
    d = await r.json();
  } catch (e) {
    d = {error: 'request failed'};
  }
  if (d && d.error) { err.textContent = d.error; err.hidden = false; }
  await loadOrgs();
}

// One delegated listener on the page's root (BE-0560 unit 3, rule 4): the static controls by id,
// the rendered rows and form by their data-action. Enter in the slug field still creates the org,
// through a delegated keydown on the same root. Called by the entry module's boot after every
// section evaluates.
function initOrgsView() {
  const panel = $('#setpanel-orgs');
  panel.addEventListener('click', e => {
    if (e.target.closest('#orgs-add-submit')) { addOrg(); return; }
    if (e.target.closest('#orgs-refresh')) { loadOrgs(); return; }
    const act = e.target.closest('[data-action]');
    if (!act) return;
    const row = act.closest('.orgrow');
    const form = act.closest('.orgedit');
    const keys = act.closest('.orgkeys');
    const keyRowEl = act.closest('.keyrow');
    if (act.dataset.action === 'edit' && row) openMembership(row.dataset.slug);
    else if (act.dataset.action === 'keys' && row) openKeys(row.dataset.slug);
    else if (act.dataset.action === 'key-issue' && keys) issueKey(keys.dataset.slug);
    else if (act.dataset.action === 'key-copy' && keys) copyKey(act);
    else if (act.dataset.action === 'key-revoke' && keys && keyRowEl) revokeKey(keys.dataset.slug, keyRowEl.dataset.keyId);
    else if (act.dataset.action === 'remove' && row) deleteOrg(row.dataset.slug);
    else if (act.dataset.action === 'save' && form) saveMembership(form.dataset.slug);
    else if (act.dataset.action === 'cancel') renderOrgsView();
  });
  panel.addEventListener('keydown', e => { if (e.key === 'Enter' && e.target.id === 'orgs-add-slug') addOrg();
    else if (e.key === 'Enter' && e.target.id === 'orgs-key-name') { const k = e.target.closest('.orgkeys'); if (k) issueKey(k.dataset.slug); }
  });
}

registerHooks({loadOrgs});

export {loadOrgs, initOrgsView};
