// serve.account.mjs — the Account screen: who this session is, the org it acts as, and its role (BE-0571).
//
// A serve.*.mjs section module (BE-0247 ES-module split). Read-only rows from GET /api/account, plus
// the Sign out button, which ends the session server-side and then reloads so the sign-in screen
// takes over. The body only defines; the entry module (serve.author.mjs) calls initAccountView()
// once every section has evaluated.
import {$, esc, getJSON, postJSON, registerHooks} from './serve.core.mjs';

// Why a login name may be missing, said in the page rather than left as a blank row.
const KIND_NOTE = {
  'shared-token': 'This session signed in with the shared token, so no per-user login applies.',
  local: 'This server runs without authentication, so there is no login to show.',
};

// What the Role row says. A null role means the request gate reads none for this session, which is
// not the same as having no permissions.
const roleText = a => (a.roleGated ? a.role : 'No role limits this session');

const row = (label, value, testid) => `<div class="srvrow"><span class="srvkey">${esc(label)}</span><span class="srvval" data-testid="${testid}">${esc(value)}</span></div>`;

function renderAccount(a) {
  const note = KIND_NOTE[a.kind];
  $('#account-rows').innerHTML = row('Login', a.actor || '—', 'account.login') + row('Org', a.org, 'account.org') + row('Role', roleText(a), 'account.role');
  $('#account-note').hidden = !note;
  $('#account-note').textContent = note || '';
  // A local serve has no session cookie to end, so the button would have nothing to do.
  $('#account-signout').hidden = a.kind === 'local';
}

async function loadAccount() {
  const a = await getJSON('/api/account', {error: 'Couldn’t load the account. Refresh to retry.'});
  if (a && a.kind) {
    renderAccount(a);
    // Personal keys belong to a signed-in user row, which only a GitHub session on a database has.
    const keys = $('#account-keys');
    keys.hidden = !(a.kind === 'github' && a.roleGated);
    if (!keys.hidden) await loadKeys();
  }
}

// --- Personal API keys (/api/account/keys): the caller's own, issued for the org the header selects.
const when = iso => iso ? iso.replace('T', ' ').replace(/\.\d+/, '').replace('+00:00', ' UTC') : '';

function keyError(msg) {
  const el = $('#account-key-error');
  el.textContent = msg || '';
  el.hidden = !msg;
}

function keyRow(k) {
  return `<div class="srvrow keyrow" data-testid="account.key-row" data-key-id="${esc(k.id)}">
    <span class="srvkey" data-testid="account.key-name-cell">${esc(k.name)}</span>
    <span class="srvval" data-testid="account.key-summary">${esc(k.role)} in ${esc(k.org)} · ${esc(k.id)} · expires ${esc(when(k.expiresAt))} · ${k.lastUsedAt ? 'last used ' + esc(when(k.lastUsedAt)) : 'never used'}</span>
    <button class="cfgbtn" type="button" data-action="key-revoke" data-testid="account.key-revoke" title="revoke this key — its next request answers 401">Revoke</button>
  </div>`;
}

async function loadKeys() {
  const d = await getJSON('/api/account/keys', {error: 'Couldn’t load your API keys.'});
  if (!d || d.error || !Array.isArray(d.keys)) { keyError((d && d.error) || 'Couldn’t load your API keys.'); return; }
  $('#account-key-list').innerHTML = d.keys.length ? d.keys.map(keyRow).join('') : '<div class="fshint" data-testid="account.keys-empty">No API keys yet.</div>';
}

// The reply is the only place the secret exists, so it stays until another key is issued.
async function issueKey() {
  keyError('');
  const body = {name: $('#account-key-name').value.trim(), role: $('#account-key-role').value};
  const days = $('#account-key-days').value.trim();
  if (days) body.expiresInDays = /^\d+$/.test(days) ? Number(days) : days;
  const d = await postJSON('/api/account/keys', body, {error: 'request failed'});
  if (d && d.error) { keyError(d.error); return; }
  $('#account-key-name').value = '';
  const reveal = $('#account-key-reveal');
  reveal.innerHTML = `<div class="fshint"><b>Copy this key now — it is not shown again.</b> It expires ${esc(d.expiresAt.slice(0, 10))}.</div>
    <div class="gitsrcrow"><code class="srvval" data-testid="account.key-value">${esc(d.key)}</code>
    <button class="cfgbtn" type="button" data-action="key-copy" data-testid="account.key-copy">Copy</button></div>${d.signingKey ? `
    <div class="fshint">Its signing key, for <code>BAJUTSU_SIGNING_KEY</code> with <code>bajutsu export --sign</code>. It is not shown again either.</div>
    <div class="gitsrcrow"><code class="srvval" data-testid="account.signing-key-value">${esc(d.signingKey)}</code>
    <button class="cfgbtn" type="button" data-action="key-copy" data-testid="account.signing-key-copy">Copy</button></div>` : ''}`;
  reveal.hidden = false;
  await loadKeys();
}

async function copyKey(btn) {
  try {
    await navigator.clipboard.writeText(btn.closest('.gitsrcrow').querySelector('code').textContent);
    btn.textContent = 'Copied';
  } catch (e) {
    btn.textContent = 'Select the key and copy it by hand';
  }
}

async function revokeKey(id) {
  if (!window.confirm(`Revoke the API key ${id}? Any script using it gets 401 from its next request.`)) return;
  keyError('');
  let d;
  try {
    d = await (await fetch('/api/account/keys/' + encodeURIComponent(id), {method: 'DELETE'})).json();
  } catch (e) {
    d = {error: 'request failed'};
  }
  if (d && d.error) keyError(d.error);
  await loadKeys();
}

async function signOut() {
  const btn = $('#account-signout');
  btn.disabled = true;
  let r = null;
  try { r = await fetch('/api/logout', {method: 'POST'}); } catch (e) { /* offline: reported below */ }
  // Reload either way: a 401 means the session is already gone, which is what was asked for.
  if (r && (r.ok || r.status === 401)) {
    try { sessionStorage.setItem('bj-signed-out', '1'); } catch (e) { /* storage blocked: the reload may sign back in */ }
    location.assign('/');
    return;
  }
  btn.disabled = false;
  alert('Couldn’t sign out. Try again.');
}

function initAccountView() {
  $('#account-signout').addEventListener('click', signOut);
  $('#account-key-issue').addEventListener('click', issueKey);
  $('#account-keys').addEventListener('click', e => {
    const act = e.target.closest('[data-action]');
    if (!act) return;
    if (act.dataset.action === 'key-copy') copyKey(act);
    else if (act.dataset.action === 'key-revoke') revokeKey(act.closest('.keyrow').dataset.keyId);
  });
}

registerHooks({loadAccount});

export {loadAccount, initAccountView};
