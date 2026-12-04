// serve.core.mjs — shared helpers, cross-panel state, config, and Settings for the serve Web UI.
//
// One of the serve.*.mjs section files, now native ES modules (BE-0247, converting BE-0202's split):
// each file `export`s its public surface and `import`s what it needs, so a file's dependencies are
// declared in the file itself rather than implied by a load order handler.py used to maintain. This
// file holds the shared primitives (`$`, setBusy, streamJob, startJob, …) the panels import, plus the
// cross-panel mutable state (`state`). The forward references below (the section functions showView /
// loadSims / loadShared reach into) are real imports; core and the sections form an import cycle,
// which is safe because every cross-module binding is used at call time, never at module-evaluation
// time. serve.author.mjs is the entry module the page loads.
import {loadStats, loadFlaky, loadUsage, coverageInit, showInfo, replayAudit, onSimChange, loadTrash, seedComposeFromCurrent} from './serve.panels.mjs';
import {loadMetrics} from './serve.metrics.mjs';
import {syncFanOutForm} from './serve.runset.mjs';
import {loadOrgs} from './serve.orgs.mjs';
import {loadEvidence, syncShareAddress, syncReviewAccess} from './serve.evidence.mjs';
import {loadDesign} from './serve.design.mjs';
import {parseScreenQuery, screenQuery, shareUrl, stashReturnQuery} from './serve.share.mjs';
import {onCrawlSimChange} from './serve.crawl.mjs';
import {applyCaptureCapability, authorInit, authorRefresh, syncPlatform, replayCodegen} from './serve.author.mjs';

// ---- login: a request 401s when the server requires auth. If GitHub OAuth is configured, send the
// browser through it; otherwise prompt for the shared token, POST /api/login (which sets an HttpOnly
// session cookie), then reload. No-op on an open server (BE-0051 token; BE-0015 7b-2 OAuth). ----
const _bjFetch=window.fetch.bind(window);
let _bjLoginShown=false;
window.fetch=async(...a)=>{
  const r=await _bjFetch(...a);
  if(r.status===401 && !String(a[0]).includes('/api/login')) _bjLogin();
  return r;
};
async function _bjLogin(){
  if(_bjLoginShown)return; _bjLoginShown=true;
  // When OAuth is configured, /api/oauth/login 302s to GitHub; detect that (without following it)
  // and navigate there. A non-redirect (404) means OAuth is off — fall back to the token prompt.
  try{
    const probe=await _bjFetch('/api/oauth/login',{redirect:'manual'});
    if(probe.type==='opaqueredirect'||probe.status===302){
      stashReturnQuery(()=>sessionStorage,location.search);  // the callback lands on `/` (BE-0544)
      window.location='/api/oauth/login';return;
    }
  }catch(e){}
  const t=prompt('This bajutsu server requires a token:');
  if(!t){_bjLoginShown=false;return;}
  _bjFetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})})
    .then(r=>{if(r.ok){location.reload()}else{_bjLoginShown=false;alert('invalid token')}})
    .catch(()=>{_bjLoginShown=false});
}

const $=s=>document.querySelector(s);
// Cross-panel mutable state. A plain `export let` gives importers a read-only live binding, so state
// that another module *reassigns* (panels drives the record/replay jobs; author's tiler sets the
// Run-result show/hide hooks) can't live in one — it lives on this object instead, whose properties
// any importer mutates. State only this module ever writes (scnFiles, aiAvailable) stays an
// `export let` below, read cross-module through the live binding.
export const state={
  poll:null,recPoll:null,selectedRun:null,recPath:null,
  recJobId:null,runJobId:null,triageJobId:null,
  recRunPoll:null,recRunJobId:null,  // running the just-authored scenario from the Record tab
  recReportShow:null,recReportHide:null,  // set by the tiler: add/remove the Run-result pane
};
export let scnFiles=[];
let targets=[],sims=[];
// Whether Claude is reachable (from /api/provider). Gates the opt-in AI toggle on triage the same
// way it gates record/crawl; heuristic triage never needs it. Kept in sync by refreshAiAvailability.
export let aiAvailable=false;
// Toggle a run/stop button pair between idle and running (amber + spinner via the .running class).
function setBusy(btn,stop,on,busyLabel){
  btn.classList.toggle('running',on);btn.disabled=on||!!btn.dataset.legBlocked;btn.textContent=on?busyLabel:btn.dataset.idle;
  stop.hidden=!on;stop.disabled=false;stop.textContent='Stop';
}
// Ask the server to abort a running job; the live stream then sees it finish and resets the UI.
async function cancelJob(id,stop){
  if(!id)return;stop.disabled=true;stop.textContent='Stopping…';
  try{await fetch('/api/jobs/'+id+'/cancel',{method:'POST'})}catch(e){}
}
// Live-stream a job's log over SSE (BE-0015): a `log` event per line, then one `done` event with
// the job's final view. Returns the EventSource so a restart can close it. Replaces 1s polling.
// onNotice receives a queued job's no-worker notice (BE-0449): its text while no worker can take
// the job, then null once one does. onArtifact receives a live artifact snapshot the job's worker
// posted ({name, data}, or {name, truncated} once the job's live budget is spent) — crawl's
// growing screen map (BE-0449 unit 8).
function streamJob(id,onLog,onDone,onHuman,onNotice,onArtifact){
  const es=new EventSource('/api/jobs/'+id+'/events');
  es.addEventListener('log',e=>onLog(e.data));
  es.addEventListener('notice',e=>{if(onNotice)onNotice(JSON.parse(e.data).notice)});
  es.addEventListener('artifact',e=>{if(onArtifact)onArtifact(JSON.parse(e.data))});
  // A "needs human" turn (BE-0179): the paused record's serialized request. Only record wires
  // onHuman; run/crawl never emit it.
  es.addEventListener('human-request',e=>{if(onHuman)onHuman(JSON.parse(e.data))});
  es.addEventListener('done',e=>{es.close();onDone(JSON.parse(e.data))});
  return es;
}
function appendLine(el,line){el.textContent+=(el.textContent?'\n':'')+line;el.scrollTop=el.scrollHeight}
function esc(s){return (s||'').replace(/[&<>"]/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]))}
function setStatus(el,t,c){el.textContent=t;el.className='status '+c}
// The failure value a caller passes as its `fallback` when it must tell "the request failed" apart
// from "the result was legitimately empty" (#1716). Frozen and compared by identity, so no server
// payload can ever be mistaken for one.
const FETCH_ERROR=Object.freeze({fetchError:true});
function isFetchError(v){return v===FETCH_ERROR}
// The failure value for `fallback`. An `{error:'…'}` fallback marks a call site that renders
// `d.error`, so a failing response carrying its own message hands that message through — the server's
// specific reason beats a generic stand-in. Every other shape (an empty list, null, FETCH_ERROR)
// passes straight back, so an error body can never reach a caller as data.
function failedJSON(fallback,body){
  return fallback&&typeof fallback.error==='string'&&body&&typeof body.error==='string'&&body.error
    ?{...fallback,error:body.error}
    :fallback;
}
// Fetch JSON, resolving to `fallback` on any failure — a network error, a non-2xx response, or an
// unparseable body. Every panel degrades this way, so the try/catch lives here once instead of at
// each call site. `res.ok` is part of that: a non-2xx body is the server's error payload, never data
// (`handler._json` answers every 4xx/5xx with a parseable `{error}`), so returning it would hand a
// list-expecting picker an object to `.map` over — a TypeError — or read as a legitimately empty
// result (#1716). A call site that must show an explicit "failed to load" state passes FETCH_ERROR.
async function getJSON(url,fallback){
  let res,data;
  try{res=await fetch(url);data=await res.json()}catch(e){return failedJSON(fallback,null)}
  return res.ok?data:failedJSON(fallback,data);
}
// No `res.ok` check here, unlike getJSON: a write's non-2xx body is exactly what its callers render
// — `purgeRun`'s 403 becomes "Only an admin can permanently delete a run", a rebind's 4xx becomes
// the alert text — so discarding it would replace every specific reason with a generic one.
async function postJSON(url,body,fallback){
  try{return await (await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})).json()}
  catch(e){return fallback}
}

// ---- run deletion (BE-0239): the soft-delete / restore / purge API, shared by the run and crawl
// history lists and the Trash view. Cookie-session auth only (no CSRF token; the server enforces the
// unconditional Origin + Host check on every POST/DELETE). All resolve to a JSON body — an {ok:true}
// or an {error} the caller surfaces. ----
// The retention window (days) the /api/config boot read reports, so a delete confirm and the Trash
// header can state how long a trashed run stays restorable. null until loadConfig runs; <=0 means
// retention is disabled (trash kept until a manual purge).
export let retentionDays=null;
// What this deployment can serve this caller, from the same boot read (#1721): {name:{available,
// reason}}. The UI gates its own surface on it instead of offering a mode whose every call 404s or
// probing an endpoint that can only answer 400. Empty until loadConfig runs.
let capabilities={};
// The reason *name* is unavailable here, or null when it is available. Unknown to the server reads
// as available, so a capability this build gates on but an older server never named keeps the
// surface it had rather than losing it to a missing key.
function unavailableReason(name){
  const c=capabilities[name];
  return c&&c.available===false?(c.reason||'this deployment does not offer it'):null;
}
// A human phrase for the trash window, used in confirms and the Trash header.
function trashWindowNote(){
  if(retentionDays===null)return 'restorable from the Trash view';
  return retentionDays>0
    ?`restorable from the Trash view for ${retentionDays} day${retentionDays===1?'':'s'}`
    :'restorable from the Trash view until it is permanently deleted';
}
async function reqJSON(url,method){
  try{return await (await fetch(url,{method})).json()}
  catch(e){return {error:'request failed'}}
}
// Soft-delete, restore, and purge all key on the run id alone (`delete_run` is org-scoped by id and
// type-agnostic), so — like the bulk-delete route — one /api/runs route serves both regular and
// crawl runs, and the three actions stay symmetric.
function softDeleteRun(id){return reqJSON('/api/runs/'+encodeURIComponent(id),'DELETE')}
function restoreRun(id){return postJSON('/api/runs/'+encodeURIComponent(id)+'/restore',{},{error:'request failed'})}
function purgeRun(id){return reqJSON('/api/runs/'+encodeURIComponent(id)+'?purge=true','DELETE')}
function bulkDeleteRuns(ids){return postJSON('/api/runs/bulk-delete',{ids},{error:'request failed'})}
// Confirm + soft-delete one row, then reload the caller's list. `noun` (e.g. 'run'/'crawl') only
// changes the confirm wording — shared by every history list so that wording and error handling
// (fail loudly via alert, rather than silently dropping the row) live in one place.
async function confirmSoftDelete(id,{noun,reload}){
  if(!window.confirm(`Move ${noun} ${id} to Trash?\n\nIt is ${trashWindowNote()}.`))return;
  const d=await softDeleteRun(id);
  if(d&&d.error)window.alert('Delete failed: '+d.error);
  reload();
}
async function confirmBulkDelete(ids,{noun,reload,selector}){
  if(!window.confirm(`Move ${ids.length} ${noun}${ids.length===1?'':'s'} to Trash?\n\nThey are ${trashWindowNote()}.`))return;
  const d=await bulkDeleteRuns(ids);
  if(d&&d.error)window.alert('Delete failed: '+d.error);
  if(selector)selector.clear();
  reload();
}

// Multi-select over a history list that re-renders on a timer (BE-0239). A history list rewrites its
// rows every few seconds, so the selection can't live in the DOM — it lives in a Set here and is
// re-applied to the freshly-rendered `.rowck` checkboxes on each sync(). Listeners bind once to the
// stable list/bar elements (event delegation), so a re-render never drops them; the caller only
// re-renders rows and then calls sync(). onDelete(ids) fires when the user confirms a bulk delete.
function historySelector({list, allBox, bar, count, delBtn, clearBtn, onDelete}){
  const sel=new Set();
  const boxes=()=>[...list.querySelectorAll('.rowck')];
  const clear=()=>{sel.clear();sync()};
  function sync(){
    const bs=boxes();
    const cur=new Set(bs.map(b=>b.value));
    for(const id of [...sel])if(!cur.has(id))sel.delete(id);  // drop rows that scrolled out of the list
    for(const b of bs)b.checked=sel.has(b.value);
    if(allBox)allBox.checked=bs.length>0&&bs.every(b=>sel.has(b.value));
    if(count)count.textContent=sel.size?`${sel.size} selected`:'';
    if(delBtn)delBtn.disabled=!sel.size;
    if(bar)bar.hidden=bs.length===0;
  }
  list.addEventListener('change',e=>{const b=e.target.closest('.rowck');if(!b)return;if(b.checked)sel.add(b.value);else sel.delete(b.value);sync()});
  if(allBox)allBox.addEventListener('change',()=>{const on=allBox.checked;for(const b of boxes()){b.checked=on;if(on)sel.add(b.value);else sel.delete(b.value)}sync()});
  if(clearBtn)clearBtn.addEventListener('click',clear);
  if(delBtn)delBtn.addEventListener('click',()=>{if(sel.size)onDelete([...sel])});
  return {sync, clear};
}
// The full BE-0239 delete surface for one history list — row-open click, per-row 🗑 delete (with
// confirm), and the bulk-select toolbar — in one call. The evidence library's run and crawl lists
// are otherwise identical here; they differ only in what "open a row" means (`onOpen`) and how
// to reload after a change (`reload`), so unifying this avoids re-wiring the same delegation twice.
//   o: {list, noun, onOpen(li), reload, allBox, bar, count, delBtn, clearBtn}
// Returns the underlying historySelector so the caller can `.sync()` it after each re-render.
function wireHistoryList(o){
  const sel=historySelector({
    list:o.list, allBox:o.allBox, bar:o.bar, count:o.count, delBtn:o.delBtn, clearBtn:o.clearBtn,
    onDelete:ids=>confirmBulkDelete(ids,{noun:o.noun,reload:o.reload,selector:sel}),
  });
  o.list.addEventListener('click',e=>{
    if(e.target.closest('.rowck'))return;
    const li=e.target.closest('li[data-id]');if(!li)return;
    if(e.target.closest('.rowdel')){confirmSoftDelete(li.dataset.id,{noun:o.noun,reload:o.reload});return}
    o.onOpen(li);
    o.list.querySelectorAll('li').forEach(x=>x.classList.remove('sel'));li.classList.add('sel');
  });
  return sel;
}
// Shared skeleton for the run / record / crawl "start" buttons (BE-0202): close any live stream,
// flip the button busy, POST the request, and on a clean {jobId} hand the stream to streamJob. The
// per-panel pane clearing stays at each call site (done before calling this — it varies by panel).
// On any failure — a network drop, a non-JSON body, an {error} response, or a missing jobId — it
// resets the button, reports via setStatus, and returns null (failing loudly rather than leaving the
// button stuck spinning, since it now fronts all three start buttons). On success it runs
// onStart(data) (so the caller can stash its jobId/runId/path) and returns the EventSource for the
// caller to hold for a later restart/cancel.
//   o: {prev, btn, stop, busyLabel, status, url, body, onStart, onLog, onDone, onHuman, onArtifact}
async function startJob(o){
  if(o.prev)o.prev.close();
  setBusy(o.btn,o.stop,true,o.busyLabel);
  setStatus(o.status,'','run');
  const fail=msg=>{setStatus(o.status,msg,'ng');setBusy(o.btn,o.stop,false);return null;};
  let data;
  try{
    const r=await fetch(o.url,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(o.body)});
    data=await r.json();
  }catch(e){return fail('request failed');}  // network drop or non-JSON body
  if(data.error)return fail(data.error);
  if(!data.jobId)return fail('no job started');  // a non-2xx without an {error} field still can't stream
  if(o.onStart)o.onStart(data);
  return streamJob(data.jobId,o.onLog,o.onDone,o.onHuman,n=>setStatus(o.status,n||'',n?'ng':'run'),o.onArtifact);
}

// ---- determinism audit badge (BE-0145): shared by the Author editor and the Replay views ----
// The audit returns one report per scenario in a file; the badge shows the file's worst grade and
// its overall id-based selector ratio. Read-only and AI-free — it never gates a run.
const GRADE_CLASS={Stable:'stable',Moderate:'moderate',Fragile:'fragile'};
const GRADE_RANK={Stable:0,Moderate:1,Fragile:2};
function gradeSummary(reports){
  const grade=reports.reduce((w,r)=>GRADE_RANK[r.grade]>GRADE_RANK[w]?r.grade:w,'Stable');
  const sel=reports.reduce((a,r)=>a+r.selectors,0);
  const stable=reports.reduce((a,r)=>a+r.stable,0);
  return {grade,text:grade+(sel?' · '+stable+'/'+sel+' id-based':'')};
}
function renderGradeBadge(el,reports){
  if(!reports||!reports.length){el.hidden=true;return;}
  const {grade,text}=gradeSummary(reports);
  el.hidden=false;el.textContent=text;el.className='grade-badge '+GRADE_CLASS[grade];
}

// ---- doctor readiness (BE-0148): shells out to the same checks the CLI `doctor` runs ----
// Two halves from POST /api/doctor: the runnability checks (each required tool present? a
// Simulator booted?) and the current screen's convention score (Ready/Partial/Blocked with the
// per-id gaps). Read-only and AI-free — it never gates a run. Shared by the Record and Replay
// panels; a sequence guard drops a stale response so a slow check can't overwrite a newer one.
const DR_GRADE_CLASS={Ready:'ready',Partial:'partial',Blocked:'blocked'};
function renderDoctorChecks(box,checks){
  box.innerHTML=(checks||[]).map(c=>
    `<div class="dr-check-line ${c.ok?'ok':'ng'}">${c.ok?'✓':'✗'} ${esc(c.name)}: ${esc(c.detail)}</div>`).join('');
}
function renderDoctorScore(el,score){
  if(!score){el.hidden=true;return;}
  el.hidden=false;
  el.textContent=score.grade+' · '+Math.round(score.idCoverage*100)+'% id coverage';
  el.className='grade-badge '+(DR_GRADE_CLASS[score.grade]||'');
}
// The score's "what to fix" list: unnamed controls, off-namespace ids, and duplicate ids.
function doctorFindings(score){
  const out=[];
  if(score.noActionable)out.push('no actionable elements — is the app on the expected screen and loaded?');
  (score.missingId||[]).forEach(m=>out.push('missing id: '+(m.label||'(no label)')+' ['+(m.traits||[]).join(', ')+']'));
  (score.offNamespace||[]).forEach(i=>out.push('off-namespace id: '+i));
  (score.duplicates||[]).forEach(i=>out.push('duplicate id: '+i));
  return out;
}
function wireDoctor(ids,getTarget){
  const btn=$(ids.btn);
  if(!btn)return;
  const status=$(ids.status),badge=$(ids.badge),checks=$(ids.checks),findings=$(ids.findings);
  let seq=0;
  btn.addEventListener('click',async()=>{
    const target=getTarget();
    if(!target){setStatus(status,'pick a target first','ng');return;}
    const my=++seq;
    setStatus(status,'checking…','run');badge.hidden=true;checks.innerHTML='';findings.hidden=true;
    try{
      const r=await fetch('/api/doctor',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target})});
      const d=await r.json();
      if(my!==seq)return;  // a newer check superseded this one
      if(!r.ok){setStatus(status,d.error||('doctor failed ('+r.status+')'),'ng');return;}
      renderDoctorChecks(checks,d.checks);
      renderDoctorScore(badge,d.score);
      const f=d.score?doctorFindings(d.score):[];
      if(f.length){findings.hidden=false;
        findings.innerHTML='<div class="au-audit-head">'+f.length+' readiness finding'+(f.length===1?'':'s')+'</div>'+
          f.map(t=>'<div class="au-finding">'+esc(t)+'</div>').join('');}
      else findings.hidden=true;
      setStatus(status,d.ok?'environment ready ✓':'environment not ready',d.ok?'ok':'ng');
    }catch(e){if(my===seq)setStatus(status,'doctor request failed','ng');}
  });
}

// ---- theme picker (BE-0191 unit 3; theme token blocks live in serve.themes.css) ----
// A <select> of every registered theme (window.__bajutsuThemes, built-in + drop-in), replacing the
// old two-state toggle. Default follows the OS (or the configured ui.default_theme) and updates
// live; an explicit pick persists in localStorage until the OS changes. The pre-paint inline script
// (serve.html.j2) already applied the resolved theme before first paint — here we only seed the
// widget's shown value from it and wire the change/OS handlers.
const SYS_MQ=matchMedia('(prefers-color-scheme: light)');
const THEMES=Array.isArray(window.__bajutsuThemes)?window.__bajutsuThemes:[];
function themeExists(t){return THEMES.some(x=>x.id===t)}
function systemTheme(){
  // The OS scheme maps to whichever registered theme declares that kind first, falling back to the
  // built-in pair so a registry that dropped one kind still resolves.
  const want=SYS_MQ.matches?'light':'dark';
  const hit=THEMES.find(x=>x.kind===want);
  return hit?hit.id:(SYS_MQ.matches?'daylight':'midnight');
}
function currentTheme(){
  return document.documentElement.getAttribute('data-theme')
    ||localStorage.getItem('bajutsu-theme')
    ||window.__bajutsuDefaultTheme
    ||systemTheme();
}
function applyTheme(t,persist){
  document.documentElement.setAttribute('data-theme',t);
  try{if(persist)localStorage.setItem('bajutsu-theme',t)}catch(e){}
  const sel=$('#theme');if(sel&&sel.value!==t&&themeExists(t))sel.value=t;
  // An embedded report follows the theme's kind, and listens for the change (BE-0554).
  document.dispatchEvent(new CustomEvent('bajutsu:theme'));
}
// A theme id from a display name: lowercased, non-alnum runs hyphenated, edges trimmed. Mirrors the
// server's `_slug` so an exported/uploaded theme's id (its `[data-theme]` selector and filename
// stem) agrees across both sides.
function slugTheme(name){return (name||'').toLowerCase().replace(/[^a-z0-9]+/g,'-').replace(/^-+|-+$/g,'');}

// Keep the `[data-theme="custom"]` block in sync with the local draft's tokens. Scoped to the custom
// theme (unlike the editor's `:root` live preview), so it only paints when `custom` is the selected
// theme; tokens the draft omits fall back to the :root/midnight defaults, as the contract promises.
function applyCustomThemeStyle(draft){
  let el=$('#theme-custom');
  if(!el){el=document.createElement('style');el.id='theme-custom';document.head.appendChild(el);}
  const rules=Object.entries(draft&&draft.tokens||{}).filter(([k,v])=>safeThemeToken(k,v)).map(([k,v])=>`${k}:${v};`).join('');
  el.textContent=`[data-theme="custom"]{${rules}}`;
}

// Reflect the local draft as a `custom` entry in the picker: register it in THEMES (so it resolves
// like any theme), inject its `<style>`, and add/refresh its <option>. With no draft, tear all three
// down so a cleared draft leaves no dangling entry.
function surfaceCustomDraft(){
  const sel=$('#theme');
  const opt=sel?sel.querySelector('option[value="custom"]'):null;
  const draft=readCustomDraft();
  if(!draft){
    if(opt)opt.remove();
    const el=$('#theme-custom');if(el)el.remove();
    const i=THEMES.findIndex(x=>x.id==='custom');if(i>=0)THEMES.splice(i,1);
    return;
  }
  const label=draft.name||'custom',kind=draft.kind==='light'?'light':'dark';
  const entry=THEMES.find(x=>x.id==='custom');
  if(entry){entry.name=label;entry.kind=kind;}else{THEMES.push({id:'custom',name:label,kind:kind});}
  applyCustomThemeStyle(draft);
  if(!sel)return;
  // Always route through the optgroup for the current kind; appendChild re-parents an already-attached
  // <option> (keeping its selected state), so editing the draft's kind moves `custom` under the right
  // Dark/Light section header rather than stranding it under the old one.
  const target=sel.querySelector(`optgroup[label="${kind==='light'?'Light':'Dark'}"]`)||sel;
  if(opt){opt.textContent=label;target.appendChild(opt);}
  else{
    const o=document.createElement('option');o.value='custom';o.textContent=label;
    target.appendChild(o);
  }
}

function initTheme(){
  const sel=$('#theme');
  // Register any saved local draft before resolving the active theme, so a previously-selected
  // `custom` pick (persisted in localStorage) both lists in the picker and paints on load.
  surfaceCustomDraft();
  applyTheme(currentTheme(),false);
  // An explicit pick wins and is remembered until the OS scheme changes.
  sel.addEventListener('change',()=>applyTheme(sel.value,true));
  // An OS theme change drops any manual override and adopts the new system mode.
  const onSys=()=>{try{localStorage.removeItem('bajutsu-theme')}catch(e){}applyTheme(systemTheme(),false)};
  if(SYS_MQ.addEventListener)SYS_MQ.addEventListener('change',onSys);
  else if(SYS_MQ.addListener)SYS_MQ.addListener(onSys);
}

// Phone tier (BE-0072): below this width the single-column stack + per-view switcher take over, so
// the desktop drag-resize / tiling layouts are not applied (they have no touch equivalent and no
// room). One matchMedia, shared by the layout guards and the switcher wiring.
const NARROW_MQ=matchMedia('(max-width:640px)');

// ---- per-view switcher (BE-0072): at the phone tier, bring one stacked pane to full width ----
// Each switcher's buttons carry data-pane; clicking one sets the view's data-pane, which the
// narrow CSS reads to show that pane and collapse the rest. A no-op on desktop (the switcher is
// display:none and every pane shows at once), so it's safe to wire unconditionally.
document.querySelectorAll('.viewswitch').forEach(sw=>{
  const view=sw.closest('main');
  sw.querySelectorAll('.vstab').forEach(b=>b.addEventListener('click',()=>{
    view.dataset.pane=b.dataset.pane;
    sw.querySelectorAll('.vstab').forEach(x=>x.classList.toggle('active',x===b));
    // Fade the pane brought to full width (BE-0191 unit 4); a no-op on desktop, under reduced motion,
    // or when the theme opts the enter animation out (--motion-view-enter:none → animationend never fires).
    if(!prefersReducedMotion()&&!motionOff('--motion-view-enter')){
      view.classList.remove('pane-switching');void view.offsetWidth;view.classList.add('pane-switching');
      // End on the pane's own fade — guard e.target so an unrelated descendant animation (e.g. a
      // .running spinner bubbling up) doesn't strip the class early and cut the fade short.
      const done=e=>{if(!e.target.matches('[data-pane]'))return;view.removeEventListener('animationend',done);view.classList.remove('pane-switching');};
      view.addEventListener('animationend',done);
    }
  }));
});

// ---- themable screen transitions (BE-0191 unit 4) ----
// JS only applies semantic state classes; the theme's CSS (--motion-* tokens + keyframes) decides
// what they look like. Everything below is a no-op under prefers-reduced-motion, which is also the
// determinism lever (unit 5): the Playwright backend runs with reduced_motion=reduce, so in the
// dogfood every transition is instant and no condition-wait ever races an animation.
const REDUCED_MOTION=matchMedia('(prefers-reduced-motion: reduce)');
const prefersReducedMotion=()=>REDUCED_MOTION.matches;
// Read a --motion-* animation-name token off <html> (where the theme sets it); '' / 'none' means the
// theme opts that transition out, so it plays instantly.
const motionOff=tok=>{const v=getComputedStyle(document.documentElement).getPropertyValue(tok).trim();return !v||v==='none';};
// Restart-and-play an enter animation: toggling the class off, forcing a reflow, then on again lets
// the same element re-animate on a repeat (a second view switch to the same view). `tok` is the
// --motion-* enter token for this surface; if the theme sets it to `none`, skip immediately — with
// animation-name:none no animationend fires, so the class and its listener would otherwise leak.
function playEnter(el,tok){
  if(prefersReducedMotion()||motionOff(tok))return;
  el.classList.remove('is-entering');void el.offsetWidth;el.classList.add('is-entering');
  const done=e=>{if(e.target!==el)return;el.removeEventListener('animationend',done);el.classList.remove('is-entering');};
  el.addEventListener('animationend',done);
}
// Close a modal with its leave animation, then hide it (and run an optional content-reset once the
// animation is done, so nothing blanks mid-fade). Hidden instantly under reduced motion or when the
// theme sets --motion-modal-leave:none (no animationend would fire) — the dogfood path is the former.
function closeModal(el,cleanup){
  if(el.hidden){if(cleanup)cleanup();return;}
  // Abort (not just null) the controller so its animationend listener is *removed*. Nulling alone
  // left the listener attached after the close finished: it then fired again on the modal's next
  // animationend — the enter animation of the *next* open — and re-hid the just-reopened modal, so
  // every modal became un-openable a second time.
  const finish=()=>{el.classList.remove('is-leaving');el.hidden=true;if(el._closeAbort){el._closeAbort.abort();el._closeAbort=null;}if(cleanup)cleanup();};
  if(prefersReducedMotion()||motionOff('--motion-modal-leave')){finish();return;}
  el.classList.remove('is-entering');  // cancel an in-flight enter so the leave starts clean
  el.classList.add('is-leaving');
  // Arm the hide on the modal's own leave animation. An AbortController lets a reopen (the observer
  // below) cancel this pending listener, so a modal reopened mid-close is not hidden by a stale event.
  if(el._closeAbort)el._closeAbort.abort();
  el._closeAbort=new AbortController();
  el.addEventListener('animationend',e=>{if(e.target===el)finish();},{signal:el._closeAbort.signal});
}
// Play the enter animation whenever a modal becomes visible (its `hidden` attribute is removed),
// regardless of which open path unhid it (openModal handles the mid-leave reopen the observer misses).
document.querySelectorAll('.modal').forEach(m=>new MutationObserver(muts=>{
  for(const mu of muts){
    if(mu.attributeName==='hidden'&&!m.hidden){
      if(m._closeAbort){m._closeAbort.abort();m._closeAbort=null;}  // reopened mid-close: cancel the pending hide
      m.classList.remove('is-leaving');playEnter(m,'--motion-modal-enter');
    }
  }
}).observe(m,{attributes:true,attributeFilter:['hidden']}));
// Reveal a modal. Every open path goes through here so a reopen *during* the leave animation is
// safe. The leave keeps `hidden` false until its animationend fires, so re-setting `hidden=false`
// mutates nothing — the observer above never sees the reopen and cannot cancel the pending hide,
// and the lingering `is-leaving` (its animation `both`-fills to opacity 0) leaves the modal open
// but invisible until a reload. Clearing the close and `is-leaving` here fixes that. A genuine
// hidden→visible open animates via the observer; a mid-leave reopen fires no `hidden` mutation, so
// replay the enter animation here too rather than snapping straight to visible.
function openModal(el){
  const wasLeaving=el.classList.contains('is-leaving');
  if(el._closeAbort){el._closeAbort.abort();el._closeAbort=null;}
  el.classList.remove('is-leaving');
  el.hidden=false;
  if(wasLeaving)playEnter(el,'--motion-modal-enter');
}

// ---- top-level Record / Replay / Crawl views ----
// Whether a config is bound: null until the boot read answers, so entering a view before it does
// never opens the dialog on a guess.
let configBound=null;
const CONFIG_VIEWS=new Set(['record','replay','crawl','authoring','coverage']);
// The five top tabs (BE-0555). Run groups three modes switched by a sub-bar, and Insights lists its
// sections on the left: a leaf view is one `#view-<name>` pane, and `VIEW_GROUP` names the top tab it
// sits under. Settings and Admin are full screens outside the tabs (see openScreen below).
const VIEW_GROUP={replay:'run',record:'run',crawl:'run',stats:'insights',flaky:'insights',coverage:'insights',metrics:'insights',usage:'insights'};
const LEAF_VIEWS=['record','replay','evidence','crawl','authoring','stats','flaky','usage','coverage','metrics','trash'];
// A group whose leaves share one container: Insights' five sections sit in one list-and-detail screen.
const GROUP_SCREENS=['insights'];
const SCREENS={settings:'Settings',admin:'Admin'};
// The full screen on view (settings / admin), or null on a daily view.
let activeScreen=null;
// The leaf a group's tab opens on, remembered so leaving and returning lands where the user was.
const groupLeaf={run:'replay',insights:'stats'};
// The leaf view on screen: the active top tab, resolved through its group's remembered leaf.
function currentView(){const v=document.querySelector('.toptab.active')?.dataset.view;return groupLeaf[v]||v;}
function showView(name){
  if(groupLeaf[name]){
    // A remembered leaf whose entry is hidden (Comparison after the config drops to one target)
    // falls back to the group's first visible entry, read off its switch so a new group needs no edit.
    const bar=document.querySelector('[data-group="'+name+'"]');
    const sub=bar&&bar.querySelector('[data-view="'+groupLeaf[name]+'"]');
    name=sub&&!sub.hidden?groupLeaf[name]:(bar&&bar.querySelector('[data-view]:not([hidden])')?.dataset.view)||groupLeaf[name];
  }
  const group=VIEW_GROUP[name]||name;
  if(VIEW_GROUP[name])groupLeaf[group]=name;
  // A daily view replaces a screen the user was on, even when code (not Back) moved them there.
  if(!SCREENS[name])activeScreen=null;
  const onScreen=!!SCREENS[name];
  $('#viewtabs').hidden=onScreen;
  $('#screenbar').hidden=!onScreen;
  if(onScreen)$('#screentitle').textContent=SCREENS[name];
  document.querySelectorAll('.brandctrls [data-screen]').forEach(b=>b.classList.toggle('active',b.dataset.screen===name));
  document.querySelectorAll('.toptab').forEach(t=>t.classList.toggle('active',t.dataset.view===group));
  document.querySelectorAll('.subtabs').forEach(b=>{b.hidden=b.dataset.group!==group});
  document.querySelectorAll('.subtab').forEach(t=>t.classList.toggle('active',t.dataset.view===name));
  document.querySelectorAll('[data-group="insights"] [data-view]').forEach(t=>markSelected(t,t.dataset.view===name));
  LEAF_VIEWS.forEach(v=>{$('#view-'+v).hidden=v!==name});
  [...GROUP_SCREENS,...Object.keys(SCREENS)].forEach(g=>{$('#view-'+g).hidden=g!==group});
  // The incoming view animates in (enter-only: the outgoing one is hidden instantly, so two sibling
  // views never overlap in the flex column). The picked theme decides the motion via --motion-view-*.
  // A section switch inside Insights animates only the section, so the list beside it stays still.
  const shown=$('#view-'+name);if(shown)playEnter(shown,'--motion-view-enter');
  syncShareAddress(name);
  if(name==='evidence')loadEvidence();
  // The boot opens on the library without asking for a config (BE-0554), so a view that runs or
  // edits scenarios asks for one when it is entered with none bound.
  if(configBound===false&&CONFIG_VIEWS.has(name))openFs();
  if(name==='authoring')authorInit();
  if(name==='stats')loadStats();
  if(name==='flaky')loadFlaky();
  if(name==='usage')loadUsage();
  if(name==='coverage')coverageInit();
  if(name==='metrics')loadMetrics();
  if(name==='trash')loadTrash();  // BE-0239: list soft-deleted runs on entry
}
document.querySelectorAll('.toptab,.subtab').forEach(t=>t.addEventListener('click',()=>showView(t.dataset.view)));

// ---- list and detail: the Insights, Settings, and Admin screens ----
// One entry is selected at a time; aria-selected and the roving tabindex follow it, so the list reads
// as one vertical tab list to a screen reader and the keyboard.
function markSelected(item,on){
  item.classList.toggle('is-selected',on);
  item.setAttribute('aria-selected',on?'true':'false');
  item.tabIndex=on?0:-1;
}
// Wire a list: a click (or Enter/Space, native to <button>) chooses the entry, and the arrow keys move
// between the visible ones. `choose(item)` does the screen's own work for the chosen entry.
function wireList(list,choose){
  const visible=()=>[...list.querySelectorAll('.bj-md-item')].filter(i=>!i.hidden);
  let viaKey=false;  // an arrow move chooses without opening the detail pane, so the list stays in view
  list.querySelectorAll('.bj-md-item').forEach(i=>i.addEventListener('click',()=>{
    choose(i,{keyboard:viaKey});
    if(!viaKey)list.closest('.bj-md').classList.add('is-detail');  // below phone width, show the chosen entry
  }));
  list.addEventListener('keydown',e=>{
    const step={ArrowDown:1,ArrowUp:-1}[e.key];
    if(!step&&e.key!=='Home'&&e.key!=='End')return;
    const items=visible();if(!items.length)return;
    const at=items.indexOf(document.activeElement);
    const next=e.key==='Home'?items[0]:e.key==='End'?items[items.length-1]:items[(at+step+items.length)%items.length];
    e.preventDefault();next.focus();viaKey=true;next.click();viaKey=false;
  });
  // Below phone width the list and the entry stack; the entry's own Back returns to the list.
  list.closest('.bj-md').querySelector('.bj-md-back')?.addEventListener('click',e=>{
    const md=e.target.closest('.bj-md');md.classList.remove('is-detail');
    md.querySelector('.bj-md-item.is-selected')?.focus();
  });
}
wireList($('#view-insights .bj-md-list'),i=>showView(i.dataset.view));

// ---- Settings and Admin: full screens with an address and a Back ----
// Each section change goes through the browser's history, so its Back steps back through the entries
// and then out to the screen the user came from. history.state.bjScreen counts the entries this page
// pushed since entering, so the bar's Back can leave in one step however deep the user went.
let screenPrev='evidence';      // the daily view the bar's Back returns to
let screenWanted=null;          // a section asked for but hidden for now (Orgs before its probe answers)
const screenDepth=()=>(history.state&&history.state.bjScreen)||0;
function screenItems(screen){return [...$('#view-'+screen).querySelectorAll(':scope>.bj-md-list>.bj-md-item')]}
// Select `section` on `screen`, or the first visible entry when it is absent or hidden. Returns the
// section actually shown, which is what the address then names.
function selectSection(screen,section){
  const items=screenItems(screen);
  const wanted=items.find(i=>i.dataset.section===section);
  const item=wanted&&!wanted.hidden?wanted:items.find(i=>!i.hidden);
  screenWanted=wanted&&wanted.hidden?section:null;
  const chosen=item.dataset.section;
  items.forEach(i=>markSelected(i,i===item));
  $('#view-'+screen).querySelectorAll(':scope>.bj-md-detail>[data-section-panel]').forEach(p=>{p.hidden=p.dataset.sectionPanel!==chosen});
  // The note that settings live in server memory belongs to the entries that hold such values.
  const memnote=$('#setmemnote');if(memnote)memnote.hidden=!(screen==='settings'&&(chosen==='ai'||chosen==='secrets'));
  if(chosen==='design')loadDesign();  // BE-0553: the token reference, painted from the live contract
  if(chosen==='orgs')loadOrgs();      // re-fetch so the page reflects an org another admin just changed
  return chosen;
}
// What each screen reads when it opens: the server values it shows can change under it between visits.
function enterScreen(screen){
  if(screen==='settings'){$('#apikey').value='';$('#cctoken').value='';setSettingsStatus('','');loadKey();loadCcTok();loadProv();loadScenarioSecrets();}
  if(screen==='admin')loadServerInfo();
}
// Open `screen` on `section`. `push` adds a history entry (a click); without it the current entry is
// rewritten (an address opened directly, or the browser's own Back/Forward landing here).
function openScreen(screen,section,{push=true,detail=false}={}){
  if(!activeScreen){const v=currentView();if(v)screenPrev=v;}
  const entering=activeScreen!==screen;
  if(entering){activeScreen=screen;showView(screen);enterScreen(screen);}
  const chosen=selectSection(screen,section);
  // Arriving with a section named (an address, the AI gate's shortcut) shows that entry at once below
  // phone width; arriving from the header button shows the list first.
  $('#view-'+screen).classList.toggle('is-detail',detail);
  const addr=location.pathname+screenQuery(screen,chosen);
  if(push)history.pushState({bjScreen:screenDepth()+1,bjDetail:detail},'',addr);
  else history.replaceState({bjScreen:screenDepth(),bjDetail:detail},'',addr);
}
function leaveScreen(){
  const back=screenPrev;
  activeScreen=null;screenWanted=null;
  showView(back);
}
// The bar's Back: step the history back past every entry this page pushed, which lands popstate below
// on the address the user came from. A screen opened from its address has nothing to step back
// through, so it leaves in place.
let leaving=false;  // set while the bar's Back steps through history, so the entry it lands on is left, not reopened
$('#screenback').addEventListener('click',()=>{
  const depth=screenDepth();
  if(depth>0){leaving=true;history.go(-depth);return}
  history.replaceState(null,'',location.pathname);
  leaveScreen();
});
window.addEventListener('popstate',()=>{
  if(leaving){
    // A page opened from `?tab=...` has that address as its first entry; Back leaves it for the view.
    leaving=false;history.replaceState(null,'',location.pathname);
    if(activeScreen)leaveScreen();
    return;
  }
  const s=parseScreenQuery(location.search);
  const kept=history.state&&typeof history.state.bjDetail==='boolean'?history.state.bjDetail:!!(s&&s.section);
  if(s){openScreen(s.screen,s.section,{push:false,detail:kept});return}
  if(activeScreen)leaveScreen();
});
document.querySelectorAll('.brandctrls [data-screen]').forEach(b=>b.addEventListener('click',()=>{
  if(activeScreen===b.dataset.screen)return;
  openScreen(b.dataset.screen,null);
}));
['settings','admin'].forEach(screen=>wireList($('#view-'+screen).querySelector(':scope>.bj-md-list'),(i,{keyboard}={})=>{
  if(i.classList.contains('is-selected'))return;
  const md=$('#view-'+screen);
  // A click opens the detail pane below phone width; an arrow move rewrites the entry in place.
  if(keyboard)openScreen(screen,i.dataset.section,{push:false,detail:md.classList.contains('is-detail')});
  else openScreen(screen,i.dataset.section,{detail:true});
}));
// Called once a role-gated entry may have appeared (the Orgs probe answered): a section the address
// asked for but that was hidden at the time opens now, without a new history entry.
function screenSectionsChanged(){
  if(!activeScreen||!screenWanted)return;
  const item=screenItems(activeScreen).find(i=>i.dataset.section===screenWanted);
  if(item&&!item.hidden)openScreen(activeScreen,screenWanted,{push:false,detail:true});
}

// ---- config: bound at startup or opened from the UI's file browser ----
// Whether the file-browser source is offered — a hosted deployment omits `fs` from configSources
// (BE-0108), so we hide that block and never call browseFs. Git + Upload are always offered.
export let fsSourceEnabled=true;
// The org this session acts as and those it may switch to, which a share URL names (BE-0544). Null
// on a deployment that names no identity, where a URL carries no org.
export let activeOrg=null;
// Whether this caller may triage and approve (BE-0554), from the boot read. The server checks both
// routes itself; this only decides whether the evidence library offers its review mode.
export let canEdit=false;
export let orgChoices=[];
// Put a run's, scenario's, or step's URL on the clipboard (BE-0544). The clipboard exists only in a
// secure context, so a plain-HTTP deployment gets the URL in a field to copy by hand.
async function copyShareLink(btn,spot){
  const url=shareUrl(location.origin,{...spot,org:activeOrg});
  try{await navigator.clipboard.writeText(url)}
  catch(e){prompt('Copy this link:',url);return}
  btn.classList.add('copied');
  setTimeout(()=>btn.classList.remove('copied'),1500);
}
// `skipOpenFs` is set by the boot, which opens on the evidence library: reading past runs needs no
// config (BE-0545, BE-0554), so the Open config dialog waits until a view that needs one is entered.
async function loadConfig({skipOpenFs=false}={}){
  const c=await getJSON('/api/config',{hasConfig:false});
  if(typeof c.retentionDays==='number')retentionDays=c.retentionDays;  // BE-0239: trash window for the delete confirms
  // Keep the last block on a failed re-read, like retentionDays above: loadConfig runs again on a
  // rebind, and resetting to {} would read as "unknown", which means available
  // — re-enabling Capture on a deployment that 404s it until the next successful read.
  if(c.capabilities&&typeof c.capabilities==='object')capabilities=c.capabilities;
  fsSourceEnabled=!c.configSources||c.configSources.includes('fs');
  $('#fssrc').hidden=!fsSourceEnabled;
  setCfgName(c.hasConfig?c.config:'no config bound — open one →',c.hasConfig);
  configBound=!!c.hasConfig;
  canEdit=c.canEdit===true;
  // The library opens before its first poll, so an editor's Review toggle appears from this read.
  syncReviewAccess();
  setOrgBadge(c.actor,c.org,c.orgs);
  activeOrg=c.actor&&c.org?c.org:null;
  orgChoices=Array.isArray(c.orgs)?c.orgs:[];
  setCfgOrigin(c.actor&&c.org?c.configOrigin:null,c.org);
  // The bind modal says what a bind reaches only where the org actually remembers one: no org store
  // means nothing is inherited, and a member who may not administer orgs may not bind either.
  const note=$('#inheritnote');if(note)note.hidden=!(c.actor&&c.org&&capabilities.orgs&&capabilities.orgs.available);
  // Both capability consumers run from here, not from the entry module's boot, so each reads a
  // block that has arrived (#1721). The Author tab may already have initialised — it re-applies on
  // its own lazy init too, so whichever of the two happens first, the other still lands.
  applyCaptureCapability();
  loadOrgs();
  if(c.hasConfig){await loadShared();}
  else if(!skipOpenFs||CONFIG_VIEWS.has(currentView()))openFs();
}
// Show which org this session acts as, next to the config it acts on (BE-0375). Both come from the
// same boot read; the badge stays hidden unless the server named an identity, so a local or
// shared-token serve looks exactly as before rather than reporting a `default` nobody chose.
function setOrgBadge(actor,org,orgs){
  const el=$('#orgbadge'),sw=$('#orgsw');if(!el)return;
  const show=Boolean(actor&&org);
  // With more than one org to act as, the badge gives way to a switcher listing them; with one
  // there is nothing to choose, so the badge stays and the switcher never appears. Only ever one of
  // the two is visible, so the header shows the acting org exactly once either way.
  const choices=Array.isArray(orgs)?orgs:[];
  const pick=show&&choices.length>1;
  el.hidden=!show||pick;
  if(show){el.textContent=org;el.title=`signed in as ${actor} — acting as org "${org}"`}
  if(!sw)return;
  sw.hidden=!pick;
  if(pick){
    sw.innerHTML=choices.map(o=>`<option value="${esc(o)}"${o===org?' selected':''}>${esc(o)}</option>`).join('');
    sw.title=`signed in as ${actor} — acting as org "${org}"`;
  }
}
// Which of the three bindings this session is reading (BE-0393 unit 7): the one the member opened,
// the one their org last bound and this session inherited on first use, or the deployment's own.
// A member who did not choose the configuration in front of them should be able to see that, and
// the org they would inherit from is named so an admin acting as several can tell them apart.
const CFG_ORIGINS={
  session:['yours','you opened this configuration in this session'],
  inherited:['inherited','your org last bound this; it was restored into your session'],
  deployment:['deployment','the configuration this deployment started with — nothing bound for you yet'],
};
function setCfgOrigin(origin,org){
  const el=$('#cfgorigin');if(!el)return;
  const known=CFG_ORIGINS[origin];
  el.hidden=!known;
  if(!known)return;
  el.textContent=known[0];
  el.title=origin==='inherited'?`org "${org}" last bound this; it was restored into your session`:known[1];
}
// Switching org repoints every tab at once (runs, evidence, secrets), so the page is
// reloaded rather than each view refreshed: a partial update would leave already-rendered views
// showing the previous tenant's data. On refusal the boot read runs again, so the select re-syncs to
// the org still in force instead of showing one the server rejected.
async function switchOrg(slug){
  const d=await postJSON('/api/org',{org:slug},{error:'switch failed'});
  // Re-read the boot payload and re-render the header alone, rather than re-running `loadConfig`:
  // its tail opens the "Open config" modal when no config is bound, so a refused switch would pop a
  // dialog over whatever the user was doing.
  if(d.error){alert(d.error);const c=await getJSON('/api/config',{hasConfig:false});setOrgBadge(c.actor,c.org,c.orgs);return}
  location.reload();
}
// Set the nav's config-name label and reveal the "View" button only when a config is actually bound.
function setCfgName(text,hasConfig){$('#cfgname').textContent=text;$('#viewcfg').hidden=!hasConfig}
// Running-tool identity badge (BE-0272): "which build of bajutsu am I looking at". Version is
// always shown once the endpoint answers; commit/branch/dirty are appended only when serve runs
// from a Git checkout AND the caller may see them — the checkout read is admin-gated, and getJSON's
// `res.ok` check turns its 403 into the `{}` fallback (no `.commit`), the same as a network failure.
// Either way a hosted/non-admin/pip-install serve shows the version alone.
// Read on boot; not polled — the running build doesn't change.
async function loadVersion(){
  const v=await getJSON('/api/version',{});
  if(!v.version)return;  // endpoint unreachable — leave the badge hidden
  let html='v'+esc(v.version);
  const c=await getJSON('/api/version/checkout',{});
  if(c.commit){
    // source "build-arg" (BE-0277): the commit was embedded at Docker build time, not read from a
    // live checkout, so there's no branch or dirty flag to show — title the code so the absent
    // branch/marker reads as "embedded", not "clean checkout".
    const t=c.source==='build-arg'?' title="commit embedded at build time (no working checkout)"':'';
    html+=' &middot; <code'+t+'>'+esc(c.commit)+'</code>';
    if(c.branch)html+=' ('+esc(c.branch)+')';
    if(c.dirty)html+=' <span class="dirty" title="uncommitted changes in the checkout">*</span>';
  }
  const badge=$('#appversion');badge.innerHTML=html;badge.hidden=false;
}
// Browse the server's --root for a config.yml. Paths returned by /api/fs are absolute and the
// server re-validates every one against --root, so clicking can never escape the browse ceiling.
async function browseFs(dir){
  const d=await getJSON('/api/fs'+(dir?('?dir='+encodeURIComponent(dir)):''),{error:'failed'});
  if(d.error){$('#fslist').innerHTML='<li class="muted">'+esc(d.error)+'</li>';return}
  $('#fspath').textContent=d.cwd;
  let h='';
  if(d.parent!=null)h+=`<li class="dir" data-dir="${esc(d.parent)}"><span class="ic">&#8593;</span><span class="nm">..</span></li>`;
  h+=d.dirs.map(n=>`<li class="dir" data-dir="${esc(d.cwd+'/'+n)}"><span class="ic">&#128193;</span><span class="nm">${esc(n)}</span></li>`).join('');
  h+=d.files.map(n=>`<li class="file" data-file="${esc(d.cwd+'/'+n)}"><span class="ic">&#128196;</span><span class="nm">${esc(n)}</span></li>`).join('');
  $('#fslist').innerHTML=h||'<li class="muted">empty</li>';
  $('#fslist').querySelectorAll('li[data-dir]').forEach(li=>li.addEventListener('click',()=>browseFs(li.dataset.dir)));
  $('#fslist').querySelectorAll('li[data-file]').forEach(li=>li.addEventListener('click',()=>chooseConfig(li.dataset.file)));
}
function openFs(){openModal($('#fsmodal'));$('#gitcred').value='';loadGitCred();if(fsSourceEnabled)browseFs('');seedComposeFromCurrent()}
function closeFs(){closeModal($('#fsmodal'))}
// Settings is a modal over the page, so close it before the dialog that binds a config opens.
$('#opencfg').addEventListener('click',()=>openFs());
$('#fsclose').addEventListener('click',closeFs);
$('#fsmodal').addEventListener('click',e=>{if(e.target===$('#fsmodal'))closeFs()});


// ---- Run-history label filter (BE-0404 unit 4) ----
// A `serve` process binds one config at a time, so restarting it against a second config used to
// leave both configs' runs interleaved in one history. Every run now records the config it ran, and
// the evidence library, Stats, and Flaky all read one label's runs — by default the bound config's.
// The switcher names the partitions the history actually holds plus an "all labels" entry, and stays
// hidden while there is only one, so a single-config serve sees no control it has no use for.
export const ALL_LABELS='*';
let labelChoice=null;  // null = the server's default (the bound config's own label)
// The `?label=` fragment every history read appends, or '' for the default.
function labelParam(prefix){return labelChoice?prefix+'label='+encodeURIComponent(labelChoice):''}
function setLabelChoice(value){labelChoice=value||null}
// Rebuild the switcher from the labels present in the whole history. Called at boot and after a
// rebind, since binding another config changes which partition is the default.
async function loadLabels(){
  const sw=$('#labelsw');
  if(!sw)return;
  const runs=await getJSON('/api/runs?label='+encodeURIComponent(ALL_LABELS),[]);
  const labels=[...new Set((Array.isArray(runs)?runs:[]).map(r=>r&&r.label).filter(Boolean))].sort();
  // One partition (or none) is nothing to tell apart — hide the control rather than offer a choice
  // with a single outcome.
  sw.hidden=labels.length<2;
  if(sw.hidden){labelChoice=null;sw.innerHTML='';return;}
  // A stale selection (its runs deleted, or a rebind) falls back to the default rather than pinning
  // the history to a label nothing matches.
  if(labelChoice&&labelChoice!==ALL_LABELS&&!labels.includes(labelChoice))labelChoice=null;
  const opts=labels.map(l=>`<option value="${esc(l)}"${l===labelChoice?' selected':''}>${esc(l)}</option>`);
  opts.push(`<option value="${esc(ALL_LABELS)}"${labelChoice===ALL_LABELS?' selected':''}>all labels</option>`);
  // The default is the server's own choice, so it carries no value of its own.
  opts.unshift(`<option value=""${labelChoice?'':' selected'}>this config</option>`);
  sw.innerHTML=opts.join('');
}

$('#orgsw').addEventListener('change',e=>{
  // A share URL left in the address bar names the org being left, and would ask to switch back.
  history.replaceState(null,'',location.pathname);
  switchOrg(e.target.value);
});

// ---- Git config-source credential (BE-0224): the write-once token for a private repo, stored via
// the SecretStore seam. Masked-only, like the API key — the plaintext is never read back.
let gitCredState={set:false,masked:''};
function renderGitCred(){
  const st=$('#gitcredstate');if(!st)return;
  st.innerHTML=gitCredState.set?'&mdash; stored: <code>'+esc(gitCredState.masked)+'</code>':'';
}
function applyGitCred(d){gitCredState={set:!!d.set,masked:d.masked||''};renderGitCred()}
async function loadGitCred(){applyGitCred(await getJSON('/api/gitcredential',{set:false}))}
// Store the entered credential, clearing the input on success and showing the error inline on
// failure. Returns whether it stored — the callers (Save, and Load's save-first step) branch on it.
async function storeGitCred(value,err){
  let d;try{
    const r=await fetch('/api/gitcredential',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})});
    d=await r.json();
  }catch(e){d={error:'request failed'}}
  if(d.error){err.textContent=d.error;err.hidden=false;return false}
  $('#gitcred').value='';applyGitCred(d);return true;
}
async function saveGitCred(){
  const err=$('#gitsrcerr');err.hidden=true;
  const value=$('#gitcred').value.trim();
  if(!value){err.textContent='Enter a credential to store, or a public repo needs none.';err.hidden=false;return}
  await storeGitCred(value,err);
}
$('#gitcredsave').addEventListener('click',saveGitCred);

// ---- view the loaded config: a structured key/value tree (or the raw YAML) + its Git origin ----
function closeCfgView(){closeModal($('#cfgviewmodal'))}
// Toggle between the collapsible structured tree and the raw YAML text.
function cfgViewMode(raw){
  $('#cfgviewtree').hidden=raw;$('#cfgviewbody').hidden=!raw;
  $('#cfgview-raw').classList.toggle('active',raw);
  $('#cfgview-structured').classList.toggle('active',!raw);
}
// Is `v` a container (object or array) that gets a collapsible node, vs a scalar leaf?
function cfgIsContainer(v){return v!==null&&typeof v==='object'}
function cfgScalar(v){return v===null?'null':(typeof v==='string'?v:String(v))}
function cfgScalarClass(v){return v===null?'nul':(typeof v==='boolean'?'bool':(typeof v==='number'?'num':'str'))}
// Build one node: a scalar row, or a <details> whose summary is the key and body its children. The
// first two levels open by default so `defaults`/`targets` are visible without a click; deeper nests
// stay collapsed. `key` is null for a scalar array item (shown as a bare value).
function cfgNode(key,val,depth){
  if(!cfgIsContainer(val)){
    const row=document.createElement('div');row.className='cfgrow';
    if(key!==null){const k=document.createElement('span');k.className='cfgkey';k.textContent=key;row.appendChild(k);}
    const v=document.createElement('span');v.className='cfgval '+cfgScalarClass(val);v.textContent=cfgScalar(val);row.appendChild(v);
    return row;
  }
  const arr=Array.isArray(val);
  const entries=arr?val.map((v,i)=>[i,v]):Object.entries(val);
  const det=document.createElement('details');det.className='cfgdet';if(depth<2)det.open=true;
  const sum=document.createElement('summary');
  const label=document.createElement('span');label.className='cfgkey';label.textContent=(key!==null?key:(arr?'list':'config'));sum.appendChild(label);
  const meta=document.createElement('span');meta.className='cfgmeta';meta.textContent=arr?('['+entries.length+']'):('{'+entries.length+'}');sum.appendChild(meta);
  det.appendChild(sum);
  const kids=document.createElement('div');kids.className='cfgchildren';
  // An array's scalar items show as bare values (key null); its object items keep their index so
  // repeated `{config}` rows stay distinguishable.
  for(const [k,v] of entries)kids.appendChild(cfgNode(arr?(cfgIsContainer(v)?k:null):k,v,depth+1));
  det.appendChild(kids);
  return det;
}
async function openCfgView(){
  const d=await getJSON('/api/config/content',{error:'request failed'});
  const prov=$('#cfgprov'),tree=$('#cfgviewtree');
  tree.textContent='';
  if(d.error){prov.hidden=true;$('#cfgviewpath').textContent='';$('#cfgviewbody').textContent=d.error;$('#cfgview-structured').disabled=true;cfgViewMode(true);openModal($('#cfgviewmodal'));return;}
  const p=d.provenance;
  if(p){
    // A Git source: show which commit was materialized (ref → resolved sha), not the opaque cache path.
    prov.innerHTML='From Git: <code>'+esc(p.host+'/'+p.owner+'/'+p.repo)+'</code> @ <code>'+esc(p.ref)+'</code> &rarr; <code>'+esc((p.sha||'').slice(0,12))+'</code>';
    prov.hidden=false;
  }else{prov.hidden=true}
  $('#cfgviewpath').textContent=d.config||'';
  $('#cfgviewbody').textContent=d.content||'';
  // A parseable config gets the structured tree by default; an unparseable one falls back to raw.
  const hasTree=d.parsed!==null&&d.parsed!==undefined;
  if(hasTree)tree.appendChild(cfgNode(null,d.parsed,0));
  $('#cfgview-structured').disabled=!hasTree;
  cfgViewMode(!hasTree);
  openModal($('#cfgviewmodal'));
}
$('#viewcfg').addEventListener('click',()=>openCfgView());
$('#cfgviewclose').addEventListener('click',closeCfgView);
$('#cfgview-structured').addEventListener('click',()=>cfgViewMode(false));
$('#cfgview-raw').addEventListener('click',()=>cfgViewMode(true));
$('#cfgviewmodal').addEventListener('click',e=>{if(e.target===$('#cfgviewmodal'))closeCfgView()});

// ---- Claude API key: write-once — shown masked only, never revealed (BE-0136) ----
let keyState={set:false,masked:''};
function setSettingsStatus(t,c){const st=$('#setstatus');st.textContent=t;st.className='keystatus '+(c||'')}
function renderKey(){
  const cur=$('#keycur'),inp=$('#apikey');
  if(keyState.set){
    cur.innerHTML='Current key: <code>'+esc(keyState.masked)+'</code>';
    inp.placeholder='Enter a new key to replace it';
  }else{cur.textContent='No key set yet.';inp.placeholder='sk-ant-…'}
}
async function loadKey(){
  const d=await getJSON('/api/apikey',{set:false});
  keyState={set:!!d.set,masked:d.masked||''};
  renderKey();
}
async function postKey(value){
  const r=await fetch('/api/apikey',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})});
  return r.json();
}
async function clearKey(){
  if(!keyState.set){setSettingsStatus('no key to clear','ng');return}
  setSettingsStatus('clearing…','');
  let d;try{d=await postKey('')}catch(e){d={error:'request failed'}}
  if(d.error){setSettingsStatus(d.error,'ng');return}
  $('#apikey').value='';keyState={set:false,masked:''};renderKey();
  setSettingsStatus('cleared','ok');
}
$('#keyclear').addEventListener('click',clearKey);

// ---- Scenario secrets (BE-0274): the ${secrets.X} names the bound config declares, each a
// write-once masked field — the same non-disclosure shape as the API key, looped over the declared
// list. Set/cleared through POST /api/secrets (admin); the section hides entirely when none.
function renderScnSecret(row,d){
  const cur=row.querySelector('.scnsecret-cur'),inp=row.querySelector('input');
  if(d.set){cur.innerHTML='Current: <code>'+esc(d.masked||'')+'</code>';inp.placeholder='Enter a new value to replace it'}
  else{cur.textContent='Not set yet.';inp.placeholder='value'}
}
async function postScnSecret(name,value,row,err,inp){
  err.textContent='';err.className='keystatus';
  const d=await postJSON('/api/secrets',{name,value},{error:'request failed'});
  if(d.error){err.textContent=d.error;err.className='keystatus ng';return;}
  inp.value='';renderScnSecret(row,{set:!!d.set,masked:d.masked||''});
  err.textContent=d.set?'saved':'cleared';err.className='keystatus ok';
}
// Fetch the declared list and (re)render one field per name. Called on config change and when the
// Settings modal opens, so switching to a config with a different `secrets:` refreshes the panel.
// Row markup follows the innerHTML+esc pattern of renderKey/renderGitCred; only the two nodes that
// take listeners are grabbed afterward. `d.name` is escaped, like every other masked-field render.
async function loadScenarioSecrets(){
  const sec=$('#scnsecretsection'),host=$('#scnsecrets-list');if(!sec||!host)return;
  const list=await getJSON('/api/secrets',[]);
  const items=Array.isArray(list)?list:[];
  host.textContent='';
  // On its own Settings tab the section stays visible; an empty-state line stands in when the bound
  // config declares no secrets, so the Secrets tab teaches the feature instead of showing a blank body.
  const empty=$('#scnsecrets-empty');if(empty)empty.hidden=items.length!==0;
  for(const d of items){
    const row=document.createElement('div');row.className='scnsecret';
    row.innerHTML='<label class="keylabel">'+esc(d.name)+'</label>'
      +'<div class="keycur scnsecret-cur"></div>'
      +'<div class="keyrow"><input type="password" class="keyinput" autocomplete="off" spellcheck="false" data-testid="settings.scnsecret-input"></div>'
      +'<div class="keyactions"><button class="cfgbtn scnsecret-save" data-testid="settings.scnsecret-save">Save</button>'
      +'<button class="keyclear scnsecret-clear" data-testid="settings.scnsecret-clear">Clear</button>'
      +'<span class="keystatus scnsecret-err"></span></div>';
    host.appendChild(row);renderScnSecret(row,d);
    const inp=row.querySelector('input'),err=row.querySelector('.scnsecret-err');
    row.querySelector('.scnsecret-save').addEventListener('click',()=>postScnSecret(d.name,inp.value,row,err,inp));
    row.querySelector('.scnsecret-clear').addEventListener('click',()=>postScnSecret(d.name,'',row,err,inp));
  }
}

// ---- Claude Code OAuth token (BE-0215): the claude-code provider's headless credential. Same
// write-once shape as the API key — masked only, never revealed — held under CLAUDE_CODE_OAUTH_TOKEN.
let ccTokState={set:false,masked:''};
function renderCcTok(){
  const cur=$('#cctokcur'),inp=$('#cctoken');if(!cur||!inp)return;
  if(ccTokState.set){
    cur.innerHTML='Current token: <code>'+esc(ccTokState.masked)+'</code>';
    inp.placeholder='Enter a new token to replace it';
  }else{cur.textContent='No token set yet.';inp.placeholder='sk-ant-oat01-…'}
}
async function loadCcTok(){
  const d=await getJSON('/api/claudecodetoken',{set:false});
  ccTokState={set:!!d.set,masked:d.masked||''};
  renderCcTok();
}
async function postCcTok(value){
  const r=await fetch('/api/claudecodetoken',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({value})});
  return r.json();
}
async function clearCcTok(){
  if(!ccTokState.set){setSettingsStatus('no token to clear','ng');return}
  setSettingsStatus('clearing…','');
  let d;try{d=await postCcTok('')}catch(e){d={error:'request failed'}}
  if(d.error){setSettingsStatus(d.error,'ng');return}
  $('#cctoken').value='';ccTokState={set:false,masked:''};renderCcTok();
  setSettingsStatus('cleared','ok');
}
$('#cctokclear').addEventListener('click',clearCcTok);

// ---- AI provider: Anthropic API (Claude API key), Amazon Bedrock (AWS creds), Anthropic CLI (ant, OAuth), or Claude Code CLI (claude, subscription) ----
// Each provider's remembered model/effort/region, keyed by provider name (BE-0183); loadProv fills
// it from /api/provider's `providers` map so a dropdown change swaps to that provider's own values
// instead of leaving the previous provider's sitting in what looks like a shared textbox.
let provState={};
// Show only the selected provider's own config block — nothing until one is explicitly picked — and
// swap the model/effort/region fields to the selected provider's remembered values (BE-0183).
function renderProv(){
  const v=$('#provider').value;
  $('#apikeysection').hidden=v!=='api-key';        // the Claude API key is the api-key provider's config
  $('#bedrockfields').hidden=v!=='bedrock';        // region + model id
  $('#antfields').hidden=v!=='ant';                // ant CLI prerequisites (OAuth sign-in button)
  $('#claudecodefields').hidden=v!=='claude-code'; // claude CLI prerequisites (subscription sign-in note)
  const s=provState[v]||{};
  if(v==='bedrock'){$('#bedrock-region').value=s.region||'';$('#bedrock-model').value=s.model||'';}
  else{$('#ai-model').value=s.model||'';}          // the non-Bedrock providers share the general model field
  $('#ai-effort').value=s.effort||'';
  if(v==='ant')refreshAntLogin();                  // reflect the CLI's current sign-in state on the button
}
// ---- ant CLI SSO sign-in (BE-0175): start `ant auth login` from the Web UI instead of a terminal.
// Local serve only (the server refuses it when hosted). The button state comes from /api/provider —
// the same reachability the record/crawl gate reads — so "Signed in ✓" and the gate never disagree.
function setAntStatus(t,c){const st=$('#ant-login-status');if(st){st.textContent=t;st.className='keystatus '+(c||'')}}
async function refreshAntLogin(){
  const btn=$('#ant-login');if(!btn)return;
  const d=await getJSON('/api/provider',{});
  // claudeGap is provider-specific only once `ant` is the active provider; before Save we can't tell
  // "signed in" apart, so the button stays actionable and the login endpoint reports a missing CLI.
  const signedIn=d.provider==='ant'&&d.claudeAvailable===true;
  btn.hidden=false;btn.disabled=signedIn;
  btn.textContent=signedIn?'Signed in ✓':'Sign in with SSO';
  setAntStatus(signedIn?'signed in':'', signedIn?'ok':'');
}
// Each click bumps the generation; a poll loop bails the moment a newer click supersedes it, so a
// stale attempt (the operator abandoned the browser flow and clicked again) can't clobber the UI or
// leave two loops running. The button stays clickable throughout — clicking while a sign-in is still
// waiting restarts it (the server terminates the stuck CLI and spawns a fresh one).
let antLoginGen=0;
async function antLogin(){
  const myGen=++antLoginGen;
  const btn=$('#ant-login');
  setAntStatus('starting sign-in…','');
  const d=await postJSON('/api/ant/login',{},{error:'request failed'});
  if(myGen!==antLoginGen)return;                    // a newer click already took over
  if(d.error){await refreshAntLogin();setAntStatus(d.error,'ng');return}  // restore button, then show why
  if(btn)btn.textContent='Retry sign-in';           // keep it enabled so a stuck flow can be restarted
  setAntStatus('complete the sign-in in your browser…','');
  for(let i=0;i<200;i++){                            // ~5 min ceiling (matches the CLI's callback timeout)
    await new Promise(r=>setTimeout(r,1500));
    if(myGen!==antLoginGen)return;                   // superseded — stop polling, let the newer loop drive
    const s=await getJSON('/api/ant/login',{state:'error',detail:'status check failed'});
    if(s.state==='running')continue;
    if(s.state==='ok'){
      // Align the server's active provider to `ant` so the record/crawl gate reflects the new
      // credential, then re-read availability and the button (which restores its label).
      try{await fetch('/api/provider',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({provider:'ant'})})}catch(e){}
      if($('#provider').value==='ant')setSettingsStatus('signed in — provider set to ant','ok');
      refreshAiAvailability();refreshAntLogin();
    }else{
      await refreshAntLogin();                       // restore the button, then surface why it failed
      setAntStatus(s.detail||'sign-in did not complete','ng');
    }
    return;
  }
  await refreshAntLogin();
  setAntStatus('sign-in timed out — try again','ng');
}
async function loadProv(){
  // Explicit selection: don't pre-select a provider from the server's (env-derived) default —
  // the user must consciously pick one, so the #provider placeholder stays until they do. The
  // per-provider map is cached so renderProv can pre-fill each provider's own values on pick (BE-0183).
  const d=await getJSON('/api/provider',{});
  provState=d.providers||{};
  $('#ai-language').value=d.language||'auto';  // AI output language (BE-0188); blank env = auto
  renderProv();
}
// ---- Claude reachability (BE-0101): the record/crawl surfaces degrade gracefully when Claude
// can't be reached — the tabs read disabled and each view shows an inline explanation naming what
// is missing with a pointer to Settings, instead of only failing on click. Flips live as soon as a
// key is saved / a provider is picked (saveSettings re-runs this). Availability is data from
// /api/provider (claudeAvailable / claudeHint), so the three surfaces never disagree.
async function refreshAiAvailability(){
  const d=await getJSON('/api/provider',{});
  const ok=d.claudeAvailable!==false, hint=d.claudeHint||'set an API key, configure Bedrock, or sign in with `ant auth login`.';
  aiAvailable=ok;  // the triage panel's opt-in Claude toggle reads this (BE-0147)
  const ta=$('#triage-ai');if(ta)ta.disabled=!ok;  // reflect live if a triage panel is open
  document.querySelectorAll('.subtab[data-view="record"],.subtab[data-view="crawl"]').forEach(t=>t.classList.toggle('disabled',!ok));
  [['#rec-aigate','#rec-go'],['#crawl-aigate','#crawl-go']].forEach(([gate,btn])=>{
    const g=$(gate);
    if(g){g.hidden=ok;if(!ok)g.innerHTML='<b>This needs Claude.</b> '+esc(hint)+' <button class="link" type="button" data-open-settings>Open Settings</button>';}
    const b=$(btn);if(b)b.disabled=!ok||!!b.dataset.legBlocked;
  });
}
// One delegated listener: the gate banner's "Open Settings" button is re-created on every refresh.
document.addEventListener('click',e=>{if(e.target.closest('[data-open-settings]'))openSettings('ai');});
// ---- Settings: one Save persists the provider; the API key saves on every path but Bedrock ----
async function saveSettings(){
  const provider=$('#provider').value,body={provider};
  if(!provider){setSettingsStatus('select an AI provider','ng');return}  // explicit choice required
  // The reasoning effort applies to any provider that supports it; the general model override applies
  // to the non-Bedrock providers (Bedrock keeps its own prefixed id). Blank clears either.
  body.effort=$('#ai-effort').value;
  body.language=$('#ai-language').value;  // AI output language (BE-0188); auto clears the override
  if(provider==='bedrock'){
    body.region=$('#bedrock-region').value.trim();
    body.model=$('#bedrock-model').value.trim();
    if(!body.model){setSettingsStatus('enter a Bedrock model id','ng');return}
  }else{
    body.aiModel=$('#ai-model').value.trim();
  }
  setSettingsStatus('saving…','');
  const d=await postJSON('/api/provider',body,{error:'request failed'});
  if(d.error){setSettingsStatus(d.error,'ng');return}
  // Remember this provider's just-saved values locally so switching away and back keeps them (BE-0183),
  // matching the per-provider slot the server now holds.
  provState[provider]={model:body.model||body.aiModel||'',effort:body.effort||'',region:body.region||''};
  if(provider==='api-key'){  // only the api-key provider needs the key (Bedrock uses AWS creds, ant uses its OAuth token)
    const v=$('#apikey').value.trim();
    if(v){
      let k;try{k=await postKey(v)}catch(e){k={error:'request failed'}}
      if(k.error){setSettingsStatus(k.error,'ng');return}
      $('#apikey').value='';keyState={set:true,masked:k.masked||''};renderKey();
    }
  }
  if(provider==='claude-code'){  // optional headless credential; blank leaves an interactive login in place (BE-0215)
    const v=$('#cctoken').value.trim();
    if(v){
      let t;try{t=await postCcTok(v)}catch(e){t={error:'request failed'}}
      if(t.error){setSettingsStatus(t.error,'ng');return}
      $('#cctoken').value='';ccTokState={set:true,masked:t.masked||''};renderCcTok();
    }
  }
  // persisted: true = durably saved; false = save failed (won't survive restart); null = session-only
  // (hosted deployment, no durable store). Only false warrants a warning (BE-0184).
  if(d.persisted===false){setSettingsStatus('active for this session, but could not be saved — it will reset on restart','ng');}
  else{setSettingsStatus('saved','ok');}
  refreshAiAvailability();  // a just-saved key / provider can flip the record/crawl gate live
  // The ant sign-in button reads the *server-side* active provider (d.provider==='ant'), which only
  // becomes ant once the save lands; refresh it now so "Signed in ✓" reflects the save without
  // waiting for the modal to reopen or the dropdown to toggle.
  if(provider==='ant')refreshAntLogin();
}
// ---- Admin › Server (BE-0318): a read-only view of the running server's resolved configuration, read
// each time the Admin screen opens (the server config doesn't change without a restart). Rows are
// built with the same innerHTML+esc pattern as the masked-field renders; host paths are absent from
// the payload on a hosted deployment (BE-0108), so those rows simply don't render there.
function srvRow(key,valHtml){return '<div class="srvrow"><span class="srvkey">'+esc(key)+'</span><span class="srvval">'+valHtml+'</span></div>'}
function loadServerInfo(){
  const host=$('#serverinfo-rows');if(!host)return;
  return getJSON('/api/server',{}).then(d=>{
    if(!d||!d.mode){host.innerHTML='<div class="fshint">Server info is unavailable.</div>';return}
    let h='';
    h+=srvRow('Deployment mode','<code>'+esc(d.mode)+'</code>');
    if(d.version)h+=srvRow('Version','v'+esc(d.version));
    // Bound config: the path locally, "(hosted — path hidden)" when hosted, or the no-config note.
    if(d.hasConfig){
      const cfg='config' in d?('<code>'+esc(d.config)+'</code>'):'<span class="muted">(hosted &mdash; path hidden)</span>';
      h+=srvRow('Config',cfg);
    }else{h+=srvRow('Config','<span class="muted">no config bound</span>')}
    // Config source: the Git provenance stamp when the config came from Git, else a local/upload
    // note. Mirrors the config-view provenance line (host/owner/repo @ ref → sha) for consistency.
    const src=d.configSource;
    if(src&&src.repo){
      let s='<code>'+esc([src.host,src.owner,src.repo].filter(Boolean).join('/'))+'</code>';
      if(src.ref)s+=' @ <code>'+esc(src.ref)+'</code>';
      if(src.sha)s+=' &rarr; <code>'+esc(String(src.sha).slice(0,12))+'</code>';
      h+=srvRow('Config source',s);
    }else if(d.hasConfig){h+=srvRow('Config source','<span class="muted">local file / upload</span>')}
    if(Array.isArray(d.backends)&&d.backends.length)h+=srvRow('Backends','<code>'+esc(d.backends.join(', '))+'</code>');
    if('runsDir' in d)h+=srvRow('Runs directory','<code>'+esc(d.runsDir)+'</code>');
    if('baselinesDir' in d)h+=srvRow('Baselines directory','<code>'+esc(d.baselinesDir)+'</code>');
    if(typeof d.retentionDays==='number')h+=srvRow('Trash retention',d.retentionDays>0?(d.retentionDays+' days'):'<span class="muted">disabled</span>');
    const c=d.concurrency||{};
    // cap() returns only digits or the literal "unlimited", so the row needs no escaping.
    const cap=v=>(typeof v==='number'&&v>0)?String(v):'unlimited';
    h+=srvRow('Max concurrent runs',cap(c.total)+' total &middot; '+cap(c.perUser)+' / user &middot; '+cap(c.perOrg)+' / org');
    // iOS test runner (BE-0292/BE-0318): the one row whose absence silently blocks every iOS
    // Simulator run — shown "deployed / not deployed", with the build toolchain when known and a note
    // when the bound config overrides the runner (so the bundle isn't what would run).
    const ios=d.iosRunner||{};
    let iosHtml;
    if(ios.bundled){
      let s='<span class="ok">deployed</span>';
      const bi=ios.buildInfo;
      if(bi&&(bi.xcode||bi.sdk)){
        const parts=[];if(bi.xcode)parts.push('Xcode '+esc(bi.xcode));if(bi.sdk)parts.push('SDK '+esc(bi.sdk));
        s+=' <span class="muted">(built against '+parts.join(' / ')+')</span>';
      }
      iosHtml=s;
    }else{iosHtml='<span class="muted">not deployed</span>'}
    if(ios.override)iosHtml+=' <span class="muted">&mdash; config sets an explicit testRunner</span>';
    h+=srvRow('iOS test runner',iosHtml);
    host.innerHTML=h;
  });
}
// A shortcut into one Settings entry (the AI gate's banner names the AI entry): it shows that entry
// at once, even below phone width where the header button shows the list first.
function openSettings(section){openScreen('settings',section,{detail:true})}
$('#provider').addEventListener('change',renderProv);
$('#settingssave').addEventListener('click',saveSettings);
$('#ant-login').addEventListener('click',antLogin);
async function chooseConfig(path){
  const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({path})});
  const d=await r.json();
  if(d.error){$('#fslist').innerHTML='<li class="muted">'+esc(d.error)+'</li>';return}
  setCfgName(d.config,true);closeFs();await loadShared();
}
// From-Git picker (BE-0063): POST the github:… spec; the server materializes the checkout, binds
// its config, and repoints its cwd there. Errors (a bad spec, a fetch/auth failure) show inline.
async function chooseGitConfig(){
  const git=$('#gitspec').value.trim();
  const err=$('#gitsrcerr');err.hidden=true;
  if(!git){err.textContent='Enter a github:owner/repo[@ref][:path] spec.';err.hidden=false;return}
  // Store any freshly-entered credential first (BE-0224), so the in-process fetch below can read it.
  const cred=$('#gitcred').value.trim();
  if(cred && !await storeGitCred(cred,err))return;
  const r=await fetch('/api/config',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({git})});
  const d=await r.json();
  if(d.error){err.textContent=d.error;err.hidden=false;return}
  setCfgName(d.config,true);closeFs();await loadShared();
}
$('#gitload').addEventListener('click',chooseGitConfig);
$('#gitspec').addEventListener('keydown',e=>{if(e.key==='Enter')chooseGitConfig()});

// ---- shared data: targets, scenarios, simulators (used by both views) ----
async function loadShared(){
  targets=await getJSON('/api/targets',[]);
  // A rebind changes which partition is the default, and can introduce a label the switcher has
  // never listed — so rebuild it alongside the target list every bind reloads (BE-0404 unit 4).
  loadLabels();
  // The cross-target comparison (BE-0226, repointed by BE-0404) only means something with more than
  // one target to compare, so its tab tracks the bound config's target count — a single-target
  // config never shows it, exactly as a single-config serve never showed the earlier version.
  const mtab=document.querySelector('[data-group="insights"] [data-view="metrics"]');if(mtab)mtab.hidden=targets.length<2;
  // each target carries its primary backend (data-backend) so the UI shows only that platform's device controls
  const opts=targets.map(a=>{const n=typeof a==='string'?a:a.name,b=typeof a==='string'?'':(a.backend||'');
    return `<option value="${esc(n)}" data-backend="${esc(b)}">${esc(n)}</option>`;}).join('');
  $('#target').innerHTML=opts;$('#rec-target').innerHTML=opts;$('#crawl-target').innerHTML=opts;$('#au-target').innerHTML=opts;$('#cov-target').innerHTML=opts;
  applyLegGate();
  syncPlatform('#panel-run','#target');
  syncPlatform('#panel-record','#rec-target');
  syncPlatform('#panel-crawl','#crawl-target');
  syncPlatform('#panel-author','#au-target');
  replayCodegen.sync();  // offer the emit valid for the (re)loaded Replay target
  await loadScenarios();
  if(!$('#view-authoring').hidden)authorRefresh();
  refreshAiAvailability();  // a newly-bound config's ai.keyEnv can change reachability
  loadScenarioSecrets();  // a newly-bound config declares its own `secrets:` — refresh the panel (BE-0274)
}
// ---- Missing legs of a composed bind (BE-0552): a config can bind before its scenarios and binary
// arrive. `/api/targets` reports, per target, which job kinds that blocks and why — the same
// derivation the server's dispatch gate uses, so a control never reads active for a job the server
// would refuse. The reason sits beside the button with a link back to Compose & load.
// `off` is a control's own reason to be disabled when no leg blocks it, so clearing a block restores
// that state instead of enabling the button outright.
const LEG_CONTROLS=[
  {select:'#target',btn:'#go',kind:()=>($('#fanout')&&$('#fanout').checked)?'run-set':'run'},
  {select:'#rec-target',btn:'#rec-go',kind:()=>'record',off:()=>!aiAvailable},
  {select:'#rec-target',btn:'#rec-run',kind:()=>'run',off:()=>!$('#rec-yaml').value.trim()},
  {select:'#crawl-target',btn:'#crawl-go',kind:()=>'crawl',off:()=>!aiAvailable},
];
function applyLegGate(){
  LEG_CONTROLS.forEach(c=>{
    const sel=$(c.select),btn=$(c.btn);if(!sel||!btn)return;
    const t=(Array.isArray(targets)?targets:[]).find(x=>typeof x!=='string'&&x.name===sel.value);
    const why=(t&&t.blocked&&t.blocked[c.kind()])||'';
    let note=document.getElementById(btn.id+'-leg');
    if(!why){
      if(btn.dataset.legBlocked){
        delete btn.dataset.legBlocked;btn.removeAttribute('title');
        if(!btn.classList.contains('running'))btn.disabled=!!(c.off&&c.off());
      }
      if(note)note.hidden=true;
      return;
    }
    btn.dataset.legBlocked=why;btn.disabled=true;btn.title=why;
    if(!note){note=document.createElement('div');note.id=btn.id+'-leg';note.className='ai-gate';note.dataset.testid=btn.id.replace(/^#/,'')+'.leg-gate';btn.insertAdjacentElement('beforebegin',note);}
    note.hidden=false;
    // textContent for the reason (it carries a target name from config), a button for the link.
    note.textContent=why+'. ';
    const link=document.createElement('button');link.type='button';link.className='link';link.dataset.openCompose='';link.textContent='Open Compose & load';
    note.appendChild(link);
  });
}
// A job that writes into the tree (Record, Save) can fill a leg the last `/api/targets` read reported
// missing, so re-derive the gate from the server instead of trusting a stale block.
// A failed read keeps the last known blocks: an empty list would read as "nothing is blocked" instead
// of "nothing is known", and the wipe would outlive this call.
async function refreshLegGate(){const next=await getJSON('/api/targets',null);if(Array.isArray(next))targets=next;applyLegGate();}
document.addEventListener('click',e=>{if(e.target.closest('[data-open-compose]'))openFs();});
['#target','#rec-target','#crawl-target'].forEach(sel=>{const el=$(sel);if(el)el.addEventListener('change',applyLegGate);});
{const fo=$('#fanout');if(fo)fo.addEventListener('change',applyLegGate);}
// Scenarios come from the selected target's configured dir, so reload when the Replay target changes.
async function loadScenarios(){
  const target=$('#target').value;
  scnFiles=target?await getJSON('/api/scenarios?target='+encodeURIComponent(target),[]):[];
  $('#scn').innerHTML=scnFiles.map(s=>`<option value="${esc(s.path)}">${esc(s.file)}</option>`).join('');
  showInfo();replayAudit();syncFanOutForm();
}
$('#target').addEventListener('change',()=>{loadScenarios();replayCodegen.sync();replayCodegen.reset();});
async function loadSims(){
  sims=await getJSON('/api/simulators',[]);
  // One checklist template for both multi-select pickers — Replay and Crawl differ only in the
  // checkbox class and change handler.
  const simChecklist=(el,cls,onChange)=>{
    el.innerHTML=sims.length?sims.map(s=>`<label><input type="checkbox" class="${cls}" value="${esc(s.udid)}"><span class="dot ${s.booted?'ok':'off'}" title="${s.booted?'booted':'shut down'}"></span><span>${esc(s.name)}</span><span class="rt">${esc(s.runtime)}${s.booted?'':' · off'}</span></label>`).join(''):'<div class="empty">no simulators found</div>';
    el.querySelectorAll('.'+cls).forEach(c=>c.addEventListener('change',onChange));
  };
  // Replay: multi-select checkboxes (parallel pool).
  simChecklist($('#sims'),'simck',onSimChange);
  // Crawl: multi-select checkboxes too (a parallel pool sharing one screen map — BE-0064).
  simChecklist($('#crawl-sims'),'crawl-simck',onCrawlSimChange);
  // Record: single-device dropdown ("booted" = whatever is already up).
  const single='<option value="booted">booted (already up)</option>'+sims.map(s=>`<option value="${esc(s.udid)}">${esc(s.name)} · ${esc(s.runtime)}${s.booted?'':' · off'}</option>`).join('');
  $('#rec-device').innerHTML=single;
}

// ---- theme editor (BE-0191 unit 6): modal form generated from the token contract ----
// (Re)build the editor form from the token contract. Called on every open — the form's inputs are
// replaced wholesale (innerHTML), so their `input` listeners live on the fresh elements and never
// stack. The modal's *static* buttons are wired once at page load (see the bottom of this file), so
// re-opening the editor cannot duplicate their listeners.
async function initThemeEditor(){
  // An error-shaped fallback, so a failure can't read as "the contract is empty": an empty
  // {colors,transitions} would otherwise mean either "server returned nothing" or "request failed",
  // and the editor would silently render an empty form. `error` also makes getJSON hand through the
  // server's own message when the failing response carried one.
  const contract=await getJSON('/api/themecontract',{error:'unreachable',colors:{},transitions:{}});
  if(contract.error){setStatus($('#themestatus'),'contract not available','ng');return;}

  const htmlParts=[];
  // Reopen onto the saved local draft if one exists, so editing continues where it left off rather
  // than resetting to the contract defaults every open.
  const draft=readCustomDraft();

  // The name seeds the export filename, the `custom` picker entry, and the uploaded theme's id — so
  // the author names the theme here rather than it defaulting to a fixed "custom".
  htmlParts.push('<div class="setsection"><div class="setlabel">Theme</div>');
  htmlParts.push('<label class="keylabel" for="theme-name">name</label>');
  htmlParts.push(`<input type="text" id="theme-name" data-testid="theme.name" class="keyinput" value="${esc(draft&&draft.name||'')}" placeholder="e.g. Ocean">`);
  // Kind decides how the OS-scheme picker matches this theme once dropped in — a real property, not
  // cosmetic — so the author picks it rather than it being hardcoded.
  htmlParts.push('<label class="keylabel" for="theme-kind">kind</label>');
  htmlParts.push('<select id="theme-kind" data-testid="theme.kind" class="keyinput"><option value="dark">dark</option><option value="light">light</option></select>');
  htmlParts.push('</div>');

  // Color token inputs. A native color swatch only when the default is a plain hex, since it silently
  // coerces anything else (e.g. --scrim's rgba(...)) to #000000; a non-hex color (rgba/hsl) gets a
  // text input so its value round-trips untouched.
  if(Object.keys(contract.colors||{}).length>0){
    htmlParts.push('<div class="setsection"><div class="setlabel">Colors</div>');
    for(const[token,meta] of Object.entries(contract.colors||{})){
      const val=meta.default||'';
      htmlParts.push(`<label class="keylabel" for="${esc(token)}">${esc(token)}</label>`);
      if(/^#[0-9a-fA-F]{6}$/.test(val)){
        htmlParts.push(`<input type="color" id="${esc(token)}" value="${esc(val)}" class="theme-color" data-token="${esc(token)}">`);
      }else{
        htmlParts.push(`<input type="text" id="${esc(token)}" value="${esc(val||'#ffffff')}" class="theme-color" data-token="${esc(token)}" placeholder="e.g. rgba(0,0,0,.5)">`);
      }
    }
    htmlParts.push('</div>');
  }

  // Motion token inputs (text: durations, easing, and keyframe names are all free-form CSS values).
  if(Object.keys(contract.transitions||{}).length>0){
    htmlParts.push('<div class="setsection"><div class="setlabel">Motion</div>');
    for(const[token,meta] of Object.entries(contract.transitions||{})){
      const val=meta.default||'';
      const type=meta.type||'unknown';
      const ph=type==='duration'?'e.g. 0.18s':type==='easing'?'e.g. cubic-bezier(.4,0,.2,1)':'keyframe name';
      htmlParts.push(`<label class="keylabel" for="${esc(token)}">${esc(token)}</label>`);
      htmlParts.push(`<input type="text" id="${esc(token)}" value="${esc(val)}" class="theme-motion" data-token="${esc(token)}" placeholder="${ph}">`);
    }
    htmlParts.push('</div>');
  }

  // Type, spacing, and shape tokens (BE-0553): plain CSS lengths, so text inputs in their own sections.
  for(const[group,label] of [['typography','Type'],['spacing','Spacing'],['shape','Shape']]){
    const entries=Object.entries(contract[group]||{});
    if(entries.length===0)continue;
    htmlParts.push(`<div class="setsection"><div class="setlabel">${label}</div>`);
    for(const[token,meta] of entries){
      htmlParts.push(`<label class="keylabel" for="${esc(token)}">${esc(token)}</label>`);
      htmlParts.push(`<input type="text" id="${esc(token)}" value="${esc(meta.default||'')}" class="theme-scale" data-token="${esc(token)}" placeholder="e.g. 0.5rem">`);
    }
    htmlParts.push('</div>');
  }

  $('#themecontent').innerHTML=htmlParts.join('');
  // Overlay the saved draft's kind + token values onto the freshly built form (which defaulted to the
  // contract), so reopening resumes the draft rather than discarding it.
  if(draft){
    if(draft.kind)$('#theme-kind').value=draft.kind;
    for(const[k,v] of Object.entries(draft.tokens||{})){const el=document.getElementById(k);if(el)el.value=v;}
    applyThemePreview(collectThemeTokens());
  }
  document.querySelectorAll('#themecontent [class^="theme-"]').forEach(el=>el.addEventListener('input',()=>applyThemePreview(collectThemeTokens())));
}

// The saved local draft ({tokens,name,kind}) or null. A parse/quota failure degrades to "no draft"
// rather than throwing — the editor still opens on the contract defaults.
function readCustomDraft(){
  try{const s=localStorage.getItem('bajutsu-custom-theme-draft');return s?JSON.parse(s):null;}catch(e){return null;}
}

// The current form's token values, keyed by token name.
function collectThemeTokens(){
  const tokens={};
  document.querySelectorAll('#themecontent [class^="theme-"]').forEach(el=>{tokens[el.dataset.token]=el.value;});
  return tokens;
}
// The author's chosen kind (defaults to dark if the form isn't built yet).
function currentThemeKind(){const s=$('#theme-kind');return s?s.value:'dark';}

// A token name/value that can't break out of the `:root{ … }` rule it's interpolated into. A theme
// is operator-trusted (drop-in / their own upload — BE-0191), so this isn't a security boundary; it
// stops a malformed *imported* value (a stray `{`/`}`/`;`) from silently corrupting the whole preview
// stylesheet. The token name must be a plain custom property; the value carries no rule-delimiters.
const safeThemeToken=(k,v)=>/^--[\w-]+$/.test(k)&&!/[{};]/.test(v);

// Apply live preview: inject or update a <style> block with the edited token values.
function applyThemePreview(tokens){
  let styleEl=$('#theme-editor-preview');
  if(!styleEl){
    styleEl=document.createElement('style');
    styleEl.id='theme-editor-preview';
    document.head.appendChild(styleEl);
  }
  const rules=Object.entries(tokens).filter(([k,v])=>safeThemeToken(k,v)).map(([k,v])=>`${k}:${v};`).join('');
  styleEl.textContent=`:root{${rules}}`;
}

// The author's chosen name (empty if the form isn't built yet).
function currentThemeName(){const el=$('#theme-name');return el?el.value.trim():'';}

// Save the edited theme to localStorage as a local draft, then surface it as the `custom` picker
// entry and switch to it — so "Save to Local Draft" makes the look immediately selectable.
function saveThemeLocal(){
  const draft={tokens:collectThemeTokens(),name:currentThemeName()||'custom',kind:currentThemeKind()};
  try{localStorage.setItem('bajutsu-custom-theme-draft',JSON.stringify(draft))}catch(e){
    setStatus($('#themestatus'),'failed to save (quota exceeded?)','ng');return;
  }
  surfaceCustomDraft();
  applyTheme('custom',true);
  setStatus($('#themestatus'),'saved to local draft','ok');
}

// Export theme as a CSS file that round-trips with the drop-in format (manifest comment + block).
// The id (its `[data-theme]` selector and filename stem) is the slug of the name — the same id the
// server derives on upload — so an exported file, dropped into --themes, discovers under that id.
function exportTheme(){
  const tokens=collectThemeTokens(),kind=currentThemeKind(),name=currentThemeName()||'custom';
  const id=slugTheme(name)||'custom';
  // Mirror the server's manifest-name guard (upload_theme): strip `*/` and newlines/CR so a name
  // can't close the comment early or introduce its own field line, and emit kind before name so the
  // authoritative kind wins the parser's unanchored first-match `kind:` search.
  const manifest=`/* bajutsu-theme\nkind: ${kind}\nname: ${name.replace(/\*\//g,'').replace(/[\r\n]/g,' ').trim()||id}\n*/\n`;
  const css=`[data-theme="${id}"]{\n${Object.entries(tokens).filter(([k,v])=>safeThemeToken(k,v)).map(([k,v])=>`  ${k}: ${v};`).join('\n')}\n}\n`;
  const blob=new Blob([manifest+css],{type:'text/css'});
  const url=URL.createObjectURL(blob);
  const a=document.createElement('a');
  a.href=url;a.download=`${id}-theme.css`;a.click();
  URL.revokeObjectURL(url);
}

// Upload the edited theme to the serve instance's --themes dir (BE-0191 unit 6, part 2). The server
// slugs the name into the id, composes the canonical file, and rescans — so it becomes a discoverable
// drop-in on the next load. Only wired when the instance was started with --themes (see below).
async function uploadTheme(){
  const name=currentThemeName();
  if(!name){setStatus($('#themestatus'),'a theme name is required to upload','ng');return;}
  const res=await postJSON('/api/theme',{name:name,kind:currentThemeKind(),tokens:collectThemeTokens()},{error:'upload failed'});
  if(res&&res.ok)setStatus($('#themestatus'),'uploaded'+(res.overwritten?' (overwritten)':'')+' — reload to see it in the picker','ok');
  else setStatus($('#themestatus'),(res&&res.error)||'upload failed','ng');
}

// Import a theme file: parse the [data-theme] block, populate the form, and preview. Values that a
// native color input rejects are reported rather than silently dropped, so an invalid file fails
// loudly instead of appearing to import while leaving those swatches unchanged.
function importThemeFile(){
  const file=$('#themeimport-input').files[0];
  if(!file){return;}
  const reader=new FileReader();
  reader.onerror=()=>setStatus($('#themestatus'),'failed to read file','ng');
  reader.onload=e=>{
    try{
      const match=e.target.result.match(/\[data-theme="[^"]+"\]\s*{([^}]*)}/);
      if(!match){setStatus($('#themestatus'),'invalid theme file (no [data-theme] rule)','ng');return;}
      const tokens={};
      for(const line of match[1].split(';')){
        const idx=line.indexOf(':');
        if(idx>0){const k=line.slice(0,idx).trim();if(k.startsWith('--'))tokens[k]=line.slice(idx+1).trim();}
      }
      const rejected=[],unknown=[];
      for(const[k,v] of Object.entries(tokens)){
        const el=document.getElementById(k);
        if(!el){unknown.push(k);continue;}  // token in the file has no form field (older export or typo)
        el.value=v;
        if(el.value.toLowerCase()!==v.toLowerCase()&&el.type==='color')rejected.push(k);  // the color input coerced/dropped it
      }
      applyThemePreview(collectThemeTokens());
      const msgs=[];
      if(rejected.length)msgs.push('invalid value for '+rejected.join(', '));
      if(unknown.length)msgs.push('unknown token(s): '+unknown.join(', '));
      if(msgs.length)setStatus($('#themestatus'),'imported; '+msgs.join('; '),'ng');
      else setStatus($('#themestatus'),'imported','ok');
    }catch(e){
      setStatus($('#themestatus'),'import failed','ng');
    }
  };
  reader.readAsText(file);
}

// ---- one-time wiring (page load) ----
// The modal's static controls are wired exactly once; only the generated form inputs are rebuilt
// (and re-listened) per open, so reopening the editor never stacks duplicate button listeners.
$('#opentheme').addEventListener('click',()=>{initThemeEditor();openModal($('#thememodal'));});
$('#themeclose').addEventListener('click',()=>closeModal($('#thememodal')));
// Dismiss on a backdrop click, like every other modal (this one was missing it).
$('#thememodal').addEventListener('click',e=>{if(e.target===$('#thememodal'))closeModal($('#thememodal'))});
$('#themesave-local').addEventListener('click',saveThemeLocal);
$('#themeexport').addEventListener('click',exportTheme);
$('#themeimport-input').addEventListener('change',importThemeFile);
$('#themeimport').addEventListener('click',()=>$('#themeimport-input').click());
// The "Upload to Server" button ships hidden; reveal + wire it only when the instance was started
// with --themes (there's a directory to write into), signaled by the server-set writable flag.
if(window.__bajutsuThemesWritable){$('#themesave-upload').hidden=false;$('#themesave-upload').addEventListener('click',uploadTheme);}

// Public surface the other section modules import. `state`, `scnFiles`, `aiAvailable` are already
// exported at their declarations above; everything here is a plain shared helper or orchestrator.
export {
  copyShareLink, switchOrg,
  $, setBusy, cancelJob, streamJob, appendLine, esc, setStatus, getJSON, postJSON, startJob,
  FETCH_ERROR, isFetchError, unavailableReason,
  renderGradeBadge, wireDoctor, NARROW_MQ, prefersReducedMotion, motionOff, initTheme,
  openModal, closeModal, showView, loadConfig, loadVersion, setCfgName, closeFs,
  loadShared, loadScenarios, loadSims, refreshAiAvailability, storeGitCred, refreshLegGate,
  restoreRun, purgeRun, wireHistoryList, labelParam, loadLabels, setLabelChoice,
  openScreen, screenSectionsChanged,
};
