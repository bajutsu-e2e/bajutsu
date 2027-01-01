// serve.runset.mjs — the Replay tab's fan-out toggle and its run-set panel (BE-0465, BE-0484).
// A serve.*.mjs section module (BE-0247). Fan-out turns the Run form into a run-set: Run posts the
// chosen scenarios to /api/run-set, the server routes each job to any worker serving the target's
// platform, and the panel tracks one row per dispatched job. Off leaves the single-run form untouched.
import {
  $, esc, postJSON, setStatus, setBusy, streamJob, appendLine, whenVisible, showJobError, scnFiles, hook, registerHooks, saveJob, savedJob, forgetJob,
} from './serve.core.mjs';
import {component} from './serve.components.mjs';

const POLL_MS=2000;
// Consecutive failed status reads before a row stops polling and reads `unknown`.
const MAX_POLL_ERRORS=5;
// The open run-set: its rows, the pending poll timer, and the one row whose log is streaming.
let runSet=null;

function fanOut(){return $('#fanout').checked;}
// Re-derive the form from the toggle: called on its change and after every scenario-list load, so
// the multi-select always lists what the target's scenario dir holds.
function syncFanOutForm(){
  $('#view-replay').classList.toggle('fanout',fanOut());
  syncRunSetLive();
  renderScenarioChoices();
}
function runSetLive(){return !!runSet&&runSet.rows.some(r=>!r.terminal);}
// The panel shows in fan-out alone, except while a fan-out still runs: its rows and Stop all stay in view.
function syncRunSetLive(){$('#view-replay').classList.toggle('runset-live',runSetLive());}
function renderScenarioChoices(){
  const sel=$('#scns'),kept=new Set([...sel.selectedOptions].map(o=>o.value));
  sel.innerHTML=scnFiles.map(s=>`<option value="${esc(s.file)}"${kept.has(s.file)?' selected':''}>${esc(s.file)}</option>`).join('');
  sel.disabled=$('#all-scns').checked;
}
// Always explicit names: an omitted list would let the server re-list the dir at dispatch, and a
// file saved in between would shift every later row onto the wrong scenario.
function chosenScenarios(){
  return $('#all-scns').checked?scnFiles.map(s=>s.file):[...$('#scns').selectedOptions].map(o=>o.value);
}
async function dispatchRunSet(){
  const scenarios=chosenScenarios(),status=$('#status');
  if(!scenarios.length){setStatus(status,'pick at least one scenario','ng');return;}
  // A new fan-out replaces the panel, which would orphan the running rows and their Stop all.
  if(runSetLive()){setStatus(status,'a run-set is still running — Stop all or wait','ng');return;}
  setBusy($('#go'),$('#stop'),true,'Dispatching…');setStatus(status,'','run');
  const d=await postJSON('/api/run-set',{target:$('#target').value,scenarios},{error:'request failed'});
  setBusy($('#go'),$('#stop'),false);
  if(d.error){setStatus(status,d.error,'ng');return;}
  if(!Array.isArray(d.jobIds)){setStatus(status,'no jobs started','ng');return;}
  setStatus(status,`dispatched ${d.jobIds.length} of ${scenarios.length}`,'run');
  // The server queues every scenario, in request order, or none (BE-0484), so the ids pair with the
  // names by position.
  const rows=d.jobIds.map((id,i)=>({id:String(id),name:scenarios[i]}));
  saveJob('runset',{groupId:d.groupId,rows});
  openRunSet(rows);
  hook('clearRunSetReport')();  // a run set opens its reports row by row
}

function rowHtml(r){
  return `<li class="rs-row" data-job="${esc(r.id)}" data-testid="replay.runset-row">`
    +`<div class="rs-head">${component('link-button').render('normal',{label:r.name,cls:'rs-toggle',action:'toggle',testid:'replay.runset-toggle',expanded:false})}`
    +component('status-pill').render('running',{label:'dispatched',testid:'replay.runset-status'})
    +`${component('link-button').render('normal',{label:'report',cls:'rs-report',action:'report',testid:'replay.runset-report',hidden:true})}</div>`
    +`<div class="subhint rs-detail" data-testid="replay.runset-detail" hidden></div>`
    +`<pre class="out rs-log" data-testid="replay.runset-log" hidden></pre></li>`;
}
function openRunSet(rows){
  closeRunSet();
  const list=$('#runset-rows');
  list.innerHTML=rows.map(rowHtml).join('');
  runSet={rows:rows.map((r,i)=>({...r,el:list.children[i],view:null,terminal:false})),timer:null,open:null};
  $('#runset-empty').hidden=true;
  const stop=$('#runset-stop');stop.disabled=false;stop.textContent=stop.dataset.idle;
  syncRunSetLive();
  tick(runSet);
}
function closeRunSet(){
  if(!runSet)return;
  clearTimeout(runSet.timer);closeStream(runSet);runSet=null;
  syncRunSetLive();
}
// A worker's failure payload is {ok:false,error} with no status, so it ends a row as `done` does.
function isTerminal(v){return v.status==='done'||v.ok===false||!!v.error;}
function rowState(v){
  if(!v)return ['dispatched','run'];
  if(v.cancelled)return v.status==='done'?['cancelled','ng']:['cancelling…','run'];
  if(v.status==='done')return v.ok?['passed','ok']:['failed','ng'];
  if(v.ok===false||v.error)return ['failed','ng'];
  return [v.notice?'waiting for a worker':'running','run'];
}
function renderRow(row){
  const v=row.view,[label,cls]=row.lost?['unknown','ng']:rowState(v),el=row.el;
  // The status is the catalog's pill: rowState's ok/ng/run classes name its pass/fail/running states.
  const st=el.querySelector('.bj-pill');st.textContent=label;st.className='bj-pill '+({ok:'is-pass',ng:'is-fail',run:'is-running'}[cls]||'');
  const detail=row.pollError||row.cancelError||(v&&(v.error||v.notice))||'',d=el.querySelector('.rs-detail');
  d.textContent=detail;d.hidden=!detail;
  el.querySelector('.rs-report').hidden=!(v&&v.runId);
  syncRunSetLive();
}
function applyView(row,v){
  row.pollErrors=0;row.pollError='';row.lost=false;
  row.view=v;row.terminal=isTerminal(v);if(row.terminal)row.cancelError='';renderRow(row);
}
// A failed read is shown on the row and retried; MAX_POLL_ERRORS in a row end it as `unknown`, so a
// job the server can no longer report on never reads `running` forever.
function pollFailed(set,row,why){
  if(set!==runSet)return;
  row.pollErrors=(row.pollErrors||0)+1;
  row.lost=row.pollErrors>=MAX_POLL_ERRORS;row.terminal=row.lost;
  row.pollError=`status check failed: ${why}${row.lost?'':' — retrying'}`;
  renderRow(row);
}
async function pollRow(set,row){
  let res,v;
  try{res=await fetch('/api/jobs/'+encodeURIComponent(row.id)+'?lines=0');v=await res.json();}
  catch(e){pollFailed(set,row,(e&&e.message)||'network error');return;}
  if(set!==runSet)return;
  if(res.ok&&v&&typeof v==='object'){applyView(row,v);return;}
  // A 404 means this server never registered the job (a restart, or another replica), not that it
  // failed: a worker may still run it, so the row ends `unknown` and stays cancellable (DB-backed).
  if(res.status===404){
    row.pollErrors=0;row.lost=true;row.terminal=true;
    row.pollError='this server no longer tracks the job (restart or another replica); its state is unknown';
    renderRow(row);return;
  }
  pollFailed(set,row,'HTTP '+res.status);
}
async function tick(set){
  await Promise.all(set.rows.filter(r=>!r.terminal).map(r=>pollRow(set,r)));
  if(set!==runSet)return;
  // A lost row may still run somewhere, so Stop all stays clickable while one is listed.
  if(set.rows.every(r=>r.terminal)){forgetJob('runset');const stop=$('#runset-stop');stop.textContent=stop.dataset.idle;if(!set.rows.some(r=>r.lost))stop.disabled=true;return;}
  set.timer=setTimeout(()=>whenVisible(()=>{if(set===runSet)tick(set)}),POLL_MS);
}
function closeStream(set){
  if(!set.open)return;
  const {row,es}=set.open;es.close();set.open=null;
  row.el.querySelector('.rs-log').hidden=true;
  row.el.querySelector('.rs-toggle').setAttribute('aria-expanded','false');
}
// One stream at a time: opening a row closes the previous one, so the panel holds at most one
// EventSource however many rows it lists. The stream replays the log from its first line.
function toggleRow(set,row){
  const wasOpen=set.open&&set.open.row===row;
  closeStream(set);
  if(wasOpen)return;
  const log=row.el.querySelector('.rs-log');log.textContent='';log.hidden=false;
  row.el.querySelector('.rs-toggle').setAttribute('aria-expanded','true');
  const es=streamJob(row.id,line=>appendLine(log,line),v=>{showJobError(v,log);if(set===runSet)applyView(row,v);});
  es.addEventListener('reset',()=>{log.textContent='';});
  set.open={row,es};
}
function onRowClick(e){
  const set=runSet,li=e.target.closest('li[data-job]');
  if(!set||!li)return;
  const row=set.rows.find(r=>r.id===li.dataset.job);if(!row)return;
  const act=e.target.closest('[data-action]');if(!act)return;
  if(act.dataset.action==='toggle')toggleRow(set,row);
  else if(act.dataset.action==='report'&&row.view&&row.view.runId)hook('setReport')(row.view.runId,row.view.ok);
}
// The cancel's refusal, or '' when it was accepted. The shared cancel helper swallows a refusal, so
// Stop all posts its own and reports each failure on its row.
async function cancelRow(row){
  let res,v=null;
  try{res=await fetch('/api/jobs/'+encodeURIComponent(row.id)+'/cancel',{method:'POST'});}
  catch(e){return (e&&e.message)||'network error';}
  try{v=await res.json();}catch{/* no JSON body: the HTTP status below names the refusal */}
  if(!res.ok)return (v&&v.error)||'HTTP '+res.status;
  return v&&v.error?String(v.error):'';
}
async function stopAll(){
  const set=runSet;if(!set)return;
  const stop=$('#runset-stop');stop.disabled=true;stop.textContent='Stopping…';
  // A lost row's state is unknown, so it is cancelled too rather than assumed finished.
  const rows=set.rows.filter(r=>!r.terminal||r.lost);
  const errs=await Promise.all(rows.map(cancelRow));
  if(set!==runSet)return;
  rows.forEach((r,i)=>{r.cancelError=errs[i]?`cancel failed: ${errs[i]}`:'';renderRow(r);});
  const failed=rows.filter((r,i)=>errs[i]);
  if(!failed.length){if(!runSetLive())stop.textContent=stop.dataset.idle;return;}
  setStatus($('#status'),`Stop all: ${failed.length} of ${rows.length} cancel${rows.length===1?'':'s'} failed — try again`,'ng');
  stop.disabled=false;stop.textContent=stop.dataset.idle;
}

function initRunSet(){
  // One delegated listener per event type on the Replay view (BE-0560 unit 3, rule 4): clicks
  // dispatch on data-action (Stop all, and the rows through onRowClick), changes on the two
  // fan-out checkboxes by id. The change listener captures: Triage's Apply & re-run dispatches a
  // non-bubbling `change` on #fanout (serve.panels.mjs), which a bubble-phase listener on the
  // view would never see.
  const view=$('#view-replay');
  view.addEventListener('click',e=>{
    if(e.target.closest('[data-action="stop-all"]')){stopAll();return;}
    if(e.target.closest('#runset-rows'))onRowClick(e);
  });
  view.addEventListener('change',e=>{
    if(e.target.id==='fanout')syncFanOutForm();
    else if(e.target.id==='all-scns')$('#scns').disabled=$('#all-scns').checked;
  },true);
  // Reattach to the run-set a reload left running in this tab.
  const saved=savedJob('runset');
  if(saved)openRunSet(saved.rows);
}

registerHooks({syncFanOutForm, fanOut, dispatchRunSet});

export {initRunSet, syncFanOutForm, fanOut, dispatchRunSet};
