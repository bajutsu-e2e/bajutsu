// serve.evidence.mjs — the Evidence tab: past runs and their reports, read-only apart from deletion
// (BE-0545). A serve.*.mjs section module (BE-0247); its body only defines, and initEvidence() wires
// the listeners. Its selection is its own, so a click here never moves the Replay tab's History.
import {$, getJSON, isFetchError, FETCH_ERROR, wireHistoryList, labelParam} from './serve.core.mjs';
import {renderRunRows, renderRunReport} from './serve.panels.mjs';

let selected=null;
let selector=null;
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
function initEvidence(){
  $('#ev-refresh').addEventListener('click',loadEvidence);
  selector=wireHistoryList({
    list:$('#ev-list'), noun:'run', reload:loadEvidence,
    onOpen:li=>{selected=li.dataset.id;renderRunReport($('#ev-report'),selected,{ok:li.dataset.ok==='1',readOnly:true})},
    allBox:$('#ev-bulk-all'),bar:$('#ev-bulk'),count:$('#ev-bulk-count'),
    delBtn:$('#ev-bulk-del'),clearBtn:$('#ev-bulk-clear'),
  });
  // Polled like the History list, but only while the tab is on screen.
  setInterval(()=>{if(!$('#view-evidence').hidden)loadEvidence()},4000);
}

export {loadEvidence, initEvidence};
