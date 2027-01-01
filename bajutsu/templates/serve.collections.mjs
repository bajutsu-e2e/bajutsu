// serve.collections.mjs — the evidence collection screens (BE-0575): a Collections list in the
// library's left pane, one collection's page in the middle, and its share and export actions on the
// right. A serve.*.mjs section module (BE-0247); its body only defines, and initCollections() wires
// the listeners. Every outcome and the consistency state are the server's (`GET /api/collections`):
// this module renders them and computes no verdict. The server enforces the editor role on each
// write, so hiding a control here is a convenience and not the check.
import {$, esc, getJSON, isFetchError, FETCH_ERROR, switchOrg, activeOrg, orgChoices,
  canEdit, canRelease, lockBadge, askReason, releaseWarning, hook, registerHooks, pollWhileVisible} from './serve.core.mjs';
import {collectionQuery, collectionUrl, shareQuery} from './serve.share.mjs';
import {filterCollections, heldNote, holdLines} from './serve.compare.mjs';

const col={
  list:[],          // the list rows: {slug, title, members, runs, consistency}
  loaded:false,
  q:'',
  slug:null,        // the open collection's slug
  view:null,        // its resolved view
  pending:null,     // the members the Add menu is about to add
};
const NEW='';       // the Add menu's "new collection" choice

// ---- the server calls ----
async function send(method,url,body){
  try{
    const res=await fetch(url,{method,headers:{'Content-Type':'application/json'},
      body:body===undefined?undefined:JSON.stringify(body)});
    let data={};
    try{data=await res.json()}catch(e){data={}}
    return {ok:res.ok,status:res.status,data};
  }catch(e){return {ok:false,status:0,data:{error:'request failed'}}}
}
const url=(slug,rest='')=>'/api/collections/'+encodeURIComponent(slug)+rest;

// ---- the list ----
const BADGE_LABEL={consistent:'consistent',unchecked:'unchecked',mismatch:'mismatch'};
function badge(state){
  const cls=state==='mismatch'?' is-fail':'';
  return `<span class="bj-badge${cls}" data-testid="collections.badge-${esc(state)}" title="${esc(consistencyHint(state))}">${esc(BADGE_LABEL[state]||state)}</span>`;
}
function consistencyHint(state){
  return state==='mismatch'?'Members ran different app builds or scenario definitions. Grouping stays valid.'
    :state==='unchecked'?'Some member records no readable app hash, so the group cannot be checked.'
    :'Every member records an app hash, and the hashes agree.';
}
// The lock title of a protected collection, or ''.
function protectionTitle(p){
  return p?`Protected: ${p.reason||'no reason recorded'}${p.by?` (by ${p.by})`:''}`:'';
}
function collectionRow(c){
  return `<li data-slug="${esc(c.slug)}" class="evrow evcolrow${c.slug===col.slug?' sel':''}" data-testid="collections.row">`
    +`<span class="evmain"><span class="evline"><span class="hid">${esc(c.title||c.slug)}</span>${badge(c.consistency)}${lockBadge(protectionTitle(c.protection),'collections.protected')}</span>`
    +`<span class="hsum">${esc(c.slug)} · ${c.members} member${c.members===1?'':'s'}</span></span></li>`;
}
function renderList(){
  const ul=$('#ev-col-list');
  $('#ev-col-count').textContent=col.loaded?`(${col.list.length})`:'';
  if(!col.loaded){ul.innerHTML='<li class="muted">Loading…</li>';return}
  const shown=filterCollections(col.list,col.q);
  ul.innerHTML=!col.list.length?'<li class="muted" data-testid="collections.empty">no collections yet</li>'
    :!shown.length?'<li class="muted" data-testid="collections.none">no collections match</li>'
    :shown.map(collectionRow).join('');
}
async function loadCollections(){
  const d=await getJSON('/api/collections',FETCH_ERROR);
  if(isFetchError(d)){col.loaded=true;col.list=[];$('#ev-col-list').innerHTML='<li class="muted">could not load collections</li>';return}
  col.loaded=true;
  col.list=d.collections||[];
  renderList();
}
// The Trash confirmation names the collections that hold the runs being moved (BE-0574).
function collectionsHolding(ids){
  const slugs=col.list.filter(c=>ids.some(id=>(c.runs||[]).includes(id))).map(c=>c.slug);
  return heldNote(slugs);
}

// ---- the page ----
const OUTCOME={passed:'ok',failed:'ng',cancelled:'cancel',notApplicable:'na'};
function cellLabel(c){
  const where=c.engine||c.coordinates;
  return esc(c.scenario)+(where?` <span class="muted">[${esc(where)}]</span>`:'');
}
function memberAddress(c,slug){
  return '/'+shareQuery({run:c.run,scenario:c.dir||null,org:activeOrg,collection:slug});
}
function failing(c){
  if(c.outcome==='cancelled')return `<span class="muted">⊘ ${esc(c.failure||'cancelled')}</span>`;
  const f=c.failingStep;
  if(f)return `<span class="evfail">✗ ${esc(f.phase)}-${esc(String(f.index))} ${esc(f.action)}${f.reason?' — '+esc(f.reason):''}</span>`;
  return c.failure?`<span class="evfail">✗ ${esc(c.failure)}</span>`:'';
}
// Every hold on the member's run: its own, and each protected collection that holds it.
function memberLock(run){
  const held=col.view.members.find(m=>m.run===run);
  return lockBadge(holdLines(held).join('\n'),'collections.held');
}
function cellRow(c,slug){
  const hist=(c.history||[]).length
    ?`<details class="colhist" data-testid="collections.history"><summary>${c.history.length} earlier</summary>`
      +c.history.map(h=>`<div><span class="dot ${OUTCOME[h.outcome]||''}"></span> ${esc(h.run)} — ${esc(h.outcome)}</div>`).join('')+'</details>':'';
  return `<tr data-testid="collections.cell" data-outcome="${esc(c.outcome)}"><td><span class="dot ${OUTCOME[c.outcome]||''}"></span></td>`
    +`<td>${cellLabel(c)}${failing(c)}${hist}</td>`
    +`<td><a class="bj-link" data-testid="collections.cell-link" href="${esc(memberAddress(c,slug))}">${esc(c.run)}</a> ${memberLock(c.run)}</td></tr>`;
}
function chainBlock(ch,slug){
  return `<section class="colchain" data-testid="collections.chain">`
    +`<div class="evact-head">${esc(ch.runs.join(' → '))} · <span data-testid="collections.chain-count">${ch.passing}/${ch.total} pass</span> in their latest run</div>`
    +`<table class="colcells"><tbody>${ch.cells.map(c=>cellRow(c,slug)).join('')}</tbody></table></section>`;
}
function memberText(m){
  return m.kind==='run'?m.run:m.kind==='scenario'?`${m.run} · ${m.scenario}`:`${m.run} · ${m.scenario} · ${m.step}`;
}
function memberRow(m,i,n){
  const locked=!!col.view.protection;
  const edit=canEdit?`<span class="colmove">`
    +`<button type="button" class="bj-iconbtn" data-action="col-up" data-id="${esc(m.id)}" aria-label="Move up" ${i===0?'disabled':''}>↑</button>`
    +`<button type="button" class="bj-iconbtn" data-action="col-down" data-id="${esc(m.id)}" aria-label="Move down" ${i===n-1?'disabled':''}>↓</button>`
    +`<button type="button" class="bj-iconbtn" data-action="col-remove" data-id="${esc(m.id)}" aria-label="Remove member" data-testid="collections.remove" ${locked?'disabled title="Release the protection first"':''}>✕</button></span>`:'';
  return `<li data-testid="collections.member" data-missing="${m.missing?1:0}"><span>${esc(m.kind)}: ${esc(memberText(m))}</span>`
    +(m.missing?' <span class="bj-badge is-fail" data-testid="collections.missing">missing</span>':'')+' '+memberLock(m.run)+edit+'</li>';
}
function mismatchPanel(cons){
  if(cons.state!=='mismatch')return '';
  const apps=(cons.apps||[]).map(a=>`<div><b>${esc(a.target)}</b>${a.hashKind?` (${esc(a.hashKind)})`:''}`
    +a.hashes.map(h=>`<div class="colhash"><code>${esc(h.hash)}</code> ${esc(h.runs.join(', '))}</div>`).join('')+'</div>').join('');
  const scns=(cons.scenarios||[]).map(s=>`<div><b>${esc(s.scenario)}</b>`
    +s.hashes.map(h=>`<div class="colhash"><code>${esc(h.hash.slice(0,12))}</code> ${esc(h.runs.join(', '))}</div>`).join('')+'</div>').join('');
  return `<div class="colmismatch" data-testid="collections.mismatch">`
    +'<div class="evact-head">Different versions in this group</div>'+apps+scns
    +'<div class="subhint">Grouping stays valid, and the archive still exports.</div></div>';
}
function renderPage(){
  const v=col.view,box=$('#ev-collection');
  if(!v){box.hidden=true;return}
  const editor=canEdit?`<div class="colnote"><input class="bj-input" id="ev-col-title" aria-label="Title" value="${esc(v.title||'')}" data-testid="collections.title-input">`
    +`<textarea class="bj-input" id="ev-col-note" rows="2" aria-label="Note" data-testid="collections.note-input">${esc(v.note||'')}</textarea>`
    +`<button type="button" class="bj-btn bj-btn-default" data-action="col-save" data-testid="collections.save">Save</button></div>`:'';
  box.innerHTML=`<div class="evcollection" data-testid="collections.page">`
    +`<h2>${esc(v.title||v.slug)} ${badge(v.consistency.state)} ${lockBadge(protectionTitle(v.protection),'collections.protected')}</h2>`
    +(v.protection?`<div class="subhint" data-testid="collections.protection">${esc(protectionTitle(v.protection))}</div>`:'')
    +`<div class="muted">${esc(v.slug)}${v.note?' · '+esc(v.note):''}</div>`
    +mismatchPanel(v.consistency)+editor
    +(v.chains.length?v.chains.map(ch=>chainBlock(ch,v.slug)).join(''):'<div class="empty muted">This collection has no members yet.</div>')
    +`<div class="evact-head">Members</div><ul class="colmembers">${v.members.map((m,i)=>memberRow(m,i,v.members.length)).join('')}</ul></div>`;
  box.hidden=false;
  $('#ev-report').hidden=true;
}
// The edit buttons: a protected collection turns Delete off until an admin releases it (BE-0594).
function protectionActions(v,btn){
  const release=canRelease&&v.protection?btn('Release protection','col-unprotect','collections.unprotect'):'';
  if(!canEdit)return release?`<div class="evact-head">Edit</div><div class="evact-btns">${release}</div>`:'';
  const remove=v.protection
    ?'<button type="button" class="bj-btn bj-btn-default" data-testid="collections.delete" disabled title="Release the protection first">Delete collection</button>'
    :btn('Delete collection','col-delete','collections.delete');
  return '<div class="evact-head">Edit</div><div class="evact-btns">'
    +btn(v.protection?'Change reason':'Protect','col-protect','collections.protect')+release+remove+'</div>';
}
function renderPageActions(){
  const pane=$('#ev-actions'),v=col.view;
  if(!v)return;
  const btn=(label,action,testid)=>`<button type="button" class="bj-btn bj-btn-default" data-action="${action}" data-testid="${testid}">${label}</button>`;
  pane.innerHTML='<div class="evact-head">Collection</div>'
    +`<div class="subhint">${v.members.length} member${v.members.length===1?'':'s'}</div>`
    +'<div class="evact-btns">'+btn('Copy link','col-copy','collections.copy-link')
    +`<a class="bj-btn bj-btn-default" data-testid="collections.download" href="/api/collections/${esc(encodeURIComponent(v.slug))}.zip" download>Download .zip</a></div>`
    +`<div class="evact-head">From the command line</div><code class="colcmd" data-testid="collections.command">bajutsu export --collection ${esc(v.slug)}</code>`
    +protectionActions(v,btn);
  pane.dataset.run='';
}
async function openCollection(slug,{narrow=true}={}){
  $('#ev-collections').open=true;
  const d=await getJSON(url(slug),FETCH_ERROR);
  if(isFetchError(d)||!d||!d.chains){
    col.slug=null;col.view=null;
    $('#ev-collection').hidden=false;$('#ev-report').hidden=true;
    $('#ev-collection').innerHTML='<div class="empty" data-testid="collections.not-found">Collection not found.</div>';
    return false;
  }
  col.slug=slug;col.view=d;
  renderPage();renderPageActions();renderList();
  hook('holdShareAddress')(collectionQuery({slug,org:activeOrg}));
  hook('syncShareAddress')('evidence');
  // The library narrows to the members' runs through the run-set drilldown, with no third mode.
  if(narrow)hook('narrowTo')({ids:[...new Set(d.members.map(m=>m.run))],label:'collection '+slug});
  $('#view-evidence .vstab[data-pane=report]')?.click();
  return true;
}
function closeCollectionPage(){
  if($('#ev-collection').hidden)return;
  col.slug=null;col.view=null;
  $('#ev-collection').hidden=true;$('#ev-report').hidden=false;
  renderList();
}
// A shared collection address (BE-0575), like a share link, waits for the boot read to know the org.
async function followCollectionLink(link){
  if(link.org&&activeOrg&&link.org!==activeOrg){
    $('#ev-collection').hidden=false;$('#ev-report').hidden=true;
    const box=$('#ev-collection');
    if(!orgChoices.includes(link.org)){
      box.innerHTML='<div class="empty" data-testid="collections.not-found">Collection not found.</div>';
    }else if(confirm(`This link opens a collection in organization "${link.org}". Switch to it?`)&&await switchOrg(link.org)){
      return;
    }else{
      box.innerHTML='<div class="empty"></div>';
      box.querySelector('.empty').textContent=`This link opens a collection in organization "${link.org}".`;
    }
    return;
  }
  await loadCollections();
  await openCollection(link.slug);
}

// ---- the Add menu ----
function menuStatus(text){$('#col-add-status').textContent=text||''}
function syncAddChoice(){
  const fresh=$('#col-add-select').value===NEW;
  $('#col-add-new').hidden=!fresh;
}
function openAddMenu(members,what){
  if(!canEdit)return;
  col.pending=members;
  const sel=$('#col-add-select');
  sel.innerHTML=col.list.map(c=>`<option value="${esc(c.slug)}">${esc(c.title||c.slug)} (${esc(c.slug)})</option>`).join('')
    +`<option value="${NEW}">New collection…</option>`;
  // With no members to place, this menu is the "+ New" button's, so it opens on the new-collection choice.
  sel.value=!members.length?NEW
    :col.slug&&col.list.some(c=>c.slug===col.slug)?col.slug:(col.list[0]?col.list[0].slug:NEW);
  $('#col-add-what').textContent=what;
  $('#col-add-slug').value='';$('#col-add-title').value='';
  $('#col-add-reruns').checked=true;
  $('#col-add-reruns-wrap').hidden=!members.some(m=>!m.scenario);
  menuStatus('');syncAddChoice();
  $('#col-addmenu').hidden=false;
}
function closeAddMenu(){$('#col-addmenu').hidden=true;col.pending=null}
async function confirmAdd(){
  const members=col.pending;
  if(!members)return;
  let slug=$('#col-add-select').value;
  if(slug===NEW){
    slug=$('#col-add-slug').value.trim();
    const title=$('#col-add-title').value.trim()||slug;
    const made=await send('POST','/api/collections',{slug,title});
    if(!made.ok){menuStatus(made.data.error||'could not create the collection');return}
  }
  if(members.length){
    const added=await send('POST',url(slug,'/members'),{members,includeReruns:$('#col-add-reruns').checked});
    if(!added.ok){menuStatus(added.data.error||'could not add');return}
  }
  closeAddMenu();
  await loadCollections();
  if(col.slug===slug)await openCollection(slug,{narrow:false});
}
// The action pane's context for the open run: {spot, id}; the scenario and step members come from it.
function pendingFrom(action){
  const ctx=hook('paneContext')()||{};
  if(!ctx.id)return null;
  if(action==='col-add-run')return {members:[{run:ctx.id}],what:`Run ${ctx.id}`};
  const spot=ctx.spot;
  if(!spot)return null;
  if(action==='col-add-scenario')return {members:[{run:ctx.id,scenario:spot.scenario}],what:`Scenario ${spot.scenario} of ${ctx.id}`};
  return {members:[{run:ctx.id,scenario:spot.scenario,step:spot.step}],what:`Step ${spot.step} of ${spot.scenario} in ${ctx.id}`};
}

// ---- the page's own edits ----
async function patchOrder(id,delta){
  const ids=col.view.members.map(m=>m.id),i=ids.indexOf(id),j=i+delta;
  if(i<0||j<0||j>=ids.length)return;
  [ids[i],ids[j]]=[ids[j],ids[i]];
  const r=await send('PATCH',url(col.slug),{order:ids});
  if(!r.ok){alert(r.data.error||'could not reorder');return}
  await refreshOpen();
}
async function refreshOpen(){
  const slug=col.slug;
  await loadCollections();
  if(slug)await openCollection(slug,{narrow:false});
}

function initCollections(){
  registerHooks({collectionsHolding,closeCollectionPage});
  const root=$('#view-evidence');
  $('#ev-col-search').addEventListener('input',e=>{col.q=e.target.value;renderList()});
  $('#ev-col-list').addEventListener('click',e=>{
    const li=e.target.closest('li[data-slug]');
    if(li)openCollection(li.dataset.slug);
  });
  $('#col-add-select').addEventListener('change',syncAddChoice);
  // The menu lives outside the tiled screen root, so it listens for itself.
  $('#col-addmenu').addEventListener('click',async e=>{
    if(e.target.closest('#col-add-cancel')||e.target.id==='col-addmenu')closeAddMenu();
    else if(e.target.closest('#col-add-ok'))await confirmAdd();
  });
  root.addEventListener('click',async e=>{
    if(e.target.closest('#ev-col-add')){
      const ids=[...$('#ev-list').querySelectorAll('.rowck:checked')].map(b=>b.value);
      if(!ids.length){alert('Tick the runs to add in the Runs list first.');return}
      openAddMenu(ids.map(run=>({run})),`${ids.length} run${ids.length===1?'':'s'}`);
      return;
    }
    if(e.target.closest('#ev-col-new')){openAddMenu([],'An empty collection');return}
    if(e.target.closest('#ev-col-refresh')){await loadCollections();return}
    const act=e.target.closest('[data-action^="col-"]');
    if(!act)return;
    const a=act.dataset.action;
    if(a.startsWith('col-add-')){
      const p=pendingFrom(a);
      if(p)openAddMenu(p.members,p.what);
    }else if(a==='col-up')await patchOrder(act.dataset.id,-1);
    else if(a==='col-down')await patchOrder(act.dataset.id,1);
    else if(a==='col-remove'){
      const r=await send('DELETE',url(col.slug,'/members/'+encodeURIComponent(act.dataset.id)));
      if(!r.ok)alert(r.data.error||'could not remove');
      await refreshOpen();
    }else if(a==='col-save'){
      const r=await send('PATCH',url(col.slug),{title:$('#ev-col-title').value,note:$('#ev-col-note').value});
      if(!r.ok)alert(r.data.error||'could not save');
      await refreshOpen();
    }else if(a==='col-protect'){
      const reason=askReason(`protect collection ${col.slug}`,col.view.protection&&col.view.protection.reason);
      if(reason===null)return;
      const r=await send('POST',url(col.slug,'/protection'),{reason});
      if(!r.ok)alert(r.data.error||'could not protect');
      await refreshOpen();
    }else if(a==='col-unprotect'){
      if(!confirm(`Release the protection on collection ${col.slug}?\n\n${releaseWarning()}`))return;
      const r=await send('DELETE',url(col.slug,'/protection'));
      if(!r.ok)alert(r.data.error||'could not release');
      await refreshOpen();
    }else if(a==='col-delete'){
      if(!confirm(`Delete collection ${col.slug}? The runs stay.`))return;
      const r=await send('DELETE',url(col.slug));
      if(!r.ok){alert(r.data.error||'could not delete');return}
      closeCollectionPage();
      // Drop the held address too: syncShareAddress would otherwise put the deleted collection back.
      hook('holdShareAddress')('');
      hook('clearNarrow')();
      history.replaceState(null,'','/?tab=evidence');
      await loadCollections();
    }
  });
  // The collection page's own copy-link button copies the collection's address, not a run's.
  root.addEventListener('click',e=>{
    const b=e.target.closest('[data-action="col-copy"]');
    if(!b||!col.view)return;
    e.stopPropagation();
    navigator.clipboard.writeText(collectionUrl(location.origin,{slug:col.view.slug,org:activeOrg}))
      .then(()=>{b.classList.add('copied');setTimeout(()=>b.classList.remove('copied'),1500)})
      .catch(()=>prompt('Copy this link:',collectionUrl(location.origin,{slug:col.view.slug,org:activeOrg})));
  },true);
  renderList();
  loadCollections();
  pollWhileVisible(()=>{if(!$('#view-evidence').hidden)loadCollections()},8000);
}

export {initCollections, loadCollections, followCollectionLink, closeCollectionPage};
