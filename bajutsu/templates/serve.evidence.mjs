// serve.evidence.mjs — the evidence library (BE-0554), the screen the Web UI opens on: every stored
// run and crawl, a run's own report in the middle, and what to do with the selected step on the
// right. It began as the Evidence tab (BE-0545) and absorbed the Replay and Crawl History lists, and
// its share URLs open a spot in a report (BE-0544). A serve.*.mjs section module (BE-0247); its body
// only defines, and initEvidence() wires the listeners. Everything here reads stored results: no
// device, no AI, and no verdict. The comparison and the filters are pure (serve.compare.mjs).
import {$, esc, getJSON, isFetchError, FETCH_ERROR, wireHistoryList, labelParam,
  copyShareLink, switchOrg, activeOrg, orgChoices, ALL_LABELS, canEdit} from './serve.core.mjs';
import {renderRunReport, openTriage} from './serve.panels.mjs';
import {shareQuery} from './serve.share.mjs';
import {compareRuns, filterRuns, runTime, sharedScenarios} from './serve.compare.mjs';
import {openPastCrawl, crawlArtifactLinks} from './serve.crawl.mjs';
import {authorOpenAt} from './serve.author.mjs';

const lib={
  kind:'runs',
  runs:[], crawls:[],
  filter:{q:'',verdict:'',evidence:[],platform:'',since:''},
  // A Stats or run-set link's run ids (BE-0241, BE-0465): {ids, label, group}, or null.
  drill:null,
  selected:null,   // the open run's or crawl's id
  spot:null,       // the step chosen in the report: {scenario, step, ok}
  compare:null,    // the second run's id while the center shows the comparison
  review:false,    // per-screen; never remembered, so a page always opens with it off
};
let runSel=null,crawlSel=null;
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
  address=shareQuery({...spot,org:activeOrg});
  if(!$('#view-evidence').hidden)syncShareAddress('evidence');
}
const runById=id=>lib.runs.find(r=>r.id===id);

// ---- the list ----
async function loadEvidence(){
  // A run-set link re-reads its group on every load, so a group still running gains its runs. It
  // reads every label: a run-set may run under another label than the one the viewer has selected.
  if(lib.drill&&lib.drill.group&&!await refreshGroup()){
    drawnRuns='';
    $('#ev-list').innerHTML='<li class="muted" data-testid="evidence.history-error">Couldn’t load this run-set. Refresh to retry.</li>';
    $('#ev-drill').hidden=true;
    if(runSel)runSel.sync();
    return;
  }
  const labels=lib.drill&&lib.drill.group?'?label='+encodeURIComponent(ALL_LABELS):labelParam('?');
  const [runs,crawls]=await Promise.all([getJSON('/api/runs'+labels,FETCH_ERROR),getJSON('/api/crawl/runs',FETCH_ERROR)]);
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
async function refreshGroup(){
  const group=lib.drill.group;
  const read=await getJSON('/api/run-set/'+encodeURIComponent(group),FETCH_ERROR);
  if(isFetchError(read)||!read||!Array.isArray(read.jobs))return false;
  if(lib.drill&&lib.drill.group===group){
    const ids=new Set(read.jobs.map(j=>j.runId).filter(Boolean));
    if([...ids].join()!==[...lib.drill.ids].join())drawnRuns='';  // the set grew: draw it again
    lib.drill.ids=ids;
  }
  return true;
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
function runRow(r){
  const fs=r.failingStep;
  const thumb=r.thumbnail?`<img loading="lazy" alt="" src="${esc(thumbURL(r.id,r.thumbnail))}">`:'';
  const badges=(r.evidence||[]).map(k=>`<span class="bj-badge${k==='crash'?' is-fail':''}" data-testid="evidence.badge-${esc(BADGE[k]||k)}">${esc(BADGE[k]||k)}</span>`).join('');
  const sum=`${r.passed}/${r.total}${r.notApplicable?' · '+r.notApplicable+' n/a':''}${r.scenarios.length?' · '+esc(r.scenarios.join(', ')):''}`;
  return `<li data-id="${esc(r.id)}" data-ok="${r.ok?1:0}" class="evrow${r.id===lib.selected||r.id===lib.compare?' sel':''}">`
    +`<input type="checkbox" class="rowck" aria-label="select run" data-testid="evidence.history-select" value="${esc(r.id)}">`
    +`<span class="bj-thumb evthumb">${thumb}</span>`
    +`<span class="evmain"><span class="evline"><span class="dot ${r.ok?'ok':'ng'}"></span><span class="hid">${esc(r.id)}</span>`
    +(r.platform?`<span class="evplat">${esc(r.platform)}</span>`:'')+`</span>`
    +`<span class="hsum">${sum}</span>`
    +(fs?`<span class="evfail" data-testid="evidence.failing-step" title="${esc(fs.reason||'')}">✗ ${esc(fs.scenario)} · ${esc(fs.step)} ${esc(fs.action)}${fs.reason?' — '+esc(fs.reason):''}</span>`:'')
    +(badges?`<span class="evbadges">${badges}</span>`:'')
    +`<span class="evtime">${esc(fmtTime(r.id))}</span></span>`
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
    +`<span class="evmain"><span class="evline"><span class="hid">${esc(r.id)}</span></span>`
    +`<span class="hsum">${r.screens} screens · ${r.transitions} transitions${r.crashes?' · '+r.crashes+' crashes':''}</span>`
    +(r.crashes?'<span class="evbadges"><span class="bj-badge is-fail">crash</span></span>':'')
    +`<span class="evtime">${esc(fmtTime(r.id))}</span></span>`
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
function filterCount(){const f=lib.filter;return (f.verdict?1:0)+f.evidence.length+(f.since?1:0)+(f.platform?1:0)}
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
  const f=lib.filter;f.verdict='';f.evidence=[];f.since='';f.platform='';
  document.querySelectorAll('#ev-filtermenu input[data-filter]').forEach(i=>{i.checked=false});
  syncFilterCount();renderRuns();
}

// ---- the report ----
// The report is a shadow root, out of serve.css's reach. Its buttons draw their glyph from CSS and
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
  const sh=await renderRunReport(host,id,reportOptions(ok));
  if(!sh)return null;
  addCopyButtons(sh,id);
  if(spot&&!revealSpot(sh,spot)&&!quiet)showShareNotice(host,'The linked scenario or step is not available in this report.');
  return sh;
}
// Show one run's report, then `spot` within it.
async function openEvidenceRun(id,{ok,spot}={}){
  lib.selected=id;lib.compare=null;lib.spot=spot&&spot.step?{scenario:spot.scenario,step:spot.step}:null;
  const r=runById(id);
  if(ok===undefined&&r)ok=r.ok;
  const rep=$('#ev-report');
  rep.querySelector(':scope>.sharenotice')?.remove();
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

// ---- the action pane ----
function reviewOn(){return lib.review&&canEdit}
function syncReviewAccess(){
  // A caller without the editor role never sees a control that changes stored state. The server
  // refuses those calls anyway; the `noedit` class hides delete and Continue exploring, rows included.
  $('#ev-review-wrap').hidden=!canEdit;
  $('#view-evidence').classList.toggle('noedit',!canEdit);
  if(!canEdit&&lib.review){lib.review=false;$('#ev-review').checked=false}
}
function kv(pairs){
  return '<dl class="bj-kv">'+pairs.filter(([,v])=>v!==undefined&&v!==null&&v!=='')
    .map(([k,v])=>`<dt>${esc(k)}</dt><dd>${esc(String(v))}</dd>`).join('')+'</dl>';
}
function renderActions(){
  const pane=$('#ev-actions');
  if(lib.kind==='crawls'){renderCrawlActions(pane);return;}
  const r=runById(lib.selected);
  if(!lib.selected){pane.innerHTML='<div class="empty muted">Pick a run, then a step in its report.</div>';return;}
  const fs=r&&r.failingStep;
  const spot=lib.spot||(fs&&fs.dir?{scenario:fs.dir,step:fs.step,ok:false}:null);
  let h=`<div class="evact-head">Run</div>`+kv([
    ['run',lib.selected],['verdict',r?(r.ok?'passed':'failed'):''],['platform',r&&r.platform],
    ['label',r&&r.label],['target',r&&r.target],['time',fmtTime(lib.selected)],
  ]);
  if(lib.compare){
    h+=`<div class="evact-head">Comparing</div>`+kv([['with',lib.compare]])
      +`<div class="evact-btns"><button type="button" class="bj-btn bj-btn-default" id="ev-act-endcompare" data-testid="evidence.end-compare">Back to the report</button></div>`;
    pane.innerHTML=h;
    $('#ev-act-endcompare').addEventListener('click',()=>openEvidenceRun(lib.selected));
    return;
  }
  if(spot){
    h+=`<div class="evact-head">${lib.spot?'Selected step':'First failing step'}</div>`+kv([
      ['scenario',spot.scenario],['step',spot.step],
      ['outcome',spot.ok===undefined?'':spot.ok?'passed':'did not pass'],
      ...(!lib.spot&&fs?[['action',fs.action],['reason',fs.reason]]:[]),
    ]);
  }
  h+='<div class="evact-btns">'
    +(spot&&!lib.spot?`<button type="button" class="bj-btn bj-btn-default" id="ev-act-goto" data-testid="evidence.goto-failing">Go to the failing step</button>`:'')
    +`<button type="button" class="bj-btn bj-btn-default" id="ev-act-copy" data-testid="evidence.copy-link">Copy link${spot?' to this step':''}</button>`
    +(spot?`<button type="button" class="bj-btn bj-btn-default" id="ev-act-author" data-testid="evidence.open-authoring">Open in Authoring</button>`:'')
    +`<a class="bj-btn bj-btn-default" data-testid="evidence.download" href="/runs/${esc(encodeURIComponent(lib.selected))}/archive.zip" download>Download .zip</a>`
    +'</div>';
  if(reviewOn()){
    h+=`<div class="evact-head">Review</div><div class="subhint">Approve a visual baseline from its row in the report.</div>`;
    if(r&&!r.ok)h+=`<div class="evact-btns"><button type="button" class="bj-btn bj-btn-primary" id="ev-act-triage" data-testid="evidence.triage">Triage</button></div>`
      +'<div class="triagepanel" id="triagepanel" data-testid="evidence.triage-panel" hidden></div>';
  }
  // A step click or a poll redraws the pane; a Triage under way for the same run survives it.
  const open=pane.dataset.run===lib.selected?pane.querySelector('#triagepanel:not([hidden])'):null;
  if(open)open.remove();
  pane.innerHTML=h;
  pane.dataset.run=lib.selected;
  if(open)pane.querySelector('#triagepanel')?.replaceWith(open);
  const id=lib.selected;
  $('#ev-act-copy').addEventListener('click',e=>copyShareLink(e.currentTarget,spot?{run:id,scenario:spot.scenario,step:spot.step}:{run:id}));
  const goto=$('#ev-act-goto');
  if(goto)goto.addEventListener('click',()=>{
    const sh=$('#ev-report .rephost')?.shadowRoot;
    lib.spot={scenario:spot.scenario,step:spot.step,ok:false};
    if(sh)revealSpot(sh,spot);
    setAddress({run:id,scenario:spot.scenario,step:spot.step});
    renderActions();
  });
  const au=$('#ev-act-author');
  if(au)au.addEventListener('click',()=>authorOpenAt({target:r&&r.target,scenario:scenarioName(spot.scenario),runId:id,step:spot.step}));
  const tri=$('#ev-act-triage');
  if(tri)tri.addEventListener('click',async()=>{
    const m=await getJSON('/runs/'+encodeURIComponent(id)+'/manifest.json',null);
    openTriage(id,{root:pane,target:r.target||(m&&m.target),scenario:triageSource(fs,m)});
  });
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
  }).join('');
  rep.innerHTML=`<div class="evcrawl" data-testid="evidence.crawl-map">`
    +`<div class="evcrawl-head">${nodes.length} screens · ${edges.length} transitions · ${(m.crashes||[]).length} crashes${m.stop_reason?' · stopped: '+esc(m.stop_reason):''}</div>`
    +crawlArtifactLinks(r.id,'crashes','crashes',r.crashFiles)+crawlArtifactLinks(r.id,'flows','flows',r.flowFiles)
    +(shots?`<div class="evscreens">${shots}</div>`:'<div class="empty">No screens recorded.</div>')
    +(rows?`<table class="bj-table"><thead><tr><th>From</th><th>Operation</th><th>To</th></tr></thead><tbody>${rows}</tbody></table>`:'')
    +'</div>';
}
function renderCrawlActions(pane){
  const r=lib.crawls.find(x=>x.id===lib.selected);
  if(!r){pane.innerHTML='<div class="empty muted">Pick a crawl to see its screen map.</div>';return}
  pane.innerHTML=`<div class="evact-head">Crawl</div>`+kv([
    ['crawl',r.id],['screens',r.screens],['transitions',r.transitions],['crashes',r.crashes],
    ['stopped',r.stopReason],['left to explore',r.frontier?r.frontier+' screen'+(r.frontier>1?'s':''):''],
  ])+'<div class="evact-btns">'
    +`<button type="button" class="bj-btn bj-btn-default" id="ev-act-crawlopen" data-testid="evidence.crawl-open">Open in Crawl</button>`
    +(r.frontier>0?`<button type="button" class="bj-btn bj-btn-primary evcontinue" id="ev-act-continue" data-testid="evidence.crawl-continue">Continue exploring</button>`:'')
    +'</div>'
    +(r.frontier>0?'<div class="subhint evcontinue">Continuing runs the crawl again with the Crawl tab’s target and budget.</div>':'');
  $('#ev-act-crawlopen').addEventListener('click',()=>openPastCrawl(r));
  const c=$('#ev-act-continue');
  if(c)c.addEventListener('click',()=>{
    if(confirm(`Continue exploring crawl ${r.id}? It runs with the Crawl tab’s target and budget.`))openPastCrawl(r,{cont:true});
  });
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
  const rows=c.rows.map(r=>`<tr class="${r.differs?'evdiff':''}" data-step="${esc(r.step)}"><td>${esc(r.step)}</td><td>${cell(r.a)}</td><td>${cell(r.b)}</td><td>${esc(fmtDelta(r.delta))}</td></tr>`).join('');
  const picker=names.length>1?`<select class="bj-input" id="ev-cmp-scn" data-testid="evidence.compare-scenario">${names.map(n=>`<option${n===c.scenario?' selected':''}>${esc(n)}</option>`).join('')}</select>`:'';
  rep.innerHTML=`<div class="evcompare" data-testid="evidence.compare-view">`
    +`<div class="evcompare-head"><span>${esc(c.scenario)}</span>${picker}<span class="muted">${c.firstDiff?'first difference at '+esc(c.firstDiff):'every step has the same outcome'}</span></div>`
    +`<table class="bj-table evcmp-table" data-testid="evidence.compare-table"><thead><tr><th>Step</th><th>${esc(a)}</th><th>${esc(b)}</th><th>Δ duration</th></tr></thead><tbody>${rows}</tbody></table>`
    +`<div class="evcompare-reports"><div class="evcmp-rep" id="ev-cmp-a"></div><div class="evcmp-rep" id="ev-cmp-b"></div></div></div>`;
  // openComparison names the picked scenario in the address.
  const sel=$('#ev-cmp-scn');if(sel)sel.addEventListener('change',()=>openComparison(a,b,sel.value));
  // Both reports open scrolled to the first differing step, side by side.
  const spot=c.firstDiff?{scenario:c.scenario,step:c.firstDiff}:{scenario:c.scenario};
  await Promise.all([[a,'#ev-cmp-a'],[b,'#ev-cmp-b']].map(([id,host])=>renderReport($(host),id,(runById(id)||{}).ok,spot,{quiet:true})));
}

// ---- share links ----
// Follow the URL the page was opened with. The run is read directly, so the label filter that would
// hide it from the list does not apply.
async function followShareLink(link){
  if(link.org&&activeOrg&&link.org!==activeOrg){
    if(!orgChoices.includes(link.org)){
      // The same message as a deleted run, so the URL does not say whether the run exists.
      $('#ev-report').innerHTML='<div class="empty" data-testid="report.error">Run not found.</div>';
    }else if(confirm(`This link opens a run in organization "${link.org}". Switch to it?`)){
      switchOrg(link.org);return;  // reloads with the query still in place, which follows it again
    }else{
      $('#ev-report').innerHTML='<div class="empty"></div>';
      $('#ev-report>.empty').textContent=`This link opens a run in organization "${link.org}".`;
    }
  }else{
    if(link.compare)await openComparison(link.run,link.compare,link.scenario);
    else await openEvidenceRun(link.run,{spot:link});
  }
  // The narrow layout shows one pane at a time, and a followed link means the report.
  $('#view-evidence .vstab[data-pane=report]').click();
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
  $('#ev-refresh').addEventListener('click',loadEvidence);
  $('#ev-drill-clear').addEventListener('click',clearDrilldown);
  document.querySelectorAll('#sidebar .kindtab').forEach(b=>b.addEventListener('click',()=>{
    setKind(b.dataset.kind);lib.selected=null;lib.compare=null;lib.spot=null;
    // A crawl has no share URL, so the run the address named leaves with the run list.
    address='';syncShareAddress('evidence');
    $('#ev-report').innerHTML=`<div class="empty">Pick a ${b.dataset.kind==='runs'?'run to read its report':'crawl to see its screen map'} here.</div>`;
    renderActions();
  }));
  // The popover opens on the button, and closes on an outside click or Escape. A radio fires no
  // change when it is picked again, so its click reads the choice instead.
  $('#ev-filterbtn').addEventListener('click',()=>openFilters($('#ev-filtermenu').hidden));
  $('#ev-filtermenu').addEventListener('click',e=>{const i=e.target.closest('input[data-filter]');if(i&&i.type==='radio')toggleFilter(i)});
  $('#ev-filtermenu').addEventListener('change',e=>{const i=e.target.closest('input[data-filter]');if(i&&i.type==='checkbox')toggleFilter(i)});
  $('#ev-filterclear').addEventListener('click',clearFilters);
  document.addEventListener('click',e=>{if(!e.target.closest('#ev-filterpop'))closeFilters()});
  document.addEventListener('keydown',e=>{if(e.key==='Escape'&&!$('#ev-filtermenu').hidden){closeFilters();$('#ev-filterbtn').focus()}});
  syncFilterCount();
  $('#ev-search').addEventListener('input',e=>{lib.filter.q=e.target.value;if(lib.kind==='runs')renderRuns();else renderCrawls()});
  $('#ev-review').addEventListener('change',e=>{
    lib.review=e.target.checked&&canEdit;
    $('#view-evidence').classList.toggle('reviewing',lib.review);
    // Approve sits in the report, so the open report is drawn again under the new mode.
    if(lib.selected&&lib.kind==='runs'&&!lib.compare)openEvidenceRun(lib.selected,{spot:lib.spot});
    else renderActions();
  });
  runSel=wireHistoryList({
    list:$('#ev-list'), noun:'run', reload:loadEvidence,
    onOpen:li=>{
      setAddress({run:li.dataset.id});
      openEvidenceRun(li.dataset.id,{ok:li.dataset.ok==='1'});
    },
    ...bulkControls('runs'),
  });
  crawlSel=wireHistoryList({
    list:$('#ev-crawls'), noun:'crawl', reload:loadEvidence,
    onOpen:li=>{const r=lib.crawls.find(x=>x.id===li.dataset.id);if(r)openCrawl(r)},
    ...bulkControls('crawls'),
  });
  $('#ev-list').addEventListener('change',e=>{if(e.target.closest('.rowck'))syncCompare()});
  $('#ev-bulk-clear').addEventListener('click',syncCompare);
  // select all ticks rows programmatically, which fires no change on them, so Compare re-reads here.
  $('#ev-bulk-all').addEventListener('change',syncCompare);
  $('#ev-compare').addEventListener('click',()=>{const [a,b]=ticked();if(a&&b)openComparison(a,b)});
  $('#ev-report').addEventListener('bajutsu:step-select',onStepSelect);
  // Polled like the other history lists, but only while this screen is on.
  setInterval(()=>{if(!$('#view-evidence').hidden)loadEvidence()},4000);
}

// Open the list a ?kind= link names (before any run is chosen).
function showKind(kind){setKind(kind);syncShareAddress('evidence')}
export {showKind, loadEvidence, initEvidence, holdShareAddress, syncShareAddress, followShareLink, setDrilldown, syncReviewAccess};
