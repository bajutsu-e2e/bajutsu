// serve.evidence.mjs — the Evidence tab: past runs and their reports, read-only apart from deletion
// (BE-0545), and the share URLs that open a spot in one (BE-0544). A serve.*.mjs section module
// (BE-0247); its body only defines, and initEvidence() wires the listeners. Its selection is its own,
// so a click here never moves the Replay tab's History.
import {$, getJSON, isFetchError, FETCH_ERROR, wireHistoryList, labelParam,
  copyShareLink, switchOrg, activeOrg, orgChoices} from './serve.core.mjs';
import {renderRunRows, renderRunReport} from './serve.panels.mjs';
import {shareQuery} from './serve.share.mjs';

let selected=null;
let selector=null;
// The query the address bar holds while this tab is on screen.
let address='';
function holdShareAddress(search){address=search}
// The query belongs to this tab: it leaves the address bar with the tab and returns with it.
function syncShareAddress(view){
  if(view==='evidence'){if(address)history.replaceState(null,'',location.pathname+address);return}
  if(new URLSearchParams(location.search).get('tab')==='evidence')history.replaceState(null,'',location.pathname);
}
async function loadEvidence(){
  const runs=await getJSON('/api/runs'+labelParam('?'),FETCH_ERROR);
  const ul=$('#ev-list');
  // A failed read says so, rather than reading as an empty history (as in the History sub-tab).
  if(isFetchError(runs))ul.innerHTML='<li class="muted" data-testid="evidence.history-error">Couldn’t load past runs. Refresh to retry.</li>';
  else if(!runs)return;
  else if(!runs.length)ul.innerHTML='<li class="muted" data-testid="evidence.history-empty">no runs yet</li>';
  else renderRunRows(ul,runs,{selectedId:selected,testid:'evidence.history'});
  if(selector)selector.sync();
}

// ---- share URLs (BE-0544) ----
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
  row.classList.add('share-mark');
  row.scrollIntoView({block:'center'});
  return true;
}
// Show one run's report here, then `spot` within it.
async function openEvidenceRun(id,{ok,spot}={}){
  selected=id;
  const rep=$('#ev-report');
  rep.querySelector(':scope>.sharenotice')?.remove();
  const sh=await renderRunReport(rep,id,{ok,readOnly:true});
  if(!sh||selected!==id)return;  // another row was picked while this report loaded
  addCopyButtons(sh,id);
  if(spot&&!revealSpot(sh,spot))showShareNotice('The linked scenario or step is not available in this report.');
}
function showShareNotice(text){
  const rep=$('#ev-report');
  const n=document.createElement('div');
  n.className='sharenotice';n.dataset.testid='evidence.share-notice';n.textContent=text;
  rep.querySelector(':scope>.sharenotice')?.remove();
  rep.insertBefore(n,rep.querySelector('.rephost'));
}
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
  }else await openEvidenceRun(link.run,{spot:link});
  // The narrow layout shows one pane at a time, and a followed link means the report.
  $('#view-evidence .vstab[data-pane=report]').click();
}
function initEvidence(){
  $('#ev-refresh').addEventListener('click',loadEvidence);
  selector=wireHistoryList({
    list:$('#ev-list'), noun:'run', reload:loadEvidence,
    onOpen:li=>{
      address=shareQuery({run:li.dataset.id,org:activeOrg});
      syncShareAddress('evidence');
      openEvidenceRun(li.dataset.id,{ok:li.dataset.ok==='1'});
    },
    allBox:$('#ev-bulk-all'),bar:$('#ev-bulk'),count:$('#ev-bulk-count'),
    delBtn:$('#ev-bulk-del'),clearBtn:$('#ev-bulk-clear'),
  });
  // Polled like the History list, but only while the tab is on screen.
  setInterval(()=>{if(!$('#view-evidence').hidden)loadEvidence()},4000);
}

export {loadEvidence, initEvidence, holdShareAddress, syncShareAddress, followShareLink};
