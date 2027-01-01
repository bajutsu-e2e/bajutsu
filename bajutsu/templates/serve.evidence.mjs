// serve.evidence.mjs — the evidence library (BE-0554), the screen the Web UI opens on: every stored
// run and crawl, a run's own report in the middle, and what to do with the selected step on the
// right. It began as the Evidence tab (BE-0545) and absorbed the Replay and Crawl History lists, and
// its share URLs open a spot in a report (BE-0544). A serve.*.mjs section module (BE-0247); its body
// only defines, and initEvidence() wires the listeners. Everything here reads stored results: no
// device, no AI, and no verdict. The comparison and the filters are pure (serve.compare.mjs).
import {$, esc, getJSON, isFetchError, FETCH_ERROR, wireHistoryList, pushAddress, labelParam,
  copyShareLink, switchOrg, activeOrg, orgChoices, ALL_LABELS, canEdit, hook, registerHooks,
  canRelease, lockBadge, placeHold, releaseHold, pollWhileVisible} from './serve.core.mjs';
import {collectionQuery, shareQuery} from './serve.share.mjs';
import {component} from './serve.components.mjs';
import {sequence, runDot, runVerdict, runCancelNote} from './serve.pure.mjs';
import {compareRuns, filterRuns, holdLines, holdNote, isHeld, runTime, sharedScenarios} from './serve.compare.mjs';

const lib={
  kind:'runs',
  runs:[], crawls:[],
  filter:{q:'',verdict:'',evidence:[],platform:'',since:'',trust:''},
  // A Stats or run-set link's run ids (BE-0241, BE-0465): {ids, label, group}, or null.
  drill:null,
  selected:null,   // the open run's or crawl's id
  spot:null,       // the step chosen in the report: {scenario, step, ok}
  compare:null,    // the second run's id while the center shows the comparison
  review:false,    // per-screen; never remembered, so a page always opens with it off
  collection:null, // the collection a followed member address links back to (BE-0574)
};
let runSel=null,crawlSel=null;
let paneCtx=null;  // {spot, fs, r, id} or {crawl} from the last action-pane render, for its delegated clicks
// The last list each poll drew, so an unchanged poll leaves the rows (and their thumbnails) alone.
let drawnRuns='',drawnCrawls='';
// The query the address bar holds while this screen is on, which leaves the address bar with the
// screen and returns with it.
let address='';
function holdShareAddress(search){address=search}
function syncShareAddress(view){
  // With no run open the address still names the list on show: ?tab=evidence, plus kind=crawls.
  if(view==='evidence'){
    if(!address&&new URLSearchParams(location.search).get('tab')==='history')return;  // a drilldown link keeps its own address
    history.replaceState(null,'',location.pathname+(address||'?tab=evidence'+(lib.kind==='crawls'?'&kind=crawls':'')));return}
  if(new URLSearchParams(location.search).get('tab')==='evidence')history.replaceState(null,'',location.pathname);
}
function setAddress(spot){
  address=shareQuery({...spot,org:activeOrg,collection:lib.collection});
  if(!$('#view-evidence').hidden)syncShareAddress('evidence');
}
const runById=id=>lib.runs.find(r=>r.id===id);

// ---- the list ----
const listTurn=sequence();  // the poll, a refresh, and a narrowed list can all be reading at once
async function loadEvidence(){
  const claim=listTurn();
  // A run-set link re-reads its group on every load, so a group still running gains its runs. It
  // reads every label: a run-set may run under another label than the one the viewer has selected.
  if(lib.drill&&lib.drill.group&&!await refreshGroup(claim)){
    if(!claim())return;
    drawnRuns='';
    $('#ev-list').innerHTML='<li class="muted" data-testid="evidence.history-error">Couldn’t load this run-set. Refresh to retry.</li>';
    $('#ev-drill').hidden=true;
    if(runSel)runSel.sync();
    return;
  }
  const labels=lib.drill&&lib.drill.group?'?label='+encodeURIComponent(ALL_LABELS):labelParam('?');
  const [runs,crawls]=await Promise.all([getJSON('/api/runs'+labels,FETCH_ERROR),getJSON('/api/crawl/runs',FETCH_ERROR)]);
  if(!claim())return;  // a later read has already drawn the lists
  // A failed read says so, rather than reading as an empty history (#1716).
  if(isFetchError(runs)){drawnRuns='';$('#ev-list').innerHTML='<li class="muted" data-testid="evidence.history-error">Couldn’t load past runs. Refresh to retry.</li>'}
  else if(runs){const k=JSON.stringify(runs);if(k!==drawnRuns){
    drawnRuns=k;lib.runs=runs;renderRuns();
    // A followed link can open its run before the list arrives; the pane's facts come from the list.
    if(lib.kind==='runs'&&lib.selected)renderActions();
  }}
  if(isFetchError(crawls)){drawnCrawls='';$('#ev-crawls').innerHTML='<li class="muted" data-testid="evidence.crawls-error">Couldn’t load past crawls. Refresh to retry.</li>'}
  else if(crawls){const k=JSON.stringify(crawls);if(k!==drawnCrawls){drawnCrawls=k;lib.crawls=crawls;renderCrawls()}}
  syncReviewAccess();
}
async function refreshGroup(claim){
  const group=lib.drill.group;
  const read=await getJSON('/api/run-set/'+encodeURIComponent(group),FETCH_ERROR);
  if(isFetchError(read)||!read||!Array.isArray(read.jobs))return false;
  if(lib.drill&&lib.drill.group===group&&claim()){  // never narrow to an older read's runs
    const ids=new Set(read.jobs.map(j=>j.runId).filter(Boolean));
    if([...ids].join()!==[...lib.drill.ids].join())drawnRuns='';  // the set grew: draw it again
    lib.drill.ids=ids;
  }
  return true;
}
// A collection's runs narrow the list through the same drilldown a run-set link uses (BE-0575).
function narrowTo({ids,label}){setDrilldown({ids,label});drawnRuns='';loadEvidence()}
function shareQueryBack(slug){
  return '/'+collectionQuery({slug,org:activeOrg});
}
function setDrilldown({ids,label,group}){
  const clean=(ids||[]).map(s=>String(s).trim()).filter(Boolean);
  lib.drill=group?{ids:new Set(),label:'run-set',group}:clean.length?{ids:new Set(clean),label:label||''}:null;
}
function clearDrilldown(){
  lib.drill=null;drawnRuns='';
  // A reload after "clear" must not reinstate the filter from the address.
  history.replaceState(null,'',location.pathname);
  loadEvidence();
}

// runTime reads the id as UTC, so the row shows the start in the viewer's own time zone.
function fmtTime(id){
  const t=runTime(id);
  return t===null?'':new Date(t).toLocaleString();
}
const BADGE={video:'video',network:'network',deviceLog:'log',crash:'crash'};
function thumbURL(id,path){
  return '/runs/'+encodeURIComponent(id)+'/'+String(path).split('/').map(encodeURIComponent).join('/');
}
// How far an executor claim can be believed (BE-0576, BE-0581): ✓✓ a registered environment signed it,
// ✓ a key of the org signed it, ● serve authenticated the caller, ~ the run or an uploader only claims it, – the run predates the stamp.
const TRUST={attested:['✓✓','signed by an execution environment this organization registered'],verified:['✓','signed by a key of this organization'],authenticated:['●','recorded by serve from the caller it authenticated'],declared:['~','a claim, not checked'],unknown:['–','recorded before executors were stamped']};
function execMark(b){const t=TRUST[b&&b.trust]||TRUST.unknown;return `<span class="evtrust" title="${esc(t[1])}">${t[0]}</span>`;}
// `bound` is not a rank (BE-0581): a registered CI workflow uploaded the run over a session serve verified.
function boundMark(r){const c=r&&r.ciAttestation;return c&&c.bound?`<span class="evbound" data-testid="evidence.bound" title="uploaded by ${esc(ciText(c))}, a workflow this organization registered">bound</span>`:'';}
function ciText(c){return [c.repository,c.workflowRef,c.sha?c.sha.slice(0,7):'',c.checkRunId?'job '+c.checkRunId:''].filter(Boolean).join(' · ');}
function chainText(r){return r&&r.chainCheck&&r.chainCheck.compared?'compared with '+(r.chainCheck.records?r.chainCheck.records+' hashes':'the hashes')+' the runner reported while it ran':r&&r.chainCheck&&r.chainCheck.compared===false?'not compared: no hashes were reported while the run executed':'';}
function execText(b){return b?`${b.label} (${b.kind}) ${(TRUST[b.trust]||TRUST.unknown)[0]}`:'';}
function runRow(r){
  const fs=r.failingStep;
  const thumb=r.thumbnail?`<img loading="lazy" alt="" src="${esc(thumbURL(r.id,r.thumbnail))}">`:'';
  const badges=(r.evidence||[]).map(k=>component('evidence-badge').render(k,{label:BADGE[k]||k,testid:'evidence.badge-'+(BADGE[k]||k)})).join('');
  const sum=`${r.passed}/${r.total}${r.notApplicable?' · '+r.notApplicable+' n/a':''}${runCancelNote(r)}${r.scenarios.length?' · '+esc(r.scenarios.join(', ')):''}`;
  return `<li data-id="${esc(r.id)}" data-ok="${r.ok?1:0}" class="evrow${r.id===lib.selected||r.id===lib.compare?' sel':''}">`
    +`<input type="checkbox" class="rowck" aria-label="select run" data-testid="evidence.history-select" value="${esc(r.id)}">`
    +`<span class="bj-thumb evthumb">${thumb}</span>`
    +`<button type="button" class="evmain" data-testid="evidence.history-open"><span class="evline"><span class="dot ${runDot(r)}"></span><span class="hid">${esc(r.id)}</span>`
    +(r.platform?`<span class="evplat">${esc(r.platform)}</span>`:'')
    +lockBadge(holdLines(r).join('\n'),'evidence.held')
    +`<span class="evexec" data-testid="evidence.executor">${r.executor?esc(r.executor.label)+' ':''}${execMark(r.executor)}${boundMark(r)}</span></span>`
    +`<span class="hsum">${sum}</span>`
    +(fs?`<span class="evfail" data-testid="evidence.failing-step" title="${esc(fs.reason||'')}">✗ ${esc(fs.scenario)} · ${esc(fs.step)} ${esc(fs.action)}${fs.reason?' — '+esc(fs.reason):''}</span>`:'')
    +(badges?`<span class="evbadges">${badges}</span>`:'')
    +`<span class="evtime">${esc(fmtTime(r.id))}</span></button>`
    +`<button type="button" class="rowdel" title="Delete this run" aria-label="Delete run" data-testid="evidence.history-delete">&#128465;</button></li>`;
}
function renderRuns(){
  renderPlatforms();
  const f={...lib.filter,ids:lib.drill?lib.drill.ids:null};
  const shown=filterRuns(lib.runs,f,Date.now());
  const ul=$('#ev-list');
  const box=$('#ev-drill');
  if(lib.drill){
    $('#ev-drill-label').textContent=`filtered: ${lib.drill.label?lib.drill.label+' ':''}(${shown.length} run${shown.length===1?'':'s'})`;
    box.hidden=false;
  }else box.hidden=true;
  if(!lib.runs.length)ul.innerHTML='<li class="muted" data-testid="evidence.history-empty">no runs yet</li>';
  else if(!shown.length)ul.innerHTML='<li class="muted" data-testid="evidence.history-none">no runs match these filters</li>';
  else ul.innerHTML=shown.map(runRow).join('');
  if(runSel)runSel.sync();
  syncCompare();
}
// The platform options are drawn from the runs present, so a filter never offers an empty choice.
function renderPlatforms(){
  const have=[...new Set(lib.runs.map(r=>r.platform).filter(Boolean))].sort();
  const box=$('#ev-platforms');
  const key=have.join('\n');
  if(box.dataset.key===key)return;
  box.dataset.key=key;
  if(lib.filter.platform&&!have.includes(lib.filter.platform))lib.filter.platform='';
  box.hidden=!have.length;
  box.querySelectorAll('.fopt').forEach(o=>o.remove());
  box.insertAdjacentHTML('beforeend',have.map(p=>`<label class="fopt"><input type="radio" name="ev-platform" data-filter="platform" data-value="${esc(p)}" data-testid="evidence.filter-platform"${lib.filter.platform===p?' checked':''}><span>${esc(p)}</span></label>`).join(''));
}
function crawlRow(r){
  return `<li data-id="${esc(r.id)}" data-testid="evidence.crawl-item"${r.id===lib.selected?' class="sel"':''}>`
    +`<input type="checkbox" class="rowck" aria-label="select crawl for deletion" data-testid="evidence.crawl-select" value="${esc(r.id)}">`
    +`<button type="button" class="evmain"><span class="evline"><span class="hid">${esc(r.id)}</span>${lockBadge(holdLines(r).join('\n'),'evidence.held')}</span>`
    +`<span class="hsum">${r.screens} screens · ${r.transitions} transitions${r.crashes?' · '+r.crashes+' crashes':''}</span>`
    +(r.crashes?`<span class="evbadges">${component('evidence-badge').render('crash')}</span>`:'')
    +`<span class="evtime">${esc(fmtTime(r.id))}</span></button>`
    +`<button type="button" class="rowdel" title="Delete this crawl" aria-label="Delete crawl" data-testid="evidence.crawl-delete">&#128465;</button></li>`;
}
function renderCrawls(){
  const q=lib.filter.q.trim().toLowerCase();
  const shown=lib.crawls.filter(r=>!q||r.id.toLowerCase().includes(q));
  const ul=$('#ev-crawls');
  ul.innerHTML=lib.crawls.length?(shown.length?shown.map(crawlRow).join(''):'<li class="muted">no crawls match</li>')
    :'<li class="muted" data-testid="evidence.crawls-empty">no crawls yet</li>';
  if(crawlSel)crawlSel.sync();
}
function setKind(kind){
  lib.kind=kind;
  $('#view-evidence').classList.toggle('crawls',kind==='crawls');
  document.querySelectorAll('#sidebar .kindtab').forEach(b=>b.classList.toggle('active',b.dataset.kind===kind));
  $('#ev-title').textContent=kind==='runs'?'Runs':'Crawls';
  $('#ev-list').hidden=kind!=='runs';$('#ev-crawls').hidden=kind!=='crawls';
  // The run filters and Compare speak of runs; a crawl has no verdict, evidence, or comparison. The
  // bulk bar serves both lists, and each render repaints it for the list on show.
  $('#ev-filterpop').hidden=kind!=='runs';closeFilters();
  $('#ev-compare').hidden=kind!=='runs';
  if(kind==='runs')renderRuns();else renderCrawls();
}
// One option of the filter popover changed. Evidence kinds are a set; verdict, time, and platform
// are one choice each, so choosing the one already on clears it (a radio cannot be unticked by hand).
function toggleFilter(input){
  const {filter:key,value}=input.dataset,f=lib.filter;
  if(key==='evidence')f.evidence=input.checked?[...f.evidence.filter(k=>k!==value),value]:f.evidence.filter(k=>k!==value);
  else{
    f[key]=f[key]===value?'':value;
    input.checked=f[key]===value;
  }
  syncFilterCount();
  renderRuns();
}
function filterCount(){const f=lib.filter;return (f.verdict?1:0)+f.evidence.length+(f.since?1:0)+(f.platform?1:0)+(f.trust?1:0)}
function syncFilterCount(){
  const n=filterCount(),c=$('#ev-filtercount');
  c.textContent=String(n);c.hidden=!n;
  $('#ev-filterclear').hidden=!n;
}
function openFilters(open){
  $('#ev-filtermenu').hidden=!open;
  $('#ev-filterbtn').setAttribute('aria-expanded',String(open));
}
function closeFilters(){openFilters(false)}
function clearFilters(){
  const f=lib.filter;f.verdict='';f.evidence=[];f.since='';f.platform='';f.trust='';
  document.querySelectorAll('#ev-filtermenu input[data-filter]').forEach(i=>{i.checked=false});
  syncFilterCount();renderRuns();
}

// ---- the report ----
// The report is a shadow root, out of reach of the serve CSS layers. Its buttons draw their glyph from CSS and
// hold no text, because report.js reads a row's first cell as the step number. The video overlay
// clones step rows, so the buttons are hidden there, where a clone carries no listener.
const SHARE_CSS='.share-copy{margin-left:.4rem;padding:0 .2rem;font:inherit;font-size:.75rem;cursor:pointer;background:none;border:1px solid transparent;border-radius:4px;opacity:.55;color:inherit}'
  +'.share-copy::before{content:"🔗"}.share-copy.copied::before{content:"✓"}'
  +'.share-copy:hover,.share-copy:focus-visible{opacity:1;border-color:currentColor}.vz .share-copy{display:none}'
  +'tr.share-mark{outline:2px solid var(--acc,#d97706);outline-offset:-2px}';
function copyButton(testid,label,spot){
  const b=document.createElement('button');
  b.type='button';b.className='share-copy';b.dataset.testid=testid;
  b.title=label;b.setAttribute('aria-label',label);
  b.addEventListener('click',e=>{
    e.preventDefault();e.stopPropagation();  // neither fold the scenario nor seek its video
    copyShareLink(b,spot);
  });
  return b;
}
// A report written before the attributes existed has nothing to hang a button on.
function addCopyButtons(sh,run){
  const style=document.createElement('style');style.textContent=SHARE_CSS;sh.appendChild(style);
  sh.querySelectorAll('details.scn[data-scenario]').forEach(scn=>{
    const scenario=scn.dataset.scenario;
    scn.querySelector('summary').appendChild(copyButton('evidence.copy-scenario','Copy link to this scenario',{run,scenario}));
    scn.querySelectorAll('tr[data-step]').forEach(row=>{
      // The number cell: every other cell gets a heading in the narrow layout once it holds anything.
      row.firstElementChild.appendChild(copyButton('evidence.copy-step','Copy link to this step',{run,scenario,step:row.dataset.step}));
    });
  });
}
// Open the named scenario and step. False when this report does not name them.
function revealSpot(sh,{scenario,step}){
  if(!scenario)return true;
  const scn=[...sh.querySelectorAll('details.scn')].find(d=>d.dataset.scenario===scenario);
  if(!scn)return false;
  scn.open=true;
  const row=step&&[...scn.querySelectorAll('tr[data-step]')].find(r=>r.dataset.step===step);
  if(!row){scn.scrollIntoView({block:'start'});return !step;}
  // report.js owns the tabs and the folds, so they are driven through its own controls.
  scn.querySelector('.tab[data-tab=steps]')?.click();
  scn.querySelector('.vt[data-view=rich]')?.click();
  if(row.hidden)scn.querySelector(`.grouptoggle[data-group-id="${row.dataset.groupId}"]`)?.click();
  sh.querySelectorAll('tr.share-mark').forEach(r=>r.classList.remove('share-mark'));
  row.classList.add('share-mark');
  row.scrollIntoView({block:'center'});
  return true;
}
// Review mode shows "Approve as baseline" in the report, so the report is drawn again when it turns.
function reportOptions(ok){return {ok,readOnly:!reviewOn(),embed:true,triage:false}}
// `quiet` is for the comparison's best-effort scroll, which no link asked for.
async function renderReport(host,id,ok,spot,{quiet=false}={}){
  const sh=await hook('renderRunReport')(host,id,reportOptions(ok));
  if(!sh)return null;
  addCopyButtons(sh,id);
  if(spot&&!revealSpot(sh,spot)&&!quiet)showShareNotice(host,'The linked scenario or step is not available in this report.');
  return sh;
}
// Show one run's report, then `spot` within it.
async function openEvidenceRun(id,{ok,spot}={}){
  hook('closeCollectionPage')();
  lib.selected=id;lib.compare=null;lib.spot=spot&&spot.step?{scenario:spot.scenario,step:spot.step}:null;
  const r=runById(id);
  if(ok===undefined&&r)ok=r.ok;
  const rep=$('#ev-report');
  rep.querySelector(':scope>.sharenotice')?.remove();
  // A run reached by Back or a link was clicked on no row, so the list is marked here.
  $('#ev-list').querySelectorAll('li[data-id]').forEach(li=>li.classList.toggle('sel',li.dataset.id===id));
  renderActions();
  const sh=await renderReport(rep,id,ok,spot);
  if(!sh||lib.selected!==id||lib.compare)return;  // another row was picked while this report loaded
  renderActions();
}
function showShareNotice(rep,text){
  const n=document.createElement('div');
  n.className='sharenotice';n.dataset.testid='evidence.share-notice';n.textContent=text;
  rep.querySelector(':scope>.sharenotice')?.remove();
  rep.insertBefore(n,rep.querySelector('.rephost'));
}
// A step chosen inside the report moves the action pane and the address (BE-0544's `step`).
function onStepSelect(e){
  const d=e.detail||{};
  if(!lib.selected||lib.compare||!d.step||!d.scenario)return;
  lib.spot={scenario:d.scenario,step:d.step,ok:d.ok};
  setAddress({run:lib.selected,scenario:d.scenario,step:d.step});
  renderActions();
}

// ---- holds (BE-0594) ----
// The held state of the run or crawl in the pane, and the buttons that change it.
function holdSection(r){
  // Offer nothing until the held state is known: "Hold" would overwrite a reason not yet read.
  if(!r)return '';
  const lines=holdLines(r);
  const btn=(label,action,testid)=>component('button-default').render('normal',{label,action,id:'ev-act-'+action,testid});
  const buttons=(canEdit?btn(r.hold?'Change reason':'Hold','hold','evidence.hold'):'')
    +(canRelease&&r.hold?btn('Release','release','evidence.release'):'');
  if(!lines.length&&!buttons)return '';
  return '<div class="evact-head">Hold</div>'
    +lines.map(l=>`<div class="subhint" data-testid="evidence.hold-reason">${esc(l)}</div>`).join('')
    +(buttons?`<div class="evact-btns">${buttons}</div>`:'');
}
// A run older than the list's window is read on its own.
const looked=new Map();
const heldEntry=id=>runById(id)||lib.crawls.find(x=>x.id===id)||looked.get(id);
async function lookUpHold(id){
  looked.set(id,null);
  const d=await getJSON('/api/runs/'+encodeURIComponent(id)+'/hold',null);
  if(!d){looked.delete(id);return}  // the next draw of the pane asks again
  looked.set(id,{id,...d});
  if(lib.selected===id)renderActions();
}
// The lists redraw from the server's answer, so the badge never runs ahead of the stored hold.
async function changeHold(release){
  const id=lib.selected,entry=heldEntry(id);
  if(!id)return;
  const changed=release?await releaseHold(id):await placeHold(id,entry&&entry.hold&&entry.hold.reason);
  if(!changed)return;
  drawnRuns='';drawnCrawls='';
  looked.delete(id);
  await loadEvidence();
  renderActions();
}
// The delete confirmation's line about the held runs among `ids`.
function heldRunsNote(ids){return holdNote(ids.filter(id=>isHeld(heldEntry(id))).length,ids.length)}

// ---- the action pane ----
function reviewOn(){return lib.review&&canEdit}
function syncReviewAccess(){
  // A caller without the editor role never sees a control that changes stored state. The server
  // refuses those calls anyway; the `noedit` class hides delete and Continue exploring, rows included.
  $('#ev-review-wrap').hidden=!canEdit;
  $('#view-evidence').classList.toggle('noedit',!canEdit);
  if(!canEdit&&lib.review){lib.review=false;$('#ev-review').checked=false}
}
function kv(pairs){return component('key-value').render('normal',{pairs})}
function renderActions(){
  const pane=$('#ev-actions');
  if(!$('#ev-collection').hidden)return;  // a collection's page owns the pane while it is open
  if(lib.kind==='crawls'){renderCrawlActions(pane);return;}
  const r=runById(lib.selected);
  if(!lib.selected){paneCtx=null;pane.innerHTML='<div class="empty muted">Pick a run, then a step in its report.</div>';return;}
  const fs=r&&r.failingStep;
  const spot=lib.spot||(fs&&fs.dir?{scenario:fs.dir,step:fs.step,ok:false}:null);
  let h=`<div class="evact-head">Run</div>`+kv([
    ['run',lib.selected],['verdict',r?runVerdict(r):''],['platform',r&&r.platform],
    ['label',r&&r.label],['target',r&&r.target],['time',fmtTime(lib.selected)],
    ['executor',r&&r.executor?execText(r.executor):'unknown'],
    // The key's holder wrote this one, so it is shown as their claim even on a signed run.
    ['ran as (claimed)',r&&r.originalExecutor?execText(r.originalExecutor):''],
    ['uploaded by',r&&r.uploader?execText(r.uploader):''],
    ['bound to',r&&r.ciAttestation&&r.ciAttestation.bound?ciText(r.ciAttestation):''],
    ['CI job (verified)',r&&r.ciAttestation&&!r.ciAttestation.bound?ciText(r.ciAttestation):''],
    ['step chain',chainText(r)],
  ]);
  if(lib.compare){
    h+=`<div class="evact-head">Comparing</div>`+kv([['with',lib.compare]])
      +`<div class="evact-btns">${component('button-default').render('normal',{label:'Back to the report',action:'end-compare',id:'ev-act-endcompare',testid:'evidence.end-compare'})}</div>`;
    pane.innerHTML=h;
    paneCtx={};
    return;
  }
  if(lib.collection){
    const back=shareQueryBack(lib.collection);
    h+=`<a class="bj-link" data-testid="evidence.back-to-collection" href="${esc(back)}">Back to collection ${esc(lib.collection)}</a>`;
  }
  if(spot){
    h+=`<div class="evact-head">${lib.spot?'Selected step':'First failing step'}</div>`+kv([
      ['scenario',spot.scenario],['step',spot.step],
      ['outcome',spot.ok===undefined?'':spot.ok?'passed':'did not pass'],
      ...(!lib.spot&&fs?[['action',fs.action],['reason',fs.reason]]:[]),
    ]);
  }
  h+='<div class="evact-btns">'
    +(spot&&!lib.spot?component('button-default').render('normal',{label:'Go to the failing step',action:'goto-failing',id:'ev-act-goto',testid:'evidence.goto-failing'}):'')
    +component('button-default').render('normal',{label:'Copy link'+(spot?' to this step':''),action:'copy-link',id:'ev-act-copy',testid:'evidence.copy-link'})
    +(spot?component('button-default').render('normal',{label:'Open in Authoring',action:'open-authoring',id:'ev-act-author',testid:'evidence.open-authoring'}):'')
    +`<a class="bj-btn bj-btn-default" data-testid="evidence.download" href="/runs/${esc(encodeURIComponent(lib.selected))}/archive.zip" download>Download .zip</a>`
    +'</div>';
  if(!r&&!looked.has(lib.selected))lookUpHold(lib.selected);
  h+=holdSection(heldEntry(lib.selected));
  // Adding to a collection changes stored state, so the editor alone is offered it; the server checks too.
  if(canEdit){
    const add=(label,action,testid)=>component('button-default').render('normal',{label,action,id:'ev-act-'+action,testid});
    h+='<div class="evact-head">Collection</div><div class="evact-btns evcoladd">'
      +add('Add run to collection','col-add-run','evidence.add-run')
      +(spot?add('Add scenario to collection','col-add-scenario','evidence.add-scenario')
        +add('Add step to collection','col-add-step','evidence.add-step'):'')
      +'</div>';
  }
  if(reviewOn()){
    h+=`<div class="evact-head">Review</div><div class="subhint">Approve a visual baseline from its row in the report.</div>`;
    if(r&&!r.ok)h+=`<div class="evact-btns">${component('button-primary').render('normal',{label:'Triage',action:'triage',id:'ev-act-triage',testid:'evidence.triage'})}</div>`
      +'<div class="triagepanel" id="triagepanel" data-testid="evidence.triage-panel" hidden></div>';
  }
  // A step click or a poll redraws the pane; a Triage under way for the same run survives it.
  const open=pane.dataset.run===lib.selected?pane.querySelector('#triagepanel:not([hidden])'):null;
  if(open)open.remove();
  pane.innerHTML=h;
  pane.dataset.run=lib.selected;
  if(open)pane.querySelector('#triagepanel')?.replaceWith(open);
  paneCtx={spot,fs,r,id:lib.selected};
}
// The file Triage diagnoses. A run of a scenario directory records the directory as `sourceName`,
// which Triage refuses, so the failing scenario's own file is read from the report, which shows
// each scenario's source file; the manifest does not record it. `sourceName` names the file of a
// single-file run, and otherwise draws the server's refusal rather than a guessed file.
function triageSource(fs,m){
  const sh=$('#ev-report .rephost')?.shadowRoot;
  const scn=fs&&sh&&[...sh.querySelectorAll('details.scn[data-scenario]')].find(d=>d.dataset.scenario===fs.dir);
  const file=scn&&scn.querySelector('.scnfile')?.textContent.trim();
  return file||(m&&m.sourceName)||null;
}
// The scenario name a run recorded under the directory a share URL names.
function scenarioName(dir){
  const r=runById(lib.selected);
  if(r&&r.failingStep&&r.failingStep.dir===dir)return r.failingStep.scenario;
  const base=String(dir||'').split('/').pop().replace(/^\d+-/,'');
  return (r&&r.scenarios||[]).find(n=>n===base)||base;
}

// ---- crawls ----
// A past crawl's map as a static view: its screens, the transitions between them, and the crash
// and flow files the crawl wrote. The live, interactive map stays in the Crawl tab.
async function openCrawl(r){
  hook('closeCollectionPage')();
  address='';syncShareAddress('evidence');  // a closed collection's link must not survive a reload
  lib.selected=r.id;lib.compare=null;lib.spot=null;
  const rep=$('#ev-report');
  rep.innerHTML='<div class="empty">Loading the screen map…</div>';
  renderActions();
  const m=await getJSON('/runs/'+encodeURIComponent(r.id)+'/screenmap.json',null);
  if(lib.selected!==r.id)return;
  if(!m){rep.innerHTML='<div class="empty" data-testid="report.error">Screen map unavailable.</div>';return;}
  const nodes=Array.isArray(m.nodes)?m.nodes:[],edges=Array.isArray(m.edges)?m.edges:[];
  const short=fp=>String(fp).slice(0,7);
  const shots=nodes.map(n=>`<figure class="evscreen"><img loading="lazy" alt="" src="/runs/${encodeURIComponent(r.id)}/screens/${encodeURIComponent(n.fingerprint)}.png"><figcaption>${esc(short(n.fingerprint))}${n.kind?' · '+esc(n.kind):''}</figcaption></figure>`).join('');
  const rows=edges.map(e=>{
    const act=e.action&&typeof e.action==='object'?(e.action.label||e.action.id||e.action.kind||JSON.stringify(e.action)):String(e.action||'');
    return `<tr><td>${esc(short(e.src))}</td><td>${esc(act)}</td><td>${esc(short(e.dst))}</td></tr>`;
  });
  rep.innerHTML=`<div class="evcrawl" data-testid="evidence.crawl-map">`
    +`<div class="evcrawl-head">${nodes.length} screens · ${edges.length} transitions · ${(m.crashes||[]).length} crashes${m.stop_reason?' · stopped: '+esc(m.stop_reason):''}</div>`
    +hook('crawlArtifactLinks')(r.id,'crashes','crashes',r.crashFiles)+hook('crawlArtifactLinks')(r.id,'flows','flows',r.flowFiles)
    +(shots?`<div class="evscreens">${shots}</div>`:'<div class="empty">No screens recorded.</div>')
    +(rows.length?component('table').render('normal',{head:['<th>From</th>','<th>Operation</th>','<th>To</th>'],rows}):'')
    +'</div>';
}
function renderCrawlActions(pane){
  const r=lib.crawls.find(x=>x.id===lib.selected);
  if(!r){paneCtx=null;pane.innerHTML='<div class="empty muted">Pick a crawl to see its screen map.</div>';return}
  pane.innerHTML=`<div class="evact-head">Crawl</div>`+kv([
    ['crawl',r.id],['screens',r.screens],['transitions',r.transitions],['crashes',r.crashes],
    ['stopped',r.stopReason],['left to explore',r.frontier?r.frontier+' screen'+(r.frontier>1?'s':''):''],
  ])+'<div class="evact-btns">'
    +component('button-default').render('normal',{label:'Open in Crawl',action:'crawl-open',id:'ev-act-crawlopen',testid:'evidence.crawl-open'})
    +(r.frontier>0?component('button-primary').render('normal',{label:'Continue exploring',action:'crawl-continue',id:'ev-act-continue',testid:'evidence.crawl-continue',cls:'evcontinue'}):'')
    +'</div>'
    +(r.frontier>0?'<div class="subhint evcontinue">Continuing runs the crawl again with the Crawl tab’s target and budget.</div>':'')
    +holdSection(r);
  paneCtx={crawl:r};
}

// ---- comparison ----
function ticked(){return [...$('#ev-list').querySelectorAll('.rowck:checked')].map(b=>b.value)}
function syncCompare(){
  const ids=ticked(),btn=$('#ev-compare');
  const [a,b]=ids.map(runById);
  const same=ids.length===2&&a&&b&&a.fingerprint&&a.fingerprint===b.fingerprint;
  btn.disabled=!same;
  btn.title=ids.length!==2?'Tick two runs of one scenario to compare them'
    :same?'Compare these two runs step by step':'These runs did not execute the same scenario content';
}
// Older run first, so the duration difference reads as "how much later run b took".
async function openComparison(x,y,name){
  hook('closeCollectionPage')();
  const [a,b]=[x,y].sort();
  lib.selected=a;lib.compare=b;lib.spot=null;
  renderRuns();renderActions();
  // Name the pair at once, so a manifest that fails to load cannot leave the address on a stale run.
  setAddress({run:a,compare:b,scenario:name||undefined});
  const rep=$('#ev-report');
  rep.innerHTML='<div class="empty">Loading both runs…</div>';
  const [ma,mb]=await Promise.all([a,b].map(id=>getJSON('/runs/'+encodeURIComponent(id)+'/manifest.json',null)));
  if(lib.selected!==a||lib.compare!==b)return;
  if(!ma||!mb){rep.innerHTML='<div class="empty" data-testid="report.error">Run not found.</div>';return;}
  const names=sharedScenarios(ma,mb);
  const pick=name&&names.includes(name)?name:names[0]||null;
  setAddress({run:a,compare:b,scenario:pick||undefined});
  const c=compareRuns(ma,mb,pick);
  if(c.error){rep.innerHTML=`<div class="empty" data-testid="evidence.compare-error">${esc(c.error)}</div>`;return;}
  const cell=s=>s?`<span class="dot ${s.ok?'ok':'ng'}"></span>${esc(s.action)} <span class="muted">${s.duration.toFixed(2)}s</span>${s.reason?`<div class="evreason">${esc(s.reason)}</div>`:''}`:'<span class="muted">—</span>';
  const fmtDelta=d=>d===null?'':(d>0?'+':'')+d.toFixed(2)+'s';
  const rows=c.rows.map(r=>`<tr class="${r.differs?'evdiff':''}" data-step="${esc(r.step)}"><td>${esc(r.step)}</td><td>${cell(r.a)}</td><td>${cell(r.b)}</td><td>${esc(fmtDelta(r.delta))}</td></tr>`);
  const picker=names.length>1?component('select').render('normal',{id:'ev-cmp-scn',testid:'evidence.compare-scenario',options:names.map(n=>`<option${n===c.scenario?' selected':''}>${esc(n)}</option>`).join('')}):'';
  rep.innerHTML=`<div class="evcompare" data-testid="evidence.compare-view">`
    +`<div class="evcompare-head"><span>${esc(c.scenario)}</span>${picker}<span class="muted">${c.firstDiff?'first difference at '+esc(c.firstDiff):'every step has the same outcome'}</span></div>`
    +component('table').render('normal',{cls:'evcmp-table',testid:'evidence.compare-table',head:[`<th>Step</th>`,`<th>${esc(a)}</th>`,`<th>${esc(b)}</th>`,'<th>Δ duration</th>'],rows})
    +`<div class="evcompare-reports"><div class="evcmp-rep" id="ev-cmp-a"></div><div class="evcmp-rep" id="ev-cmp-b"></div></div></div>`;
  // openComparison names the picked scenario in the address. The pair rides on the select for
  // the delegated change handler in initEvidence.
  const sel=$('#ev-cmp-scn');if(sel){sel.dataset.a=a;sel.dataset.b=b;}
  // Both reports open scrolled to the first differing step, side by side.
  const spot=c.firstDiff?{scenario:c.scenario,step:c.firstDiff}:{scenario:c.scenario};
  await Promise.all([[a,'#ev-cmp-a'],[b,'#ev-cmp-b']].map(([id,host])=>renderReport($(host),id,(runById(id)||{}).ok,spot,{quiet:true})));
}

// ---- share links ----
// Follow the URL the page was opened with. The run is read directly, so the label filter that would
// hide it from the list does not apply.
async function followShareLink(link){
  lib.collection=link.collection||null;
  if(link.org&&activeOrg&&link.org!==activeOrg){
    if(!orgChoices.includes(link.org)){
      // The same message as a deleted run, so the URL does not say whether the run exists.
      $('#ev-report').innerHTML='<div class="empty" data-testid="report.error">Run not found.</div>';
    }else if(confirm(`This link opens a run in organization "${link.org}". Switch to it?`)&&await switchOrg(link.org)){
      return;  // reloads with the query still in place, which follows it again
    }else{
      $('#ev-report').innerHTML='<div class="empty"></div>';
      $('#ev-report>.empty').textContent=`This link opens a run in organization "${link.org}".`;
    }
  }else{
    if(link.compare)await openComparison(link.run,link.compare,link.scenario);
    else await openEvidenceRun(link.run,{spot:link});
  }
  // The narrow layout shows one pane at a time, and a followed link means the report.
  $('#view-evidence .vstab[data-pane=report]')?.click();
}
// The run and crawl lists share one bulk bar. Each list's selector gets a view of the bar that
// acts only while its list is on show, so the hidden list never repaints or deletes from it.
function bulkControls(kind){
  const gate=el=>({
    addEventListener:(type,fn)=>el.addEventListener(type,e=>{if(lib.kind===kind)fn(e)}),
    get checked(){return el.checked},
    set checked(v){if(lib.kind===kind)el.checked=v},
    set textContent(v){if(lib.kind===kind)el.textContent=v},
    set disabled(v){if(lib.kind===kind)el.disabled=v},
    set hidden(v){if(lib.kind===kind)el.hidden=v},
  });
  return {allBox:gate($('#ev-bulk-all')),bar:gate($('#ev-bulk')),count:gate($('#ev-bulk-count')),
    delBtn:gate($('#ev-bulk-del')),clearBtn:gate($('#ev-bulk-clear'))};
}
function initEvidence(){
  // One delegated listener per event type on the screen root (BE-0560 unit 3, rule 4): the
  // static controls dispatch by id, the filter inputs by their data-filter, and the action
  // pane's catalog buttons by their data-action against the context the last render captured
  // in paneCtx. The document listeners below stay per-element: they are document listeners
  // (the popover's outside-click / Escape close), a rule-4 exception. The report's copy buttons
  // likewise keep their own listeners: they live in the report embed's shadow root, which is
  // report.js's machinery, not this screen's rendered markup.
  const root=$('#view-evidence');
  root.addEventListener('click',e=>{
    if(e.target.closest('#ev-refresh')){loadEvidence();return}
    if(e.target.closest('#ev-drill-clear')){clearDrilldown();return}
    if(e.target.closest('#ev-filterbtn')){openFilters($('#ev-filtermenu').hidden);return}
    // A radio fires no change when it is picked again, so its click reads the choice instead.
    const fi=e.target.closest('#ev-filtermenu input[data-filter]');
    if(fi&&fi.type==='radio'){toggleFilter(fi);return}
    if(e.target.closest('#ev-filterclear')){clearFilters();return}
    if(e.target.closest('#ev-bulk-clear')){syncCompare();return}
    if(e.target.closest('#ev-compare')){const [a,b]=ticked();if(a&&b)openComparison(a,b);return}
    const act=e.target.closest('[data-action]');
    if(!act)return;
    const a=act.dataset.action,ctx=paneCtx||{};
    if(a==='end-compare')openEvidenceRun(lib.selected);
    else if(a==='copy-link'){const {spot,id}=ctx;copyShareLink(act,spot?{run:id,scenario:spot.scenario,step:spot.step}:{run:id});}
    else if(a==='goto-failing'){
      const {spot,id}=ctx,sh=$('#ev-report .rephost')?.shadowRoot;
      lib.spot={scenario:spot.scenario,step:spot.step,ok:false};
      if(sh)revealSpot(sh,spot);
      setAddress({run:id,scenario:spot.scenario,step:spot.step});
      renderActions();
    }
    else if(a==='open-authoring'){const {spot,r,id}=ctx;hook('authorOpenAt')({target:r&&r.target,scenario:scenarioName(spot.scenario),runId:id,step:spot.step});}
    else if(a==='triage'){
      const {r,fs,id}=ctx;
      (async()=>{const m=await getJSON('/runs/'+encodeURIComponent(id)+'/manifest.json',null);
        hook('openTriage')(id,{root:$('#ev-actions'),target:r.target||(m&&m.target),scenario:triageSource(fs,m)});})();
    }
    else if(a==='hold'||a==='release')changeHold(a==='release');
    else if(a==='crawl-open')hook('openPastCrawl')(ctx.crawl);
    else if(a==='crawl-continue'){const r=ctx.crawl;
      if(confirm(`Continue exploring crawl ${r.id}? It runs with the Crawl tab’s target and budget.`))hook('openPastCrawl')(r,{cont:true});}
  });
  root.addEventListener('change',e=>{
    const fi=e.target.closest('#ev-filtermenu input[data-filter]');
    if(fi&&fi.type==='checkbox'){toggleFilter(fi);return}
    if(e.target.closest('#ev-review')){
      lib.review=e.target.checked&&canEdit;
      $('#view-evidence').classList.toggle('reviewing',lib.review);
      // Approve sits in the report, so the open report is drawn again under the new mode.
      if(lib.selected&&lib.kind==='runs'&&!lib.compare)openEvidenceRun(lib.selected,{spot:lib.spot});
      else renderActions();
      return;
    }
    if(e.target.closest('#ev-cmp-scn')){const sel=e.target.closest('#ev-cmp-scn');openComparison(sel.dataset.a,sel.dataset.b,sel.value);return}
    if(e.target.closest('#ev-list .rowck')||e.target.closest('#ev-bulk-all'))syncCompare();
  });
  root.addEventListener('input',e=>{
    if(!e.target.closest('#ev-search'))return;
    lib.filter.q=e.target.value;if(lib.kind==='runs')renderRuns();else renderCrawls();
  });
  // The kind tabs sit in the shared sidebar, outside the screen root; one delegated listener
  // there serves the two of them.
  $('#sidebar').addEventListener('click',e=>{
    const b=e.target.closest('.kindtab');if(!b)return;
    pushAddress(()=>showList(b.dataset.kind));
  });
  document.addEventListener('click',e=>{if(!e.target.closest('#ev-filterpop'))closeFilters()});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#ev-filtermenu').hidden){closeFilters();$('#ev-filterbtn').focus()}});
  syncFilterCount();
  runSel=wireHistoryList({
    list:$('#ev-list'), noun:'run', reload:loadEvidence,
    onOpen:li=>{
      pushAddress(()=>setAddress({run:li.dataset.id}));
      openEvidenceRun(li.dataset.id,{ok:li.dataset.ok==='1'});
    },
    ...bulkControls('runs'),
  });
  crawlSel=wireHistoryList({
    list:$('#ev-crawls'), noun:'crawl', reload:loadEvidence,
    onOpen:li=>{const r=lib.crawls.find(x=>x.id===li.dataset.id);if(r)openCrawl(r)},
    ...bulkControls('crawls'),
  });
  root.addEventListener('bajutsu:step-select',onStepSelect);
  // Polled like the other history lists, but only while this screen is on.
  pollWhileVisible(()=>{if(!$('#view-evidence').hidden)loadEvidence()},4000);
}

// The list with nothing open: the Runs and Crawls tabs, and Back to an address that names no run.
function showList(kind){
  hook('closeCollectionPage')();
  lib.selected=null;lib.compare=null;lib.spot=null;
  setKind(kind);
  // A crawl has no share URL, so the run the address named leaves with the run list.
  address='';syncShareAddress('evidence');
  $('#ev-report').innerHTML=`<div class="empty">Pick a ${kind==='runs'?'run to read its report':'crawl to see its screen map'} here.</div>`;
  renderActions();
}
// Whether the run a link names is already the one on view, so Back to it need not load it again.
function isOpen(link){return lib.kind==='runs'&&lib.selected===link.run&&(lib.compare||null)===(link.compare||null)}

// Open the list a ?kind= link names (before any run is chosen).
function showKind(kind){setKind(kind);syncShareAddress('evidence')}
registerHooks({loadEvidence, syncShareAddress, syncReviewAccess, followShareLink, holdShareAddress,
  narrowTo, clearNarrow:clearDrilldown, paneContext:()=>paneCtx,
  heldRunsNote});

export {showKind, showList, isOpen, loadEvidence, initEvidence, holdShareAddress, syncShareAddress, followShareLink, setDrilldown, syncReviewAccess};
