// serve.core.mjs — the one small shared module of the serve Web UI (BE-0560 unit 4, rule 8):
// the login fetch wrapper, the JSON fetch helpers, the cross-panel mutable state (`state`), job
// and run-delete helpers, the modal/sheet helpers, the shared data loaders, and the view /
// list-and-detail framework. The pure helpers live in serve.pure.mjs, appearance and motion in
// serve.theme.mjs, and the Settings/Admin sections in serve.settings.mjs.
//
// Core imports no section module. A section registers the entry points the framework dispatches
// to (its view loaders, the Author hooks, the Settings entry reads) in `sectionHooks` at its own
// module scope, and showView / loadConfig / loadShared dispatch through that registry — so the
// import graph among the serve.*.mjs modules is acyclic (test_module_graph.py proves it), where
// core and the sections used to form a cycle that was safe only because every cross-module
// binding was read at call time. serve.author.mjs is the entry module the page loads; it imports
// every section, so the registry is complete before any dispatch happens.
import {latest, jobErrorLine, esc, writeResult, FETCH_ERROR, isFetchError, failedJSON, gradeSummary, GRADE_CLASS, DR_GRADE_CLASS, doctorFindings, cfgIsContainer, cfgScalar, cfgScalarClass} from './serve.pure.mjs';
import {parseScreenQuery, screenQuery, shareUrl, stashReturnQuery, viewQuery} from './serve.share.mjs';
import {prefersReducedMotion, motionOff, playEnter} from './serve.theme.mjs';

// The view-loader registry: section name is not needed — each entry point's name is unique across
// sections, so one flat map serves every dispatch. Sections call registerHooks at module scope.
// Dispatch goes through hook(), never an optional call on the map: a name no section registered
// is a wiring bug, and it must throw here instead of silently skipping the view's loader.
// test_module_graph.py scrapes both name sets and asserts every dispatch names a registration.
export const sectionHooks={};
export function registerHooks(hooks){Object.assign(sectionHooks,hooks);}
export function hook(name){const fn=sectionHooks[name];if(!fn)throw new Error('unregistered section hook: '+name);return fn;}

// ---- login: a request 401s when the server requires auth. If GitHub OAuth is configured, send the
// browser through it; otherwise prompt for the shared token, POST /api/login (which sets an HttpOnly
// session cookie), then reload. No-op on an open server (BE-0051 token; BE-0015 7b-2 OAuth). ----
const _bjFetch=window.fetch.bind(window);
let _bjLoginShown=false;
// Set while the signed-out screen is up: every request is answered here as a 401, so polling loops
// stop reaching the server and no new token prompt opens over the screen.
let _bjHalted=false;
window.fetch=async(...a)=>{
  if(_bjHalted)return new Response('{"error":"signed out"}',{status:401});
  const r=await _bjFetch(...a);
  if(r.status===401 && !/\/api\/log(in|out)/.test(String(a[0]))) _bjLogin();
  return r;
};
// Set by the Account screen's Sign out (serve.account.mjs). The page that follows must not send the
// browser straight back through GitHub, which would approve an already-authorized app and sign the
// user in again, so it waits for an explicit Sign in.
const _BJ_SIGNED_OUT='bj-signed-out';
function _bjShowSignedOut(){
  _bjHalted=true;
  const el=document.createElement('div');
  el.setAttribute('data-testid','signedout');
  el.style.cssText='position:fixed;inset:0;z-index:9999;display:flex;flex-direction:column;align-items:center;justify-content:center;gap:1em;background:Canvas;color:CanvasText';
  el.innerHTML='<div>You are signed out.</div><button class="cfgbtn" type="button" data-testid="signedout.signin">Sign in</button>';
  el.querySelector('button').addEventListener('click',()=>{
    try{sessionStorage.removeItem(_BJ_SIGNED_OUT);}catch{/* storage may be blocked or corrupt: keep the default */}
    el.remove();_bjLoginShown=false;_bjHalted=false;_bjLogin();
  });
  document.body.appendChild(el);
}
async function _bjLogin(){
  if(_bjLoginShown)return; _bjLoginShown=true;
  let signedOut=false;
  try{signedOut=sessionStorage.getItem(_BJ_SIGNED_OUT)==='1';}catch{/* storage may be blocked or corrupt: keep the default */}
  if(signedOut){_bjShowSignedOut();return;}
  // When OAuth is configured, /api/oauth/login 302s to GitHub; detect that (without following it)
  // and navigate there. A non-redirect (404) means OAuth is off — fall back to the token prompt.
  try{
    const probe=await _bjFetch('/api/oauth/login',{redirect:'manual'});
    if(probe.type==='opaqueredirect'||probe.status===302){
      stashReturnQuery(()=>sessionStorage,location.search);  // the callback lands on `/` (BE-0544)
      window.location='/api/oauth/login';return;
    }
  }catch{/* no sign-in probe: fall through to the token prompt */}
  const t=prompt('This bajutsu server requires a token:');
  if(!t){_bjShowSignedOut();return;}
  _bjFetch('/api/login',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({token:t})})
    .then(r=>{if(r.ok){location.reload()}else{_bjLoginShown=false;alert('invalid token')}})
    .catch(()=>{_bjLoginShown=false});
}

const $=s=>document.querySelector(s);
// Cross-panel mutable state. A plain `export let` gives importers a read-only live binding, so state
// that another module *reassigns* (panels drives the record/replay jobs; serve.tiling.mjs sets the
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
  try{
    const res=await fetch('/api/jobs/'+id+'/cancel',{method:'POST'});
    // A refusal (404: the job is not in the caller's orgs; BE-0425) would otherwise leave the button on "Stopping…".
    if(!res.ok){stop.disabled=false;stop.textContent=res.status===404?'Job not reachable':'Stop failed'}
    // Accepted is not stopped: the job ends once its worker hears of the cancel and reports.
    else stop.textContent='Stop requested, waiting for worker…';
  }catch{stop.disabled=false;stop.textContent='Stop failed'}
}
// Live-stream a job's log over SSE (BE-0015): a `log` event per line, then one `done` event with
// the job's final view. A reconnect resumes after the last line received; a `reset` event means the
// server could not, and sends the whole log again, so the caller empties its pane. Returns the EventSource so a restart can close it. Replaces 1s polling.
// onNotice receives a queued job's no-worker notice (BE-0449): its text while no worker can take
// the job, then null once one does. onArtifact receives a live artifact snapshot the job's worker
// posted ({name, data}, or {name, truncated} once the job's live budget is spent) — crawl's
// growing screen map (BE-0449 unit 8). onFatal runs once when the browser gives up on the stream
// (a refused or untracked job), so the caller can drop its busy state.
function streamJob(id,onLog,onDone,onHuman,onNotice,onArtifact,onFatal){
  const es=new EventSource('/api/jobs/'+id+'/events');
  es.addEventListener('log',e=>onLog(e.data));
  es.addEventListener('notice',e=>{if(onNotice)onNotice(JSON.parse(e.data).notice)});
  es.addEventListener('artifact',e=>{if(onArtifact)onArtifact(JSON.parse(e.data))});
  // A "needs human" turn (BE-0179): the paused record's serialized request. Only record wires
  // onHuman; run/crawl never emit it.
  es.addEventListener('human-request',e=>{if(onHuman)onHuman(JSON.parse(e.data))});
  es.addEventListener('done',e=>{es.close();onDone(JSON.parse(e.data))});
  // The server answers 404 before the first frame for a job outside the caller's orgs (BE-0425),
  // and the same 404 once it no longer tracks the id at all (a restart, another replica). An
  // EventSource retries forever, so a stream the browser gave up on ends here, without naming a
  // cause it cannot tell apart. onFatal lets the caller return its panel to idle: no `done` frame
  // will ever arrive to do it.
  es.addEventListener('error',()=>{
    if(es.readyState!==EventSource.CLOSED)return;
    if(onNotice)onNotice('The live log stopped: this job is not reachable from this server.');
    if(onFatal)onFatal();
  });
  return es;
}
// A log pane grows by one text node per animation frame: rewriting `textContent` per line costs more
// the longer the run is. Each batch's node joins the pane empty, at once, so a caller that clears
// the pane also detaches the lines still waiting for it.
const logPanes=new WeakMap();  // pane -> {follow, node, lines}
function appendLine(el,line){
  let pane=logPanes.get(el);
  if(!pane){
    pane={follow:true,node:null,lines:[]};logPanes.set(el,pane);
    // The pane follows the newest line until the reader scrolls up, and again once back at the bottom.
    // A scroll event can arrive after the pane is hidden, and a box with no layout reads as at the bottom.
    el.addEventListener('scroll',()=>{if(el.clientHeight)pane.follow=el.scrollHeight-el.scrollTop-el.clientHeight<8});
  }
  if(pane.node&&pane.node.parentNode===el){pane.lines.push(line);return;}
  const first=!el.hasChildNodes();
  if(first)pane.follow=true;  // an empty pane is a new log
  const node=el.appendChild(document.createTextNode(''));
  const lines=[first?line:'\n'+line];
  pane.node=node;pane.lines=lines;
  requestAnimationFrame(()=>{
    if(pane.node===node)pane.node=null;
    if(node.parentNode!==el)return;
    node.data=lines.join('\n');
    if(pane.follow)el.scrollTop=el.scrollHeight;
  });
}
// A hidden tab polls nothing: `fn` waits until the tab is shown again, then runs at once.
function whenVisible(fn){
  if(!document.hidden){fn();return}
  const shown=()=>{if(document.hidden)return;document.removeEventListener('visibilitychange',shown);fn()};
  document.addEventListener('visibilitychange',shown);
}
// `setInterval` for a read nobody sees while the tab is hidden, with a refresh as it comes back.
function pollWhileVisible(fn,ms){
  setInterval(()=>{if(!document.hidden&&!_bjHalted)fn()},ms);
  document.addEventListener('visibilitychange',()=>{if(!document.hidden)fn()});
}
function setStatus(el,t,c){el.textContent=t;el.className='status '+c}
// A job that never produced a run (a missing environment, a lost worker) says why only in its result.
function showJobError(j,el){const line=jobErrorLine(j);if(line&&el)appendLine(el,line)}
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
// Every write with a body goes through here and resolves, never rejects: the body on success, else
// an object whose `error` says why (see writeResult). The body of a refusal is kept, since callers render
// the server's specific reason and some read other fields of it. `unsent` marks a request that got no
// answer at all, for a caller whose server-side session may still be open.
async function sendRequest(url,init,failure){
  let res,body=null;
  try{res=await fetch(url,init)}catch(e){return {error:failure,unsent:true}}
  // `unreadable`: an answer with no JSON body, such as a proxy's error page, says nothing about
  // what the server did with the request.
  try{body=await res.json()}catch(e){return {...writeResult(res.ok,res.status,null,failure),unreadable:true}}
  return writeResult(res.ok,res.status,body,failure);
}
function sendJSON(url,method,body,failure='request failed'){
  const init=body===undefined?{method}
    :{method,headers:{'Content-Type':'application/json'},body:JSON.stringify(body)};
  return sendRequest(url,init,failure);
}
// `failure` is what an unanswered or unexplained refusal reads as.
function postJSON(url,body,failure){return sendJSON(url,'POST',body,failure)}
// A file sent as the raw request body.
function postFile(url,file,type){
  return sendRequest(url,{method:'POST',headers:{'Content-Type':type},body:file},'upload failed');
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
// Soft-delete, restore, and purge all key on the run id alone (`delete_run` is org-scoped by id and
// type-agnostic), so — like the bulk-delete route — one /api/runs route serves both regular and
// crawl runs, and the three actions stay symmetric.
function softDeleteRun(id){return sendJSON('/api/runs/'+encodeURIComponent(id),'DELETE')}
function restoreRun(id){return postJSON('/api/runs/'+encodeURIComponent(id)+'/restore',{})}
function purgeRun(id){return sendJSON('/api/runs/'+encodeURIComponent(id)+'?purge=true','DELETE')}
function bulkDeleteRuns(ids){return postJSON('/api/runs/bulk-delete',{ids})}
// Confirm + soft-delete one row, then reload the caller's list. `noun` (e.g. 'run'/'crawl') only
// changes the confirm wording — shared by every history list so that wording and error handling
// (fail loudly via alert, rather than silently dropping the row) live in one place.
// The collections that hold any of `ids` (BE-0574), through the section hook the evidence library
// registers; none when no collection screen is wired.
function heldBy(ids){
  const f=sectionHooks.collectionsHolding,h=sectionHooks.heldRunsNote;
  return (h?h(ids):'')+(f?f(ids):'');
}
// ---- holds (BE-0594): a hold or a protected collection keeps every purge away from a run. The server
// enforces the role on each call; these only ask and report. ----
// The lock a held run or a protected collection carries in every list; '' for an unheld one.
function lockBadge(title,testid){
  return title?`<span class="bj-badge" data-testid="${esc(testid)}" title="${esc(title)}">&#128274; held</span>`:'';
}
// Ask for the reason a hold or a protection requires; null when the person cancels.
function askReason(what,current){
  const reason=window.prompt(`Why ${what}? (1 to 500 characters)`,current||'');
  return reason===null?null:reason.trim();
}
// What a release re-enables, for its confirmation: a run already past the window goes at once.
function releaseWarning(){
  return retentionDays>0
    ?`A run that has been in the Trash for more than ${retentionDays} day${retentionDays===1?'':'s'} is permanently removed at the next sweep.`
    :'An admin can then permanently delete the run.';
}
async function placeHold(id,current){
  const reason=askReason(`keep run ${id}`,current);
  if(reason===null)return false;
  const d=await postJSON('/api/runs/'+encodeURIComponent(id)+'/hold',{reason});
  if(d&&d.error)window.alert('Hold failed: '+d.error);
  return true;
}
async function releaseHold(id){
  if(!window.confirm(`Release the hold on run ${id}?\n\n${releaseWarning()}`))return false;
  const d=await sendJSON('/api/runs/'+encodeURIComponent(id)+'/hold','DELETE');
  if(d&&d.error)window.alert('Release failed: '+d.error);
  return true;
}
async function confirmSoftDelete(id,{noun,reload}){
  if(!window.confirm(`Move ${noun} ${id} to Trash?\n\nIt is ${trashWindowNote()}.${heldBy([id])}`))return;
  const d=await softDeleteRun(id);
  if(d&&d.error)window.alert('Delete failed: '+d.error);
  reload();
}
async function confirmBulkDelete(ids,{noun,reload,selector}){
  if(!window.confirm(`Move ${ids.length} ${noun}${ids.length===1?'':'s'} to Trash?\n\nThey are ${trashWindowNote()}.${heldBy(ids)}`))return;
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
// A running job's ids survive a reload in sessionStorage, which is per tab: the page reattaches its
// log and Stop to them. A blocked or full storage only means a reload forgets the job.
function saveJob(key,data){try{sessionStorage.setItem('bj-job:'+key,JSON.stringify(data))}catch{/* a reload forgets it */}}
function savedJob(key){try{return JSON.parse(sessionStorage.getItem('bj-job:'+key))}catch{return null}}
function forgetJob(key){try{sessionStorage.removeItem('bj-job:'+key)}catch{/* nothing was stored */}}
// Shared skeleton for the run / record / crawl / triage "start" buttons (BE-0202): close any live stream,
// flip the button busy, POST the request, and on a clean {jobId} hand the stream to streamJob. The
// button goes busy before anything is awaited and a call made while it is busy changes nothing, so
// one button never owns two jobs. The per-panel pane clearing stays at each call site (done before
// calling this — it varies by panel). On any failure — a network drop, a non-JSON body, an {error}
// response, or a missing jobId — it resets the button, reports via setStatus, and returns null
// (failing loudly rather than leaving the button stuck spinning). On success it runs onStart(data)
// (so the caller can stash its jobId/runId/path) and returns the EventSource for the caller to hold
// for a later restart/cancel. onEnd runs when no `done` frame will come — a failed start, or a
// stream the browser gave up on — so the caller can drop its job refs there.
// `body` may be an async function, for work that must precede the POST while the button is already
// busy; it resolves to null (having reported why) to abandon the start. `status` may be a function
// returning the element, for a status line that body() brings onto the page.
//   o: {prev, btn, stop, busyLabel, status, url, body, onStart, onEnd, onLog, onReset, onDone, onHuman, onArtifact, key, resume}
// With `key`, the started job is remembered until it ends; `resume` is such a remembered start, which
// reattaches to its job instead of posting one.
async function startJob(o){
  if(o.btn.classList.contains('running'))return o.prev;
  if(o.prev)o.prev.close();
  setBusy(o.btn,o.stop,true,o.busyLabel);
  const say=(text,cls)=>{const el=typeof o.status==='function'?o.status():o.status;if(el)setStatus(el,text,cls)};
  const forget=()=>{if(o.key)forgetJob(o.key);};
  const end=()=>{forget();setBusy(o.btn,o.stop,false);if(o.onEnd)o.onEnd();};
  const fail=msg=>{say(msg,'ng');end();return null;};
  say('','run');
  let data=o.resume;
  if(!data){
    try{
      const body=typeof o.body==='function'?await o.body():o.body;
      if(!body){end();return null;}
      say('','run');
      data=await postJSON(o.url,body);
    }catch(e){return fail('request failed');}  // the caller's body builder threw
    if(data.error)return fail(data.error);
    if(!data.jobId)return fail('no job started');  // a success naming no job can't stream
  }
  if(o.key)saveJob(o.key,data);
  if(o.onStart)o.onStart(data);
  const done=j=>{forget();o.onDone(j);};
  const es=streamJob(data.jobId,o.onLog,done,o.onHuman,n=>say(n||'',n?'ng':'run'),o.onArtifact,end);
  if(o.onReset)es.addEventListener('reset',o.onReset);
  return es;
}
// Run `fn` once at a time per `key`: a repeat while it is in flight is dropped, and `btn` (when the
// action has one) is disabled meanwhile and comes back however `fn` ends.
const inFlight=new Set();
async function once(key,btn,fn){
  if(inFlight.has(key))return;
  inFlight.add(key);if(btn)btn.disabled=true;
  try{return await fn();}
  finally{inFlight.delete(key);if(btn)btn.disabled=false;}
}

// ---- determinism audit badge (BE-0145): shared by the Author editor and the Replay views ----
// The audit returns one report per scenario in a file; the badge shows the file's worst grade and
// its overall id-based selector ratio. Read-only and AI-free — it never gates a run.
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
      const d=await postJSON('/api/doctor',{target});
      if(my!==seq)return;  // a newer check superseded this one
      if(d.error){setStatus(status,d.error,'ng');return;}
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


// ---- sidebar: present or absent ----
// The sidebar lists the parts of the screen on view (Evidence's runs and crawls, Run's three modes).
// A screen with no parts hides it and gives its column back; there is nothing to collapse.
const SIDEBAR_GROUPS=new Set(['evidence','run']);
function sidebarForView(group){
  document.documentElement.dataset.side=SIDEBAR_GROUPS.has(group)?'1':'0';
}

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
    // or when the token opts the enter animation out (--motion-view-enter:none → animationend never fires).
    if(!prefersReducedMotion()&&!motionOff('--motion-view-enter')){
      view.classList.remove('pane-switching');void view.offsetWidth;view.classList.add('pane-switching');
      // End on the pane's own fade — guard e.target so an unrelated descendant animation (e.g. a
      // .running spinner bubbling up) doesn't strip the class early and cut the fade short.
      const done=e=>{if(!e.target.matches('[data-pane]'))return;view.removeEventListener('animationend',done);view.classList.remove('pane-switching');};
      view.addEventListener('animationend',done);
    }
  }));
});

// ---- focus for what is laid over the page: it moves in on open and goes back on close ----
const FOCUSABLE='button:not([disabled]),[href],input:not([disabled]),select:not([disabled]),textarea:not([disabled]),[tabindex]:not([tabindex="-1"])';
const focusables=el=>[...el.querySelectorAll(FOCUSABLE)].filter(n=>n.getClientRects().length);
const returnFocus=new WeakMap();
// Only when focus is still in what closed (or was dropped with it), so a close never steals it back.
function restoreFocus(el){
  const to=returnFocus.get(el);returnFocus.delete(el);
  const at=document.activeElement;
  if(to&&to.isConnected&&(!at||at===document.body||el.contains(at)))to.focus();
}
// A modal keeps Tab inside itself, and Escape presses its `data-escape-closes` button if it has one.
document.addEventListener('keydown',e=>{
  const modal=[...document.querySelectorAll('.modal')].filter(m=>!m.hidden&&!m.classList.contains('is-leaving')).pop();
  if(!modal)return;
  if(e.key==='Escape'){modal.querySelector('[data-escape-closes]')?.click();return;}
  if(e.key!=='Tab')return;
  const items=focusables(modal);if(!items.length)return;
  const first=items[0],last=items[items.length-1],at=document.activeElement;
  const wrap=!modal.contains(at)?first:e.shiftKey&&at===first?last:!e.shiftKey&&at===last?first:null;
  if(wrap){e.preventDefault();wrap.focus();}
});
// Close a modal with its leave animation, then hide it (and run an optional content-reset once the
// animation is done, so nothing blanks mid-fade). Hidden instantly under reduced motion or when
// --motion-modal-leave is none (no animationend would fire) — the dogfood path is the former.
function closeModal(el,cleanup){
  if(el.hidden){if(cleanup)cleanup();return;}
  // Abort (not just null) the controller so its animationend listener is *removed*. Nulling alone
  // left the listener attached after the close finished: it then fired again on the modal's next
  // animationend — the enter animation of the *next* open — and re-hid the just-reopened modal, so
  // every modal became un-openable a second time.
  const finish=()=>{el.classList.remove('is-leaving');el.hidden=true;restoreFocus(el);if(el._closeAbort){el._closeAbort.abort();el._closeAbort=null;}if(cleanup)cleanup();};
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
  const wasLeaving=el.classList.contains('is-leaving'),wasHidden=el.hidden;
  if(el._closeAbort){el._closeAbort.abort();el._closeAbort=null;}
  el.classList.remove('is-leaving');
  if(wasHidden)returnFocus.set(el,document.activeElement);
  el.hidden=false;
  if(wasLeaving)playEnter(el,'--motion-modal-enter');
  // Already open, focus is where the user left it.
  if(wasHidden||wasLeaving)focusables(el)[0]?.focus();
}

// ---- top-level Record / Replay / Crawl views ----
// Whether a config is bound: null until the boot read answers, so entering a view before it does
// never opens the dialog on a guess.
let configBound=null;
const CONFIG_VIEWS=new Set(['record','replay','crawl','authoring','coverage']);
// The global menu (BE-0555): Evidence, Run, Authoring, Insights, Trash, and Settings. Run groups three
// modes switched from the sidebar, and Insights lists its sections on the left: a leaf view is one
// `#view-<name>` pane, and `VIEW_GROUP` names the tab it sits under. Settings is a tab that opens a
// list-and-detail screen, and so does Admin, the one screen with no tab (see openScreen below).
const VIEW_GROUP={replay:'run',record:'run',crawl:'run',stats:'insights',flaky:'insights',coverage:'insights',metrics:'insights',usage:'insights'};
const LEAF_VIEWS=['record','replay','evidence','crawl','authoring','stats','flaky','usage','coverage','metrics','trash'];
// A group whose leaves share one container: Insights' five sections sit in one list-and-detail screen.
const GROUP_SCREENS=['insights'];
const SCREENS={settings:'Settings',account:'Account',admin:'Admin'};
// The full screen on view (settings / admin), or null on a daily view.
let activeScreen=null;
// The leaf a group's tab opens on, remembered so leaving and returning lands where the user was.
// A Map, because the view name can come from the address: it must never write an object property.
const groupLeaf=new Map([['run','replay'],['insights','stats']]);
// The leaf view on screen: the active top tab, resolved through its group's remembered leaf.
function currentView(){const v=document.querySelector('.toptab.active')?.dataset.view;return groupLeaf.get(v)||v;}
function showView(name){
  if(groupLeaf.has(name)){
    // A remembered leaf whose entry is hidden (Comparison after the config drops to one target)
    // falls back to the group's first visible entry, read off its switch so a new group needs no edit.
    const bar=document.querySelector('[data-group="'+name+'"]');
    const leaf=groupLeaf.get(name);
    const sub=bar&&bar.querySelector('[data-view="'+leaf+'"]');
    name=sub&&!sub.hidden?leaf:(bar&&bar.querySelector('[data-view]:not([hidden])')?.dataset.view)||leaf;
  }
  const group=VIEW_GROUP[name]||name;
  const prevGroup=document.querySelector('.toptab.active')?.dataset.view;
  if(VIEW_GROUP[name])groupLeaf.set(group,name);
  // A daily view replaces a screen the user was on, even when code (not Back) moved them there.
  closeSheet(true);
  const leavingScreen=activeScreen&&!SCREENS[name];
  if(!SCREENS[name])activeScreen=null;
  sidebarForView(group);
  // Leaving Settings or Admin by a tab unwinds the entries the screen pushed, so Back returns to the
  // view the user came from; the address it lands on is then dropped, so a reload opens the view on view.
  if(leavingScreen)unwindScreen();
  document.querySelectorAll('[data-screen]').forEach(b=>b.classList.toggle('active',b.dataset.screen===name));
  document.querySelectorAll('.toptab').forEach(t=>t.classList.toggle('active',(t.dataset.view||t.dataset.screen)===group));
  document.querySelectorAll('.subtabs').forEach(b=>{b.hidden=b.dataset.group!==group});
  document.querySelectorAll('.subtab').forEach(t=>t.classList.toggle('active',t.dataset.view===name));
  document.querySelectorAll('[data-group="insights"] [data-view]').forEach(t=>markSelected(t,t.dataset.view===name));
  LEAF_VIEWS.forEach(v=>{$('#view-'+v).hidden=v!==name});
  [...GROUP_SCREENS,...Object.keys(SCREENS)].forEach(g=>{$('#view-'+g).hidden=g!==group});
  // The incoming view animates in (enter-only: the outgoing one is hidden instantly, so two sibling
  // views never overlap in the flex column). The --motion-view-* tokens decide the motion.
  // Opening Insights from another tab animates the whole screen; a section switch inside it animates
  // only the section, so the list beside it stays still.
  const shown=$('#view-'+name);
  const entering=group==='insights'&&prevGroup!=='insights'?$('#view-insights'):shown;
  if(entering)playEnter(entering,'--motion-view-enter');
  hook('syncShareAddress')(name);
  if(!SCREENS[name])syncViewAddress(name);
  if(name==='evidence')hook('loadEvidence')();
  // The boot opens on the library without asking for a config (BE-0554), so a view that runs or
  // edits scenarios asks for one when it is entered with none bound.
  if(configBound===false&&CONFIG_VIEWS.has(name))openFs();
  if(name==='authoring')hook('authorInit')();
  if(name==='stats')hook('loadStats')();
  if(name==='flaky')hook('loadFlaky')();
  if(name==='usage')hook('loadUsage')();
  if(name==='coverage')hook('coverageInit')();
  if(name==='metrics')hook('loadMetrics')();
  if(name==='trash')hook('loadTrash')();  // BE-0239: list soft-deleted runs on entry
}
// A choice the user makes — a tab, a run — adds a history entry, so Back returns to what was on view.
// `change` writes the new address in place, as every sync below does; this then keeps the old one
// beneath it. A change that leaves the address alone adds nothing. Settings and Admin own their
// entries (openScreen), and a tab that leaves them unwinds instead.
function pushAddress(change){
  if(activeScreen){change();return}
  const before=location.href,state=history.state;
  change();
  const after=location.href;
  if(after===before)return;
  history.replaceState(state,'',before);
  history.pushState(null,'',after);
}
document.querySelectorAll('.toptab:not([data-screen]),.subtab').forEach(t=>t.addEventListener('click',()=>pushAddress(()=>showView(t.dataset.view))));
// Every daily view keeps its selection in the address: the tab, a Run mode or Insights section, the
// Authoring mode, and Evidence's list (that last one in serve.evidence.mjs, which also carries a run's
// share link). Written in place: pushAddress decides which changes earn a history entry, and Settings
// and Admin push their own (openScreen). `name` defaults to the leaf on screen.
export function syncViewAddress(name=currentView()){
  if(activeScreen||name==='evidence')return;
  const mode=document.querySelector('.modetab.active')?.dataset.mode;
  const q=viewQuery(name,{mode});
  if(q)history.replaceState(history.state,'',location.pathname+q);
}
// The Authoring mode switch lives in serve.author.mjs, whose setMode calls this once the mode has
// actually changed (a click, the boot default, or the Capture-unavailable fallback).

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
// An arrow move rewrites the entry in place, as it does on Settings.
wireList($('#view-insights .bj-md-list'),(i,{keyboard}={})=>keyboard?showView(i.dataset.view):pushAddress(()=>showView(i.dataset.view)));

// ---- Settings and Admin: full screens with an address ----
// Each section change goes through the browser's history, so the browser's Back steps back through the
// entries and then out to the view the user came from. history.state.bjScreen counts the entries this
// page pushed since entering, so choosing a tab of the global menu can pop them all in one step.
let screenPrev='evidence';      // the daily view the browser's Back returns to
let screenUnwinding=false;      // history.go is async: its popstate must not reopen the screen
let screenWanted=null;          // a section asked for but hidden for now (Orgs before its probe answers)
const screenSection={};         // the entry each screen last showed, so its tab reopens there rather than on the default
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
  screenSection[screen]=chosen;
  items.forEach(i=>markSelected(i,i===item));
  closeSheet(true);
  $('#view-'+screen).querySelectorAll(':scope>.bj-md-detail>[data-section-panel]').forEach(p=>{p.hidden=p.dataset.sectionPanel!==chosen});
  // The note that settings live in server memory belongs to the entries that hold such values.
  const memnote=$('#setmemnote');if(memnote)memnote.hidden=!(screen==='settings'&&(chosen==='ai'||chosen==='secrets'));
  if(chosen==='config'&&screen==='settings')enterConfigSection();
  if(chosen==='design')hook('loadDesign')();  // BE-0553: the token reference, painted from the live contract
  if(chosen==='orgs')hook('loadOrgs')();      // re-fetch so the page reflects an org another admin just changed
  if(chosen==='workers')hook('loadWorkers')(); // fetched on open, never polled (BE-0558)
  return chosen;
}
// What each screen reads when it opens: the server values it shows can change under it between visits.
function enterScreen(screen){
  if(screen==='settings')hook('enterSettings')();
  if(screen==='admin')hook('loadServerInfo')();
  if(screen==='account')hook('loadAccount')();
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
// Pop every entry the screen pushed. The entry it lands on can still carry the screen's address (an
// address opened directly), so the next popstate drops that address instead of reopening the screen.
function unwindScreen(){
  const d=screenDepth();
  if(d>0){screenUnwinding=true;history.go(-d);}
  else history.replaceState(null,'',location.pathname);
}
function leaveScreen(){
  const back=screenPrev;
  activeScreen=null;screenWanted=null;
  showView(back);
}
window.addEventListener('popstate',()=>{
  // Drop the address the pop lands on, then re-sync it for the view now shown: showView's own sync ran
  // on the entry this pop discards.
  if(screenUnwinding){screenUnwinding=false;history.replaceState(null,'',location.pathname);if(!$('#view-evidence').hidden)hook('syncShareAddress')('evidence');else syncViewAddress();return}
  const s=parseScreenQuery(location.search);
  const kept=history.state&&typeof history.state.bjDetail==='boolean'?history.state.bjDetail:!!(s&&s.section);
  if(s){openScreen(s.screen,s.section,{push:false,detail:kept});return}
  // A daily view's address says what was on it; one that names nothing leaves a screen as before.
  if(location.search){activeScreen=null;screenWanted=null;hook('restoreAddress')(location.search);return}
  if(activeScreen)leaveScreen();
});
document.querySelectorAll('[data-screen]').forEach(b=>b.addEventListener('click',()=>{
  if(activeScreen===b.dataset.screen)return;
  openScreen(b.dataset.screen,screenSection[b.dataset.screen]||null);
}));
['settings','account','admin'].forEach(screen=>wireList($('#view-'+screen).querySelector(':scope>.bj-md-list'),(i,{keyboard}={})=>{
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
// Whether this caller may release a hold or a protection (BE-0594), from the same read.
export let canRelease=false;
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
  canRelease=c.canRelease===true;
  // The library opens before its first poll, so an editor's Review toggle appears from this read.
  hook('syncReviewAccess')();
  setOrgBadge(c.actor,c.org,c.orgs);
  activeOrg=c.actor&&c.org?c.org:null;
  orgChoices=Array.isArray(c.orgs)?c.orgs:[];
  setCfgOrigin(c.actor&&c.org?c.configOrigin:null,c.org);
  // The bind modal says what a bind reaches only where the org actually remembers one: no org store
  // means nothing is inherited, and a member who may not administer orgs may not bind either.
  const note=$('#inheritnote');if(note)note.hidden=!(c.actor&&c.org&&capabilities.orgs&&capabilities.orgs.available);
  // Every capability consumer runs from here, not from the entry module's boot, so each reads a
  // block that has arrived (#1721). The Author tab may already have initialised — it re-applies on
  // its own lazy init too, so whichever of the two happens first, the other still lands.
  hook('applyCaptureCapability')();
  hook('loadOrgs')();
  hook('applyWorkersCapability')();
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
// the org still in force instead of showing one the server rejected. Unsaved Authoring edits are asked
// about before the server switches: asked at the reload, a refusal would leave the old org's file open
// in a session that now saves into the new one. Resolves false when the org did not change.
async function switchOrg(slug){
  const resync=async()=>{const c=await getJSON('/api/config',{hasConfig:false});setOrgBadge(c.actor,c.org,c.orgs)};
  if(!hook('authorConfirmDiscard')()){await resync();return false}
  const d=await postJSON('/api/org',{org:slug},'switch failed');
  // Re-read the boot payload and re-render the header alone, rather than re-running `loadConfig`:
  // its tail opens the "Open config" modal when no config is bound, so a refused switch would pop a
  // dialog over whatever the user was doing.
  if(d.error){alert(d.error);await resync();return false}
  await hook('authorDiscard')();  // agreed to above, so the reload does not ask again
  location.reload();
  return true;
}
// Set the nav's config-name label and reveal the "View" button only when a config is actually bound.
function setCfgName(text,hasConfig){if(hasConfig)configBound=true;$('#cfgname').textContent=text;$('#viewcfg').hidden=!hasConfig}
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
  if(d.parent!=null)h+=`<li class="dir" data-dir="${esc(d.parent)}"><button type="button"><span class="ic">&#8593;</span><span class="nm">..</span></button></li>`;
  h+=d.dirs.map(n=>`<li class="dir" data-dir="${esc(d.cwd+'/'+n)}"><button type="button"><span class="ic">&#128193;</span><span class="nm">${esc(n)}</span></button></li>`).join('');
  h+=d.files.map(n=>`<li class="file" data-file="${esc(d.cwd+'/'+n)}"><button type="button"><span class="ic">&#128196;</span><span class="nm">${esc(n)}</span></button></li>`).join('');
  $('#fslist').innerHTML=h||'<li class="muted">empty</li>';
  $('#fslist').querySelectorAll('li[data-dir]').forEach(li=>li.addEventListener('click',()=>browseFs(li.dataset.dir)));
  $('#fslist').querySelectorAll('li[data-file]').forEach(li=>li.addEventListener('click',()=>chooseConfig(li.dataset.file)));
}
// Binding a config happens on Settings > Config, where the sources sit inline. A view that needs a
// config and finds none sends the user there; once one binds, that user returns to the view they
// came from. Someone who navigated to Config themselves stays on it and sees the bound name.
let configGate=false,gatedFrom=null;
function openFs(){
  if(activeScreen==='settings'&&$('#view-settings [data-section="config"]').classList.contains('is-selected'))return;
  // Leaving the gate lands back on the view that raised it, so re-gating would trap the user (and push
  // another history entry on every Back): the gate fires once per view until a config actually binds.
  const from=currentView();
  if(gatedFrom===from)return;
  gatedFrom=from;configGate=true;openScreen('settings','config',{detail:true});
}
function closeFs(){if(configGate){configGate=false;if(activeScreen)leaveScreen();}}
// What the Config section reads each time it opens: the credential state, the file browser, and the
// artifact zones seeded from the bound composition.
function enterConfigSection(){$('#gitcred').value='';loadGitCred();hook('seedComposeFromCurrent')()}
$('#fsopen').addEventListener('click',()=>{openSheet('fsbrowse','Browse the server');browseFs('')});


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
  const d=await postJSON('/api/gitcredential',{value});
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

// ---- detail sheet: a panel from the right edge, laid over the content ----
// One sheet serves every detail view; `name` picks which `data-sheet-panel` it shows. It is laid over
// the content inside `.bj-sheet-host` (absolute, fixed only at the phone tier), so what is beneath keeps
// its width, and it closes by its button, Esc, or any change of screen or section.
function openSheet(name,title){
  const sh=$('#sheet');
  // The one host moves to the screen that opens it, so every list-and-detail screen shares the sheet.
  const screen=activeScreen&&$('#view-'+activeScreen);
  if(screen&&$('#sheet-host').parentElement!==screen)screen.append($('#sheet-host'));
  sh.querySelectorAll('[data-sheet-panel]').forEach(p=>{p.hidden=p.dataset.sheetPanel!==name});
  $('#sheet-title').textContent=title;
  const opening=sh.hidden||sh.classList.contains('is-leaving');
  if(sh.hidden)returnFocus.set(sh,document.activeElement);
  sh.classList.remove('is-leaving');
  sh.dataset.panel=name;
  document.documentElement.style.setProperty('--sheet-max',sheetMax()+'px');
  sh.hidden=false;
  if(opening)$('#sheet-close').focus();
  playEnter(sh,'--motion-view-enter');
}
// Closing slides the sheet back out before it is hidden. A reduced-motion setting, a token that turns
// the animation off, or `immediate` (the screen around it is about to be hidden, so no animationend
// would fire) hides it at once; a reopen mid-close wins.
function closeSheet(immediate){
  const sh=$('#sheet');
  if(sh.hidden||sh.classList.contains('is-leaving'))return;
  const finish=()=>{sh.classList.remove('is-leaving');sh.hidden=true;restoreFocus(sh);};
  if(immediate||prefersReducedMotion()||motionOff('--motion-modal-leave')){finish();return;}
  sh.classList.remove('is-entering');
  sh.classList.add('is-leaving');
  sh.addEventListener('animationend',e=>{if(e.target===sh&&sh.classList.contains('is-leaving'))finish()},{once:true});
}
$('#sheet-close').addEventListener('click',()=>closeSheet());
// The sheet's width is the user's to set: drag its left edge, or focus it and use the arrow keys (Home
// resets). The width is kept in the browser, so the next sheet opens as wide as the last was left.
const SHEET_W_KEY='bajutsu-sheet-w',SHEET_MIN=320,SHEET_DEFAULT=560;
// The sheet belongs to the content, so its host is the content pane's own grid cell: the global menu and
// the left list are outside it. The sheet never grows past the host.
const sheetBox=()=>{const r=$('#sheet-host').getBoundingClientRect();return {left:r.left,right:r.right}};
const sheetMax=()=>Math.floor((sheetBox().right-sheetBox().left)*.96);
function setSheetWidth(px,save=true){
  const w=Math.max(SHEET_MIN,Math.min(Math.max(SHEET_MIN,sheetMax()),Math.round(px)));
  document.documentElement.style.setProperty('--sheet-w',w+'px');
  if(save)try{localStorage.setItem(SHEET_W_KEY,String(w))}catch{/* storage may be blocked or full: the choice just does not persist */}
  return w;
}
try{const w=+localStorage.getItem(SHEET_W_KEY);if(w)document.documentElement.style.setProperty('--sheet-w',w+'px');}catch{/* storage may be blocked or corrupt: keep the default */}
(function(){
  const grip=$('#sheet-resize');
  // Pointer events with capture: the drag keeps following the pointer past the window edge or over
  // other content, and a touch screen drags it too.
  grip.addEventListener('pointerdown',e=>{
    if(e.button!==0)return;
    e.preventDefault();try{grip.setPointerCapture(e.pointerId)}catch{/* the drag works without pointer capture */}
    grip.classList.add('dragging');document.body.style.userSelect='none';document.body.style.cursor='col-resize';
  });
  grip.addEventListener('pointermove',e=>{if(grip.hasPointerCapture(e.pointerId))setSheetWidth(sheetBox().right-e.clientX,false)});
  const end=e=>{
    if(!grip.hasPointerCapture(e.pointerId))return;
    grip.releasePointerCapture(e.pointerId);
    grip.classList.remove('dragging');document.body.style.userSelect='';document.body.style.cursor='';
    setSheetWidth(sheetBox().right-e.clientX);
  };
  grip.addEventListener('pointerup',end);
  grip.addEventListener('pointercancel',end);
  grip.addEventListener('dblclick',()=>setSheetWidth(SHEET_DEFAULT));
  grip.addEventListener('keydown',e=>{
    const cur=$('#sheet').getBoundingClientRect().width;
    if(e.key==='ArrowLeft')setSheetWidth(cur+24);
    else if(e.key==='ArrowRight')setSheetWidth(cur-24);
    else if(e.key==='Home')setSheetWidth(SHEET_DEFAULT);
    else return;
    e.preventDefault();
  });
})();
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#sheet').hidden)closeSheet();});

// ---- view the loaded config: a structured key/value tree (or the raw YAML) + its Git origin ----
// Toggle between the collapsible structured tree and the raw YAML text.
function cfgViewMode(raw){
  $('#cfgviewtree').hidden=raw;$('#cfgviewbody').hidden=!raw;
  $('#cfgview-raw').classList.toggle('active',raw);
  $('#cfgview-structured').classList.toggle('active',!raw);
}
// Is `v` a container (object or array) that gets a collapsible node, vs a scalar leaf?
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
  if(d.error){prov.hidden=true;$('#cfgviewpath').textContent='';$('#cfgviewbody').textContent=d.error;$('#cfgview-structured').disabled=true;cfgViewMode(true);openSheet('cfgview','Loaded config');return;}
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
  openSheet('cfgview','Loaded config');
}
$('#viewcfg').addEventListener('click',()=>openCfgView());
$('#cfgview-structured').addEventListener('click',()=>cfgViewMode(false));
$('#cfgview-raw').addEventListener('click',()=>cfgViewMode(true));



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
    const b=$(btn);if(b)b.disabled=!ok||!!b.dataset.legBlocked||b.classList.contains('running');
  });
}
// Both pickers share one `once` key: a second pick must not rebind while the first is loading.
function chooseConfig(path){
  return once('config',null,async()=>{
    const d=await postJSON('/api/config',{path});
    if(d.error){$('#fslist').innerHTML='<li class="muted">'+esc(d.error)+'</li>';return}
    setCfgName(d.config,true);closeSheet();closeFs();await loadShared();
  });
}
// From-Git picker (BE-0063): POST the github:… spec; the server materializes the checkout, binds
// its config, and repoints its cwd there. Errors (a bad spec, a fetch/auth failure) show inline.
function chooseGitConfig(){
  return once('config',$('#gitload'),async()=>{
    const git=$('#gitspec').value.trim();
    const err=$('#gitsrcerr');err.hidden=true;
    if(!git){err.textContent='Enter a github:owner/repo[@ref][:path] spec.';err.hidden=false;return}
    // Store any freshly-entered credential first (BE-0224), so the in-process fetch below can read it.
    const cred=$('#gitcred').value.trim();
    if(cred && !await storeGitCred(cred,err))return;
    const d=await postJSON('/api/config',{git});
    if(d.error){err.textContent=d.error;err.hidden=false;return}
    setCfgName(d.config,true);closeFs();await loadShared();
  });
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
  hook('syncPlatform')('#panel-run','#target');
  hook('syncPlatform')('#panel-record','#rec-target');
  hook('syncPlatform')('#panel-crawl','#crawl-target');
  hook('syncPlatform')('#panel-author','#au-target');
  hook('authorRefresh')();  // even while hidden: the open file belongs to the previous config
  hook('replayCodegen').sync();  // offer the emit valid for the (re)loaded Replay target
  await loadScenarios();
  refreshAiAvailability();  // a newly-bound config's ai.keyEnv can change reachability
  hook('loadScenarioSecrets')();  // a newly-bound config declares its own `secrets:` — refresh the panel (BE-0274)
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
// A superseded load resolves with the newer one, so a caller that awaits it and then sets #scn finds
// the options it asked for.
let scnLoad=null;
const scenarioTurn=latest(),simulatorTurn=latest();
function loadScenarios(){return scnLoad=readScenarios()}
async function readScenarios(){
  const current=scenarioTurn();
  const target=$('#target').value;
  const files=target?await getJSON('/api/scenarios?target='+encodeURIComponent(target),[]):[];
  if(!current())return scnLoad;
  scnFiles=files;
  const picked=$('#scn').value;
  $('#scn').innerHTML=scnFiles.map(s=>`<option value="${esc(s.path)}">${esc(s.file)}</option>`).join('');
  if(scnFiles.some(s=>s.path===picked))$('#scn').value=picked;
  hook('showInfo')();hook('replayAudit')();hook('syncFanOutForm')();
}
$('#target').addEventListener('change',()=>{loadScenarios();hook('replayCodegen').sync();hook('replayCodegen').reset();});
async function loadSims(){
  const current=simulatorTurn();
  const list=await getJSON('/api/simulators',[]);
  if(!current())return;
  sims=list;
  // One checklist template for both multi-select pickers — Replay and Crawl differ only in the
  // checkbox class and change handler.
  const simChecklist=(el,cls,onChange)=>{
    const picked=new Set([...el.querySelectorAll('.'+cls+':checked')].map(c=>c.value));
    el.innerHTML=sims.length?sims.map(s=>`<label><input type="checkbox" class="${cls}" value="${esc(s.udid)}"><span class="dot ${s.booted?'ok':'off'}" title="${s.booted?'booted':'shut down'}"></span><span>${esc(s.name)}</span><span class="rt">${esc(s.runtime)}${s.booted?'':' · off'}</span></label>`).join(''):'<div class="empty">no simulators found</div>';
    el.querySelectorAll('.'+cls).forEach(c=>{c.checked=picked.has(c.value);c.addEventListener('change',onChange)});
  };
  // Replay: multi-select checkboxes (parallel pool).
  simChecklist($('#sims'),'simck',e=>hook('onSimChange')(e));
  // Crawl: multi-select checkboxes too (a parallel pool sharing one screen map — BE-0064).
  simChecklist($('#crawl-sims'),'crawl-simck',e=>hook('onCrawlSimChange')(e));
  // Record: single-device dropdown ("booted" = whatever is already up).
  const single='<option value="booted">booted (already up)</option>'+sims.map(s=>`<option value="${esc(s.udid)}">${esc(s.name)} · ${esc(s.runtime)}${s.booted?'':' · off'}</option>`).join('');
  const device=$('#rec-device').value;
  $('#rec-device').innerHTML=single;
  if(sims.some(s=>s.udid===device))$('#rec-device').value=device;
}

// Public surface the other section modules import. `state`, `scnFiles`, `aiAvailable` are already
// exported at their declarations above; everything here is a plain shared helper or orchestrator.
export {
  copyShareLink, switchOrg,
  $, setBusy, cancelJob, saveJob, savedJob, forgetJob, streamJob, appendLine, whenVisible, pollWhileVisible, showJobError, esc, setStatus, getJSON, sendJSON, postJSON, postFile, startJob, once,
  FETCH_ERROR, isFetchError, unavailableReason,
  renderGradeBadge, wireDoctor,
  openModal, closeModal, openSheet, closeSheet, showView, loadConfig, loadVersion, setCfgName, closeFs,
  loadShared, loadScenarios, loadSims, refreshAiAvailability, storeGitCred, refreshLegGate,
  lockBadge, askReason, releaseWarning, placeHold, releaseHold,
  restoreRun, purgeRun, wireHistoryList, pushAddress, labelParam, loadLabels, setLabelChoice,
  openScreen, screenSectionsChanged,
};

// ---- Debug mode: outlines of every element, colored by nesting depth ----
// An outline (not a border) leaves every size and position alone. The depth is the element's distance
// from <body>, which a child-combinator chain expresses, so a style sheet built once colors the page
// without walking the DOM; the hue steps 52 degrees per level, so neighbours differ and 7 levels wrap.
(function initDebugOutlines(){
  const KEY='bajutsu-debug-outlines',DEPTHS=24,HUES=7;
  const hue=d=>Math.round((d%HUES)*360/HUES);
  const color=d=>`hsl(${hue(d)} 90% 52%)`;
  let sel='body',css='';
  for(let d=0;d<DEPTHS;d++){
    css+=`html.dbg-outlines ${sel}{outline:1px solid ${color(d)};outline-offset:-1px}\n`;
    sel+='>*';
  }
  const st=document.createElement('style');st.id='dbg-outline-style';st.textContent=css;document.head.appendChild(st);
  const box=$('#dbg-outlines');if(!box)return;
  const apply=on=>{document.documentElement.classList.toggle('dbg-outlines',on);box.checked=on};
  let on=false;try{on=localStorage.getItem(KEY)==='1';}catch{/* storage may be blocked or corrupt: keep the default */}
  apply(on);
  box.addEventListener('change',()=>{apply(box.checked);try{localStorage.setItem(KEY,box.checked?'1':'0')}catch{/* storage may be blocked or full: the choice just does not persist */}});
  const leg=$('#dbg-legend');
  if(leg)for(let i=0;i<HUES;i++){const li=document.createElement('li');li.style.borderLeftColor=color(i);li.textContent='depth '+(i+1)+(i===HUES-1?' (then repeats)':'');leg.appendChild(li);}
})();
