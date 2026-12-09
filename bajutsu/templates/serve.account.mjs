// serve.account.mjs — the Account screen: who this session is, the org it acts as, and its role (BE-0571).
//
// A serve.*.mjs section module (BE-0247 ES-module split). Read-only rows from GET /api/account, plus
// the Sign out button, which ends the session server-side and then reloads so the sign-in screen
// takes over. The body only defines; the entry module (serve.author.mjs) calls initAccountView()
// once every section has evaluated.
import {$, esc, getJSON, registerHooks} from './serve.core.mjs';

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
  if (a && a.kind) renderAccount(a);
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
}

registerHooks({loadAccount});

export {loadAccount, initAccountView};
