// serve.panels.mjs — the Record / Replay / Triage / bundle-upload panels of the serve Web UI.
// A serve.*.mjs section module (BE-0247); imports its shared helpers and cross-panel state from
// serve.core.mjs. Its body only defines; every top-level listener is wired by initPanels(), which
// the entry module (serve.author.mjs) calls after all sections evaluate. Cross-panel mutable state
// (the record/replay job ids, the selected run, the Run-result show/hide hooks) lives on the shared
// `state` object rather than module-level lets, since more than one module writes it.
import {
  $, esc, getJSON, isFetchError, FETCH_ERROR, postJSON, setStatus, setBusy, cancelJob, appendLine, showJobError, startJob, savedJob, once,
  openModal, closeModal, showView, renderGradeBadge, setCfgName, closeFs, loadShared, loadScenarios, loadSims, refreshLegGate,
  state, scnFiles, aiAvailable, hook, registerHooks,
  restoreRun, purgeRun, retentionDays, canRelease, lockBadge, releaseHold, labelParam, setLabelChoice, copyShareLink,
} from './serve.core.mjs';
import {component} from './serve.components.mjs';
import {triageFixState, latest} from './serve.pure.mjs';
import {holdLines, isHeld} from './serve.compare.mjs';

// ---- Record: author a scenario from a goal ----
async function recDone(j){
  state.recPoll=null;state.recJobId=null;setBusy($('#rec-go'),$('#rec-stop'),false);hideHandoffPanel();syncRecActions();
  showJobError(j,$('#rec-out'));
  if(j.cancelled){setStatus($('#rec-status'),'cancelled','ng');return}
  setStatus($('#rec-status'),j.ok?'authored ✓':'failed', j.ok?'ok':'ng');
  if(j.ok&&(j.outPath||state.recPath)){await refreshLegGate();await loadGenerated(j.outPath||state.recPath);loadScenarios();}
}
async function loadGenerated(path){
  state.recPath=path;
  try{
    const d=await (await fetch('/api/scenario?target='+encodeURIComponent($('#rec-target').value)+'&path='+encodeURIComponent(path))).json();
    if(d.yaml!=null){$('#rec-yaml').value=d.yaml;$('#rec-save').disabled=false;$('#rec-run').disabled=!!$('#rec-run').dataset.legBlocked;
      $('#rec-yamlinfo').textContent=path.split('/').pop();return}
  }catch{/* reported below, like a response that carries no YAML */}
  // recDone has already shown "authored ✓", so an empty YAML box would otherwise go unexplained.
  setStatus($('#rec-status'),'authored, but the generated YAML could not be loaded','ng');
}
// The scenarios-dir ref to save+run the current YAML to: the recorded path when we have one, else a
// name from the "Save as" field (default generated.yaml) — so hand-pasted/edited YAML is runnable too.
function recRunRef(){
  if(state.recPath)return state.recPath;
  let name=$('#rec-name').value.trim()||'generated.yaml';
  if(!/\.ya?ml$/i.test(name))name+='.yaml';
  return name;
}
// Enable Save / Run whenever the Generated-scenario box holds YAML to save or run (idle only — a
// record or run in progress owns the buttons' disabled state).
function syncRecActions(){
  // The buttons' busy class, not the stream refs: a start is busy before its stream exists.
  if(['#rec-go','#rec-run'].some(s=>$(s).classList.contains('running')))return;
  const has=!!$('#rec-yaml').value.trim();
  $('#rec-save').disabled=!has;$('#rec-run').disabled=!has||!!$('#rec-run').dataset.legBlocked;
}
// Show / hide the Run-result pane — the tiler hooks when present (desktop), else the plain `hidden`
// attribute (phone tier, where the pane stacks under the Output tab).
function showReportPanel(){if(state.recReportShow)state.recReportShow();else $('#rec-reportpanel').hidden=false;}
function hideReportPanel(){if(state.recReportHide)state.recReportHide();else{const p=$('#rec-reportpanel');if(p)p.hidden=true;}}
// Human handoff (BE-0179): the record paused for a human. Shown as a modal so it can't be missed
// below the fold; the human resumes by POSTing a response — a supplied value, "I operated the
// device", or a cancel — back to the job.
function showHandoffPanel(){openModal($('#rec-handoffmodal'));}
function hideHandoffPanel(){closeModal($('#rec-handoffmodal'));}
function onHandoffRequest(req){
  $('#rec-handoff-reason').textContent=req.reason||'the agent needs a human to continue';
  $('#rec-handoff-screen').textContent=[req.target&&('target: '+req.target),req.screen].filter(Boolean).join(' · ');
  const shot=$('#rec-handoff-shot');
  if(req.screenshot){shot.src='data:image/png;base64,'+req.screenshot;shot.hidden=false;}else{shot.removeAttribute('src');shot.hidden=true;}
  $('#rec-handoff-value').value='';
  syncHandoffSend();
  showHandoffPanel();
  $('#rec-handoff-value').focus();
}
// "Supply value" only submits a value — it is disabled while the field is empty, so an empty click
// can't fall through to an acted-style resume (empty `values` coerces to acted server-side).
function syncHandoffSend(){$('#rec-handoff-send').disabled=!$('#rec-handoff-value').value.trim();}
async function sendHandoff(body){
  if(!state.recJobId)return;
  // Only hide the pane once we know the response actually reached the paused record — a resume that
  // didn't land (the job already ended / its stdin is gone) must not look like it succeeded.
  try{
    const r=await fetch('/api/jobs/'+state.recJobId+'/respond-human',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});
    const d=await r.json().catch(()=>({}));
    if(!r.ok){appendLine($('#rec-out'),'handoff response failed ('+r.status+'): '+(d.error||r.statusText));return;}
    if(!d.resumed){appendLine($('#rec-out'),'handoff response did not resume the record (it may have already ended)');return;}
    hideHandoffPanel();
  }catch(e){appendLine($('#rec-out'),'handoff response failed: '+e);}
}
function recRunDone(j){
  state.recRunPoll=null;state.recRunJobId=null;setBusy($('#rec-run'),$('#rec-runstop'),false);
  showJobError(j,$('#rec-out'));
  showReportPanel();  // re-show the pane (the user may have closed it mid-run) so the result lands
  const rs=$('#rec-runstatus');
  // Same as the Replay tab's runDone: a cancelled run has a report to show (BE-0370).
  if(j.cancelled&&rs)setStatus(rs,'cancelled','ng');
  else if(rs)setStatus(rs,j.ok?'PASS':'FAIL', j.ok?'ok':'ng');
  if(j.runId)setReport(j.runId,j.ok,'#rec-report');
}

// ---- Replay: scenario info, run, history ----
function showInfo(){
  const f=scnFiles.find(s=>s.path===$('#scn').value),el=$('#names');
  $('#viewscn').disabled=!$('#scn').value;  // View scenario needs a selection, not a run (BE-0273)
  // Upload scenario needs only a target picked, not a run or a prior selection (BE-0340) — the same
  // precondition every other Replay affordance already applies (a config with at least one target).
  $('#replay-upload-pick').disabled=!$('#target').value;
  if(!f){el.innerHTML='';return}
  let h='';
  if(f.description)h+=`<div class="finfo">${esc(f.description)}</div>`;
  if(f.scenarios&&f.scenarios.length)h+='<ul class="scnlist">'+f.scenarios.map(s=>`<li><b>${esc(s.name)}</b>${s.description?' &mdash; <span class="sd">'+esc(s.description)+'</span>':''}</li>`).join('')+'</ul>';
  el.innerHTML=h;
}
// ---- The Run form's optional binary (BE-0555) ----
// A run names its binary through the job-scoped override (BE-0431): the digest of an artifact the org
// already stores. Two ways to get one. An admin drops a binary, which is hashed here, stored through
// `POST /api/artifacts/binary` (an admin route, so anyone else is refused with the server's reason), and
// named in the run. Anyone allowed to run may instead pick a binary the org stores, listed by
// `GET /api/artifacts/binaries`, since an editor cannot upload one. Nothing is remembered: the choice
// is cleared once a run starts, so a later run never reuses a binary by accident.
const runBinary={sha:null};
function runBinaryStatus(text,cls){setStatus($('#run-binary-status'),text,cls||'');syncRebuildGate();}
function clearRunBinary(){
  runBinary.sha=null;runBinaryStatus('','');
  const sel=$('#run-binary-stored');if(sel)sel.value='';
}
// The extra /api/run fields for the chosen binary: none when nothing is chosen, so a run stays
// exactly what it was.
function runBinaryOverride(){
  // A binary picked for a native target must not ride a run of a web target it was hidden from.
  const field=$('#run-binary');
  return runBinary.sha&&field&&getComputedStyle(field).display!=='none'?{binaryArtifact:runBinary.sha}:{};
}
// The server refuses a rebuild together with a binary override (the binary replaces the build), so the
// rebuild option stands down while a binary is chosen.
function syncRebuildGate(){
  const rb=$('#rebuild');if(!rb)return;
  if(runBinary.sha)rb.checked=false;
  rb.disabled=!!runBinary.sha;
}
let runBinaryBusy=false;  // a pick in flight: the #go handler refuses to start a run until it lands
async function chooseRunBinary(file){
  if(!file)return;
  runBinaryBusy=true;
  try{await pickRunBinary(file);}finally{runBinaryBusy=false;}
}
async function pickRunBinary(file){
  runBinary.sha=null;
  if(!(window.crypto&&crypto.subtle)){runBinaryStatus('a binary needs a secure context (open serve over HTTPS or on localhost)','ng');return;}
  runBinaryStatus('Hashing '+file.name+'…','run');
  let sha;
  try{sha=await sha256Hex(file);}catch(e){runBinaryStatus('could not read '+file.name,'ng');return;}
  let have=false;
  try{const d=await getJSON('/api/artifacts/exists?kind=binary&sha256='+sha,null);have=!!(d&&d.exists);}catch(e){have=false;}
  if(!have){
    runBinaryStatus('Uploading '+file.name+' ('+fmtSize(file.size)+')…','run');
    try{
      const r=await fetch('/api/artifacts/binary',{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
      const d=await r.json();
      if(!r.ok||d.error){runBinaryStatus((d&&d.error)||'upload failed','ng');return;}
    }catch(e){runBinaryStatus('upload failed','ng');return;}
  }
  runBinary.sha=sha;
  const sel=$('#run-binary-stored');if(sel)sel.value='';
  runBinaryStatus(file.name+' · sha256 '+sha.slice(0,12)+'…'+(have?' (already stored)':''),'ok');
  loadStoredBinaries();
}
async function loadStoredBinaries(){
  const sel=$('#run-binary-stored');if(!sel)return;
  let list=null,truncated=false;
  try{
    const r=await fetch('/api/artifacts/binaries');
    if(r.ok){const d=await r.json();if(d&&Array.isArray(d.binaries)){list=d.binaries;truncated=!!d.truncated;}}
  }catch(e){list=null;}
  // A viewer, or a server that cannot list, gets no picker: it cannot run anyway.
  if(!list||!list.length){sel.hidden=true;return;}
  const more=truncated?' (showing 200 of more)':'';
  const keep=runBinary.sha;
  sel.innerHTML='<option value="">Or use a binary the org already stores…'+more+'</option>'+list.map(b=>
    `<option value="${esc(b.sha256)}">${esc(b.sha256.slice(0,12))}…${b.size?' · '+esc(fmtSize(b.size)):''}${b.mtime?' · '+esc(new Date(b.mtime*1000).toLocaleString()):''}</option>`).join('');
  sel.value=list.some(b=>b.sha256===keep)?keep:'';
  sel.hidden=false;
}
function initRunBinary(){
  if(!$('#run-binary'))return;
  wireFileZone($('#run-binary-pick'),$('#run-binary-file'),$('#run-binary-drop'),chooseRunBinary);
  // The stored-binary pick and the target switch that stands it down are wired by the Replay
  // root's delegated change listener in initPanels (BE-0560 unit 3).
  loadStoredBinaries();
}
// ---- Add a scenario file, or a .zip of scenarios, straight into the open target's scope (BE-0340)
// — no config rebind, unlike the bundle/compose uploads below. Dispatches on the picked file's
// extension: a lone `.yaml` posts its text to the same POST /api/scenario the Author Save button
// uses; a `.zip` posts its raw bytes to POST /api/scenarios/upload. Either way the response's
// per-file `overwritten` flag drives the "added"/"overwrote" summary, then the scenario list
// reloads so the file is selectable and runnable at once.
async function chooseReplayUpload(file){
  if(!file)return;
  const status=$('#replay-upload-status'),target=$('#target').value;
  if(!target){setStatus(status,'pick a target first','ng');return;}
  setStatus(status,'Uploading '+file.name+'…','run');
  let d;
  try{
    if(/\.zip$/i.test(file.name)){
      const r=await fetch('/api/scenarios/upload?target='+encodeURIComponent(target),
        {method:'POST',headers:{'Content-Type':'application/zip'},body:file});
      d=await r.json();
      if(!d.error){
        const names=(d.scenarios||[]).map(s=>(s.overwritten?'overwrote ':'added ')+s.name);
        d={ok:true,summary:names.length?names.join(', '):'zip contained no scenarios'};
      }
    }else{
      // Unlike the .zip leg above (MAX_SCENARIO_ENTRY_BYTES/MAX_SCENARIO_ZIP_TOTAL_BYTES,
      // uploads.py), this posts to the general-purpose /api/scenario route with no size cap of its
      // own — deliberately: it's the same route the Author editor's Save button already uses, so a
      // large single file was always postable this way, and a cap here would be new-only-to-upload
      // policy on an existing, uncapped write path rather than a gap this feature introduced.
      const buf=await file.arrayBuffer();
      let text;
      // Decode strictly, matching read_scenario_zip's UTF-8 check on the .zip leg: File.text()
      // substitutes U+FFFD instead of failing, so a Shift-JIS scenario would be saved as mojibake
      // and still reported as "added".
      try{text=new TextDecoder('utf-8',{fatal:true}).decode(buf);}
      catch{setStatus(status,file.name+' is not valid UTF-8 text','ng');return;}
      const r=await fetch('/api/scenario',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target,path:file.name,yaml:text})});
      d=await r.json();
      if(!d.error)d={ok:true,summary:(d.overwritten?'overwrote ':'added ')+file.name};
    }
  }catch(e){setStatus(status,'upload failed','ng');return;}
  if(d.error){setStatus(status,d.error,'ng');return;}
  setStatus(status,d.summary,'ok');
  // The reload keeps the current pick, and rereads the grade badge and info panel for it, since the
  // upload may have overwritten that file.
  await loadScenarios();
}
// Read-only scenario viewer (BE-0273): show the selected scenario's raw YAML and the runner's own
// per-scenario step parse, so a user can confirm what a run does before spending one on it. Reuses
// the existing GET /api/scenario (no runId → structural steps, no run artifacts); never edits.
function scnViewMode(raw){
  $('#scnviewtree').hidden=raw;$('#scnviewbody').hidden=!raw;
  $('#scnview-raw').classList.toggle('active',raw);
  $('#scnview-structured').classList.toggle('active',!raw);
}
// Compact one step's fields: `{ id: nav.replay }`, `[ { exists: … } ]` — bare keys, no JSON quotes.
function scnCompact(v){
  if(v===null||v===undefined)return '';
  if(Array.isArray(v))return '[ '+v.map(scnCompact).join(', ')+' ]';
  if(typeof v==='object')return '{ '+Object.entries(v).map(([k,val])=>`${k}: ${scnCompact(val)}`).join(', ')+' }';
  return String(v);
}
function scnStepLine(step){
  const fields=scnCompact(step.fields);
  return `<span class="scnview-act">${esc(step.action)}</span>${fields?' '+esc(fields):''}`;
}
async function openScnView(){
  const target=$('#target').value,path=$('#scn').value;
  if(!path)return;
  const tree=$('#scnviewtree');tree.innerHTML='';
  $('#scnviewpath').textContent=path;
  // structure=1 opts into the runner-parsed per-scenario steps (BE-0273); yaml comes back either way.
  const d=await getJSON('/api/scenario?target='+encodeURIComponent(target)+'&path='+encodeURIComponent(path)+'&structure=1',{error:'request failed'});
  $('#scnviewbody').textContent=d.error?d.error:(d.yaml||'');
  const scns=d.scenarios||[];
  const hasStructure=scns.length>0;  // empty on a parse failure → fall back to raw (authoritative)
  if(hasStructure){
    tree.innerHTML=scns.map(s=>{
      const steps=(s.steps||[]).map(st=>`<li>${scnStepLine(st)}</li>`).join('');
      return `<div class="scnview-scn"><div class="scnview-name">${esc(s.name||'(unnamed)')}</div>`
        +(s.description?`<div class="sd">${esc(s.description)}</div>`:'')
        +(steps?`<ol class="scnview-steplist">${steps}</ol>`:'<div class="sd">(no steps)</div>')+'</div>';
    }).join('');
  }
  $('#scnview-structured').disabled=!hasStructure;
  scnViewMode(!hasStructure);
  openModal($('#scnviewmodal'));
}
function closeScnView(){closeModal($('#scnviewmodal'))}
// Grade the selected scenario's determinism (BE-0145). The Replay view has only the file path, so
// the server reads it from {target, path}; advisory, so a failed audit just leaves the badge hidden.
// A sequence guard drops a stale response so a slow audit for a since-changed selection can't
// overwrite the badge for the current one.
let replayAuditSeq=0;
async function replayAudit(){
  const badge=$('#scn-grade'),target=$('#target').value,path=$('#scn').value,seq=++replayAuditSeq;
  badge.hidden=true;
  if(!target||!path)return;
  try{
    const r=await fetch('/api/audit',{method:'POST',headers:{'Content-Type':'application/json'},
      body:JSON.stringify({target,path})});
    if(!r.ok||seq!==replayAuditSeq)return;
    const d=await r.json();
    if(seq===replayAuditSeq&&d.ok&&Array.isArray(d.reports))renderGradeBadge(badge,d.reports);
  }catch(e){/* advisory: leave the badge hidden */}
}
function pickedUdids(){return [...$('#sims').querySelectorAll('.simck:checked')].map(c=>c.value)}
function onSimChange(){const n=pickedUdids().length;if(n>0)$('#workers').value=n}
function runDone(j){
  state.poll=null;state.runJobId=null;setBusy($('#go'),$('#stop'),false);
  showJobError(j,$('#out'));
  // A cancelled run keeps its own label but is no longer a dead end: it writes a manifest and a
  // report like any other failed run (BE-0370), so fall through to embed them.
  if(j.cancelled)setStatus($('#status'),'cancelled','ng');
  else setStatus($('#status'),j.ok?'PASS':'FAIL', j.ok?'ok':'ng');
  if(j.runId){
    setReport(j.runId,j.ok);
    const open=$('#run-open-evidence');
    if(open){open.hidden=false;open.dataset.run=j.runId;}
  }else clearReport(NO_REPORT);
}
const NO_REPORT='No report for this run.';
const NO_REPORT_YET='Run a scenario to see its report here.';
// A tiled panel's tiler-owned children (the once-created drag grip, the rebuild-healed size readout)
// are direct children innerHTML would wipe, and the grip would never return. Detach and re-attach
// them around any rewrite of such a panel. (Record's #rec-report is nested inside its gripped panel,
// so it has none and this is a no-op there.)
function rewriteTiled(rep,html){
  const gripped=[...rep.querySelectorAll(':scope>.tile-grip,:scope>.tile-size')];
  rep.innerHTML=html;
  gripped.forEach(el=>rep.appendChild(el));
}
// Empty the Replay report panel so one run's report is never read as the next one's.
function clearReport(text){
  state.selectedRun=null;
  // The Evidence link names the run the panel shows, so it goes with the report it pointed at.
  const open=$('#run-open-evidence');
  if(open){open.hidden=true;delete open.dataset.run;}
  rewriteTiled($('#report'),`<div class="empty" data-testid="replay.report-empty">${esc(text)}</div>`);
  disposeReplacedReports();
}
// The Run screen's link into the library (BE-0555): the same report the run just rendered inline,
// with the library's steps, filters, and comparison around it.
function openRunInEvidence(){
  const id=$('#run-open-evidence').dataset.run;if(!id)return;
  showView('evidence');
  hook('followShareLink')({run:id,scenario:null,step:null,org:null,compare:null});
}
// Show a run's report inline (no iframe): render report.html into a shadow root so its CSS/JS stay
// isolated, plus an "open full report ↗" link to view it as its own page. report.js is root-aware
// (its script names its host), so its queries + delegated listeners run against the shadow root.
function setReport(id,ok,repSel){
  state.selectedRun=id;
  return renderRunReport($(repSel||'#report'),id,{ok});
}
// The report body setReport shares with the Evidence tab (BE-0545), which tracks its own selection.
// `readOnly` leaves out the two controls that change stored state: Triage (it can apply a fix and
// re-run) and the report's "Approve as baseline". This is screen layout, not access control — the
// server keeps enforcing roles on both routes.
// `embed` is the evidence library's mode (BE-0554): the report drops the header items its row
// already shows and takes its palette from the Web UI's design tokens. It is a render option, never a query
// parameter, so an address cannot restyle a report.
// Resolves to the report's shadow root, or null when there is no report to show.
// `triage` puts the Triage button in the report's bar; the library offers it from its action pane
// instead, so it turns this off while letting review mode keep "Approve as baseline".
async function renderRunReport(rep,id,{ok,readOnly=false,embed=false,triage=!readOnly}){
  // Offer "Triage" only on a failed run — the "why did this fail?" Replay asks right where the red
  // report is (BE-0147). A passed run has nothing to diagnose.
  const offerTriage=ok===false&&triage;
  const triageBtn=offerTriage?component('button-primary').render('normal',{label:'🔧 Triage',id:'triagebtn',testid:'replay.triage',cls:'repbtn'}):'';
  // The triage panel's ids are singletons, so a read-only copy must not duplicate them.
  const triagePanel=offerTriage?'<div class="triagepanel" id="triagepanel" data-testid="replay.triage-panel" hidden></div>':'';
  rewriteTiled(rep,`<div class="repbar"><a class="repdl" data-testid="report.download" href="/runs/${esc(id)}/archive.zip" download>⬇ download .zip</a><a class="repopen" href="/runs/${esc(id)}/report.html" target="_blank" rel="noopener">open full report ↗</a>${component('button-default').render('normal',{label:'Copy link',testid:'report.copy-link',cls:'repbtn repcopy'})}${triageBtn}</div>${triagePanel}<div class="rephost"></div>`);
  disposeReplacedReports();
  if(offerTriage)$('#triagebtn').addEventListener('click',()=>openTriage(id));
  rep.querySelector('.repcopy').addEventListener('click',e=>copyShareLink(e.currentTarget,{run:id}));
  const host=rep.querySelector('.rephost');
  let html;
  try{
    const res=await fetch(`/runs/${encodeURIComponent(id)}/report.html`);
    if(rep.querySelector('.rephost')!==host)return null;  // a later report took this pane
    if(!res.ok){
      // One message for a missing run and another org's run, so a URL reveals neither (BE-0544).
      const gone=res.status===404||res.status===403;
      host.innerHTML=component('empty-state').render('normal',{testid:'report.error',text:gone?'Run not found.':'report unavailable'});
      if(gone)rep.querySelectorAll('.repbar>*').forEach(el=>el.remove());
      return null;
    }
    html=await res.text();
    // A detached pane counts too: report.js could not find its host and would bind to the app's document.
    if(rep.querySelector('.rephost')!==host||!host.isConnected)return null;
  }
  catch(e){host.textContent='report unavailable';return null;}
  // No <base> inside a shadow root, so resolve the report's relative asset URLs against its run dir.
  html=html.replace(/\b(src|href|poster)="(?!https?:|data:|\/|#)([^"]*)"/g,`$1="/runs/${esc(encodeURIComponent(id))}/$2"`);
  const doc=new DOMParser().parseFromString(html,'text/html');
  const scr=doc.querySelector('script'),js=scr?scr.textContent:'';
  doc.querySelectorAll('script').forEach(s=>s.remove());
  let css=((doc.querySelector('style')||{}).textContent||'');
  // Embedded, the report defines no palette of its own: the custom properties inherit into the
  // shadow root from the Web UI's tokens, and its dark accents follow the appearance mode, not the OS.
  if(embed)css=css.replace(/:root\{--[^}]*\}/g,'').replace(SCHEME_MQ,'@media '+schemeMedia());
  // :root vars and the body rule don't match inside a shadow root → retarget them to :host.
  css=css.replace(/:root/g,':host').replace(/(^|[\s,>}])body([\s{])/g,'$1:host$2');
  host.id='rephost-'+(++reportHosts);
  const sh=host.attachShadow({mode:'open'});
  sh.innerHTML=`<style>:host{display:block}\n${css}</style><div data-run-id="${esc(id)}"${embed?' class="embed"':''}>${doc.body.innerHTML}</div>`;
  if(readOnly)sh.querySelectorAll('.vapprove').forEach(b=>b.remove());
  // A <script> inside a shadow root doesn't execute, so run it from the document. It names its host,
  // where report.js finds this shadow root, so two reports on one page share no global; inline
  // scripts run synchronously, so remove it after.
  const s=document.createElement('script');s.dataset.reportRoot=host.id;s.textContent=js;
  const abort=new AbortController();
  reportAborts.set(host,abort);
  host.bajutsuReportSignal=abort.signal;
  // A report.html stored before BE-0554 still finds its root through this global; the current
  // report.js ignores it. The script runs synchronously, so the global lives for that run alone.
  window.__bajutsuReportRoot=sh;
  document.body.appendChild(s);s.remove();
  delete window.__bajutsuReportRoot;
  return sh;
}
// Each rendered report's host gets its own id, which its script names (BE-0554).
let reportHosts=0;
// report.js also listens on document and window, which keep its handlers after the pane is redrawn.
// Aborting by disconnection covers every way a pane is replaced and leaves side-by-side reports live.
const reportAborts=new Map();
function disposeReplacedReports(){
  for(const [host,abort] of reportAborts){
    if(!host.isConnected){abort.abort();reportAborts.delete(host);}
  }
}
// The report's dark accents sit in one OS media query. An embedded copy swaps it for `all` or
// `not all` by the appearance mode on <html data-theme>, and swaps again when the mode changes.
const SCHEME_MQ=/@media \(prefers-color-scheme: dark\)/g;
function themeIsDark(){
  return document.documentElement.getAttribute('data-theme')!=='light';
}
function schemeMedia(){return themeIsDark()?'all':'not all'}
document.addEventListener('bajutsu:theme',()=>{
  document.querySelectorAll('.rephost').forEach(h=>{
    const embedded=h.shadowRoot&&h.shadowRoot.querySelector(':scope>div.embed');
    if(!embedded)return;
    for(const sheet of h.shadowRoot.styleSheets)for(const rule of sheet.cssRules){
      if(!(rule instanceof CSSMediaRule))continue;
      const media=rule.media.mediaText;
      if(media==='all' || media==='not all')rule.media.mediaText=schemeMedia();
    }
  });
});
// Render a self-contained report page (no scripts, no relative assets) into a host's shadow root so
// its inline CSS stays isolated — only retarget its :root/body rules to :host. Reusing the host's
// shadow root is idempotent, so a refresh replaces the previous content in place. Shared by the Stats
// (BE-0102), Flaky, Usage, and Coverage (BE-0146) dashboards, which share one column width
// (`_report_base.css`); the richer setReport keeps its own script-aware path.
// Attach (or reuse) the host's shadow root, set its content, and drop any light-DOM `.empty`
// placeholder. Once anything is rendered into the shadow — a report, a stats/coverage dashboard, OR
// an error message — the stale placeholder still reads as the host's text (accessibility / the
// dogfood's element query), so every shadow render clears it, error paths included.
function setShadowContent(host,inner){
  const sh=host.shadowRoot||host.attachShadow({mode:'open'});
  sh.innerHTML=inner;
  host.querySelectorAll(':scope>.empty').forEach(e=>e.remove());
  return sh;
}
function renderReportInShadow(host,html){
  const doc=new DOMParser().parseFromString(html,'text/html');
  const css=((doc.querySelector('style')||{}).textContent||'').replace(/:root/g,':host')
    .replace(/(^|[\s,>}])body([\s{])/g,'$1:host$2');
  setShadowContent(host,`<style>:host{display:block}\n${css}</style>${doc.body.innerHTML}`);
}
// ---- Triage (BE-0147): diagnose a failed run in the browser. The heuristic agent is the default
// and fully deterministic; Claude is opt-in and only investigates — no LLM ever decides pass/fail.
// A proposed fix is previewed as a diff and written only on an explicit click, through the same
// validated scenario-save path the editor uses. A fix the laxer guard flags is shown with its warnings
// and never written (BE-0023), as on the CLI. The run's verdict is read back, never recomputed. ----
// Where the triage panel lives and what it diagnoses. Replay's report reads the target and scenario
// from its Run selectors at Diagnose time; the evidence library (BE-0554) passes the run's own and
// draws the panel in its action pane. One triage job runs at a time, so one context is enough.
let tri={root:document,target:null,scenario:null};
const tq=sel=>tri.root.querySelector(sel);
// The stream feeding the panel. A new Triage closes it, so an earlier run's log and diagnosis never
// land in the new panel; the job itself runs on.
let triStream=null;
const triageTurn=latest();
function openTriage(id,ctx={}){
  if(triStream)triStream.close();
  triStream=null;state.triageJobId=null;triageTurn();
  tri={root:ctx.root||document,target:ctx.target||null,scenario:ctx.scenario||null};
  const panel=tq('#triagepanel');panel.hidden=false;
  panel.innerHTML=`<div class="triagebar"><span class="triagetitle">Triage</span>`
    +`<label class="triage-aiopt" title="Diagnose with Claude instead of the built-in rules"><input type="checkbox" id="triage-ai" data-testid="replay.triage-ai"${aiAvailable?'':' disabled'}> Claude</label>`
    +component('button-primary').render('normal',{label:'Diagnose',id:'triage-go',idle:'Diagnose',testid:'replay.triage-go',cls:'repbtn'})
    +`<button class="stop" id="triage-stop" data-testid="replay.triage-stop" hidden>Stop</button></div>`
    +`<div class="status" id="triage-status" data-testid="replay.triage-status"></div>`
    +`<pre class="triagelog" id="triage-log" data-testid="replay.triage-log" hidden></pre>`
    +`<div class="triageresult" id="triage-result" data-testid="replay.triage-result"></div>`;
  tq('#triage-go').addEventListener('click',()=>runTriage(id));
  tq('#triage-stop').addEventListener('click',()=>cancelJob(state.triageJobId,tq('#triage-stop')));
}
async function runTriage(id){
  const go=tq('#triage-go'),stop=tq('#triage-stop'),log=tq('#triage-log'),res=tq('#triage-result');
  const current=triageTurn();
  res.innerHTML='';log.textContent='';log.hidden=false;
  // Capture the scenario source now (target + path) so Apply writes to the file that was
  // diagnosed, even if the user changes the Run-tab selectors while triage is streaming.
  // The form's selectors are Replay's own. A library triage carries the run's own pair and must not
  // borrow them, or Apply would patch whichever scenario the form happens to hold (BE-0554).
  const fromForm=tri.root===document;
  const target=tri.target||(fromForm?$('#target').value:''),scenario=tri.scenario||(fromForm?$('#scn').value:''),ai=tq('#triage-ai').checked||undefined;
  // A triage job waits in the queue for a worker (BE-0449), so the status line says why while none can take it.
  const stream=await startJob({
    prev:triStream,btn:go,stop,busyLabel:'Diagnosing…',status:tq('#triage-status'),
    url:'/api/triage',body:{runId:id,target,scenario,ai},
    onStart:d=>{if(current())state.triageJobId=d.jobId;},
    onEnd:()=>{if(current())state.triageJobId=null;},
    onReset:()=>{const l=tq('#triage-log');if(l)l.textContent='';},
    onLog:line=>{const l=tq('#triage-log');if(l)appendLine(l,line)},onDone:j=>triageDone(id,target,scenario,j)});
  // A later Triage owns the panel now, so this run's stream must not write into it.
  // That Triage may sit under the other root, leaving this panel on the page, so free its button too.
  if(!current()){if(stream){stream.close();setBusy(go,stop,false);}return;}
  triStream=stream;
}
function triageDone(id,target,scenario,j){
  state.triageJobId=null;
  const res=tq('#triage-result');if(!res)return;  // the panel was torn down (user navigated away)
  setBusy(tq('#triage-go'),tq('#triage-stop'),false);
  showJobError(j,tq('#triage-log'));
  if(j.cancelled){res.innerHTML='<div class="triageerr">cancelled</div>';return}
  if(!j.ok){res.innerHTML='<div class="triageerr">triage failed — see the log above.</div>';return}
  loadTriageResult(id,target,scenario);
}
// Read back the machine-readable result the job wrote into the run dir and render it. A finished
// triage with no diagnosable failure writes no triage.json (exit 0), so a miss is not an error —
// say so rather than leaving the panel blank.
async function loadTriageResult(id,target,scenario){
  const current=triageTurn();
  let d;try{const r=await fetch(`/runs/${encodeURIComponent(id)}/triage.json`);d=r.ok?await r.json():null}catch(e){d=null}
  const res=tq('#triage-result');if(!res||!current())return;
  if(d)renderTriage(id,target,scenario,d);
  else res.innerHTML='<div class="triagefix muted">No diagnosis was produced for this run — see the log above.</div>';
}
function renderTriage(id,target,scenario,d){
  const res=tq('#triage-result');if(!res)return;
  let h=`<div class="triagediag"><span class="triagecat">${esc(d.category||'')}</span> ${esc(d.summary||'')}</div>`;
  if(d.suggestions&&d.suggestions.length)h+='<ul class="triagesugg">'+d.suggestions.map(s=>`<li>${esc(s)}</li>`).join('')+'</ul>';
  const ap=d.apply,fixState=triageFixState(d),hasFix=fixState.kind==='apply';
  if(hasFix){
    h+=`<div class="triagefix">${esc(d.fix.summary)}</div><pre class="triagediff">${esc(ap.diff)}</pre>`
      +`<div class="triageactions">${component('button-primary').render('normal',{label:'Apply fix',id:'triage-apply',testid:'replay.triage-apply',cls:'repbtn'})}`
      +component('button-primary').render('normal',{label:'Apply & re-run',id:'triage-applyrun',testid:'replay.triage-applyrun',cls:'repbtn'})
      +`<span class="status" id="triage-applystatus"></span></div>`;
  }else if(fixState.kind==='refused'){
    // The diff stays on screen for review, with no control that would write it.
    h+=`<div class="triagefix">${esc(d.fix.summary)}</div><pre class="triagediff">${esc(ap.diff)}</pre>`
      +`<div class="triageerr" data-testid="replay.triage-laxer">Laxer-guard warnings:</div>`
      +'<ul class="triagesugg">'+fixState.warnings.map(w=>`<li>${esc(w)}</li>`).join('')+'</ul>'
      +'<div class="triagefix muted">Not applied: the laxer guard did not clear this fix. Edit the scenario by hand to change it.</div>';
  }else if(d.fix){
    h+=`<div class="triagefix muted">${esc(d.fix.summary)} — not found in the current scenario source, nothing to apply.</div>`;
  }else{
    h+='<div class="triagefix muted">No mechanical fix for this failure — advisory only.</div>';
  }
  res.innerHTML=h;
  if(hasFix){
    tq('#triage-apply').addEventListener('click',()=>applyTriage(target,scenario,d,false));
    tq('#triage-applyrun').addEventListener('click',()=>applyTriage(target,scenario,d,true));
  }
}
// Apply is the human's explicit action: write the previewed patch through POST /api/scenario (which
// re-validates the YAML), against the scenario source that was diagnosed (captured at Diagnose time).
async function applyTriage(target,scenario,d,rerun){
  // The buttons exist only for an unflagged fix; this holds the write to the same rule should a
  // caller ever reach it another way.
  if(triageFixState(d).kind!=='apply')return;
  const st=tq('#triage-applystatus'),apply=tq('#triage-apply'),applyrun=tq('#triage-applyrun');
  apply.disabled=true;applyrun.disabled=true;setStatus(st,'applying…','');
  let r;try{r=await fetch('/api/scenario',{method:'POST',headers:{'Content-Type':'application/json'},
    body:JSON.stringify({target,path:scenario,yaml:d.apply.patched})})}catch(e){r=null}
  const j=r&&r.ok?await r.json():{error:r?('HTTP '+r.status):'request failed'};
  if(!r||!r.ok||j.error){apply.disabled=false;applyrun.disabled=false;setStatus(st,j.error||'apply failed','ng');return}
  setStatus(st,'applied ✓','ok');
  if(!rerun)return;
  // Re-run the diagnosed scenario to confirm the fix. Realign the Run-tab selectors to the file we
  // patched: setting .value fires no `change` event, so load that target's scenarios explicitly and
  // await it (no racing rebuild) before selecting the scenario and running.
  if(tri.root!==document)showView('replay');  // the re-run is Replay's; follow it there
  $('#target').value=target;
  await loadScenarios();
  $('#scn').value=scenario;
  // The re-run confirms this one patched scenario, so it must not fan out (BE-0465).
  $('#fanout').checked=false;$('#fanout').dispatchEvent(new Event('change'));
  $('#go').click();
}
const statsTurn=latest(),flakyTurn=latest(),usageTurn=latest(),coverageTurn=latest();
async function loadStats(){
  const host=$('#stats-host'),current=statsTurn();
  let html;
  // Treat a network error or a non-2xx (e.g. 401/500) as unavailable, and render the error into the
  // shadow root so a failed refresh replaces the stale dashboard instead of leaving it on screen.
  try{const r=await fetch('/stats'+labelParam('?'));if(!r.ok)throw 0;html=await r.text();}
  catch(e){if(current())setShadowContent(host,'<div style="color:#6e6e73;font-style:italic">stats unavailable</div>');return;}
  if(current())renderReportInShadow(host,html);
}
// Flaky (BE-0220): fetch the self-contained flaky-scenario panel and render it into a shadow root,
// the same isolation as loadStats. The ranking stays server-side (/flakiness over the run history);
// the view only displays. A network error or non-2xx replaces the stale panel with an unavailable notice.
async function loadFlaky(){
  const host=$('#flaky-host'),current=flakyTurn();
  let html;
  try{const r=await fetch('/flakiness'+labelParam('?'));if(!r.ok)throw 0;html=await r.text();}
  catch(e){if(current())setShadowContent(host,'<div style="color:#6e6e73;font-style:italic">flaky scenarios unavailable</div>');return;}
  if(current())renderReportInShadow(host,html);
}
// Usage (BE-0195): fetch the self-contained AI usage/cost dashboard and render it into a shadow root,
// the same isolation as loadStats. Aggregation stays server-side (/usage over the ledger); the view
// only displays. A network error or non-2xx replaces the stale dashboard with an unavailable notice.
async function loadUsage(){
  const host=$('#usage-host'),current=usageTurn();
  let html;
  try{const r=await fetch('/usage');if(!r.ok)throw 0;html=await r.text();}
  catch(e){if(current())setShadowContent(host,'<div style="color:#6e6e73;font-style:italic">usage unavailable</div>');return;}
  if(current())renderReportInShadow(host,html);
}
// ---- Trash view (BE-0239): soft-deleted runs (regular + crawl share the trash), each restorable or,
// for an admin, permanently deletable. Restore/purge key on the id alone, so one /api/runs route
// serves both run types here. The list interactions are delegated once in initPanels. ----
function trashHeaderNote(){
  // Guard null the same way trashWindowNote does (serve.core.mjs): loadConfig runs unawaited at
  // boot, so a Trash-tab visit before /api/config resolves — or a failed fetch — must not read as
  // "retention disabled" when it's really just unknown yet.
  if(retentionDays===null)return 'Deleted runs are kept here and can be restored.';
  return retentionDays>0
    ?`Deleted runs are kept here and can be restored. Each is permanently removed ${retentionDays} day${retentionDays===1?'':'s'} after deletion.`
    :'Deleted runs are kept here until permanently removed. Restore one, or delete it forever (admin).';
}
// Render an ISO deletion time in the viewer's locale; fall back to the raw value if it can't parse (a
// hand-edited tombstone), never "Invalid Date".
function fmtDeletedAt(iso){
  if(!iso)return 'unknown time';
  const d=new Date(iso);
  return isNaN(d.getTime())?iso:d.toLocaleString();
}
// A held run keeps its Restore and loses "Delete forever"; the server refuses that purge too.
function trashRow(r){
  const lines=holdLines(r),btn=(kind,data)=>component(kind).render('normal',data);
  return `<li data-id="${esc(r.id)}" data-testid="trash.item"><span class="hid">${esc(r.id)}</span>`
    +lockBadge(lines.join('\n'),'trash.held')
    +`<span class="hsum">deleted ${esc(fmtDeletedAt(r.deletedAt))}${lines.map(l=>' · '+esc(l)).join('')}</span><span class="trashacts">`
    +(canRelease&&r.hold?btn('button-default',{label:'Release',action:'release',testid:'trash.release'}):'')
    +btn('button-default',{label:'Restore',action:'restore',testid:'trash.restore'})
    +btn('button-danger',{label:'Delete forever',action:'purge',testid:'trash.purge',disabled:isHeld(r)})
    +'</span></li>';
}
async function releaseTrashRun(id){
  if(await releaseHold(id))loadTrash();
}
async function loadTrash(){
  const list=$('#trash-list');if(!list)return;
  const note=$('#trash-note');if(note)note.textContent=trashHeaderNote();
  const runs=await getJSON('/api/runs/trash',null);
  if(!runs){list.innerHTML='<li class="muted">trash unavailable</li>';return}
  if(!runs.length){list.innerHTML=`<li>${component('empty-state').render('normal',{testid:'trash.empty',text:'Trash is empty'})}</li>`;return}
  list.innerHTML=runs.map(trashRow).join('');
}
async function restoreTrashRun(id){
  const d=await restoreRun(id);
  if(d&&d.error)window.alert('Restore failed: '+d.error);
  loadTrash();
}
async function purgeTrashRun(id){
  // The one irreversible step — an emphatic confirm distinct from the soft-delete one. A non-admin on
  // a hosted backend gets a 403 (no purge right); surface it plainly rather than silently doing nothing.
  if(!window.confirm(`Permanently delete run ${id}?\n\nThis cannot be undone — its report, screenshots, video, and network capture are erased for good.`))return;
  const d=await purgeRun(id);
  if(d&&d.error)window.alert(d.error==='forbidden'?'Only an admin can permanently delete a run.':d.error==='held'?'A hold covers this run. Release it first.':'Delete failed: '+d.error);
  loadTrash();
}

// Coverage (BE-0146): POST the target (+ optional run set and crawl) to /api/coverage and render the
// returned self-contained report into a shadow root — the same isolation as loadStats. The aggregation
// stays server-side (the CLI's `bajutsu coverage`), so nothing is recomputed in JS; the view only displays.
async function coverageInit(){
  // A target is already populated by loadShared; the crawl list is the evidence library's, and its
  // screenmap is the screens dimension's denominator. Both pickers are optional.
  await loadCoverageRuns();
  const crawls=await getJSON('/api/crawl/runs',[]);
  $('#cov-crawl').innerHTML='<option value="">(none)</option>'+crawls.map(c=>`<option value="${esc(c.id)}">${esc(c.id)} · ${c.screens|0} screens</option>`).join('');
}
// Offer only runs of the selected target's scenarios: the map is built from that target's suite, so a
// run of another target's scenarios carries evidence it cannot place. The server does the scoping —
// it alone knows which scenario names the target declares.
async function loadCoverageRuns(){
  const target=$('#cov-target').value;
  // FETCH_ERROR rather than an empty list (#1716): an empty picker reads as "this target has no
  // runs", which would send you looking for the wrong problem when the read simply failed. No target
  // selected is the one genuinely empty case, so it keeps the plain empty list.
  const runs=target?await getJSON('/api/runs?target='+encodeURIComponent(target),FETCH_ERROR):[];
  if(isFetchError(runs)){
    $('#cov-runs').innerHTML='<option value="" disabled data-testid="coverage.runs-error">couldn\u2019t load runs — reopen to retry</option>';
    return;
  }
  $('#cov-runs').innerHTML=runs.map(r=>`<option value="${esc(r.id)}">${esc(r.id)}${r.scenarios&&r.scenarios.length?' · '+esc(r.scenarios.join(', ')):''}</option>`).join('');
}
async function loadCoverage(){
  const host=$('#cov-host'),current=coverageTurn();
  // Render errors through setShadowContent too, so a failed recompute replaces the stale map and
  // clears the light-DOM placeholder — the same reasoning (and helper) as loadStats.
  const fail=msg=>{setShadowContent(host,`<div style="color:#6e6e73;font-style:italic">${esc(msg)}</div>`)};
  const target=$('#cov-target').value;
  if(!target){fail('Open a config and pick a target first.');return}
  const runs=[...$('#cov-runs').selectedOptions].map(o=>o.value);
  const crawl=$('#cov-crawl').value;
  let resp;
  try{const r=await fetch('/api/coverage',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({target,runs,crawl})});
    resp=await r.json();if(!r.ok)throw new Error(resp.error||'coverage failed');}
  catch(e){if(current())fail(e.message||'coverage unavailable');return}
  if(current())renderReportInShadow(host,resp.html);
}
// ---- Upload a bundle as the active config (BE-0073) ----
// A self-contained .zip (config + scenarios + the built app binary its appPath names) is POSTed as a
// raw body (not multipart: the SPA controls the request, so a streamed body needs no parser). The
// server extracts it into a sandbox and binds it as the active config — exactly like the file-browser
// and Git sources — so the Replay / Record / Crawl tabs run from it. Provenance (file name + sha256)
// shows briefly before the modal closes.
function fmtSize(n){if(n<1024)return n+' B';if(n<1048576)return (n/1024).toFixed(0)+' KB';return (n/1048576).toFixed(1)+' MB';}
async function chooseUploadConfig(file){
  if(!file)return;
  const meta=$('#up-meta'),err=$('#up-error');err.hidden=true;
  meta.hidden=false;meta.textContent='Uploading '+file.name+' ('+fmtSize(file.size)+')…';
  let d;
  try{
    const r=await fetch('/api/upload?name='+encodeURIComponent(file.name),
      {method:'POST',headers:{'Content-Type':'application/zip'},body:file});
    d=await r.json();
  }catch(e){meta.hidden=true;err.textContent='upload failed';err.hidden=false;return;}
  if(d.error){meta.hidden=true;err.textContent=d.error;err.hidden=false;return;}
  const s=d.source||{};
  // textContent (not innerHTML): the file name comes from a file input, so never reinterpret it as HTML.
  meta.textContent='Bound '+(s.filename||file.name)+' · '+fmtSize(s.size||file.size)+' · sha256 '+(s.sha256||'').slice(0,12)+'…';
  setCfgName(d.config,true);closeFs();await loadShared();
}

// Wire a file zone: a "pick" button opening the hidden file input, that input's change, and
// drag/drop onto the zone — all funnelling the chosen File to `onFile`. Shared by the bundle upload
// (one zone) and the compose picker (one zone per artifact kind), so the drag-highlight contract and
// the re-pick fix live once. Any of the three elements may be absent (a hosted deployment hides some).
function wireFileZone(pickBtn,fileInput,dropEl,onFile){
  if(pickBtn&&fileInput){
    pickBtn.addEventListener('click',()=>fileInput.click());
    fileInput.addEventListener('change',e=>{const f=e.target.files[0];e.target.value='';if(f)onFile(f);});  // clear value so re-picking the same file still fires change
  }
  if(dropEl){
    const stop=e=>{e.preventDefault();e.stopPropagation();};
    ['dragenter','dragover'].forEach(ev=>dropEl.addEventListener(ev,e=>{stop(e);dropEl.classList.add('dragover');}));
    ['dragleave','drop'].forEach(ev=>dropEl.addEventListener(ev,e=>{stop(e);dropEl.classList.remove('dragover');}));
    dropEl.addEventListener('drop',e=>{const f=e.dataTransfer.files[0];if(f)onFile(f);});
  }
}

// ---- Compose the active config from independently-uploaded artifacts (BE-0268) ----
// Each of config/scenarios/binary is content-addressed: hash it in the browser, ask whether the
// server already holds those bytes (`/api/artifacts/exists`), and POST only on a miss — so an
// unchanged binary never travels the wire. A composition is a triple of shas assembled at run time
// (`/api/compose`), so a new binary×scenario combination is a fresh triple over stored parts, not a
// fresh upload (the combination matrix). Opening Open config seeds empty zones from the active
// composed bind (`/api/compose/current`), so swapping one leg reuses the rest without re-picking.
// Selections also persist while the modal is open. `/api/compose` stays a pure function of its body
// — the UI fills inherited legs into that body; the server never guesses omitted ones.
const COMPOSE_KINDS=['config','scenarios','binary'];
const composeState={config:null,scenarios:null,binary:null};  // per kind: {sha, filename, reused, inherited}
const composeBusy=new Set();  // kinds mid-hash/mid-upload; #cmp-run stays disabled while any is in flight
function setComposeBusy(kind,busy){
  // Disable Compose & load while ANY zone is still working, so a leg that's nulled-out for the
  // duration of chooseArtifact can't be silently dropped from the /api/compose body by an early click.
  if(busy)composeBusy.add(kind);else composeBusy.delete(kind);
  const b=$('#cmp-run');if(b)b.disabled=composeBusy.size>0;
}
async function sha256Hex(file){
  const buf=await crypto.subtle.digest('SHA-256',await file.arrayBuffer());
  return Array.from(new Uint8Array(buf)).map(b=>b.toString(16).padStart(2,'0')).join('');
}
function renderComposeZone(kind){
  const el=$('#cmp-'+kind+'-state');const clr=$('#cmp-'+kind+'-clear');if(!el)return;const s=composeState[kind];
  if(!s){el.textContent='';el.classList.remove('reused','inherited');if(clr)clr.hidden=true;return;}
  // textContent (not innerHTML): the file name comes from a file input / server seed, so never reinterpret it as HTML.
  let tag='(uploaded)';
  if(s.inherited)tag='(inherited)';
  else if(s.reused)tag='(already stored — skipped)';
  el.textContent=s.filename+' · '+s.sha.slice(0,12)+'… '+tag;
  el.classList.toggle('reused',!!s.reused&&!s.inherited);
  el.classList.toggle('inherited',!!s.inherited);
  if(clr)clr.hidden=false;
}
// Beside each drop zone, name the target that still needs that leg (BE-0552). textContent: the
// target name comes from the bound config.
function renderComposeMissing(missing){
  ['scenarios','binary'].forEach(kind=>{
    const el=$('#cmp-'+kind+'-missing');if(!el)return;
    const names=(Array.isArray(missing)?missing:[]).filter(m=>m&&m.leg===kind).map(m=>m.target);
    el.hidden=!names.length;
    el.textContent=names.length?'missing for target '+names.join(', '):'';
  });
}
function clearComposeZone(kind){
  composeState[kind]=null;renderComposeZone(kind);
  const err=$('#cmp-error');if(err)err.hidden=true;
}
async function seedComposeFromCurrent(){
  // Align zones with the active composed bind. Empty zones and previously inherited ones refresh
  // from the GET; a zone the user uploaded in this modal session (`inherited:false`) stays put so
  // a mid-session seed cannot clobber an in-flight pick. A kind absent from the seed clears an
  // inherited zone (e.g. after a Git/fs/zip rebind that leaves no composition).
  let d;
  try{d=await getJSON('/api/compose/current',null);}catch(e){return;}
  if(!d||typeof d!=='object'||!d.artifacts||typeof d.artifacts!=='object')d={artifacts:{}};
  renderComposeMissing(d.missing);
  COMPOSE_KINDS.forEach(kind=>{
    const cur=composeState[kind];
    if(cur&&!cur.inherited)return;  // in-session upload/overwrite — keep it
    const a=d.artifacts[kind];
    if(!a||typeof a.sha256!=='string'||!a.sha256){
      if(cur&&cur.inherited){composeState[kind]=null;renderComposeZone(kind);}
      return;
    }
    composeState[kind]={sha:a.sha256,filename:(typeof a.filename==='string'&&a.filename)?a.filename:kind,reused:true,inherited:true};
    renderComposeZone(kind);
  });
}
async function chooseArtifact(kind,file){
  if(!file)return;
  const err=$('#cmp-error'),state=$('#cmp-'+kind+'-state');err.hidden=true;
  composeState[kind]=null;renderComposeZone(kind);
  setComposeBusy(kind,true);  // cleared in finally, so every exit path re-enables the button
  try{
    // Content-addressing is computed in the browser, which needs WebCrypto — only available in a
    // secure context (HTTPS or localhost). Say so plainly rather than surfacing a generic read error
    // when serve is reached over plain HTTP on a non-localhost host.
    if(!(window.crypto&&crypto.subtle)){state.textContent='';err.textContent='composing from artifacts needs a secure context (open serve over HTTPS or on localhost)';err.hidden=false;return;}
    state.textContent='Hashing '+file.name+'…';
    let sha;
    try{sha=await sha256Hex(file);}
    catch(e){state.textContent='';err.textContent='could not read '+file.name;err.hidden=false;return;}
    // Skip the upload when the server already has these exact bytes (content-addressed dedup).
    let reused=false;
    try{const d=await getJSON('/api/artifacts/exists?kind='+kind+'&sha256='+sha,null);reused=!!(d&&d.exists);}
    catch(e){reused=false;}
    if(!reused){
      state.textContent='Uploading '+file.name+' ('+fmtSize(file.size)+')…';
      let d;
      try{
        const r=await fetch('/api/artifacts/'+kind,{method:'POST',headers:{'Content-Type':'application/octet-stream'},body:file});
        d=await r.json();
        if(!r.ok||d.error){state.textContent='';err.textContent=(d&&d.error)||'upload failed';err.hidden=false;return;}
      }catch(e){state.textContent='';err.textContent='upload failed';err.hidden=false;return;}
    }
    composeState[kind]={sha:sha,filename:file.name,reused:reused,inherited:false};
    renderComposeZone(kind);
  }finally{setComposeBusy(kind,false);}
}
async function composeAndLoad(){
  const err=$('#cmp-error'),meta=$('#cmp-meta'),btn=$('#cmp-run');err.hidden=true;
  if(!composeState.config){err.textContent='a config artifact is required';err.hidden=false;return;}
  const body={config:composeState.config.sha,filename:composeState.config.filename};
  // scenariosName names a single-.yaml scenarios artifact server-side; omit it for a .zip so the
  // same zip under two filenames stays one cache entry (the compose key is salted only by this name).
  if(composeState.scenarios){body.scenarios=composeState.scenarios.sha;if(!/\.zip$/i.test(composeState.scenarios.filename))body.scenariosName=composeState.scenarios.filename;}
  if(composeState.binary)body.binary=composeState.binary.sha;
  // Guard against a double-click firing two concurrent /api/compose calls; the finally restores
  // disabled from composeBusy so a zone that began uploading during the POST keeps the button off.
  if(btn)btn.disabled=true;
  meta.hidden=false;meta.textContent='Composing…';
  try{
    const d=await postJSON('/api/compose',body,{error:'compose failed'});
    if(!d||d.error){meta.hidden=true;err.textContent=(d&&d.error)||'compose failed';err.hidden=false;return;}
    meta.textContent='Composed and bound '+((d.targets||[]).length)+' target(s)';
    renderComposeMissing(d.missing);
    // The bind just succeeded — keep the zones as the new inherited seed for the next open.
    COMPOSE_KINDS.forEach(kind=>{if(composeState[kind])composeState[kind]={...composeState[kind],inherited:true,reused:true};renderComposeZone(kind);});
    setCfgName(d.config,true);closeFs();await loadShared();
  }finally{if(btn)btn.disabled=composeBusy.size>0;}
}

// Wire every static listener. Called once by the entry module's boot after all sections evaluate.
function initPanels(){
  // The run-history label switcher (BE-0404 unit 4), beside the config name it partitions by.
  const labelsw=$('#labelsw');
  if(labelsw)labelsw.addEventListener('change',e=>onLabelChange(e.target.value));
  // Record.
  const startRecord=async()=>{
    const goal=$('#rec-goal').value.trim();
    if(!goal){setStatus($('#rec-status'),'enter a goal first','ng');return}
    // Record's own pane clearing (the shared start skeleton lives in startJob). Clear any prior
    // in-place run so its report/status don't linger over a fresh authoring. The report / status live
    // in the Run-result pane, which the tiler detaches while hidden, so guard the lookups — they're
    // null until a run has shown the pane.
    $('#rec-out').textContent='';
    $('#rec-yaml').value='';$('#rec-save').disabled=true;$('#rec-yamlinfo').textContent='';state.recPath=null;
    // Record abandons an in-place run's stream, so its button and refs go back to idle with it.
    if(state.recRunPoll){state.recRunPoll.close();state.recRunPoll=null;state.recRunJobId=null;
      setBusy($('#rec-run'),$('#rec-runstop'),false);}
    $('#rec-run').disabled=true;
    const rep0=$('#rec-report');if(rep0)rep0.innerHTML='';
    const rs0=$('#rec-runstatus');if(rs0)setStatus(rs0,'','');
    hideReportPanel();hideHandoffPanel();
    state.recPoll=await recordJob({body:{
      goal,target:$('#rec-target').value,
      udid:$('#rec-device').value||'booted',name:$('#rec-name').value.trim()||undefined,
      erase:$('#rec-erase').checked,systemAlertHandling:$('#rec-nodismiss').checked?false:undefined,
      headed:$('#rec-headed').checked||undefined}});
  };
  // One record start, or (with `resume`) the one a reload left running.
  const recordJob=extra=>startJob({
    prev:state.recPoll,btn:$('#rec-go'),stop:$('#rec-stop'),busyLabel:'Authoring…',status:$('#rec-status'),
    url:'/api/record',key:'record',...extra,
    onStart:d=>{state.recPath=d.path;state.recJobId=d.jobId;},
    onEnd:()=>{state.recPoll=null;state.recJobId=null;hideHandoffPanel();syncRecActions();},
    onReset:()=>{$('#rec-out').textContent='';},
    onLog:line=>appendLine($('#rec-out'),line),onDone:recDone,onHuman:onHandoffRequest});
  // Run the current scenario in place, without switching to Replay. Persist the YAML first (creating
  // the file for hand-pasted YAML; a parse error means it isn't runnable, so it's surfaced and Run
  // stops), then start a normal run: the live log streams to the Progress console (like Generate) and
  // only the final report lands in the dismissable Run-result pane.
  const startRecRun=async()=>{
    const yaml=$('#rec-yaml').value;
    if(!yaml.trim())return;
    const target=$('#rec-target').value;
    const rs=()=>$('#rec-runstatus');
    state.recRunPoll=await startJob({
      prev:state.recRunPoll,btn:$('#rec-run'),stop:$('#rec-runstop'),busyLabel:'Running…',status:rs,
      url:'/api/run',body:async()=>{
        // Re-evaluate the scenario on every Run: clear a prior syntax error first, so a since-fixed
        // scenario shows no stale error and only a still-broken one re-surfaces below.
        setStatus($('#rec-status'),'','');
        const sd=await postJSON('/api/scenario',{target,path:recRunRef(),yaml},{error:'request failed'});
        if(sd.error){setStatus($('#rec-status'),sd.error,'ng');return null;}
        state.recPath=sd.path;$('#rec-yamlinfo').textContent=state.recPath.split('/').pop();loadScenarios();
        $('#rec-out').textContent='';  // the live run log shares the Progress console, like Generate
        showReportPanel();  // attaches the pane, so the report / status lookups resolve
        const rep=$('#rec-report');if(rep)rep.innerHTML='';
        return {scenario:state.recPath,target,udid:$('#rec-device').value||'booted',
          erase:$('#rec-erase').checked||undefined,systemAlertHandling:$('#rec-nodismiss').checked?false:undefined};
      },
      onStart:d=>{state.recRunJobId=d.jobId;},
      onEnd:()=>{state.recRunPoll=null;state.recRunJobId=null;},
      onReset:()=>{$('#rec-out').textContent='';},
      onLog:line=>appendLine($('#rec-out'),line),onDone:recRunDone});
  };
  const saveRecYaml=()=>once('rec-save',$('#rec-save'),async()=>{
    if(!$('#rec-yaml').value.trim())return;
    $('#rec-save').textContent='Saving…';
    let d;
    try{
      const r=await fetch('/api/scenario',{method:'POST',headers:{'Content-Type':'application/json'},
        body:JSON.stringify({target:$('#rec-target').value,path:recRunRef(),yaml:$('#rec-yaml').value})});
      d=await r.json();
    }catch(e){d={error:'save failed'};}
    $('#rec-save').textContent='Save';
    if(d.error){setStatus($('#rec-status'),d.error,'ng')}
    else{state.recPath=d.path;$('#rec-yamlinfo').textContent=state.recPath.split('/').pop();setStatus($('#rec-status'),'saved ✓','ok');loadScenarios();refreshLegGate()}
  });
  // Replay.
  wireFileZone($('#replay-upload-pick'),$('#replay-upload-file'),$('#replay-upload-drop'),chooseReplayUpload);
  initRunBinary();
  // One Replay run start, or (with `resume`) the one a reload left running.
  const replayJob=extra=>startJob({
    prev:state.poll,btn:$('#go'),stop:$('#stop'),busyLabel:'Running…',status:$('#status'),
    url:'/api/run',key:'run',...extra,
    onStart:d=>{state.runJobId=d.jobId;clearRunBinary();},
    onEnd:()=>{state.poll=null;state.runJobId=null;},
    onReset:()=>{$('#out').textContent='';},
    onLog:line=>appendLine($('#out'),line),onDone:runDone});
  const startReplayRun=async()=>{
    if(hook('fanOut')())return hook('dispatchRunSet')();  // the server routes each job by platform (BE-0484)
    // A binary still hashing or uploading is not yet named by the run, so starting now would run
    // against the bound build without saying so.
    if(runBinaryBusy){setStatus($('#status'),'the binary is still uploading — try again once it finishes','ng');return;}
    $('#out').textContent='';  // Replay's own pane clearing (the shared start skeleton lives in startJob)
    clearReport(NO_REPORT_YET);
    state.poll=await replayJob({body:{
      scenario:$('#scn').value,target:$('#target').value,udid:pickedUdids().join(',')||'booted',
      workers:parseInt($('#workers').value,10)||1,headed:$('#headed').checked||undefined,
      erase:$('#erasedev').checked||undefined,rebuild:$('#rebuild').checked||undefined,
      systemAlertHandling:$('#nodismiss').checked?false:undefined,...runBinaryOverride()}});
    if(!state.poll)clearReport(NO_REPORT);  // the run never started
  };
  // Reattach to the jobs a reload left running in this tab.
  const record=savedJob('record'),replay=savedJob('run');
  if(record){$('#rec-run').disabled=true;recordJob({resume:record}).then(es=>{state.recPoll=es;});}
  if(replay)replayJob({resume:replay}).then(es=>{state.poll=es;});
  // Record and Replay (BE-0560 unit 3, rule 4): one delegated listener per event type on each
  // screen root, dispatching on the control's id, instead of a binding per control. The two
  // modals Record/Replay own (the human handoff and the scenario viewer) are their own roots
  // outside the <main> views, so each takes the same delegated shape. Exceptions that stay
  // per-element: wireFileZone's zones (drag/drop is rule 4's drag case, and the hidden file
  // input's change is part of that zone contract), the report bar's Triage / Copy-link buttons
  // and the triage panel's own buttons (renderRunReport/openTriage re-render them per report
  // and the panel also lives in the Evidence root — shared report infrastructure), the
  // document-level bajutsu:theme listener, and the topbar's label switcher above (no screen
  // root owns it).
  $('#view-record').addEventListener('click',e=>{
    if(e.target.closest('#rec-simrefresh')){loadSims();return}
    if(e.target.closest('#rec-go')){startRecord();return}
    if(e.target.closest('#rec-stop')){cancelJob(state.recJobId,$('#rec-stop'));return}
    if(e.target.closest('#rec-run')){startRecRun();return}
    if(e.target.closest('#rec-runstop')){cancelJob(state.recRunJobId,$('#rec-runstop'));return}
    // Dismiss the Run-result pane with its X. A run in progress keeps going (Stop lives on the
    // Generated scenario panel) and the pane reappears on the next Run.
    if(e.target.closest('#rec-runclose')){hideReportPanel();return}
    if(e.target.closest('#rec-save')){saveRecYaml();return}
  });
  $('#view-record').addEventListener('input',e=>{
    if(e.target.closest('#rec-yaml'))syncRecActions();
  });
  const handoff=$('#rec-handoffmodal');
  handoff.addEventListener('click',e=>{
    if(e.target.closest('#rec-handoff-send')){const v=$('#rec-handoff-value').value.trim();if(v)sendHandoff({values:[v]});return}
    if(e.target.closest('#rec-handoff-acted')){sendHandoff({acted:true});return}
    if(e.target.closest('#rec-handoff-cancel')){sendHandoff({cancelled:true});return}
  });
  handoff.addEventListener('input',e=>{
    if(e.target.closest('#rec-handoff-value'))syncHandoffSend();
  });
  handoff.addEventListener('keydown',e=>{
    if(e.target.closest('#rec-handoff-value')&&e.key==='Enter'&&!$('#rec-handoff-send').disabled)$('#rec-handoff-send').click();
  });
  $('#view-replay').addEventListener('click',e=>{
    if(e.target.closest('#viewscn')){openScnView();return}
    if(e.target.closest('#run-open-evidence')){openRunInEvidence();return}
    if(e.target.closest('#simrefresh')){loadSims();return}
    if(e.target.closest('#go')){startReplayRun();return}
    if(e.target.closest('#stop')){cancelJob(state.runJobId,$('#stop'));return}
  });
  $('#view-replay').addEventListener('change',e=>{
    if(e.target.closest('#scn')){showInfo();replayAudit();hook('replayCodegen').reset();return}
    // A target whose platform takes no binary puts the field out of play, so the choice must not
    // survive the switch: it would otherwise hold #rebuild disabled with nothing on screen
    // saying why. The check waits a task: syncPlatform's own change listener on #target is what
    // hides the field, and a microtask would land between the two on a user-dispatched event.
    if(e.target.closest('#target')){setTimeout(()=>{if(getComputedStyle($('#run-binary')).display==='none')clearRunBinary();},0);return}
    if(e.target.closest('#run-binary-stored')){
      runBinary.sha=e.target.value||null;
      runBinaryStatus(runBinary.sha?'Using the stored binary '+runBinary.sha.slice(0,12)+'…':'',runBinary.sha?'ok':'');
    }
  });
  $('#scnviewmodal').addEventListener('click',e=>{
    if(e.target.closest('#scnviewclose')){closeScnView();return}
    if(e.target.closest('#scnview-structured')){scnViewMode(false);return}
    if(e.target.closest('#scnview-raw')){scnViewMode(true);return}
    if(e.target===$('#scnviewmodal'))closeScnView();
  });
  // Trash, Stats, Flaky, Usage, and Coverage (BE-0560 unit 3, rule 4): one delegated listener
  // per screen root instead of a binding per control. The roots' static controls dispatch by id;
  // the Trash rows' catalog buttons dispatch on their data-action. The Comparison panel inside
  // the Insights root is serve.metrics.mjs's own root and delegation, so its refresh is ignored
  // here and handled there.
  $('#view-trash').addEventListener('click',e=>{
    if(e.target.closest('#trash-refresh')){loadTrash();return}
    const act=e.target.closest('[data-action]');if(!act)return;
    const li=act.closest('li[data-id]');if(!li)return;
    if(act.dataset.action==='restore')restoreTrashRun(li.dataset.id);
    else if(act.dataset.action==='purge')purgeTrashRun(li.dataset.id);
    else if(act.dataset.action==='release')releaseTrashRun(li.dataset.id);
  });
  $('#view-insights').addEventListener('click',e=>{
    const btn=e.target.closest('button');if(!btn)return;
    if(btn.id==='stats-refresh')loadStats();
    else if(btn.id==='flaky-refresh')loadFlaky();
    else if(btn.id==='usage-refresh')loadUsage();
    else if(btn.id==='cov-go')loadCoverage();
  });
  $('#view-insights').addEventListener('change',e=>{
    if(e.target.id==='cov-target')loadCoverageRuns();
  });
  // Upload & compose file zones (BE-0073 bundle upload, BE-0268 compose-from-artifacts). Both go
  // through wireFileZone; every element may be absent in a hosted deployment, so each binding self-guards.
  wireFileZone($('#up-pick'),$('#up-file'),$('#up-drop'),chooseUploadConfig);
  COMPOSE_KINDS.forEach(kind=>{
    wireFileZone(
      $('#cmp-'+kind+'-pick'),$('#cmp-'+kind+'-file'),$('#cmp-'+kind+'-drop'),f=>chooseArtifact(kind,f));
  });
  // The compose zones' Clear buttons and the Compose & load button dispatch from the Config
  // panel root (BE-0560 unit 3); the zones' pick/drop wiring stays in wireFileZone above.
  const cfgPanel=$('#setpanel-config');
  if(cfgPanel)cfgPanel.addEventListener('click',e=>{
    if(e.target.closest('#cmp-run')){composeAndLoad();return}
    const clr=e.target.closest('[id^="cmp-"][id$="-clear"]');
    if(clr)clearComposeZone(clr.id.slice(4,-6));
  });
}

// Repoint every history-backed view at the chosen partition at once: the evidence library, the Stats
// dashboard, and the Flaky panel all read the same run history, so leaving one on the previous
// label would have the three disagree about what the deployment ran (BE-0404 unit 4).
async function onLabelChange(value){
  setLabelChoice(value);
  if(!$('#view-evidence').hidden)await hook('loadEvidence')();
  if(!$('#view-stats').hidden)loadStats();
  if(!$('#view-flaky').hidden)loadFlaky();
}

registerHooks({loadStats, loadFlaky, loadUsage, coverageInit, showInfo, replayAudit, onSimChange, loadTrash, seedComposeFromCurrent, renderRunReport, openTriage, setReport,
  clearRunSetReport:()=>clearReport(NO_REPORT_YET)});

export {
  loadStats, loadFlaky, loadUsage, coverageInit, showInfo, replayAudit, onSimChange,
  initPanels, loadTrash, seedComposeFromCurrent, onLabelChange, setReport, renderRunReport, openTriage,
};
